from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import Select, case, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.schemas import TrackDescriptor
from twobrain_rec_server.billing.source_lifecycle import admit_transient_media
from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.models import (
    IngestAuditEvent,
    ManifestSnapshot,
    MediaRevision,
    Meeting,
    ProcessingPlaceholder,
    PurgeJournal,
    TemporaryUploadObject,
    TrackArtifact,
    UploadPart,
    UploadSession,
    Workspace,
)
from twobrain_rec_server.domain.statuses import (
    MediaRevisionSourceKind,
    MediaRevisionStatus,
    MeetingStatus,
    ProcessingStatus,
    TrackRole,
    UploadSessionStatus,
    UploadStrategy,
)
from twobrain_rec_server.ingest.media_revisions import (
    initial_media_revision_id,
    initial_media_revision_source_kind,
    initial_media_revision_status,
    normalize_initial_local_media_revision_id,
)
from twobrain_rec_server.storage.strict_upload_keys import (
    STRICT_UPLOAD_ATTEMPT,
    is_strict_upload_key,
)

if TYPE_CHECKING:
    from twobrain_rec_server.ingest.strict_upload import StagedStrictUpload

_STRICT_PUBLICATION = "strict_upload_publication"


@dataclass(slots=True)
class MeetingRecord:
    id: UUID
    workspace_id: UUID
    organization_id: UUID
    created_by_user_id: UUID
    device_id: UUID
    local_recording_id: str
    duration_seconds: int
    title: str | None
    title_source: str = "legacy_unknown"
    title_updated_at: datetime | None = None
    canonical_file_stem: str | None = None
    create_request_fingerprint_sha256: str | None = None
    local_media_revision_id: str | None = None
    media_revision_id: UUID | None = None
    media_revision_number: int = 1
    media_revision_status: MediaRevisionStatus = field(default_factory=initial_media_revision_status)
    media_revision_source_kind: MediaRevisionSourceKind = field(default_factory=initial_media_revision_source_kind)
    started_at: datetime | None = None
    ended_at: datetime | None = None
    recording_display_timezone_offset_minutes: int | None = None
    requested_language: str | None = None
    status: MeetingStatus = MeetingStatus.DRAFT
    processing_status: ProcessingStatus = ProcessingStatus.NOT_SUBMITTED
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(slots=True)
class UploadPartRecord:
    track_role: TrackRole
    part_number: int
    byte_offset: int
    byte_length: int
    sha256: str
    object_key: str
    data: bytes


@dataclass(slots=True)
class UploadSessionRecord:
    id: UUID
    meeting_id: UUID
    workspace_id: UUID
    organization_id: UUID
    device_id: UUID
    created_by_user_id: UUID
    status: UploadSessionStatus
    expires_at: datetime
    media_revision_id: UUID | None = None
    media_revision_source_kind: MediaRevisionSourceKind = MediaRevisionSourceKind.INITIAL_MIXED_RECORDING
    upload_strategy: UploadStrategy = UploadStrategy.SERVER_MEDIATED
    processing_status: ProcessingStatus = ProcessingStatus.NOT_SUBMITTED
    archive_audio: bool = True
    expected_track_roles: list[TrackRole] = field(
        default_factory=lambda: [TrackRole.MANIFEST, TrackRole.MEDIA, TrackRole.PLAYBACK]
    )
    expected_track_sizes: dict[TrackRole, int] = field(default_factory=dict)
    finalized_at: datetime | None = None
    idempotency_key: str | None = None
    parts: dict[tuple[TrackRole, int], UploadPartRecord] = field(default_factory=dict)
    calendar_match_attempt_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class FinalizedUploadCustody:
    """Revision-scoped proof of the finalized upload choice."""

    session_id: UUID
    media_revision_id: UUID
    archive_audio: bool
    finalized_at: datetime | None
    local_media_revision_id: str | None = None


@dataclass(slots=True)
class AuditEvent:
    event_type: str
    workspace_id: UUID
    meeting_id: UUID | None
    upload_session_id: UUID | None
    metadata: dict[str, object]
    media_revision_id: UUID | None = None
    actor_user_id: UUID | None = None
    device_id: UUID | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


_MAX_RETAINED_AUDIT_EVENTS = 1000
_MAX_RETAINED_CACHE_ENTRIES = 1024


