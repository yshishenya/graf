from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.api.schemas import (
    AbortUploadRequest,
    CalendarUploadSessionProof,
    CreateCalendarUploadSessionRequest,
    CreateMediaRevisionUploadSessionRequest,
    CreateMeetingRequest,
    CreateUploadSessionRequest,
    DeletionRequestResponse,
    DesktopRecordingSyncStateResponse,
    DesktopStorageStatusResponse,
    FinalizeUploadRequest,
    FinalizeUploadResponse,
    ManualMediaUploadResponse,
    MediaRevisionSummary,
    MediaRevisionUploadSessionResponse,
    MeetingCalendarContextSummary,
    MeetingResponse,
    MissingRange,
    MissingRangesResponse,
    OriginCancellationReceipt,
    OriginCancellationRequest,
    Problem,
    RecordingLifecycleEntry,
    RecordingLifecycleLookup,
    SafeClientText,
    StrictCalendarMeetingRequest,
    UploadPartResponse,
    UploadSessionResponse,
)
from twobrain_rec_server.api.upload_stream import (
    MANUAL_MEDIA_UPLOAD_OPENAPI_EXTRA,
    read_bounded_upload_body,
    read_manual_media_upload_body,
)
from twobrain_rec_server.auth.context import TenantScope
from twobrain_rec_server.auth.dependencies import (
    get_device_context,
    get_principal,
    get_tenant_scope,
    require_web_csrf,
)
from twobrain_rec_server.billing.storage_status import desktop_storage_status
from twobrain_rec_server.cabinet.access import enforce_share_rate_limit
from twobrain_rec_server.db.models import RecordingCalendarContextLink
from twobrain_rec_server.db.tenant_context import apply_tenant_scope
from twobrain_rec_server.deletion.origin_cancellation import cancel_recording_origin
from twobrain_rec_server.domain.statuses import ProcessingStatus, TrackRole
from twobrain_rec_server.i18n import t
from twobrain_rec_server.ingest.desktop_status import upload_session_desktop_status
from twobrain_rec_server.ingest.desktop_sync import (
    get_desktop_recording_sync_state,
    lookup_recording_lifecycle,
)
from twobrain_rec_server.ingest.finalize import finalize_upload
from twobrain_rec_server.ingest.lifecycle import abort_upload_session
from twobrain_rec_server.ingest.manual_media_upload import accept_manual_media_upload
from twobrain_rec_server.ingest.meetings import create_or_get_meeting
from twobrain_rec_server.ingest.parts import accept_part, get_session_for_tenant
from twobrain_rec_server.ingest.policy import IngestLimitViolation
from twobrain_rec_server.ingest.processing_dispatch import dispatch_processing_after_finalize
from twobrain_rec_server.ingest.ranges import missing_ranges_for_expected_sizes
from twobrain_rec_server.ingest.sessions import (
    create_media_revision_upload_session,
    create_upload_session,
)
from twobrain_rec_server.ingest.status import get_calendar_upload_session_proof
from twobrain_rec_server.normalization.pickup import (
    dispatch_normalization_after_accepted_commit,
)
from twobrain_rec_server.processing.status import get_content_safe_processing_status
from twobrain_rec_server.storage.minio_client import get_storage

PROBLEM_RESPONSES = {
    400: {"model": Problem, "description": "Bad request"},
    401: {"model": Problem, "description": "Unauthorized"},
    403: {"model": Problem, "description": "Forbidden"},
    404: {"model": Problem, "description": "Not found"},
    409: {"model": Problem, "description": "Conflict"},
    413: {"model": Problem, "description": "Payload too large"},
    422: {"model": Problem, "description": "Validation error"},
    503: {"model": Problem, "description": "Dependency unavailable"},
}

router = APIRouter(prefix="/api/v1", tags=["ingest"], responses=PROBLEM_RESPONSES)


