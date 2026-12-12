"""Letter to the owner when a temporary (no-archive) audio file was not purged in time.

The purge itself lives in ``deletion.service``. This module only *tells* the
workspace owner about a committed delay; it never touches storage and never
promises that deletion will continue by itself (the purge journal stops after
its retry limit), so the copy states the fact only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Text, and_, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from twobrain_rec_server.billing.events import enqueue_billing_notification
from twobrain_rec_server.billing.notifications import BillingNotification
from twobrain_rec_server.db.models import (
    BillingNotificationDelivery,
    Meeting,
    ProcessingWorkflow,
    UserIdentity,
    Workspace,
    WorkspaceMembership,
)

PURGE_NOTICE_GRACE = timedelta(minutes=15)
PURGE_NOTICE_MAX_AGE = timedelta(days=7)
PURGE_NOTICE_BATCH = 50
_OPEN_TRANSIENT_STATES = ("admitted", "processing", "terminal", "purge_due")
_MOSCOW = ZoneInfo("Europe/Moscow")


def purge_notice_event_id(media_revision_id: object) -> str:
    return f"transient_purge:{str(media_revision_id).replace('-', '')}:overdue"


async def enqueue_overdue_transient_purge_notices(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    limit: int = PURGE_NOTICE_BATCH,
    grace: timedelta = PURGE_NOTICE_GRACE,
    max_age: timedelta = PURGE_NOTICE_MAX_AGE,
) -> int:
    """Queue at most ``limit`` owner letters, one per media revision, ever.

    The caller owns the transaction. A revision is skipped once any delivery with
    its event id exists in the workspace, so repeated cycles stay silent.
    """
    current = (now or datetime.now(UTC)).astimezone(UTC)
    newest = current - grace
    oldest = current - max_age

    def in_window(column):
        return and_(column.is_not(None), column >= oldest, column <= newest)

    newer = aliased(ProcessingWorkflow)
    event_id_sql = func.concat(
        "transient_purge:",
        func.replace(cast(ProcessingWorkflow.media_revision_id, Text), "-", ""),
        ":overdue",
    )
    rows = (
        await db.execute(
            select(
                ProcessingWorkflow.media_revision_id,
                ProcessingWorkflow.transient_purge_due_at,
                ProcessingWorkflow.transient_hard_deadline,
                ProcessingWorkflow.workspace_id,
                Workspace.owner_user_id,
            )
            .join(
                Meeting,
                and_(
                    Meeting.id == ProcessingWorkflow.meeting_id,
                    Meeting.workspace_id == ProcessingWorkflow.workspace_id,
                ),
            )
            .join(Workspace, Workspace.id == ProcessingWorkflow.workspace_id)
            .join(UserIdentity, UserIdentity.id == Workspace.owner_user_id)
            .join(
                WorkspaceMembership,
                and_(
                    WorkspaceMembership.workspace_id == Workspace.id,
                    WorkspaceMembership.user_id == Workspace.owner_user_id,
                ),
            )
            .where(
                ProcessingWorkflow.archive_audio.is_(False),
                ProcessingWorkflow.media_revision_id.is_not(None),
                ProcessingWorkflow.transient_state.in_(_OPEN_TRANSIENT_STATES),
                ProcessingWorkflow.transient_purged_at.is_(None),
                or_(
                    in_window(ProcessingWorkflow.transient_purge_due_at),
                    in_window(ProcessingWorkflow.transient_hard_deadline),
                ),
                Meeting.deleted_at.is_(None),
                Meeting.deletion_state == "none",
                UserIdentity.status == "active",
                UserIdentity.merged_into_user_id.is_(None),
                WorkspaceMembership.status == "active",
                ~exists().where(
                    newer.workspace_id == ProcessingWorkflow.workspace_id,
                    newer.meeting_id == ProcessingWorkflow.meeting_id,
                    newer.purpose == ProcessingWorkflow.purpose,
                    newer.media_revision_id.is_not_distinct_from(
                        ProcessingWorkflow.media_revision_id
                    ),
                    newer.attempt_ordinal > ProcessingWorkflow.attempt_ordinal,
                ),
                ~exists().where(
                    BillingNotificationDelivery.workspace_id == ProcessingWorkflow.workspace_id,
                    BillingNotificationDelivery.event_id == event_id_sql,
                ),
            )
            .order_by(
                func.least(
                    ProcessingWorkflow.transient_purge_due_at,
                    ProcessingWorkflow.transient_hard_deadline,
                ),
                ProcessingWorkflow.media_revision_id,
            )
            .limit(limit)
            .with_for_update(skip_locked=True, of=ProcessingWorkflow)
        )
    ).all()

    queued = 0
    seen: set[object] = set()
    for revision_id, purge_due_at, hard_deadline, workspace_id, owner_id in rows:
        if revision_id in seen:
            continue
        seen.add(revision_id)
        overdue = [
            moment
            for moment in (purge_due_at, hard_deadline)
            if moment is not None and oldest <= moment <= newest
        ]
        created = await enqueue_billing_notification(
            db,
            workspace_id=workspace_id,
            recipient_id=owner_id,
            event_id=purge_notice_event_id(revision_id),
            kind=BillingNotification.TRANSIENT_PURGE_INCIDENT,
            payload={"due_at": min(overdue).astimezone(_MOSCOW).strftime("%d.%m.%Y %H:%M")},
            marketing_allowed=False,
        )
        queued += int(created)
    return queued
