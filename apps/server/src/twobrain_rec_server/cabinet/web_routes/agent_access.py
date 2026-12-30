"""The consent screen and the list of connected AI agents (F308).

Registered only while agent access is switched on (agent_access/app.py).
"""

from __future__ import annotations

from urllib.parse import urlencode, urlsplit
from uuid import UUID

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from twobrain_rec_server.agent_access.oauth import LOOPBACK_HOSTS, Owner
from twobrain_rec_server.agent_access.providers import (
    AgentProviderCard,
    build_agent_providers,
    known_verified_host_label,
    match_connection_provider_id,
)
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.auth.dependencies import (
    has_recent_interactive_web_session,
    is_web_cookie_session,
)
from twobrain_rec_server.auth.workspace_onboarding import list_active_workspaces
from twobrain_rec_server.cabinet.queries import get_account_profile_view
from twobrain_rec_server.cabinet.rendering_shared import _page_shell
from twobrain_rec_server.cabinet.templates import cabinet_html_response
from twobrain_rec_server.cabinet.user_time import format_user_datetime
from twobrain_rec_server.cabinet.web_routes.support import (
    PrincipalDependency,
    WebCSRFDependency,
    WebDbDependency,
    WebTenantDependency,
    _csrf_token_for_principal,
)
from twobrain_rec_server.db.models import AgentConnection
from twobrain_rec_server.db.tenant_context import apply_tenant_scope
from twobrain_rec_server.i18n import t

router = APIRouter(tags=["cabinet-web"])
ConsentRequestQuery = Query(alias="request")
ConsentRequestForm = Form(alias="request")
DecisionForm = Form()
WorkspaceForm = Form(default=None)


def _require_site_session(request: Request, principal: AuthenticatedPrincipal) -> None:
    """Access is granted or withdrawn only by the person in their own browser session."""
    if (
        not principal.auth_via_session
        or not is_web_cookie_session(request)
        or getattr(principal, "session_via_billing_handoff", False)
    ):
        raise ProblemDetail(
            status=403,
            code="agent_consent_session_required",
            title=t("Войдите в GRAF в браузере", "Sign in to GRAF in your browser"),
        )


def _destination_info(redirect_uri: str) -> tuple[str, bool]:
    """Where the program waits for the answer; returns (label, is_local_computer)."""
    host = urlsplit(redirect_uri).hostname or ""
    if host in LOOPBACK_HOSTS:
        return t("этот компьютер", "this computer"), True
    try:
        return host.encode("idna").decode("ascii"), False
    except UnicodeError:
        return ascii(host), False


async def _spaces(
    request: Request, db: AsyncSession, scope: TenantScope, principal: AuthenticatedPrincipal
):
    spaces = await list_active_workspaces(
        db,
        organization_id=principal.organization_id,
        current_workspace_id=scope.workspace_id,
        internal_workspace_id=request.app.state.settings.web_login_workspace_id,
        user_id=principal.user_id,
    )
    await apply_tenant_scope(db, scope)
    return spaces


async def _page(
    request: Request,
    db: AsyncSession,
    scope: TenantScope,
    principal: AuthenticatedPrincipal,
    *,
    title: str,
    template: str,
    settings_active: str = "agents",
    status_code: int = 200,
    embedded: bool = False,
    **context: object,
) -> HTMLResponse:
    html = _page_shell(
        title,
        embedded=embedded,
        active_nav="settings",
        settings_active=settings_active,
        csrf_token=_csrf_token_for_principal(request, principal, tenant_scope=scope),
        profile=await get_account_profile_view(db, scope),
        content_template=f"cabinet/pages/{template}",
        **context,
    )
    return cabinet_html_response(html, status_code=status_code)


def _providers_for_request(request: Request) -> tuple[str, tuple[AgentProviderCard, ...]]:
    settings = request.app.state.settings
    base = str(settings.public_base_url).rstrip("/")
    server_url = f"{base}/mcp"
    providers = build_agent_providers(
        server_url,
        claude_directory_url=str(settings.agent_access_claude_directory_url)
        if settings.agent_access_claude_directory_url
        else None,
        chatgpt_directory_url=str(settings.agent_access_chatgpt_directory_url)
        if settings.agent_access_chatgpt_directory_url
        else None,
        plugin_repo_url=str(settings.agent_access_plugin_repo_url),
    )
    return server_url, providers


def _connection_group_key(
    row: AgentConnection, providers: tuple[AgentProviderCard, ...]
) -> tuple[UUID, str, str | None]:
    provider_id = match_connection_provider_id(
        client_name=row.client_name,
        verified_host=row.verified_host,
        providers=providers,
    )
    if provider_id is not None:
        return (row.workspace_id, f"provider:{provider_id}", provider_id)
    return (row.workspace_id, f"custom:{row.client_name}:{row.verified_host or ''}", None)


