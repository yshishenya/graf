from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from twobrain_rec_server.cabinet.public_sharing import PublicShareProof

from anyio import to_thread
from sqlalchemy import nullslast, select, tuple_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.api.schemas import (
    ArtifactClass,
    ArtifactEgressState,
    ContentExportCapabilityResponse,
    ContentExportDefaults,
    ContentExportReadiness,
    DesktopPlaybackProof,
    ExportPackageExclusion,
    ExportPackageResponse,
    MeetingActivityItem,
    MeetingActivityResponse,
    PlaybackPreparationReasonCode,
    PlaybackPreparationState,
)
from twobrain_rec_server.cabinet.access import (
    AccessDecision,
    ShareRecipientAccessProof,
    decide_meeting_access,
)
from twobrain_rec_server.cabinet.constants import DELETION_TRUTH_COPY
from twobrain_rec_server.cabinet.exports import (
    FORMAT_COMPATIBILITY,
    RENDERER_VERSION,
    SCHEMA_VERSION,
    TURN_POLICY_VERSION,
    ExportSelection,
    GeneratedContentExport,
    build_export_snapshot,
    render_content_export,
)
from twobrain_rec_server.cabinet.read_prefetch import (
    CabinetReadPrefetch,
    active_read_prefetch,
)
from twobrain_rec_server.cabinet.view_models import (
    format_timestamp,
    playback_reason_copy,
    playback_terminal_reason,
)
from twobrain_rec_server.db.models import (
    DiarizationSegment,
    ExportPackage,
    MediaRevision,
    Meeting,
    MeetingArtifactPolicy,
    MeetingEgressAuditEvent,
    MeetingOutcomeSet,
    MeetingSummarySlot,
    PlaybackNormalizationJob,
    ProcessingResult,
    ProcessingWorkflow,
    TrackArtifact,
    TranscriptSegment,
    UploadSession,
)
from twobrain_rec_server.domain.statuses import (
    DeletionState,
    MediaRevisionStatus,
    OutcomeSetStatus,
    ProcessingAvailabilityStatus,
    ProcessingResultStatus,
    TrackRole,
    UploadSessionStatus,
)
from twobrain_rec_server.ingest.store import archive_audio_for_revision
from twobrain_rec_server.normalization.media import MAX_OUTPUT_BYTES
from twobrain_rec_server.normalization.statuses import (
    CANONICAL_PROFILE_VERSION,
    VALIDATION_VERSION,
    JobState,
)
from twobrain_rec_server.observability.redaction import redact_mapping
from twobrain_rec_server.outcomes.service import (
    load_egress_default_outcome,
    load_meeting_default_slot,
    load_pinned_egress_outcome,
)
from twobrain_rec_server.processing.fences import meeting_is_deleted_or_deleting
from twobrain_rec_server.processing.results import (
    complete_processing_result_clause,
    effective_processing_result_query,
    result_lineage_is_current,
)
from twobrain_rec_server.storage.file_naming import (
    build_content_disposition,
    resolved_playback_download_filename,
)
from twobrain_rec_server.storage.strict_upload_keys import (
    is_strict_upload_key,
    strict_upload_attempt_query,
)

ALLOWED_AUDIT_KEYS = {
    "connection_id",
    "artifact_class",
    "policy_reason",
    "viewer_access_state",
    "request_class",
    "outcome",
    "byte_length",
    "export_id",
    "share_grant_id",
    "published_summary_id",
    "batch_id",
    "recipient_count",
    "automatic",
    "publication_version",
    "source_mode",
    "range_end",
    "range_start",
    "stream_state",
    "content_scope",
    "format",
    "processing_result_id",
    "outcome_set_id",
    "revision_token",
    "revision_fingerprint",
    "schema_version",
    "renderer_version",
    "turn_policy_version",
}
PLAYBACK_PROOF_TIMEOUT_SECONDS = 2.0
PLAYBACK_PROOF_READ_PROBE_BYTES = 16 * 1024
IMPLICIT_OWNER_ONLY_POLICY_SOURCES = frozenset({"meeting_default", "workspace_default"})


@dataclass(frozen=True, slots=True)
class DownloadArtifact:
    filename: str
    media_type: str
    body: bytes | Iterator[bytes]
    byte_length: int


@dataclass(frozen=True, slots=True)
class PlaybackArtifact:
    media_type: str
    body: Iterator[bytes]
    status_code: int = 200
    headers: dict[str, str] = field(default_factory=dict)


async def _transcript_visibility_confirmed(
    db: AsyncSession,
    *,
    meeting: Meeting,
    result: ProcessingResult | None,
) -> bool:
    """Re-check the row-level same-attempt fence before any transcript egress."""

    effective_result = await _effective_complete_result(db, meeting=meeting)
    if (
        result is None
        or effective_result is None
        or effective_result.id != result.id
        or result.status != ProcessingResultStatus.IMPORTED.value
        or result.transcript_status != ProcessingAvailabilityStatus.AVAILABLE.value
        or result.segment_count <= 0
        or result.diarization_status != ProcessingAvailabilityStatus.AVAILABLE.value
        or result.diarization_segment_count <= 0
    ):
        return False
    prefetch = active_read_prefetch(db)
    if prefetch is not None and meeting.id in prefetch.media_revisions:
        current_revision = prefetch.media_revisions[meeting.id]
    else:
        current_revision = await db.scalar(
            select(MediaRevision)
            .where(
                MediaRevision.workspace_id == meeting.workspace_id,
                MediaRevision.meeting_id == meeting.id,
                MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
                MediaRevision.immutable.is_(True),
            )
            .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
        )
    if current_revision is None or not result_lineage_is_current(
        result,
        media_revision_id=current_revision.id,
    ):
        return False
    if prefetch is not None and result.id in prefetch.result_media_presence:
        return prefetch.result_media_presence[result.id]
    transcript_id = await db.scalar(
        select(TranscriptSegment.id)
        .where(
            TranscriptSegment.workspace_id == meeting.workspace_id,
            TranscriptSegment.meeting_id == meeting.id,
            TranscriptSegment.processing_result_id == result.id,
        )
        .limit(1)
    )
    diarization_id = await db.scalar(
        select(DiarizationSegment.id)
        .where(
            DiarizationSegment.workspace_id == meeting.workspace_id,
            DiarizationSegment.meeting_id == meeting.id,
            DiarizationSegment.processing_result_id == result.id,
        )
        .limit(1)
    )
    return transcript_id is not None and diarization_id is not None


@dataclass(frozen=True, slots=True)
class PlaybackByteRange:
    start: int
    end: int


class ReviewAudioBuildError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def _refresh_egress_access(
    db: AsyncSession,
    *,
    meeting: Meeting,
    access: AccessDecision,
    actor_user_id: UUID,
    recipient_proof: ShareRecipientAccessProof | None = None,
) -> AccessDecision:
    # Admin file routes already proved workspace membership and intentionally
    # use an operator decision; re-evaluate ordinary user ACLs only.
    if access.state == "admin":
        return access
    return await decide_meeting_access(
        db,
        meeting,
        workspace_id=meeting.workspace_id,
        viewer_user_id=actor_user_id,
        recipient_proof=recipient_proof,
    )


async def content_export_capabilities(
    db: AsyncSession,
    *,
    meeting: Meeting,
    access: AccessDecision,
    result: ProcessingResult | None,
    pinned_summary_revision: tuple[str, UUID] | None = None,
) -> ContentExportCapabilityResponse:
    unavailable = ContentExportReadiness(state="missing", reason="transcript_unavailable")
    if meeting_deletion_active(meeting):
        deleted = ContentExportReadiness(
            state="deletion_in_progress", reason="meeting_deletion_active"
        )
        return ContentExportCapabilityResponse(
            processing_result_id=result.id if result else None,
            transcript=deleted,
            summary=deleted,
            combined=deleted,
            formats={scope: list(formats) for scope, formats in FORMAT_COMPATIBILITY.items()},
            defaults=ContentExportDefaults(),
            language=result.language if result else None,
            duration_seconds=max(meeting.duration_seconds, 0),
        )

    result = await _effective_complete_result(db, meeting=meeting)

    policy = await resolve_artifact_policy(
        db, workspace_id=meeting.workspace_id, meeting_id=meeting.id
    )
    transcript_policy = _effective_policy_value(
        policy.transcript_download, policy_source=policy.policy_source
    )
    summary_policy = _effective_policy_value(
        policy.summary_download, policy_source=policy.policy_source
    )
    transcript_blocked = _policy_blocked_state(
        "transcript", transcript_policy, access, required_action="export"
    )
    transcript = unavailable
    transcript_visible = await _transcript_visibility_confirmed(
        db, meeting=meeting, result=result
    )
    if transcript_blocked is not None:
        transcript = ContentExportReadiness(state="denied", reason=transcript_blocked.reason)
    elif transcript_visible:
        transcript = ContentExportReadiness(state="available")
    elif result is not None and (
        result.status in {
            ProcessingResultStatus.IMPORTING.value,
            ProcessingResultStatus.PARTIAL.value,
        }
        or (
            result.status == ProcessingResultStatus.IMPORTED.value
            and result.transcript_status == ProcessingAvailabilityStatus.AVAILABLE.value
            and result.segment_count > 0
        )
    ):
        transcript = ContentExportReadiness(
            state=(
                "partial"
                if result.status == ProcessingResultStatus.PARTIAL.value
                or result.transcript_status == ProcessingAvailabilityStatus.AVAILABLE.value
                else "processing"
            ),
            reason="diarization_not_confirmed",
        )

    if pinned_summary_revision is None:
        outcome_set = await current_outcome_set(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            processing_result_id=None,
            include_non_publishable=True,
        )
    else:
        pinned_template_key, pinned_outcome_id = pinned_summary_revision
        outcome_set = await load_pinned_egress_outcome(
            db,
            meeting=meeting,
            template_key=pinned_template_key,
            outcome_set_id=pinned_outcome_id,
        )
    summary_blocked = _policy_blocked_state(
        "summary", summary_policy, access, required_action="export"
    )
    if summary_blocked is not None:
        summary = ContentExportReadiness(state="denied", reason=summary_blocked.reason)
    elif outcome_set is None:
        summary = ContentExportReadiness(state="missing", reason="stored_summary_missing")
    elif outcome_set.status in {"available", "partial"} and not outcome_set.content_hash:
        summary = ContentExportReadiness(state="failed", reason="stored_summary_revision_unpinned")
    elif outcome_set.status in {"available", "partial"}:
        summary_stale = bool(
            result is not None
            and (
                outcome_set.processing_result_id != result.id
                or outcome_set.media_revision_id != result.media_revision_id
            )
        )
        summary = ContentExportReadiness(
            state="available" if outcome_set.status == "available" else "partial",
            reason=(
                "stored_summary_revision_stale"
                if summary_stale
                else None
                if outcome_set.status == "available"
                else "stored_summary_partial"
            ),
        )
    else:
        # Non-publishable outcome rows may remain durable for diagnostics, but
        # content export exposes only a downloadable, immutable result.
        summary = ContentExportReadiness(state="missing", reason="stored_summary_not_publishable")

    result_source_hash = (
        result.source_result_hash
        or sha256(f"legacy-processing-result:{result.id}".encode()).hexdigest()
        if result is not None
        else None
    )
    outcome_source_hash = (
        outcome_set.source_result_hash or result_source_hash
        if outcome_set is not None
        else None
    )
    summary_matches_transcript = (
        outcome_set is not None
        and result is not None
        and outcome_set.processing_result_id == result.id
        and outcome_set.media_revision_id == result.media_revision_id
        and outcome_source_hash == result_source_hash
    )
    combined = (
        ContentExportReadiness(state="available")
        if transcript.state == "available"
        and summary.state in {"available", "partial"}
        and summary_matches_transcript
        else ContentExportReadiness(state="missing", reason="combined_components_unavailable")
    )
    published_outcome_set_id = (
        outcome_set.id
        if outcome_set is not None
        and outcome_set.status in {"available", "partial"}
        else None
    )
    return ContentExportCapabilityResponse(
        processing_result_id=result.id if result else None,
        # Keep the accepted pointer as the UI CAS token even when a newer
        # processing result makes the stored summary temporarily stale. A
        # summary-only export remains available; combined export stays fenced.
        outcome_set_id=published_outcome_set_id,
        transcript=transcript,
        summary=summary,
        combined=combined,
        formats={scope: list(formats) for scope, formats in FORMAT_COMPATIBILITY.items()},
        defaults=ContentExportDefaults(),
        language=result.language if result else None,
        duration_seconds=max(meeting.duration_seconds, 0),
    )


