from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request
from fastapi.responses import HTMLResponse
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.auth.account_merge import (
    AccountMergeError,
    create_merge_intent,
)
from twobrain_rec_server.auth.audit import write_auth_audit_event
from twobrain_rec_server.auth.context import AuthenticatedPrincipal
from twobrain_rec_server.auth.dependencies import (
    auth_session_cookie_name,
    auth_session_cookie_secure,
)
from twobrain_rec_server.auth.rate_limit import auth_rate_limit_attempt_count
from twobrain_rec_server.auth.redirects import safe_billing_return_path
from twobrain_rec_server.auth.session_epoch import rotate_browser_session_epoch
from twobrain_rec_server.auth.sessions import (
    callback_expiry,
    create_login_device,
    fingerprint_identity,
    issue_auth_session,
)
from twobrain_rec_server.auth.workspace_onboarding import ensure_personal_workspace
from twobrain_rec_server.billing.referral_binding import bind_referral_attribution
from twobrain_rec_server.cabinet.auth_rendering import (
    _safe_browser_next_path,
    email_code_ttl_seconds,
    render_email_code_page,
)
from twobrain_rec_server.db.models import (
    AuthCallbackState,
    AuthSessionDeviceBinding,
    ExternalIdentity,
    RegisteredDevice,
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
from twobrain_rec_server.domain.languages import current_ui_locale, current_ui_locale_mode
from twobrain_rec_server.product_analytics.browser_context import (
    build_request_browser_provider_context,
)

EMAIL_LOGIN_PROVIDER = "email"
EMAIL_SIGNUP_PROVIDER = "email_signup"
EMAIL_LINK_PROVIDER = "email_link"
_EMAIL_AUTH_DIGEST_DOMAIN = "graf.email-auth-code.v1"
_EMAIL_AUTH_COOKIE_DOMAIN = "graf.email-auth-browser-cookie.v1"


class _AmbiguousEmailIdentityError(RuntimeError):
    pass


class EmailCodeRetryResponse(HTMLResponse):
    """Recoverable code error that must retain the browser binding cookie."""


@dataclass(frozen=True, slots=True)
class EmailLoginCompletion:
    organization_id: UUID
    workspace_id: UUID
    user_id: UUID
    auth_session_id: UUID
    token: str
    expires_at: datetime
    requested_redirect: str | None
    registered: bool = False


@dataclass(frozen=True, slots=True)
class EmailRecoveryRequired:
    workspace_id: UUID
    next_path: str
    invitation_flow: bool = False


@dataclass(frozen=True, slots=True)
class EmailLinkCompletion:
    status: str
    intent_id: UUID | None = None


async def _finalize_email_callback(
    db: AsyncSession,
    *,
    state: AuthCallbackState,
    result: str,
    now: datetime,
    error_code: str | None = None,
    verified_external_identity_id: UUID | None = None,
) -> None:
    """Flush scoped work, then finish exactly this callback under forced RLS."""
    await db.flush()
    await apply_tenant_context(
        db,
        AuthCallbackLookupContext(state_nonce=state.state_nonce),
    )
    state.result = result
    state.used_at = now
    state.error_code = error_code
    state.verified_external_identity_id = verified_external_identity_id
    await db.flush()


async def _record_email_link_failure(
    db: AsyncSession,
    *,
    request: Request,
    principal: AuthenticatedPrincipal,
    workspace_id: UUID,
    error_code: str,
) -> None:
    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=workspace_id,
            organization_id=principal.organization_id,
            user_id=principal.user_id,
            context_kind="auth_bootstrap",
        ),
    )
    await write_auth_audit_event(
        db,
        workspace_id=workspace_id,
        event_type="email_identity_link_failed",
        actor_user_id=principal.user_id,
        user_id=principal.user_id,
        provider=EMAIL_LOGIN_PROVIDER,
        outcome="failure",
        metadata={"error_code": error_code},
        actor_ip=request.client.host if request.client else None,
        request_id=getattr(request.state, "request_id", None),
    )


async def _fail_email_link_callback(
    db: AsyncSession,
    *,
    request: Request,
    principal: AuthenticatedPrincipal,
    state: AuthCallbackState,
    now: datetime,
    email: str,
    state_nonce: str,
    next_path: str,
    flow: str,
    error_code: str,
    csrf_token: str | None = None,
    result: str = "failed",
) -> HTMLResponse:
    await _record_email_link_failure(
        db,
        request=request,
        principal=principal,
        workspace_id=state.workspace_id,
        error_code=error_code,
    )
    await _finalize_email_callback(
        db,
        state=state,
        result=result,
        now=now,
        error_code=error_code,
    )
    return _email_code_error_response(
        request=request,
        email=email,
        state_nonce=state_nonce,
        next_path=next_path,
        error=error_code,
        flow=flow,
        csrf_token=csrf_token,
    )


