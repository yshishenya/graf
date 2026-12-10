"""Read-only release-path report: measurements, never a release decision.

The report consumes a safe metadata snapshot (GitHub export or a synthetic
fixture) plus the driver journal. Missing values are reported as unknown, not
as zero, and a percentile is always shown with its sample size.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
from pathlib import Path
import sys


def parse_time(value):
    """Parse an ISO-8601 UTC stamp; return None when it is absent or invalid."""
    if not isinstance(value, str) or not value.endswith("Z"):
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
    result, pending, unknown = [], [], 0
    for row in snapshot.get("commits", []):
        if parse_time(row.get("committed_at")) is None:
            unknown += 1
    previous_end = None
    released = set()
    leads = []
    for release in releases:
        published = parse_time(release["published_at"])
        included = release.get("included_commits")
        source = next(
            (row for row in commits if row.get("sha") == release.get("source_sha")),
            None,
        )
        if isinstance(included, list):
            membership = "explicit"
            members = [
                row for row in commits
                if row.get("sha") in set(included) and row.get("sha") not in released
            ]
            # An explicit list is authoritative: commits it excludes stay
            # pending even when they are older than the publication time.
            end = previous_end
        elif source is not None and parse_time(source.get("committed_at")) is not None:
            # Membership comes from the released revision, not from when GitHub
            # published the release: a later merge cannot join a frozen source.
            membership = "source_sha"
            end = parse_time(source["committed_at"])
            members = [
                row for row in commits
                if (previous_end is None or parse_time(row["committed_at"]) > previous_end)
                and parse_time(row["committed_at"]) <= end
                and row.get("sha") not in released
            ]
        else:
            membership = "time_fallback"
            end = published
            members = [
                row for row in commits
                if (previous_end is None or parse_time(row["committed_at"]) > previous_end)
                and parse_time(row["committed_at"]) <= end
                and row.get("sha") not in released
            ]
        changes = []
        for commit in members:
            when = parse_time(commit["committed_at"])
            item = entry(commit)
            item.update(hours=hours(when, published), status="released")
            changes.append(item)
            leads.append(item["hours"])
            released.add(commit.get("sha"))
        result.append(
            {
                "tag": release.get("tag"),
                "published_at": release.get("published_at"),
                "runtime_verified_at": release.get("runtime_verified_at"),
                "membership": membership,
                "changes": changes,
                "lead_hours": percentile([item["hours"] for item in changes], 0.95),
                "runtime_verified": parse_time(release.get("runtime_verified_at")) is not None,
            }
        )
        previous_end = end
    if observed is not None:
        for commit in commits:
            if commit.get("sha") in released:
                continue
            when = parse_time(commit["committed_at"])
            if previous_end is not None and when <= previous_end:
                continue
            item = entry(commit)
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
        "observed_at": snapshot.get("observed_at"),
    }


def full_runs(snapshot):
    runs, unknown = [], {"attempts": 0, "jobs": 0}
    for run in snapshot.get("full_runs", []):
        attempts = sorted(run.get("attempts", []), key=lambda row: row.get("number", 0))
        rows = []
        for attempt in attempts:
            start, finish = parse_time(attempt.get("created_at")), parse_time(attempt.get("finished_at"))
            rows.append(
                {
                    "number": attempt.get("number"),
                    "status": attempt.get("status"),
                    "duration_minutes": round((finish - start).total_seconds() / 60, 1)
                    if start and finish
                    else None,
                }
            )
            unknown["attempts"] += 0 if start and finish else 1
        first = parse_time(attempts[0].get("created_at")) if attempts else None
        last = parse_time(attempts[-1].get("finished_at")) if attempts else None
        jobs = []
        for job in run.get("jobs", []):
            created, started = parse_time(job.get("created_at")), parse_time(job.get("started_at"))
            finished = parse_time(job.get("completed_at"))
            if not (created and started and finished):
                unknown["jobs"] += 1
            jobs.append(
                {
                    "attempt": job.get("attempt"),
                    "name": job.get("name"),
                    "queue_minutes": round((started - created).total_seconds() / 60, 1)
                    if created and started
                    else None,
                    "work_minutes": round((finished - started).total_seconds() / 60, 1)
                    if started and finished
                    else None,
                    "conclusion": job.get("conclusion"),
                }
            )
        runs.append(
            {
                "run_id": run.get("run_id"),
                "sha": run.get("sha"),
                "attempts": rows,
                "total_minutes": round((last - first).total_seconds() / 60, 1) if first and last else None,
                "jobs": jobs,
            }
        )
    return {"runs": runs, "unknown": unknown}


def driver_measurements(directory):
    folder = Path(directory or ".") / ".dev" / "release"
    if not folder.is_dir():
        folder = Path(directory or ".")
    rows, unknown = [], 0
    for path in sorted(folder.glob("release-timing-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for inv in data.get("invocations", []):
            steps = [
                {"name": row["name"], "seconds": row["duration_seconds"], "status": row["status"]}
                for row in inv.get("steps", [])
            ]
            deploy = inv.get("deploy")
            rows.append(
                {
                    "invocation": inv.get("id"),
                    "outcome": inv.get("outcome"),
                    "steps": steps,
                    "image_source": (deploy or {}).get("source"),
                    "deploy_steps": (deploy or {}).get("steps", []),
                }
            )
            unknown += sum(1 for row in steps if row["seconds"] is None)
    return {"invocations": rows, "unknown_steps": unknown}


def ci_reliability(snapshot):
    """First-attempt reliability; a later retry never repairs the first outcome."""
    firsts, unknown_cancels, manual = [], 0, 0
    for run in snapshot.get("full_runs", []):
        attempts = sorted(run.get("attempts", []), key=lambda row: row.get("number", 0))
        if not attempts:
            continue
        first = attempts[0]
        status = first.get("status")
        if status == "success":
            firsts.append(True)
        elif status in {"failure", "timed_out"}:
            firsts.append(False)
        elif status == "cancelled":
            if first.get("manual_cancel") is True:
                manual += 1
            else:
                unknown_cancels += 1
                firsts.append(False)
        else:
            unknown_cancels += 1
            firsts.append(False)
    share = round(sum(firsts) / len(firsts), 3) if firsts else None
    return {
        "first_attempts": len(firsts),
        "first_successes": sum(firsts),
        "first_attempt_share": share,
        "manual_cancels_excluded": manual,
        "unknown_cancels_counted_as_miss": unknown_cancels,
        "confirmed": share is not None and len(firsts) >= 20,
    }


def build_report(snapshot, timings):
    return {
        "schema_version": 1,
        "release_path": release_path(snapshot),
        "full_ci": full_runs(snapshot),
        "ci_reliability": ci_reliability(snapshot),
        "driver": driver_measurements(timings),
    }


def text(report):
    path = report["release_path"]
    lines = [
        f"observed_at={path['observed_at']}",
        f"lead_hours_p95={path['lead_hours']['value']} n={path['lead_hours']['n']}"
        f" provisional={str(path['lead_hours']['provisional']).lower()}",
        f"release_interval_p50_hours={path['release_intervals_hours']['value']}"
        f" n={path['release_intervals_hours']['n']}",
    ]
    for release in path["releases"]:
        lines.append(
            f"release={release['tag']} changes={len(release['changes'])} runtime_verified={release['runtime_verified']}"
        )
    for item in path["pending"]:
        lines.append(f"pending_sha={item['sha']} age_hours={item['hours']}")
    for run in report["full_ci"]["runs"]:
        total = "нет данных" if run["total_minutes"] is None else run["total_minutes"]
        lines.append(f"full_run={run['run_id']} attempts={len(run['attempts'])} total_minutes={total}")
        for job in run["jobs"]:
            queue = "нет данных" if job["queue_minutes"] is None else job["queue_minutes"]
            lines.append(f"job={job['name']} attempt={job['attempt']} queue_minutes={queue}")
    for inv in report["driver"]["invocations"]:
        for step in inv["steps"]:
            lines.append(f"driver_step={step['name']} seconds={step['seconds']} status={step['status']}")
        for step in inv["deploy_steps"]:
            lines.append(f"deploy_step={step['name']} seconds={step['seconds']}")
    reliability = report["ci_reliability"]
    lines.append(
        f"first_attempts={reliability['first_attempts']}"
        f" share={reliability['first_attempt_share']}"
        f" confirmed={str(reliability['confirmed']).lower()}"
    )
    lines.append(f"unknowns={json.dumps(report['full_ci']['unknown'], sort_keys=True)}")
    return "\n".join(lines)


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--timings", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
        report = build_report(snapshot, args.timings)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"release_metrics: cannot read snapshot or journal: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) if args.json else text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