TenantDependency = Depends(get_tenant_scope)
PrincipalDependency = Depends(get_principal)
DeviceDependency = Depends(get_device_context)


WebCSRFDependency = Depends(require_web_csrf)


async def get_request_db_session(
    request: Request,
    tenant_scope: TenantScope = TenantDependency,
):
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if sessionmaker is None:
        yield None
        return
    async with sessionmaker() as session:
        session.info["share_rate_limit_sessionmaker"] = sessionmaker
        await apply_tenant_scope(session, tenant_scope)
        yield session


def get_request_storage(request: Request) -> object:
    storage = getattr(request.app.state, "storage", None)
    if storage is None:
        storage = get_storage(request.app.state.settings)
        request.app.state.storage = storage
    return storage


DbDependency = Depends(get_request_db_session)
StorageDependency = Depends(get_request_storage)


async def commit_if_available(db: AsyncSession | None) -> None:
    if db is not None:
        await db.commit()


def meeting_response(
    meeting: object,
    calendar_context: RecordingCalendarContextLink | None = None,
    *,
    processing_status: ProcessingStatus | str | None = None,
) -> MeetingResponse:
    media_revision = MediaRevisionSummary(
        media_revision_id=meeting.media_revision_id,
        local_media_revision_id=meeting.local_media_revision_id,
        revision_number=getattr(meeting, "media_revision_number", 1),
        source_kind=meeting.media_revision_source_kind,
        status=meeting.media_revision_status,
    )
    return MeetingResponse(
        meeting_id=meeting.id,
        workspace_id=meeting.workspace_id,
        local_recording_id=meeting.local_recording_id,
        local_media_revision_id=meeting.local_media_revision_id,
        title=meeting.title,
        title_source=meeting.title_source,
        media_revision=media_revision,
        status=meeting.status,
        processing_status=processing_status or meeting.processing_status,
        started_at=meeting.started_at,
        ended_at=meeting.ended_at,
        recording_display_timezone_offset_minutes=meeting.recording_display_timezone_offset_minutes,
        calendar_context=_meeting_calendar_context_summary(calendar_context),
        created_at=meeting.created_at,
    )


async def content_safe_meeting_response(
    db: AsyncSession | None,
    meeting: object,
    calendar_context: RecordingCalendarContextLink | None = None,
) -> MeetingResponse:
    projection = (
        await get_content_safe_processing_status(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
        )
        if db is not None
        else None
    )
    return meeting_response(
        meeting,
        calendar_context,
        processing_status=projection.state if projection is not None else None,
    )


def _meeting_calendar_context_summary(
    context: RecordingCalendarContextLink | None,
) -> MeetingCalendarContextSummary | None:
    if context is None:
        return None
    labels = {
        "matched_auto": t("Из календаря", "From calendar"),
        "matched_user": t("Выбрано из календаря", "Selected from calendar"),
        "ambiguous": t("Нужно выбрать встречу", "Choose a meeting"),
        "declined_by_user": t("Без календаря", "No calendar"),
        "cleared_by_user": t("Контекст календаря удален", "Calendar context removed"),
    }
    return MeetingCalendarContextSummary(
        state=context.context_state,
        label=labels.get(context.context_state, t("Без контекста календаря", "No calendar context")),
        title_source=context.title_source,
        needs_owner_action=context.context_state == "ambiguous",
    )


def session_response(session: object) -> UploadSessionResponse:
    accepted: dict[str, int] = {}
    for (role, _part_number), part in session.parts.items():
        accepted[role.value] = accepted.get(role.value, 0) + part.byte_length
    desktop = upload_session_desktop_status(session.status)
    return UploadSessionResponse(
        session_id=session.id,
        meeting_id=session.meeting_id,
        media_revision_id=session.media_revision_id,
        status=session.status,
        upload_strategy=session.upload_strategy,
        expires_at=session.expires_at,
        expected_tracks=session.expected_track_roles,
        expected_track_sizes=session.expected_track_sizes,
        accepted_bytes_by_track=accepted,
        processing_status=session.processing_status,
        archive_audio=getattr(session, "archive_audio", True),
        desktop_label=desktop.label,
        desktop_truth_rule=desktop.truth_rule,
    )


