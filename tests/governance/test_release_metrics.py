"""Offline contract for the read-only release-path report."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys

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


def test_first_attempt_share_counts_retries_as_misses():
    snapshot = {
        "observed_at": "2026-12-10T00:00:00Z",
        "releases": [],
        "commits": [],
        "full_runs": [
            {"run_id": 1, "attempts": [
                {"number": 1, "status": "failure", "created_at": "2026-12-01T00:00:00Z",
                 "finished_at": "2026-12-01T00:10:00Z"},
                {"number": 2, "status": "success", "created_at": "2026-12-01T00:20:00Z",
                 "finished_at": "2026-12-01T00:30:00Z"},
            ]},
            {"run_id": 2, "attempts": [
                {"number": 1, "status": "success", "created_at": "2026-12-02T00:00:00Z",
                 "finished_at": "2026-12-02T00:10:00Z"},
            ]},
            {"run_id": 3, "attempts": [
                {"number": 1, "status": "cancelled", "manual_cancel": True,
                 "created_at": "2026-12-03T00:00:00Z", "finished_at": "2026-12-03T00:01:00Z"},
            ]},
            {"run_id": 4, "attempts": [
                {"number": 1, "status": "cancelled",
                 "created_at": "2026-12-04T00:00:00Z", "finished_at": "2026-12-04T00:01:00Z"},
            ]},
        ],
    }
    result = load().ci_reliability(snapshot)
    # run 1 fails (retry does not repair it), run 2 succeeds, run 3 is excluded,
    # run 4 is an unknown cancel and counts as a miss.
    assert (result["first_attempts"], result["first_successes"]) == (3, 1)
    assert result["first_attempt_share"] == 0.333
    assert result["manual_cancels_excluded"] == 1
    assert result["unknown_cancels_counted_as_miss"] == 1
    assert result["confirmed"] is False
    assert load().ci_reliability({"full_runs": []})["first_attempt_share"] is None
