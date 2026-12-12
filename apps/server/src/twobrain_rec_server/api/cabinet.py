from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import (
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.admin.queries import load_admin_workspace_context
from twobrain_rec_server.api.ingest import (
    commit_if_available,
    get_request_db_session,
    get_request_storage,
    meeting_response,
    session_response,
)
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.api.schemas import (
    AccessState,
    ArtifactClass,
    ContentExportCapabilityResponse,
    ContentExportSelectionRequest,
    CreateDeletionRequest,
    CreateExportPackageRequest,
    CreateMeetingShareInvitationRequest,
    CreateShareGrantRequest,
    DeletionLifecycleState,
    DeletionRequestResponse,
    DeletionVerificationReport,
    ExportPackageResponse,
    LocalPurgeAckRequest,
    LocalPurgeTask,
    LocalPurgeTaskList,
    ManualMediaUploadResponse,
    MeetingAccessResponse,
    MeetingActivityResponse,
    MeetingListResponse,
    MeetingReviewResponse,
    MeetingReviewStatus,
    MeetingShareInvitationResponse,
    PublicShareMeetingResponse,
    PublicShareSummaryResponse,
    RetentionRunRequest,
    RetentionRunResponse,
    ShareGrantResponse,
    ShareRecipientListResponse,
    ShareRecipientView,
)
from twobrain_rec_server.api.upload_stream import (
    MANUAL_MEDIA_UPLOAD_OPENAPI_EXTRA,
    read_manual_media_upload_body,
)
from twobrain_rec_server.auth import email_delivery
from twobrain_rec_server.auth.browser_handoff import (
    DESKTOP_BILLING_HANDOFF_PROVIDER,
    DESKTOP_BILLING_HANDOFF_TTL_SECONDS,
    seal_desktop_billing_session,
)
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, DeviceContext, TenantScope
from twobrain_rec_server.auth.dependencies import (
    auth_session_cookie_secure,
    get_device_context,
    get_principal,
    get_tenant_scope,
    get_web_owner_tenant_scope,
    require_web_csrf,
)
from twobrain_rec_server.auth.sessions import callback_expiry, issue_callback_nonce
from twobrain_rec_server.cabinet import comments as discussion
from twobrain_rec_server.cabinet.access import (
    ShareRecipientAccessProof,
    accept_share_invitation,
    create_scoped_share_grant,
    create_share_invitation,
    decide_meeting_access,
    grant_view,
    hash_share_token,
    invitation_address_hashes,
    lock_shareable_meeting,
    narrow_summary_projection,
    normalize_invitation_address,
    recipient_share_access_proof,
    resolve_share_token,
    revoke_share_grant,
    revoke_share_invitation,
    rotate_share_link,
    search_share_recipients,
    share_panel_state,
)
from twobrain_rec_server.cabinet.access import (
    authorized_lifecycle_meeting as _authorized_lifecycle_meeting,
)
from twobrain_rec_server.cabinet.constants import DELETION_TRUTH_COPY
from twobrain_rec_server.cabinet.egress import (
    activity_response,
    artifact_egress_states,
    content_export_capabilities,
    create_content_export,
    create_export_package,
    download_artifact,
    export_package_bytes,
    playback_artifact,
)
from twobrain_rec_server.cabinet.exports import MEDIA_TYPES, ExportSelection
from twobrain_rec_server.cabinet.queries import (
    get_cabinet_meeting_review,
    latest_processing_result,
    list_cabinet_meetings,
    shared_meeting_display_metadata,
)
from twobrain_rec_server.cabinet.rendering import render_shared_meeting_summary_page
from twobrain_rec_server.cabinet.summary_sharing import load_shared_summary_projection
from twobrain_rec_server.cabinet.templates import cabinet_html_response
from twobrain_rec_server.db.models import (
    AuthCallbackState,
    ExternalIdentity,
    Meeting,
    MeetingOutcomeItem,
    MeetingOutcomeSet,
    MeetingShareGrant,
    UserIdentity,
    Workspace,
)
from twobrain_rec_server.db.tenant_context import (
    TenantDatabaseContext,
    WorkspaceAuthContext,
    apply_tenant_context,
)
from twobrain_rec_server.deletion.local_purge import (
    acknowledge_local_purge_task,
    ensure_local_purge_task,
    list_local_purge_tasks,
)
from twobrain_rec_server.deletion.retention import run_retention_scan
from twobrain_rec_server.deletion.service import (
    deletion_report_response,
    meeting_deletion_lifecycle,
    request_meeting_deletion,
    retry_meeting_deletion,
)
from twobrain_rec_server.ingest.manual_media_upload import accept_manual_media_upload
from twobrain_rec_server.outcomes.service import (
    load_egress_default_outcome,
    load_meeting_default_slot,
    load_pinned_egress_outcome,
)
from twobrain_rec_server.processing.fences import (
    lock_meeting_fence,
)
from twobrain_rec_server.workflows.temporal_client import (
    cancel_invitation_delivery_workflow,
    connect_temporal_client,
    start_invitation_delivery_workflow,
)

router = APIRouter(prefix="/api/v1", tags=["cabinet"])


TenantDependency = Depends(get_tenant_scope)
WebOwnerTenantDependency = Depends(get_web_owner_tenant_scope)
PrincipalDependency = Depends(get_principal)
DeviceDependency = Depends(get_device_context)
WebCSRFDependency = Depends(require_web_csrf)
DbDependency = Depends(get_request_db_session)


@router.post("/cabinet/billing/handoff", include_in_schema=False)
async def create_desktop_billing_handoff(
    request: Request,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    tenant_scope: TenantScope = WebOwnerTenantDependency,
    _csrf: None = WebCSRFDependency,
    x_auth_session: str | None = Header(
        default=None, alias="X-Auth-Session", include_in_schema=False
    ),
) -> JSONResponse:
    """Create a short-lived, one-use browser exchange for the native desktop session."""
    session_token = (x_auth_session or "").strip()
    if not session_token or not principal.auth_via_session:
        raise ProblemDetail(
            status=401,
            code="auth_session_required",
            title="A validated desktop auth session is required",
        )
    key_file = getattr(request.app.state.settings, "credential_encryption_key_file", None)
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if key_file is None or sessionmaker is None:
        raise ProblemDetail(
            status=503,
            code="auth_handoff_unavailable",
            title="Browser handoff is temporarily unavailable",
        )
    key = key_file.read_bytes().strip()
    if not key:
        raise ProblemDetail(
            status=503,
            code="auth_handoff_unavailable",
            title="Browser handoff is temporarily unavailable",
        )

    state_nonce = issue_callback_nonce()
    async with sessionmaker() as db:
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(
                organization_id=tenant_scope.organization_id,
                workspace_id=tenant_scope.workspace_id,
                user_id=principal.user_id,
            ),
        )
        db.add(
            AuthCallbackState(
                provider=DESKTOP_BILLING_HANDOFF_PROVIDER,
                state_nonce=state_nonce,
                workspace_id=tenant_scope.workspace_id,
                requested_redirect="/billing",
                expected_state=seal_desktop_billing_session(session_token, key=key),
                expires_at=callback_expiry(ttl_seconds=DESKTOP_BILLING_HANDOFF_TTL_SECONDS),
                result="pending",
            )
        )
        await db.commit()
    return JSONResponse({"state": state_nonce})


async def _send_internal_share_notification(
    db: AsyncSession,
    *,
    request: Request,
    meeting: Meeting,
    grant: MeetingShareGrant,
    recipient_user_id: UUID | None,
    inviter_user_id: UUID,
) -> str:
    if grant.audience_type != "user" or recipient_user_id is None:
        return "not_attempted"
    recipient_email = await db.scalar(
        select(ExternalIdentity.email)
        .where(
            ExternalIdentity.user_id == recipient_user_id,
            ExternalIdentity.email.is_not(None),
            ExternalIdentity.is_active.is_(True),
            ExternalIdentity.is_verified.is_(True),
        )
        .order_by(ExternalIdentity.created_at.asc())
    )
    if not recipient_email:
        return "not_available"
    inviter = await db.get(UserIdentity, inviter_user_id)
    public_base_url = request.app.state.settings.public_base_url
    if public_base_url is None:
        return "not_available"
    try:
        await email_delivery.send_meeting_invitation(
            settings=request.app.state.settings,
            recipient_email=recipient_email,
            acceptance_url=(f"{str(public_base_url).rstrip('/')}/meetings/{meeting.id}"),
            delivery_key=str(grant.id),
            content_scope=grant.content_scope,
            inviter_name=inviter.display_name if inviter is not None else None,
            meeting_title=meeting.title,
            occurred_at=meeting.started_at or meeting.created_at,
            duration_seconds=meeting.duration_seconds,
            expires_at=grant.expires_at,
        )
    except email_delivery.EmailLoginDeliveryError as exc:
        return "outcome_unknown" if exc.outcome_unknown else "failed"
    return "sent"


async def get_public_share_db_session(
    request: Request,
    workspace_id: Annotated[UUID, Query()],
):
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if sessionmaker is None:
        yield None
        return
    async with sessionmaker() as session:
        session.info["share_rate_limit_sessionmaker"] = sessionmaker
        await apply_tenant_context(
            session,
            TenantDatabaseContext(
                organization_id=UUID(int=0),
                workspace_id=workspace_id,
                user_id=UUID(int=0),
                context_kind="request",
            ),
        )
        yield session



