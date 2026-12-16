"""Offline contract for the full-check failure report (no GitHub, no reruns)."""

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest
import yaml


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "full_failure_report.py"
AGGREGATE = "aggregate authoritative Full CI"
GATE = {"name": "Require all component jobs to pass", "conclusion": "failure"}


def load():
    spec = importlib.util.spec_from_file_location("full_failure_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_both_observer_paths_use_only_trusted_code_and_read_permissions():
    path = SCRIPT.parents[1] / ".github/workflows/full-failure-report.yml"
    workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    trigger = workflow["on"]["workflow_run"]
    assert set(trigger["workflows"]) == {"release-full", "master-full"}
    assert trigger["branches"] == ["master"] and trigger["types"] == ["completed"]
    assert workflow["permissions"] == {"contents": "read", "actions": "read", "checks": "read"}
    assert "refs/heads/master" in workflow["jobs"]["identify"]["if"]
    observer = workflow["jobs"]["summarize"]
    assert observer["needs"] == "identify"
    assert observer["concurrency"]["group"] == "full-failure-report-${{ matrix.source.run }}-${{ matrix.source.attempt }}"
    assert observer["concurrency"]["cancel-in-progress"] == "false"
    check, upload = observer["steps"][-2:]
    assert check["id"] == "archive"
    assert 'python3 -I scripts/release_metrics.py --check-observer full-failure-summary.json >> "$GITHUB_OUTPUT"' in check["run"]
    assert upload["if"] == "steps.archive.outputs.archive == 'publish'"
    assert upload["with"]["retention-days"] == "90"
    for job_spec in workflow["jobs"].values():
        checkout = job_spec["steps"][0]["with"]
        assert checkout["ref"] == "${{ github.sha }}" and checkout["persist-credentials"] == "false"


def test_master_observer_links_failed_and_passed_attempts_without_reruns(monkeypatch):
    mod = load()
    sha = "b" * 40
    monkeypatch.setattr(mod.proof, "state", lambda repo, head: dict(state="passed", run_id=99, attempt=3))
    assert mod.targets("master-full", 88, 1, sha) == [
        dict(run=99, attempt=i, sha=sha) for i in (1, 2, 3)
    ]
    assert mod.targets("release-full", 77, 2, sha) == [dict(run=77, attempt=2, sha=sha)]
    monkeypatch.setattr(mod.proof, "state", lambda repo, head: dict(state="absent"))
    runs = [dict(id=77, run_attempt=1, actor=dict(login="operator"))]
    monkeypatch.setattr(mod, "gh_read", lambda *args: json.dumps(dict(total_count=len(runs), workflow_runs=runs)))
    assert mod.targets("master-full", 88, 1, sha) == []
    runs.append(dict(id=100, run_attempt=1, actor=dict(login="github-actions[bot]"), status="completed",
                     event="workflow_dispatch", head_branch="master", head_sha=sha, path=mod.proof.WORKFLOW_PATH))
    assert mod.targets("master-full", 88, 1, sha) == [dict(run=100, attempt=1, sha=sha)]
    runs.append(dict(runs[-1], id=101))
    with pytest.raises(ValueError):
        mod.targets("master-full", 88, 1, sha)
    with pytest.raises(ValueError):
        mod.targets("master-full", 88, 1, "bad")


def execution(test, ident, attempt, result):
    return {"test": test, "sha": "a" * 40, "run_id": 7, "attempt": attempt, "job_id": ident,
            "environment": "e" * 64, "inputs": "d" * 64, "result": result, "executed": True}


def job(job_id, name, tests=(), selection=None, passed=(), signatures=(), log=True):
    return {
        "job_id": job_id,
        "name": name,
        "conclusion": "failure",
        "steps": [{"name": "Run", "conclusion": "failure"}],
        "log_available": log,
        "failed_tests": list(tests),
        "error_classes": ["AssertionError"] if tests else [],
        "infra_signatures": list(signatures),
        "same_sha_success_tests": {
            test: {"failure": execution(test, job_id, 1, "failed"), "success": execution(test, job_id + 100, 2, "passed")}
            for test in passed
        },
        "pr_selection": {
            test: {"status": status, "test": test, "sha": "a" * 40, "job_id": job_id, "run_id": 7, "attempt": 1,
                   "base_sha": "b" * 40, "head_sha": "c" * 40, "inputs": "d" * 64,
                   "path_digest": hashlib.sha256(b"scripts/example.py").hexdigest(),
                   "base_result": "passed", "head_result": "same_failure", "reverted_result": "passed"}
            for test, status in (selection or {}).items()
        },
    }


def summary(*jobs):
    return {
        "schema_version": 1,
        "source": {"run_id": 7, "attempt": 1, "sha": "a" * 40, "workflow": "release-full"},
        "complete": True,
        "jobs": list(jobs),
    }


def test_each_cause_is_kept_and_unknown_still_counts_once():
    report = load().summarize(
        summary(
            job(10, "shard (1)", tests=["t/a.py::test_one"], selection={"t/a.py::test_one": "not_selected"}),
            job(11, "shard (2)", tests=["t/b.py::test_two"]),
            job(12, "shard (3)", tests=["t/c.py::test_three"], passed=["t/c.py::test_three"]),
        )
    )
    first, second, third = report["jobs"]
    assert first["primary_class"] == "pr_gap"
    assert second["primary_class"] == "unknown"
    assert second["causes"][0]["evidence"] == "pr_selection_unconfirmed"
    assert third["primary_class"] == "flaky"
    assert report["units"] == 3
    # The unresolved job is one unit in the numerator, never a fraction of causes.
    assert report["unknown_units"] == 1
    assert report["unknown_share"] == 0.333


def test_adjacent_success_and_selection_alone_are_not_causes():
    report = load().summarize(
        summary(
            job(20, "shard (1)", tests=["t/a.py::test_one"], passed=["t/a.py::test_other"]),
            job(21, "shard (2)", tests=["t/b.py::test_two"], selection={"t/b.py::test_two": "selected"}),
        )
    )
    assert report["jobs"][0]["primary_class"] == "unknown"
    selected = report["jobs"][1]["causes"][0]
    assert selected["class"] == "unknown" and selected["confidence"] == "unconfirmed"
    assert selected["hypothesis"] == "interaction"
    assert selected["test"] == "t/b.py::test_two"


def test_derived_aggregate_is_excluded_but_standalone_aggregate_is_not():
    derived = load().summarize(
        summary(
            job(30, "shard (1)", tests=["t/a.py::test_one"]),
            {"job_id": 31, "name": AGGREGATE, "conclusion": "failure", "steps": [GATE],
             "component_gate_verified": True},
        )
    )
    assert derived["derived_excluded"] == 1 and derived["units"] == 1
    standalone = load().summarize(
        summary(job(30, "shard (1)", tests=["t/a.py::test_one"]),
                {"job_id": 31, "name": AGGREGATE, "conclusion": "failure", "steps": [GATE]})
    )
    assert standalone["units"] == 2
    unproven = load().summarize(
        summary({"job_id": 32, "name": AGGREGATE, "conclusion": "failure", "steps": [GATE]})
    )
    # Without a failing component the aggregate is a first cause, not a consequence.
    assert unproven["units"] == 1 and unproven["jobs"][0]["primary_class"] == "unknown"


def test_closed_infrastructure_list_and_unlisted_signature():
    report = load().summarize(
        summary(
            job(40, "macOS Swift full", signatures=["runner_not_acquired"]),
            job(41, "shard (1)", signatures=["apt_install"]),
            job(42, "shard (2)", log=False),
        )
    )
    infra, unlisted, missing = report["jobs"]
    assert infra["primary_class"] == "infra"
    # F301 FR-008: the environment class never extends the F299 list silently.
    assert unlisted["primary_class"] == "unknown" and "unlisted_signature:apt_install" in unlisted["notes"]
    assert missing["causes"][0]["evidence"] == "log_unavailable"


def test_mixed_known_and_unknown_keeps_primary_and_one_numerator():
    report = load().summarize(
        summary(job(50, "shard (1)", tests=["t/a.py::test_one", "t/b.py::test_two"],
                   selection={"t/a.py::test_one": "not_selected"}))
    )
    (row,) = report["jobs"]
    assert [item["class"] for item in row["causes"]] == ["pr_gap", "unknown"]
    assert row["primary_class"] == "pr_gap"
    assert report["unknown_units"] == 1


def test_no_units_has_no_share():
    report = load().summarize(
        summary(job(60, "shard (1)", tests=["t/a.py::test_one"]),
                {"job_id": 61, "name": AGGREGATE, "conclusion": "failure", "steps": [GATE]})
    )
    assert report["units"] == 2
    empty = load().summarize(
        summary({"job_id": 62, "name": AGGREGATE, "conclusion": "failure", "steps": [GATE],
                 "component_gate_verified": True},
                job(63, "shard (1)", tests=["t/a.py::test_one"]))
    )
    assert empty["derived_excluded"] == 1 and empty["units"] == 1
    none = load().summarize(summary())
    assert none["units"] == 0 and none["unknown_share"] is None


def test_extract_keeps_only_closed_facts():
    module = load()
    log = "\n".join(
        [
            "FAILED tests/contract/test_x.py::test_one - AssertionError: boom",
            "ERROR tests/unit/test_y.py::test_two - sqlalchemy.exc.DBAPIError: down",
            "FAILED tests/integration/test_b.py::test_four[repeatable read] - assert 1 == 2",
            "2026-12-09T17:42:39.1234567Z FAILED tests/contract/test_z.py::test_three - AssertionError: boom",
            "The job was not acquired by Runner of type hosted even after multiple attempts",
            "/srv/private/meeting.wav TOKEN=abc",
            "Test Case '-[DesktopCabinetWorkspaceTests testZ]' failed (0.1 seconds).",
        ]
    )
    row = module.extract(1, "macOS Swift full", "failure", [], log)
    assert row["failed_tests"] == [
        "DesktopCabinetWorkspaceTests/testZ",
        "tests/contract/test_x.py::test_one",
        "tests/contract/test_z.py::test_three",
        "tests/integration/test_b.py::test_four[sha256:" + hashlib.sha256(b"repeatable read").hexdigest() + "]",
        "tests/unit/test_y.py::test_two",
    ]
    assert "AssertionError" in row["error_classes"] and "sqlalchemy.exc.DBAPIError" in row["error_classes"]
    assert row["infra_signatures"] == ["runner_not_acquired"]
    serialized = json.dumps(row)
    assert "private" not in serialized and "TOKEN" not in serialized


def test_cli_reports_units_without_raw_logs(tmp_path):
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(summary(job(70, "shard (1)", tests=["t/a.py::test_one"]))))
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "report", "--summary", str(path), "--json"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0 and proc.stderr == ""
    assert json.loads(proc.stdout)["units"] == 1


