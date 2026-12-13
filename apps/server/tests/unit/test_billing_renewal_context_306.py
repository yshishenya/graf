"""F306 T003: общая сборка данных автопродления равна «золотому» контексту прежней страницы «Подписка».

Эталон снят с `billing_subscription_page` до рефакторинга (8 синтетических состояний);
даты заменены на DATE, номер предложения на QUOTE. Названия трёх ключей, смысл которых
на странице «Тариф и оплата» другой, отличаются: см. RENAMED.
"""

import asyncio
import re
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from tests.integration.test_billing_clarity import owner  # noqa: F401  (фикстура)
from tests.integration.test_billing_snapshot_306 import STATES, _prepare
from tests.unit.test_billing_money_path_e2e import USER_ID
from twobrain_rec_server.billing.entitlements import effective_plan_code
from twobrain_rec_server.cabinet.web_routes import billing as routes
from twobrain_rec_server.db.models import WorkspaceSubscription

# старое имя на странице «Подписка» -> имя в общем контексте
RENAMED = {
    "payment_method_label": "resume_payment_method_label",
    "next_charge_amount_label": "resume_next_charge_amount_label",
    "receipt_contact_action_url": "early_receipt_contact_action_url",
}
_ACCOUNT = "/settings/account?next=%2Fbilling%2Fsubscription#account-providers-title"
_NONE = dict(
    resume_quote_id=None, early_preview_error=None, early_promo_code="",
    pending_charge_amount_label=None, prepared_charge_amount_label=None, pending_payment_url=None,
    payment_method_label=None, receipt_contact_action_url=_ACCOUNT,
)
GOLDEN = {
    "free": dict(_NONE, resume_charge_label=None, method_available=False, next_charge_amount_label=None),
    "personal_recurring_on": dict(_NONE, resume_charge_label="DATE", method_available=True,
                                  next_charge_amount_label="1 000 ₽"),
    "personal_resume_ready": dict(_NONE, resume_charge_label="DATE", method_available=True,
                                  next_charge_amount_label="1 000 ₽", resume_quote_id="QUOTE"),
    "personal_no_card": dict(_NONE, resume_charge_label="DATE", method_available=False,
                             next_charge_amount_label="1 000 ₽"),
    "personal_resume_no_email": dict(_NONE, resume_charge_label="DATE", method_available=True,
                                     next_charge_amount_label="1 000 ₽", resume_quote_id="QUOTE"),
    "pending_payment": dict(_NONE, resume_charge_label="DATE", method_available=True,
                            next_charge_amount_label="1 000 ₽", pending_charge_amount_label="1 000 ₽",
                            pending_payment_url="/billing/checkout/status/INV-CLARITY"),
    "unresolved_renewal": dict(
        _NONE, method_available=True, next_charge_amount_label="1 000 ₽",
        resume_charge_label="проверяем результат предыдущего списания; нового платежа не будет до завершения проверки",
        pending_charge_amount_label="1 000 ₽", pending_payment_url="/billing/checkout/status/INV-CLARITY"),
    "prepared_renewal": dict(_NONE, resume_charge_label="DATE", method_available=True,
                             next_charge_amount_label="1 000 ₽", prepared_charge_amount_label="1 000 ₽"),
}


def _normalize(value):
    if isinstance(value, str):
        return re.sub(r"\d{2}\.\d{2}\.\d{4}(, \d{2}:\d{2} \(UTC\))?", "DATE", value)
    return value


async def _context(client, workspace):
    now = datetime.now(UTC)
    request = SimpleNamespace(
        app=client.app, state=SimpleNamespace(), headers={}, query_params={},
    )
    async with client.app_state["sessionmaker"]() as db:
        subscription = await db.scalar(select(WorkspaceSubscription).where(
            WorkspaceSubscription.workspace_id == workspace))
        effective = (
            effective_plan_code(plan_code=subscription.plan_code, state=subscription.state, now=now,
                                paid_through=subscription.paid_through,
                                trial_ends_at=subscription.trial_ends_at)
            if subscription is not None else "free"
        )
        operations = await routes._period_renewals(db, subscription)
        unresolved = any(routes.renewal_result_unresolved(item) for item in operations)
        return await routes._renewal_page_context(
            request, db,
            tenant_scope=SimpleNamespace(workspace_id=workspace),
            principal=SimpleNamespace(user_id=USER_ID),
            subscription=subscription, effective_plan=effective, now=now,
            period_operations=operations, renewal_unresolved=unresolved, payer=True,
        )


@pytest.mark.parametrize("state", STATES)
def test_shared_context_equals_golden_subscription_page(client, owner, state):  # noqa: F811
    workspace, _headers = owner
    _prepare(client, workspace, state)
    context = asyncio.run(_context(client, workspace))
    expected = GOLDEN[state]
    for old_key, value in expected.items():
        key = RENAMED.get(old_key, old_key)
        actual = context[key]
        if key == "resume_quote_id":
            actual = "QUOTE" if actual else None
        assert _normalize(actual) == value, (state, key)


def test_non_payer_gets_neutral_context_and_no_quote(client, owner):  # noqa: F811
    workspace, _headers = owner
    _prepare(client, workspace, "personal_resume_ready")

    async def run():
        request = SimpleNamespace(app=client.app, state=SimpleNamespace(), headers={}, query_params={})
        async with client.app_state["sessionmaker"]() as db:
            subscription = await db.scalar(select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == workspace))
            return await routes._renewal_page_context(
                request, db, tenant_scope=SimpleNamespace(workspace_id=workspace),
                principal=SimpleNamespace(user_id=USER_ID), subscription=subscription,
                effective_plan="personal", now=datetime.now(UTC), period_operations=[],
                renewal_unresolved=False, payer=False,
            )

    context = asyncio.run(run())
    assert context["resume_quote_id"] is None
    assert context["method_available"] is False
    assert context["pending_payment_url"] is None
