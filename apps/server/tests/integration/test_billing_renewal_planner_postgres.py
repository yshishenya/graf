"""Real PostgreSQL transaction proof, with synthetic truth and no external API."""

import asyncio
import json
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import event, func, select, text, update

from tests.integration.test_rls_postgres_policies import _seed_probe_rows
from twobrain_rec_server.billing import renewal_charge
from twobrain_rec_server.billing.catalog import validate_plan_version
from twobrain_rec_server.billing.entitlements import _add_paid_interval
from twobrain_rec_server.billing.purchases import accept_base_price
from twobrain_rec_server.billing.reconciliation import ProviderScope
from twobrain_rec_server.billing.renewal_charge import (
    charge_renewal_operation,
    pending_renewal_charge_candidates,
    plan_due_renewals,
)
from twobrain_rec_server.billing.webhook_reconciliation import apply_confirmed_purchase
from twobrain_rec_server.billing.yookassa import YooKassaClient
from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.models import (
    BillingAcceptanceBudget,
    BillingAcceptanceReservation,
    BillingAuditEvent,
    BillingEntitlementGrant,
    BillingInvoice,
    BillingNotificationDelivery,
    BillingNotificationPreference,
    BillingOperation,
    BillingPaymentMethod,
    BillingPlanVersion,
    BillingPurchaseQuote,
    BillingStorageEntitlementGrant,
    ExternalIdentity,
    Workspace,
    WorkspaceMembership,
    WorkspaceSubscription,
)
from twobrain_rec_server.db.session import create_engine, create_sessionmaker
from twobrain_rec_server.db.tenant_context import MaintenanceTenantContext, apply_tenant_context

pytest_plugins = ("tests.integration.test_rls_postgres_policies",)
pytestmark = [pytest.mark.strict_rls, pytest.mark.asyncio]
_ASYNC_HTTP_SEND = httpx.AsyncClient.send

CONTEXT = MaintenanceTenantContext(
    operation_name="billing_reconciliation",
    actor_id="test-renewal-planner",
    reason_category="renewal_transaction_regression",
    feature_area="billing",
)


@asynccontextmanager
async def _session(factory):
    async with factory() as db:
        await apply_tenant_context(db, CONTEXT)
        yield db


def _row_snapshot(row):
    return deepcopy({column.name: getattr(row, column.name) for column in row.__table__.columns})


async def _original_purchase(db, case):
    """Compare original money, rights, price consent and saved method exactly."""
    subscription = await db.get(WorkspaceSubscription, case.workspace)
    operation = await db.get(BillingOperation, case.initial_id)
    invoice = await db.get(BillingInvoice, case.invoice_id)
    grants = list(
        await db.scalars(
            select(BillingEntitlementGrant)
            .where(BillingEntitlementGrant.workspace_id == case.workspace)
            .order_by(BillingEntitlementGrant.id)
        )
    )
    methods = list(
        await db.scalars(
            select(BillingPaymentMethod)
            .where(BillingPaymentMethod.workspace_id == case.workspace)
            .order_by(BillingPaymentMethod.id)
        )
    )
    return {
        "subscription": _row_snapshot(subscription),
        "operation": _row_snapshot(operation),
        "invoice": _row_snapshot(invoice),
        "grants": [_row_snapshot(row) for row in grants],
        "methods": [_row_snapshot(row) for row in methods],
    }


async def _renewal_rows(db, workspace):
    operations = list(
        await db.scalars(
            select(BillingOperation)
            .where(BillingOperation.workspace_id == workspace, BillingOperation.kind == "renewal")
            .order_by(BillingOperation.id)
        )
    )
    invoices = list(
        await db.scalars(
            select(BillingInvoice)
            .join(BillingOperation, BillingOperation.id == BillingInvoice.operation_id)
            .where(BillingInvoice.workspace_id == workspace, BillingOperation.kind == "renewal")
            .order_by(BillingInvoice.id)
        )
    )
    audits = list(
        await db.scalars(
            select(BillingAuditEvent)
            .where(
                BillingAuditEvent.workspace_id == workspace,
                BillingAuditEvent.action == "renewal.operation_scheduled",
            )
            .order_by(BillingAuditEvent.id)
        )
    )
    return operations, invoices, audits


def _assert_linked_renewal(rows, case, operation_id):
    operations, invoices, audits = rows
    assert tuple(map(len, rows)) == (1, 1, 1)
    operation, invoice, audit = operations[0], invoices[0], audits[0]
    assert operation.id == invoice.operation_id == operation_id
    assert operation.workspace_id == invoice.workspace_id == audit.workspace_id == case.workspace
    assert operation.state == "scheduled" and operation.provider_id is None
    assert invoice.status == "pending" and invoice.amount_minor == case.amount
    assert invoice.currency == "RUB"
    assert invoice.plan_snapshot == operation.request_snapshot
    assert operation.request_snapshot["catalog_snapshot"] == case.catalog
    assert operation.request_snapshot["renewal_attempt"] == 1
    cutoff = case.original["subscription"]["paid_through"]
    assert operation.request_snapshot["planned_service_starts_at"] == cutoff.isoformat()
    assert operation.request_snapshot["planned_service_ends_at"] == _add_paid_interval(cutoff, "month").isoformat()
    assert audit.target_kind == "billing_operation" and audit.target_ref == invoice.safe_number
    assert audit.outcome == "scheduled" and audit.actor_user_id == case.owner


@pytest.fixture
def billing_maintenance_probe_url(migrated_postgres_urls):
    return migrated_postgres_urls.probe_url


@pytest.fixture
async def paid_workspace(billing_maintenance_probe_url, tmp_path, monkeypatch):
    requests = []

    def forbid_http(*args, **kwargs):
        requests.append(True)
        raise AssertionError("PostgreSQL planner regression must not call an external service")

    # Both httpx clients stop before outbound I/O; no provider transport is substituted.
    monkeypatch.setattr(httpx.AsyncClient, "send", forbid_http)
    monkeypatch.setattr(httpx.Client, "send", forbid_http)
    key = tmp_path / "synthetic-payment-method-key"
    key.write_bytes(Fernet.generate_key())
    key.chmod(0o600)
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=billing_maintenance_probe_url,
        credential_encryption_key_file=key,
        billing_checkout_enabled=False,
        billing_provider_observation_enabled=False,
    )
    engine = create_engine(settings)
    factory = create_sessionmaker(engine)
    case = None
    try:
        async with engine.connect() as conn:
            role = (
                await conn.execute(
                    text(
                        """
                select current_user, r.rolsuper, r.rolbypassrls,
                       current_user = pg_get_userbyid(c.relowner),
                       current_setting('row_security')
                from pg_roles r cross join pg_class c
                where r.rolname = current_user and c.relname = 'billing_operations'
                  and c.relnamespace = 'public'::regnamespace
            """
                    )
                )
            ).one()
            assert tuple(role) == ("twobrain_rec_maintenance", False, False, False, "on")
        ids = await _seed_probe_rows(engine)
        case = SimpleNamespace(factory=factory, settings=settings, workspace=ids["workspace_a"], owner=ids["user_a"])
        now = datetime.now(UTC)
        async with _session(factory) as db:
            base = await db.scalar(
                select(BillingPlanVersion)
                .where(
                    BillingPlanVersion.plan_code == "personal", BillingPlanVersion.cycle == "month"
                )
                .order_by(BillingPlanVersion.version.desc())
                .limit(1)
            )
            assert base is not None
            # Approve the existing migrated catalog only in this disposable fixture.
            base.enabled_for_checkout = True
            base.effective_until = None
            catalog = validate_plan_version(base, now=now)
            case.catalog, case.amount = catalog.as_dict(), catalog.amount_minor
            await db.execute(
                update(Workspace)
                .where(Workspace.id == case.workspace)
                .values(kind="personal", owner_user_id=case.owner)
            )
            subscription = WorkspaceSubscription(
                workspace_id=case.workspace, billing_owner_id=case.owner
            )
            db.add(subscription)
            await db.flush()
            accept_base_price(subscription, case.catalog)
            snapshot = {
                "plan_code": "personal",
                "cycle": "month",
                "catalog_snapshot": case.catalog,
                "storage_price_snapshot": None,
                "storage_capacity_bytes": 5_000_000_000,
                "purchase_schema": 2,
                "purchase_purpose": "initial_checkout",
                "provider_environment": "test",
                "provider_shop_id": "1",
                "list_amount_minor": case.amount,
                "payable_amount_minor": case.amount,
                "offer_consent": True,
                "recurring_consent": True,
                "recurring_authority_version": subscription.recurring_authority_version,
                "selection_version": subscription.next_capacity_version,
                "billing_actor_user_id": str(case.owner),
                "offer_version": catalog.offer_version,
            }
            initial = BillingOperation(
                id=uuid4(),
                workspace_id=case.workspace,
                kind="initial_checkout",
                idempotency_key="synthetic-initial-" + uuid4().hex,
                state="processing",
                provider_id=str(uuid4()),
                request_snapshot=snapshot,
            )
            db.add(initial)
            # Initial checkout precondition only; never flush a renewal parent in the test.
            await db.flush()
            invoice = BillingInvoice(
                workspace_id=case.workspace,
                operation_id=initial.id,
                safe_number="INV-SYNTHETIC-" + uuid4().hex,
                amount_minor=case.amount,
                currency="RUB",
                status="pending",
                plan_snapshot=deepcopy(snapshot),
                receipt_contact_snapshot="planner@example.invalid",
            )
            db.add(invoice)
            db.add(
                ExternalIdentity(
                    user_id=case.owner,
                    provider="synthetic-planner",
                    provider_subject=uuid4().hex,
                    email="planner@example.invalid",
                    is_verified=True,
                    is_active=True,
                )
            )
            await db.commit()
            # Explicitly synthetic truth, without HTTP or a provider transport double.
            payload = {
                "id": initial.provider_id,
                "status": "succeeded",
                "paid": True,
                "test": True,
                "created_at": now.isoformat(),
                "captured_at": now.isoformat(),
                "receipt_registration": "succeeded",
                "recipient": {"account_id": "1"},
                "amount": {
                    "value": f"{case.amount // 100}.{case.amount % 100:02d}",
                    "currency": "RUB",
                },
                "metadata": {
                    "workspace_id": str(case.workspace),
                    "operation_id": str(initial.id),
                    "invoice_number": invoice.safe_number,
                },
                "payment_method": {
                    "id": "synthetic-no-provider-method",
                    "type": "bank_card",
                    "saved": True,
                    "card": {"last4": "4444"},
                },
            }
            result = await apply_confirmed_purchase(
                db,
                settings,
                operation=initial,
                payload=payload,
                scope=ProviderScope(environment="test", shop_id="1"),
            )
            assert result == "granted"
            await db.commit()
            case.initial_id, case.invoice_id = initial.id, invoice.id
        # Re-read committed rows: onupdate columns are expired in the bootstrap
        # identity map and must not trigger implicit async I/O during snapshots.
        async with _session(factory) as db:
            case.original = await _original_purchase(db, case)
            original = case.original["subscription"]
            case.t0 = original["paid_through"] - timedelta(hours=72)
            assert original["state"] == original["plan_code"] == "personal"
            assert original["cycle"] == "month" and original["recurring_allowed"] is True
            assert len(case.original["grants"]) == len(case.original["methods"]) == 1
            assert case.original["methods"][0]["state"] == "active"
            assert case.original["methods"][0]["key_version"] == "billing-v1"
        yield case
        assert requests == []
    finally:
        # Cutoff scans all subscriptions. Do not leave this fixture's paid
        # subscription eligible for a later case in the module's shared DB.
        if case is not None:
            async with _session(factory) as db:
                subscription = await db.get(WorkspaceSubscription, case.workspace)
                if subscription is not None:
                    await db.delete(subscription)
                    await db.commit()
        await engine.dispose()


