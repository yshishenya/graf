"""AI agent access: OAuth clients, connections and hashed secrets

Revision ID: 0123_agent_access
Revises: 0122_canonical_file_stem
Create Date: 2026-12-24
"""

from collections.abc import Sequence
from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision: str = "0123_agent_access"
down_revision: str | None = "0122_canonical_file_stem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_HELPER = import_module("twobrain_rec_server.db.migrations.versions.0116_retention_scan_maintenance")
PREVIOUS_OPERATIONS = _HELPER.CURRENT_OPERATIONS
CURRENT_OPERATIONS = (*PREVIOUS_OPERATIONS, "agent_access_maintenance")

TABLES = (
    "agent_oauth_clients",
    "agent_authorization_requests",
    "agent_connections",
    "agent_secrets",
)

_KIND = "public.rec_context_kind()"
_KEY = "public.rec_setting('app.agent_lookup_key')"
_LOOKUP = f"{_KIND} = 'agent_access_lookup'"
_MAINTENANCE = f"({_KIND} = 'maintenance' and public.rec_maintenance_allowed())"
# Owner of the row: in any workspace, or while unlinking a sign-in method, or merging accounts.
_USER = (
    f"(({_KIND} in ('request', 'worker', 'auth_provider_unlink') "
    "and user_id = public.rec_current_user_id()) "
    f"or ({_KIND} = 'account_merge' and public.rec_account_merge_context_valid() "
    "and user_id in (public.rec_setting_uuid('app.account_merge_survivor_user_id'), "
    "public.rec_setting_uuid('app.account_merge_source_user_id'))) "
    f"or {_MAINTENANCE})"
)


def _policy(table: str, name: str, command: str, predicate: str) -> None:
    clauses = {
        "all": f"using ({predicate}) with check ({predicate})",
        "select": f"using ({predicate})",
        "insert": f"with check ({predicate})",
    }[command]
    op.execute(f"create policy {table}_{name} on {table} for {command} {clauses}")


def _replace_maintenance_helper(operations: tuple[str, ...]) -> None:
    op.execute(
        f"""
        create or replace function public.rec_maintenance_allowed()
        returns boolean
        language sql
        stable
        as $${_HELPER.maintenance_allowed_body(operations)}$$
        """
    )


def _time(name: str, *, nullable: bool = True, **kwargs) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, **kwargs)


def _owner_columns() -> list[sa.Column]:
    return [
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user_identities.id"), nullable=False),
    ]


