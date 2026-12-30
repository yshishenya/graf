from __future__ import annotations

import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.auth.dependencies import (
    auth_session_cookie_name,
    auth_session_cookie_secure,
)
from twobrain_rec_server.auth.desktop_browser_auth import (
    ALLOWED_DESKTOP_OAUTH_PROVIDERS,
    ALLOWED_DESKTOP_VK_AUTH_PROVIDERS,
    DESKTOP_AUTH_HANDOFF_PROVIDER,
    DESKTOP_AUTH_HANDOFF_TTL_SECONDS,
    DESKTOP_AUTH_MANUAL_PROVIDER,
    DesktopAuthGrant,
    compute_pkce_s256_challenge,
    decode_desktop_redirect_meta,
    decode_manual_reference,
    derive_manual_lookup_nonce,
    encode_desktop_redirect_meta,
    encode_manual_reference,
    format_manual_code,
    generate_manual_code,
    normalize_desktop_scheme,
    normalize_manual_code,
    open_desktop_auth_grant,
    seal_desktop_auth_grant,
    validate_pkce_challenge,
    validate_pkce_verifier,
    verify_pkce_s256,
)
from twobrain_rec_server.auth.rate_limit import enforce_auth_rate_limits
from twobrain_rec_server.auth.redirects import safe_first_party_path
from twobrain_rec_server.auth.sessions import (
    _as_aware_utc,
    create_login_device,
    fingerprint_identity,
    issue_auth_session,
    issue_callback_nonce,
)
from twobrain_rec_server.cabinet.templates import render_template, trusted_component_html
from twobrain_rec_server.cabinet.web_routes.auth import LoginDbDependency
from twobrain_rec_server.cabinet.web_routes.support import (
    PrincipalDependency,
    WebDbDependency,
    WebTenantDependency,
)
from twobrain_rec_server.calendar.owner_content import owner_content_key_from_settings
from twobrain_rec_server.db.models import (
    AuthCallbackState,
    AuthSession,
    AuthSessionDeviceBinding,
    ExternalIdentity,
    UserIdentity,
    Workspace,
    WorkspaceMembership,
)
from twobrain_rec_server.db.tenant_context import (
    AuthCallbackLookupContext,
    TenantDatabaseContext,
    WorkspaceAuthContext,
    apply_tenant_context,
)
from twobrain_rec_server.i18n import t

router = APIRouter(tags=["cabinet-web"])

DESKTOP_AUTH_BIND_COOKIE_NAME = "graf_desktop_auth_bind"
DESKTOP_AUTH_BIND_TTL_SECONDS = 600

_NO_STORE_HEADERS = {
    "Cache-Control": "no-store, max-age=0",
    "Pragma": "no-cache",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


class DesktopAuthExchangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, max_length=128)
    manual_code: str | None = Field(default=None, max_length=16)
    code_verifier: str = Field(min_length=43, max_length=128)


def _safe_desktop_next(value: str | None) -> str:
    candidate = safe_first_party_path(value)
    if candidate and candidate.startswith("/desktop/"):
        return candidate
    return "/desktop/meetings"


def _desktop_auth_key(request: Request) -> bytes | None:
    return owner_content_key_from_settings(request.app.state.settings)


def _request_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _challenge_binding_token(key: bytes, challenge: str) -> str:
    return hmac.new(key, f"desktop-auth-bind:v1:{challenge}".encode("ascii"), hashlib.sha256).hexdigest()


def _desktop_exchange_device_metadata(user_agent: str | None) -> tuple[str, str] | None:
    """Определяет платформу и версию настольного клиента GRAF по User-Agent при обмене кода."""
    agent = (user_agent or "")[:2048]
    desktop = re.search(
        r"(?:^|\s)GRAFDesktop/(unknown|[0-9]+(?:\.[0-9]+){1,4})(?=\s|$)",
        agent,
    )
    if desktop and len(desktop[1]) <= 40:
        platform = "windows" if "Windows" in agent else "macos"
        return platform, desktop[1]
    # На macOS URLSession.shared отправляет User-Agent вида:
    # GRAF/<ver> CFNetwork/... Darwin/... или GRAF%20Dev/0.0.0-dev CFNetwork/...
    macos_native = re.search(
        r"(?:^|\s)GRAF(?:%20Dev|\sDev)?/([0-9]+(?:\.[0-9]+){1,3}(?:-[A-Za-z0-9.]+)?)(?=\s|$)",
        agent,
    )
    if macos_native and any(tok in agent for tok in ("CFNetwork", "Darwin", "Macintosh", "Mac OS X")):
        version = macos_native[1] if len(macos_native[1]) <= 40 else "unknown"
        return "macos", version
    # На Windows WinHTTP отправляет GRAF/Feature200 или GRAF/<ver> с Windows.
    if "GRAF/Feature200" in agent or ("GRAF/" in agent and "Windows" in agent):
        win_ver = re.search(r"(?:^|\s)GRAF/([0-9]+(?:\.[0-9]+){1,3})(?=\s|$)", agent)
        version = win_ver[1] if (win_ver and len(win_ver[1]) <= 40) else "unknown"
        return "windows", version
    return None


