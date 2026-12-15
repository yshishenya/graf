"""Read-only release-path report: measurements, never a release decision.

The report consumes a safe metadata snapshot (GitHub export or a synthetic
fixture) plus the driver journal. Missing values are reported as unknown, not
as zero, and a percentile is always shown with its sample size.
"""

from __future__ import annotations

import argparse
from collections import Counter
import datetime
import json
import math
import re
from pathlib import Path
import sys


# Use the driver's vocabulary even when launched with python -I.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_timing as timing  # noqa: E402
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
            queue = minutes(created, started) if linked else None
            work = minutes(started, finished) if linked else None
            if queue is None or work is None:
                unknown["jobs"] += 1
            # A contradictory outcome does not invalidate known wall-clock times.
            if linked and row["status"] == "success" and job.get("conclusion") in ("failure", "cancelled", "timed_out"):
                row["status"] = "unknown"
            jobs.append({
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


def build_report(snapshot, timings):
    path = release_path(snapshot)
    driver = driver_measurements(timings)
    recorded = {inv["version"] for inv in driver["invocations"]}
    versions = {release["tag"].removeprefix("v") for release in path["releases"]}
    driver["missing_versions"] = sorted(versions - recorded)
    driver["missing_journals"] = len(driver["missing_versions"])
    return {
        "schema_version": 1,
        "release_path": path,
        "full_ci": full_runs(snapshot),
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
            lines.append(
                f"attempt={attempt['number']} status={attempt['status']} duration_minutes={display(attempt['duration_minutes'])}"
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
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--timings", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"), object_pairs_hook=timing.unique_fields)
        report = build_report(snapshot, args.timings)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        print("release_metrics: cannot read snapshot or journal", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) if args.json else text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