async def test_due_renewal_commits_parent_invoice_audit_once(paid_workspace):
    case = paid_workspace
    async with _session(case.factory) as db:
        assert (
            await plan_due_renewals(
                db,
                now=case.t0 - timedelta(seconds=1),
                allowed_workspace_ids=frozenset({case.workspace}),
            )
            == ()
        )
        await db.commit()
    async with _session(case.factory) as db:
        planned = await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        )
        assert len(planned) == 1
        _assert_linked_renewal(await _renewal_rows(db, case.workspace), case, planned[0])
        # A flush must not commit: another transaction still sees no new rows.
        async with _session(case.factory) as observer:
            assert tuple(map(len, await _renewal_rows(observer, case.workspace))) == (0, 0, 0)
            assert await _upcoming_notices(observer, case) == []
        await db.commit()
    async with _session(case.factory) as db:
        rows = await _renewal_rows(db, case.workspace)
        _assert_linked_renewal(rows, case, planned[0])
        stable = tuple([_row_snapshot(row) for row in group] for group in rows)
        candidates = await pending_renewal_charge_candidates(db, now=case.t0)
        assert tuple(candidate for candidate in candidates if candidate[1] == case.workspace) == (
            (planned[0], case.workspace),
        )
        assert await _original_purchase(db, case) == case.original
        await _assert_upcoming_notice(db, case)
        assert (
            await plan_due_renewals(
                db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
            )
            == planned
        )
        await db.commit()
    async with _session(case.factory) as db:
        assert (
            tuple(
                [_row_snapshot(row) for row in group]
                for group in await _renewal_rows(db, case.workspace)
            )
            == stable
        )
        assert await _original_purchase(db, case) == case.original
        await _assert_upcoming_notice(db, case)


async def test_caller_rollback_removes_entire_renewal_then_retry_succeeds(paid_workspace):
    case = paid_workspace
    async with _session(case.factory) as db:
        planned = await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        )
        assert len(planned) == 1
        _assert_linked_renewal(await _renewal_rows(db, case.workspace), case, planned[0])
        await db.rollback()
    async with _session(case.factory) as db:
        assert tuple(map(len, await _renewal_rows(db, case.workspace))) == (0, 0, 0)
        assert await _upcoming_notices(db, case) == []
        assert await _original_purchase(db, case) == case.original
        candidates = await pending_renewal_charge_candidates(db, now=case.t0)
        assert tuple(candidate for candidate in candidates if candidate[1] == case.workspace) == ()
        retried = await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        )
        assert retried == planned
        await db.commit()
    async with _session(case.factory) as db:
        _assert_linked_renewal(await _renewal_rows(db, case.workspace), case, planned[0])
        await _assert_upcoming_notice(db, case)
        assert await _original_purchase(db, case) == case.original


async def test_unknown_attempt_blocks_next_window_without_new_rows(paid_workspace):
    case = paid_workspace
    async with _session(case.factory) as db:
        planned = await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        )
        operation = await db.get(BillingOperation, planned[0])
        operation.state = "unknown"  # Isolated precondition, not a simulated provider result.
        await db.commit()
    async with _session(case.factory) as db:
        rows = await _renewal_rows(db, case.workspace)
        stable = tuple([_row_snapshot(row) for row in group] for group in rows)
        assert (
            await plan_due_renewals(
                db,
                now=case.t0 + timedelta(hours=24),
                allowed_workspace_ids=frozenset({case.workspace}),
            )
            == ()
        )
        await db.commit()
    async with _session(case.factory) as db:
        assert (
            tuple(
                [_row_snapshot(row) for row in group]
                for group in await _renewal_rows(db, case.workspace)
            )
            == stable
        )
        current = await _original_purchase(db, case)
        assert current["subscription"]["renewal_resolution"] == "pending"
        expected = deepcopy(case.original)
        for snapshot in (current, expected):
            snapshot["subscription"].pop("renewal_resolution")
            snapshot["subscription"].pop("updated_at")
        assert current == expected