def media_revision_summary(revision: object) -> MediaRevisionSummary:
    return MediaRevisionSummary(
        media_revision_id=revision.id,
        local_media_revision_id=revision.local_media_revision_id,
        revision_number=revision.revision_number,
        source_kind=revision.source_kind,
        status=revision.status,
        manifest_sha256=revision.manifest_sha256,
        track_sha256_by_role=revision.track_sha256_by_role or {},
    )


@router.post(
    "/meetings",
    response_model=MeetingResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def create_meeting(
    payload: CreateMeetingRequest,
    request: Request,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> MeetingResponse:
    return await _create_meeting_response(payload, request, tenant_scope, db)


@router.post(
    "/desktop/meetings/with-calendar-context",
    response_model=MeetingResponse,
    dependencies=[PrincipalDependency, DeviceDependency, Depends(require_web_csrf)],
)
async def create_meeting_with_calendar_context(
    payload: StrictCalendarMeetingRequest,
    request: Request,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> MeetingResponse:
    return await _create_meeting_response(
        payload, request, tenant_scope, db, require_explicit_calendar_match=True,
    )


async def _create_meeting_response(
    payload: CreateMeetingRequest,
    request: Request,
    tenant_scope: TenantScope,
    db: AsyncSession | None,
    *,
    require_explicit_calendar_match: bool = False,
) -> MeetingResponse:
    try:
        meeting = await create_or_get_meeting(
            settings=request.app.state.settings,
            tenant_scope=tenant_scope,
            db=db,
            local_recording_id=payload.local_recording_id,
            local_media_revision_id=payload.local_media_revision_id,
            duration_seconds=payload.duration_seconds,
            title=payload.title,
            title_source=payload.title_source,
            file_stem=payload.file_stem,
            started_at=payload.started_at,
            ended_at=payload.ended_at,
            recording_display_timezone_offset_minutes=payload.recording_display_timezone_offset_minutes,
            media_revision_source_kind=payload.source_kind,
            media_scribe_source_mode=payload.media_scribe_source_mode,
            calendar_match_attempt_id=payload.calendar_match_attempt_id,
            consume_calendar_context=True,
            require_explicit_calendar_match=require_explicit_calendar_match,
            requested_language=payload.language,
        )
    except IngestLimitViolation as exc:
        raise ProblemDetail(
            status=400,
            code=exc.code,
            title="Ingest limit exceeded",
            detail=f"{exc.limit_name}={exc.limit_value}, actual={exc.actual_value}",
        ) from exc
    calendar_context = None
    if db is not None:
        calendar_context = await db.scalar(
            select(RecordingCalendarContextLink).where(
                RecordingCalendarContextLink.workspace_id == tenant_scope.workspace_id,
                RecordingCalendarContextLink.meeting_id == meeting.id,
            )
        )
    response = await content_safe_meeting_response(db, meeting, calendar_context)
    await commit_if_available(db)
    return response


@router.post(
    "/media-uploads",
    response_model=ManualMediaUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[PrincipalDependency, DeviceDependency, WebCSRFDependency],
    openapi_extra=MANUAL_MEDIA_UPLOAD_OPENAPI_EXTRA,
)
async def create_manual_media_upload(
    request: Request,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
    storage: object = StorageDependency,
) -> ManualMediaUploadResponse:
    upload = await read_manual_media_upload_body(
        request,
        max_file_bytes=request.app.state.settings.max_upload_part_bytes,
        spool_memory_bytes=request.app.state.settings.max_upload_spool_memory_bytes,
    )
    result = await accept_manual_media_upload(
        settings=request.app.state.settings,
        db=db,
        tenant_scope=tenant_scope,
        storage=storage,
        file=upload.file,
        filename=upload.filename,
        content_type=upload.content_type,
        duration_seconds=upload.duration_seconds,
        title=upload.title,
        local_recording_id=upload.local_recording_id,
        temporal_client=getattr(request.app.state, "temporal_client", None),
        archive_audio=upload.archive_audio,
        requested_language=upload.language,
    )
    await commit_if_available(db)
    return ManualMediaUploadResponse(
        meeting=await content_safe_meeting_response(db, result.meeting, result.calendar_context),
        upload_session=session_response(result.upload_session),
        object_count=result.object_count,
        workflow_started=result.processing.workflow_started,
        mediascribe_job_created=result.processing.mediascribe_job_created,
    )


@router.get(
    "/desktop/recordings/{local_recording_id}/sync-state",
    response_model=DesktopRecordingSyncStateResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_recording_sync_state(
    local_recording_id: str,
    request: Request,
    response: Response,
    local_media_revision_id: str | None = Query(default=None),
    include_calendar_match_receipt: bool = Query(default=False),
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
    storage: object = StorageDependency,
) -> DesktopRecordingSyncStateResponse:
    response.headers["Cache-Control"] = "no-store"
    return await get_desktop_recording_sync_state(
        tenant_scope=tenant_scope,
        db=db,
        local_recording_id=local_recording_id,
        local_media_revision_id=local_media_revision_id,
        include_calendar_match_receipt=include_calendar_match_receipt,
        settings=request.app.state.settings,
        storage=storage,
    )


@router.get(
    "/desktop/storage/status",
    response_model=DesktopStorageStatusResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
    tags=["billing"],
)
async def get_desktop_storage_status(
    request: Request,
    response: Response,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> DesktopStorageStatusResponse:
    response.headers["Cache-Control"] = "no-store"
    return await desktop_storage_status(
        db,
        tenant_scope=tenant_scope,
        settings=request.app.state.settings,
    )


@router.get("/desktop/notification-context", dependencies=[PrincipalDependency, DeviceDependency])
async def get_notification_context(response: Response, tenant_scope: TenantScope = TenantDependency) -> dict[str, str | int]:
    response.headers["Cache-Control"] = "no-store"
    return {"user_id": str(tenant_scope.user_id), "workspace_id": str(tenant_scope.workspace_id), "recording_deletion_protocol_version": 1}


@router.post(
    "/meetings/{meeting_id}/upload-sessions",
    response_model=UploadSessionResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def create_session(
    meeting_id: UUID,
    payload: CreateUploadSessionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> UploadSessionResponse:
    session = await create_upload_session(
        settings=request.app.state.settings,
        tenant_scope=tenant_scope,
        db=db,
        meeting_id=meeting_id,
        expected_track_roles=payload.expected_tracks,
        expected_track_sizes=payload.expected_track_sizes,
        idempotency_key=idempotency_key,
    )
    await commit_if_available(db)
    return session_response(session)


@router.post(
    "/desktop/meetings/{meeting_id}/upload-sessions",
    response_model=UploadSessionResponse,
    dependencies=[PrincipalDependency, DeviceDependency, Depends(require_web_csrf)],
)
async def create_calendar_upload_session(
    meeting_id: UUID,
    payload: CreateCalendarUploadSessionRequest,
    request: Request,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=240)],
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> UploadSessionResponse:
    session = await create_upload_session(
        settings=request.app.state.settings,
        tenant_scope=tenant_scope,
        db=db,
        meeting_id=meeting_id,
        expected_track_roles=payload.expected_tracks,
        expected_track_sizes=payload.expected_track_sizes,
        idempotency_key=idempotency_key,
        calendar_pin=(payload.expected_media_revision_id, payload.calendar_match_attempt_id),
    )
    await commit_if_available(db)
    return session_response(session)


@router.get(
    "/desktop/meetings/{meeting_id}/upload-sessions/{session_id}",
    response_model=CalendarUploadSessionProof,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_calendar_upload_session(
    meeting_id: UUID,
    session_id: UUID,
    expected_media_revision_id: UUID,
    response: Response,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> CalendarUploadSessionProof:
    response.headers["Cache-Control"] = "no-store"
    return await get_calendar_upload_session_proof(meeting_id, session_id, expected_media_revision_id, tenant_scope, db)


@router.post(
    "/meetings/{meeting_id}/media-revisions/upload-sessions",
    response_model=MediaRevisionUploadSessionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def create_media_revision_session(
    meeting_id: UUID,
    payload: CreateMediaRevisionUploadSessionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> MediaRevisionUploadSessionResponse:
    revision, session = await create_media_revision_upload_session(
        settings=request.app.state.settings,
        tenant_scope=tenant_scope,
        db=db,
        meeting_id=meeting_id,
        local_media_revision_id=payload.local_media_revision_id,
        source_kind=payload.source_kind,
        duration_seconds=payload.duration_seconds,
        expected_track_roles=payload.expected_tracks or None,
        expected_track_sizes=payload.expected_track_sizes,
        idempotency_key=idempotency_key,
    )
    await commit_if_available(db)
    return MediaRevisionUploadSessionResponse(
        media_revision=media_revision_summary(revision),
        upload_session=session_response(session),
    )


@router.put(
    "/upload-sessions/{session_id}/tracks/{track_role}/parts/{part_number}",
    response_model=UploadPartResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def put_part(
    session_id: UUID,
    track_role: TrackRole,
    part_number: int,
    request: Request,
    x_byte_offset: int = Header(alias="X-Byte-Offset"),
    x_content_sha256: str = Header(alias="X-Content-SHA256"),
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
    storage: object = StorageDependency,
) -> UploadPartResponse:
    data = await read_bounded_upload_body(
        request,
        expected_sha256=x_content_sha256,
        max_bytes=request.app.state.settings.max_upload_part_bytes,
        spool_memory_bytes=request.app.state.settings.max_upload_spool_memory_bytes,
    )
    part = await accept_part(
        settings=request.app.state.settings,
        tenant_scope=tenant_scope,
        db=db,
        storage=storage,
        session_id=session_id,
        track_role=track_role,
        part_number=part_number,
        byte_offset=x_byte_offset,
        content_sha256=x_content_sha256,
        data=data,
    )
    await commit_if_available(db)
    return UploadPartResponse(
        session_id=session_id,
        track_role=part.track_role,
        part_number=part.part_number,
        byte_offset=part.byte_offset,
        byte_length=part.byte_length,
        sha256=part.sha256,
    )


@router.get(
    "/upload-sessions/{session_id}",
    response_model=UploadSessionResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_session(
    session_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> UploadSessionResponse:
    return session_response(await get_session_for_tenant(session_id, tenant_scope, db))


@router.get(
    "/upload-sessions/{session_id}/missing-ranges",
    response_model=MissingRangesResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def get_missing_ranges(
    session_id: UUID,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> MissingRangesResponse:
    session = await get_session_for_tenant(session_id, tenant_scope, db)
    expected = session.expected_track_sizes or {
        role: sum(
            part.byte_length for (part_role, _), part in session.parts.items() if part_role == role
        )
        for role in session.expected_track_roles
    }
    ranges = missing_ranges_for_expected_sizes(session, expected)
    return MissingRangesResponse(
        session_id=session.id,
        missing_ranges_by_track={
            role: [MissingRange(start=start, end=end) for start, end in role_ranges]
            for role, role_ranges in ranges.items()
            if role_ranges
        },
    )


@router.post(
    "/upload-sessions/{session_id}/abort",
    response_model=UploadSessionResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def abort_session(
    session_id: UUID,
    payload: AbortUploadRequest,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
) -> UploadSessionResponse:
    session = await abort_upload_session(
        tenant_scope=tenant_scope, db=db, session_id=session_id, reason=payload.reason
    )
    await commit_if_available(db)
    return session_response(session)


@router.post(
    "/upload-sessions/{session_id}/finalize",
    response_model=FinalizeUploadResponse,
    dependencies=[PrincipalDependency, DeviceDependency],
)
async def finalize_session(
    session_id: UUID,
    payload: FinalizeUploadRequest,
    request: Request,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
    storage: object = StorageDependency,
) -> FinalizeUploadResponse:
    meeting, session = await finalize_upload(
        settings=request.app.state.settings,
        tenant_scope=tenant_scope,
        db=db,
        session_id=session_id,
        manifest_sha256=payload.manifest_sha256,
        tracks=payload.tracks,
        storage=storage,
        archive_audio=payload.archive_audio,
        processing_requested=request.app.state.settings.processing_enabled,
    )
    await commit_if_available(db)
    from twobrain_rec_server.workflows.temporal_client import get_app_temporal_client

    temporal_client = await get_app_temporal_client(request.app)
    if session.archive_audio:
        await dispatch_normalization_after_accepted_commit(
            db=db,
            settings=request.app.state.settings,
            tenant_scope=tenant_scope,
            media_revision_id=session.media_revision_id or meeting.media_revision_id,
            temporal_client=temporal_client,
        )
    processing = await dispatch_processing_after_finalize(
        db=db,
        settings=request.app.state.settings,
        tenant_scope=tenant_scope,
        meeting=meeting,
        session=session,
        temporal_client=temporal_client,
    )
    await commit_if_available(db)
    return FinalizeUploadResponse(
        meeting=await content_safe_meeting_response(db, meeting),
        upload_session=session_response(session),
        object_count=len(session.parts),
        workflow_started=processing.workflow_started,
        mediascribe_job_created=processing.mediascribe_job_created,
    )


@router.post(
    "/desktop/recordings/{local_recording_id}/deletion-requests",
    response_model=DeletionRequestResponse | OriginCancellationReceipt,
    status_code=202,
    dependencies=[PrincipalDependency, DeviceDependency, Depends(require_web_csrf)],
)
async def cancel_desktop_recording(
    local_recording_id: Annotated[SafeClientText, Path(min_length=1, max_length=240)],
    payload: OriginCancellationRequest,
    request: Request,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
    storage: object = StorageDependency,
):
    if db is None:
        raise ProblemDetail(status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable")
    await enforce_share_rate_limit(
        db, workspace_id=tenant_scope.workspace_id, user_id=tenant_scope.user_id,
        device_id=tenant_scope.device_id, action_key="recording_deletion",
    )
    from twobrain_rec_server.workflows.temporal_client import get_app_temporal_client

    receipt = await cancel_recording_origin(
        db, scope=tenant_scope, local_recording_id=local_recording_id,
        confirmation_boundary=payload.confirmation_boundary, storage=storage,
        backup_expiry_days=request.app.state.settings.retention_backup_expiry_days,
        local_buffer_expiry_days=request.app.state.settings.retention_local_buffer_expiry_days,
        temporal_client=await get_app_temporal_client(request.app),
    )
    await db.commit()
    return receipt


@router.post(
    "/desktop/recordings/lifecycle",
    response_model=list[RecordingLifecycleEntry],
    dependencies=[PrincipalDependency, DeviceDependency, Depends(require_web_csrf)],
)
async def recording_lifecycle_lookup_route(
    payload: RecordingLifecycleLookup,
    response: Response,
    tenant_scope: TenantScope = TenantDependency,
    db: AsyncSession | None = DbDependency,
):
    if db is None:
        raise ProblemDetail(status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable")
    response.headers["Cache-Control"] = "no-store"
    return await lookup_recording_lifecycle(db, tenant_scope, payload)
