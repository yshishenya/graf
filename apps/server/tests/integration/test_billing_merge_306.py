"""F306: «Автопродление» и «Оплатить следующий период заранее» живут на странице `/billing`.

Состояния соответствуют таблице specs/306-billing-subscription-merge/contracts/page-layout.md.
Все данные синтетические; поставщик платежей не вызывается.
"""

import asyncio
import re
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from tests.integration.test_billing_clarity import owner  # noqa: F401  (фикстура)
from tests.integration.test_billing_clarity import payment_counts, set_subscription
from tests.integration.test_billing_snapshot_306 import _prepare
from tests.fakes.auth_contexts import ORG_ID
from twobrain_rec_server.db.models import BillingPurchaseQuote, UserIdentity


def main_html(client, headers, query=""):
    response = client.get(f"/billing{query}", headers=headers)
    assert response.status_code == 200
    return response.text.split('<main id="cabinet-main"', 1)[1]


def quote_count(client):
    async def run():
        async with client.app_state["sessionmaker"]() as db:
            return await db.scalar(select(func.count()).select_from(BillingPurchaseQuote))
    return asyncio.run(run())


def primary_count(html):
    return html.count("data-billing-primary")


# ---------- T009: предложение готовится на GET только по прежним условиям и только плательщику ----------

def test_resume_quote_prepared_once_for_payer(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_resume_ready")
    before = quote_count(client)
    first = main_html(client, headers)
    second = main_html(client, headers)
    assert quote_count(client) == before + 1
    assert re.search(r'name="resume_quote_id" value="[^"]+"', first)
    assert re.search(r'name="resume_quote_id" value="[^"]+"', second)


@pytest.mark.parametrize("state", [
    "free", "personal_recurring_on", "personal_no_card", "pending_payment",
    "unresolved_renewal", "prepared_renewal",
])
def test_resume_quote_not_prepared_outside_old_conditions(client, owner, state):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, state)
    before = quote_count(client)
    html = main_html(client, headers)
    assert quote_count(client) == before
    assert 'name="resume_quote_id"' not in html


@pytest.mark.parametrize("resolution", ["pending", "unknown", "unknown_pending", "receipt_contact_required"])
def test_resume_quote_not_prepared_for_blocking_resolution(client, owner, resolution):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_resume_ready")
    set_subscription(client, workspace, renewal_resolution=resolution)
    before = quote_count(client)
    html = main_html(client, headers)
    assert quote_count(client) == before
    assert 'name="resume_quote_id"' not in html