@pytest.mark.parametrize("lost_reply", [True, False], ids=["unknown-no-id", "sent-known-id"])
async def test_repeat_dispatched_charge_preserves_state(
    paid_workspace, migrated_postgres_urls, tmp_path, monkeypatch, lost_reply
):
    case = paid_workspace
    secret = tmp_path / "synthetic-provider-secret"
    secret.write_text("synthetic-offline-not-a-real-key")
    secret.chmod(0o600)
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=migrated_postgres_urls.probe_url,
        public_base_url="https://example.invalid",
        credential_encryption_key_file=tmp_path / "synthetic-payment-method-key",
        billing_checkout_enabled=True,
        billing_provider_observation_enabled=True,
        billing_checkout_workspace_ids=frozenset({case.workspace}),
        billing_yookassa_base_url="https://api.yookassa.test",
        billing_yookassa_environment="test",
        billing_yookassa_shop_id="1",
        billing_yookassa_secret_file=secret,
        billing_yookassa_webhook_secret_file=secret,
        billing_referral_secret_file=secret,
        billing_support_email="support@example.invalid",
        billing_receipt_tax_system_code=2,
        billing_receipt_vat_code=1,
    )
    async with _session(case.factory) as db:
        (operation_id,) = await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        )
        await db.commit()
    calls = []
    provider_id = str(uuid4())

    class LostReply(httpx.AsyncByteStream):
        async def __aiter__(self):
            raise httpx.ReadTimeout("synthetic reply lost after acceptance")
            yield b""

    def provider(request):
        assert request.method == "POST" and request.url.path == "/v3/payments"
        calls.append(request.method)
        assert calls == ["POST"], "a dispatched renewal must never be sent again"
        payload = json.loads(request.content)
        assert payload["metadata"]["operation_id"] == str(operation_id)
        assert payload["metadata"]["workspace_id"] == str(case.workspace)
        assert payload["amount"] == {
            "value": f"{case.amount // 100}.{case.amount % 100:02d}",
            "currency": "RUB",
        }
        assert payload["payment_method_id"] == "synthetic-no-provider-method"
        if lost_reply:
            return httpx.Response(200, stream=LostReply())
        return httpx.Response(200, json={"id": provider_id, "status": "pending"})

    transport = httpx.MockTransport(provider)

    async def mock_only_send(client, request, **kwargs):
        assert request.url.host == "api.yookassa.test"
        assert client._transport_for_url(request.url) is transport
        return await _ASYNC_HTTP_SEND(client, request, **kwargs)

    # The fixture still forbids synchronous HTTP; only this offline transport is allowed.
    monkeypatch.setattr(httpx.AsyncClient, "send", mock_only_send)
    monkeypatch.setattr(
        renewal_charge, "YooKassaClient", lambda config: YooKassaClient(config, transport=transport)
    )
    async with _session(case.factory) as db:
        first = await charge_renewal_operation(
            db, settings, operation_id=operation_id, workspace_id=case.workspace, now=case.t0
        )
    assert first.status == ("unknown" if lost_reply else "sent")
    assert first.provider_id == (None if lost_reply else provider_id)

    async def snapshot():
        async with _session(case.factory) as db:
            state = {}
            for model in (
                WorkspaceSubscription,
                BillingOperation,
                BillingInvoice,
                BillingEntitlementGrant,
                BillingStorageEntitlementGrant,
                BillingPaymentMethod,
                BillingAcceptanceBudget,
                BillingAcceptanceReservation,
                BillingAuditEvent,
                BillingNotificationDelivery,
            ):
                rows = await db.scalars(
                    select(model)
                    .where(model.workspace_id == case.workspace)
                    .order_by(*model.__table__.primary_key.columns)
                )
                state[model.__tablename__] = [_row_snapshot(row) for row in rows]
            return state

    before = await snapshot()
    async with _session(case.factory) as db:
        repeated = await charge_renewal_operation(
            db, settings, operation_id=operation_id, workspace_id=case.workspace, now=case.t0
        )
    assert repeated == first
    assert await snapshot() == before
    assert calls == ["POST"]


async def _charge_with_invalid_result(case, tmp_path, monkeypatch, *, after_post):
    secret = tmp_path / "synthetic-provider-secret"
    secret.write_text("synthetic-offline-not-a-real-key")
    secret.chmod(0o600)
    settings = case.settings.model_copy(update={
        "public_base_url": "https://example.invalid",
        "credential_encryption_key_file": (
            tmp_path / "synthetic-payment-method-key" if after_post else tmp_path / "missing-key"
        ),
        "billing_checkout_enabled": True,
        "billing_provider_observation_enabled": True,
        "billing_checkout_workspace_ids": frozenset({case.workspace}),
        "billing_yookassa_base_url": "https://api.yookassa.test",
        "billing_yookassa_environment": "test",
        "billing_yookassa_shop_id": "1",
        "billing_yookassa_secret_file": secret,
        "billing_yookassa_webhook_secret_file": secret,
        "billing_referral_secret_file": secret,
        "billing_support_email": "support@example.invalid",
        "billing_receipt_tax_system_code": 2,
        "billing_receipt_vat_code": 1,
    })
    async with _session(case.factory) as db:
        (operation_id,) = await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        )
        await db.commit()
    async with _session(case.factory) as db:
        original_operation = _row_snapshot(await db.get(BillingOperation, operation_id))
        invoice = await db.scalar(select(BillingInvoice).where(
            BillingInvoice.operation_id == operation_id,
            BillingInvoice.workspace_id == case.workspace,
        ))
        original_invoice = _row_snapshot(invoice)
    calls = []

    def provider(request):
        assert after_post
        assert request.method == "POST" and request.url.path == "/v3/payments"
        calls.append(request.method)
        assert calls == ["POST"]
        payload = json.loads(request.content)
        assert payload["metadata"]["operation_id"] == str(operation_id)
        assert payload["amount"] == {
            "value": f"{case.amount // 100}.{case.amount % 100:02d}", "currency": "RUB",
        }
        assert payload["payment_method_id"] == "synthetic-no-provider-method"
        return httpx.Response(200, json={"id": "invalid provider id", "status": "pending"})

    transport = httpx.MockTransport(provider)

    async def mock_only_send(client, request, **kwargs):
        assert request.url.host == "api.yookassa.test"
        assert client._transport_for_url(request.url) is transport
        return await _ASYNC_HTTP_SEND(client, request, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "send", mock_only_send)
    monkeypatch.setattr(
        renewal_charge, "YooKassaClient", lambda config: YooKassaClient(config, transport=transport)
    )
    async with _session(case.factory) as db:
        first = await charge_renewal_operation(
            db, settings, operation_id=operation_id, workspace_id=case.workspace, now=case.t0
        )
    return settings, operation_id, original_operation, original_invoice, first, calls


@pytest.mark.parametrize("after_post", [False, True], ids=["key-before-post", "invalid-id-after-post"])
async def test_manual_resolution_is_not_evidence_of_missing_method(
    paid_workspace, tmp_path, monkeypatch, after_post
):
    case = paid_workspace
    settings, operation_id, original_operation, original_invoice, first, calls = (
        await _charge_with_invalid_result(case, tmp_path, monkeypatch, after_post=after_post)
    )
    assert first.status == "manual_resolution" and first.provider_id is None
    assert len(calls) == int(after_post)
    async with _session(case.factory) as db:
        operation = _row_snapshot(await db.get(BillingOperation, operation_id))
        invoice = _row_snapshot(await db.get(BillingInvoice, original_invoice["id"]))
        assert operation["state"] == invoice["status"] == "manual_resolution"
        original = await _original_purchase(db, case)
        assert original["subscription"]["renewal_resolution"] == "pending"
        for key, value in case.original.items():
            if key == "subscription":
                assert {k: v for k, v in original[key].items() if k not in {
                    "renewal_resolution", "updated_at",
                }} == {k: v for k, v in value.items() if k not in {
                    "renewal_resolution", "updated_at",
                }}
            else:
                assert original[key] == value
        dispatch = {"purchase_schema": 2, "provider_environment": "test", "provider_shop_id": "1"}
        for actual, before, status, snapshot in (
            (operation, original_operation, "state", "request_snapshot"),
            (invoice, original_invoice, "status", "plan_snapshot"),
        ):
            assert actual[snapshot] == {**before[snapshot], **(dispatch if after_post else {})}
            assert {k: v for k, v in actual.items() if k not in {status, snapshot, "updated_at"}} == {
                k: v for k, v in before.items() if k not in {status, snapshot, "updated_at"}
            }
        before_repeat = {}
        for model in (WorkspaceSubscription, BillingOperation, BillingInvoice,
                      BillingEntitlementGrant, BillingStorageEntitlementGrant,
                      BillingPaymentMethod, BillingAcceptanceBudget, BillingAcceptanceReservation,
                      BillingAuditEvent, BillingNotificationDelivery):
            rows = await db.scalars(select(model).where(model.workspace_id == case.workspace)
                                    .order_by(*model.__table__.primary_key.columns))
            before_repeat[model] = [_row_snapshot(row) for row in rows]
    async with _session(case.factory) as db:
        assert await charge_renewal_operation(
            db, settings, operation_id=operation_id, workspace_id=case.workspace, now=case.t0
        ) == first
    async with _session(case.factory) as db:
        for model, before in before_repeat.items():
            rows = await db.scalars(select(model).where(model.workspace_id == case.workspace)
                                    .order_by(*model.__table__.primary_key.columns))
            assert [_row_snapshot(row) for row in rows] == before
    assert len(calls) == int(after_post)