def test_missing_evidence_is_declared_not_guessed():
    report = load().summarize(summary(job(80, "shard (1)", tests=["t/a.py::test_one"])))
    assert report["evidence_complete"] is False
    assert report["sc007_confirmed"] is False
    assert report["jobs"][0]["primary_class"] == "unknown"
    supplied = summary(job(81, "shard (1)", tests=["t/a.py::test_one"],
                           selection={"t/a.py::test_one": "not_selected"}))
    supplied["evidence"] = {"pr_selection": True, "same_sha_success": True}
    confident = load().summarize(supplied)
    assert confident["evidence_complete"] is True
    assert confident["sc007_confirmed"] is True
    assert confident["jobs"][0]["primary_class"] == "pr_gap"


def test_raw_parameters_and_unknown_fields_never_enter_report():
    mod = load()
    log = "FAILED tests/t.py::test_a[MARKER - x] - AssertionError\nFAILED tests/t.py::test_a[MARKER - y]"
    row = mod.extract(8, "MARKER", "failure", [{"name": "MARKER", "conclusion": "failure"}], log)
    assert len(set(row["failed_tests"])) == 2
    assert "MARKER" not in json.dumps(row)
    row.update(infra_signatures=["MARKER"], failed_tests=["tests/t.py::test_a[MARKER]"])
    value = summary(row)
    value["source"]["extra"] = "MARKER"
    assert "MARKER" not in json.dumps(mod.summarize(value))


