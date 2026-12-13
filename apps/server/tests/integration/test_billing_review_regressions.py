"""Payment review edge cases exercised against PostgreSQL and HTTP."""

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from tests.integration.test_billing_purchase_journey import seed_catalog_and_budget
from tests.unit.test_billing_money_path_e2e import (
    USER_ID,
    _approved_month_catalog,
    _configure_billing,
    _prepare_owner_session,
)
from twobrain_rec_server.billing.purchases import calculate_storage_purchase
from twobrain_rec_server.db.models import (
    BillingEntitlementGrant,
    BillingInvoice,
    BillingOperation,
    PromotionCampaign,
    TimeCreditLedgerEntry,
    WorkspaceSubscription,
)

CREATION_REJECTED_MESSAGE = "Оплата не началась. Попробуйте еще раз или напишите в поддержку."
RECURRING_UNAVAILABLE_MESSAGE = (
    "Оплата не началась. Автопродление недоступно. Вернитесь к оплате и снимите галочку "
    "автоматических списаний, чтобы оплатить один период."
)


def seed_periods(client, workspace, *, bonus=False, mixed=False):
    now = datetime.now(UTC)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            subscription = await db.scalar(
                select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace)
            )
            if subscription is None:
                subscription = WorkspaceSubscription(workspace_id=workspace)
                db.add(subscription)
            subscription.plan_code = subscription.state = "personal"
            subscription.billing_owner_id = USER_ID
            subscription.cycle = "year" if mixed else "month"
            subscription.capacity_bytes = 5_000_000_000
            subscription.next_capacity_version = 0
            boundary = now + timedelta(days=15)
            next_start = boundary + timedelta(days=7 if bonus else 0)
            subscription.paid_through = next_start + timedelta(days=365 if mixed else 30)
            for cycle, start, end in [
                ("month", now - timedelta(days=15), boundary),
                (subscription.cycle, next_start, subscription.paid_through),
            ]:
                operation = BillingOperation(
                    workspace_id=workspace,
                    kind="renewal",
                    state="succeeded",
                    idempotency_key=str(uuid4()),
                    request_snapshot={},
                )
                db.add(operation)
                await db.flush()
                invoice = BillingInvoice(
                    workspace_id=workspace,
                    operation_id=operation.id,
                    safe_number=f"INV-{uuid4().hex}",
                    amount_minor=100000,
                    currency="RUB",
                    status="succeeded",
                    plan_snapshot={"purchase_schema": 2, "cycle": cycle},
                )
                db.add(invoice)
                await db.flush()
                db.add(
                    BillingEntitlementGrant(
                        workspace_id=workspace,
                        invoice_id=invoice.id,
                        provider_payment_id=str(uuid4()),
                        plan_code="personal",
                        cycle=cycle,
                        starts_at=start,
                        ends_at=end,
                        amount_minor=100000,
                        currency="RUB",
                    )
                )
            if bonus:
                db.add(
                    TimeCreditLedgerEntry(
                        workspace_id=workspace,
                        source_ref=str(uuid4()),
                        days=7,
                        state="applied",
                        maturity_at=now,
                        expires_at=now + timedelta(days=90),
                        applied_start=boundary,
                        applied_end=next_start,
                        capacity_snapshot_bytes=5_000_000_000,
                    )
                )
            await db.commit()

    asyncio.run(run())
    return now


def test_future_bonus_defers_whole_upgrade_without_charging_paid_segments(client, tmp_path):
    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    now = seed_periods(client, workspace, bonus=True)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            subscription = await db.scalar(
                select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace)
            )
            quote = await calculate_storage_purchase(
                db, subscription=subscription, target_capacity_bytes=10_000_000_000, now=now
            )
            assert quote.deferred_to_renewal
            assert quote.payable_amount_minor == 0
            assert quote.segments == ()

    asyncio.run(run())


@pytest.mark.parametrize("campaign_cycle", ["year", None])
def test_storage_promo_applies_only_when_all_charged_periods_are_eligible(
    client, tmp_path, campaign_cycle
):
    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    seed_periods(client, workspace, mixed=True)

    async def campaign():
        async with client.app_state["sessionmaker"]() as db:
            rows = list(await db.scalars(select(PromotionCampaign)))
            row = next(r for r in rows if r.policy_snapshot["purposes"] == ["storage_upgrade"])
            row.cycle = campaign_cycle
            await db.commit()

    asyncio.run(campaign())
    response = client.post(
        "/billing/storage/preview",
        headers=headers,
        data={"package_count": "1", "promo_code": "SYNTHSTORE"},
    )
    assert response.status_code == (409 if campaign_cycle else 200)
    if campaign_cycle:
        assert "Промокод не подходит ко всем оплачиваемым периодам" in response.text, response.text[
            -4000:
        ]


def test_storage_invoice_explains_capacity_and_each_prorated_period(client, tmp_path):
    _configure_billing(client, tmp_path)
    workspace, headers = _prepare_owner_session(client)

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            operation = BillingOperation(
                workspace_id=workspace,
                kind="storage_upgrade",
                state="succeeded",
                idempotency_key=str(uuid4()),
                request_snapshot={},
            )
            db.add(operation)
            await db.flush()
            db.add(
                BillingInvoice(
                    workspace_id=workspace,
                    operation_id=operation.id,
                    safe_number="INV-STORAGE-DETAIL",
                    amount_minor=40000,
                    currency="RUB",
                    status="succeeded",
                    plan_snapshot={
                        "purpose": "storage_upgrade",
                        "cycle": "month",
                        "target_capacity_bytes": 10_000_000_000,
                        "storage_segments": [
                            {
                                "starts_at": "2026-09-27T00:00:00+00:00",
                                "ends_at": "2026-10-12T00:00:00+00:00",
                                "capacity_bytes": 10_000_000_000,
                            },
                            {
                                "starts_at": "2026-10-12T00:00:00+00:00",
                                "ends_at": "2026-11-12T00:00:00+00:00",
                                "capacity_bytes": 10_000_000_000,
                            },
                        ],
                    },
                )
            )
            await db.commit()

    asyncio.run(seed())
    response = client.get("/billing/invoices/INV-STORAGE-DETAIL", headers=headers)
    assert response.status_code == 200
    assert "10 ГБ" in response.text
    assert "Оплаченные интервалы хранения" in response.text
    assert "27.09.2026" in response.text and "12.11.2026" in response.text


def test_campaign_cycle_change_after_preview_cannot_discount_ineligible_segments(client, tmp_path):
    from tests.integration.test_billing_purchase_journey import quote_id

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    seed_periods(client, workspace, mixed=True)

    async def set_cycle(value):
        async with client.app_state["sessionmaker"]() as db:
            rows = list(await db.scalars(select(PromotionCampaign)))
            row = next(r for r in rows if r.policy_snapshot["purposes"] == ["storage_upgrade"])
            row.cycle = value
            await db.commit()

    asyncio.run(set_cycle(None))
    preview = client.post(
        "/billing/storage/preview",
        headers=headers,
        data={"package_count": "1", "promo_code": "SYNTHSTORE"},
    )
    bound = quote_id(preview)
    asyncio.run(set_cycle("year"))
    response = client.post(
        "/billing/purchases/confirm",
        headers=headers,
        data={"quote_id": bound, "purchase_consent": "true"},
    )
    assert response.status_code == 409
    assert "Промокод не подходит ко всем оплачиваемым периодам" in response.text, response.text[
        -4000:
    ]

    async def verify():
        async with client.app_state["sessionmaker"]() as db:
            invoices = list(
                await db.scalars(
                    select(BillingInvoice).where(BillingInvoice.workspace_id == workspace)
                )
            )
            assert len(invoices) == 2  # Only the previously paid periods, no attempted charge.

    asyncio.run(verify())


def test_explicit_base_only_renewal_projects_five_gb_despite_old_capacity_cache(client, tmp_path):
    from twobrain_rec_server.billing.purchases import effective_paid_storage

    _configure_billing(client, tmp_path)
    workspace, _ = _prepare_owner_session(client)
    now = seed_periods(client, workspace)

    async def verify():
        async with client.app_state["sessionmaker"]() as db:
            subscription = await db.scalar(
                select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace)
            )
            subscription.capacity_bytes = 20_000_000_000
            assert (
                await effective_paid_storage(
                    db, subscription=subscription, now=now + timedelta(days=16)
                )
                == 5_000_000_000
            )

    asyncio.run(verify())


