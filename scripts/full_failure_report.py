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
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import zipfile
import zlib


CLASSES = ("pr_gap", "interaction", "flaky", "infra", "unknown")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_sha_proof as proof  # noqa: E402
from release_ci_retry import (  # noqa: E402
    AGGREGATE, GATE_STEP, INFRA, SHARD, SINGLE_JOBS, Unavailable, decode, get_jobs, get_notes, integer,
    classify_job as platform_verdict,
)


def job_name(name):
    if name in SINGLE_JOBS or name == SHARD or re.fullmatch(r"(?:Ubuntu postgres parallel )?shard \([0-7]\)", name or ""):
        return name
    return "unknown"


def safe_test(value, *, stored=False):
    # A parameterized node must remain comparable without exporting its values.
    if stored and re.fullmatch("sha256:[0-9a-f]{64}", value):
        return value
    base, bracket, rest = value.partition("[")
    if not re.fullmatch(r"(?:[\w-]+/)*[\w-]+\.py(?:::\w+)+|[\w.]+/test\w+", base):
        return "sha256:" + hashlib.sha256(value.encode()).hexdigest()
    if not bracket or (stored and re.fullmatch(r"sha256:[0-9a-f]{64}\]", rest)):
        return value
    if not rest.endswith("]"):
        return "sha256:" + hashlib.sha256(value.encode()).hexdigest()
    return base + "[sha256:" + hashlib.sha256(rest[:-1].encode()).hexdigest() + "]"


def utc(value):
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value):
        try:
            return datetime.fromisoformat(value[:-1])
        except ValueError:
            pass
    return None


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


def matches_failure(record, test, source, job_id):
    return (
        isinstance(record, dict) and record.get("test") == test
        and record.get("job_id") == job_id and integer(record["job_id"])
        and record.get("sha") == source["sha"] and record.get("run_id") == source["run_id"]
        and record.get("attempt") == source["attempt"]
        and integer(record["run_id"]) and integer(record["attempt"])
        and re.fullmatch("[0-9a-f]{64}", record.get("inputs", ""))
    )


def comparable_retry(pair, test, source, job_id):
    if not isinstance(pair, dict):
        return False
    failed, passed = pair.get("failure"), pair.get("success")
    if not (
        matches_failure(failed, test, source, job_id) and isinstance(passed, dict)
        and failed.get("result") == "failed" and passed.get("result") == "passed"
        and failed.get("executed") is True and passed.get("executed") is True
        and re.fullmatch("[0-9a-f]{64}", failed.get("environment", ""))
        and all(passed.get(key) == failed[key] for key in ("test", "sha", "environment", "inputs"))
        and integer(passed.get("job_id")) and passed["job_id"] != job_id
        and integer(passed.get("run_id")) and integer(passed.get("attempt"))
    ):
        return False
    first, last = utc(failed.get("completed_at")), utc(passed.get("completed_at"))
    if passed["run_id"] != source["run_id"]:
        return first is not None and last is not None and first < last
    return passed["attempt"] > source["attempt"] and (first is None or last is None or first < last)


def selection_evidence(row, test, source, job_id):
    if not matches_failure(row, test, source, job_id):
        return None
    if not (
        row.get("base_sha") != row.get("head_sha")
        and all(re.fullmatch("[0-9a-f]{40}", row.get(key, "")) for key in ("base_sha", "head_sha"))
        and row.get("base_result") == "passed" and row.get("head_result") == "same_failure"
        and row.get("reverted_result") == "passed"
    ):
        return None
    if row.get("status") == "not_selected" and re.fullmatch("[0-9a-f]{64}", row.get("path_digest", "")):
        return "pr_gap"
    if row.get("status") == "selected" and row.get("joint_only_failure") is True:
        return "interaction"
    return None