async def _bind_referral_attribution(
    db: AsyncSession,
    *,
    enabled: bool,
    workspace_id: UUID,
    user_id: UUID,
    token: str | None,
    now: datetime,
) -> bool:
    """Compatibility wrapper for the shared email/OAuth binding helper."""
    return await bind_referral_attribution(
        db,
        enabled=enabled,
        workspace_id=workspace_id,
        user_id=user_id,
        token=token,
        now=now,
    )


async def _record_email_login_audit(
    db: AsyncSession,
    *,
    request: Request,
    workspace_id: UUID,
    outcome: str = "success",
    user_id: UUID | None = None,
    error_code: str | None = None,
    metadata: dict[str, object] | None = None,
) -> None:
    audit_metadata = {"flow": "email_login"}
    if metadata:
        audit_metadata.update(metadata)
    if error_code is not None:
        audit_metadata["error_code"] = error_code
    await write_auth_audit_event(
        db,
        workspace_id=workspace_id,
        event_type="email_auth_started" if user_id is None else "email_auth_completed",
        provider="email",
        outcome=outcome,
        actor_ip=request.client.host if request.client else None,
        request_id=getattr(request.state, "request_id", None),
        user_id=user_id,
        actor_user_id=user_id,
        metadata=audit_metadata,
    )


_EMAIL_LOGIN_PROVIDER = EMAIL_LOGIN_PROVIDER
_REVIEW_DEMO_STATE_MARKER = "review_demo"


def review_demo_code_active(
    settings,
    email: str | None,
    *,
    now: datetime | None = None,
) -> bool:
    """Return True only when the isolated review demo login code is configured and not expired."""
    demo_email = getattr(settings, "review_demo_email", None)
    demo_hash = getattr(settings, "review_demo_code_hash", None)
    expires_at = getattr(settings, "review_demo_expires_at", None)
    if not (demo_email and demo_hash and expires_at and email):
        return False
    normalized_email = _normalize_email(email)
    if not normalized_email or normalized_email != demo_email.strip().lower():
        return False
    if expires_at.tzinfo is None:
        return False
    resolved_now = now or datetime.now(UTC)
    return resolved_now < expires_at


def _verify_review_demo_code(
    settings,
    *,
    email: str,
    code: str,
    now: datetime | None = None,
) -> bool:
    if not review_demo_code_active(settings, email, now=now):
        return False
    expected_hash = (getattr(settings, "review_demo_code_hash", None) or "").strip().lower()
    if len(expected_hash) != 64:
        return False
    normalized_code = _normalize_email_code(code)
    if not normalized_code:
        return False
    actual_hash = hashlib.sha256(normalized_code.encode("utf-8")).hexdigest()
    return hmac.compare_digest(expected_hash, actual_hash)


async def _create_email_login_state(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    next_path: str,
    email: str,
    code: str | None,
    ttl_seconds: int,
    provider: str = EMAIL_LOGIN_PROVIDER,
    browser_nonce: str | None = None,
    secret: str | None = None,
    review_demo: bool = False,
) -> AuthCallbackState:
    await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=workspace_id))
    state_nonce = secrets.token_urlsafe(24)
    if secret is None:
        raise ValueError("Email authentication requires a server-keyed digest")
    if provider != EMAIL_LINK_PROVIDER and browser_nonce is None:
        raise ValueError("Public email authentication requires browser binding")
    if review_demo:
        if provider != EMAIL_LOGIN_PROVIDER:
            raise ValueError("Review demo code is allowed for standard email sign-in only")
        expected_state = _REVIEW_DEMO_STATE_MARKER
    else:
        if code is None:
            raise ValueError("Email authentication requires a code")
        expected_state = _email_auth_expected_state(
            secret=secret,
            provider=provider,
            state_nonce=state_nonce,
            email=email,
            code=code,
            browser_nonce=browser_nonce or "",
        )
    if provider != EMAIL_LINK_PROVIDER:
        expected_state = ".".join(
            (
                expected_state,
                _email_auth_browser_binding_state(
                    secret=secret,
                    provider=provider,
                    state_nonce=state_nonce,
                    email=email,
                    browser_nonce=browser_nonce or "",
                ),
            )
        )
    state = AuthCallbackState(
        provider=provider,
        state_nonce=state_nonce,
        workspace_id=workspace_id,
        requested_redirect=_safe_browser_next_path(next_path),
        expected_state=expected_state,
        expires_at=callback_expiry(ttl_seconds=ttl_seconds),
        result="pending",
    )
    db.add(state)
    await db.flush()
    await db.refresh(state)
    return state