def test_parameter_identity_excludes_diagnostics_and_hash_like_literals():
    mod = load()
    node = "tests/t.py::test_a[one - [two]]"
    encoded = mod.safe_test(node)
    log = f"FAILED {node} - AssertionError: [123]\nFAILED {node}\nFAILED {encoded}"
    row = mod.extract(1, "shard (1)", "failure", [], log)
    assert sorted([encoded, mod.safe_test(encoded)]) == row["failed_tests"]
    assert len(set(row["failed_tests"])) == 2
    assert [c["test"] for c in mod.summarize(summary(row))["jobs"][0]["causes"]] == row["failed_tests"]


def test_another_run_requires_an_observed_later_success():
    mod = load()
    test = "t/a.py::test_one"
    item = job(1, "shard (1)", [test], passed=[test])
    pair = item["same_sha_success_tests"][test]
    pair["success"]["run_id"] = 8
    assert mod.summarize(summary(item))["unknown_units"] == 1
    pair["failure"]["completed_at"] = "2026-12-10T22:00:00Z"
    pair["success"]["completed_at"] = "2026-12-10T21:00:00Z"
    assert mod.summarize(summary(item))["unknown_units"] == 1
    pair["success"]["completed_at"] = "2026-12-10T23:00:00Z"
    assert mod.summarize(summary(item))["jobs"][0]["primary_class"] == "flaky"