@pytest.mark.parametrize("purpose", ["initial_checkout", "storage_upgrade"])
@pytest.mark.parametrize("http_status", [400, 401, 403, 404, 405, 415, 429, "recurring403", 500, "timeout", "setup", "secret_io"])
def test_rejected_creation_releases_reservations_but_unknown_result_keeps_them(
    client, monkeypatch, tmp_path, purpose, http_status
):
    import httpx

    from tests.integration.test_billing_purchase_journey import quote_id
    from twobrain_rec_server.billing.yookassa import YooKassaClient
    from twobrain_rec_server.cabinet.web_routes import billing as routes
    from twobrain_rec_server.db.models import BillingAcceptanceBudget, PromotionRedemption
    from twobrain_rec_server.public.offers import PUBLIC_APPROVED_OFFER_VERSION

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    if purpose == "storage_upgrade":
        seed_periods(client, workspace)
    calls = []

    def reject(request):
        from tests.contract.test_yookassa_adapter import RECURRING_DENIAL

        calls.append(request.method)
        if http_status == "timeout":
            raise httpx.ReadTimeout("synthetic-private-description", request=request)
        return httpx.Response(403 if http_status == "recurring403" else http_status, json={
            "type": "error", "code": "forbidden" if http_status == "recurring403" else "synthetic",
            "description": RECURRING_DENIAL if http_status == "recurring403" else "synthetic-private-description",
            "id": "synthetic-private-request-id",
        })

    def provider_factory(settings):
        from twobrain_rec_server.billing.yookassa import YooKassaConfigurationError
        if http_status in {"setup", "secret_io"}:
            calls.append("setup")
            if http_status == "secret_io":
                raise PermissionError("synthetic secret unavailable")
            raise YooKassaConfigurationError("synthetic setup failure")
        return YooKassaClient(settings, transport=httpx.MockTransport(reject))

    monkeypatch.setattr(routes, "YooKassaClient", provider_factory)
    if purpose == "initial_checkout":
        preview_path = "/billing/checkout/preview"
        preview_data = {"cycle": "month", "promo_code": "SYNTHFIRST"}
        post_path = "/billing/checkout/start"
        post_data = {
            **preview_data,
            "idempotency_key": str(uuid4()),
            "offer_version": PUBLIC_APPROVED_OFFER_VERSION,
            "offer_consent": "true",
            "recurring_consent": "true",
        }
    else:
        preview_path = "/billing/storage/preview"
        preview_data = {"package_count": "1", "promo_code": "SYNTHSTORE"}
        post_path = "/billing/purchases/confirm"
        post_data = {"purchase_consent": "true"}
    preview = client.post(preview_path, headers=headers, data=preview_data)
    post_data["quote_id"] = quote_id(preview)
    for _ in range(2):
        response = client.post(post_path, headers=headers, data=post_data, follow_redirects=False)
        assert response.status_code == 303
    assert calls == (["setup"] if http_status in {"setup", "secret_io"} else ["POST"])

    async def state():
        async with client.app_state["sessionmaker"]() as db:
            op = await db.scalar(
                select(BillingOperation).where(
                    BillingOperation.workspace_id == workspace, BillingOperation.kind == purpose
                )
            )
            invoice = await db.scalar(
                select(BillingInvoice).where(BillingInvoice.operation_id == op.id)
            )
            budget = await db.scalar(
                select(BillingAcceptanceBudget).where(
                    BillingAcceptanceBudget.workspace_id == workspace
                )
            )
            promo = await db.scalar(
                select(PromotionRedemption).where(PromotionRedemption.invoice_id == invoice.id)
            )
            return op, invoice, budget, promo

    op, invoice, budget, promo = asyncio.run(state())
    assert budget.spent_minor == 0
    status_path = f"/billing/checkout/status/{invoice.safe_number}"
    for _ in range(2):
        page = client.get(status_path + "?result=provider_unavailable&reason=recurring_not_available", headers=headers)
        assert page.status_code == 200
        assert "synthetic-private" not in page.text
        if http_status not in {500, "timeout", "setup", "secret_io"}:
            assert '<h2 id="billing-operation-title">Не удалось начать оплату</h2>' in page.text
            specific = purpose == "initial_checkout" and http_status == "recurring403"
            assert (RECURRING_UNAVAILABLE_MESSAGE in page.text) is specific
            assert (CREATION_REJECTED_MESSAGE in page.text) is not specific
            cta = "Вернуться к оплате" if specific else "Попробовать снова"
            assert f">{cta}</a>" in page.text
        else:
            assert "Не удалось начать оплату" not in page.text
            assert RECURRING_UNAVAILABLE_MESSAGE not in page.text
            if http_status in {500, "timeout"}:
                assert "Проверить оплату" in page.text
                assert 'href="/billing/checkout?cycle=' not in page.text
                assert 'href="/billing/storage"' not in page.text
    assert calls == (["setup"] if http_status in {"setup", "secret_io"} else ["POST"])
    assert "synthetic-private" not in str(op.request_snapshot)
    failure = op.request_snapshot["provider_failure"]
    assert failure.get("reason") == ("recurring_not_available" if http_status == "recurring403" else None)
    assert set(failure) <= {"class", "http_status", "observed_at", "reason"}
    if http_status in {500, "timeout"}:
        assert op.state == invoice.status == "manual_resolution"
        assert budget.reserved_minor == invoice.amount_minor > 0
        assert promo.state == "reserved"
    else:
        assert op.state == invoice.status == "canceled"
        assert budget.reserved_minor == 0
        assert promo.state == "released"
        # A fresh calculation can use the same one-use promotion again.
        fresh = client.post(preview_path, headers=headers, data=preview_data)
        assert quote_id(fresh) != post_data["quote_id"]


@pytest.mark.parametrize(
    "changes,creation_rejected,recurring_not_available",
    [
        *[({"http_status": status}, True, False) for status in (400, 401, 403, 404, 405, 415, 429)],
        ({"reason": "recurring_not_available"}, True, True),
        ({"reason": "recurring_not_available", "recurring_consent": False}, True, False),
        ({"reason": "recurring_not_available", "recurring_consent": 1}, True, False),
        ({"reason": "recurring_not_available", "recurring_consent": "true"}, True, False),
        ({"reason": "recurring_not_available", "recurring_consent": None}, True, False),
        ({"reason": "synthetic-unknown"}, True, False),
        ({"reason": "recurring_not_available", "http_status": 400}, True, False),
        ({"reason": "recurring_not_available", "kind": "storage_upgrade"}, True, False),
        ({"purchase_schema": 1}, False, False),
        ({"purchase_schema": None}, False, False),
        ({"http_status": True}, False, False),
        ({"http_status": "403"}, False, False),
        ({"http_status": 402}, False, False),
        ({"http_status": 500}, False, False),
        ({"http_status": None}, False, False),
        ({"class": "provider_unavailable"}, False, False),
        ({"class": "synthetic-unknown"}, False, False),
        ({"provider_failure": None}, False, False),
        ({"provider_failure": []}, False, False),
        ({"provider_failure": {}}, False, False),
        ({"provider_id": "synthetic-bound"}, False, False),
        ({"state": "unknown", "invoice_status": "unknown"}, False, False),
        ({"state": "manual_resolution", "invoice_status": "manual_resolution"}, False, False),
        ({"invoice_status": "pending"}, False, False),
    ],
    ids=["400", "401", "old403", "404", "405", "415", "429", "known403", "saved-false",
         "saved-int", "saved-string", "saved-null", "unknown-reason", "reason400", "storage",
         "schema1", "missing-schema", "status-bool", "status-string", "402", "500", "missing-status",
         "unavailable-class", "unknown-class", "null-failure", "array-failure", "empty-failure",
         "genuine-bound-cancellation", "unknown", "manual", "invoice-pending"],
)
def test_creation_rejection_status_uses_only_authoritative_snapshot(
    client, monkeypatch, tmp_path, changes, creation_rejected, recurring_not_available,
):
    from tests.integration.test_billing_clarity import seed_payment
    from twobrain_rec_server.cabinet.web_routes import billing as routes

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_payment(client, workspace, state="canceled", cycle="year")

    def no_provider(*_args, **_kwargs):
        pytest.fail("Status GET must not dispatch or observe provider payments")

    monkeypatch.setattr(routes, "YooKassaClient", no_provider)
    contexts = []
    original_shell = routes._page_shell

    def capture_shell(*args, **kwargs):
        contexts.append(kwargs)
        return original_shell(*args, **kwargs)

    monkeypatch.setattr(routes, "_page_shell", capture_shell)

    async def prepare():
        async with client.app_state["sessionmaker"]() as db:
            op = await db.scalar(select(BillingOperation).where(BillingOperation.workspace_id == workspace))
            invoice = await db.scalar(select(BillingInvoice).where(BillingInvoice.operation_id == op.id))
            op.provider_id = changes.get("provider_id")
            op.state = changes.get("state", "canceled")
            op.kind = changes.get("kind", "initial_checkout")
            invoice.status = changes.get("invoice_status", "canceled")
            failure = {"class": changes.get("class", "provider_rejected"),
                       "http_status": changes.get("http_status", 403)}
            if "reason" in changes:
                failure["reason"] = changes["reason"]
            op.request_snapshot = {
                **op.request_snapshot,
                "purchase_schema": changes.get("purchase_schema", 2),
                "recurring_consent": changes.get("recurring_consent", True),
                "provider_failure": changes.get("provider_failure", failure),
            }
            await db.commit()
            return op.request_snapshot, op.state, invoice.status

    before = asyncio.run(prepare())
    for query in ("", "?result=provider_unavailable&creation_rejected=true&reason=recurring_not_available"):
        page = client.get("/billing/checkout/status/INV-CLARITY" + query, headers=headers)
        assert page.status_code == 200
        assert contexts[-1]["creation_rejected"] is creation_rejected
        assert contexts[-1]["recurring_not_available"] is recurring_not_available
        assert ('<h2 id="billing-operation-title">Не удалось начать оплату</h2>' in page.text) is creation_rejected
        assert (RECURRING_UNAVAILABLE_MESSAGE in page.text) is recurring_not_available
        assert (CREATION_REJECTED_MESSAGE in page.text) is (creation_rejected and not recurring_not_available)
        if creation_rejected:
            cta = "Вернуться к оплате" if recurring_not_available else "Попробовать снова"
            assert f">{cta}</a>" in page.text
        elif changes.get("state") in {"unknown", "manual_resolution"}:
            assert "Повторно платить не нужно. Результат появится здесь." in page.text
            assert "Проверить оплату" in page.text
            assert 'href="/billing/checkout?cycle=year"' not in page.text
        else:
            assert '<h2 id="billing-operation-title">Платеж отменен</h2>' in page.text
    async def after():
        async with client.app_state["sessionmaker"]() as db:
            ops = list(await db.scalars(select(BillingOperation).where(BillingOperation.workspace_id == workspace)))
            invoices = list(await db.scalars(select(BillingInvoice).where(BillingInvoice.workspace_id == workspace)))
            assert len(ops) == len(invoices) == 1
            return ops[0].request_snapshot, ops[0].state, invoices[0].status
    assert asyncio.run(after()) == before


