"""OAuth for agents: public clients only (CIMD primary + DCR fallback), opaque hashed secrets.

Rules: specs/308-mcp-server/contracts/oauth.md and data-model.md.
"""

from __future__ import annotations

import secrets
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from twobrain_rec_server.agent_access.cimd import (
    STALE_IF_ERROR_WINDOW,
    CIMDFetcher,
    ParsedCIMDUrl,
    fetch_cimd_document,
    is_cimd_client_id,
    parse_cimd_url,
)
from twobrain_rec_server.agent_access.revocation import revoke_connection
from twobrain_rec_server.auth.sessions import hash_token
from twobrain_rec_server.db.models import (
    AgentAuthorizationRequest,
    AgentConnection,
    AgentOAuthClient,
    AgentSecret,
    UserIdentity,
)
from twobrain_rec_server.db.tenant_context import (
    AgentAccessLookupContext,
    TenantDatabaseContext,
    apply_tenant_context,
)

SCOPE = "meetings:read"
REQUEST_TTL = timedelta(minutes=10)
CODE_TTL = timedelta(seconds=60)
ACCESS_TTL = timedelta(hours=1)
# A client that lost the answer may repeat its refresh token this long after the first use.
REFRESH_REUSE_WINDOW = timedelta(seconds=60)
LAST_USED_STEP = timedelta(minutes=1)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
MAX_REDIRECT_URIS = 5
MAX_URI_LENGTH = 2000
MAX_DCR_CLIENT_ID_LENGTH = 64
UNNAMED_CLIENT = "Программа без названия"

# Set by /token and /revoke wrappers so an existing connection survives a brief CIMD CDN outage.
allow_stale_cimd_var: ContextVar[bool] = ContextVar("graf_agent_allow_stale_cimd", default=False)
request_client_ip_var: ContextVar[str] = ContextVar("graf_agent_request_client_ip", default="unknown")

CIMDRateLimiter = Callable[[str, str], Awaitable[bool]]


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def redirect_uri_allowed(uri: str) -> bool:
    """https anywhere, http only on this computer; no user info or fragment."""
    if len(uri) > MAX_URI_LENGTH:
        return False
    try:
        parsed = urlsplit(uri)
        _ = parsed.port
    except ValueError:
        return False
    if "@" in parsed.netloc or parsed.fragment or not parsed.hostname:
        return False
    return parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in LOOPBACK_HOSTS)


def _without_loopback_port(uri: str) -> tuple[str, str | None, str, str] | None:
    parsed = urlsplit(uri)
    if parsed.scheme != "http" or parsed.hostname not in LOOPBACK_HOSTS:
        return None
    return parsed.scheme, parsed.hostname, parsed.path, parsed.query


def _clean_client_name(name: str | None) -> str:
    name = (name or "").strip()
    # Category C covers control and bidirectional formatting characters.
    if len(name) > 80 or any(unicodedata.category(char).startswith("C") for char in name):
        raise RegistrationError(
            "invalid_client_metadata", "client_name must be at most 80 plain characters"
        )
    return name or UNNAMED_CLIENT


class AgentClient(OAuthClientInformationFull):
    client_kind: str = "dcr"
    verified_host: str | None = None

    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        # Desktop programs listen on a new local port every time (RFC 8252 §7.3).
        if redirect_uri is not None and redirect_uri_allowed(str(redirect_uri)):
            asked = _without_loopback_port(str(redirect_uri))
            if asked and any(
                _without_loopback_port(str(registered)) == asked
                for registered in self.redirect_uris or []
            ):
                return redirect_uri
        validated = super().validate_redirect_uri(redirect_uri)
        if not redirect_uri_allowed(str(validated)):
            raise InvalidRedirectUriError("Redirect URI is not allowed")
        return validated


@dataclass(frozen=True, slots=True)
class Owner:
    organization_id: UUID
    workspace_id: UUID
    user_id: UUID

    def context(self) -> TenantDatabaseContext:
        return TenantDatabaseContext(
            organization_id=self.organization_id,
            workspace_id=self.workspace_id,
            user_id=self.user_id,
        )


@dataclass(frozen=True, slots=True)
class PendingAgentRequest:
    row: AgentAuthorizationRequest
    client_name: str
    verified_host: str | None


class AgentAuthorizationCode(AuthorizationCode):
    connection_id: UUID
    owner: Owner


