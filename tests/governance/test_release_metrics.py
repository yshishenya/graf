"""Offline contract for the read-only release-path report."""

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "release_metrics.py"
FIXTURE = Path(__file__).with_name("fixtures") / "f301" / "release-events.json"


def load():
    spec = importlib.util.spec_from_file_location("release_metrics", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def report(tmp_path):
    return load().build_report(json.loads(FIXTURE.read_text(encoding="utf-8")), str(tmp_path))


def test_lead_time_and_pending_changes_are_separate(report):
    path = report["release_path"]
    first, second = path["releases"]
    assert [(item["sha"][0], item["hours"]) for item in first["changes"]] == [("1", 12.0)]
    assert [(item["sha"][0], item["hours"]) for item in second["changes"]] == [("2", 6.0)]
    assert first["runtime_verified"] is True and second["runtime_verified"] is False
    assert [(item["sha"][0], item["hours"], item["status"]) for item in path["pending"]] == [
        ("5", 184.0, "pending"),
        ("3", 24.0, "pending"),
    ]
    # Membership follows the frozen source revision: commit 5 merged after the
    # source but before publication is not part of the release.
    assert second["membership"] == "source_sha"
    # A commit without a timestamp is counted as unknown, never as zero.
    assert path["unknown_commits"] == 1
    assert path["lead_hours"] == {"value": 12.0, "n": 2, "provisional": True}
    assert path["release_intervals_hours"]["value"] == 48.0


def test_retry_and_missing_values_are_not_flattened(report):
    first, second = report["full_ci"]["runs"]
    assert first["total_minutes"] == 50.0  # first attempt start to last attempt end
    assert [(row["number"], row["duration_minutes"]) for row in first["attempts"]] == [
        (1, 20.0),
        (2, 20.0),
    ]
    job = first["jobs"][0]
    assert (job["queue_minutes"], job["work_minutes"]) == (5.0, 15.0)
    missing = first["jobs"][2]
    assert missing["queue_minutes"] is None and missing["work_minutes"] is None
    assert missing["conclusion"] == "cancelled"
    assert second["total_minutes"] is None  # unfinished run has no duration
    assert report["full_ci"]["unknown"] == {"attempts": 1, "jobs": 1}
    assert first["attempts"][0]["diagnostic"]["status"] == "missing"
    assert second["attempts"][0]["diagnostic"]["status"] == "pending"
    assert not report["full_ci"]["diagnostics_complete"]
    assert "diagnostic=missing" in load().text(report)


@pytest.mark.parametrize("problem", [
    "available", "missing", "expired", "duplicate", "foreign", "wrong_attempt", "bad_digest",
    "bad_zip", "bad_schema", "missing_job", "extra_job", "unavailable", "incomplete", "wrong_workflow",
    "mixed_jobs", "missing_log_state", "wrong_classification", "duplicate_job", "wrong_sha",
    "missing_classification", "wrong_job_name", "wrong_conclusion",
])
def test_observer_archive_is_bound_to_attempt_and_keeps_known_failures(tmp_path, monkeypatch, capsys, run, problem):
    mod = load()
    run["jobs"] = [dict(run["jobs"][0], job_id=77)]
    run["attempts"] = run["attempts"][:1]
    source = dict(repository="yshishenya/graf", run_id=9001, sha=run["sha"], workflow="release-full",
                  attempt=2 if problem == "wrong_attempt" else 1, created_at="2026-12-02T10:00:00Z")
    failed = dict(job_id=77, name=run["jobs"][0]["name"], conclusion="failure", log_available=True,
                  failed_tests=["tests/t.py::test_x[MARKER]"])
    fresh = dict(schema_version=1, source=dict(source, attempt=1), complete=True,
                 jobs=[dict(failed, log_available=False, failed_tests=[])])
    fresh["classification"] = mod.failures.summarize(fresh)
    path = tmp_path / "current.json"
    path.write_text(json.dumps(fresh))
    if problem == "wrong_sha":
        source["sha"] = "e" * 40
    summary = dict(schema_version=1, source=source, complete=problem != "incomplete",
                   jobs=[] if problem == "missing_job" else [failed])
    if problem == "extra_job":
        summary["jobs"].append(dict(failed, job_id=78))
    if problem == "duplicate_job":
        summary["jobs"].append(failed)
    if problem == "mixed_jobs":
        run["jobs"].append(dict(run["jobs"][0], conclusion="success"))
    if problem == "missing_log_state":
        failed.pop("log_available")
    if problem == "wrong_job_name":
        failed["name"] = "unknown"
    if problem == "wrong_conclusion":
        failed["conclusion"] = "cancelled"
    summary["classification"] = mod.failures.summarize(summary)
    if problem == "missing_classification":
        summary.pop("classification")
    if problem == "wrong_classification":
        summary["classification"]["unknown_units"] = 0
    if problem == "bad_schema":
        summary["schema_version"] = 10
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("full-failure-summary.json", json.dumps(summary))
    raw = b"MARKER" if problem == "bad_zip" else archive.getvalue()
    owner = dict(id=15, head_sha="a" * 40, head_branch="master", head_repository_id=9, repository_id=9)
    artifact = dict(id=101, name="graf-full-failure-summary-9001-1", workflow_run=owner,
                    expired=problem == "expired", expires_at="2099-12-10T01:00:00Z", size_in_bytes=len(raw),
                    digest="sha256:" + hashlib.sha256(raw).hexdigest())
    if problem == "bad_digest":
        artifact["digest"] = "sha256:" + "e" * 64
    observer = dict(id=15, name="full-failure-report", path=".github/workflows/full-failure-report.yml",
                    event="workflow_run", head_branch="master", head_sha=owner["head_sha"],
                    repository=dict(full_name="yshishenya/graf", id=9), status="completed", conclusion="success",
                    head_repository=dict(full_name="yshishenya/graf", id=9))
    if problem == "foreign":
        observer["head_repository"]["full_name"] = "other/graf"
    if problem == "wrong_workflow":
        observer["path"] = ".github/workflows/other.yml"

    def api(*args, **kwargs):
        assert args[0] == "api" and "--method" not in args
        url = args[-1]
        if problem == "unavailable":
            raise OSError("MARKER")
        if url.endswith("/actions/artifacts/101/zip"):
            return raw
        if url.endswith("/actions/runs/15"):
            return json.dumps(observer).encode()
        assert "artifacts?name=graf-full-failure-summary-9001-1&" in url
        rows = {"missing": [], "duplicate": [artifact, dict(artifact, id=102)]}.get(problem, [artifact])
        return json.dumps(dict(total_count=len(rows), artifacts=rows)).encode()

    monkeypatch.setattr(mod.failures, "gh_read", api)
    result = mod.main(["--check-observer", str(path)])
    output = capsys.readouterr()
    assert "MARKER" not in output.err
    if problem == "missing":
        assert result == 0 and output.out == "archive=publish\n"
    elif problem in ("available", "mixed_jobs"):
        assert result == 0 and output.out == "archive=preserve\n"
    else:
        assert result == 1 and not output.out
    snapshot = {"full_runs": [run]}
    report = mod.build_report(snapshot, tmp_path, fetch_failures=True)
    diag = report["full_ci"]["runs"][0]["attempts"][0]["diagnostic"]
    assert diag["units"] == diag["unknown_units"] == 1
    assert "MARKER" not in json.dumps(report)
    assert report["full_ci"]["diagnostics_complete"] is (problem == "available")
    if problem == "available":
        assert diag["status"] == "available" and diag["artifact_id"] == 101
        assert diag["logs_available"] == 1
        assert diag["jobs"][0]["causes"][0]["evidence"] == "pr_selection_unconfirmed"
        cached = mod.build_report(snapshot, tmp_path)["full_ci"]["runs"][0]["attempts"][0]["diagnostic"]
        assert cached["status"] == "cached" and cached["units"] == 1
        assert "MARKER" not in json.dumps(cached)
        artifact["expired"] = True
        live = mod.build_report(snapshot, tmp_path, fetch_failures=True)
        assert live["full_ci"]["runs"][0]["attempts"][0]["diagnostic"]["status"] == "expired"
    else:
        assert diag["status"] == {
            "expired": "expired", "missing": "missing", "duplicate": "duplicate", "unavailable": "unavailable",
            "incomplete": "incomplete", "missing_job": "incomplete", "extra_job": "incomplete",
            "mixed_jobs": "incomplete", "missing_log_state": "incomplete", "duplicate_job": "incomplete",
            "missing_classification": "incomplete", "wrong_job_name": "incomplete", "wrong_conclusion": "incomplete",
        }.get(problem, "invalid")
        assert "sc007_confirmed" not in diag or not diag["sc007_confirmed"]
    assert all("MARKER" not in p.read_text() for p in tmp_path.rglob("*.json"))


def test_repeated_parent_preserves_success_and_only_publishes_new_attempts(monkeypatch):
    mod = load()
    archives = {}
    monkeypatch.setattr(mod, "observer_archive", lambda name: archives.get(name, ("missing", None)))
    for attempt, expected in [(1, "publish"), (1, "preserve"), (2, "publish"), (2, "preserve")]:
        source = dict(repository="yshishenya/graf", run_id=9001, sha="a" * 40, workflow="release-full",
                      attempt=attempt, created_at="2026-12-02T10:00:00Z")
        summary = dict(schema_version=1, source=source, complete=True, jobs=[])
        summary["classification"] = mod.failures.summarize(summary)
        assert mod.observer_action(summary) == expected
        archives[f"graf-full-failure-summary-9001-{attempt}"] = ("available", dict(summary=summary))
    incomplete = dict(summary, complete=False, source=dict(source, attempt=3))
    incomplete["classification"] = mod.failures.summarize(incomplete)
    with pytest.raises(ValueError):
        mod.observer_action(incomplete)


def test_driver_steps_and_substeps_come_from_the_journal(tmp_path, report):
    folder = tmp_path / ".dev" / "release"
    folder.mkdir(parents=True)
    (folder / "release-timing-2026.12.09.1.json").write_text(
        json.dumps(
            {
                "version": "2026.12.09.1",
                "invocations": [
                    {
                        "id": "1-1",
                        "started_at": 0,
                        "finished_at": 10,
                        "outcome": "pass",
                        "exit_code": 0,
                        "steps": [
                            {
                                "name": "deploy:execute",
                                "started_at": 1,
                                "finished_at": 9,
                                "duration_seconds": 8,
                                "status": "done",
                            }
                        ],
                        "ci": {"run_id": None, "attempts": 0, "reruns": 0, "attempt_timings": []},
                        "deploy": {
                            "source": "cache",
                            "steps": [{"name": "migration", "seconds": 7}],
                        },
                    }
                ],
            }
        )
    )
    measured = load().driver_measurements(str(tmp_path))
    assert measured["unknown_steps"] == 0
    (inv,) = measured["invocations"]
    assert inv["image_source"] == "cache"
    assert inv["deploy_steps"] == [{"name": "migration", "seconds": 7}]
    assert report["driver"]["invocations"] == []  # an empty folder is not invented data


def test_cli_reports_missing_snapshot_without_a_traceback(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--snapshot", str(tmp_path / "absent.json")],
        capture_output=True,
        timeout=15,
    )
    assert proc.returncode == 1 and b"cannot read snapshot" in proc.stderr
    assert b"Traceback" not in proc.stderr


def test_explicit_membership_keeps_excluded_commits_pending():
    snapshot = {
        "observed_at": "2026-12-05T00:00:00Z",
        "releases": [
            {
                "tag": "v1",
                "published_at": "2026-12-03T00:00:00Z",
                "included_commits": ["a" * 40],
            }
        ],
        "commits": [
            {"sha": "a" * 40, "committed_at": "2026-12-01T00:00:00Z"},
            {"sha": "b" * 40, "committed_at": "2026-12-02T00:00:00Z"},
        ],
        "full_runs": [],
    }
    path = load().release_path(snapshot)
    assert [(item["sha"][0], item["status"]) for item in path["releases"][0]["changes"]] == [("a", "released")]
    assert [(item["sha"][0], item["status"]) for item in path["pending"]] == [("b", "pending")]


def test_overlapping_explicit_membership_counts_each_commit_once():
    snapshot = {
        "observed_at": "2026-12-05T00:00:00Z",
        "releases": [
            {"tag": "v1", "published_at": "2026-12-02T00:00:00Z", "included_commits": ["a" * 40]},
            {
                "tag": "v2",
                "published_at": "2026-12-04T00:00:00Z",
                "included_commits": ["a" * 40, "b" * 40],
            },
        ],
        "commits": [
            {"sha": "a" * 40, "committed_at": "2026-12-01T00:00:00Z"},
            {"sha": "b" * 40, "committed_at": "2026-12-03T00:00:00Z"},
        ],
        "full_runs": [],
    }
    path = load().release_path(snapshot)
    first, second = path["releases"]
    assert [item["sha"][0] for item in first["changes"]] == ["a"]
    assert [item["sha"][0] for item in second["changes"]] == ["b"]
    assert path["lead_hours"]["n"] == 2


def test_driver_phase_split_names_prepare_and_deploy(tmp_path, report) -> None:
    """A fast deploy behind a slow preparation must not look fast."""
    folder = tmp_path / "timings" / ".dev" / "release"
    folder.mkdir(parents=True)
    (folder / "release-timing-2026.12.10.4.json").write_text(
        json.dumps({"invocations": [{"id": "x", "outcome": "pass", "steps": [
            {"name": "train", "duration_seconds": 120, "status": "done"},
            {"name": "ci", "duration_seconds": 900, "status": "done"},
            {"name": "deploy:dry-run", "duration_seconds": 1, "status": "done"},
            {"name": "deploy:execute", "duration_seconds": 270, "status": "done"},
            {"name": "publish", "duration_seconds": 60, "status": "done"},
            {"name": "ready:record", "duration_seconds": None, "status": "done"},
        ]}]}),
        encoding="utf-8",
    )
    module = load()
    built = module.build_report(report, str(tmp_path / "timings"))
    phases = module.phase_seconds(built["driver"]["invocations"][0])
    assert phases == {"prepare_seconds": 1020, "deploy_seconds": 331, "unknown_phase_seconds": 1}


def test_draft_attach_counts_as_preparation(tmp_path, report) -> None:
    folder = tmp_path / "timings" / ".dev" / "release"
    folder.mkdir(parents=True)
    (folder / "release-timing-2026.12.11.1.json").write_text(
        json.dumps({"invocations": [{"id": "x", "outcome": "pass", "steps": [
            {"name": "app-attach:draft", "duration_seconds": 200, "status": "done"},
            {"name": "deploy:execute", "duration_seconds": 270, "status": "done"},
            {"name": "publish:draft-check", "duration_seconds": 2, "status": "done"},
        ]}]}),
        encoding="utf-8",
    )
    module = load()
    built = module.build_report(report, str(tmp_path / "timings"))
    phases = module.phase_seconds(built["driver"]["invocations"][0])
    assert phases == {"prepare_seconds": 200, "deploy_seconds": 272, "unknown_phase_seconds": 0}


@pytest.fixture
def run():
    return json.loads(FIXTURE.read_text())["full_runs"][0]


@pytest.mark.parametrize("keep_orphan", [False, True])
def test_missing_first_attempt_keeps_retry_duration_only(run, keep_orphan):
    run["attempts"].pop(0)
    run["jobs"] = run["jobs"][:2] if keep_orphan else run["jobs"][1:2]
    ci = load().full_runs({"full_runs": [run]})
    row = ci["runs"][0]
    assert row["total_minutes"] is None
    assert row["attempts"][0]["duration_minutes"] == 20
    assert ci["unknown"] == {"attempts": 1, "jobs": int(keep_orphan)}
    if keep_orphan:
        assert row["jobs"][0]["work_minutes"] is None


def test_duplicate_attempt_with_different_result_is_ambiguous(run):
    run["attempts"].append(dict(run["attempts"][1], status="failure"))
    ci = load().full_runs({"full_runs": [run]})
    row = ci["runs"][0]
    assert row["total_minutes"] is None
    assert len(row["attempts"]) == 2
    assert row["attempts"][1]["status"] == "unknown"
    assert row["jobs"][1]["queue_minutes"] is None
    assert ci["unknown"]["attempts"] == 1


def test_cancelled_component_does_not_confirm_success(report):
    row = report["full_ci"]["runs"][0]
    assert row["attempts"][1]["status"] == "unknown"
    assert row["total_minutes"] == 50


@pytest.mark.parametrize("runner_id", [0, None, False, -1, "0"])
def test_unconfirmed_runner_start_does_not_count_as_work(run, runner_id):
    job = run["jobs"][0]
    job.update(conclusion="cancelled", runner_id=runner_id, started_at=job["created_at"])
    run["jobs"][1]["runner_id"] = 42
    run["jobs"].pop()

    ci = load().full_runs({"full_runs": [run]})
    row = ci["runs"][0]
    cancelled, retry = row["jobs"]
    assert cancelled["conclusion"] == "cancelled"
    assert cancelled["queue_minutes"] is None and cancelled["work_minutes"] is None
    assert (retry["queue_minutes"], retry["work_minutes"]) == (0, 20)
    assert ci["unknown"] == {"attempts": 0, "jobs": 1}
    assert row["total_minutes"] == 50


def test_partial_retry_does_not_charge_inherited_work_twice(run):
    original, retry, _ = run["jobs"]
    original.update(name="Ubuntu static and governance full", conclusion="success", id=101)
    inherited = dict(original, id=202, attempt=2, created_at=retry["created_at"])
    run["jobs"] = [original, inherited, retry]

    ci = load().full_runs({"full_runs": [run]})
    first, carried, fresh = ci["runs"][0]["jobs"]
    assert (first["queue_minutes"], first["work_minutes"]) == (5, 15)
    assert carried["conclusion"] == "success"
    assert carried["queue_minutes"] is None and carried["work_minutes"] is None
    assert (fresh["queue_minutes"], fresh["work_minutes"]) == (0, 20)
    assert ci["unknown"] == {"attempts": 0, "jobs": 1}
    assert ci["runs"][0]["total_minutes"] == 50


def test_negative_durations_are_unknown_and_zero_queue_is_real(run):
    run["attempts"][0]["finished_at"] = "2026-12-02T09:59:00Z"
    run["jobs"][0]["started_at"] = "2026-12-02T09:58:00Z"
    run["jobs"][1]["completed_at"] = "2026-12-02T10:29:00Z"
    ci = load().full_runs({"full_runs": [run]})
    row = ci["runs"][0]
    assert row["total_minutes"] is None
    assert row["attempts"][0]["duration_minutes"] is None
    assert row["jobs"][0]["queue_minutes"] is None
    assert row["jobs"][1]["queue_minutes"] == 0
    assert row["jobs"][1]["work_minutes"] is None
    assert ci["unknown"] == {"attempts": 1, "jobs": 3}


def test_unresolved_source_and_reversed_time_do_not_enter_percentiles():
    snapshot = json.loads(FIXTURE.read_text())
    release = snapshot["releases"][1]
    release["source_sha"] = "a" * 40
    path = load().release_path(snapshot)
    assert path["releases"][1]["membership"] == "unknown"
    assert not path["releases"][1]["changes"]
    assert path["lead_hours"]["n"] == 1
    release["included_commits"] = ["3" * 40]
    path = load().release_path(snapshot)
    assert path["releases"][1]["changes"][0]["hours"] is None
    assert path["lead_hours"]["n"] == 1
    assert path["unknown_commits"] == 2


@pytest.mark.parametrize("raw", [
    "{", '{"invocations":[null]}', '{"invocations":[],"invocations":[]}',
    '{"invocations":[{"id":"1-1","steps":[{"name":"MARKER","duration_seconds":0,"status":"done"}]}]}',
    '{"invocations":[{"id":"1-1","steps":[],"deploy":{"steps":[{"name":"migration","seconds":3,"extra":"MARKER"}]}}]}',
])
def test_broken_or_untrusted_journal_is_visible_without_echo(tmp_path, raw):
    (tmp_path / "release-timing-2026.12.01.1.json").write_text(raw)
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--snapshot", str(FIXTURE), "--timings", str(tmp_path), "--json"],
        capture_output=True, timeout=10, check=True,
    )
    assert b"MARKER" not in proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["driver"]["invalid_journals"] == 1


