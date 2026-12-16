"""F307 orchestrator contract: caps, privacy of the output, cleanup and failure handling.

`docker` is replaced by a stub that answers per script name from canned files, so
no container, database or network is used.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).parents[4]
ORCHESTRATOR = REPO / "infra/scripts/run-post-deploy-playback-checks.sh"

DOCKER_STUB = r"""#!/usr/bin/env python3
import os, sys, time
from pathlib import Path

stub = Path(os.environ["STUB_DIR"])
argv = sys.argv[1:]
with (stub / "calls.log").open("a") as log:
    log.write(" ".join(argv) + "\n")
if any(a == "sh" for a in argv):
    sys.exit(0)
path = next((a for a in argv if a.endswith(".py")), None)
if path is None:
    sys.exit(0)
script = Path(path).name
key = script
if script == "post_deploy_playback_checks.py":
    key = argv[argv.index(path) + 1]
if script == "create_test_artifact.py":
    key = argv[argv.index(path) + 1].lstrip("-")
if key == "receive":
    sys.stdin.buffer.read()
sleep = stub / f"{key}.sleep"
if sleep.exists():
    time.sleep(float(sleep.read_text()))
out = stub / f"{key}.out"
if out.exists():
    sys.stdout.write(out.read_text())
sys.stderr.write("PRIVATE-STDERR https://signed.example/object?X-Amz-Signature=secret\n")
rc = stub / f"{key}.rc"
sys.exit(int(rc.read_text()) if rc.exists() else 0)
"""

GOOD = {
    "seed_smoke_identity.py": {"seed_result": "pass"},
    "issue_smoke_auth_session.py": {
        "X-Organization-Id": "o",
        "X-Workspace-Id": "w",
        "X-User-Id": "u",
        "X-Device-Id": "d",
    },
    "upload_test_artifact.py": {"meeting_id": "m-1", "session_id": "s-1"},
    "hold-retry": {"held": True},
    "observe": {
        "job_state": "ready",
        "trigger_kind": "reconcile",
        "canonical_count": 1,
        "attempt_residue": 0,
    },
    "range": {
        "full_status": 200,
        "full_headers_ok": True,
        "partial_status": 206,
        "partial_headers_ok": True,
        "past_end_status": 416,
        "anonymous_status": 401,
    },
    "snapshot": {
        "visible": True,
        "run_count": 2,
        "completed_has_timestamp": True,
        "active_legacy_respects_gate": True,
        "counters_reconcile": True,
    },
    "cleanup_smoke_auth_session.py": {"auth_cleanup_result": "pass"},
    "cleanup_smoke_artifacts.py": {"cleanup_result": "pass", "residue_records": []},
    "stream": {},
    "receive": {},
}


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    stub = tmp_path / "stub"
    stub.mkdir()
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text(DOCKER_STUB)
    docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
    for key, value in GOOD.items():
        (stub / f"{key}.out").write_text(json.dumps(value) + "\n")
    return os.environ | {
        "PATH": f"{docker.parent}:{os.environ['PATH']}",
        "STUB_DIR": str(stub),
        "TWOBRAIN_PRODUCTION_RELEASE_GATE": "1",
        "GRAF_POST_DEPLOY_STATE_FILE": str(tmp_path / "state"),
        "TMPDIR": str(tmp_path),
        "GRAF_RELEASE_IMAGE_OVERRIDE": "",
    }


def run(mode: str, env: dict[str, str], **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ORCHESTRATOR), mode],
        env=env | extra,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def calls(env: dict[str, str]) -> list[str]:
    path = Path(env["STUB_DIR"]) / "calls.log"
    return path.read_text().splitlines() if path.exists() else []


def set_stub(
    env: dict[str, str],
    key: str,
    *,
    out: object = None,
    rc: int | None = None,
    sleep: float | None = None,
):
    stub = Path(env["STUB_DIR"])
    if out is not None:
        (stub / f"{key}.out").write_text(out if isinstance(out, str) else json.dumps(out) + "\n")
    if rc is not None:
        (stub / f"{key}.rc").write_text(str(rc))
    if sleep is not None:
        (stub / f"{key}.sleep").write_text(str(sleep))


CLOSED_LINE = re.compile(
    r"^(post_deploy_prepare_result=(pass|fail)"
    r"|(automatic_retry|backfill_inventory|range_playback|normalization_cleanup)_(result=(pass|fail|not_applicable)|reason=[a-z_]+)"
    r"|post_deploy_(prepare_)?failed_steps=[a-z:0-9,]+"
    r"|post_deploy_checks_(seconds=[0-9]+|result=(pass|fail)))$"
)


def test_full_pass_prints_only_closed_lines_and_removes_everything(
    env: dict[str, str], tmp_path: Path
) -> None:
    prepared = run("--prepare", env)
    assert prepared.stdout.splitlines() == ["post_deploy_prepare_result=pass"]
    assert prepared.returncode == 0
    state = Path(env["GRAF_POST_DEPLOY_STATE_FILE"]).read_text()
    assert "prepare_ok=1" in state and "held=1" in state and "run_id=postdeploy-" in state

    verified = run("--verify", env)

    assert verified.returncode == 0, verified.stdout
    lines = verified.stdout.splitlines()
    assert lines[:4] == [
        "automatic_retry_result=pass",
        "backfill_inventory_result=pass",
        "range_playback_result=pass",
        "normalization_cleanup_result=pass",
    ]
    assert lines[-1] == "post_deploy_checks_result=pass"
    assert all(CLOSED_LINE.fullmatch(line) for line in lines)
    assert (
        "PRIVATE-STDERR"
        not in verified.stdout + verified.stderr + prepared.stdout + prepared.stderr
    )
    assert not Path(env["GRAF_POST_DEPLOY_STATE_FILE"]).exists()
    assert not list(tmp_path.glob("graf-post-deploy.*"))  # private work directory removed


def test_token_is_a_private_file_bound_to_the_exact_run_id_and_never_an_argument(
    env: dict[str, str],
) -> None:
    run("--prepare", env)
    run_id = re.search(r"run_id=(\S+)", Path(env["GRAF_POST_DEPLOY_STATE_FILE"]).read_text()).group(
        1
    )
    run("--verify", env)

    log = "\n".join(calls(env))
    assert f"--token-file /tmp/twobrain-rec-smoke-auth-token-{run_id}" in log
    assert " --token " not in log and "--token=" not in log
    assert re.fullmatch(r"postdeploy-\d{8}-\d{6}-[0-9a-f]{8}", run_id)
    # cleanup always names the exact run id
    assert any("cleanup_smoke_artifacts.py" in c and f"--run-id {run_id}" in c for c in calls(env))
    assert any(
        "cleanup_smoke_auth_session.py" in c and f"--run-id {run_id}" in c for c in calls(env)
    )


def test_a_failed_check_makes_verify_fail_but_still_cleans_up(env: dict[str, str]) -> None:
    run("--prepare", env)
    set_stub(env, "range", out={"error": "check_error"})

    verified = run("--verify", env)

    assert verified.returncode == 1
    assert "range_playback_result=fail" in verified.stdout
    assert "range_playback_reason=check_error" in verified.stdout
    assert "automatic_retry_result=pass" in verified.stdout
    assert verified.stdout.splitlines()[-1] == "post_deploy_checks_result=fail"
    assert any("cleanup_smoke_artifacts.py" in c for c in calls(env))


def test_a_failing_sub_step_is_named_with_its_exit_code_only(env: dict[str, str]) -> None:
    run("--prepare", env)
    set_stub(env, "range", out="", rc=7)

    verified = run("--verify", env)

    assert "post_deploy_failed_steps=range:7" in verified.stdout.splitlines()
    assert "PRIVATE-STDERR" not in verified.stdout and "signed.example" not in verified.stdout
    assert all(CLOSED_LINE.fullmatch(line) for line in verified.stdout.splitlines())


def test_a_step_that_hangs_is_cut_by_its_cap_and_reported_as_timeout(env: dict[str, str]) -> None:
    run("--prepare", env)
    set_stub(env, "snapshot", sleep=30)

    verified = run("--verify", env, GRAF_POST_DEPLOY_BUDGET_SECONDS="60")

    assert verified.returncode == 1
    assert "backfill_inventory_reason=timeout" in verified.stdout
    assert "automatic_retry_result=pass" in verified.stdout


def test_an_exhausted_budget_never_means_no_limit(env: dict[str, str]) -> None:
    state = Path(env["GRAF_POST_DEPLOY_STATE_FILE"])
    run_id = "postdeploy-20261215-000000-feedbeef"
    state.write_text(
        f"run_id={run_id}\nmeeting_id=m-1\nsession_id=s-1\nheld=1\nprepare_ok=1\nspent=100\n"
    )

    verified = run("--verify", env, GRAF_POST_DEPLOY_BUDGET_SECONDS="60")

    # prepare already used more than the budget: no check command may start (timeout 0 would not limit)
    assert verified.returncode == 1
    assert verified.stdout.count("_reason=timeout") >= 3
    started = [
        c
        for c in calls(env)
        if "post_deploy_playback_checks.py" in c or "issue_smoke_auth_session.py" in c
    ]
    assert started == []
    assert any(f"--run-id {run_id}" in c and "cleanup_smoke_artifacts.py" in c for c in calls(env))
    assert all(CLOSED_LINE.fullmatch(line) for line in verified.stdout.splitlines())


def test_prepare_failure_cleans_up_by_run_id_and_reports_prepare_failed(
    env: dict[str, str],
) -> None:
    set_stub(env, "upload_test_artifact.py", rc=1, out="")

    prepared = run("--prepare", env)

    assert prepared.returncode == 0  # never aborts the deploy
    assert prepared.stdout.splitlines() == [
        "post_deploy_prepare_failed_steps=upload:1",  # which sub-step failed, never its output
        "post_deploy_prepare_result=fail",
    ]
    assert not Path(env["GRAF_POST_DEPLOY_STATE_FILE"]).exists()
    assert any("cleanup_smoke_artifacts.py" in c for c in calls(env))

    verified = run("--verify", env)
    assert verified.returncode == 1
    assert verified.stdout.count("_reason=prepare_failed") == 4
    assert all(CLOSED_LINE.fullmatch(line) for line in verified.stdout.splitlines())


def test_hold_that_did_not_stick_fails_only_automatic_retry(env: dict[str, str]) -> None:
    set_stub(env, "hold-retry", out={"held": False})

    assert run("--prepare", env).stdout.splitlines() == ["post_deploy_prepare_result=pass"]
    verified = run("--verify", env)

    assert verified.returncode == 1
    assert "automatic_retry_result=fail" in verified.stdout
    assert "automatic_retry_reason=retry_state_not_reached" in verified.stdout
    assert "range_playback_result=pass" in verified.stdout
    assert "normalization_cleanup_result=pass" in verified.stdout


def test_failed_cleanup_keeps_the_state_file_and_is_visible(env: dict[str, str]) -> None:
    run("--prepare", env)
    set_stub(env, "cleanup_smoke_artifacts.py", rc=1)

    cleaned = run("--cleanup", env)

    assert cleaned.returncode == 1
    assert "post_deploy_cleanup_result=warning" in cleaned.stdout
    assert "run_id=postdeploy-" in Path(env["GRAF_POST_DEPLOY_STATE_FILE"]).read_text()


def test_leftover_of_an_interrupted_run_is_cleaned_before_a_new_prepare(
    env: dict[str, str],
) -> None:
    state = Path(env["GRAF_POST_DEPLOY_STATE_FILE"])
    state.write_text(
        "run_id=postdeploy-20260101-000000-deadbeef\nmeeting_id=m\nsession_id=s\nheld=1\nprepare_ok=1\nspent=3\n"
    )

    run("--prepare", env)

    assert any(
        "--run-id postdeploy-20260101-000000-deadbeef" in c and "cleanup_smoke_artifacts.py" in c
        for c in calls(env)
    )
    assert "postdeploy-20260101-000000-deadbeef" not in state.read_text()


def test_verify_with_failed_cleanup_keeps_the_state_for_a_later_retry(env: dict[str, str]) -> None:
    run("--prepare", env)
    set_stub(env, "cleanup_smoke_artifacts.py", rc=1)

    verified = run("--verify", env)

    assert verified.returncode == 1
    state = Path(env["GRAF_POST_DEPLOY_STATE_FILE"])
    assert "run_id=postdeploy-" in state.read_text()
    (Path(env["STUB_DIR"]) / "cleanup_smoke_artifacts.py.rc").unlink()
    before = len(calls(env))
    assert run("--cleanup", env).returncode == 0
    assert len(calls(env)) > before
    assert not state.exists()


def test_residue_reported_with_exit_zero_keeps_the_state_for_a_retry(env: dict[str, str]) -> None:
    run("--prepare", env)
    set_stub(
        env,
        "cleanup_smoke_artifacts.py",
        out={"cleanup_result": "residue_recorded", "residue_records": ["storage_residue:1"]},
        rc=0,
    )

    verified = run("--verify", env)

    assert "normalization_cleanup_reason=cleanup_residue" in verified.stdout
    state = Path(env["GRAF_POST_DEPLOY_STATE_FILE"])
    assert "run_id=postdeploy-" in state.read_text()
    set_stub(env, "cleanup_smoke_artifacts.py", out=GOOD["cleanup_smoke_artifacts.py"])
    before = len(calls(env))
    assert run("--cleanup", env).returncode == 0
    assert len(calls(env)) > before and not state.exists()


def test_prepare_does_not_overwrite_a_leftover_it_could_not_clean(env: dict[str, str]) -> None:
    state = Path(env["GRAF_POST_DEPLOY_STATE_FILE"])
    state.write_text(
        "run_id=postdeploy-20260101-000000-deadbeef\nmeeting_id=m\nsession_id=s\nheld=1\nprepare_ok=1\nspent=3\n"
    )
    set_stub(env, "cleanup_smoke_artifacts.py", rc=1)

    result = run("--prepare", env)

    assert "post_deploy_prepare_result=fail" in result.stdout.splitlines()
    assert "postdeploy-20260101-000000-deadbeef" in state.read_text()
    assert "prepare_ok=0" in state.read_text()  # the old run is not this deployment's preparation

    (
        Path(env["STUB_DIR"]) / "cleanup_smoke_artifacts.py.rc"
    ).unlink()  # cleanup recovers before --verify
    verified = run("--verify", env)

    assert verified.returncode == 1
    assert verified.stdout.count("_reason=prepare_failed") == 4
    assert "automatic_retry_result=pass" not in verified.stdout
    assert not state.exists()


def test_prepare_failure_with_failed_cleanup_keeps_the_state(env: dict[str, str]) -> None:
    set_stub(env, "upload_test_artifact.py", rc=1)
    set_stub(env, "cleanup_smoke_artifacts.py", rc=1)

    result = run("--prepare", env)

    assert "post_deploy_prepare_result=fail" in result.stdout.splitlines()
    assert "run_id=postdeploy-" in Path(env["GRAF_POST_DEPLOY_STATE_FILE"]).read_text()


def test_cleanup_mode_removes_what_a_prepared_run_left(env: dict[str, str]) -> None:
    run("--prepare", env)

    cleaned = run("--cleanup", env)

    assert cleaned.returncode == 0
    assert not Path(env["GRAF_POST_DEPLOY_STATE_FILE"]).exists()
    assert any("cleanup_smoke_artifacts.py" in c for c in calls(env))
    assert run("--cleanup", env).returncode == 0  # idempotent without a state file


def test_requires_the_release_gate(env: dict[str, str]) -> None:
    result = run("--verify", env, TWOBRAIN_PRODUCTION_RELEASE_GATE="0")

    assert result.returncode == 1
    assert calls(env) == []


def test_script_is_shellcheck_clean_syntax() -> None:
    assert subprocess.run(["bash", "-n", str(ORCHESTRATOR)], check=False).returncode == 0