@pytest.mark.parametrize("response_timing", ["explicit", "early", "late", "late-cutoff-worker"])
async def test_three_confirmed_declines_persist_without_duplicate_charges_or_lost_paid_term(
    paid_workspace, tmp_path, monkeypatch, response_timing
):
    case = paid_workspace
    cutoff = case.original["subscription"]["paid_through"]
    observed_at = case.t0
    entered, release = asyncio.Event(), asyncio.Event()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return observed_at.astimezone(tz)

    monkeypatch.setattr(renewal_charge, "datetime", Clock)
    secret = tmp_path / "synthetic-provider-secret"
    secret.write_text("synthetic-offline-not-a-real-key")
    secret.chmod(0o600)
    webhook_secret = tmp_path / "synthetic-webhook-secret"
    webhook_secret.write_text("synthetic-offline-not-a-webhook-key")
    webhook_secret.chmod(0o600)
    referral_secret = tmp_path / "synthetic-referral-secret"
    referral_secret.write_text("synthetic-offline-not-a-referral-key")
    referral_secret.chmod(0o600)
    settings = Settings(_env_file=None, **{**case.settings.model_dump(),
        "public_base_url": "https://example.invalid",
        "billing_checkout_enabled": True,
        "billing_provider_observation_enabled": True,
        "billing_checkout_workspace_ids": frozenset({case.workspace}),
        "billing_yookassa_base_url": "https://api.yookassa.test",
        "billing_yookassa_environment": "test",
        "billing_yookassa_shop_id": "1",
        "billing_yookassa_secret_file": secret,
        "billing_yookassa_webhook_secret_file": webhook_secret,
        "billing_referral_secret_file": referral_secret,
        "billing_support_email": "billing@example.invalid",
        "billing_receipt_tax_system_code": 2,
        "billing_receipt_vat_code": 1,
    })
    calls = []

    async def provider(request):
        assert request.method == "POST" and request.url.path == "/v3/payments"
        payload = json.loads(request.content)
        assert payload["payment_method_id"] == "synthetic-no-provider-method"
        assert payload["amount"] == {
            "value": f"{case.amount // 100}.{case.amount % 100:02d}", "currency": "RUB"
        }
        calls.append(request.headers["Idempotence-Key"])
        if len(calls) == 3 and response_timing.startswith("late"):
            entered.set()
            await release.wait()
        return httpx.Response(200, json={
            "id": str(uuid4()), "status": "canceled", "test": True,
            "recipient": {"account_id": "1"},
            "amount": payload["amount"], "metadata": payload["metadata"],
        })

    transport = httpx.MockTransport(provider)

    async def mock_only_send(client, request, **kwargs):
        assert request.url.host == "api.yookassa.test"
        assert client._transport_for_url(request.url) is transport
        return await _ASYNC_HTTP_SEND(client, request, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "send", mock_only_send)
    monkeypatch.setattr(
        renewal_charge, "YooKassaClient", lambda config: YooKassaClient(config, transport=transport)
    )
    original = case.original["subscription"]
    for attempt in range(1, 4):
        now = case.t0 + timedelta(hours=24 * (attempt - 1))
        observed_at = cutoff - timedelta(seconds=1) if attempt == 3 else now
        entered.clear()
        release.clear()
        async with _session(case.factory) as db:
            (operation_id,) = await plan_due_renewals(
                db, now=now, allowed_workspace_ids=frozenset({case.workspace})
            )
            await db.commit()
        async with _session(case.factory) as db:
            charge = asyncio.create_task(charge_renewal_operation(
                db, settings, operation_id=operation_id, workspace_id=case.workspace,
                now=now if response_timing == "explicit" else None,
            ))
            try:
                if attempt == 3 and response_timing.startswith("late"):
                    await asyncio.wait_for(entered.wait(), timeout=10)
                    async with _session(case.factory) as observer:
                        operation = await observer.get(BillingOperation, operation_id)
                        assert operation.state == "processing" and operation.provider_id is None
                        if response_timing == "late-cutoff-worker":
                            assert await renewal_charge.project_renewal_cutoffs(
                                observer, now=cutoff
                            ) == 1
                            await observer.commit()
                            await observer.refresh(operation)
                            subscription = await observer.get(WorkspaceSubscription, case.workspace)
                            assert subscription.plan_code == subscription.state == "free"
                            assert operation.state == "processing" and operation.provider_id is None
                    observed_at = cutoff + timedelta(seconds=1)
                    release.set()
                result = await asyncio.wait_for(charge, timeout=10)
            finally:
                release.set()
                if not charge.done():
                    charge.cancel()
                    await asyncio.gather(charge, return_exceptions=True)
        assert result.status == "canceled"
        async with _session(case.factory) as db:
            repeated = await charge_renewal_operation(
                db, settings, operation_id=operation_id, workspace_id=case.workspace, now=now
            )
        assert repeated == result
        assert len(calls) == len(set(calls)) == attempt
        async with _session(case.factory) as db:
            subscription = await db.get(WorkspaceSubscription, case.workspace)
            operation = await db.get(BillingOperation, operation_id)
            invoice = await db.scalar(select(BillingInvoice).where(
                BillingInvoice.operation_id == operation_id
            ))
            assert operation.request_snapshot["renewal_attempt"] == attempt
            assert operation.state == invoice.status == "canceled"
            assert operation.provider_id == result.provider_id
            assert subscription.paid_through == original["paid_through"]
            late = attempt == 3 and response_timing.startswith("late")
            assert subscription.plan_code == subscription.state == ("free" if late else "personal")
            assert subscription.recurring_allowed is (attempt < 3)
            assert subscription.recurring_authority_version == (
                original["recurring_authority_version"] + (attempt == 3)
            )
            notices = list(await db.scalars(select(BillingNotificationDelivery).where(
                BillingNotificationDelivery.workspace_id == case.workspace,
                BillingNotificationDelivery.template_key == "renewal_attempt_failed",
            )))
            assert len(notices) == attempt - late
            await _assert_upcoming_notice(db, case)
            assert len({notice.event_id for notice in notices}) == attempt - late
            assert all(notice.state == "pending" and notice.attempts == 0 for notice in notices)
            purchase = await _original_purchase(db, case)
            assert purchase["grants"] == case.original["grants"]
            assert purchase["methods"] == case.original["methods"]
            if late:
                await _assert_final_failure_notice(db, case, invoice.id)
            unknown = list(await db.scalars(select(BillingNotificationDelivery).where(
                BillingNotificationDelivery.workspace_id == case.workspace,
                BillingNotificationDelivery.template_key == "renewal_unknown",
            )))
            assert len(unknown) == (attempt == 3 and response_timing == "late-cutoff-worker")
            if unknown:
                assert unknown[0].event_id == f"renewal:{invoice.id}:unknown"
                assert unknown[0].state == "pending" and unknown[0].attempts == 0
            assert await plan_due_renewals(
                db, now=now + timedelta(hours=23),
                allowed_workspace_ids=frozenset({case.workspace}),
            ) == ()
            await db.commit()

    cutoff = original["paid_through"]
    async with _session(case.factory) as db:
        assert await renewal_charge.project_renewal_cutoffs(
            db, now=cutoff - timedelta(microseconds=1)
        ) == 0
        final = list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == "payment_failed",
        )))
        assert len(final) == late
        assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == (0 if late else 1)
        await db.commit()
    async with _session(case.factory) as db:
        await _assert_final_failure_notice(db, case, invoice.id)
        assert len(calls) == 3
        assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == 0
        await db.commit()


async def _assert_final_failure_notice(db, case, invoice_id):
    from zoneinfo import ZoneInfo

    from twobrain_rec_server.billing.notifications import (
        BillingNotification,
        build_notification,
        notification_copy,
    )

    subscription = await db.get(WorkspaceSubscription, case.workspace)
    assert subscription.plan_code == subscription.state == "free"
    cutoff = case.original["subscription"]["paid_through"]
    assert subscription.paid_through == cutoff
    notices = list(await db.scalars(select(BillingNotificationDelivery).where(
        BillingNotificationDelivery.workspace_id == case.workspace,
        BillingNotificationDelivery.template_key == "payment_failed",
    )))
    assert len(notices) == 1
    notice = notices[0]
    invoice = await db.get(BillingInvoice, invoice_id)
    access_until = cutoff.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M")
    assert notice.event_id == f"renewal:{invoice_id}:failed"
    assert notice.recipient_id == case.owner and notice.channel == "email"
    assert notice.state == "pending" and notice.attempts == 0
    assert notice.safe_payload == {
        "invoice": invoice.safe_number,
        "access_until": access_until,
        "action_path": "/billing/subscription",
    }
    title, body = notification_copy(build_notification(
        event_id=notice.event_id, kind=BillingNotification.PAYMENT_FAILED,
        payload=notice.safe_payload,
    ))
    assert title == "Продление не состоялось"
    assert f"Оплаченный период завершился {access_until} МСК" in body
    assert "был выбран бесплатный тариф" in body
    assert "Повторные автоматические попытки после окончания этого периода не планируются" in body
    assert "Актуальный статус и доступные действия — в кабинете" in body
    # A decline flush expires the server-managed onupdate fields in this session.
    await db.refresh(subscription)
    purchase = await _original_purchase(db, case)
    for key in ("operation", "invoice", "grants", "methods"):
        assert purchase[key] == case.original[key]


