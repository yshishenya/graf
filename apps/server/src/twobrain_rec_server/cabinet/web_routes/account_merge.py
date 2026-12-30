from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.account_merge import (
    AccountMergeError,
    cancel_merge_intent,
    confirm_merge_intent,
    preview_merge_intent,
)
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.auth.dependencies import (
    auth_session_cookie_name,
    auth_session_cookie_secure,
    has_recent_interactive_web_session,
    is_web_cookie_session,
)
from twobrain_rec_server.auth.redirects import safe_account_link_return_path
from twobrain_rec_server.auth.session_epoch import rotate_browser_session_epoch
from twobrain_rec_server.billing.refund_email import build_support_mailto, normalize_support_email
from twobrain_rec_server.cabinet.rendering import (
    account_merge_provider_label,
    render_account_merge_page,
)
from twobrain_rec_server.cabinet.templates import cabinet_html_response
from twobrain_rec_server.cabinet.web_routes.support import (
    PrincipalDependency,
    WebCSRFDependency,
    WebDbDependency,
    WebTenantDependency,
    _csrf_token_for_principal,
)
from twobrain_rec_server.db.models import AccountMergeIntent, ExternalIdentity
from twobrain_rec_server.i18n import current_ui_lang, t
from twobrain_rec_server.product_analytics.browser_context import (
    build_request_browser_provider_context,
)

router = APIRouter(tags=["cabinet-web"])
ACCOUNT_MERGE_RESTART_ERRORS = frozenset(
    {
        "proof_required",
        "merge_preview_stale",
        "merge_intent_expired",
        "merge_restart_required",
    }
)


@dataclass(frozen=True, slots=True)
class AccountMergeBlocker:
    title: str
    detail: str
    action_label: str
    action_href: str
    action_next: str | None = None
    support_reference: str | None = None


def _embedded(request: Request) -> bool:
    return request.url.path.startswith("/desktop/")


def _account_settings_path(*, embedded: bool, result: str, next_path: str | None = None) -> str:
    safe_result = {
        "confirmed",
        "merge_blocked",
        "merge_cancelled",
        "provider_link_denied",
        "provider_link_expired",
        "provider_link_invalid",
        "provider_link_reused",
        "provider_link_unavailable",
        "reauth_required",
    }
    outcome = result if result in safe_result else "provider_link_unavailable"
    query = {"provider_link": outcome}
    if billing_return := safe_account_link_return_path(next_path):
        query["next"] = billing_return
    return f"{'/desktop' if embedded else ''}/settings/account?{urlencode(query)}"


def _account_settings_redirect(request: Request, *, embedded: bool, result: str) -> RedirectResponse:
    return RedirectResponse(
        _account_settings_path(
            embedded=embedded, result=result,
            next_path=request.query_params.get("next")
            if len(request.query_params.getlist("next")) == 1 else None,
        ),
        status_code=303,
    )


def _merge_recovery_result(code: str) -> str:
    if code in {"merge_intent_expired", "expired"}:
        return "provider_link_expired"
    if code in {"merge_already_completed", "merge_idempotency_conflict"}:
        return "provider_link_reused"
    if code == "reauth_required":
        return "reauth_required"
    if code in {
        "merge_confirmation_invalid",
        "merge_intent_not_found",
        "merge_journal_missing",
        "proof_required",
    }:
        return "provider_link_invalid"
    if code in {
        "billing_conflict",
        "calendar_ownership_conflict",
        "deletion_state_conflict",
        "export_in_progress",
        "fair_use_conflict",
        "meeting_owner_conflict",
        "referral_conflict",
        "settings_conflict",
        "upload_in_progress",
        "workspace_ownership_conflict",
        "workspace_role_conflict",
    }:
        return "merge_blocked"
    return "provider_link_unavailable"


def _localized_provider_label(provider_label: str) -> str:
    if current_ui_lang() != "en":
        return provider_label
    return {
        "способ входа": "sign-in method",
        "Яндекс ID": "Yandex ID",
        "Email": "Email",
        "email": "email",
        "VK ID": "VK ID",
    }.get(provider_label, provider_label)