def test_causes(job, source, test, diffs):
    ident = job["job_id"]
    history = job.get("same_sha_success_tests", {})
    pair = history.get(test) if isinstance(history, dict) else None
    selection = job.get("pr_selection", {}).get(test)
    chosen = selection.get("status") if isinstance(selection, dict) else selection
    known = selection_evidence(selection, test, source, ident)
    rows = []
    if known == "pr_gap" and diffs is not None:
        path = changed_path(selection, diffs)
        if not path:
            rows.append(dict(cause("unknown", "unconfirmed", "unverified_diff", test), hypothesis="pr_gap"))
            known = None
    if comparable_retry(pair, test, source, ident):
        result = cause("flaky", "confirmed", "same_test_passed_same_sha", test)
        result["success"] = {key: pair["success"][key] for key in ("run_id", "attempt", "job_id")}
        rows.append(result)
    if known:
        reason = "changed_path_not_selected" if known == "pr_gap" else "joint_only_failure"
        result = cause(known, "confirmed", reason, test)
        result.update(base_sha=selection["base_sha"], head_sha=selection["head_sha"])
        if known == "pr_gap":
            result["path_digest"] = selection["path_digest"]
            if diffs is not None:
                result["changed_path"] = path
        rows.append(result)
    if not rows:
        result = cause("unknown", "unconfirmed", "pr_selection_unconfirmed", test)
        if test in history:
            result["hypothesis"] = "flaky"
        elif chosen in ("not_selected", "selected"):
            result["hypothesis"] = "pr_gap" if chosen == "not_selected" else "interaction"
        rows.append(result)
    for row in rows:
        row["symptom"] = "test_failed"
        row["selection"] = chosen if chosen in ("not_selected", "selected") else "unknown"
    return rows


def classify_job(job, components_failed, source, diffs):
    steps = failed_steps(job)
    signatures = job.get("infra_signatures", [])
    tests = sorted({safe_test(test, stored=True) for test in job.get("failed_tests", [])})
    if (
        job.get("name") == AGGREGATE and components_failed and not tests and not signatures
        and job.get("conclusion") == "failure"
        and job.get("component_gate_verified") is True
        and steps == [{"name": GATE_STEP, "conclusion": "failure"}]
    ):
        return "derived", [], ["component_gate"]
    causes, notes = [], []
    for name in dict.fromkeys(signatures):
        if name in INFRA:
            causes.append(cause("infra", "confirmed", name))
        else:
            known = name in ("apt_install", "browser_prep_apt", "network", "job_timeout")
            notes.append(f"unlisted_signature:{name}" if known else "unlisted_signature")
            causes.append(cause("unknown", "unconfirmed", "unlisted_signature"))
    for test in tests:
        causes.extend(test_causes(job, source, test, diffs))
    if job.get("timings") in ("available", "unavailable"):
        stop = cause("unknown", "unconfirmed", "interrupted_test_step")
        causes.append(dict(stop, timings=job["timings"]))
    if not causes:
        reason = "log_unavailable" if not job.get("log_available", True) else "no_evidence"
        causes.append(cause("unknown", "unconfirmed", reason))
    for index in range(1, len(steps or [])):
        causes.append(dict(cause("unknown", "unconfirmed", "additional_failed_step"), step=index + 1))
    confirmed = [row for row in causes if row["confidence"] == "confirmed"]
    order = job.get("failure_order", {})
    confirmed.sort(key=lambda row: CLASSES.index(row["class"]))
    if all(integer(order.get(row.get("test", row["evidence"]))) for row in confirmed):
        confirmed.sort(key=lambda row: order[row.get("test", row["evidence"])])
    primary = confirmed[0]["class"] if confirmed else "unknown"
    return primary, causes, notes