def test_nested_publish_steps_count_elapsed_time_once(tmp_path):
    steps = [
        {"name": name, "started_at": start, "finished_at": end, "duration_seconds": end - start, "status": "done"}
        for name, start, end in [("publish", 10, 40), ("publish:draft-check", 12, 22), ("publish:appcast", 24, 29)]
    ]
    journal = {"invocations": [{"id": "1-1", "steps": steps}]}
    (tmp_path / "release-timing-2026.12.01.1.json").write_text(json.dumps(journal))
    module = load()
    report = module.build_report({}, tmp_path)
    inv = report["driver"]["invocations"][0]
    assert len(inv["steps"]) == 3
    assert module.phase_seconds(inv)["deploy_seconds"] == 30
    assert "deploy_seconds=30" in module.text(report)
    assert module.phase_seconds({"steps": inv["steps"][1:]})["deploy_seconds"] == 15


@pytest.mark.parametrize("wrong", [{"run_id": 9002}, {"head_sha": "a" * 40}, {"run_attempt": 2}])
def test_job_from_another_execution_cannot_contribute(run, wrong):
    run["jobs"][0].update(wrong)
    job = load().full_runs({"full_runs": [run]})["runs"][0]["jobs"][0]
    assert job["work_minutes"] is None and job["conclusion"] == "unknown"


