from __future__ import annotations

import asyncio
import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import select, text

from tests.fakes.auth_contexts import DEVICE_ID, ORG_ID, USER_ID, WORKSPACE_ID
from tests.fixtures.processing import apply_job_worker_scope
from tests.integration.test_playback_normalization_finalize import (
    _accept_first_party_recording,
)
from tests.integration.test_playback_normalization_workflow import (
    FakeNormalizationPipeline,
)
from twobrain_rec_server.auth.context import TenantScope
from twobrain_rec_server.db.models import PlaybackNormalizationJob
from twobrain_rec_server.db.tenant_context import apply_tenant_scope
from twobrain_rec_server.normalization.service import (
    activate_due_normalization_retry,
    inventory_playback_backfill_page,
    run_normalization_job,
)

SCRIPT = Path(__file__).parents[2] / "scripts" / "post_deploy_playback_checks.py"
spec = importlib.util.spec_from_file_location("post_deploy_playback_checks_integration", SCRIPT)
checks = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(checks)

RUN_ID = "postdeploy-20261215-000000-test"


@pytest.fixture(autouse=True)
def synthetic_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the checks at the workspace the test fixtures already own."""
    seed = SimpleNamespace(
        organization_id=ORG_ID,
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        device_id=DEVICE_ID,
    )
    monkeypatch.setattr(checks, "_seed", lambda _run_id: seed)


def _accept(client, name: str) -> UUID:
    meeting, result = _accept_first_party_recording(
        client, local_recording_id=name, include_playback=True
    )
    assert result["status_code"] == 200
    return UUID(str(meeting["meeting_id"]))


def test_hold_retry_then_restart_recovery_gives_a_ready_job_through_the_retry_path(
    client, tmp_path: Path
) -> None:
    meeting_id = _accept(client, "post-deploy-retry")
    sessionmaker = client.app_state["sessionmaker"]

    async def exercise():
        held = await checks.hold_retry(RUN_ID, sessionmaker=sessionmaker)
        async with sessionmaker() as db:
            job = await db.scalar(
                select(PlaybackNormalizationJob).where(
                    PlaybackNormalizationJob.meeting_id == meeting_id
                )
            )
            assert job is not None
            state_after_hold = (job.state, job.reason_code)
            await apply_job_worker_scope(db, job)
            # what the media worker does at start-up (pickup.py: recover_worker_interrupted)
            assert await activate_due_normalization_retry(
                db,
                job_id=job.id,
                now=datetime.now(UTC) - timedelta(days=1),
                recover_worker_interruption=True,
            )
            await run_normalization_job(
                db=db,
                storage=client.app_state["storage"],
                job_id=job.id,
                work_directory=tmp_path,
                pipeline=FakeNormalizationPipeline("copy"),
            )
        observed = await checks.observe(RUN_ID, 0, sessionmaker=sessionmaker)
        return held, state_after_hold, observed

    held, state_after_hold, observed = asyncio.run(exercise())
    assert held == {"held": True}
    assert state_after_hold == ("retry_wait", "worker_interrupted")
    assert observed["job_state"] == "ready"
    assert observed["trigger_kind"] == "reconcile"
    assert observed["canonical_count"] == 1
    assert observed["attempt_residue"] == 0
    assert checks.evaluate_retry(True, observed) == ("pass", None)
    assert checks.evaluate_cleanup(
        observed, {"cleanup_result": "pass", "residue_records": []}, {"auth_cleanup_result": "pass"}
    ) == ("pass", None)


def test_hold_retry_touches_only_a_queued_job(client) -> None:
    _accept(client, "post-deploy-not-queued")
    sessionmaker = client.app_state["sessionmaker"]

    async def exercise():
        first = await checks.hold_retry(RUN_ID, sessionmaker=sessionmaker)
        second = await checks.hold_retry(RUN_ID, sessionmaker=sessionmaker)  # already in retry_wait
        return first, second

    assert asyncio.run(exercise()) == ({"held": True}, {"held": False})


def test_observe_reports_a_job_that_never_became_ready(client) -> None:
    _accept(client, "post-deploy-not-ready")

    observed = asyncio.run(checks.observe(RUN_ID, 0, sessionmaker=client.app_state["sessionmaker"]))

    assert observed["job_state"] == "queued"
    assert checks.evaluate_retry(True, observed) == ("fail", "job_not_ready")


def test_snapshot_is_visible_not_applicable_without_runs_then_passes_with_a_run(client) -> None:
    _accept(client, "post-deploy-snapshot")
    media_sessionmaker = client.app_state["media_sessionmaker"]

    async def exercise():
        before = await checks.snapshot(RUN_ID, sessionmaker=media_sessionmaker)
        async with client.app_state["sessionmaker"]() as db:
            await apply_tenant_scope(
                db,
                TenantScope(
                    organization_id=ORG_ID,
                    workspace_id=WORKSPACE_ID,
                    user_id=USER_ID,
                    device_id=DEVICE_ID,
                ),
                context_kind="worker",
            )
            await inventory_playback_backfill_page(
                db, workspace_id=WORKSPACE_ID, page_size=100, now=datetime.now(UTC)
            )
        after = await checks.snapshot(RUN_ID, sessionmaker=media_sessionmaker)
        return before, after

    before, after = asyncio.run(exercise())
    assert before["visible"] is True and before["run_count"] == 0
    assert checks.evaluate_snapshot(before) == ("not_applicable", "no_backfill_run_recorded")
    assert after["visible"] is True and after["run_count"] >= 1
    assert checks.evaluate_snapshot(after) == ("pass", None)


def test_snapshot_transaction_is_read_only_and_leaves_no_trace(client, monkeypatch) -> None:
    _accept(client, "post-deploy-readonly")
    media_sessionmaker = client.app_state["media_sessionmaker"]
    monkeypatch.setattr(
        checks, "SNAPSHOT_SQL", "UPDATE playback_backfill_runs SET state = state WHERE false"
    )

    with pytest.raises(Exception, match="read-only"):
        asyncio.run(checks.snapshot(RUN_ID, sessionmaker=media_sessionmaker))


def test_snapshot_without_visible_rows_is_not_a_verdict(client) -> None:
    # no recording accepted: the synthetic job is not there, so RLS-hidden rows cannot be told apart
    facts = asyncio.run(
        checks.snapshot(RUN_ID, sessionmaker=client.app_state["media_sessionmaker"])
    )

    assert facts["visible"] is False
    assert checks.evaluate_snapshot(facts) == ("fail", "check_error")


def test_snapshot_never_leaves_an_open_write(client) -> None:
    _accept(client, "post-deploy-rollback")
    sessionmaker = client.app_state["sessionmaker"]

    async def exercise():
        await checks.snapshot(RUN_ID, sessionmaker=client.app_state["media_sessionmaker"])
        async with sessionmaker() as db:
            return await db.scalar(text("select count(*) from playback_backfill_runs"))

    assert asyncio.run(exercise()) == 0