async def create_content_export(
    db: AsyncSession,
    *,
    meeting: Meeting,
    access: AccessDecision,
    result: ProcessingResult | None,
    selection: ExportSelection,
    actor_user_id: UUID,
    device_id: UUID,
    recipient_proof: ShareRecipientAccessProof | None = None,
    pinned_summary_revision: tuple[str, UUID] | None = None,
    meeting_url: str = "",
) -> GeneratedContentExport:
    artifact_class: ArtifactClass = (
        "transcript"
        if selection.content_scope == "transcript"
        else ("summary" if selection.content_scope == "summary" else "package")
    )
    audit_base = {
        "content_scope": selection.content_scope,
        "format": selection.format,
        "processing_result_id": str(selection.processing_result_id),
        "outcome_set_id": str(selection.outcome_set_id) if selection.outcome_set_id else None,
        "schema_version": SCHEMA_VERSION,
        "renderer_version": RENDERER_VERSION,
        "turn_policy_version": TURN_POLICY_VERSION,
    }
    # Snapshot the monotonic deletion fence while holding the meeting row lock,
    # then release it before rendering so deletion can win the final recheck.
    meeting = await _lock_export_meeting(db, meeting)
    if selection.outcome_set_id is not None:
        if pinned_summary_revision is None:
            default_slot = await load_meeting_default_slot(
                db,
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
            )
            if default_slot is None:
                raise ProblemDetail(
                    status=409,
                    code="summary_default_missing",
                    title="Summary default is unavailable",
                )
        elif selection.outcome_set_id != pinned_summary_revision[1]:
            raise ProblemDetail(
                status=409,
                code="summary_revision_stale",
                title="Summary revision is stale",
            )
    deletion_epoch_at_start = int(meeting.deletion_epoch or 0)
    await db.commit()
    if meeting_deletion_active(meeting):
        await _record_content_export_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            artifact_class=artifact_class,
            reason="meeting_deletion_active",
            metadata=audit_base,
        )
        await db.commit()
        raise ProblemDetail(
            status=409, code="meeting_deletion_active", title="Meeting deletion is in progress"
        )
    result = await _effective_complete_result(db, meeting=meeting)
    if result is None or result.id != selection.processing_result_id:
        await _record_content_export_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            artifact_class=artifact_class,
            reason="export_revision_stale",
            metadata=audit_base,
        )
        await db.commit()
        raise ProblemDetail(
            status=409, code="export_revision_stale", title="Export revision is stale"
        )

    capabilities = await content_export_capabilities(
        db,
        meeting=meeting,
        access=access,
        result=result,
        pinned_summary_revision=pinned_summary_revision,
    )
    readiness = getattr(capabilities, selection.content_scope)
    if not _content_export_readiness_allows(selection.content_scope, readiness.state):
        denial_reason = readiness.reason or "export_unavailable"
        if selection.content_scope == "summary" and selection.outcome_set_id is not None:
            selected_outcome = await db.scalar(
                select(MeetingOutcomeSet).where(
                    MeetingOutcomeSet.id == selection.outcome_set_id,
                    MeetingOutcomeSet.workspace_id == meeting.workspace_id,
                    MeetingOutcomeSet.meeting_id == meeting.id,
                    MeetingOutcomeSet.lifecycle_state == "active",
                )
            )
            if selected_outcome is not None and selected_outcome.processing_result_id != result.id:
                denial_reason = "stored_summary_revision_stale"
        await _record_content_export_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            artifact_class=artifact_class,
            reason=denial_reason,
            metadata=audit_base,
        )
        await db.commit()
        raise ProblemDetail(status=409, code="export_unavailable", title="Export unavailable")

    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type="content_export_requested",
        outcome="allowed",
        artifact_class=artifact_class,
        policy_reason="policy_allowed",
        metadata={**audit_base, "request_class": "content_export"},
    )
    try:
        snapshot = await build_export_snapshot(
            db,
            meeting=meeting,
            result=result,
            selection=selection,
            pinned_summary_revision=pinned_summary_revision,
            meeting_url=meeting_url,
        )
        generated = await to_thread.run_sync(render_content_export, snapshot)
    except ProblemDetail as exc:
        if exc.code == "export_revision_stale":
            await _record_content_export_denied(
                db,
                meeting=meeting,
                actor_user_id=actor_user_id,
                device_id=device_id,
                artifact_class=artifact_class,
                reason=exc.code,
                metadata=audit_base,
            )
            await db.commit()
            raise
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="content_export_failed",
            outcome="failed",
            artifact_class=artifact_class,
            policy_reason=exc.code,
            metadata={**audit_base, "outcome": "failed"},
        )
        await db.commit()
        raise
    except Exception as exc:
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="content_export_failed",
            outcome="failed",
            artifact_class=artifact_class,
            policy_reason="export_generation_failed",
            metadata={**audit_base, "outcome": "failed"},
        )
        await db.commit()
        raise ProblemDetail(
            status=503,
            code="export_generation_failed",
            title="Export generation failed",
        ) from exc

    # Lock only at the final egress boundary. Holding this lock while rendering
    # would prevent a concurrent deletion from publishing its tombstone and
    # invert the required deletion-wins recheck.
    meeting = await _lock_export_meeting(db, meeting)
    await db.refresh(result)
    final_access = await _refresh_egress_access(
        db,
        meeting=meeting,
        access=access,
        actor_user_id=actor_user_id,
        recipient_proof=recipient_proof,
    )
    final_capabilities = await content_export_capabilities(
        db,
        meeting=meeting,
        access=final_access,
        result=result,
        pinned_summary_revision=pinned_summary_revision,
    )
    final_readiness = getattr(final_capabilities, selection.content_scope)
    revision_current = await _processing_result_is_current(
        db,
        meeting=meeting,
        result=result,
    ) if selection.content_scope != "summary" else True
    selected_outcome_current = True
    if selection.outcome_set_id is not None:
        final_outcome = (
            await load_pinned_egress_outcome(
                db,
                meeting=meeting,
                template_key=pinned_summary_revision[0],
                outcome_set_id=selection.outcome_set_id,
            )
            if pinned_summary_revision is not None
            else await current_outcome_set(
                db,
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
                processing_result_id=(
                    result.id if selection.content_scope == "combined" else None
                ),
            )
        )
        selected_outcome_current = (
            snapshot.summary is not None
            and final_outcome is not None
            and final_outcome.id == selection.outcome_set_id
            and final_outcome.content_hash == snapshot.summary.content_hash
            and final_outcome.generator_version == snapshot.summary.generator_version
        )
    denial: tuple[int, str, str] | None = None
    denial_reason: str | None = None
    if meeting_deletion_active(meeting) or int(meeting.deletion_epoch or 0) != deletion_epoch_at_start:
        denial = (409, "meeting_deletion_active", "Meeting deletion is in progress")
        denial_reason = "meeting_deletion_active"
    elif not final_access.can_view:
        denial = (404, "meeting_not_found", "Meeting not found")
        denial_reason = "meeting_not_found"
    elif final_readiness.state == "denied":
        denial = (403, "export_policy_denied", "Export policy denied")
        denial_reason = "export_policy_denied"
    elif not _content_export_readiness_allows(selection.content_scope, final_readiness.state):
        denial = (409, "export_unavailable", "Export unavailable")
        denial_reason = (
            "stored_summary_revision_stale"
            if selection.content_scope == "summary"
            and selection.outcome_set_id is not None
            and not selected_outcome_current
            else final_readiness.reason or "export_unavailable"
        )
    elif not revision_current or not selected_outcome_current:
        denial = (409, "export_revision_stale", "Export revision is stale")
        denial_reason = "export_revision_stale"
    if denial is not None:
        status, code, title = denial
        await _record_content_export_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            artifact_class=artifact_class,
            reason=denial_reason or code,
            metadata=audit_base,
        )
        await db.commit()
        raise ProblemDetail(status=status, code=code, title=title)
    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type="content_export_completed",
        outcome="completed",
        artifact_class=artifact_class,
        policy_reason="policy_allowed",
        metadata={
            **audit_base,
            "revision_fingerprint": (
                sha256(snapshot.summary.revision_token.encode()).hexdigest()
                if snapshot.summary
                else None
            ),
            "outcome": "completed",
            "byte_length": generated.byte_length,
        },
    )
    return generated


def _validate_outcome_resolution(
    *,
    outcome: MeetingOutcomeSet | None,
    result: ProcessingResult | None,
    processing_result_id: UUID | None,
    include_non_publishable: bool,
    allow_legacy_read_only: bool,
    slot: MeetingSummarySlot | None,
) -> tuple[MeetingOutcomeSet, ProcessingResult] | None:
    """Pure resolution rules shared by the single and batched outcome-set reads."""
    if outcome is None:
        return None
    if (
        slot is not None
        and slot.current_binding_class == "migrated_legacy_read_only"
        and not allow_legacy_read_only
    ):
        return None
    if outcome.revision_state not in (None, "accepted"):
        return None
    if result is None:
        return None
    if processing_result_id is not None and result.id != processing_result_id:
        return None
    if outcome.media_revision_id != result.media_revision_id:
        return None
    # Legacy rows may predate the source-result hash. Keep the fallback local:
    # GET paths must not mutate immutable accepted history or flush synthetic
    # values as a side effect of rendering/exporting a meeting.
    result_source_hash = result.source_result_hash or sha256(
        f"legacy-processing-result:{result.id}".encode()
    ).hexdigest()
    outcome_source_hash = outcome.source_result_hash or result_source_hash
    if outcome_source_hash != result_source_hash:
        return None
    if not include_non_publishable and outcome.status not in {
        OutcomeSetStatus.AVAILABLE.value,
        OutcomeSetStatus.PARTIAL.value,
    }:
        return None
    return (outcome, result)


