from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.api.schemas import (
    CustodyIncidentReadModel,
    CustodyReadModel,
    DesktopCalendarMatchReceipt,
    DesktopPlaybackProof,
    DesktopRecordingSyncStateResponse,
    DesktopSyncConflict,
    DesktopSyncFinalizedUploadState,
    DesktopSyncMeetingState,
    DesktopSyncProcessingState,
    DesktopSyncRetentionState,
    DesktopSyncReviewState,
    DesktopSyncUploadSessionState,
    MediaRevisionSummary,
    MissingRange,
)
from twobrain_rec_server.auth.context import TenantScope
from twobrain_rec_server.cabinet.access import AccessDecision
from twobrain_rec_server.cabinet.egress import desktop_playback_proof
from twobrain_rec_server.calendar.matching import (
    active_calendar_match_access,
    explicit_calendar_match_state,
)
from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.models import (
    MediaRevision,
    ProcessingResult,
    ProcessingWorkflow,
    RecordingCalendarMatchAttempt,
)
from twobrain_rec_server.db.models import Meeting as MeetingModel
from twobrain_rec_server.deletion.retention import retention_projection
from twobrain_rec_server.domain.statuses import (
    CustodyMetadataSafety,
    CustodyNormalUserAction,
    CustodyOwner,
    CustodyProcessingState,
    CustodyRetryClass,
    CustodyState,
    CustodyUploadState,
    DeletionState,
    MediaRevisionStatus,
    MeetingStatus,
    ProcessingAvailabilityStatus,
    ProcessingResultStatus,
    ProcessingStatus,
    RetentionPolicyState,
    SyncConflictState,
    UploadSessionStatus,
)
from twobrain_rec_server.ingest.media_revisions import normalize_initial_local_media_revision_id
from twobrain_rec_server.ingest.ranges import missing_ranges_for_expected_sizes
from twobrain_rec_server.ingest.store import (
    FinalizedUploadCustody,
    MeetingRecord,
    UploadSessionRecord,
    finalized_upload_custody_for_revision,
    load_active_upload_session_for_meeting,
    load_meeting_record,
    load_upload_session_record,
    persist_meeting,
    persist_upload_session,
    preferred_meeting_revision,
    restore_meeting_after_upload_session_lifecycle,
)
from twobrain_rec_server.outcomes.progress import summary_progress
from twobrain_rec_server.processing import store as processing_store
from twobrain_rec_server.processing.fences import lock_meeting_fence, meeting_is_deleted_or_deleting
from twobrain_rec_server.processing.results import (
    effective_processing_result_query,
    result_is_terminal_input,
)


def _utc_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _accepted_bytes_by_track(session: UploadSessionRecord | None) -> dict[str, int]:
    if session is None:
        return {}
    accepted: dict[str, int] = {}
    for (role, _part_number), part in session.parts.items():
        accepted[role.value] = accepted.get(role.value, 0) + part.byte_length
    return accepted


def _missing_ranges_by_track(session: UploadSessionRecord | None) -> dict[str, list[MissingRange]]:
    if session is None:
        return {}
    ranges = missing_ranges_for_expected_sizes(session, session.expected_track_sizes)
    return {
        role.value: [MissingRange(start=start, end=end) for start, end in role_ranges]
        for role, role_ranges in ranges.items()
    }


def _conflict(
    state: SyncConflictState,
    *,
    reason: str,
    next_action: str,
) -> DesktopSyncConflict:
    return DesktopSyncConflict(state=state, reason=reason, next_action=next_action)


def _first_blocking_conflict(*conflicts: DesktopSyncConflict) -> DesktopSyncConflict:
    for conflict in conflicts:
        if conflict.state != SyncConflictState.NONE:
            return conflict
    return DesktopSyncConflict()


def _safe_deletion_state(value: str | None) -> DeletionState:
    try:
        return DeletionState(value or DeletionState.NONE.value)
    except ValueError:
        return DeletionState.NONE


async def _load_meeting_model(db: AsyncSession | None, meeting_id: object) -> MeetingModel | None:
    if db is None:
        return None
    return await db.get(MeetingModel, meeting_id)


def _deletion_state_for_model(model: MeetingModel | None) -> DeletionState:
    if model is None:
        return DeletionState.NONE
    if model.deleted_at is not None:
        return DeletionState.DELETING
    return _safe_deletion_state(model.deletion_state)


def _sync_access_decision(access_state: str) -> AccessDecision:
    return AccessDecision(
        state=access_state,
        label=access_state,
        reason=None,
        can_view=access_state == "owner",
        can_share=False,
        can_manage_team_visibility=False,
        can_download=False,
        can_export=False,
    )


def _metadata_conflict(*, expected_revision_id: str, actual_revision_id: str | None) -> DesktopSyncConflict:
    if actual_revision_id == expected_revision_id:
        return DesktopSyncConflict()
    return _conflict(
        SyncConflictState.SERVER_EXPECTED_METADATA_MISMATCH,
        reason="media_revision_conflict",
        next_action="manual_review",
    )


def _access_conflict(*, tenant_scope: TenantScope, meeting: object) -> tuple[str, DesktopSyncConflict]:
    if meeting.created_by_user_id != tenant_scope.user_id:
        return (
            "access_revoked",
            _conflict(
                SyncConflictState.ACCESS_REVOKED,
                reason="access_revoked",
                next_action="sign_in_again",
            ),
        )
    return ("owner", DesktopSyncConflict())


