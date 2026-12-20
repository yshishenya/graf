from __future__ import annotations

from hashlib import sha256
from types import SimpleNamespace
from typing import Any, get_type_hints
from uuid import UUID

import pytest
from temporalio.converter import DataConverter

from twobrain_rec_server.workflows import outcome_generation_workflow as workflow_module
from twobrain_rec_server.workflows import temporal_client
from twobrain_rec_server.workflows import worker as worker_module


def test_child_completion_result_uses_temporal_compatible_type_hint() -> None:
    """A completed child result must decode when the parent applies its event."""
    return_hint = get_type_hints(
        workflow_module.OutcomeObservabilityReconcilerWorkflow.run
    )["return"]
    assert return_hint == dict[str, Any]

    result = {
        "candidate_id": "candidate",
        "candidate_terminal": True,
        "pending_count": 0,
        "published_count": 0,
    }
    payload = DataConverter.default.payload_converter.to_payloads([result])
    assert DataConverter.default.payload_converter.from_payloads(payload, [return_hint]) == [
        result
    ]


def test_transcript_metadata_activity_accepts_nullable_slot_identity() -> None:
    """Temporal must decode the first-generation payload with no current slot."""
    payload_hint = get_type_hints(
        worker_module.snapshot_outcome_transcript_metadata_activity
    )["payload"]
    assert payload_hint == dict[str, Any]

    payload = {
        "candidate_id": "candidate",
        "meeting_id": "meeting",
        "workspace_id": "workspace",
        "source_result_id": "result",
        "template_key": "graf-outline-v1",
        "template_version": "1",
        "prompt_name": "graf/meeting-outcome/outline",
        "summary_slot_id": "slot",
        "expected_current_outcome_set_id": None,
    }
    encoded = DataConverter.default.payload_converter.to_payloads([payload])

    assert DataConverter.default.payload_converter.from_payloads(encoded, [payload_hint]) == [
        payload
    ]


def _workflow_runtime(execute_activity, child_starts: list[tuple[dict, dict]]):
    async def start_child_workflow(_workflow_run, payload, **kwargs):
        child_starts.append((payload, kwargs))
        return object()

    return SimpleNamespace(
        execute_activity=execute_activity,
        start_child_workflow=start_child_workflow,
        info=lambda: SimpleNamespace(workflow_id="outcome-generation/candidate", run_id="run-1"),
        patched=lambda _marker: True,
    )


@pytest.mark.anyio
async def test_observability_outage_retries_without_replaying_model_inference(monkeypatch) -> None:
    activity_names: list[str] = []
    child_starts: list[tuple[dict, dict]] = []

    async def execute_activity(name, payload, **kwargs):
        activity_names.append(name)
        snapshot_hash = sha256(b"full transcript").hexdigest()
        if name == "resolve_outcome_prompt_config_activity":
            return {"prompt_hash": "prompt-hash"}
        if name == "snapshot_outcome_transcript_metadata_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_count": 1,
                "transcript_bytes": len("full transcript"),
            }
        if name == "snapshot_outcome_transcript_chunk_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_index": 0,
                "chunk_count": 1,
                "transcript_utf8": "full transcript",
            }
        if name == "execute_outcome_generation_activity":
            return {"generation_call_id": "call", "candidate_state": "ready"}
        raise AssertionError(name)

    fake_runtime = _workflow_runtime(execute_activity, child_starts)
    monkeypatch.setattr(workflow_module, "workflow", fake_runtime)
    payload = {
        "candidate_id": "candidate",
        "meeting_id": "meeting",
        "workspace_id": "workspace",
        "source_result_id": "result",
        "template_key": "graf-auto-v1",
        "template_version": "1",
        "prompt_name": "graf/meeting-outcome/auto",
    }

    result = await workflow_module.OutcomeGenerationWorkflow().run(payload)

    assert result == {"generation_call_id": "call", "candidate_state": "ready"}
    assert activity_names.count("execute_outcome_generation_activity") == 1
    assert "publish_outcome_observability_activity" not in activity_names
    assert child_starts[0][0]["generation_workflow_id"] == "outcome-generation/candidate"
    assert child_starts[0][0]["generation_workflow_run_id"] == "run-1"
    assert child_starts[0][1]["id"] == "outcome-observability/candidate/run-1"
    assert child_starts[0][1]["parent_close_policy"].name == "ABANDON"