def _error_copy(code: str, *, provider_label: str = "способ входа") -> str:
    display_label = _localized_provider_label(provider_label)
    if current_ui_lang() == "en":
        sentence_label = {
            "email": "Email",
            "sign-in method": "Sign-in method",
        }.get(display_label, display_label)
    else:
        sentence_label = {
            "email": "Email",
            "способ входа": "Способ входа",
        }.get(provider_label, provider_label)
    return {
        "merge_preview_stale": t(
            "Состояние профилей изменилось. Данные не изменены; подключите {provider} заново.",
            "Profile state has changed. No data was modified; please connect {provider} again.",
            provider=display_label,
        ),
        "merge_intent_expired": t(
            "Время подтверждения истекло. Данные не изменены; подключите {provider} заново.",
            "Confirmation timed out. No data was modified; please connect {provider} again.",
            provider=display_label,
        ),
        "merge_restart_required": t(
            "Причина остановки устранена. Данные не изменены; подключите {provider} заново.",
            "The blocking issue has been resolved. No data was modified; please connect {provider} again.",
            provider=display_label,
        ),
        "proof_required": t(
            "Подтверждение больше не действует. Данные не изменены; подключите {provider} заново.",
            "Confirmation is no longer valid. No data was modified; please connect {provider} again.",
            provider=display_label,
        ),
        "reauth_required": t(
            "Для этого действия войдите через подтвержденную веб-сессию и повторите попытку. Данные не изменены.",
            "Please sign in through a verified web session and try again. No data was modified.",
        ),
        "workspace_role_conflict": t(
            "Роли профилей нельзя безопасно совместить автоматически.",
            "Profile roles cannot be safely combined automatically.",
        ),
        "workspace_ownership_conflict": t(
            "Для пространств нельзя безопасно выбрать основного владельца автоматически.",
            "A primary workspace owner cannot be safely selected automatically.",
        ),
        "billing_conflict": t(
            "На втором профиле есть активная оплата.",
            "The other profile has an active billing plan or payment.",
        ),
        "calendar_ownership_conflict": t(
            "Ко второму профилю подключен календарь.",
            "A calendar is connected to the other profile.",
        ),
        "deletion_state_conflict": t(
            "Сейчас идет закрытие профиля или удаление встречи.",
            "Account closure or meeting deletion is currently in progress.",
        ),
        "meeting_owner_conflict": t(
            "Найдена конфликтующая локальная запись встречи.",
            "A conflicting local meeting recording was found.",
        ),
        "referral_conflict": t(
            "На втором профиле есть активное приглашение или ожидающее начисление.",
            "The other profile has an active referral or pending reward.",
        ),
        "fair_use_conflict": t(
            "На втором профиле действует ограничение добросовестного использования.",
            "The other profile has an active fair use restriction.",
        ),
        "settings_conflict": t(
            "В профилях есть одинаковые пользовательские форматы итогов.",
            "Both profiles contain custom AI Notes formats with the same name.",
        ),
        "upload_in_progress": t(
            "Сейчас загружается запись.",
            "A recording upload is currently in progress.",
        ),
        "export_in_progress": t(
            "Сейчас готовится экспорт.",
            "An export is currently in progress.",
        ),
        "merge_blocked": t(
            "{provider} не подключен. Данные не изменены.",
            "{provider} was not connected. No data was modified.",
            provider=sentence_label,
        ),
    }.get(
        code,
        t(
            "{provider} не подключен. Данные не изменены.",
            "{provider} was not connected. No data was modified.",
            provider=sentence_label,
        ),
    )


def _support_reference(intent_id: UUID) -> str:
    digest = sha256(f"account-linking:{intent_id}".encode()).hexdigest()[:12].upper()
    return f"AM-{digest}"


def _configured_support_email(value: str | None) -> str | None:
    address = normalize_support_email(value)
    return address if address == (value or "").strip() else None


