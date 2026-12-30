from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID

from twobrain_rec_server.auth.redirects import (
    safe_account_link_return_path,
    safe_billing_return_path,
    safe_first_party_path,
)
from twobrain_rec_server.cabinet.templates import render_template, trusted_component_html
from twobrain_rec_server.cabinet.view_models import provider_link_label
from twobrain_rec_server.domain.languages import current_ui_lang
from twobrain_rec_server.i18n import t, t_plural

_PLANNED_LOGIN_PROVIDER_ACTIONS_RU: tuple[dict[str, str | bool], ...] = (
    {"provider": "tbank", "label": "T-Банк ID", "mark": "T", "active": False},
    {"provider": "sber", "label": "Sber ID", "mark": "S", "active": False},
    {"provider": "gosuslugi", "label": "Госуслуги", "mark": "Г", "active": False},
    {"provider": "alfa", "label": "Alfa ID", "mark": "A", "active": False},
)

_PLANNED_LOGIN_PROVIDER_ACTIONS_EN: tuple[dict[str, str | bool], ...] = (
    {"provider": "tbank", "label": "T-Bank ID", "mark": "T", "active": False},
    {"provider": "sber", "label": "Sber ID", "mark": "S", "active": False},
    {"provider": "gosuslugi", "label": "Gosuslugi", "mark": "G", "active": False},
    {"provider": "alfa", "label": "Alfa ID", "mark": "A", "active": False},
)

_PLANNED_LOGIN_PROVIDER_ACTIONS = _PLANNED_LOGIN_PROVIDER_ACTIONS_RU


def _planned_login_provider_actions() -> tuple[dict[str, str | bool], ...]:
    return (
        _PLANNED_LOGIN_PROVIDER_ACTIONS_EN
        if current_ui_lang() == "en"
        else _PLANNED_LOGIN_PROVIDER_ACTIONS_RU
    )


def _billing_return_for_auth(next_path: str) -> str | None:
    direct = safe_billing_return_path(next_path)
    if direct:
        return direct
    parsed = urlsplit(next_path)
    if parsed.path not in {"/settings/account", "/desktop/settings/account"} or parsed.fragment:
        return None
    query = parse_qsl(parsed.query, keep_blank_values=True)
    return safe_billing_return_path(query[0][1]) if len(query) == 1 and query[0][0] == "next" else None


def _login_provider_actions(providers: list, *, next_path: str) -> list[dict[str, str | bool]]:
    active_actions: dict[str, dict[str, str | bool]] = {}
    safe_next = _safe_browser_next_path(next_path)
    for provider in providers:
        provider_id = str(getattr(provider, "provider", "") or "").strip()
        if not provider_id or not bool(getattr(provider, "enabled", True)):
            continue
        if provider_id == "telegram":
            continue
        label = provider_link_label(
            provider_id,
            fallback=str(getattr(provider, "label", "") or provider_id),
        )
        mark = _login_provider_mark(provider_id, label)
        active = provider_id in {"yandex", "vk"}
        if not active:
            continue
        action: dict[str, str | bool] = {
            "provider": provider_id,
            "oauth_provider": provider_id,
            "oauth_auth_provider": "",
            "label": label,
            "mark": mark,
            "active": active,
            "href": f"/login/{provider_id}/start?{urlencode({'next': safe_next})}",
        }
        active_actions[provider_id] = action

    planned_actions = _planned_login_provider_actions()
    actions = [
        active_actions[provider_id]
        for provider_id in ("yandex", "vk")
        if provider_id in active_actions
    ]
    actions.extend(dict(action) for action in planned_actions[:2])
    if "vk" in active_actions:
        actions.extend(
            [
                {
                    "provider": "mail_ru",
                    "oauth_provider": "vk",
                    "oauth_auth_provider": "mail_ru",
                    "label": "Mail.ru",
                    "mark": "@",
                    "active": True,
                    "href": f"/login/vk/start?{urlencode({'next': safe_next, 'auth_provider': 'mail_ru'})}",
                },
                {
                    "provider": "ok_ru",
                    "oauth_provider": "vk",
                    "oauth_auth_provider": "ok_ru",
                    "label": t("Одноклассники", "OK"),
                    "mark": "OK",
                    "active": True,
                    "href": f"/login/vk/start?{urlencode({'next': safe_next, 'auth_provider': 'ok_ru'})}",
                },
            ]
        )
    actions.extend(dict(action) for action in planned_actions[2:])
    return actions