def summarize(summary, *, local_paths=False):
    info = summary["source"]
    diffs = {} if local_paths else None
    if (
        not integer(summary.get("schema_version")) or summary["schema_version"] != 1
        or info["workflow"] != "release-full"
        or info.get("repository", "yshishenya/graf") != "yshishenya/graf"
        or not integer(info["run_id"]) or not integer(info["attempt"])
        or not re.fullmatch("[0-9a-f]{40}", info["sha"])
    ):
        raise ValueError("invalid_source")
    source = {k: info[k] for k in ("workflow", "sha", "run_id", "attempt", "repository") if k in info}
    if utc(info.get("created_at")):
        source["created_at"] = info["created_at"]
    elif "created_at" in info:
        raise ValueError("invalid_source_time")
    jobs = summary.get("jobs")
    if not isinstance(jobs, list):
        raise ValueError("summary has no job list")
    unique = {}
    conflicts = set()
    for job in jobs:
        ident = job.get("job_id")
        if not integer(ident):
            raise ValueError("invalid_job_id")
        for field, key in (("run_id", "run_id"), ("attempt", "attempt"), ("run_attempt", "attempt"),
                           ("sha", "sha"), ("head_sha", "sha")):
            if field in job and (job[field] != source[key] or (key != "sha" and not integer(job[field]))):
                raise ValueError("invalid_job_identity")
        if ident in unique and unique[ident] != job:
            conflicts.add(ident)
            unique[ident] = {"job_id": ident, "name": "unknown", "conclusion": "unknown"}
        else:
            unique[ident] = job
    failed = [job for job in unique.values() if job.get("conclusion") not in {"success", "skipped"}]
    components_failed = sum(
        1 for job in failed if job_name(job.get("name")) not in (AGGREGATE, "unknown")
        and job["job_id"] not in conflicts
    )
    rows, derived = [], 0
    for job in failed:
        if job["job_id"] in conflicts:
            primary, causes, notes = "unknown", [cause("unknown", "unconfirmed", "conflicting_job")], []
        else:
            primary, causes, notes = classify_job(job, components_failed, source, diffs)
        if primary == "derived":
            derived += 1
            continue
        for item in causes:
            item.update(job_id=job["job_id"], sha=source["sha"], run_id=source["run_id"], attempt=source["attempt"])
        rows.append(
            {
                "job_id": job["job_id"],
                "name": job_name(job.get("name")),
                "log_available": job.get("log_available") is True,
                "primary_class": primary,
                "causes": causes,
                "notes": notes,
            }
        )
    units = len(rows)
    unknown_units = sum(1 for row in rows if any(c["class"] == "unknown" for c in row["causes"]))
    by_class = {name: sum(1 for row in rows if row["primary_class"] == name) for name in CLASSES}
    evidence = summary.get("evidence") if isinstance(summary.get("evidence"), dict) else {}
    complete = summary.get("complete") is True and not conflicts
    unproven = any(item.get("hypothesis") for row in rows for item in row["causes"])
    evidence_complete = (
        not unproven and evidence.get("pr_selection") is True and evidence.get("same_sha_success") is True
    )
    unknown_share = round(unknown_units / units, 3) if units else None
    return {
        "schema_version": 1,
        "source": source,
        "complete": complete,
        "evidence_complete": evidence_complete,
        "sc007_confirmed": complete and evidence_complete and units > 0 and 10 * unknown_units <= units,
        "units": units,
        "logs_available": sum(row["log_available"] for row in rows),
        "derived_excluded": derived,
        "unknown_units": unknown_units,
        "unknown_share": unknown_share,
        "by_class": by_class,
        "jobs": rows,
    }


ANSI = re.compile(r"\x1b\[[0-9;]*m")
LOG_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T[0-9:.]+Z ?")
TEST_LINE = re.compile(r"^(?:FAILED|ERROR) ([^\s\[]+?::[\w:]+(?:\[.*?\])?)(?: - |$)")
XCTEST_LINE = re.compile(r"Test Case '-\[([\w.]+) ([\w]+)\]' failed")
ERROR_CLASS = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Failure))\b")


def extract(job_id, name, conclusion, steps, log, *, timing_failures=None):
    """Extract only closed facts from a log; unknown lines are ignored."""
    tests, errors, signatures = set(), set(), []
    missing = set(timing_failures or ())
    order = {}
    for number, line in enumerate(ANSI.sub("", log or "").splitlines(), 1):
        line = LOG_TIMESTAMP.sub("", line).strip()
        match = TEST_LINE.match(line)
        if match:
            # Timings hash the full node ID before safe_test hides parameters.
            if missing:
                missing.discard(hashlib.sha256(match.group(1).encode()).hexdigest())
            test = safe_test(match.group(1))
            tests.add(test)
            order.setdefault(test, number)
            error = ERROR_CLASS.match(line[match.end():])
            if error and error.group(1) in {
                "AssertionError", "ValueError", "TypeError", "RuntimeError", "TimeoutError",
                "KeyError", "AttributeError", "ImportError", "ConnectionError", "sqlalchemy.exc.DBAPIError",
            }:
                errors.add(error.group(1))
        elif (match := XCTEST_LINE.search(line)):
            test = safe_test(f"{match.group(1)}/{match.group(2)}")
            tests.add(test)
            order.setdefault(test, number)
        for code, pattern in INFRA.items():
            if pattern.fullmatch(line.removesuffix(".")) and code not in signatures:
                signatures.append(code)
                order[code] = number
    tests.update("sha256:" + case_id for case_id in missing)
    return {
        "job_id": job_id,
        "name": job_name(name),
        "conclusion": conclusion if conclusion in ("failure", "cancelled", "timed_out") else "unknown",
        "steps": [
            {"name": GATE_STEP if step.get("name") == GATE_STEP else "other", "conclusion": "failure"
             if step.get("conclusion") == "failure" else "unknown"}
            for step in steps if step.get("conclusion") not in ("success", "skipped")
        ],
        "log_available": bool(log),
        "failed_tests": sorted(tests),
        "error_classes": sorted(errors),
        "infra_signatures": signatures,
        "failure_order": order,
    }