@pytest.mark.anyio
async def test_child_start_failure_does_not_discard_completed_generation(monkeypatch) -> None:
    activity_names: list[str] = []
    child_starts: list[tuple[dict, dict]] = []
    snapshot_hash = sha256(b"full transcript").hexdigest()

    async def execute_activity(name, payload, **_kwargs):
        activity_names.append(name)
        if name == "resolve_outcome_prompt_config_activity":
            return {"prompt_hash": "prompt-hash", "generation_activity_timeout_seconds": 960}
        if name == "snapshot_outcome_transcript_metadata_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_count": 1,
                "transcript_bytes": len("full transcript"),
            }
        if name == "snapshot_outcome_transcript_chunk_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_index": 0,
                "chunk_count": 1,
                "transcript_utf8": "full transcript",
            }
        if name == "execute_outcome_generation_activity":
            return {"generation_call_id": "call", "candidate_state": "ready"}
        raise AssertionError(name)

    runtime = _workflow_runtime(execute_activity, child_starts)

    async def start_child_failure(*_args, **_kwargs):
        raise RuntimeError("child_start_unavailable")

    runtime.start_child_workflow = start_child_failure
    monkeypatch.setattr(workflow_module, "workflow", runtime)
    payload = {
        "candidate_id": "candidate",
        "meeting_id": "meeting",
        "workspace_id": "workspace",
        "source_result_id": "result",
        "template_key": "graf-auto-v1",
        "template_version": "1",
        "prompt_name": "graf/meeting-outcome/auto",
    }

    result = await workflow_module.OutcomeGenerationWorkflow().run(payload)
    assert result == {"generation_call_id": "call", "candidate_state": "ready"}
    assert "finalize_outcome_generation_failure_activity" not in activity_names


@pytest.mark.anyio
async def test_generation_activity_timeout_follows_resolved_litellm_budget(monkeypatch) -> None:
    activity_timeouts: dict[str, object] = {}
    child_starts: list[tuple[dict, dict]] = []
    snapshot_hash = sha256(b"full transcript").hexdigest()

    async def execute_activity(name, payload, **kwargs):
        activity_timeouts[name] = kwargs.get("start_to_close_timeout")
        if name == "resolve_outcome_prompt_config_activity":
            return {"prompt_hash": "prompt-hash", "generation_activity_timeout_seconds": 1020}
        if name == "snapshot_outcome_transcript_metadata_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_count": 1,
                "transcript_bytes": len("full transcript"),
            }
        if name == "snapshot_outcome_transcript_chunk_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_index": 0,
                "chunk_count": 1,
                "transcript_utf8": "full transcript",
            }
        if name == "execute_outcome_generation_activity":
            return {"generation_call_id": "call", "candidate_state": "ready"}
        raise AssertionError(name)

    runtime = _workflow_runtime(execute_activity, child_starts)
    monkeypatch.setattr(workflow_module, "workflow", runtime)
    payload = {
        "candidate_id": "candidate",
        "meeting_id": "meeting",
        "workspace_id": "workspace",
        "source_result_id": "result",
        "template_key": "graf-auto-v1",
        "template_version": "1",
        "prompt_name": "graf/meeting-outcome/auto",
    }

    result = await workflow_module.OutcomeGenerationWorkflow().run(payload)

    assert result["generation_call_id"] == "call"
    assert activity_timeouts["execute_outcome_generation_activity"].total_seconds() == 1020
    assert len(child_starts) == 1


