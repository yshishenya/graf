"""Offline contract for the release driver's event recorder (no driver or gh)."""

import concurrent.futures
import fcntl
import importlib.util
import json
from pathlib import Path
import stat
import subprocess
import sys
import time

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "release_timing.py"
VERSION = "2099.12.09.1"
KEY = "4102444800-123"
BASE = Path(".dev/release")
TIMING = BASE / f"release-timing-{VERSION}.json"
LOG = BASE / f"driver-{VERSION}.log"


def emit(repo, *args, key=KEY, version=VERSION, ok=True, timeout=10):
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), version, key, *args],
        cwd=repo,
        env={"PATH": "", "HOME": str(repo)},
        capture_output=True,
        timeout=timeout,
    )
    assert proc.stdout == proc.stderr == b""
    assert (proc.returncode == 0) == ok


def rows(repo):
    data = json.loads((repo / TIMING).read_bytes())
    assert data["version"] == VERSION
    return data["invocations"]


@pytest.fixture
def timing(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("release_timing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.chdir(tmp_path)
    return module


def test_ci_clock_stops_before_classification(tmp_path, monkeypatch, timing):
    # Drive the same entry point with a deterministic clock, without sleeping.
    for now, event in [
        (100, "start"),
        (101, "step-start ci"),
        (103, "ci-start 707 1"),
        (113, "ci-end 17"),
        (130, "ci-job 37 infrastructure runner_shutdown"),
        (131, "ci-job 38 derived aggregate_check"),
        (150, "ci-decision started infrastructure"),
        (151, "ci-start 707 2"),
        (171, "ci-end 0"),
        (172, "step-done ci"),
        (175, "finish 0 stopped"),
    ]:
        monkeypatch.setattr(timing.time, "time", lambda: now)
        assert timing.main([VERSION, KEY, *event.split()]) == 0
    (inv,) = rows(tmp_path)
    assert (inv["started_at"], inv["finished_at"], inv["exit_code"], inv["outcome"]) == (
        100,
        175,
        0,
        "stopped",
    )
    ci = inv["ci"]
    assert (ci["run_id"], ci["attempts"], ci["reruns"]) == (707, 2, 1)
    failed, passed = ci["attempt_timings"]
    assert (
        failed["attempt"],
        failed["started_at"],
        failed["finished_at"],
        failed["duration_seconds"],
        failed["watch_exit"],
        failed["status"],
    ) == (1, 103, 113, 10, 17, "failed")
    assert failed["jobs"] == [
        {"job_id": 37, "role": "infrastructure", "reason": "runner_shutdown"},
        {"job_id": 38, "role": "derived", "reason": "aggregate_check"},
    ]
    assert failed["decision"] == {"action": "started", "reason": "infrastructure"}
    assert (passed["duration_seconds"], passed["watch_exit"], passed["status"]) == (20, 0, "done")
    journal = (tmp_path / LOG).read_text()
    for line in [
        "release_ci_rerun=started",
        "runner_shutdown",
        "release_step=ci duration_seconds=71 status=done",
        f"release_result=stopped after=ci version={VERSION} total_duration_seconds=75",
    ]:
        assert line in journal


def test_nested_steps_resume_and_file_modes(tmp_path):
    emit(tmp_path, "start")
    (tmp_path / LOG).chmod(0o644)
    (tmp_path / TIMING).chmod(0o644)
    with (tmp_path / TIMING).open() as old_inode:
        emit(tmp_path, "step-start", "publish")
        assert json.load(old_inode)["invocations"][0]["steps"] == []  # atomic replacement
    emit(tmp_path, "step-start", "publish")
    emit(tmp_path, "step-done", "publish:app-attach")
    emit(tmp_path, "step-start", "publish")
    emit(tmp_path, "step-done", "publish:appcast")
    emit(tmp_path, "step-done", "publish")
    emit(tmp_path, "finish", "0", "pass")
    (first,) = rows(tmp_path)
    assert [step["name"] for step in first["steps"]] == ["publish", "publish:app-attach", "publish:appcast"]
    assert all(step["status"] == "done" for step in first["steps"])
    old_log = (tmp_path / LOG).read_bytes()
    key = "4102444900-321"
    emit(tmp_path, "start", key=key)
    emit(tmp_path, "step-start", "deploy", key=key)
    emit(tmp_path, "step-done", "deploy:dry-run", key=key)
    emit(tmp_path, "finish", "0", "stopped", key=key)
    assert rows(tmp_path)[0] == first
    assert (tmp_path / LOG).read_bytes().startswith(old_log)
    assert set((tmp_path / BASE).iterdir()) == {tmp_path / TIMING, tmp_path / LOG}
    for path in (TIMING, LOG):
        assert stat.S_IMODE((tmp_path / path).stat().st_mode) == 0o600


def test_interrupt_closes_only_unfinished_measurements(tmp_path):
    for event in ["start", "step-start ci", "ci-start 807 1", "finish 130 failed"]:
        emit(tmp_path, *event.split())
    (inv,) = rows(tmp_path)
    assert inv["exit_code"] == 130 and inv["outcome"] == "failed"
    (attempt,) = inv["ci"]["attempt_timings"]
    assert attempt["watch_exit"] is None  # interrupted watch never returned a code
    for row in [inv["steps"][0], attempt]:
        assert row["status"] == "failed" and row["duration_seconds"] >= 0
        assert row["finished_at"] == inv["finished_at"]


def test_interleaved_writers_keep_their_own_history(tmp_path):
    keys = [f"4102444800-{i}" for i in range(1, 9)]

    def record(key):
        for event in (
            "start",
            "step-start prep",
            "step-done prep:sync",
            "step-start ci",
            f'ci-start {key.split("-")[1]} 1',
            "ci-end 1",
            "ci-decision declined unknown",
            "finish 1 failed",
        ):
            emit(tmp_path, *event.split(), key=key)

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(keys)) as pool:
        list(pool.map(record, keys))
    invocations = rows(tmp_path)
    assert {inv["id"] for inv in invocations} == set(keys) and len(invocations) == len(keys)
    for inv in invocations:
        assert inv["ci"]["run_id"] == int(inv["id"].split("-")[1])
        assert [step["status"] for step in inv["steps"]] == ["done", "failed"]
        assert inv["ci"]["attempt_timings"][0]["decision"] == {"action": "declined", "reason": "unknown"}
    journal = (tmp_path / LOG).read_text().splitlines()
    for key in keys:
        own = [line for line in journal if line.endswith(f"invocation={key}")]
        assert len(own) == 9 and any("release_result=failed" in line for line in own)


def test_slow_disk_flush_does_not_make_other_writers_time_out(tmp_path, monkeypatch, timing):
    # On a loaded runner the flush to disk takes hundreds of milliseconds. It used to run inside
    # the log lock, so eight simultaneous writers queued behind it and the last ones gave up
    # after the 2 s lock limit. The limit is unchanged; the flush now runs after the lock.
    real_fsync = timing.os.fsync

    def slow_fsync(fd):
        time.sleep(0.4)
        return real_fsync(fd)

    monkeypatch.setattr(timing.os, "fsync", slow_fsync)
    keys = [f"4102444800-{i}" for i in range(1, 9)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(keys)) as pool:
        codes = list(pool.map(lambda key: timing.main([VERSION, key, "start"]), keys))
    assert codes == [0] * len(keys)
    assert {inv["id"] for inv in rows(tmp_path)} == set(keys)


@pytest.mark.parametrize(("failures", "code"), [(3, 0), (99, 1)])
def test_creating_open_retries_spurious_enoent(tmp_path, monkeypatch, timing, failures, code):
    # macOS can answer openat(O_CREAT) with ENOENT while another writer creates
    # the same new name. Retry that, but still fail quietly if it never clears.
    real_open = timing.os.open
    seen = []

    def flaky(path, flags, *args, **kwargs):
        if path.startswith("driver-") and len(seen) < failures:
            seen.append(path)
            raise FileNotFoundError(2, "No such file or directory", path)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(timing.os, "open", flaky)
    assert timing.main([VERSION, KEY, "start"]) == code
    assert len(seen) == min(failures, 16)
    assert (tmp_path / TIMING).exists() == (code == 0)


def test_busy_log_times_out_quietly_and_preserves_history(tmp_path):
    emit(tmp_path, "start")
    paths = [tmp_path / p for p in (TIMING, LOG)]
    before = [p.read_bytes() for p in paths]
    with (tmp_path / LOG).open("ab") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        emit(tmp_path, "step-start", "ci", ok=False, timeout=4)
    assert [p.read_bytes() for p in paths] == before
    emit(tmp_path, "step-start", "ci")


@pytest.mark.parametrize("path", [Path(".dev"), BASE, LOG, TIMING])
def test_symlinks_are_not_followed(tmp_path, path):
    repo = tmp_path / "repo"
    link = repo / path
    link.parent.mkdir(parents=True)
    target = tmp_path / "outside"
    if path in (LOG, TIMING):
        target.write_bytes(b"untouched")
    else:
        target.mkdir()
    link.symlink_to(target)
    emit(repo, "start", ok=False)
    assert link.is_symlink()
    if target.is_file():
        assert target.read_bytes() == b"untouched"
    else:
        assert list(target.iterdir()) == []


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{",
        b"{}",
        b"null",
        json.dumps({"version": VERSION, "invocations": [{}]}).encode(),
        json.dumps({"version": "2099.01.01.1", "invocations": []}).encode(),
    ],
)
def test_unreadable_or_invalid_history_is_never_reset(tmp_path, raw):
    (tmp_path / BASE).mkdir(parents=True)
    (tmp_path / TIMING).write_bytes(raw)
    (tmp_path / LOG).write_bytes(b"previous entry\n")
    emit(tmp_path, "start", ok=False)
    assert (tmp_path / TIMING).read_bytes() == raw
    assert (tmp_path / LOG).read_bytes() == b"previous entry\n"