class InMemoryIngestStore:
    def __init__(self) -> None:
        self.meetings: dict[UUID, MeetingRecord] = {}
        self.meetings_by_local_id: dict[tuple[UUID, UUID, str], UUID] = {}
        self.sessions: dict[UUID, UploadSessionRecord] = {}
        # Nothing reads these events back (they are persisted by the caller);
        # keep only a bounded tail so a long-running process does not grow.
        self.audit_events: deque[AuditEvent] = deque(maxlen=_MAX_RETAINED_AUDIT_EVENTS)

    def remember_meeting(self, meeting: MeetingRecord) -> None:
        key = (meeting.workspace_id, meeting.created_by_user_id, meeting.local_recording_id)
        if meeting.id in self.meetings:
            self.meetings.pop(meeting.id, None)
        while len(self.meetings) >= _MAX_RETAINED_CACHE_ENTRIES:
            oldest_id, oldest = next(iter(self.meetings.items()))
            self.meetings.pop(oldest_id, None)
            oldest_key = (
                oldest.workspace_id,
                oldest.created_by_user_id,
                oldest.local_recording_id,
            )
            if self.meetings_by_local_id.get(oldest_key) == oldest_id:
                self.meetings_by_local_id.pop(oldest_key, None)
        self.meetings[meeting.id] = meeting
        self.meetings_by_local_id[key] = meeting.id

    def remember_session(self, session: UploadSessionRecord) -> None:
        if session.id in self.sessions:
            self.sessions.pop(session.id, None)
        while len(self.sessions) >= _MAX_RETAINED_CACHE_ENTRIES:
            oldest_id = next(iter(self.sessions))
            self.sessions.pop(oldest_id, None)
        self.sessions[session.id] = session

    def create_or_get_meeting(
        self,
        *,
        settings: Settings,
        organization_id: UUID,
        workspace_id: UUID,
        user_id: UUID,
        device_id: UUID,
        local_recording_id: str,
        local_media_revision_id: str | None = None,
        duration_seconds: int,
        title: str | None,
        title_source: str,
        canonical_file_stem: str | None = None,
        media_revision_source_kind: MediaRevisionSourceKind = MediaRevisionSourceKind.INITIAL_MIXED_RECORDING,
        retain_in_memory: bool = True,
    ) -> MeetingRecord:
        key = (workspace_id, user_id, local_recording_id)
        if retain_in_memory and key in self.meetings_by_local_id:
            return self.meetings[self.meetings_by_local_id[key]]
        if duration_seconds > settings.max_recording_duration_seconds:
            raise ValueError("recording_duration_exceeded")
        created_at = datetime.now(UTC)
        meeting = MeetingRecord(
            id=uuid4(),
            workspace_id=workspace_id,
            organization_id=organization_id,
            created_by_user_id=user_id,
            device_id=device_id,
            local_recording_id=local_recording_id,
            duration_seconds=duration_seconds,
            title=title,
            title_source=title_source,
            title_updated_at=created_at if title is not None else None,
            canonical_file_stem=canonical_file_stem,
            local_media_revision_id=normalize_initial_local_media_revision_id(
                local_recording_id,
                local_media_revision_id,
            ),
            media_revision_id=initial_media_revision_id(),
            media_revision_source_kind=media_revision_source_kind,
            created_at=created_at,
        )
        if retain_in_memory:
            self.remember_meeting(meeting)
        return meeting

    def create_upload_session(
        self,
        *,
        settings: Settings,
        meeting: MeetingRecord,
        device_id: UUID | None = None,
        expected_track_roles: list[TrackRole] | None = None,
        expected_track_sizes: dict[TrackRole, int] | None = None,
        idempotency_key: str | None = None,
        retain_in_memory: bool = True,
    ) -> UploadSessionRecord:
        session = UploadSessionRecord(
            id=uuid4(),
            meeting_id=meeting.id,
            workspace_id=meeting.workspace_id,
            organization_id=meeting.organization_id,
            device_id=device_id or meeting.device_id,
            created_by_user_id=meeting.created_by_user_id,
            media_revision_id=meeting.media_revision_id,
            media_revision_source_kind=meeting.media_revision_source_kind,
            status=UploadSessionStatus.PENDING,
            expires_at=datetime.now(UTC) + timedelta(seconds=settings.upload_session_ttl_seconds),
            expected_track_roles=expected_track_roles or (
                [TrackRole.MANIFEST, TrackRole.MEDIA, TrackRole.PLAYBACK]
                if meeting.media_revision_source_kind == MediaRevisionSourceKind.INITIAL_MIXED_RECORDING
                else [TrackRole.MANIFEST, TrackRole.MEDIA]
            ),
            expected_track_sizes=expected_track_sizes or {},
            idempotency_key=idempotency_key,
        )
        meeting.status = MeetingStatus.UPLOADING
        if retain_in_memory:
            self.remember_session(session)
        return session


store = InMemoryIngestStore()


async def _finish_write(db: AsyncSession, *, commit: bool) -> None:
    if commit:
        await db.commit()
    else:
        await db.flush()