async def current_outcome_set(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    processing_result_id: UUID | None,
    include_non_publishable: bool = False,
    template_key: str | None = None,
    allow_legacy_read_only: bool = True,
) -> MeetingOutcomeSet | None:
    prefetch = active_read_prefetch(db)
    if (
        prefetch is not None
        and prefetch.workspace_id == workspace_id
        and not include_non_publishable
        and allow_legacy_read_only
        and (meeting_id, template_key) in prefetch.outcome_resolutions
    ):
        resolution = prefetch.outcome_resolutions[(meeting_id, template_key)]
        if resolution is None:
            return None
        outcome, result = resolution
        if processing_result_id is not None and result.id != processing_result_id:
            return None
        return outcome
    if (
        prefetch is not None
        and prefetch.workspace_id == workspace_id
        and (meeting_id, template_key) in prefetch.outcome_candidates
    ):
        slot, outcome, result = prefetch.outcome_candidates[(meeting_id, template_key)]
        resolved_template_key = template_key or (slot.template_key if slot is not None else None)
        if outcome is None or outcome.template_key != resolved_template_key:
            return None
        resolution = _validate_outcome_resolution(
            outcome=outcome,
            result=result,
            processing_result_id=processing_result_id,
            include_non_publishable=include_non_publishable,
            allow_legacy_read_only=allow_legacy_read_only,
            slot=slot,
        )
        return resolution[0] if resolution is not None else None
    meeting = await db.scalar(
        select(Meeting).where(
            Meeting.workspace_id == workspace_id,
            Meeting.id == meeting_id,
        )
    )
    if meeting is None:
        return None
    slot_query = select(MeetingSummarySlot).where(
        MeetingSummarySlot.workspace_id == workspace_id,
        MeetingSummarySlot.meeting_id == meeting_id,
    )
    if template_key is None:
        slot_query = slot_query.where(MeetingSummarySlot.is_meeting_default.is_(True))
    else:
        slot_query = slot_query.where(MeetingSummarySlot.template_key == template_key)
    slot = await db.scalar(slot_query)
    if slot is None:
        any_slot = await db.scalar(
            select(MeetingSummarySlot.id).where(
                MeetingSummarySlot.workspace_id == workspace_id,
                MeetingSummarySlot.meeting_id == meeting_id,
            )
        )
        if any_slot is not None:
            # Once slots exist, an absent requested/default slot is an honest
            # no-result state. Never infer another type from the legacy pointer.
            return None
    outcome_id = slot.current_outcome_set_id if slot is not None else None
    resolved_template_key = template_key or (slot.template_key if slot is not None else None)
    if outcome_id is None:
        return None
    outcome = await db.scalar(
        select(MeetingOutcomeSet)
        .where(
            MeetingOutcomeSet.id == outcome_id,
            MeetingOutcomeSet.workspace_id == workspace_id,
            MeetingOutcomeSet.meeting_id == meeting_id,
            MeetingOutcomeSet.lifecycle_state == "active",
        )
        .execution_options(populate_existing=True)
    )
    if resolved_template_key is not None and (
        outcome is None or outcome.template_key != resolved_template_key
    ):
        return None
    if outcome is None:
        return None
    if slot is not None and slot.current_binding_class == "migrated_legacy_read_only" and not allow_legacy_read_only:
        return None
    if outcome.revision_state not in (None, "accepted"):
        return None
    result = await db.scalar(
        select(ProcessingResult).where(
            ProcessingResult.id == outcome.processing_result_id,
            ProcessingResult.workspace_id == workspace_id,
            ProcessingResult.meeting_id == meeting_id,
            ProcessingResult.status == ProcessingResultStatus.IMPORTED.value,
        )
    )
    resolution = _validate_outcome_resolution(
        outcome=outcome,
        result=result,
        processing_result_id=processing_result_id,
        include_non_publishable=include_non_publishable,
        allow_legacy_read_only=allow_legacy_read_only,
        slot=slot,
    )
    return resolution[0] if resolution is not None else None


def _default_artifact_policy(workspace_id: UUID, meeting_id: UUID) -> MeetingArtifactPolicy:
    return MeetingArtifactPolicy(
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        audio_download="disabled",
        transcript_download="disabled",
        summary_download="disabled",
        package_export="disabled",
        policy_source="meeting_default",
    )


