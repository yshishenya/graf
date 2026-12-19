"""Authorize at most one --failed rerun. Only a confirmed attempt is a success."""

from __future__ import annotations

import json
import re
import stat
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import NamedTuple

MAX_RERUNS = 2
MAX_FAILED_JOBS = 20
CONFIRM_SECONDS = 120
READ_TIMEOUT = 30
REPO = "repos/{owner}/{repo}"  # expanded by gh in the same repository as `gh run rerun`
RESERVE = "reserve candidate"
AGGREGATE = "aggregate authoritative Full CI"
GATE_STEP = "Require all component jobs to pass"
SHARD = "Ubuntu postgres parallel shard"
SHARD_COUNT = 12
SINGLE_JOBS = (
    RESERVE,
    AGGREGATE,
    "macOS Swift full",
    "Ubuntu static and governance full",
    "Ubuntu postgres strict",
    "Ubuntu postgres performance",
)
EXIT_ONE = "Process completed with exit code 1."
COMPANION = "The operation was canceled."

# FR-002 specifies the primary diagnostic, not the evolving explanatory text after
# it. Match a GitHub message's first sentence, never an arbitrary quoted fragment.
INFRA = {
    "runner_not_acquired": re.compile(
        r"The job was not acquired by Runner of type hosted even after multiple attempts"
    ),
    "runner_shutdown": re.compile(r"The runner has received a shutdown signal"),
    "runner_disconnected": re.compile(
        r"(?:The (?:hosted |self-hosted )?runner(?:: [A-Za-z0-9._ -]+)? )?"
        r"lost communication with the server"
    ),
}


class Unavailable(Exception):
    """A transport error or an invalid/incomplete JSON response. Carries no API output."""


class Declined(Exception):
    """Raised only with a static diagnostic code, never with remote data."""


class Verdict(NamedTuple):
    job_id: int
    role: str
    reason: str