async def get_share_operation_db_session(
    request: Request,
    meeting_id: UUID | None = None,
    workspace_id: UUID | None = None,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
):
    factory = getattr(request.app.state, "db_sessionmaker", None)
    if factory is None:
        yield None
        return
    owner_workspace = workspace_id or tenant_scope.workspace_id
    proof = None
    if owner_workspace != tenant_scope.workspace_id:
        proof = await _recipient_share_access_proof(
            request, recipient_scope=tenant_scope, owner_workspace_id=owner_workspace
        )
    async with factory() as session:
        session.info["share_rate_limit_sessionmaker"] = factory
        session.info["share_owner_workspace"] = owner_workspace
        session.info["share_actor_proof"] = (principal.user_id, proof)
        await apply_tenant_context(
            session,
            TenantDatabaseContext(
                organization_id=tenant_scope.organization_id,
                workspace_id=owner_workspace,
                user_id=principal.user_id,
                context_kind="request",
            ),
        )
        editor_projection = False
        if meeting_id is not None:
            # Validate the recipient in its own identity scope before exposing
            # owner-organization identities to the sharing operation.
            meeting = await lock_shareable_meeting(
                session, workspace_id=owner_workspace, meeting_id=meeting_id
            )
            decision = await decide_meeting_access(
                session,
                meeting,
                workspace_id=owner_workspace,
                viewer_user_id=principal.user_id,
                recipient_proof=proof,
            )
            if not decision.can_view:
                raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
            if owner_workspace != tenant_scope.workspace_id:
                owner = await session.get(Workspace, owner_workspace)
                if owner is None:
                    raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
                await apply_tenant_context(
                    session,
                    TenantDatabaseContext(
                        organization_id=owner.organization_id,
                        workspace_id=owner_workspace,
                        user_id=principal.user_id,
                        context_kind="request",
                    ),
                )
            if decision.can_edit and session.bind.dialect.name == "postgresql":
                await session.execute(
                    text(
                        "SELECT set_config('app.comment_editor_meeting_id', :meeting, true), "
                        "set_config('app.comment_editor_user_id', :actor, true)"
                    ),
                    {"meeting": str(meeting_id), "actor": str(principal.user_id)},
                )
                editor_projection = True
        try:
            yield session
        finally:
            # Commit/rollback clears these local settings; never replay them
            # through session.info into a later transaction.
            if editor_projection and session.is_active and session.in_transaction():
                await session.execute(
                    text(
                        "SELECT set_config('app.comment_editor_meeting_id', '', true), "
                        "set_config('app.comment_editor_user_id', '', true)"
                    )
                )


ShareOperationDbDependency = Depends(get_share_operation_db_session)
async def _verified_invitation_address_hashes(
    request: Request,
    *,
    recipient_scope: TenantScope,
) -> set[str]:
    """Read verified identities under the recipient's own validated RLS context."""
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if sessionmaker is None:
        raise ProblemDetail(
            status=503,
            code="auth_context_unavailable",
            title="Authentication context unavailable",
        )
    async with sessionmaker() as session:
        await apply_tenant_context(
            session,
            TenantDatabaseContext(
                organization_id=recipient_scope.organization_id,
                workspace_id=recipient_scope.workspace_id,
                user_id=recipient_scope.user_id,
                device_id=recipient_scope.device_id,
                auth_session_id=recipient_scope.auth_session_id,
                context_kind="request",
            ),
        )
        emails = (
            await session.scalars(
                select(ExternalIdentity.email).where(
                    ExternalIdentity.user_id == recipient_scope.user_id,
                    ExternalIdentity.is_active.is_(True),
                    ExternalIdentity.is_verified.is_(True),
                    ExternalIdentity.email.is_not(None),
                )
            )
        ).all()
    return {
        digest
        for email in emails
        if email
        for digest in invitation_address_hashes(normalize_invitation_address(email))
    }


async def _recipient_share_access_proof(
    request: Request,
    *,
    recipient_scope: TenantScope,
    owner_workspace_id: UUID,
) -> ShareRecipientAccessProof:
    """Validate the recipient identity and membership in the owner's workspace."""
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if sessionmaker is None:
        raise ProblemDetail(
            status=503,
            code="auth_context_unavailable",
            title="Authentication context unavailable",
        )
    return await recipient_share_access_proof(
        sessionmaker,
        recipient_scope=recipient_scope,
        owner_workspace_id=owner_workspace_id,
    )


PublicShareDbDependency = Depends(get_public_share_db_session)
StorageDependency = Depends(get_request_storage)
CabinetSearchQuery = Query(default=None, max_length=120)
CabinetStatusQuery = Query(default=None)
CabinetAccessQuery = Query(default=None)
CabinetSortQuery = Query(default="updated_desc")
CabinetLimitQuery = Query(default=50, ge=1, le=100)


def _mark_share_secret_response(response: Response) -> None:
    response.headers.update(
        {
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow, noarchive",
        }
    )


PLAYBACK_BINARY_SCHEMA = {"type": "string", "format": "binary"}
PLAYBACK_COMMON_HEADERS = {
    "Accept-Ranges": {
        "description": "Supported byte range unit. Always `bytes`.",
        "schema": {"type": "string"},
    },
    "Content-Disposition": {
        "description": "Safe inline playback filename.",
        "schema": {"type": "string"},
    },
    "Content-Length": {
        "description": "Number of bytes in this response body.",
        "schema": {"type": "integer"},
    },
}
PLAYBACK_PROBLEM_CONTENT = {
    "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
}
PLAYBACK_RESPONSES = {
    200: {
        "description": "Complete canonical review M4A.",
        "content": {"audio/mp4": {"schema": PLAYBACK_BINARY_SCHEMA}},
        "headers": PLAYBACK_COMMON_HEADERS,
    },
    206: {
        "description": "Requested byte range from the canonical review M4A.",
        "content": {"audio/mp4": {"schema": PLAYBACK_BINARY_SCHEMA}},
        "headers": {
            **PLAYBACK_COMMON_HEADERS,
            "Content-Range": {
                "description": "Returned byte interval and complete object length.",
                "schema": {"type": "string"},
            },
        },
    },
    404: {"description": "Meeting not found.", "content": PLAYBACK_PROBLEM_CONTENT},
    409: {"description": "Playback is not available.", "content": PLAYBACK_PROBLEM_CONTENT},
    416: {
        "description": "Requested byte range is malformed or unsatisfiable.",
        "content": PLAYBACK_PROBLEM_CONTENT,
    },
    503: {
        "description": "Canonical storage is temporarily unavailable.",
        "content": PLAYBACK_PROBLEM_CONTENT,
    },
}


def _is_hx_request(request: Request) -> bool:
    return request.headers.get("HX-Request", "").lower() == "true"


