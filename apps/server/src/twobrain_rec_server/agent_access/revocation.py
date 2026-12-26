"""Ending agent access. Kept free of the MCP SDK so sign-in code can use it."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.db.models import AgentConnection


async def _revoke(db: AsyncSession, reason: str, *conditions) -> int:
    """Final: a revoked connection is never revived and keeps its first reason."""
    result = await db.execute(
        update(AgentConnection)
        .where(AgentConnection.revoked_at.is_(None), *conditions)
        .values(revoked_at=datetime.now(UTC), revoke_reason=reason)
    )
    return result.rowcount


async def revoke_connection(db: AsyncSession, connection_id: UUID, reason: str) -> int:
    return await _revoke(db, reason, AgentConnection.id == connection_id)


async def revoke_user_connections(db: AsyncSession, user_id: UUID, reason: str) -> int:
    """Every workspace at once; the caller's database context decides what is visible."""
    return await _revoke(db, reason, AgentConnection.user_id == user_id)


async def revoke_all_connections(db: AsyncSession, reason: str) -> int:
    """Only the maintenance context can see other people's connections."""
    return await _revoke(db, reason)