@pytest.mark.anyio
async def test_exhausted_generation_activity_is_projected_to_failed_state(monkeypatch) -> None:
    activity_names: list[str] = []
    child_starts: list[tuple[dict, dict]] = []

    async def execute_activity(name, payload, **_kwargs):
        activity_names.append(name)
        snapshot_hash = sha256(b"full transcript").hexdigest()
        if name == "resolve_outcome_prompt_config_activity":
            return {"prompt_hash": "prompt-hash"}
        if name == "snapshot_outcome_transcript_metadata_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_count": 1,
                "transcript_bytes": len("full transcript"),
            }
        if name == "snapshot_outcome_transcript_chunk_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_index": 0,
                "chunk_count": 1,
                "transcript_utf8": "full transcript",
            }
        if name == "execute_outcome_generation_activity":
            raise RuntimeError("activity retries exhausted")
        if name == "finalize_outcome_generation_failure_activity":
            return {"candidate_id": payload["candidate_id"], "status": "failed"}
        raise AssertionError(name)

    fake_runtime = _workflow_runtime(execute_activity, child_starts)
    monkeypatch.setattr(workflow_module, "workflow", fake_runtime)
    payload = {
        "candidate_id": "candidate",
        "meeting_id": "meeting",
        "workspace_id": "workspace",
        "source_result_id": "result",
        "template_key": "graf-auto-v1",
        "template_version": "1",
        "prompt_name": "graf/meeting-outcome/auto",
    }

    with pytest.raises(RuntimeError, match="retries exhausted"):
        await workflow_module.OutcomeGenerationWorkflow().run(payload)

    assert activity_names.count("execute_outcome_generation_activity") == 1
    assert activity_names.count("finalize_outcome_generation_failure_activity") == 1
    assert activity_names[-1] == "finalize_outcome_generation_failure_activity"
    assert len(child_starts) == 1


@pytest.mark.anyio
async def test_transcript_snapshot_failure_is_projected_to_failed_state(monkeypatch) -> None:
    activity_names: list[str] = []
    child_starts: list[tuple[dict, dict]] = []

    async def execute_activity(name, payload, **_kwargs):
        activity_names.append(name)
        if name == "resolve_outcome_prompt_config_activity":
            return {"prompt_hash": "prompt-hash"}
        if name == "snapshot_outcome_transcript_metadata_activity":
            raise RuntimeError("snapshot retries exhausted")
        if name == "finalize_outcome_generation_failure_activity":
            return {"candidate_id": payload["candidate_id"], "status": "failed"}
        raise AssertionError(name)

    monkeypatch.setattr(
        workflow_module,
        "workflow",
        _workflow_runtime(execute_activity, child_starts),
    )
    payload = {
        "candidate_id": "candidate",
        "meeting_id": "meeting",
        "workspace_id": "workspace",
        "source_result_id": "result",
        "template_key": "graf-auto-v1",
        "template_version": "1",
        "prompt_name": "graf/meeting-outcome/auto",
    }

    with pytest.raises(RuntimeError, match="snapshot retries exhausted"):
        await workflow_module.OutcomeGenerationWorkflow().run(payload)

    assert "execute_outcome_generation_activity" not in activity_names
    assert activity_names.count("finalize_outcome_generation_failure_activity") == 1
    assert len(child_starts) == 0


