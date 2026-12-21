"""add canonical file stem on meetings

Revision ID: 0122_canonical_file_stem
Revises: 0121_meeting_detection_feedback
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0122_canonical_file_stem"
down_revision: str | None = "0121_meeting_detection_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if _is_postgresql():
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("meetings", sa.Column("canonical_file_stem", sa.String(length=240), nullable=True))


def downgrade() -> None:
    if _is_postgresql():
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column("meetings", "canonical_file_stem")