def gh_read(*args, timeout=30):
    return subprocess.check_output(["gh", *args], stderr=subprocess.DEVNULL, timeout=timeout)


def interrupted_part(job):
    name = job["name"]
    shard = re.fullmatch(r"Ubuntu postgres parallel shard \(([0-7])\)", name)
    if not shard and name != "Ubuntu postgres strict and performance":
        return None
    step = f"Run {SHARD if shard else name} component"
    if any(s.get("name") == step and s.get("conclusion") in ("cancelled", "timed_out")
           for s in job.get("steps") or []):
        return f"shard-{shard[1]}" if shard else "phases"
    return None


def timing_failures(source, part):
    """Read only failed case hashes from this exact execution, never extract files to disk."""
    api = f"repos/{source['repository']}/actions"
    run = source["run_id"]
    name = f"graf-test-timings-{source['sha']}-{run}-{source['attempt']}-{part}"
    data = decode(gh_read("api", f"{api}/runs/{run}/artifacts?name={name}&per_page=100"))
    artifact, = data["artifacts"]
    owner = artifact["workflow_run"]
    size = artifact["size_in_bytes"]
    if (not integer(data["total_count"]) or data["total_count"] != 1 or artifact["name"] != name
            or artifact["expired"] is not False or not integer(artifact["id"])
            or not integer(owner["id"]) or owner["id"] != run or owner["head_branch"] != "master"
            or owner["head_sha"] != source["sha"] or not integer(size) or size > 2_000_000):
        raise Unavailable()
    raw = gh_read("api", f"{api}/artifacts/{artifact['id']}/zip")
    if len(raw) != size or artifact["digest"] != "sha256:" + hashlib.sha256(raw).hexdigest():
        raise Unavailable()
    allowed = {"focused-parallel.jsonl"}
    if part == "phases":
        allowed = {"focused-strict.jsonl", "focused-performance.jsonl"}
    failed = set()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        names = set(archive.namelist())
        if (not names or not names.issubset(allowed) or len(entries) != len(names)
                or sum(entry.file_size for entry in entries) > 10_000_000):
            raise Unavailable()
        for entry in entries:
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise Unavailable()
            for line in archive.read(entry).splitlines():
                row = decode(line)
                if (not re.fullmatch("[0-9a-f]{64}", row["case_id"])
                        or row["when"] not in ("setup", "call", "teardown")
                        or row["outcome"] not in ("passed", "failed", "skipped")):
                    raise Unavailable()
                if row["outcome"] == "failed":
                    failed.add(row["case_id"])
    return failed