async def batch_current_outcome_sets(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_ids: Iterable[UUID],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[tuple[UUID, str | None], tuple[MeetingOutcomeSet, ProcessingResult] | None]:
    """Batch variant of `current_outcome_set` for a set of meetings.

    Returns the validated (outcome, result) pair per (meeting, template_key) and
    fills the matching summary slots so the list loop never re-reads them.
    """
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    meeting_ids = list(dict.fromkeys(meeting_ids))
    resolutions: dict[tuple[UUID, str | None], tuple[MeetingOutcomeSet, ProcessingResult] | None] = {}
    if not meeting_ids:
        return resolutions
    slots = list(
        await db.scalars(
            select(MeetingSummarySlot)
            .where(
                MeetingSummarySlot.workspace_id == workspace_id,
                MeetingSummarySlot.meeting_id.in_(meeting_ids),
            )
            .execution_options(populate_existing=True)
        )
    )
    slots_by_meeting: dict[UUID, list[MeetingSummarySlot]] = {}
    for slot in slots:
        slots_by_meeting.setdefault(slot.meeting_id, []).append(slot)
    default_slot_by_meeting: dict[UUID, MeetingSummarySlot | None] = {
        meeting_id: None for meeting_id in meeting_ids
    }
    for slot in slots:
        if slot.is_meeting_default:
            default_slot_by_meeting[slot.meeting_id] = slot
    if prefetch is not None:
        for meeting_id in meeting_ids:
            prefetch.summary_slots[(meeting_id, None)] = default_slot_by_meeting[meeting_id]
        for slot in slots:
            prefetch.summary_slots[(slot.meeting_id, slot.template_key)] = slot

    outcome_ids = {
        slot.current_outcome_set_id
        for slot in slots
        if slot.current_outcome_set_id is not None
    }
    outcomes: dict[UUID, MeetingOutcomeSet] = {}
    if outcome_ids:
        rows = await db.scalars(
            select(MeetingOutcomeSet)
            .where(
                MeetingOutcomeSet.id.in_(outcome_ids),
                MeetingOutcomeSet.workspace_id == workspace_id,
                MeetingOutcomeSet.meeting_id.in_(meeting_ids),
                MeetingOutcomeSet.lifecycle_state == "active",
            )
            .execution_options(populate_existing=True)
        )
        outcomes = {row.id: row for row in rows}
    result_ids = {
        outcome.processing_result_id
        for outcome in outcomes.values()
        if outcome.processing_result_id is not None
    }
    results: dict[UUID, ProcessingResult] = {}
    if result_ids:
        rows = await db.scalars(
            select(ProcessingResult).where(
                ProcessingResult.id.in_(result_ids),
                ProcessingResult.workspace_id == workspace_id,
                ProcessingResult.meeting_id.in_(meeting_ids),
                ProcessingResult.status == ProcessingResultStatus.IMPORTED.value,
            )
        )
        results = {row.id: row for row in rows}

    def _resolve(
        meeting_id: UUID,
        slot: MeetingSummarySlot | None,
        template_key: str | None,
    ) -> tuple[MeetingOutcomeSet, ProcessingResult] | None:
        if slot is None:
            # An absent requested/default slot is an honest no-result state.
            return None
        resolved_template_key = template_key or slot.template_key
        outcome = (
            outcomes.get(slot.current_outcome_set_id)
            if slot.current_outcome_set_id is not None
            else None
        )
        if resolved_template_key is not None and (
            outcome is None or outcome.template_key != resolved_template_key
        ):
            return None
        if outcome is None:
            return None
        result = (
            results.get(outcome.processing_result_id)
            if outcome.processing_result_id is not None
            else None
        )
        # The single-meeting read fenced the result with
        # `ProcessingResult.meeting_id == meeting_id`. The batch read asks for
        # every result of the page at once, so the fence has to be repeated
        # here: an outcome of this meeting must never resolve against a result
        # that belongs to a different meeting on the same page.
        if result is not None and result.meeting_id != meeting_id:
            result = None
        return _validate_outcome_resolution(
            outcome=outcome,
            result=result,
            processing_result_id=None,
            include_non_publishable=False,
            allow_legacy_read_only=True,
            slot=slot,
        )

    for meeting_id in meeting_ids:
        resolutions[(meeting_id, None)] = _resolve(
            meeting_id, default_slot_by_meeting[meeting_id], None
        )
        for slot in slots_by_meeting.get(meeting_id, ()):
            resolutions[(meeting_id, slot.template_key)] = _resolve(
                meeting_id, slot, slot.template_key
            )
    if prefetch is not None:
        prefetch.outcome_resolutions.update(resolutions)
    return resolutions


async def batch_latest_accepted_media_revisions(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_ids: Iterable[UUID],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, MediaRevision | None]:
    """Batch variant of `_latest_accepted_media_revision` for a set of meetings."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    meeting_ids = list(dict.fromkeys(meeting_ids))
    result: dict[UUID, MediaRevision | None] = {meeting_id: None for meeting_id in meeting_ids}
    if not meeting_ids:
        return result
    pinned_pairs: list[tuple[UUID, UUID]] = []
    fallback_ids: list[UUID] = []
    for meeting_id in meeting_ids:
        slot = prefetch.summary_slots.get((meeting_id, None)) if prefetch is not None else None
        resolution = (
            prefetch.outcome_resolutions.get((meeting_id, None)) if prefetch is not None else None
        )
        if (
            prefetch is not None
            and (meeting_id, None) in prefetch.outcome_resolutions
            and slot is not None
            and slot.current_outcome_set_id is not None
        ):
            if resolution is not None and resolution[0].media_revision_id is not None:
                pinned_pairs.append((meeting_id, resolution[0].media_revision_id))
        else:
            fallback_ids.append(meeting_id)
    if pinned_pairs:
        rows = await db.scalars(
            select(MediaRevision).where(
                MediaRevision.workspace_id == workspace_id,
                tuple_(MediaRevision.meeting_id, MediaRevision.id).in_(pinned_pairs),
                MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
                MediaRevision.immutable.is_(True),
            )
        )
        found = {row.meeting_id: row for row in rows}
        for meeting_id, _ in pinned_pairs:
            result[meeting_id] = found.get(meeting_id)
    if fallback_ids:
        rows = await db.scalars(
            select(MediaRevision)
            .where(
                MediaRevision.workspace_id == workspace_id,
                MediaRevision.meeting_id.in_(fallback_ids),
                MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
            )
            .distinct(MediaRevision.meeting_id)
            .order_by(
                MediaRevision.meeting_id,
                MediaRevision.revision_number.desc(),
                MediaRevision.updated_at.desc(),
            )
        )
        found = {row.meeting_id: row for row in rows}
        for meeting_id in fallback_ids:
            result[meeting_id] = found.get(meeting_id)
    if prefetch is not None:
        prefetch.accepted_media_revisions.update(result)
    return result


async def batch_effective_complete_results(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    pairs: Iterable[tuple[UUID, UUID | None]],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, ProcessingResult | None]:
    """Batch variant of `_effective_complete_result` for a set of meetings."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    result: dict[UUID, ProcessingResult | None] = {meeting_id: None for meeting_id, _ in pairs}
    revision_pairs = [
        (meeting_id, media_revision_id)
        for meeting_id, media_revision_id in pairs
        if media_revision_id is not None
    ]
    if revision_pairs:
        rows = await db.scalars(
            select(ProcessingResult)
            .join(
                ProcessingWorkflow,
                ProcessingWorkflow.id == ProcessingResult.processing_workflow_id,
            )
            .where(
                ProcessingResult.workspace_id == workspace_id,
                tuple_(ProcessingResult.meeting_id, ProcessingResult.media_revision_id).in_(
                    revision_pairs
                ),
                complete_processing_result_clause(),
            )
            .distinct(ProcessingResult.meeting_id)
            .order_by(
                ProcessingResult.meeting_id,
                ProcessingWorkflow.attempt_ordinal.desc(),
                ProcessingResult.result_version.desc(),
                nullslast(ProcessingResult.imported_at.desc()),
                ProcessingResult.created_at.desc(),
                ProcessingResult.id.desc(),
            )
            .execution_options(populate_existing=True)
        )
        for row in rows:
            if row.meeting_id in result:
                result[row.meeting_id] = row
    if prefetch is not None:
        prefetch.effective_results.update(result)
    return result


async def batch_artifact_policies(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_ids: Iterable[UUID],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, MeetingArtifactPolicy]:
    """Batch variant of `resolve_artifact_policy` for a set of meetings."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    meeting_ids = list(dict.fromkeys(meeting_ids))
    result: dict[UUID, MeetingArtifactPolicy] = {
        meeting_id: _default_artifact_policy(workspace_id, meeting_id)
        for meeting_id in meeting_ids
    }
    if meeting_ids:
        rows = await db.scalars(
            select(MeetingArtifactPolicy)
            .where(
                MeetingArtifactPolicy.workspace_id == workspace_id,
                MeetingArtifactPolicy.meeting_id.in_(meeting_ids),
            )
            .execution_options(populate_existing=True)
        )
        for row in rows:
            result[row.meeting_id] = row
    if prefetch is not None:
        prefetch.artifact_policies.update(result)
    return result


async def batch_archive_audio_for_revisions(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    pairs: Iterable[tuple[UUID, UUID]],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[tuple[UUID, UUID], bool]:
    """Batch variant of `archive_audio_for_revision` for (meeting, revision) pairs."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    pairs = list(dict.fromkeys(pairs))
    # Legacy rows default to archive, exactly like the single helper.
    result: dict[tuple[UUID, UUID], bool] = {pair: True for pair in pairs}
    if pairs:
        rows = await db.scalars(
            select(UploadSession)
            .where(
                UploadSession.workspace_id == workspace_id,
                tuple_(UploadSession.meeting_id, UploadSession.media_revision_id).in_(pairs),
                UploadSession.status == UploadSessionStatus.FINALIZED.value,
            )
            .distinct(UploadSession.meeting_id, UploadSession.media_revision_id)
            .order_by(
                UploadSession.meeting_id,
                UploadSession.media_revision_id,
                UploadSession.created_at.desc(),
                UploadSession.id.desc(),
            )
        )
        for row in rows:
            result[(row.meeting_id, row.media_revision_id)] = bool(row.archive_audio)
    if prefetch is not None:
        prefetch.archive_audio.update(result)
    return result


async def batch_normalization_jobs(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    pairs: Iterable[tuple[UUID, UUID]],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[tuple[UUID, UUID], PlaybackNormalizationJob | None]:
    """Batch variant of `_normalization_job_for_revision` for revision pairs."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    pairs = list(dict.fromkeys(pairs))
    result: dict[tuple[UUID, UUID], PlaybackNormalizationJob | None] = {pair: None for pair in pairs}
    if pairs:
        rows = await db.scalars(
            select(PlaybackNormalizationJob).where(
                PlaybackNormalizationJob.workspace_id == workspace_id,
                tuple_(
                    PlaybackNormalizationJob.meeting_id,
                    PlaybackNormalizationJob.media_revision_id,
                ).in_(pairs),
                PlaybackNormalizationJob.profile_version == CANONICAL_PROFILE_VERSION,
            )
        )
        for row in rows:
            key = (row.meeting_id, row.media_revision_id)
            if key in result:
                result[key] = row
    if prefetch is not None:
        prefetch.normalization_jobs.update(result)
    return result


def _review_audio_candidates():
    return select(TrackArtifact).where(
        ~strict_upload_attempt_query(
            TrackArtifact.workspace_id, TrackArtifact.meeting_id, TrackArtifact.storage_object_key,
        ).exists()
    )


async def batch_canonical_artifacts(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    jobs: Iterable[PlaybackNormalizationJob],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, TrackArtifact | None]:
    """Batch variant of `_validated_canonical_artifact` for a set of jobs."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    jobs = list(jobs)
    result: dict[UUID, TrackArtifact | None] = {job.id: None for job in jobs}
    artifact_ids = {
        job.canonical_track_artifact_id
        for job in jobs
        if job.canonical_track_artifact_id is not None
    }
    artifacts: dict[UUID, TrackArtifact] = {}
    if artifact_ids:
        rows = await db.scalars(
            _review_audio_candidates().where(
                TrackArtifact.workspace_id == workspace_id,
                TrackArtifact.id.in_(artifact_ids),
            )
        )
        artifacts = {row.id: row for row in rows}
    for job in jobs:
        artifact = (
            artifacts.get(job.canonical_track_artifact_id)
            if job.canonical_track_artifact_id is not None
            else None
        )
        result[job.id] = _validate_canonical_artifact(job, artifact)
    if prefetch is not None:
        prefetch.canonical_artifacts.update(result)
    return result


async def batch_result_media_presence(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    result_pairs: Iterable[tuple[UUID, UUID]],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, bool]:
    """Batch variant of the transcript/diarization presence probe.

    ``result_pairs`` carries ``(result_id, meeting_id)``. The single-meeting
    probe fenced segments with ``Segment.meeting_id == meeting.id``, and the
    schema has independent foreign keys, so a segment could otherwise reference
    a result of meeting A while carrying meeting B. Presence is therefore keyed
    by both columns instead of the result alone.
    """
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    pairs = list(dict.fromkeys(result_pairs))
    result_ids = list(dict.fromkeys(result_id for result_id, _ in pairs))
    presence: dict[UUID, bool] = {result_id: False for result_id in result_ids}
    if pairs:
        transcript_pairs = set(
            await db.execute(
                select(TranscriptSegment.processing_result_id, TranscriptSegment.meeting_id)
                .where(
                    TranscriptSegment.workspace_id == workspace_id,
                    TranscriptSegment.processing_result_id.in_(result_ids),
                    TranscriptSegment.meeting_id.in_(
                        [meeting_id for _, meeting_id in pairs]
                    ),
                )
                .distinct()
            )
        )
        diarization_pairs = set(
            await db.execute(
                select(DiarizationSegment.processing_result_id, DiarizationSegment.meeting_id)
                .where(
                    DiarizationSegment.workspace_id == workspace_id,
                    DiarizationSegment.processing_result_id.in_(result_ids),
                    DiarizationSegment.meeting_id.in_(
                        [meeting_id for _, meeting_id in pairs]
                    ),
                )
                .distinct()
            )
        )
        for result_id, meeting_id in pairs:
            presence[result_id] = (
                (result_id, meeting_id) in transcript_pairs
                and (result_id, meeting_id) in diarization_pairs
            )
    if prefetch is not None:
        prefetch.result_media_presence.update(presence)
    return presence


async def _processing_result_is_current(
    db: AsyncSession,
    *,
    meeting: Meeting,
    result: ProcessingResult,
) -> bool:
    slot = await load_meeting_default_slot(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
    )
    pinned_outcome = await load_egress_default_outcome(db, meeting=meeting, slot=slot)
    if pinned_outcome is not None and pinned_outcome.processing_result_id == result.id:
        return True
    effective_result = await _effective_complete_result(db, meeting=meeting)
    return effective_result is not None and effective_result.id == result.id


async def _effective_complete_result(
    db: AsyncSession,
    *,
    meeting: Meeting,
) -> ProcessingResult | None:
    prefetch = active_read_prefetch(db)
    if prefetch is not None and meeting.id in prefetch.effective_results:
        return prefetch.effective_results[meeting.id]
    latest_revision = await db.scalar(
        select(MediaRevision)
        .where(
            MediaRevision.workspace_id == meeting.workspace_id,
            MediaRevision.meeting_id == meeting.id,
            MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
            MediaRevision.immutable.is_(True),
        )
        .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
        .execution_options(populate_existing=True)
    )
    if latest_revision is None:
        return None
    return await db.scalar(
        effective_processing_result_query(
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            media_revision_id=latest_revision.id,
        ).execution_options(populate_existing=True)
    )


async def _record_content_export_denied(
    db: AsyncSession,
    *,
    meeting: Meeting,
    actor_user_id: UUID,
    device_id: UUID,
    artifact_class: ArtifactClass,
    reason: str,
    metadata: Mapping[str, object],
) -> None:
    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type="content_export_denied",
        outcome="denied",
        artifact_class=artifact_class,
        policy_reason=reason,
        metadata={**metadata, "outcome": "denied"},
    )


def _content_export_readiness_allows(scope: str, state: str) -> bool:
    return state == "available" or (scope == "summary" and state == "partial")


def safe_audit_metadata(metadata: Mapping[str, object] | None) -> dict[str, object]:
    if not metadata:
        return {}
    redacted = redact_mapping(metadata)
    safe: dict[str, object] = {}
    for key, value in redacted.items():
        if key not in ALLOWED_AUDIT_KEYS:
            continue
        if isinstance(value, str | int | float | bool) or value is None:
            safe[key] = value
    return safe


async def record_egress_audit_event(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID | None,
    actor_user_id: UUID | None,
    device_id: UUID | None,
    event_type: str,
    outcome: str,
    artifact_class: ArtifactClass | None = None,
    policy_reason: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> MeetingEgressAuditEvent:
    event = MeetingEgressAuditEvent(
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type=event_type,
        artifact_class=artifact_class,
        policy_reason=policy_reason,
        outcome=outcome,
        metadata_json=safe_audit_metadata(metadata),
        created_at=datetime.now(UTC),
    )
    db.add(event)
    try:
        await db.flush()
    except SQLAlchemyError as exc:
        raise ProblemDetail(
            status=503,
            code="audit_unavailable",
            title="Audit unavailable",
            detail="The action failed closed because audit evidence could not be persisted.",
        ) from exc
    return event


async def artifact_egress_states(
    db: AsyncSession,
    *,
    meeting: Meeting,
    access: AccessDecision,
    result: ProcessingResult | None,
) -> list[ArtifactEgressState]:
    if meeting_deletion_active(meeting):
        return _deleted_artifact_states()
    result = await _effective_complete_result(db, meeting=meeting)
    policy = await resolve_artifact_policy(
        db, workspace_id=meeting.workspace_id, meeting_id=meeting.id
    )
    audio_artifacts = await stored_audio_artifacts(
        db, workspace_id=meeting.workspace_id, meeting_id=meeting.id
    )
    published_outcome = await current_outcome_set(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        # Resolve the persisted summary pointer first, then compare it with
        # the selected source below.  Filtering in the resolver would erase
        # the useful stale-revision reason and turn it into generic missing.
        processing_result_id=None,
    )
    states = [
        _audio_state(_effective_audio_download_policy(policy), access, audio_artifacts),
        _transcript_state(
            _effective_policy_value(
                policy.transcript_download, policy_source=policy.policy_source
            ),
            access,
            result,
            transcript_visible=await _transcript_visibility_confirmed(
                db, meeting=meeting, result=result
            ),
        ),
        _summary_state(
            _effective_policy_value(policy.summary_download, policy_source=policy.policy_source),
            access,
            result,
            published_outcome,
        ),
    ]
    package_state = _package_state(
        _effective_policy_value(policy.package_export, policy_source=policy.policy_source),
        access,
        states,
    )
    return states + [package_state]


async def resolve_artifact_policy(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
) -> MeetingArtifactPolicy:
    prefetch = active_read_prefetch(db)
    if prefetch is not None and meeting_id in prefetch.artifact_policies:
        return prefetch.artifact_policies[meeting_id]
    policy = await db.scalar(
        select(MeetingArtifactPolicy)
        .where(
            MeetingArtifactPolicy.workspace_id == workspace_id,
            MeetingArtifactPolicy.meeting_id == meeting_id,
        )
        .execution_options(populate_existing=True)
    )
    if policy is not None:
        return policy
    return _default_artifact_policy(workspace_id, meeting_id)


def _effective_audio_download_policy(policy: MeetingArtifactPolicy) -> str:
    return _effective_policy_value(policy.audio_download, policy_source=policy.policy_source)


def _effective_policy_value(policy_value: str, *, policy_source: str) -> str:
    if (
        policy_value == "disabled"
        and policy_source in IMPLICIT_OWNER_ONLY_POLICY_SOURCES
    ):
        return "owner_only"
    return policy_value


async def stored_audio_artifacts(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    revision: MediaRevision | None = None,
) -> list[TrackArtifact]:
    revision = revision or await _latest_accepted_media_revision(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
    )
    if revision is None:
        return []
    if not await _cached_archive_audio_for_revision(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        media_revision_id=revision.id,
    ):
        return []
    job = await _normalization_job_for_revision(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        media_revision_id=revision.id,
    )
    if job is None or job.state != JobState.READY.value:
        return []
    artifact = await _validated_canonical_artifact(db, job=job)
    return [artifact] if artifact is not None else []


def _is_stored_review_m4a(
    artifact: TrackArtifact,
    *,
    job: PlaybackNormalizationJob | None = None,
) -> bool:
    source_fingerprint = artifact.source_fingerprint_sha256 or ""
    return (
        artifact.track_role == TrackRole.PLAYBACK.value
        and not is_strict_upload_key(artifact.storage_object_key)
        and artifact.status == "stored"
        and artifact.media_revision_id is not None
        and artifact.codec == "m4a-aac-lc"
        and artifact.sample_rate_hz == 48_000
        and artifact.channel_count == 1
        and artifact.duration_seconds > 0
        and 0 < artifact.byte_length <= MAX_OUTPUT_BYTES
        and len(artifact.sha256) == 64
        and artifact.normalization_profile_version == CANONICAL_PROFILE_VERSION
        and artifact.validation_version == VALIDATION_VERSION
        and artifact.validated_at is not None
        and len(source_fingerprint) == 64
        and artifact.derivation_kind is not None
        and (
            job is None
            or (
                job.state == JobState.READY.value
                and job.canonical_track_artifact_id == artifact.id
                and job.workspace_id == artifact.workspace_id
                and job.meeting_id == artifact.meeting_id
                and job.media_revision_id == artifact.media_revision_id
                and job.profile_version == artifact.normalization_profile_version
                and job.validation_version == artifact.validation_version
                and job.source_fingerprint_sha256 == artifact.source_fingerprint_sha256
            )
        )
    )


async def review_playback_state(
    db: AsyncSession,
    *,
    meeting: Meeting,
    access: AccessDecision,
    storage: object | None = None,
    revision: MediaRevision | None = None,
) -> PlaybackPreparationState:
    deletion_state = meeting.deletion_state or DeletionState.NONE.value
    if meeting_deletion_active(meeting):
        deleted = deletion_state == DeletionState.COMPLETE.value or meeting.deleted_at is not None
        return PlaybackPreparationState(
            state="deleted" if deleted else "deleting",
            reason_code="meeting_deleted" if deleted else "meeting_deleting",
            label=playback_reason_copy("meeting_deleted" if deleted else "meeting_deleting"),
        )
    if not access.can_view:
        return PlaybackPreparationState(
            state="unavailable",
            reason_code="access_denied",
            label=playback_reason_copy("access_denied"),
        )

    revision = revision or await _latest_accepted_media_revision(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
    )
    if revision is None:
        return PlaybackPreparationState(
            state="unavailable",
            reason_code="no_audio",
            label=playback_reason_copy("no_audio"),
        )
    if not await _cached_archive_audio_for_revision(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        media_revision_id=revision.id,
    ):
        return PlaybackPreparationState(
            state="unavailable",
            reason_code="audio_not_archived",
            label=playback_reason_copy("audio_not_archived"),
        )
    job = await _normalization_job_for_revision(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        media_revision_id=revision.id,
    )
    if job is None:
        return PlaybackPreparationState(
            state="preparing",
            reason_code="reconciliation_pending",
            label=playback_reason_copy("reconciliation_pending"),
            automatic_recovery=True,
        )

    if job.state == JobState.READY.value:
        playback = await _validated_canonical_artifact(db, job=job)
        if playback is not None:
            object_exists = await _canonical_object_exists(
                storage,
                object_key=playback.storage_object_key,
            )
            if object_exists is not False and (object_exists is not None or storage is None):
                return PlaybackPreparationState(
                    state="available",
                    reason_code="canonical_ready",
                    label=playback_reason_copy("canonical_ready"),
                    can_play=True,
                )
            if object_exists is None:
                return PlaybackPreparationState(
                    state="preparing",
                    reason_code="reconciliation_pending",
                    label=playback_reason_copy("reconciliation_pending"),
                    automatic_recovery=True,
                )
        return PlaybackPreparationState(
            state="preparing",
            reason_code="canonical_artifact_missing",
            label=playback_reason_copy("canonical_artifact_missing"),
            automatic_recovery=True,
        )

    preparing = {
        JobState.QUEUED.value: "normalization_queued",
        JobState.RUNNING.value: "normalization_running",
        JobState.PUBLISHING.value: "normalization_publishing",
        JobState.RETRY_WAIT.value: "normalization_retry_wait",
    }.get(job.state)
    if preparing is not None:
        return PlaybackPreparationState(
            state="preparing",
            reason_code=preparing,
            label=playback_reason_copy(preparing),
            automatic_recovery=True,
        )

    if job.state == JobState.TERMINAL.value:
        reason_code = playback_terminal_reason(job.reason_code)
        return PlaybackPreparationState(
            state="unavailable",
            reason_code=reason_code,
            label=playback_reason_copy(reason_code),
        )

    if job.state == JobState.CANCELLED.value:
        deleted = job.reason_code in {"meeting_deleted", "audio_purged"}
        reason_code = (
            "audio_purged"
            if job.reason_code == "audio_purged"
            else ("meeting_deleted" if deleted else "meeting_deleting")
        )
        return PlaybackPreparationState(
            state="deleted" if deleted else "deleting",
            reason_code=reason_code,
            label=playback_reason_copy(reason_code),
        )

    return PlaybackPreparationState(
        state="preparing",
        reason_code="reconciliation_pending",
        label=playback_reason_copy("reconciliation_pending"),
        automatic_recovery=True,
    )


def _desktop_playback_proof_from_state(
    playback: PlaybackPreparationState,
    *,
    revision: MediaRevision | None,
) -> DesktopPlaybackProof:
    return DesktopPlaybackProof(
        state=playback.state,
        can_play=playback.can_play,
        reason_code=playback.reason_code,
        media_revision_id=revision.id if revision is not None else None,
        local_media_revision_id=revision.local_media_revision_id if revision is not None else None,
        object_verified=False,
        verified_at=None,
        automatic_recovery=playback.automatic_recovery,
    )


async def _playback_object_probe_failure(
    storage: object | None,
    *,
    artifact: TrackArtifact,
    timeout: float,
) -> PlaybackPreparationReasonCode | None:
    """Return a fail-closed reason code, or None when stat and read both pass.

    A successful probe requires the exact stored size and a bounded read of the
    first bytes. It intentionally never assumes that database rows prove object
    existence or readability.
    """

    if storage is None:
        return "reconciliation_pending"
    object_key = artifact.storage_object_key
    if not object_key:
        return "canonical_artifact_missing"

    stat_async = getattr(storage, "stat_object_async", None)
    stat_sync = getattr(storage, "stat_object", None)
    if not callable(stat_async) and not callable(stat_sync):
        return "reconciliation_pending"
    try:
        async with asyncio.timeout(timeout):
            if callable(stat_async):
                stat_result = await stat_async(object_key)
            else:
                stat_result = await to_thread.run_sync(stat_sync, object_key)
            actual_size = (
                stat_result if isinstance(stat_result, int) else getattr(stat_result, "size", None)
            )
    except KeyError:
        return "canonical_artifact_missing"
    except Exception:
        return "reconciliation_pending"
    if not isinstance(actual_size, int) or actual_size != artifact.byte_length:
        return "canonical_artifact_missing"

    iter_object = getattr(storage, "iter_object", None)
    if not callable(iter_object):
        return "reconciliation_pending"
    probe_bytes = min(artifact.byte_length, PLAYBACK_PROOF_READ_PROBE_BYTES)
    if probe_bytes <= 0:
        return "canonical_artifact_missing"

    def read_sync_probe(iterator: object) -> int:
        total = 0
        try:
            for chunk in iterator:  # type: ignore[union-attr]
                if not chunk:
                    continue
                total += min(len(chunk), probe_bytes - total)
                if total >= probe_bytes:
                    break
        finally:
            close = getattr(iterator, "close", None)
            if callable(close):
                close()
        return total

    async def read_async_probe(iterator: object) -> int:
        total = 0
        try:
            async for chunk in iterator:  # type: ignore[union-attr]
                if not chunk:
                    continue
                total += min(len(chunk), probe_bytes - total)
                if total >= probe_bytes:
                    break
        finally:
            aclose = getattr(iterator, "aclose", None)
            if callable(aclose):
                await aclose()
        return total

    try:
        async with asyncio.timeout(timeout):
            iterator = await to_thread.run_sync(
                lambda: iter_object(object_key, offset=0, length=probe_bytes)
            )
            if inspect.isawaitable(iterator):
                iterator = await iterator
            if hasattr(iterator, "__aiter__"):
                total = await read_async_probe(iterator)
            else:
                total = await to_thread.run_sync(lambda: read_sync_probe(iterator))
    except KeyError:
        return "canonical_artifact_missing"
    except Exception:
        return "reconciliation_pending"
    if total != probe_bytes:
        return "reconciliation_pending"
    return None


async def desktop_playback_proof(
    db: AsyncSession,
    *,
    meeting: Meeting,
    access: AccessDecision,
    revision: MediaRevision | None = None,
    storage: object | None = None,
    timeout: float = PLAYBACK_PROOF_TIMEOUT_SECONDS,
) -> DesktopPlaybackProof:
    """Build a per-response proof for the revision playback actually serves.

    The proof fails closed for missing objects, size mismatches, unreadable
    objects, timeouts, archive opt-out, deletion and denied access. It never
    changes the cabinet ``PlaybackPreparationState`` contract.
    """

    actual_revision = revision or await _latest_accepted_media_revision(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
    )
    playback = await review_playback_state(
        db,
        meeting=meeting,
        access=access,
        storage=None,
        revision=actual_revision,
    )
    proof = _desktop_playback_proof_from_state(playback, revision=actual_revision)
    if playback.state != "available" or not playback.can_play:
        return proof
    if actual_revision is None:
        return proof
    if not await archive_audio_for_revision(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        media_revision_id=actual_revision.id,
    ):
        return DesktopPlaybackProof(
            state="unavailable",
            can_play=False,
            reason_code="audio_not_archived",
            media_revision_id=actual_revision.id,
            local_media_revision_id=actual_revision.local_media_revision_id,
            object_verified=False,
            verified_at=None,
            automatic_recovery=False,
        )
    try:
        artifact = await _stored_review_m4a_artifact(
            db,
            meeting=meeting,
            revision=actual_revision,
        )
    except ReviewAudioBuildError as exc:
        reason: PlaybackPreparationReasonCode = (
            "canonical_artifact_missing"
            if str(exc) == "missing_playback_artifact"
            else "reconciliation_pending"
        )
        return DesktopPlaybackProof(
            state="preparing",
            can_play=False,
            reason_code=reason,
            media_revision_id=actual_revision.id,
            local_media_revision_id=actual_revision.local_media_revision_id,
            object_verified=False,
            verified_at=None,
            automatic_recovery=True,
        )
    except Exception:
        return DesktopPlaybackProof(
            state="preparing",
            can_play=False,
            reason_code="reconciliation_pending",
            media_revision_id=actual_revision.id,
            local_media_revision_id=actual_revision.local_media_revision_id,
            object_verified=False,
            verified_at=None,
            automatic_recovery=True,
        )
    failure = await _playback_object_probe_failure(
        storage,
        artifact=artifact,
        timeout=timeout,
    )
    if failure is not None:
        return DesktopPlaybackProof(
            state="preparing",
            can_play=False,
            reason_code=failure,
            media_revision_id=actual_revision.id,
            local_media_revision_id=actual_revision.local_media_revision_id,
            object_verified=False,
            verified_at=None,
            automatic_recovery=True,
        )
    return DesktopPlaybackProof(
        state="available",
        can_play=True,
        reason_code="canonical_ready",
        media_revision_id=actual_revision.id,
        local_media_revision_id=actual_revision.local_media_revision_id,
        object_verified=True,
        verified_at=datetime.now(UTC),
        automatic_recovery=False,
    )


async def _latest_accepted_media_revision(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
) -> MediaRevision | None:
    prefetch = active_read_prefetch(db)
    if prefetch is not None and meeting_id in prefetch.accepted_media_revisions:
        return prefetch.accepted_media_revisions[meeting_id]
    meeting = await db.scalar(
        select(Meeting).where(
            Meeting.workspace_id == workspace_id,
            Meeting.id == meeting_id,
        )
    )
    if meeting is not None and await db.scalar(
        select(MeetingSummarySlot.id).where(
            MeetingSummarySlot.workspace_id == workspace_id,
            MeetingSummarySlot.meeting_id == meeting_id,
            MeetingSummarySlot.is_meeting_default.is_(True),
            MeetingSummarySlot.current_outcome_set_id.is_not(None),
        )
    ) is not None:
        current = await current_outcome_set(
            db,
            workspace_id=workspace_id,
            meeting_id=meeting_id,
            processing_result_id=None,
        )
        if current is None or current.media_revision_id is None:
            return None
        return await db.scalar(
            select(MediaRevision).where(
                MediaRevision.id == current.media_revision_id,
                MediaRevision.workspace_id == workspace_id,
                MediaRevision.meeting_id == meeting_id,
                MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
                MediaRevision.immutable.is_(True),
            )
        )
    return await db.scalar(
        select(MediaRevision)
        .where(
            MediaRevision.workspace_id == workspace_id,
            MediaRevision.meeting_id == meeting_id,
            MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
        )
        .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
    )


async def _cached_archive_audio_for_revision(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    media_revision_id: UUID,
) -> bool:
    prefetch = active_read_prefetch(db)
    key = (meeting_id, media_revision_id)
    if prefetch is not None and key in prefetch.archive_audio:
        return prefetch.archive_audio[key]
    return await archive_audio_for_revision(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        media_revision_id=media_revision_id,
    )


async def _normalization_job_for_revision(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    media_revision_id: UUID,
) -> PlaybackNormalizationJob | None:
    prefetch = active_read_prefetch(db)
    key = (meeting_id, media_revision_id)
    if prefetch is not None and key in prefetch.normalization_jobs:
        return prefetch.normalization_jobs[key]
    return await db.scalar(
        select(PlaybackNormalizationJob).where(
            PlaybackNormalizationJob.workspace_id == workspace_id,
            PlaybackNormalizationJob.meeting_id == meeting_id,
            PlaybackNormalizationJob.media_revision_id == media_revision_id,
            PlaybackNormalizationJob.profile_version == CANONICAL_PROFILE_VERSION,
        )
    )


def _validate_canonical_artifact(
    job: PlaybackNormalizationJob,
    artifact: TrackArtifact | None,
) -> TrackArtifact | None:
    if artifact is None:
        return None
    if (
        artifact.workspace_id != job.workspace_id
        or artifact.meeting_id != job.meeting_id
        or artifact.media_revision_id != job.media_revision_id
    ):
        return None
    if not _is_stored_review_m4a(artifact, job=job):
        return None
    return artifact


async def _validated_canonical_artifact(
    db: AsyncSession,
    *,
    job: PlaybackNormalizationJob,
) -> TrackArtifact | None:
    prefetch = active_read_prefetch(db)
    if prefetch is not None and job.id in prefetch.canonical_artifacts:
        return prefetch.canonical_artifacts[job.id]
    if job.canonical_track_artifact_id is None:
        return None
    artifact = await db.scalar(
        _review_audio_candidates().where(
            TrackArtifact.id == job.canonical_track_artifact_id,
            TrackArtifact.workspace_id == job.workspace_id,
            TrackArtifact.meeting_id == job.meeting_id,
            TrackArtifact.media_revision_id == job.media_revision_id,
        )
    )
    return _validate_canonical_artifact(job, artifact)


async def _canonical_object_exists(
    storage: object | None,
    *,
    object_key: str,
) -> bool | None:
    if storage is None:
        return None
    exists_async = getattr(storage, "object_exists_async", None)
    if callable(exists_async):
        try:
            return bool(await exists_async(object_key))
        except Exception:
            return None
    exists = getattr(storage, "object_exists", None)
    if not callable(exists):
        return None
    try:
        return bool(await to_thread.run_sync(exists, object_key))
    except Exception:
        return None


async def _ensure_review_audio_storage_size(
    storage: object,
    *,
    object_key: str,
    expected_size: int,
) -> None:
    """Fail closed before exposing headers or bytes for a stale object."""
    stat_async = getattr(storage, "stat_object_async", None)
    stat_sync = getattr(storage, "stat_object", None)
    try:
        if callable(stat_async):
            result = await stat_async(object_key)
        elif callable(stat_sync):
            result = await to_thread.run_sync(stat_sync, object_key)
        else:
            raise ReviewAudioBuildError("storage_unavailable")
        actual_size = result if isinstance(result, int) else getattr(result, "size", None)
        if not isinstance(actual_size, int) or actual_size != expected_size:
            raise ReviewAudioBuildError("storage_object_size_mismatch")
    except ReviewAudioBuildError:
        raise
    except Exception as exc:
        raise ReviewAudioBuildError("storage_unavailable") from exc


async def download_artifact(
    db: AsyncSession,
    *,
    storage: object,
    meeting: Meeting,
    access: AccessDecision,
    artifact_class: ArtifactClass,
    result: ProcessingResult | None,
    actor_user_id: UUID,
    device_id: UUID,
    recipient_proof: ShareRecipientAccessProof | None = None,
) -> DownloadArtifact:
    refreshed_meeting = await db.scalar(
        select(Meeting)
        .where(Meeting.workspace_id == meeting.workspace_id, Meeting.id == meeting.id)
        .execution_options(populate_existing=True)
    )
    if refreshed_meeting is None:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    meeting = refreshed_meeting
    if result is not None:
        await db.refresh(result)
    access = await _refresh_egress_access(
        db,
        meeting=meeting,
        access=access,
        actor_user_id=actor_user_id,
        recipient_proof=recipient_proof,
    )
    if meeting_deletion_active(meeting):
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="download_denied",
            outcome="denied",
            artifact_class=artifact_class,
            policy_reason="meeting_deletion_active",
            metadata={"artifact_class": artifact_class, "outcome": "denied"},
        )
        await db.commit()
        raise ProblemDetail(
            status=409, code="meeting_deletion_active", title="Meeting deletion is in progress"
        )
    if artifact_class == "transcript":
        result = await _effective_complete_result(db, meeting=meeting)
    if artifact_class == "transcript" and result is not None and not await _processing_result_is_current(
        db, meeting=meeting, result=result
    ):
        await _record_content_export_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            artifact_class=artifact_class,
            reason="export_revision_stale",
            metadata={"artifact_class": artifact_class, "outcome": "denied"},
        )
        await db.commit()
        raise ProblemDetail(status=409, code="export_revision_stale", title="Export revision is stale")
    states = {
        state.artifact_class: state
        for state in await artifact_egress_states(db, meeting=meeting, access=access, result=result)
    }
    state = states.get(artifact_class)
    if state is None or state.state != "available" or artifact_class == "package":
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="download_denied",
            outcome="denied",
            artifact_class=artifact_class,
            policy_reason=state.reason if state is not None else "unsupported_artifact",
            metadata={"artifact_class": artifact_class, "outcome": "denied"},
        )
        await db.commit()
        raise ProblemDetail(status=409, code="artifact_unavailable", title="Artifact unavailable")

    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type="download_requested",
        outcome="allowed",
        artifact_class=artifact_class,
        policy_reason="policy_allowed",
        metadata={
            "artifact_class": artifact_class,
            "viewer_access_state": access.state,
            "request_class": "download",
        },
    )
    if artifact_class == "audio":
        try:
            playback = await _stored_review_m4a_artifact(db, meeting=meeting)
            await _ensure_review_audio_storage_size(
                storage,
                object_key=playback.storage_object_key,
                expected_size=playback.byte_length,
            )
            raw_stream = await _stream_storage_object(
                storage,
                playback.storage_object_key,
                offset=0,
                length=playback.byte_length,
            )
            body = _bounded_public_stream(raw_stream, expected_length=playback.byte_length)
        except ReviewAudioBuildError as exc:
            status = 503 if exc.reason in {"storage_unavailable", "storage_timeout"} else 409
            code = "storage_unavailable" if status == 503 else "audio_unavailable"
            title = "Storage unavailable" if status == 503 else "Audio unavailable"
            await record_egress_audit_event(
                db,
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
                actor_user_id=actor_user_id,
                device_id=device_id,
                event_type="download_denied",
                outcome="denied",
                artifact_class=artifact_class,
                policy_reason=exc.reason,
                metadata={
                    "artifact_class": artifact_class,
                    "outcome": "denied",
                    "request_class": "download",
                },
            )
            await db.commit()
            raise ProblemDetail(status=status, code=code, title=title) from exc
        filename = resolved_playback_download_filename(
            canonical_file_stem=getattr(meeting, "canonical_file_stem", None),
            storage_object_key=playback.storage_object_key,
        )
        media_type = "audio/mp4"
        byte_length = playback.byte_length
        source_mode = "stored_review_m4a"
    elif artifact_class == "transcript":
        body = (await _transcript_text(db, meeting=meeting, result=result)).encode("utf-8")
        filename = "meeting-transcript.txt"
        media_type = "text/plain; charset=utf-8"
        byte_length = len(body)
        source_mode = None
    else:
        body = b"Summary artifact is not materialized in this MVP seed.\n"
        filename = "meeting-summary.txt"
        media_type = "text/plain; charset=utf-8"
        byte_length = len(body)
        source_mode = None

    download_metadata: dict[str, object] = {
        "artifact_class": artifact_class,
        "outcome": "prepared" if artifact_class == "audio" else "completed",
        "byte_length": byte_length,
        "source_mode": source_mode,
    }
    if artifact_class == "audio":
        download_metadata["stream_state"] = "prepared"

    try:
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="download_stream_prepared"
            if artifact_class == "audio"
            else "download_completed",
            outcome="prepared" if artifact_class == "audio" else "completed",
            artifact_class=artifact_class,
            policy_reason="policy_allowed",
            metadata=download_metadata,
        )
    except BaseException:
        close = getattr(body, "close", None)
        if callable(close):
            close()
        raise
    return DownloadArtifact(
        filename=filename, media_type=media_type, body=body, byte_length=byte_length
    )