@pytest.mark.parametrize("attempt,already_free", [(1, True), (1, False), (3, True), (3, False)])
@pytest.mark.parametrize("consent_revoked", [False, True])
async def test_late_decline_notifies_free_once_without_another_attempt_notice(
    paid_workspace, attempt, already_free, consent_revoked
):
    case = paid_workspace
    operation_id, invoice_id = await _stage_unresolved_renewal(case, attempt=attempt)
    cutoff = case.original["subscription"]["paid_through"]
    async with _session(case.factory) as db:
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        if consent_revoked:
            subscription.recurring_allowed = False
            subscription.recurring_authority_version += 1
        if already_free:
            assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == 1
        await db.commit()
    async with _session(case.factory) as db:
        await renewal_charge.lock_storage_workspace(db, case.workspace)
        subscription = await db.scalar(select(WorkspaceSubscription).where(
            WorkspaceSubscription.workspace_id == case.workspace
        ).with_for_update())
        operation = await db.get(BillingOperation, operation_id)
        invoice = await db.get(BillingInvoice, invoice_id)
        await renewal_charge.record_renewal_decline(
            db, subscription=subscription, operation=operation, invoice=invoice,
            now=cutoff + timedelta(seconds=1),
        )
        await db.commit()
    async with _session(case.factory) as db:
        # The financial authority guard may defer Free until the existing cutoff loop.
        await renewal_charge.project_renewal_cutoffs(db, now=cutoff + timedelta(seconds=1))
        await db.commit()
    async with _session(case.factory) as db:
        await _assert_final_failure_notice(db, case, invoice_id)
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        if consent_revoked:
            assert subscription.recurring_allowed is False
        assert list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == "renewal_attempt_failed",
        ))) == []
        operation = await db.get(BillingOperation, operation_id)
        invoice = await db.get(BillingInvoice, invoice_id)
        assert operation.state == invoice.status == "canceled"
        await renewal_charge.record_renewal_decline(
            db, subscription=subscription, operation=operation, invoice=invoice,
            now=cutoff + timedelta(seconds=2),
        )
        await db.commit()
    async with _session(case.factory) as db:
        await _assert_final_failure_notice(db, case, invoice_id)


async def _stage_unresolved_renewal(case, *, state="unknown", attempt=1):
    async with _session(case.factory) as db:
        (operation_id,) = await plan_due_renewals(
            db, now=case.t0 + timedelta(hours=24 * (attempt - 1)),
            allowed_workspace_ids=frozenset({case.workspace})
        )
        await db.commit()
    async with _session(case.factory) as db:
        operation = await db.get(BillingOperation, operation_id)
        invoice = await db.scalar(select(BillingInvoice).where(
            BillingInvoice.operation_id == operation_id
        ))
        operation.state = state
        if state != "scheduled":
            operation.provider_id = "synthetic-renewal-" + uuid4().hex
        invoice.status = "canceled" if state == "canceled" else (
            "unknown" if state == "unknown" else "pending"
        )
        invoice_id = invoice.id
        await db.commit()
    return operation_id, invoice_id


async def _financial_rows(db, case):
    result = {}
    for model in (
        WorkspaceSubscription, BillingOperation, BillingInvoice, BillingEntitlementGrant,
        BillingStorageEntitlementGrant, BillingPaymentMethod, BillingAcceptanceBudget,
        BillingAcceptanceReservation, BillingAuditEvent, BillingNotificationDelivery,
        BillingPurchaseQuote,
    ):
        rows = await db.scalars(select(model).where(model.workspace_id == case.workspace)
                                .order_by(*model.__table__.primary_key.columns))
        result[model.__tablename__] = [_row_snapshot(row) for row in rows]
    return result


@pytest.mark.parametrize("scope", ["same", "workspace", "period", "kind", "no-paid-period"])
async def test_real_period_query_respects_all_scope_boundaries(paid_workspace, scope):
    from twobrain_rec_server.cabinet.web_routes import billing as routes

    case = paid_workspace
    operation_id, _ = await _stage_unresolved_renewal(case, state="manual_resolution")
    period = case.original["subscription"]["paid_through"]
    subscription = SimpleNamespace(workspace_id=case.workspace, paid_through=period)
    if scope == "workspace":
        subscription.workspace_id = uuid4()
    elif scope == "period":
        subscription.paid_through += timedelta(seconds=1)
    elif scope == "no-paid-period":
        subscription.paid_through = None
    async with _session(case.factory) as db:
        if scope == "kind":
            operation = await db.get(BillingOperation, operation_id)
            operation.kind = "storage_upgrade"
            await db.commit()
    async with _session(case.factory) as db:
        before = await _financial_rows(db, case)
        operations = await routes._period_renewals(db, subscription)
        assert [item.id for item in operations] == ([operation_id] if scope == "same" else [])
        assert await _financial_rows(db, case) == before


@pytest.mark.parametrize(("state", "provider_id", "expected"), [
    ("canceled", "synthetic", "method_required"),
    ("succeeded", "synthetic", "method_required"),
    ("scheduled", None, "method_required"),
    ("scheduled", "synthetic", "pending"),
])
async def test_planner_distinguishes_finished_unsent_and_dispatched_rows(
    paid_workspace, state, provider_id, expected,
):
    case = paid_workspace
    operation_id, _ = await _stage_unresolved_renewal(case, state=state)
    async with _session(case.factory) as db:
        operation = await db.get(BillingOperation, operation_id)
        operation.provider_id = provider_id
        await _set_renewal_blocker(db, case, "method")
        await db.commit()
    async with _session(case.factory) as db:
        before = await _financial_rows(db, case)
        assert await plan_due_renewals(
            db, now=case.t0 + timedelta(hours=24), allowed_workspace_ids=frozenset({case.workspace}),
        ) == ()
        await db.commit()
    async with _session(case.factory) as db:
        after = await _financial_rows(db, case)
        assert after["workspace_subscriptions"][0]["renewal_resolution"] == expected
        if expected == "method_required":
            # A truly missing method now also queues its single mandatory letter.
            letters = [
                row for row in after["billing_notification_deliveries"]
                if row["template_key"] == "renewal_method_required"
            ]
            assert len(letters) == 1
            after["billing_notification_deliveries"].remove(letters[0])
        for snapshot in (before, after):
            row = snapshot["workspace_subscriptions"][0]
            row.pop("renewal_resolution")
            row.pop("updated_at")
        assert after == before


async def _set_renewal_blocker(db, case, blocker):
    subscription = await db.get(WorkspaceSubscription, case.workspace)
    subscription.renewal_resolution = {
        "price": "price_changed", "catalog": "catalog_not_approved",
        "receipt": "receipt_contact_required", "temporary": "provider_unavailable",
    }.get(blocker, "method_required")
    if blocker == "method":
        await db.execute(update(BillingPaymentMethod).where(
            BillingPaymentMethod.workspace_id == case.workspace,
        ).values(state="revoked"))
    elif blocker == "price":
        subscription.storage_price_consents = {}
    elif blocker == "catalog":
        await db.execute(update(BillingPlanVersion).where(
            BillingPlanVersion.plan_code == "personal", BillingPlanVersion.cycle == "month",
        ).values(enabled_for_checkout=False))
    elif blocker == "receipt":
        await db.execute(update(ExternalIdentity).where(
            ExternalIdentity.user_id == case.owner,
        ).values(is_verified=False))
        await db.execute(update(BillingInvoice).where(
            BillingInvoice.workspace_id == case.workspace,
        ).values(receipt_contact_snapshot=None))
    return subscription


@pytest.mark.parametrize("state", ["manual_resolution", "unknown", "sent"])
@pytest.mark.parametrize("blocker", ["method", "price", "catalog", "receipt"])
async def test_planner_preserves_unresolved_result_before_future_charge_blockers(
    paid_workspace, state, blocker,
):
    case = paid_workspace
    await _stage_unresolved_renewal(case, state=state)
    async with _session(case.factory) as db:
        await _set_renewal_blocker(db, case, blocker)
        # Legacy projection must be repaired even when another current prerequisite is absent.
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        subscription.renewal_resolution = "method_required"
        await db.commit()
    async with _session(case.factory) as db:
        before = await _financial_rows(db, case)
        assert await plan_due_renewals(
            db, now=case.t0 + timedelta(hours=24), allowed_workspace_ids=frozenset({case.workspace}),
        ) == ()
        await db.rollback()
    async with _session(case.factory) as db:
        assert await _financial_rows(db, case) == before
        assert await plan_due_renewals(
            db, now=case.t0 + timedelta(hours=24), allowed_workspace_ids=frozenset({case.workspace}),
        ) == ()
        await db.commit()
    async with _session(case.factory) as db:
        after = await _financial_rows(db, case)
        assert after["workspace_subscriptions"][0]["renewal_resolution"] == "pending"
        for snapshot in (before, after):
            row = snapshot["workspace_subscriptions"][0]
            row.pop("renewal_resolution")
            row.pop("updated_at")
        assert after == before