@router.get("/desktop/auth/start", include_in_schema=False)
async def desktop_browser_auth_start(
    request: Request,
    provider: str = Query(min_length=2, max_length=32),
    challenge: str = Query(min_length=43, max_length=128),
    scheme: str = Query(default="grafrec", max_length=32),
    next_path: str = Query(default="/desktop/meetings", alias="next", max_length=256),
    auth_provider: str | None = Query(default=None, max_length=32),
) -> RedirectResponse:
    """Точка входа из десктоп-приложения в системный браузер для OAuth."""
    normalized_provider = provider.strip().lower()
    valid_challenge = validate_pkce_challenge(challenge)
    valid_scheme = normalize_desktop_scheme(scheme)
    safe_next = _safe_desktop_next(next_path)
    key = _desktop_auth_key(request)
    if (
        key is None
        or normalized_provider not in ALLOWED_DESKTOP_OAUTH_PROVIDERS
        or valid_challenge is None
        or valid_scheme is None
    ):
        return RedirectResponse(
            "/login?error=callback_state_invalid",
            status_code=303,
            headers=_NO_STORE_HEADERS,
        )
    complete_query: dict[str, str] = {
        "challenge": valid_challenge,
        "scheme": valid_scheme,
        "next": safe_next,
    }
    complete_path = f"/desktop/auth/complete?{urlencode(complete_query)}"
    start_query: dict[str, str] = {"next": complete_path}
    if (
        normalized_provider == "vk"
        and auth_provider
        and auth_provider.strip().lower() in ALLOWED_DESKTOP_VK_AUTH_PROVIDERS
    ):
        start_query["auth_provider"] = auth_provider.strip().lower()
    response = RedirectResponse(
        f"/login/{normalized_provider}/start?{urlencode(start_query)}",
        status_code=303,
        headers=_NO_STORE_HEADERS,
    )
    response.set_cookie(
        key=DESKTOP_AUTH_BIND_COOKIE_NAME,
        value=_challenge_binding_token(key, valid_challenge),
        max_age=DESKTOP_AUTH_BIND_TTL_SECONDS,
        httponly=True,
        secure=auth_session_cookie_secure(request),
        samesite="lax",
        path="/desktop/auth",
    )
    return response


