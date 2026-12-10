"""Offline contract for the full-check failure report (no GitHub, no reruns)."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "full_failure_report.py"
AGGREGATE = "aggregate authoritative Full CI"
GATE = {"name": "Require all component jobs to pass", "conclusion": "failure"}


def load():
    spec = importlib.util.spec_from_file_location("full_failure_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
        "same_sha_success_tests": list(passed),
        "pr_selection": selection or {},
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


def test_adjacent_success_is_not_flakiness_and_selected_test_is_interaction():
    report = load().summarize(
        summary(
            job(20, "shard (1)", tests=["t/a.py::test_one"], passed=["t/a.py::test_other"]),
            job(21, "shard (2)", tests=["t/b.py::test_two"], selection={"t/b.py::test_two": "selected"}),
        )
    )
    assert report["jobs"][0]["primary_class"] == "unknown"
    assert report["jobs"][1]["causes"][0] == {
        "class": "interaction",
        "confidence": "confirmed",
        "evidence": "selected_on_pr_still_failed",
        "test": "t/b.py::test_two",
    }


def test_derived_aggregate_is_excluded_but_standalone_aggregate_is_not():
    derived = load().summarize(
        summary(
            job(30, "shard (1)", tests=["t/a.py::test_one"]),
            {"job_id": 31, "name": AGGREGATE, "conclusion": "failure", "steps": [GATE]},
        )
    )
    assert derived["derived_excluded"] == 1 and derived["units"] == 1
    standalone = load().summarize(
        summary(job(30, "shard (1)", tests=["t/a.py::test_one"]),
                {"job_id": 31, "name": AGGREGATE, "conclusion": "failure", "steps": [GATE]})
    )
    assert standalone["units"] == 1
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
    assert report["units"] == 1
    empty = load().summarize(
        summary({"job_id": 62, "name": AGGREGATE, "conclusion": "failure", "steps": [GATE]},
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
        "tests/integration/test_b.py::test_four[repeatable read]",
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


def test_jobs_pages_use_the_api_envelope():
    pages = [
        {"total_count": 2, "jobs": [{"id": 1, "run_attempt": 2}, {"id": 2, "run_attempt": 1}]},
        {"total_count": 2, "jobs": [{"id": 3, "run_attempt": 2}]},
    ]
    rows = load().jobs_from_pages(pages, 2)
    assert [row["id"] for row in rows] == [1, 3]
    try:
        load().jobs_from_pages([{"total_count": 0}], 2)
    except ValueError as exc:
        assert str(exc) == "jobs_page_invalid"
    else:
        raise AssertionError("a page without a jobs array was accepted")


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


def test_partial_evidence_cannot_confirm_acceptance():
    value = summary(job(91, "shard (1)", tests=["t/a.py::test_one"],
                        selection={"t/a.py::test_one": "not_selected"}))
    value["evidence"] = {"pr_selection": True, "same_sha_success": False}
    report = load().summarize(value)
    assert report["evidence_complete"] is False
    assert report["sc007_confirmed"] is False
    assert report["jobs"][0]["primary_class"] == "pr_gap"