@pytest.mark.parametrize("field,bad", [("sha", "b" * 40), ("run_id", 8), ("attempt", True), ("run_attempt", 2)])
def test_foreign_job_identity_is_rejected(field, bad):
    with pytest.raises(ValueError, match="identity"):
        load().summarize(summary(dict(job(1, "shard (1)"), **{field: bad})))


@pytest.mark.parametrize("wrong", [{"attempt": 1}, {"sha": "f" * 40}, {"environment": "b" * 64},
                                   {"inputs": "c" * 64}, {"executed": False}, {"test": "t/a.py::test_other"},
                                   {"job_id": 1}, {"result": "skipped"}])
def test_mismatched_execution_is_only_a_hypothesis(wrong):
    test = "t/a.py::test_one"
    item = job(1, "shard (1)", [test], passed=[test])
    item["same_sha_success_tests"][test]["success"].update(wrong)
    cause = load().summarize(summary(item))["jobs"][0]["causes"][0]
    assert cause["class"] == "unknown" and cause["hypothesis"] == "flaky"


def test_legacy_flags_cannot_confirm_executions_or_selection():
    test = "t/a.py::test_one"
    row = job(1, "shard (1)", [test])
    row.update(pr_selection={test: "not_selected"}, same_sha_success_tests=[test])
    result = load().summarize(summary(row))
    assert result["unknown_units"] == 1 and result["jobs"][0]["primary_class"] == "unknown"


def test_confirmed_causes_follow_time_then_class_order():
    test = "t/a.py::test_one"
    item = job(1, "shard (1)", [test], {test: "selected"}, signatures=["runner_disconnected"])
    item["pr_selection"][test]["joint_only_failure"] = True
    item["failure_order"] = {test: 2, "runner_disconnected": 1}
    mod = load()
    first = mod.summarize(summary(item))["jobs"][0]
    assert first["primary_class"] == "infra"
    assert [cause["class"] for cause in first["causes"]] == ["infra", "interaction"]
    item["failure_order"][test] = 1
    assert mod.summarize(summary(item))["jobs"][0]["primary_class"] == "interaction"


def test_report_matches_only_local_git_change_by_digest(monkeypatch):
    test = "t/a.py::test_one"
    item = job(1, "shard (1)", [test], {test: "not_selected"})
    mod = load()
    calls = []

    def diff(args, **kwargs):
        calls.append(args)
        return b"scripts/example.py\0other.py\0"

    monkeypatch.setattr(mod.subprocess, "check_output", diff)
    report = mod.summarize(summary(item))
    assert "scripts/example.py" not in json.dumps(report)
    report = mod.summarize(summary(item), local_paths=True)
    assert calls[0][:2] == ["git", "diff"]
    assert "b" * 40 in calls[0] and "c" * 40 in calls[0]
    assert report["jobs"][0]["causes"][0]["changed_path"] == "scripts/example.py"