async def playback_artifact(
    db: AsyncSession,
    *,
    storage: object,
    meeting: Meeting,
    access: AccessDecision,
    actor_user_id: UUID | None,
    device_id: UUID | None,
    range_header: str | None = None,
    recipient_proof: ShareRecipientAccessProof | None = None,
    public_proof: PublicShareProof | None = None,
    media_version: str | None = None,
) -> PlaybackArtifact:
    refreshed_meeting = await db.scalar(
        select(Meeting)
        .where(Meeting.workspace_id == meeting.workspace_id, Meeting.id == meeting.id)
        .execution_options(populate_existing=True)
    )
    if refreshed_meeting is None:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    meeting = refreshed_meeting
    revision = None
    if public_proof is not None:
        from twobrain_rec_server.cabinet.public_sharing import (
            current_media,
            public_access,
            validate_public_proof,
        )
        if public_proof.meeting_id != meeting.id or public_proof.workspace_id != meeting.workspace_id or actor_user_id is not None:
            raise ProblemDetail(status=404, code="share_not_found", title="Share not found")
        await validate_public_proof(db, proof=public_proof, require_full=True)
        revision, _, current_version = await current_media(db, meeting=meeting)
        if media_version != current_version:
            raise ProblemDetail(status=409, code="shared_media_changed", title="Shared recording changed")
        access = public_access()
    else:
        access = await _refresh_egress_access(db, meeting=meeting, access=access,
            actor_user_id=actor_user_id, recipient_proof=recipient_proof)
    if meeting_deletion_active(meeting):
        await _record_playback_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            reason="meeting_deletion_active",
        )
        await db.commit()
        raise ProblemDetail(
            status=409, code="meeting_deletion_active", title="Meeting deletion is in progress"
        )

    # A public request without a versioned revision cannot fall back to the owner's selection.
    playback_state = None if public_proof is not None and revision is None else (
        await review_playback_state(db, meeting=meeting, access=access, revision=revision)
    )
    if playback_state is None or not playback_state.can_play:
        await _record_playback_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            reason=playback_state.reason_code if playback_state else "no_audio",
        )
        await db.commit()
        raise ProblemDetail(status=409, code="playback_unavailable", title="Playback unavailable")

    try:
        playback = await _stored_review_m4a_artifact(db, meeting=meeting, revision=revision)
        await _ensure_review_audio_storage_size(
            storage,
            object_key=playback.storage_object_key,
            expected_size=playback.byte_length,
        )
    except ReviewAudioBuildError as exc:
        reason = exc.reason if isinstance(exc, ReviewAudioBuildError) else "storage_unavailable"
        status = 503 if reason in {"storage_unavailable", "storage_timeout"} else 409
        code = "storage_unavailable" if status == 503 else "review_audio_unavailable"
        title = "Storage unavailable" if status == 503 else "Review audio unavailable"
        await _record_playback_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            reason=reason,
        )
        await db.commit()
        raise ProblemDetail(status=status, code=code, title=title) from exc

    try:
        status_code, headers, offset, length = _playback_response_for_range(
            playback.byte_length,
            range_header,
            filename=resolved_playback_download_filename(
                canonical_file_stem=getattr(refreshed_meeting, "canonical_file_stem", None),
                storage_object_key=playback.storage_object_key,
            ),
        )
    except ProblemDetail:
        await _record_playback_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            reason="playback_range_not_satisfiable",
        )
        await db.commit()
        raise

    try:
        raw_stream = await _stream_storage_object(
            storage,
            playback.storage_object_key,
            offset=offset,
            length=length,
        )
        response_body = _bounded_public_stream(raw_stream, expected_length=length)
    except (KeyError, ReviewAudioBuildError) as exc:
        reason = exc.reason if isinstance(exc, ReviewAudioBuildError) else "storage_unavailable"
        status = 503 if reason in {"storage_unavailable", "storage_timeout"} else 409
        code = "storage_unavailable" if status == 503 else "review_audio_unavailable"
        title = "Storage unavailable" if status == 503 else "Review audio unavailable"
        await _record_playback_denied(
            db,
            meeting=meeting,
            actor_user_id=actor_user_id,
            device_id=device_id,
            reason=reason,
        )
        await db.commit()
        raise ProblemDetail(status=status, code=code, title=title) from exc

    try:
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="playback_requested",
            outcome="allowed",
            artifact_class="audio",
            policy_reason="server_mediated_review_playback",
            metadata={
                "artifact_class": "audio",
                "viewer_access_state": access.state,
                **({"share_grant_id": str(public_proof.grant_id)} if public_proof is not None else {}),
                "request_class": "playback",
                "source_mode": "stored_review_m4a",
            },
        )
        playback_metadata: dict[str, object] = {
            "artifact_class": "audio",
            "outcome": "prepared",
            "byte_length": length,
            "source_mode": "stored_review_m4a",
            "stream_state": "prepared",
        }
        if length > 0:
            playback_metadata["range_start"] = offset
            playback_metadata["range_end"] = offset + length - 1

        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="playback_stream_prepared",
            outcome="prepared",
            artifact_class="audio",
            policy_reason="server_mediated_review_playback",
            metadata=playback_metadata,
        )
    except BaseException:
        close = getattr(response_body, "close", None)
        if callable(close):
            close()
        raise
    return PlaybackArtifact(
        media_type="audio/mp4",
        body=response_body,
        status_code=status_code,
        headers=headers,
    )


