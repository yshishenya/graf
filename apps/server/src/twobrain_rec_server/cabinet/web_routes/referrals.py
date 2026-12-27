from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.auth.rate_limit import enforce_auth_rate_limits
from twobrain_rec_server.billing.referrals import (
    REFERRAL_TOKEN_MAX_AGE_DAYS,
    create_referral_token,
    referral_token_hash,
    validate_referral_token,
)
from twobrain_rec_server.billing.refund_email import build_support_mailto, normalize_support_email
from twobrain_rec_server.cabinet.queries import get_account_profile_view
from twobrain_rec_server.cabinet.rendering_shared import _page_shell
from twobrain_rec_server.cabinet.templates import (
    cabinet_html_response,
    render_template,
    trusted_component_html,
)
from twobrain_rec_server.cabinet.user_time import format_user_datetime, user_time_element
from twobrain_rec_server.cabinet.web_routes.support import (
    PrincipalDependency,
    PublicDbDependency,
    WebCSRFDependency,
    WebDbDependency,
    WebTenantDependency,
    _csrf_token_for_principal,
)
from twobrain_rec_server.db.models import (
    ReferralAttribution,
    ReferralLink,
    TimeCreditLedgerEntry,
    Workspace,
)
from twobrain_rec_server.db.tenant_context import (
    ReferralLandingLookupContext,
    WorkspaceAuthContext,
    apply_tenant_context,
    apply_tenant_scope,
)
from twobrain_rec_server.i18n import current_ui_lang, t
from twobrain_rec_server.product_analytics.browser_context import (
    build_request_browser_provider_context,
)
from twobrain_rec_server.public.templates import public_analytics_page_context

router = APIRouter(tags=["cabinet-web"])


async def _ensure_active_referral_link(
    db: AsyncSession,
    *,
    workspace_id,
    user_id,
    token_hash: str,
    now: datetime,
) -> ReferralLink | None:
    """Create or renew a user's active referral link automatically without a manual button."""
    expires_at = now + timedelta(days=REFERRAL_TOKEN_MAX_AGE_DAYS)
    link_record = await db.scalar(
        select(ReferralLink)
        .where(
            ReferralLink.token_hash == token_hash,
            ReferralLink.workspace_id == workspace_id,
            ReferralLink.inviter_user_id == user_id,
        )
        .with_for_update()
    )
    if link_record is None:
        values = {
            "id": uuid4(),
            "workspace_id": workspace_id,
            "inviter_user_id": user_id,
            "token_hash": token_hash,
            "campaign_version": "referral-v1",
            "expires_at": expires_at,
            "state": "active",
        }
        if db.get_bind().dialect.name == "postgresql":
            await db.execute(
                pg_insert(ReferralLink).values(**values).on_conflict_do_nothing(
                    index_elements=[ReferralLink.token_hash]
                )
            )
        else:
            db.add(ReferralLink(**values))
        await db.commit()
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(workspace_id=workspace_id, user_id=user_id),
        )
        return await db.scalar(
            select(ReferralLink).where(
                ReferralLink.token_hash == token_hash,
                ReferralLink.workspace_id == workspace_id,
                ReferralLink.inviter_user_id == user_id,
            )
        )
    if link_record.expires_at is None:
        issued_at = link_record.issued_at or expires_at
        link_record.expires_at = issued_at + timedelta(days=REFERRAL_TOKEN_MAX_AGE_DAYS)
        if link_record.state != "active":
            link_record.state = "active"
        await db.commit()
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(workspace_id=workspace_id, user_id=user_id),
        )
        return await db.scalar(
            select(ReferralLink).where(
                ReferralLink.token_hash == token_hash,
                ReferralLink.workspace_id == workspace_id,
                ReferralLink.inviter_user_id == user_id,
            )
        )
    elif link_record.expires_at <= now or link_record.state != "active":
        link_record.expires_at = expires_at
        link_record.state = "active"
        await db.commit()
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(workspace_id=workspace_id, user_id=user_id),
        )
        return await db.scalar(
            select(ReferralLink).where(
                ReferralLink.token_hash == token_hash,
                ReferralLink.workspace_id == workspace_id,
                ReferralLink.inviter_user_id == user_id,
            )
        )
    return link_record


