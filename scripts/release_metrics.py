"""Read-only release-path report: measurements, never a release decision.

The report consumes a safe metadata snapshot (GitHub export or a synthetic
fixture) plus the driver journal. Missing values are reported as unknown, not
as zero, and a percentile is always shown with its sample size.
"""

from __future__ import annotations

import argparse
from collections import Counter
import datetime
import hashlib
import io
import json
import math
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile
import zlib


# Use the driver's vocabulary even when launched with python -I.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_timing as timing  # noqa: E402
import full_failure_report as failures  # noqa: E402
from release_timing import natural, require  # noqa: E402
from release_ci_retry import SHARD, SINGLE_JOBS  # noqa: E402

JOBS = {*SINGLE_JOBS, SHARD} | {f"{SHARD} ({i})" for i in range(8)}
OUTCOMES = {
    "success", "failure", "cancelled", "timed_out", "skipped", "neutral", "action_required",
    "stale", "startup_failure", "in_progress", "queued", "waiting", "pending", "requested", "completed",
}


def parse_time(value):
    """Parse an ISO-8601 UTC stamp; return None when it is absent or invalid."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", value):
        return None
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def hours(start, finish):
    return round((finish - start).total_seconds() / 3600, 2)


def percentile(values, q):
    """Nearest-rank percentile with an explicit sample size."""
    ordered = sorted(value for value in values if value is not None)
    n = len(ordered)
    if n == 0:
        return {"value": None, "n": 0, "provisional": True}
    rank = max(0, math.ceil(q * n) - 1)
    return {"value": ordered[rank], "n": n, "provisional": n < 20}


def entry(row):
    return {
        "sha": row.get("sha"),
        "committed_at": row.get("committed_at"),
        "hours": None,
        "status": "unknown",
    }


def release_path(snapshot):
    commits = sorted(
        (row for row in snapshot.get("commits", []) if parse_time(row.get("committed_at"))),
        key=lambda row: parse_time(row["committed_at"]),
    )
    releases = sorted(
        (row for row in snapshot.get("releases", []) if parse_time(row.get("published_at"))),
        key=lambda row: parse_time(row["published_at"]),
    )
    observed = parse_time(snapshot.get("observed_at"))
    require(len({release["tag"] for release in releases}) == len(releases))
    result, pending = [], []
    unknown = len(snapshot.get("commits", [])) - len(commits)
    for commit in commits:
        require(re.fullmatch(r"[0-9a-f]{40}", commit["sha"]))
    require(len({commit["sha"] for commit in commits}) == len(commits))
    uncertain = set()
    released = set()
    leads = []
    for release in releases:
        require(re.fullmatch(r"v?[0-9]+(?:\.[0-9]+)*", release["tag"]))
        published = parse_time(release["published_at"])
        included = release.get("included_commits")
        source = next(
            (row for row in commits if row.get("sha") and row["sha"] == release.get("source_sha")),
            None,
        )
        if isinstance(included, list):
            # Explicit membership overrides the time ordering of commits.
            membership = "explicit"
            included = set(included)
            members = [
                row for row in commits
                if row.get("sha") in included and row.get("sha") not in released
            ]
        elif source is not None:
            # Earlier timestamps alone cannot prove ancestry of the frozen source.
            membership = "source_sha"
            end = parse_time(source["committed_at"])
            members = [] if source["sha"] in released else [source]
            uncertain.update(
                row["sha"] for row in commits
                if row != source and parse_time(row["committed_at"]) <= end
            )
        else:
            membership = "unknown"
            uncertain.update(row["sha"] for row in commits if parse_time(row["committed_at"]) <= published)
            members = []
        changes = []
        for commit in members:
            when = parse_time(commit["committed_at"])
            item = entry(commit)
            lead = hours(when, published) if when <= published and commit["sha"] not in uncertain else None
            if lead is None:
                unknown += 1
            item.update(hours=lead, status="released" if lead is not None else "unknown")
            changes.append(item)
            leads.append(item["hours"])
            released.add(commit.get("sha"))
        runtime = release.get("runtime_verified_at")
        result.append(
            {
                "tag": release.get("tag"),
                "published_at": release.get("published_at"),
                "runtime_verified_at": runtime if parse_time(runtime) else None,
                "membership": membership,
                "changes": changes,
                "lead_hours": percentile([item["hours"] for item in changes], 0.95),
                "runtime_verified": parse_time(runtime) is not None,
            }
        )
    for commit in commits:
        if commit["sha"] in released:
            continue
        when = parse_time(commit["committed_at"])
        item = entry(commit)
        if commit["sha"] in uncertain or observed is None or when > observed:
            unknown += 1
        else:
            item.update(hours=hours(when, observed), status="pending")
        pending.append(item)
    gaps = []
    for older, newer in zip(releases, releases[1:]):
        gaps.append(hours(parse_time(older["published_at"]), parse_time(newer["published_at"])))
    return {
        "releases": result,
        "pending": pending,
        "release_intervals_hours": {
            **percentile(gaps, 0.5),
            "p95": percentile(gaps, 0.95)["value"],
        },
        "lead_hours": percentile(leads, 0.95),
        "unknown_commits": unknown,
        "unknown_releases": len(snapshot.get("releases", [])) - len(releases),
        "observed_at": snapshot.get("observed_at") if observed else None,
    }


def minutes(start, end):
    if start is None or end is None or end < start:
        return None
    return round((end - start).total_seconds() / 60, 1)


def same_execution(record, run, number):
    # Older exports keep identity only on the parent. Reject conflicting copies.
    return (
        record.get("run_id", run["run_id"]) == run["run_id"]
        and record.get("sha", run["sha"]) == run["sha"]
        and record.get("head_sha", run["sha"]) == run["sha"]
        and record.get("run_attempt", number) == number
    )


def full_runs(snapshot):
    runs, unknown = [], {"attempts": 0, "jobs": 0}
    run_counts = Counter(run.get("run_id") for run in snapshot.get("full_runs", []))
    for run in snapshot.get("full_runs", []):
        require(natural(run["run_id"]) and run["run_id"] > 0 and run_counts[run["run_id"]] == 1)
        require(re.fullmatch(r"[0-9a-f]{40}", run["sha"]))
        require(run.get("workflow", "release-full") == "release-full")
        # Count gaps arithmetically. Never allocate one row per missing number.
        attempts = {}
        incomplete = 0
        for attempt in run.get("attempts", []):
            number = attempt.get("number")
            if not natural(number) or not number:
                incomplete += 1
                continue
            if number in attempts or not same_execution(attempt, run, number):
                attempts[number] = {}
            else:
                attempts[number] = attempt
        latest = run.get("run_attempt", max(attempts, default=1))
        require(natural(latest) and latest >= max(attempts, default=1))
        rows = {}
        first = last = None
        for number, attempt in sorted(attempts.items()):
            start = parse_time(attempt.get("created_at"))
            finish = parse_time(attempt.get("finished_at"))
            duration = minutes(start, finish)
            if duration is None or (last is not None and start < last):
                incomplete += 1
            if number == 1:
                first = start
            last = finish
            rows[number] = {
                "number": number,
                "status": attempt["status"] if attempt.get("status") in OUTCOMES else "unknown",
                "duration_minutes": duration,
            }

        jobs = []
        for job in run.get("jobs", []):
            number = job.get("attempt")
            row = rows.get(number) if natural(number) else None
            linked = row is not None and bool(attempts[number]) and same_execution(job, run, number)
            if natural(number) and same_execution(job, run, number):
                latest = max(latest, number)
            created = parse_time(job.get("created_at"))
            started = parse_time(job.get("started_at"))
            finished = parse_time(job.get("completed_at"))
            # GitHub can stamp started_at even when no runner took the job.
            # Older snapshots omit runner_id and carry only the timestamps.
            if "runner_id" in job and not failures.integer(job["runner_id"]):
                started = None
            queue = minutes(created, started) if linked else None
            work = minutes(started, finished) if linked else None
            # A partial retry can copy a finished job under a new ID.
            if created is not None and finished is not None and finished < created:
                work = None
            if queue is None or work is None:
                unknown["jobs"] += 1
            # A contradictory outcome does not invalidate known wall-clock times.
            if linked and row["status"] == "success" and job.get("conclusion") in ("failure", "cancelled", "timed_out"):
                row["status"] = "unknown"
            ident = job.get("job_id", job.get("id"))
            jobs.append({
                "job_id": ident if linked and failures.integer(ident) and job.get("id", ident) == ident else None,
                "attempt": number if natural(number) else None,
                "name": job["name"] if job.get("name") in JOBS else "unknown",
                "queue_minutes": queue,
                "work_minutes": work,
                "conclusion": job["conclusion"] if linked and job.get("conclusion") in OUTCOMES else "unknown",
            })
        incomplete += latest - len(attempts)
        unknown["attempts"] += incomplete
        runs.append({
            "run_id": run.get("run_id"),
            "sha": run.get("sha"),
            "attempts": list(rows.values()),
            "total_minutes": None if incomplete else minutes(first, last),
            "jobs": jobs,
        })
    return {"runs": runs, "unknown": unknown}


def read_invocation(inv):
    require(re.fullmatch(r"[0-9]+-[0-9]+|[a-zA-Z0-9]", inv["id"]))
    require(isinstance(inv["steps"], list))
    require(inv.get("outcome") in (None, "pass", "stopped", "failed"))
    steps = []
    for row in inv["steps"]:
        require(row["name"] in timing.COMPLETIONS)
        require(row["status"] in ("running", "done", "failed"))
        seconds = row["duration_seconds"]
        require(seconds is None or natural(seconds))
        step = {"name": row["name"], "seconds": seconds, "status": row["status"]}
        if "started_at" in row or "finished_at" in row:
            timing.valid_measurement(row, inv)
            start, end = row["started_at"], row["finished_at"]
            if end is not None and end < start:
                step["seconds"] = None
            step.update(started_at=start, finished_at=end)
        steps.append(step)
    deploy = inv.get("deploy", {})
    require(deploy.get("source") in (None, "build", "cache"))
    require(isinstance(deploy.get("steps", []), list))
    substeps = []
    seen = set()
    for row in deploy.get("steps", []):
        require(set(row) == {"name", "seconds"})
        name, seconds = row["name"], row["seconds"]
        require(name in timing.DEPLOY_STEPS and name not in seen)
        require(natural(seconds) and seconds <= timing.DEPLOY_MAX_SECONDS)
        substeps.append({"name": name, "seconds": seconds})
        seen.add(name)
    deployed = "deploy" in inv or any(step["name"] in ("deploy:execute", "deploy") for step in steps)
    return {
        "invocation": inv["id"],
        "run_id": inv.get("ci", {}).get("run_id"),
        "outcome": inv.get("outcome"),
        "steps": steps,
        "image_source": deploy.get("source"),
        "deploy_steps": substeps,
        "missing_deploy_steps": sorted(timing.DEPLOY_STEPS - seen) if deployed else [],
    }


def driver_measurements(directory):
    folder = Path(directory or ".") / ".dev" / "release"
    if not folder.is_dir():
        folder = Path(directory or ".")
    rows = []
    invalid = 0
    for path in sorted(folder.glob("release-timing-*.json")):
        try:
            version = path.stem.removeprefix("release-timing-")
            require(re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]+", version))
            require(path.is_file() and not path.is_symlink())
            data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=timing.unique_fields)
            require(data.get("version", version) == version)
            require(isinstance(data["invocations"], list) and data["invocations"])
            if any("ci" in inv for inv in data["invocations"]):
                timing.validate_history(data, version)
            invocations = [read_invocation(inv) for inv in data["invocations"]]
            require(len({inv["invocation"] for inv in invocations}) == len(invocations))
            for inv in invocations:
                inv["version"] = version
            rows.extend(invocations)
        except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError):
            invalid += 1
    unknown = sum(step["seconds"] is None for inv in rows for step in inv["steps"])
    return {
        "invocations": rows,
        "unknown_steps": unknown,
        "missing_deploy_steps": sum(len(inv["missing_deploy_steps"]) for inv in rows),
        "invalid_journals": invalid,
    }


PREPARE_STEPS = ("prep", "train", "ci", "decide", "images", "app-attach", "ready")
DEPLOY_STEPS = ("deploy", "publish")


def phase_seconds(invocation):
    """Split the driver journal into preparation and deployment time.

    The ready-candidate promise is only honest if the two halves are reported
    separately: a fast deploy behind a slow preparation must not look fast.
    """
    totals = {"prepare_seconds": None, "deploy_seconds": None, "unknown_phase_seconds": 0}
    # The driver logs both the outer publish interval and its children.
    covered_until = {}
    for step in sorted(invocation["steps"], key=lambda item: item.get("started_at", 0)):
        base = step["name"].split(":", 1)[0]
        target = "prepare_seconds" if base in PREPARE_STEPS else "deploy_seconds" if base in DEPLOY_STEPS else None
        if step["seconds"] is None:
            totals["unknown_phase_seconds"] += 1
        elif target:
            if totals[target] is None:
                totals[target] = 0
            start = step.get("started_at")
            if start is None:
                totals[target] += step["seconds"]
            else:
                end = step["finished_at"]
                covered = max(start, covered_until.get(target, start))
                totals[target] += max(0, end - covered)
                covered_until[target] = max(covered, end)
        else:
            totals["unknown_phase_seconds"] += 1
    return totals


def observer_archive(name):
    repo = "yshishenya/graf"
    api = f"repos/{repo}/actions"
    data = failures.decode(failures.gh_read("api", f"{api}/artifacts?name={name}&per_page=100"))
    rows = data["artifacts"]
    require(isinstance(rows, list) and natural(data["total_count"]))
    if data["total_count"] > 1 or len(rows) > 1:
        return "duplicate", None
    require(data["total_count"] == len(rows))
    if not rows:
        return "missing", None
    artifact = rows[0]
    require(artifact["name"] == name and failures.integer(artifact["id"]))
    expiry = parse_time(artifact["expires_at"])
    require(expiry is not None)
    if artifact["expired"] is True or expiry <= datetime.datetime.now(datetime.timezone.utc):
        return "expired", None
    owner = artifact["workflow_run"]
    require(artifact["expired"] is False and failures.integer(owner["id"]))
    run = failures.decode(failures.gh_read("api", f"{api}/runs/{owner['id']}"))
    require(
        run["id"] == owner["id"] and run["name"] == "full-failure-report"
        and run["path"] == ".github/workflows/full-failure-report.yml"
        and run["event"] in ("workflow_run", "workflow_dispatch")
        and run["status"] == "completed" and run["conclusion"] == "success"
        and run["head_branch"] == owner["head_branch"] == "master"
        and run["head_sha"] == owner["head_sha"] and re.fullmatch("[0-9a-f]{40}", run["head_sha"])
        and run["repository"]["full_name"] == run["head_repository"]["full_name"] == repo
        and run["repository"]["id"] == run["head_repository"]["id"]
        == owner["repository_id"] == owner["head_repository_id"]
    )
    require(0 < artifact["size_in_bytes"] <= 2_000_000)
    raw = failures.gh_read("api", f"{api}/artifacts/{artifact['id']}/zip")
    require(len(raw) == artifact["size_in_bytes"] and artifact["digest"] == "sha256:" + hashlib.sha256(raw).hexdigest())
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entry, = archive.infolist()
        require(entry.filename == "full-failure-summary.json" and entry.file_size <= 2_000_000)
        summary = failures.decode(archive.read(entry))
    return "available", dict(artifact_id=artifact["id"], expires_at=artifact["expires_at"], summary=summary)


def observer_identity(summary):
    result = failures.summarize(summary)
    require(result["complete"] and summary["classification"] == result)
    source = result["source"]
    require(source["repository"] == "yshishenya/graf" and parse_time(source["created_at"]))
    jobs = {}
    for job in summary["jobs"]:
        require(job["job_id"] not in jobs and isinstance(job["log_available"], bool))
        jobs[job["job_id"]] = (job["name"], job["conclusion"])
    return source, jobs


def observer_action(summary):
    # A retried parent can select earlier attempts again, after their logs expire.
    source, jobs = observer_identity(summary)
    status, record = observer_archive(f"graf-full-failure-summary-{source['run_id']}-{source['attempt']}")
    if status == "missing":
        return "publish"
    require(status == "available" and observer_identity(record["summary"]) == (source, jobs))
    return "preserve"


def diagnostic(run, attempt, folder, fetch):
    number = attempt["number"]
    jobs = [job for job in run["jobs"] if job["attempt"] == number]
    failed = [job for job in jobs if job["conclusion"] not in ("success", "skipped")]
    ids = {job["job_id"] for job in failed}
    known = len(ids) if failed and None not in ids else None
    fallback = dict(units=known, unknown_units=known, logs_available=None, sc007_confirmed=False)
    if attempt["status"] in ("in_progress", "queued", "waiting", "pending", "requested"):
        return dict(fallback, status="pending")
    name = f"graf-full-failure-summary-{run['run_id']}-{number}"
    path = folder / f"{name}.json"
    try:
        require(not folder.parent.is_symlink() and not folder.is_symlink())
        if fetch:
            status, record = observer_archive(name)
            if record is None:
                return dict(fallback, status=status)
        else:
            if not path.exists():
                return dict(fallback, status="missing")
            require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 2_000_000)
            record = failures.decode(path.read_bytes())
            status = "cached"
        require(failures.integer(record["artifact_id"]))
        if parse_time(record["expires_at"]) <= datetime.datetime.now(datetime.timezone.utc):
            return dict(fallback, status="expired")
        summary = record["summary"]
        source = summary["source"]
        require(source["repository"] == "yshishenya/graf" and source["sha"] == run["sha"]
                and source["run_id"] == run["run_id"] and source["attempt"] == number
                and parse_time(source["created_at"]))
        result = failures.summarize(summary)
        observed = {job["job_id"]: job for job in summary["jobs"]}
        if (not result["complete"] or attempt["status"] == "unknown" or not jobs
                or len({job["job_id"] for job in jobs}) != len(jobs)
                or any(job["job_id"] is None or job["conclusion"] == "unknown" for job in jobs)
                or len(observed) != len(summary["jobs"]) or ids != set(observed)
                or any(not isinstance(job.get("log_available"), bool) for job in observed.values())
                or (attempt["status"] == "success" and observed)
                or (attempt["status"] == "failure" and not observed)
                or any(observed[job["job_id"]]["name"] != job["name"]
                       or observed[job["job_id"]]["conclusion"] != job["conclusion"] for job in failed)):
            return dict(fallback, status="incomplete")
        if "classification" not in summary:
            return dict(result, status="incomplete", sc007_confirmed=False)
        require(summary["classification"] == result)
        if fetch:
            # Cache only closed fields. Recompute the classification on every read.
            safe = failures.safe_summary(summary)
            require(safe["classification"] == result)
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                staged = Path(tmp) / path.name
                staged.write_text(json.dumps(dict(record, summary=safe)), encoding="utf-8")
                os.replace(staged, path)
        return dict(result, status=status, artifact_id=record["artifact_id"],
                    sc007_confirmed=fetch and result["sc007_confirmed"])
    except (OSError, subprocess.SubprocessError, failures.Unavailable):
        return dict(fallback, status="unavailable")
    except (AttributeError, KeyError, TypeError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error):
        return dict(fallback, status="invalid")


def build_report(snapshot, timings, *, fetch_failures=False):
    path = release_path(snapshot)
    driver = driver_measurements(timings)
    recorded = {inv["version"] for inv in driver["invocations"]}
    versions = {release["tag"].removeprefix("v") for release in path["releases"]}
    driver["missing_versions"] = sorted(versions - recorded)
    driver["missing_journals"] = len(driver["missing_versions"])
    full = full_runs(snapshot)
    folder = Path(timings or ".") / ".dev" / "full-failure"
    complete = bool(full["runs"]) and not full["unknown"]["attempts"]
    for run in full["runs"]:
        for attempt in run["attempts"]:
            detail = diagnostic(run, attempt, folder, fetch_failures)
            attempt["diagnostic"] = detail
            if detail["status"] != "available":
                complete = False
    full["diagnostics_complete"] = complete
    return {
        "schema_version": 1,
        "release_path": path,
        "full_ci": full,
        "driver": driver,
    }


def display(value):
    return "нет данных" if value is None else value


def text(report):
    path = report["release_path"]
    lines = [
        f"observed_at={display(path['observed_at'])}",
        f"lead_hours_p95={display(path['lead_hours']['value'])} n={path['lead_hours']['n']}"
        f" provisional={str(path['lead_hours']['provisional']).lower()}",
        f"release_interval_p50_hours={display(path['release_intervals_hours']['value'])}"
        f" p95={display(path['release_intervals_hours']['p95'])} n={path['release_intervals_hours']['n']}"
        f" provisional={str(path['release_intervals_hours']['provisional']).lower()}",
    ]
    for release in path["releases"]:
        lines.append(
            f"release={release['tag']} changes={len(release['changes'])} runtime_verified={release['runtime_verified']}"
            f" membership={release['membership']}"
        )
        for change in release["changes"]:
            lines.append(f"change_sha={change['sha']} lead_hours={display(change['hours'])} status={change['status']}")
    lines.append(f"unknown_commits={path['unknown_commits']} unknown_releases={path['unknown_releases']}")
    for item in path["pending"]:
        lines.append(f"{item['status']}_sha={item['sha']} age_hours={display(item['hours'])}")
    for run in report["full_ci"]["runs"]:
        total = "нет данных" if run["total_minutes"] is None else run["total_minutes"]
        lines.append(f"full_run={run['run_id']} sha={run['sha']} attempts={len(run['attempts'])} total_minutes={total}")
        for attempt in run["attempts"]:
            detail = attempt["diagnostic"]
            lines.append(
                f"attempt={attempt['number']} status={attempt['status']} duration_minutes={display(attempt['duration_minutes'])}"
                f" diagnostic={detail['status']} units={display(detail['units'])}"
                f" unknown={display(detail['unknown_units'])} logs={display(detail['logs_available'])}"
            )
        for job in run["jobs"]:
            queue = "нет данных" if job["queue_minutes"] is None else job["queue_minutes"]
            lines.append(
                f"job={job['name']} attempt={display(job['attempt'])} queue_minutes={queue}"
                f" work_minutes={display(job['work_minutes'])} conclusion={display(job['conclusion'])}"
            )
    driver = report["driver"]
    lines.append(
        f"invalid_journals={driver['invalid_journals']} missing_journals={driver['missing_journals']}"
        f" unknown_steps={driver['unknown_steps']} missing_deploy_steps={driver['missing_deploy_steps']}"
    )
    for version in driver["missing_versions"]:
        lines.append(f"version={version} journal=нет данных")
    for inv in driver["invocations"]:
        lines.append(
            f"version={inv['version']} run_id={display(inv['run_id'])}"
            f" image_source={display(inv['image_source'])} outcome={display(inv['outcome'])}"
        )
        phases = phase_seconds(inv)
        lines.append(
            f"driver_phase invocation={inv['invocation']} prepare_seconds={display(phases['prepare_seconds'])}"
            f" deploy_seconds={display(phases['deploy_seconds'])} unknown={phases['unknown_phase_seconds']}"
        )
        for step in inv["steps"]:
            lines.append(f"driver_step={step['name']} seconds={display(step['seconds'])} status={step['status']}")
        for step in inv["deploy_steps"]:
            lines.append(f"deploy_step={step['name']} seconds={display(step['seconds'])}")
        for name in inv["missing_deploy_steps"]:
            lines.append(f"deploy_step={name} seconds=нет данных")
    lines.append(f"unknowns={json.dumps(report['full_ci']['unknown'], sort_keys=True)}")
    return "\n".join(lines)


def main(argv):
    parser = argparse.ArgumentParser()
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--snapshot", type=Path)
    inputs.add_argument("--check-observer", type=Path, help="check for an existing Full summary before upload")
    parser.add_argument("--timings", default=".")
    parser.add_argument("--fetch-failures", action="store_true", help="refresh observer artifacts from GitHub")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.check_observer:
        try:
            action = observer_action(failures.decode(args.check_observer.read_bytes()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, EOFError,
                subprocess.SubprocessError, failures.Unavailable, zipfile.BadZipFile, zlib.error):
            print("release_metrics: cannot verify observer archive", file=sys.stderr)
            return 1
        print(f"archive={action}")
        return 0
    try:
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"), object_pairs_hook=timing.unique_fields)
        report = build_report(snapshot, args.timings, fetch_failures=args.fetch_failures)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        print("release_metrics: cannot read snapshot or journal", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) if args.json else text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
