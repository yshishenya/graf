"""What one agent connection may read. The cabinet decides; nothing here grants more."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from twobrain_rec_server.agent_access.oauth import Owner
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.context import TenantScope
from twobrain_rec_server.cabinet.access import (
    AccessDecision,
    active_workspace_membership,
    decide_meeting_access,
    recipient_share_access_proof,
)
from twobrain_rec_server.cabinet.exports import ExportSelection, build_export_snapshot
from twobrain_rec_server.cabinet.queries import (
    batch_active_user_grants,
    batch_latest_media_revisions,
    batch_workspace_audience_grants,
    shared_meeting_display_metadata,
)
from twobrain_rec_server.cabinet.read_prefetch import (
    CabinetReadPrefetch,
    clear_read_prefetch,
    install_read_prefetch,
)
from twobrain_rec_server.cabinet.summary_sharing import outcome_sections, recipient_summary
from twobrain_rec_server.db.models import (
    MediaRevision,
    Meeting,
    MeetingShareGrant,
    MeetingSummarySlot,
)
from twobrain_rec_server.db.tenant_context import (
    SharedWithMeLookupContext,
    TenantDatabaseContext,
    apply_tenant_context,
)
from twobrain_rec_server.domain.speaker_turns import canonical_speech_available
from twobrain_rec_server.domain.statuses import (
    DeletionState,
    MediaRevisionStatus,
    ProcessingAvailabilityStatus,
)
from twobrain_rec_server.outcomes.progress import summary_progress
from twobrain_rec_server.outcomes.service import load_egress_default_outcome
from twobrain_rec_server.processing.results import effective_processing_result_query

IN_PROGRESS = frozenset(
    {
        "uploading",
        "processing",
        "pending_processing",
        "starting",
        "workflow_started",
        "submitting",
        "submitted",
        "polling",
        "waiting_retry",
        "importing",
    }
)
FAILED = frozenset({"failed", "blocked", "blocked_unknown", "failed_retryable", "failed_terminal"})
WRITING_SUMMARY = frozenset({"queued", "generating", "blocked_dependency"})


@dataclass(frozen=True, slots=True)
class Card:
    workspace_id: UUID
    meeting_id: UUID
    title: str
    started_at: datetime | None
    duration_seconds: int
    full: bool
    shared: bool


@dataclass(frozen=True, slots=True)
class Summary:
    summary_id: UUID | None
    template: str | None
    is_default: bool
    sections: list[dict]
    protocol: dict | None


@dataclass(slots=True)
class Readable:
    """One meeting the user may see right now, with the database session bound to it."""

    db: AsyncSession
    meeting: Meeting
    decision: AccessDecision
    grant: MeetingShareGrant | None

    @property
    def full(self) -> bool:
        return self.decision.can_view_full_meeting


class AgentReader:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], owner: Owner) -> None:
        self.sessionmaker = sessionmaker
        self.owner = owner

    @asynccontextmanager
    async def session(self, workspace_id: UUID) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as db:
            await apply_tenant_context(
                db,
                TenantDatabaseContext(
                    organization_id=self.owner.organization_id,
                    workspace_id=workspace_id,
                    user_id=self.owner.user_id,
                ),
            )
            yield db

    async def _personal_grants(self) -> dict[UUID, MeetingShareGrant]:
        """Meetings shared with the user personally, in any workspace."""
        async with self.sessionmaker() as db:
            await apply_tenant_context(db, SharedWithMeLookupContext(user_id=self.owner.user_id))
            grants = await db.scalars(
                select(MeetingShareGrant).where(
                    MeetingShareGrant.grantee_user_id == self.owner.user_id,
                    MeetingShareGrant.audience_type == "user",
                    MeetingShareGrant.status == "active",
                    or_(
                        MeetingShareGrant.expires_at.is_(None),
                        MeetingShareGrant.expires_at > datetime.now(UTC),
                    ),
                )
            )
            return {grant.meeting_id: grant for grant in grants}

    async def _is_member(self) -> bool:
        async with self.session(self.owner.workspace_id) as db:
            return (
                await active_workspace_membership(
                    db, workspace_id=self.owner.workspace_id, user_id=self.owner.user_id
                )
                is not None
            )

    async def _proof(self, workspace_id: UUID, grants: dict[UUID, MeetingShareGrant]):
        """Taken before the caller opens its own session: it needs two more, and a call
        that holds one while waiting for another can stall the whole pool."""
        if not any(grant.workspace_id == workspace_id for grant in grants.values()):
            return None
        scope = TenantScope(
            organization_id=self.owner.organization_id,
            workspace_id=self.owner.workspace_id,
            user_id=self.owner.user_id,
            device_id=None,
        )
        return await recipient_share_access_proof(
            self.sessionmaker, recipient_scope=scope, owner_workspace_id=workspace_id
        )

    async def _readable(
        self,
        db: AsyncSession,
        workspace_id: UUID,
        grants: dict[UUID, MeetingShareGrant],
        whole_workspace: bool,
        proof,
        meeting_id: UUID | None = None,
    ) -> list[Readable]:
        """The caller clears the prefetch when done with the session."""
        query = select(Meeting).where(
            Meeting.workspace_id == workspace_id,
            Meeting.deleted_at.is_(None),
            or_(
                Meeting.deletion_state.is_(None),
                Meeting.deletion_state == DeletionState.NONE.value,
            ),
        )
        if not whole_workspace:
            ids = [key for key, grant in grants.items() if grant.workspace_id == workspace_id]
            query = query.where(Meeting.id.in_(ids))
        if meeting_id is not None:
            query = query.where(Meeting.id == meeting_id)
        meetings = {meeting.id: meeting for meeting in await db.scalars(query)}
        if not meetings:
            return []
        if len(meetings) > 1:
            prefetch = CabinetReadPrefetch(
                workspace_id=workspace_id, viewer_user_id=self.owner.user_id
            )
            install_read_prefetch(db, prefetch)
            await batch_active_user_grants(
                db,
                workspace_id=workspace_id,
                meeting_ids=meetings,
                grantee_user_id=self.owner.user_id,
                prefetch=prefetch,
            )
            for full_meeting_only in (False, True):
                await batch_workspace_audience_grants(
                    db,
                    workspace_id=workspace_id,
                    meeting_ids=meetings,
                    full_meeting_only=full_meeting_only,
                    prefetch=prefetch,
                )
            await batch_latest_media_revisions(
                db, workspace_id=workspace_id, meeting_ids=meetings, prefetch=prefetch
            )
        readable = []
        for meeting in meetings.values():
            decision = await decide_meeting_access(
                db,
                meeting,
                workspace_id=workspace_id,
                viewer_user_id=self.owner.user_id,
                recipient_proof=proof,
            )
            if decision.can_view:
                readable.append(Readable(db, meeting, decision, grants.get(meeting.id)))
        return readable

    @asynccontextmanager
    async def open(self, meeting_id: UUID) -> AsyncIterator[Readable | None]:
        grants = await self._personal_grants()
        grant = grants.get(meeting_id)
        workspace_id = grant.workspace_id if grant else self.owner.workspace_id
        member = workspace_id == self.owner.workspace_id and await self._is_member()
        if grant is None and not member:
            yield None
            return
        proof = await self._proof(workspace_id, grants)
        async with self.session(workspace_id) as db:
            try:
                found = await self._readable(db, workspace_id, grants, member, proof, meeting_id)
                yield found[0] if found else None
            finally:
                clear_read_prefetch(db)

    async def cards(self) -> list[Card]:
        """Every meeting of the chosen workspace and every one shared with the user."""
        # shortcut: reads and checks every meeting per call; page in SQL if a workspace
        # grows past what fits the 10 second limit.
        grants = await self._personal_grants()
        own = self.owner.workspace_id
        member = await self._is_member()
        listed = {
            key: grant
            for key, grant in grants.items()
            # "Hidden" removes a meeting from "Shared with me", not from the workspace.
            if grant.hidden_by_recipient_at is None or (member and grant.workspace_id == own)
        }
        workspaces = {grant.workspace_id for grant in listed.values()} | ({own} if member else set())
        cards = []
        for workspace_id in workspaces:
            proof = await self._proof(workspace_id, listed)
            async with self.session(workspace_id) as db:
                try:
                    for item in await self._readable(
                        db, workspace_id, listed, member and workspace_id == own, proof
                    ):
                        cards.append(await self.card(item))
                finally:
                    clear_read_prefetch(db)
        return cards

    async def card(self, item: Readable) -> Card:
        meeting = item.meeting
        projection, published = None, False
        if not item.full:
            projection, _, _, published = await recipient_summary(
                item.db, meeting=meeting, grant=item.grant
            )
        title, instant, _ = await shared_meeting_display_metadata(
            item.db, meeting=meeting, published_projection=projection if published else None
        )
        duration = projection["duration_seconds"] if published else meeting.duration_seconds
        return Card(
            workspace_id=meeting.workspace_id,
            meeting_id=meeting.id,
            title=title,
            started_at=instant.replace(tzinfo=UTC) if instant and not instant.tzinfo else instant,
            duration_seconds=max(int(duration or 0), 0),
            full=item.full,
            shared=meeting.created_by_user_id != self.owner.user_id,
        )

    async def summaries(self, item: Readable) -> list[Summary]:
        """Summary-only access gets exactly the one the page shows."""
        db, meeting = item.db, item.meeting
        if not item.full:
            projection, summary_id, _, _ = await recipient_summary(
                db, meeting=meeting, grant=item.grant
            )
            if not projection["summary_sections"] and not projection["protocol"]:
                return []
            return [
                Summary(
                    summary_id,
                    None,
                    True,
                    projection["summary_sections"],
                    projection["protocol"],
                )
            ]
        slots = await db.scalars(
            select(MeetingSummarySlot)
            .where(
                MeetingSummarySlot.workspace_id == meeting.workspace_id,
                MeetingSummarySlot.meeting_id == meeting.id,
            )
            .order_by(MeetingSummarySlot.is_meeting_default.desc(), MeetingSummarySlot.template_key)
        )
        summaries = []
        for slot in slots.all():
            outcome = await load_egress_default_outcome(db, meeting=meeting, slot=slot)
            if outcome is None:
                continue
            summaries.append(
                Summary(
                    outcome.id,
                    slot.template_key,
                    slot.is_meeting_default,
                    await outcome_sections(db, meeting=meeting, outcome_set_id=outcome.id),
                    outcome.protocol_json,
                )
            )
        return summaries

    async def summary_state(self, item: Readable, ready: bool) -> str:
        """The summary is written after the transcript, so it has its own progress."""
        if ready or not item.full:
            return material_state(ready, item.meeting, full=item.full)
        progress = await summary_progress(
            item.db, meeting=item.meeting, result=await self.effective_result(item)
        )
        if progress in WRITING_SUMMARY:
            return "pending"
        return "failed" if progress == "failed" else material_state(False, item.meeting)

    async def effective_result(self, item: Readable):
        db, meeting = item.db, item.meeting
        revision_id = await db.scalar(
            select(MediaRevision.id)
            .where(
                MediaRevision.workspace_id == meeting.workspace_id,
                MediaRevision.meeting_id == meeting.id,
                MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
                MediaRevision.immutable.is_(True),
            )
            .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
            .limit(1)
        )
        return await db.scalar(
            effective_processing_result_query(
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
                media_revision_id=revision_id,
            )
        )

    async def has_transcript(self, item: Readable) -> bool:
        """Cheap form of the check `build_export_snapshot` makes, for lists and cards."""
        if not item.full:
            return False
        result = await self.effective_result(item)
        available = ProcessingAvailabilityStatus.AVAILABLE.value
        return bool(
            result is not None
            and canonical_speech_available(result)
            and result.transcript_status == available
            and result.diarization_status == available
            and result.segment_count > 0
            and result.diarization_segment_count > 0
        )

    async def turns(self, item: Readable) -> list[dict] | None:
        """The confirmed transcript, or nothing. Never for summary-only access."""
        if not await self.has_transcript(item):
            return None
        result = await self.effective_result(item)
        try:
            snapshot = await build_export_snapshot(
                item.db,
                meeting=item.meeting,
                result=result,
                selection=ExportSelection(
                    content_scope="transcript", format="txt", processing_result_id=result.id
                ),
            )
        except ProblemDetail:
            return None
        return [
            {
                "start_ms": turn.start_ms,
                "end_ms": turn.end_ms,
                "speaker": turn.speaker_label,
                "text": turn.text,
            }
            for turn in snapshot.canonical_turns
        ]


def material_state(ready: bool, meeting: Meeting, *, full: bool = True) -> str:
    if ready:
        return "ready"
    if full and meeting.processing_status in FAILED:
        return "failed"
    if full and meeting.processing_status in IN_PROGRESS:
        return "pending"
    return "not_available"


def group_by_workspace(cards: Iterable[Card]) -> dict[UUID, list[Card]]:
    grouped: dict[UUID, list[Card]] = {}
    for card in cards:
        grouped.setdefault(card.workspace_id, []).append(card)
    return grouped