def test_recurring_denial_retry_keeps_year_and_requires_explicit_manual_payment(client, monkeypatch, tmp_path):
    import httpx

    from tests.contract.test_yookassa_adapter import RECURRING_DENIAL
    from tests.integration.test_billing_promo_refresh import checkout_start_fields, promo_input
    from twobrain_rec_server.billing.promotions import promo_code_hash
    from twobrain_rec_server.billing.yookassa import YooKassaClient
    from twobrain_rec_server.cabinet.web_routes import billing as routes
    from twobrain_rec_server.db.models import BillingAcceptanceBudget, PromotionRedemption

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)

    async def allow_year():
        async with client.app_state["sessionmaker"]() as db:
            campaign = await db.scalar(select(PromotionCampaign).where(
                PromotionCampaign.code_hash == promo_code_hash("SYNTHFIRST")))
            campaign.cycle = None
            await db.commit()
    asyncio.run(allow_year())
    calls = []

    def provider(request):
        assert request.method == "POST" and request.url.path == "/v3/payments"
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(403, json={"type": "error", "code": "forbidden",
                "description": RECURRING_DENIAL, "id": "synthetic-private-request-id"})
        return httpx.Response(200, json={"id": "synthetic-manual-payment", "status": "pending",
            "confirmation": {"confirmation_url": "https://yookassa.test/checkout/manual"}})

    monkeypatch.setattr(routes, "YooKassaClient", lambda settings: YooKassaClient(settings, transport=httpx.MockTransport(provider)))
    preview = client.post("/billing/checkout/preview", headers=headers,
                          data={"cycle": "year", "promo_code": "SYNTHFIRST"})
    first_fields = {**checkout_start_fields(preview), "promo_code": "SYNTHFIRST",
                    "offer_consent": "true", "recurring_consent": "true"}
    rejected = client.post("/billing/checkout/start", headers=headers, data=first_fields, follow_redirects=False)
    assert rejected.status_code == 303, rejected.text
    assert calls[0]["save_payment_method"] is True
    original_status = rejected.headers["location"]
    duplicate = client.post("/billing/checkout/start", headers=headers, data=first_fields, follow_redirects=False)
    assert duplicate.status_code == 303
    assert urlsplit(duplicate.headers["location"]).path == urlsplit(original_status).path
    for _ in range(2):
        status = client.get(original_status, headers=headers)
        assert RECURRING_UNAVAILABLE_MESSAGE in status.text
        assert 'href="/billing/checkout?cycle=year">Вернуться к оплате</a>' in status.text
        retry = client.get("/billing/checkout?cycle=year", headers=headers)
        assert retry.status_code == 200
        assert promo_input(retry) == ""  # Created operation consumed the old draft.
        assert 'name="cycle" value="year"' in retry.text
        recurring = re.search(r'<input[^>]*name="recurring_consent"[^>]*>', retry.text).group()
        offer = re.search(r'<input[^>]*name="offer_consent"[^>]*>', retry.text).group()
        assert "checked" in recurring and "required" not in recurring
        assert "checked" not in offer and "required" in offer
    assert len(calls) == 1

    async def inspect():
        async with client.app_state["sessionmaker"]() as db:
            ops = list(await db.scalars(select(BillingOperation).where(
                BillingOperation.workspace_id == workspace).order_by(BillingOperation.created_at)))
            invoices = list(await db.scalars(select(BillingInvoice).where(BillingInvoice.workspace_id == workspace)))
            promos = list(await db.scalars(select(PromotionRedemption).where(PromotionRedemption.workspace_id == workspace)))
            budget = await db.scalar(select(BillingAcceptanceBudget).where(BillingAcceptanceBudget.workspace_id == workspace))
            return ops, invoices, promos, budget
    ops, invoices, promos, budget = asyncio.run(inspect())
    assert len(ops) == len(invoices) == len(promos) == 1
    assert ops[0].state == invoices[0].status == "canceled"
    assert ops[0].provider_id is None and ops[0].request_snapshot["recurring_consent"] is True
    assert invoices[0].plan_snapshot["recurring_consent"] is True
    assert promos[0].state == "released" and budget.reserved_minor == budget.spent_minor == 0

    # Only a fresh explicit preview reapplies the released promotion; retry GET did not.
    manual = client.post("/billing/checkout/preview", headers=headers,
                         data={"cycle": "year", "promo_code": "SYNTHFIRST", "recurring_consent": "false"})
    manual_fields = {**checkout_start_fields(manual), "promo_code": "SYNTHFIRST", "recurring_consent": "false"}
    assert manual_fields["quote_id"] != first_fields["quote_id"]
    assert promo_input(manual) == "SYNTHFIRST"
    assert "checked" not in re.search(r'<input[^>]*name="offer_consent"[^>]*>', manual.text).group()
    blocked = client.post("/billing/checkout/start", headers=headers, data=manual_fields, follow_redirects=False)
    assert blocked.status_code == 303 and len(calls) == 1
    accepted = client.post("/billing/checkout/start", headers=headers,
                          data={**manual_fields, "offer_consent": "true"}, follow_redirects=False)
    assert accepted.status_code == 303
    assert accepted.headers["location"] == "https://yookassa.test/checkout/manual"
    assert len(calls) == 2 and calls[1]["save_payment_method"] is False
    assert calls[1]["metadata"]["operation_id"] != calls[0]["metadata"]["operation_id"]
    for _ in range(2):
        client.get(original_status, headers=headers)
    # Two duplicate POSTs total stay within the real five-attempt rate limit.
    duplicate = client.post("/billing/checkout/start", headers=headers, data=first_fields, follow_redirects=False)
    assert duplicate.status_code == 303
    assert urlsplit(duplicate.headers["location"]).path == urlsplit(original_status).path
    assert len(calls) == 2
    ops, invoices, promos, budget = asyncio.run(inspect())
    assert len(ops) == len(invoices) == 2
    assert len(promos) == 1  # Released workspace/campaign reservation is reused.
    assert ops[0].request_snapshot["recurring_consent"] is True
    assert ops[1].request_snapshot["recurring_consent"] is False
    assert ops[1].request_snapshot["offer_consent"] is True
    assert ops[1].provider_id == "synthetic-manual-payment"
    manual_invoice = next(invoice for invoice in invoices if invoice.operation_id == ops[1].id)
    assert manual_invoice.plan_snapshot["recurring_consent"] is False
    assert promos[0].state == "reserved" and promos[0].invoice_id == manual_invoice.id
    assert budget.spent_minor == 0 and budget.reserved_minor == manual_invoice.amount_minor > 0


def test_partly_expired_storage_keeps_valid_access_and_one_financial_remedy(client, tmp_path):
    from twobrain_rec_server.billing.purchases import grant_confirmed_storage
    from twobrain_rec_server.db.models import (
        BillingNotificationDelivery,
        BillingStorageEntitlementGrant,
    )

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    now = seed_periods(client, workspace)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.scalar(
                select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace)
            )
            calculation = await calculate_storage_purchase(
                db, subscription=sub, target_capacity_bytes=10_000_000_000, now=now
            )
            segments = [item.as_dict() for item in calculation.segments]
            assert len(segments) == 2
            op = BillingOperation(
                workspace_id=workspace,
                kind="storage_upgrade",
                state="unknown",
                idempotency_key=str(uuid4()),
                request_snapshot={
                    "purchase_schema": 2,
                    "storage_segments": segments,
                    "selection_version": 0,
                    "target_capacity_bytes": 10_000_000_000,
                },
            )
            db.add(op)
            await db.flush()
            invoice = BillingInvoice(
                workspace_id=workspace,
                operation_id=op.id,
                safe_number=f"INV-{uuid4().hex}",
                amount_minor=calculation.payable_amount_minor,
                currency="RUB",
                plan_snapshot={"storage_segments": segments},
            )
            db.add(invoice)
            await db.flush()
            late = now + timedelta(days=16)
            for _ in range(2):
                assert (
                    await grant_confirmed_storage(db, operation=op, invoice=invoice, now=late)
                    == "service_expired"
                )
                assert op.state == "reconciliation_gap" and invoice.status == "succeeded"
            grants = list(
                await db.scalars(
                    select(BillingStorageEntitlementGrant).where(
                        BillingStorageEntitlementGrant.invoice_id == invoice.id
                    )
                )
            )
            assert len(grants) == 1
            assert grants[0].base_grant_id == calculation.segments[1].base_grant_id
            assert sub.capacity_bytes == 10_000_000_000
            assert sub.application_version == 1 and sub.next_capacity_version == 1
            assert op.request_snapshot["reconciliation_detail"]["expired_segment_indices"] == [0]
            notices = list(
                await db.scalars(
                    select(BillingNotificationDelivery).where(
                        BillingNotificationDelivery.event_id == f"payment:{invoice.id}:service_gap"
                    )
                )
            )
            assert len(notices) == 1
            await db.commit()

    asyncio.run(run())


@pytest.mark.parametrize("resume_state", ["scope_closed", "exhausted"])
def test_resume_rejects_closed_scope_or_exhausted_attempts(client, tmp_path, resume_state):
    import re

    from twobrain_rec_server.db.models import BillingPaymentMethod

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_periods(client, workspace)

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.scalar(
                select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace)
            )
            sub.recurring_allowed = False
            sub.recurring_authority_version = 2
            db.add(
                BillingPaymentMethod(
                    workspace_id=workspace,
                    owner_user_id=USER_ID,
                    encrypted_provider_ref="synthetic",
                    key_version="synthetic",
                    masked_label="Карта •••• 1111",
                    state="active",
                    is_default=True,
                    verified_at=datetime.now(UTC),
                )
            )
            await db.commit()

    asyncio.run(seed())
    page = client.get("/billing", headers=headers)
    match = re.search(r'name="resume_quote_id" value="([^"]+)"', page.text)
    assert match
    if resume_state == "scope_closed":
        client.app.state.settings.billing_checkout_workspace_ids = frozenset()
    else:

        async def exhaust():
            async with client.app_state["sessionmaker"]() as db:
                sub = await db.scalar(
                    select(WorkspaceSubscription).where(
                        WorkspaceSubscription.workspace_id == workspace
                    )
                )
                for attempt in (1, 2, 3):
                    db.add(
                        BillingOperation(
                            workspace_id=workspace,
                            kind="renewal",
                            state="canceled",
                            idempotency_key=str(uuid4()),
                            request_snapshot={
                                "renewal_attempt": attempt,
                                "paid_through_at": sub.paid_through.isoformat(),
                            },
                        )
                    )
                await db.commit()

        asyncio.run(exhaust())
    new_page = client.get("/billing", headers=headers)
    assert 'name="resume_quote_id"' not in new_page.text
    response = client.post(
        "/billing/subscription/resume",
        headers=headers,
        follow_redirects=False,
        data={
            "expected_authority_version": "2",
            "resume_consent": "true",
            "resume_quote_id": match.group(1),
        },
    )
    assert response.status_code == 303 and "result=resumed" not in response.headers["location"]

    async def unchanged():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.scalar(
                select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace)
            )
            assert sub.recurring_allowed is False

    asyncio.run(unchanged())