def test_unverified_diff_cannot_confirm_pr_gap(monkeypatch):
    mod = load()
    test = "t/a.py::test_one"
    item = job(1, "shard (1)", [test], {test: "not_selected"}, signatures=["runner_disconnected"])
    monkeypatch.setattr(mod.subprocess, "check_output", lambda *args, **kwargs: b"other.py\0")
    report = mod.summarize(summary(item), local_paths=True)
    assert report["jobs"][0]["primary_class"] == "infra"
    assert report["unknown_units"] == 1
    assert report["jobs"][0]["causes"][1]["hypothesis"] == "pr_gap"


def test_collect_projects_receipts_and_ignores_legacy_claims(tmp_path, monkeypatch):
    mod = load()
    test = "t/a.py::test_one"
    item = job(1, "macOS Swift full", [test], {test: "not_selected"}, [test])
    run = {"id": 7, "run_attempt": 1, "head_sha": "a" * 40, "name": "release-full",
           "status": "completed", "path": ".github/workflows/release-full.yml", "head_branch": "master",
           "event": "workflow_dispatch", "created_at": "2026-12-12T12:00:00Z"}
    raw = {"id": 1, "name": item["name"], "status": "completed", "conclusion": "failure",
           "run_id": 7, "head_sha": run["head_sha"], "run_attempt": 1,
           "steps": [{"name": "MARKER", "conclusion": "failure"}]}

    def fake(*args, **kwargs):
        if args[0] == "repo":
            return b'{"nameWithOwner":"yshishenya/graf"}'
        if args[-1].endswith("/logs"):
            return b"FAILED t/a.py::test_one - AssertionError: MARKER"
        if "--paginate" in args:
            return json.dumps([{"total_count": 1, "jobs": [raw]}]).encode()
        return json.dumps(run).encode()

    monkeypatch.setattr(mod, "gh_read", fake)
    monkeypatch.setattr(mod.subprocess, "check_output", lambda args, **kwargs: fake(*args[1:]))
    output = tmp_path / "snapshot.json"
    mod.collect(7, 1, output, {test: "not_selected"}, {test: True})
    report = mod.summarize(json.loads(output.read_bytes()))
    assert report["evidence_complete"] is report["sc007_confirmed"] is False
    assert report["jobs"][0]["primary_class"] == "unknown"
    item["pr_selection"][test]["extra"] = "MARKER"
    item["same_sha_success_tests"][test]["success"]["extra"] = "MARKER"
    mod.collect(7, 1, output, item["pr_selection"], item["same_sha_success_tests"])
    assert "MARKER" not in output.read_text()
    summary_data = json.loads(output.read_bytes())
    report = mod.summarize(summary_data)
    assert report["evidence_complete"] is True
    assert {r["class"] for r in report["jobs"][0]["causes"]} == {"flaky", "pr_gap"}
    assert summary_data["classification"] == report


