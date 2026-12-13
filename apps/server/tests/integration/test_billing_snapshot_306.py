"""F306: снимок страниц «Тариф и оплата» и «Подписка» на синтетических данных.

Запускается только при заданной переменной F306_SNAPSHOT_DIR; служит для сверки «до/после» (T002, T019).
Реальных данных не использует.
"""

import asyncio
import os
import re
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.integration.test_billing_clarity import seed_payment, set_subscription
from tests.integration.test_billing_clarity import owner  # noqa: F401  (fixture)
from tests.integration.test_billing_purchase_journey import seed_catalog_and_budget
from tests.integration.test_billing_return import seed_saved_card
from tests.integration.test_billing_review_regressions import seed_periods
from twobrain_rec_server.db.models import BillingOperation, WorkspaceSubscription

SNAPSHOT_DIR = os.environ.get("F306_SNAPSHOT_DIR")
pytestmark = pytest.mark.skipif(not SNAPSHOT_DIR, reason="F306_SNAPSHOT_DIR не задан")

PAGES = {"billing": "/billing", "subscription": "/billing/subscription"}
STATES = [
    "free",
    "personal_recurring_on",
    "personal_resume_ready",
    "personal_no_card",
    "personal_resume_no_email",
    "pending_payment",
    "unresolved_renewal",
    "prepared_renewal",
]


def _prepare(client, workspace, state):
    seed_catalog_and_budget(client, workspace)
    if state == "free":
        return
    seed_periods(client, workspace)
    if state == "personal_recurring_on":
        seed_saved_card(client, workspace, verified_email=True)
        set_subscription(client, workspace, recurring_allowed=True)
    elif state == "personal_resume_ready":
        seed_saved_card(client, workspace, verified_email=True)
        set_subscription(client, workspace, recurring_allowed=False, recurring_authority_version=2)
    elif state == "personal_no_card":
        set_subscription(client, workspace, recurring_allowed=False, recurring_authority_version=2)
    elif state == "personal_resume_no_email":
        seed_saved_card(client, workspace, verified_email=False)
        set_subscription(client, workspace, recurring_allowed=False, recurring_authority_version=2)
    elif state == "pending_payment":
        seed_saved_card(client, workspace, verified_email=True)
        set_subscription(client, workspace, recurring_allowed=False, recurring_authority_version=2)
        seed_payment(client, workspace, state="sent", kind="initial_checkout")
    elif state in {"unresolved_renewal", "prepared_renewal"}:
        seed_saved_card(client, workspace, verified_email=True)
        set_subscription(client, workspace, recurring_allowed=True)
        prepared = state == "prepared_renewal"
        seed_payment(client, workspace, state="scheduled" if prepared else "unknown", kind="renewal")

        async def prepare():
            async with client.app_state["sessionmaker"]() as db:
                subscription = await db.scalar(select(WorkspaceSubscription).where(
                    WorkspaceSubscription.workspace_id == workspace))
                operation = await db.scalar(select(BillingOperation).where(
                    BillingOperation.idempotency_key == "clarity-existing"))
                if prepared:
                    operation.provider_id = None
                operation.request_snapshot = {**operation.request_snapshot,
                    "paid_through_at": subscription.paid_through.isoformat(), "renewal_attempt": 1}
                await db.commit()
        asyncio.run(prepare())


def _normalize(html):
    main = html.split('<main id="cabinet-main"', 1)[-1]
    main = re.sub(r'name="(csrf_token|_csrf)" value="[^"]*"', r'name="\1" value="CSRF"', main)
    main = re.sub(r'(name="resume_quote_id" value=")[^"]*"', r'\1QUOTE"', main)
    main = re.sub(r'(name="quote_id" value=")[^"]*"', r'\1QUOTE"', main)
    main = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "UUID", main)
    main = re.sub(r"\d{2}:\d{2} \(UTC\)", "HH:MM (UTC)", main)
    main = re.sub(r"INV-[0-9a-f]{32}", "INV-RANDOM", main)
    return main


@pytest.mark.parametrize("state", STATES)
def test_snapshot(client, owner, state):  # noqa: F811
    workspace, headers = owner
    _prepare(client, workspace, state)
    target = Path(SNAPSHOT_DIR)
    target.mkdir(parents=True, exist_ok=True)
    for name, path in PAGES.items():
        response = client.get(path, headers=headers, follow_redirects=True)
        (target / f"{state}__{name}.html").write_text(
            f"<!-- status {response.status_code} final {response.url.path} -->\n" + _normalize(response.text),
            encoding="utf-8",
        )
