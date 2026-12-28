from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import APIRouter, Header, Request, status
from fastapi.responses import (
    Response,
)
from sqlalchemy import nullslast, select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.cabinet import (
    DbDependency,
    DeviceDependency,
    PrincipalDependency,
    TenantDependency,
    WebCSRFDependency,
    _authorized_meeting,
)
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.api.schemas import (
    CreateSummaryCandidateRequest,
    CreateSummaryTemplateRequest,
    EnsureSummaryTypeRequest,
    OutcomeItemView,
    OutcomeSourceReferenceView,
    RefreshSummaryTypeRequest,
    SummaryCandidateListResponse,
    SummaryCandidateNextAction,
    SummaryCandidateProvenance,
    SummaryCandidateReasonCode,
    SummaryCandidateResponse,
    SummaryCopyCapabilityV1,
    SummaryStateEventV1,
    SummaryTemplateListResponse,
    SummaryTemplateView,
    SummaryTypeAttemptStateV1,
    SummaryTypeCatalogEntryV1,
    SummaryTypeCatalogResponse,
    SummaryTypeProvenanceV1,
    SummaryTypeReadResponse,
    UpdateDefaultSummaryTemplateRequest,
    UpdateSummaryTemplateRequest,
)
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.cabinet.egress import (
    current_outcome_set,
)
from twobrain_rec_server.cabinet.speakers import candidate_speaker_attribution_is_current
from twobrain_rec_server.db.models import (
    MediaRevision,
    Meeting,
    MeetingOutcomeGenerationAttempt,
    MeetingOutcomeItem,
    MeetingOutcomeSet,
    MeetingSummarySlot,
    ProcessingResult,
    SummaryTemplate,
    Workspace,
    WorkspaceMembership,
)
from twobrain_rec_server.domain.languages import (
    current_ui_locale,
    locale_to_lang,
    normalize_summary_output_language,
)
from twobrain_rec_server.i18n import t
from twobrain_rec_server.outcomes.ai_service import (
    _RETRYABLE_CANDIDATE_FAILURES,
    OutcomeGenerationTerminalError,
    create_summary_candidate,
    summary_workflow_payload,
)
from twobrain_rec_server.outcomes.dispatch import (
    ensure_dispatch_intent,
    finalize_dispatch_for_candidate,
    reconcile_dispatch_intent,
)
from twobrain_rec_server.outcomes.progress import latest_summary_attempt
from twobrain_rec_server.outcomes.service import (
    load_outcome_items,
)
from twobrain_rec_server.outcomes.templates import (
    BUILT_IN_BY_KEY,
    BUILT_IN_TEMPLATES,
    built_in_template_for_version,
    localized_template_name,
    localized_template_purpose,
)
from twobrain_rec_server.processing.fences import (
    lock_meeting_fence,
    meeting_is_deleted_or_deleting,
    normalize_db_timestamp,
)
from twobrain_rec_server.processing.store import (
    latest_media_revision_for_meeting,
)
from twobrain_rec_server.processing.store import (
    latest_processing_result as latest_operational_processing_result,
)
from twobrain_rec_server.workflows.temporal_client import (
    connect_temporal_client,
    get_app_temporal_client,
)

router = APIRouter(prefix="/api/v1", tags=["cabinet"])

SUMMARY_TYPE_CATALOG_VERSION = "graf-summary-types-v1"


SUMMARY_TYPE_LOCALE = "ru-RU"


async def _authorized_full_meeting(db: AsyncSession, **lookup):
    """Summary types expose any format with transcript references, not just the shared one."""
    meeting, decision = await _authorized_meeting(db, **lookup)
    if not decision.can_view_full_meeting:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return meeting, decision