def _session_device_conflict(
    *,
    tenant_scope: TenantScope,
    session: UploadSessionRecord | None,
) -> DesktopSyncConflict:
    if session is None or session.device_id == tenant_scope.device_id:
        return DesktopSyncConflict()
    if session.status in {
        UploadSessionStatus.FINALIZED,
        UploadSessionStatus.DEGRADED,
        UploadSessionStatus.FAILED,
        UploadSessionStatus.ABORTED,
        UploadSessionStatus.EXPIRED,
    }:
        return DesktopSyncConflict()
    return _conflict(
        SyncConflictState.STALE_DEVICE_IDENTITY,
        reason="stale_device_identity",
        next_action="reauthenticate_device",
    )


def _deletion_conflict(*, deletion_state: DeletionState, media_revision_status: MediaRevisionStatus) -> DesktopSyncConflict:
    if deletion_state != DeletionState.NONE or media_revision_status == MediaRevisionStatus.DELETED:
        return _conflict(
            SyncConflictState.SERVER_MEETING_DELETED,
            reason="server_meeting_deleted",
            next_action="stop_upload",
        )
    return DesktopSyncConflict()


def _processing_conflict(status: ProcessingStatus) -> DesktopSyncConflict:
    if status in {ProcessingStatus.FAILED_RETRYABLE, ProcessingStatus.FAILED_TERMINAL, ProcessingStatus.CANCELED}:
        return _conflict(
            SyncConflictState.PROCESSING_FAILED,
            reason="processing_failed",
            next_action="contact_operator",
        )
    if status == ProcessingStatus.BLOCKED:
        return _conflict(
            SyncConflictState.PROCESSING_BLOCKED,
            reason="processing_blocked",
            next_action="contact_operator",
        )
    return DesktopSyncConflict()


def _status_value(status: object) -> str:
    return str(getattr(status, "value", status))


def _processing_status(status: object) -> ProcessingStatus:
    try:
        return ProcessingStatus(_status_value(status))
    except ValueError:
        return ProcessingStatus.BLOCKED


def _transcript_artifact_available(result: ProcessingResult | None) -> bool:
    return bool(
        result is not None
        and result.status == ProcessingResultStatus.IMPORTED.value
        and result.transcript_status == ProcessingAvailabilityStatus.AVAILABLE.value
        and result.segment_count > 0
    )


def _transcript_available(result: ProcessingResult | None) -> bool:
    return bool(
        _transcript_artifact_available(result)
        and _diarization_available(result)
    )


def _diarization_available(result: ProcessingResult | None) -> bool:
    return bool(
        result is not None
        and result.status == ProcessingResultStatus.IMPORTED.value
        and result.diarization_status == ProcessingAvailabilityStatus.AVAILABLE.value
        and result.diarization_segment_count > 0
    )


def _desktop_review_status(
    *,
    meeting: object,
    result: ProcessingResult | None,
    processing_status: ProcessingStatus,
    processing_workflow_id: object | None,
    replacement_active: bool = False,
) -> str:
    if processing_status in {
        ProcessingStatus.FAILED_RETRYABLE,
        ProcessingStatus.FAILED_TERMINAL,
    }:
        return "failed"
    if replacement_active:
        return "processing"
    has_transcript = _transcript_artifact_available(result)
    has_diarization = _diarization_available(result)
    if (
        processing_status == ProcessingStatus.PROCESSED
        and has_transcript != has_diarization
    ):
        # A terminal processing attempt that produced only one artifact is a
        # failed/incomplete review state, matching the cabinet projection.
        return "failed"
    latest_attempt_has_effective_result = bool(
        result is not None
        and processing_workflow_id is not None
        and result.processing_workflow_id == processing_workflow_id
    )
    if processing_workflow_id is not None and not latest_attempt_has_effective_result:
        lifecycle_status = processing_status.value
        if lifecycle_status in {
            ProcessingStatus.PENDING_PROCESSING.value,
            ProcessingStatus.STARTING.value,
            ProcessingStatus.WORKFLOW_STARTED.value,
            ProcessingStatus.SUBMITTING.value,
            ProcessingStatus.SUBMITTED.value,
            ProcessingStatus.POLLING.value,
            ProcessingStatus.IMPORTING.value,
            ProcessingStatus.WAITING_RETRY.value,
        }:
            return "processing"
        if lifecycle_status in {
            ProcessingStatus.FAILED_RETRYABLE.value,
            ProcessingStatus.FAILED_TERMINAL.value,
            ProcessingStatus.PROCESSED.value,
        }:
            return "failed"
        if lifecycle_status == ProcessingStatus.BLOCKED.value:
            return "blocked"
    if has_transcript and has_diarization:
        return "ready"
    if has_transcript or has_diarization:
        return "partial"

    lifecycle_status = processing_status.value
    if lifecycle_status in {
        ProcessingStatus.PENDING_PROCESSING.value,
        ProcessingStatus.STARTING.value,
        ProcessingStatus.WORKFLOW_STARTED.value,
        ProcessingStatus.SUBMITTING.value,
        ProcessingStatus.SUBMITTED.value,
        ProcessingStatus.POLLING.value,
        ProcessingStatus.IMPORTING.value,
        ProcessingStatus.WAITING_RETRY.value,
    }:
        return "processing"
    if lifecycle_status == ProcessingStatus.NOT_SUBMITTED.value:
        return "submitted"
    if lifecycle_status == ProcessingStatus.BLOCKED.value:
        return "blocked"
    if lifecycle_status in {ProcessingStatus.FAILED_RETRYABLE.value, ProcessingStatus.FAILED_TERMINAL.value}:
        return "failed"
    if lifecycle_status == ProcessingStatus.CANCELED.value:
        return "unavailable"

    meeting_status = _status_value(meeting.status)
    if meeting_status == MeetingStatus.DRAFT.value:
        return "local_only"
    if meeting_status == MeetingStatus.UPLOADING.value:
        return "uploading"
    if meeting_status in {MeetingStatus.FAILED.value, MeetingStatus.DEGRADED.value}:
        return "failed"
    return "unavailable"


