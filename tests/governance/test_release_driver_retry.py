"""Run the actual driver, without a remote, release, real GitHub client or credentials."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VERSION = "2099.12.09.1"
CANDIDATE = "rc-fixture"
RUN = "12345"


@pytest.fixture
def sandbox(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for name in ("release.sh", "release_ci_retry.py", "release_timing.py"):
        shutil.copy2(ROOT / "scripts" / name, repo / "scripts" / name)
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    env = {
        "PATH": f'{bin_dir}:{os.environ["PATH"]}',
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0",
        "FIXTURE": str(tmp_path),
        "PYTHONNOUSERSITE": "1",
        "LC_ALL": "C",
    }

    # No gh auth/SSH agent, system config, remote, or executable release/deploy helper.
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, env=env, text=True).strip()

    git("init", "-q")
    git("config", "user.name", "fixture")
    git("config", "user.email", "fixture@invalid")
    (repo / "CHANGELOG.md").write_text("<!-- Release features: F299 -->\n")
    git("add", "CHANGELOG.md")
    git("commit", "-qm", "fixture")
    git("tag", "v2099.01.01.1")
    env["FIXTURE_SHA"] = git("rev-parse", "HEAD")
    cand = repo / ".dev/release/candidates"
    cand.mkdir(parents=True)
    (cand / "rc-fixture.json").write_text(json.dumps({"candidate_id": CANDIDATE, "status": "frozen"}))
    fake = bin_dir / "gh"
    fake.write_text(
        f"#!{sys.executable}\n"
        + (Path(__file__).with_name("fixtures") / "feature_299" / "fake_gh.py").read_text()
    )
    fake.chmod(0o755)
    sleep = bin_dir / "sleep"
    sleep.write_text("#!/bin/sh\nexit 0\n")
    sleep.chmod(0o755)
    return repo, env


def command():
    return [
        "bash",
        "scripts/release.sh",
        "--no-app",
        "--from",
        "ci",
        "--stop-after",
        "ci",
        VERSION,
    ]


def execute(sandbox, scenario):
    repo, env = sandbox
    return subprocess.run(
        command(),
        cwd=repo,
        env=dict(env, SCENARIO=scenario),
        text=True,
        capture_output=True,
        timeout=35,
    )


def calls(sandbox):
    return [json.loads(line) for line in (Path(sandbox[1]["FIXTURE"]) / "calls").read_text().splitlines()]


def records(repo):
    base = repo / ".dev/release"
    return (
        (base / f"driver-{VERSION}.log").read_text(),
        json.loads((base / f"release-timing-{VERSION}.json").read_text())["invocations"],
    )


@pytest.mark.parametrize(
    ("scenario", "watches", "reruns", "status"),
    [
        ("success", 1, 0, 0),
        ("infra_twice", 3, 2, 0),
        ("infra_always", 3, 2, 17),
        ("product", 1, 0, 17),
        ("mixed", 1, 0, 17),
        ("unreadable", 1, 0, 17),
        ("wrong_candidate", 1, 0, 17),
        ("in_progress", 1, 0, 17),
    ],
)
def test_release_full_lifecycle(sandbox, scenario, watches, reruns, status):
    repo, _ = sandbox
    result = execute(sandbox, scenario)
    assert result.returncode == status, (result.stdout, result.stderr)
    invoked = calls(sandbox)
    assert sum(c[:2] == ["workflow", "run"] for c in invoked) == 1
    assert [c for c in invoked if c[:2] == ["run", "rerun"]] == [["run", "rerun", RUN, "--failed"]] * reruns
    assert [c for c in invoked if c[:2] == ["run", "watch"]] == [
        ["run", "watch", RUN, "--exit-status", "--interval", "60"]
    ] * watches
    evidence = repo / f".dev/ci-evidence/authoritative-{CANDIDATE}.json"
    assert evidence.exists() == (status == 0)
    if status == 0:
        assert json.loads(evidence.read_text()) == {"fixture": "authoritative"}
    else:
        assert "release_ci_rerun=declined reason=" in result.stdout
        assert (repo / ".dev/release/candidates/.rc-fixture.json.abandoned.json").is_file()
    if scenario == "success":
        assert [c[:2] for c in invoked] == [
            ["release", "list"],
            ["release", "view"],
            ["workflow", "run"],
            ["run", "list"],
            ["run", "watch"],
            ["run", "download"],
        ]
    assert "FIXTURE_PRIVATE_OUTPUT" in result.stderr  # still visible in the terminal, never on disk
    journal, rows = records(repo)
    assert "FIXTURE_PRIVATE_OUTPUT" not in journal + json.dumps(rows)
    inv = rows[-1]
    assert inv["ci"]["attempts"] == watches and inv["ci"]["reruns"] == reruns
    assert inv["steps"][-1]["duration_seconds"] >= 0
    assert inv["steps"][-1]["status"] == ("failed" if status else "done")
    assert inv["outcome"] == ("failed" if status else "stopped") and inv["exit_code"] == status
    assert "release_step=ci" in journal
    if reruns:
        assert "release_ci_rerun=started" in journal and "runner_not_acquired" in journal
    if scenario == "infra_always":
        final_attempt = inv["ci"]["attempt_timings"][-1]
        assert final_attempt["decision"] == {"action": "declined", "reason": "rerun_limit"}
        assert {j["role"] for j in final_attempt["jobs"]} == {"derived", "infrastructure"}


def test_help_and_resume(sandbox):
    repo, env = sandbox
    help_result = subprocess.run(
        ["bash", "scripts/release.sh", "--help"],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "driver-" in help_result.stdout and "release-timing-" in help_result.stdout
    assert not list((repo / ".dev/release").glob("*.log"))
    for _ in range(2):
        r = execute(sandbox, "success")
        assert r.returncode == 0, (r.stdout, r.stderr)
    assert len(records(repo)[1]) == 2


@pytest.mark.parametrize("version_first", [False, True], ids=["version-last", "version-first"])
def test_stop_after_value_is_not_read_as_version(sandbox, version_first):
    """The step name after --stop-after must be consumed with it, wherever the version sits."""
    repo, env = sandbox
    options = ["--no-app", "--from", "ci", "--stop-after", "ci"]
    args = [VERSION, *options] if version_first else [*options, VERSION]
    result = subprocess.run(
        ["bash", "scripts/release.sh", *args],
        cwd=repo,
        env=dict(env, SCENARIO="success"),
        text=True,
        capture_output=True,
        timeout=35,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "version must look like" not in result.stderr
    journal, rows = records(repo)
    assert "release_step=ci" in journal
    assert rows[-1]["outcome"] == "stopped"
    assert rows[-1]["steps"][-1]["name"].partition(":")[0] == "ci"


@pytest.mark.parametrize(("scenario", "expected"), [("success", 0), ("product", 17)])
def test_broken_journal_cannot_change_release_result(sandbox, scenario, expected):
    repo, _ = sandbox
    # The candidate directory is still valid, but this path cannot be opened as a journal.
    (repo / ".dev/release" / f"driver-{VERSION}.log").mkdir()
    r = execute(sandbox, scenario)
    assert r.returncode == expected, (r.stdout, r.stderr)
    assert r.stderr.count("не удалось записать журнал") == 1


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
def test_interrupted_watch_preserves_cleanup_and_records_failure(sandbox, sig):
    repo, env = sandbox
    proc = subprocess.Popen(
        command(),
        cwd=repo,
        env=dict(env, SCENARIO="interrupt"),
        start_new_session=True,
        # A test runner started with nohup or in the background passes on
        # "ignore HUP/INT", and bash cannot trap a signal that was ignored when
        # it started. The driver has to be tested with the normal dispositions.
        preexec_fn=lambda: [signal.signal(s, signal.SIG_DFL) for s in (signal.SIGHUP, signal.SIGINT)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        ready = Path(env["FIXTURE"]) / "watching"
        deadline = time.monotonic() + 15
        while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists()
        os.killpg(proc.pid, sig)
        out, err = proc.communicate(timeout=10)
        assert proc.returncode == 128 + sig, (out, err)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
    assert (repo / ".dev/release/candidates/.rc-fixture.json.abandoned.json").is_file()
    assert records(repo)[1][-1]["outcome"] == "failed"
    assert not [c for c in calls(sandbox) if c[:2] == ["run", "rerun"]]
