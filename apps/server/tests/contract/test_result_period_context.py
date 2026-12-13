"""Real result-pair period context on disposable PostgreSQL; no provider is ever used.

The context owns the operator fence and the database snapshot. Its start of the
local period comes only from the operator receipt that matches the actual runtime.
"""

import asyncio
import hashlib
import json
import os
from contextlib import contextmanager, nullcontext
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from tests.contract.test_activation_milestone_ingress import (
    REAL_READ_READY,
    bound_ready,
    isolated_admission,  # noqa: F401
)
from tests.contract.test_result_view_admission import (
    _prepare,
    _result_principal,
)
from tests.contract.test_result_visibility import START, _run
from tests.fakes.auth_contexts import AUTH_BOOTSTRAP_WORKSPACE_ID, WORKSPACE_ID
from twobrain_rec_server.cabinet.result_projection_budget import ProjectionBudgetExceeded
from twobrain_rec_server.cabinet.result_projection_session import (
    ResultAdmissionSession,
    ResultInspectionSession,
    result_inspection_session,
)
from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.models import ProductActivationMilestone
from twobrain_rec_server.product_analytics import ingest, legal_basis_gate
from twobrain_rec_server.product_analytics.activation_fence import ActivationFence

pytestmark = [pytest.mark.usefixtures("isolated_admission"), pytest.mark.serial_performance]


def _state_path():
    return Path(os.environ["GRAF_PRODUCT_ACTIVATION_STATE_FILE"])


def _settings(**overrides):
    return Settings(
        product_analytics_enabled=True,
        product_analytics_validation_mode="local_only",
        web_login_workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID,
        **overrides,
    )


def _rewrite_receipt(path, record, **changes):
    """Synthetic operator change; production has no such writer."""
    record.update(changes)
    path.write_text(json.dumps(record))


def _anchor_period(path, record, started_at):
    """Move only the synthetic initial anchor and keep the receipt consistent."""
    initial_path = path.parent / "initial.json"
    initial = json.loads(initial_path.read_text())
    initial["started_at"] = started_at.isoformat()
    initial_path.write_text(json.dumps(initial))
    digest = hashlib.sha256(initial_path.read_bytes()).hexdigest()
    (path.parent / "activation.lock").write_text(
        json.dumps(
            dict(version=1, state="attempted", initial_sha256=digest),
        )
    )
    _rewrite_receipt(path, record, started_at=initial["started_at"], initial_receipt_sha256=digest)


async def _admit(sessions, verify, settings=None, surface="cabinet_web"):
    return await ingest.ProductAnalyticsIngestService(settings or _settings()).admit_result_view(
        principal=_result_principal(),
        workspace_id=WORKSPACE_ID,
        sessionmaker=sessions,
        verify_view=verify,
        surface=surface,
    )


async def _count(sessions):
    async with sessions() as db:
        return await db.scalar(select(func.count()).select_from(ProductActivationMilestone))


async def _ready_period(sessions, path):
    record, _ = await bound_ready(sessions, path)
    _anchor_period(path, record, START)
    return record


def _counting(verify):
    calls = []

    async def counted(db, started_at):
        calls.append(started_at)
        return await verify(db, started_at)

    return counted, calls


def test_real_context_admits_the_pair_once_in_local_only(
    postgres_seeded_database_url,
    monkeypatch,
):
    monkeypatch.setattr(ActivationFence, "read_ready", REAL_READ_READY)

    async def scenario(sessions):
        await _ready_period(sessions, _state_path())
        verify, calls = _counting(await _prepare(sessions))
        assert await _admit(sessions, verify)
        assert [moment == START for moment in calls] == [True]
        async with sessions() as db:
            rows = list(await db.scalars(select(ProductActivationMilestone)))
        assert sorted(row.event_name for row in rows) == [
            "first_result_viewed",
            "first_value_session_completed",
        ]
        assert all(row.posthog_state == row.yandex_state == "not_requested" for row in rows)
        # The same account never gets a second pair.
        assert await _admit(sessions, verify)
        assert await _count(sessions) == 2

    _run(postgres_seeded_database_url, scenario)