def changed_path(receipt, diffs):
    """Only local Git can supply the changed path. The archive holds a digest."""
    pair = receipt["base_sha"], receipt["head_sha"]
    if pair not in diffs:
        try:
            raw = subprocess.check_output(
                ["git", "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", *pair, "--"],
                cwd=Path(__file__).resolve().parents[1], env=dict(os.environ, GIT_NO_LAZY_FETCH="1"),
                stderr=subprocess.DEVNULL, timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            raw = b""
        diffs[pair] = {
            hashlib.sha256(path).hexdigest(): path.decode("utf-8", "replace")
            for path in raw.split(b"\0") if path and not path.startswith(b"/")
            and b".." not in path.split(b"/") and not re.search(rb"[\x00-\x1f\x7f]", path)
        }
    return diffs[pair].get(receipt["path_digest"])


def attach_evidence(row, source, selection, history):
    """Copy only fields verified for this exact failed execution."""
    fields = ("test", "sha", "run_id", "attempt", "job_id", "inputs")
    execution = (*fields, "environment", "result", "executed")
    for test in row["failed_tests"]:
        receipt = selection.get(test)
        known = selection_evidence(receipt, test, source, row["job_id"])
        if known:
            kind = "path_digest" if known == "pr_gap" else "joint_only_failure"
            keys = (*fields, "base_sha", "head_sha", "status", "base_result", "head_result", "reverted_result", kind)
            row.setdefault("pr_selection", {})[test] = {key: receipt[key] for key in keys}
        else:
            chosen = receipt.get("status") if isinstance(receipt, dict) else receipt
            if chosen in ("selected", "not_selected"):
                row.setdefault("pr_selection", {})[test] = chosen
        pair = history.get(test)
        if comparable_retry(pair, test, source, row["job_id"]):
            keys = execution
            if pair["success"]["run_id"] != source["run_id"]:
                keys = (*execution, "completed_at")
            row.setdefault("same_sha_success_tests", {})[test] = {
                phase: {key: pair[phase][key] for key in keys} for phase in ("failure", "success")
            }
        elif pair:
            row.setdefault("same_sha_success_tests", {})[test] = True


def safe_summary(summary):
    """Project downloaded or local data onto the same fields the observer emits."""
    result = summarize(summary)
    source = result["source"]
    rows = []
    for job in summary["jobs"]:
        row = extract(job["job_id"], job["name"], job["conclusion"], job.get("steps", []), None)
        row["log_available"] = job.get("log_available") is True
        if job.get("timings") in ("available", "unavailable"):
            row["timings"] = job["timings"]
        row["failed_tests"] = sorted({safe_test(test, stored=True) for test in job.get("failed_tests", [])})
        row["infra_signatures"] = [code for code in job.get("infra_signatures", []) if code in INFRA]
        if job.get("component_gate_verified") is True:
            row["component_gate_verified"] = True
        order = job.get("failure_order", {})
        row["failure_order"] = {key: order[key] for key in row["failed_tests"] + row["infra_signatures"]
                                if integer(order.get(key))}
        attach_evidence(row, source, job.get("pr_selection", {}), job.get("same_sha_success_tests", {}))
        rows.append(row)
    evidence = {key: summary.get("evidence", {}).get(key) is True for key in ("pr_selection", "same_sha_success")}
    safe = dict(schema_version=1, source=source, complete=result["complete"], jobs=rows, evidence=evidence)
    safe["classification"] = summarize(safe)
    return safe


def targets(workflow, run_id, attempt, sha):
    """Follow the F304 reservation, including each earlier failed attempt."""
    if not integer(run_id) or not integer(attempt) or not proof.SHA.fullmatch(sha):
        raise ValueError("invalid_target")
    if workflow == "release-full":
        return [dict(run=run_id, attempt=attempt, sha=sha)]
    if workflow != "master-full":
        raise ValueError("unexpected_workflow")
    state = proof.state("yshishenya/graf", sha)
    if state["state"] == "absent":
        # A failed reservation leaves no lock. A superseded push starts no run.
        data = decode(gh_read("api", "repos/yshishenya/graf/actions/workflows/release-full.yml/runs"
                                     f"?head_sha={sha}&per_page=100"))
        if data["total_count"] != len(data["workflow_runs"]):
            raise ValueError("incomplete_full_list")
        candidates = [r for r in data["workflow_runs"] if r["actor"]["login"] == "github-actions[bot]"]
        if not candidates:
            return []
        run, = candidates
        if (run["head_sha"] != sha or run["head_branch"] != "master" or run["status"] != "completed"
                or run["event"] != "workflow_dispatch" or run["path"] != proof.WORKFLOW_PATH):
            raise ValueError("unresolved_full")
        state = dict(state="failed", run_id=run["id"], attempt=run["run_attempt"])
    if (state["state"] not in ("passed", "failed") or not integer(state["run_id"])
            or not integer(state["attempt"]) or state["attempt"] > proof.MAX_RUN_ATTEMPTS):
        raise ValueError("unresolved_full")
    return [dict(run=state["run_id"], attempt=i, sha=sha) for i in range(1, state["attempt"] + 1)]


def collect(run_id, attempt, output, selection=None, attempt_history=None, expected_sha=None):
    repo = decode(gh_read("repo", "view", "--json", "nameWithOwner"))["nameWithOwner"]
    if repo != "yshishenya/graf" or not integer(run_id) or not integer(attempt):
        raise ValueError("source_mismatch")
    run = decode(gh_read("api", f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}"))
    if (
        not integer(run["id"]) or not integer(run["run_attempt"])
        or run["id"] != run_id or run["run_attempt"] != attempt or run["status"] != "completed"
        or run["path"] != ".github/workflows/release-full.yml" or run["head_branch"] != "master"
        or run["event"] != "workflow_dispatch" or run["name"] != "release-full"
        or not re.fullmatch("[0-9a-f]{40}", run["head_sha"])
        or (expected_sha and run["head_sha"] != expected_sha)
        or not utc(run["created_at"])
    ):
        raise ValueError("attempt_mismatch")
    try:
        jobs = get_jobs(gh_read, run_id, attempt, run["head_sha"])
    except (Unavailable, OSError, subprocess.SubprocessError):
        jobs = []
    source = {
        "repository": repo, "workflow": run["name"], "run_id": run_id, "attempt": attempt,
        "sha": run["head_sha"], "created_at": run["created_at"],
    }
    failed = [job for job in jobs if job.get("conclusion") not in {"success", "skipped"}]
    rows = []
    for job in failed:
        # GitHub can finish the run before its logs are downloadable.
        log = None
        for delay in (0, 5, 15) if expected_sha and job.get("steps") else (0,):
            if delay:
                time.sleep(delay)
            try:
                raw = gh_read("api", f"repos/{repo}/actions/jobs/{job['id']}/logs")
                log = raw.decode("utf-8", errors="replace")
                if log:
                    break
            except (subprocess.SubprocessError, OSError):
                continue
        part = interrupted_part(job)
        recovered = None
        if part and sum(other["name"] == job["name"] for other in jobs) == 1:
            try:
                recovered = timing_failures(source, part)
            except (Unavailable, OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError,
                    RuntimeError, EOFError, zipfile.BadZipFile, zlib.error):
                pass  # The log and interruption are still independent evidence.
        row = extract(job["id"], job["name"], job.get("conclusion"), job.get("steps") or [], log,
                      timing_failures=recovered)
        if part:
            row["timings"] = "available" if recovered is not None else "unavailable"
        if not log or job["name"] == AGGREGATE or row["infra_signatures"]:
            try:
                notes = get_notes(gh_read, job["id"], source["sha"])
            except (Unavailable, OSError, subprocess.SubprocessError):
                notes = None
            verdict = platform_verdict(job, notes)
            row["infra_signatures"] = [verdict.reason] if verdict.role == "infrastructure" else []
            if job["name"] == AGGREGATE:
                row["component_gate_verified"] = verdict.role == "derived"
        attach_evidence(row, source, selection or {}, attempt_history or {})
        rows.append(row)
    summary = {
        "schema_version": 1,
        "source": source,
        "complete": bool(jobs) and all(j.get("status") == "completed" and j.get("conclusion") for j in jobs),
        "evidence": {
            "pr_selection": any(isinstance(v, dict) for row in rows for v in row.get("pr_selection", {}).values()),
            "same_sha_success": any(isinstance(v, dict) for row in rows for v in row.get("same_sha_success_tests", {}).values()),
        },
        "jobs": rows,
    }
    summary["classification"] = summarize(summary)
    Path(output).write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(f"full_failure_summary=written jobs={len(rows)}")


def main(argv):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    identify = sub.add_parser("targets")
    identify.add_argument("--workflow", choices=("master-full", "release-full", "manual"), required=True)
    identify.add_argument("--run-id", type=int, required=True)
    identify.add_argument("--attempt", type=int, required=True)
    identify.add_argument("--sha", required=True)
    run = sub.add_parser("collect")
    run.add_argument("--run-id", type=int, required=True)
    run.add_argument("--attempt", type=int, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--sha")
    run.add_argument("--selection", type=Path, help="safe test ID -> PR selection and reproduction receipt")
    run.add_argument("--attempt-history", type=Path, help="safe test ID -> failure and success execution records")
    report = sub.add_parser("report")
    report.add_argument("--summary", type=Path, required=True)
    report.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "targets":
            sha, workflow = args.sha, args.workflow
            if workflow == "manual":
                if not integer(args.run_id):
                    raise ValueError("invalid_run")
                sha = decode(gh_read("api", f"repos/yshishenya/graf/actions/runs/{args.run_id}"))["head_sha"]
                workflow = "release-full"
            print(json.dumps(targets(workflow, args.run_id, args.attempt, sha), separators=(",", ":")))
            return 0
        if args.command == "collect":
            selection = decode(args.selection.read_bytes()) if args.selection else None
            history = decode(args.attempt_history.read_bytes()) if args.attempt_history else None
            collect(args.run_id, args.attempt, args.output, selection, history, args.sha)
            return 0
        summary = decode(args.summary.read_bytes())
        result = summarize(summary, local_paths=True)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError,
            Unavailable, proof.ProofError, subprocess.SubprocessError):
        print("full_failure_report: cannot read or collect the summary", file=sys.stderr)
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
            for item in row["causes"]:
                if "changed_path" in item:
                    print(f"changed_path={item['changed_path'] or 'unknown'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