def account_merge_blockers(
    blocker_codes: tuple[str, ...],
    *,
    intent_id: UUID,
    embedded: bool,
    support_email: str | None,
    provider_label: str = "способ входа",
) -> tuple[AccountMergeBlocker, ...]:
    account_href = "/desktop/settings/account" if embedded else "/settings/account"
    summaries_href = "/desktop/settings/summaries" if embedded else "/settings/summaries"
    meetings_href = "/desktop/meetings" if embedded else "/meetings"
    fair_use_href = "/desktop/account/fair-use" if embedded else "/account/fair-use"
    calendar_href = (
        "/desktop/settings/integrations/calendar" if embedded else "/settings/integrations/calendar"
    )
    logout_href = "/logout"
    display_label = _localized_provider_label(provider_label)
    self_service = {
        "billing_conflict": (
            t(
                "Данные не изменены. Войдите во второй профиль, завершите активные операции в оплате, затем вернитесь в основной профиль и подключите {provider} заново.",
                "No data was changed. Sign in to the other profile, finish active billing operations, then return to your primary profile and connect {provider} again.",
                provider=display_label,
            ),
            "/billing",
        ),
        "calendar_ownership_conflict": (
            t(
                "Данные не изменены. Войдите во второй профиль, отключите или повторно подтвердите календарь, затем вернитесь в основной профиль и подключите {provider} заново.",
                "No data was changed. Sign in to the other profile, disconnect or re-verify the calendar, then return to your primary profile and connect {provider} again.",
                provider=display_label,
            ),
            calendar_href,
        ),
        "deletion_state_conflict": (
            t(
                "Данные не изменены. Войдите во второй профиль, дождитесь завершения или отмените закрытие профиля, затем вернитесь в основной профиль и подключите {provider} заново.",
                "No data was changed. Sign in to the other profile, wait for completion or cancel account closure, then return to your primary profile and connect {provider} again.",
                provider=display_label,
            ),
            account_href,
        ),
        "settings_conflict": (
            t(
                "Данные не изменены. Войдите во второй профиль, переименуйте или удалите один из совпадающих форматов, затем вернитесь в основной профиль и подключите {provider} заново.",
                "No data was changed. Sign in to the other profile, rename or delete one of the conflicting note formats, then return to your primary profile and connect {provider} again.",
                provider=display_label,
            ),
            summaries_href,
        ),
        "upload_in_progress": (
            t(
                "Данные не изменены. Войдите во второй профиль, дождитесь завершения загрузки, затем вернитесь в основной профиль и подключите {provider} заново.",
                "No data was changed. Sign in to the other profile, wait for the upload to finish, then return to your primary profile and connect {provider} again.",
                provider=display_label,
            ),
            meetings_href,
        ),
        "export_in_progress": (
            t(
                "Данные не изменены. Войдите во второй профиль, дождитесь завершения экспорта, затем вернитесь в основной профиль и подключите {provider} заново.",
                "No data was changed. Sign in to the other profile, wait for the export to finish, then return to your primary profile and connect {provider} again.",
                provider=display_label,
            ),
            meetings_href,
        ),
        "fair_use_conflict": (
            t(
                "Данные не изменены. Войдите во второй профиль, откройте проверку использования и при необходимости подайте апелляцию. После решения вернитесь в основной профиль и подключите {provider} заново.",
                "No data was changed. Sign in to the other profile, open Fair use review, and submit an appeal if needed. Once resolved, return to your primary profile and connect {provider} again.",
                provider=display_label,
            ),
            fair_use_href,
        ),
    }
    support_reasons = {
        "workspace_role_conflict",
        "workspace_ownership_conflict",
        "meeting_owner_conflict",
        "referral_conflict",
    }
    configured_support = _configured_support_email(support_email)
    result: list[AccountMergeBlocker] = []
    for code in blocker_codes:
        action = self_service.get(code)
        if action is not None:
            detail, target_href = action
            login_href = f"/login?{urlencode({'next': target_href, 'error': 'account_linking_other_profile_required'})}"
            result.append(
                AccountMergeBlocker(
                    title=_error_copy(code).removesuffix("."),
                    detail=detail,
                    action_label=t("Войти во второй профиль", "Sign in to the other profile"),
                    action_href=logout_href,
                    action_next=login_href,
                )
            )
            continue
        reason = (
            _error_copy(code, provider_label=provider_label)
            if code in support_reasons
            else t(
                "Текущее состояние профилей не позволяет безопасно подключить {provider} автоматически.",
                "The current state of these profiles does not allow connecting {provider} automatically.",
                provider=display_label,
            )
        )
        if configured_support is not None:
            reference = _support_reference(intent_id)
            query = urlencode(
                {
                    "subject": t(
                        "GRAF: подключение способа входа, номер {ref}",
                        "GRAF: sign-in method linking, reference {ref}",
                        ref=reference,
                    )
                }
            )
            result.append(
                AccountMergeBlocker(
                    title=reason.removesuffix("."),
                    detail=t(
                        "Данные не изменены. Передайте поддержке только номер ниже — email, внутренние идентификаторы и содержимое встреч не нужны.",
                        "No data was changed. Share only the reference below with support — do not send emails, internal IDs, or meeting content.",
                    ),
                    action_label=t("Получить помощь", "Get help"),
                    action_href=f"{build_support_mailto(configured_support)}?{query}",
                    support_reference=reference,
                )
            )
            continue
        result.append(
            AccountMergeBlocker(
                title=reason.removesuffix("."),
                detail=t(
                    "Данные не изменены. Поддержка на этом сервере не настроена; вернитесь в настройки и не повторяйте действие, пока причина не устранена.",
                    "No data was changed. Support is not configured on this server; return to settings and do not retry until the issue is resolved.",
                ),
                action_label=t("Вернуться в настройки", "Back to settings"),
                action_href=account_href,
            )
        )
    return tuple(result)


