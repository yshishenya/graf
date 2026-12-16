#!/usr/bin/env python3
"""F307: four post-deploy playback checks on one synthetic smoke recording.

Subcommands run inside the existing production containers and print one line of
JSON facts (numbers, booleans and short codes only). `report` is pure Python and
turns the facts into the closed result lines of
specs/307-post-deploy-playback-checks/contracts/post-deploy-output.md.
Server imports are lazy so the pure evaluation also runs on the deploy host.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

CHECKS = ("automatic_retry", "backfill_inventory", "range_playback", "normalization_cleanup")
REASONS = frozenset(
    {
        "prepare_failed",
        "timeout",
        "job_not_ready",
        "retry_state_not_reached",
        "canonical_artifact_count",
        "unexpected_status",
        "unexpected_headers",
        "redirect_refused",
        "unauthenticated_allowed",
        "attempt_residue",
        "cleanup_residue",
        "inventory_gate_violation",
        "no_backfill_run_recorded",
        "check_error",
    }
)
RESIDUE_ATTEMPT_STATES = ("local_preparing", "uploaded", "cleanup_pending")
Verdict = tuple[str, "str | None"]  # quoted: no 3.10-only runtime syntax on the host python3


def _error(facts: dict[str, Any] | None) -> str | None:
    """Return the reason when a step produced no usable facts."""
    if not isinstance(facts, dict):
        return "check_error"
    if "error" in facts:
        return facts["error"] if facts["error"] in REASONS else "check_error"
    return None


def evaluate_retry(held: bool, obs: dict[str, Any] | None) -> Verdict:
    if not held:
        return "fail", "retry_state_not_reached"
    if (reason := _error(obs)) is not None:
        return "fail", reason
    assert obs is not None
    if obs.get("job_state") != "ready":
        return "fail", "job_not_ready"
    if obs.get("trigger_kind") != "reconcile":  # the job must have gone through the retry path
        return "fail", "retry_state_not_reached"
    if obs.get("canonical_count") != 1:
        return "fail", "canonical_artifact_count"
    return "pass", None


def evaluate_range(facts: dict[str, Any] | None) -> Verdict:
    if (reason := _error(facts)) is not None:
        return "fail", reason
    assert facts is not None
    statuses = (
        facts.get("full_status"),
        facts.get("partial_status"),
        facts.get("past_end_status"),
        facts.get("anonymous_status"),
    )
    if any(isinstance(s, int) and 300 <= s < 400 for s in statuses):
        return "fail", "redirect_refused"
    anonymous = facts.get("anonymous_status")
    if isinstance(anonymous, int) and 200 <= anonymous < 300:
        return "fail", "unauthenticated_allowed"
    if (
        facts.get("full_status") != 200
        or facts.get("partial_status") != 206
        or facts.get("past_end_status") != 416
        or anonymous
        not in (401, 403)  # 404/422 would mean "wrong request", not "refused without a login"
    ):
        return "fail", "unexpected_status"
    if not (facts.get("full_headers_ok") and facts.get("partial_headers_ok")):
        return "fail", "unexpected_headers"
    return "pass", None


def evaluate_snapshot(facts: dict[str, Any] | None) -> Verdict:
    if (reason := _error(facts)) is not None:
        return "fail", reason
    assert facts is not None
    if not facts.get("visible"):  # rows may be hidden by RLS: no honest verdict
        return "fail", "check_error"
    conditions = (
        facts.get("completed_has_timestamp"),
        facts.get("active_legacy_respects_gate"),
        facts.get("counters_reconcile"),
    )
    if not all(c is True for c in conditions):
        return "fail", "inventory_gate_violation"
    if facts.get("run_count") == 0:
        return "not_applicable", "no_backfill_run_recorded"
    return "pass", None


def evaluate_cleanup(
    obs: dict[str, Any] | None,
    cleanup: dict[str, Any] | None,
    auth_cleanup: dict[str, Any] | None,
) -> Verdict:
    if (reason := _error(obs)) is not None:
        return "fail", reason
    assert obs is not None
    if obs.get("attempt_residue") != 0:
        return "fail", "attempt_residue"
    if obs.get("canonical_count") != 1:
        return "fail", "canonical_artifact_count"
    if (
        not isinstance(cleanup, dict)
        or cleanup.get("cleanup_result") != "pass"
        or cleanup.get("residue_records")
        or not isinstance(auth_cleanup, dict)
        or auth_cleanup.get("auth_cleanup_result") != "pass"
    ):
        return "fail", "cleanup_residue"
    return "pass", None


def evaluate_all(
    *,
    prepared: bool,
    held: bool,
    observe: dict[str, Any] | None,
    range_facts: dict[str, Any] | None,
    snapshot: dict[str, Any] | None,
    cleanup: dict[str, Any] | None,
    auth_cleanup: dict[str, Any] | None,
) -> dict[str, Verdict]:
    if not prepared:
        return {name: ("fail", "prepare_failed") for name in CHECKS}
    return {
        "automatic_retry": evaluate_retry(held, observe),
        "backfill_inventory": evaluate_snapshot(snapshot),
        "range_playback": evaluate_range(range_facts),
        "normalization_cleanup": evaluate_cleanup(observe, cleanup, auth_cleanup),
    }


def render(verdicts: dict[str, Verdict]) -> list[str]:
    lines: list[str] = []
    for name in CHECKS:
        result, reason = verdicts[name]
        if result not in {"pass", "fail", "not_applicable"} or (
            reason is not None and reason not in REASONS
        ):
            result, reason = "fail", "check_error"
        if result == "fail" and reason is None:
            reason = "check_error"
        lines.append(f"{name}_result={result}")
        if result != "pass":
            lines.append(f"{name}_reason={reason}")
    return lines


def _load(path: str | None) -> dict[str, Any] | None:
    if not path:
        return None
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


# --- subcommands that touch the system (server imports stay inside) -------------------------


def _seed(run_id: str):
    from twobrain_rec_server.deployment import build_smoke_identity_seed

    try:
        from scripts.smoke_target import validate_run_id
    except ModuleNotFoundError:  # script execution from the server container
        from smoke_target import validate_run_id

    return build_smoke_identity_seed(validate_run_id(run_id))


def _scope(run_id: str):
    from twobrain_rec_server.auth.context import TenantScope

    seed = _seed(run_id)
    return seed, TenantScope(
        organization_id=seed.organization_id,
        workspace_id=seed.workspace_id,
        user_id=seed.user_id,
        device_id=seed.device_id,
    )


@asynccontextmanager
async def _sessions(provided: Any = None):
    """Yield a sessionmaker: the caller's (tests) or one on the container's own settings."""
    if provided is not None:
        yield provided
        return
    from twobrain_rec_server.config import get_settings
    from twobrain_rec_server.db.session import create_engine, create_sessionmaker

    engine = create_engine(get_settings())
    try:
        yield create_sessionmaker(engine)
    finally:
        await engine.dispose()


async def hold_retry(run_id: str, sessionmaker: Any = None) -> dict[str, Any]:
    """Record one retryable interruption of the synthetic job only (what a restart leaves behind)."""
    from sqlalchemy import select

    from twobrain_rec_server.db.models import PlaybackNormalizationJob
    from twobrain_rec_server.db.tenant_context import apply_tenant_scope
    from twobrain_rec_server.normalization.service import record_normalization_failure
    from twobrain_rec_server.normalization.statuses import JobState, NormalizationReason

    seed, scope = _scope(run_id)
    async with _sessions(sessionmaker) as sessions, sessions() as db:
        await apply_tenant_scope(db, scope, context_kind="worker")
        job = await db.scalar(
            select(PlaybackNormalizationJob).where(
                PlaybackNormalizationJob.workspace_id == seed.workspace_id
            )
        )
        if job is None or job.state != JobState.QUEUED.value:
            return {"held": False}
        result = await record_normalization_failure(
            db, job_id=job.id, reason_code=NormalizationReason.WORKER_INTERRUPTED
        )
        return {"held": result.state == JobState.RETRY_WAIT}


async def observe(run_id: str, wait_seconds: float, sessionmaker: Any = None) -> dict[str, Any]:
    from sqlalchemy import func, select

    from twobrain_rec_server.db.models import (
        PlaybackNormalizationAttempt,
        PlaybackNormalizationJob,
        TrackArtifact,
    )
    from twobrain_rec_server.db.tenant_context import apply_tenant_scope
    from twobrain_rec_server.normalization.statuses import CANONICAL_PROFILE_VERSION

    seed, scope = _scope(run_id)
    deadline = time.monotonic() + max(wait_seconds, 0.0)
    async with _sessions(sessionmaker) as sessions:
        while True:
            async with sessions() as db:
                await apply_tenant_scope(db, scope, context_kind="worker")
                job = await db.scalar(
                    select(PlaybackNormalizationJob).where(
                        PlaybackNormalizationJob.workspace_id == seed.workspace_id
                    )
                )
                if job is None:
                    return {"error": "check_error"}
                if job.state == "ready" or time.monotonic() >= deadline:
                    residue = await db.scalar(
                        select(func.count())
                        .select_from(PlaybackNormalizationAttempt)
                        .where(
                            PlaybackNormalizationAttempt.workspace_id == seed.workspace_id,
                            PlaybackNormalizationAttempt.state.in_(RESIDUE_ATTEMPT_STATES),
                        )
                    )
                    canonical = await db.scalar(
                        select(func.count())
                        .select_from(TrackArtifact)
                        .where(
                            TrackArtifact.workspace_id == seed.workspace_id,
                            TrackArtifact.meeting_id == job.meeting_id,
                            TrackArtifact.track_role == "playback",
                            TrackArtifact.status == "stored",
                            TrackArtifact.normalization_profile_version
                            == CANONICAL_PROFILE_VERSION,
                            TrackArtifact.validated_at.is_not(None),
                        )
                    )
                    return {
                        "job_state": job.state,
                        "trigger_kind": job.trigger_kind,
                        "canonical_count": int(canonical or 0),
                        "attempt_residue": int(residue or 0),
                    }
            await asyncio.sleep(0.5)


SNAPSHOT_SQL = """
SELECT
  EXISTS (SELECT 1 FROM playback_normalization_jobs WHERE workspace_id = :workspace_id) AS visible,
  (SELECT count(*) FROM playback_backfill_runs) AS run_count,
  NOT EXISTS (
    SELECT 1 FROM playback_backfill_runs r
    WHERE r.state IN ('inventory_complete', 'dispatching', 'complete')
      AND r.inventory_completed_at IS NULL
  ) AS completed_has_timestamp,
  NOT EXISTS (
    SELECT 1 FROM playback_normalization_jobs j
    LEFT JOIN playback_backfill_runs r ON r.id = j.backfill_run_id
    WHERE j.trigger_kind = 'legacy_backfill'
      AND j.state IN ('running', 'publishing')
      AND (r.id IS NULL OR r.inventory_completed_at IS NULL
           OR r.state NOT IN ('inventory_complete', 'dispatching', 'complete'))
  ) AS active_legacy_respects_gate,
  NOT EXISTS (
    SELECT 1 FROM playback_backfill_runs r
    WHERE r.evaluated_count != r.preserve_valid_count
      + r.validate_candidate_count + r.normalize_source_count + r.unavailable_source_count
  ) AS counters_reconcile