@pytest.mark.anyio
async def test_workflow_snapshot_validation_preserves_terminal_failure_code(monkeypatch) -> None:
    activity_names: list[str] = []
    finalizer_payloads: list[dict] = []
    child_starts: list[tuple[dict, dict]] = []

    async def execute_activity(name, payload, **_kwargs):
        activity_names.append(name)
        if name == "resolve_outcome_prompt_config_activity":
            return {"prompt_hash": "prompt-hash"}
        if name == "snapshot_outcome_transcript_metadata_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": "wrong-hash",
                "chunk_count": 1,
                "transcript_bytes": len("full transcript"),
            }
        if name == "snapshot_outcome_transcript_chunk_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": "wrong-hash",
                "chunk_index": 0,
                "chunk_count": 1,
                "transcript_utf8": "full transcript",
            }
        if name == "finalize_outcome_generation_failure_activity":
            finalizer_payloads.append(payload)
            return {"candidate_id": payload["candidate_id"], "status": "failed"}
        raise AssertionError(name)

    monkeypatch.setattr(
        workflow_module,
        "workflow",
        _workflow_runtime(execute_activity, child_starts),
    )
    payload = {
        "candidate_id": "candidate",
        "meeting_id": "meeting",
        "workspace_id": "workspace",
        "source_result_id": "result",
        "template_key": "graf-auto-v1",
        "template_version": "1",
        "prompt_name": "graf/meeting-outcome/auto",
    }

    with pytest.raises(workflow_module.TranscriptSnapshotError, match="hash_invalid"):
        await workflow_module.OutcomeGenerationWorkflow().run(payload)

    assert activity_names[-1] == "finalize_outcome_generation_failure_activity"
    assert finalizer_payloads == [
        {**payload, "failure_code": "outcome_transcript_hash_invalid"}
    ]


@pytest.mark.anyio
async def test_observability_reconciler_executes_once_with_bounded_retry_policy(
    monkeypatch,
) -> None:
    retry_attempts: list[int] = []

    async def execute_activity(name, _payload, **kwargs):
        assert name == "publish_outcome_observability_activity"
        retry_attempts.append(kwargs["retry_policy"].maximum_attempts)
        return {"candidate_terminal": True, "pending_count": 0, "published_count": 2}

    monkeypatch.setattr(
        workflow_module,
        "workflow",
        SimpleNamespace(execute_activity=execute_activity),
    )
    result = await workflow_module.OutcomeObservabilityReconcilerWorkflow().run(
        {"candidate_id": "candidate", "workspace_id": "workspace"}
    )

    assert result == {"candidate_terminal": True, "pending_count": 0, "published_count": 2}
    assert retry_attempts == [12]


@pytest.mark.anyio
async def test_late_completion_is_observability_only_and_never_dispatches_replacement(
    monkeypatch,
) -> None:
    activity_names: list[str] = []
    child_starts: list[tuple[dict, dict]] = []

    async def execute_activity(name, payload, **_kwargs):
        activity_names.append(name)
        snapshot_hash = sha256(b"synthetic transcript").hexdigest()
        if name == "resolve_outcome_prompt_config_activity":
            return {"prompt_hash": "prompt-hash"}
        if name == "snapshot_outcome_transcript_metadata_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_count": 1,
                "transcript_bytes": len("synthetic transcript"),
            }
        if name == "snapshot_outcome_transcript_chunk_activity":
            return {
                "candidate_id": payload["candidate_id"],
                "source_result_id": payload["source_result_id"],
                "snapshot_hash": snapshot_hash,
                "chunk_index": 0,
                "chunk_count": 1,
                "transcript_utf8": "synthetic transcript",
            }
        if name == "execute_outcome_generation_activity":
            return {
                "generation_call_id": "call",
                "candidate_state": "stale",
                "failure_code": "summary_source_revision_stale",
            }
        raise AssertionError(name)

    runtime = _workflow_runtime(execute_activity, child_starts)
    monkeypatch.setattr(workflow_module, "workflow", runtime)

    result = await workflow_module.OutcomeGenerationWorkflow().run(
        {
            "candidate_id": "candidate",
            "meeting_id": "meeting",
            "workspace_id": "workspace",
            "source_result_id": "result",
            "template_key": "graf-auto-v1",
            "template_version": "1",
            "prompt_name": "graf/meeting-outcome/auto",
        }
    )

    assert result["candidate_state"] == "stale"
    assert activity_names.count("execute_outcome_generation_activity") == 1
    assert not any("replacement" in name or "ensure" in name for name in activity_names)
    assert len(child_starts) == 1