async def _latest_processing_workflow(
    db: AsyncSession | None,
    *,
    workspace_id: object,
    meeting_id: object,
    media_revision_id: object | None,
) -> ProcessingWorkflow | None:
    if db is None:
        return None
    return await processing_store.get_processing_workflow(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        media_revision_id=media_revision_id,
    )


async def _latest_processing_result(
    db: AsyncSession | None,
    *,
    workspace_id: object,
    meeting_id: object,
    media_revision_id: object | None,
    processing_workflow_id: object | None = None,
) -> ProcessingResult | None:
    del processing_workflow_id  # Retained for compatible internal callers; selection is revision-wide.
    if db is None or media_revision_id is None:
        return None
    return await db.scalar(
        effective_processing_result_query(
            workspace_id=workspace_id,
            meeting_id=meeting_id,
            media_revision_id=media_revision_id,
        )
    )


def _review_available(
    conflict: DesktopSyncConflict,
    processing_status: ProcessingStatus,
) -> bool:
    if conflict.state in {
        SyncConflictState.SERVER_MEETING_DELETED,
        SyncConflictState.ACCESS_REVOKED,
        SyncConflictState.STALE_DEVICE_IDENTITY,
        SyncConflictState.SERVER_EXPECTED_METADATA_MISMATCH,
        SyncConflictState.DEPENDENCY_UNAVAILABLE,
    }:
        return False
    return processing_status != ProcessingStatus.CANCELED


def _custody_processing_state(status: ProcessingStatus) -> CustodyProcessingState:
    if status in {
        ProcessingStatus.PENDING_PROCESSING,
        ProcessingStatus.STARTING,
        ProcessingStatus.WORKFLOW_STARTED,
        ProcessingStatus.SUBMITTING,
        ProcessingStatus.SUBMITTED,
    }:
        return CustodyProcessingState.PENDING_PROCESSING
    if status in {ProcessingStatus.POLLING, ProcessingStatus.IMPORTING}:
        return CustodyProcessingState.PROCESSING
    if status == ProcessingStatus.PROCESSED:
        return CustodyProcessingState.PROCESSED
    if status == ProcessingStatus.BLOCKED:
        return CustodyProcessingState.BLOCKED
    if status == ProcessingStatus.FAILED_RETRYABLE:
        return CustodyProcessingState.FAILED_RETRYABLE
    if status == ProcessingStatus.FAILED_TERMINAL:
        return CustodyProcessingState.FAILED_TERMINAL
    if status == ProcessingStatus.CANCELED:
        return CustodyProcessingState.CANCELED
    return CustodyProcessingState.NOT_SUBMITTED


def _custody_upload_state(
    *,
    meeting: object,
    session: UploadSessionRecord | None,
    accepted_bytes_by_track: dict[str, int],
    conflict: DesktopSyncConflict,
) -> CustodyUploadState:
    if conflict.state in {
        SyncConflictState.LOCAL_FILES_MISSING,
        SyncConflictState.LOCAL_CHECKSUM_CHANGED,
        SyncConflictState.QUEUE_DOCUMENT_MALFORMED,
        SyncConflictState.QUEUE_SCHEMA_MIGRATION_BLOCKED,
        SyncConflictState.RETENTION_EXPIRED,
    }:
        return CustodyUploadState.TERMINAL
    if session is not None and session.status == UploadSessionStatus.FINALIZED:
        return CustodyUploadState.FINALIZED
    if _status_value(meeting.status) in {MeetingStatus.INGESTED_PENDING_PROCESSING.value, MeetingStatus.DEGRADED.value}:
        return CustodyUploadState.FINALIZED
    if accepted_bytes_by_track:
        return CustodyUploadState.PARTIAL_UPLOADED
    if session is not None:
        return CustodyUploadState.SESSION_CREATED
    if conflict.state != SyncConflictState.NONE:
        return CustodyUploadState.BLOCKED
    return CustodyUploadState.NOT_STARTED


def _custody_state(
    *,
    upload_state: CustodyUploadState,
    processing_state: CustodyProcessingState,
    review_available: bool,
    conflict: DesktopSyncConflict,
) -> CustodyState:
    if review_available:
        return CustodyState.DELIVERED
    if conflict.state in {
        SyncConflictState.LOCAL_FILES_MISSING,
        SyncConflictState.LOCAL_CHECKSUM_CHANGED,
        SyncConflictState.QUEUE_DOCUMENT_MALFORMED,
        SyncConflictState.QUEUE_SCHEMA_MIGRATION_BLOCKED,
        SyncConflictState.RETENTION_EXPIRED,
    }:
        return CustodyState.TERMINAL_UNDELIVERED
    if conflict.state in {SyncConflictState.PROCESSING_FAILED, SyncConflictState.PROCESSING_BLOCKED}:
        return CustodyState.PROCESSING
    if conflict.state != SyncConflictState.NONE:
        return CustodyState.RETAINED_AWAITING_CONDITION
    if processing_state in {
        CustodyProcessingState.PENDING_PROCESSING,
        CustodyProcessingState.PROCESSING,
        CustodyProcessingState.BLOCKED,
        CustodyProcessingState.FAILED_RETRYABLE,
        CustodyProcessingState.FAILED_TERMINAL,
    }:
        return CustodyState.PROCESSING
    if upload_state == CustodyUploadState.FINALIZED:
        return CustodyState.FINALIZED
    if upload_state == CustodyUploadState.PARTIAL_UPLOADED:
        return CustodyState.PARTIAL_UPLOADED
    if upload_state == CustodyUploadState.SESSION_CREATED:
        return CustodyState.UPLOAD_SESSION_CREATED
    return CustodyState.SERVER_REGISTERED