async def _owned_intent(
    db: AsyncSession,
    *,
    intent_id: UUID,
    principal: AuthenticatedPrincipal,
    tenant_scope: TenantScope,
) -> AccountMergeIntent:
    if principal.session_id is None:
        raise ProblemDetail(
            status=404,
            code="merge_intent_not_found",
            title=t("Предпросмотр не найден", "Preview not found"),
        )
    intent = await db.scalar(
        select(AccountMergeIntent).where(
            AccountMergeIntent.id == intent_id,
            AccountMergeIntent.workspace_id == tenant_scope.workspace_id,
            AccountMergeIntent.survivor_user_id == principal.user_id,
            AccountMergeIntent.initiating_auth_session_id == principal.session_id,
        )
    )
    if intent is None:
        raise ProblemDetail(
            status=404,
            code="merge_intent_not_found",
            title=t("Предпросмотр не найден", "Preview not found"),
        )
    return intent


async def _intent_provider_id(
    db: AsyncSession,
    intent: AccountMergeIntent,
) -> str | None:
    if intent.provider_link_state_id is None:
        return "email_link"
    if intent.source_external_identity_id is None:
        return None
    identity = await db.get(ExternalIdentity, intent.source_external_identity_id)
    if identity is None or identity.user_id != intent.source_user_id:
        return None
    return identity.provider


def _relogin_result(provider_id: str | None) -> str:
    return {
        "email": "email_connected_relogin_required",
        "email_link": "email_connected_relogin_required",
        "email_magic_link": "email_connected_relogin_required",
        "yandex": "yandex_connected_relogin_required",
        "vk": "vk_connected_relogin_required",
    }.get(provider_id, "sign_in_method_connected_relogin_required")


