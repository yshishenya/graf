"""End-to-end proof of the paid money path (FR-025 / SC-006).

The test drives the real cabinet checkout route, the real provider webhook
route, the real PostgreSQL schema built by ``alembic upgrade head``, the price
catalog owned by migration 0093 and the real background reconciliation. Only the
provider's network transport is replaced, so ``YooKassaClient`` still derives
the idempotency key, assembles the fiscal receipt, sends the request and parses
the provider answer.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from cryptography.fernet import Fernet
from sqlalchemy import func, select

from tests.fakes.auth_contexts import ORG_ID, USER_ID
from tests.fakes.auth_contexts import WORKSPACE_ID as OTHER_WORKSPACE_ID
from twobrain_rec_server.auth.csrf import issue_csrf_token
from twobrain_rec_server.auth.dependencies import AUTH_SESSION_COOKIE_NAME
from twobrain_rec_server.auth.sessions import issue_auth_session
from twobrain_rec_server.auth.workspace_onboarding import ensure_personal_workspace
from twobrain_rec_server.billing import webhook_reconciliation
from twobrain_rec_server.billing.catalog import CatalogNotApproved, validate_plan_version
from twobrain_rec_server.billing.promotions import promo_code_hash
from twobrain_rec_server.billing.yookassa import YooKassaClient
from twobrain_rec_server.cabinet.user_time import format_user_datetime, local_datetime
from twobrain_rec_server.cabinet.web_routes import billing as billing_routes
from twobrain_rec_server.db.models import (
    AuthSessionDeviceBinding,
    BillingEntitlementGrant,
    BillingInvoice,
    BillingNotificationDelivery,
    BillingOperation,
    BillingPaymentMethod,
    BillingPlanVersion,
    BillingWebhookEvent,
    ExternalIdentity,
    PromotionCampaign,
    RegisteredDevice,
    WorkspaceMembership,
    WorkspaceSubscription,
)
from twobrain_rec_server.public.offers import (
    PUBLIC_ANNUAL_AMOUNT_MINOR,
    PUBLIC_APPROVED_OFFER_VERSION,
    PUBLIC_MONTHLY_AMOUNT_MINOR,
)
from twobrain_rec_server.workflows import worker

SERVER_ROOT = Path(__file__).resolve().parents[2]
CATALOG_MIGRATION = (
    SERVER_ROOT / "src/twobrain_rec_server/db/migrations/versions/0101_storage_packages.py"
)
CHECKOUT_PATH = "/billing/checkout/start"
WEBHOOK_PATH = "/api/v1/billing/providers/yookassa/webhook/test"
WEBHOOK_SECRET = "synthetic-webhook-secret"
RECEIPT_EMAIL = "verified-owner@example.test"
PAID_AT = datetime(2026, 9, 10, 9, 0, tzinfo=UTC)
PAID_THROUGH = datetime(2026, 10, 10, 9, 0, tzinfo=UTC)  # PAID_AT plus one month


class _FakeYooKassa:
    """Provider transport double that records exactly what the real client sent."""

    def __init__(
        self,
        *,
        confirmed_amount: dict[str, str] | None = None,
        saved_card: bool = False,
    ) -> None:
        self.payment_id = f"pay-{uuid4().hex[:16]}"
        self.confirmed_amount = confirmed_amount
        self.saved_card = saved_card
        self.create_payloads: list[dict[str, Any]] = []
        self.idempotence_keys: list[str] = []
        self.read_count = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            payload = json.loads(request.content)
            self.create_payloads.append(payload)
            self.idempotence_keys.append(request.headers["Idempotence-Key"])
            redirect = f"https://yookassa.test/checkout/{self.payment_id}"
            return httpx.Response(
                200,
                json=dict(
                    payload,
                    id=self.payment_id,
                    status="pending",
                    confirmation={"confirmation_url": redirect},
                ),
            )
        assert request.url.path == f"/v3/payments/{self.payment_id}"
        self.read_count += 1
        created = self.create_payloads[0]
        confirmed = dict(
            created,
            id=self.payment_id,
            status="succeeded",
            created_at=PAID_AT.isoformat(),
            test=True,
            recipient={"account_id": "shop-money-path"},
            amount=self.confirmed_amount or created["amount"],
        )
        if self.saved_card:
            confirmed["payment_method"] = {
                "id": "pm-synthetic-card-1",
                "type": "bank_card",
                "saved": True,
                "card": {"last4": "4242"},
            }
        return httpx.Response(200, json=confirmed)


def _configure_billing(client, tmp_path: Path) -> None:
    """Point the shared application at test-mode provider secrets."""
    settings = client.app.state.settings
    for name, value in (
        ("billing_yookassa_secret_file", "synthetic"),
        ("billing_yookassa_webhook_secret_file", WEBHOOK_SECRET),
        ("billing_referral_secret_file", "synthetic-referral"),
    ):
        path = tmp_path / name
        path.write_text(value, encoding="utf-8")
        setattr(settings, name, path)
    key_file = tmp_path / "billing-key"
    key_file.write_bytes(Fernet.generate_key())
    settings.billing_checkout_enabled = True
    settings.billing_yookassa_environment = "test"
    settings.billing_yookassa_base_url = "https://api.yookassa.test"
    settings.billing_yookassa_shop_id = "shop-money-path"
    settings.credential_encryption_key_file = key_file
    settings.billing_receipt_tax_system_code = 2
    settings.billing_receipt_vat_code = 1
    settings.billing_support_email = "billing@2brain.pro"
    settings.public_base_url = "https://rec.2brain.pro"
    settings.billing_provider_floor_minor = 100


def _prepare_owner_session(client) -> tuple[UUID, dict[str, str]]:
    """Seed a personal owner with a verified receipt email and a CSRF-bound session."""

    async def seed() -> tuple[UUID, UUID, str]:
        async with client.app_state["sessionmaker"]() as db:
            workspace = await ensure_personal_workspace(db, organization_id=ORG_ID, user_id=USER_ID)
            device_id = uuid4()
            db.add(
                RegisteredDevice(
                    id=device_id,
                    workspace_id=workspace.id,
                    user_id=USER_ID,
                    platform="web",
                    device_public_id=f"money-path-{device_id}",
                    client_version="test",
                    status="active",
                    registration_state="approved",
                    trusted_by=USER_ID,
                )
            )
            db.add(
                ExternalIdentity(
                    user_id=USER_ID,
                    provider="email",
                    provider_subject=f"money-path-{USER_ID}",
                    email=RECEIPT_EMAIL,
                    is_verified=True,
                    is_active=True,
                )
            )
            await db.commit()
            issued = await issue_auth_session(
                db,
                user_id=USER_ID,
                workspace_id=workspace.id,
                device_id=device_id,
                provider="email",
            )
            db.add(
                AuthSessionDeviceBinding(
                    auth_session_id=issued.id,
                    registered_device_id=device_id,
                    device_state="trusted",
                )
            )
            await db.commit()
            return workspace.id, issued.id, issued.token

    workspace_id, session_id, token = asyncio.run(seed())
    client.cookies.set(AUTH_SESSION_COOKIE_NAME, token)
    csrf = issue_csrf_token(session_id=session_id, secret=str(client.app.state.web_csrf_secret))
    return workspace_id, {"X-CSRF-Token": csrf}


def _approved_month_catalog(client) -> Any:
    """Return the personal/month price the production migration owns.

    The disposable harness truncates every mapped table before each test, which
    also removes the catalog rows migration 0093 seeds. Re-running that exact
    migration keeps the approved price single-sourced in the migration instead
    of hard-coding a second copy in the test.
    """
    spec = importlib.util.spec_from_file_location("catalog_seed_0093", CATALOG_MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def apply(connection: Any) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            migration._seed_catalog()

    async def restore_and_read():
        async with client.app_state["engine"].begin() as connection:
            await connection.run_sync(apply)
        async with client.app_state["sessionmaker"]() as db:
            rows = await db.scalars(
                select(BillingPlanVersion)
                .where(
                    BillingPlanVersion.plan_code == "personal",
                    BillingPlanVersion.cycle == "month",
                )
                .order_by(BillingPlanVersion.version.desc())
            )
            for row in rows:
                try:
                    return validate_plan_version(row)
                except (CatalogNotApproved, ValueError):
                    continue
            return None

    catalog = asyncio.run(restore_and_read())
    assert catalog is not None, (
        "migration 0093 must seed an effective personal/month billing_plan_versions row; "
        "without it the checkout route fails closed with catalog_not_approved"
    )
    assert catalog.amount_minor == PUBLIC_MONTHLY_AMOUNT_MINOR, "public monthly price drifted"
    assert catalog.offer_version == PUBLIC_APPROVED_OFFER_VERSION, "offer revision drifted"
    return catalog


def _money_state(client, workspace_id: UUID, key: str) -> SimpleNamespace:
    """Read the persisted money rows for one checkout idempotency key."""

    async def read() -> SimpleNamespace:
        async with client.app_state["sessionmaker"]() as db:
            operation = await db.scalar(
                select(BillingOperation).where(
                    BillingOperation.workspace_id == workspace_id,
                    BillingOperation.idempotency_key == key,
                )
            )
            return SimpleNamespace(
                operation=operation,
                invoice=await db.scalar(
                    select(BillingInvoice).where(BillingInvoice.operation_id == operation.id)
                ),
                subscription=await db.scalar(
                    select(WorkspaceSubscription).where(
                        WorkspaceSubscription.workspace_id == workspace_id
                    )
                ),
                grants=tuple(
                    await db.scalars(
                        select(BillingEntitlementGrant).where(
                            BillingEntitlementGrant.workspace_id == workspace_id
                        )
                    )
                ),
                payment_methods=tuple(
                    await db.scalars(
                        select(BillingPaymentMethod).where(
                            BillingPaymentMethod.workspace_id == workspace_id
                        )
                    )
                ),
                events=tuple(
                    await db.scalars(
                        select(BillingWebhookEvent).where(
                            BillingWebhookEvent.workspace_id == workspace_id
                        )
                    )
                ),
            )

    return asyncio.run(read())


def _reconcile(client) -> dict[str, int]:
    """Run the pending-provider-event pass exactly like the billing worker does."""

    async def run() -> dict[str, int]:
        async with client.app_state["sessionmaker"]() as db:
            counters = await webhook_reconciliation.reconcile_pending_webhook_events(
                db, client.app.state.settings
            )
            await db.commit()
            return counters

    return asyncio.run(run())


def _checkout_quote_id(client, cycle="month"):
    page = client.get(f"/billing/checkout?cycle={cycle}")
    match = re.search(r'name="quote_id" value="([^"]+)"', page.text)
    return match.group(1) if match else ""


def _start_checkout(
    client, headers: dict[str, str], key: str, *, offer_version=PUBLIC_APPROVED_OFFER_VERSION,
    cycle: str = "month", recurring_consent: bool | None = True,
):
    data = {
        "cycle": cycle,
        "quote_id": _checkout_quote_id(client, cycle),
        "idempotency_key": key,
        "offer_consent": "true",
        "offer_version": offer_version,
    }
    if recurring_consent is not None:
        data["recurring_consent"] = "true" if recurring_consent else "false"
    return client.post(
        CHECKOUT_PATH,
        headers=headers,
        follow_redirects=False,
        data=data,
    )


def _payment_webhook(
    *, workspace_id: UUID, operation_id: UUID, payment_id: str, value: str
) -> dict:
    """Build one provider notification shaped exactly like a YooKassa callback."""
    return {
        "type": "notification",
        "event": "payment.succeeded",
        "object": {
            "id": payment_id,
            "status": "succeeded",
            "created_at": PAID_AT.isoformat(),
            "amount": {"value": value, "currency": "RUB"},
            "metadata": {"workspace_id": str(workspace_id), "operation_id": str(operation_id)},
        },
    }


def _deliver_webhook(client, body: dict):
    return client.post(
        WEBHOOK_PATH,
        content=json.dumps(body).encode(),
        headers={"content-type": "application/json", "X-Billing-Webhook-Secret": WEBHOOK_SECRET},
    )


def _open_checkout(
    client, monkeypatch, tmp_path: Path, provider: _FakeYooKassa, key: str, *,
    cycle: str = "month", recurring_consent: bool | None = True,
):
    """Configure test billing, seed the owner session and open one hosted checkout."""
    class ReconciliationClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return PAID_AT.astimezone(tz or UTC)

    monkeypatch.setattr(webhook_reconciliation, "datetime", ReconciliationClock)
    _configure_billing(client, tmp_path)
    transport = httpx.MockTransport(provider.handle)
    factory = lambda settings: YooKassaClient(settings, transport=transport)  # noqa: E731
    monkeypatch.setattr(billing_routes, "YooKassaClient", factory)
    monkeypatch.setattr(webhook_reconciliation, "YooKassaClient", factory)
    catalog = _approved_month_catalog(client)
    workspace_id, headers = _prepare_owner_session(client)
    started = _start_checkout(
        client, headers, key, cycle=cycle, recurring_consent=recurring_consent,
    )
    assert started.status_code == 303, started.text
    state = _money_state(client, workspace_id, key)
    assert state.operation is not None and state.invoice is not None, "checkout persisted no money"
    return SimpleNamespace(
        workspace_id=workspace_id, headers=headers, catalog=catalog, started=started, state=state
    )


@pytest.mark.parametrize("cycle", ["month", "year"])
@pytest.mark.parametrize("recurring_consent", [True, False, None], ids=["renew", "once", "omitted"])
def test_confirmed_payment_grants_access_and_survives_replays(
    client, monkeypatch, tmp_path: Path, cycle: str, recurring_consent: bool | None,
) -> None:
    key = "checkout-money-path-1"
    provider = _FakeYooKassa(saved_card=True)
    checkout = _open_checkout(
        client, monkeypatch, tmp_path, provider, key,
        cycle=cycle, recurring_consent=recurring_consent,
    )
    operation, invoice = checkout.state.operation, checkout.state.invoice
    expected_consent = recurring_consent is True
    paid_through = PAID_THROUGH if cycle == "month" else PAID_AT.replace(year=PAID_AT.year + 1)

    # Hosted checkout created the money rows and reached the provider.
    assert checkout.started.headers["location"] == (
        f"https://yookassa.test/checkout/{provider.payment_id}"
    )
    assert (operation.kind, operation.state) == ("initial_checkout", "provider_pending")
    assert operation.provider_id == provider.payment_id
    assert (invoice.status, invoice.currency) == ("pending", "RUB")
    assert invoice.receipt_contact_snapshot == RECEIPT_EMAIL
    assert invoice.amount_minor == (
        PUBLIC_MONTHLY_AMOUNT_MINOR if cycle == "month" else PUBLIC_ANNUAL_AMOUNT_MINOR
    )
    assert operation.request_snapshot["recurring_consent"] is expected_consent
    assert invoice.plan_snapshot["recurring_consent"] is expected_consent
    assert checkout.state.grants == () and checkout.state.events == ()

    # The real client signed the request: idempotency, capture, saved method, receipt.
    value = f"{invoice.amount_minor // 100}.{invoice.amount_minor % 100:02d}"
    amount = {"value": value, "currency": "RUB"}
    create = provider.create_payloads[0]
    assert provider.idempotence_keys == [operation.idempotency_key]
    assert create["amount"] == amount
    assert create["capture"] is True
    assert create["save_payment_method"] is expected_consent
    assert create["metadata"]["workspace_id"] == str(checkout.workspace_id)
    assert create["receipt"]["tax_system_code"] == 2
    assert create["receipt"]["customer"]["email"] == RECEIPT_EMAIL
    assert create["receipt"]["items"][0]["vat_code"] == 1
    assert create["receipt"]["items"][0]["payment_mode"] == "full_payment"

    # A different checkbox value on retry cannot rewrite the accepted purchase.
    pending_retry = _start_checkout(
        client, checkout.headers, key, cycle=cycle, recurring_consent=not expected_consent,
    )
    assert pending_retry.status_code == 303
    assert pending_retry.headers["location"] == checkout.started.headers["location"]
    pending_state = _money_state(client, checkout.workspace_id, key)
    assert pending_state.operation.request_snapshot == operation.request_snapshot
    assert pending_state.invoice.plan_snapshot == invoice.plan_snapshot
    assert len(provider.create_payloads) == 1

    # The webhook only records the signal; the background pass reads provider truth.
    webhook = _payment_webhook(
        workspace_id=checkout.workspace_id,
        operation_id=operation.id,
        payment_id=provider.payment_id,
        value=value,
    )
    delivered = _deliver_webhook(client, webhook)
    assert delivered.status_code == 200 and delivered.json() == {"status": "accepted"}
    assert _reconcile(client) == {"processed": 1, "reconciled": 1, "pending": 0, "failed": 0}
    assert provider.read_count == 1

    # Access landed only after the provider confirmed the exact amount.
    state = _money_state(client, checkout.workspace_id, key)
    assert state.events[0].state == "reconciled"
    assert len(state.grants) == 1
    assert state.grants[0].provider_payment_id == provider.payment_id
    assert state.grants[0].invoice_id == invoice.id
    assert (state.grants[0].starts_at, state.grants[0].ends_at) == (PAID_AT, paid_through)
    assert state.grants[0].amount_minor == invoice.amount_minor
    assert (state.subscription.state, state.subscription.plan_code, state.subscription.cycle) == (
        "personal",
        "personal",
        cycle,
    )
    assert state.subscription.paid_through == paid_through
    assert state.subscription.billing_anchor == PAID_AT
    assert state.subscription.recurring_allowed is expected_consent
    assert len(state.payment_methods) == int(expected_consent)
    assert state.operation.request_snapshot["recurring_consent"] is expected_consent
    assert state.invoice.plan_snapshot["recurring_consent"] is expected_consent
    assert state.invoice.status == "succeeded"
    assert state.operation.state == "succeeded"

    # Replay: a duplicate signal, an idempotent pass and no second provider payment.
    assert _deliver_webhook(client, webhook).json() == {"status": "duplicate"}
    assert _reconcile(client) == {"processed": 0, "reconciled": 0, "pending": 0, "failed": 0}
    retried = _start_checkout(
        client, checkout.headers, key, offer_version="older-shown-offer",
        cycle=cycle, recurring_consent=not expected_consent,
    )
    assert retried.status_code == 303
    # A completed payment returns to its local status rather than reopening checkout.
    assert retried.headers["location"] == f"/billing/checkout/status/{invoice.safe_number}"
    assert len(provider.create_payloads) == 1
    assert provider.read_count == 1
    replayed = _money_state(client, checkout.workspace_id, key)
    assert len(replayed.grants) == 1
    assert replayed.subscription.paid_through == paid_through
    assert replayed.subscription.recurring_allowed is expected_consent
    assert len(replayed.payment_methods) == int(expected_consent)
    assert replayed.operation.request_snapshot["recurring_consent"] is expected_consent
    assert replayed.invoice.plan_snapshot["recurring_consent"] is expected_consent


def test_amount_mismatch_never_grants_access(client, monkeypatch, tmp_path: Path) -> None:
    key = "checkout-amount-mismatch"
    provider = _FakeYooKassa(confirmed_amount={"value": "1.00", "currency": "RUB"})
    checkout = _open_checkout(client, monkeypatch, tmp_path, provider, key)

    webhook = _payment_webhook(
        workspace_id=checkout.workspace_id,
        operation_id=checkout.state.operation.id,
        payment_id=provider.payment_id,
        value="1.00",
    )
    assert _deliver_webhook(client, webhook).json() == {"status": "accepted"}
    assert _reconcile(client)["processed"] == 1
    assert provider.read_count == 1

    state = _money_state(client, checkout.workspace_id, key)
    assert state.grants == (), "a provider-confirmed mismatched amount must never grant access"
    assert state.operation.state == "reconciliation_gap"
    assert state.events[0].state == "reconciliation_gap"
    assert state.invoice.status != "succeeded"
    assert state.subscription is None or state.subscription.state == "free"


def test_early_payment_extends_the_paid_period_and_keeps_the_remainder(
    client, monkeypatch, tmp_path: Path
) -> None:
    """An active month never blocks a year paid ahead: the remainder survives."""
    month_provider = _FakeYooKassa(saved_card=True)
    month = _open_checkout(client, monkeypatch, tmp_path, month_provider, "checkout-early-month")
    month_amount = (
        f"{month.state.invoice.amount_minor // 100}.{month.state.invoice.amount_minor % 100:02d}"
    )
    assert _deliver_webhook(
        client,
        _payment_webhook(
            workspace_id=month.workspace_id,
            operation_id=month.state.operation.id,
            payment_id=month_provider.payment_id,
            value=month_amount,
        ),
    ).json() == {"status": "accepted"}
    assert _reconcile(client) == {"processed": 1, "reconciled": 1, "pending": 0, "failed": 0}
    paid_month = _money_state(client, month.workspace_id, "checkout-early-month").subscription
    assert paid_month.paid_through == PAID_THROUGH
    assert paid_month.recurring_allowed is True

    year_provider = _FakeYooKassa(saved_card=True)
    transport = httpx.MockTransport(year_provider.handle)
    factory = lambda settings: YooKassaClient(settings, transport=transport)  # noqa: E731
    monkeypatch.setattr(billing_routes, "YooKassaClient", factory)
    monkeypatch.setattr(webhook_reconciliation, "YooKassaClient", factory)

    # The paid month is still running, and the yearly checkout is allowed.
    started = client.post(
        CHECKOUT_PATH,
        headers=month.headers,
        follow_redirects=False,
        data={
            "cycle": "year",
            "quote_id": _checkout_quote_id(client, "year"),
            "idempotency_key": "checkout-early-year",
            "offer_version": PUBLIC_APPROVED_OFFER_VERSION,
            "offer_consent": "true",
            "recurring_consent": "false",
        },
    )
    assert started.status_code == 303, started.text
    assert (
        started.headers["location"] == f"https://yookassa.test/checkout/{year_provider.payment_id}"
    )
    year = _money_state(client, month.workspace_id, "checkout-early-year")
    assert year.operation is not None and year.invoice is not None
    assert year.invoice.amount_minor == PUBLIC_ANNUAL_AMOUNT_MINOR
    assert year.operation.request_snapshot["recurring_consent"] is False
    assert year.invoice.plan_snapshot["recurring_consent"] is False
    assert year_provider.create_payloads[0]["save_payment_method"] is False

    # The same unfinished payment is recovered instead of being charged twice.
    repeated = client.post(
        CHECKOUT_PATH,
        headers=month.headers,
        follow_redirects=False,
        data={
            "cycle": "year",
            "quote_id": _checkout_quote_id(client, "year"),
            "idempotency_key": "checkout-early-year",
            "offer_version": PUBLIC_APPROVED_OFFER_VERSION,
            "offer_consent": "true",
            "recurring_consent": "true",
        },
    )
    assert repeated.status_code == 303
    assert repeated.headers["location"] == started.headers["location"]
    assert len(year_provider.create_payloads) == 1

    year_amount = f"{year.invoice.amount_minor // 100}.{year.invoice.amount_minor % 100:02d}"
    assert _deliver_webhook(
        client,
        _payment_webhook(
            workspace_id=month.workspace_id,
            operation_id=year.operation.id,
            payment_id=year_provider.payment_id,
            value=year_amount,
        ),
    ).json() == {"status": "accepted"}
    assert _reconcile(client) == {"processed": 1, "reconciled": 1, "pending": 0, "failed": 0}

    state = _money_state(client, month.workspace_id, "checkout-early-year")
    assert (state.subscription.plan_code, state.subscription.cycle) == ("personal", "year")
    # One year is added to the month that was already paid for.
    assert state.subscription.paid_through == datetime(2027, 10, 10, 9, 0, tzinfo=UTC)
    assert state.subscription.recurring_allowed is False
    assert len(state.payment_methods) == 1
    assert state.payment_methods[0].is_default is True
    assert state.payment_methods[0].state == "active"
    year_grant = next(
        grant for grant in state.grants if grant.provider_payment_id == year_provider.payment_id
    )
    assert year_grant.starts_at == PAID_THROUGH
    assert year_grant.ends_at == state.subscription.paid_through


def test_subscription_page_names_the_real_charge_day(client, monkeypatch, tmp_path: Path) -> None:
    """The cabinet must not promise a charge day later than the real attempt.

    The renewal starts three days before the paid period ends, so showing the
    period end as "next charge" would tell the owner the money leaves on a day
    the attempts are already over.
    """
    provider = _FakeYooKassa(saved_card=True)
    opened = _open_checkout(client, monkeypatch, tmp_path, provider, "checkout-charge-day")
    amount = (
        f"{opened.state.invoice.amount_minor // 100}.{opened.state.invoice.amount_minor % 100:02d}"
    )
    assert _deliver_webhook(
        client,
        _payment_webhook(
            workspace_id=opened.workspace_id,
            operation_id=opened.state.operation.id,
            payment_id=provider.payment_id,
            value=amount,
        ),
    ).json() == {"status": "accepted"}
    assert _reconcile(client) == {"processed": 1, "reconciled": 1, "pending": 0, "failed": 0}

    state = _money_state(client, opened.workspace_id, "checkout-charge-day")
    assert state.subscription.paid_through == PAID_THROUGH
    assert state.subscription.recurring_allowed is True

    class BillingClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return PAID_AT.astimezone(tz or UTC)

    monkeypatch.setattr(billing_routes, "datetime", BillingClock)
    page = client.get("/billing", headers=opened.headers)
    assert page.status_code == 200, page.text
    first_attempt = format_user_datetime(PAID_THROUGH - timedelta(hours=72), show_zone=True)
    period_end = format_user_datetime(PAID_THROUGH, show_zone=True)
    next_charge = re.search(r"Автопродление включено\. Следующее списание: (.*?)</p>", page.text, re.S)
    assert next_charge is not None
    assert first_attempt in next_charge.group(1)
    assert period_end not in next_charge.group(1)
    # FR-039/041: compact cutoff stays visible next to the exact time/zone line (F306: merged page).
    paid_until = re.search(
        r'<p class="billing-plan-status">[^\n]*?Оплачено до <strong>([^<]+)</strong></p>',
        page.text,
    )
    assert paid_until is not None
    assert paid_until.group(1) == local_datetime(PAID_THROUGH).strftime("%d.%m.%Y")
    assert period_end not in paid_until.group(1)
    exact_cutoff = re.search(r'<p class="muted">Точный срок доступа: (.*?)</p>', page.text, re.S)
    assert exact_cutoff is not None
    assert exact_cutoff.group(1) == period_end


@pytest.mark.parametrize("purchase_schema", [1, 2])
@pytest.mark.parametrize("path", ["poll", "webhook", "concurrent_preflight", "concurrent_apply"])
@pytest.mark.parametrize("attempt", [1, 2, 3])
@pytest.mark.parametrize("status", ["canceled", "succeeded"])
def test_confirmed_renewal_is_atomic_and_replay_safe(
    client, monkeypatch, tmp_path: Path, path: str, attempt: int, status: str, purchase_schema: int
) -> None:
    _configure_billing(client, tmp_path)
    workspace_id, _ = _prepare_owner_session(client)
    operation_id, invoice_id = uuid4(), uuid4()
    paid_through = datetime.now(UTC) + timedelta(days=3)
    payment = {
        "id": "pay-renewal-declined",
        "status": status,
        "created_at": datetime.now(UTC).isoformat(),
        "amount": {"value": "1000.00", "currency": "RUB"},
        "metadata": {"workspace_id": str(workspace_id), "operation_id": str(operation_id)},
    }
    if purchase_schema == 2:
        payment.update(
            test=True, recipient={"account_id": "shop-money-path"}, receipt_registration="succeeded"
        )
        payment["metadata"]["invoice_number"] = "INV-RENEWAL-DECLINED"
    reads = []
    poll_observed = None

    def handle(request):
        assert request.method == "GET", "observation must never create a payment"
        assert request.url.path == "/v3/payments/pay-renewal-declined"
        reads.append(request.url.path)
        if poll_observed is not None and asyncio.current_task().get_name() == "renewal-poll":
            poll_observed.set()
        return httpx.Response(200, json=payment)

    factory = lambda settings: YooKassaClient(settings, transport=httpx.MockTransport(handle))  # noqa: E731
    monkeypatch.setattr(worker, "YooKassaClient", factory)
    monkeypatch.setattr(worker, "get_settings", lambda: client.app.state.settings)
    monkeypatch.setattr(webhook_reconciliation, "YooKassaClient", factory)

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            subscription = WorkspaceSubscription(
                workspace_id=workspace_id,
                billing_owner_id=USER_ID,
                plan_code="personal",
                state="personal",
                cycle="month",
                paid_through=paid_through,
                recurring_allowed=True,
                recurring_authority_version=4,
            )
            db.add(subscription)
            db.add(
                BillingOperation(
                    id=operation_id,
                    workspace_id=workspace_id,
                    kind="renewal",
                    idempotency_key="renewal-decline",
                    provider_id=payment["id"],
                    state="sent",
                    provider_key_expires_at=(datetime.now(UTC) - timedelta(seconds=1))
                    if status == "pending"
                    else paid_through,
                    request_snapshot={
                        "purchase_schema": purchase_schema,
                        "provider_environment": "test",
                        "provider_shop_id": "shop-money-path",
                        "plan_code": "personal",
                        "cycle": "month",
                        "billing_actor_user_id": str(USER_ID),
                        "paid_through_at": paid_through.isoformat(),
                        "recurring_authority_version": 4,
                        "renewal_attempt": attempt,
                    },
                )
            )
            await db.flush()
            db.add(
                BillingInvoice(
                    id=invoice_id,
                    workspace_id=workspace_id,
                    operation_id=operation_id,
                    safe_number="INV-RENEWAL-DECLINED",
                    amount_minor=100_000,
                    currency="RUB",
                )
            )
            await db.commit()

    async def check_projection():
        async with client.app_state["sessionmaker"]() as db:
            operation = await db.get(BillingOperation, operation_id)
            invoice = await db.get(BillingInvoice, invoice_id)
            subscription = await db.get(WorkspaceSubscription, workspace_id)
            notices = list(
                await db.scalars(
                    select(BillingNotificationDelivery).where(
                        BillingNotificationDelivery.workspace_id == workspace_id,
                        BillingNotificationDelivery.template_key == "renewal_attempt_failed",
                    )
                )
            )
            if status == "succeeded":
                assert operation.state == invoice.status == "succeeded"
                assert (
                    subscription.recurring_allowed and subscription.recurring_authority_version == 4
                )
                assert subscription.paid_through > paid_through
                grants = list(
                    await db.scalars(
                        select(BillingEntitlementGrant).where(
                            BillingEntitlementGrant.invoice_id == invoice_id,
                        )
                    )
                )
                assert len(grants) == 1 and grants[0].starts_at == paid_through
                assert grants[0].ends_at == subscription.paid_through
                assert notices == []
                if purchase_schema == 2:
                    assert invoice.plan_snapshot["receipt_registration"] == "succeeded"
                    receipt_count = await db.scalar(
                        select(func.count(BillingNotificationDelivery.id)).where(
                            BillingNotificationDelivery.workspace_id == workspace_id,
                            BillingNotificationDelivery.template_key == "receipt_available",
                        )
                    )
                    assert receipt_count == 1
                return
            assert operation.state == invoice.status == "canceled"
            assert operation.provider_id == payment["id"]
            assert subscription.recurring_allowed is (attempt < 3)
            assert subscription.recurring_authority_version == (4 if attempt < 3 else 5)
            assert subscription.renewal_resolution == (
                "attempt_failed" if attempt < 3 else "canceled"
            )
            assert subscription.paid_through == paid_through
            assert (subscription.state, subscription.plan_code) == ("personal", "personal")
            assert len(notices) == 1
            assert notices[0].event_id == f"renewal:{invoice_id}:attempt_failed"
            assert notices[0].safe_payload["invoice"] == invoice.safe_number

    asyncio.run(seed())
    if status == "pending":
        from twobrain_rec_server.billing.operations import blocks_new_checkout

        payload = {"operation_id": str(operation_id), "workspace_id": str(workspace_id)}
        for _ in range(2):
            result = asyncio.run(worker.run_billing_renewal_activity(payload))
            assert result["status"] == "manual_resolution"
            assert blocks_new_checkout(result["status"])
        payment["status"] = "succeeded"
        result = asyncio.run(worker.run_billing_renewal_activity(payload))
        assert result["status"] == "succeeded"
        status = "succeeded"
        asyncio.run(check_projection())
        return
    if path.startswith("concurrent_"):
        assert (
            _deliver_webhook(
                client,
                {
                    "type": "notification",
                    "event": f"payment.{status}",
                    "object": payment,
                },
            ).status_code
            == 200
        )

        async def run_concurrently():
            nonlocal poll_observed
            poll_observed = asyncio.Event()
            webhook_locked, poll_waiting = asyncio.Event(), asyncio.Event()
            workspace_lock = worker.lock_storage_workspace
            poll_lock_calls = 0

            async def coordinate_workspace_lock(db, workspace_id):
                nonlocal poll_lock_calls
                task_name = asyncio.current_task().get_name()
                if task_name == "renewal-poll":
                    poll_lock_calls += 1
                    phase = 1 if path == "concurrent_preflight" else 2
                    if poll_lock_calls == phase:
                        await webhook_locked.wait()
                        poll_waiting.set()
                await workspace_lock(db, workspace_id)
                if task_name == "renewal-webhook":
                    webhook_locked.set()
                    await poll_waiting.wait()

            async def reconcile():
                if path == "concurrent_apply":
                    await poll_observed.wait()
                async with client.app_state["sessionmaker"]() as db:
                    return await webhook_reconciliation.reconcile_pending_webhook_events(
                        db,
                        client.app.state.settings,
                    )

            # Force contention before either caller acquires dependent rows.
            with monkeypatch.context() as scoped:
                scoped.setattr(worker, "lock_storage_workspace", coordinate_workspace_lock)
                scoped.setattr(
                    webhook_reconciliation, "lock_storage_workspace", coordinate_workspace_lock
                )
                results = await asyncio.wait_for(
                    asyncio.gather(
                        asyncio.create_task(
                            worker.run_billing_renewal_activity(
                                {
                                    "operation_id": str(operation_id),
                                    "workspace_id": str(workspace_id),
                                }
                            ),
                            name="renewal-poll",
                        ),
                        asyncio.create_task(reconcile(), name="renewal-webhook"),
                    ),
                    timeout=10,
                )
            assert results[0]["status"] == status
            assert results[1]["reconciled"] == 1
            await check_projection()

        asyncio.run(run_concurrently())
        poll_observed = None
    if path == "poll":
        for _ in range(2):
            result = asyncio.run(
                worker.run_billing_renewal_activity(
                    {
                        "operation_id": str(operation_id),
                        "workspace_id": str(workspace_id),
                    }
                )
            )
            assert result["status"] == status
            asyncio.run(check_projection())
    # A second, independently accepted signal must not enqueue a second email.
    for _ in range(2):
        body = {"type": "notification", "event": f"payment.{status}", "object": payment}
        assert _deliver_webhook(client, body).status_code == 200
        assert _reconcile(client)["pending"] == 0
        asyncio.run(check_projection())
    assert reads


@pytest.mark.parametrize(
    "denial",
    [
        "guest",
        "member",
        "missing_csrf",
        "invalid_csrf",
        "offer_consent",
        "stale_catalog",
        "stale_offer",
        "missing_offer_version",
    ],
)
def test_checkout_denials_leave_no_money_state(
    client, monkeypatch, tmp_path: Path, denial: str
) -> None:
    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace_id, headers = _prepare_owner_session(client)
    provider = _FakeYooKassa()
    monkeypatch.setattr(
        billing_routes,
        "YooKassaClient",
        lambda settings: YooKassaClient(settings, transport=httpx.MockTransport(provider.handle)),
    )
    data = {
        "cycle": "month",
        "idempotency_key": "denied-checkout",
        "offer_consent": "true",
        "recurring_consent": "true",
        "offer_version": PUBLIC_APPROVED_OFFER_VERSION,
    }

    async def change_preconditions():
        async with client.app_state["sessionmaker"]() as db:
            if denial == "member":
                member = await db.scalar(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == workspace_id,
                        WorkspaceMembership.user_id == USER_ID,
                    )
                )
                member.role = "member"
            if denial == "stale_catalog":
                for row in await db.scalars(select(BillingPlanVersion)):
                    row.policy_snapshot = {"offer_version": "stale-offer"}
            await db.commit()

    asyncio.run(change_preconditions())
    if denial == "guest":
        client.cookies.clear()
    elif denial == "missing_csrf":
        headers = {}
    elif denial == "invalid_csrf":
        headers = {"X-CSRF-Token": "not-the-session-token"}
    elif denial == "offer_consent":
        data.pop(denial)
    elif denial == "stale_offer":
        data["offer_version"] = "stale-offer"
    elif denial == "missing_offer_version":
        data.pop("offer_version")
    response = client.post(CHECKOUT_PATH, headers=headers, data=data, follow_redirects=False)
    assert response.status_code in {303, 401, 403, 409}
    assert not response.headers.get("location", "").startswith("https://yookassa")
    if denial in {"stale_offer", "missing_offer_version"}:
        assert response.status_code == 409
        assert "Условия оплаты изменились" in response.text
    assert provider.create_payloads == []

    async def check_no_money():
        async with client.app_state["sessionmaker"]() as db:
            for model in (
                BillingOperation,
                BillingInvoice,
                BillingEntitlementGrant,
                BillingNotificationDelivery,
            ):
                assert await db.scalar(select(func.count()).select_from(model)) == 0

    asyncio.run(check_no_money())


def test_changed_offer_preserves_year_and_recalculates_promo(client, monkeypatch, tmp_path: Path):
    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    _, headers = _prepare_owner_session(client)
    provider = _FakeYooKassa()
    monkeypatch.setattr(
        billing_routes,
        "YooKassaClient",
        lambda settings: YooKassaClient(settings, transport=httpx.MockTransport(provider.handle)),
    )

    async def seed_promo():
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                PromotionCampaign(
                    code_hash=promo_code_hash("SAVE10"),
                    discount_percent=10,
                    plan_code="personal",
                    cycle="year",
                    enabled=True,
                    campaign_version="synthetic-v1",
                    max_redemptions=10,
                )
            )
            await db.commit()

    asyncio.run(seed_promo())
    applied = client.post(
        "/billing/checkout/preview", headers=headers, follow_redirects=False,
        data={"cycle": "year", "promo_code": "SAVE10", "preview_action": "apply"},
    )
    assert applied.status_code == 303
    assert "result=promo_applied" in applied.headers["location"]
    response = client.post(
        CHECKOUT_PATH,
        headers=headers,
        follow_redirects=False,
        data={
            "cycle": "year",
            "promo_code": "SAVE10",
            "idempotency_key": "changed-offer",
            "offer_version": "older-offer",
            "offer_consent": "true",
            "recurring_consent": "true",
        },
    )
    assert response.status_code == 409
    assert 'name="cycle" value="year"' in response.text
    assert 'name="promo_code" value="SAVE10"' in response.text
    assert 'name="offer_version" value="' + PUBLIC_APPROVED_OFFER_VERSION + '"' in response.text
    assert "Оплатить 9 000 ₽ в ЮKassa" in re.sub(r"<[^>]+>", "", response.text)
    assert "<dt>Срок</dt><dd>Год после подтверждения оплаты</dd>" in response.text
    assert '<dt data-billing-renewal-label>При автопродлении</dt>' in response.text
    assert '<span data-billing-renewal-on>10 000 ₽ за год</span>' in response.text
    offer = re.search(r'<input\b[^>]*name="offer_consent"[^>]*>', response.text)
    recurring = re.search(r'<input\b[^>]*name="recurring_consent"[^>]*>', response.text)
    assert offer is not None and recurring is not None
    assert "required" in offer.group() and "checked" not in offer.group()
    assert "checked" in recurring.group() and "required" not in recurring.group()
    assert provider.create_payloads == []


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/billing/invoices/INV-OTHER-OWNER"),
        ("GET", "/billing/checkout/status/INV-OTHER-OWNER"),
        ("POST", "/billing/checkout/status/INV-OTHER-OWNER/continue"),
        ("POST", "/billing/checkout/status/INV-OTHER-OWNER/refresh"),
    ],
)
def test_foreign_invoice_is_neither_read_nor_resumed(
    client, monkeypatch, tmp_path: Path, method, path
):
    _configure_billing(client, tmp_path)
    workspace_id, headers = _prepare_owner_session(client)
    assert workspace_id != OTHER_WORKSPACE_ID
    operation_id = uuid4()
    provider = _FakeYooKassa()

    def factory(settings):
        return YooKassaClient(settings, transport=httpx.MockTransport(provider.handle))

    monkeypatch.setattr(billing_routes, "YooKassaClient", factory)
    monkeypatch.setattr(webhook_reconciliation, "YooKassaClient", factory)

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                BillingOperation(
                    id=operation_id,
                    workspace_id=OTHER_WORKSPACE_ID,
                    kind="initial_checkout",
                    idempotency_key="foreign-invoice",
                    state="provider_pending",
                    provider_id=provider.payment_id,
                )
            )
            await db.flush()
            db.add(
                BillingInvoice(
                    workspace_id=OTHER_WORKSPACE_ID,
                    operation_id=operation_id,
                    safe_number="INV-OTHER-OWNER",
                    amount_minor=123456,
                    currency="RUB",
                )
            )
            await db.commit()

    asyncio.run(seed())
    response = client.request(method, path, headers=headers, follow_redirects=False)
    assert response.status_code in {303, 403, 404}
    assert "INV-OTHER-OWNER" not in response.text
    assert provider.create_payloads == [] and provider.read_count == 0

    async def check_unchanged():
        async with client.app_state["sessionmaker"]() as db:
            operation = await db.get(BillingOperation, operation_id)
            invoice = await db.scalar(
                select(BillingInvoice).where(BillingInvoice.operation_id == operation_id)
            )
            assert operation.state == "provider_pending" and invoice.status == "pending"
            assert await db.scalar(select(func.count()).select_from(BillingOperation)) == 1
            assert await db.scalar(select(func.count()).select_from(BillingEntitlementGrant)) == 0

    asyncio.run(check_unchanged())


def test_expired_unknown_v2_renewal_blocks_new_money_and_recovers_late_success(
    client, monkeypatch, tmp_path
):
    test_confirmed_renewal_is_atomic_and_replay_safe(
        client, monkeypatch, tmp_path, path="poll", attempt=1, status="pending", purchase_schema=2
    )


def test_renewal_charge_rotates_saved_payment_method_key_in_place(
    client, monkeypatch, tmp_path: Path
) -> None:
    from twobrain_rec_server.billing import renewal_charge
    from twobrain_rec_server.billing.payment_methods import BillingEncryptionKeyring
    from twobrain_rec_server.billing.purchases import (
        compose_personal_catalog,
        storage_price_snapshot,
    )
    from twobrain_rec_server.db.models import BillingAuditEvent

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace_id, _ = _prepare_owner_session(client)
    old_key = Fernet.generate_key()
    new_key = Fernet.generate_key()
    old_key_file = tmp_path / "billing-v1.key"
    new_key_file = tmp_path / "billing-v2.key"
    old_key_file.write_bytes(old_key)
    new_key_file.write_bytes(new_key)

    settings = client.app.state.settings
    settings.credential_encryption_key_file = new_key_file
    settings.billing_payment_method_key_version = "billing-v2"
    settings.billing_payment_method_previous_key_file = old_key_file
    settings.billing_payment_method_previous_key_version = "billing-v1"

    old_sealed = BillingEncryptionKeyring("billing-v1", {"billing-v1": old_key}).seal(
        "pm_rotate_runtime_123"
    )
    now = datetime.now(UTC)
    paid_through = now + timedelta(hours=71)
    operation_id = uuid4()
    invoice_id = uuid4()
    method_id = uuid4()
    sent_payloads: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/v3/payments"
        payload = json.loads(request.content)
        sent_payloads.append(payload)
        return httpx.Response(
            200,
            json=dict(
                payload,
                id="pay-rotated-1",
                status="pending",
                created_at=now.isoformat(),
                recipient={"account_id": "shop-money-path"},
            ),
        )

    monkeypatch.setattr(
        renewal_charge,
        "YooKassaClient",
        lambda cfg: YooKassaClient(cfg, transport=httpx.MockTransport(handle)),
    )

    async def seed_and_charge() -> None:
        async with client.app_state["sessionmaker"]() as db:
            base_catalog = await renewal_charge._approved_catalog(db, cycle="month", now=now)
            assert base_catalog is not None
            subscription = WorkspaceSubscription(
                workspace_id=workspace_id,
                billing_owner_id=USER_ID,
                state="personal",
                plan_code="personal",
                cycle="month",
                paid_through=paid_through,
                capacity_bytes=5_000_000_000,
                recurring_allowed=True,
                recurring_authority_version=2,
                storage_price_consents={"base:month": base_catalog.as_dict()},
            )
            current_catalog, current_storage = await compose_personal_catalog(
                db, base=base_catalog, subscription=subscription, now=now
            )
            if current_storage is not None:
                snap = storage_price_snapshot(current_storage)
                subscription.storage_price_consents[
                    f"{current_storage.capacity_bytes}:{current_storage.cycle}"
                ] = snap
            db.add(subscription)
            db.add(
                BillingPaymentMethod(
                    id=method_id,
                    workspace_id=workspace_id,
                    owner_user_id=USER_ID,
                    encrypted_provider_ref=old_sealed.ciphertext,
                    key_version="billing-v1",
                    kind="bank_card",
                    masked_label="•••• 4242",
                    state="active",
                    is_default=True,
                    verified_at=now - timedelta(days=30),
                )
            )
            db.add(
                BillingOperation(
                    id=operation_id,
                    workspace_id=workspace_id,
                    kind="renewal",
                    idempotency_key=f"renewal-rotate:{operation_id}",
                    state="scheduled",
                    provider_key_expires_at=now + timedelta(hours=24),
                    request_snapshot={
                        "plan_code": "personal",
                        "cycle": "month",
                        "billing_actor_user_id": str(USER_ID),
                        "paid_through_at": paid_through.isoformat(),
                        "recurring_authority_version": 2,
                        "renewal_attempt": 1,
                        "catalog_snapshot": current_catalog.as_dict(),
                        "storage_price_snapshot": storage_price_snapshot(current_storage),
                    },
                )
            )
            await db.flush()
            db.add(
                BillingInvoice(
                    id=invoice_id,
                    workspace_id=workspace_id,
                    operation_id=operation_id,
                    safe_number="INV-ROTATE-1",
                    amount_minor=current_catalog.amount_minor,
                    currency="RUB",
                    status="pending",
                    receipt_contact_snapshot=RECEIPT_EMAIL,
                )
            )
            await db.commit()

        async with client.app_state["sessionmaker"]() as db:
            result = await renewal_charge.charge_renewal_operation(
                db,
                settings,
                operation_id=operation_id,
                workspace_id=workspace_id,
                now=now,
            )
            assert result.status == "sent"
            assert result.provider_id == "pay-rotated-1"

        async with client.app_state["sessionmaker"]() as db:
            method = await db.get(BillingPaymentMethod, method_id)
            assert method is not None
            assert method.key_version == "billing-v2"
            assert method.encrypted_provider_ref != old_sealed.ciphertext
            assert (
                BillingEncryptionKeyring("billing-v2", {"billing-v2": new_key}).open(
                    ciphertext=method.encrypted_provider_ref,
                    key_version="billing-v2",
                )
                == "pm_rotate_runtime_123"
            )
            audit = await db.scalar(
                select(BillingAuditEvent).where(
                    BillingAuditEvent.workspace_id == workspace_id,
                    BillingAuditEvent.action == "payment_method.rotate_encryption_key",
                )
            )
            assert audit is not None
            assert audit.metadata_json == {
                "from_key_version": "billing-v1",
                "to_key_version": "billing-v2",
            }

    asyncio.run(seed_and_charge())
    assert len(sent_payloads) == 1
    assert sent_payloads[0]["payment_method_id"] == "pm_rotate_runtime_123"