def _custody_owner_action_retry(
    conflict: DesktopSyncConflict,
    *,
    review_available: bool,
) -> tuple[CustodyOwner, CustodyNormalUserAction, CustodyRetryClass, str, bool]:
    if review_available:
        return (
            CustodyOwner.PRODUCT_AUTOMATIC,
            CustodyNormalUserAction.OPEN_REVIEW,
            CustodyRetryClass.TERMINAL,
            "custody.known_by_server",
            False,
        )
    if conflict.state == SyncConflictState.AUTH_REQUIRED:
        return (
            CustodyOwner.MEETING_OWNER,
            CustodyNormalUserAction.SIGN_IN,
            CustodyRetryClass.PAUSED_UNTIL_USER_ACTION,
            "custody.needs_sign_in",
            True,
        )
    if conflict.state in {SyncConflictState.ACCESS_REVOKED, SyncConflictState.STALE_DEVICE_IDENTITY}:
        return (
            CustodyOwner.WORKSPACE_ADMIN,
            CustodyNormalUserAction.NONE,
            CustodyRetryClass.PAUSED_UNTIL_ADMIN_ACTION,
            "custody.needs_admin",
            True,
        )
    if conflict.state in {
        SyncConflictState.SERVER_MEETING_DELETED,
        SyncConflictState.SERVER_EXPECTED_METADATA_MISMATCH,
        SyncConflictState.SERVER_RANGES_INCONSISTENT,
    }:
        return (
            CustodyOwner.WORKSPACE_ADMIN,
            CustodyNormalUserAction.NONE,
            CustodyRetryClass.PAUSED_UNTIL_ADMIN_ACTION,
            "custody.needs_admin",
            True,
        )
    if conflict.state in {
        SyncConflictState.LOCAL_FILES_MISSING,
        SyncConflictState.LOCAL_CHECKSUM_CHANGED,
        SyncConflictState.QUEUE_DOCUMENT_MALFORMED,
        SyncConflictState.QUEUE_SCHEMA_MIGRATION_BLOCKED,
        SyncConflictState.PROCESSING_FAILED,
        SyncConflictState.PROCESSING_BLOCKED,
        SyncConflictState.DEPENDENCY_UNAVAILABLE,
    }:
        return (
            CustodyOwner.WORKSPACE_ADMIN,
            CustodyNormalUserAction.NONE,
            CustodyRetryClass.NOT_RETRYABLE,
            "custody.unknown_blocked",
            True,
        )
    if conflict.state == SyncConflictState.RETENTION_EXPIRED:
        return (
            CustodyOwner.POLICY_LIFECYCLE,
            CustodyNormalUserAction.NONE,
            CustodyRetryClass.TERMINAL,
            "custody.terminal_undelivered",
            True,
        )
    return (
        CustodyOwner.PRODUCT_AUTOMATIC,
        CustodyNormalUserAction.NONE,
        CustodyRetryClass.AUTOMATIC,
        "custody.uploading",
        False,
    )


def _custody_safe_recording_identity(meeting: object) -> str:
    identity = getattr(meeting, "id", None) or getattr(meeting, "meeting_id", None)
    if identity is None:
        return "server:unknown"
    return f"server:{identity}"


def _custody_incident_read_model(
    *,
    meeting: object,
    conflict: DesktopSyncConflict,
    state: CustodyState,
    owner: CustodyOwner,
    action: CustodyNormalUserAction,
    retry_class: CustodyRetryClass,
) -> CustodyIncidentReadModel | None:
    if conflict.state == SyncConflictState.NONE:
        return None
    problem_code = conflict.state.value
    reason_category = conflict.reason or problem_code
    server_identity_present = (getattr(meeting, "id", None) or getattr(meeting, "meeting_id", None)) is not None
    return CustodyIncidentReadModel(
        safe_recording_identity=_custody_safe_recording_identity(meeting),
        reason_category=reason_category,
        problem_code=problem_code,
        owner=owner,
        retry_class=retry_class,
        normal_user_action=action,
        created_at=getattr(meeting, "created_at", None),
        updated_at=getattr(meeting, "updated_at", None),
        lifecycle_state=state,
        retention_deadline=None,
        server_identity_present=server_identity_present,
        metadata_safety=CustodyMetadataSafety.METADATA_ONLY,
    )


def _custody_read_model(
    *,
    meeting: object,
    session: UploadSessionRecord | None,
    accepted_bytes_by_track: dict[str, int],
    processing_status: ProcessingStatus,
    conflict: DesktopSyncConflict,
    review_available: bool,
    review_desktop_url: str | None,
) -> CustodyReadModel:
    processing_state = _custody_processing_state(processing_status)
    upload_state = _custody_upload_state(
        meeting=meeting,
        session=session,
        accepted_bytes_by_track=accepted_bytes_by_track,
        conflict=conflict,
    )
    state = _custody_state(
        upload_state=upload_state,
        processing_state=processing_state,
        review_available=review_available,
        conflict=conflict,
    )
    owner, action, retry_class, copy_key, safe_incident_available = _custody_owner_action_retry(
        conflict,
        review_available=review_available,
    )
    if conflict.state == SyncConflictState.NONE and state in {
        CustodyState.FINALIZED,
        CustodyState.PROCESSING,
        CustodyState.DELIVERED,
    }:
        copy_key = "custody.known_by_server"
    elif state == CustodyState.PARTIAL_UPLOADED:
        copy_key = "custody.uploading"

    return CustodyReadModel(
        state=state,
        upload_state=upload_state,
        processing_state=processing_state,
        owner=owner,
        retry_class=retry_class,
        normal_user_action=action,
        display_priority=9 if review_available else 5,
        review_available=review_available,
        review_desktop_url=review_desktop_url if review_available else None,
        safe_incident_available=safe_incident_available,
        incident=_custody_incident_read_model(
            meeting=meeting,
            conflict=conflict,
            state=state,
            owner=owner,
            action=action,
            retry_class=retry_class,
        )
        if safe_incident_available
        else None,
        retention_deadline=None,
        copy_key=copy_key,
        metadata_safety=CustodyMetadataSafety.METADATA_ONLY,
    )