def test_non_payer_sees_no_renewal_controls_and_no_quote_is_written(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_resume_ready")
    other_id = uuid4()

    async def add_other_payer():
        async with client.app_state["sessionmaker"]() as db:
            db.add(UserIdentity(id=other_id, organization_id=ORG_ID, external_subject=f"other-{other_id}"))
            await db.commit()
    asyncio.run(add_other_payer())
    set_subscription(client, workspace, billing_owner_id=other_id)
    before = (quote_count(client), payment_counts(client))
    html = main_html(client, headers)
    assert (quote_count(client), payment_counts(client)) == before
    for forbidden in ("/billing/subscription/resume", "/billing/subscription/cancel",
                      "/billing/subscription/early-preview", "resume_quote_id"):
        assert forbidden not in html


# ---------- строка 0: единое условие payment_pending ----------

def _pending_state(client, workspace, kind):
    if kind == "unresolved":
        _prepare(client, workspace, "unresolved_renewal")
    elif kind == "operation":
        _prepare(client, workspace, "pending_payment")
    else:
        _prepare(client, workspace, "personal_resume_ready")
        set_subscription(client, workspace, renewal_resolution=kind)


@pytest.mark.parametrize("kind", ["unresolved", "operation", "pending", "unknown", "unknown_pending"])
def test_payment_pending_hides_every_second_payment_control(client, owner, kind):  # noqa: F811
    workspace, headers = owner
    _pending_state(client, workspace, kind)
    before = payment_counts(client)
    html = main_html(client, headers)
    assert payment_counts(client) == before
    for forbidden in ("Продлить тариф", "Выбрать тариф", "Включить автопродление",
                      "Оплатить следующий период заранее", "/billing/subscription/resume",
                      "/billing/subscription/early-preview", "/billing/checkout?cycle="):
        assert forbidden not in html, forbidden
    assert primary_count(html) == 1
    assert "Проверить оплату" in html or "Проверить результат" in html
    if kind != "unresolved":
        assert "Результат платежа" in html and "Повторно платить не нужно." in html
    # отключение автопродления остаётся доступным
    if kind != "unresolved":
        assert "Отключить автопродление" in html or 'name="expected_authority_version"' not in html


def test_pending_payment_message_shows_known_amount_and_status_link(client, owner):  # noqa: F811
    workspace, headers = owner
    _pending_state(client, workspace, "operation")
    html = main_html(client, headers)
    assert "Результат платежа на <strong>1 000 ₽</strong> еще не подтвержден." in html
    assert 'data-billing-primary href="/billing/checkout/status/INV-CLARITY"' in html
    assert ">Проверить оплату<" in html


def test_pending_payment_message_without_amount_when_not_known(client, owner):  # noqa: F811
    workspace, headers = owner
    _pending_state(client, workspace, "pending")
    html = main_html(client, headers)
    assert "Результат платежа еще не подтвержден." in html
    assert 'data-billing-primary href="/billing/history#billing-help"' in html


# ---------- строки 1, 3, 4, 5: состояния без ожидания ----------

def test_free_plan_keeps_single_primary_choose_plan(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "free")
    html = main_html(client, headers)
    assert html.count("Выбрать тариф") == 1
    assert primary_count(html) == 1
    assert "/billing/subscription/resume" not in html


def test_recurring_on_shows_state_next_charge_cancel_and_early_payment(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_recurring_on")
    html = main_html(client, headers)
    assert "Автопродление включено." in html
    assert "Следующее списание" in html and "Следующая попытка" not in html
    assert "Разрешение на автопродление" not in html
    cancel = re.search(r'<form action="/billing/subscription/cancel".*?</form>', html, re.S).group()
    assert 'name="return_to" value="overview"' in cancel
    assert 'name="expected_authority_version"' in cancel and 'name="csrf_token"' in cancel
    assert "/billing/subscription/resume" not in html
    early = re.search(r'<form action="/billing/subscription/early-preview".*?</form>', html, re.S).group()
    assert 'id="early-promo"' in early and 'name="csrf_token"' in early
    assert primary_count(html) == 1


def test_resume_block_has_unchecked_required_consent_and_same_fields(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_resume_ready")
    html = main_html(client, headers)
    form = re.search(r'<form action="/billing/subscription/resume".*?</form>', html, re.S).group()
    for field in ("csrf_token", "expected_authority_version", "resume_quote_id"):
        assert f'name="{field}"' in form
    consent = re.search(r'<input[^>]*name="resume_consent"[^>]*>', form).group()
    assert "required" in consent and "checked" not in consent
    assert "Разрешаю автоматическое списание по указанной сумме и сроку. Отключить можно здесь." in form
    assert "Следующее списание" in html
    assert html.count("Включить автопродление") >= 2  # подпись блока и кнопка
    assert "Продлить тариф" in html and "Продлить подписку" not in html
    assert primary_count(html) == 1


def test_no_card_has_no_resume_block_but_renew_button(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_no_card")
    html = main_html(client, headers)
    assert "/billing/subscription/resume" not in html
    assert "/billing/subscription/early-preview" not in html
    assert "Автопродление отключено. Автоматических списаний не будет." in html
    assert "Продлить тариф" in html
    assert primary_count(html) == 1


# ---------- строка 8: приостановка ----------

@pytest.mark.parametrize("resolution", ["acceptance_budget", "provider_unavailable",
                                         "catalog_not_approved", "provider_floor"])
def test_suspension_resolutions_explain_and_link_to_support(client, owner, resolution):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_no_card")
    set_subscription(client, workspace, renewal_resolution=resolution)
    html = main_html(client, headers)
    assert "Автопродление приостановлено. Уже оплаченный срок сохранен." in html
    assert 'href="/billing/history#billing-help"' in html


def test_late_success_message_without_pending_payment(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_no_card")
    set_subscription(client, workspace, renewal_resolution="late_success")
    assert "Подтверждение оплаты получено. Доступ обновлен." in main_html(client, headers)


# ---------- строка 9: подготовленное списание ----------

def test_prepared_charge_is_explained_and_early_payment_stays_available(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "prepared_renewal")
    html = main_html(client, headers)
    assert "Подготовлено автоматическое списание на <strong>1 000 ₽</strong>." in html
    assert "При досрочной оплате этот расчет будет отменен." in html
    assert "/billing/subscription/early-preview" in html


# ---------- строка 12: результаты ----------

RESULTS = {
    "cancelled": "Автопродление отключено.",
    "already_cancelled": "Автопродление уже отключено.",
    "resumed": "Автопродление снова включено.",
    "already_active": "Автопродление уже включено.",
    "consent_required": "Подтвердите согласие на автоматическое списание.",
    "method_required": "Автопродление не включено.",
    "conflict": "Тариф изменился. Обновите страницу и проверьте условия заново.",
    "unavailable": "Управление автопродлением временно недоступно.",
    "something_else": "Не удалось изменить автопродление.",
}


@pytest.mark.parametrize("result,message", RESULTS.items())
def test_subscription_result_messages_and_open_block(client, owner, result, message):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_resume_ready")
    if result in {"resumed", "already_active"}:  # старый адрес не должен спорить с текущими фактами
        set_subscription(client, workspace, recurring_allowed=True)
    html = main_html(client, headers, f"?subscription_result={result}")
    assert message in html
    assert re.search(r'<details id="billing-renewal-settings"[^>]* open', html)
    if result == "method_required":
        assert 'href="/billing/payment-method"' in html
    if result == "cancelled":
        assert "Доступ сохранится до окончания оплаченного периода." in html
    assert "Подписка изменилась" not in html


def test_renewal_block_is_closed_without_result(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_recurring_on")
    html = main_html(client, headers)
    assert re.search(r'<details id="billing-renewal-settings"(?![^>]* open)[^>]*>', html)


# ---------- строка 13: досрочная оплата ----------

def test_early_payment_without_verified_email_links_to_confirmation(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_resume_no_email")
    html = main_html(client, headers)
    assert "Подтвердите email для чека" in html
    assert "next=%2Fbilling%2Fsubscription" in html
    assert 'id="early-promo"' not in html
    assert "Подтвердить email" in html


def test_early_payment_error_reopens_block_and_keeps_code(client, owner):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_recurring_on")
    before = payment_counts(client)
    response = client.post("/billing/subscription/early-preview", headers=headers,
                           data={"promo_code": "NOSUCHCODE"})
    assert response.status_code == 409  # как и раньше: ошибка расчёта отвечает 409
    page = response.text.split('<main id="cabinet-main"', 1)[1]
    assert "<h1>Тариф и оплата</h1>" in page
    assert 'value="NOSUCHCODE"' in page
    assert 'role="alert"' in page
    assert re.search(r'<details[^>]*id="billing-early-payment"[^>]* open', page) or \
        re.search(r'<details[^>]* open[^>]*>\s*<summary>Оплатить следующий период заранее', page)
    assert payment_counts(client) == before


@pytest.mark.parametrize("result,recurring", [("cancelled", True), ("already_cancelled", True),
                                              ("resumed", False), ("already_active", False)])
def test_old_result_never_contradicts_current_renewal_state(client, owner, result, recurring):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, "personal_resume_ready")
    set_subscription(client, workspace, recurring_allowed=recurring)
    html = main_html(client, headers, f"?subscription_result={result}")
    assert RESULTS[result] not in html
    assert "Не удалось изменить автопродление. Проверьте текущее состояние" in html


@pytest.mark.parametrize("plan", ["personal", "trial"])
def test_dates_use_viewer_local_calendar_day_and_effective_plan(client, owner, plan):  # noqa: F811
    from datetime import UTC, datetime, timedelta

    from tests.integration.test_billing_clarity import USER_ID
    from twobrain_rec_server.db.models import UserIdentity

    workspace, headers = owner
    cutoff = (datetime.now(UTC) + timedelta(days=30)).replace(hour=23, minute=30, second=0, microsecond=0)

    async def zone():
        async with client.app_state["sessionmaker"]() as db:
            viewer = await db.get(UserIdentity, USER_ID)
            viewer.timezone = "Europe/Istanbul"
            await db.commit()
    asyncio.run(zone())
    values = {"plan_code": plan, "state": plan, "cycle": "year", "recurring_allowed": False}
    if plan == "trial":
        values.update(trial_ends_at=cutoff, paid_through=None)
    else:
        values.update(paid_through=cutoff)
    set_subscription(client, workspace, **values)
    local_day = (cutoff + timedelta(hours=3)).strftime("%d.%m.%Y")
    html = main_html(client, headers)
    if plan == "personal":
        assert f"Оплачено до <strong>{local_day}</strong>" in html
        assert f"Точный срок доступа: {local_day}, 02:30 (UTC+03:00)" in html
    else:
        assert f"Пробный период до <strong>{local_day}</strong>" in html or local_day in html
        assert f"Точный срок пробного периода: {local_day}, 02:30 (UTC+03:00)" in html
    assert "/billing/subscription/resume" not in html