async def _consume_email_login_code(
    db: AsyncSession,
    *,
    request: Request,
    workspace_id: UUID | None,
    email: str,
    code: str,
    state_nonce: str,
    next_path: str,
    provider: str = EMAIL_LOGIN_PROVIDER,
    allow_registration: bool = False,
    invitation_flow: bool = False,
) -> HTMLResponse | EmailLoginCompletion | EmailRecoveryRequired:
    now = datetime.now(UTC)
    await apply_tenant_context(db, AuthCallbackLookupContext(state_nonce=state_nonce))
    state = await db.scalar(
        select(AuthCallbackState)
        .where(
            AuthCallbackState.provider == provider,
            AuthCallbackState.state_nonce == state_nonce,
        )
        .with_for_update()
    )
    flow = (
        "signup"
        if provider == EMAIL_SIGNUP_PROVIDER
        else ("share_invitation" if allow_registration else "login")
    )
    if state is None:
        return _email_code_error_response(
            request=request,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error="email_code_invalid",
            flow=flow,
        )
    if workspace_id is not None and state.workspace_id != workspace_id:
        return _email_code_error_response(
            request=request,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error="email_code_invalid",
            flow=flow,
        )
    workspace_id = state.workspace_id
    if state.result != "pending":
        await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=workspace_id))
        await _record_email_login_audit(
            db,
            request=request,
            workspace_id=workspace_id,
            outcome="failure",
            error_code="email_code_replayed",
        )
        return _email_code_error_response(
            request=request,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error="email_code_invalid",
            flow=flow,
        )
    expires_at = state.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=workspace_id))
        await _record_email_login_audit(
            db,
            request=request,
            workspace_id=workspace_id,
            outcome="failure",
            error_code="email_code_expired",
        )
        await _finalize_email_callback(
            db,
            state=state,
            result="expired",
            now=now,
            error_code="email_code_expired",
        )
        return _email_code_error_response(
            request=request,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error="email_code_expired",
            flow=flow,
        )
    browser_nonce = request.cookies.get(
        _email_auth_browser_cookie_name(
            state_nonce=state_nonce,
            secure=auth_session_cookie_secure(request),
        )
    )
    supplied_digest = _email_auth_expected_state(
        secret=request.app.state.web_csrf_secret,
        provider=provider,
        state_nonce=state_nonce,
        email=email,
        code=code,
        browser_nonce=browser_nonce or "",
    )
    expected_code_digest, separator, expected_browser_digest = state.expected_state.partition(".")
    browser_binding_valid = (
        not separator
        or bool(browser_nonce)
        and hmac.compare_digest(
            expected_browser_digest,
            _email_auth_browser_binding_state(
                secret=request.app.state.web_csrf_secret,
                provider=provider,
                state_nonce=state_nonce,
                email=email,
                browser_nonce=browser_nonce or "",
            ),
        )
    )
    if expected_code_digest == _REVIEW_DEMO_STATE_MARKER and provider == EMAIL_LOGIN_PROVIDER:
        code_valid = _verify_review_demo_code(
            request.app.state.settings,
            email=email,
            code=code,
            now=now,
        )
    else:
        code_valid = hmac.compare_digest(expected_code_digest, supplied_digest)
    if not browser_binding_valid or not code_valid:
        await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=workspace_id))
        await _record_email_login_audit(
            db,
            request=request,
            workspace_id=workspace_id,
            outcome="failure",
            error_code="email_code_invalid",
        )
        if not browser_binding_valid or separator == "":
            await _finalize_email_callback(
                db,
                state=state,
                result="failed",
                now=now,
                error_code="email_code_invalid",
            )
            return _email_code_error_response(
                request=request,
                email=email,
                state_nonce=state_nonce,
                next_path=next_path,
                error="email_code_invalid",
                flow=flow,
            )
        attempt_count = await auth_rate_limit_attempt_count(
            db,
            workspace_id=workspace_id,
            action_key="email_code_verify_state",
            raw_scope=state_nonce,
            scope_secret=request.app.state.settings.share_identity_hash_secret,
        )
        # Keep the state pending for the first two typos. On the third, show the
        # same recovery state as the next rate-limited request.
        error = "auth_rate_limited" if attempt_count >= 3 else "email_code_wrong"
        return _email_code_error_response(
            request=request,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error=error,
            flow=flow,
        )
    internal_workspace_id = request.app.state.settings.web_login_workspace_id
    try:
        workspace, user = await _resolve_email_login_user(
            db,
            workspace_id=workspace_id,
            email=email,
            internal_workspace_id=internal_workspace_id,
        )
        registered = False
        if workspace is not None and user is None and allow_registration:
            user, registered = await _ensure_email_registration_user(
                db,
                workspace=workspace,
                email=email,
                now=now,
            )
    except _AmbiguousEmailIdentityError:
        await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=workspace_id))
        await _record_email_login_audit(
            db,
            request=request,
            workspace_id=workspace_id,
            outcome="failure",
            error_code="ambiguous_email_recovery_required",
        )
        await _finalize_email_callback(
            db,
            state=state,
            result="failed",
            now=now,
            error_code="ambiguous_email_recovery_required",
        )
        return EmailRecoveryRequired(
            workspace_id=workspace_id,
            next_path=next_path,
            invitation_flow=invitation_flow,
        )
    if workspace is None or user is None:
        await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=workspace_id))
        await _record_email_login_audit(
            db,
            request=request,
            workspace_id=workspace_id,
            outcome="failure",
            error_code="email_code_invalid",
        )
        await _finalize_email_callback(
            db,
            state=state,
            result="failed",
            now=now,
            error_code="email_identity_not_found",
        )
        return _email_code_error_response(
            request=request,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error="email_code_invalid",
            flow=flow,
        )
    personal_workspace = await ensure_personal_workspace(
        db,
        organization_id=workspace.organization_id,
        user_id=user.id,
    )
    if allow_registration or workspace.id == internal_workspace_id:
        workspace = personal_workspace
    if registered:
        await _bind_referral_attribution(
            db,
            enabled=bool(request.app.state.settings.billing_checkout_enabled),
            workspace_id=workspace.id,
            user_id=user.id,
            token=request.cookies.get("graf_referral_token"),
            now=now,
        )
        from twobrain_rec_server.billing.trial import auto_activate_trial_for_new_user

        await auto_activate_trial_for_new_user(
            db,
            organization_id=personal_workspace.organization_id,
            workspace_id=personal_workspace.id,
            user_id=user.id,
            now=now,
        )
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(
                workspace_id=workspace.id,
                organization_id=workspace.organization_id,
                user_id=user.id,
                context_kind="auth_bootstrap",
            ),
        )
    device = await _resolve_email_browser_device(
        db, workspace=workspace, user=user, now=now, user_agent=request.headers.get("user-agent"),
    )
    issued = await issue_auth_session(
        db,
        user_id=user.id,
        workspace_id=workspace.id,
        device_id=device.id,
        provider="email",
        ttl_seconds=request.app.state.settings.auth_session_ttl_seconds,
        claims_fingerprint=fingerprint_identity(email, "email", workspace.id),
        now=now,
    )
    from twobrain_rec_server.cabinet.viral_sharing import claim_pending_invitations_for_user

    await claim_pending_invitations_for_user(
        db, user_id=user.id, verified_email=email, now=now
    )
    db.add(
        AuthSessionDeviceBinding(
            auth_session_id=issued.id,
            registered_device_id=device.id,
            device_state="trusted",
            last_heartbeat_at=now,
        )
    )
    # Session/device rows are request-scoped; persist them before the audit and
    # callback each switch to their own narrower RLS context.
    await db.flush()
    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=workspace.id,
            organization_id=workspace.organization_id,
            user_id=user.id,
            context_kind="auth_bootstrap",
        ),
    )
    await _record_email_login_audit(
        db,
        request=request,
        workspace_id=workspace.id,
        outcome="success",
        user_id=user.id,
        metadata=(
            {"flow": "registration"}
            if provider == EMAIL_SIGNUP_PROVIDER
            else ({"flow": "share_invitation"} if allow_registration else None)
        ),
    )
    requested_redirect = state.requested_redirect
    await _finalize_email_callback(
        db,
        state=state,
        result="completed",
        now=now,
    )
    return EmailLoginCompletion(
        organization_id=workspace.organization_id,
        workspace_id=workspace.id,
        user_id=user.id,
        auth_session_id=issued.id,
        token=issued.token,
        expires_at=issued.expires_at,
        requested_redirect=requested_redirect,
        registered=registered,
    )