async def _stored_review_m4a_artifact(
    db: AsyncSession,
    *,
    meeting: Meeting,
    revision: MediaRevision | None = None,
) -> TrackArtifact:
    artifacts = {
        artifact.track_role: artifact
        for artifact in await stored_audio_artifacts(
            db, workspace_id=meeting.workspace_id, meeting_id=meeting.id, revision=revision
        )
    }
    playback = artifacts.get(TrackRole.PLAYBACK.value)
    if playback is None or not _is_stored_review_m4a(playback):
        raise ReviewAudioBuildError("missing_playback_artifact")
    return playback


async def _stream_storage_object(
    storage: object,
    object_key: str,
    *,
    offset: int,
    length: int,
) -> Iterator[bytes]:
    iter_object = getattr(storage, "iter_object", None)
    if iter_object is None:
        raise ReviewAudioBuildError("storage_unavailable")
    try:
        return await to_thread.run_sync(
            lambda: iter_object(object_key, offset=offset, length=length)
        )
    except KeyError as exc:
        raise ReviewAudioBuildError("storage_unavailable") from exc
    except Exception as exc:
        raise ReviewAudioBuildError("storage_unavailable") from exc


def _playback_response_for_range(
    total_length: int,
    range_header: str | None,
    *,
    filename: str,
) -> tuple[int, dict[str, str], int, int]:
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, no-store",
        "Content-Disposition": build_content_disposition("inline", filename),
        "X-Content-Type-Options": "nosniff",
    }
    if not range_header:
        headers["Content-Length"] = str(total_length)
        return 200, headers, 0, total_length

    byte_range = _parse_playback_byte_range(range_header, total_length=total_length)
    length = byte_range.end - byte_range.start + 1
    headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{total_length}"
    headers["Content-Length"] = str(length)
    return 206, headers, byte_range.start, length