@pytest.mark.anyio
async def test_duplicate_temporal_dispatch_reuses_existing_run_without_new_workflow_identity(
) -> None:
    calls: list[tuple[str, str]] = []

    class WorkflowAlreadyStartedError(Exception):
        run_id = "existing-run"

    class TemporalClient:
        async def start_workflow(self, workflow_run, _payload, *, id, task_queue, id_reuse_policy):
            calls.append((id, task_queue))
            raise WorkflowAlreadyStartedError("already started")

    settings = SimpleNamespace(
        temporal_task_queue="graf",
        langfuse_environment="test",
    )
    candidate_id = UUID("11111111-1111-1111-1111-111111111111")
    start = temporal_client.start_outcome_generation_workflow

    first = await start(
        temporal_client=TemporalClient(),
        settings=settings,
        candidate_id=candidate_id,
        meeting_id=UUID("22222222-2222-2222-2222-222222222222"),
        workspace_id=UUID("33333333-3333-3333-3333-333333333333"),
        source_result_id=UUID("44444444-4444-4444-4444-444444444444"),
        template_key="graf-auto-v1",
        template_version=1,
        prompt_name="graf/meeting-outcome/auto",
    )
    second = await start(
        temporal_client=TemporalClient(),
        settings=settings,
        candidate_id=candidate_id,
        meeting_id=UUID("22222222-2222-2222-2222-222222222222"),
        workspace_id=UUID("33333333-3333-3333-3333-333333333333"),
        source_result_id=UUID("44444444-4444-4444-4444-444444444444"),
        template_key="graf-auto-v1",
        template_version=1,
        prompt_name="graf/meeting-outcome/auto",
    )

    assert first.reused is True and first.run_id == "existing-run"
    assert second.reused is True and second.run_id == "existing-run"
    assert calls == [
        ("outcome-generation/11111111-1111-1111-1111-111111111111", "graf-outcomes"),
        ("outcome-generation/11111111-1111-1111-1111-111111111111", "graf-outcomes"),
    ]


def test_stale_slot_event_identity_is_stable_and_type_scoped() -> None:
    meeting_id = UUID("55555555-5555-5555-5555-555555555555")

    # Summary reads use the same immutable tuple (meeting, type, state version)
    # for Feature 197's later coalescing decision; a workflow identity is not a
    # substitute for that slot event.
    from twobrain_rec_server.api.cabinet_summary import _summary_event_id

    auto_v7 = _summary_event_id(
        meeting_id=meeting_id,
        template_key="graf-auto-v1",
        state_version=7,
    )
    auto_v7_replay = _summary_event_id(
        meeting_id=meeting_id,
        template_key="graf-auto-v1",
        state_version=7,
    )
    minutes_v7 = _summary_event_id(
        meeting_id=meeting_id,
        template_key="graf-meeting-minutes-v1",
        state_version=7,
    )
    auto_v8 = _summary_event_id(
        meeting_id=meeting_id,
        template_key="graf-auto-v1",
        state_version=8,
    )

    assert auto_v7 == auto_v7_replay
    assert auto_v7 != minutes_v7
    assert auto_v7 != auto_v8


@pytest.mark.anyio
async def test_workflow_cancellation_projects_cancelled_not_failed(monkeypatch) -> None:
    import asyncio

    finalizer_payloads: list[dict] = []
    child_starts: list[tuple[dict, dict]] = []

    async def execute_activity(name, payload, **_kwargs):
        if name == "resolve_outcome_prompt_config_activity":
            raise asyncio.CancelledError("workflow cancelled during meeting deletion")
        if name == "finalize_outcome_generation_failure_activity":
            finalizer_payloads.append(payload)
            return {"candidate_id": payload["candidate_id"], "status": "cancelled"}
        raise AssertionError(name)

    monkeypatch.setattr(
        workflow_module,
        "workflow",
        _workflow_runtime(execute_activity, child_starts),
    )
    payload = {
        "candidate_id": "candidate",
        "meeting_id": "meeting",
        "workspace_id": "workspace",
        "source_result_id": "result",
        "template_key": "graf-auto-v1",
        "template_version": "1",
        "prompt_name": "graf/meeting-outcome/auto",
    }

    with pytest.raises(asyncio.CancelledError):
        await workflow_module.OutcomeGenerationWorkflow().run(payload)

    assert len(finalizer_payloads) == 1
    assert finalizer_payloads[0]["failure_code"] == "cancelled"
    assert finalizer_payloads[0]["failure_reason"] == "cancelled"