@pytest.mark.parametrize("renewal_state", ["scheduled", "sent", "unknown"])
def test_cycle_checkout_cancels_only_unsent_renewals(client, monkeypatch, tmp_path, renewal_state):
    import httpx

    from tests.integration.test_billing_purchase_journey import quote_id
    from tests.unit.test_billing_money_path_e2e import _FakeYooKassa
    from twobrain_rec_server.billing.yookassa import YooKassaClient
    from twobrain_rec_server.cabinet.web_routes import billing as routes
    from twobrain_rec_server.public.offers import PUBLIC_APPROVED_OFFER_VERSION

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_periods(client, workspace)
    bound = quote_id(client.get("/billing/checkout?cycle=year", headers=headers))
    pending_id = uuid4()

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                BillingOperation(
                    id=pending_id,
                    workspace_id=workspace,
                    kind="renewal",
                    state=renewal_state,
                    idempotency_key=str(uuid4()),
                    request_snapshot={},
                )
            )
            await db.flush()
            db.add(
                BillingInvoice(
                    workspace_id=workspace,
                    operation_id=pending_id,
                    safe_number="INV-PENDINGRENEWAL",
                    amount_minor=100000,
                    currency="RUB",
                    plan_snapshot={},
                )
            )
            await db.commit()

    asyncio.run(seed())
    provider = _FakeYooKassa(saved_card=True)
    monkeypatch.setattr(
        routes,
        "YooKassaClient",
        lambda settings: YooKassaClient(settings, transport=httpx.MockTransport(provider.handle)),
    )
    response = client.post(
        "/billing/checkout/start",
        headers=headers,
        follow_redirects=False,
        data={
            "cycle": "year",
            "quote_id": bound,
            "idempotency_key": str(uuid4()),
            "offer_version": PUBLIC_APPROVED_OFFER_VERSION,
            "offer_consent": "true",
            "recurring_consent": "true",
        },
    )
    assert response.status_code == 303
    assert len(provider.create_payloads) == (1 if renewal_state == "scheduled" else 0)

    async def check():
        async with client.app_state["sessionmaker"]() as db:
            op = await db.get(BillingOperation, pending_id)
            assert op.state == ("canceled" if renewal_state == "scheduled" else renewal_state)

    asyncio.run(check())


def test_checkout_refresh_reuses_quote_and_removes_only_unconsumed_expired_rows(
    client, tmp_path, monkeypatch
):
    from tests.integration.test_billing_purchase_journey import quote_id
    from twobrain_rec_server.db.models import BillingPurchaseQuote

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    first = quote_id(client.get("/billing/checkout", headers=headers))
    assert quote_id(client.get("/billing/checkout", headers=headers)) == first

    from twobrain_rec_server.cabinet.web_routes import billing as routes

    later = datetime.now(UTC) + timedelta(hours=1)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return later if tz else later.replace(tzinfo=None)

    monkeypatch.setattr(routes, "datetime", FixedDateTime)
    assert quote_id(client.get("/billing/checkout", headers=headers)) != first

    async def removed():
        async with client.app_state["sessionmaker"]() as db:
            assert await db.get(BillingPurchaseQuote, __import__("uuid").UUID(first)) is None

    asyncio.run(removed())


@pytest.mark.parametrize("snapshot", [
    {"purpose": "initial_checkout", "catalog_snapshot": {"storage_bytes": 15_000_000_000}},
    {"purpose": "initial_checkout", "storage_price_snapshot": {"capacity_bytes": 15_000_000_000}},
    {"purpose": "renewal", "storage_capacity_bytes": 15_000_000_000},
])
def test_composite_subscription_invoice_displays_purchased_capacity(client, tmp_path, snapshot):
    _configure_billing(client, tmp_path)
    workspace, headers = _prepare_owner_session(client)

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            operation = BillingOperation(workspace_id=workspace, kind=snapshot["purpose"],
                state="succeeded", idempotency_key=str(uuid4()), request_snapshot=snapshot)
            db.add(operation)
            await db.flush()
            db.add(BillingInvoice(workspace_id=workspace, operation_id=operation.id,
                safe_number="INV-COMPOSITE-CAPACITY", amount_minor=150000, currency="RUB",
                status="succeeded", plan_snapshot={"cycle": "month", **snapshot}))
            await db.commit()
    asyncio.run(seed())
    response = client.get("/billing/invoices/INV-COMPOSITE-CAPACITY", headers=headers)
    assert response.status_code == 200
    assert "15 ГБ" in response.text


@pytest.mark.parametrize("state", ["scheduled", "unknown", "sent"])
def test_cancel_unsent_renewal_releases_only_retriable_reservation(client, tmp_path, state):
    from twobrain_rec_server.billing.purchases import reserve_acceptance_budget
    from twobrain_rec_server.billing.renewal_charge import cancel_unsent_renewals
    from twobrain_rec_server.db.models import BillingAcceptanceBudget, BillingAcceptanceReservation

    _configure_billing(client, tmp_path)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            op = BillingOperation(workspace_id=workspace, kind="renewal", state=state,
                                  idempotency_key=str(uuid4()), request_snapshot={})
            db.add(op)
            await db.flush()
            invoice = BillingInvoice(workspace_id=workspace, operation_id=op.id,
                                     safe_number=f"INV-{uuid4().hex}", amount_minor=1000,
                                     currency="RUB", plan_snapshot={})
            db.add(invoice)
            await reserve_acceptance_budget(db, workspace_id=workspace, operation_id=op.id,
                                            amount_minor=1000, now=datetime.now(UTC))
            await cancel_unsent_renewals(db, workspace_id=workspace, reason="authority_cancelled")
            await db.flush()
            budget = await db.scalar(select(BillingAcceptanceBudget).where(
                BillingAcceptanceBudget.workspace_id == workspace))
            reservation = await db.scalar(select(BillingAcceptanceReservation).where(
                BillingAcceptanceReservation.operation_id == op.id))
            assert budget.reserved_minor == (0 if state == "scheduled" else 1000)
            assert reservation.state == ("released" if state == "scheduled" else "reserved")
            assert invoice.status == ("canceled" if state == "scheduled" else "pending")
    asyncio.run(run())


@pytest.mark.parametrize("state", ["scheduled", "unknown", "sent"])
def test_cutoff_finalizes_only_unsent_attempt_and_its_budget(client, tmp_path, state):
    from twobrain_rec_server.billing.purchases import reserve_acceptance_budget
    from twobrain_rec_server.billing.renewal_charge import project_renewal_cutoffs
    from twobrain_rec_server.db.models import BillingAcceptanceBudget

    _configure_billing(client, tmp_path)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            now = datetime.now(UTC)
            sub = WorkspaceSubscription(workspace_id=workspace, billing_owner_id=USER_ID,
                                        state="personal", plan_code="personal", cycle="month",
                                        paid_through=now, recurring_allowed=True,
                                        recurring_authority_version=1)
            db.add(sub)
            op = BillingOperation(workspace_id=workspace, kind="renewal", state=state,
                                  idempotency_key=str(uuid4()), request_snapshot={},
                                  provider_key_expires_at=now)
            db.add(op)
            await db.flush()
            invoice = BillingInvoice(workspace_id=workspace, operation_id=op.id,
                                     safe_number=f"INV-{uuid4().hex}", amount_minor=1000,
                                     currency="RUB", plan_snapshot={})
            db.add(invoice)
            await reserve_acceptance_budget(db, workspace_id=workspace, operation_id=op.id,
                                            amount_minor=1000, now=now)
            assert await project_renewal_cutoffs(db, now=now) == 1
            assert sub.state == "free"
            assert sub.recurring_allowed is (state != "scheduled")
            assert op.state == ("canceled" if state == "scheduled" else state)
            budget = await db.scalar(select(BillingAcceptanceBudget).where(
                BillingAcceptanceBudget.workspace_id == workspace))
            assert budget.reserved_minor == (0 if state == "scheduled" else 1000)
    asyncio.run(run())