class AgentRefreshToken(RefreshToken):
    connection_id: UUID
    owner: Owner


class AgentAccessToken(AccessToken):
    connection_id: UUID
    owner: Owner


def _owner(row: AgentSecret) -> Owner:
    return Owner(row.organization_id, row.workspace_id, row.user_id)


def _issue_secret(
    db: AsyncSession,
    *,
    kind: str,
    prefix: str,
    connection_id: UUID,
    owner: Owner,
    client_id: str,
    resource: str,
    ttl: timedelta | None,
    **extra: object,
) -> str:
    value = f"{prefix}{secrets.token_urlsafe(32)}"
    db.add(
        AgentSecret(
            token_hash=hash_token(value),
            kind=kind,
            connection_id=connection_id,
            organization_id=owner.organization_id,
            workspace_id=owner.workspace_id,
            user_id=owner.user_id,
            client_id=client_id,
            scopes=SCOPE,
            resource=resource,
            expires_at=_now() + ttl if ttl else None,
            **extra,
        )
    )
    return value


def _agent_client_from_row(row: AgentOAuthClient) -> AgentClient:
    return AgentClient(
        client_id=row.client_id,
        client_name=row.client_name,
        client_kind=row.client_kind,
        verified_host=row.verified_host,
        redirect_uris=row.redirect_uris,
        token_endpoint_auth_method="none",
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        scope=SCOPE,
    )


async def _default_cimd_fetcher(parsed_url: ParsedCIMDUrl):
    return await fetch_cimd_document(parsed_url, redirect_uri_allowed=redirect_uri_allowed)