@router.get("/referrals", response_class=HTMLResponse, include_in_schema=False)
@router.get("/account/referrals", response_class=HTMLResponse, include_in_schema=False)
@router.get("/desktop/referrals", response_class=HTMLResponse, include_in_schema=False)
async def referrals_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    embedded = request.url.path.startswith("/desktop/")
    referral_enabled = bool(request.app.state.settings.billing_checkout_enabled)
    secret_path = getattr(request.app.state.settings, "billing_referral_secret_file", None)
    try:
        secret = (
            secret_path.read_text(encoding="utf-8").strip()
            if referral_enabled and secret_path is not None and secret_path.is_file()
            else ""
        )
    except OSError:
        secret = ""
    workspace = await db.scalar(select(Workspace).where(Workspace.id == tenant_scope.workspace_id)) if db is not None else None
    can_invite = workspace is not None and workspace.kind == "personal" and workspace.owner_user_id == principal.user_id
    token = (
        create_referral_token(user_id=principal.user_id, workspace_id=tenant_scope.workspace_id, secret=secret)
        if secret and can_invite
        else ""
    )
    token_hash = referral_token_hash(token) if token else None
    link_record = None
    referral_history: list[dict[str, object]] = []
    referral_credited_days = 0
    referral_pending_days = 0
    if db is not None and token_hash is not None:
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(workspace_id=tenant_scope.workspace_id, user_id=principal.user_id),
        )
        try:
            link_record = await _ensure_active_referral_link(
                db,
                workspace_id=tenant_scope.workspace_id,
                user_id=principal.user_id,
                token_hash=token_hash,
                now=datetime.now(UTC),
            )
            attributions = list(
                await db.scalars(
                    select(ReferralAttribution)
                    .where(
                        ReferralAttribution.workspace_id == tenant_scope.workspace_id,
                        ReferralAttribution.inviter_user_id == principal.user_id,
                        ReferralAttribution.invitee_user_id.is_not(None),
                    )
                    .order_by(ReferralAttribution.bound_at.desc(), ReferralAttribution.id.desc())
                    .limit(50)
                )
            )
            attribution_ids = tuple(row.id for row in attributions)
            ledger_by_attribution = {}
            if attribution_ids:
                ledger_by_attribution = {
                    row.referral_attribution_id: row
                    for row in await db.scalars(
                        select(TimeCreditLedgerEntry).where(
                            TimeCreditLedgerEntry.referral_attribution_id.in_(attribution_ids)
                        )
                    )
                    if row.referral_attribution_id is not None
                }
            status_labels = {
                "issued": "Ссылка создана",
                "registered": "Аккаунт зарегистрирован",
                "bound": "Аккаунт зарегистрирован",
                "attributed": "Готово к первой оплате",
                "paid": "Оплата подтверждена, бонус ожидает 14 дней",
                "pending_maturity": "Оплата подтверждена, бонус ожидает 14 дней",
                "available": "Бонус доступен",
                "applied": "Бонус применен",
                "expired": "Бонус истек",
                "rejected": "Бонус отклонен по правилам кампании",
                "reversed": "Бонус отменен после проверки платежа",
            }
            status_labels_en = {
                "issued": "Link created",
                "registered": "Account registered",
                "bound": "Account registered",
                "attributed": "Eligible for first payment",
                "paid": "Payment confirmed, bonus unlocks in 14 days",
                "pending_maturity": "Payment confirmed, bonus unlocks in 14 days",
                "available": "Bonus available",
                "applied": "Bonus applied",
                "expired": "Bonus expired",
                "rejected": "Bonus declined under campaign rules",
                "reversed": "Bonus reversed after payment review",
            }
            active_status_labels = status_labels_en if current_ui_lang() == "en" else status_labels
            for index, row in enumerate(attributions, start=1):
                ledger = ledger_by_attribution.get(row.id)
                if ledger is not None and ledger.state == "applied":
                    referral_credited_days += max(0, ledger.days)
                elif ledger is not None and ledger.state in {"pending", "available"}:
                    referral_pending_days += max(0, ledger.days)
                referral_history.append(
                    {
                        "number": index,
                        "status_label": active_status_labels.get(
                            row.state, t("Статус уточняется", "Checking status")
                        ),
                        "reward_days": ledger.days if ledger is not None and ledger.days > 0 else None,
                        "updated_label": (
                            format_user_datetime(row.bound_at, date_only=True)
                            if row.bound_at is not None
                            else t("дата уточняется", "date pending")
                        ),
                        "risk_review": row.risk_signal == "review",
                    }
                )
        finally:
            await apply_tenant_scope(db, tenant_scope)
    public_base_url = getattr(request.app.state.settings, "public_base_url", None)
    link = (
        f"{str(public_base_url).rstrip('/')}/r/{token}"
        if token and public_base_url is not None and getattr(public_base_url, "scheme", None) == "https"
        else ""
    )
    content = _page_shell(
        t("Пригласить друзей", "Invite friends"),
        embedded=embedded,
        profile=await get_account_profile_view(db, tenant_scope) if db is not None else None,
        active_nav="settings",
        settings_active="referrals",
        csrf_token=_csrf_token_for_principal(request, principal, tenant_scope=tenant_scope),
        product_analytics_provider=build_request_browser_provider_context(
            request,
            "billing_referrals",
            principal=principal,
            tenant_scope=tenant_scope,
            device_class="desktop_webview" if embedded else "browser",
        ),
        content_template="cabinet/pages/referrals_content.html",
        referral_issue_action="/desktop/referrals/issue" if embedded else "/referrals/issue",
        referral_link=link,
        referral_token_hash=token_hash,
        referral_issued=link_record is not None,
        referral_expires_at_label=(
            format_user_datetime(link_record.expires_at, show_zone=True)
            if link_record is not None and link_record.expires_at is not None
            else None
        ),
        referral_issue_result=request.query_params.get("result"),
        referral_history=referral_history,
        referral_credited_days=referral_credited_days,
        referral_pending_days=referral_pending_days,
        support_email=normalize_support_email(request.app.state.settings.billing_support_email),
        support_mailto=build_support_mailto(request.app.state.settings.billing_support_email),
    )
    return cabinet_html_response(content)