async def consume_email_link_code(
    db: AsyncSession,
    *,
    request: Request,
    principal: AuthenticatedPrincipal,
    workspace_id: UUID,
    email: str,
    code: str,
    state_nonce: str,
    csrf_token: str | None = None,
    next_path: str | None = None,
) -> EmailLinkCompletion | HTMLResponse:
    """Consume an authenticated passwordless link proof.

    The current session proves the survivor account and the one-use email code
    proves control of the second method.  Existing dataful accounts are never
    silently joined; they produce a proof-bound merge intent instead.
    """
    embedded = request.url.path.startswith("/desktop/")
    next_path = safe_billing_return_path(next_path) or (
        "/desktop/settings/account" if embedded else "/settings/account"
    )
    flow = "desktop_link" if embedded else "link"
    if (
        not principal.auth_via_session
        or principal.session_id is None
        or principal.session_workspace_id != workspace_id
        or getattr(principal, "session_via_billing_handoff", False)
    ):
        return _email_code_error_response(
            request=request,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error="provider_link_session_required",
            flow=flow,
            csrf_token=csrf_token,
        )
    now = datetime.now(UTC)
    await apply_tenant_context(db, AuthCallbackLookupContext(state_nonce=state_nonce))
    state = await db.scalar(
        select(AuthCallbackState)
        .where(
            AuthCallbackState.provider == EMAIL_LINK_PROVIDER,
            AuthCallbackState.state_nonce == state_nonce,
        )
        .with_for_update()
    )
    if state is None or state.workspace_id != workspace_id or state.result != "pending":
        error_code = (
            "email_code_replayed"
            if state is not None and state.workspace_id == workspace_id
            else "email_code_invalid"
        )
        await _record_email_link_failure(
            db,
            request=request,
            principal=principal,
            workspace_id=workspace_id,
            error_code=error_code,
        )
        return _email_code_error_response(
            request=request,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error="email_code_invalid",
            flow=flow,
            csrf_token=csrf_token,
        )
    expires_at = (
        state.expires_at if state.expires_at.tzinfo else state.expires_at.replace(tzinfo=UTC)
    )
    if expires_at <= now:
        return await _fail_email_link_callback(
            db,
            request=request,
            principal=principal,
            state=state,
            now=now,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            flow=flow,
            error_code="email_code_expired",
            csrf_token=csrf_token,
            result="expired",
        )
    if not hmac.compare_digest(
        state.expected_state,
        _email_auth_expected_state(
            secret=request.app.state.web_csrf_secret,
            provider=EMAIL_LINK_PROVIDER,
            state_nonce=state_nonce,
            email=email,
            code=code,
            browser_nonce="",
        ),
    ):
        return await _fail_email_link_callback(
            db,
            request=request,
            principal=principal,
            state=state,
            now=now,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            flow=flow,
            error_code="email_code_invalid",
            csrf_token=csrf_token,
        )

    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=principal.organization_id,
            workspace_id=workspace_id,
            user_id=principal.user_id,
            device_id=principal.session_device_id,
            auth_session_id=principal.session_id,
        ),
    )
    candidates = list(
        await db.execute(
            select(ExternalIdentity, UserIdentity)
            .join(UserIdentity, UserIdentity.id == ExternalIdentity.user_id)
            .where(
                UserIdentity.organization_id == principal.organization_id,
                UserIdentity.status == "active",
                ExternalIdentity.provider == EMAIL_LOGIN_PROVIDER,
                or_(
                    and_(
                        ExternalIdentity.is_active.is_(True),
                        ExternalIdentity.is_verified.is_(True),
                    ),
                    and_(
                        ExternalIdentity.user_id == principal.user_id,
                        ExternalIdentity.provider == EMAIL_LOGIN_PROVIDER,
                    ),
                ),
                func.lower(ExternalIdentity.email) == email,
            )
            .order_by(
                UserIdentity.id,
                case((ExternalIdentity.provider == EMAIL_LOGIN_PROVIDER, 0), else_=1),
                ExternalIdentity.id,
            )
        )
    )
    candidate_users: dict[UUID, tuple[ExternalIdentity, UserIdentity]] = {}
    for identity, user in candidates:
        candidate_users.setdefault(user.id, (identity, user))
    other_candidates = {
        user_id: item for user_id, item in candidate_users.items() if user_id != principal.user_id
    }
    if len(other_candidates) > 1:
        return await _fail_email_link_callback(
            db,
            request=request,
            principal=principal,
            state=state,
            now=now,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            flow=flow,
            error_code="ambiguous_email_recovery_required",
            csrf_token=csrf_token,
        )

    other = next(iter(other_candidates.values()), None)
    if other is None:
        current_email_identity = next(
            (
                identity
                for identity, user in candidates
                if user.id == principal.user_id and identity.provider == EMAIL_LOGIN_PROVIDER
            ),
            None,
        )
        if current_email_identity is None:
            reserved_identity = await db.scalar(
                select(ExternalIdentity).where(
                    ExternalIdentity.provider == EMAIL_LOGIN_PROVIDER,
                    ExternalIdentity.provider_subject == email,
                )
            )
            if reserved_identity is not None:
                return await _fail_email_link_callback(
                    db,
                    request=request,
                    principal=principal,
                    state=state,
                    now=now,
                    email=email,
                    state_nonce=state_nonce,
                    next_path=next_path,
                    flow=flow,
                    error_code="provider_link_conflict",
                    csrf_token=csrf_token,
                )
            try:
                async with db.begin_nested():
                    current_email_identity = ExternalIdentity(
                        user_id=principal.user_id,
                        provider=EMAIL_LOGIN_PROVIDER,
                        provider_subject=email,
                        provider_username=email,
                        email=email,
                        is_verified=True,
                        last_seen_at=now,
                        meta={"flow": "authenticated_link"},
                    )
                    db.add(current_email_identity)
                    await db.flush()
            except IntegrityError:
                concurrent_identity = await db.scalar(
                    select(ExternalIdentity).where(
                        ExternalIdentity.provider == EMAIL_LOGIN_PROVIDER,
                        ExternalIdentity.provider_subject == email,
                    )
                )
                if concurrent_identity is None or concurrent_identity.user_id != principal.user_id:
                    return await _fail_email_link_callback(
                        db,
                        request=request,
                        principal=principal,
                        state=state,
                        now=now,
                        email=email,
                        state_nonce=state_nonce,
                        next_path=next_path,
                        flow=flow,
                        error_code="provider_link_conflict",
                        csrf_token=csrf_token,
                    )
                concurrent_identity.is_active = True
                concurrent_identity.is_verified = True
                concurrent_identity.last_seen_at = now
                current_email_identity = concurrent_identity
        else:
            current_email_identity.is_active = True
            current_email_identity.is_verified = True
            current_email_identity.last_seen_at = now
        from twobrain_rec_server.cabinet.viral_sharing import claim_pending_invitations_for_user

        await claim_pending_invitations_for_user(
            db, user_id=principal.user_id, verified_email=email, now=now
        )
        await write_auth_audit_event(
            db,
            workspace_id=workspace_id,
            event_type="email_identity_linked",
            actor_user_id=principal.user_id,
            user_id=principal.user_id,
            provider=EMAIL_LOGIN_PROVIDER,
            metadata={"method": "email_code"},
        )
        await _finalize_email_callback(
            db,
            state=state,
            result="completed",
            now=now,
            verified_external_identity_id=current_email_identity.id,
        )
        return EmailLinkCompletion(status="identity_linked")

    source_identity, source_user = other
    callback_state_id = state.id
    try:
        async with db.begin_nested():
            await _finalize_email_callback(
                db,
                state=state,
                result="completed",
                now=now,
                verified_external_identity_id=source_identity.id,
            )
            await apply_tenant_context(
                db,
                WorkspaceAuthContext(
                    workspace_id=workspace_id,
                    organization_id=principal.organization_id,
                    user_id=principal.user_id,
                    context_kind="auth_bootstrap",
                ),
            )
            intent, preview = await create_merge_intent(
                db,
                workspace_id=workspace_id,
                survivor_user_id=principal.user_id,
                source_user_id=source_user.id,
                initiating_auth_session_id=principal.session_id,
                source_external_identity_id=source_identity.id,
                proof_callback_state_id=state.id,
                email_proof_state="verified",
                oauth_proof_state="verified",
                now=now,
                actor_user_id=principal.user_id,
            )
            await db.flush()
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(
                workspace_id=workspace_id,
                organization_id=principal.organization_id,
                user_id=principal.user_id,
                context_kind="auth_bootstrap",
            ),
        )
        if preview.blocker_codes:
            await _record_email_link_failure(
                db,
                request=request,
                principal=principal,
                workspace_id=workspace_id,
                error_code="merge_blocked",
            )
            return EmailLinkCompletion(
                status="merge_blocked",
                intent_id=intent.id,
            )
        return EmailLinkCompletion(
            status="merge_preview_ready",
            intent_id=intent.id,
        )
    except AccountMergeError as exc:
        await apply_tenant_context(db, AuthCallbackLookupContext(state_nonce=state_nonce))
        state = await db.scalar(
            select(AuthCallbackState)
            .where(AuthCallbackState.id == callback_state_id)
            .with_for_update()
        )
        if state is None:
            return _email_code_error_response(
                request=request,
                email=email,
                state_nonce=state_nonce,
                next_path=next_path,
                error="email_code_invalid",
                flow=flow,
                csrf_token=csrf_token,
            )
        return await _fail_email_link_callback(
            db,
            request=request,
            principal=principal,
            state=state,
            now=now,
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            flow=flow,
            error_code=exc.code,
            csrf_token=csrf_token,
        )