@router.get(
    "/cabinet/meetings",
    response_model=MeetingListResponse,
    operation_id="listCabinetMeetings",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def list_cabinet_meetings_route(
    q: str | None = CabinetSearchQuery,
    status: MeetingReviewStatus | None = CabinetStatusQuery,
    access: AccessState | None = CabinetAccessQuery,
    sort: str = CabinetSortQuery,
    limit: int = CabinetLimitQuery,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = DbDependency,
) -> MeetingListResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    return await list_cabinet_meetings(
        db,
        workspace_id=tenant_scope.workspace_id,
        viewer_user_id=principal.user_id,
        storage=storage,
        q=q,
        status=status,
        access=access,
        sort=sort,
        limit=limit,
    )


@router.post(
    "/cabinet/media-uploads",
    response_model=ManualMediaUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="createCabinetManualMediaUpload",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
    openapi_extra=MANUAL_MEDIA_UPLOAD_OPENAPI_EXTRA,
)
async def create_cabinet_manual_media_upload_route(
    request: Request,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
    storage: object = StorageDependency,
) -> ManualMediaUploadResponse:
    if not principal.auth_via_session:
        raise ProblemDetail(
            status=401,
            code="auth_session_required_for_manual_upload",
            title="Sign in required for media upload",
        )
    upload = await read_manual_media_upload_body(
        request,
        max_file_bytes=request.app.state.settings.max_upload_part_bytes,
        spool_memory_bytes=request.app.state.settings.max_upload_spool_memory_bytes,
    )
    result = await accept_manual_media_upload(
        settings=request.app.state.settings,
        tenant_scope=tenant_scope,
        db=db,
        storage=storage,
        file=upload.file,
        filename=upload.filename,
        content_type=upload.content_type,
        duration_seconds=upload.duration_seconds,
        title=upload.title,
        local_recording_id=upload.local_recording_id,
        temporal_client=getattr(request.app.state, "temporal_client", None),
        archive_audio=upload.archive_audio,
    )
    await commit_if_available(db)
    return ManualMediaUploadResponse(
        meeting=meeting_response(result.meeting, result.calendar_context),
        upload_session=session_response(result.upload_session),
        object_count=result.object_count,
        workflow_started=result.processing.workflow_started,
        mediascribe_job_created=result.processing.mediascribe_job_created,
    )


@router.get(
    "/cabinet/meetings/{meeting_id}",
    response_model=MeetingReviewResponse,
    operation_id="getCabinetMeetingReview",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_cabinet_meeting_review_route(
    request: Request,
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = DbDependency,
) -> MeetingReviewResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    response = await get_cabinet_meeting_review(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
        selected_summary_template_key=request.query_params.get("summary_format"),
        storage=storage,
        external_invitations_enabled=request.app.state.settings.share_external_invitations_enabled,
        invitation_encryption_key=(
            request.app.state.settings.credential_encryption_key_file.read_bytes().strip()
            if request.app.state.settings.credential_encryption_key_file is not None
            else None
        ),
    )
    if response is None:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    if response.access is not None and not response.access.can_view_full_meeting:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return response


@router.get(
    "/cabinet/meetings/{meeting_id}/shared-summary",
    response_model=PublicShareSummaryResponse,
    operation_id="getSharedMeetingSummary",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_shared_meeting_summary_route(
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> PublicShareSummaryResponse:
    if db is None:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    meeting, decision = await _authorized_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    items = []
    grant = await db.scalar(
        select(MeetingShareGrant).where(
            MeetingShareGrant.workspace_id == tenant_scope.workspace_id,
            MeetingShareGrant.meeting_id == meeting.id,
            MeetingShareGrant.grantee_user_id == principal.user_id,
            MeetingShareGrant.audience_type == "user",
            MeetingShareGrant.status == "active",
        )
    )
    saved = await load_shared_summary_projection(db, workspace_id=meeting.workspace_id, meeting=meeting, grant=grant)
    if saved is not None:
        return PublicShareSummaryResponse.model_validate(saved)
    outcome_set = await _shared_summary_outcome(db, meeting=meeting, grant=grant)
    if outcome_set is not None:
        items = (
            await db.scalars(
                select(MeetingOutcomeItem)
                .where(
                    MeetingOutcomeItem.workspace_id == tenant_scope.workspace_id,
                    MeetingOutcomeItem.outcome_set_id == outcome_set.id,
                    MeetingOutcomeItem.state == "available",
                )
                .order_by(MeetingOutcomeItem.category, MeetingOutcomeItem.sequence)
            )
        ).all()
    if not decision.can_view:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return PublicShareSummaryResponse.model_validate(
        narrow_summary_projection(
            protocol=outcome_set.protocol_json if outcome_set else None,
            meeting_label=meeting.title or "Встреча",
            occurred_at=meeting.started_at or meeting.created_at,
            duration_seconds=meeting.duration_seconds,
            summary_sections=[
                {"category": item.category, "text": item.text or ""} for item in items
            ],
        )
    )


@router.get(
    "/cabinet/meetings/{meeting_id}/access",
    response_model=MeetingAccessResponse,
    operation_id="getMeetingAccessState",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_meeting_access_state_route(
    request: Request,
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> MeetingAccessResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    result = await latest_processing_result(
        db, workspace_id=tenant_scope.workspace_id, meeting_id=meeting_id
    )
    return MeetingAccessResponse(
        meeting_id=meeting.id,
        access=decision.to_schema(),
        share=await share_panel_state(
            db,
            meeting,
            decision,
            external_invitations_enabled=request.app.state.settings.share_external_invitations_enabled,
            invitation_encryption_key=(
                request.app.state.settings.credential_encryption_key_file.read_bytes().strip()
                if request.app.state.settings.credential_encryption_key_file is not None
                else None
            ),
        ),
        artifacts=await artifact_egress_states(db, meeting=meeting, access=decision, result=result),
        deletion_truth_copy=DELETION_TRUTH_COPY,
    )


@router.post(
    "/cabinet/meetings/{meeting_id}/deletion-requests",
    response_model=DeletionRequestResponse,
    status_code=202,
    operation_id="createMeetingDeletionRequest",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def create_meeting_deletion_request_route(
    request: Request,
    meeting_id: UUID,
    payload: CreateDeletionRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = DbDependency,
) -> DeletionRequestResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting = await _authorized_lifecycle_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    response = await request_meeting_deletion(
        db,
        meeting=meeting,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        confirmation_boundary=payload.confirmation_boundary,
        local_buffer_expiry_days=request.app.state.settings.retention_local_buffer_expiry_days,
        reason_code=payload.reason_code,
        storage=storage,
        temporal_client=getattr(request.app.state, "temporal_client", None),
    )
    await db.commit()
    if _is_hx_request(request):
        return cabinet_html_response(
            "",
            status_code=202,
            hx_request=True,
        )
    return response


@router.get(
    "/cabinet/meetings/{meeting_id}/deletion-report",
    response_model=DeletionVerificationReport,
    operation_id="getMeetingDeletionReport",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_meeting_deletion_report_route(
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> DeletionVerificationReport:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting = await _authorized_lifecycle_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    return await deletion_report_response(db, meeting=meeting)


@router.get(
    "/cabinet/meetings/{meeting_id}/lifecycle",
    response_model=DeletionLifecycleState,
    operation_id="getMeetingLifecycleState",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_meeting_lifecycle_state_route(
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> DeletionLifecycleState:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting = await _authorized_lifecycle_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    return await meeting_deletion_lifecycle(db, meeting=meeting)


@router.post(
    "/cabinet/meetings/{meeting_id}/deletion-retry",
    response_model=DeletionRequestResponse,
    status_code=202,
    operation_id="retryMeetingDeletion",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def retry_meeting_deletion_route(
    request: Request,
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = DbDependency,
) -> DeletionRequestResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting = await _authorized_lifecycle_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    response = await retry_meeting_deletion(
        db,
        meeting=meeting,
        storage=storage,
        temporal_client=getattr(request.app.state, "temporal_client", None),
    )
    await db.commit()
    return response


@router.get(
    "/cabinet/meetings/{meeting_id}/activity",
    response_model=MeetingActivityResponse,
    operation_id="listMeetingAccessActivity",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def list_meeting_activity_route(
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> MeetingActivityResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    _meeting, decision = await _authorized_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    if not decision.can_share:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return await activity_response(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
































@router.post(
    "/cabinet/meetings/{meeting_id}/shares",
    response_model=ShareGrantResponse,
    status_code=201,
    operation_id="createMeetingShareGrant",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def create_meeting_share_grant_route(
    request: Request,
    meeting_id: UUID,
    payload: CreateShareGrantRequest,
    response: Response,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = ShareOperationDbDependency,
) -> ShareGrantResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, _decision = await _authorized_meeting(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    settings = request.app.state.settings
    broader_audience_enabled = {
        "workspace": settings.share_workspace_audience_enabled,
        "team": settings.share_team_audience_enabled,
        "link": (
            settings.share_public_links_enabled and settings.share_public_links_abuse_gate_approved
        ),
    }.get(payload.audience_type, True)
    grant, raw_token = await create_scoped_share_grant(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting=meeting,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        audience_type=payload.audience_type,
        audience_id=payload.audience_id,
        content_scope=payload.content_scope,
        can_download=payload.can_download,
        can_export=payload.can_export,
        can_comment=payload.can_comment if "can_comment" in payload.model_fields_set else None,
        can_edit=payload.can_edit if "can_edit" in payload.model_fields_set else None,
        expires_at=payload.expires_at,
        broader_audience_enabled=broader_audience_enabled,
    )
    await db.commit()
    notification_status = await _send_internal_share_notification(
        db,
        request=request,
        meeting=meeting,
        grant=grant,
        recipient_user_id=payload.audience_id,
        inviter_user_id=principal.user_id,
    )
    grant.metadata_json = {
        **(grant.metadata_json or {}),
        "internal_notification_status": notification_status,
    }
    await db.commit()
    _mark_share_secret_response(response)
    return ShareGrantResponse(
        grant=grant_view(grant, display_name="Authenticated user"),
        share_url=(
            f"/api/v1/cabinet/public-shares/{raw_token}?workspace_id={db.info.get('share_owner_workspace', tenant_scope.workspace_id)}"
            if payload.audience_type == "link"
            else (
                f"/meetings/{meeting_id}"
                if payload.audience_type == "workspace"
                else (f"/api/v1/cabinet/share/{raw_token}?workspace_id={db.info.get('share_owner_workspace', tenant_scope.workspace_id)}")
            )
        ),
        notification_status=notification_status,
    )


async def _search_meeting_share_recipients(
    *,
    meeting_id: UUID,
    query: str,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    device: DeviceContext,
    db: AsyncSession | None,
) -> ShareRecipientListResponse:
    if db is None:
        raise ProblemDetail(
            status=503,
            code="cabinet_store_unavailable",
            title="Cabinet store unavailable",
        )
    _meeting, decision = await _authorized_meeting(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    if not decision.can_share:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    rows = await search_share_recipients(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
        device_id=device.device_id,
        query=query,
    )
    return ShareRecipientListResponse(
        items=[
            ShareRecipientView(
                user_id=row.user_id,
                display_label=row.display_label,
                source=row.source,
                recipient_type=row.recipient_type,
                freshness=row.freshness,
            )
            for row in rows
        ]
    )


@router.get(
    "/cabinet/meetings/{meeting_id}/share-recipients",
    response_model=ShareRecipientListResponse,
    operation_id="searchMeetingShareRecipientsForMeeting",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def search_meeting_share_recipients_route(
    meeting_id: UUID,
    query: str = Query(min_length=0, max_length=80),
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = ShareOperationDbDependency,
) -> ShareRecipientListResponse:
    return await _search_meeting_share_recipients(
        meeting_id=meeting_id,
        query=query,
        tenant_scope=tenant_scope,
        principal=principal,
        device=device,
        db=db,
    )


@router.post(
    "/cabinet/meetings/{meeting_id}/shares/{grant_id}/rotate",
    response_model=ShareGrantResponse,
    operation_id="rotateMeetingShareLink",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def rotate_meeting_share_link_route(
    meeting_id: UUID,
    grant_id: UUID,
    response: Response,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = ShareOperationDbDependency,
) -> ShareGrantResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, _ = await _authorized_meeting(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    grant, raw_token = await rotate_share_link(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting=meeting,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        grant_id=grant_id,
    )
    await db.commit()
    _mark_share_secret_response(response)
    return ShareGrantResponse(
        grant=grant_view(grant, display_name="Ссылка"),
        share_url=(
            (f"/api/v1/cabinet/public-shares/{raw_token}?workspace_id={db.info.get('share_owner_workspace', tenant_scope.workspace_id)}")
            if grant.audience_type == "link"
            else (f"/api/v1/cabinet/share/{raw_token}?workspace_id={db.info.get('share_owner_workspace', tenant_scope.workspace_id)}")
        ),
        notification_status="not_attempted",
    )


@router.post(
    "/cabinet/meetings/{meeting_id}/share-invitations",
    response_model=MeetingShareInvitationResponse,
    status_code=202,
    operation_id="createMeetingShareInvitation",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def create_meeting_share_invitation_route(
    request: Request,
    meeting_id: UUID,
    payload: CreateMeetingShareInvitationRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = ShareOperationDbDependency,
) -> MeetingShareInvitationResponse:
    settings = request.app.state.settings
    if not settings.share_external_invitations_enabled:
        raise ProblemDetail(
            status=403,
            code="share_invitations_disabled",
            title="External invitations are disabled",
            detail="Choose a member of the current workspace instead.",
        )
    if db is None or settings.credential_encryption_key_file is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, _ = await _authorized_meeting(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    invitation = await create_share_invitation(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting=meeting,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        address=payload.address,
        content_scope=payload.content_scope,
        can_download=payload.can_download,
        can_export=payload.can_export,
        can_comment=payload.can_comment if "can_comment" in payload.model_fields_set else None,
        can_edit=payload.can_edit if "can_edit" in payload.model_fields_set else None,
        encryption_key=settings.credential_encryption_key_file.read_bytes().strip(),
        ttl_seconds=settings.share_invitation_ttl_seconds,
    )
    should_start_delivery = invitation.status == "pending"
    # Commit the invitation before starting Temporal. A worker uses its own
    # transaction and must never race an uncommitted invitation row.
    await db.commit()
    if not should_start_delivery:
        return MeetingShareInvitationResponse(
            invitation_id=invitation.id,
            status=invitation.status,
            expires_at=invitation.expires_at,
            content_scope=invitation.content_scope,
            can_comment=invitation.can_comment,
            can_edit=invitation.can_edit,
        )
    try:
        temporal_client = getattr(request.app.state, "temporal_client", None)
        if temporal_client is None:
            temporal_client = await connect_temporal_client(settings)
        await start_invitation_delivery_workflow(
            temporal_client=temporal_client,
            settings=settings,
            invitation_id=invitation.id,
            workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        )
    except Exception as exc:
        invitation.status = "outcome_unknown"
        invitation.failure_code = "delivery_workflow_start_unknown"
        await db.commit()
        raise ProblemDetail(
            status=503,
            code="postal_delivery_outcome_unknown",
            title="Delivery outcome is unknown",
            detail="The invitation was saved, but its delivery workflow did not start. Check the invitation status before retrying.",
        ) from exc
    return MeetingShareInvitationResponse(
        invitation_id=invitation.id,
        status=invitation.status,
        expires_at=invitation.expires_at,
        content_scope=invitation.content_scope,
        can_comment=invitation.can_comment,
        can_edit=invitation.can_edit,
    )


@router.delete(
    "/cabinet/meetings/{meeting_id}/share-invitations/{invitation_id}",
    status_code=204,
    operation_id="revokeMeetingShareInvitation",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def revoke_meeting_share_invitation_route(
    request: Request,
    meeting_id: UUID,
    invitation_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = ShareOperationDbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, _ = await _authorized_meeting(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    await revoke_share_invitation(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting=meeting,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        invitation_id=invitation_id,
    )
    await db.commit()
    temporal_client = getattr(request.app.state, "temporal_client", None)
    if temporal_client is not None:
        await cancel_invitation_delivery_workflow(
            temporal_client=temporal_client,
            invitation_id=invitation_id,
        )
    return Response(status_code=204)


@router.delete(
    "/cabinet/meetings/{meeting_id}/shares/{grant_id}",
    status_code=204,
    operation_id="revokeMeetingShareGrant",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def revoke_meeting_share_grant_route(
    meeting_id: UUID,
    grant_id: UUID,
    expected_version: Annotated[int | None, Query(ge=1)] = None,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = ShareOperationDbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, _decision = await _authorized_meeting(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    await revoke_share_grant(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting=meeting,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        grant_id=grant_id,
        expected_version=expected_version,
    )
    await db.commit()
    return Response(status_code=204)


@router.get(
    "/cabinet/share/{share_token}",
    operation_id="resolveLoginRequiredShareLink",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def resolve_login_required_share_link_route(
    request: Request,
    share_token: str,
    workspace_id: Annotated[UUID, Query()],
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    recipient_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = PublicShareDbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    recipient_proof = await _recipient_share_access_proof(
        request,
        recipient_scope=recipient_scope,
        owner_workspace_id=workspace_id,
    )
    meeting = await resolve_share_token(
        db,
        workspace_id=workspace_id,
        viewer_user_id=principal.user_id,
        device_id=device.device_id,
        share_token=share_token,
        recipient_proof=recipient_proof,
    )
    if meeting is None:
        raise ProblemDetail(status=404, code="share_not_found", title="Share not found")
    decision = await decide_meeting_access(
        db,
        meeting,
        workspace_id=workspace_id,
        viewer_user_id=principal.user_id,
        recipient_proof=recipient_proof,
    )
    if not decision.can_view_full_meeting:
        items = []
        grant = await db.scalar(
            select(MeetingShareGrant).where(
                MeetingShareGrant.workspace_id == workspace_id,
                MeetingShareGrant.meeting_id == meeting.id,
                MeetingShareGrant.grantee_user_id == principal.user_id,
                MeetingShareGrant.audience_type == "user",
                MeetingShareGrant.status == "active",
            )
        )
        outcome_set = await _shared_summary_outcome(db, meeting=meeting, grant=grant)
        if outcome_set is not None:
            items = (
                await db.scalars(
                    select(MeetingOutcomeItem)
                    .where(
                        MeetingOutcomeItem.workspace_id == workspace_id,
                        MeetingOutcomeItem.outcome_set_id == outcome_set.id,
                        MeetingOutcomeItem.state == "available",
                    )
                    .order_by(MeetingOutcomeItem.category, MeetingOutcomeItem.sequence)
                )
            ).all()
        projection = narrow_summary_projection(
            protocol=outcome_set.protocol_json if outcome_set else None,
            meeting_label=meeting.title or "Встреча",
            occurred_at=meeting.started_at or meeting.created_at,
            duration_seconds=meeting.duration_seconds,
            summary_sections=[
                {"category": item.category, "text": item.text or ""} for item in items
            ],
        )
        projection = (await load_shared_summary_projection(db, workspace_id=meeting.workspace_id, meeting=meeting, grant=grant)) or projection
        if "text/html" in request.headers.get("accept", "").lower():
            display_title, display_time, uploaded = await shared_meeting_display_metadata(
                db, meeting=meeting,
                published_projection=projection if grant and (grant.published_summary_id or getattr(grant, "_shared_publication_override", None)) else None,
            )
        await db.commit()
        if "text/html" in request.headers.get("accept", "").lower():
            response = cabinet_html_response(
                render_shared_meeting_summary_page(
                    meeting_title=display_title,
                    occurred_at=display_time,
                    time_is_upload=uploaded,
                    duration_seconds=int(projection["duration_seconds"]),
                    summary_sections=projection["summary_sections"],
                    protocol=projection["protocol"],
                    generator_version=outcome_set.generator_version if outcome_set else None,
                    authenticated=True,
                )
            )
            _mark_share_secret_response(response)
            return response
        response = JSONResponse(
            PublicShareSummaryResponse.model_validate(projection).model_dump(mode="json")
        )
        _mark_share_secret_response(response)
        return response
    await db.commit()
    if recipient_proof.workspace_membership_is_active:
        return RedirectResponse(url=f"/meetings/{meeting.id}", status_code=302)
    return RedirectResponse(
        url=(f"/shared-meetings/{meeting.id}?workspace_id={workspace_id}"),
        status_code=302,
    )


@router.get(
    "/cabinet/public-shares/{share_token}",
    response_model=PublicShareMeetingResponse | PublicShareSummaryResponse,
    operation_id="resolvePublicMeetingShare",
)
async def resolve_public_meeting_share_route(
    request: Request,
    share_token: str,
    workspace_id: Annotated[UUID, Query()],
    db: AsyncSession | None = PublicShareDbDependency,
) -> Response | PublicShareSummaryResponse:
    from twobrain_rec_server.cabinet.public_sharing import (
        full_projection,
        reader_is_signed_in,
        resolve_public_share,
    )
    settings = request.app.state.settings
    meeting, grant, proof = await resolve_public_share(db, settings=settings, workspace_id=workspace_id, token=share_token)
    grant.last_used_at = datetime.now(UTC)
    items = []
    outcome_set = await _shared_summary_outcome(db, meeting=meeting, grant=grant)
    if outcome_set is not None:
        items = (
            await db.scalars(
                select(MeetingOutcomeItem)
                .where(
                    MeetingOutcomeItem.workspace_id == workspace_id,
                    MeetingOutcomeItem.outcome_set_id == outcome_set.id,
                    MeetingOutcomeItem.state == "available",
                )
                .order_by(MeetingOutcomeItem.category, MeetingOutcomeItem.sequence)
            )
        ).all()
    projection = narrow_summary_projection(
        protocol=outcome_set.protocol_json if outcome_set else None,
        meeting_label=meeting.title or "Встреча",
        occurred_at=meeting.started_at or meeting.created_at,
        duration_seconds=meeting.duration_seconds,
        summary_sections=[{"category": item.category, "text": item.text or ""} for item in items],
    )
    projection = (await load_shared_summary_projection(db, workspace_id=meeting.workspace_id, meeting=meeting, grant=grant)) or projection
    if grant.content_scope == "full_meeting":
        from urllib.parse import urlencode, urlsplit

        from twobrain_rec_server.cabinet.rendering import render_public_meeting_reader
        projection = await full_projection(db, meeting=meeting, summary=projection, outcome_set=outcome_set, outcome_items=items)
        await db.commit()
        if "text/html" not in request.headers.get("accept", "").lower():
            # JSON retains the legacy required date; HTML can omit an unknown recording time.
            transport = {**projection, "occurred_at": meeting.started_at or meeting.created_at}
            response = JSONResponse(content=PublicShareMeetingResponse.model_validate(transport).model_dump(mode="json"))
        else:
            base = f"/api/v1/cabinet/public-shares/{share_token}"
            query = urlencode({"workspace_id":str(workspace_id)})
            origin = urlsplit(str(settings.public_base_url))
            scheme = "grafrec-dev" if origin.hostname in ("localhost", "127.0.0.1", "::1") else "grafrec"
            native = scheme + "://shared-meeting?" + urlencode({"v":"1", "workspace_id":str(workspace_id), "share_token":share_token, "tab":"outcomes", "media_version":projection["media_version"]})
            response = cabinet_html_response(render_public_meeting_reader(
                projection=projection, embedded=request.headers.get("X-GRAF-Client", "").lower() == "desktop", authenticated=await reader_is_signed_in(request), playback_url=base+"/playback?"+query+"&media_version="+projection["media_version"],
                continue_url=base+"/continue?"+query, native_url=native,
                source_changed=bool(request.query_params.get("media_version") and request.query_params["media_version"] != projection["media_version"])))
        _mark_share_secret_response(response)
        return response
    if "text/html" in request.headers.get("accept", "").lower():
        title, instant, uploaded = await shared_meeting_display_metadata(
            db, meeting=meeting, published_projection=projection
        )
        projection = {**projection, "meeting_label": title, "occurred_at": instant, "time_is_upload": uploaded}
    await db.commit()
    if "text/html" in request.headers.get("accept", "").lower():
        from urllib.parse import urlencode, urlsplit

        from twobrain_rec_server.cabinet.rendering import render_public_meeting_reader
        base = f"/api/v1/cabinet/public-shares/{share_token}"
        query = urlencode({"workspace_id":str(workspace_id)})
        scheme = "grafrec-dev" if urlsplit(str(settings.public_base_url)).hostname in ("localhost", "127.0.0.1", "::1") else "grafrec"
        response = cabinet_html_response(render_public_meeting_reader(projection=projection, embedded=request.headers.get("X-GRAF-Client", "").lower() == "desktop", authenticated=await reader_is_signed_in(request),
            continue_url=base+"/continue?"+query,
            native_url=scheme+"://shared-meeting?"+urlencode({"v":"1","workspace_id":str(workspace_id),"share_token":share_token,"tab":"outcomes"})))
        _mark_share_secret_response(response)
        return response
    return PublicShareSummaryResponse.model_validate(projection)


@router.post(
    "/cabinet/share-invitations/{share_token}/accept",
    response_model=ShareGrantResponse,
    operation_id="acceptMeetingShareInvitation",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def accept_meeting_share_invitation_route(
    request: Request,
    share_token: str,
    response: Response,
    workspace_id: Annotated[UUID, Query()],
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    recipient_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = PublicShareDbDependency,
) -> Response | ShareGrantResponse:
    settings = request.app.state.settings
    if db is None or settings.credential_encryption_key_file is None:
        raise ProblemDetail(status=404, code="invitation_not_found", title="Invitation not found")
    verified_address_hashes = await _verified_invitation_address_hashes(
        request,
        recipient_scope=recipient_scope,
    )
    recipient_proof = await _recipient_share_access_proof(
        request,
        recipient_scope=recipient_scope,
        owner_workspace_id=workspace_id,
    )
    accepted = await accept_share_invitation(
        db,
        workspace_id=workspace_id,
        user_id=principal.user_id,
        device_id=device.device_id,
        raw_token=share_token,
        verified_address_hashes=verified_address_hashes,
        encryption_key=settings.credential_encryption_key_file.read_bytes().strip(),
        recipient_user_active=recipient_proof.user_is_active,
    )
    if accepted is None:
        raise ProblemDetail(status=404, code="invitation_not_found", title="Invitation not found")
    grant, grant_raw_token = accepted
    if request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
        meeting = await db.get(Meeting, grant.meeting_id)
        if meeting is None:
            raise ProblemDetail(
                status=404, code="invitation_not_found", title="Invitation not found"
            )
        if grant.content_scope == "full_meeting" and not (grant.published_summary_id or getattr(grant, "_shared_publication_override", None)):
            await db.commit()
            return RedirectResponse(
                url=(f"/shared-meetings/{meeting.id}?workspace_id={workspace_id}"),
                status_code=303,
            )
        outcome_set = await _shared_summary_outcome(db, meeting=meeting, grant=grant)
        items = []
        if outcome_set is not None:
            items = (
                await db.scalars(
                    select(MeetingOutcomeItem)
                    .where(
                        MeetingOutcomeItem.workspace_id == workspace_id,
                        MeetingOutcomeItem.outcome_set_id == outcome_set.id,
                        MeetingOutcomeItem.state == "available",
                    )
                    .order_by(MeetingOutcomeItem.category, MeetingOutcomeItem.sequence)
                )
            ).all()
        projection = narrow_summary_projection(
            protocol=outcome_set.protocol_json if outcome_set else None,
            meeting_label=meeting.title or "Встреча",
            occurred_at=meeting.started_at or meeting.created_at,
            duration_seconds=meeting.duration_seconds,
            summary_sections=[
                {"category": item.category, "text": item.text or ""} for item in items
            ],
        )
        projection = (await load_shared_summary_projection(db, workspace_id=meeting.workspace_id, meeting=meeting, grant=grant)) or projection
        display_title, display_time, uploaded = await shared_meeting_display_metadata(
            db, meeting=meeting,
            published_projection=projection if grant.published_summary_id or getattr(grant, "_shared_publication_override", None) else None,
        )
        await db.commit()
        html_response = cabinet_html_response(
            render_shared_meeting_summary_page(
                meeting_title=display_title,
                occurred_at=display_time,
                time_is_upload=uploaded,
                duration_seconds=int(projection["duration_seconds"]),
                summary_sections=projection["summary_sections"],
                protocol=projection["protocol"],
                generator_version=outcome_set.generator_version if outcome_set else None,
                authenticated=True,
            )
        )
        _mark_share_secret_response(html_response)
        return html_response
    summary_received_url = None
    from twobrain_rec_server.db.models import MeetingShareInvitation
    from twobrain_rec_server.db.models.summary_sharing import SummaryRecipientDelivery
    invitation_id = await db.scalar(select(MeetingShareInvitation.id).where(
        MeetingShareInvitation.workspace_id == workspace_id,
        MeetingShareInvitation.token_hash == hash_share_token(share_token),
        MeetingShareInvitation.published_summary_id.is_not(None),
    ))
    if invitation_id:
        delivery_id = await db.scalar(select(SummaryRecipientDelivery.id).where(
            SummaryRecipientDelivery.workspace_id == workspace_id, SummaryRecipientDelivery.invitation_id == invitation_id))
        if delivery_id:
            summary_received_url = f"/api/v1/cabinet/summary-sharing/received/{delivery_id}?workspace_id={workspace_id}"
    await db.commit()
    _mark_share_secret_response(response)
    response = ShareGrantResponse(
        grant=grant_view(grant, display_name="Authenticated user"),
        share_url=summary_received_url or (f"/api/v1/cabinet/share/{grant_raw_token}?workspace_id={workspace_id}"),
    )
    return response


@router.get(
    "/cabinet/meetings/{meeting_id}/playback",
    operation_id="playCabinetMeetingAudio",
    dependencies=[PrincipalDependency, DeviceDependency],
    response_class=StreamingResponse,
    responses=PLAYBACK_RESPONSES,
)
async def play_cabinet_meeting_audio_route(
    meeting_id: UUID,
    range_header: Annotated[
        str | None,
        Header(
            alias="Range",
            description="Optional single RFC 9110 byte range, for example `bytes=0-1023`.",
        ),
    ] = None,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = DbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    if not decision.can_view_full_meeting:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    playback = await playback_artifact(
        db,
        storage=storage,
        meeting=meeting,
        access=decision,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        range_header=range_header,
    )
    await db.commit()
    return StreamingResponse(
        playback.body,
        media_type=playback.media_type,
        status_code=playback.status_code,
        headers=playback.headers,
    )


@router.get(
    "/cabinet/meetings/{meeting_id}/downloads/{artifact_class}",
    operation_id="downloadMeetingArtifact",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def download_meeting_artifact_route(
    meeting_id: UUID,
    artifact_class: ArtifactClass,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = DbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    if not decision.can_view_full_meeting and artifact_class != "summary":
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    result = await latest_processing_result(
        db, workspace_id=tenant_scope.workspace_id, meeting_id=meeting_id
    )
    download = await download_artifact(
        db,
        storage=storage,
        meeting=meeting,
        access=decision,
        artifact_class=artifact_class,
        result=result,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
    )
    await db.commit()
    headers = {
        "Content-Disposition": f'attachment; filename="{download.filename}"',
        "Content-Length": str(download.byte_length),
    }
    if not isinstance(download.body, bytes):
        return StreamingResponse(
            download.body,
            media_type=download.media_type,
            headers=headers,
        )
    return Response(
        content=download.body,
        media_type=download.media_type,
        headers=headers,
    )


@router.get(
    "/cabinet/shared-meetings/{meeting_id}/playback",
    operation_id="playSharedMeetingAudio",
    dependencies=[PrincipalDependency, DeviceDependency],
    response_class=StreamingResponse,
    responses=PLAYBACK_RESPONSES,
)
async def play_shared_meeting_audio_route(
    request: Request,
    meeting_id: UUID,
    workspace_id: Annotated[UUID, Query()],
    range_header: Annotated[
        str | None,
        Header(
            alias="Range",
            description="Optional single RFC 9110 byte range, for example `bytes=0-1023`.",
        ),
    ] = None,
    recipient_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = PublicShareDbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision, recipient_proof = await _authorized_shared_meeting(
        request,
        db,
        owner_workspace_id=workspace_id,
        meeting_id=meeting_id,
        principal=principal,
        recipient_scope=recipient_scope,
    )
    playback = await playback_artifact(
        db,
        storage=storage,
        meeting=meeting,
        access=decision,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        range_header=range_header,
        recipient_proof=recipient_proof,
    )
    await db.commit()
    return StreamingResponse(
        playback.body,
        media_type=playback.media_type,
        status_code=playback.status_code,
        headers=playback.headers,
    )


@router.get(
    "/cabinet/shared-meetings/{meeting_id}/downloads/{artifact_class}",
    operation_id="downloadSharedMeetingArtifact",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def download_shared_meeting_artifact_route(
    request: Request,
    meeting_id: UUID,
    artifact_class: ArtifactClass,
    workspace_id: Annotated[UUID, Query()],
    recipient_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = PublicShareDbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision, recipient_proof = await _authorized_shared_meeting(
        request,
        db,
        owner_workspace_id=workspace_id,
        meeting_id=meeting_id,
        principal=principal,
        recipient_scope=recipient_scope,
    )
    result = await latest_processing_result(db, workspace_id=workspace_id, meeting_id=meeting_id)
    download = await download_artifact(
        db,
        storage=storage,
        meeting=meeting,
        access=decision,
        artifact_class=artifact_class,
        result=result,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        recipient_proof=recipient_proof,
    )
    await db.commit()
    headers = {
        "Content-Disposition": f'attachment; filename="{download.filename}"',
        "Content-Length": str(download.byte_length),
    }
    if not isinstance(download.body, bytes):
        return StreamingResponse(
            download.body,
            media_type=download.media_type,
            headers=headers,
        )
    return Response(
        content=download.body,
        media_type=download.media_type,
        headers=headers,
    )


@router.get(
    "/cabinet/shared-meetings/{meeting_id}/content-exports",
    response_model=ContentExportCapabilityResponse,
    operation_id="getSharedMeetingContentExportCapabilities",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_shared_meeting_content_export_capabilities_route(
    request: Request,
    meeting_id: UUID,
    workspace_id: Annotated[UUID, Query()],
    recipient_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = PublicShareDbDependency,
) -> ContentExportCapabilityResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision, _recipient_proof = await _authorized_shared_meeting(
        request,
        db,
        owner_workspace_id=workspace_id,
        meeting_id=meeting_id,
        principal=principal,
        recipient_scope=recipient_scope,
    )
    result = await latest_processing_result(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
    )
    grant = await _shared_summary_grant(
        db,
        meeting=meeting,
        viewer_user_id=principal.user_id,
    )
    await _shared_summary_outcome(db, meeting=meeting, grant=grant)
    return await content_export_capabilities(
        db,
        meeting=meeting,
        access=decision,
        result=result,
        pinned_summary_revision=_shared_summary_pin(grant),
    )


@router.post(
    "/cabinet/shared-meetings/{meeting_id}/content-exports",
    operation_id="createSharedMeetingContentExport",
    response_class=Response,
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def create_shared_meeting_content_export_route(
    request: Request,
    meeting_id: UUID,
    workspace_id: Annotated[UUID, Query()],
    payload: ContentExportSelectionRequest,
    recipient_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = PublicShareDbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision, recipient_proof = await _authorized_shared_meeting(
        request,
        db,
        owner_workspace_id=workspace_id,
        meeting_id=meeting_id,
        principal=principal,
        recipient_scope=recipient_scope,
    )
    grant = await _shared_summary_grant(
        db,
        meeting=meeting,
        viewer_user_id=principal.user_id,
    )
    pinned_summary_revision = _shared_summary_pin(grant)
    if payload.content_scope in {"summary", "combined"}:
        await _shared_summary_outcome(db, meeting=meeting, grant=grant)
        pinned_summary_revision = _shared_summary_pin(grant)
        if pinned_summary_revision is None:
            raise ProblemDetail(
                status=409,
                code="summary_default_missing",
                title="Summary default is unavailable",
            )
        if payload.outcome_set_id != pinned_summary_revision[1]:
            raise ProblemDetail(
                status=409,
                code="summary_revision_stale",
                title="Summary revision is stale",
            )
    result = await latest_processing_result(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
    )
    generated = await create_content_export(
        db,
        meeting=meeting,
        access=decision,
        result=result,
        selection=ExportSelection(
            content_scope=payload.content_scope,
            format=payload.format,
            processing_result_id=payload.processing_result_id,
            outcome_set_id=payload.outcome_set_id,
            include_speaker_labels=payload.include_speaker_labels,
            include_timestamps=payload.include_timestamps,
            include_evidence=payload.include_evidence,
        ),
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        recipient_proof=recipient_proof,
        meeting_url=f"{str(request.app.state.settings.public_base_url or '').rstrip('/')}/shared-meetings/{meeting_id}?workspace_id={workspace_id}",
        pinned_summary_revision=pinned_summary_revision,
    )
    await db.commit()
    return Response(
        content=generated.body,
        media_type=generated.media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{generated.filename}"; '
                f"filename*=UTF-8''{generated.filename}"
            ),
            "Content-Length": str(generated.byte_length),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
        },
    )


@router.get(
    "/cabinet/meetings/{meeting_id}/content-exports",
    response_model=ContentExportCapabilityResponse,
    operation_id="getMeetingContentExportCapabilities",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_meeting_content_export_capabilities_route(
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> ContentExportCapabilityResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_content_export_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    result = await latest_processing_result(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
    )
    return await content_export_capabilities(db, meeting=meeting, access=decision, result=result)


@router.post(
    "/cabinet/meetings/{meeting_id}/content-exports",
    operation_id="createMeetingContentExport",
    response_class=Response,
    responses={
        200: {
            "description": "Revision-pinned content export",
            "content": {
                media_type: {"schema": {"type": "string", "format": "binary"}}
                for media_type in dict.fromkeys(
                    value.partition(";")[0] for value in MEDIA_TYPES.values()
                )
            },
        }
    },
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def create_meeting_content_export_route(
    request: Request,
    meeting_id: UUID,
    payload: ContentExportSelectionRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = DbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_content_export_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    if (
        decision.state != "deleted"
        and not decision.can_view_full_meeting
        and payload.content_scope != "summary"
    ):
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    result = await latest_processing_result(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
    )
    generated = await create_content_export(
        db,
        meeting=meeting,
        access=decision,
        result=result,
        selection=ExportSelection(
            content_scope=payload.content_scope,
            format=payload.format,
            processing_result_id=payload.processing_result_id,
            outcome_set_id=payload.outcome_set_id,
            include_speaker_labels=payload.include_speaker_labels,
            include_timestamps=payload.include_timestamps,
            include_evidence=payload.include_evidence,
        ),
        actor_user_id=principal.user_id,
        device_id=device.device_id,
        meeting_url=f"{str(request.app.state.settings.public_base_url or '').rstrip('/')}/meetings/{meeting_id}",
    )
    await db.commit()
    filename = generated.filename
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"{filename}\"; filename*=UTF-8''{filename}"
        ),
        "Content-Length": str(generated.byte_length),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Pragma": "no-cache",
    }
    return Response(content=generated.body, media_type=generated.media_type, headers=headers)


@router.post(
    "/cabinet/meetings/{meeting_id}/exports",
    response_model=ExportPackageResponse,
    status_code=202,
    operation_id="createMeetingExportPackage",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def create_meeting_export_package_route(
    meeting_id: UUID,
    payload: CreateExportPackageRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = DbDependency,
) -> ExportPackageResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    if not decision.can_view_full_meeting and any(
        artifact != "summary" for artifact in payload.artifact_classes
    ):
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    result = await latest_processing_result(
        db, workspace_id=tenant_scope.workspace_id, meeting_id=meeting_id
    )
    response = await create_export_package(
        db,
        meeting=meeting,
        access=decision,
        requested_artifacts=payload.artifact_classes,
        result=result,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
    )
    await db.commit()
    return response


@router.get(
    "/cabinet/meetings/{meeting_id}/exports/{export_id}/download",
    operation_id="downloadMeetingExportPackage",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def download_meeting_export_package_route(
    meeting_id: UUID,
    export_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = DbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    download = await export_package_bytes(
        db,
        meeting=meeting,
        access=decision,
        export_id=export_id,
        actor_user_id=principal.user_id,
        device_id=device.device_id,
    )
    await db.commit()
    return Response(
        content=download.body,
        media_type=download.media_type,
        headers={"Content-Disposition": f'attachment; filename="{download.filename}"'},
    )


@router.post(
    "/internal/retention/run",
    response_model=RetentionRunResponse,
    status_code=202,
    operation_id="runRetentionScan",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def run_retention_scan_route(
    request: Request,
    payload: RetentionRunRequest | None = None,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = DbDependency,
) -> RetentionRunResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    await load_admin_workspace_context(db, tenant_scope=tenant_scope, principal=principal)
    retention_payload = payload or RetentionRunRequest()
    response = await run_retention_scan(
        db,
        settings=request.app.state.settings,
        workspace_id=tenant_scope.workspace_id,
        limit=retention_payload.limit,
        dry_run=retention_payload.dry_run,
        storage=storage,
        temporal_client=getattr(request.app.state, "temporal_client", None),
    )
    await db.commit()
    return response


@router.get(
    "/desktop/local-purge-tasks",
    response_model=LocalPurgeTaskList,
    operation_id="listDesktopLocalPurgeTasks",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def list_desktop_local_purge_tasks_route(
    tenant_scope: TenantScope = TenantDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = DbDependency,
) -> LocalPurgeTaskList:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    tasks = await list_local_purge_tasks(
        db,
        workspace_id=tenant_scope.workspace_id,
        device_id=device.device_id,
    )
    return LocalPurgeTaskList(tasks=tasks)


@router.post(
    "/desktop/local-purge-tasks/{task_id}/ack",
    response_model=LocalPurgeTask,
    operation_id="acknowledgeDesktopLocalPurgeTask",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def acknowledge_desktop_local_purge_task_route(
    task_id: UUID,
    payload: LocalPurgeAckRequest,
    tenant_scope: TenantScope = TenantDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = DbDependency,
) -> LocalPurgeTask:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    task = await acknowledge_local_purge_task(
        db,
        workspace_id=tenant_scope.workspace_id,
        device_id=device.device_id,
        task_id=task_id,
        payload=payload,
    )
    await db.commit()
    return task


    # The candidate and its retryable dispatch are already durable. Return the
    # accepted async request so the client can keep polling the authoritative
    # summary state instead of showing a false transport failure.






















































async def _authorized_meeting(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    viewer_user_id: UUID,
    recipient_proof: ShareRecipientAccessProof | None = None,
):
    meeting = await db.scalar(
        select(Meeting).where(
            Meeting.workspace_id == workspace_id,
            Meeting.id == meeting_id,
        )
    )
    if meeting is None:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    decision = await decide_meeting_access(
        db,
        meeting,
        workspace_id=workspace_id,
        viewer_user_id=viewer_user_id,
        recipient_proof=recipient_proof,
    )
    if not decision.can_view:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return meeting, decision


async def _authorized_shared_meeting(
    request: Request,
    db: AsyncSession,
    *,
    owner_workspace_id: UUID,
    meeting_id: UUID,
    principal: AuthenticatedPrincipal,
    recipient_scope: TenantScope,
):
    recipient_proof = await _recipient_share_access_proof(
        request,
        recipient_scope=recipient_scope,
        owner_workspace_id=owner_workspace_id,
    )
    meeting, decision = await _authorized_meeting(
        db,
        workspace_id=owner_workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
        recipient_proof=recipient_proof,
    )
    if not decision.can_view_full_meeting:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return meeting, decision, recipient_proof


async def _shared_summary_outcome(
    db: AsyncSession,
    *,
    meeting: Meeting,
    grant: MeetingShareGrant | None = None,
) -> MeetingOutcomeSet | None:
    """Read the grant's immutable summary pin; backfill one old grant once."""

    if grant is not None and (grant.published_summary_id or getattr(grant, "_shared_publication_override", None)):
        await load_shared_summary_projection(db, workspace_id=meeting.workspace_id, meeting=meeting, grant=grant)
        return None
    pin = _shared_summary_pin(grant)
    if pin is not None:
        template_key, pinned_id = pin
        outcome = await load_pinned_egress_outcome(
            db,
            meeting=meeting,
            template_key=template_key,
            outcome_set_id=pinned_id,
        )
        if outcome is None:
            raise ProblemDetail(
                status=409,
                code="summary_default_missing",
                title="Summary default is unavailable",
            )
        return outcome
    slot = await load_meeting_default_slot(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
    )
    outcome = await load_egress_default_outcome(db, meeting=meeting, slot=slot)
    return outcome


def _shared_summary_pin(grant: MeetingShareGrant | None) -> tuple[str, UUID] | None:
    if grant is None or not isinstance(grant.metadata_json, dict):
        return None
    pin = grant.metadata_json.get("summary_revision")
    if not isinstance(pin, dict) or not isinstance(pin.get("template_key"), str):
        return None
    try:
        return pin["template_key"], UUID(str(pin.get("outcome_set_id")))
    except (TypeError, ValueError):
        return None


async def _shared_summary_grant(
    db: AsyncSession,
    *,
    meeting: Meeting,
    viewer_user_id: UUID,
) -> MeetingShareGrant | None:
    grant = await db.scalar(
        select(MeetingShareGrant).where(
            MeetingShareGrant.workspace_id == meeting.workspace_id,
            MeetingShareGrant.meeting_id == meeting.id,
            MeetingShareGrant.grantee_user_id == viewer_user_id,
            MeetingShareGrant.audience_type == "user",
            MeetingShareGrant.status == "active",
        )
    )
    if grant is not None:
        return grant
    return await db.scalar(
        select(MeetingShareGrant).where(
            MeetingShareGrant.workspace_id == meeting.workspace_id,
            MeetingShareGrant.meeting_id == meeting.id,
            MeetingShareGrant.audience_type == "workspace",
            MeetingShareGrant.audience_id == meeting.workspace_id,
            MeetingShareGrant.status == "active",
        )
    )


async def _authorized_content_export_meeting(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    viewer_user_id: UUID,
    recipient_proof: ShareRecipientAccessProof | None = None,
):
    meeting = await db.scalar(
        select(Meeting).where(
            Meeting.workspace_id == workspace_id,
            Meeting.id == meeting_id,
        )
    )
    if meeting is None:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    decision = await decide_meeting_access(
        db,
        meeting,
        workspace_id=workspace_id,
        viewer_user_id=viewer_user_id,
        recipient_proof=recipient_proof,
    )
    if decision.state == "deleted":
        await _authorized_lifecycle_meeting(
            db,
            workspace_id=workspace_id,
            meeting_id=meeting_id,
            viewer_user_id=viewer_user_id,
        )
        return meeting, decision
    if not decision.can_view:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return meeting, decision




def _ensure_lifecycle_manager(decision) -> None:
    if decision.state != "owner" and decision.role not in {"owner", "admin"}:
        raise ProblemDetail(
            status=403, code="deletion_forbidden", title="Deletion is not available"
        )

# Discussion operations share a transaction/fence in owner and shared surfaces.



async def comment_context(
    request: Request,
    meeting_id: UUID,
    workspace_id: UUID | None = None,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
):
    factory = getattr(request.app.state, "db_sessionmaker", None)
    if factory is None:
        raise ProblemDetail(
            status=503,
            code="cabinet_store_unavailable",
            title="Cabinet store unavailable",
        )
    owner_workspace = workspace_id or tenant_scope.workspace_id
    proof = None
    if owner_workspace != tenant_scope.workspace_id:
        proof = await _recipient_share_access_proof(
            request, recipient_scope=tenant_scope, owner_workspace_id=owner_workspace
        )
    async with factory() as session:
        await apply_tenant_context(
            session,
            TenantDatabaseContext(
                organization_id=tenant_scope.organization_id,
                workspace_id=owner_workspace,
                user_id=principal.user_id,
                context_kind="request",
            ),
        )
        meeting = await lock_meeting_fence(
            session, workspace_id=owner_workspace, meeting_id=meeting_id
        )
        if meeting is None:
            discussion.problem(404, "meeting_not_found")
        decision = await decide_meeting_access(
            session,
            meeting,
            workspace_id=owner_workspace,
            viewer_user_id=principal.user_id,
            recipient_proof=proof,
        )
        if not decision.can_view or not decision.can_view_full_meeting:
            discussion.problem(404, "meeting_not_found")
        async with discussion.comment_reader_context(session, meeting, decision, principal.user_id):
            yield session, meeting, decision, principal.user_id


CommentContext = Depends(comment_context)


@router.get("/cabinet/meetings/{meeting_id}/comments")
async def list_meeting_comments(
    source_segment_ids: Annotated[list[UUID] | None, Query(max_length=100)] = None,
    status: Literal["open", "resolved", "all"] = "open",
    author_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    context=CommentContext,
):
    db, meeting, decision, user = context
    media = await discussion.current_media(db, meeting)
    page = await discussion.list_comments(
        db,
        meeting.id,
        media.id,
        decision,
        user,
        status=status,
        author_id=author_id,
        source_segment_ids=source_segment_ids,
        limit=limit,
        cursor=cursor,
    )
    return JSONResponse(page, headers={"Cache-Control": "no-store"})


@router.get("/cabinet/meetings/{meeting_id}/comment-mention-candidates")
async def meeting_comment_mentions(
    q: Annotated[str, Query(max_length=100)] = "", context=CommentContext
):
    db, meeting, decision, user = context
    discussion.require_write(decision)
    return JSONResponse(
        await discussion.mention_candidates(db, meeting, q),
        headers={"Cache-Control": "no-store"},
    )


@router.get("/cabinet/meetings/{meeting_id}/comments/{comment_id}")
async def get_meeting_comment(comment_id: UUID, context=CommentContext):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    target = row if row.parent_id else None
    if row.parent_id:
        row = await discussion.find_comment(db, meeting, row.parent_id)
    result = await discussion.comment_view(db, row, decision, user, with_replies=True)
    if target is not None and not any(reply["id"] == str(target.id) for reply in result["replies"]):
        # Keep a bounded first page and the explicitly linked reply. Resume
        # before the displaced reply so following pages never lose siblings.
        result["replies"] = result["replies"][:49]
        last = result["replies"][-1]
        result["next_reply_cursor"] = f"{last['created_at']}|{last['id']}"
        result["replies"].append(await discussion.comment_view(db, target, decision, user))
    return JSONResponse(
        result,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/cabinet/meetings/{meeting_id}/comments/{comment_id}/replies")
async def list_meeting_comment_replies(
    comment_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    context=CommentContext,
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    if row.parent_id:
        discussion.problem(422, "comment_root_required")
    return JSONResponse(
        await discussion.list_comments(
            db,
            meeting.id,
            row.media_revision_id,
            decision,
            user,
            parent_id=row.id,
            limit=limit,
            cursor=cursor,
        ),
        headers={"Cache-Control": "no-store"},
    )


@router.post(
    "/cabinet/meetings/{meeting_id}/comments",
    dependencies=[WebCSRFDependency],
    status_code=201,
)
async def create_meeting_comment(
    payload: discussion.CreateComment, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.create_comment(db, meeting, decision, user, payload)
    result = await discussion.comment_view(db, row, decision, user, with_replies=True)
    await db.commit()
    return JSONResponse(result, status_code=201, headers={"Cache-Control": "no-store"})


@router.post(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}/replies",
    dependencies=[WebCSRFDependency],
    status_code=201,
)
async def reply_meeting_comment(
    comment_id: UUID, payload: discussion.ReplyComment, context=CommentContext
):
    db, meeting, decision, user = context
    parent = await discussion.find_comment(db, meeting, comment_id)
    row = await discussion.create_comment(
        db, meeting, decision, user, payload, parent=parent
    )
    result = await discussion.comment_view(db, row, decision, user)
    await db.commit()
    return JSONResponse(result, status_code=201, headers={"Cache-Control": "no-store"})


@router.patch(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}",
    dependencies=[WebCSRFDependency],
)
async def edit_meeting_comment(
    comment_id: UUID, payload: discussion.EditComment, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    await discussion.edit_comment(db, meeting, decision, user, row, payload)
    result = await discussion.comment_view(
        db, row, decision, user, with_replies=row.parent_id is None
    )
    await db.commit()
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.delete(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}",
    dependencies=[WebCSRFDependency],
    status_code=204,
)
async def delete_meeting_comment(
    comment_id: UUID, payload: discussion.VersionInput, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    await discussion.delete_comment(
        db, meeting, decision, user, row, payload.expected_version
    )
    await db.commit()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.put(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}/resolution",
    dependencies=[WebCSRFDependency],
)
async def resolve_meeting_comment(
    comment_id: UUID, payload: discussion.ResolutionInput, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    await discussion.resolve_comment(db, decision, user, row, payload)
    result = await discussion.comment_view(db, row, decision, user, with_replies=True)
    await db.commit()
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.put(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}/reaction",
    dependencies=[WebCSRFDependency],
)
async def react_meeting_comment(
    comment_id: UUID, payload: discussion.ReactionInput, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    await discussion.react(db, decision, user, row, payload)
    result = await discussion.comment_view(
        db, row, decision, user, with_replies=row.parent_id is None
    )
    await db.commit()
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


class CommentGrantPermissions(BaseModel):
    expected_version: Annotated[int | None, Field(ge=1)] = None
    model_config = ConfigDict(extra="forbid")
    can_comment: bool
    can_edit: bool
    content_scope: Literal["summary_only", "full_meeting"] | None = None


@router.patch(
    "/cabinet/meetings/{meeting_id}/shares/{grant_id}/permissions",
    dependencies=[WebCSRFDependency],
)
async def update_comment_grant_permissions(
    grant_id: UUID,
    payload: CommentGrantPermissions,
    context=CommentContext,
    device: DeviceContext = DeviceDependency,
):
    from twobrain_rec_server.cabinet.access import validate_comment_grant
    from twobrain_rec_server.cabinet.egress import record_egress_audit_event

    db, meeting, decision, user = context
    if not (decision.state == "owner" or decision.can_edit):
        discussion.problem(403, "comment_permission_forbidden")
    grant = await db.scalar(
        select(MeetingShareGrant)
        .where(
            MeetingShareGrant.id == grant_id,
            MeetingShareGrant.meeting_id == meeting.id,
            MeetingShareGrant.workspace_id == meeting.workspace_id,
            MeetingShareGrant.status == "active",
        )
        .with_for_update()
    )
    if grant is None:
        discussion.problem(404, "share_not_found")
    if payload.expected_version is not None and grant.publication_version != payload.expected_version:
        discussion.problem(409, "summary_link_changed")
    if grant.audience_type == "link":
        discussion.problem(422, "invalid_comment_permission")
    # An explicit role change includes granting the full meeting; a legacy
    # request cannot reach this endpoint without owner/editor authority.
    scope = payload.content_scope or (
        "full_meeting" if payload.can_comment or payload.can_edit else grant.content_scope
    )
    validate_comment_grant(
        decision,
        content_scope=scope,
        can_comment=payload.can_comment,
        can_edit=payload.can_edit,
    )
    grant.content_scope = scope
    if scope == "summary_only":
        grant.can_download = grant.can_export = False
    grant.publication_version += 1
    grant.can_comment = payload.can_comment
    grant.can_edit = payload.can_edit
    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=user,
        device_id=device.device_id,
        event_type="share_updated",
        outcome="allowed",
        policy_reason="comment_permissions_updated",
        metadata={"share_grant_id": str(grant.id)},
    )
    await db.commit()
    return JSONResponse(
        grant_view(grant, display_name="Участник").model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


@router.post(
    "/desktop/meetings/{meeting_id}/local-purge-task",
    response_model=LocalPurgeTask,
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def ensure_desktop_local_purge_task_route(
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = DbDependency,
):
    if db is None:
        raise ProblemDetail(status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable")
    task = await ensure_local_purge_task(
        db, workspace_id=tenant_scope.workspace_id, meeting_id=meeting_id,
        user_id=tenant_scope.user_id, device_id=device.device_id,
    )
    await db.commit()
    return task


@router.get("/cabinet/public-shares/{share_token}/playback",
            response_class=StreamingResponse, responses=PLAYBACK_RESPONSES)
async def play_public_meeting_audio(request: Request, share_token: str,
    workspace_id: Annotated[UUID, Query()], media_version: Annotated[str, Query(pattern=r"^[0-9a-f]{24}$")],
    range_header: Annotated[str | None, Header(alias="Range")] = None,
    storage: object = StorageDependency, db: AsyncSession | None = PublicShareDbDependency):
    from twobrain_rec_server.cabinet.public_sharing import public_access, resolve_public_share
    meeting, grant, proof = await resolve_public_share(db, settings=request.app.state.settings,
                                                     workspace_id=workspace_id, token=share_token)
    if grant.content_scope != "full_meeting":
        raise ProblemDetail(status=404, code="share_not_found", title="Share not found")
    artifact = await playback_artifact(db, storage=storage, meeting=meeting, access=public_access(),
          actor_user_id=None, device_id=None, range_header=range_header,
          public_proof=proof, media_version=media_version)
    await db.commit()
    response = StreamingResponse(artifact.body, media_type=artifact.media_type,
                                 status_code=artifact.status_code, headers=artifact.headers)
    _mark_share_secret_response(response)
    return response


@router.get("/cabinet/public-shares/{share_token}/continue")
async def continue_public_meeting(request: Request, share_token: str,
    workspace_id: Annotated[UUID, Query()], action: Literal["sign-in", "sign-up"] = "sign-in",
    tab: Literal["outcomes", "recording"] = "outcomes",
    position_ms: Annotated[int | None, Query(ge=0,le=86400000)] = None,
    media_version: Annotated[str | None, Query(pattern=r"^[0-9a-f]{24}$")] = None,
    db: AsyncSession | None = PublicShareDbDependency):
    from urllib.parse import urlencode

    from twobrain_rec_server.cabinet.public_sharing import (
        CONTINUATION_COOKIE,
        resolve_public_share,
        share_fragment,
    )
    from twobrain_rec_server.cabinet.summary_sharing import encryption_key, seal
    await resolve_public_share(db, settings=request.app.state.settings, workspace_id=workspace_id, token=share_token)
    if position_ms is not None and tab != "recording":
        raise ProblemDetail(status=422, code="invalid_share_position", title="Некорректная позиция записи")
    query = {"workspace_id":str(workspace_id)}
    if media_version:
        query["media_version"] = media_version
    target = f"/api/v1/cabinet/public-shares/{share_token}?"+urlencode(query)
    if tab != "outcomes" or position_ms is not None:
        target += share_fragment(tab, position_ms if media_version else None)
    cookie = seal(target, encryption_key(request.app.state.settings))
    destination = "/sign-up" if action == "sign-up" else "/login"
    response = RedirectResponse(destination+"?"+urlencode({"next":"/shared-meeting/continue"}),status_code=303)
    response.set_cookie(CONTINUATION_COOKIE, cookie, max_age=600, httponly=True, samesite="lax", secure=auth_session_cookie_secure(request))
    _mark_share_secret_response(response)
    return response