def _parse_playback_byte_range(range_header: str, *, total_length: int) -> PlaybackByteRange:
    if total_length <= 0 or not range_header.startswith("bytes="):
        raise ProblemDetail(
            status=416,
            code="playback_range_not_satisfiable",
            title="Playback range not satisfiable",
        )
    range_spec = range_header.removeprefix("bytes=").strip()
    if "," in range_spec or "-" not in range_spec:
        raise ProblemDetail(
            status=416,
            code="playback_range_not_satisfiable",
            title="Playback range not satisfiable",
        )
    start_text, end_text = range_spec.split("-", 1)
    try:
        if start_text == "":
            suffix_length = int(end_text)
            if suffix_length <= 0:
                raise ValueError
            start = max(total_length - suffix_length, 0)
            end = total_length - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else total_length - 1
    except ValueError as exc:
        raise ProblemDetail(
            status=416,
            code="playback_range_not_satisfiable",
            title="Playback range not satisfiable",
        ) from exc
    if start < 0 or end < start or start >= total_length:
        raise ProblemDetail(
            status=416,
            code="playback_range_not_satisfiable",
            title="Playback range not satisfiable",
        )
    return PlaybackByteRange(start=start, end=min(end, total_length - 1))


async def _record_playback_denied(
    db: AsyncSession,
    *,
    meeting: Meeting,
    actor_user_id: UUID,
    device_id: UUID,
    reason: str | None,
) -> None:
    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type="playback_denied",
        outcome="denied",
        artifact_class="audio",
        policy_reason=reason or "playback_unavailable",
        metadata={"artifact_class": "audio", "outcome": "denied", "request_class": "playback"},
    )


async def create_export_package(
    db: AsyncSession,
    *,
    meeting: Meeting,
    access: AccessDecision,
    requested_artifacts: list[ArtifactClass],
    result: ProcessingResult | None,
    actor_user_id: UUID,
    device_id: UUID,
) -> ExportPackageResponse:
    meeting = await _lock_export_meeting(db, meeting)
    access = await _refresh_egress_access(
        db, meeting=meeting, access=access, actor_user_id=actor_user_id
    )
    default_slot = (
        await load_meeting_default_slot(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
        )
        if "summary" in requested_artifacts
        else None
    )
    if meeting_deletion_active(meeting):
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="export_denied",
            artifact_class="package",
            outcome="denied",
            policy_reason="meeting_deletion_active",
            metadata={"artifact_class": "package", "outcome": "denied"},
        )
        await db.commit()
        raise ProblemDetail(
            status=409, code="meeting_deletion_active", title="Meeting deletion is in progress"
        )
    states = {
        state.artifact_class: state
        for state in await artifact_egress_states(db, meeting=meeting, access=access, result=result)
    }
    package_state = states.get("package")
    if package_state is None or package_state.state != "available":
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="export_denied",
            artifact_class="package",
            outcome="denied",
            policy_reason=package_state.reason
            if package_state is not None
            else "package_export_unavailable",
            metadata={"artifact_class": "package", "outcome": "denied"},
        )
        await db.commit()
        raise ProblemDetail(status=409, code="export_unavailable", title="Export unavailable")
    requested = [artifact for artifact in requested_artifacts if artifact != "package"]
    included = [
        artifact
        for artifact in requested
        if states.get(artifact) is not None and states[artifact].state == "available"
    ]
    excluded = [
        ExportPackageExclusion(
            artifact_class=artifact,
            policy_reason=(
                states[artifact].reason
                if states.get(artifact) is not None
                else "unsupported_artifact"
            )
            or "unavailable",
        )
        for artifact in requested
        if artifact not in included
    ]
    if not included:
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="export_denied",
            artifact_class="package",
            outcome="denied",
            policy_reason="no_allowed_artifacts",
            metadata={"artifact_class": "package", "outcome": "denied"},
        )
        await db.commit()
        raise ProblemDetail(status=409, code="export_unavailable", title="Export unavailable")

    summary_pin: dict[str, str] | None = None
    if "summary" in included:
        default_outcome = await load_egress_default_outcome(
            db,
            meeting=meeting,
            slot=default_slot,
        )
        if default_outcome is None or default_slot is None:
            raise ProblemDetail(
                status=409,
                code="summary_default_missing",
                title="Summary default is unavailable",
            )
        summary_pin = {
            "template_key": default_slot.template_key,
            "outcome_set_id": str(default_outcome.id),
        }
    manifest = _export_manifest(
        meeting,
        included=included,
        excluded=excluded,
        summary_pin=summary_pin,
    )
    body = json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8")
    package = ExportPackage(
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        requested_by_user_id=actor_user_id,
        status="ready",
        included_artifacts=included,
        excluded_artifacts=[item.model_dump(mode="json") for item in excluded],
        manifest_json=manifest,
        byte_length=len(body),
        ready_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type="export_requested",
        artifact_class="package",
        outcome="allowed",
        policy_reason="policy_filtered_package",
        metadata={"artifact_class": "package", "request_class": "export"},
    )
    db.add(package)
    await db.flush()
    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type="export_completed",
        artifact_class="package",
        outcome="completed",
        policy_reason="policy_filtered_package",
        metadata={
            "artifact_class": "package",
            "export_id": str(package.id),
            "byte_length": len(body),
        },
    )
    return ExportPackageResponse(
        export_id=package.id,
        status="ready",
        included_artifacts=included,
        excluded_artifacts=excluded,
    )


