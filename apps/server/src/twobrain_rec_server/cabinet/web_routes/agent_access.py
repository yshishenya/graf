"""The consent screen and the list of connected AI agents (F308).

Registered only while agent access is switched on (agent_access/app.py).
"""

from __future__ import annotations

from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from twobrain_rec_server.agent_access.oauth import LOOPBACK_HOSTS, Owner
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.auth.dependencies import AUTH_SESSION_COOKIE_NAME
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

router = APIRouter(tags=["cabinet-web"])
ConsentRequestQuery = Query(alias="request")
ConsentRequestForm = Form(alias="request")
DecisionForm = Form()
WorkspaceForm = Form(default=None)
ConnectionIdForm = Form()


def _require_site_session(request: Request, principal: AuthenticatedPrincipal) -> None:
    """Access is granted or withdrawn only by the person in their own browser session."""
    if (
        not principal.auth_via_session
        or AUTH_SESSION_COOKIE_NAME not in request.cookies
        or request.headers.get("authorization")
        or request.headers.get("x-auth-session")
    ):
        raise ProblemDetail(
            status=403, code="agent_consent_session_required", title="Войдите в GRAF в браузере"
        )


def _destination(redirect_uri: str) -> str:
    """Where the program waits for the answer; non-Latin domains stay visibly encoded."""
    host = urlsplit(redirect_uri).hostname or ""
    if host in LOOPBACK_HOSTS:
        return "этот компьютер"
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return ascii(host)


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
    status_code: int = 200,
    embedded: bool = False,
    **context: object,
) -> HTMLResponse:
    html = _page_shell(
        title,
        embedded=embedded,
        active_nav="settings",
        settings_active="account",
        csrf_token=_csrf_token_for_principal(request, principal, tenant_scope=scope),
        profile=await get_account_profile_view(db, scope),
        content_template=f"cabinet/pages/{template}",
        **context,
    )
    return cabinet_html_response(html, status_code=status_code)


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
            request, db, tenant_scope, principal,
            title="Подключение агента", template="agent_connect_content.html",
            status_code=410, pending=None,
        )  # fmt: skip
    row, client_name = pending
    spaces = await _spaces(request, db, tenant_scope, principal)
    return await _page(
        request, db, tenant_scope, principal,
        title="Подключение агента", template="agent_connect_content.html",
        pending=row,
        client_name=client_name,
        destination=_destination(row.redirect_uri),
        spaces=spaces,
    )  # fmt: skip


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
        spaces = await _spaces(request, db, tenant_scope, principal)
        if workspace_id not in {space.id for space in spaces}:
            raise ProblemDetail(
                status=403, code="workspace_scope_denied", title="Нет доступа к пространству"
            )
        owner = Owner(principal.organization_id, workspace_id, principal.user_id)
    destination = await request.app.state.agent_oauth.decide(request_id, owner)
    if destination is None:
        return await _page(
            request, db, tenant_scope, principal,
            title="Подключение агента", template="agent_connect_content.html",
            status_code=410, pending=None,
        )  # fmt: skip
    return RedirectResponse(destination, status_code=303, headers={"Cache-Control": "no-store"})


# The app window reuses the account address: released Mac apps block new settings addresses.
DESKTOP_AGENTS_HREF = "/desktop/settings/account?section=agents"


@router.get("/settings/agents", response_class=HTMLResponse, include_in_schema=False)
async def agents_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> HTMLResponse:
    return await render_agents_page(request, db, tenant_scope, principal, embedded=False)


async def render_agents_page(
    request: Request,
    db: AsyncSession,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    *,
    embedded: bool,
) -> HTMLResponse:
    spaces = await _spaces(request, db, tenant_scope, principal)
    names = {space.id: space.name for space in spaces}
    # Row security shows the user's own connections from every workspace.
    rows = await db.scalars(
        select(AgentConnection)
        .where(AgentConnection.user_id == principal.user_id, AgentConnection.revoked_at.is_(None))
        .order_by(AgentConnection.created_at.desc(), AgentConnection.id)
    )
    connections = [
        {
            "id": row.id,
            "revoke_action": DESKTOP_AGENTS_HREF
            if embedded
            else f"/settings/agents/{row.id}/revoke",
            "name": row.client_name,
            "workspace": names.get(row.workspace_id, "Пространство без доступа"),
            "created": format_user_datetime(row.created_at, date_only=True),
            "last_used": format_user_datetime(row.last_used_at) if row.last_used_at else None,
        }
        for row in rows
    ]
    base = str(request.app.state.settings.public_base_url).rstrip("/")
    return await _page(
        request, db, tenant_scope, principal,
        title="ИИ-агенты", template="settings_agents_content.html",
        embedded=embedded,
        connections=connections,
        server_url=f"{base}/mcp",
        revoked=request.query_params.get("result") == "revoked",
    )  # fmt: skip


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
    "/desktop/settings/account",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def revoke_agent_from_app(
    request: Request,
    connection_id: UUID = ConnectionIdForm,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession = WebDbDependency,
) -> RedirectResponse:
    await _revoke(request, db, principal, connection_id)
    return RedirectResponse(f"{DESKTOP_AGENTS_HREF}&result=revoked", status_code=303)


async def _revoke(
    request: Request,
    db: AsyncSession,
    principal: AuthenticatedPrincipal,
    connection_id: UUID,
) -> None:
    _require_site_session(request, principal)
    result = await db.execute(
        update(AgentConnection)
        .where(
            AgentConnection.id == connection_id,
            AgentConnection.user_id == principal.user_id,
            AgentConnection.revoked_at.is_(None),
        )
        .values(revoked_at=func.now(), revoke_reason="user")
    )
    if result.rowcount != 1:
        raise ProblemDetail(status=404, code="agent_connection_not_found", title="Нет подключения")
    await db.commit()