async def _mark_expired_if_needed(
    *,
    db: AsyncSession | None,
    meeting: object,
    session: UploadSessionRecord | None,
) -> DesktopSyncConflict:
    if session is None:
        return DesktopSyncConflict()
    if session.status in {
        UploadSessionStatus.FINALIZED,
        UploadSessionStatus.DEGRADED,
        UploadSessionStatus.FAILED,
        UploadSessionStatus.ABORTED,
    }:
        return DesktopSyncConflict()
    if session.status == UploadSessionStatus.EXPIRED:
        if db is None:
            return DesktopSyncConflict(
                state=SyncConflictState.UPLOAD_SESSION_EXPIRED,
                reason="upload_session_expired",
                next_action="create_upload_session",
            )
        return DesktopSyncConflict()
    if _utc_aware(session.expires_at) > datetime.now(UTC):
        return DesktopSyncConflict()
    response_meeting = meeting
    response_session = session
    if db is not None:
        persisted_meeting = await lock_meeting_fence(
            db,
            workspace_id=session.workspace_id,
            meeting_id=session.meeting_id,
        )
        if persisted_meeting is None or meeting_is_deleted_or_deleting(persisted_meeting):
            return _conflict(
                SyncConflictState.SERVER_MEETING_DELETED,
                reason="server_meeting_deleted",
                next_action="stop_upload",
            )
        authoritative_meeting = await load_meeting_record(db, meeting_id=persisted_meeting.id)
        if authoritative_meeting is None:
            return _conflict(
                SyncConflictState.DEPENDENCY_UNAVAILABLE,
                reason="meeting_unavailable",
                next_action="retry_later",
            )
        meeting = authoritative_meeting
        _copy_meeting_state(response_meeting, meeting)
        current = await load_upload_session_record(db, session.id, for_update=True)
        if current is None:
            return _conflict(
                SyncConflictState.DEPENDENCY_UNAVAILABLE,
                reason="upload_session_unavailable",
                next_action="retry_later",
            )
        session = current
        if session.status in {
            UploadSessionStatus.FINALIZED,
            UploadSessionStatus.DEGRADED,
            UploadSessionStatus.FAILED,
            UploadSessionStatus.ABORTED,
            UploadSessionStatus.EXPIRED,
        }:
            _copy_upload_session_state(response_session, session)
            return DesktopSyncConflict()
        if _utc_aware(session.expires_at) > datetime.now(UTC):
            _copy_upload_session_state(response_session, session)
            return DesktopSyncConflict()
    session.status = UploadSessionStatus.EXPIRED
    restored = await restore_meeting_after_upload_session_lifecycle(
        db,
        meeting=meeting,
        session=session,
    )
    if not restored:
        meeting.status = MeetingStatus.EXPIRED
    await persist_meeting(db, meeting, commit=False)
    await persist_upload_session(db, session, commit=False)
    if db is not None:
        await db.commit()
    if response_session is not session:
        _copy_upload_session_state(response_session, session)
    _copy_meeting_state(response_meeting, meeting)
    return DesktopSyncConflict(
        state=SyncConflictState.UPLOAD_SESSION_EXPIRED,
        reason="upload_session_expired",
        next_action="create_upload_session",
    )


def _copy_upload_session_state(target: UploadSessionRecord, source: UploadSessionRecord) -> None:
    target.status = source.status
    target.processing_status = source.processing_status
    target.finalized_at = source.finalized_at
    target.parts = source.parts


def _copy_meeting_state(target: object, source: object | None) -> None:
    if source is None:
        return
    for field in (
        "status",
        "processing_status",
        "media_revision_id",
        "local_media_revision_id",
        "media_revision_number",
        "media_revision_status",
        "media_revision_source_kind",
    ):
        setattr(target, field, getattr(source, field))


