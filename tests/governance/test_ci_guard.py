from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def test_ci_rejects_requested_sha_mismatch_before_running_pipeline() -> None:
    env = os.environ.copy()
    env["GRAF_CI_REQUESTED_SHA"] = "0" * 40
    result = subprocess.run(
        ["bash", "infra/scripts/ci-local.sh", "--fast"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 2
    assert "ci_evidence_status=stale" in result.stderr


def test_ci_records_requested_sha_mismatch_as_stale_evidence(tmp_path: Path) -> None:
    evidence = tmp_path / "stale.json"
    env = os.environ.copy()
    env["GRAF_CI_REQUESTED_SHA"] = "0" * 40
    env["GRAF_CI_EVIDENCE_PATH"] = str(evidence)
    result = subprocess.run(
        ["bash", "infra/scripts/ci-local.sh", "--fast"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 2
    assert evidence.exists()
    record = json.loads(evidence.read_text(encoding="utf-8"))
    assert record["status"] == "stale"
    assert record["reason"] == "target_changed"


def test_cd_requires_machine_readable_skip_ci_approval_before_checkout(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate.json"
    candidate.write_text("{}\n", encoding="utf-8")
    result = subprocess.run(
        [
            "bash",
            "infra/scripts/cd-remote.sh",
            "--execute",
            "--branch",
            "master",
            "--candidate",
            str(candidate),
            "--skip-local-ci",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "reason=skip_local_ci_approval_evidence_required" in result.stdout


def test_cd_exposes_reuse_contract_for_authoritative_full_evidence() -> None:
    script = (ROOT / "infra/scripts/cd-remote.sh").read_text(encoding="utf-8")
    assert "--evidence" in script
    assert "authoritative_full_evidence_invalid" in script
    assert "local_ci=authoritative_full_reused" in script
    assert "REUSE_AUTHORITATIVE_FULL=1" in script


def test_ci_runs_governance_suite_for_process_contract_changes() -> None:
    script = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    assert 'run_step "governance tests" "${governance_pytest[@]}" tests/governance' in script
    assert 'governance_pytest=(pytest -q)' in script
    assert 'governance_pytest+=(-n 4)' in script
    assert "if pytest_supports_xdist; then" in script
    assert "pytest --help 2>/dev/null | grep" not in script
    assert '[[ "$path" == tests/governance/* ]] && has_governance_tests=1' in script


def _xdist_detector() -> str:
    script = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    match = re.search(r"^pytest_supports_xdist\(\) \{\n.*?^\}\n", script, re.MULTILINE | re.DOTALL)
    assert match, "pytest_supports_xdist() is missing from ci-local.sh"
    return match.group(0)


@pytest.mark.parametrize("has_xdist", [True, False])
def test_xdist_detection_survives_pipefail_and_a_long_help_text(tmp_path: Path, has_xdist: bool) -> None:
    """Run the real detector under `pipefail` against a help text longer than a pipe buffer.

    `main` in ci-local.sh runs with `pipefail`.  A `pytest --help | grep -q` probe then
    sees SIGPIPE as soon as grep exits on its first match and reports an installed
    pytest-xdist as missing, which silently kept the hosted governance suite serial.
    """
    fake = tmp_path / "pytest"
    option = '  echo "  -n numprocesses, --numprocesses=numprocesses"\n' if has_xdist else ""
    fake.write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$1" == "--help" ]]; then\n'
        "  echo usage\n"
        f"{option}"
        # Far more output than a pipe holds: the writer is still running after a
        # `grep -q` would already have exited.
        '  for i in $(seq 1 40000); do echo "filler option line $i"; done\n'
        "fi\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    result = subprocess.run(
        ["bash", "-c", f"set -uo pipefail\n{_xdist_detector()}\npytest_supports_xdist\nprintf 'rc=%s' $?"],
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.stdout.strip() == ("rc=0" if has_xdist else "rc=1"), result.stdout + result.stderr


def test_ci_checks_shell_syntax_for_macos_changes_and_full_runs() -> None:
    script = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    assert 'run_step "shell syntax" check_shell_syntax "$changed_list"' in script
    assert 'if [[ "$has_infra" -eq 1 || "$has_macos" -eq 1 ]]; then' in script
    assert script.count('run_step "shell syntax" check_shell_syntax "$changed_list"') >= 2


def test_ci_runs_final_cleanliness_before_success_evidence() -> None:
    script = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    assert "check_final_cleanliness()" in script
    assert 'run_step "final cleanliness" check_final_cleanliness' in script
    assert script.index('run_step "final cleanliness" check_final_cleanliness') < script.rindex('pipeline_result="pass"')
    assert "initial_tree_state=\"$(git status --porcelain --untracked-files=all)\"" in script
    assert '[[ "$status" != "$initial_tree_state" ]]' in script


def test_local_full_is_always_diagnostic_only() -> None:
    script = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    assert 'next_gate="full_diagnostic_only"' in script
    assert 'next_gate="release_ready"' not in script
    assert 'authoritative-${candidate_id}.json' not in script
    assert "--authoritative-full" not in script


def test_release_train_authenticates_authoritative_github_full_run() -> None:
    script = (ROOT / "infra/scripts/release-candidate.sh").read_text(encoding="utf-8")
    local_ci = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    assert "authoritative Full CI run_id must be github-full-<GitHub run id>" in script
    assert 'run.get("event") != "workflow_dispatch"' in script
    assert 'run.get("path") != ".github/workflows/release-full.yml"' in script
    assert 'expected_artifact = f"graf-full-ci-{expected_candidate_id}"' in script
    assert "local_full_never_authoritative" in local_ci


def test_candidate_file_source_sha_is_checked_before_pipeline() -> None:
    script = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    assert 'candidate_file="${GRAF_CI_CANDIDATE_FILE:-}"' in script
    assert 'candidate_source_sha=""' in script
    assert '"${candidate_source_sha,,}" != "${observed_sha_start,,}"' in script
    assert "candidate_source_sha_mismatch" in script


def test_authoritative_full_requires_candidate_file() -> None:
    script = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    assert 'requested_mode" == "full" && -n "$candidate_id" && -z "$candidate_file"' in script
    assert "candidate_file_required" in script


def test_candidate_file_mismatch_emits_stale_evidence_without_running_pipeline(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate.json"
    candidate.write_text(
        json.dumps({"candidate_id": "rc-test-source-mismatch", "source_sha": "0" * 40}) + "\n",
        encoding="utf-8",
    )
    evidence = tmp_path / "evidence.json"
    env = os.environ.copy()
    env["GRAF_CI_CANDIDATE_FILE"] = str(candidate)
    env["GRAF_CI_EVIDENCE_PATH"] = str(evidence)
    result = subprocess.run(
        ["bash", "infra/scripts/ci-local.sh", "--fast"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 2
    assert "candidate_source_sha_mismatch" in result.stderr
    record = json.loads(evidence.read_text(encoding="utf-8"))
    assert record["status"] == "stale"
    assert record["reason"] == "candidate_source_sha_mismatch"


def test_dirty_candidate_full_run_is_blocked_but_direct_full_is_diagnostic() -> None:
    script = (ROOT / "infra/scripts/ci-local.sh").read_text(encoding="utf-8")
    assert 'reason=dirty_worktree_before_run' in script
    assert 'reason=release_candidate_required_for_clean_gate' in script
    assert '[[ "$requested_mode" == "full" && -n "$candidate_id" && -n "$initial_tree_state" ]]' in script


def test_dev_installer_parses_and_validates_both_loopback_origins() -> None:
    script = (ROOT / "apps/macos/Scripts/install-dev-app.sh").read_text(encoding="utf-8")
    assert "urlsplit" in script
    assert "GRAF_CABINET_BASE_URL" in script and "GRAF_UPLOAD_BASE_URL" in script
    assert "parsed.username" in script and "parsed.hostname" in script
