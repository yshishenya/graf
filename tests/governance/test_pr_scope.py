from __future__ import annotations

import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pr_history_fixtures import git, snapshot as snapshot


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ci-pr-scope.py"


def load_scope():
    spec = importlib.util.spec_from_file_location("ci_pr_scope", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_native_scope_uses_exact_git_diff_and_both_rename_sides(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    git("config", "user.name", "Scope Contract")
    git("config", "user.email", "scope@example.test")
    source = tmp_path / "apps/macos/old.swift"
    source.parent.mkdir(parents=True)
    source.write_text("unchanged contents\n")
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    source.rename(tmp_path / "notes.md")
    git("add", ".")
    git("commit", "-qm", "rename native to documentation")
    head = git("rev-parse", "HEAD")
    event = {"number": 7, "action": "synchronize", "pull_request": {
        "number": 7, "head": {"sha": head}, "base": {"sha": base}}}

    def run(value):
        path = tmp_path / "event.json"
        path.write_text(json.dumps(value))
        return subprocess.run([sys.executable, str(SCRIPT), str(path), "--event-name", "pull_request"],
                              cwd=tmp_path, text=True, capture_output=True)

    for default in (base, head):
        git("update-ref", "refs/remotes/origin/master", default)
        result = run(event)
        assert result.returncode == 0, result.stderr
        value = json.loads(result.stdout)
        assert value["native_required"] is True
        assert value["base_sha"] == base and value["target_sha"] == head
    bad = copy.deepcopy(event)
    bad["pull_request"]["base"]["sha"] = "f" * 40
    assert run(bad).returncode != 0


def test_native_scope_fails_conservatively_for_shared_and_unknown_paths():
    scope = load_scope()
    for path in ("apps/macos/foo.swift", "apps/windows/RecApp/AppMain.cpp",
                 "apps/server/src/twobrain_rec_server/api/v1/users.py",
                 "apps/server/src/twobrain_rec_server/outcomes/meeting_minutes.md", "apps/macos/Resources/prompt.md",
                 "apps/server/src/twobrain_rec_server/cabinet/routes.py",
                 "apps/server/src/twobrain_rec_server/db/migrations/data/0030_meeting_target_registry.json",
                 "specs/012-server-ingest-foundation/contracts/openapi.yaml", "contracts/dry-run-report.schema.json",
                 "scripts/check_notification_retirement.py", "scripts/validate-windows-pr-junit.py",
                 "infra/scripts/dev-harness.sh", "scripts/../apps/macos/x.swift", "scripts-new/tool.py", "new-system/config",
                 ".github/workflows/governance-fast.yml", ".github/workflows/windows-pr.yml",
                 "docs/fake.md\napps/macos/source.swift"):
        assert scope.native_required([path]), path
    for path in ("docs/release.md", "specs/211-example/tasks.md", "changes/unreleased/F211.yaml",
                 "apps/server/tests/unit/test_billing.py", "apps/server/tests/integration/test_web_owner_session_context.py",
                 "apps/server/src/twobrain_rec_server/billing/usage.py",
                 "apps/server/src/twobrain_rec_server/public/web.py",
                 "scripts/ship.py", "infra/scripts/cd-remote.sh", "tests/governance/test_release_sha_proof.py"):
        assert not scope.native_required([path]), path
    assert scope.native_required([])
    # one native path among tooling paths still runs the native job
    assert scope.native_required(["scripts/ship.py", "apps/macos/Package.swift"])


def test_macos_and_windows_scopes_are_separated_without_dropping_shared_contracts():
    scope = load_scope()
    assert scope.macos_required([]) and scope.windows_required([])
    for path in (
        "apps/macos/foo.swift",
        "apps/server/src/twobrain_rec_server/api/auth.py",
        "apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js",
        "apps/server/src/twobrain_rec_server/db/migrations/data/0030_meeting_target_registry.json",
        "specs/012-server-ingest-foundation/contracts/openapi.yaml",
        "contracts/dry-run-report.schema.json",
        "scripts/check_notification_retirement.py",
        "infra/scripts/dev-harness.sh",
        "apps/server/tests/fixtures/calendar_join_host_policy.json",
        "tests/macos/contract/local-recording-manifest.json",
        "qa/macos/release-candidate-checklist.md",
        ".github/workflows/macos-pr.yml",
    ):
        assert scope.macos_required([path]), path
    for path in (
        "apps/windows/RecApp/AppMain.cpp",
        ".github/workflows/windows-pr.yml",
        "scripts/validate-windows-pr-junit.py",
        "apps/server/src/twobrain_rec_server/public/web.py",
        "apps/server/src/twobrain_rec_server/billing/usage.py",
        "apps/server/tests/integration/test_web_owner_session_context.py",
        "docs/release.md",
        "scripts/ship.py",
        "infra/scripts/cd-remote.sh",
        "tests/governance/test_pr_scope.py",
    ):
        assert not scope.macos_required([path]), path

    for path in (
        "apps/windows/RecApp/AppMain.cpp",
        "apps/windows/scripts/build-graf-ffmpeg.ps1",
        "apps/server/src/twobrain_rec_server/api/auth.py",
        "specs/012-server-ingest-foundation/contracts/openapi.yaml",
        "contracts/dry-run-report.schema.json",
        ".github/workflows/windows-pr.yml",
        "scripts/validate-windows-pr-junit.py",
        "apps/windows/../apps/macos/x.swift",
        "new-system/config",
    ):
        assert scope.windows_required([path]), path
    for path in (
        "apps/macos/foo.swift",
        "apps/server/src/twobrain_rec_server/public/web.py",
        "apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js",
        "apps/server/src/twobrain_rec_server/billing/usage.py",
        "apps/server/tests/integration/test_web_owner_session_context.py",
        "docs/release.md",
        "scripts/ship.py",
        "scripts/check_notification_retirement.py",
        "infra/scripts/cd-remote.sh",
        "infra/scripts/dev-harness.sh",
        "tests/governance/test_pr_scope.py",
        ".github/workflows/macos-pr.yml",
        ".github/workflows/governance-fast.yml",
        ".github/workflows/release-full.yml",
    ):
        assert not scope.windows_required([path]), path


def test_tooling_that_the_native_build_reads_is_never_called_independent():
    """The desktop sources and scripts may read only the tooling files that keep the native job on."""
    import re

    scope = load_scope()
    reference = re.compile(r"(?<![A-Za-z0-9_/.-])((?:infra/scripts|scripts|tests/governance)/[A-Za-z0-9_./-]*[A-Za-z0-9_])")
    found = set()
    for path in (ROOT / "apps/macos").rglob("*"):
        if not path.is_file() or path.suffix not in {".swift", ".sh", ".json", ".md"} or "/.build/" in str(path):
            continue
        for match in reference.findall(path.read_text(encoding="utf-8", errors="ignore")):
            found.add(match)
    assert scope.TOOLING_READ_BY_NATIVE <= found, "the exception list names files the native sources no longer read"
    for name in sorted(found):
        if (ROOT / name).is_file():
            assert scope.macos_required([name]), f"{name} is read by the native sources but would skip macos-pr"
            assert scope.native_required([name]), f"{name} is read by the native sources but would skip the native job"


def test_server_files_read_by_macos_tests_always_require_macos_pr():
    """Every apps/server/ or relative server/ path referenced in apps/macos/ must keep macos_required=True."""
    import re

    scope = load_scope()
    reference = re.compile(
        r"(?<![A-Za-z0-9_/.-])((?:\.\./)*(?:apps/)?server/[A-Za-z0-9_./-]*[A-Za-z0-9_])"
    )
    found = set()
    for path in (ROOT / "apps/macos").rglob("*"):
        if not path.is_file() or path.suffix not in {".swift", ".sh", ".json", ".md"} or "/.build/" in str(path):
            continue
        for match in reference.findall(path.read_text(encoding="utf-8", errors="ignore")):
            if match.startswith("apps/server/"):
                normalized = match
            else:
                suffix = match.split("server/", 1)[1]
                normalized = f"apps/server/{suffix}"
            candidate = ROOT / normalized
            if candidate.exists():
                found.add(normalized)
            elif match.startswith("apps/server/"):
                found.add(match)
    assert "apps/server/tests/fixtures/calendar_join_host_policy.json" in found
    assert found, "expected macOS sources/tests to reference shared server files"
    for name in sorted(found):
        target = ROOT / name
        if target.is_file():
            assert scope.macos_required([name]), f"{name} is read by apps/macos/ but gives macos_required=False"
            assert scope.native_required([name]), f"{name} is read by apps/macos/ but gives native_required=False"
        elif target.is_dir():
            files = [str(child.relative_to(ROOT)) for child in target.rglob("*") if child.is_file()]
            assert files, f"{name} directory referenced by apps/macos/ is empty"
            for child in files:
                assert scope.macos_required([child]), f"{child} under {name} is read by apps/macos/ but gives macos_required=False"
                assert scope.native_required([child]), f"{child} under {name} is read by apps/macos/ but gives native_required=False"


def test_governance_tests_scope_covers_ci_and_tooling_paths():
    scope = load_scope()
    assert scope.governance_tests_required([])
    for path in (
        "scripts/ci-pr-scope.py",
        "infra/scripts/ci-local.sh",
        ".github/workflows/governance-fast.yml",
        "tests/governance/test_pr_scope.py",
        "harness/src/dev_harness/validators.py",
        ".specify/memory/constitution.md",
        ".agents/skills/speckit-specify/SKILL.md",
        ".agents/skills/speckit-taskstoissues/SKILL.md",
        "specs/249-notification-control-design/spec.md",
        "specs/269-dev-storage-hygiene/spec.md",
        "AGENTS.md",
        "scripts/../apps/server/tests/unit/test_x.py",
    ):
        assert scope.governance_tests_required([path]), path
    for path in (
        "apps/server/src/twobrain_rec_server/billing/usage.py",
        "apps/server/tests/unit/test_billing.py",
        "apps/macos/Package.swift",
        "changes/unreleased/F307.yaml",
        "docs/release.md",
    ):
        assert not scope.governance_tests_required([path]), path


@pytest.mark.parametrize(("scope_result", "required", "native_result", "code"), [
    ("success", "false", "skipped", 0), ("success", "true", "success", 0),
    ("failure", "false", "skipped", 1), ("success", "true", "skipped", 1),
    ("success", "true", "cancelled", 1), ("success", "", "skipped", 1),
])
def test_actual_native_terminal_shell_rejects_missing_execution(scope_result, required, native_result, code):
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/macos-pr.yml").read_text())
    final = workflow["jobs"]["result"]
    assert final["name"] == 'macos-pr'
    command = final["steps"][0]["run"]
    result = subprocess.run(["bash", "-c", command], text=True, capture_output=True,
                            env={**os.environ, "SCOPE_RESULT": scope_result,
                                 "NATIVE_REQUIRED": required, "NATIVE_RESULT": native_result})
    assert result.returncode == code, result.stdout + result.stderr