async def calendar_match_receipt(
    db: AsyncSession,
    *,
    tenant_scope: TenantScope,
    meeting: MeetingRecord,
    expected_revision_id: str,
) -> DesktopCalendarMatchReceipt | None:
    attempt = RecordingCalendarMatchAttempt
    # Recheck access and the authoritative revision in the same read as the receipt.
    revision = (
        preferred_meeting_revision(tenant_scope.workspace_id, meeting.id)
        .with_only_columns(MediaRevision.id)
        .correlate(None)
        .scalar_subquery()
    )
    query = (
        select(attempt.id, attempt.decision_intent, attempt.attempt_state)
        .join(MeetingModel, MeetingModel.id == attempt.consumed_by_meeting_id)
        .join(MediaRevision, MediaRevision.meeting_id == MeetingModel.id)
        .where(
            attempt.workspace_id == tenant_scope.workspace_id,
            attempt.owner_user_id == tenant_scope.user_id,
            attempt.device_id == tenant_scope.device_id,
            attempt.local_recording_id == meeting.local_recording_id,
            attempt.consumed_at < attempt.expires_at,
            MeetingModel.id == meeting.id,
            MeetingModel.workspace_id == attempt.workspace_id,
            MeetingModel.created_by_user_id == attempt.owner_user_id,
            MeetingModel.device_id == attempt.device_id,
            MeetingModel.local_recording_id == attempt.local_recording_id,
            MeetingModel.deleted_at.is_(None),
            MeetingModel.deletion_state == DeletionState.NONE.value,
            MediaRevision.id == revision,
            MediaRevision.id == meeting.media_revision_id,
            MediaRevision.workspace_id == attempt.workspace_id,
            MediaRevision.local_media_revision_id == expected_revision_id,
            MediaRevision.status != MediaRevisionStatus.DELETED.value,
        )
    )
    query = query.where(*active_calendar_match_access(tenant_scope))
    row = (await db.execute(query)).one_or_none()
    if row is None:
        return None
    attempt_id, intent, state = row
    explicit_state = explicit_calendar_match_state(intent, state)
    return DesktopCalendarMatchReceipt(attempt_id=attempt_id, state=explicit_state) if explicit_state else None


