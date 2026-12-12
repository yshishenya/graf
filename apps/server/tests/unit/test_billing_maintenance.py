import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from twobrain_rec_server.billing.maintenance import reconcile_billing_maintenance


@pytest.fixture(autouse=True)
def no_overdue_review_scan(monkeypatch) -> None:
    """The review-deadline scan is owned by the fair-use PostgreSQL suite."""

    async def none_due(_db, **_kwargs):
        return 0

    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.enqueue_overdue_review_notices", none_due
    )


class _ScalarResult:
    def __init__(self, values):
        self._values = values

    def __iter__(self):
        return iter(self._values)


class _FakeDb:
    def __init__(self):
        self.calls = []

    async def scalars(self, query):
        self.calls.append(query)
        # Maintenance queries are intentionally tested at the contract seam;
        # the SQL expression itself is owned by the integration/RLS suite.
        return _ScalarResult([])

    async def scalar(self, query):
        self.calls.append(query)
        return 0

    async def flush(self):
        return None


def test_billing_maintenance_returns_only_safe_counters(monkeypatch) -> None:
    async def no_promos(_db, *, now):
        return 2

    async def no_credits(_db, *, now):
        return 3

    async def no_reservations(_db, *, workspace_id, now):
        return 4

    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.expire_promo_reservations", no_promos
    )
    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.mature_pending_credits", no_credits
    )
    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.release_expired_storage_reservations",
        no_reservations,
    )
    result = asyncio.run(
        reconcile_billing_maintenance(_FakeDb(), now=datetime(2026, 8, 7, tzinfo=UTC))
    )
    assert result == {
        "expired_promos": 2,
        "matured_credits": 3,
        "released_storage_reservations": 0,
        "stuck_operations": 0,
        "abandoned_operations": 0,
        "expired_provider_observations": 0,
        "storage_projections_checked": 0,
        "storage_addons_checked": 0,
        "pending_notifications": 0,
        "fair_use_overdue_notices": 0,
        "storage_addon_operations_projected": 0,
        "storage_addon_operations_scheduled": 0,
        "storage_addon_gaps": 0,
    }


@pytest.mark.parametrize("capacity_bytes", [5_000_000_000, 20_000_000_000])
def test_billing_maintenance_classifies_stuck_operation_and_projects_addon(
    monkeypatch, capacity_bytes
) -> None:
    workspace_id = UUID("11111111-1111-4111-8111-111111111111")
    operation = SimpleNamespace(
        state="provider_pending",
        updated_at=None,
        workspace_id=workspace_id,
        kind="initial_checkout",
    )

    class RowsDb(_FakeDb):
        def __init__(self):
            super().__init__()
            addon_operation = SimpleNamespace(
                state="succeeded",
                workspace_id=workspace_id,
                kind="storage_upgrade",
                updated_at=None,
                request_snapshot={
                    "addon_capacity_bytes": capacity_bytes,
                    "effective_at": "2026-08-01T00:00:00+00:00",
                    "ends_at": "2026-09-01T00:00:00+00:00",
                    "cycle": "month",
                },
            )
            self.addon_operation = addon_operation
            self.rows = [[addon_operation], [], [operation], [workspace_id], []]
            self.scalar_rows = [
                SimpleNamespace(
                    capacity_bytes=2_000_000_000,
                    plan_code="personal",
                    cycle="month",
                    paid_through=datetime(2026, 9, 1, tzinfo=UTC),
                    application_version=1,
                ),
                SimpleNamespace(
                    capacity_bytes=capacity_bytes,
                    plan_code="personal",
                    workspace_id=workspace_id,
                    paid_through=datetime(2026, 9, 1, tzinfo=UTC),
                    application_version=2,
                ),
                5,
            ]
            self.added = []

        async def scalars(self, query):
            self.calls.append(query)
            return _ScalarResult(self.rows.pop(0))

        async def scalar(self, query):
            self.calls.append(query)
            return self.scalar_rows.pop(0)

        def add(self, value):
            self.added.append(value)

    async def no_promos(_db, *, now):
        return 0

    async def no_credits(_db, *, now):
        return 0

    async def release(_db, *, workspace_id, now):
        return 2

    async def project(_db, *, workspace_id, capacity_bytes):
        return SimpleNamespace(used_bytes=0, capacity_bytes=capacity_bytes)

    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.expire_promo_reservations", no_promos
    )
    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.mature_pending_credits", no_credits
    )
    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.release_expired_storage_reservations", release
    )

    async def capacity(_db, *, subscription, now):
        return subscription.capacity_bytes

    monkeypatch.setattr("twobrain_rec_server.billing.maintenance.effective_paid_storage", capacity)
    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.project_active_playback_storage", project
    )
    db = RowsDb()
    result = asyncio.run(reconcile_billing_maintenance(db, now=datetime(2026, 8, 7, tzinfo=UTC)))
    assert operation.state == "unknown"
    assert result["stuck_operations"] == 1
    assert result["released_storage_reservations"] == 2
    assert result["storage_projections_checked"] == 1
    assert result["storage_addons_checked"] == int(capacity_bytes > 5_000_000_000)
    assert result["storage_addon_operations_projected"] == 1
    assert result["pending_notifications"] == 5
    assert db.addon_operation.state == "succeeded_projected"
    assert len(db.added) == 2


def test_billing_maintenance_cancels_operation_whose_provider_key_has_expired(monkeypatch) -> None:
    """A payment we never got an id for, past its key window, must stop blocking."""
    workspace_id = UUID("22222222-2222-4222-8222-222222222222")
    operation = SimpleNamespace(
        id=UUID("33333333-3333-4333-8333-333333333333"),
        state="manual_resolution",
        request_snapshot={},
        updated_at=None,
        workspace_id=workspace_id,
        kind="initial_checkout",
    )
    invoice = SimpleNamespace(status="pending")

    class RowsDb(_FakeDb):
        def __init__(self):
            super().__init__()
            self.rows = [[], [operation], [], [workspace_id], []]
            self.scalar_rows = [invoice, None, 0]
            self.added = []

        async def scalars(self, query):
            self.calls.append(query)
            return _ScalarResult(self.rows.pop(0))

        async def scalar(self, query):
            self.calls.append(query)
            return self.scalar_rows.pop(0)

        def add(self, value):
            self.added.append(value)

    async def no_promos(_db, *, now):
        return 0

    async def no_credits(_db, *, now):
        return 0

    async def release(_db, *, workspace_id, now):
        return 0

    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.expire_promo_reservations", no_promos
    )
    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.mature_pending_credits", no_credits
    )
    monkeypatch.setattr(
        "twobrain_rec_server.billing.maintenance.release_expired_storage_reservations", release
    )
    db = RowsDb()
    result = asyncio.run(reconcile_billing_maintenance(db, now=datetime(2026, 8, 7, tzinfo=UTC)))

    assert operation.state == "canceled"
    assert invoice.status == "canceled"
    assert result["abandoned_operations"] == 1
    assert result["stuck_operations"] == 0
