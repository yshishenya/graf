"""Extend agent OAuth clients for CIMD URLs, verified hosts and cache refresh under RLS.

Revision ID: 0125_agent_access_cimd
Revises: 0124_transcript_context
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0125_agent_access_cimd"
down_revision: str | None = "0124_transcript_context"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CLIENT_LOOKUP_PREDICATE = (
    "public.rec_context_kind() = 'agent_access_lookup' "
    "and client_id = public.rec_setting('app.agent_lookup_key')"
)
_CIMD_PREDICATE = f"{_CLIENT_LOOKUP_PREDICATE} and client_kind = 'cimd'"


def _client_fk_name(table: str) -> str | None:
    inspector = sa.inspect(op.get_bind())
    for fk in inspector.get_foreign_keys(table):
        if fk.get("constrained_columns") == ["client_id"] and fk.get("referred_table") == "agent_oauth_clients":
            return fk.get("name")
    return None


def _alter_client_id_type(*, to_type: sa.types.TypeEngine, from_type: sa.types.TypeEngine) -> None:
    postgresql = op.get_bind().dialect.name == "postgresql"
    if not postgresql:
        for table in (
            "agent_oauth_clients",
            "agent_authorization_requests",
            "agent_connections",
            "agent_secrets",
        ):
            with op.batch_alter_table(table) as batch:
                batch.alter_column("client_id", existing_type=from_type, type_=to_type)
        return

    # PostgreSQL forbids ALTER COLUMN TYPE while an RLS policy references the column.
    # Drop and recreate both lookup policies inside the same transaction so RLS never relaxes.
    op.execute("drop policy if exists agent_oauth_clients_lookup on agent_oauth_clients")
    op.execute("drop policy if exists agent_oauth_clients_register on agent_oauth_clients")

    req_fk = _client_fk_name("agent_authorization_requests")
    conn_fk = _client_fk_name("agent_connections")
    if req_fk:
        op.drop_constraint(req_fk, "agent_authorization_requests", type_="foreignkey")
    if conn_fk:
        op.drop_constraint(conn_fk, "agent_connections", type_="foreignkey")

    for table in (
        "agent_oauth_clients",
        "agent_authorization_requests",
        "agent_connections",
        "agent_secrets",
    ):
        op.alter_column(table, "client_id", existing_type=from_type, type_=to_type)

    op.create_foreign_key(
        "agent_authorization_requests_client_id_fkey",
        "agent_authorization_requests",
        "agent_oauth_clients",
        ["client_id"],
        ["client_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "agent_connections_client_id_fkey",
        "agent_connections",
        "agent_oauth_clients",
        ["client_id"],
        ["client_id"],
    )

    op.execute(
        "create policy agent_oauth_clients_lookup on agent_oauth_clients "
        f"for select using ({_CLIENT_LOOKUP_PREDICATE})"
    )
    op.execute(
        "create policy agent_oauth_clients_register on agent_oauth_clients "
        f"for insert with check ({_CLIENT_LOOKUP_PREDICATE})"
    )


def upgrade() -> None:
    postgresql = op.get_bind().dialect.name == "postgresql"
    if postgresql:
        op.execute("SET LOCAL lock_timeout = '5s'")

    _alter_client_id_type(to_type=sa.Text(), from_type=sa.String(64))

    op.add_column(
        "agent_oauth_clients",
        sa.Column("client_kind", sa.String(16), nullable=False, server_default="dcr"),
    )
    op.add_column("agent_oauth_clients", sa.Column("verified_host", sa.Text(), nullable=True))
    op.add_column(
        "agent_oauth_clients",
        sa.Column("metadata_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("agent_connections", sa.Column("verified_host", sa.Text(), nullable=True))

    if postgresql:
        op.create_check_constraint(
            "ck_agent_oauth_clients_client_id_len",
            "agent_oauth_clients",
            "char_length(client_id) between 1 and 2000",
        )
        op.create_check_constraint(
            "ck_agent_oauth_clients_client_kind",
            "agent_oauth_clients",
            "client_kind in ('dcr', 'cimd')",
        )
        # Only CIMD cache rows may be refreshed in place; DCR rows remain immutable.
        op.execute(
            "create policy agent_oauth_clients_cimd_refresh on agent_oauth_clients "
            f"for update using ({_CIMD_PREDICATE}) with check ({_CIMD_PREDICATE})"
        )


def downgrade() -> None:
    postgresql = op.get_bind().dialect.name == "postgresql"
    if postgresql:
        op.execute("SET LOCAL lock_timeout = '5s'")
        op.execute("drop policy if exists agent_oauth_clients_cimd_refresh on agent_oauth_clients")
        op.drop_constraint(
            "ck_agent_oauth_clients_client_kind", "agent_oauth_clients", type_="check"
        )
        op.drop_constraint(
            "ck_agent_oauth_clients_client_id_len", "agent_oauth_clients", type_="check"
        )

    # Prune CIMD rows whose URL client_id exceeds the pre-0125 VARCHAR(64) width so downgrade succeeds cleanly.
    op.execute("delete from agent_secrets where char_length(client_id) > 64")
    op.execute("delete from agent_authorization_requests where char_length(client_id) > 64")
    op.execute("delete from agent_connections where char_length(client_id) > 64")
    op.execute("delete from agent_oauth_clients where char_length(client_id) > 64")

    op.drop_column("agent_connections", "verified_host")
    op.drop_column("agent_oauth_clients", "metadata_expires_at")
    op.drop_column("agent_oauth_clients", "verified_host")
    op.drop_column("agent_oauth_clients", "client_kind")

    _alter_client_id_type(to_type=sa.String(64), from_type=sa.Text())