async def _resolve_email_login_user(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    email: str,
    internal_workspace_id: UUID | None = None,
) -> tuple[Workspace | None, UserIdentity | None]:
    await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=workspace_id))
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        return None, None
    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=workspace.id,
            organization_id=workspace.organization_id,
            context_kind="auth_bootstrap",
        ),
    )
    candidates = (
        await db.execute(
            select(ExternalIdentity, UserIdentity)
            .join(UserIdentity, UserIdentity.id == ExternalIdentity.user_id)
            .where(
                UserIdentity.organization_id == workspace.organization_id,
                UserIdentity.status == "active",
                ExternalIdentity.is_active.is_(True),
                ExternalIdentity.is_verified.is_(True),
                ExternalIdentity.provider == EMAIL_LOGIN_PROVIDER,
                func.lower(ExternalIdentity.email) == email,
            )
            .order_by(ExternalIdentity.created_at.asc())
        )
    ).all()
    candidates_by_user: dict[UUID, tuple[ExternalIdentity, UserIdentity]] = {}
    for identity, user in candidates:
        candidates_by_user.setdefault(user.id, (identity, user))
    if len(candidates_by_user) > 1:
        raise _AmbiguousEmailIdentityError
    if not candidates_by_user:
        return workspace, None
    identity, user = next(iter(candidates_by_user.values()))
    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=workspace.id,
            organization_id=workspace.organization_id,
            user_id=user.id,
            context_kind="auth_bootstrap",
        ),
    )
    if workspace.id != internal_workspace_id:
        membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace.id,
                WorkspaceMembership.user_id == identity.user_id,
                WorkspaceMembership.status == "active",
            )
        )
        if membership is not None:
            return workspace, user
    personal_workspace = await db.scalar(
        select(Workspace)
        .join(
            WorkspaceMembership,
            WorkspaceMembership.workspace_id == Workspace.id,
        )
        .where(
            Workspace.organization_id == workspace.organization_id,
            Workspace.kind == "personal",
            Workspace.owner_user_id == user.id,
            WorkspaceMembership.user_id == user.id,
            WorkspaceMembership.role == "owner",
            WorkspaceMembership.status == "active",
        )
    )
    if personal_workspace is not None:
        return personal_workspace, user
    if workspace.id == internal_workspace_id:
        return workspace, user
    return workspace, None