@pytest.mark.parametrize(
    "field", ["source_sha", "image_id", "cluster_id", "db_name", "db_oid", "schema_revision"]
)
def test_real_context_compares_the_receipt_with_the_actual_runtime(
    postgres_seeded_database_url,
    monkeypatch,
    field,
):
    monkeypatch.setattr(ActivationFence, "read_ready", REAL_READ_READY)

    async def scenario(sessions):
        record = await _ready_period(sessions, _state_path())
        wrong = {
            "source_sha": "d" * 40,
            "image_id": "sha256:" + "d" * 64,
            "cluster_id": "1",
            "db_name": "synthetic_other",
            "db_oid": 1,
            "schema_revision": "0001_initial",
        }
        _rewrite_receipt(_state_path(), record, **{field: wrong[field]})
        verify, calls = _counting(await _prepare(sessions))
        assert not await _admit(sessions, verify)
        assert calls == [] and await _count(sessions) == 0

    _run(postgres_seeded_database_url, scenario)


@pytest.mark.parametrize("change", ["revoked", "not_ready", "mode"])
def test_real_context_is_closed_for_a_withdrawn_or_foreign_receipt(
    postgres_seeded_database_url,
    monkeypatch,
    change,
):
    monkeypatch.setattr(ActivationFence, "read_ready", REAL_READ_READY)

    async def scenario(sessions):
        record = await _ready_period(sessions, _state_path())
        settings = _settings()
        if change == "revoked":
            _rewrite_receipt(_state_path(), record, status="revoked")
        elif change == "not_ready":
            _rewrite_receipt(_state_path(), record, reason="unverified")
        else:
            settings.product_analytics_validation_mode = "live_safe"
        verify, calls = _counting(await _prepare(sessions))
        assert not await _admit(sessions, verify, settings)
        assert calls == [] and await _count(sessions) == 0

    _run(postgres_seeded_database_url, scenario)


@pytest.mark.parametrize("offset", [0, 1])
def test_real_context_refuses_an_account_that_is_not_after_the_period_start(
    postgres_seeded_database_url,
    monkeypatch,
    offset,
):
    monkeypatch.setattr(ActivationFence, "read_ready", REAL_READ_READY)

    async def scenario(sessions):
        record, created_at = await bound_ready(sessions, _state_path())
        _anchor_period(_state_path(), record, created_at + timedelta(microseconds=offset))
        verify, calls = _counting(await _prepare(sessions))
        assert not await _admit(sessions, verify)
        assert calls == [] and await _count(sessions) == 0

    _run(postgres_seeded_database_url, scenario)


@pytest.mark.parametrize("change", ["receipt", "basis"])
def test_real_context_rechecks_the_receipt_and_basis_before_the_pair_commits(
    postgres_seeded_database_url,
    monkeypatch,
    change,
):
    monkeypatch.setattr(ActivationFence, "read_ready", REAL_READ_READY)

    async def scenario(sessions):
        record = await _ready_period(sessions, _state_path())
        verify = await _prepare(sessions)

        async def withdrawing(db, started_at):
            binding = await verify(db, started_at)
            # The operator or the owner closes admission while the verifier was reading.
            if change == "receipt":
                _rewrite_receipt(_state_path(), record, status="revoked")
            else:
                monkeypatch.setattr(
                    ingest, "activation_milestone_write_blockers", lambda settings: ("withdrawn",)
                )
            return binding

        assert not await _admit(sessions, withdrawing)
        assert await _count(sessions) == 0

    _run(postgres_seeded_database_url, scenario)