@router.get(
    "/cabinet/meetings/{meeting_id}/summary-types",
    response_model=SummaryTypeCatalogResponse,
    operation_id="listMeetingSummaryTypes",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def list_meeting_summary_types_route(
    meeting_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTypeCatalogResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, _decision = await _authorized_full_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    return SummaryTypeCatalogResponse(
        catalog_version=SUMMARY_TYPE_CATALOG_VERSION,
        resolved_locale=current_ui_locale(),
        entries=await _summary_type_catalog_entries(
            db,
            meeting=meeting,
            viewer_user_id=principal.user_id,
        ),
    )


@router.get(
    "/cabinet/meetings/{meeting_id}/summaries/{template_key}",
    response_model=SummaryTypeReadResponse,
    operation_id="getMeetingSummaryType",
    dependencies=[PrincipalDependency, DeviceDependency],
    responses={304: {"description": "Summary state is current"}},
)
async def get_meeting_summary_type_route(
    response: Response,
    meeting_id: UUID,
    template_key: str,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTypeReadResponse | Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, _decision = await _authorized_full_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    payload = await _summary_type_read_response(
        db,
        meeting=meeting,
        viewer_user_id=principal.user_id,
        template_key=template_key,
    )
    headers = _summary_type_response_headers(
        meeting_id=meeting_id,
        template_key=template_key,
        state_version=payload.state_version,
    )
    if _summary_etag_matches(if_none_match, headers["ETag"]):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    response.headers.update(headers)
    return payload


@router.post(
    "/cabinet/meetings/{meeting_id}/summaries/{template_key}/ensure",
    response_model=SummaryTypeReadResponse,
    status_code=202,
    operation_id="ensureMeetingSummaryType",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def ensure_meeting_summary_type_route(
    request: Request,
    response: Response,
    meeting_id: UUID,
    template_key: str,
    payload: EnsureSummaryTypeRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTypeReadResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_full_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    entry = await _summary_type_entry(
        db,
        meeting=meeting,
        viewer_user_id=principal.user_id,
        template_key=template_key,
    )
    if entry is None:
        raise ProblemDetail(
            status=404, code="summary_type_not_found", title="Summary type not found"
        )
    if entry.availability_state != "available":
        raise ProblemDetail(
            status=409,
            code="summary_type_unavailable",
            title="This summary type is no longer available",
        )
    recent_attempts = (
        await db.scalars(
            select(MeetingOutcomeGenerationAttempt)
            .where(
                MeetingOutcomeGenerationAttempt.workspace_id == tenant_scope.workspace_id,
                MeetingOutcomeGenerationAttempt.meeting_id == meeting_id,
            )
            .order_by(MeetingOutcomeGenerationAttempt.created_at.desc())
            .limit(64)
        )
    ).all()
    keyed_attempt = next(
        (
            attempt
            for attempt in recent_attempts
            if (attempt.metadata_json or {}).get("summary_ensure_idempotency_key")
            == payload.idempotency_key
        ),
        None,
    )
    if keyed_attempt is not None and keyed_attempt.template_key != template_key:
        raise ProblemDetail(
            status=409,
            code="summary_revision_conflict",
            title="The idempotency key is already bound to another summary type",
        )
    if keyed_attempt is not None:
        return await _summary_type_read_response(
            db,
            meeting=meeting,
            viewer_user_id=principal.user_id,
            template_key=template_key,
        )
    if entry.result_state == "ready":
        # A saved slot is the read fence. Selecting it again never dispatches
        # inference or refreshes content.
        return await _summary_type_read_response(
            db,
            meeting=meeting,
            viewer_user_id=principal.user_id,
            template_key=template_key,
        )
    if meeting.created_by_user_id != principal.user_id or decision.state != "owner":
        raise ProblemDetail(
            status=403,
            code="summary_generation_blocked",
            title="Summary generation is not available",
        )
    if entry.source_state != "current":
        raise ProblemDetail(
            status=409,
            code=(
                "summary_source_not_ready"
                if entry.source_state == "not_ready"
                else "transcript_generation_failed"
                if entry.source_state == "transcript_failed"
                else "summary_source_empty"
                if entry.source_state == "empty"
                else "summary_type_unavailable"
            ),
            title="Summary source is not ready",
        )
    settings = request.app.state.settings
    if not settings.outcome_generation_enabled:
        raise ProblemDetail(
            status=503,
            code="summary_dependency_unavailable",
            title="Summary generation is temporarily unavailable",
        )
    template_id = None
    if entry.catalog_group == "personal":
        template = await db.scalar(
            select(SummaryTemplate).where(
                SummaryTemplate.workspace_id == tenant_scope.workspace_id,
                SummaryTemplate.owner_user_id == principal.user_id,
                SummaryTemplate.template_key == template_key,
                SummaryTemplate.version == entry.template_version,
                SummaryTemplate.status == "active",
            )
        )
        if template is None:
            raise ProblemDetail(
                status=409,
                code="summary_type_unavailable",
                title="This summary type is no longer available",
            )
        template_id = template.id
    slot = await _summary_slot_for_type(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting.id,
        template_key=template_key,
    )
    expected_current = slot.current_outcome_set_id if slot is not None else None
    try:
        attempt = await create_summary_candidate(
            db,
            workspace_id=tenant_scope.workspace_id,
            meeting_id=meeting.id,
            requested_by_user_id=principal.user_id,
            template_key=template_key,
            template_id=template_id,
            template_version=entry.template_version,
            expected_current_outcome_set_id=expected_current,
            output_language_override=payload.output_language,
        )
    except OutcomeGenerationTerminalError as exc:
        _raise_summary_problem(exc)
    attempt.metadata_json = {
        **(attempt.metadata_json or {}),
        "summary_ensure_idempotency_key": payload.idempotency_key,
    }
    await _dispatch_summary_type_attempt(
        request,
        db,
        meeting=meeting,
        attempt=attempt,
        settings=settings,
    )
    result = await _summary_type_read_response(
        db,
        meeting=meeting,
        viewer_user_id=principal.user_id,
        template_key=template_key,
    )
    response.headers.update(
        _summary_type_response_headers(
            meeting_id=meeting_id,
            template_key=template_key,
            state_version=result.state_version,
        )
    )
    return result


@router.post(
    "/cabinet/meetings/{meeting_id}/summaries/{template_key}/refresh",
    response_model=SummaryTypeReadResponse,
    status_code=202,
    operation_id="refreshMeetingSummaryType",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def refresh_meeting_summary_type_route(
    request: Request,
    response: Response,
    meeting_id: UUID,
    template_key: str,
    payload: RefreshSummaryTypeRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTypeReadResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    meeting, decision = await _authorized_full_meeting(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
    )
    entry = await _summary_type_entry(
        db,
        meeting=meeting,
        viewer_user_id=principal.user_id,
        template_key=template_key,
    )
    if entry is None:
        raise ProblemDetail(
            status=404, code="summary_type_not_found", title="Summary type not found"
        )
    if entry.availability_state != "available":
        raise ProblemDetail(
            status=409,
            code="summary_type_retired",
            title="This summary type is no longer available",
        )

    matching_attempt: MeetingOutcomeGenerationAttempt | None = None
    attempts = (
        await db.scalars(
            select(MeetingOutcomeGenerationAttempt).where(
                MeetingOutcomeGenerationAttempt.workspace_id == tenant_scope.workspace_id,
                MeetingOutcomeGenerationAttempt.meeting_id == meeting_id,
            )
        )
    ).all()
    for attempt in attempts:
        metadata = attempt.metadata_json or {}
        key = metadata.get("summary_refresh_idempotency_key") or metadata.get(
            "summary_ensure_idempotency_key"
        )
        if key != payload.idempotency_key:
            continue
        if attempt.template_key != template_key:
            raise ProblemDetail(
                status=409,
                code="summary_revision_conflict",
                title="The idempotency key is already bound to another summary type",
            )
        matching_attempt = attempt
        break
    if matching_attempt is not None:
        result = await _summary_type_read_response(
            db,
            meeting=meeting,
            viewer_user_id=principal.user_id,
            template_key=template_key,
        )
        response.headers.update(
            _summary_type_response_headers(
                meeting_id=meeting_id,
                template_key=template_key,
                state_version=result.state_version,
            )
        )
        return result

    if meeting.created_by_user_id != principal.user_id or decision.state != "owner":
        raise ProblemDetail(
            status=403,
            code="summary_generation_blocked",
            title="Summary generation is not available",
        )
    has_current_summary = (
        entry.result_state == "ready" and entry.current_outcome_set_id is not None
    )
    if entry.result_state not in {"ready", "absent"}:
        raise ProblemDetail(
            status=409,
            code="summary_current_revision_missing",
            title="There are no saved summaries to refresh",
        )
    if has_current_summary and payload.expected_current_outcome_set_id != entry.current_outcome_set_id:
        raise ProblemDetail(
            status=409,
            code="summary_revision_conflict",
            title="The saved summary changed; refresh the page and try again",
        )
    if not has_current_summary and payload.expected_current_outcome_set_id is not None:
        raise ProblemDetail(
            status=409,
            code="summary_revision_conflict",
            title="The saved summary changed; refresh the page and try again",
        )
    if entry.generation_state in {"preparing", "updating", "blocked", "deferred", "ambiguous"}:
        raise ProblemDetail(
            status=409,
            code="summary_generation_in_progress",
            title="This summary type is already being updated",
        )
    if entry.source_state in {"not_ready", "transcript_failed", "empty"}:
        raise ProblemDetail(
            status=409,
            code=(
                "summary_source_not_ready"
                if entry.source_state == "not_ready"
                else "summary_source_empty"
                if entry.source_state == "empty"
                else "transcript_generation_failed"
            ),
            title="The transcript is not ready for a new summary",
        )
    if payload.template_version != entry.template_version:
        raise ProblemDetail(
            status=409,
            code="summary_type_unavailable",
            title="The selected summary format has changed",
        )
    template_id = None
    if entry.catalog_group == "personal":
        template = await db.scalar(
            select(SummaryTemplate).where(
                SummaryTemplate.workspace_id == tenant_scope.workspace_id,
                SummaryTemplate.owner_user_id == principal.user_id,
                SummaryTemplate.template_key == template_key,
                SummaryTemplate.version == entry.template_version,
                SummaryTemplate.status == "active",
            )
        )
        if template is None:
            raise ProblemDetail(
                status=409,
                code="summary_type_unavailable",
                title="The selected summary format has changed",
            )
        template_id = template.id
    if payload.template_id != template_id:
        raise ProblemDetail(
            status=409,
            code="summary_type_unavailable",
            title="The selected summary format has changed",
        )
    settings = request.app.state.settings
    if not settings.outcome_generation_enabled:
        raise ProblemDetail(
            status=503,
            code="summary_dependency_unavailable",
            title="Summary generation is temporarily unavailable",
        )
    raw_refresh_language = payload.output_language or (
        payload.generation_options.get("output_language")
        if isinstance(payload.generation_options.get("output_language"), str)
        else None
    )
    refresh_output_language = (
        normalize_summary_output_language(raw_refresh_language, allow_auto=True)
        if raw_refresh_language
        else None
    )
    try:
        attempt = await create_summary_candidate(
            db,
            workspace_id=tenant_scope.workspace_id,
            meeting_id=meeting_id,
            requested_by_user_id=principal.user_id,
            template_key=template_key,
            template_id=template_id,
            template_version=payload.template_version,
            expected_current_outcome_set_id=(
                payload.expected_current_outcome_set_id if has_current_summary else None
            ),
            request_intent="manual_refresh",
            request_intent_id=uuid5(
                NAMESPACE_URL,
                f"graf:summary-refresh:{tenant_scope.workspace_id}:{meeting_id}:{template_key}:{payload.idempotency_key}",
            ),
            output_language_override=refresh_output_language,
        )
    except OutcomeGenerationTerminalError as exc:
        _raise_summary_problem(exc)
    attempt.metadata_json = {
        **(attempt.metadata_json or {}),
        "summary_refresh_idempotency_key": payload.idempotency_key,
        "summary_refresh_generation_options": payload.generation_options,
    }
    await _dispatch_summary_type_attempt(
        request,
        db,
        meeting=meeting,
        attempt=attempt,
        settings=settings,
    )
    result = await _summary_type_read_response(
        db,
        meeting=meeting,
        viewer_user_id=principal.user_id,
        template_key=template_key,
    )
    response.headers.update(
        _summary_type_response_headers(
            meeting_id=meeting_id,
            template_key=template_key,
            state_version=result.state_version,
        )
    )
    return result


@router.get(
    "/cabinet/summary-templates",
    response_model=SummaryTemplateListResponse,
    operation_id="listSummaryTemplates",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def list_summary_templates_route(
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTemplateListResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    personal = (
        await db.scalars(
            select(SummaryTemplate)
            .where(
                SummaryTemplate.workspace_id == tenant_scope.workspace_id,
                SummaryTemplate.owner_user_id == principal.user_id,
                SummaryTemplate.status == "active",
            )
            .order_by(SummaryTemplate.updated_at.desc())
            .limit(100)
        )
    ).all()
    workspace = await db.scalar(select(Workspace).where(Workspace.id == tenant_scope.workspace_id))
    membership = await db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == tenant_scope.workspace_id,
            WorkspaceMembership.user_id == principal.user_id,
            WorkspaceMembership.status == "active",
        )
    )
    default_template_key = "graf-auto-v1"
    if workspace is not None:
        definition = built_in_template_for_version(
            workspace.default_summary_template_key,
            workspace.default_summary_template_version,
        )
        if workspace.default_summary_template_id is None and definition is not None:
            default_template_key = definition.key
        elif workspace.default_summary_template_id is not None:
            personal_default = next(
                (
                    template
                    for template in personal
                    if template.id == workspace.default_summary_template_id
                    and template.template_key == workspace.default_summary_template_key
                    and template.version == workspace.default_summary_template_version
                ),
                None,
            )
            if personal_default is not None:
                default_template_key = personal_default.template_key
    built_ins = [_built_in_template_view(definition) for definition in BUILT_IN_TEMPLATES]
    return SummaryTemplateListResponse(
        actor=str(principal.user_id), workspace=str(tenant_scope.workspace_id),
        default_template_key=default_template_key,
        can_manage_default=membership is not None and membership.role == "owner",
        recommended=built_ins[:4],
        personal=[_personal_template_view(template) for template in personal],
    )


@router.put(
    "/cabinet/summary-templates/default",
    response_model=SummaryTemplateView,
    operation_id="updateDefaultSummaryTemplate",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def update_default_summary_template_route(
    payload: UpdateDefaultSummaryTemplateRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTemplateView:
    if db is None:
        raise ProblemDetail(
            status=503,
            code="cabinet_store_unavailable",
            title="Cabinet store unavailable",
        )
    membership = await db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == tenant_scope.workspace_id,
            WorkspaceMembership.user_id == principal.user_id,
            WorkspaceMembership.status == "active",
        )
    )
    if membership is None or membership.role != "owner":
        raise ProblemDetail(
            status=403,
            code="summary_default_forbidden",
            title="Default summary format can only be changed by the workspace owner",
        )
    workspace = await db.scalar(
        select(Workspace).where(Workspace.id == tenant_scope.workspace_id).with_for_update()
    )
    if workspace is None:
        raise ProblemDetail(status=404, code="workspace_not_found", title="Workspace not found")
    if payload.template_id is not None:
        personal = await db.scalar(
            select(SummaryTemplate)
            .where(
                SummaryTemplate.id == payload.template_id,
                SummaryTemplate.workspace_id == tenant_scope.workspace_id,
                SummaryTemplate.owner_user_id == principal.user_id,
                SummaryTemplate.kind == "personal",
                SummaryTemplate.template_key == payload.template_key,
                SummaryTemplate.version == payload.template_version,
                SummaryTemplate.status == "active",
            )
            .with_for_update()
        )
        if personal is None:
            raise ProblemDetail(
                status=404,
                code="summary_template_not_found",
                title="Template not found",
            )
        workspace.default_summary_template_key = personal.template_key
        workspace.default_summary_template_id = personal.id
        workspace.default_summary_template_version = personal.version
        await db.commit()
        return _personal_template_view(personal).model_copy(update={"actor": str(principal.user_id), "workspace": str(tenant_scope.workspace_id)})
    definition = BUILT_IN_BY_KEY.get(payload.template_key)
    if definition is None or definition.version != payload.template_version:
        raise ProblemDetail(
            status=404,
            code="summary_template_not_found",
            title="Template not found",
        )
    selected = _built_in_template_view(definition)
    workspace.default_summary_template_key = selected.template_key
    workspace.default_summary_template_id = selected.template_id
    workspace.default_summary_template_version = selected.version
    await db.commit()
    return selected.model_copy(update={"actor": str(principal.user_id), "workspace": str(tenant_scope.workspace_id)})


async def _ensure_personal_template_capacity(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    owner_user_id: UUID,
) -> None:
    # Serialize create/duplicate checks per workspace so the 100-template cap
    # remains true under concurrent requests.
    workspace = await db.scalar(
        select(Workspace.id).where(Workspace.id == workspace_id).with_for_update()
    )
    if workspace is None:
        raise ProblemDetail(status=404, code="workspace_not_found", title="Workspace not found")
    active_count = len(
        (
            await db.scalars(
                select(SummaryTemplate.id).where(
                    SummaryTemplate.workspace_id == workspace_id,
                    SummaryTemplate.owner_user_id == owner_user_id,
                    SummaryTemplate.status == "active",
                )
            )
        ).all()
    )
    if active_count >= 100:
        raise ProblemDetail(
            status=409, code="summary_template_limit", title="Template limit reached"
        )


@router.post(
    "/cabinet/summary-templates",
    response_model=SummaryTemplateView,
    status_code=201,
    operation_id="createSummaryTemplate",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def create_summary_template_route(
    payload: CreateSummaryTemplateRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTemplateView:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    await _ensure_personal_template_capacity(
        db,
        workspace_id=tenant_scope.workspace_id,
        owner_user_id=principal.user_id,
    )
    template = SummaryTemplate(
        workspace_id=tenant_scope.workspace_id,
        owner_user_id=principal.user_id,
        template_key=f"personal-{uuid4()}",
        kind="personal",
        name=payload.name,
        purpose=payload.purpose,
        sections_json=list(payload.sections),
        output_language=payload.output_language,
        detail_level=payload.detail_level,
        version=1,
        status="active",
    )
    db.add(template)
    await db.commit()
    return _personal_template_view(template)


@router.patch(
    "/cabinet/summary-templates/{template_id}",
    response_model=SummaryTemplateView,
    operation_id="updateSummaryTemplate",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def update_summary_template_route(
    template_id: UUID,
    payload: UpdateSummaryTemplateRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTemplateView:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    current = await _owned_personal_template(
        db,
        workspace_id=tenant_scope.workspace_id,
        owner_user_id=principal.user_id,
        template_id=template_id,
    )
    if current.version != payload.expected_version or current.status != "active":
        raise ProblemDetail(status=409, code="summary_template_conflict", title="Template changed")
    current.status = "archived"
    revised = SummaryTemplate(
        workspace_id=current.workspace_id,
        owner_user_id=current.owner_user_id,
        template_key=current.template_key,
        kind="personal",
        name=payload.name,
        purpose=payload.purpose,
        sections_json=list(payload.sections),
        output_language=payload.output_language,
        detail_level=payload.detail_level,
        version=current.version + 1,
        status="active",
    )
    db.add(revised)
    await db.flush()
    default_workspace = await _workspace_defaulting_to_template(
        db,
        workspace_id=tenant_scope.workspace_id,
        template_id=current.id,
    )
    if default_workspace is not None:
        default_workspace.default_summary_template_key = revised.template_key
        default_workspace.default_summary_template_id = revised.id
        default_workspace.default_summary_template_version = revised.version
    await db.commit()
    return _personal_template_view(revised).model_copy(update={"actor": str(principal.user_id), "workspace": str(tenant_scope.workspace_id)})


@router.post(
    "/cabinet/summary-templates/{template_id}/duplicate",
    response_model=SummaryTemplateView,
    status_code=201,
    operation_id="duplicateSummaryTemplate",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def duplicate_summary_template_route(
    template_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTemplateView:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    source = await _owned_personal_template(
        db,
        workspace_id=tenant_scope.workspace_id,
        owner_user_id=principal.user_id,
        template_id=template_id,
    )
    await _ensure_personal_template_capacity(
        db,
        workspace_id=tenant_scope.workspace_id,
        owner_user_id=principal.user_id,
    )
    duplicate = SummaryTemplate(
        workspace_id=source.workspace_id,
        owner_user_id=source.owner_user_id,
        template_key=f"personal-{uuid4()}",
        kind="personal",
        name=(f"{source.name} — {t('копия', 'copy')}")[:80],
        purpose=source.purpose,
        sections_json=list(source.sections_json),
        output_language=source.output_language,
        detail_level=source.detail_level,
        version=1,
        status="active",
    )
    db.add(duplicate)
    await db.commit()
    return _personal_template_view(duplicate)


@router.post(
    "/cabinet/summary-templates/{template_id}/archive",
    response_model=SummaryTemplateView,
    operation_id="archiveSummaryTemplate",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def archive_summary_template_route(
    template_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryTemplateView:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    template = await _owned_personal_template(
        db,
        workspace_id=tenant_scope.workspace_id,
        owner_user_id=principal.user_id,
        template_id=template_id,
    )
    template.status = "archived"
    default_workspace = await _workspace_defaulting_to_template(
        db,
        workspace_id=tenant_scope.workspace_id,
        template_id=template.id,
    )
    if default_workspace is not None:
        _reset_default_summary_template(default_workspace)
    await db.commit()
    return _personal_template_view(template)


@router.delete(
    "/cabinet/summary-templates/{template_id}",
    status_code=204,
    operation_id="deleteSummaryTemplate",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def delete_summary_template_route(
    template_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> Response:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    template = await _owned_personal_template(
        db,
        workspace_id=tenant_scope.workspace_id,
        owner_user_id=principal.user_id,
        template_id=template_id,
    )
    template.status = "deleted"
    default_workspace = await _workspace_defaulting_to_template(
        db,
        workspace_id=tenant_scope.workspace_id,
        template_id=template.id,
    )
    if default_workspace is not None:
        _reset_default_summary_template(default_workspace)
    await db.commit()
    return Response(status_code=204)


@router.post(
    "/cabinet/meetings/{meeting_id}/summary-candidates",
    response_model=SummaryCandidateResponse,
    status_code=202,
    operation_id="createSummaryCandidate",
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
)
async def create_summary_candidate_route(
    request: Request,
    meeting_id: UUID,
    payload: CreateSummaryCandidateRequest,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryCandidateResponse:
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
    if meeting.created_by_user_id != principal.user_id or decision.state != "owner":
        raise ProblemDetail(
            status=403,
            code="summary_generation_blocked",
            title="Summary generation is not available",
        )
    settings = request.app.state.settings
    if not settings.outcome_generation_enabled:
        raise ProblemDetail(
            status=503,
            code="summary_dependency_unavailable",
            title="Summary generation is temporarily unavailable",
        )
    try:
        attempt = await create_summary_candidate(
            db,
            workspace_id=tenant_scope.workspace_id,
            meeting_id=meeting_id,
            requested_by_user_id=principal.user_id,
            template_key=payload.template_key,
            template_id=payload.template_id,
            template_version=payload.template_version,
            expected_current_outcome_set_id=payload.expected_current_outcome_set_id,
            request_intent=payload.request_intent,
            request_intent_id=payload.request_intent_id,
            output_language_override=payload.output_language,
        )
    except OutcomeGenerationTerminalError as exc:
        _raise_summary_problem(exc)
    dispatch_intent = await ensure_dispatch_intent(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting=meeting,
        candidate_id=attempt.candidate_id,
        idempotency_key=attempt.idempotency_key or f"candidate:{attempt.candidate_id}",
        source_fingerprint=attempt.source_fingerprint,
        payload=summary_workflow_payload(attempt),
    )
    terminal_dispatch_outcome = {
        "candidate": "completed",
        "accepted": "completed",
        "failed": "failed",
        "rejected": "cancelled",
        "cancelled": "cancelled",
        "stale": "cancelled",
        "expired": "cancelled",
    }.get(attempt.status)
    if terminal_dispatch_outcome is not None:
        dispatch_intent = (
            await finalize_dispatch_for_candidate(
                db,
                workspace_id=tenant_scope.workspace_id,
                candidate_id=attempt.candidate_id,
                outcome=terminal_dispatch_outcome,
                failure_code=attempt.failure_code,
            )
            or dispatch_intent
        )
    await db.commit()
    if dispatch_intent.state not in {"created", "retryable_failed"} or attempt.status in {
        "candidate",
        "accepted",
        "rejected",
        "failed",
        "cancelled",
        "stale",
        "expired",
    }:
        current_id = await _summary_slot_current_outcome_set_id(
            db,
            workspace_id=tenant_scope.workspace_id,
            meeting_id=meeting_id,
            template_key=attempt.template_key,
        )
        return await _summary_candidate_response_async(db, attempt, current_id)
    temporal_client = await get_app_temporal_client(
        request.app,
        outcome_tracing=True,
        connect_fn=connect_temporal_client,
    )
    await reconcile_dispatch_intent(
        db,
        intent=dispatch_intent,
        settings=settings,
        temporal_client=temporal_client,
    )
    await db.refresh(attempt)
    current_id = await _summary_slot_current_outcome_set_id(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        template_key=attempt.template_key,
    )
    return await _summary_candidate_response_async(db, attempt, current_id)


@router.get(
    "/cabinet/meetings/{meeting_id}/summary-candidates",
    response_model=SummaryCandidateListResponse,
    operation_id="listSummaryCandidates",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def list_summary_candidates_route(
    meeting_id: UUID,
    response: Response,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryCandidateListResponse:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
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
    if meeting.created_by_user_id != principal.user_id or decision.state != "owner":
        raise ProblemDetail(
            status=404, code="summary_candidate_not_found", title="Summary candidate not found"
        )
    meeting = await lock_meeting_fence(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
    )
    if meeting is None or meeting_is_deleted_or_deleting(meeting):
        raise ProblemDetail(
            status=409,
            code="summary_candidate_unavailable",
            title="Summary candidate is not ready",
        )
    latest_revision = await db.scalar(
        select(MediaRevision)
        .where(
            MediaRevision.workspace_id == tenant_scope.workspace_id,
            MediaRevision.meeting_id == meeting_id,
            MediaRevision.status == "accepted",
            MediaRevision.immutable.is_(True),
        )
        .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
    )
    result_query = select(ProcessingResult).where(
        ProcessingResult.workspace_id == tenant_scope.workspace_id,
        ProcessingResult.meeting_id == meeting_id,
        ProcessingResult.status == "imported",
    )
    result_query = result_query.where(
        ProcessingResult.media_revision_id == latest_revision.id
        if latest_revision is not None
        else ProcessingResult.media_revision_id.is_(None)
    )
    latest_result = await db.scalar(
        result_query.order_by(
            ProcessingResult.result_version.desc(),
            nullslast(ProcessingResult.imported_at.desc()),
            ProcessingResult.created_at.desc(),
            ProcessingResult.id.desc(),
        )
    )
    if latest_result is None:
        return SummaryCandidateListResponse(candidates=[])
    candidate_query = select(MeetingOutcomeGenerationAttempt).where(
        MeetingOutcomeGenerationAttempt.workspace_id == tenant_scope.workspace_id,
        MeetingOutcomeGenerationAttempt.meeting_id == meeting_id,
        MeetingOutcomeGenerationAttempt.processing_result_id == latest_result.id,
        # Legacy deterministic/blocked/cancelled attempts predate the
        # candidate lifecycle and intentionally have no candidate_id.
        # They remain durable provenance, but are not owner-review
        # candidates and must never be projected through this API.
        MeetingOutcomeGenerationAttempt.candidate_id.is_not(None),
    )
    slots = (
        await db.scalars(
            select(MeetingSummarySlot).where(
                MeetingSummarySlot.workspace_id == tenant_scope.workspace_id,
                MeetingSummarySlot.meeting_id == meeting_id,
            )
        )
    ).all()
    slot_current_by_template = {slot.template_key: slot.current_outcome_set_id for slot in slots}
    # Keep active work visible even when older history is crowded by terminal
    # attempts. The bounded recent history remains the normal path; this small
    # union is the server-authoritative reload/new-device recovery path.
    active_attempts = (
        await db.scalars(
            candidate_query.where(
                MeetingOutcomeGenerationAttempt.status.in_(
                    ("queued", "generating", "blocked_dependency")
                )
            )
        )
    ).all()
    recent_attempts = (
        await db.scalars(
            candidate_query.order_by(MeetingOutcomeGenerationAttempt.created_at.desc()).limit(8)
        )
    ).all()
    recent_attempts = [
        attempt
        for attempt in recent_attempts
        if attempt.status != "accepted"
        or attempt.outcome_set_id == slot_current_by_template.get(attempt.template_key)
    ]
    accepted_attempts = (
        await db.scalars(
            candidate_query.where(MeetingOutcomeGenerationAttempt.status == "accepted").order_by(
                MeetingOutcomeGenerationAttempt.created_at.desc()
            )
        )
    ).all()
    active_by_id = {attempt.id: attempt for attempt in active_attempts}
    recent_by_id = {attempt.id: attempt for attempt in recent_attempts}
    for accepted_attempt in accepted_attempts:
        if accepted_attempt.outcome_set_id == slot_current_by_template.get(
            accepted_attempt.template_key
        ):
            recent_by_id[accepted_attempt.id] = accepted_attempt
    attempts = sorted(active_by_id.values(), key=lambda attempt: attempt.created_at, reverse=True)
    attempts.extend(
        attempt
        for attempt in sorted(recent_by_id.values(), key=lambda item: item.created_at, reverse=True)
        if attempt.id not in active_by_id
    )
    attempts = attempts[:8]
    template_names = await _summary_candidate_template_names(db, attempts)
    source_revision_label = (
        t(
            "Расшифровка · ревизия {rev}, результат {ver}",
            "Transcript · revision {rev}, result {ver}",
            rev=latest_revision.revision_number,
            ver=latest_result.result_version,
        )
        if latest_revision is not None
        else t(
            "Расшифровка · результат {ver}",
            "Transcript · result {ver}",
            ver=latest_result.result_version,
        )
    )
    return SummaryCandidateListResponse(
        candidates=[
            _summary_candidate_response(
                attempt,
                slot_current_by_template.get(attempt.template_key),
                template_name=template_names.get(attempt.template_id),
                source_revision_label=source_revision_label,
            )
            for attempt in attempts
        ]
    )


@router.get(
    "/cabinet/meetings/{meeting_id}/summary-candidates/{candidate_id}",
    response_model=SummaryCandidateResponse,
    operation_id="getSummaryCandidate",
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_summary_candidate_route(
    meeting_id: UUID,
    candidate_id: UUID,
    response: Response,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = DbDependency,
) -> SummaryCandidateResponse:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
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
    if meeting.created_by_user_id != principal.user_id or decision.state != "owner":
        raise ProblemDetail(
            status=404, code="summary_candidate_not_found", title="Summary candidate not found"
        )
    meeting = await lock_meeting_fence(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
    )
    if meeting is None or meeting_is_deleted_or_deleting(meeting):
        raise ProblemDetail(
            status=409,
            code="summary_candidate_unavailable",
            title="Summary candidate is not ready",
        )
    attempt = await db.scalar(
        select(MeetingOutcomeGenerationAttempt).where(
            MeetingOutcomeGenerationAttempt.workspace_id == tenant_scope.workspace_id,
            MeetingOutcomeGenerationAttempt.meeting_id == meeting_id,
            MeetingOutcomeGenerationAttempt.candidate_id == candidate_id,
        )
    )
    if attempt is None:
        raise ProblemDetail(
            status=404, code="summary_candidate_not_found", title="Summary candidate not found"
        )
    if not await _summary_candidate_source_is_current(db, attempt):
        raise ProblemDetail(
            status=409,
            code="summary_source_revision_stale",
            title="Summary candidate source revision is stale",
        )
    current_id = await _summary_slot_current_outcome_set_id(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting_id,
        template_key=attempt.template_key,
    )
    if attempt.status == "accepted" and attempt.outcome_set_id != current_id:
        raise ProblemDetail(
            status=409,
            code="summary_candidate_unavailable",
            title="Summary candidate is not ready",
        )
    if attempt.outcome_set_id is not None:
        outcome_set = await db.scalar(
            select(MeetingOutcomeSet).where(
                MeetingOutcomeSet.workspace_id == tenant_scope.workspace_id,
                MeetingOutcomeSet.meeting_id == meeting_id,
                MeetingOutcomeSet.id == attempt.outcome_set_id,
            )
        )
        if outcome_set is None or outcome_set.lifecycle_state != "active":
            raise ProblemDetail(
                status=409,
                code="summary_candidate_unavailable",
                title="Summary candidate is not ready",
            )
    return await _summary_candidate_response_async(db, attempt, current_id)


async def _dispatch_summary_type_attempt(
    request: Request,
    db: AsyncSession,
    *,
    meeting: Meeting,
    attempt: MeetingOutcomeGenerationAttempt,
    settings: object,
) -> None:
    dispatch_intent = await ensure_dispatch_intent(
        db,
        workspace_id=meeting.workspace_id,
        meeting=meeting,
        candidate_id=attempt.candidate_id,
        idempotency_key=attempt.idempotency_key or f"candidate:{attempt.candidate_id}",
        source_fingerprint=attempt.source_fingerprint,
        payload=summary_workflow_payload(attempt),
    )
    terminal_dispatch_outcome = {
        "candidate": "completed",
        "accepted": "completed",
        "failed": "failed",
        "rejected": "cancelled",
        "cancelled": "cancelled",
        "stale": "cancelled",
        "expired": "cancelled",
    }.get(attempt.status)
    if terminal_dispatch_outcome is not None:
        dispatch_intent = (
            await finalize_dispatch_for_candidate(
                db,
                workspace_id=meeting.workspace_id,
                candidate_id=attempt.candidate_id,
                outcome=terminal_dispatch_outcome,
                failure_code=attempt.failure_code,
            )
            or dispatch_intent
        )
    await db.commit()
    if dispatch_intent.state not in {"created", "retryable_failed"} or attempt.status in {
        "candidate",
        "accepted",
        "rejected",
        "failed",
        "cancelled",
        "stale",
        "expired",
    }:
        return
    temporal_client = await get_app_temporal_client(
        request.app,
        outcome_tracing=True,
        connect_fn=connect_temporal_client,
    )
    await reconcile_dispatch_intent(
        db,
        intent=dispatch_intent,
        settings=settings,
        temporal_client=temporal_client,
    )
    await db.refresh(meeting)
    await db.refresh(attempt)


async def _summary_slot_for_type(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    template_key: str,
) -> MeetingSummarySlot | None:
    return await db.scalar(
        select(MeetingSummarySlot).where(
            MeetingSummarySlot.workspace_id == workspace_id,
            MeetingSummarySlot.meeting_id == meeting_id,
            MeetingSummarySlot.template_key == template_key,
        )
    )


def _summary_type_category(template_key: str) -> str:
    if "project" in template_key or "team" in template_key:
        return "team_project"
    if "one-to-one" in template_key or "interview" in template_key:
        return "people_learning"
    if "client" in template_key or "sales" in template_key:
        return "customer_revenue"
    return "general"


def _summary_type_next_action(
    *,
    availability_state: str,
    source_state: str,
    generation_state: str,
    reason_code: str | None,
    has_alternative_type: bool,
) -> tuple[bool, str | None]:
    if generation_state in {"preparing", "updating", "blocked", "deferred", "ambiguous"}:
        return False, "wait"
    if source_state in {"not_ready", "transcript_failed", "empty"}:
        return False, "open_transcript"
    if availability_state != "available":
        return False, "switch_type" if has_alternative_type else "open_transcript"
    if generation_state == "no_supported_content":
        return False, "switch_type" if has_alternative_type else "open_transcript"
    if generation_state == "error":
        if reason_code == "failed_pre_egress" or reason_code in _RETRYABLE_CANDIDATE_FAILURES:
            return True, "retry_safe"
        return False, "switch_type" if has_alternative_type else "open_transcript"
    return False, None


def _summary_type_has_alternative(template_key: str) -> bool:
    return any(key != template_key for key in BUILT_IN_BY_KEY)


async def _summary_type_runtime(
    db: AsyncSession,
    *,
    meeting: Meeting,
    template_key: str,
    availability_state: str,
) -> dict[str, object]:
    outcome = await current_outcome_set(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        processing_result_id=None,
        template_key=template_key,
    )
    source_revision = await latest_media_revision_for_meeting(
        db, workspace_id=meeting.workspace_id, meeting_id=meeting.id
    )
    latest_result = (
        await latest_operational_processing_result(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            media_revision_id=source_revision.id,
        )
        if source_revision is not None
        else None
    )
    source_result = latest_result
    attempt = await latest_summary_attempt(
        db, meeting=meeting, result=source_result, template_key=template_key,
    )
    if outcome is not None:
        result_state = "ready"
        source_state = (
            "current"
            if latest_result is None or outcome.processing_result_id == latest_result.id
            else "stale"
        )
    elif source_result is None:
        result_state = "absent"
        source_state = "not_ready"
    elif getattr(source_result, "transcript_status", None) in {"failed", "error"}:
        result_state = "absent"
        source_state = "transcript_failed"
    elif (
        getattr(source_result, "transcript_status", None) == "empty"
        or getattr(source_result, "segment_count", None) == 0
    ):
        result_state = "absent"
        source_state = "empty"
    else:
        result_state = "absent"
        source_state = "current"
    generation_state = "idle"
    reason_code = None
    attempt_id = None
    if attempt is not None:
        attempt_id = attempt.id
        if attempt.status in {"queued", "generating"}:
            generation_state = "updating" if outcome is not None else "preparing"
        elif attempt.status == "blocked_dependency":
            generation_state = "blocked"
            reason_code = attempt.failure_code or "summary_generation_unavailable"
        elif attempt.failure_code in {
            "summary_provider_outcome_ambiguous",
            "litellm_outcome_ambiguous",
        }:
            generation_state = "ambiguous"
            reason_code = attempt.failure_code
        elif attempt.failure_code in {
            "summary_generation_unavailable",
            "summary_dispatch_unavailable",
        }:
            generation_state = "deferred"
            reason_code = attempt.failure_code
        elif attempt.failure_code in {
            "no_eligible_items",
            "no_selected_items",
            "focus_no_supported_topic",
            "focus_ambiguous",
            "focus_topic_catalog_capacity_exceeded",
        }:
            generation_state = "no_supported_content"
            reason_code = attempt.failure_code
        elif (
            attempt.status in {"failed", "cancelled", "expired", "stale"}
            or attempt.status not in {"candidate", "accepted"}
            and outcome is None
        ):
            generation_state = "error"
            reason_code = attempt.failure_code or "summary_generation_failed"
        if reason_code is not None:
            reason_code = reason_code[:80]
    retryable, next_action = _summary_type_next_action(
        availability_state=availability_state,
        source_state=source_state,
        generation_state=generation_state,
        reason_code=reason_code,
        has_alternative_type=_summary_type_has_alternative(template_key),
    )
    slot = await _summary_slot_for_type(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        template_key=template_key,
    )
    return {
        "result_state": result_state,
        "source_state": source_state,
        "generation_state": generation_state,
        "current_outcome_set_id": outcome.id if outcome is not None else None,
        "attempt_id": attempt_id,
        "reason_code": reason_code,
        "retryable": retryable,
        "next_action": next_action,
        "outcome": outcome,
        "attempt": attempt,
        "state_version": (
            slot.state_version
            if slot is not None
            else attempt.state_version
            if attempt is not None
            else 1
        ),
    }


async def _summary_type_entry(
    db: AsyncSession,
    *,
    meeting: Meeting,
    viewer_user_id: UUID,
    template_key: str,
) -> SummaryTypeCatalogEntryV1 | None:
    slot = await _summary_slot_for_type(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        template_key=template_key,
    )
    outcome = None
    if slot is not None and slot.current_outcome_set_id is not None:
        outcome = await db.scalar(
            select(MeetingOutcomeSet).where(
                MeetingOutcomeSet.workspace_id == meeting.workspace_id,
                MeetingOutcomeSet.meeting_id == meeting.id,
                MeetingOutcomeSet.id == slot.current_outcome_set_id,
            )
        )
    current_builtin = BUILT_IN_BY_KEY.get(template_key)
    historical_builtin = built_in_template_for_version(
        template_key,
        outcome.template_version if outcome is not None and outcome.template_version else 1,
    )
    personal = await db.scalar(
        select(SummaryTemplate)
        .where(
            SummaryTemplate.workspace_id == meeting.workspace_id,
            SummaryTemplate.owner_user_id == viewer_user_id,
            SummaryTemplate.template_key == template_key,
        )
        .order_by(SummaryTemplate.version.desc())
    )
    definition = current_builtin or historical_builtin
    if definition is None and personal is None and outcome is None:
        return None
    is_personal = definition is None
    version = (
        personal.version
        if is_personal and personal is not None
        else outcome.template_version
        if outcome is not None and outcome.template_version is not None
        else definition.version
        if definition is not None
        else 1
    )
    active_locale = current_ui_locale()
    is_en = locale_to_lang(active_locale) == "en"
    if is_personal:
        name = (
            personal.name
            if personal is not None
            else ("Saved format" if is_en else "Сохраненный формат")
        )
        description = (
            personal.purpose
            if personal is not None
            else (
                "Saved result from a personal format"
                if is_en
                else "Сохраненный результат личного формата"
            )
        )
        availability_state = (
            "available" if personal is not None and personal.status == "active" else "retired"
        )
        group = "personal"
        group_rank = 0
        personal_keys = sorted(
            {
                key
                for key in (
                    await db.scalars(
                        select(SummaryTemplate.template_key).where(
                            SummaryTemplate.workspace_id == meeting.workspace_id,
                            SummaryTemplate.owner_user_id == viewer_user_id,
                        )
                    )
                ).all()
            }
        )
        full_rank = personal_keys.index(template_key) + 1 if template_key in personal_keys else 1
        quick_rank = None
        provenance = SummaryTypeProvenanceV1(source="user_owned", rights_state="not_applicable")
        category = "personal"
    else:
        name = localized_template_name(definition, active_locale)
        description = localized_template_purpose(definition, active_locale)
        availability_state = (
            "available"
            if current_builtin is not None and current_builtin.version == version
            else "retired"
        )
        group = "built_in"
        group_rank = 1
        full_rank = next(
            (
                index
                for index, item in enumerate(BUILT_IN_TEMPLATES, start=1)
                if item.key == template_key
            ),
            len(BUILT_IN_TEMPLATES) + 1,
        )
        quick_rank = full_rank if full_rank <= 4 else None
        provenance = SummaryTypeProvenanceV1(source="graf_extension", rights_state="not_applicable")
        category = _summary_type_category(template_key)
    runtime = await _summary_type_runtime(
        db,
        meeting=meeting,
        template_key=template_key,
        availability_state=availability_state,
    )
    return SummaryTypeCatalogEntryV1(
        catalog_version=SUMMARY_TYPE_CATALOG_VERSION,
        template_key=template_key,
        template_version=version,
        resolved_locale=active_locale,
        localized_name=name,
        localized_description=description,
        catalog_group=group,
        group_rank=group_rank,
        category=category,
        quick_rank=quick_rank,
        full_rank=full_rank,
        availability_state=availability_state,
        provenance=provenance,
        deviation_codes=[],
        result_state=runtime["result_state"],
        generation_state=runtime["generation_state"],
        source_state=runtime["source_state"],
        current_outcome_set_id=runtime["current_outcome_set_id"],
        attempt_id=runtime["attempt_id"],
        reason_code=runtime["reason_code"],
        retryable=runtime["retryable"],
        next_action=runtime["next_action"],
    )


async def _summary_type_catalog_entries(
    db: AsyncSession,
    *,
    meeting: Meeting,
    viewer_user_id: UUID,
) -> list[SummaryTypeCatalogEntryV1]:
    keys = [template.key for template in BUILT_IN_TEMPLATES]
    personal_keys = await db.scalars(
        select(SummaryTemplate.template_key)
        .where(
            SummaryTemplate.workspace_id == meeting.workspace_id,
            SummaryTemplate.owner_user_id == viewer_user_id,
        )
        .distinct()
    )
    keys.extend(key for key in personal_keys if key not in keys)
    slot_keys = await db.scalars(
        select(MeetingSummarySlot.template_key).where(
            MeetingSummarySlot.workspace_id == meeting.workspace_id,
            MeetingSummarySlot.meeting_id == meeting.id,
        )
    )
    keys.extend(key for key in slot_keys if key not in keys)
    entries = []
    for key in keys:
        entry = await _summary_type_entry(
            db,
            meeting=meeting,
            viewer_user_id=viewer_user_id,
            template_key=key,
        )
        if entry is not None:
            entries.append(entry)
    return sorted(
        entries,
        key=lambda item: (
            item.group_rank,
            item.full_rank,
            item.template_key.encode("utf-8"),
        ),
    )


def _summary_type_item_view(item: MeetingOutcomeItem) -> OutcomeItemView:
    refs = []
    for raw_ref in item.source_refs_json or []:
        if isinstance(raw_ref, dict):
            refs.append(
                OutcomeSourceReferenceView(
                    **{
                        **raw_ref,
                        "evidence_kind": raw_ref.get("evidence_kind") or "segment",
                        "seekable": raw_ref.get("start_seconds") is not None,
                    }
                )
            )
    return OutcomeItemView(
        category=item.category,
        sequence=item.sequence,
        text=item.text,
        owner_text=item.owner_text,
        due_date_text=item.due_date_text,
        truth_label=item.truth_label,
        source_refs=refs,
    )


def _summary_copy_capability(
    *,
    outcome: MeetingOutcomeSet | None,
    items: list[OutcomeItemView],
) -> SummaryCopyCapabilityV1:
    if outcome is None:
        return SummaryCopyCapabilityV1(authorized=False, reason_code="summary_not_ready")
    content_hash = outcome.content_hash
    if not content_hash:
        content_hash = sha256(
            json.dumps(
                [item.model_dump(mode="json") for item in items],
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
    return SummaryCopyCapabilityV1(
        outcome_set_id=outcome.id,
        outcome_content_hash=content_hash,
        displayed_revision=outcome.id,
    )


def _summary_event_id(*, meeting_id: UUID, template_key: str, state_version: int) -> UUID:
    return uuid5(
        NAMESPACE_URL,
        f"graf:summary-state:v1:{meeting_id}:{template_key}:{state_version}",
    )


def _summary_type_response_headers(
    *, meeting_id: UUID, template_key: str, state_version: int
) -> dict[str, str]:
    return {
        "ETag": f'"sum-{meeting_id}-{template_key}-v{state_version}"',
        "Cache-Control": "private, no-store",
    }


def _summary_etag_matches(if_none_match: str | None, current_etag: str) -> bool:
    if not if_none_match:
        return False
    candidates = {value.strip() for value in if_none_match.split(",")}
    return (
        current_etag in candidates
        or current_etag.strip('"') in {value.strip('"') for value in candidates}
        or "*" in candidates
    )


async def _summary_type_read_response(
    db: AsyncSession,
    *,
    meeting: Meeting,
    viewer_user_id: UUID,
    template_key: str,
) -> SummaryTypeReadResponse:
    entry = await _summary_type_entry(
        db,
        meeting=meeting,
        viewer_user_id=viewer_user_id,
        template_key=template_key,
    )
    if entry is None:
        raise ProblemDetail(
            status=404, code="summary_type_not_found", title="Summary type not found"
        )
    outcome = await current_outcome_set(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        processing_result_id=None,
        template_key=template_key,
    )
    items = [
        _summary_type_item_view(item) for item in await load_outcome_items(db, outcome_set=outcome)
    ]
    attempt = None
    if entry.attempt_id is not None:
        attempt = SummaryTypeAttemptStateV1(
            attempt_id=entry.attempt_id,
            generation_state=entry.generation_state,
            reason_code=entry.reason_code,
            retryable=entry.retryable,
            next_action=entry.next_action,
            poll_after_ms=1000 if entry.generation_state in {"preparing", "updating"} else None,
        )
    slot = await _summary_slot_for_type(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        template_key=template_key,
    )
    state_version = slot.state_version if slot is not None else 1
    if slot is None and entry.attempt_id is not None:
        attempt_row = await db.get(MeetingOutcomeGenerationAttempt, entry.attempt_id)
        if attempt_row is not None:
            state_version = attempt_row.state_version
    current_outcome_set_id = entry.current_outcome_set_id
    event = SummaryStateEventV1(
        event_id=_summary_event_id(
            meeting_id=meeting.id,
            template_key=template_key,
            state_version=state_version,
        ),
        meeting_id=meeting.id,
        template_key=template_key,
        attempt_id=entry.attempt_id,
        state_version=state_version,
        current_outcome_set_id=current_outcome_set_id,
        catalog_entry=entry,
        copy_capability=_summary_copy_capability(outcome=outcome, items=items),
    )
    return SummaryTypeReadResponse(
        **event.model_dump(),
        outcome_set_id=current_outcome_set_id,
        items=items,
        protocol=outcome.protocol_json if outcome is not None and outcome.status in {"available", "partial"} else None,
        attempt=attempt,
    )


def _built_in_template_view(definition) -> SummaryTemplateView:
    active_locale = current_ui_locale()
    return SummaryTemplateView(
        template_id=None,
        template_key=definition.key,
        kind="builtin",
        name=localized_template_name(definition, active_locale),
        purpose=localized_template_purpose(definition, active_locale),
        sections=list(definition.sections),
        output_language="auto",
        detail_level="standard",
        version=definition.version,
        status="active",
        can_edit=False,
        can_duplicate=True,
    )


def _personal_template_view(template: SummaryTemplate) -> SummaryTemplateView:
    return SummaryTemplateView(
        template_id=template.id,
        template_key=template.template_key,
        kind="personal",
        name=template.name,
        purpose=template.purpose,
        sections=list(template.sections_json),
        output_language=template.output_language,
        detail_level=template.detail_level,
        version=template.version,
        status=template.status,
        can_edit=template.status == "active",
        can_duplicate=template.status != "deleted",
    )


async def _owned_personal_template(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    owner_user_id: UUID,
    template_id: UUID,
) -> SummaryTemplate:
    template = await db.scalar(
        select(SummaryTemplate)
        .where(
            SummaryTemplate.id == template_id,
            SummaryTemplate.workspace_id == workspace_id,
            SummaryTemplate.owner_user_id == owner_user_id,
            SummaryTemplate.kind == "personal",
        )
        .with_for_update()
    )
    if template is None:
        raise ProblemDetail(
            status=404, code="summary_template_not_found", title="Template not found"
        )
    return template


async def _workspace_defaulting_to_template(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    template_id: UUID,
) -> Workspace | None:
    return await db.scalar(
        select(Workspace)
        .where(
            Workspace.id == workspace_id,
            Workspace.default_summary_template_id == template_id,
        )
        .with_for_update()
    )


def _reset_default_summary_template(workspace: Workspace) -> None:
    workspace.default_summary_template_key = "graf-auto-v1"
    workspace.default_summary_template_id = None
    workspace.default_summary_template_version = 1


def _summary_candidate_response(
    attempt: MeetingOutcomeGenerationAttempt,
    current_outcome_set_id: UUID | None,
    *,
    template_name: str | None = None,
    source_revision_label: str | None = None,
) -> SummaryCandidateResponse:
    if attempt.candidate_id is None:
        raise ProblemDetail(
            status=500,
            code="summary_candidate_state_invalid",
            title="Summary candidate is invalid",
        )
    state = {
        "queued": "generating",
        "generating": "generating",
        "blocked_dependency": "blocked",
        "candidate": "ready",
        "accepted": "accepted",
        "rejected": "closed",
        "failed": "failed",
        "cancelled": "closed",
        "stale": "stale",
        "expired": "expired",
    }.get(attempt.status, "failed")
    reason_code, retryable, next_action = _summary_candidate_projection(attempt)
    template_definition = BUILT_IN_BY_KEY.get(attempt.template_key or "")
    expiry = normalize_db_timestamp(attempt.expires_at)
    if (
        state in {"generating", "ready", "blocked"}
        and expiry is not None
        and expiry <= datetime.now(UTC)
    ):
        state = "expired"
    if state == "expired":
        reason_code, retryable, next_action = "temporary_unavailable", True, "retry"
    return SummaryCandidateResponse(
        candidate_id=attempt.candidate_id,
        state=state,
        current_outcome_set_id=current_outcome_set_id,
        poll_url=(
            f"/api/v1/cabinet/meetings/{attempt.meeting_id}/summary-candidates/"
            f"{attempt.candidate_id}"
        ),
        outcome_set_id=attempt.outcome_set_id,
        template_key=attempt.template_key,
        template_name=(
            localized_template_name(template_definition)
            if template_definition is not None
            else (
                template_name or t("Личный формат", "Custom template")
                if attempt.template_id is not None
                else None
            )
        ),
        template_id=attempt.template_id,
        template_version=attempt.template_version,
        reason_code=reason_code,
        retryable=retryable,
        next_action=next_action,
        format_name=attempt.display_format_name,
        expires_at=attempt.expires_at,
        provenance=SummaryCandidateProvenance(
            source_result_id=attempt.source_result_id,
            media_revision_id=attempt.media_revision_id,
            source_revision_label=source_revision_label,
            template_id=attempt.template_id,
            source_result_hash=attempt.source_result_hash,
            template_key=attempt.template_key,
            template_version=attempt.template_version,
            generator_version=attempt.generator_version,
        ),
    )


async def _summary_slot_current_outcome_set_id(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    template_key: str | None,
) -> UUID | None:
    if not template_key:
        return None
    return await db.scalar(
        select(MeetingSummarySlot.current_outcome_set_id).where(
            MeetingSummarySlot.workspace_id == workspace_id,
            MeetingSummarySlot.meeting_id == meeting_id,
            MeetingSummarySlot.template_key == template_key,
        )
    )


async def _summary_candidate_template_names(
    db: AsyncSession,
    attempts: list[MeetingOutcomeGenerationAttempt],
) -> dict[UUID, str]:
    template_ids = {attempt.template_id for attempt in attempts if attempt.template_id is not None}
    if not template_ids:
        return {}
    rows = await db.execute(
        select(SummaryTemplate.id, SummaryTemplate.name).where(
            SummaryTemplate.id.in_(template_ids),
            SummaryTemplate.workspace_id == attempts[0].workspace_id,
        )
    )
    return {template_id: name for template_id, name in rows.all()}


def _summary_candidate_projection(
    attempt: MeetingOutcomeGenerationAttempt,
) -> tuple[SummaryCandidateReasonCode | None, bool, SummaryCandidateNextAction | None]:
    """Map internal failure truth to a small, stable cabinet action contract."""
    if attempt.status in {"queued", "generating", "blocked_dependency"}:
        if attempt.failure_code in {
            "summary_generation_unavailable",
            "summary_dispatch_unavailable",
        }:
            return "temporary_unavailable", True, "retry"
        return "generating", False, "wait"
    if attempt.status == "expired":
        return "temporary_unavailable", True, "retry"
    if attempt.status in {"candidate", "accepted"}:
        return None, False, "review" if attempt.status == "candidate" else None
    if attempt.status == "rejected":
        return "dismissed", False, "new_candidate"
    if attempt.status == "cancelled":
        return "cancelled", False, "open_meeting"
    code = attempt.failure_code
    projection = {
        "summary_response_invalid": ("result_invalid", False, "new_candidate"),
        "litellm_invalid_json": ("result_invalid", False, "new_candidate"),
        "litellm_invalid_response": ("result_invalid", False, "new_candidate"),
        "litellm_invalid_structured_output": ("result_invalid", False, "new_candidate"),
        "litellm_request_rejected": ("result_invalid", False, "new_candidate"),
        "summary_transcript_unavailable": ("transcript_unavailable", False, "refresh"),
        "summary_source_unavailable": ("source_unavailable", False, "refresh"),
        "summary_source_revision_unavailable": ("source_unavailable", False, "refresh"),
        "summary_transcript_changed": ("source_changed", False, "refresh"),
        "outcome_transcript_changed": ("source_changed", False, "refresh"),
        "summary_source_result_stale": ("source_changed", False, "refresh"),
        "summary_source_revision_stale": ("source_changed", False, "refresh"),
        "summary_template_unavailable": ("template_unavailable", False, "choose_format"),
        "summary_template_snapshot_invalid": ("template_unavailable", False, "choose_format"),
        "summary_revision_conflict": ("revision_changed", False, "refresh"),
        "summary_generation_in_progress": ("generation_in_progress", False, "refresh_status"),
        "summary_prompt_invalid": ("prompt_invalid", False, "choose_format"),
        "summary_prompt_snapshot_corrupt": ("prompt_invalid", False, "choose_format"),
        "summary_prompt_not_selected": ("prompt_invalid", False, "choose_format"),
        "summary_prompt_not_pinned": ("prompt_invalid", False, "choose_format"),
        "summary_prompt_snapshot_invalid": ("prompt_invalid", False, "choose_format"),
        "summary_prompt_resolution_conflict": ("revision_changed", False, "refresh"),
        "generation_call_not_completed": ("content_unavailable", False, "refresh_status"),
        "generation_call_content_incomplete": ("content_unavailable", False, "refresh_status"),
        "generation_call_content_hash_mismatch": ("content_unavailable", False, "refresh_status"),
        "summary_generation_projection_missing": (
            "content_unavailable",
            False,
            "refresh_status",
        ),
        "summary_provider_outcome_ambiguous": (
            "provider_outcome_unknown",
            False,
            "refresh_status",
        ),
        "summary_provider_attempt_not_retryable": (
            "provider_outcome_unknown",
            False,
            "refresh_status",
        ),
        "litellm_outcome_ambiguous": (
            "provider_outcome_unknown",
            False,
            "refresh_status",
        ),
        "outcome_transcript_oversize": ("input_too_large", False, "open_meeting"),
        "outcome_transcript_chunk_oversize": ("input_too_large", False, "open_meeting"),
        "outcome_transcript_chunk_serialized_oversize": (
            "input_too_large",
            False,
            "open_meeting",
        ),
        "meeting_deleting": ("meeting_deleting", False, "open_meeting"),
        "meeting_deleted": ("meeting_deleted", False, "open_meetings"),
        "summary_generation_retries_exhausted": (
            "temporary_unavailable",
            True,
            "retry",
        ),
        "summary_dispatch_retries_exhausted": (
            "temporary_unavailable",
            True,
            "retry",
        ),
        "langfuse_prompt_unavailable": (
            "prompt_unavailable",
            True,
            "retry",
        ),
        "prompt_snapshot_export_unavailable": (
            "prompt_unavailable",
            True,
            "retry",
        ),
        "litellm_endpoint_unavailable": (
            "provider_unavailable",
            True,
            "retry",
        ),
        "litellm_unavailable": (
            "provider_unavailable",
            True,
            "retry",
        ),
        "litellm_retryable_response": (
            "provider_unavailable",
            True,
            "retry",
        ),
        "litellm_authentication_failed": ("provider_unavailable", False, "refresh"),
        "litellm_credential_unavailable": ("provider_unavailable", False, "refresh"),
        "litellm_not_configured": ("provider_unavailable", False, "refresh"),
    }
    return projection.get(code or "", ("generation_failed", False, "refresh"))


async def _summary_candidate_response_async(
    db: AsyncSession,
    attempt: MeetingOutcomeGenerationAttempt,
    current_outcome_set_id: UUID | None,
) -> SummaryCandidateResponse:
    source_revision_label = None
    source_result: ProcessingResult | None = None
    if attempt.source_result_id is not None:
        source_result = await db.scalar(
            select(ProcessingResult).where(
                ProcessingResult.workspace_id == attempt.workspace_id,
                ProcessingResult.meeting_id == attempt.meeting_id,
                ProcessingResult.id == attempt.source_result_id,
            )
        )
        if source_result is not None:
            if source_result.media_revision_id is not None:
                revision = await db.get(MediaRevision, source_result.media_revision_id)
                if revision is not None:
                    source_revision_label = t(
                        "Расшифровка · ревизия {rev}, результат {ver}",
                        "Transcript · revision {rev}, result {ver}",
                        rev=revision.revision_number,
                        ver=source_result.result_version,
                    )
            if source_revision_label is None:
                source_revision_label = t(
                    "Расшифровка · результат {ver}",
                    "Transcript · result {ver}",
                    ver=source_result.result_version,
                )
    return _summary_candidate_response(
        attempt,
        current_outcome_set_id,
        source_revision_label=source_revision_label,
    )


async def _summary_candidate_source_is_current(
    db: AsyncSession,
    attempt: MeetingOutcomeGenerationAttempt,
) -> bool:
    latest_revision = await db.scalar(
        select(MediaRevision)
        .where(
            MediaRevision.workspace_id == attempt.workspace_id,
            MediaRevision.meeting_id == attempt.meeting_id,
            MediaRevision.status == "accepted",
            MediaRevision.immutable.is_(True),
        )
        .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
    )
    result_query = select(ProcessingResult).where(
        ProcessingResult.workspace_id == attempt.workspace_id,
        ProcessingResult.meeting_id == attempt.meeting_id,
        ProcessingResult.status == "imported",
    )
    result_query = result_query.where(
        ProcessingResult.media_revision_id == latest_revision.id
        if latest_revision is not None
        else ProcessingResult.media_revision_id.is_(None)
    )
    latest_result = await db.scalar(
        result_query.order_by(
            ProcessingResult.result_version.desc(),
            nullslast(ProcessingResult.imported_at.desc()),
            ProcessingResult.created_at.desc(),
            ProcessingResult.id.desc(),
        )
    )
    speaker_attribution_current = await candidate_speaker_attribution_is_current(db, attempt)
    return (
        latest_result is not None
        and attempt.processing_result_id == latest_result.id
        and attempt.media_revision_id
        == (latest_revision.id if latest_revision is not None else None)
        and (
            attempt.source_result_hash is None
            or attempt.source_result_hash == latest_result.source_result_hash
        )
        and speaker_attribution_current
    )


_SUMMARY_PUBLIC_REASON_ALIASES = {
    # Stable public reasons pass through unchanged.
    code: code
    for code in {
        "summary_type_not_found",
        "summary_type_unavailable",
        "summary_type_retired",
        "summary_generation_in_progress",
        "summary_generation_blocked",
        "summary_generation_deferred",
        "summary_generation_ambiguous",
        "summary_source_revision_stale",
        "summary_source_not_ready",
        "summary_source_empty",
        "transcript_generation_failed",
        "summary_revision_conflict",
        "summary_result_invalid",
        "summary_prompt_revoked",
        "summary_dependency_unavailable",
        "meeting_deleting",
        "summary_current_revision_missing",
        "summary_default_missing",
        "summary_legacy_state_ambiguous",
        "no_eligible_items",
        "no_selected_items",
        "focus_no_supported_topic",
        "focus_ambiguous",
        "focus_topic_catalog_capacity_exceeded",
    }
}

_SUMMARY_PUBLIC_REASON_ALIASES.update(
    {
        "meeting_not_found": "summary_dependency_unavailable",
        "summary_candidate_unavailable": "summary_generation_blocked",
        "summary_candidate_terminal": "summary_generation_blocked",
        "summary_candidate_expired": "summary_generation_deferred",
        "summary_same_format_noop": "summary_generation_blocked",
        "summary_refresh_intent_missing": "summary_generation_blocked",
        "summary_refresh_intent_invalid": "summary_generation_blocked",
        "summary_source_unavailable": "summary_source_not_ready",
        "summary_source_revision_unavailable": "summary_source_not_ready",
        "summary_transcript_unavailable": "transcript_generation_failed",
        "summary_source_result_stale": "summary_source_revision_stale",
        "summary_transcript_changed": "summary_source_revision_stale",
        "outcome_transcript_changed": "summary_source_revision_stale",
        "summary_response_invalid": "summary_result_invalid",
        "generation_call_content_incomplete": "summary_result_invalid",
        "generation_call_content_hash_mismatch": "summary_result_invalid",
        "summary_prompt_not_selected": "summary_prompt_revoked",
        "summary_prompt_snapshot_corrupt": "summary_prompt_revoked",
        "summary_prompt_snapshot_invalid": "summary_prompt_revoked",
        "summary_prompt_not_pinned": "summary_prompt_revoked",
        "summary_prompt_contract_incompatible": "summary_prompt_revoked",
        "summary_prompt_resolution_conflict": "summary_prompt_revoked",
        "summary_provider_outcome_ambiguous": "summary_generation_ambiguous",
        "litellm_outcome_ambiguous": "summary_generation_ambiguous",
        "summary_provider_attempt_not_retryable": "summary_generation_blocked",
        "verified_runtime_unavailable": "summary_dependency_unavailable",
        "generation_call_not_completed": "summary_dependency_unavailable",
        "summary_generation_unavailable": "summary_dependency_unavailable",
        "summary_dispatch_unavailable": "summary_dependency_unavailable",
        "summary_generation_retries_exhausted": "summary_dependency_unavailable",
        "summary_dispatch_retries_exhausted": "summary_dependency_unavailable",
        "langfuse_prompt_unavailable": "summary_dependency_unavailable",
        "langfuse_credential_unavailable": "summary_dependency_unavailable",
        "prompt_snapshot_export_unavailable": "summary_dependency_unavailable",
        "litellm_endpoint_unavailable": "summary_dependency_unavailable",
        "litellm_unavailable": "summary_dependency_unavailable",
        "litellm_retryable_response": "summary_dependency_unavailable",
        "litellm_authentication_failed": "summary_dependency_unavailable",
        "litellm_credential_unavailable": "summary_dependency_unavailable",
        "litellm_not_configured": "summary_dependency_unavailable",
        "summary_template_unavailable": "summary_type_unavailable",
        "summary_template_snapshot_invalid": "summary_type_unavailable",
        "summary_type_idempotency_conflict": "summary_revision_conflict",
        "summary_generation_forbidden": "summary_generation_blocked",
    }
)


_SUMMARY_PUBLIC_CODE_STATUS = {
    "summary_dependency_unavailable": 503,
    "summary_type_not_found": 404,
    "summary_generation_blocked": 403,
}


_SUMMARY_INTERNAL_REASON_STATUS = {
    "meeting_not_found": 404,
    "summary_candidate_unavailable": 404,
    "summary_generation_forbidden": 403,
}


def _raise_summary_problem(exc: OutcomeGenerationTerminalError) -> None:
    # Never serialize an exception message here: provider failures and
    # validation errors may contain transcript, prompt or raw response data.
    raw_code = exc.args[0] if len(exc.args) == 1 and isinstance(exc.args[0], str) else None
    code = _SUMMARY_PUBLIC_REASON_ALIASES.get(raw_code, "summary_dependency_unavailable")
    status_code = _SUMMARY_INTERNAL_REASON_STATUS.get(
        raw_code,
        _SUMMARY_PUBLIC_CODE_STATUS.get(code, 409),
    )
    raise ProblemDetail(
        status=status_code,
        code=code,
        title="Summary request could not be completed",
    )