def upgrade() -> None:
    postgresql = op.get_bind().dialect.name == "postgresql"
    if postgresql:
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "agent_oauth_clients",
        sa.Column("client_id", sa.String(64), primary_key=True),
        sa.Column("client_name", sa.String(80), nullable=False),
        sa.Column("redirect_uris", sa.JSON(), nullable=False),
        _time("created_at", server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "agent_authorization_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "client_id",
            sa.String(64),
            sa.ForeignKey("agent_oauth_clients.client_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("redirect_uri", sa.Text(), nullable=False),
        sa.Column("redirect_uri_provided_explicitly", sa.Boolean(), nullable=False),
        sa.Column("state", sa.Text()),
        sa.Column("code_challenge", sa.String(128), nullable=False),
        sa.Column("resource", sa.Text(), nullable=False),
        sa.Column("scopes", sa.String(200), nullable=False),
        _time("expires_at", nullable=False),
        _time("consumed_at"),
    )
    op.create_table(
        "agent_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *_owner_columns(),
        sa.Column(
            "client_id",
            sa.String(64),
            sa.ForeignKey("agent_oauth_clients.client_id"),
            nullable=False,
        ),
        sa.Column("client_name", sa.String(80), nullable=False),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        _time("last_used_at"),
        _time("revoked_at"),
        sa.Column("revoke_reason", sa.String(64)),
    )
    op.create_index("ix_agent_connections_user_id", "agent_connections", ["user_id"])
    op.create_table(
        "agent_secrets",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("parent_hash", sa.String(64)),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column(
            "connection_id",
            sa.Uuid(),
            sa.ForeignKey("agent_connections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        *_owner_columns(),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("scopes", sa.String(200), nullable=False),
        sa.Column("resource", sa.Text(), nullable=False),
        _time("expires_at"),
        _time("used_at"),
        sa.Column("redirect_uri", sa.Text()),
        sa.Column("redirect_uri_provided_explicitly", sa.Boolean()),
        sa.Column("code_challenge", sa.String(128)),
        sa.CheckConstraint("kind in ('code', 'access', 'refresh')", name="ck_agent_secrets_kind"),
    )
    op.create_index("ix_agent_secrets_parent_hash", "agent_secrets", ["parent_hash"])
    op.create_index("ix_agent_secrets_connection_id", "agent_secrets", ["connection_id"])
    if not postgresql:
        return

    _replace_maintenance_helper(CURRENT_OPERATIONS)
    for table in TABLES:
        op.execute(f"alter table {table} enable row level security")
        op.execute(f"alter table {table} force row level security")
    client = f"{_LOOKUP} and client_id = {_KEY}"
    _policy("agent_oauth_clients", "lookup", "select", client)
    _policy("agent_oauth_clients", "register", "insert", client)
    _policy("agent_oauth_clients", "maintenance", "all", _MAINTENANCE)
    _policy(
        "agent_authorization_requests",
        "lookup",
        "all",
        f"({_LOOKUP} and id::text = {_KEY}) or {_MAINTENANCE}",
    )
    _policy("agent_connections", "owner", "all", _USER)
    _policy("agent_secrets", "owner", "all", _USER)
    _policy("agent_secrets", "lookup", "select", f"{_LOOKUP} and token_hash = {_KEY}")
    # A membership that ends takes its agents along, whichever code or operator ends it,
    # so that restoring the membership revives nothing. Whoever ends it may not see the
    # member's connections, so the trigger names the member for the length of its update,
    # and only a trigger may use that name, only to revoke.
    ended = (
        "pg_trigger_depth() > 0 and workspace_id::text || ':' || user_id::text = "
        "public.rec_setting('app.agent_ended_membership')"
    )
    _policy("agent_connections", "membership_end_read", "select", ended)
    op.execute(
        "create policy agent_connections_membership_end on agent_connections for update "
        f"using ({ended}) with check ({ended} and revoked_at is not null)"
    )
    op.execute(
        """
        create function public.agent_access_end_membership() returns trigger
        language plpgsql as $$
        begin
          perform set_config('app.agent_ended_membership',
                             old.workspace_id::text || ':' || old.user_id::text, true);
          update agent_connections
             set revoked_at = now(), revoke_reason = 'membership_ended'
           where workspace_id = old.workspace_id and user_id = old.user_id
             and revoked_at is null;
          perform set_config('app.agent_ended_membership', '', true);
          return null;
        end $$
        """
    )
    op.execute(
        "create trigger agent_access_membership_status after update of status "
        "on workspace_memberships for each row "
        "when (old.status = 'active' and new.status <> 'active') "
        "execute function public.agent_access_end_membership()"
    )
    op.execute(
        "create trigger agent_access_membership_delete after delete "
        "on workspace_memberships for each row when (old.status = 'active') "
        "execute function public.agent_access_end_membership()"
    )


def downgrade() -> None:
    postgresql = op.get_bind().dialect.name == "postgresql"
    if postgresql:
        op.execute("SET LOCAL lock_timeout = '5s'")
        for trigger in ("agent_access_membership_status", "agent_access_membership_delete"):
            op.execute(f"drop trigger {trigger} on workspace_memberships")
        op.execute("drop function public.agent_access_end_membership()")
    for table in reversed(TABLES):
        op.drop_table(table)
    if postgresql:
        _replace_maintenance_helper(PREVIOUS_OPERATIONS)
