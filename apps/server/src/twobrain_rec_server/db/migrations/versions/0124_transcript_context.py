"""Evaluate stable transcript policy context once per statement, not per segment."""

from collections.abc import Sequence

from alembic import op

revision: str = "0124_transcript_context"
down_revision: str | None = "0123_agent_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _alter_policy(predicate: str) -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        'ALTER POLICY transcript_segments_tenant_isolation ON public.transcript_segments '
        f'USING ({predicate}) WITH CHECK ({predicate})'
    )


def upgrade() -> None:
    # Only the context helpers are uncorrelated. workspace_id is still checked on every row.
    _alter_policy(
        "((SELECT public.rec_context_kind()) IN ('request', 'worker') "
        "AND workspace_id = (SELECT public.rec_current_workspace_id())) "
        "OR (SELECT public.rec_maintenance_allowed())"
    )


def downgrade() -> None:
    _alter_policy(
        "(public.rec_context_kind() IN ('request', 'worker') "
        "AND workspace_id = public.rec_current_workspace_id()) "
        "OR public.rec_maintenance_allowed()"
    )
