"""drop github issues support legacy

Revision ID: 0118_drop_github_support_legacy
Revises: 0117_storage_cancel_history
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0118_drop_github_support_legacy"
down_revision: str | None = "0117_storage_cancel_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RATE_LIMIT_TABLE = "support_incident_rate_limit_buckets"
DROPPED_TABLES = (RATE_LIMIT_TABLE,)
RATE_LIMIT_POLICY = f"{RATE_LIMIT_TABLE}_tenant_isolation"
RATE_LIMIT_POLICY_PREDICATE = (
    "((rec_context_kind() in ('request', 'worker') and workspace_id = rec_current_workspace_id())"
    " or rec_maintenance_allowed())"
)
DROPPED_SUPPORT_INCIDENT_COLUMNS = (
    "github_repo",
    "github_issue_number",
    "github_issue_url",
    "github_issue_state",
    "github_last_synced_at",
    "github_failure_code",
)


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _is_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _create_rate_limit_policy() -> None:
    table = _q(RATE_LIMIT_TABLE)
    policy = _q(RATE_LIMIT_POLICY)
    op.execute(f"alter table {table} enable row level security")
    op.execute(f"alter table {table} force row level security")
    op.execute(f"drop policy if exists {policy} on {table}")
    op.execute(
        f"create policy {policy} on {table}"
        f" using ({RATE_LIMIT_POLICY_PREDICATE})"
        f" with check ({RATE_LIMIT_POLICY_PREDICATE})"
    )


def _drop_rate_limit_policy() -> None:
    table = _q(RATE_LIMIT_TABLE)
    policy = _q(RATE_LIMIT_POLICY)
    op.execute(f"drop policy if exists {policy} on {table}")
    op.execute(f"alter table {table} no force row level security")
    op.execute(f"alter table {table} disable row level security")


def upgrade() -> None:
    if _is_postgresql():
        op.execute("SET LOCAL lock_timeout = '5s'")
        _drop_rate_limit_policy()
    op.drop_index("ix_support_incident_rate_limit_blocked_until", table_name=RATE_LIMIT_TABLE)
    op.drop_table(RATE_LIMIT_TABLE)
    op.drop_index("ix_support_incidents_github_issue", table_name="support_incidents")
    op.alter_column(
        "support_incidents",
        "status",
        existing_type=sa.String(length=64),
        existing_nullable=False,
        server_default="system_recorded",
    )
    op.execute(
        "update support_incidents set status = 'system_recorded' where status = 'pending_github'"
    )
    for column_name in reversed(DROPPED_SUPPORT_INCIDENT_COLUMNS):
        op.drop_column("support_incidents", column_name)


def downgrade() -> None:
    op.add_column(
        "support_incidents",
        sa.Column(
            "github_repo",
            sa.String(length=240),
            nullable=False,
            server_default="yshishenya/crisp",
        ),
    )
    op.add_column("support_incidents", sa.Column("github_issue_number", sa.Integer()))
    op.add_column("support_incidents", sa.Column("github_issue_url", sa.String(length=500)))
    op.add_column("support_incidents", sa.Column("github_issue_state", sa.String(length=32)))
    op.add_column(
        "support_incidents",
        sa.Column("github_last_synced_at", sa.DateTime(timezone=True)),
    )
    op.add_column("support_incidents", sa.Column("github_failure_code", sa.String(length=120)))
    op.alter_column(
        "support_incidents",
        "status",
        existing_type=sa.String(length=64),
        existing_nullable=False,
        server_default="pending_github",
    )
    op.create_index(
        "ix_support_incidents_github_issue",
        "support_incidents",
        ["github_repo", "github_issue_number"],
    )
    op.create_table(
        RATE_LIMIT_TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column(
            "reporter_user_id", sa.Uuid(), sa.ForeignKey("user_identities.id"), nullable=False
        ),
        sa.Column("device_id", sa.Uuid(), sa.ForeignKey("registered_devices.id"), nullable=False),
        sa.Column("dedupe_key", sa.String(length=128), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("blocked_until", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "workspace_id",
            "reporter_user_id",
            "device_id",
            "dedupe_key",
            name="uq_support_incident_rate_limit_scope",
        ),
    )
    op.create_index(
        "ix_support_incident_rate_limit_blocked_until",
        RATE_LIMIT_TABLE,
        ["blocked_until"],
    )
    if _is_postgresql():
        _create_rate_limit_policy()