class AgentOAuthProvider(
    OAuthAuthorizationServerProvider[AgentAuthorizationCode, AgentRefreshToken, AgentAccessToken]
):
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        base_url: str,
        *,
        cimd_fetcher: CIMDFetcher | None = None,
        cimd_rate_limiter: CIMDRateLimiter | None = None,
    ) -> None:
        self.sessionmaker = sessionmaker
        self.base_url = base_url.rstrip("/")
        self.resource = f"{self.base_url}/mcp"
        self.cimd_fetcher: CIMDFetcher = cimd_fetcher or _default_cimd_fetcher
        self.cimd_rate_limiter = cimd_rate_limiter
        self._cimd_negative_cache: dict[str, datetime] = {}

    @asynccontextmanager
    async def _transaction(self, context) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as db:
            await apply_tenant_context(db, context)
            yield db
            await db.commit()

    # Programs

    async def get_client(self, client_id: str) -> AgentClient | None:
        if not client_id:
            return None
        if is_cimd_client_id(client_id):
            return await self._get_cimd_client(client_id)
        if len(client_id) > MAX_DCR_CLIENT_ID_LENGTH:
            return None
        async with self._transaction(AgentAccessLookupContext(client_id)) as db:
            row = await db.get(AgentOAuthClient, client_id)
            if row is None or row.client_kind != "dcr":
                return None
            return _agent_client_from_row(row)

    async def _get_cimd_client(self, client_id: str) -> AgentClient | None:
        parsed_url = parse_cimd_url(client_id)
        if parsed_url is None:
            return None
        now = _now()
        cached_row: AgentOAuthClient | None = None
        async with self._transaction(AgentAccessLookupContext(client_id)) as db:
            row = await db.get(AgentOAuthClient, client_id)
            if row is not None:
                if row.client_kind != "cimd":
                    return None
                if row.metadata_expires_at is not None and _aware(row.metadata_expires_at) > now:
                    return _agent_client_from_row(row)
                db.expunge(row)
                cached_row = row

        neg_until = self._cimd_negative_cache.get(client_id) if cached_row is None else None
        if neg_until is not None and neg_until > now:
            return None

        allowed_to_fetch = True
        if self.cimd_rate_limiter is not None:
            allowed_to_fetch = await self.cimd_rate_limiter(
                request_client_ip_var.get(), parsed_url.ascii_host
            )
        metadata = await self.cimd_fetcher(parsed_url) if allowed_to_fetch else None
        if metadata is None:
            if allowed_to_fetch and cached_row is None:
                if len(self._cimd_negative_cache) >= 1024:
                    self._cimd_negative_cache = {
                        k: v for k, v in self._cimd_negative_cache.items() if v > now
                    }
                    if len(self._cimd_negative_cache) >= 1024:
                        self._cimd_negative_cache.clear()
                self._cimd_negative_cache[client_id] = now + timedelta(seconds=30)
            if (
                allow_stale_cimd_var.get()
                and cached_row is not None
                and cached_row.metadata_expires_at is not None
                and now - _aware(cached_row.metadata_expires_at) <= STALE_IF_ERROR_WINDOW
            ):
                return _agent_client_from_row(cached_row)
            return None
        self._cimd_negative_cache.pop(client_id, None)

        async with self._transaction(AgentAccessLookupContext(client_id)) as db:
            bind = db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = (
                    pg_insert(AgentOAuthClient)
                    .values(
                        client_id=metadata.client_id,
                        client_kind="cimd",
                        client_name=metadata.client_name,
                        verified_host=metadata.verified_host,
                        redirect_uris=list(metadata.redirect_uris),
                        metadata_expires_at=metadata.expires_at,
                    )
                    .on_conflict_do_update(
                        index_elements=["client_id"],
                        set_={
                            "client_name": metadata.client_name,
                            "verified_host": metadata.verified_host,
                            "redirect_uris": list(metadata.redirect_uris),
                            "metadata_expires_at": metadata.expires_at,
                        },
                        where=(AgentOAuthClient.client_kind == "cimd"),
                    )
                )
                await db.execute(stmt)
                row = await db.get(AgentOAuthClient, metadata.client_id)
                if row is None or row.client_kind != "cimd":
                    return None
                return _agent_client_from_row(row)

            existing = await db.get(AgentOAuthClient, metadata.client_id)
            if existing is None:
                existing = AgentOAuthClient(
                    client_id=metadata.client_id,
                    client_kind="cimd",
                    client_name=metadata.client_name,
                    verified_host=metadata.verified_host,
                    redirect_uris=list(metadata.redirect_uris),
                    metadata_expires_at=metadata.expires_at,
                )
                db.add(existing)
            elif existing.client_kind == "cimd":
                existing.client_name = metadata.client_name
                existing.verified_host = metadata.verified_host
                existing.redirect_uris = list(metadata.redirect_uris)
                existing.metadata_expires_at = metadata.expires_at
            else:
                return None
            await db.flush()
            return _agent_client_from_row(existing)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        if not 0 < len(uris) <= MAX_REDIRECT_URIS or not all(map(redirect_uri_allowed, uris)):
            raise RegistrationError(
                "invalid_redirect_uri", "Use up to 5 https or local http redirect addresses"
            )
        name = _clean_client_name(client_info.client_name)
        # Public clients only: the SDK echoes this object back to the program, so the
        # secret it prepared is never handed out (RFC 7591 §3.2.1 allows the change).
        client_info.token_endpoint_auth_method = "none"
        client_info.client_secret = None
        client_info.client_secret_expires_at = None
        client_info.scope = SCOPE
        async with self._transaction(AgentAccessLookupContext(client_info.client_id)) as db:
            db.add(
                AgentOAuthClient(
                    client_id=client_info.client_id,
                    client_kind="dcr",
                    client_name=name,
                    verified_host=None,
                    redirect_uris=uris,
                )
            )

    # Consent

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        if (params.resource or self.resource).rstrip("/") != self.resource:
            raise AuthorizeError("invalid_target", "Unknown resource")
        if len(params.state or "") > MAX_URI_LENGTH or not 43 <= len(params.code_challenge) <= 128:
            raise AuthorizeError("invalid_request", "state or code_challenge has a wrong length")
        request_id = uuid4()
        async with self._transaction(AgentAccessLookupContext(str(request_id))) as db:
            db.add(
                AgentAuthorizationRequest(
                    id=request_id,
                    client_id=client.client_id,
                    redirect_uri=str(params.redirect_uri),
                    redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                    state=params.state,
                    code_challenge=params.code_challenge,
                    resource=self.resource,
                    scopes=SCOPE,
                    expires_at=_now() + REQUEST_TTL,
                )
            )
        return f"{self.base_url}/connect-agent?request={request_id}"

    async def pending_request(self, request_id: UUID) -> PendingAgentRequest | None:
        """The request still waiting for a decision, with client name and verified CIMD host."""
        async with self._transaction(AgentAccessLookupContext(str(request_id))) as db:
            row = await db.get(AgentAuthorizationRequest, request_id)
            if row is None or row.consumed_at or _aware(row.expires_at) <= _now():
                return None
            db.expunge(row)
        async with self._transaction(AgentAccessLookupContext(row.client_id)) as db:
            client = await db.get(AgentOAuthClient, row.client_id)
            if client is None:
                return None
            return PendingAgentRequest(
                row=row,
                client_name=client.client_name or UNNAMED_CLIENT,
                verified_host=client.verified_host if client.client_kind == "cimd" else None,
            )

    async def decide(self, request_id: UUID, owner: Owner | None) -> str | None:
        """Consume the request once. ``owner`` approves; ``None`` refuses.

        Returns where to send the browser, or ``None`` if the request is gone.
        """
        pending = await self.pending_request(request_id)
        if pending is None:
            return None
        row = pending.row
        async with self._transaction(AgentAccessLookupContext(str(request_id))) as db:
            consumed = await db.execute(
                update(AgentAuthorizationRequest)
                .where(
                    AgentAuthorizationRequest.id == request_id,
                    AgentAuthorizationRequest.consumed_at.is_(None),
                )
                .values(consumed_at=_now())
            )
            if consumed.rowcount != 1:
                return None
            if owner is None:
                return construct_redirect_uri(row.redirect_uri, error="access_denied", state=row.state)
            await apply_tenant_context(db, owner.context())
            connection = AgentConnection(
                id=uuid4(),
                organization_id=owner.organization_id,
                workspace_id=owner.workspace_id,
                user_id=owner.user_id,
                client_id=row.client_id,
                client_name=pending.client_name,
                verified_host=pending.verified_host,
            )
            db.add(connection)
            await db.flush()
            code = _issue_secret(
                db,
                kind="code",
                prefix="graf_ac_",
                connection_id=connection.id,
                owner=owner,
                client_id=row.client_id,
                resource=row.resource,
                ttl=CODE_TTL,
                redirect_uri=row.redirect_uri,
                redirect_uri_provided_explicitly=row.redirect_uri_provided_explicitly,
                code_challenge=row.code_challenge,
            )
        return construct_redirect_uri(row.redirect_uri, code=code, state=row.state)

    # Secrets

    async def _find(self, value: str, kind: str) -> AgentSecret | None:
        token_hash = hash_token(value)
        async with self._transaction(AgentAccessLookupContext(token_hash)) as db:
            row = await db.get(AgentSecret, token_hash)
            if row is None or row.kind != kind:
                return None
            db.expunge(row)
            return row

    async def _active_connection(
        self, db: AsyncSession, connection_id: UUID, *, lock: bool = False
    ) -> AgentConnection | None:
        """Not revoked, and its user can still sign in.

        Row-level security shows the user only to a workspace they belong to, so leaving
        the chosen workspace also stops the connection.
        """
        query = (
            select(AgentConnection)
            .join(UserIdentity, UserIdentity.id == AgentConnection.user_id)
            .where(
                AgentConnection.id == connection_id,
                AgentConnection.revoked_at.is_(None),
                UserIdentity.status == "active",
            )
        )
        if lock:
            query = query.with_for_update(of=AgentConnection)
        return await db.scalar(query)

    async def _use_once(self, db: AsyncSession, token_hash: str) -> bool:
        result = await db.execute(
            update(AgentSecret)
            .where(AgentSecret.token_hash == token_hash, AgentSecret.used_at.is_(None))
            .values(used_at=_now())
        )
        return result.rowcount == 1

    def _token_pair(
        self, db: AsyncSession, *, parent_hash: str, connection_id: UUID, owner: Owner, client_id: str
    ) -> OAuthToken:
        common = dict(
            connection_id=connection_id,
            owner=owner,
            client_id=client_id,
            resource=self.resource,
            parent_hash=parent_hash,
        )
        return OAuthToken(
            access_token=_issue_secret(
                db, kind="access", prefix="graf_at_", ttl=ACCESS_TTL, **common
            ),
            token_type="Bearer",
            expires_in=int(ACCESS_TTL.total_seconds()),
            scope=SCOPE,
            refresh_token=_issue_secret(db, kind="refresh", prefix="graf_rt_", ttl=None, **common),
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AgentAuthorizationCode | None:
        row = await self._find(authorization_code, "code")
        if row is None or row.client_id != client.client_id:
            return None
        if row.used_at:
            async with self._transaction(_owner(row).context()) as db:
                await revoke_connection(db, row.connection_id, "code_reuse")
            return None
        return AgentAuthorizationCode(
            code=authorization_code,
            scopes=[SCOPE],
            expires_at=_aware(row.expires_at).timestamp(),
            client_id=row.client_id,
            code_challenge=row.code_challenge,
            redirect_uri=row.redirect_uri,
            redirect_uri_provided_explicitly=row.redirect_uri_provided_explicitly,
            resource=row.resource,
            subject=str(row.user_id),
            connection_id=row.connection_id,
            owner=_owner(row),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AgentAuthorizationCode
    ) -> OAuthToken:
        code_hash = hash_token(authorization_code.code)
        tokens = None
        async with self._transaction(authorization_code.owner.context()) as db:
            connection_id = authorization_code.connection_id
            if not await self._use_once(db, code_hash):
                await revoke_connection(db, connection_id, "code_reuse")
            elif await self._active_connection(db, connection_id, lock=True):
                tokens = self._token_pair(
                    db,
                    parent_hash=code_hash,
                    connection_id=connection_id,
                    owner=authorization_code.owner,
                    client_id=client.client_id,
                )
        if tokens is None:
            raise TokenError("invalid_grant", "authorization code is no longer valid")
        return tokens

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> AgentRefreshToken | None:
        row = await self._find(refresh_token, "refresh")
        if row is None or row.client_id != client.client_id:
            return None
        if row.used_at and _now() - _aware(row.used_at) > REFRESH_REUSE_WINDOW:
            async with self._transaction(_owner(row).context()) as db:
                await revoke_connection(db, row.connection_id, "refresh_reuse")
            return None
        return AgentRefreshToken(
            token=refresh_token,
            client_id=row.client_id,
            scopes=[SCOPE],
            resource=row.resource,
            subject=str(row.user_id),
            connection_id=row.connection_id,
            owner=_owner(row),
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: AgentRefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        token_hash = hash_token(refresh_token.token)
        connection_id = refresh_token.connection_id
        tokens = None
        async with self._transaction(refresh_token.owner.context()) as db:
            # The lock makes concurrent exchanges of one connection take turns.
            if await self._active_connection(db, connection_id, lock=True):
                row = await db.get(AgentSecret, token_hash)
                sibling_used = False
                if await self._use_once(db, token_hash):
                    # Two programs hold the two answers to one repeated refresh: one is a thief.
                    sibling_used = (
                        await db.scalar(
                            select(AgentSecret.token_hash)
                            .where(
                                AgentSecret.parent_hash == row.parent_hash,
                                AgentSecret.kind == "refresh",
                                AgentSecret.token_hash != token_hash,
                                AgentSecret.used_at.is_not(None),
                            )
                            .limit(1)
                        )
                        is not None
                    )
                else:
                    await db.refresh(row)
                    sibling_used = _now() - _aware(row.used_at) > REFRESH_REUSE_WINDOW
                if sibling_used:
                    await revoke_connection(db, connection_id, "refresh_reuse")
                else:
                    tokens = self._token_pair(
                        db,
                        parent_hash=token_hash,
                        connection_id=connection_id,
                        owner=refresh_token.owner,
                        client_id=client.client_id,
                    )
        if tokens is None:
            raise TokenError("invalid_grant", "refresh token is no longer valid")
        return tokens

    async def load_access_token(self, token: str) -> AgentAccessToken | None:
        row = await self._find(token, "access")
        if row is None or _aware(row.expires_at) <= _now():
            return None
        async with self._transaction(_owner(row).context()) as db:
            connection = await self._active_connection(db, row.connection_id)
            if connection is None:
                return None
            if connection.last_used_at is None or (
                _now() - _aware(connection.last_used_at) > LAST_USED_STEP
            ):
                connection.last_used_at = _now()
        return AgentAccessToken(
            token=token,
            client_id=row.client_id,
            scopes=[SCOPE],
            expires_at=int(_aware(row.expires_at).timestamp()),
            resource=row.resource,
            subject=str(row.user_id),
            connection_id=row.connection_id,
            owner=_owner(row),
        )

    async def revoke_token(self, token: AgentAccessToken | AgentRefreshToken) -> None:
        async with self._transaction(token.owner.context()) as db:
            await revoke_connection(db, token.connection_id, "client_revoked")
