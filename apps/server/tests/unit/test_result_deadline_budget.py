import asyncio
import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest

from twobrain_rec_server.cabinet import result_projection_session as session_module
from twobrain_rec_server.cabinet.result_projection_budget import ProjectionBudgetExceeded
from twobrain_rec_server.config import Settings
from twobrain_rec_server.product_analytics.ingest import ProductAnalyticsIngestService


def test_production_budget_is_two_seconds_with_half_a_second_of_cleanup():
    assert session_module.RESULT_CLEANUP_SECONDS == 2.0
    assert session_module.RESULT_CLEANUP_RESERVE_SECONDS == 0.5

    async def run():
        now = asyncio.get_running_loop().time()
        work, cleanup = session_module.default_result_deadlines(now)
        assert cleanup == now + 2.0 and work == pytest.approx(now + 1.5)
        session_module.validate_result_deadlines(work, cleanup)

    asyncio.run(run())


def test_deadlines_past_the_horizon_are_refused_and_the_ceiling_only_moves_the_horizon(
    monkeypatch,
):
    async def run(horizon):
        now = asyncio.get_running_loop().time()
        with pytest.raises(ProjectionBudgetExceeded):
            session_module.validate_result_deadlines(now + horizon + 0.5, now + horizon + 1.0)
        with pytest.raises(ProjectionBudgetExceeded):  # Cleanup reserve is never shortened.
            session_module.validate_result_deadlines(now + 1.0, now + 1.2)
        with pytest.raises(ProjectionBudgetExceeded):  # An expired work deadline is refused.
            session_module.validate_result_deadlines(now - 1, now + 1)
        session_module.validate_result_deadlines(now + horizon - 0.5, now + horizon)

    asyncio.run(run(2.0))
    monkeypatch.setattr(session_module, "RESULT_CLEANUP_SECONDS", 20.0)
    asyncio.run(run(20.0))


def test_a_spent_budget_refuses_and_names_the_reason_class_without_data(caplog, monkeypatch):
    workspace = uuid4()
    principal = SimpleNamespace(
        auth_via_session=True, session_id=uuid4(), workspace_ids={workspace},
        session_workspace_id=workspace,
    )

    async def run():
        now = asyncio.get_running_loop().time()
        called = []

        async def verify(*args):
            called.append(True)

        accepted = await ProductAnalyticsIngestService(
            Settings(product_analytics_enabled=True)
        ).admit_result_view(
            principal=principal, workspace_id=workspace, sessionmaker=object(),
            verify_view=verify, surface="cabinet_web",
            work_deadline=now - 1, cleanup_deadline=now + 1,
        )
        assert accepted is False and called == []

    # An earlier test in the same process may have run Alembic's migration environment,
    # whose logging setup switches every already created logger off. Turn this logger
    # back on for the test (monkeypatch restores it) so the proof does not depend on order.
    logger = logging.getLogger("twobrain_rec_server.product_analytics.ingest")
    monkeypatch.setattr(logger, "disabled", False)
    with caplog.at_level(logging.INFO, logger=logger.name):
        asyncio.run(run())
    messages = [record.getMessage() for record in caplog.records]
    assert "result_view_admission_refused reason=ProjectionBudgetExceeded" in messages
    assert str(workspace) not in " ".join(messages)
