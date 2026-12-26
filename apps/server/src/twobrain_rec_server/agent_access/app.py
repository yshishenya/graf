"""Attach the MCP server and its OAuth routes to the GRAF application."""

from __future__ import annotations

from fastapi import FastAPI
from mcp.server import MCPServer
from mcp.server.auth.handlers.metadata import MetadataHandler
from mcp.server.auth.routes import build_metadata, cors_middleware
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.transport_security import RequestBodyLimitMiddleware, TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from twobrain_rec_server.agent_access.cimd import ParsedCIMDUrl, fetch_cimd_document
from twobrain_rec_server.agent_access.oauth import (
    SCOPE,
    AgentOAuthProvider,
    allow_stale_cimd_var,
    redirect_uri_allowed,
    request_client_ip_var,
)
from twobrain_rec_server.agent_access.tools import DATA_NOTICE, register_tools
from twobrain_rec_server.auth.rate_limit import (
    auth_rate_limit_retry_after,
    enforce_auth_rate_limits,
)
from twobrain_rec_server.cabinet.web_routes import agent_access as agent_access_web
from twobrain_rec_server.config import Settings

METADATA_PATH = "/.well-known/oauth-authorization-server"
REGISTRATION_BODY_LIMIT = 16 * 1024
# Addresses that answer before anyone signs in, limited per network address.
RATE_LIMITED = {
    "/register": "agent_register_ip",
    "/authorize": "agent_authorize_ip",
    "/token": "agent_token_ip",
    "/revoke": "agent_revoke_ip",
}


class _RateLimited:
    def __init__(
        self,
        inner: ASGIApp,
        app: FastAPI,
        action_key: str,
        *,
        allow_stale_cimd: bool = False,
        failure_action_key: str | None = None,
    ) -> None:
        self.inner = inner
        self.app = app
        self.action_key = action_key
        self.allow_stale_cimd = allow_stale_cimd
        self.failure_action_key = failure_action_key

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        client = Request(scope).client
        client_ip = client.host if client else "unknown"
        settings: Settings = self.app.state.settings
        if scope["method"] != "OPTIONS":
            if self.failure_action_key is not None:
                fail_retry = await auth_rate_limit_retry_after(
                    workspace_id=settings.web_login_workspace_id,
                    action_key=self.failure_action_key,
                    raw_scope=client_ip,
                    sessionmaker=self.app.state.db_sessionmaker,
                    scope_secret=settings.share_identity_hash_secret,
                )
                if fail_retry is not None:
                    response = JSONResponse(
                        {"error": "temporarily_unavailable"},
                        status_code=429,
                        headers={"Retry-After": str(max(1, fail_retry))},
                    )
                    await response(scope, receive, send)
                    return

            retry_after = await enforce_auth_rate_limits(
                None,
                workspace_id=settings.web_login_workspace_id,
                scopes=((self.action_key, client_ip),),
                sessionmaker=self.app.state.db_sessionmaker,
                scope_secret=settings.share_identity_hash_secret,
            )
            if retry_after is not None:
                response = JSONResponse(
                    {"error": "temporarily_unavailable"},
                    status_code=429,
                    headers={"Retry-After": str(max(1, retry_after))},
                )
                await response(scope, receive, send)
                return

        ip_token = request_client_ip_var.set(client_ip)
        stale_token = allow_stale_cimd_var.set(self.allow_stale_cimd)
        status_code = 200

        async def capture_send(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
            await send(message)

        try:
            await self.inner(
                scope,
                receive,
                capture_send if self.failure_action_key and scope["method"] != "OPTIONS" else send,
            )
        finally:
            allow_stale_cimd_var.reset(stale_token)
            request_client_ip_var.reset(ip_token)

        if self.failure_action_key and scope["method"] != "OPTIONS" and status_code >= 400:
            await enforce_auth_rate_limits(
                None,
                workspace_id=settings.web_login_workspace_id,
                scopes=((self.failure_action_key, client_ip),),
                sessionmaker=self.app.state.db_sessionmaker,
                scope_secret=settings.share_identity_hash_secret,
            )


def mount_agent_access(app: FastAPI, settings: Settings) -> MCPServer | None:
    """Nothing is registered while the switch is off."""
    if not settings.agent_access_enabled:
        return None
    if settings.public_base_url is None or settings.web_login_workspace_id is None:
        raise RuntimeError("agent access requires public_base_url and web_login_workspace_id")
    base = str(settings.public_base_url).rstrip("/")

    async def cimd_rate_limiter(client_ip: str, target_host: str) -> bool:
        retry_after = await enforce_auth_rate_limits(
            None,
            workspace_id=settings.web_login_workspace_id,
            scopes=(
                ("agent_cimd_fetch_ip", client_ip),
                ("agent_cimd_fetch_host", target_host),
            ),
            sessionmaker=app.state.db_sessionmaker,
            scope_secret=settings.share_identity_hash_secret,
        )
        return retry_after is None

    cimd_proxy_url = settings.agent_access_cimd_proxy_url

    async def cimd_fetcher(parsed_url: ParsedCIMDUrl):
        return await fetch_cimd_document(
            parsed_url,
            redirect_uri_allowed=redirect_uri_allowed,
            proxy_url=cimd_proxy_url,
        )

    provider = AgentOAuthProvider(
        app.state.db_sessionmaker,
        base,
        cimd_fetcher=cimd_fetcher if cimd_proxy_url else None,
        cimd_rate_limiter=cimd_rate_limiter,
    )
    registration = ClientRegistrationOptions(
        enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]
    )
    revocation = RevocationOptions(enabled=True)
    auth = AuthSettings(
        issuer_url=base,
        resource_server_url=provider.resource,
        validate_token_resource=True,
        required_scopes=[SCOPE],
        client_registration_options=registration,
        revocation_options=revocation,
    )
    server = MCPServer(
        "GRAF",
        instructions=f"Read-only access to the signed-in user's GRAF meetings. {DATA_NOTICE}",
        auth_server_provider=provider,
        auth=auth,
        log_level=None,
    )
    register_tools(server, app)
    netloc = settings.public_base_url.host
    if settings.public_base_url.port not in (None, 80, 443):
        netloc = f"{netloc}:{settings.public_base_url.port}"
    sub = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        # Without this the SDK accepts only a local Host header.
        transport_security=TransportSecuritySettings(
            allowed_hosts=[netloc], allowed_origins=[base]
        ),
    )
    metadata = build_metadata(auth.issuer_url, None, registration, revocation)
    metadata.token_endpoint_auth_methods_supported = ["none"]
    metadata.revocation_endpoint_auth_methods_supported = ["none"]
    metadata.client_id_metadata_document_supported = True
    app.router.routes.append(
        Route(
            METADATA_PATH,
            cors_middleware(MetadataHandler(metadata).handle, ["GET", "OPTIONS"]),
            methods=["GET", "OPTIONS"],
        )
    )
    for route in sub.routes:
        if route.path == METADATA_PATH:
            continue
        endpoint: ASGIApp = sub
        if route.path == "/register":
            endpoint = RequestBodyLimitMiddleware(endpoint, REGISTRATION_BODY_LIMIT)
        if route.path in RATE_LIMITED:
            endpoint = _RateLimited(
                endpoint,
                app,
                RATE_LIMITED[route.path],
                allow_stale_cimd=route.path in ("/token", "/revoke"),
                failure_action_key="agent_token_fail_ip" if route.path == "/token" else None,
            )
        app.router.routes.append(Route(route.path, endpoint=endpoint))
    app.state.agent_oauth = provider
    app.include_router(agent_access_web.router)
    return server