async def _resolve_email_workspace(db: AsyncSession, *, workspace_id: UUID) -> Workspace | None:
    await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=workspace_id))
    return await db.get(Workspace, workspace_id)


async def _ensure_email_registration_user(
    db: AsyncSession,
    *,
    workspace: Workspace,
    email: str,
    now: datetime,
) -> tuple[UserIdentity, bool]:
    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=workspace.id,
            organization_id=workspace.organization_id,
            context_kind="auth_bootstrap",
        ),
    )
    candidates = (
        await db.execute(
            select(ExternalIdentity, UserIdentity)
            .join(UserIdentity, UserIdentity.id == ExternalIdentity.user_id)
            .where(
                UserIdentity.organization_id == workspace.organization_id,
                UserIdentity.status == "active",
                ExternalIdentity.provider == EMAIL_LOGIN_PROVIDER,
                func.lower(ExternalIdentity.email) == email,
                (
                    ExternalIdentity.is_active.is_(True)
                    | (
                        (ExternalIdentity.provider == EMAIL_LOGIN_PROVIDER)
                        & ExternalIdentity.is_active.is_(False)
                    )
                ),
            )
            .order_by(ExternalIdentity.is_active.desc(), ExternalIdentity.created_at.asc())
        )
    ).all()
    candidates_by_user: dict[UUID, list[tuple[ExternalIdentity, UserIdentity]]] = {}
    for identity, user in candidates:
        candidates_by_user.setdefault(user.id, []).append((identity, user))
    if len(candidates_by_user) > 1:
        raise _AmbiguousEmailIdentityError
    if candidates_by_user:
        identity, user = next(iter(candidates_by_user.values()))[0]
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(
                workspace_id=workspace.id,
                organization_id=workspace.organization_id,
                user_id=user.id,
                context_kind="auth_bootstrap",
            ),
        )
        identity.is_active = True
        identity.is_verified = True
        identity.last_seen_at = now
        return user, False

    display_name = email.partition("@")[0].replace(".", " ").replace("_", " ").title() or email
    user = UserIdentity(
        organization_id=workspace.organization_id,
        external_subject=f"email:{email}",
        display_name=display_name,
        locale=current_ui_locale(),
        locale_mode=current_ui_locale_mode(),
        status="active",
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=workspace.id,
            organization_id=workspace.organization_id,
            user_id=user.id,
            context_kind="auth_bootstrap",
        ),
    )
    db.add(
        ExternalIdentity(
            user_id=user.id,
            provider=EMAIL_LOGIN_PROVIDER,
            provider_subject=email,
            provider_username=email,
            email=email,
            display_name=display_name,
            is_verified=True,
            subject_issued_at=now,
            last_seen_at=now,
            meta={"flow": "browser_registration"},
        )
    )
    await db.flush()
    return user, True