def test_damaged_step_is_not_closed_or_copied_into_journal(tmp_path):
    emit(tmp_path, "start")
    emit(tmp_path, "step-start", "prep")
    path = tmp_path / TIMING
    data = json.loads(path.read_text())
    data["invocations"][0]["steps"][0]["name"] = "/unexpected/private-name"
    path.write_text(json.dumps(data))
    before = path.read_bytes(), (tmp_path / LOG).read_bytes()
    emit(tmp_path, "finish", "1", "failed", ok=False)
    assert (path.read_bytes(), (tmp_path / LOG).read_bytes()) == before


def test_unwritable_destination_fails_silently(tmp_path):
    (tmp_path / ".dev").write_text("not a directory")
    emit(tmp_path, "start", ok=False)
    assert (tmp_path / ".dev").read_text() == "not a directory"


def test_failed_atomic_replace_preserves_previous_files(timing, monkeypatch):
    assert timing.main([VERSION, KEY, "start"]) == 0
    before = TIMING.read_bytes(), LOG.read_bytes()

    def fail(*args, **kwargs):
        raise OSError("simulated storage error")

    monkeypatch.setattr(timing.os, "replace", fail)
    assert timing.main([VERSION, KEY, "step-start", "prep"]) != 0
    assert (TIMING.read_bytes(), LOG.read_bytes()) == before
    assert set(BASE.iterdir()) == {TIMING, LOG}