async def _connection_views(
    request: Request,
    db: AsyncSession,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    *,
    embedded: bool,
    providers: tuple[AgentProviderCard, ...],
) -> list[dict[str, object]]:
    spaces = await _spaces(request, db, tenant_scope, principal)
    names = {space.id: space.name for space in spaces}
    provider_by_id = {p.id: p for p in providers}
    # Row security shows the user's own connections from every workspace.
    rows = list(
        await db.scalars(
            select(AgentConnection)
            .where(AgentConnection.user_id == principal.user_id, AgentConnection.revoked_at.is_(None))
            .order_by(AgentConnection.created_at.desc(), AgentConnection.id)
        )
    )
    base_path = "/desktop/settings/agents" if embedded else "/settings/agents"
    grouped: dict[tuple[UUID, str], tuple[str | None, list[AgentConnection]]] = {}
    for row in rows:
        ws_id, group_token, provider_id = _connection_group_key(row, providers)
        key = (ws_id, group_token)
        if key not in grouped:
            grouped[key] = (provider_id, [row])
        else:
            grouped[key][1].append(row)

    views: list[dict[str, object]] = []
    for (_, _), (provider_id, group_rows) in grouped.items():
        primary = group_rows[0]
        latest_used_at = max(
            (r.last_used_at for r in group_rows if r.last_used_at is not None),
            default=None,
        )
        matched_card = provider_by_id.get(provider_id) if provider_id else None
        display_name = matched_card.name if matched_card is not None else primary.client_name
        verified_host = next((r.verified_host for r in group_rows if r.verified_host), None)
        views.append(
            {
                "id": str(primary.id),
                "revoke_action": f"{base_path}/{primary.id}/revoke",
                "name": display_name,
                "verified_host": verified_host,
                "verified_label": known_verified_host_label(verified_host),
                "provider_id": provider_id,
                "device_count": len(group_rows),
                "workspace": names.get(
                    primary.workspace_id,
                    t("Пространство без доступа", "Workspace without access"),
                ),
                "created": format_user_datetime(primary.created_at, date_only=True),
                "last_used": format_user_datetime(latest_used_at) if latest_used_at else None,
            }
        )
    return views