"""


async def snapshot(run_id: str, sessionmaker: Any = None) -> dict[str, Any]:
    """One READ ONLY / REPEATABLE READ look at the backfill tables; never writes, always rolls back."""
    from sqlalchemy import text

    from twobrain_rec_server.db.tenant_context import MaintenanceTenantContext, apply_tenant_context

    seed = _seed(run_id)
    async with _sessions(sessionmaker) as sessions, sessions() as db:
        # The transaction mode must be set before the first statement of the transaction.
        await db.connection(
            execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
        )
        await apply_tenant_context(
            db,
            MaintenanceTenantContext(
                operation_name="playback_normalization_dispatch",
                actor_id="post_deploy_playback_checks.py",
                reason_category="post_deploy_check",
                feature_area="playback_normalization",
            ),
        )
        await db.execute(text("SET LOCAL statement_timeout = '3s'"))
        row = (await db.execute(text(SNAPSHOT_SQL), {"workspace_id": seed.workspace_id})).one()
        await db.rollback()
        return {
            "visible": bool(row.visible),
            "run_count": int(row.run_count),
            "completed_has_timestamp": bool(row.completed_has_timestamp),
            "active_legacy_respects_gate": bool(row.active_legacy_respects_gate),
            "counters_reconcile": bool(row.counters_reconcile),
        }


def _headers_ok(response: Any, *, length: int | None, partial: bool, total: int) -> bool:
    headers = response.headers
    if not headers.get("content-type", "").startswith("audio/"):
        return False
    if headers.get("accept-ranges") != "bytes":
        return False
    if length is not None and headers.get("content-length") != str(length):
        return False
    return not (partial and headers.get("content-range") != f"bytes 0-{length - 1}/{total}")


def range_checks(run_id: str, api: str, token_file: Path, meeting_id: str) -> dict[str, Any]:
    from uuid import UUID

    import httpx

    try:
        from scripts.smoke_target import read_private_auth_material, validate_origin
    except ModuleNotFoundError:
        from smoke_target import read_private_auth_material, validate_origin

    origin = validate_origin(api)
    token = read_private_auth_material(token_file, expected_run_id=run_id)
    seed = _seed(run_id)
    url = f"{origin}/api/v1/cabinet/meetings/{UUID(meeting_id)}/playback"
    identity = dict(
        seed.headers()
    )  # the anonymous request differs from the real one only by the missing Bearer
    headers = identity | {"Authorization": f"Bearer {token}"}
    limit = 8 * 1024 * 1024

    def fetch(extra: dict[str, str], *, authed: bool = True) -> tuple[Any, int]:
        # follow_redirects=False: credentials must never be forwarded by a redirect.
        with (
            httpx.Client(timeout=5, follow_redirects=False) as client,
            client.stream(
                "GET", url, headers=(headers if authed else identity) | extra
            ) as response,
        ):
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > limit:
                    break
            return response, size

    full, total = fetch({})
    partial, partial_size = fetch({"Range": "bytes=0-63"})
    past_end, _ = fetch({"Range": f"bytes={total + 1000}-"})
    anonymous, _ = fetch({}, authed=False)
    return {
        "full_status": full.status_code,
        "full_headers_ok": full.status_code == 200
        and _headers_ok(full, length=total, partial=False, total=total),
        "partial_status": partial.status_code,
        "partial_headers_ok": partial.status_code == 206
        and partial_size == 64
        and _headers_ok(partial, length=64, partial=True, total=total),
        "past_end_status": past_end.status_code,
        "anonymous_status": anonymous.status_code,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("hold-retry", "snapshot"):
        sub.add_parser(name).add_argument("--run-id", required=True)
    observe_parser = sub.add_parser("observe")
    observe_parser.add_argument("--run-id", required=True)
    observe_parser.add_argument("--wait-seconds", type=float, default=12)
    range_parser = sub.add_parser("range")
    range_parser.add_argument("--run-id", required=True)
    range_parser.add_argument("--api", required=True)
    range_parser.add_argument("--token-file", type=Path, required=True)
    range_parser.add_argument("--meeting-id", required=True)
    report_parser = sub.add_parser("report")
    report_parser.add_argument("--prepare-failed", action="store_true")
    for name in ("held", "observe", "range", "snapshot", "cleanup", "auth-cleanup"):
        report_parser.add_argument(f"--{name}")
    args = parser.parse_args(argv)

    if args.command == "report":
        held = (_load(args.held) or {}).get("held") is True
        verdicts = evaluate_all(
            prepared=not args.prepare_failed,
            held=held,
            observe=_load(args.observe),
            range_facts=_load(args.range),
            snapshot=_load(args.snapshot),
            cleanup=_load(args.cleanup),
            auth_cleanup=_load(args.auth_cleanup),
        )
        print("\n".join(render(verdicts)))
        return 1 if any(result == "fail" for result, _ in verdicts.values()) else 0

    try:
        if args.command == "hold-retry":
            facts = asyncio.run(asyncio.wait_for(hold_retry(args.run_id), 3))
        elif args.command == "observe":
            facts = asyncio.run(
                asyncio.wait_for(observe(args.run_id, args.wait_seconds), args.wait_seconds + 3)
            )
        elif args.command == "snapshot":
            facts = asyncio.run(asyncio.wait_for(snapshot(args.run_id), 4))
        else:
            facts = range_checks(args.run_id, args.api, args.token_file, args.meeting_id)
    except TimeoutError:
        facts = {"error": "timeout"}
    except Exception:  # the type of the error is not printed: it may carry private text
        facts = {"error": "check_error"}
    print(json.dumps(facts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