@pytest.mark.parametrize("page", ["overview", "subscription"])
@pytest.mark.parametrize("recurring_allowed", [True, False])
@pytest.mark.parametrize("blocker", ["legacy", "method", "price", "catalog", "receipt", "temporary"])
async def test_real_pages_prioritize_persisted_post_dispatch_manual_result(
    paid_workspace, tmp_path, monkeypatch, page, recurring_allowed, blocker,
):
    from starlette.requests import Request

    from twobrain_rec_server.cabinet.web_routes import billing as routes

    case = paid_workspace
    settings, _, _, _, result, calls = await _charge_with_invalid_result(
        case, tmp_path, monkeypatch, after_post=True,
    )
    assert result.status == "manual_resolution" and calls == ["POST"]
    async with _session(case.factory) as db:
        subscription = await _set_renewal_blocker(db, case, blocker)
        subscription.recurring_allowed = recurring_allowed
        await db.commit()
    path = "/billing" if page == "overview" else "/billing/subscription"
    request = Request({
        "type": "http", "method": "GET", "scheme": "https", "server": ("graf.test", 443),
        "path": path, "headers": [], "query_string": b"result=method_required",
        "app": SimpleNamespace(state=SimpleNamespace(settings=settings)),
    })
    tenant = SimpleNamespace(workspace_id=case.workspace, user_id=case.owner, device_id=uuid4())
    principal = SimpleNamespace(user_id=case.owner, session_id=None, auth_via_session=False)
    period_reads = []

    def count_period_reads(_conn, _cursor, statement, _parameters, _context, _many):
        if "billing_operations.request_snapshot ->>" in statement:
            period_reads.append(True)

    async with _session(case.factory) as db:
        before = await _financial_rows(db, case)
        engine = db.bind.sync_engine
        event.listen(engine, "before_cursor_execute", count_period_reads)
        try:
            handler = routes.billing_overview_page if page == "overview" else routes.billing_subscription_page
            response = await handler(request, tenant_scope=tenant, principal=principal, db=db)
        finally:
            event.remove(engine, "before_cursor_execute", count_period_reads)
        assert response.status_code == 200
        assert len(period_reads) == 1
        html = response.body.decode()
        assert "Проверяем результат предыдущего списания. Новый платёж не будет создан до завершения проверки" in html
        assert 'href="/billing/history#billing-help"' in html and "Проверить результат" in html
        assert 'role="status"' in html
        for false_advice in (
            "Проверьте способ оплаты", "Проверить способ оплаты", "Оплатить следующий период вручную",
            "подтвердите новую цену", "Первая попытка списания планируется", "деньги не списаны",
            'action="/billing/subscription/resume"', 'action="/billing/subscription/early-preview"',
            'href="/billing/checkout?cycle=month"',
        ):
            assert false_advice not in html
        if recurring_allowed:
            assert 'action="/billing/subscription/cancel"' in html
        else:
            assert "Новые автоматические попытки запрещены; прежний платёж продолжает проверяться" in html
        assert await _financial_rows(db, case) == before
        await db.commit()
    async with _session(case.factory) as db:
        assert await _financial_rows(db, case) == before
    assert calls == ["POST"]


@pytest.mark.parametrize("state", ["sent", "processing", "unknown"])
@pytest.mark.parametrize("consent_revoked", [False, True])
@pytest.mark.parametrize("provider_reference_known", [False, True])
async def test_cutoff_commits_one_unknown_notice_for_current_payer_and_period(
    paid_workspace, state, consent_revoked, provider_reference_known
):
    from twobrain_rec_server.billing.notifications import (
        BillingNotification,
        build_notification,
        notification_copy,
    )

    case = paid_workspace
    operation_id, invoice_id = await _stage_unresolved_renewal(case, state=state)
    cutoff = case.original["subscription"]["paid_through"]
    authority_version = case.original["subscription"]["recurring_authority_version"]
    async with _session(case.factory) as db:
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        if not provider_reference_known:
            operation = await db.get(BillingOperation, operation_id)
            operation.provider_id = None
        if consent_revoked:
            subscription.recurring_allowed = False
            subscription.recurring_authority_version += 1
            authority_version += 1
        assert await renewal_charge.project_renewal_cutoffs(
            db, now=cutoff - timedelta(microseconds=1)
        ) == 0
        await db.commit()
    async with _session(case.factory) as db:
        assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == 1
        await db.commit()
    async with _session(case.factory) as db:
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        assert subscription.plan_code == subscription.state == "free"
        assert subscription.renewal_resolution == "unknown_pending"
        assert subscription.paid_through == cutoff
        assert subscription.recurring_allowed is (not consent_revoked)
        assert subscription.recurring_authority_version == authority_version
        invoice = await db.get(BillingInvoice, invoice_id)
        operation = await db.get(BillingOperation, operation_id)
        assert operation.state == state
        assert invoice.status == ("unknown" if state == "unknown" else "pending")
        notices = list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == "renewal_unknown",
        )))
        assert len(notices) == 1
        notice = notices[0]
        assert notice.recipient_id == case.owner and notice.channel == "email"
        assert notice.event_id == f"renewal:{invoice_id}:unknown"
        assert notice.state == "pending" and notice.attempts == 0
        assert notice.safe_payload == {
            "invoice": invoice.safe_number, "action_path": "/billing/subscription"
        }
        title, body = notification_copy(build_notification(
            event_id=notice.event_id, kind=BillingNotification.RENEWAL_UNKNOWN,
            payload=notice.safe_payload,
        ))
        assert title == "Статус продления на конец периода"
        # Delivery may follow a late payment success: describe the cutoff event.
        assert "был включён бесплатный тариф" in body
        assert "результат платежа ещё не был известен" in body
        assert "Повторное списание при этом не создавалось" in body
        assert "Актуальный статус платежа и тарифа — в кабинете" in body
        original = await _original_purchase(db, case)
        for key in ("operation", "invoice", "grants", "methods"):
            assert original[key] == case.original[key]
        assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == 0
        await db.commit()
    async with _session(case.factory) as db:
        notices = list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == "renewal_unknown",
        )))
        assert len(notices) == 1


@pytest.mark.parametrize("state", ["unknown", "canceled"])
async def test_cutoff_rollback_keeps_paid_state_and_removes_notice(paid_workspace, state):
    case = paid_workspace
    await _stage_unresolved_renewal(case, state=state)
    cutoff = case.original["subscription"]["paid_through"]
    async with _session(case.factory) as db:
        assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == 1
        await db.rollback()
    async with _session(case.factory) as db:
        assert (await _original_purchase(db, case)) == case.original
        assert list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == (
                "renewal_unknown" if state == "unknown" else "payment_failed"
            ),
        ))) == []


@pytest.mark.parametrize("mismatch", [
    "operation_period", "operation_payer", "operation_snapshot", "operation_final",
    "unsent", "missing_invoice", "invoice_period", "invoice_payer",
    "invoice_snapshot", "invoice_final", "invoice_workspace", "workspace_scope",
    "workspace_owner", "missing_owner",
])
@pytest.mark.parametrize("state", ["unknown", "canceled"])
async def test_cutoff_does_not_notify_for_unrelated_or_final_payment(paid_workspace, mismatch, state):
    case = paid_workspace
    operation_id, invoice_id = await _stage_unresolved_renewal(
        case, state="scheduled" if mismatch == "unsent" else state
    )
    cutoff = case.original["subscription"]["paid_through"]
    async with _session(case.factory) as db:
        operation = await db.get(BillingOperation, operation_id)
        invoice = await db.get(BillingInvoice, invoice_id)
        if mismatch in {"operation_period", "operation_payer", "operation_snapshot"}:
            snapshot = dict(operation.request_snapshot)
            if mismatch == "operation_period":
                snapshot["paid_through_at"] = (cutoff - timedelta(days=31)).isoformat()
            elif mismatch == "operation_payer":
                snapshot["billing_actor_user_id"] = str(uuid4())
            else:
                snapshot = {}
            operation.request_snapshot = snapshot
        elif mismatch == "operation_final":
            operation.state = "succeeded"
            invoice.status = "succeeded"
        elif mismatch == "missing_invoice":
            await db.delete(invoice)
        elif mismatch in {"invoice_period", "invoice_payer", "invoice_snapshot"}:
            snapshot = dict(invoice.plan_snapshot)
            if mismatch == "invoice_period":
                snapshot["paid_through_at"] = (cutoff - timedelta(days=31)).isoformat()
            elif mismatch == "invoice_payer":
                snapshot["billing_actor_user_id"] = str(uuid4())
            else:
                snapshot = {}
            invoice.plan_snapshot = snapshot
        elif mismatch == "invoice_final":
            invoice.status = "succeeded"
        elif mismatch == "invoice_workspace":
            invoice.workspace_id = await db.scalar(select(Workspace.id).where(
                Workspace.id != case.workspace
            ).limit(1))
            assert invoice.workspace_id is not None
        elif mismatch == "workspace_scope":
            workspace = await db.get(Workspace, case.workspace)
            workspace.kind = "corporate"
        elif mismatch == "workspace_owner":
            workspace = await db.get(Workspace, case.workspace)
            workspace.owner_user_id = None
        elif mismatch == "missing_owner":
            owner = await db.scalar(select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == case.workspace,
                WorkspaceMembership.user_id == case.owner,
            ))
            await db.delete(owner)
        await db.commit()
    async with _session(case.factory) as db:
        assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == 1
        await db.commit()
    async with _session(case.factory) as db:
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        assert subscription.state == subscription.plan_code == "free"
        assert subscription.paid_through == cutoff
        assert list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == (
                "renewal_unknown" if state == "unknown" else "payment_failed"
            ),
        ))) == []


