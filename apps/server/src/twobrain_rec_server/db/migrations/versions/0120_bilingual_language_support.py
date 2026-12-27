"""Add bilingual UI mode, transcription language, and summary output language columns.

Revision ID: 0120_bilingual_language_support
Revises: 0119_viral_summary_sharing
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0120_bilingual_language_support"
down_revision: str | None = "0119_viral_summary_sharing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_identities",
        sa.Column(
            "locale_mode",
            sa.String(length=16),
            nullable=False,
            server_default="manual",
        ),
    )
    op.create_check_constraint(
        "user_identities_locale_mode_allowed",
        "user_identities",
        "locale_mode in ('auto', 'manual')",
    )
    op.add_column(
        "user_identities",
        sa.Column(
            "transcription_language",
            sa.String(length=64),
            nullable=False,
            server_default="ru-en",
        ),
    )
    op.add_column(
        "user_identities",
        sa.Column(
            "summary_output_language",
            sa.String(length=16),
            nullable=False,
            server_default="auto",
        ),
    )
    op.add_column(
        "meetings",
        sa.Column("requested_language", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "processing_workflows",
        sa.Column("requested_language", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "mediascribe_jobs",
        sa.Column("requested_language", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "processing_results",
        sa.Column("detected_languages_json", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("processing_results", "detected_languages_json")
    op.drop_column("mediascribe_jobs", "requested_language")
    op.drop_column("processing_workflows", "requested_language")
    op.drop_column("meetings", "requested_language")
    op.drop_column("user_identities", "summary_output_language")
    op.drop_column("user_identities", "transcription_language")
    op.drop_constraint(
        "user_identities_locale_mode_allowed",
        "user_identities",
        type_="check",
    )
    op.drop_column("user_identities", "locale_mode")