@pytest.mark.parametrize("kind", ["initial_checkout", "renewal", "early_renewal"])
@pytest.mark.parametrize("previous_state", ["unknown", "manual_resolution"])
@pytest.mark.parametrize("cycle", ["month", "year"])
def test_late_confirmed_base_payment_delivers_a_current_full_period(
    client, tmp_path, kind, previous_state, cycle
):
    from twobrain_rec_server.billing.reconciliation import ProviderScope
    from twobrain_rec_server.billing.webhook_reconciliation import apply_confirmed_purchase

    _configure_billing(client, tmp_path)
    workspace, _ = _prepare_owner_session(client)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            now = datetime.now(UTC)
            captured = now - timedelta(days=400)
            sub = WorkspaceSubscription(workspace_id=workspace, billing_owner_id=USER_ID,
                                        state="free", plan_code="free", cycle="none",
                                        paid_through=captured - timedelta(days=1),
                                        recurring_allowed=False, recurring_authority_version=2)
            db.add(sub)
            op = BillingOperation(workspace_id=workspace, kind=kind, state=previous_state,
                                  provider_id=f"synthetic-{uuid4().hex}", idempotency_key=str(uuid4()),
                                  request_snapshot={"purchase_schema": 2, "plan_code": "personal",
                                                    "cycle": cycle, "billing_actor_user_id": str(USER_ID),
                                                    "recurring_authority_version": 1,
                                                    "provider_environment": "test",
                                                    "provider_shop_id": "123"})
            db.add(op)
            await db.flush()
            invoice = BillingInvoice(workspace_id=workspace, operation_id=op.id,
                                     safe_number=f"INV-{uuid4().hex}", amount_minor=1000,
                                     currency="RUB", plan_snapshot=dict(op.request_snapshot))
            db.add(invoice)
            await db.flush()
            payload = {"id": op.provider_id, "status": "succeeded", "test": True,
                       "recipient": {"account_id": "123"},
                       "amount": {"value": "10.00", "currency": "RUB"},
                       "created_at": captured.isoformat(), "captured_at": captured.isoformat(),
                       "metadata": {"workspace_id": str(workspace), "operation_id": str(op.id),
                                    "invoice_number": invoice.safe_number}}
            for expected in ["granted", "duplicate"]:
                assert await apply_confirmed_purchase(
                    db, client.app.state.settings, operation=op, payload=payload,
                    scope=ProviderScope(environment="test", shop_id="123"),
                ) == expected
            grant = await db.scalar(select(BillingEntitlementGrant).where(
                BillingEntitlementGrant.invoice_id == invoice.id))
            assert grant.starts_at >= now
            assert grant.ends_at >= now + timedelta(days=28 if cycle == "month" else 365)
            assert sub.paid_through == grant.ends_at
            assert sub.recurring_allowed is False
            assert invoice.plan_snapshot["provider_paid_at"] == captured.isoformat()
    asyncio.run(run())


@pytest.mark.parametrize("kind", ["renewal", "early_renewal"])
@pytest.mark.parametrize("mismatch", ["payer", "subscription"])
def test_paid_renewal_owner_change_has_one_visible_service_resolution(client, tmp_path, kind, mismatch):
    from twobrain_rec_server.billing.entitlements import grant_confirmed_renewal
    from twobrain_rec_server.billing.purchases import reserve_acceptance_budget
    from twobrain_rec_server.db.models import (
        BillingAcceptanceBudget,
        BillingAcceptanceReservation,
        BillingNotificationDelivery,
        PromotionRedemption,
        UserIdentity,
        Workspace,
    )

    _configure_billing(client, tmp_path)
    workspace, headers = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            # Current workspace owner remains the authenticated owner; the paid
            # operation or stale subscription refers to a different authority.
            prior_owner = uuid4()
            space = await db.get(Workspace, workspace)
            db.add(UserIdentity(id=prior_owner, organization_id=space.organization_id,
                                external_subject=f"synthetic-{prior_owner}"))
            await db.flush()
            sub = WorkspaceSubscription(workspace_id=workspace,
                                        billing_owner_id=USER_ID if mismatch == "payer" else prior_owner,
                                        state="free", plan_code="free", recurring_allowed=False)
            db.add(sub)
            op = BillingOperation(workspace_id=workspace, kind=kind, state="unknown",
                                  provider_id=f"synthetic-{uuid4().hex}", idempotency_key=str(uuid4()),
                                  request_snapshot={"purchase_schema": 2, "plan_code": "personal",
                                                    "cycle": "month", "billing_actor_user_id": str(prior_owner),
                                                    "recurring_authority_version": 1})
            db.add(op)
            await db.flush()
            invoice = BillingInvoice(workspace_id=workspace, operation_id=op.id,
                                     safe_number=f"INV-{uuid4().hex}", amount_minor=1000,
                                     currency="RUB", receipt_contact_snapshot="prior-payer@prior-payer.example",
                                     plan_snapshot={**op.request_snapshot,
                                         "payment_method_label": "•••• 4321",
                                         "receipt_registration": "succeeded",
                                         "receipt_url": "https://yookassa.ru/private-demo"})
            db.add(invoice)
            await db.flush()
            await reserve_acceptance_budget(db, workspace_id=workspace, operation_id=op.id,
                                            amount_minor=1000, now=datetime.now(UTC))
            campaign = await db.scalar(select(PromotionCampaign).where(
                PromotionCampaign.campaign_version == "synthetic-v1").limit(1))
            redemption = PromotionRedemption(campaign_id=campaign.id, workspace_id=workspace,
                invoice_id=invoice.id, reservation_key=str(uuid4()), code_hash=campaign.code_hash,
                list_amount_minor=100000, payable_amount_minor=1000, discount_percent=99,
                state="reserved")
            db.add(redemption)
            await db.flush()
            details = None
            for _ in range(2):
                await grant_confirmed_renewal(db, workspace_id=workspace,
                    provider_payment_id=op.provider_id, amount_minor=1000, currency="RUB",
                    grant_starts_at=datetime.now(UTC))
                assert invoice.status == "succeeded"
                assert invoice.plan_snapshot.get("service_resolution")
                if details is None:
                    details = dict(op.request_snapshot["reconciliation_detail"])
                assert op.request_snapshot["reconciliation_detail"] == details
            assert await db.scalar(select(BillingEntitlementGrant).where(
                BillingEntitlementGrant.invoice_id == invoice.id)) is None
            notices = list(await db.scalars(select(BillingNotificationDelivery).where(
                BillingNotificationDelivery.event_id == f"payment:{invoice.id}:service_gap")))
            assert len(notices) == 1 and notices[0].recipient_id == USER_ID
            budget = await db.scalar(select(BillingAcceptanceBudget).where(
                BillingAcceptanceBudget.workspace_id == workspace))
            reservation = await db.scalar(select(BillingAcceptanceReservation).where(
                BillingAcceptanceReservation.operation_id == op.id))
            assert budget.reserved_minor == 0 and budget.spent_minor == 1000
            assert reservation.state == "spent"
            assert redemption.state == "redeemed"
            await db.refresh(campaign)
            assert campaign.reserved_count == 0 and campaign.redeemed_count == 1
            ordinary_op = BillingOperation(workspace_id=workspace, kind="renewal", state="succeeded",
                idempotency_key=str(uuid4()), request_snapshot={})
            db.add(ordinary_op)
            await db.flush()
            ordinary = BillingInvoice(workspace_id=workspace, operation_id=ordinary_op.id,
                safe_number=f"INV-{uuid4().hex}", amount_minor=1000, currency="RUB",
                status="succeeded", plan_snapshot={})
            db.add(ordinary)
            sub.paid_through = datetime.now(UTC) + timedelta(days=15)
            sub.recurring_allowed = True
            await db.commit()
            return invoice.safe_number, ordinary.safe_number, prior_owner, sub.recurring_authority_version
    number, ordinary_number, prior_owner, authority = asyncio.run(run())
    assert "Оплата подтверждена; услуга требует сверки" in client.get("/billing/history", headers=headers).text
    page = client.get(f"/billing/invoices/{number}", headers=headers)
    assert "услуга требует сверки" in page.text
    if mismatch == "subscription":
        assert "•••• 4321" not in page.text and "prior-payer.example" not in page.text
        assert "https://yookassa.ru/private-demo" not in page.text
        history = client.get("/billing/history", headers=headers)
        assert ordinary_number not in history.text and "•••• 4321" not in history.text
        hidden = client.get(f"/billing/invoices/{ordinary_number}", headers=headers, follow_redirects=False)
        assert hidden.status_code == 303 and "not_found" in hidden.headers["location"]
        denied = client.post("/billing/subscription/cancel", headers=headers,
                             data={"expected_authority_version": authority}, follow_redirects=False)
        assert denied.status_code == 303 and "unavailable" in denied.headers["location"]

        async def verify_authority():
            async with client.app_state["sessionmaker"]() as db:
                subscription = await db.scalar(select(WorkspaceSubscription).where(
                    WorkspaceSubscription.workspace_id == workspace))
                assert subscription.billing_owner_id == prior_owner
                assert subscription.recurring_allowed is True
                assert subscription.recurring_authority_version == authority
        asyncio.run(verify_authority())