def test_invalid_events_leave_both_files_unchanged(tmp_path):
    for event in ("start", "step-start ci", "ci-start 707 1", "ci-end 9"):
        emit(tmp_path, *event.split())
    before = [(tmp_path / path).read_bytes() for path in (TIMING, LOG)]
    for event in [
        ("ci-job", "12", "unknown", "secret"),
        ("ci-job", "12", "derived", "/private/path"),
        ("ci-job", "12\n", "derived", "unknown"),
        ("ci-decision", "declined", "raw stderr"),
        ("ci-decision", "declined", "x\n"),
        ("step-start", "/private/path"),
        ("step-done", "deploy"),
        ("ci-start", "708", "2"),
        ("finish", "999", "failed"),
        ("start",),
        ("start", "stdout"),
        ("private-output",),
    ]:
        emit(tmp_path, *event, ok=False)
    emit(tmp_path, "finish", "0", "pass", key="4102444800-999", ok=False)
    emit(tmp_path, "start", key="../../private", ok=False)
    emit(tmp_path, "start", version="../private", ok=False)
    assert [(tmp_path / path).read_bytes() for path in (TIMING, LOG)] == before


def test_deploy_substeps_are_typed_and_optional_for_old_journals(tmp_path):
    # A journal written before deploy metering must stay readable and gain the
    # optional collection only when a new event arrives.
    (tmp_path / BASE).mkdir(parents=True)
    legacy = {
        "version": VERSION,
        "invocations": [
            {
                "id": KEY,
                "started_at": 100,
                "finished_at": 200,
                "outcome": "pass",
                "exit_code": 0,
                "steps": [
                    {
                        "name": "deploy:execute",
                        "started_at": 110,
                        "finished_at": 190,
                        "duration_seconds": 80,
                        "status": "done",
                    }
                ],
                "ci": {"run_id": None, "attempts": 0, "reruns": 0, "attempt_timings": []},
            }
        ],
    }
    (tmp_path / TIMING).write_text(json.dumps(legacy))
    emit(tmp_path, "finish", "0", "pass", ok=False)
    assert rows(tmp_path) == legacy["invocations"]

    key = "4102445000-500"
    emit(tmp_path, "start", key=key)
    emit(tmp_path, "step-start", "deploy", key=key)
    emit(tmp_path, "deploy-source", "build", key=key)
    for name, seconds in [
        ("release_images_prepare", 61),
        ("backup", 12),
        ("migration", 7),
        ("post_deploy_prepare", 9),
        ("post_deploy_verify", 33),
        ("deploy_total", 231),
    ]:
        emit(tmp_path, "deploy-step", name, str(seconds), key=key)
    emit(tmp_path, "step-done", "deploy:execute", key=key)
    emit(tmp_path, "finish", "0", "pass", key=key)
    first, second = rows(tmp_path)
    assert first == legacy["invocations"][0]
    assert second["deploy"] == {
        "source": "build",
        "steps": [
            {"name": "release_images_prepare", "seconds": 61},
            {"name": "backup", "seconds": 12},
            {"name": "migration", "seconds": 7},
            {"name": "post_deploy_prepare", "seconds": 9},
            {"name": "post_deploy_verify", "seconds": 33},
            {"name": "deploy_total", "seconds": 231},
        ],
    }
    journal = (tmp_path / LOG).read_text()
    assert "release_image_source=build" in journal
    assert "release_deploy_step=migration duration_seconds=7" in journal


