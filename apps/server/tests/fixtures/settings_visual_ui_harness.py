"""Synthetic settings preview; production templates, no database or external writes."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Request
from fastapi.responses import HTMLResponse

from tests.fixtures.calendar_visual_ui_harness import app
from twobrain_rec_server.auth.workspace_onboarding import (
    WorkspaceAccessView,
    WorkspaceJoinOfferView,
)
from twobrain_rec_server.billing.catalog import plan_descriptor
from twobrain_rec_server.cabinet.rendering import (
    _page_shell,
    render_provider_link_settings_page,
    render_settings_page,
)
from twobrain_rec_server.cabinet.templates import render_template
from twobrain_rec_server.cabinet.user_time import apply_user_time_preference
from twobrain_rec_server.cabinet.view_models import (
    AccountDeviceView,
    AccountProfileView,
    AccountProviderView,
    AccountSessionView,
    AccountSettingsSurface,
    ProviderLinkSettingsSurface,
    ProviderLinkStartOption,
)


@app.middleware("http")
async def synthetic_settings_scope(request, call_next):
    apply_user_time_preference(user_id=UUID(int=1), workspace_id=UUID(int=4), session_id="synthetic", timezone="UTC")
    return await call_next(request)


@app.get("/settings", response_class=HTMLResponse)
@app.get("/desktop/settings", response_class=HTMLResponse)
@app.get("/settings/{category}", response_class=HTMLResponse)
@app.get("/desktop/settings/{category}", response_class=HTMLResponse)
def settings_preview(request: Request, category: str = "overview"):
    now = datetime.now(UTC)
    profile = AccountProfileView(
        "Александра — тестовый профиль",
        "alexandra@example.test",
        theme=request.query_params.get("theme", "dark"),
    )
    embedded = request.url.path.startswith("/desktop")
    if category == "upload-preview":
        return HTMLResponse(
            '<link rel="stylesheet" href="/static/cabinet/cabinet.css">'
            '<script defer src="/static/cabinet/cabinet.js"></script>'
            + render_template(
                "cabinet/fragments/manual_upload.html",
                embedded=embedded,
                upload_available=True,
                upload_endpoint="/synthetic-upload",
                detail_base_path="/meetings/",
                media_accept="audio/*",
            )
        )
    if category == "billing":
        from types import SimpleNamespace

        free = request.query_params.get("plan") == "free"
        payments_on = request.query_params.get("payments") != "off"
        return HTMLResponse(
            _page_shell(
                "Тариф и оплата",
                embedded=embedded,
                active_nav="settings",
                settings_active="billing",
                profile=profile,
                csrf_token="synthetic-csrf",
                content_template="cabinet/pages/billing_overview_content.html",
                plan=plan_descriptor("free" if free else "personal"),
                plan_code="free" if free else "personal",
                billing_data_available=request.query_params.get("mode") != "unavailable",
                billing_owner=True,
                billing_role="owner",
                billing_enabled=payments_on,
                catalog_ready=True,
                processing_used_label="0 мин 0 сек" if free else "2 ч 15 мин",
                free_processing_limit_label="300 минут",
                current_price_label="0 ₽" if free else "10 000 ₽",
                current_cycle_label="без оплаты" if free else "в год",
                next_charge_amount_label=None if free else "12 500 ₽",
                paid_through_label=None if free else "03.01.2028, 14:19 (UTC+05:00)",
                paid_through_short_label=None if free else "03.01.2028",
                renewal_allowed=False,
                method_available=not free and payments_on,
                method_present=not free,
                payment_method_label=None if free else "•••• 4242",
                resume_quote_id=None if free else "synthetic-resume-quote",
                resume_next_charge_amount_label=None if free else "12 500 ₽",
                resume_charge_label=None if free else "31.12.2027, 14:19 (UTC+05:00)",
                resume_payment_method_label=None if free else "•••• 4242",
                manual_checkout_url="/billing/checkout?cycle=year",
                subscription=None if free else SimpleNamespace(state="active", recurring_authority_version=2, renewal_resolution=None),
                storage_used=127_880_000 if free else 1_110_000_000,
                storage_capacity=250_000_000 if free else 10_000_000_000,
                storage_used_label="127,88 МБ" if free else "1,11 ГБ",
                storage_capacity_label="250 МБ" if free else "10 ГБ",
                selected_package_count=1,
                storage_return_to="overview",
                storage_options=[] if free else [
                    {"package_count": 0, "label": "5 ГБ", "addon_label": "0 ₽", "total_label": "10 000 ₽", "cycle_label": "год"},
                    {"package_count": 1, "label": "10 ГБ", "addon_label": "2 500 ₽", "total_label": "12 500 ₽", "cycle_label": "год"},
                    {"package_count": 2, "label": "15 ГБ", "addon_label": "5 000 ₽", "total_label": "15 000 ₽", "cycle_label": "год"},
                ],
                latest_invoice_summary=None if free else {
                    "safe_number": "INV-SYNTHETIC",
                    "amount_label": "12 500 ₽",
                    "status_label": "Оплачен",
                    "created_at_label": "04.10.2026, 04:07 (UTC+05:00)",
                },
                trial_state="eligible" if free else "unavailable",
            )
        )
    if category == "provider-links":
        return HTMLResponse(
            render_provider_link_settings_page(
                ProviderLinkSettingsSurface(
                    link_state_id=UUID(int=7),
                    provider_label="VK",
                    status="callback_verified",
                    status_label="Провайдер подтверждён — подтвердите подключение в GRAF",
                    can_confirm=True,
                ),
                embedded=embedded,
                profile=profile,
                csrf_token="synthetic-csrf",
            )
        )
    surface = AccountSettingsSurface(
        profile=profile,
        providers=(AccountProviderView("email", "Email", "Подключен", True, now),),
        devices=(
            AccountDeviceView(UUID(int=1), "macOS", "2026.09.06.1", "Активно", now, True, False),
            AccountDeviceView(
                UUID(int=2),
                "MacBook Pro — рабочий компьютер",
                "2026.09.05.1",
                "Активно",
                now,
                False,
                True,
            ),
        ),
        sessions=(
            AccountSessionView(
                UUID(int=3),
                "Email",
                "Активна",
                now,
                now + timedelta(days=1),
                True,
                False,
                client_label="GRAF для macOS",
                client_detail="Версия 2026.12.20",
                issued_label="20.12.2026, 10:00 (UTC)",
                last_seen_label="20.12.2026, 19:00 (UTC)",
                expires_label="21.12.2026, 19:00 (UTC)",
                last_seen_short="сегодня",
                active=True,
            ),
            AccountSessionView(
                UUID(int=8),
                "Email",
                "Активна",
                now - timedelta(days=2),
                now + timedelta(days=5),
                False,
                True,
                client_label="Chrome на macOS",
                client_detail="Веб-кабинет",
                issued_label="18.12.2026, 14:20 (UTC)",
                last_seen_label="20.12.2026, 18:10 (UTC)",
                expires_label="25.12.2026, 14:20 (UTC)",
                last_seen_short="сегодня",
                active=True,
            ),
        ),
    )
    if request.query_params.get("mode") == "unavailable":
        surface = AccountSettingsSurface(unavailable=True)
    return HTMLResponse(
        render_settings_page(
            category=category,
            embedded=request.url.path.startswith("/desktop"),
            profile=profile,
            account_surface=surface,
            csrf_token="synthetic-csrf",
            provider_link_options=(
                ProviderLinkStartOption("yandex", "Яндекс ID"),
                ProviderLinkStartOption("vk", "VK ID"),
                ProviderLinkStartOption("telegram", "Telegram"),
            ),
            workspace_spaces=(
                WorkspaceAccessView(UUID(int=4), "Личное пространство", "personal", "owner", True),
                WorkspaceAccessView(
                    UUID(int=5), "Команда исследований и развития", "organization", "member", False
                ),
            ),
            workspace_join_offers=(
                WorkspaceJoinOfferView(
                    UUID(int=6), "Тестовая команда", "member", now + timedelta(days=1)
                ),
            ),
            device_revoke_result=request.query_params.get("device_revoke"),
            profile_result=request.query_params.get("profile"),
            account_close_result=request.query_params.get("account_close"),
        )
    )


@app.get("/referrals", response_class=HTMLResponse)
def synthetic_referrals(request: Request):
    profile = AccountProfileView(
        "Александра — тестовый профиль",
        "alexandra@example.test",
        theme=request.query_params.get("theme", "dark"),
    )
    return HTMLResponse(
        _page_shell(
            "Пригласить друзей",
            embedded=False,
            active_nav="settings",
            settings_active="referrals",
            profile=profile,
            csrf_token="synthetic-csrf",
            content_template="cabinet/pages/referrals_content.html",
            referral_issued=True,
            referral_issue_result=None,
            referral_link="https://graf.example.test/r/synthetic-bonus-link",
            referral_expires_at_label="01.07.2027, 12:00 (UTC+05:00)",
            referral_credited_days=30,
            referral_pending_days=7,
            referral_history=[
                {"number": 2, "status_label": "Оплата подтверждена, бонус ожидает 14 дней", "reward_days": 7, "updated_label": "18.12.2026", "risk_review": False},
                {"number": 1, "status_label": "Бонус применен", "reward_days": 30, "updated_label": "02.11.2026", "risk_review": False},
            ],
            support_mailto="mailto:support@example.test",
        )
    )


@app.get("/account/fair-use", response_class=HTMLResponse)
@app.get("/desktop/account/fair-use", response_class=HTMLResponse)
def synthetic_fair_use(request: Request):
    embedded = request.url.path.startswith("/desktop")
    profile = AccountProfileView(
        "Александра — тестовый профиль",
        "alexandra@example.test",
        theme=request.query_params.get("theme", "dark"),
    )
    return HTMLResponse(
        _page_shell(
            "Проверка добросовестного использования",
            embedded=embedded,
            active_nav="settings",
            settings_active="fair-use",
            profile=profile,
            csrf_token="synthetic-csrf",
            content_template="cabinet/pages/fair_use_content.html",
            reviews=[],
            unavailable=False,
            fair_use_result=None,
            support_mailto="mailto:support@example.test",
            appeal_base_path="/desktop/account/fair-use" if embedded else "/account/fair-use",
        )
    )


@app.get("/api/v1/cabinet/summary-templates")
def synthetic_summary_formats():
    return {
        "actor": str(UUID(int=1)), "workspace": str(UUID(int=4)),
        "can_manage_default": True, "default_template_key": "graf-auto-v1", "personal": [{
            "template_id": str(UUID(int=20)), "template_key": "synthetic", "version": 1,
            "name": "Планёрка команды", "purpose": "Решения и следующие шаги",
            "sections": ["summary", "action_items"], "output_language": "ru", "detail_level": "standard",
        }],
    }