async def _resolve_email_browser_device(
    db: AsyncSession,
    *,
    workspace: Workspace,
    user: UserIdentity,
    now: datetime,
    user_agent: str | None = None,
) -> RegisteredDevice:
    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=workspace.organization_id,
            workspace_id=workspace.id,
            user_id=user.id,
        ),
    )
    return await create_login_device(
        db, workspace_id=workspace.id, user_id=user.id, user_agent=user_agent, now=now,
    )


def _email_code_error_response(
    *,
    request: Request,
    email: str,
    state_nonce: str,
    next_path: str,
    error: str,
    flow: str = "login",
    csrf_token: str | None = None,
) -> HTMLResponse:
    response_type = EmailCodeRetryResponse if error == "email_code_wrong" else HTMLResponse
    return response_type(
        render_email_code_page(
            code_ttl_seconds=email_code_ttl_seconds(request),
            email=email,
            state_nonce=state_nonce,
            next_path=next_path,
            error=error,
            flow=flow,
            csrf_token=csrf_token,
            product_analytics_provider=build_request_browser_provider_context(
                request, "login_signup"
            ),
        ),
        status_code=400,
    )


def _set_browser_auth_cookie(
    request: Request, response, *, token: str, expires_at: datetime
) -> None:
    token_expires_at = expires_at
    if token_expires_at.tzinfo is None:
        token_expires_at = token_expires_at.replace(tzinfo=UTC)
    max_age = max(0, int((token_expires_at - datetime.now(UTC)).total_seconds()))
    response.set_cookie(
        key=auth_session_cookie_name(request),
        value=token,
        max_age=max_age,
        path="/",
        secure=auth_session_cookie_secure(request),
        httponly=True,
        samesite="lax",
    )
    rotate_browser_session_epoch(response, secure=auth_session_cookie_secure(request), max_age=max_age)