def _split_provider_actions(
    actions: list[dict[str, str | bool]],
) -> tuple[list[dict[str, str | bool]], list[dict[str, str | bool]]]:
    """Рабочие способы входа и те, что только запланированы (не кнопки)."""
    active = [action for action in actions if action["active"]]
    planned = [action for action in actions if not action["active"]]
    return active, planned


def _login_methods_sentence(active: list[dict[str, str | bool]]) -> str:
    labels = [str(action["label"]) for action in active]
    if not labels:
        return t("Войти можно по коду из письма.", "You can sign in with a one-time email code.")
    joined = ", ".join(labels)
    return t(
        "Войти можно через {methods} или по коду из письма.",
        "You can sign in with {methods} or a one-time email code.",
        methods=joined,
    )


def email_code_ttl_seconds(request: object) -> int | None:
    """Реальный срок действия кода: тот же, что у состояния входа и письма."""
    app = getattr(request, "app", None)
    settings = getattr(getattr(app, "state", None), "settings", None)
    value = getattr(settings, "auth_callback_state_ttl_seconds", None)
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _ru_plural(number: int, one: str, few: str, many: str) -> str:
    if 11 <= number % 100 <= 14:
        return many
    last = number % 10
    if last == 1:
        return one
    if 2 <= last <= 4:
        return few
    return many