def test_deploy_measurements_reject_duplicates_names_and_bounds(tmp_path):
    emit(tmp_path, "start")
    emit(tmp_path, "step-start", "deploy")
    emit(tmp_path, "deploy-step", "backup", "5")
    before = [(tmp_path / path).read_bytes() for path in (TIMING, LOG)]
    for event in [
        ("deploy-step", "backup", "6"),  # duplicate name
        ("deploy-step", "raw_log", "5"),  # not a closed name
        ("deploy-step", "backup", "86401"),  # beyond the bound
        ("deploy-step", "backup", "5.5"),
        ("deploy-source", "tag"),
        ("deploy-source", "build\n"),
    ]:
        emit(tmp_path, *event, ok=False)
    assert [(tmp_path / path).read_bytes() for path in (TIMING, LOG)] == before
    emit(tmp_path, "deploy-source", "cache")
    after_source = [(tmp_path / path).read_bytes() for path in (TIMING, LOG)]
    emit(tmp_path, "deploy-source", "build", ok=False)  # source is recorded once
    assert [(tmp_path / path).read_bytes() for path in (TIMING, LOG)] == after_source
    emit(tmp_path, "finish", "0", "pass")
    (inv,) = rows(tmp_path)
    assert inv["deploy"] == {"source": "cache", "steps": [{"name": "backup", "seconds": 5}]}


def test_ready_and_image_steps_are_typed(tmp_path):
    # The driver names these steps; an undeclared name would silently switch the
    # whole journal off right after the decision and lose the deploy timings.
    for event in ["start", "step-start images", "step-done images:prepare",
                  "step-start ready", "step-done ready:record",
                  "step-start deploy", "step-done deploy:ready", "finish 0 pass"]:
        emit(tmp_path, *event.split())
    (inv,) = rows(tmp_path)
    assert [step["name"] for step in inv["steps"]] == [
        "images:prepare", "ready:record", "deploy:ready"
    ]
    journal = (tmp_path / LOG).read_text()
    assert "release_step=images:prepare" in journal
    assert "release_step=ready:record" in journal


def test_draft_attach_steps_are_typed(tmp_path):
    # F302/T007: signing into the draft is a preparation step, the second draft
    # check a publication step; both must keep the journal on.
    for event in ["start", "step-start app-attach", "step-done app-attach:draft",
                  "step-start publish", "step-done publish:draft-check", "finish 0 pass"]:
        emit(tmp_path, *event.split())
    (inv,) = rows(tmp_path)
    assert [step["name"] for step in inv["steps"]] == ["app-attach:draft", "publish:draft-check"]
