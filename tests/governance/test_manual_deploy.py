from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CD_REMOTE = ROOT / "infra/scripts/cd-remote.sh"
DEPLOY = ROOT / "scripts/deploy.sh"


def cd_remote(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(CD_REMOTE), *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


def test_manual_dry_run_reports_that_no_ci_proof_is_used() -> None:
    result = cd_remote("--dry-run", "--manual", "--branch", "master")

    assert result.returncode == 0, result.stderr
    assert "candidate=manual_owner_deploy" in result.stdout
    assert "local_ci=manual_owner_deploy" in result.stdout


def test_without_manual_an_execute_still_needs_a_release_candidate() -> None:
    result = cd_remote("--execute", "--branch", "master")

    assert result.returncode == 1
    assert "reason=release_candidate_required" in result.stdout


@pytest.mark.parametrize(
    "extra",
    [["--skip-local-ci"], ["--sha-proof", "x.json"], ["--candidate", "x.json"]],
)
def test_manual_cannot_be_mixed_with_other_approvals(extra: list[str]) -> None:
    result = cd_remote("--execute", "--manual", "--branch", "master", *extra)

    assert result.returncode == 1
    assert "reason=manual_deploy_conflicts_with_other_approvals" in result.stdout


def test_manual_is_not_accepted_for_forward_recovery() -> None:
    result = cd_remote(
        "--forward-preflight", "a" * 32, "b" * 32, "/tmp/x", "--manual", "--branch", "master"
    )

    assert result.returncode == 1
    assert "manual_deploy_conflicts_with_other_approvals" in result.stdout


def test_manual_deploy_of_a_non_master_branch_is_refused() -> None:
    result = cd_remote("--execute", "--manual", "--branch", "feature")

    assert result.returncode == 1
    assert "reason=production_deploy_requires_master" in result.stdout


def git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


@pytest.fixture()
def checkout(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "master", str(origin))
    repo = tmp_path / "repo"
    git(tmp_path, "clone", "-q", str(origin), str(repo))
    git(repo, "switch", "-q", "-c", "master")
    (repo / "scripts").mkdir()
    (repo / "infra/scripts").mkdir(parents=True)
    shutil.copy(DEPLOY, repo / "scripts/deploy.sh")
    fake = repo / "infra/scripts/cd-remote.sh"
    fake.write_text('#!/usr/bin/env bash\necho "cd-remote $*" >> "$(dirname "$0")/../../calls.txt"\n', encoding="utf-8")
    fake.chmod(0o755)
    publisher = repo / "scripts/publish_manual_release.py"
    publisher.write_text(
        "import pathlib\npathlib.Path(__file__).resolve().parents[1].joinpath('calls.txt').open('a').write('publish\\n')\n",
        encoding="utf-8",
    )
    (repo / ".gitignore").write_text("calls.txt\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "push", "-q", "origin", "master")
    return repo


def deploy(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(repo / "scripts/deploy.sh"), *args], cwd=repo, capture_output=True, text=True, check=False
    )


def calls(repo: Path) -> list[str]:
    path = repo / "calls.txt"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_a_clean_master_is_checked_and_then_deployed_manually(checkout: Path) -> None:
    result = deploy(checkout)

    assert result.returncode == 0, result.stderr
    assert calls(checkout) == [
        "cd-remote --dry-run --branch master",
        "cd-remote --execute --manual --branch master",
        "publish",
    ]
    assert "deploy_result=pass" in result.stdout


def test_no_release_option_skips_the_tag_and_the_release(checkout: Path) -> None:
    result = deploy(checkout, "--no-release")

    assert result.returncode == 0, result.stderr
    assert calls(checkout)[-1] == "cd-remote --execute --manual --branch master"
    assert "publish" not in calls(checkout)


def test_dry_run_changes_nothing(checkout: Path) -> None:
    result = deploy(checkout, "--dry-run")

    assert result.returncode == 0, result.stderr
    assert calls(checkout) == ["cd-remote --dry-run --branch master"]


def test_another_branch_is_refused(checkout: Path) -> None:
    git(checkout, "switch", "-q", "-c", "feature")

    result = deploy(checkout)

    assert result.returncode == 1 and calls(checkout) == []


def test_unsaved_changes_are_refused(checkout: Path) -> None:
    (checkout / "new.txt").write_text("x", encoding="utf-8")

    result = deploy(checkout)

    assert result.returncode == 1 and calls(checkout) == []


def test_a_master_that_differs_from_origin_is_refused(checkout: Path) -> None:
    (checkout / "a.txt").write_text("a", encoding="utf-8")
    git(checkout, "add", "-A")
    git(checkout, "commit", "-q", "-m", "local only")

    result = deploy(checkout)

    assert result.returncode == 1 and calls(checkout) == []
    assert "origin/master" in result.stderr