def run_gh(*args, timeout):
    try:
        return subprocess.run(
            ["gh", *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=timeout,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise Unavailable() from None


def decode(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise Unavailable()
        return obj

    try:
        return json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise Unavailable() from None


def get(gh, path, *, pages=False, timeout=READ_TIMEOUT):
    flags = ("--paginate", "--slurp") if pages else ()
    result = decode(gh("api", *flags, path, timeout=timeout))
    if not isinstance(result, list if pages else dict) or (pages and not result):
        raise Unavailable()
    return result


def integer(value, minimum=1):
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def get_run(gh, run_id, sha, *, timeout=READ_TIMEOUT):
    run = get(gh, f"{REPO}/actions/runs/{run_id}", timeout=timeout)
    if (
        not integer(run.get("id"))
        or run["id"] != run_id
        or run.get("head_sha") != sha
        or run.get("path") != ".github/workflows/release-full.yml"
        or run.get("event") != "workflow_dispatch"
    ):
        raise Declined("run_mismatch")
    if (
        not integer(run.get("run_attempt"))
        or not isinstance(run.get("status"), str)
        or "conclusion" not in run
    ):
        raise Unavailable()
    return run


def check_completed_attempt(run, attempt):
    if run["run_attempt"] != attempt:
        raise Declined("attempt_mismatch")
    if run["status"] != "completed":
        raise Declined("run_not_completed")


def check_failed_run(run, attempt):
    check_completed_attempt(run, attempt)
    if run["conclusion"] != "failure":  # includes manual cancel and timeout
        raise Declined("run_not_failed")


def get_jobs(gh, run_id, attempt, sha):
    path = f"{REPO}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"
    jobs = []
    seen = set()
    total = None
    for page in get(gh, path, pages=True):
        if (
            not isinstance(page, dict)
            or not integer(page.get("total_count"))
            or not isinstance(page.get("jobs"), list)
            or not 0 < len(page["jobs"]) <= 100
        ):
            raise Unavailable()
        if total is not None and total != page["total_count"]:
            raise Unavailable()
        total = page["total_count"]
        for j in page["jobs"]:
            if (
                not isinstance(j, dict)
                or not integer(j.get("id"))
                or j["id"] in seen
                or not integer(j.get("run_id"))
                or j["run_id"] != run_id
                or not integer(j.get("run_attempt"))
                or j["run_attempt"] != attempt
                or j.get("head_sha") != sha
                or not isinstance(j.get("name"), str)
            ):
                raise Unavailable()
            jobs.append(j)
            seen.add(j["id"])
    if len(jobs) != total:
        raise Unavailable()
    return jobs


def get_notes(gh, ident, sha):
    path = f"{REPO}/check-runs/{ident}"
    check = get(gh, path)
    if (
        not integer(check.get("id"))
        or check["id"] != ident
        or check.get("head_sha") != sha
        or not isinstance(check.get("output"), dict)
        or not integer(check["output"].get("annotations_count"), 0)
    ):
        raise Unavailable()
    count = check["output"]["annotations_count"]
    notes = []
    for page in get(gh, f"{path}/annotations?per_page=100", pages=True):
        if not isinstance(page, list) or len(page) > 100 or (count and not page):
            raise Unavailable()
        notes.extend(page)
    if len(notes) != count:
        raise Unavailable()
    return notes


def step_results(job):
    steps = job.get("steps")
    if not isinstance(steps, list):
        return None
    results = []
    for s in steps:
        if (
            not isinstance(s, dict)
            or not isinstance(s.get("name"), str)
            or s.get("status") != "completed"
            or s.get("conclusion") not in ("success", "skipped", "cancelled", "failure")
        ):
            return None
        results.append((s["name"], s["conclusion"]))
    return results


def passed(job):
    steps = step_results(job)
    return (
        job.get("status") == "completed"
        and job.get("conclusion") == "success"
        and steps is not None
        and all(result in ("success", "skipped") for _, result in steps)
    )


def classify_job(job, notes):
    """Pure verdict for one non-passing job. An empty page is not an unreadable page."""
    ident = job["id"]

    def unknown(reason):
        return Verdict(ident, "unexplained", reason)

    steps = step_results(job)
    if job.get("status") != "completed" or steps is None:
        return unknown("job_incomplete")
    if job["name"] == RESERVE:
        return unknown("reservation_failed")
    if job.get("conclusion") not in ("failure", "cancelled"):
        return unknown("job_outcome")
    if notes is None:
        return unknown("data_unavailable")
    failures = []
    for n in notes:
        if (
            not isinstance(n, dict)
            or not isinstance(n.get("message"), str)
            or not isinstance(n.get("annotation_level"), str)
        ):
            return unknown("data_unavailable")
        if n["annotation_level"] == "failure":
            if not isinstance(n.get("path"), str):
                return unknown("data_unavailable")
            if n["path"] != ".github":
                return unknown("unknown_annotation")  # a source-file diagnostic, not a runner message
            failures.append(n["message"])
        elif n["annotation_level"] not in ("notice", "warning"):
            return unknown("unknown_level")
    nonpassing = [(name, result) for name, result in steps if result not in ("success", "skipped")]
    if (
        job["name"] == AGGREGATE
        and job["conclusion"] == "failure"
        and nonpassing == [(GATE_STEP, "failure")]
        and failures == [EXIT_ONE]
    ):
        return Verdict(ident, "derived", "component_gate")
    # An unacquired/lost aggregate runner is a primary cause in its own right;
    # a failed evidence or test step in *any* job cannot be explained that way.
    if any(result == "failure" for _, result in nonpassing):
        return unknown("failed_step")
    causes = []
    for message in failures:
        if message == COMPANION:
            continue
        first, _, detail = message.partition(". ")
        if (
            "\n" in message
            or "\r" in message
            or any(
                marker in detail
                for marker in (
                    "Process completed with exit code",
                    "The run was canceled by",
                    "The job has exceeded the maximum execution time",
                    "No files were found",
                )
            )
        ):
            return unknown("unknown_annotation")
        code = next((code for code, pat in INFRA.items() if pat.fullmatch(first.removesuffix("."))), None)
        if code is None:
            return unknown("unknown_annotation")
        causes.append(code)
    if not causes:
        return unknown("no_infrastructure")
    if "runner_not_acquired" in causes and steps:  # an unacquired runner did not execute tests
        return unknown("inconsistent_steps")
    return Verdict(ident, "infrastructure", causes[0])


def classify(jobs, annotations):
    """Pure attempt decision: prove completeness *and* explain every non-passing job."""
    failed = [j for j in jobs if not passed(j)]
    if len(failed) > MAX_FAILED_JOBS:
        return [Verdict(j["id"], "unexplained", "too_many_jobs") for j in failed], "too_many_jobs"
    verdicts = [classify_job(j, annotations.get(j["id"])) for j in failed]
    names = Counter(j["name"] for j in jobs)
    singles = Counter(SINGLE_JOBS)
    # Some displays disambiguate the matrix names; either way require all twelve
    # distinct job IDs. Never count twelve copies of an indexed shard as twelve shards.
    if names not in (
        singles + Counter({SHARD: SHARD_COUNT}),
        singles + Counter(f"{SHARD} ({i})" for i in range(SHARD_COUNT)),
    ):
        return verdicts, "incomplete_job_set"
    if any(v.reason == "data_unavailable" for v in verdicts):
        return verdicts, "data_unavailable"
    if any(v.role == "unexplained" for v in verdicts):
        return verdicts, "unexplained_job"
    if not any(v.role == "infrastructure" for v in verdicts):
        return verdicts, "no_infrastructure"
    return verdicts, None


def verify_reservation(gh, run_id, candidate, sha):
    key = candidate.replace(":", "-")  # same normalization as release-full.yml
    try:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gh(
                "run",
                "download",
                str(run_id),
                "--name",
                f"graf-full-lock-{key}",
                "--dir",
                directory,
                timeout=READ_TIMEOUT,
            )
            path = root / "graf-candidate-reservation.json"
            files = list(root.iterdir())
            if not files:
                raise Declined("reservation_missing")
            if files != [path] or not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size > 16384:
                raise Declined("reservation_invalid")
            try:
                value = decode(path.read_bytes())
            except Unavailable:
                raise Declined("reservation_invalid") from None
            expected = {
                "status": "reserved",
                "candidate_id": candidate,
                "requested_sha": sha,
                "run_id": str(run_id),
            }
            if not isinstance(value, dict) or any(value.get(k) != v for k, v in expected.items()):
                raise Declined("reservation_mismatch")
    except (Unavailable, OSError):
        raise Declined("reservation_unavailable") from None


def confirm(gh, run_id, sha, attempt, ambiguous, clock, sleep):
    deadline = clock() + CONFIRM_SECONDS
    while clock() < deadline:
        remaining = deadline - clock()
        if remaining <= 0:
            break
        run = get_run(gh, run_id, sha, timeout=min(READ_TIMEOUT, remaining))
        if clock() > deadline:
            break
        if run["run_attempt"] == attempt + 1:
            # May have already completed by the time we read it. The caller must
            # still watch this exact run --exit-status before fetching evidence.
            if (
                run["status"] in ("queued", "pending", "waiting", "requested", "in_progress")
                and run["conclusion"] is None
            ) or (
                run["status"] == "completed"
                and run["conclusion"] in ("success", "failure", "cancelled", "timed_out")
            ):
                return
            raise Declined("attempt_unconfirmed")
        check_failed_run(run, attempt)
        if ambiguous:  # request failed: reconcile once; never resend the mutation
            raise Declined("attempt_unconfirmed")
        sleep(min(5, max(0, deadline - clock())))
    raise Declined("attempt_timeout")


def main(args, *, gh=run_gh, clock=time.monotonic, sleep=time.sleep):
    exhausted = False
    try:
        explain_only = args[:1] == ["--explain-only"]
        if explain_only:
            args = args[1:]
        if (
            len(args) != 4
            or not re.fullmatch(r"[1-9][0-9]{0,19}", args[0])
            or not re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", args[1])
            or not re.fullmatch(r"[0-9a-f]{40}", args[2])
            or not re.fullmatch(r"[0-9]", args[3])
        ):
            raise Declined("invalid_input")
        run_id, candidate, sha, used = int(args[0]), args[1], args[2], int(args[3])
        attempt = used + 1
        exhausted = used >= MAX_RERUNS
        if used > MAX_RERUNS:
            raise Declined("rerun_limit")
        run = get_run(gh, run_id, sha)
        check_completed_attempt(run, attempt)
        jobs = get_jobs(gh, run_id, attempt, sha)
        failed = [j for j in jobs if not passed(j)]
        annotations = {}
        if len(failed) <= MAX_FAILED_JOBS:
            for job in failed:
                try:
                    annotations[job["id"]] = get_notes(gh, job["id"], sha)
                except Unavailable:
                    annotations[job["id"]] = None
        verdicts, refusal = classify(jobs, annotations)
        for ident, role, reason in verdicts:
            print(f"release_ci_job={ident} role={role} reason={reason}")
        check_failed_run(run, attempt)  # report the jobs, but never retry a cancelled run
        if exhausted:
            raise Declined("rerun_limit")
        if refusal:
            raise Declined(refusal)
        if explain_only:
            raise Declined("explain_only")
        verify_reservation(gh, run_id, candidate, sha)
        check_failed_run(get_run(gh, run_id, sha), attempt)  # don't rerun a stale snapshot
        ambiguous = False
        try:
            gh("run", "rerun", str(run_id), "--failed", timeout=READ_TIMEOUT)
        except Unavailable:
            ambiguous = True
        confirm(gh, run_id, sha, attempt, ambiguous, clock, sleep)
        reason = next(v.reason for v in verdicts if v.role == "infrastructure")
        print(f"release_ci_rerun=started reason={reason}")
        return 0
    except (Declined, Unavailable) as exc:
        code = str(exc) if isinstance(exc, Declined) else "data_unavailable"
        if exhausted:  # an observation failure cannot restore the spent budget
            code = "rerun_limit"
        print(f"release_ci_rerun=declined reason={code}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