async def finalized_upload_custody_for_revision(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    media_revision_id: UUID,
) -> FinalizedUploadCustody | None:
    """Return the newest finalized custody row for one exact media revision.

    The caller must pass the revision playback actually serves, not the current
    meeting revision. A newer finalized revision must never satisfy an older
    local item, and a missing row means the archive choice is unknown.
    """

    row = (
        await db.execute(
            select(
                UploadSession.id,
                UploadSession.media_revision_id,
                UploadSession.archive_audio,
                UploadSession.finalized_at,
                MediaRevision.local_media_revision_id,
            )
            .join(
                MediaRevision,
                (MediaRevision.id == UploadSession.media_revision_id)
                & (MediaRevision.workspace_id == UploadSession.workspace_id)
                & (MediaRevision.meeting_id == UploadSession.meeting_id),
            )
            .where(
                UploadSession.workspace_id == workspace_id,
                UploadSession.meeting_id == meeting_id,
                UploadSession.media_revision_id == media_revision_id,
                UploadSession.status == UploadSessionStatus.FINALIZED.value,
            )
            .order_by(UploadSession.created_at.desc(), UploadSession.id.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    return FinalizedUploadCustody(
        session_id=row.id,
        media_revision_id=row.media_revision_id,
        archive_audio=bool(row.archive_audio),
        finalized_at=row.finalized_at,
        local_media_revision_id=row.local_media_revision_id,
    )


async def archive_audio_for_revision(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    media_revision_id: UUID,
) -> bool:
    """Read the finalized revision custody choice; legacy rows default to archive."""

    custody = await finalized_upload_custody_for_revision(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        media_revision_id=media_revision_id,
    )
    return True if custody is None else custody.archive_audio


async def persist_meeting(db: AsyncSession | None, meeting: MeetingRecord, *, commit: bool = True) -> None:
    if db is None:
        return
    existing = await db.get(Meeting, meeting.id)
    local_media_revision_id = normalize_initial_local_media_revision_id(
        meeting.local_recording_id,
        meeting.local_media_revision_id,
    )
    media_revision_id = initial_media_revision_id(meeting.media_revision_id)
    meeting.local_media_revision_id = local_media_revision_id
    meeting.media_revision_id = media_revision_id
    if existing is None:
        meeting_model = Meeting(
            id=meeting.id,
            workspace_id=meeting.workspace_id,
            created_by_user_id=meeting.created_by_user_id,
            device_id=meeting.device_id,
            local_recording_id=meeting.local_recording_id,
            title=meeting.title,
            title_source=meeting.title_source,
            title_updated_at=meeting.title_updated_at,
            canonical_file_stem=meeting.canonical_file_stem,
            create_request_fingerprint_sha256=meeting.create_request_fingerprint_sha256,
            started_at=meeting.started_at,
            ended_at=meeting.ended_at,
            recording_display_timezone_offset_minutes=meeting.recording_display_timezone_offset_minutes,
            requested_language=meeting.requested_language,
            duration_seconds=meeting.duration_seconds,
            status=meeting.status.value,
            processing_status=meeting.processing_status.value,
            created_at=meeting.created_at,
        )
        db.add(meeting_model)
        await db.flush()
        db.add(
            MediaRevision(
                id=media_revision_id,
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
                local_media_revision_id=local_media_revision_id,
                revision_number=1,
                source_kind=meeting.media_revision_source_kind.value,
                status=meeting.media_revision_status.value,
                duration_seconds=meeting.duration_seconds,
                immutable=True,
            )
        )
        db.add(
            ProcessingPlaceholder(
                meeting_id=meeting.id,
                workspace_id=meeting.workspace_id,
                status=meeting.processing_status.value,
                meeting_status=meeting.status.value,
            )
        )
    else:
        media_revision = None
        if meeting.media_revision_id is not None:
            media_revision = await db.scalar(
                select(MediaRevision).where(
                    MediaRevision.id == meeting.media_revision_id,
                    MediaRevision.workspace_id == meeting.workspace_id,
                    MediaRevision.meeting_id == meeting.id,
                )
            )
        if media_revision is None:
            media_revision = await db.scalar(
                select(MediaRevision).where(
                    MediaRevision.workspace_id == meeting.workspace_id,
                    MediaRevision.meeting_id == meeting.id,
                    MediaRevision.revision_number == 1,
                )
            )
        if media_revision is None:
            db.add(
                MediaRevision(
                    id=media_revision_id,
                    workspace_id=meeting.workspace_id,
                    meeting_id=meeting.id,
                    local_media_revision_id=local_media_revision_id,
                    revision_number=1,
                    source_kind=meeting.media_revision_source_kind.value,
                    status=meeting.media_revision_status.value,
                    duration_seconds=meeting.duration_seconds,
                    immutable=True,
                )
            )
        else:
            meeting.media_revision_id = media_revision.id
            meeting.local_media_revision_id = media_revision.local_media_revision_id
            if not media_revision.immutable or media_revision.status != MediaRevisionStatus.ACCEPTED.value:
                media_revision.source_kind = meeting.media_revision_source_kind.value
                media_revision.status = meeting.media_revision_status.value
                # Duration belongs to the revision; meeting snapshots may describe an older recording.
        existing.status = meeting.status.value
        existing.processing_status = meeting.processing_status.value
        # Title writers own these fields; a stale ingest snapshot must not restore them.
        if meeting.create_request_fingerprint_sha256 is not None:
            existing.create_request_fingerprint_sha256 = meeting.create_request_fingerprint_sha256
        existing.started_at = meeting.started_at
        existing.ended_at = meeting.ended_at
        existing.recording_display_timezone_offset_minutes = meeting.recording_display_timezone_offset_minutes
        if meeting.requested_language is not None:
            existing.requested_language = meeting.requested_language
        placeholder = await db.scalar(select(ProcessingPlaceholder).where(ProcessingPlaceholder.meeting_id == meeting.id))
        if placeholder is not None:
            placeholder.status = meeting.processing_status.value
            placeholder.meeting_status = meeting.status.value
    await _finish_write(db, commit=commit)


def preferred_meeting_revision(workspace_id: UUID, meeting_id: UUID) -> Select[tuple[MediaRevision]]:
    active = (
        select(UploadSession.media_revision_id)
        .where(
            UploadSession.workspace_id == workspace_id,
            UploadSession.meeting_id == meeting_id,
            UploadSession.media_revision_id.is_not(None),
            UploadSession.status.not_in({
                UploadSessionStatus.FINALIZED.value,
                UploadSessionStatus.DEGRADED.value,
                UploadSessionStatus.FAILED.value,
                UploadSessionStatus.ABORTED.value,
                UploadSessionStatus.EXPIRED.value,
            }),
        )
        .order_by(UploadSession.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    return (
        select(MediaRevision)
        .where(
            MediaRevision.workspace_id == workspace_id,
            MediaRevision.meeting_id == meeting_id,
            or_(active.is_(None), MediaRevision.id == active),
        )
        .order_by(
            case((MediaRevision.status == MediaRevisionStatus.ACCEPTED.value, 0), else_=1),
            MediaRevision.revision_number.desc(),
        )
        .limit(1)
    )


async def load_meeting_record(
    db: AsyncSession | None,
    *,
    meeting_id: UUID | None = None,
    workspace_id: UUID | None = None,
    created_by_user_id: UUID | None = None,
    local_recording_id: str | None = None,
    retain_in_memory: bool = True,
) -> MeetingRecord | None:
    if db is None:
        return None
    if meeting_id is not None:
        model = await db.get(Meeting, meeting_id)
    elif workspace_id is not None and created_by_user_id is not None and local_recording_id is not None:
        model = await db.scalar(
            select(Meeting).where(
                Meeting.workspace_id == workspace_id,
                Meeting.created_by_user_id == created_by_user_id,
                Meeting.local_recording_id == local_recording_id,
            )
        )
    else:
        return None
    if model is None:
        return None
    workspace = await db.get(Workspace, model.workspace_id)
    if workspace is None:
        return None
    media_revision = await db.scalar(preferred_meeting_revision(model.workspace_id, model.id))
    record = MeetingRecord(
        id=model.id,
        workspace_id=model.workspace_id,
        organization_id=workspace.organization_id,
        created_by_user_id=model.created_by_user_id,
        device_id=model.device_id,
        local_recording_id=model.local_recording_id,
        duration_seconds=model.duration_seconds,
        title=model.title,
        title_source=model.title_source,
        title_updated_at=model.title_updated_at,
        canonical_file_stem=model.canonical_file_stem,
        create_request_fingerprint_sha256=model.create_request_fingerprint_sha256,
        local_media_revision_id=(
            media_revision.local_media_revision_id
            if media_revision is not None
            else normalize_initial_local_media_revision_id(model.local_recording_id, None)
        ),
        media_revision_id=media_revision.id if media_revision is not None else None,
        media_revision_number=media_revision.revision_number if media_revision is not None else 1,
        media_revision_status=(
            MediaRevisionStatus(media_revision.status)
            if media_revision is not None
            else initial_media_revision_status()
        ),
        media_revision_source_kind=(
            MediaRevisionSourceKind(media_revision.source_kind)
            if media_revision is not None
            # Rows predating media revisions must retain historical provenance.
            else MediaRevisionSourceKind.INITIAL_RECORDING
        ),
        started_at=model.started_at,
        ended_at=model.ended_at,
        recording_display_timezone_offset_minutes=model.recording_display_timezone_offset_minutes,
        requested_language=model.requested_language,
        status=MeetingStatus(model.status),
        processing_status=ProcessingStatus(model.processing_status),
        created_at=model.created_at,
    )
    if retain_in_memory:
        store.remember_meeting(record)
    return record


async def persist_upload_session(
    db: AsyncSession | None,
    session: UploadSessionRecord,
    settings: Settings | None = None,
    *,
    commit: bool = True,
) -> None:
    if db is None:
        return
    existing = await db.get(UploadSession, session.id)
    expected_roles = [role.value for role in session.expected_track_roles]
    expected_sizes = {
        getattr(role, "value", role): size for role, size in session.expected_track_sizes.items()
    }
    if existing is None:
        if settings is None:
            raise RuntimeError("settings are required to create an upload session record")
        db.add(
            UploadSession(
                id=session.id,
                meeting_id=session.meeting_id,
                media_revision_id=session.media_revision_id,
                calendar_match_attempt_id=session.calendar_match_attempt_id,
                workspace_id=session.workspace_id,
                device_id=session.device_id,
                created_by_user_id=session.created_by_user_id,
                upload_strategy=session.upload_strategy.value,
                status=session.status.value,
                processing_status=session.processing_status.value,
                archive_audio=session.archive_audio,
                idempotency_key=session.idempotency_key,
                expected_track_roles=expected_roles,
                expected_track_sizes=expected_sizes,
                max_package_bytes_snapshot=settings.max_package_bytes,
                max_track_bytes_snapshot=settings.max_track_bytes,
                expires_at=session.expires_at,
            )
        )
    else:
        existing.status = session.status.value
        existing.processing_status = session.processing_status.value
        existing.archive_audio = session.archive_audio
        existing.expected_track_roles = expected_roles
        existing.expected_track_sizes = expected_sizes
        existing.finalized_at = session.finalized_at
    await _finish_write(db, commit=commit)


async def load_upload_session_record(
    db: AsyncSession | None,
    session_id: UUID,
    *,
    for_update: bool = False,
) -> UploadSessionRecord | None:
    if db is None:
        return None
    query = (
        select(UploadSession)
        .where(UploadSession.id == session_id)
        .execution_options(populate_existing=True)
    )
    if for_update:
        query = query.with_for_update()
    model = await db.scalar(query)
    if model is None:
        return None
    meeting = await load_meeting_record(db, meeting_id=model.meeting_id)
    if meeting is None:
        return None
    session_revision = (
        await db.get(MediaRevision, model.media_revision_id)
        if model.media_revision_id is not None
        else None
    )
    if session_revision is not None:
        meeting.media_revision_id = session_revision.id
        meeting.local_media_revision_id = session_revision.local_media_revision_id
        meeting.media_revision_number = session_revision.revision_number
        meeting.media_revision_status = MediaRevisionStatus(session_revision.status)
        meeting.media_revision_source_kind = MediaRevisionSourceKind(session_revision.source_kind)
    expected_sizes = {
        TrackRole(role): int(size)
        for role, size in (model.expected_track_sizes or {}).items()
    }
    expected_roles = [TrackRole(role) for role in (model.expected_track_roles or [])] or [
        TrackRole.MANIFEST,
        TrackRole.MICROPHONE,
        TrackRole.SYSTEM,
    ]
    record = UploadSessionRecord(
        id=model.id,
        meeting_id=model.meeting_id,
        workspace_id=model.workspace_id,
        organization_id=meeting.organization_id,
        device_id=model.device_id,
        created_by_user_id=model.created_by_user_id,
        media_revision_id=model.media_revision_id or meeting.media_revision_id,
        calendar_match_attempt_id=model.calendar_match_attempt_id,
        media_revision_source_kind=(
            MediaRevisionSourceKind(session_revision.source_kind)
            if session_revision is not None
            else MediaRevisionSourceKind.INITIAL_RECORDING
        ),
        status=UploadSessionStatus(model.status),
        expires_at=model.expires_at,
        upload_strategy=UploadStrategy(model.upload_strategy),
        processing_status=ProcessingStatus(model.processing_status),
        archive_audio=bool(model.archive_audio),
        expected_track_roles=expected_roles,
        expected_track_sizes=expected_sizes,
        finalized_at=model.finalized_at,
        idempotency_key=model.idempotency_key,
    )
    parts = await db.scalars(
        select(UploadPart)
        .where(UploadPart.upload_session_id == session_id)
        .execution_options(populate_existing=True)
    )
    for part in parts:
        role = TrackRole(part.track_role)
        record.parts[(role, part.part_number)] = UploadPartRecord(
            track_role=role,
            part_number=part.part_number,
            byte_offset=part.byte_offset,
            byte_length=part.byte_length,
            sha256=part.sha256,
            object_key=part.storage_object_key,
            data=b"",
        )
    store.remember_session(record)
    return record


async def restore_meeting_after_upload_session_lifecycle(
    db: AsyncSession | None,
    *,
    meeting: MeetingRecord,
    session: UploadSessionRecord,
) -> bool:
    """Keep an accepted revision readable when a replacement upload stops."""
    if db is None or session.media_revision_id is None:
        return False

    current_revision = await db.get(MediaRevision, session.media_revision_id)
    if current_revision is not None and current_revision.status != MediaRevisionStatus.ACCEPTED.value:
        current_revision.status = MediaRevisionStatus.BLOCKED.value

    terminal_statuses = (
        UploadSessionStatus.FINALIZED.value,
        UploadSessionStatus.DEGRADED.value,
        UploadSessionStatus.FAILED.value,
        UploadSessionStatus.ABORTED.value,
        UploadSessionStatus.EXPIRED.value,
    )
    active_revision = await db.scalar(
        select(MediaRevision)
        .join(UploadSession, UploadSession.media_revision_id == MediaRevision.id)
        .where(
            UploadSession.workspace_id == session.workspace_id,
            UploadSession.meeting_id == session.meeting_id,
            UploadSession.id != session.id,
            UploadSession.status.not_in(terminal_statuses),
        )
        .order_by(UploadSession.created_at.desc())
    )
    if active_revision is not None:
        meeting.media_revision_id = active_revision.id
        meeting.local_media_revision_id = active_revision.local_media_revision_id
        meeting.media_revision_number = active_revision.revision_number
        meeting.media_revision_status = MediaRevisionStatus(active_revision.status)
        meeting.media_revision_source_kind = MediaRevisionSourceKind(active_revision.source_kind)
        meeting.status = MeetingStatus.UPLOADING
        return True

    previous_revision = await db.scalar(
        select(MediaRevision)
        .where(
            MediaRevision.workspace_id == session.workspace_id,
            MediaRevision.meeting_id == session.meeting_id,
            MediaRevision.id != session.media_revision_id,
            MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
        )
        .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
    )
    if previous_revision is None:
        return False

    previous_session_status = await db.scalar(
        select(UploadSession.status)
        .where(
            UploadSession.workspace_id == session.workspace_id,
            UploadSession.meeting_id == session.meeting_id,
            UploadSession.media_revision_id == previous_revision.id,
        )
        .order_by(UploadSession.created_at.desc())
    )
    if previous_session_status == UploadSessionStatus.DEGRADED.value:
        meeting.status = MeetingStatus.DEGRADED
    elif previous_session_status == UploadSessionStatus.FAILED.value:
        meeting.status = MeetingStatus.FAILED
    else:
        meeting.status = MeetingStatus.INGESTED_PENDING_PROCESSING
    meeting.media_revision_id = previous_revision.id
    meeting.local_media_revision_id = previous_revision.local_media_revision_id
    meeting.media_revision_number = previous_revision.revision_number
    meeting.media_revision_status = MediaRevisionStatus.ACCEPTED
    meeting.media_revision_source_kind = MediaRevisionSourceKind(previous_revision.source_kind)
    return True


async def load_active_upload_session_for_meeting(
    db: AsyncSession | None,
    meeting_id: UUID,
) -> UploadSessionRecord | None:
    if db is None:
        return None
    terminal_statuses = {
        UploadSessionStatus.FINALIZED.value,
        UploadSessionStatus.DEGRADED.value,
        UploadSessionStatus.FAILED.value,
        UploadSessionStatus.ABORTED.value,
        UploadSessionStatus.EXPIRED.value,
    }
    model = await db.scalar(
        select(UploadSession)
        .where(
            UploadSession.meeting_id == meeting_id,
            UploadSession.status.not_in(terminal_statuses),
        )
        .order_by(UploadSession.created_at.desc())
    )
    if model is None:
        return None
    return await load_upload_session_record(db, model.id)


async def _clear_orphan_cleanup_intents_for_authoritative_keys(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    object_keys: list[str] | tuple[str, ...] | set[str],
) -> None:
    keys = tuple(dict.fromkeys(key for key in object_keys if key))
    if not keys:
        return
    if any(map(is_strict_upload_key, keys)):
        raise RuntimeError("strict_upload_requires_explicit_ownership")
    rows = (
        await db.scalars(
            select(PurgeJournal)
            .where(
                PurgeJournal.workspace_id == workspace_id,
                PurgeJournal.meeting_id == meeting_id,
                PurgeJournal.object_key.in_(keys),
            )
            .with_for_update()
        )
    ).all()
    if any(row.artifact_class == STRICT_UPLOAD_ATTEMPT for row in rows):
        raise RuntimeError("strict_upload_requires_explicit_ownership")
    if any(row.state == "deleting" for row in rows):
        raise RuntimeError("object_cleanup_in_progress")
    for row in rows:
        await db.delete(row)


def _has_staged_strict_owner(
    db: AsyncSession, session: UploadSessionRecord, key: str, role: TrackRole, part: int | None,
    length: int, digest: str | None, *, commit: bool,
) -> bool:
    publication = db.info.get(_STRICT_PUBLICATION)
    if commit or publication is None or publication[0] is not db.get_transaction():
        return False
    item: StagedStrictUpload | None = publication[1].get(key)
    if item is None:
        return False
    obj = item.object
    return (
        (obj.workspace_id, obj.meeting_id, obj.revision_id, obj.session_id, obj.role, obj.part_number)
        == (session.workspace_id, session.meeting_id, session.media_revision_id, session.id, role, part)
        and session.calendar_match_attempt_id == item.calendar_attempt_id
        and length == item.byte_length and (digest is None or digest == item.sha256)
    )


async def _require_reused_strict_part(
    db: AsyncSession, session: UploadSessionRecord, key: str, role: TrackRole, length: int,
    digest: str | None, *, commit: bool,
) -> None:
    if commit or session.calendar_match_attempt_id is None:
        raise RuntimeError("strict_upload_requires_explicit_ownership")
    owner = select(UploadPart.id).where(
        UploadPart.upload_session_id == session.id,
        UploadPart.track_role == role.value,
        UploadPart.storage_object_key == key,
        UploadPart.byte_length == length,
        UploadPart.status == "accepted",
    )
    if digest is not None:
        owner = owner.where(UploadPart.sha256 == digest)
    if await db.scalar(select(PurgeJournal.id).join(Meeting, Meeting.id == PurgeJournal.meeting_id).where(
        PurgeJournal.workspace_id == session.workspace_id,
        PurgeJournal.meeting_id == session.meeting_id,
        PurgeJournal.media_revision_id == session.media_revision_id,
        PurgeJournal.artifact_class == STRICT_UPLOAD_ATTEMPT,
        PurgeJournal.object_key == key,
        PurgeJournal.deletion_epoch == Meeting.deletion_epoch,
        PurgeJournal.storage_epoch.is_not(None),
        PurgeJournal.storage_scope.is_not(None),
        PurgeJournal.multipart_upload_id.is_not(None),
        PurgeJournal.state == "retained",
        PurgeJournal.write_state == "accepted",
        owner.exists(),
    ).with_for_update(of=PurgeJournal)) is None:
        raise RuntimeError("strict_upload_requires_explicit_ownership")


async def persist_upload_part(
    db: AsyncSession | None,
    session: UploadSessionRecord,
    part: UploadPartRecord,
    *,
    commit: bool = True,
) -> None:
    if db is None:
        return
    staged = _has_staged_strict_owner(
        db, session, part.object_key, part.track_role, part.part_number, part.byte_length, part.sha256, commit=commit,
    )
    if not staged:
        await _clear_orphan_cleanup_intents_for_authoritative_keys(
            db,
            workspace_id=session.workspace_id,
            meeting_id=session.meeting_id,
            object_keys=[part.object_key],
        )
    existing = await db.scalar(
        select(UploadPart).where(
            UploadPart.upload_session_id == session.id,
            UploadPart.track_role == part.track_role.value,
            UploadPart.part_number == part.part_number,
        )
    )
    if existing is not None and staged:
        raise RuntimeError("strict_upload_part_already_owned")
    if existing is None:
        db.add(
            UploadPart(
                upload_session_id=session.id,
                track_role=part.track_role.value,
                part_number=part.part_number,
                byte_offset=part.byte_offset,
                byte_length=part.byte_length,
                sha256=part.sha256,
                storage_object_key=part.object_key,
                status="accepted",
            )
        )
    await _finish_write(db, commit=commit)


async def persist_temporary_upload_object(
    db: AsyncSession | None,
    session: UploadSessionRecord,
    part: UploadPartRecord,
    cleanup_status: str = "pending",
    object_role: str = "accepted_part",
    failure_reason: str | None = None,
    last_error: str | None = None,
    commit: bool = True,
) -> None:
    if db is None:
        return
    staged = _has_staged_strict_owner(
        db, session, part.object_key, part.track_role, part.part_number, part.byte_length, part.sha256, commit=commit,
    )
    if staged and (object_role != "accepted_part" or cleanup_status != "pending"):
        raise RuntimeError("strict_upload_custody_not_admitted")
    if not staged:
        await _clear_orphan_cleanup_intents_for_authoritative_keys(
            db,
            workspace_id=session.workspace_id,
            meeting_id=session.meeting_id,
            object_keys=[part.object_key],
        )
    existing = await db.scalar(
        select(TemporaryUploadObject).where(
            TemporaryUploadObject.upload_session_id == session.id,
            TemporaryUploadObject.storage_object_key == part.object_key,
        )
    )
    if existing is None:
        db.add(
            TemporaryUploadObject(
                upload_session_id=session.id,
                media_revision_id=session.media_revision_id,
                workspace_id=session.workspace_id,
                storage_object_key=part.object_key,
                byte_length=part.byte_length,
                object_role=object_role,
                cleanup_status=cleanup_status,
                failure_reason=failure_reason,
                last_error=last_error,
            )
        )
    else:
        existing.cleanup_status = cleanup_status
        existing.object_role = object_role
        existing.failure_reason = failure_reason
        existing.last_error = last_error
    await _finish_write(db, commit=commit)


async def mark_temporary_upload_object_cleanup_status(
    db: AsyncSession | None,
    session: UploadSessionRecord,
    object_key: str,
    cleanup_status: str,
    failure_reason: str | None = None,
    last_error: str | None = None,
    commit: bool = True,
) -> None:
    if db is None:
        return
    existing = await db.scalar(
        select(TemporaryUploadObject).where(
            TemporaryUploadObject.upload_session_id == session.id,
            TemporaryUploadObject.storage_object_key == object_key,
        )
    )
    if existing is not None:
        existing.cleanup_status = cleanup_status
        existing.failure_reason = failure_reason
        existing.last_error = last_error
        await _finish_write(db, commit=commit)


async def persist_orphan_cleanup_intents(
    db: AsyncSession | None,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    object_keys: list[str] | tuple[str, ...] | set[str],
    reason: str,
    commit: bool = True,
) -> None:
    """Durably retain object keys when an eager cleanup can lose a race.

    Object-store writes are outside the database transaction.  A purge journal
    row is therefore the recovery record when a failed delete happens after a
    lifecycle fence has already rolled back the surrounding transaction.
    """
    if db is None:
        return
    for object_key in dict.fromkeys(object_keys):
        if not object_key:
            continue
        existing = await db.scalar(
            select(PurgeJournal)
            .where(
                PurgeJournal.workspace_id == workspace_id,
                PurgeJournal.meeting_id == meeting_id,
                PurgeJournal.artifact_class == "object_store",
                PurgeJournal.object_key == object_key,
            )
            .with_for_update()
        )
        if existing is None:
            db.add(
                PurgeJournal(
                    workspace_id=workspace_id,
                    meeting_id=meeting_id,
                    artifact_class="object_store",
                    object_key=object_key,
                    state="pending",
                    safe_reason=reason[:240],
                )
            )
        elif existing.state in {"purged", "superseded"}:
            # A deterministic key can be materialized again only after a
            # retry; make the new object visible to the next purge run.
            existing.state = "pending"
            existing.attempt_count = 0
            existing.safe_reason = reason[:240]
            existing.next_retry_at = None
            existing.completed_at = None
    await _finish_write(db, commit=commit)


async def persist_audit_event(db: AsyncSession | None, event: AuditEvent, *, commit: bool = True) -> None:
    if db is None:
        return
    db.add(
        IngestAuditEvent(
            workspace_id=event.workspace_id,
            meeting_id=event.meeting_id,
            media_revision_id=event.media_revision_id,
            upload_session_id=event.upload_session_id,
            actor_user_id=event.actor_user_id,
            device_id=event.device_id,
            event_type=event.event_type,
            metadata_json=event.metadata,
            created_at=event.created_at,
        )
    )
    await _finish_write(db, commit=commit)


async def persist_finalized_tracks(
    db: AsyncSession | None,
    meeting: MeetingRecord,
    session: UploadSessionRecord,
    tracks: list[TrackDescriptor],
    manifest_sha256: str,
    track_object_keys: dict[TrackRole, str] | None = None,
    *,
    reused_strict_keys: set[str] | None = None,
    commit: bool = True,
) -> None:
    if db is None:
        return
    if (meeting.id, meeting.workspace_id) != (session.meeting_id, session.workspace_id):
        raise RuntimeError("finalized_track_owner_mismatch")
    track_object_keys = track_object_keys or {}
    for track in tracks:
        storage_object_key = track_object_keys.get(track.track_role)
        if storage_object_key is None:
            storage_object_key = session.parts[(track.track_role, 0)].object_key
        if storage_object_key in (reused_strict_keys or ()):
            await _require_reused_strict_part(
                db, session, storage_object_key, track.track_role, track.byte_length, track.sha256, commit=commit,
            )
        elif not _has_staged_strict_owner(
            db, session, storage_object_key, track.track_role, None, track.byte_length, track.sha256, commit=commit,
        ):
            await _clear_orphan_cleanup_intents_for_authoritative_keys(
                db,
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
                object_keys=[storage_object_key],
            )
        existing = await db.scalar(
            select(TrackArtifact).where(
                TrackArtifact.meeting_id == meeting.id,
                TrackArtifact.track_role == track.track_role.value,
                TrackArtifact.storage_object_key == storage_object_key,
            )
        )
        if existing is None:
            db.add(
                TrackArtifact(
                    meeting_id=meeting.id,
                    media_revision_id=session.media_revision_id or meeting.media_revision_id,
                    workspace_id=meeting.workspace_id,
                    track_role=track.track_role.value,
                    codec=track.codec,
                    sample_rate_hz=track.sample_rate_hz,
                    channel_count=track.channel_count,
                    duration_seconds=track.duration_seconds,
                    byte_length=track.byte_length,
                    sha256=track.sha256,
                    storage_object_key=storage_object_key,
                    status="candidate" if track.track_role is TrackRole.PLAYBACK else "stored",
                )
            )
    existing_manifest = await db.scalar(
        select(ManifestSnapshot).where(
            ManifestSnapshot.meeting_id == meeting.id,
            ManifestSnapshot.media_revision_id == (session.media_revision_id or meeting.media_revision_id),
        )
    )
    if existing_manifest is None:
        db.add(
            ManifestSnapshot(
                meeting_id=meeting.id,
                media_revision_id=session.media_revision_id or meeting.media_revision_id,
                workspace_id=meeting.workspace_id,
                manifest_sha256=manifest_sha256,
                manifest_json={
                    "manifest_sha256": manifest_sha256,
                    "tracks": [track.model_dump(mode="json") for track in tracks],
                },
            )
        )
    await _finish_write(db, commit=commit)


async def persist_transient_source_objects(
    db: AsyncSession | None,
    *,
    session: UploadSessionRecord,
    source_object_keys: dict[TrackRole, tuple[str, int]],
    admitted_at: datetime,
    commit: bool = False,
) -> None:
    """Record no-archive source objects on the existing upload lifecycle.

    No second media inventory is introduced.  The same ``temporary_upload_objects``
    rows used for upload cleanup become the durable custody record until the
    processing workflow's bounded purge closes them.
    """

    if session.archive_audio:
        raise ValueError("transient source objects require archive_audio=False")
    for track_role, (object_key, byte_length) in source_object_keys.items():
        if track_role != TrackRole.MEDIA:
            raise ValueError("transient source must be an audio track")
        if not object_key or byte_length <= 0:
            raise ValueError("transient source object metadata is invalid")
        admit_transient_media(now=admitted_at, source_bytes=byte_length, archive_requested=False)
        if db is not None and (
            is_strict_upload_key(object_key) or await db.scalar(select(PurgeJournal.id).where(
                PurgeJournal.workspace_id == session.workspace_id,
                PurgeJournal.meeting_id == session.meeting_id,
                PurgeJournal.object_key == object_key,
                PurgeJournal.artifact_class == STRICT_UPLOAD_ATTEMPT,
            )) is not None
        ) and not _has_staged_strict_owner(
            db, session, object_key, track_role, None, byte_length, None, commit=commit,
        ):
            await _require_reused_strict_part(db, session, object_key, track_role, byte_length, None, commit=commit)
        existing = await db.scalar(
            select(TemporaryUploadObject)
            .where(
                TemporaryUploadObject.upload_session_id == session.id,
                TemporaryUploadObject.storage_object_key == object_key,
            )
            .with_for_update()
        ) if db is not None else None
        if existing is None:
            if db is None:
                continue
            db.add(
                TemporaryUploadObject(
                    upload_session_id=session.id,
                    media_revision_id=session.media_revision_id,
                    workspace_id=session.workspace_id,
                    storage_object_key=object_key,
                    byte_length=byte_length,
                    object_role="transient_source",
                    cleanup_status="processing",
                )
            )
        else:
            existing.object_role = "transient_source"
            existing.cleanup_status = "processing"
            existing.byte_length = byte_length
            existing.media_revision_id = session.media_revision_id
    if db is not None:
        await _finish_write(db, commit=commit)