@pytest.mark.anyio
async def test_execute_outcome_generation_activity_heartbeats_and_propagates_terminal_failure(
    monkeypatch,
) -> None:
    import asyncio
    from uuid import uuid4

    from twobrain_rec_server.outcomes.ai_service import OutcomeGenerationTerminalError
    from twobrain_rec_server.workflows import worker as worker_module

    workspace_id = uuid4()
    candidate_id = uuid4()
    payload = {
        "workspace_id": str(workspace_id),
        "candidate_id": str(candidate_id),
        "snapshot_hash": "expected-hash",
    }
    monkeypatch.setattr(worker_module, "PROCESSING_ACTIVITY_HEARTBEAT_INTERVAL_SECONDS", 0.01)

    heartbeats: list[dict[str, object]] = []
    original_heartbeat = worker_module._heartbeat_processing_activity

    def capture_heartbeat(activity_context, **details):
        heartbeats.append(details)
        original_heartbeat(activity_context, **details)

    monkeypatch.setattr(worker_module, "_heartbeat_processing_activity", capture_heartbeat)

    async def fake_execute_candidate_generation(
        _sessionmaker,
        *,
        workspace_id,
        candidate_id,
        expected_snapshot_hash,
        settings,
    ):
        await asyncio.sleep(0.03)
        return {
            "state": "accepted",
            "candidate_id": str(candidate_id),
            "snapshot_hash": expected_snapshot_hash,
        }

    monkeypatch.setattr(
        worker_module,
        "execute_candidate_generation",
        fake_execute_candidate_generation,
    )

    result = await worker_module.execute_outcome_generation_activity(
        payload,
        sessionmaker=object(),
    )
    assert result["state"] == "accepted"
    assert heartbeats
    assert heartbeats[0] == {
        "stage": "execute_outcome_generation",
        "candidate_id": str(candidate_id),
    }

    terminal_marked: list[tuple[object, object, str]] = []

    async def failing_execute_candidate_generation(*_args, **_kwargs):
        raise OutcomeGenerationTerminalError("summary_response_invalid")

    async def fake_mark_terminal(_sessionmaker, *, workspace_id, candidate_id, failure_code):
        terminal_marked.append((workspace_id, candidate_id, failure_code))

    monkeypatch.setattr(
        worker_module,
        "execute_candidate_generation",
        failing_execute_candidate_generation,
    )
    monkeypatch.setattr(
        worker_module,
        "mark_candidate_generation_terminal_failure",
        fake_mark_terminal,
    )

    with pytest.raises(OutcomeGenerationTerminalError, match="summary_response_invalid"):
        await worker_module.execute_outcome_generation_activity(
            payload,
            sessionmaker=object(),
        )
    assert terminal_marked == [(workspace_id, candidate_id, "summary_response_invalid")]


@pytest.mark.anyio
async def test_workflow_is_running_bounds_describe_timeout(monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from twobrain_rec_server.outcomes import dispatch as dispatch_module

    monkeypatch.setattr(dispatch_module, "DISPATCH_DESCRIBE_TIMEOUT_SECONDS", 0.02)

    async def hung_describe():
        await asyncio.sleep(1.0)

    client = SimpleNamespace(
        get_workflow_handle=lambda _workflow_id: SimpleNamespace(describe=hung_describe)
    )
    assert await dispatch_module._workflow_is_running(client, "outcome-generation-hung") is False
