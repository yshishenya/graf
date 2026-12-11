#!/usr/bin/env python3
"""Start again the jobs of one workflow run that GitHub never gave a runner (F304).

    scripts/retry_lost_jobs.py --run-id <id> [--repository owner/name]

GitHub sometimes cancels a queued job with "The job was not acquired by Runner
of type hosted even after multiple attempts".  Such a job did not run at all,
so the run says nothing about the code, yet it is red and blocks the merge.
This command reruns the failed jobs of such a run, at most twice per run.

It refuses unless that is the whole story:

- every job that did not pass either is such a lost job (cancelled, no runner,
  no steps, GitHub's own message), or is the summary job of the workflow - the
  job named like the workflow - and started only after a lost job ended, so
  it failed because of it;
- a job that ran and failed, a run cancelled by a person and a run replaced by
  a newer push are never retried.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time

NO_RUNNER = "The job was not acquired by Runner of type hosted even after multiple attempts"
MAX_RUN_ATTEMPTS = 3
PASSED = ("success", "skipped", "neutral")
GH_ATTEMPTS = 3


class Declined(Exception):
    """No retry; the message is a short fixed reason."""


def gh(args: list[str]) -> bytes:
    for attempt in range(1, GH_ATTEMPTS + 1):
        try:
            return subprocess.check_output(["gh", *args], stderr=subprocess.DEVNULL, timeout=60)
        except (subprocess.SubprocessError, OSError):
            if attempt == GH_ATTEMPTS:
                raise Declined("github_unavailable") from None
            time.sleep(2 * attempt)
    raise AssertionError("unreachable")


def lost_jobs(jobs: list[dict], notes, summary: str) -> list[dict]:
    """The lost jobs of an attempt; raises Declined when anything else failed too.

    `summary` is the name of the workflow.  Its summary job carries the same
    name and runs no tests: it only reports the jobs before it.  Any other job
    that did not pass is a real result, whenever it started - rerunning the
    failed jobs would run it again and could hide a test failure.
    """
    bad = [job for job in jobs if job.get("conclusion") not in PASSED]
    if not bad:
        raise Declined("nothing_failed")
    lost, other = [], []
    for job in bad:
        never_ran = (job.get("conclusion") == "cancelled" and not job.get("steps") and not job.get("runner_name"))
        (lost if never_ran and any(NO_RUNNER in message for message in notes(job)) else other).append(job)
    if not lost:
        raise Declined("no_lost_job")
    first_loss = min(str(job.get("completed_at") or "") for job in lost)
    # ISO timestamps in one format compare as text.
    if not first_loss or not summary or any(
            job.get("name") != summary or str(job.get("started_at") or "") < first_loss for job in other):
        raise Declined("real_failure")
    return lost


def decide(repository: str, run_id: int) -> tuple[dict, list[dict]]:
    run = json.loads(gh(["api", f"repos/{repository}/actions/runs/{run_id}"]))
    if run.get("status") != "completed":
        raise Declined("not_completed")
    if run.get("conclusion") not in ("failure", "cancelled"):
        raise Declined("not_failed")
    attempt = run.get("run_attempt")
    if not isinstance(attempt, int) or attempt >= MAX_RUN_ATTEMPTS:
        raise Declined("retry_limit")
    value = json.loads(gh(["api", f"repos/{repository}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"]))
    jobs = [job for job in value.get("jobs", []) if isinstance(job, dict)]

    def notes(job: dict) -> list[str]:
        rows = json.loads(gh(["api", f"repos/{repository}/check-runs/{job.get('id')}/annotations"]))
        return [str(row.get("message", "")) for row in rows if isinstance(row, dict)]

    return run, lost_jobs(jobs, notes, str(run.get("name") or ""))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--explain-only", action="store_true", help="only report the decision")
    args = parser.parse_args()
    try:
        run, lost = decide(args.repository, args.run_id)
        for job in lost:
            print(f"ci_retry_job={job.get('id')} reason=runner_not_acquired")
        if not args.explain_only:
            gh(["run", "rerun", str(args.run_id), "--repo", args.repository, "--failed"])
    except Declined as reason:
        print(f"ci_retry=declined reason={reason} run={args.run_id}")
        return 0
    print(f"ci_retry={'allowed' if args.explain_only else 'started'} reason=runner_not_acquired "
          f"run={args.run_id} attempt={run['run_attempt'] + 1}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