def _code_ttl_label(seconds: int | None) -> str | None:
    if not seconds:
        return None
    minutes = max(1, seconds // 60)
    if minutes < 60:
        return f"{minutes} {t_plural(minutes, 'минуту', 'минуты', 'минут', 'minute', 'minutes')}"
    hours = minutes // 60
    rest = minutes % 60
    hours_label = f"{hours} {t_plural(hours, 'час', 'часа', 'часов', 'hour', 'hours')}"
    if not rest:
        return hours_label
    rest_label = f"{rest} {t_plural(rest, 'минуту', 'минуты', 'минут', 'minute', 'minutes')}"
    return f"{hours_label} {rest_label}"


def _login_provider_mark(provider_id: str, label: str) -> str:
    marks = {
        "yandex": "Y" if current_ui_lang() == "en" else "Я",
        "vk": "VK",
    }
    return marks.get(provider_id, label[:2].upper())


def render_login_page(
    *,
    workspace_id: UUID | None,
    providers: list,
    next_path: str = "/meetings",
    error: str | None = None,
    invitation_flow: bool = False,
    recovery_mode: bool = False,
    email_value: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    public_analytics: dict[str, object] | None = None,
) -> str:
    safe_next = _safe_browser_next_path(next_path)
    embedded = safe_next.startswith("/desktop/")
    provider_actions = _login_provider_actions(providers, next_path=safe_next)
    if recovery_mode:
        provider_actions = [action for action in provider_actions if action["active"]]
    active_providers, planned_providers = _split_provider_actions(provider_actions)
    success_result = error in {
        "email_connected_relogin_required",
        "yandex_connected_relogin_required",
        "vk_connected_relogin_required",
        "sign_in_method_connected_relogin_required",
    }
    message_heading = (
        t("Подключение завершено", "Connection complete")
        if success_result
        else t("Не удалось продолжить", "Could not continue")
    )
    content = render_template(
        "cabinet/auth/login.html",
        workspace_configured=workspace_id is not None,
        providers=provider_actions,
        active_providers=active_providers,
        planned_providers=planned_providers,
        login_methods_sentence=_login_methods_sentence(active_providers),
        next_path=safe_next,
        billing_return_path=_billing_return_for_auth(safe_next),
        signup_href=f"/sign-up?{urlencode({'next': safe_next})}",
        login_href=f"/login?{urlencode({'next': safe_next})}",
        invitation_flow=invitation_flow,
        recovery_mode=recovery_mode,
        embedded=embedded,
        email_value=email_value or "",
        error_message=_login_error_message(error),
        message_kind="success" if success_result else "error",
        message_heading=message_heading,
    )
    return _standalone_page(
        t("Вход", "Sign in"),
        content,
        product_analytics_provider=product_analytics_provider,
        public_analytics=public_analytics,
    )


def render_signup_page(
    *,
    workspace_id: UUID | None,
    providers: list,
    next_path: str = "/meetings",
    error: str | None = None,
    mode: str | None = None,
    email_value: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    public_analytics: dict[str, object] | None = None,
) -> str:
    safe_next = _safe_browser_next_path(next_path)
    email_mode = str(mode or "").lower() == "email"
    provider_actions = _login_provider_actions(providers, next_path=safe_next)
    active_providers, planned_providers = _split_provider_actions(provider_actions)
    content = render_template(
        "cabinet/auth/signup.html",
        workspace_configured=workspace_id is not None,
        providers=provider_actions,
        active_providers=active_providers,
        planned_providers=planned_providers,
        next_path=safe_next,
        email_mode=email_mode,
        email_value=email_value or "",
        error_message=_login_error_message(error),
        login_href=f"/login?{urlencode({'next': safe_next})}",
        signup_href=f"/sign-up?{urlencode({'next': safe_next})}",
        signup_email_href=f"/sign-up?{urlencode({'next': safe_next, 'mode': 'email'})}",
    )
    return _standalone_page(
        t("Регистрация", "Sign up"),
        content,
        product_analytics_provider=product_analytics_provider,
        public_analytics=public_analytics,
    )


def render_email_code_page(
    *,
    email: str,
    state_nonce: str,
    next_path: str,
    dev_code: str | None = None,
    error: str | None = None,
    flow: str = "login",
    csrf_token: str | None = None,
    code_ttl_seconds: int | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    public_analytics: dict[str, object] | None = None,
) -> str:
    safe_next = _safe_browser_next_path(next_path)
    link_flow = flow in {"link", "desktop_link"}
    link_base_path = "/desktop/settings/account" if flow == "desktop_link" else "/settings/account"
    if link_flow:
        safe_next = safe_account_link_return_path(safe_next) or link_base_path
    billing_return_path = _billing_return_for_auth(safe_next)
    account_return_path = billing_return_path or safe_account_link_return_path(safe_next)
    link_query = "?" + urlencode({"next": account_return_path}) if account_return_path else ""
    verify_path = (
        f"{link_base_path}/email-link/verify{link_query}"
        if link_flow
        else ("/sign-up/email/verify" if flow == "signup" else "/login/email/verify")
    )
    resend_path = (
        f"{link_base_path}/email-link/start{link_query}"
        if link_flow
        else ("/sign-up/email/start" if flow == "signup" else "/login/email/start")
    )
    back_path = link_base_path if link_flow else ("/sign-up" if flow == "signup" else "/login")
    invitation_flow = flow == "share_invitation"
    can_verify = bool(state_nonce) and error not in {
        "auth_rate_limited",
        "email_code_invalid",
        "email_code_expired",
    }
    message_heading = {
        "auth_rate_limited": t("Слишком много попыток", "Too many attempts"),
        "email_delivery_unavailable": t("Почта временно недоступна", "Email delivery temporarily unavailable"),
        "email_invalid": t("Проверьте email", "Check your email"),
        "email_code_wrong": t("Код введен неверно", "Incorrect code"),
        "email_code_expired": t("Код истек", "Code expired"),
    }.get(error, t("Код не принят", "Code not accepted"))
    page_title = (
        t("Запросите новый код", "Request a new code")
        if not can_verify
        else (
            t("Откройте итоги встречи", "Open meeting AI Notes")
            if invitation_flow
            else (
                t("Подтвердите email для подключения", "Verify email to connect")
                if link_flow
                else (
                    t("Подтвердите почту", "Verify your email")
                    if flow == "signup"
                    else t("Подтвердите вход", "Verify sign-in")
                )
            )
        )
    )
    subtitle = (
        t("Исправьте email и запросите новый код.", "Update your email address and request a new code.")
        if error == "email_invalid"
        else t("Запросите новый одноразовый код, чтобы продолжить.", "Request a new one-time code to continue.")
        if not can_verify
        else (
            t(
                "Проверьте {email}: мы отправили 6-значный код. Если аккаунта GRAF еще нет, он создастся автоматически.",
                "Check {email}: we sent a 6-digit code. If you don't have a GRAF account yet, one will be created automatically.",
                email=email,
            )
            if invitation_flow
            else (
                t(
                    "Проверьте {email}: мы отправили 6-значный код для создания аккаунта.",
                    "Check {email}: we sent a 6-digit code to create your account.",
                    email=email,
                )
                if flow == "signup"
                else (
                    t(
                        "Проверьте {email}: мы отправили 6-значный код для подключения к текущему профилю.",
                        "Check {email}: we sent a 6-digit code to link it to your current account.",
                        email=email,
                    )
                    if link_flow
                    else t(
                        "Проверьте {email}: мы отправили 6-значный код для входа.",
                        "Check {email}: we sent a 6-digit sign-in code.",
                        email=email,
                    )
                )
            )
        )
    )
    content = render_template(
        "cabinet/auth/email_code.html",
        page_title=page_title,
        subtitle=subtitle,
        verify_path=verify_path,
        resend_path=resend_path,
        back_href=f"{back_path}?{urlencode({'next': safe_next})}",
        billing_return_path=billing_return_path,
        email=email,
        state_nonce=state_nonce,
        next_path=safe_next,
        csrf_token=csrf_token,
        dev_code=dev_code,
        error_message=_login_error_message(error, link_flow=link_flow),
        message_heading=message_heading,
        embedded_code_panel=flow == "desktop_link",
        can_verify=can_verify,
        code_ttl_label=_code_ttl_label(code_ttl_seconds),
        retry_requires_email=not bool(email),
    )
    return _standalone_page(
        t("Код входа", "Sign-in code"),
        content,
        product_analytics_provider=product_analytics_provider,
        public_analytics=public_analytics,
    )


def _standalone_page(
    title: str,
    content: str,
    *,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    public_analytics: dict[str, object] | None = None,
) -> str:
    """Render one auth page.

    ``public_analytics`` carries the consent-based measurement of the public
    surfaces (FR-027). Sign-up and login are public pages with a credential form,
    so the context is built by the public builder: it authorises the first-party
    relay and withholds the external counter, which is why a visitor's decision
    can never hand a typed value to a third-party script.
    """
    return render_template(
        "cabinet/base.html",
        title=title,
        surface_mode="auth",
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        public_analytics=public_analytics,
        content=trusted_component_html(content, source="auth.shell"),
    )


def _safe_browser_next_path(value: str | None) -> str:
    return safe_first_party_path(value) or "/meetings"


def _login_error_message(error: str | None, *, link_flow: bool = False) -> str | None:
    if not error or error == "missing_auth_context":
        # Штатный переход на страницу входа без сессии не является ошибкой и
        # не должен пугать нового пользователя красным баннером.
        return None
    if error == "ambiguous_email_recovery_required" and link_flow:
        return t(
            "Этот email связан с несколькими профилями. Вернитесь в настройки и "
            "подтвердите другой уже подключенный способ входа — например, Яндекс ID или VK.",
            "This email is linked to multiple accounts. Return to settings and verify "
            "another connected sign-in method, such as Yandex ID or VK ID.",
        )
    messages = {
        "missing_auth_context": t("Нужен вход, чтобы открыть кабинет встреч.", "Sign in to open your meetings workspace."),
        "auth_handoff_invalid": t("Не удалось безопасно открыть тарифы. Войдите еще раз.", "Could not securely open billing plans. Please sign in again."),
        "auth_handoff_session_invalid": t("Сессия приложения истекла. Войдите снова.", "Your app session expired. Please sign in again."),
        "auth_handoff_expired": t("Ссылка из приложения истекла. Войдите снова.", "The link from the app has expired. Please sign in again."),
        "account_linking_other_profile_required": t(
            "Войдите способом второго профиля, чтобы устранить причину. После этого вернитесь в основной профиль и повторите подключение способа входа.",
            "Sign in with the other account first to resolve this conflict, then return to your primary account and try linking the sign-in method again.",
        ),
        "email_connected_relogin_required": t("Email подключен к текущему профилю. Войдите снова любым сохраненным способом.", "Email is linked to your current account. Sign in again using any connected method."),
        "yandex_connected_relogin_required": t("Яндекс ID подключен к текущему профилю. Войдите снова любым сохраненным способом.", "Yandex ID is linked to your current account. Sign in again using any connected method."),
        "vk_connected_relogin_required": t("VK ID подключен к текущему профилю. Войдите снова любым сохраненным способом.", "VK ID is linked to your current account. Sign in again using any connected method."),
        "sign_in_method_connected_relogin_required": t("Способ входа подключен к текущему профилю. Войдите снова любым сохраненным способом.", "Sign-in method linked to your current account. Sign in again using any connected method."),
        "auth_session_invalid": t("Сессия не найдена. Войдите снова.", "Session not found. Please sign in again."),
        "auth_session_expired": t("Сессия истекла. Войдите снова.", "Your session expired. Please sign in again."),
        "device_revoked": t("Доступ этого устройства отозван. Войдите с доверенного браузера.", "Access for this device has been revoked. Sign in from a trusted browser."),
        "workspace_required": t("Вход пока не настроен на сервере. Обратитесь к администратору GRAF.", "Sign-in is not configured on this server yet. Contact your GRAF administrator."),
        "provider_missing": t("Этот способ входа не настроен.", "This sign-in method is not configured."),
        "provider_disabled": t("Этот способ входа выключен политикой кабинета.", "This sign-in method is disabled by workspace policy."),
        "callback_denied": t("Провайдер не подтвердил вход. Начните вход заново или выберите другой способ.", "The provider did not approve sign-in. Try again or choose another method."),
        "callback_state_invalid": t("Ссылка входа недействительна. Начните вход заново.", "This sign-in link is invalid. Please start again."),
        "callback_state_expired": t("Ссылка входа истекла. Начните вход заново.", "This sign-in link has expired. Please start again."),
        "callback_state_reused": t("Эта ссылка входа уже использована. Начните вход заново.", "This sign-in link has already been used. Please start again."),
        "provider_unavailable": t("Провайдер временно недоступен. Попробуйте снова или выберите другой способ входа.", "This sign-in provider is temporarily unavailable. Try again or use another method."),
        "provider_future": t("Этот способ входа появится позже. Сейчас используйте вход по email.", "This sign-in method is coming soon. Please sign in with email for now."),
        "auth_dependency_unavailable": t("Сервис входа временно недоступен.", "Sign-in service is temporarily unavailable."),
        "email_invalid": t("Введите корректный email.", "Enter a valid email address."),
        "ambiguous_email_recovery_required": t(
            "Этот email связан с несколькими профилями. Вход по коду заблокирован, чтобы не открыть чужие встречи. Войдите ниже через уже подключенный Яндекс ID или VK: GRAF откроет настройки, где можно безопасно подключить email.",
            "This email is associated with multiple accounts. Code sign-in is blocked to protect meeting privacy. Sign in below using an already linked Yandex ID or VK ID to safely connect this email in settings.",
        ),
        "ambiguous_email_recovery_unavailable": t(
            "Этот email связан с несколькими профилями, поэтому вход по коду заблокирован. Яндекс ID и VK сейчас недоступны — обратитесь к администратору GRAF, чтобы безопасно восстановить доступ.",
            "This email is associated with multiple accounts, so code sign-in is blocked. Yandex ID and VK ID are currently unavailable — contact your GRAF administrator to safely recover access.",
        ),
        "email_start_unavailable": t("Не удалось начать вход по email. Проверьте адрес, выберите другой способ входа или зарегистрируйтесь.", "Could not start email sign-in. Check the address, try another sign-in method, or sign up."),
        "email_delivery_unavailable": t("Почтовая доставка временно недоступна. Попробуйте запросить код еще раз.", "Email delivery is temporarily unavailable. Try requesting a new code."),
        "auth_rate_limited": t("Слишком много попыток. Попробуйте снова через несколько минут.", "Too many attempts. Please try again in a few minutes."),
        "email_code_wrong": t("Проверьте цифры и попробуйте еще раз. После трех неверных попыток код блокируется.", "Check the digits and try again. The code locks after three failed attempts."),
        "workspace_enrollment_required": t("Регистрация в этом кабинете закрыта. Попросите администратора выслать приглашение.", "Registration is closed for this workspace. Ask your administrator for an invitation."),
        "email_code_invalid": t("Код не подошел и больше не действует. Запросите новый код.", "This code is invalid and no longer active. Request a new code."),
        "email_code_expired": t("Код истек. Запросите новый код.", "This code has expired. Request a new code."),
        "share_invitation_email_required": t("Введите email, на который пришло приглашение.", "Enter the email address that received this invitation."),
        "share_invitation_unavailable": t("Приглашение больше недоступно. Запросите новое.", "This invitation is no longer available. Ask for a new one."),
        "share_recipient_mismatch": t("Этот аккаунт не совпадает с приглашенным адресом. Войдите с другим аккаунтом.", "This account does not match the invited email address. Sign in with another account."),
        "auth_session_mismatched": t("Сессия входа не привязана к этому устройству. Попробуйте войти снова.", "This sign-in session is not linked to this device. Please try signing in again."),
    }
    return messages.get(error, t("Не удалось открыть сессию кабинета. Попробуйте войти снова.", "Could not start a workspace session. Please try signing in again."))