@router.get("/connect-agent", response_class=HTMLResponse, include_in_schema=False)
async def consent_page(
    request: Request,
    request_id: UUID = ConsentRequestQuery,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> HTMLResponse:
    _require_site_session(request, principal)
    pending = await request.app.state.agent_oauth.pending_request(request_id)
    if pending is None:
        return await _page(
            request,
            db,
            tenant_scope,
            principal,
            title=t("Подключение агента", "Connect agent"),
            template="agent_connect_content.html",
            status_code=410,
            pending=None,
        )
    if not has_recent_interactive_web_session(request, principal):
        return RedirectResponse(
            f"/login?{urlencode({'next': f'/connect-agent?request={request_id}'})}",
            status_code=303,
            headers={"Cache-Control": "no-store"},
        )
    _, providers = _providers_for_request(request)
    matched_provider_id = match_connection_provider_id(
        client_name=pending.client_name,
        verified_host=pending.verified_host,
        providers=providers,
    )
    spaces = await _spaces(request, db, tenant_scope, principal)
    destination, is_local_destination = _destination_info(pending.row.redirect_uri)
    return await _page(
        request,
        db,
        tenant_scope,
        principal,
        title=t("Подключение агента", "Connect agent"),
        template="agent_connect_content.html",
        pending=pending.row,
        client_name=pending.client_name,
        matched_provider_id=matched_provider_id,
        verified_host=pending.verified_host,
        verified_label=known_verified_host_label(pending.verified_host),
        destination=destination,
        is_local_destination=is_local_destination,
        spaces=spaces,
    )


@router.post(
    "/connect-agent",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
    response_model=None,
)
async def consent_decision(
    request: Request,
    request_id: UUID = ConsentRequestForm,
    decision: str = DecisionForm,
    workspace_id: UUID | None = WorkspaceForm,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> RedirectResponse | HTMLResponse:
    _require_site_session(request, principal)
    owner = None
    if decision == "allow":
        if not has_recent_interactive_web_session(request, principal):
            raise ProblemDetail(
                status=403,
                code="reauth_required",
                title=t("Подтвердите вход заново", "Please sign in again"),
            )
        spaces = await _spaces(request, db, tenant_scope, principal)
        if workspace_id not in {space.id for space in spaces}:
            raise ProblemDetail(
                status=403,
                code="workspace_scope_denied",
                title=t("Нет доступа к пространству", "No access to workspace"),
            )
        owner = Owner(principal.organization_id, workspace_id, principal.user_id)
    destination = await request.app.state.agent_oauth.decide(request_id, owner)
    if destination is None:
        return await _page(
            request,
            db,
            tenant_scope,
            principal,
            title=t("Подключение агента", "Connect agent"),
            template="agent_connect_content.html",
            status_code=410,
            pending=None,
        )
    return RedirectResponse(destination, status_code=303, headers={"Cache-Control": "no-store"})


@router.get("/settings/agents", response_class=HTMLResponse, include_in_schema=False)
async def agents_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> HTMLResponse:
    return await render_agents_page(request, db, tenant_scope, principal, embedded=False)


@router.get("/desktop/settings/agents", response_class=HTMLResponse, include_in_schema=False)
async def desktop_agents_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> HTMLResponse:
    return await render_agents_page(request, db, tenant_scope, principal, embedded=True)


async def _render_agents_status(
    request: Request,
    db: AsyncSession,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    *,
    embedded: bool,
) -> JSONResponse:
    _require_site_session(request, principal)
    _, providers = _providers_for_request(request)
    connections = await _connection_views(
        request, db, tenant_scope, principal, embedded=embedded, providers=providers
    )
    return JSONResponse(
        {"connections": connections},
        headers={"Cache-Control": "no-store"},
    )


@router.get("/settings/agents/status", include_in_schema=False)
async def agents_status(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> JSONResponse:
    return await _render_agents_status(request, db, tenant_scope, principal, embedded=False)


@router.get("/desktop/settings/agents/status", include_in_schema=False)
async def desktop_agents_status(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> JSONResponse:
    return await _render_agents_status(request, db, tenant_scope, principal, embedded=True)


async def render_agents_page(
    request: Request,
    db: AsyncSession,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    *,
    embedded: bool,
) -> HTMLResponse:
    server_url, providers = _providers_for_request(request)
    connections = await _connection_views(
        request, db, tenant_scope, principal, embedded=embedded, providers=providers
    )
    connected_by_provider: dict[str, list[dict[str, object]]] = {}
    for item in connections:
        pid = item.get("provider_id")
        if isinstance(pid, str):
            connected_by_provider.setdefault(pid, []).append(item)
    base_path = "/desktop/settings/agents" if embedded else "/settings/agents"
    return await _page(
        request,
        db,
        tenant_scope,
        principal,
        title=t("ИИ-агенты", "AI Agents"),
        template="settings_agents_content.html",
        settings_active="agents",
        embedded=embedded,
        providers=providers,
        connections=connections,
        connected_by_provider=connected_by_provider,
        server_url=server_url,
        status_href=f"{base_path}/status",
        help_href="/help/mcp",
        revoked=request.query_params.get("result") == "revoked",
    )


@router.post(
    "/settings/agents/{connection_id}/revoke",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def revoke_agent(
    request: Request,
    connection_id: UUID,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> RedirectResponse:
    await _revoke(request, db, principal, connection_id)
    return RedirectResponse("/settings/agents?result=revoked", status_code=303)


@router.post(
    "/desktop/settings/agents/{connection_id}/revoke",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def revoke_desktop_agent(
    request: Request,
    connection_id: UUID,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> RedirectResponse:
    await _revoke(request, db, principal, connection_id)
    return RedirectResponse("/desktop/settings/agents?result=revoked", status_code=303)


async def _revoke(
    request: Request,
    db: AsyncSession,
    principal: AuthenticatedPrincipal,
    connection_id: UUID,
) -> None:
    _require_site_session(request, principal)
    target = await db.scalar(
        select(AgentConnection).where(
            AgentConnection.id == connection_id,
            AgentConnection.user_id == principal.user_id,
            AgentConnection.revoked_at.is_(None),
        )
    )
    if target is None:
        raise ProblemDetail(
            status=404,
            code="agent_connection_not_found",
            title=t("Нет подключения", "Connection not found"),
        )
    _, providers = _providers_for_request(request)
    target_key = _connection_group_key(target, providers)[:2]
    sibling_rows = list(
        await db.scalars(
            select(AgentConnection).where(
                AgentConnection.user_id == principal.user_id,
                AgentConnection.workspace_id == target.workspace_id,
                AgentConnection.revoked_at.is_(None),
            )
        )
    )
    revoke_ids = [
        row.id
        for row in sibling_rows
        if _connection_group_key(row, providers)[:2] == target_key
    ] or [target.id]
    await db.execute(
        update(AgentConnection)
        .where(
            AgentConnection.id.in_(revoke_ids),
            AgentConnection.user_id == principal.user_id,
            AgentConnection.workspace_id == target.workspace_id,
            AgentConnection.revoked_at.is_(None),
        )
        .values(revoked_at=func.now(), revoke_reason="user")
    )
    await db.commit()
