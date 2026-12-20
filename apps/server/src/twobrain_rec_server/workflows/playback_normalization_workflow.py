from __future__ import annotations

from datetime import timedelta

try:
    from temporalio import workflow
except Exception:  # pragma: no cover - import fallback for docs and narrow unit tests
    workflow = None


def playback_normalization_retry_policy():
    from temporalio.common import RetryPolicy

    return RetryPolicy(
        initial_interval=timedelta(seconds=30),
        backoff_coefficient=2.0,
        maximum_interval=timedelta(minutes=15),
        maximum_attempts=4,
    )


def _playback_activity_timeouts(payload: dict[str, str]) -> tuple[timedelta, timedelta]:
    try:
        activity_seconds = max(60, int(payload.get("activity_timeout_seconds", 21600)))
    except (TypeError, ValueError):
        activity_seconds = 21600
    try:
        heartbeat_seconds = max(30, int(payload.get("heartbeat_timeout_seconds", 90)))
    except (TypeError, ValueError):
        heartbeat_seconds = 90
    return timedelta(seconds=activity_seconds), timedelta(seconds=heartbeat_seconds)


if workflow is not None:
    @workflow.defn
    class PlaybackNormalizationWorkflow:
        @workflow.run
        async def run(self, payload: dict[str, str]) -> dict[str, str]:
            start_to_close, heartbeat = _playback_activity_timeouts(payload)
            return await workflow.execute_activity(
                "run_playback_normalization_activity",
                payload,
                start_to_close_timeout=start_to_close,
                heartbeat_timeout=heartbeat,
                retry_policy=playback_normalization_retry_policy(),
            )

else:

    class PlaybackNormalizationWorkflow:
        async def run(self, payload: dict[str, str]) -> dict[str, str]:
            return payload