async def get_desktop_recording_sync_state(
    *,
    tenant_scope: TenantScope,
    db: AsyncSession | None,
    local_recording_id: str,
    local_media_revision_id: str | None,
    settings: Settings | None = None,
    storage: object | None = None,
    include_calendar_match_receipt: bool = False,
) -> DesktopRecordingSyncStateResponse:
    meeting = await load_meeting_record(
        db,
        workspace_id=tenant_scope.workspace_id,
        created_by_user_id=tenant_scope.user_id,
        local_recording_id=local_recording_id,
    )
    if meeting is None:
        raise ProblemDetail(
            status=404,
            code="recording_not_found",
            title="Recording not found",
            custody_owner=CustodyOwner.PRODUCT_AUTOMATIC.value,
            retry_class=CustodyRetryClass.AUTOMATIC.value,
            normal_user_action=CustodyNormalUserAction.NONE.value,
            metadata_safety=CustodyMetadataSafety.METADATA_ONLY.value,
            headers={"Cache-Control": "no-store"},
        )
    expected_revision_id = normalize_initial_local_media_revision_id(local_recording_id, local_media_revision_id)
    session: UploadSessionRecord | None = None
    dependency_conflict = DesktopSyncConflict()
    try:
        session = await load_active_upload_session_for_meeting(db, meeting.id)
    except Exception:
        dependency_conflict = _conflict(
            SyncConflictState.DEPENDENCY_UNAVAILABLE,
            reason="sync_state_dependency_unavailable",
            next_action="retry_later",
        )
    session_conflict = (
        DesktopSyncConflict()
        if dependency_conflict.state != SyncConflictState.NONE
        else await _mark_expired_if_needed(db=db, meeting=meeting, session=session)
    )
    # Expiry may restore a previous accepted revision. Compute all
    # revision-scoped projections only after that authoritative mutation.
    meeting_model = await _load_meeting_model(db, meeting.id)
    deletion_state = _deletion_state_for_model(meeting_model)
    access_state, access_conflict = _access_conflict(tenant_scope=tenant_scope, meeting=meeting)
    metadata_conflict = _metadata_conflict(
        expected_revision_id=expected_revision_id,
        actual_revision_id=meeting.local_media_revision_id,
    )
    deletion_conflict = _deletion_conflict(
        deletion_state=deletion_state,
        media_revision_status=meeting.media_revision_status,
    )
    review_workflow = await _latest_processing_workflow(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting.id,
        media_revision_id=meeting.media_revision_id,
    )
    review_result = await _latest_processing_result(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting.id,
        media_revision_id=meeting.media_revision_id,
    )
    workflow_result = await processing_store.latest_processing_result(
        db,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=meeting.id,
        media_revision_id=meeting.media_revision_id,
    )
    terminal_input_result = bool(
        review_workflow is not None
        and workflow_result is not None
        and workflow_result.processing_workflow_id == review_workflow.id
        and result_is_terminal_input(workflow_result)
    )
    # A replacement attempt owns the desktop projection while it is active.
    # Do not expose artifacts from the prior attempt until this attempt has
    # published its own result; once it has, expose its partial/complete state.
    replacement_active = bool(
        review_workflow is not None
        and review_workflow.attempt_ordinal > 1
        and review_workflow.status
        in {
            ProcessingStatus.PENDING_PROCESSING.value,
            ProcessingStatus.STARTING.value,
            ProcessingStatus.WORKFLOW_STARTED.value,
            ProcessingStatus.SUBMITTING.value,
            ProcessingStatus.SUBMITTED.value,
            ProcessingStatus.POLLING.value,
            ProcessingStatus.IMPORTING.value,
            ProcessingStatus.WAITING_RETRY.value,
        }
    )
    review_projection_result = review_result
    if replacement_active:
        replacement_result = await db.scalar(
            select(ProcessingResult)
            .where(
                ProcessingResult.workspace_id == tenant_scope.workspace_id,
                ProcessingResult.meeting_id == meeting.id,
                ProcessingResult.media_revision_id == meeting.media_revision_id,
                ProcessingResult.processing_workflow_id == review_workflow.id,
                ProcessingResult.status == ProcessingResultStatus.IMPORTED.value,
            )
            .order_by(ProcessingResult.result_version.desc(), ProcessingResult.created_at.desc())
        )
        if replacement_result is None:
            review_projection_result = None
        elif _transcript_available(replacement_result) and _diarization_available(
            replacement_result
        ):
            review_projection_result = replacement_result
    effective_processing_status = (
        ProcessingStatus.FAILED_TERMINAL
        if terminal_input_result
        else _processing_status(review_workflow.status)
        if review_workflow is not None
        else _processing_status(meeting.processing_status)
    )
    processing_conflict = _processing_conflict(effective_processing_status)
    review_status = _desktop_review_status(
        meeting=meeting,
        result=(
            review_projection_result
            if replacement_active
            else (review_projection_result or workflow_result)
        ),
        processing_status=effective_processing_status,
        processing_workflow_id=review_workflow.id if review_workflow is not None else None,
        replacement_active=replacement_active,
    )
    transcript_ready = _transcript_available(review_projection_result)
    diarization_ready = _diarization_available(review_projection_result)
    session_device_conflict = _session_device_conflict(tenant_scope=tenant_scope, session=session)
    conflict = _first_blocking_conflict(
        access_conflict,
        session_device_conflict,
        metadata_conflict,
        deletion_conflict,
        processing_conflict,
        dependency_conflict,
        session_conflict,
    )
    if conflict.state == SyncConflictState.STALE_DEVICE_IDENTITY:
        access_state = "stale_device_identity"
    playback_proof = DesktopPlaybackProof()
    if meeting_model is not None:
        try:
            playback_proof = await desktop_playback_proof(
                db,
                meeting=meeting_model,
                access=_sync_access_decision(access_state),
                storage=storage,
            )
        except Exception:
            # Proof failure must never mask deletion, access or conflict state.
            playback_proof = DesktopPlaybackProof(
                state="preparing",
                reason_code="reconciliation_pending",
                automatic_recovery=True,
            )
    custody: FinalizedUploadCustody | None = None
    if db is not None and playback_proof.media_revision_id is not None:
        try:
            custody = await finalized_upload_custody_for_revision(
                db,
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
                media_revision_id=playback_proof.media_revision_id,
            )
        except Exception:
            custody = None
    if custody is None and playback_proof.state == "available":
        # Playback must not look provable without matching finalized custody.
        playback_proof = DesktopPlaybackProof(
            state="preparing",
            reason_code="reconciliation_pending",
            media_revision_id=playback_proof.media_revision_id,
            local_media_revision_id=playback_proof.local_media_revision_id,
            automatic_recovery=True,
        )
    finalized_upload = (
        DesktopSyncFinalizedUploadState(
            session_id=custody.session_id,
            media_revision_id=custody.media_revision_id,
            local_media_revision_id=custody.local_media_revision_id,
            archive_audio=custody.archive_audio,
            finalized_at=custody.finalized_at,
            status=UploadSessionStatus.FINALIZED,
        )
        if custody is not None
        else None
    )
    retention = DesktopSyncRetentionState()
    if meeting_model is not None and settings is not None:
        try:
            delete_after, policy_state = retention_projection(meeting_model, settings)
        except Exception:
            delete_after, policy_state = None, RetentionPolicyState.NOT_CONFIGURED
        retention = DesktopSyncRetentionState(
            delete_after=delete_after,
            policy_state=policy_state.value,
        )
    accepted_bytes_by_track = _accepted_bytes_by_track(session)
    missing_ranges_by_track = _missing_ranges_by_track(session)
    review_available = _review_available(conflict, effective_processing_status)
    custody_review_available = review_available and transcript_ready and diarization_ready
    review_desktop_url = f"/desktop/meetings/{meeting.id}" if review_available else None
    custody_review_desktop_url = f"/desktop/meetings/{meeting.id}" if custody_review_available else None
    summary_status = None
    if db is not None and custody_review_available and conflict.state == SyncConflictState.NONE:
        summary_meeting = await db.scalar(select(MeetingModel).where(
            MeetingModel.id == meeting.id, MeetingModel.workspace_id == tenant_scope.workspace_id,
        ))
        if summary_meeting is not None:
            summary_status = await summary_progress(
                db, meeting=summary_meeting, result=review_projection_result,
            )
    receipt = None
    if (
        include_calendar_match_receipt
        and db is not None
        and access_state == "owner"
        and metadata_conflict.state == SyncConflictState.NONE
        and deletion_conflict.state == SyncConflictState.NONE
    ):
        receipt = await calendar_match_receipt(
            db, tenant_scope=tenant_scope, meeting=meeting, expected_revision_id=expected_revision_id,
        )
    return DesktopRecordingSyncStateResponse(
        local_recording_id=meeting.local_recording_id,
        local_media_revision_id=meeting.local_media_revision_id or expected_revision_id,
        calendar_match_receipt=receipt,
        meeting=DesktopSyncMeetingState(
            meeting_id=meeting.id,
            status=meeting.status,
            processing_status=effective_processing_status,
            deletion_state=deletion_state,
            access_state=access_state,
            retention=retention,
        ),
        media_revision=MediaRevisionSummary(
            media_revision_id=meeting.media_revision_id,
            local_media_revision_id=meeting.local_media_revision_id,
            revision_number=getattr(meeting, "media_revision_number", 1),
            source_kind=meeting.media_revision_source_kind,
            status=meeting.media_revision_status,
        ),
        upload_session=DesktopSyncUploadSessionState(
            session_id=session.id if session is not None else None,
            status=session.status if session is not None else None,
            expected_tracks=session.expected_track_roles if session is not None else [],
            accepted_bytes_by_track=accepted_bytes_by_track,
            missing_ranges_by_track=missing_ranges_by_track,
        ),
        processing=DesktopSyncProcessingState(
            status=effective_processing_status,
            workflow_id=review_workflow.workflow_id if review_workflow is not None else None,
            reason_code=(
                workflow_result.failure_reason
                if terminal_input_result
                else review_workflow.last_reason_code
                if review_workflow is not None
                else processing_conflict.reason
            ),
        ),
        review=DesktopSyncReviewState(
            available=review_available,
            status=review_status,
            media_revision_id=meeting.media_revision_id,
            transcript_available=transcript_ready,
            diarization_available=diarization_ready,
            content_available=transcript_ready,
            summary_status=summary_status,
            web_url=f"/meetings/{meeting.id}" if review_available else None,
            desktop_url=review_desktop_url,
        ),
        playback=playback_proof,
        finalized_upload=finalized_upload,
        conflict=conflict,
        custody=_custody_read_model(
            meeting=meeting,
            session=session,
            accepted_bytes_by_track=accepted_bytes_by_track,
            processing_status=effective_processing_status,
            conflict=conflict,
            review_available=custody_review_available,
            review_desktop_url=custody_review_desktop_url,
        ),
    )