@pytest.mark.parametrize("problem", [
    None, "phases", "no_log", "wrong_attempt", "wrong_sha", "duplicates", "oversize",
    "bad_digest", "bad_zip", "bad_id", "expired", "wrong_file", "missing",
])
def test_interrupted_tests_keep_verified_failures_and_unknown_stop(tmp_path, monkeypatch, problem):
    mod = load()
    sha = "a" * 40
    run = dict(id=7, run_attempt=2, head_sha=sha, name="release-full", status="completed",
               path=".github/workflows/release-full.yml", head_branch="master", event="workflow_dispatch",
               created_at="2026-12-12T12:00:00Z")
    phases = problem == "phases"
    name = "Ubuntu postgres strict and performance" if phases else mod.SHARD
    suffix = "phases" if phases else "shard-7"
    step = dict(name=f"Run {name} component", conclusion="timed_out" if phases else "cancelled")
    raw = dict(id=11, name=name if phases else name + " (7)", status="completed", conclusion="cancelled",
               run_id=7, head_sha=sha, run_attempt=2, steps=[step])
    logged = "tests/test_x.py::test_case[MARKER]"
    another = "b" * 64
    rows = [
        dict(case_id=hashlib.sha256(logged.encode()).hexdigest(), when="call", outcome="failed"),
        dict(case_id=another, when="setup", outcome="failed", file="MARKER"),
        dict(case_id=another, when="teardown", outcome="failed"),
        dict(case_id="c" * 64, when="setup", outcome="passed"),
        dict(case_id="MARKER" if problem == "bad_id" else "d" * 64, when="setup", outcome="skipped"),
    ]
    buf = io.BytesIO()
    filename = "focused-strict.jsonl" if phases else "focused-parallel.jsonl"
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("../bad.jsonl" if problem == "wrong_file" else filename, "\n".join(map(json.dumps, rows)))
    blob = b"broken" if problem == "bad_zip" else buf.getvalue()
    expected = f"graf-test-timings-{sha}-7-2-{suffix}"
    artifact = dict(id=42, name=expected.replace("-2-", "-1-") if problem == "wrong_attempt" else expected,
                    workflow_run=dict(id=7, head_sha="f" * 40 if problem == "wrong_sha" else sha, head_branch="master"),
                    digest="bad" if problem == "bad_digest" else "sha256:" + hashlib.sha256(blob).hexdigest(),
                    expired=problem == "expired", size_in_bytes=2_000_001 if problem == "oversize" else len(blob))

    def fake(*args, **kwargs):
        path = args[-1]
        if args[0] == "repo":
            return b'{"nameWithOwner":"yshishenya/graf"}'
        assert args[0] == "api"
        if path.endswith("/attempts/2"):
            return json.dumps(run)
        if "--paginate" in args:
            return json.dumps([dict(total_count=1, jobs=[raw])])
        if path.endswith("/logs"):
            if problem == "no_log":
                raise OSError()
            return f"FAILED {logged}".encode()
        if "/check-runs/" in path:
            raise OSError()
        if f"/runs/7/artifacts?name={expected}" in path:
            if problem == "missing":
                return json.dumps(dict(total_count=0, artifacts=[]))
            return json.dumps(dict(total_count=2 if problem == "duplicates" else 1, artifacts=[artifact]))
        assert problem not in ("wrong_attempt", "wrong_sha", "duplicates", "oversize", "expired", "missing")
        assert path.endswith("/artifacts/42/zip")
        return blob

    monkeypatch.setattr(mod, "gh_read", fake)
    output = tmp_path / "summary.json"
    mod.collect(7, 2, output)
    assert "MARKER" not in output.read_text()
    result = json.loads(output.read_bytes())
    report = result["classification"]
    assert mod.safe_summary(result)["classification"] == report
    assert report["units"] == report["unknown_units"] == 1
    causes = report["jobs"][0]["causes"]
    stop, = [row for row in causes if "test" not in row]
    assert stop["class"] == "unknown" and stop["evidence"] == "interrupted_test_step"
    tests = [row["test"] for row in causes if "test" in row]
    if problem == "no_log":
        assert stop["timings"] == "available" and report["logs_available"] == 0
        assert sorted(tests) == sorted(["sha256:" + rows[0]["case_id"], "sha256:" + another])
    elif problem in (None, "phases"):
        assert stop["timings"] == "available"
        assert sorted(tests) == sorted([mod.safe_test(logged), "sha256:" + another])
    else:
        assert stop["timings"] == "unavailable"
        assert tests == [mod.safe_test(logged)]