@router.post("/referrals/issue", response_class=HTMLResponse, include_in_schema=False)
@router.post("/desktop/referrals/issue", response_class=HTMLResponse, include_in_schema=False)
async def issue_referral_link(
    request: Request,
    _csrf: None = WebCSRFDependency,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> RedirectResponse:
    """Persist referral attribution only after an explicit user action."""
    base = "/desktop/referrals" if request.url.path.startswith("/desktop/") else "/referrals"
    if not request.app.state.settings.billing_checkout_enabled:
        return RedirectResponse(f"{base}?result=unavailable", status_code=303)
    if db is None:
        return RedirectResponse(f"{base}?result=unavailable", status_code=303)
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if sessionmaker is None:
        return RedirectResponse(f"{base}?result=unavailable", status_code=303)
    retry_after = await enforce_auth_rate_limits(
        None,
        workspace_id=tenant_scope.workspace_id,
        scopes=(("billing_referral_issue", f"{principal.user_id}:{tenant_scope.workspace_id}"),),
        sessionmaker=sessionmaker,
        scope_secret=request.app.state.settings.share_identity_hash_secret,
    )
    if retry_after is not None:
        response = HTMLResponse(
            t("Слишком много попыток. Попробуйте позже.", "Too many attempts. Please try again later."),
            status_code=429,
        )
        response.headers["Retry-After"] = str(retry_after)
        response.headers["Cache-Control"] = "private, no-store"
        return response
    secret_path = getattr(request.app.state.settings, "billing_referral_secret_file", None)
    try:
        secret = secret_path.read_text(encoding="utf-8").strip() if secret_path is not None and secret_path.is_file() else ""
    except OSError:
        secret = ""
    workspace = await db.scalar(select(Workspace).where(Workspace.id == tenant_scope.workspace_id))
    if not secret or workspace is None or workspace.kind != "personal" or workspace.owner_user_id != principal.user_id:
        return RedirectResponse(f"{base}?result=unavailable", status_code=303)
    token_hash = referral_token_hash(
        create_referral_token(user_id=principal.user_id, workspace_id=tenant_scope.workspace_id, secret=secret)
    )
    await apply_tenant_context(db, WorkspaceAuthContext(workspace_id=tenant_scope.workspace_id, user_id=principal.user_id))
    try:
        await _ensure_active_referral_link(
            db,
            workspace_id=tenant_scope.workspace_id,
            user_id=principal.user_id,
            token_hash=token_hash,
            now=datetime.now(UTC),
        )
    finally:
        await apply_tenant_scope(db, tenant_scope)
    return RedirectResponse(f"{base}?result=issued", status_code=303)


def _referral_landing_html(
    *,
    state: str,
    expires_at_label: str | None = None,
    public_analytics: dict[str, object] | None = None,
) -> str:
    content = render_template(
        "cabinet/auth/referral_landing.html",
        state=state,
        expires_at_label=expires_at_label,
    )
    return render_template(
        "cabinet/base.html",
        title=t("Приглашение в GRAF", "Invitation to GRAF"),
        surface_mode="auth",
        public_analytics=public_analytics,
        content=trusted_component_html(content, source="auth.shell"),
    )


@router.get("/referral/skip", include_in_schema=False)
async def referral_landing_skip() -> RedirectResponse:
    response = RedirectResponse("/sign-up?next=/meetings", status_code=303)
    response.delete_cookie("graf_referral_token", path="/", secure=True, httponly=True, samesite="lax")
    return response


@router.get("/referral/{token}", response_class=HTMLResponse, include_in_schema=False)
async def referral_landing(
    request: Request,
    token: str,
    db: AsyncSession | None = PublicDbDependency,
) -> HTMLResponse:
    if not request.app.state.settings.billing_checkout_enabled:
        response = cabinet_html_response(
            _referral_landing_html(
                state="invalid",
                public_analytics=public_analytics_page_context(request, "/referral"),
            ),
            status_code=410,
        )
        response.delete_cookie("graf_referral_token")
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response
    try:
        normalized_token = validate_referral_token(token)
    except ValueError:
        response = cabinet_html_response(
            _referral_landing_html(
                state="invalid",
                public_analytics=public_analytics_page_context(request, "/referral"),
            ),
            status_code=410,
        )
        response.delete_cookie("graf_referral_token")
        return response
    link = None
    if db is not None:
        try:
            landing_now = datetime.now(UTC)
            await apply_tenant_context(
                db,
                ReferralLandingLookupContext(token_hash=referral_token_hash(normalized_token)),
            )
            link = await db.scalar(
                select(ReferralLink).where(
                        ReferralLink.token_hash == referral_token_hash(normalized_token),
                        ReferralLink.state == "active",
                        ReferralLink.expires_at.is_(None) | (ReferralLink.expires_at > landing_now),
                )
            )
        except (OperationalError, InterfaceError, SQLAlchemyTimeoutError):
            # A real database outage must be a retryable 503, not a 500.
            db = None
    if db is None:
        response = cabinet_html_response(
            _referral_landing_html(
                state="unavailable",
                public_analytics=public_analytics_page_context(request, "/referral"),
            ),
            status_code=503,
        )
        response.delete_cookie("graf_referral_token")
        response.headers["Retry-After"] = "60"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response
    if link is None:
        response = cabinet_html_response(
            _referral_landing_html(
                state="invalid",
                public_analytics=public_analytics_page_context(request, "/referral"),
            ),
            status_code=410,
        )
        response.delete_cookie("graf_referral_token")
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response
    response = cabinet_html_response(
        _referral_landing_html(
            state="valid",
            expires_at_label=(
                user_time_element(link.expires_at, show_zone=True)
                if link.expires_at is not None
                else None
            ),
            public_analytics=public_analytics_page_context(request, "/referral"),
        )
    )
    existing_cookie = request.cookies.get("graf_referral_token")
    existing_valid = False
    if existing_cookie:
        try:
            existing_hash = referral_token_hash(validate_referral_token(existing_cookie))
            if db is not None:
                await apply_tenant_context(db, ReferralLandingLookupContext(token_hash=existing_hash))
                existing_valid = (
                    await db.scalar(
                        select(ReferralLink.id).where(
                            ReferralLink.token_hash == existing_hash,
                            ReferralLink.state == "active",
                            ReferralLink.expires_at.is_(None) | (ReferralLink.expires_at > datetime.now(UTC)),
                        )
                    )
                    is not None
                )
        except ValueError:
            existing_valid = False
        except (OperationalError, InterfaceError, SQLAlchemyTimeoutError):
            # The token itself already resolved; a mid-request outage must not
            # turn an otherwise valid invitation into a 500.
            existing_valid = False
    if not existing_valid:
        if existing_cookie:
            response.delete_cookie("graf_referral_token")
        max_age = max(1, int((link.expires_at - datetime.now(UTC)).total_seconds())) if link.expires_at else 30 * 86400
        response.set_cookie(
            "graf_referral_token",
            normalized_token,
            max_age=max_age,
            httponly=True,
            samesite="lax",
            secure=True,
        )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/r/{token}", include_in_schema=False)
async def referral_landing_short(
    request: Request,
    token: str,
    db: AsyncSession | None = PublicDbDependency,
) -> HTMLResponse:
    """Canonical contract alias kept alongside the legacy readable route."""
    return await referral_landing(request, token, db)