async def lookup_recording_lifecycle(db: AsyncSession, scope: TenantScope, payload):
    """Bounded metadata projection; absence or denied access never authorizes local purge."""
    from uuid import UUID

    from twobrain_rec_server.api.schemas import (
        DeletionRequestResponse,
        OriginCancellationReceipt,
        RecordingLifecycleEntry,
    )
    from twobrain_rec_server.cabinet.access import (
        authorized_lifecycle_meeting,
        decide_meeting_access,
    )
    from twobrain_rec_server.db.models import (
        MeetingDeletionRequest,
        RecordingOriginCancellation,
    )
    from twobrain_rec_server.deletion.service import meeting_deletion_lifecycle

    unique_origins = list(dict.fromkeys(payload.origins))
    unique_meeting_ids = list(dict.fromkeys(payload.meeting_ids))

    cancellations_by_origin: dict[str, RecordingOriginCancellation] = {}
    meetings_by_origin: dict[str, MeetingModel] = {}
    if unique_origins:
        cancellations = await db.scalars(
            select(RecordingOriginCancellation).where(
                RecordingOriginCancellation.workspace_id == scope.workspace_id,
                RecordingOriginCancellation.created_by_user_id == scope.user_id,
                RecordingOriginCancellation.local_recording_id.in_(unique_origins),
            )
        )
        cancellations_by_origin = {row.local_recording_id: row for row in cancellations}
        uncanceled_origins = [o for o in unique_origins if o not in cancellations_by_origin]
        if uncanceled_origins:
            origin_meetings = await db.scalars(
                select(MeetingModel).where(
                    MeetingModel.workspace_id == scope.workspace_id,
                    MeetingModel.created_by_user_id == scope.user_id,
                    MeetingModel.local_recording_id.in_(uncanceled_origins),
                )
            )
            meetings_by_origin = {
                row.local_recording_id: row
                for row in origin_meetings
                if row.local_recording_id is not None
            }

    meetings_by_id: dict[UUID, MeetingModel] = {}
    if unique_meeting_ids:
        id_meetings = await db.scalars(
            select(MeetingModel).where(
                MeetingModel.workspace_id == scope.workspace_id,
                MeetingModel.id.in_(unique_meeting_ids),
            )
        )
        meetings_by_id = {row.id: row for row in id_meetings}

    results = []
    targets = [("own_origin", origin) for origin in unique_origins]
    targets += [("meeting", str(mid)) for mid in unique_meeting_ids]
    for kind, identifier in targets:
        entry = RecordingLifecycleEntry(target_type=kind, target_id=identifier, state="unavailable")
        if kind == "own_origin":
            marker = cancellations_by_origin.get(identifier)
            if marker is not None:
                entry.state = "canceled_before_creation"
                entry.receipt = OriginCancellationReceipt(
                    request_id=marker.id, local_recording_id=identifier, accepted_at=marker.accepted_at,
                )
                results.append(entry)
                continue
            meeting = meetings_by_origin.get(identifier)
        else:
            meeting = meetings_by_id.get(UUID(identifier))
        if meeting is not None:
            decision = await decide_meeting_access(
                db, meeting, workspace_id=scope.workspace_id, viewer_user_id=scope.user_id,
            )
            if decision.state == "deleted":
                try:
                    await authorized_lifecycle_meeting(
                        db, workspace_id=scope.workspace_id, meeting_id=meeting.id, viewer_user_id=scope.user_id,
                    )
                except ProblemDetail as error:
                    if error.status != 404:
                        raise
                else:
                    deletion = await db.scalar(select(MeetingDeletionRequest).where(
                        MeetingDeletionRequest.workspace_id == scope.workspace_id,
                        MeetingDeletionRequest.meeting_id == meeting.id,
                    ).order_by(MeetingDeletionRequest.created_at.desc()).limit(1))
                    if deletion is not None:
                        entry.state = "deletion_accepted"
                        entry.meeting_id = meeting.id
                        entry.receipt = DeletionRequestResponse(
                            request_id=deletion.id, meeting_id=meeting.id,
                            deletion_epoch=int(meeting.deletion_epoch or 0),
                            local_recording_id=meeting.local_recording_id if kind == "own_origin" else None,
                            lifecycle=await meeting_deletion_lifecycle(db, meeting=meeting),
                            report_url=f"/api/v1/cabinet/meetings/{meeting.id}/deletion-report",
                        )
            elif decision.can_view:
                entry.state = "allowed"
                entry.meeting_id = meeting.id
        results.append(entry)
    return results