def test_platform_annotations_required_for_lost_runner_and_derived_gate(tmp_path, monkeypatch):
    mod = load()
    run = dict(id=7, run_attempt=1, head_sha="a" * 40, name="release-full", status="completed",
               path=".github/workflows/release-full.yml", head_branch="master", event="workflow_dispatch",
               created_at="2026-12-12T12:00:00Z")
    lost = dict(id=1, name="macOS Swift full", status="completed", conclusion="failure",
                run_id=7, head_sha=run["head_sha"], run_attempt=1, steps=[])
    gate = dict(lost, id=2, name=AGGREGATE, steps=[dict(GATE, status="completed")])
    messages = {1: "The job was not acquired by Runner of type hosted even after multiple attempts.",
                2: "Process completed with exit code 1."}

    def fake(*args, **kwargs):
        if args[0] == "repo":
            return b'{"nameWithOwner":"yshishenya/graf"}'
        assert args[0] == "api"
        if args[-1].endswith("/logs"):
            raise OSError()
        if "/check-runs/" in args[-1]:
            ident = int(args[-1].split("/check-runs/")[1].split("/")[0])
            if "--paginate" in args:
                return json.dumps([[dict(annotation_level="failure", path=".github", message=messages[ident])]])
            return json.dumps(dict(id=ident, head_sha=run["head_sha"], output=dict(annotations_count=1)))
        if "--paginate" in args:
            return json.dumps([dict(total_count=2, jobs=[lost, gate])])
        return json.dumps(run)

    monkeypatch.setattr(mod, "gh_read", fake)
    output = tmp_path / "summary.json"
    mod.collect(7, 1, output)
    result = json.loads(output.read_bytes())["classification"]
    assert result["derived_excluded"] == result["units"] == result["by_class"]["infra"] == 1
    assert result["logs_available"] == 0
    messages.update({1: "MARKER", 2: "MARKER"})
    mod.collect(7, 1, output)
    assert "MARKER" not in output.read_text()
    result = json.loads(output.read_bytes())["classification"]
    assert result["units"] == result["unknown_units"] == 2


def test_extra_failures_and_conflicting_aggregate_evidence_are_preserved():
    item = job(1, "shard (1)", signatures=["runner_disconnected"])
    item["steps"] *= 3
    aggregate = job(2, AGGREGATE, tests=["t/a.py::test_one"])
    aggregate["steps"] = [GATE]
    result = load().summarize(summary(item, aggregate))
    assert result["units"] == result["unknown_units"] == 2
    assert [r["class"] for r in result["jobs"][0]["causes"]] == ["infra", "unknown", "unknown"]


def test_additional_failed_step_stays_unknown():
    row = job(90, "shard (1)", tests=["t/a.py::test_one"], selection={"t/a.py::test_one": "not_selected"})
    row["steps"] = [
        {"name": "Run tests", "conclusion": "failure"},
        {"name": "Upload result", "conclusion": "failure"},
    ]
    summary_value = summary(row)
    summary_value["evidence"] = {"pr_selection": True, "same_sha_success": True}
    report = load().summarize(summary_value)
    assert [item["class"] for item in report["jobs"][0]["causes"]] == ["pr_gap", "unknown"]
    assert report["unknown_units"] == 1
    assert report["sc007_confirmed"] is False
    row["pr_selection"].clear()
    row["failed_tests"].clear()
    causes = load().summarize(summary_value)["jobs"][0]["causes"]
    assert [c["evidence"] for c in causes] == ["no_evidence", "additional_failed_step"]


def test_observer_waits_for_delayed_log_only_on_matching_sha(tmp_path, monkeypatch):
    mod = load()
    run = dict(id=7, run_attempt=1, head_sha="a" * 40, name="release-full", status="completed",
               path=".github/workflows/release-full.yml", head_branch="master", event="workflow_dispatch",
               created_at="2026-12-12T12:00:00Z")
    item = dict(id=1, name="macOS Swift full", status="completed", conclusion="failure",
                run_id=7, head_sha=run["head_sha"], run_attempt=1, steps=[dict(name="test", conclusion="failure")])
    calls = []

    def fake(*args, **kwargs):
        if args[0] == "repo":
            return b'{"nameWithOwner":"yshishenya/graf"}'
        assert args[0] == "api"
        if args[-1].endswith("/logs"):
            calls.append(args[-1])
            if len(calls) == 1:
                raise OSError()
            return b"FAILED tests/t.py::test_x[MARKER] - ValueError"
        if "--paginate" in args:
            return json.dumps([dict(total_count=1, jobs=[item])])
        return json.dumps(run)

    monkeypatch.setattr(mod, "gh_read", fake)
    monkeypatch.setattr(mod.time, "sleep", lambda delay: None)
    output = tmp_path / "summary.json"
    with pytest.raises(ValueError):
        mod.collect(7, 1, output, expected_sha="b" * 40)
    assert not calls and not output.exists()
    mod.collect(7, 1, output, expected_sha=run["head_sha"])
    assert len(calls) == 2 and "MARKER" not in output.read_text()
    assert json.loads(output.read_bytes())["classification"]["logs_available"] == 1


