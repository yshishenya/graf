from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from twobrain_rec_server.db.base import Base


class SupportIncident(Base):
    __tablename__ = "support_incidents"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "dedupe_key", name="uq_support_incidents_workspace_dedupe"
        ),
        Index("ix_support_incidents_workspace_status", "workspace_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), nullable=False)
    reporter_user_id: Mapped[UUID] = mapped_column(ForeignKey("user_identities.id"), nullable=False)
    device_id: Mapped[UUID] = mapped_column(ForeignKey("registered_devices.id"), nullable=False)
    incident_number: Mapped[str | None] = mapped_column(String(32))
    dedupe_key: Mapped[str] = mapped_column(String(128), nullable=False)
    problem_code: Mapped[str] = mapped_column(String(160), nullable=False)
    failure_category: Mapped[str] = mapped_column(String(120), nullable=False)
    retry_class: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, default="system_recorded")
    affected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    safe_affected_identities: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    latest_safe_report_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    latest_safe_report_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    last_idempotency_key_fingerprint: Mapped[str | None] = mapped_column(String(128))
    last_idempotency_report_fingerprint: Mapped[str | None] = mapped_column(String(128))
    first_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_duplicate_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    redaction_result: Mapped[str] = mapped_column(String(64), nullable=False)
