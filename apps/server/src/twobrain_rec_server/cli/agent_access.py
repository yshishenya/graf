"""Maintenance for AI agent access.

    python -m twobrain_rec_server.cli.agent_access cleanup
    python -m twobrain_rec_server.cli.agent_access revoke-all   (before rolling the feature back)

Run it with the maintenance database role.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.agent_access.revocation import revoke_all_connections
from twobrain_rec_server.config import get_settings
from twobrain_rec_server.db.models import (
    AgentAuthorizationRequest,
    AgentConnection,
    AgentOAuthClient,
    AgentSecret,
)
from twobrain_rec_server.db.session import create_engine, create_sessionmaker
from twobrain_rec_server.db.tenant_context import MaintenanceTenantContext, apply_tenant_context

CONTEXT = MaintenanceTenantContext(
    operation_name="agent_access_maintenance",
    actor_id="agent-access-cli",
    reason_category="maintenance",
    feature_area="security",
)
# A program may register and wait for its user; unused registrations go after this.
UNUSED_CLIENT_AGE = timedelta(days=30)
EXPIRED_AGE = timedelta(days=1)


async def cleanup(db: AsyncSession, *, now: datetime | None = None) -> dict[str, int]:
    """Remove what can no longer be used. Refresh tokens of live connections stay: their
    reuse is how a stolen one is noticed."""
    now = now or datetime.now(UTC)
    revoked = select(AgentConnection.id).where(
        AgentConnection.revoked_at < now - UNUSED_CLIENT_AGE
    )
    statements = {
        "requests": delete(AgentAuthorizationRequest).where(
            AgentAuthorizationRequest.expires_at < now - EXPIRED_AGE
        ),
        "expired_secrets": delete(AgentSecret).where(AgentSecret.expires_at < now - EXPIRED_AGE),
        "revoked_secrets": delete(AgentSecret).where(AgentSecret.connection_id.in_(revoked)),
        "unused_clients": delete(AgentOAuthClient).where(
            AgentOAuthClient.created_at < now - UNUSED_CLIENT_AGE,
            ~exists().where(AgentConnection.client_id == AgentOAuthClient.client_id),
        ),
    }
    return {name: (await db.execute(statement)).rowcount for name, statement in statements.items()}


async def _run(command: str) -> dict[str, int]:
    settings = get_settings()
    engine = create_engine(settings)
    try:
        async with create_sessionmaker(engine, settings)() as db:
            await apply_tenant_context(db, CONTEXT)
            # Row security would turn the wrong role into a successful run that did nothing.
            if not await db.scalar(text("select public.rec_maintenance_allowed()")):
                raise SystemExit("Nothing done: use the maintenance database role.")
            if command == "cleanup":
                result = await cleanup(db)
            else:
                result = {"revoked_connections": await revoke_all_connections(db, "operator")}
            await db.commit()
            return result
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("cleanup", "revoke-all"))
    try:
        print(json.dumps(asyncio.run(_run(parser.parse_args().command))))
    except SystemExit:
        raise
    except Exception as error:
        # Никогда не пишем в системный журнал сырой текст исключений БД.
        print(json.dumps({"error": type(error).__name__}), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