@router.get(
    "/settings/account/merge/{intent_id}",
    response_class=HTMLResponse,
    response_model=None,
    include_in_schema=False,
)
@router.get(
    "/desktop/settings/account/merge/{intent_id}",
    response_class=HTMLResponse,
    response_model=None,
    include_in_schema=False,
)
async def account_merge_page(
    request: Request,
    intent_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    embedded = _embedded(request)
    if db is None:
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_unavailable")
    try:
        intent = await _owned_intent(
            db, intent_id=intent_id, principal=principal, tenant_scope=tenant_scope
        )
        provider_id = await _intent_provider_id(db, intent)
    except ProblemDetail as exc:
        await db.rollback()
        return _account_settings_redirect(
            request,
            embedded=embedded, result=_merge_recovery_result(exc.code)
        )
    except SQLAlchemyError:
        await db.rollback()
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_unavailable")
    if provider_id is None:
        await db.rollback()
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_invalid")
    provider_label = account_merge_provider_label(provider_id)
    preview = None
    error_code = request.query_params.get("error", "")
    error_message = _error_copy(error_code, provider_label=provider_label) if error_code else None
    try:
        preview = await preview_merge_intent(db, intent_id=intent.id)
    except AccountMergeError as exc:
        if exc.durable:
            await db.commit()
        error_code = exc.code
        error_message = _error_copy(exc.code, provider_label=provider_label)
    except SQLAlchemyError:
        await db.rollback()
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_unavailable")
    can_restart = error_code in ACCOUNT_MERGE_RESTART_ERRORS
    return cabinet_html_response(
        render_account_merge_page(
            preview,
            intent_id=intent.id,
            embedded=embedded,
            csrf_token=_csrf_token_for_principal(request, principal, tenant_scope=tenant_scope),
            product_analytics_provider=build_request_browser_provider_context(
                request,
                "settings",
                principal=principal,
                tenant_scope=tenant_scope,
                device_class="desktop_webview" if embedded else "browser",
            ),
            error_message=error_message,
            requires_reauth=error_code == "reauth_required",
            requires_restart=can_restart,
            provider_id=provider_id,
            billing_return_path=request.query_params.get("next")
            if len(request.query_params.getlist("next")) == 1 else None,
            blockers=(
                account_merge_blockers(
                    preview.blocker_codes,
                    intent_id=intent.id,
                    embedded=embedded,
                    support_email=request.app.state.settings.billing_support_email,
                    provider_label=provider_label,
                )
                if preview is not None
                else ()
            ),
        )
    )


async def _confirm(
    request: Request,
    *,
    intent_id: UUID,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    db: AsyncSession | None,
    embedded: bool,
) -> RedirectResponse:
    billing_return = (
        safe_account_link_return_path(request.query_params.get("next"))
        if len(request.query_params.getlist("next")) == 1 else None
    )
    if not has_recent_interactive_web_session(request, principal):
        return _account_settings_redirect(request, embedded=embedded, result="reauth_required")
    if db is None:
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_unavailable")
    try:
        intent = await _owned_intent(
            db, intent_id=intent_id, principal=principal, tenant_scope=tenant_scope
        )
        provider_id = await _intent_provider_id(db, intent)
    except ProblemDetail as exc:
        await db.rollback()
        return _account_settings_redirect(
            request,
            embedded=embedded,
            result=_merge_recovery_result(exc.code),
        )
    except SQLAlchemyError:
        await db.rollback()
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_unavailable")
    if provider_id is None:
        await db.rollback()
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_invalid")
    owned_intent_id = intent.id
    form = await request.form()
    fingerprint = str(form.get("preview_fingerprint") or "")
    idempotency_key = str(form.get("idempotency_key") or "")
    if not fingerprint or not idempotency_key:
        await db.rollback()
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_invalid")
    try:
        await confirm_merge_intent(
            db,
            intent_id=intent.id,
            preview_fingerprint=fingerprint,
            idempotency_key=idempotency_key,
        )
    except AccountMergeError as exc:
        if exc.durable:
            await db.commit()
        else:
            await db.rollback()
        if exc.code in {
            "merge_already_completed",
            "merge_idempotency_conflict",
            "merge_intent_not_found",
            "merge_journal_missing",
        }:
            return _account_settings_redirect(
                request,
                embedded=embedded,
                result=_merge_recovery_result(exc.code),
            )
        recovery_query = {"error": exc.code}
        if billing_return:
            recovery_query["next"] = billing_return
        return RedirectResponse(
            f"{'/desktop' if embedded else ''}/settings/account/merge/{owned_intent_id}?{urlencode(recovery_query)}",
            status_code=303,
        )
    except SQLAlchemyError:
        await db.rollback()
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_unavailable")
    await db.commit()
    account_path = "/desktop/settings/account" if embedded else "/settings/account"
    if billing_return:
        account_path += "?" + urlencode({"next": billing_return})
    response = RedirectResponse(
        "/login?" + urlencode({"next": account_path, "error": _relogin_result(provider_id)}, safe="/"),
        status_code=303,
    )
    response.delete_cookie(
        key=auth_session_cookie_name(request),
        path="/",
        secure=auth_session_cookie_secure(request),
        httponly=True,
        samesite="lax",
    )
    rotate_browser_session_epoch(response, secure=auth_session_cookie_secure(request))
    return response


@router.post(
    "/settings/account/merge/{intent_id}/confirm",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
@router.post(
    "/desktop/settings/account/merge/{intent_id}/confirm",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def confirm_account_merge(
    request: Request,
    intent_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> RedirectResponse:
    return await _confirm(
        request,
        intent_id=intent_id,
        tenant_scope=tenant_scope,
        principal=principal,
        db=db,
        embedded=_embedded(request),
    )


@router.post(
    "/settings/account/merge/{intent_id}/cancel",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
@router.post(
    "/desktop/settings/account/merge/{intent_id}/cancel",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def cancel_account_merge(
    request: Request,
    intent_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> RedirectResponse:
    embedded = _embedded(request)
    if (
        not principal.auth_via_session
        or not is_web_cookie_session(request)
        or getattr(principal, "session_via_billing_handoff", False)
    ):
        return _account_settings_redirect(request, embedded=embedded, result="reauth_required")
    if db is None:
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_unavailable")
    try:
        intent = await _owned_intent(
            db, intent_id=intent_id, principal=principal, tenant_scope=tenant_scope
        )
        await cancel_merge_intent(db, intent_id=intent.id, actor_user_id=principal.user_id)
        await db.commit()
    except ProblemDetail as exc:
        await db.rollback()
        return _account_settings_redirect(
            request,
            embedded=embedded, result=_merge_recovery_result(exc.code)
        )
    except AccountMergeError as exc:
        await db.rollback()
        return _account_settings_redirect(
            request,
            embedded=embedded, result=_merge_recovery_result(exc.code)
        )
    except SQLAlchemyError:
        await db.rollback()
        return _account_settings_redirect(request, embedded=embedded, result="provider_link_unavailable")
    return _account_settings_redirect(request, embedded=embedded, result="merge_cancelled")