def test_cutoff_waits_for_payment_and_rechecks_the_extended_period(client, tmp_path, monkeypatch):
    from twobrain_rec_server.billing import renewal_charge
    from twobrain_rec_server.billing.purchases import reserve_acceptance_budget
    from twobrain_rec_server.billing.reconciliation import ProviderScope
    from twobrain_rec_server.billing.storage import lock_storage_workspace
    from twobrain_rec_server.billing.webhook_reconciliation import apply_confirmed_purchase
    from twobrain_rec_server.db.models import BillingAcceptanceBudget

    _configure_billing(client, tmp_path)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)

    async def run():
        now = datetime.now(UTC)
        async with client.app_state["sessionmaker"]() as seed:
            seed.add(WorkspaceSubscription(workspace_id=workspace, billing_owner_id=USER_ID,
                state="personal", plan_code="personal", cycle="month", paid_through=now,
                recurring_allowed=False, recurring_authority_version=2))
            op = BillingOperation(workspace_id=workspace, kind="renewal", state="unknown",
                provider_id=f"synthetic-{uuid4().hex}", idempotency_key=str(uuid4()),
                request_snapshot={"purchase_schema": 2, "plan_code": "personal", "cycle": "month",
                    "billing_actor_user_id": str(USER_ID), "recurring_authority_version": 1,
                    "provider_environment": "test", "provider_shop_id": "123"})
            seed.add(op)
            await seed.flush()
            invoice = BillingInvoice(workspace_id=workspace, operation_id=op.id,
                safe_number=f"INV-{uuid4().hex}", amount_minor=1000, currency="RUB",
                plan_snapshot=dict(op.request_snapshot))
            seed.add(invoice)
            await reserve_acceptance_budget(seed, workspace_id=workspace, operation_id=op.id,
                                            amount_minor=1000, now=now)
            await seed.commit()
            op_id, number, payment_id = op.id, invoice.safe_number, op.provider_id
        async with (client.app_state["sessionmaker"]() as payment_db,
                    client.app_state["sessionmaker"]() as cutoff_db):
            await lock_storage_workspace(payment_db, workspace)
            op = await payment_db.scalar(select(BillingOperation).where(
                BillingOperation.id == op_id).with_for_update())
            await payment_db.scalar(select(BillingInvoice).where(
                BillingInvoice.operation_id == op_id).with_for_update())
            await payment_db.scalar(select(BillingAcceptanceBudget).where(
                BillingAcceptanceBudget.workspace_id == workspace).with_for_update())
            reached_lock = asyncio.Event()

            async def observe_lock(db, workspace_id):
                if db is cutoff_db:
                    reached_lock.set()
                await lock_storage_workspace(db, workspace_id)

            monkeypatch.setattr(renewal_charge, "lock_storage_workspace", observe_lock)
            cutoff = asyncio.create_task(renewal_charge.project_renewal_cutoffs(cutoff_db, now=now))
            try:
                await asyncio.wait_for(reached_lock.wait(), timeout=5)
                payload = {"id": payment_id, "status": "succeeded", "test": True,
                    "recipient": {"account_id": "123"}, "amount": {"value": "10.00", "currency": "RUB"},
                    "created_at": now.isoformat(), "captured_at": now.isoformat(),
                    "metadata": {"workspace_id": str(workspace), "operation_id": str(op_id),
                                 "invoice_number": number}}
                assert await asyncio.wait_for(apply_confirmed_purchase(
                    payment_db, client.app.state.settings, operation=op, payload=payload,
                    scope=ProviderScope(environment="test", shop_id="123")), timeout=5) == "granted"
                await payment_db.commit()
                assert await asyncio.wait_for(cutoff, timeout=5) == 0
                sub = await cutoff_db.scalar(select(WorkspaceSubscription).where(
                    WorkspaceSubscription.workspace_id == workspace))
                assert sub.plan_code == "personal" and sub.paid_through > now
            finally:
                if not cutoff.done():
                    cutoff.cancel()
                    await asyncio.gather(cutoff, return_exceptions=True)
    asyncio.run(run())


@pytest.mark.parametrize("current_capacity", [20_000_000_000, 100_000_000_000])
def test_storage_purchase_prices_lower_future_period_when_current_capacity_is_sufficient(
    client, tmp_path, current_capacity
):
    from twobrain_rec_server.billing.purchases import storage_catalog
    from twobrain_rec_server.db.models import BillingStorageEntitlementGrant

    _configure_billing(client, tmp_path)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    now = seed_periods(client, workspace)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.scalar(select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == workspace))
            grants = list(await db.scalars(select(BillingEntitlementGrant).where(
                BillingEntitlementGrant.workspace_id == workspace).order_by(BillingEntitlementGrant.starts_at)))
            catalog = await storage_catalog(db, now=now)
            current_price = catalog[(current_capacity, "month")]
            db.add(BillingStorageEntitlementGrant(workspace_id=workspace,
                invoice_id=grants[0].invoice_id, base_grant_id=grants[0].id,
                starts_at=grants[0].starts_at, ends_at=grants[0].ends_at,
                capacity_bytes=current_capacity, catalog_version_id=current_price.id,
                full_period_amount_minor=current_price.amount_minor))
            sub.capacity_bytes = current_capacity
            await db.flush()
            quote = await calculate_storage_purchase(db, subscription=sub,
                target_capacity_bytes=20_000_000_000, now=now)
            assert not quote.deferred_to_renewal
            assert quote.payable_amount_minor == catalog[(20_000_000_000, "month")].amount_minor
            assert len(quote.segments) == 1
            assert quote.segments[0].base_grant_id == grants[1].id
            assert quote.segments[0].starts_at == grants[1].starts_at
            assert sub.capacity_bytes == current_capacity
    asyncio.run(run())


@pytest.mark.parametrize("future_capacity", [5_000_000_000, 100_000_000_000])
def test_legacy_current_capacity_does_not_require_a_price_unless_it_is_increased(
    client, tmp_path, future_capacity
):
    from twobrain_rec_server.billing.purchases import PurchaseError, storage_catalog
    from twobrain_rec_server.db.models import BillingStorageEntitlementGrant

    _configure_billing(client, tmp_path)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    now = seed_periods(client, workspace)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.scalar(select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == workspace))
            grants = list(await db.scalars(select(BillingEntitlementGrant).where(
                BillingEntitlementGrant.workspace_id == workspace).order_by(BillingEntitlementGrant.starts_at)))
            invoice = await db.get(BillingInvoice, grants[0].invoice_id)
            invoice.plan_snapshot = {"catalog_snapshot": {"storage_bytes": 100_000_000_000}}
            sub.capacity_bytes = 100_000_000_000
            catalog = await storage_catalog(db, now=now)
            if future_capacity > 5_000_000_000:
                price = catalog[(future_capacity, "month")]
                db.add(BillingStorageEntitlementGrant(workspace_id=workspace,
                    invoice_id=grants[1].invoice_id, base_grant_id=grants[1].id,
                    starts_at=grants[1].starts_at, ends_at=grants[1].ends_at,
                    capacity_bytes=future_capacity, catalog_version_id=price.id,
                    full_period_amount_minor=price.amount_minor))
            await db.flush()
            quote = await calculate_storage_purchase(db, subscription=sub,
                target_capacity_bytes=20_000_000_000, now=now)
            assert quote.deferred_to_renewal == (future_capacity >= 20_000_000_000)
            assert quote.payable_amount_minor == (0 if future_capacity >= 20_000_000_000
                else catalog[(20_000_000_000, "month")].amount_minor)
            assert sub.capacity_bytes == 100_000_000_000
            with pytest.raises(PurchaseError, match="Ранее оплаченный объём требует сверки"):
                await calculate_storage_purchase(db, subscription=sub,
                    target_capacity_bytes=200_000_000_000, now=now)
    asyncio.run(run())


@pytest.mark.parametrize("delay,discount,review_minutes", [
    (timedelta(seconds=1), 0, 0), (timedelta(days=1), 0, 0),
    (timedelta(days=1), 99, 0), (timedelta(seconds=1), 0, 9),
])
def test_partly_elapsed_storage_preserves_quote_and_opens_one_money_gap(
    client, tmp_path, delay, discount, review_minutes
):
    from twobrain_rec_server.billing.purchases import grant_confirmed_storage
    from twobrain_rec_server.db.models import (
        BillingNotificationDelivery,
        BillingStorageEntitlementGrant,
    )

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    now = seed_periods(client, workspace)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.scalar(select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == workspace))
            calculation = await calculate_storage_purchase(db, subscription=sub,
                target_capacity_bytes=10_000_000_000, now=now, discount_percent=discount)
            segments = [segment.as_dict() for segment in calculation.segments]
            created = now + timedelta(minutes=review_minutes)
            operation = BillingOperation(workspace_id=workspace, kind="storage_upgrade", state="unknown",
                created_at=created, idempotency_key=str(uuid4()), request_snapshot={
                    "purchase_schema": 2, "storage_segments": segments,
                    "target_capacity_bytes": 10_000_000_000, "selection_version": 0})
            db.add(operation)
            await db.flush()
            invoice = BillingInvoice(workspace_id=workspace, operation_id=operation.id,
                safe_number=f"INV-{uuid4().hex}", amount_minor=calculation.payable_amount_minor,
                currency="RUB", plan_snapshot={"storage_segments": segments})
            db.add(invoice)
            await db.flush()
            result = await grant_confirmed_storage(db, operation=operation, invoice=invoice, now=created + delay)
            delayed = delay >= timedelta(days=1)
            assert result == ("service_elapsed" if delayed else "granted")
            assert invoice.amount_minor == calculation.payable_amount_minor and invoice.status == "succeeded"
            assert invoice.plan_snapshot["storage_segments"] == segments
            assert operation.state == ("reconciliation_gap" if delayed else "succeeded")
            detail = operation.request_snapshot.get("reconciliation_detail")
            if delayed:
                assert detail["elapsed_paid_minor"] == (8 if discount else 833)
                assert detail["elapsed_segment_indices"] == [0]
                assert detail["expired_segment_indices"] == []
                assert detail["service_available_at"] == (created + delay).isoformat()
            replay = await grant_confirmed_storage(db, operation=operation, invoice=invoice, now=created + delay + timedelta(days=1))
            assert replay == ("service_elapsed" if delayed else "duplicate")
            assert operation.request_snapshot.get("reconciliation_detail") == detail
            grants = list(await db.scalars(select(BillingStorageEntitlementGrant).where(
                BillingStorageEntitlementGrant.invoice_id == invoice.id).order_by(BillingStorageEntitlementGrant.starts_at)))
            assert len(grants) == 2
            assert [grant.starts_at for grant in grants] == [segment.starts_at for segment in calculation.segments]
            assert sub.capacity_bytes == 10_000_000_000
            notices = list(await db.scalars(select(BillingNotificationDelivery).where(
                BillingNotificationDelivery.event_id == f"payment:{invoice.id}:service_gap")))
            assert len(notices) == int(delayed)
            successes = list(await db.scalars(select(BillingNotificationDelivery).where(
                BillingNotificationDelivery.event_id == f"payment:{invoice.id}:succeeded")))
            assert len(successes) == int(not delayed)
            saved_payload = dict(successes[0].safe_payload) if successes else None
            if not delayed:
                assert saved_payload["amount_minor"] == str(invoice.amount_minor)
                assert saved_payload["currency"] == "RUB"
                zone = ZoneInfo("Europe/Moscow")
                expected_periods = [
                    f"{g.starts_at.astimezone(zone):%d.%m.%Y %H:%M} — {g.ends_at.astimezone(zone):%d.%m.%Y %H:%M}"
                    for g in grants
                ]
                assert saved_payload["service_periods"].split("; ") == expected_periods
                assert successes[0].recipient_id == USER_ID and successes[0].channel == "email"
            invoice_id = invoice.id
            await db.commit()
        async with client.app_state["sessionmaker"]() as db:
            persisted = list(await db.scalars(select(BillingNotificationDelivery).where(
                BillingNotificationDelivery.event_id == f"payment:{invoice_id}:succeeded")))
            assert len(persisted) == int(not delayed)
            if persisted:
                assert persisted[0].safe_payload == saved_payload
    asyncio.run(run())