async def export_package_bytes(
    db: AsyncSession,
    *,
    meeting: Meeting,
    access: AccessDecision,
    export_id: UUID,
    actor_user_id: UUID,
    device_id: UUID,
) -> DownloadArtifact:
    meeting = await _lock_export_meeting(db, meeting)
    access = await _refresh_egress_access(
        db, meeting=meeting, access=access, actor_user_id=actor_user_id
    )
    if meeting_deletion_active(meeting):
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="export_denied",
            artifact_class="package",
            outcome="denied",
            policy_reason="meeting_deletion_active",
            metadata={"artifact_class": "package", "outcome": "denied"},
        )
        await db.commit()
        raise ProblemDetail(
            status=409, code="meeting_deletion_active", title="Meeting deletion is in progress"
        )
    if not access.can_export:
        raise ProblemDetail(status=403, code="export_forbidden", title="Export is not available")
    package = await db.scalar(
        select(ExportPackage).where(
            ExportPackage.workspace_id == meeting.workspace_id,
            ExportPackage.meeting_id == meeting.id,
            ExportPackage.id == export_id,
            ExportPackage.status == "ready",
        )
    )
    if package is None:
        raise ProblemDetail(status=404, code="export_not_found", title="Export not found")
    if package.expires_at is not None and package.expires_at <= datetime.now(UTC):
        await record_egress_audit_event(
            db,
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            actor_user_id=actor_user_id,
            device_id=device_id,
            event_type="export_denied",
            artifact_class="package",
            outcome="denied",
            policy_reason="export_expired",
            metadata={"artifact_class": "package", "export_id": str(package.id)},
        )
        await db.commit()
        raise ProblemDetail(status=410, code="export_expired", title="Export has expired")
    body = json.dumps(package.manifest_json, ensure_ascii=False, sort_keys=True).encode("utf-8")
    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=actor_user_id,
        device_id=device_id,
        event_type="export_completed",
        artifact_class="package",
        outcome="completed",
        policy_reason="ready_package_downloaded",
        metadata={
            "artifact_class": "package",
            "export_id": str(package.id),
            "byte_length": len(body),
        },
    )
    return DownloadArtifact(
        filename="meeting-export.json",
        media_type="application/json",
        body=body,
        byte_length=len(body),
    )


async def activity_response(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    viewer_user_id: UUID,
) -> MeetingActivityResponse:
    events = (
        await db.scalars(
            select(MeetingEgressAuditEvent)
            .where(
                MeetingEgressAuditEvent.workspace_id == workspace_id,
                MeetingEgressAuditEvent.meeting_id == meeting_id,
            )
            .order_by(MeetingEgressAuditEvent.created_at.desc(), MeetingEgressAuditEvent.id.desc())
            .limit(50)
        )
    ).all()
    items = [
        MeetingActivityItem(
            event_id=event.id,
            event_type=event.event_type,
            actor_label="You" if event.actor_user_id == viewer_user_id else "User",
            artifact_class=event.artifact_class,  # type: ignore[arg-type]
            outcome=event.outcome,  # type: ignore[arg-type]
            reason=event.policy_reason,
            created_at=event.created_at,
        )
        for event in events
    ]
    return MeetingActivityResponse(
        meeting_id=meeting_id, redaction_state="metadata_only", items=items
    )


def meeting_deletion_active(meeting: Meeting) -> bool:
    return meeting_is_deleted_or_deleting(meeting)


async def _lock_export_meeting(db: AsyncSession, meeting: Meeting) -> Meeting:
    locked = await db.scalar(
        select(Meeting)
        .where(Meeting.workspace_id == meeting.workspace_id, Meeting.id == meeting.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return locked


def _deleted_artifact_states() -> list[ArtifactEgressState]:
    return [
        ArtifactEgressState(
            artifact_class=artifact_class,
            state="deleted",
            label="Deleted",
            reason="Meeting deletion is in progress. Use the deletion report for lifecycle truth.",
            action="disabled",
        )
        for artifact_class in ("audio", "transcript", "summary", "package")
    ]


def _audio_state(
    policy_value: str, access: AccessDecision, artifacts: list[TrackArtifact]
) -> ArtifactEgressState:
    blocked = _policy_blocked_state("audio", policy_value, access)
    if blocked is not None:
        return blocked
    playback = next(
        (
            artifact
            for artifact in artifacts
            if artifact.track_role == TrackRole.PLAYBACK.value and _is_stored_review_m4a(artifact)
        ),
        None,
    )
    if playback is None:
        return ArtifactEgressState(
            artifact_class="audio",
            state="missing",
            label="Audio unavailable",
            reason="missing_playback_artifact",
            action="disabled",
        )
    return ArtifactEgressState(
        artifact_class="audio",
        state="available",
        label="Download audio",
        reason="Server-mediated download; no storage URL is exposed.",
        action="download",
    )


def _transcript_state(
    policy_value: str,
    access: AccessDecision,
    result: ProcessingResult | None,
    *,
    transcript_visible: bool | None = None,
) -> ArtifactEgressState:
    blocked = _policy_blocked_state("transcript", policy_value, access)
    if blocked is not None:
        return blocked
    if result is None:
        return ArtifactEgressState(
            artifact_class="transcript",
            state="missing",
            label="Transcript unavailable",
            reason="No transcript result is available.",
            action="disabled",
        )
    if result.status != ProcessingResultStatus.IMPORTED.value:
        return ArtifactEgressState(
            artifact_class="transcript",
            state="processing",
            label="Transcript processing",
            reason="Transcript is still being processed.",
            action="disabled",
        )
    if transcript_visible is None:
        transcript_visible = bool(
            result.transcript_status == ProcessingAvailabilityStatus.AVAILABLE.value
            and result.segment_count > 0
            and result.diarization_status == ProcessingAvailabilityStatus.AVAILABLE.value
            and result.diarization_segment_count > 0
        )
    if transcript_visible:
        return ArtifactEgressState(
            artifact_class="transcript",
            state="available",
            label="Download transcript",
            reason="Transcript is available through server-mediated egress.",
            action="download",
        )
    return ArtifactEgressState(
        artifact_class="transcript",
        state="missing",
        label="Transcript unavailable",
        reason="Transcript remains hidden until same-attempt diarization is confirmed.",
        action="disabled",
    )


def _summary_state(
    policy_value: str,
    access: AccessDecision,
    result: ProcessingResult | None,
    outcome_set: MeetingOutcomeSet | None = None,
) -> ArtifactEgressState:
    blocked = _policy_blocked_state("summary", policy_value, access)
    if blocked is not None:
        return blocked
    if outcome_set is not None:
        stale = bool(
            result is not None
            and (
                outcome_set.processing_result_id != result.id
                or outcome_set.media_revision_id != result.media_revision_id
            )
        )
        return ArtifactEgressState(
            artifact_class="summary",
            state="available",
            label="Download summary",
            reason=(
                "stored_summary_revision_stale"
                if stale
                else "Summary policy allows server-mediated egress."
            ),
            action="download",
        )
    return ArtifactEgressState(
        artifact_class="summary",
        state="missing",
        label="Summary unavailable",
        reason="Summary notes are not available yet.",
        action="disabled",
    )


def _package_state(
    policy_value: str,
    access: AccessDecision,
    artifact_states: list[ArtifactEgressState],
) -> ArtifactEgressState:
    blocked = _policy_blocked_state(
        "package", policy_value, access, required_action="export"
    )
    if blocked is not None:
        return blocked
    if any(state.state == "available" for state in artifact_states):
        return ArtifactEgressState(
            artifact_class="package",
            state="available",
            label="Export package",
            reason="Package will include only currently allowed artifacts.",
            action="export",
        )
    return ArtifactEgressState(
        artifact_class="package",
        state="missing",
        label="Export unavailable",
        reason="No exportable artifact is currently available.",
        action="disabled",
    )


def _policy_blocked_state(
    artifact_class: ArtifactClass,
    policy_value: str,
    access: AccessDecision,
    *,
    required_action: str = "download",
) -> ArtifactEgressState | None:
    if not access.can_view:
        return ArtifactEgressState(
            artifact_class=artifact_class,
            state="policy_blocked",
            label="Access required",
            reason="Viewer cannot access this meeting.",
            action="disabled",
        )
    action_allowed = access.can_export if required_action == "export" else access.can_download
    if not action_allowed:
        return ArtifactEgressState(
            artifact_class=artifact_class,
            state="policy_blocked",
            label="Not allowed",
            reason=f"Viewer is not allowed to {required_action} this artifact.",
            action="disabled",
        )
    if policy_value == "disabled":
        return ArtifactEgressState(
            artifact_class=artifact_class,
            state="policy_blocked",
            label="Disabled by policy",
            reason="Workspace policy disables this artifact egress.",
            action="disabled",
        )
    if policy_value == "owner_only" and access.state != "owner":
        return ArtifactEgressState(
            artifact_class=artifact_class,
            state="owner_only",
            label="Owner only",
            reason="Only the meeting owner can use this artifact action.",
            action="disabled",
        )
    if policy_value not in {"allowed", "owner_only"}:
        return ArtifactEgressState(
            artifact_class=artifact_class,
            state="policy_blocked",
            label="Disabled by policy",
            reason="No accepted egress policy is available.",
            action="disabled",
        )
    return None


async def _transcript_text(
    db: AsyncSession,
    *,
    meeting: Meeting,
    result: ProcessingResult | None,
) -> str:
    if not await _transcript_visibility_confirmed(db, meeting=meeting, result=result):
        return ""
    segments = (
        await db.scalars(
            select(TranscriptSegment)
            .where(
                TranscriptSegment.workspace_id == meeting.workspace_id,
                TranscriptSegment.meeting_id == meeting.id,
                TranscriptSegment.processing_result_id == result.id,
            )
            .order_by(TranscriptSegment.sequence.asc(), TranscriptSegment.start_seconds.asc())
        )
    ).all()
    lines: list[str] = []
    for segment in segments:
        start = _format_decimal_timestamp(segment.start_seconds)
        lines.append(f"[{start}] {segment.text}")
    return "\n".join(lines) + ("\n" if lines else "")


def _format_decimal_timestamp(value: Decimal) -> str:
    return format_timestamp(value)


def _export_manifest(
    meeting: Meeting,
    *,
    included: list[ArtifactClass],
    excluded: list[ExportPackageExclusion],
    summary_pin: dict[str, str] | None = None,
) -> dict[str, object]:
    manifest: dict[str, object] = {
        "meeting_id": str(meeting.id),
        "title": meeting.title or "Untitled meeting",
        "generated_at": datetime.now(UTC).isoformat(),
        "included_artifacts": included,
        "excluded_artifacts": [item.model_dump(mode="json") for item in excluded],
        "deletion_truth": DELETION_TRUTH_COPY,
    }
    if summary_pin is not None:
        manifest["summary_revision"] = summary_pin
    return manifest


class _BoundedPublicStream:
    """Storage yields bounded chunks; validate length and guarantee deterministic close."""

    def __init__(self, body: object, *, expected_length: int) -> None:
        self._body = body
        self._expected_length = expected_length
        self._received = 0
        self._iterator: object | None = None
        self._finished = False
        self._closed = False

    def __iter__(self) -> _BoundedPublicStream:
        return self

    def __next__(self) -> bytes:
        if self._closed or self._finished:
            raise StopIteration
        if self._iterator is None:
            self._iterator = iter(self._body)  # type: ignore[arg-type]
        try:
            chunk = next(self._iterator)  # type: ignore[call-overload]
        except StopIteration:
            self._finished = True
            self.close()
            if self._received != self._expected_length:
                raise ReviewAudioBuildError("storage_object_size_mismatch") from None
            raise
        except BaseException:
            self.close()
            raise
        if not isinstance(chunk, bytes) or len(chunk) > 4 * 1024 * 1024:
            self.close()
            raise ReviewAudioBuildError("storage_object_size_mismatch")
        self._received += len(chunk)
        if self._received > self._expected_length:
            self.close()
            raise ReviewAudioBuildError("storage_object_size_mismatch")
        return chunk

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            close_iter = getattr(self._iterator, "close", None)
            if callable(close_iter):
                close_iter()
        finally:
            close_body = getattr(self._body, "close", None)
            if callable(close_body):
                close_body()


def _bounded_public_stream(body, *, expected_length):
    """Wrap raw storage chunks so length checks and close() work even before iteration."""
    return _BoundedPublicStream(body, expected_length=expected_length)
