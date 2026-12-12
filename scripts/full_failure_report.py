"""Classify failed full-check jobs from a safe summary; never rerun anything.

The observer writes a metadata-only summary (job ids, test node ids, error
class names and closed infrastructure signatures). This report turns that
summary into one primary class plus every distinguishable cause per job, and
reports how many primary causes remain unknown. It never stores or prints raw
logs, never calls a mutating GitHub endpoint, and never changes the rerun rules
of `scripts/release_ci_retry.py`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


CLASSES = ("pr_gap", "interaction", "flaky", "infra", "unknown")
AGGREGATE = "aggregate authoritative Full CI"
GATE_STEP = "Require all component jobs to pass"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_ci_retry import INFRA  # noqa: E402  (closed list from F299, never extended here)


def failed_steps(job):
    steps = job.get("steps")
    if not isinstance(steps, list):
        return None
    return [row for row in steps if row.get("conclusion") not in {"success", "skipped"}]


def cause(kind, confidence, evidence, test=None):
    row = {"class": kind, "confidence": confidence, "evidence": evidence}
    if test is not None:
        row["test"] = test
    return row


def classify_job(job, components_failed):
    """Return (kind, causes, notes) for one non-passing job.

    `derived` marks the aggregate job whose only failure is the component gate;
    such a job does not add a unit to the SC-007 denominator.
    """
    steps = failed_steps(job)
    if job.get("name") == AGGREGATE and components_failed > 0 and steps == [
        {"name": GATE_STEP, "conclusion": "failure"}
    ]:
        return "derived", [], ["component_gate"]
    causes, notes = [], []
    signatures = [name for name in job.get("infra_signatures", []) if isinstance(name, str)]
    for name in signatures:
        if name in INFRA:
            causes.append(cause("infra", "confirmed", name))
        else:
            notes.append(f"unlisted_signature:{name}")
    tests = [name for name in job.get("failed_tests", []) if isinstance(name, str)]
    passed_same_sha = set(job.get("same_sha_success_tests", []))
    selection = job.get("pr_selection") if isinstance(job.get("pr_selection"), dict) else {}
    for test in tests:
        if test in passed_same_sha:
            causes.append(cause("flaky", "confirmed", "same_test_passed_same_sha", test))
            continue
        chosen = selection.get(test)
        if chosen == "not_selected":
            causes.append(cause("pr_gap", "confirmed", "changed_path_not_selected", test))
        elif chosen == "selected":
            causes.append(cause("interaction", "confirmed", "selected_on_pr_still_failed", test))
        else:
            # No selection evidence is a missing fact, not a defect guess.
            causes.append(cause("unknown", "unconfirmed", "pr_selection_unconfirmed", test))
    failed_step_count = len([row for row in (steps or []) if row.get("conclusion") == "failure"])
    explained = 1 if (tests or signatures) else 0
    if causes and failed_step_count > explained:
        # A second, independently failed step (for example an always() upload)
        # is not explained by the test or environment evidence.
        causes.append(cause("unknown", "unconfirmed", "additional_failed_step"))
    if not causes:
        reason = "log_unavailable" if not job.get("log_available", True) else "no_evidence"
        causes.append(cause("unknown", "unconfirmed", reason))
    kinds = {row["class"] for row in causes}
    primary = next((name for name in CLASSES if name in kinds), "unknown")
    return primary, causes, notes


def summarize(summary):
    jobs = summary.get("jobs")
    if not isinstance(jobs, list):
        raise ValueError("summary has no job list")
    failed = [job for job in jobs if job.get("conclusion") not in {"success", "skipped"}]
    components_failed = sum(
        1 for job in failed if job.get("name") != AGGREGATE
    )
    rows, derived = [], 0
    for job in failed:
        primary, causes, notes = classify_job(job, components_failed)
        if primary == "derived":
            derived += 1
            continue
        rows.append(
            {
                "job_id": job.get("job_id"),
                "name": job.get("name"),
                "primary_class": primary,
                "causes": causes,
                "notes": notes,
            }
        )
    units = len(rows)
    unknown_units = sum(1 for row in rows if any(c["class"] == "unknown" for c in row["causes"]))
    by_class = {name: sum(1 for row in rows if row["primary_class"] == name) for name in CLASSES}
    evidence = summary.get("evidence") if isinstance(summary.get("evidence"), dict) else {}
    complete = bool(summary.get("complete", True))
    unknown_share = round(unknown_units / units, 3) if units else None
    return {
        "schema_version": 1,
        "source": summary.get("source"),
        "complete": complete,
        "evidence_complete": bool(evidence.get("pr_selection")) and bool(evidence.get("same_sha_success")),
        "sc007_confirmed": bool(
            complete and evidence.get("pr_selection") and evidence.get("same_sha_success")
            and units and unknown_share is not None and unknown_share <= 0.1
        ),
        "units": units,
        "derived_excluded": derived,
        "unknown_units": unknown_units,
        "unknown_share": unknown_share,
        "by_class": by_class,
        "jobs": rows,
    }


ANSI = re.compile(r"\x1b\[[0-9;]*m")
LOG_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T[0-9:.]+Z ?")
TEST_LINE = re.compile(r"^(?:FAILED|ERROR) (\S+::.+?)(?: - |$)")
XCTEST_LINE = re.compile(r"Test Case '-\[([\w.]+) ([\w]+)\]' failed")
ERROR_CLASS = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Failure))\b")


def extract(job_id, name, conclusion, steps, log):
    """Extract only closed facts from a log; unknown lines are ignored."""
    tests, errors, signatures = [], [], []
    if log is None:
        return {
            "job_id": job_id,
            "name": name,
            "conclusion": conclusion,
            "steps": steps,
            "log_available": False,
            "failed_tests": [],
            "error_classes": [],
            "infra_signatures": [],
        }
    for line in ANSI.sub("", log).splitlines():
        line = LOG_TIMESTAMP.sub("", line)
        match = TEST_LINE.match(line.strip())
        if match is not None:
            tests.append(match.group(1))
            tail = line.rsplit(" - ", 1)[-1].strip()
            error = ERROR_CLASS.match(tail)
            if error is not None:
                errors.append(error.group(1))
        elif (match := XCTEST_LINE.search(line)) is not None:
            tests.append(f"{match.group(1)}/{match.group(2)}")
        for code, pattern in INFRA.items():
            if pattern.search(line) and code not in signatures:
                signatures.append(code)
    return {
        "job_id": job_id,
        "name": name,
        "conclusion": conclusion,
        "steps": steps,
        "log_available": True,
        "failed_tests": sorted(set(tests)),
        "error_classes": sorted(set(errors)),
        "infra_signatures": signatures,
    }


def jobs_from_pages(pages, attempt):
    """Accept the real API envelope (`{total_count, jobs}`), never bare rows."""
    jobs = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("jobs"), list):
            raise ValueError("jobs_page_invalid")
        jobs.extend(row for row in page["jobs"] if isinstance(row, dict) and row.get("run_attempt") == attempt)
    return jobs


def gh_json(*args):
    return json.loads(subprocess.check_output(["gh", *args], text=True))


def collect(run_id, attempt, output, selection=None, attempt_history=None):
    repo = gh_json("repo", "view", "--json", "nameWithOwner")["nameWithOwner"]
    run = gh_json("api", f"repos/{repo}/actions/runs/{run_id}")
    jobs = jobs_from_pages(
        gh_json("api", "--paginate", "--slurp", f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"),
        attempt,
    )
    failed = [job for job in jobs if job.get("conclusion") not in {"success", "skipped"}]
    rows = []
    for job in failed:
        steps = [
            {"name": row.get("name"), "conclusion": row.get("conclusion")}
            for row in job.get("steps", [])
        ]
        try:
            raw = subprocess.check_output(
                ["gh", "api", f"repos/{repo}/actions/jobs/{job['id']}/logs"],
                stderr=subprocess.DEVNULL,
            )
            log = raw.decode("utf-8", errors="replace")
        except (subprocess.CalledProcessError, OSError):
            log = None
        row = extract(job["id"], job.get("name"), job.get("conclusion"), steps, log)
        if selection is not None:
            row["pr_selection"] = {test: selection[test] for test in row["failed_tests"] if test in selection}
        if attempt_history is not None:
            row["same_sha_success_tests"] = [
                test for test in row["failed_tests"] if attempt_history.get(test) is True
            ]
        rows.append(row)
    summary = {
        "schema_version": 1,
        "source": {
            "repository": repo,
            "workflow": run.get("name"),
            "run_id": run_id,
            "attempt": attempt,
            "sha": run.get("head_sha"),
            "created_at": run.get("created_at"),
        },
        "complete": len(jobs) > 0,
        "evidence": {
            "pr_selection": selection is not None,
            "same_sha_success": attempt_history is not None,
        },
        "jobs": rows,
    }
    Path(output).write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(f"full_failure_summary={output} jobs={len(rows)}")


def main(argv):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("collect")
    run.add_argument("--run-id", type=int, required=True)
    run.add_argument("--attempt", type=int, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--selection", type=Path, help="test -> selected|not_selected receipt")
    run.add_argument("--attempt-history", type=Path, help="test -> true when it passed on the same SHA")
    report = sub.add_parser("report")
    report.add_argument("--summary", type=Path, required=True)
    report.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "collect":
            selection = json.loads(args.selection.read_text(encoding="utf-8")) if args.selection else None
            history = json.loads(args.attempt_history.read_text(encoding="utf-8")) if args.attempt_history else None
            collect(args.run_id, args.attempt, args.output, selection, history)
            return 0
        summary = json.loads(args.summary.read_text(encoding="utf-8"))
        result = summarize(summary)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f"full_failure_report: cannot read or collect the summary: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"units={result['units']} derived={result['derived_excluded']}"
              f" unknown={result['unknown_units']} unknown_share={result['unknown_share']}"
              f" complete={str(result['complete']).lower()}"
              f" evidence_complete={str(result['evidence_complete']).lower()}"
              f" sc007_confirmed={str(result['sc007_confirmed']).lower()}")
        for row in result["jobs"]:
            causes = ",".join(item["class"] for item in row["causes"])
            print(f"job={row['job_id']} primary={row['primary_class']} causes={causes}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