@pytest.mark.parametrize("inspection", [False, True])
def test_real_context_owns_the_session_and_releases_the_fence_after_close(
    postgres_seeded_database_url,
    monkeypatch,
    inspection,
):
    monkeypatch.setattr(ActivationFence, "read_ready", REAL_READ_READY)
    opened = []
    sessions_engine = {}
    real_open = ingest.activation_fence

    @contextmanager
    def tracking(path, *, owner_uid):
        with real_open(path, owner_uid=owner_uid) as fence:
            opened.append("open")
            try:
                yield fence
            finally:
                # The owned session is closed before the fence is released.
                owner = sessions_engine["owner"]
                assert not owner._listeners and not owner.db.in_transaction()
                opened.append("closed")

    monkeypatch.setattr(ingest, "activation_fence", tracking)

    async def scenario(sessions):
        await _ready_period(sessions, _state_path())
        end = asyncio.get_running_loop().time() + 2
        service = ingest.ProductAnalyticsIngestService(_settings())
        # An admission owner that never committed its pair refuses on exit; the fence
        # must still be released after the owned session closed.
        with nullcontext() if inspection else pytest.raises(ProjectionBudgetExceeded):
            async with service._result_period_context(
                sessions,
                work_deadline=end - 0.5,
                cleanup_deadline=end,
                inspection=inspection,
            ) as context:
                sessions_engine["owner"] = context.owner
                assert type(context.owner) is (
                    ResultInspectionSession if inspection else ResultAdmissionSession
                )
                assert context.db is context.owner.db and context.started_at == START
                assert context.db_now is not None and context.db_now.tzinfo is not None
                assert opened == ["open"]
                context.recheck()
        assert opened == ["open", "closed"]

    _run(postgres_seeded_database_url, scenario)


def test_real_context_stays_closed_while_the_real_legal_gate_is_closed(
    postgres_seeded_database_url,
    monkeypatch,
):
    """A valid receipt is not enough: the real recovery and legal gate decides first."""
    monkeypatch.setattr(ActivationFence, "read_ready", REAL_READ_READY)
    monkeypatch.setattr(
        ingest,
        "activation_milestone_write_blockers",
        legal_basis_gate.activation_milestone_write_blockers,
    )
    opened = []
    real_open = ingest.activation_fence

    @contextmanager
    def tracking(path, *, owner_uid):
        opened.append(path)
        with real_open(path, owner_uid=owner_uid) as fence:
            yield fence

    monkeypatch.setattr(ingest, "activation_fence", tracking)

    async def scenario(sessions):
        await _ready_period(sessions, _state_path())
        assert legal_basis_gate.activation_milestone_write_blockers(_settings())
        verify, calls = _counting(await _prepare(sessions))
        assert not await _admit(sessions, verify)
        # Closed before any fence, connection or snapshot is taken.
        assert calls == [] and opened == [] and await _count(sessions) == 0

    _run(postgres_seeded_database_url, scenario)


def test_binding_is_read_once_and_only_before_an_account_is_bound(postgres_seeded_database_url):
    async def scenario(sessions):
        end = asyncio.get_running_loop().time() + 2
        deadlines = dict(work_deadline=end - 0.5, cleanup_deadline=end)
        # A refused read poisons the owner, so its exit refuses as well.
        with pytest.raises(ProjectionBudgetExceeded):
            async with result_inspection_session(sessions, **deadlines) as owner:
                actual = await owner.read_runtime_binding()
                assert set(actual) == {
                    "db_name",
                    "db_oid",
                    "cluster_id",
                    "schema_revision",
                    "db_now",
                }
                with pytest.raises(ProjectionBudgetExceeded):
                    await owner.read_runtime_binding()
        with pytest.raises(ProjectionBudgetExceeded):
            async with result_inspection_session(sessions, **deadlines) as owner:
                owner.bind_account(_result_principal().user_id, "browser")
                with pytest.raises(ProjectionBudgetExceeded):
                    await owner.read_runtime_binding()

    _run(postgres_seeded_database_url, scenario)
