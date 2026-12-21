"""meeting detection feedback loop: global candidate aggregation and distinct reporter tracking

Revision ID: 0121_meeting_detection_feedback
Revises: 0120_universal_meeting_catalog
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0121_meeting_detection_feedback"
down_revision: str | None = "0120_universal_meeting_catalog"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _create_global_candidates_policy() -> None:
    rw_predicate = "(rec_context_kind() in ('request', 'worker') or rec_maintenance_allowed())"
    delete_predicate = "(rec_maintenance_allowed())"
    op.execute(
        'ALTER TABLE "global_meeting_detection_candidates" ENABLE ROW LEVEL SECURITY'
    )
    op.execute(
        'ALTER TABLE "global_meeting_detection_candidates" FORCE ROW LEVEL SECURITY'
    )
    op.execute(
        'CREATE POLICY "global_meeting_detection_candidates_select" '
        'ON "global_meeting_detection_candidates" '
        f"FOR SELECT USING {rw_predicate}"
    )
    op.execute(
        'CREATE POLICY "global_meeting_detection_candidates_insert" '
        'ON "global_meeting_detection_candidates" '
        f"FOR INSERT WITH CHECK {rw_predicate}"
    )
    op.execute(
        'CREATE POLICY "global_meeting_detection_candidates_update" '
        'ON "global_meeting_detection_candidates" '
        f"FOR UPDATE USING {rw_predicate} WITH CHECK {rw_predicate}"
    )
    op.execute(
        'CREATE POLICY "global_meeting_detection_candidates_delete" '
        'ON "global_meeting_detection_candidates" '
        f"FOR DELETE USING {delete_predicate}"
    )


def _create_reporters_policy() -> None:
    predicate = (
        "((rec_context_kind() in ('request', 'worker') "
        "and workspace_id = rec_current_workspace_id()) "
        "or rec_maintenance_allowed())"
    )
    op.execute(
        'ALTER TABLE "global_meeting_detection_candidate_reporters" ENABLE ROW LEVEL SECURITY'
    )
    op.execute(
        'ALTER TABLE "global_meeting_detection_candidate_reporters" FORCE ROW LEVEL SECURITY'
    )
    op.execute(
        'CREATE POLICY "global_meeting_detection_candidate_reporters_scope" '
        'ON "global_meeting_detection_candidate_reporters" '
        f"FOR ALL USING {predicate} WITH CHECK {predicate}"
    )


def upgrade() -> None:
    op.create_table(
        "global_meeting_detection_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("platform", sa.String(length=40), nullable=False),
        sa.Column("candidate_kind", sa.String(length=80), nullable=False),
        sa.Column("candidate_key", sa.String(length=240), nullable=False),
        sa.Column("display_name", sa.String(length=80)),
        sa.Column("signing_team_id", sa.String(length=160)),
        sa.Column("publisher_cert_sha256", sa.String(length=64)),
        sa.Column("executable_name", sa.String(length=120)),
        sa.Column("state", sa.String(length=60), nullable=False, server_default="new"),
        sa.Column("max_candidate_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("candidate_reasons_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("reporting_workspace_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reporting_installation_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_observation_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("manual_record_nearby_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("calendar_or_join_hint_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("user_remembered_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_seen_bucket", sa.Date()),
        sa.Column("last_seen_bucket", sa.Date()),
        sa.Column("promoted_target_id", sa.String(length=80)),
        sa.Column("last_alerted_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        "uq_global_meeting_detection_candidates_key",
        "global_meeting_detection_candidates",
        ["platform", "candidate_kind", "candidate_key"],
        unique=True,
    )
    op.create_index(
        "ix_global_meeting_detection_candidates_queue",
        "global_meeting_detection_candidates",
        ["state", "user_remembered_count", "reporting_installation_count", "max_candidate_score"],
    )

    op.create_table(
        "global_meeting_detection_candidate_reporters",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.Uuid(),
            sa.ForeignKey("global_meeting_detection_candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("device_id", sa.Uuid(), sa.ForeignKey("registered_devices.id"), nullable=False),
        sa.Column("remembered_reported", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        "uq_global_meeting_detection_candidate_reporter",
        "global_meeting_detection_candidate_reporters",
        ["candidate_id", "workspace_id", "device_id"],
        unique=True,
    )
    op.create_index(
        "ix_global_meeting_detection_candidate_reporters_ws",
        "global_meeting_detection_candidate_reporters",
        ["candidate_id", "workspace_id"],
    )

    if _is_postgresql():
        _create_global_candidates_policy()
        _create_reporters_policy()
    # Prevent duplicate global non-target rows under concurrent operator actions.
    op.create_index(
        "uq_meeting_detection_non_target_global_key",
        "meeting_detection_non_target_rules",
        ["platform", "rule_kind", "rule_value"],
        unique=True,
        postgresql_where=sa.text("workspace_id IS NULL"),
        sqlite_where=sa.text("workspace_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_meeting_detection_non_target_global_key",
        table_name="meeting_detection_non_target_rules",
    )
    if _is_postgresql():
        op.execute(
            'DROP POLICY IF EXISTS "global_meeting_detection_candidate_reporters_scope" '
            'ON "global_meeting_detection_candidate_reporters"'
        )
        op.execute(
            'ALTER TABLE "global_meeting_detection_candidate_reporters" DISABLE ROW LEVEL SECURITY'
        )
        op.execute(
            'DROP POLICY IF EXISTS "global_meeting_detection_candidates_delete" '
            'ON "global_meeting_detection_candidates"'
        )
        op.execute(
            'DROP POLICY IF EXISTS "global_meeting_detection_candidates_update" '
            'ON "global_meeting_detection_candidates"'
        )
        op.execute(
            'DROP POLICY IF EXISTS "global_meeting_detection_candidates_insert" '
            'ON "global_meeting_detection_candidates"'
        )
        op.execute(
            'DROP POLICY IF EXISTS "global_meeting_detection_candidates_select" '
            'ON "global_meeting_detection_candidates"'
        )
        op.execute(
            'ALTER TABLE "global_meeting_detection_candidates" DISABLE ROW LEVEL SECURITY'
        )
    op.drop_index(
        "ix_global_meeting_detection_candidate_reporters_ws",
        table_name="global_meeting_detection_candidate_reporters",
    )
    op.drop_index(
        "uq_global_meeting_detection_candidate_reporter",
        table_name="global_meeting_detection_candidate_reporters",
    )
    op.drop_table("global_meeting_detection_candidate_reporters")
    op.drop_index(
        "ix_global_meeting_detection_candidates_queue",
        table_name="global_meeting_detection_candidates",
    )
    op.drop_index(
        "uq_global_meeting_detection_candidates_key",
        table_name="global_meeting_detection_candidates",
    )
    op.drop_table("global_meeting_detection_candidates")