@pytest.mark.parametrize("state", ["unknown", "canceled"])
async def test_concurrent_cutoffs_commit_one_notice(paid_workspace, state):
    import asyncio

    case = paid_workspace
    await _stage_unresolved_renewal(case, state=state)
    cutoff = case.original["subscription"]["paid_through"]

    async def project():
        async with _session(case.factory) as db:
            result = await renewal_charge.project_renewal_cutoffs(db, now=cutoff)
            await db.commit()
            return result

    assert sorted(await asyncio.gather(project(), project())) == [0, 1]
    async with _session(case.factory) as db:
        notices = list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == (
                "renewal_unknown" if state == "unknown" else "payment_failed"
            ),
        )))
        assert len(notices) == 1
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        assert subscription.plan_code == "free"
        assert subscription.application_version == (
            case.original["subscription"]["application_version"] + 1
        )


async def test_unsent_cancellation_is_not_announced_as_provider_failure(paid_workspace):
    case = paid_workspace
    operation_id, _ = await _stage_unresolved_renewal(case, state="canceled")
    cutoff = case.original["subscription"]["paid_through"]
    async with _session(case.factory) as db:
        operation = await db.get(BillingOperation, operation_id)
        operation.provider_id = None
        await db.commit()
    async with _session(case.factory) as db:
        assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == 1
        await db.commit()
    async with _session(case.factory) as db:
        assert list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == "payment_failed",
        ))) == []


async def test_late_decline_rollback_preserves_unknown_and_removes_final_notice(paid_workspace):
    case = paid_workspace
    operation_id, invoice_id = await _stage_unresolved_renewal(case)
    cutoff = case.original["subscription"]["paid_through"]
    async with _session(case.factory) as db:
        assert await renewal_charge.project_renewal_cutoffs(db, now=cutoff) == 1
        await db.commit()
    async with _session(case.factory) as db:
        await renewal_charge.lock_storage_workspace(db, case.workspace)
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        operation = await db.get(BillingOperation, operation_id)
        invoice = await db.get(BillingInvoice, invoice_id)
        before = tuple(_row_snapshot(row) for row in (subscription, operation, invoice))
        notices = list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
        ).order_by(BillingNotificationDelivery.id)))
        before_notices = tuple(_row_snapshot(notice) for notice in notices)
        await renewal_charge.record_renewal_decline(
            db, subscription=subscription, operation=operation, invoice=invoice,
            now=cutoff + timedelta(seconds=1),
        )
        await _assert_final_failure_notice(db, case, invoice_id)
        await db.rollback()
    async with _session(case.factory) as db:
        rows = (
            await db.get(WorkspaceSubscription, case.workspace),
            await db.get(BillingOperation, operation_id),
            await db.get(BillingInvoice, invoice_id),
        )
        assert tuple(_row_snapshot(row) for row in rows) == before
        notices = list(await db.scalars(select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
        ).order_by(BillingNotificationDelivery.id)))
        assert tuple(_row_snapshot(notice) for notice in notices) == before_notices


async def _upcoming_notices(db, case):
    return list(await db.scalars(select(BillingNotificationDelivery).where(
        BillingNotificationDelivery.workspace_id == case.workspace,
        BillingNotificationDelivery.template_key == "renewal_upcoming",
    )))


async def _assert_upcoming_notice(db, case):
    from zoneinfo import ZoneInfo

    from twobrain_rec_server.billing.notifications import (
        BillingNotification,
        build_notification,
        notification_copy,
    )

    (notice,) = await _upcoming_notices(db, case)
    assert notice.recipient_id == case.owner and notice.channel == "email"
    assert notice.state == "pending" and notice.attempts == 0
    def label(value):
        return value.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M")
    assert notice.safe_payload == {
        "amount_minor": str(case.amount), "currency": "RUB", "cycle": "month",
        "scheduled_at": label(case.t0),
        "access_until": label(case.original["subscription"]["paid_through"]),
        "last4": "4444", "action_path": "/billing/subscription",
    }
    title, body = notification_copy(build_notification(
        event_id=notice.event_id, kind=BillingNotification.RENEWAL_UPCOMING,
        payload=notice.safe_payload,
    ))
    assert title == "Напоминание о продлении"
    assert "по расписанию на момент события" in body
    assert "Актуальный статус и управление — в кабинете" in body
    return notice.event_id


async def test_concurrent_planners_commit_one_upcoming_notice(paid_workspace):
    import asyncio

    case = paid_workspace

    async def plan():
        async with _session(case.factory) as db:
            result = await plan_due_renewals(
                db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
            )
            await db.commit()
            return result

    first, second = await asyncio.gather(plan(), plan())
    assert first == second and len(first) == 1
    async with _session(case.factory) as db:
        await _assert_upcoming_notice(db, case)
        _assert_linked_renewal(await _renewal_rows(db, case.workspace), case, first[0])
        assert await _original_purchase(db, case) == case.original


@pytest.mark.parametrize("reason", ["provider_unavailable", "authority_cancelled"])
async def test_local_retry_does_not_repeat_upcoming_notice(paid_workspace, reason):
    case = paid_workspace
    async with _session(case.factory) as db:
        (first,) = await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        )
        await db.commit()
    async with _session(case.factory) as db:
        event_id = await _assert_upcoming_notice(db, case)
        operation = await db.get(BillingOperation, first)
        operation.state = "canceled"
        operation.request_snapshot = {**operation.request_snapshot, "cancel_reason": reason}
        invoice = await db.scalar(select(BillingInvoice).where(BillingInvoice.operation_id == first))
        invoice.status = "canceled"
        if reason == "authority_cancelled":
            subscription = await db.get(WorkspaceSubscription, case.workspace)
            subscription.recurring_authority_version += 1
        await db.commit()
    async with _session(case.factory) as db:
        (retry,) = await plan_due_renewals(
            db, now=case.t0 + timedelta(hours=1), allowed_workspace_ids=frozenset({case.workspace})
        )
        assert retry != first
        await db.commit()
    async with _session(case.factory) as db:
        assert await _assert_upcoming_notice(db, case) == event_id


@pytest.mark.parametrize("hours", [24, 48])
async def test_missed_first_window_does_not_send_upcoming_notice(paid_workspace, hours):
    case = paid_workspace
    async with _session(case.factory) as db:
        (operation_id,) = await plan_due_renewals(
            db, now=case.t0 + timedelta(hours=hours),
            allowed_workspace_ids=frozenset({case.workspace}),
        )
        operation = await db.get(BillingOperation, operation_id)
        assert operation.request_snapshot["renewal_attempt"] == hours // 24 + 1
        await db.commit()
    async with _session(case.factory) as db:
        assert await _upcoming_notices(db, case) == []


@pytest.mark.parametrize("mismatch", [
    "consent", "method", "price", "pending", "future_period", "scope",
    "workspace", "owner", "membership",
])
async def test_ineligible_planner_sends_no_upcoming_notice(paid_workspace, mismatch):
    case = paid_workspace
    async with _session(case.factory) as db:
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        if mismatch == "consent":
            subscription.recurring_allowed = False
        elif mismatch == "method":
            method = await db.get(BillingPaymentMethod, case.original["methods"][0]["id"])
            method.state = "revoked"
        elif mismatch == "price":
            subscription.storage_price_consents = {}
        elif mismatch == "pending":
            initial = await db.get(BillingOperation, case.initial_id)
            initial.state = "unknown"
        elif mismatch == "future_period":
            subscription.paid_through += timedelta(days=10)
        elif mismatch in {"workspace", "owner"}:
            workspace = await db.get(Workspace, case.workspace)
            if mismatch == "workspace":
                workspace.kind = "corporate"
            else:
                workspace.owner_user_id = None
        elif mismatch == "membership":
            membership = await db.scalar(select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == case.workspace,
                WorkspaceMembership.user_id == case.owner,
            ))
            membership.status = "inactive"
        await db.commit()
    async with _session(case.factory) as db:
        assert await plan_due_renewals(
            db, now=case.t0,
            allowed_workspace_ids=frozenset() if mismatch == "scope" else frozenset({case.workspace}),
        ) == ()
        await db.commit()
    async with _session(case.factory) as db:
        assert await _upcoming_notices(db, case) == []