@router.get("/desktop/auth/complete", response_class=HTMLResponse, include_in_schema=False)
async def desktop_browser_auth_complete(
    request: Request,
    challenge: str = Query(min_length=43, max_length=128),
    scheme: str = Query(default="grafrec", max_length=32),
    next_path: str = Query(default="/desktop/meetings", alias="next", max_length=256),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    """Завершение входа в системном браузере: выдаёт ссылку grafrec://auth и 6-значный код."""
    valid_challenge = validate_pkce_challenge(challenge)
    valid_scheme = normalize_desktop_scheme(scheme)
    safe_next = _safe_desktop_next(next_path)
    key = _desktop_auth_key(request)
    if (
        db is None
        or key is None
        or valid_challenge is None
        or valid_scheme is None
        or not principal.auth_via_session
        or principal.session_id is None
    ):
        raise ProblemDetail(
            status=400,
            code="desktop_auth_handoff_unavailable",
            title=t(
                "Не удалось завершить передачу входа в приложение",
                "Could not complete sign-in handoff to the app",
            ),
        )
    # Защита от login-fixation по чужой ссылке: завершить передачу можно только
    # в том же браузере, который начал вход через /desktop/auth/start.
    bind_cookie = request.cookies.get(DESKTOP_AUTH_BIND_COOKIE_NAME, "")
    expected_bind = _challenge_binding_token(key, valid_challenge)
    if not bind_cookie or not hmac.compare_digest(bind_cookie, expected_bind):
        raise ProblemDetail(
            status=400,
            code="desktop_auth_binding_invalid",
            title=t(
                "Сеанс передачи входа устарел. Начните вход из приложения GRAF заново.",
                "Sign-in handoff session expired. Please start signing in from the GRAF app again.",
            ),
        )

    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=tenant_scope.workspace_id,
            organization_id=tenant_scope.organization_id,
            user_id=principal.user_id,
            context_kind="auth_bootstrap",
        ),
    )
    source_session = await db.get(AuthSession, principal.session_id)
    if (
        source_session is None
        or source_session.status != "active"
        or source_session.user_id != principal.user_id
    ):
        raise ProblemDetail(
            status=401,
            code="auth_session_invalid",
            title=t("Сессия входа недействительна", "Sign-in session is invalid"),
        )
    real_provider = (source_session.provider or "browser").strip().lower()

    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=DESKTOP_AUTH_HANDOFF_TTL_SECONDS)
    exchange_code = issue_callback_nonce()
    manual_code = generate_manual_code()
    manual_nonce = derive_manual_lookup_nonce(valid_challenge, manual_code)
    sealed_grant = seal_desktop_auth_grant(
        DesktopAuthGrant(
            user_id=principal.user_id,
            workspace_id=tenant_scope.workspace_id,
            organization_id=tenant_scope.organization_id,
            provider=real_provider,
        ),
        key=key,
    )
    db.add(
        AuthCallbackState(
            provider=DESKTOP_AUTH_HANDOFF_PROVIDER,
            state_nonce=exchange_code,
            workspace_id=tenant_scope.workspace_id,
            requested_redirect=encode_desktop_redirect_meta(safe_next, valid_challenge),
            expected_state=sealed_grant,
            expires_at=expires_at,
            result="pending",
        )
    )
    db.add(
        AuthCallbackState(
            provider=DESKTOP_AUTH_MANUAL_PROVIDER,
            state_nonce=manual_nonce,
            workspace_id=tenant_scope.workspace_id,
            requested_redirect=safe_next,
            expected_state=encode_manual_reference(exchange_code),
            expires_at=expires_at,
            result="pending",
        )
    )
    await db.commit()
    deep_link = f"{valid_scheme}://auth?{urlencode({'code': exchange_code})}"
    content = render_template(
        "cabinet/auth/desktop_auth_complete.html",
        deep_link=deep_link,
        manual_code=manual_code,
        manual_code_formatted=format_manual_code(manual_code),
        ttl_minutes=max(1, DESKTOP_AUTH_HANDOFF_TTL_SECONDS // 60),
    )
    html = render_template(
        "cabinet/base.html",
        title=t("Вход выполнен — GRAF", "Signed in — GRAF"),
        surface_mode="auth",
        csrf_token=None,
        product_analytics_provider=None,
        public_analytics=None,
        content=trusted_component_html(content, source="auth.desktop_complete"),
    )
    response = HTMLResponse(html, headers=_NO_STORE_HEADERS)
    response.delete_cookie(key=DESKTOP_AUTH_BIND_COOKIE_NAME, path="/desktop/auth")
    return response


@router.post("/desktop/auth/exchange", include_in_schema=False)
async def desktop_browser_auth_exchange(
    request: Request,
    payload: DesktopAuthExchangeRequest,
    db: AsyncSession | None = LoginDbDependency,
) -> JSONResponse:
    """Обмен одноразового кода (из grafrec:// или 6-значного) + PKCE на сессию десктоп-приложения."""
    key = _desktop_auth_key(request)
    verifier = validate_pkce_verifier(payload.code_verifier)
    if db is None or key is None or verifier is None:
        return JSONResponse(
            {"ok": False, "error": "desktop_auth_invalid"},
            status_code=400,
            headers=_NO_STORE_HEADERS,
        )
    challenge = compute_pkce_s256_challenge(verifier)
    workspace_for_limit = request.app.state.settings.web_login_workspace_id
    if workspace_for_limit is not None:
        retry_after = await enforce_auth_rate_limits(
            db,
            workspace_id=workspace_for_limit,
            scopes=(
                ("desktop_auth_exchange_ip", _request_ip(request)),
                ("desktop_auth_exchange_challenge", challenge),
            ),
            sessionmaker=getattr(request.app.state, "db_sessionmaker", None),
            scope_secret=request.app.state.settings.share_identity_hash_secret,
        )
        if retry_after is not None:
            return JSONResponse(
                {"ok": False, "error": "auth_rate_limited"},
                status_code=429,
                headers={**_NO_STORE_HEADERS, "Retry-After": str(retry_after)},
            )
    now = datetime.now(UTC)
    manual_state: AuthCallbackState | None = None
    manual_nonce_used: str | None = None
    exchange_code = (payload.code or "").strip()
    if not exchange_code:
        normalized_manual = normalize_manual_code(payload.manual_code)
        if normalized_manual is None:
            return JSONResponse(
                {"ok": False, "error": "desktop_auth_code_invalid"},
                status_code=400,
                headers=_NO_STORE_HEADERS,
            )
        manual_nonce_used = derive_manual_lookup_nonce(challenge, normalized_manual)
        await apply_tenant_context(db, AuthCallbackLookupContext(state_nonce=manual_nonce_used))
        manual_state = await db.scalar(
            select(AuthCallbackState)
            .where(
                AuthCallbackState.provider == DESKTOP_AUTH_MANUAL_PROVIDER,
                AuthCallbackState.state_nonce == manual_nonce_used,
            )
            .with_for_update()
        )
        if manual_state is None or manual_state.result != "pending":
            return JSONResponse(
                {"ok": False, "error": "desktop_auth_code_invalid"},
                status_code=400,
                headers=_NO_STORE_HEADERS,
            )
        if _as_aware_utc(manual_state.expires_at) <= now:
            manual_state.used_at = now
            manual_state.result = "expired"
            manual_state.error_code = "auth_handoff_expired"
            await db.flush()
            await db.commit()
            return JSONResponse(
                {"ok": False, "error": "auth_handoff_expired"},
                status_code=400,
                headers=_NO_STORE_HEADERS,
            )
        referenced = decode_manual_reference(manual_state.expected_state)
        if referenced is None:
            return JSONResponse(
                {"ok": False, "error": "desktop_auth_code_invalid"},
                status_code=400,
                headers=_NO_STORE_HEADERS,
            )
        exchange_code = referenced

    await apply_tenant_context(db, AuthCallbackLookupContext(state_nonce=exchange_code))
    handoff_state = await db.scalar(
        select(AuthCallbackState)
        .where(
            AuthCallbackState.provider == DESKTOP_AUTH_HANDOFF_PROVIDER,
            AuthCallbackState.state_nonce == exchange_code,
        )
        .with_for_update()
    )
    if handoff_state is None or handoff_state.result != "pending":
        return JSONResponse(
            {"ok": False, "error": "desktop_auth_code_invalid"},
            status_code=400,
            headers=_NO_STORE_HEADERS,
        )
    if _as_aware_utc(handoff_state.expires_at) <= now:
        handoff_state.used_at = now
        handoff_state.result = "expired"
        handoff_state.error_code = "auth_handoff_expired"
        await db.flush()
        if manual_state is not None and manual_nonce_used is not None:
            await apply_tenant_context(db, AuthCallbackLookupContext(state_nonce=manual_nonce_used))
            manual_state.used_at = now
            manual_state.result = "expired"
            manual_state.error_code = "auth_handoff_expired"
            await db.flush()
        await db.commit()
        return JSONResponse(
            {"ok": False, "error": "auth_handoff_expired"},
            status_code=400,
            headers=_NO_STORE_HEADERS,
        )
    redirect_meta = decode_desktop_redirect_meta(handoff_state.requested_redirect)
    if redirect_meta is None or not verify_pkce_s256(verifier, redirect_meta.challenge):
        return JSONResponse(
            {"ok": False, "error": "desktop_auth_pkce_mismatch"},
            status_code=403,
            headers=_NO_STORE_HEADERS,
        )
    grant = open_desktop_auth_grant(handoff_state.expected_state, key=key)
    if grant is None:
        handoff_state.used_at = now
        handoff_state.result = "failed"
        handoff_state.error_code = "desktop_auth_invalid"
        await db.flush()
        await db.commit()
        return JSONResponse(
            {"ok": False, "error": "desktop_auth_invalid"},
            status_code=400,
            headers=_NO_STORE_HEADERS,
        )
    # Сохраняем каждую строку AuthCallbackState строго под её собственным
    # AuthCallbackLookupContext, чтобы forced RLS в PostgreSQL пропустил UPDATE.
    handoff_state.used_at = now
    handoff_state.result = "completed"
    await db.flush()
    if manual_state is not None and manual_nonce_used is not None:
        await apply_tenant_context(db, AuthCallbackLookupContext(state_nonce=manual_nonce_used))
        manual_state.used_at = now
        manual_state.result = "completed"
        await db.flush()

    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=grant.workspace_id,
            organization_id=grant.organization_id,
            user_id=grant.user_id,
            context_kind="auth_bootstrap",
        ),
    )
    user = await db.get(UserIdentity, grant.user_id)
    workspace = await db.get(Workspace, grant.workspace_id)
    membership = await db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == grant.workspace_id,
            WorkspaceMembership.user_id == grant.user_id,
            WorkspaceMembership.status == "active",
        )
    )
    if (
        user is None
        or user.status != "active"
        or workspace is None
        or workspace.organization_id != grant.organization_id
        or membership is None
    ):
        await db.commit()
        return JSONResponse(
            {"ok": False, "error": "auth_handoff_session_invalid"},
            status_code=403,
            headers=_NO_STORE_HEADERS,
        )

    # Строим claims_fingerprint строго по активному ExternalIdentity, чтобы
    # переключение пространств, привязка провайдеров и слияние аккаунтов работали
    # так же, как при обычном входе.
    claims_subject: str | None = None
    if grant.provider in {"email", "yandex", "vk"}:
        identity = await db.scalar(
            select(ExternalIdentity)
            .where(
                ExternalIdentity.user_id == user.id,
                ExternalIdentity.provider == grant.provider,
                ExternalIdentity.is_active.is_(True),
            )
            .order_by(ExternalIdentity.created_at.asc())
            .limit(1)
        )
        if identity is None or (identity.provider == "email" and not identity.is_verified):
            await db.commit()
            return JSONResponse(
                {"ok": False, "error": "auth_handoff_session_invalid"},
                status_code=403,
                headers=_NO_STORE_HEADERS,
            )
        claims_subject = (
            (identity.email or identity.provider_subject).strip().lower()
            if identity.provider == "email"
            else identity.provider_subject
        )
    else:
        claims_subject = str(user.id)

    settings = request.app.state.settings
    # Привязываем новую десктопную сессию к активному RegisteredDevice и доверенной
    # связке AuthSessionDeviceBinding под TenantDatabaseContext(context_kind="request"),
    # как в обычном OAuth-входе и входе по коду из почты — иначе forced RLS и проверка
    # get_web_owner_tenant_scope отклонят сессию с 401 auth_session_mismatched.
    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=workspace.organization_id,
            workspace_id=workspace.id,
            user_id=user.id,
            context_kind="request",
        ),
    )
    user_agent = request.headers.get("user-agent")
    device = await create_login_device(
        db,
        user_id=user.id,
        workspace_id=workspace.id,
        user_agent=user_agent,
        metadata=_desktop_exchange_device_metadata(user_agent),
        now=now,
    )
    issued = await issue_auth_session(
        db,
        user_id=user.id,
        workspace_id=workspace.id,
        device_id=device.id,
        provider=grant.provider,
        ttl_seconds=settings.auth_session_ttl_seconds,
        claims_fingerprint=fingerprint_identity(
            claims_subject,
            grant.provider,
            workspace.id,
        ),
        now=now,
    )
    db.add(
        AuthSessionDeviceBinding(
            auth_session_id=issued.id,
            registered_device_id=device.id,
            device_state="trusted",
            last_heartbeat_at=now,
        )
    )
    await db.flush()
    await db.commit()
    cookie_name = auth_session_cookie_name(request)
    response = JSONResponse(
        {
            "ok": True,
            "session_token": issued.token,
            "cookie_name": cookie_name,
            "cookie_secure": auth_session_cookie_secure(request),
            "expires_at": int(issued.expires_at.timestamp()),
            "next_path": _safe_desktop_next(redirect_meta.next_path),
        },
        headers=_NO_STORE_HEADERS,
    )
    response.set_cookie(
        key=cookie_name,
        value=issued.token,
        max_age=settings.auth_session_ttl_seconds,
        httponly=True,
        secure=auth_session_cookie_secure(request),
        samesite="lax",
        path="/",
    )
    return response