def _normalize_email(value: str) -> str | None:
    normalized = value.strip().lower()
    if not normalized or "@" not in normalized or len(normalized) > 240:
        return None
    local, _, domain = normalized.partition("@")
    if not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        return None
    return normalized


def _issue_email_login_code(settings=None) -> str:
    fixed_code = getattr(settings, "local_email_login_code", None)
    if (
        fixed_code
        and getattr(settings, "env", "production").lower() != "production"
        and getattr(settings, "local_http_auth_cookie_enabled", False)
    ):
        return fixed_code
    return f"{secrets.randbelow(1_000_000):06d}"


def _normalize_email_code(value: str) -> str:
    return "".join(char for char in value.strip() if char.isdigit())


def _issue_email_auth_browser_nonce() -> str:
    return secrets.token_urlsafe(32)


def _email_auth_browser_cookie_name(*, state_nonce: str, secure: bool) -> str:
    state_hash = hashlib.sha256(
        f"{_EMAIL_AUTH_COOKIE_DOMAIN}\0{state_nonce}".encode()
    ).hexdigest()[:32]
    prefix = "__Host-graf_email_auth_" if secure else "graf_email_auth_"
    return f"{prefix}{state_hash}"


def _set_email_auth_browser_cookie(
    request: Request,
    response,
    *,
    state_nonce: str,
    browser_nonce: str,
    max_age: int,
) -> None:
    response.set_cookie(
        key=_email_auth_browser_cookie_name(
            state_nonce=state_nonce,
            secure=auth_session_cookie_secure(request),
        ),
        value=browser_nonce,
        max_age=max_age,
        path="/",
        secure=auth_session_cookie_secure(request),
        httponly=True,
        samesite="lax",
    )


def _clear_email_auth_browser_cookie(
    request: Request,
    response,
    *,
    state_nonce: str,
) -> None:
    response.delete_cookie(
        key=_email_auth_browser_cookie_name(
            state_nonce=state_nonce,
            secure=auth_session_cookie_secure(request),
        ),
        path="/",
        secure=auth_session_cookie_secure(request),
        httponly=True,
        samesite="lax",
    )


def _email_auth_expected_state(
    *,
    secret: str,
    provider: str,
    state_nonce: str,
    email: str,
    code: str,
    browser_nonce: str,
) -> str:
    parts = (
        _EMAIL_AUTH_DIGEST_DOMAIN,
        provider.strip().lower(),
        state_nonce,
        email.strip().lower(),
        _normalize_email_code(code),
        browser_nonce,
    )
    payload = b"".join(
        len(encoded).to_bytes(4, "big") + encoded
        for encoded in (part.encode("utf-8") for part in parts)
    )
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _email_auth_browser_binding_state(
    *,
    secret: str,
    provider: str,
    state_nonce: str,
    email: str,
    browser_nonce: str,
) -> str:
    return _email_auth_expected_state(
        secret=secret,
        provider=f"{provider}.browser-binding",
        state_nonce=state_nonce,
        email=email,
        code="",
        browser_nonce=browser_nonce,
    )


def _should_echo_email_code(request: Request) -> bool:
    return request.app.state.settings.env.lower() != "production"
