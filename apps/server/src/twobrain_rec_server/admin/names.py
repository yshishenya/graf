"""Display names for admin pages: people and meetings instead of raw UUIDs."""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.db.models import Meeting, UserIdentity, WorkspaceMembership

USER_OPTION_LIMIT = 200


def _uuid_set(values: Iterable[object]) -> set[UUID]:
    found: set[UUID] = set()
    for value in values:
        if value is None:
            continue
        try:
            found.add(value if isinstance(value, UUID) else UUID(str(value)))
        except ValueError:
            continue
    return found


async def load_user_names(
    db: AsyncSession, *, workspace_id: UUID, user_ids: Iterable[object]
) -> dict[str, str]:
    """Map user id -> display name for members of the workspace that have a name."""
    wanted = _uuid_set(user_ids)
    if not wanted:
        return {}
    rows = await db.execute(
        select(UserIdentity.id, UserIdentity.display_name)
        .join(WorkspaceMembership, WorkspaceMembership.user_id == UserIdentity.id)
        .where(
            WorkspaceMembership.workspace_id == workspace_id,
            UserIdentity.id.in_(wanted),
        )
    )
    return {str(user_id): name.strip() for user_id, name in rows.all() if name and name.strip()}


async def load_meeting_titles(
    db: AsyncSession, *, workspace_id: UUID, meeting_ids: Iterable[object]
) -> dict[str, str]:
    """Map meeting id -> title for meetings of the workspace that have a title."""
    wanted = _uuid_set(meeting_ids)
    if not wanted:
        return {}
    rows = await db.execute(
        select(Meeting.id, Meeting.title).where(
            Meeting.workspace_id == workspace_id, Meeting.id.in_(wanted)
        )
    )
    return {
        str(meeting_id): title.strip()
        for meeting_id, title in rows.all()
        if title and title.strip()
    }


async def list_user_options(
    db: AsyncSession, *, workspace_id: UUID, limit: int = USER_OPTION_LIMIT
) -> list[dict[str, str]]:
    """Members for filter lists: id and a name to show."""
    rows = await db.execute(
        select(UserIdentity.id, UserIdentity.display_name)
        .join(WorkspaceMembership, WorkspaceMembership.user_id == UserIdentity.id)
        .where(WorkspaceMembership.workspace_id == workspace_id)
        .order_by(UserIdentity.display_name, UserIdentity.id)
        .limit(limit)
    )
    return [
        {"id": str(user_id), "name": (name or "").strip() or str(user_id)}
        for user_id, name in rows.all()
    ]