@pytest.mark.parametrize("state,provider_id", [("scheduled", None), ("scheduled", "synthetic-known"),
                                             ("sent", None), ("unknown", None)])
def test_close_acceptance_cancels_only_uncreated_payments_and_is_idempotent(
    client, tmp_path, monkeypatch, state, provider_id
):
    from argparse import Namespace

    from scripts import manage_promo_campaign as cli
    from twobrain_rec_server.billing.purchases import reserve_acceptance_budget
    from twobrain_rec_server.db.models import BillingAcceptanceBudget, BillingAcceptanceReservation

    _configure_billing(client, tmp_path)
    workspace, _ = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)

    class Engine:
        async def dispose(self):
            pass

    monkeypatch.setattr(cli, "create_engine", lambda _: Engine())
    monkeypatch.setattr(cli, "create_sessionmaker", lambda _: client.app_state["sessionmaker"])
    monkeypatch.setattr(cli, "_maintenance_sessionmaker", lambda factory: factory)

    async def run():
        paid_through = datetime.now(UTC) + timedelta(days=15)
        async with client.app_state["sessionmaker"]() as db:
            subscription = WorkspaceSubscription(workspace_id=workspace, billing_owner_id=USER_ID,
                recurring_allowed=True, recurring_authority_version=4, paid_through=paid_through)
            db.add(subscription)
            operation = BillingOperation(workspace_id=workspace, kind="renewal", state=state,
                provider_id=provider_id, idempotency_key=str(uuid4()), request_snapshot={})
            db.add(operation)
            await db.flush()
            invoice = BillingInvoice(workspace_id=workspace, operation_id=operation.id,
                safe_number=f"INV-{uuid4().hex}", amount_minor=1000, currency="RUB", plan_snapshot={})
            db.add(invoice)
            await reserve_acceptance_budget(db, workspace_id=workspace, operation_id=operation.id,
                amount_minor=1000, now=datetime.now(UTC))
            operation_id, invoice_id = operation.id, invoice.id
            await db.commit()
        expected_reserved = 0 if state == "scheduled" and provider_id is None else 1000
        for _ in range(2):
            result = await cli._close_acceptance(Namespace(workspace=workspace, execute=True))
            assert result["reserved_minor"] == expected_reserved
            assert result["unresolved_payments"] == bool(expected_reserved)
        async with client.app_state["sessionmaker"]() as db:
            operation = await db.get(BillingOperation, operation_id)
            invoice = await db.get(BillingInvoice, invoice_id)
            subscription = await db.scalar(select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == workspace))
            budget = await db.scalar(select(BillingAcceptanceBudget).where(
                BillingAcceptanceBudget.workspace_id == workspace))
            reservation = await db.scalar(select(BillingAcceptanceReservation).where(
                BillingAcceptanceReservation.operation_id == operation_id))
            assert not budget.enabled and budget.spent_minor == 0
            assert subscription.recurring_allowed is False and subscription.recurring_authority_version == 5
            assert subscription.paid_through == paid_through
            assert operation.state == (state if expected_reserved else "canceled")
            assert invoice.status == ("pending" if expected_reserved else "canceled")
            assert reservation.state == ("reserved" if expected_reserved else "released")
    asyncio.run(run())


@pytest.mark.parametrize("kind", ["initial_checkout", "renewal", "early_renewal"])
@pytest.mark.parametrize("capacity", [5_000_000_000, 10_000_000_000])
@pytest.mark.parametrize("selection", ["matching", "newer_same", "newer_different"])
def test_paid_period_consumes_only_its_storage_choice_and_rejects_stale_cancel(
    client, tmp_path, kind, capacity, selection
):
    from twobrain_rec_server.billing.entitlements import (
        grant_confirmed_payment,
        grant_confirmed_renewal,
    )
    from twobrain_rec_server.billing.purchases import (
        effective_paid_storage,
        storage_catalog,
        storage_price_snapshot,
    )

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_catalog_and_budget(client, workspace)
    now = seed_periods(client, workspace)

    async def run():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.scalar(select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == workspace))
            original_end = sub.paid_through
            sub.next_capacity_bytes = capacity if selection != "newer_different" else 15_000_000_000
            sub.next_capacity_version = 0 if selection == "matching" else 1
            sub.recurring_allowed = False  # Late success must not restore authority.
            prices = await storage_catalog(db, now=now)
            price = prices.get((capacity, "month")) if capacity > 5_000_000_000 else None
            amount = 100000 + (price.amount_minor if price else 0)
            snapshot = {"purchase_schema": 2, "plan_code": "personal", "cycle": "month",
                "billing_actor_user_id": str(USER_ID), "selection_version": 0,
                "catalog_snapshot": {"storage_bytes": capacity},
                "storage_price_snapshot": storage_price_snapshot(price)}
            op = BillingOperation(workspace_id=workspace, kind=kind, state="unknown",
                provider_id=f"synthetic-{uuid4().hex}", idempotency_key=str(uuid4()),
                request_snapshot=snapshot)
            db.add(op)
            await db.flush()
            invoice = BillingInvoice(workspace_id=workspace, operation_id=op.id,
                safe_number=f"INV-{uuid4().hex}", amount_minor=amount, currency="RUB",
                plan_snapshot=dict(snapshot))
            db.add(invoice)
            await db.flush()
            grant_fn = grant_confirmed_payment if kind == "initial_checkout" else grant_confirmed_renewal
            dates = {"paid_at": now, "defer_referral_reward": True} if kind == "initial_checkout" else {"grant_starts_at": now}
            for expected in ("granted", "duplicate"):
                assert await grant_fn(db, workspace_id=workspace, provider_payment_id=op.provider_id,
                    amount_minor=amount, currency="RUB", **dates) == expected
                assert sub.next_capacity_version == 1
                assert sub.next_capacity_bytes == (
                    None if selection == "matching" else capacity if selection == "newer_same" else 15_000_000_000)
                assert sub.recurring_allowed is False
            grants = list(await db.scalars(select(BillingEntitlementGrant).where(
                BillingEntitlementGrant.invoice_id == invoice.id)))
            assert len(grants) == 1
            assert grants[0].starts_at == original_end
            assert sub.paid_through == grants[0].ends_at
            assert await effective_paid_storage(db, subscription=sub, now=original_end) == capacity
            assert await effective_paid_storage(db, subscription=sub, now=now) == 5_000_000_000
            assert invoice.amount_minor == amount and op.request_snapshot == snapshot
            await db.commit()

    asyncio.run(run())
    page = client.get("/billing/storage", headers=headers)
    assert page.status_code == 200
    assert ('action="/billing/storage/cancel-selection"' in page.text) == (selection != "matching")
    stale = client.post("/billing/storage/cancel-selection", headers=headers,
                        data={"selection_version": "0"}, follow_redirects=False)
    assert stale.status_code == 409
    assert "Объём уже изменился" in stale.text