def test_unlinked_job_for_a_later_attempt_invalidates_total(run):
    run["jobs"][2]["attempt"] = 3
    ci = load().full_runs({"full_runs": [run]})
    assert ci["runs"][0]["total_minutes"] is None
    assert ci["unknown"]["attempts"] == 1


def test_missing_journal_is_visible_in_text(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--snapshot", str(FIXTURE), "--timings", str(tmp_path)],
        capture_output=True, text=True, timeout=10, check=True,
    )
    assert "missing_journals=2" in proc.stdout
    assert "duration_minutes=нет данных" in proc.stdout
    assert "status=unknown duration_minutes=20.0" in proc.stdout
    assert "None" not in proc.stdout


def test_complete_history_and_partial_history_are_distinct(run):
    run["jobs"].pop()
    run["attempts"].reverse()
    ci = load().full_runs({"full_runs": [run]})
    assert ci["runs"][0]["total_minutes"] == 50
    assert ci["runs"][0]["attempts"][1]["status"] == "success"
    assert ci["unknown"] == {"attempts": 0, "jobs": 0}
    run["attempts"][0]["sha"] = "f" * 40
    bad = load().full_runs({"full_runs": [run]})
    assert bad["runs"][0]["total_minutes"] is None


def test_missing_source_never_assigns_changes_by_publication_time():
    snapshot = json.loads(FIXTURE.read_text())
    snapshot["releases"][0].pop("source_sha")
    result = load().release_path(snapshot)
    assert result["releases"][0]["membership"] == "unknown"
    assert result["releases"][0]["changes"] == []
    assert result["lead_hours"]["n"] == 1


