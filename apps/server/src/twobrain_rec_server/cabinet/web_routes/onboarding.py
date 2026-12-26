from __future__ import annotations

import re

from fastapi import APIRouter, Form, Header, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.cabinet.onboarding import (
    build_demo_meeting_payload,
    build_demo_meeting_wav_bytes,
    read_onboarding_ui_state,
    write_onboarding_ui_state,
)
from twobrain_rec_server.cabinet.queries import get_account_profile_view
from twobrain_rec_server.cabinet.rendering import render_demo_meeting_page
from twobrain_rec_server.cabinet.templates import cabinet_html_response
from twobrain_rec_server.cabinet.web_routes.support import (
    PrincipalDependency,
    WebCSRFDependency,
    WebDbDependency,
    WebTenantDependency,
    _csrf_token_for_principal,
)
from twobrain_rec_server.product_analytics.browser_context import (
    build_request_browser_provider_context,
)

router = APIRouter(tags=["cabinet-web"])

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


async def _render_demo_response(
    request: Request,
    *,
    embedded: bool,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    db,
) -> HTMLResponse:
    profile = await get_account_profile_view(db, tenant_scope) if db is not None else None
    demo = build_demo_meeting_payload(embedded=embedded)
    html = render_demo_meeting_page(
        demo,
        embedded=embedded,
        csrf_token=_csrf_token_for_principal(request, principal, tenant_scope=tenant_scope),
        profile=profile,
        product_analytics_provider=build_request_browser_provider_context(
            request,
            "meeting_result_detail",
            principal=principal,
            tenant_scope=tenant_scope,
            device_class="desktop_webview" if embedded else "web_browser",
        ),
    )
    response = cabinet_html_response(html)
    current = read_onboarding_ui_state(request, user_id=principal.user_id)
    if not current.demo_opened:
        write_onboarding_ui_state(
            response,
            request,
            user_id=principal.user_id,
            state=current.with_updates(demo_opened=True),
        )
    return response


@router.get("/meetings/demo", response_class=HTMLResponse, include_in_schema=False)
async def browser_demo_meeting_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db=WebDbDependency,
) -> HTMLResponse:
    return await _render_demo_response(
        request,
        embedded=False,
        tenant_scope=tenant_scope,
        principal=principal,
        db=db,
    )


@router.get("/desktop/meetings/demo", response_class=HTMLResponse, include_in_schema=False)
async def desktop_demo_meeting_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db=WebDbDependency,
) -> HTMLResponse:
    return await _render_demo_response(
        request,
        embedded=True,
        tenant_scope=tenant_scope,
        principal=principal,
        db=db,
    )


@router.get("/onboarding/demo-audio.wav", include_in_schema=False)
async def onboarding_demo_audio(
    range_header: str | None = Header(default=None, alias="Range"),
    _tenant_scope: TenantScope = WebTenantDependency,
    _principal: AuthenticatedPrincipal = PrincipalDependency,
) -> Response:
    audio = build_demo_meeting_wav_bytes()
    total = len(audio)
    base_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=3600",
    }
    if range_header:
        match = _RANGE_RE.match(range_header.strip())
        if match:
            start_s, end_s = match.groups()
            start = int(start_s) if start_s else 0
            end = int(end_s) if end_s else total - 1
            if 0 <= start <= end < total:
                chunk = audio[start : end + 1]
                return Response(
                    content=chunk,
                    status_code=206,
                    media_type="audio/wav",
                    headers={
                        **base_headers,
                        "Content-Range": f"bytes {start}-{end}/{total}",
                        "Content-Length": str(len(chunk)),
                    },
                )
    return Response(
        content=audio,
        status_code=200,
        media_type="audio/wav",
        headers={**base_headers, "Content-Length": str(total)},
    )


async def _handle_onboarding_state_update(
    request: Request,
    *,
    embedded: bool,
    action: str,
    principal: AuthenticatedPrincipal,
) -> Response:
    current = read_onboarding_ui_state(request, user_id=principal.user_id)
    updated = current
    if action == "dismiss_demo":
        updated = current.with_updates(demo_dismissed=True, demo_opened=True)
    elif action == "restore_demo":
        updated = current.with_updates(demo_dismissed=False)
    elif action == "mark_demo_opened":
        updated = current.with_updates(demo_opened=True)
    elif action == "dismiss_checklist":
        updated = current.with_updates(checklist_dismissed=True)
    elif action == "dismiss_first_result_hint":
        updated = current.with_updates(first_result_hint_dismissed=True)

    wants_json = "application/json" in (request.headers.get("accept") or "").lower()
    if wants_json:
        response: Response = JSONResponse({"ok": True, "state": updated.as_dict()})
    else:
        target = "/desktop/meetings" if embedded else "/meetings"
        response = RedirectResponse(target, status_code=303)
    write_onboarding_ui_state(response, request, user_id=principal.user_id, state=updated)
    return response


@router.post("/onboarding/state", include_in_schema=False)
async def browser_update_onboarding_state(
    request: Request,
    action: str = Form(min_length=2, max_length=48),
    _csrf: None = WebCSRFDependency,
    _tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
) -> Response:
    return await _handle_onboarding_state_update(
        request,
        embedded=False,
        action=action.strip(),
        principal=principal,
    )


@router.post("/desktop/onboarding/state", include_in_schema=False)
async def desktop_update_onboarding_state(
    request: Request,
    action: str = Form(min_length=2, max_length=48),
    _csrf: None = WebCSRFDependency,
    _tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
) -> Response:
    return await _handle_onboarding_state_update(
        request,
        embedded=True,
        action=action.strip(),
        principal=principal,
    )
