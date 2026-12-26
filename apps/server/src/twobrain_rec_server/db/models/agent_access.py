"""AI agent access: public OAuth clients (CIMD and DCR), connections and hashed secrets."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from twobrain_rec_server.db.base import Base


class AgentOAuthClient(Base):
    """A public OAuth client registered via CIMD URL metadata or DCR. Never has a client secret."""

    __tablename__ = "agent_oauth_clients"
    __table_args__ = (
        CheckConstraint("char_length(client_id) between 1 and 2000", name="client_id_len"),
        CheckConstraint("client_kind in ('dcr', 'cimd')", name="client_kind"),
    )

    client_id: Mapped[str] = mapped_column(Text, primary_key=True)
    client_kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="dcr")
    client_name: Mapped[str] = mapped_column(String(80), nullable=False)
    verified_host: Mapped[str | None] = mapped_column(Text)
    redirect_uris: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    metadata_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentAuthorizationRequest(Base):
    """An /authorize call waiting for the user's decision."""

    __tablename__ = "agent_authorization_requests"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    client_id: Mapped[str] = mapped_column(
        Text, ForeignKey("agent_oauth_clients.client_id", ondelete="CASCADE"), nullable=False
    )
    redirect_uri: Mapped[str] = mapped_column(Text, nullable=False)
    redirect_uri_provided_explicitly: Mapped[bool] = mapped_column(nullable=False)
    state: Mapped[str | None] = mapped_column(Text)
    code_challenge: Mapped[str] = mapped_column(String(128), nullable=False)
    resource: Mapped[str] = mapped_column(Text, nullable=False)
    scopes: Mapped[str] = mapped_column(String(200), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentConnection(Base):
    """One approved program for one user and workspace. No expiry, revocation is final."""

    __tablename__ = "agent_connections"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), nullable=False)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_identities.id"), nullable=False, index=True
    )
    client_id: Mapped[str] = mapped_column(
        Text, ForeignKey("agent_oauth_clients.client_id"), nullable=False
    )
    client_name: Mapped[str] = mapped_column(String(80), nullable=False)
    verified_host: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(String(64))


class AgentSecret(Base):
    """SHA-256 of an authorization code, access or refresh token. Never the value."""

    __tablename__ = "agent_secrets"
    __table_args__ = (CheckConstraint("kind in ('code', 'access', 'refresh')", name="kind"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    parent_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    connection_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Copied from the connection so that a looked-up secret is enough to set the user context.
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("user_identities.id"), nullable=False)
    client_id: Mapped[str] = mapped_column(Text, nullable=False)
    scopes: Mapped[str] = mapped_column(String(200), nullable=False)
    resource: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    redirect_uri: Mapped[str | None] = mapped_column(Text)
    redirect_uri_provided_explicitly: Mapped[bool | None] = mapped_column()
    code_challenge: Mapped[str | None] = mapped_column(String(128))