def test_older_unlisted_commit_is_not_proven_by_source_time():
    snapshot = json.loads(FIXTURE.read_text())
    snapshot["commits"].append({"sha": "b" * 40, "committed_at": "2026-11-30T11:00:00Z"})
    path = load().release_path(snapshot)
    assert path["lead_hours"]["n"] == 2
    assert path["pending"][0]["status"] == "unknown"
    assert path["pending"][0]["hours"] is None
    assert path["unknown_commits"] == 2


def test_report_only_exports_recognized_metadata(tmp_path, run):
    run["jobs"][0].update(name="MARKER", conclusion="MARKER", attempt="MARKER")
    run["attempts"][0]["status"] = "MARKER"
    snapshot = {"full_runs": [run], "observed_at": "MARKER"}
    module = load()
    report = module.build_report(snapshot, tmp_path)
    assert "MARKER" not in json.dumps(report) + module.text(report)


def test_corrupt_ci_in_driver_is_not_a_valid_measurement(tmp_path):
    data = {"version": "2026.12.01.1", "invocations": [{"id": "1-1", "steps": [], "ci": {}}]}
    (tmp_path / "release-timing-2026.12.01.1.json").write_text(json.dumps(data))
    assert load().driver_measurements(tmp_path)["invalid_journals"] == 1