@pytest.mark.parametrize("mismatch", ["owner", "workspace", "membership", "newer_period"])
async def test_planner_rechecks_current_scope_after_lock(paid_workspace, monkeypatch, mismatch):
    case = paid_workspace
    original_lock = renewal_charge.lock_storage_workspace

    async def change_before_lock(db, workspace_id):
        # The initial candidate has already been selected. A real second
        # transaction changes it before the planner acquires its lock.
        async with _session(case.factory) as other:
            if mismatch == "membership":
                await other.execute(update(WorkspaceMembership).where(
                    WorkspaceMembership.workspace_id == case.workspace,
                    WorkspaceMembership.user_id == case.owner,
                ).values(status="inactive"))
            elif mismatch == "newer_period":
                await other.execute(update(WorkspaceSubscription).where(
                    WorkspaceSubscription.workspace_id == case.workspace,
                ).values(paid_through=case.original["subscription"]["paid_through"] + timedelta(days=30)))
            else:
                values = {"owner_user_id": None} if mismatch == "owner" else {"kind": "corporate"}
                await other.execute(update(Workspace).where(Workspace.id == case.workspace).values(**values))
            await other.commit()
        await original_lock(db, workspace_id)

    monkeypatch.setattr(renewal_charge, "lock_storage_workspace", change_before_lock)
    async with _session(case.factory) as db:
        # Populate the identity map too: a fresh scalar query must not trust it.
        await db.get(Workspace, case.workspace)
        await db.scalars(select(WorkspaceMembership).where(WorkspaceMembership.workspace_id == case.workspace))
        assert await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        ) == ()
        await db.commit()
    async with _session(case.factory) as db:
        assert tuple(map(len, await _renewal_rows(db, case.workspace))) == (0, 0, 0)
        assert await _upcoming_notices(db, case) == []


@pytest.mark.parametrize("mask,last4", [
    ("•••• 0042", "0042"), (None, None),
    ("private@example.invalid", None), ("•••• １２３４", None),
    ("4444444444444444", None),
])
async def test_yearly_reminder_uses_accepted_price_and_only_safe_last4(paid_workspace, mask, last4):
    from twobrain_rec_server.billing.notifications import build_notification, notification_copy

    case = paid_workspace
    async with _session(case.factory) as db:
        yearly = await db.scalar(select(BillingPlanVersion).where(
            BillingPlanVersion.plan_code == "personal", BillingPlanVersion.cycle == "year",
        ).order_by(BillingPlanVersion.version.desc()).limit(1))
        yearly.enabled_for_checkout = True
        yearly.effective_until = None
        catalog = validate_plan_version(yearly, now=case.t0)
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        subscription.cycle = "year"
        accept_base_price(subscription, catalog.as_dict())
        method = await db.get(BillingPaymentMethod, case.original["methods"][0]["id"])
        method.masked_label = mask
        await db.commit()
    async with _session(case.factory) as db:
        assert len(await plan_due_renewals(
            db, now=case.t0, allowed_workspace_ids=frozenset({case.workspace})
        )) == 1
        await db.commit()
    async with _session(case.factory) as db:
        (notice,) = await _upcoming_notices(db, case)
        assert notice.safe_payload["cycle"] == "year"
        assert notice.safe_payload["amount_minor"] == str(catalog.amount_minor)
        assert notice.safe_payload.get("last4") == last4
        _, body = notification_copy(build_notification(
            event_id=notice.event_id, kind=renewal_charge.BillingNotification.RENEWAL_UPCOMING,
            payload=notice.safe_payload,
        ))
        assert "период: год" in body
        assert "private" not in body and "4444444444444444" not in body
        assert (f"•••• {last4}" if last4 else "сохранённый способ оплаты") in body


def _method_required_event_id(case):
    paid_through = case.original["subscription"]["paid_through"].astimezone(UTC)
    return f"renewal:{case.workspace.hex}:{paid_through:%Y%m%dT%H%M%SZ}:method_required"


async def _method_required_letters(db, case):
    return list(await db.scalars(
        select(BillingNotificationDelivery).where(
            BillingNotificationDelivery.workspace_id == case.workspace,
            BillingNotificationDelivery.template_key == "renewal_method_required",
        ).order_by(BillingNotificationDelivery.id)
    ))


async def _plan_once(case, *, offset_hours=24, commit=True):
    async with _session(case.factory) as db:
        planned = await plan_due_renewals(
            db, now=case.t0 + timedelta(hours=offset_hours),
            allowed_workspace_ids=frozenset({case.workspace}),
        )
        if commit:
            await db.commit()
        else:
            await db.rollback()
    return planned


async def test_missing_method_queues_one_mandatory_letter_after_commit(paid_workspace):
    case = paid_workspace
    async with _session(case.factory) as db:
        await _set_renewal_blocker(db, case, "method")
        db.add(BillingNotificationPreference(user_id=case.owner, optional_email_enabled=False))
        await db.commit()

    assert await _plan_once(case) == ()
    assert await _plan_once(case, offset_hours=30) == ()  # repeated pass, same period

    async with _session(case.factory) as db:
        letters = await _method_required_letters(db, case)
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        assert subscription.renewal_resolution == "method_required"
        assert len(letters) == 1
        letter = letters[0]
        assert (letter.recipient_id, letter.channel, letter.state, letter.attempts) == (
            case.owner, "email", "pending", 0,
        )
        assert letter.event_id == _method_required_event_id(case)
        assert set(letter.safe_payload) == {"access_until", "action_path"}
        assert letter.safe_payload["action_path"] == "/billing/payment-method"
        operations = await db.scalar(select(func.count()).select_from(BillingOperation).where(
            BillingOperation.workspace_id == case.workspace, BillingOperation.kind == "renewal",
        ))
        assert operations == 0  # no money operation was created


async def test_missing_method_letter_is_rolled_back_with_the_state(paid_workspace):
    case = paid_workspace
    async with _session(case.factory) as db:
        await _set_renewal_blocker(db, case, "method")
        await db.commit()
    before = None
    async with _session(case.factory) as db:
        before = (await db.get(WorkspaceSubscription, case.workspace)).renewal_resolution
    await _plan_once(case, commit=False)
    async with _session(case.factory) as db:
        assert await _method_required_letters(db, case) == []
        assert (await db.get(WorkspaceSubscription, case.workspace)).renewal_resolution == before


@pytest.mark.parametrize("blocker", ["price", "catalog", "provider_floor", "receipt"])
async def test_other_blockers_do_not_queue_a_method_letter(paid_workspace, blocker):
    """Price, catalog and floor are checked before the method; receipt after it.

    The method is revoked for the first three, so only the branch order keeps
    the letter away.  For the receipt contact the method is present.
    """
    case = paid_workspace
    async with _session(case.factory) as db:
        if blocker == "provider_floor":
            await _set_renewal_blocker(db, case, "method")
        elif blocker == "receipt":
            await _set_renewal_blocker(db, case, "receipt")
        else:
            await _set_renewal_blocker(db, case, "method")
            await _set_renewal_blocker(db, case, blocker)
        await db.commit()
    async with _session(case.factory) as db:
        planned = await plan_due_renewals(
            db, now=case.t0 + timedelta(hours=24),
            provider_floor_minor=10**9 if blocker == "provider_floor" else 100,
            allowed_workspace_ids=frozenset({case.workspace}),
        )
        assert planned == ()
        await db.commit()
    async with _session(case.factory) as db:
        resolution = (await db.get(WorkspaceSubscription, case.workspace)).renewal_resolution
        assert resolution == {
            "price": "price_changed", "catalog": "catalog_not_approved",
            "provider_floor": "provider_floor", "receipt": "receipt_contact_required",
        }[blocker]
        assert await _method_required_letters(db, case) == []


async def test_saved_method_present_queues_no_method_letter(paid_workspace):
    case = paid_workspace
    assert len(await _plan_once(case)) == 1
    async with _session(case.factory) as db:
        assert await _method_required_letters(db, case) == []


async def test_recurring_off_queues_no_method_letter(paid_workspace):
    case = paid_workspace
    async with _session(case.factory) as db:
        await _set_renewal_blocker(db, case, "method")
        subscription = await db.get(WorkspaceSubscription, case.workspace)
        subscription.recurring_allowed = False
        await db.commit()
    await _plan_once(case)
    async with _session(case.factory) as db:
        assert await _method_required_letters(db, case) == []


@pytest.mark.parametrize("state", ["manual_resolution", "unknown", "sent"])
async def test_unresolved_period_result_queues_no_method_letter(paid_workspace, state):
    case = paid_workspace
    await _stage_unresolved_renewal(case, state=state)
    async with _session(case.factory) as db:
        await _set_renewal_blocker(db, case, "method")
        await db.commit()
    await _plan_once(case)
    async with _session(case.factory) as db:
        assert await _method_required_letters(db, case) == []