def test_partial_evidence_cannot_confirm_acceptance():
    value = summary(job(91, "shard (1)", tests=["t/a.py::test_one"],
                        selection={"t/a.py::test_one": "not_selected"}))
    value["evidence"] = {"pr_selection": True, "same_sha_success": False}
    report = load().summarize(value)
    assert report["evidence_complete"] is False
    assert report["sc007_confirmed"] is False
    assert report["jobs"][0]["primary_class"] == "pr_gap"


@pytest.mark.parametrize(("missing", "total", "passed"), [(1, 10, True), (21, 209, False), (1, 9, False)])
def test_exact_threshold_and_duplicate_job(missing, total, passed):
    rows = [job(i, "shard (1)", signatures=[] if i <= missing else ["runner_disconnected"])
            for i in range(1, total + 1)]
    value = summary(*rows, rows[-1])
    value["evidence"] = {"pr_selection": True, "same_sha_success": True}
    report = load().summarize(value)
    assert (report["unknown_units"], report["units"]) == (missing, total)
    assert report["sc007_confirmed"] is passed
    value["jobs"].pop()
    assert load().summarize(value)["sc007_confirmed"] is passed


def test_conflicting_duplicate_cannot_turn_failure_into_success():
    item = job(5, "shard (1)", signatures=["runner_disconnected"])
    other = dict(item, conclusion="success")
    for jobs in ((item, other), (other, item)):
        result = load().summarize(summary(*jobs))
        assert result["complete"] is False
        assert result["units"] == result["unknown_units"] == 1
        assert result["jobs"][0]["causes"][0]["evidence"] == "conflicting_job"


@pytest.mark.parametrize("bad", ["missing_page", "other_attempt", "wrong_sha", "other_run", "duplicate", "no_jobs"])
def test_collect_rejects_incomplete_or_unrelated_pages(tmp_path, monkeypatch, bad):
    module = load()
    run = {"id": 7, "run_attempt": 1, "head_sha": "a" * 40, "name": "release-full",
           "status": "completed", "path": ".github/workflows/release-full.yml", "head_branch": "master",
           "event": "workflow_dispatch", "created_at": "2026-12-12T12:00:00Z"}
    first = {"id": 8, "run_attempt": 1, "run_id": 7, "head_sha": run["head_sha"],
             "name": "macOS Swift full", "status": "completed", "conclusion": "success"}
    second = dict(first, id=9)
    second.update({"missing_page": {}, "other_attempt": {"run_attempt": 2}, "wrong_sha": {"head_sha": "b" * 40},
                   "other_run": {"run_id": 10}, "duplicate": {"id": 8}, "no_jobs": {}}[bad])
    pages = [{"total_count": 2, "jobs": [first]}]
    if bad != "missing_page":
        pages.append({"total_count": 2, "jobs": [second]})
    if bad == "no_jobs":
        pages[-1].pop("jobs")

    def fake(args, **kwargs):
        assert args[0] == "gh"
        if args[1] == "repo":
            return b'{"nameWithOwner":"yshishenya/graf"}'
        assert args[1] == "api" and "rerun" not in args[-1]
        return json.dumps(pages if "--paginate" in args else run).encode()

    monkeypatch.setattr(module.subprocess, "check_output", fake)
    output = tmp_path / "summary.json"
    module.collect(7, 1, output, {}, {})
    result = module.summarize(json.loads(output.read_bytes()))
    assert result["complete"] is result["sc007_confirmed"] is False
    assert result["evidence_complete"] is False
    pages[:] = [{"total_count": 2, "jobs": [first]}, {"total_count": 2, "jobs": [dict(first, id=9)]}]
    module.collect(7, 1, output)
    assert module.summarize(json.loads(output.read_bytes()))["complete"] is True