def test_unobserved_phase_is_distinct_from_zero_seconds():
    inv = {"steps": [{"name": "deploy:execute", "seconds": None}, {"name": "train", "seconds": 0}]}
    phases = load().phase_seconds(inv)
    assert phases["prepare_seconds"] == 0
    assert phases["deploy_seconds"] is None


def test_interrupted_deployment_lists_missing_migration(tmp_path):
    data = {"invocations": [{
        "id": "1-1", "outcome": "failed",
        "steps": [{"name": "deploy", "duration_seconds": 4, "status": "failed"}],
        "deploy": {"source": "build", "steps": [{"name": "backup", "seconds": 0}]},
    }]}
    (tmp_path / "release-timing-2026.12.01.1.json").write_text(json.dumps(data))
    module = load()
    report = module.build_report({}, tmp_path)
    inv = report["driver"]["invocations"][0]
    assert "migration" in inv["missing_deploy_steps"] and "backup" not in inv["missing_deploy_steps"]
    assert "deploy_step=migration seconds=нет данных" in module.text(report)
    assert "outcome=failed" in module.text(report)


def test_missing_publication_is_not_silently_skipped():
    snapshot = json.loads(FIXTURE.read_text())
    snapshot["releases"][0]["published_at"] = None
    path = load().release_path(snapshot)
    assert path["unknown_releases"] == 1
    assert path["lead_hours"]["n"] == 1


def test_latest_attempt_from_run_cannot_be_ignored(run):
    run["run_attempt"] = 3
    ci = load().full_runs({"full_runs": [run]})
    assert ci["runs"][0]["total_minutes"] is None
    assert ci["unknown"]["attempts"] == 1


def test_one_missing_journal_is_identified_by_version(tmp_path):
    data = {"invocations": [{"id": "1-1", "steps": []}]}
    (tmp_path / "release-timing-2026.12.01.1.json").write_text(json.dumps(data))
    module = load()
    report = module.build_report(json.loads(FIXTURE.read_text()), tmp_path)
    assert report["driver"]["missing_journals"] == 1
    assert "version=2026.12.03.1 journal=нет данных" in module.text(report)