@pytest.mark.parametrize(
    ("has_subscription", "kind", "state"),
    [(has_subscription, kind, state) for has_subscription in (True, False)
     for kind in ("initial_checkout", "storage_upgrade", "renewal", "early_renewal")
     for state in ("provider_pending", "provider_key_expired")]
    + [(has_subscription, "initial_checkout", "observation_expired") for has_subscription in (True, False)]
    + [(True, "resolution", state) for state in ("pending", "unknown", "unknown_pending", "provider_key_expired")]
    + [(True, "method_required", dispatch) for dispatch in ("before_dispatch", "after_dispatch")]
    + [(True, "initial_checkout", "manual_resolution")]
    + [(True, f"restriction_{reason}", "provider_pending") for reason in (
        "price_changed", "receipt_contact_required", "acceptance_budget", "provider_unavailable",
        "catalog_not_approved", "provider_floor", "late_success")]
    + [(has_subscription, kind, "manual_resolution_before_dispatch")
       for has_subscription in (True, False)
       for kind in ("initial_checkout", "storage_upgrade", "renewal", "early_renewal")],
)
def test_subscription_existing_payment_of_every_kind_blocks_new_actions_without_mutation(
    client, tmp_path, monkeypatch, kind, state, has_subscription,
):
    from unittest.mock import AsyncMock

    from sqlalchemy import func

    from twobrain_rec_server.billing.yookassa import YooKassaClient
    from twobrain_rec_server.db.models import BillingPaymentMethod, BillingPurchaseQuote

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    if has_subscription:
        seed_periods(client, workspace)
    number = f"INV-{uuid4().hex}"

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            subscription = await db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace))
            if has_subscription:
                subscription.recurring_allowed = False
                subscription.renewal_resolution = (kind.removeprefix("restriction_") if kind.startswith("restriction_")
                                                   else "method_required" if kind == "method_required" else state if kind == "resolution" else None)
                if kind != "method_required":
                    db.add(BillingPaymentMethod(
                        workspace_id=workspace, owner_user_id=USER_ID, encrypted_provider_ref="synthetic",
                        key_version="synthetic", masked_label="•••• 4242", state="active", is_default=True,
                        verified_at=datetime.now(UTC),
                    ))
            elif subscription is not None:
                await db.delete(subscription)
            if kind != "resolution":
                operation = BillingOperation(
                    workspace_id=workspace, kind="renewal" if kind == "method_required" or kind.startswith("restriction_") else kind,
                    state="manual_resolution" if kind == "method_required" or state == "manual_resolution_before_dispatch" else state,
                    idempotency_key=str(uuid4()),
                    provider_id=None if state in {"before_dispatch", "manual_resolution_before_dispatch"} else "synthetic-existing",
                    request_snapshot={"purchase_schema": 2} if kind == "method_required" or state.startswith("manual_resolution") else {},
                )
                db.add(operation)
                await db.flush()
                db.add(BillingInvoice(
                    workspace_id=workspace, operation_id=operation.id, safe_number=number,
                    amount_minor=100000, currency="RUB", status="pending",
                    plan_snapshot={"cycle": "month", "purchase_schema": 2} if kind == "method_required" or state.startswith("manual_resolution") else {"cycle": "month"},
                ))
            await db.commit()

    async def snapshot():
        async with client.app_state["sessionmaker"]() as db:
            counts = [await db.scalar(select(func.count()).select_from(model).where(model.workspace_id == workspace))
                      for model in (BillingOperation, BillingInvoice, BillingEntitlementGrant, BillingPurchaseQuote)]
            operations = list(await db.execute(select(BillingOperation.id, BillingOperation.state).where(BillingOperation.workspace_id == workspace).order_by(BillingOperation.id)))
            invoices = list(await db.execute(select(BillingInvoice.id, BillingInvoice.status).where(BillingInvoice.workspace_id == workspace).order_by(BillingInvoice.id)))
            return counts, operations, invoices

    asyncio.run(seed())
    before = asyncio.run(snapshot())
    create = AsyncMock(side_effect=AssertionError("subscription GET must not create a provider payment"))
    monkeypatch.setattr(YooKassaClient, "create_payment", create)
    response = client.get("/billing", headers=headers)
    assert response.status_code == 200
    after = asyncio.run(snapshot())
    if state in {"observation_expired", "provider_key_expired"}:
        assert f'href="/billing/checkout/status/{number}"' not in response.text
        assert 'href="/billing/checkout?cycle=month"' in response.text
        # A ready resume GET may bind one non-financial quote; no money changes.
        assert after[0][:3] == before[0][:3] and after[1:] == before[1:]
        assert 0 <= after[0][3] - before[0][3] <= 1
    else:
        if kind == "resolution":
            assert 'href="/billing/history#billing-help"' in response.text
        else:
            assert f'href="/billing/checkout/status/{number}"' in response.text
        assert 'href="/billing/checkout?cycle=month"' not in response.text
        assert 'action="/billing/subscription/resume"' not in response.text
        assert 'action="/billing/subscription/early-preview"' not in response.text
        assert 'name="resume_quote_id"' not in response.text
        assert after == before
        assert "Результат платежа" in response.text
        tariff = response.text.split('<section id="billing-storage-title"', 1)[0]  # F306: card text lives below
        assert "Уже отправленный" not in tariff
        assert "еще может завершиться" in response.text
        if kind == "method_required":
            # Both existing-payment review and safe card repair must stay reachable.
            card = re.search(r'<a[^>]*href="/billing/payment-method"[^>]*>Проверить способ оплаты</a>', response.text)
            assert card is not None
            assert card[0] in re.sub(r"<details\b.*?</details>", "", response.text, flags=re.S)
            assert "Уже отправленный платеж" not in tariff
        if kind.startswith("restriction_"):
            reason = kind.removeprefix("restriction_")
            visible = re.sub(r"<details\b.*?</details>", "", response.text, flags=re.S)
            assert response.text.count("data-billing-primary") == 1
            assert "Подтверждение оплаты получено" not in response.text
            if reason == "price_changed":
                assert "Цена тарифа или хранения изменилась" in visible
                assert 'href="/billing/storage">Проверить новую цену</a>' in visible
            elif reason == "receipt_contact_required":
                assert "нужен адрес для чека" in visible
                assert "Оплатите" not in response.text
                assert "Оплатить следующий период вручную" not in response.text
                assert 'href="/billing/history#billing-help"' in visible
            elif reason != "late_success":
                assert "Автопродление приостановлено" in visible
    assert create.await_count == 0


@pytest.mark.parametrize(("plan", "active", "cycle"), [
    (None, False, None), ("free", False, "month"), ("trial", False, "month"),
    ("personal", False, "month"), ("personal", True, "unknown"),
    ("personal", True, "month"), ("personal", True, "year"),
])
def test_subscription_real_get_period_is_only_a_truthful_active_paid_fact(client, tmp_path, monkeypatch, plan, active, cycle):
    from unittest.mock import AsyncMock

    from sqlalchemy import func

    from twobrain_rec_server.billing.yookassa import YooKassaClient
    from twobrain_rec_server.db.models import BillingPurchaseQuote

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace))
            if sub is not None:
                await db.delete(sub)
                await db.flush()
            if plan is not None:
                db.add(WorkspaceSubscription(
                    workspace_id=workspace, billing_owner_id=USER_ID, plan_code=plan,
                    state="active", cycle=cycle, recurring_allowed=False,
                    paid_through=datetime.now(UTC) + timedelta(days=30 if active else -1) if plan == "personal" else None,
                    trial_ends_at=datetime.now(UTC) + timedelta(days=7) if plan == "trial" else None,
                ))
            await db.commit()

    async def snapshot():
        async with client.app_state["sessionmaker"]() as db:
            counts = [await db.scalar(select(func.count()).select_from(model).where(model.workspace_id == workspace))
                      for model in (BillingOperation, BillingInvoice, BillingEntitlementGrant, BillingPurchaseQuote)]
            states = list(await db.execute(select(WorkspaceSubscription.plan_code, WorkspaceSubscription.state,
                                                WorkspaceSubscription.cycle, WorkspaceSubscription.paid_through,
                                                WorkspaceSubscription.trial_ends_at, WorkspaceSubscription.recurring_allowed,
                                                WorkspaceSubscription.recurring_authority_version).where(
                WorkspaceSubscription.workspace_id == workspace)))
            return counts, states

    asyncio.run(seed())
    before = asyncio.run(snapshot())
    create = AsyncMock(side_effect=AssertionError("subscription GET must not create a provider payment"))
    monkeypatch.setattr(YooKassaClient, "create_payment", create)
    response = client.get("/billing", headers=headers)
    assert response.status_code == 200
    assert asyncio.run(snapshot()) == before and create.await_count == 0
    body = response.text.split('<section id="billing-storage-title"', 1)[0]
    if active and cycle in {"month", "year"}:
        expected = "в месяц" if cycle == "month" else "в год"
        other = "в год" if cycle == "month" else "в месяц"
        assert expected in body and other not in body
    else:
        assert "в месяц" not in body and "в год" not in body
    assert "за месяц" not in body and "за год" not in body


def test_resume_inside_window_saves_due_now_confirmation_after_cancel(client, tmp_path, monkeypatch):
    from uuid import UUID

    from twobrain_rec_server.billing.notifications import (
        BillingNotification,
        NotificationEvent,
        notification_copy,
    )
    from twobrain_rec_server.cabinet.web_routes import billing
    from twobrain_rec_server.db.models import (
        BillingNotificationDelivery,
        BillingPaymentMethod,
        BillingPurchaseQuote,
    )

    _configure_billing(client, tmp_path)
    _approved_month_catalog(client)
    workspace, headers = _prepare_owner_session(client)
    seed_periods(client, workspace)

    def no_provider(*args, **kwargs):
        pytest.fail("Resume and cancel must never create a provider payment")

    monkeypatch.setattr(billing, "YooKassaClient", no_provider)

    async def seed():
        async with client.app_state["sessionmaker"]() as db:
            sub = await db.get(WorkspaceSubscription, workspace)
            sub.recurring_allowed = False
            sub.recurring_authority_version = 2
            sub.paid_through = datetime.now(UTC) + timedelta(hours=48)
            db.add(BillingPaymentMethod(workspace_id=workspace, owner_user_id=USER_ID,
                encrypted_provider_ref="synthetic", key_version="synthetic",
                masked_label="Карта •••• 1111", state="active", is_default=True,
                verified_at=datetime.now(UTC)))
            await db.commit()

    asyncio.run(seed())
    page = client.get("/billing", headers=headers)
    match = re.search(r'name="resume_quote_id" value="([^"]+)"', page.text)
    assert page.status_code == 200 and match
    values = {"expected_authority_version": "2", "resume_consent": "true",
              "resume_quote_id": match[1]}
    enabled = client.post("/billing/subscription/resume", headers=headers, data=values,
                          follow_redirects=False)
    assert enabled.headers["location"]== "/billing?subscription_result=resumed#billing-renewal-settings"
    duplicate = client.post("/billing/subscription/resume", headers=headers, data=values,
                            follow_redirects=False)
    assert duplicate.headers["location"]== "/billing?subscription_result=already_active#billing-renewal-settings"
    canceled = client.post("/billing/subscription/cancel", headers=headers,
                          data={"expected_authority_version": "3"}, follow_redirects=False)
    assert canceled.headers["location"]== "/billing?subscription_result=cancelled#billing-renewal-settings"

    async def persisted():
        async with client.app_state["sessionmaker"]() as db:
            quote = await db.get(BillingPurchaseQuote, UUID(match[1]))
            assert quote.consumed_operation_id is not None
            notice = (await db.scalars(select(BillingNotificationDelivery).where(
                BillingNotificationDelivery.workspace_id == workspace,
                BillingNotificationDelivery.template_key == "autorenewal_enabled"))).one()
            assert notice.recipient_id == USER_ID and notice.channel == "email"
            assert notice.safe_payload["amount_minor"] == str(quote.snapshot["catalog_snapshot"]["amount_minor"])
            due_now = "после подтверждения возобновления, в ближайшее время"
            assert notice.safe_payload["next_attempt_label"] == quote.snapshot["next_attempt_label"] == due_now
            sub = await db.get(WorkspaceSubscription, workspace)
            assert not sub.recurring_allowed and sub.recurring_authority_version == 4
            _, body = notification_copy(NotificationEvent(
                notice.event_id, BillingNotification(notice.template_key), notice.safe_payload))
            assert due_now in body and "Вы подтвердили включение" in body and "МСК" not in body

    asyncio.run(persisted())
