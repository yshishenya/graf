#!/usr/bin/env python3
"""Select PR work from the exact event, retaining conservative code/native gates."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def text_only(event: dict) -> bool:
    changes = event.get("changes")
    return (
        event.get("action") == "edited"
        and isinstance(changes, dict) and bool(changes)
        and set(changes) <= {"title", "body"}
        and all(isinstance(value, dict) and set(value) == {"from"}
                and (value["from"] is None or isinstance(value["from"], str))
                for value in changes.values())
    )


# Release, CI and deploy tooling that the desktop build and its tests never read. The two
# files below are read by macOS tests, so a change there still runs the macOS job. A test
# (tests/governance/test_pr_scope.py) scans the Swift sources and fails when they start to
# read anything else from these directories (or from apps/server/), so this list cannot
# silently go stale.
TOOLING_DIRECTORIES = ("scripts/", "infra/scripts/", "tests/governance/")
TOOLING_READ_BY_NATIVE = frozenset({"scripts/check_notification_retirement.py", "infra/scripts/dev-harness.sh"})
TOOLING_READ_BY_WINDOWS = frozenset({"scripts/validate-windows-pr-junit.py"})
SERVER_TEST_FIXTURES_READ_BY_NATIVE = frozenset({
    "apps/server/tests/fixtures/calendar_join_host_policy.json",
})
GOVERNANCE_TEST_PREFIXES = (
    "scripts/",
    "infra/scripts/",
    "infra/server/",
    "infra/dev/",
    "infra/release/",
    "harness/",
    "tests/governance/",
    "docs/deployments/",
    ".specify/",
    ".agents/skills/",
    "specs/249-notification-control-design/",
    "specs/269-dev-storage-hygiene/",
    ".github/",
    "Dockerfile",
    "docker-compose",
)
GOVERNANCE_TEST_FILES = frozenset({
    "infra/docker-compose.yml",
    "AGENTS.md",
    "Makefile",
    "pyproject.toml",
})
WINDOWS_WORKFLOWS = frozenset({
    ".github/workflows/windows-pr.yml",
    ".github/workflows/windows-store-package.yml",
    ".github/workflows/windows-store-release.yml",
    ".github/workflows/windows-store-status.yml",
    ".github/workflows/windows-tester-build.yml",
})
NON_MACOS_WORKFLOWS = frozenset({
    ".github/workflows/master-full.yml",
    ".github/workflows/pr-metadata.yml",
    ".github/workflows/release-full.yml",
    *WINDOWS_WORKFLOWS,
})
NON_WINDOWS_WORKFLOWS = frozenset({
    ".github/workflows/governance-fast.yml",
    ".github/workflows/macos-diagnostic.yml",
    ".github/workflows/macos-pr.yml",
    ".github/workflows/master-full.yml",
    ".github/workflows/pr-metadata.yml",
    ".github/workflows/release-full.yml",
})


def _has_unsafe_path_syntax(path: str) -> bool:
    return any(ord(char) < 32 for char in path) or ".." in path.split("/")


def _is_shared_independent(path: str) -> bool:
    if (path in {"README.md", "CONTRIBUTING.md", "AGENTS.md", "CHANGELOG.md"}
            or (path.startswith(("docs/", "specs/")) and path.endswith(".md"))
            or re.fullmatch(r"changes/(?:unreleased|releases/v[^/]+)/F\d+\.yaml", path)):
        return True
    # Explicit independent server surfaces only; API, shared models/migrations,
    # contracts and newly introduced paths continue to fail closed.
    return path.startswith((
        "apps/server/src/twobrain_rec_server/public/",
        "apps/server/src/twobrain_rec_server/billing/",
        "apps/server/tests/",
    ))


def _is_macos_independent(path: str) -> bool:
    if _has_unsafe_path_syntax(path):
        return False
    if path in SERVER_TEST_FIXTURES_READ_BY_NATIVE:
        return False
    if path.startswith(TOOLING_DIRECTORIES) and path not in TOOLING_READ_BY_NATIVE:
        return True
    if _is_shared_independent(path):
        return True
    # Windows-only app sources and workflows never affect macOS Swift builds/tests.
    return path.startswith("apps/windows/") or path in NON_MACOS_WORKFLOWS


def macos_required(paths: list[str]) -> bool:
    return not paths or not all(_is_macos_independent(path) for path in paths)


def macos_scope(paths: list[str]) -> str:
    if not macos_required(paths):
        return "none"
    relevant = [path for path in paths if not _is_macos_independent(path)]
    if relevant and all(
        not _has_unsafe_path_syntax(path) and path.startswith("apps/server/src/twobrain_rec_server/cabinet/")
        for path in relevant
    ):
        return "cabinet_only"
    return "full"


def windows_required(paths: list[str]) -> bool:
    def independent(path: str) -> bool:
        if _has_unsafe_path_syntax(path):
            return False
        if path.startswith(TOOLING_DIRECTORIES) and path not in TOOLING_READ_BY_WINDOWS:
            return True
        if _is_shared_independent(path):
            return True
        # macOS-only sources, QA/contract fixtures, server cabinet templates/assets
        # (read by macOS WebView tests, not by windows-pr CTest targets), and
        # non-Windows workflows never affect windows-pr.
        return (
            path.startswith((
                "apps/macos/",
                "tests/macos/",
                "qa/macos/",
                "apps/server/src/twobrain_rec_server/cabinet/",
            ))
            or path in NON_WINDOWS_WORKFLOWS
        )
    return not paths or not all(independent(path) for path in paths)


def native_required(paths: list[str]) -> bool:
    return macos_required(paths) or windows_required(paths)


def governance_tests_required(paths: list[str]) -> bool:
    if not paths:
        return True
    for path in paths:
        if _has_unsafe_path_syntax(path):
            return True
        if path in GOVERNANCE_TEST_FILES or path.startswith(GOVERNANCE_TEST_PREFIXES):
            return True
    return False


def resolve(event: dict, event_name: str) -> dict:
    spec = importlib.util.spec_from_file_location("ci_identity", Path(__file__).with_name("ci-event-identity.py"))
    identity = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(identity)
    result = identity.resolve(event, event_name=event_name)
    head, base = result["target_sha"], result["base_sha"]
    if subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() != head:
        raise ValueError("checkout differs from event head")
    if event_name == "pull_request" and event["pull_request"].get("merged") is True:
        spec = importlib.util.spec_from_file_location("pr_metadata", Path(__file__).with_name("validate-pr-metadata.py"))
        metadata = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(metadata)
        # A merged PR's API base can advance; its checked tree and history cannot.
        base = result["base_sha"] = metadata.checked_base(event["pull_request"])
    paths = []
    if base is not None:
        paths = subprocess.check_output([
            "git", "diff", "--no-ext-diff", "--no-textconv", "--name-only", "--no-renames", "-z", f"{base}...{head}",
        ], stderr=subprocess.DEVNULL).decode("utf-8", errors="surrogateescape").split("\0")
        paths = [path for path in paths if path]
    macos = macos_required(paths)
    macos_mode = macos_scope(paths)
    windows = windows_required(paths)
    governance_tests = governance_tests_required(paths)
    governance_targets = "tests/governance"
    gov_scope_path = Path(__file__).with_name("ci_governance_scope.py")
    if governance_tests and gov_scope_path.is_file():
        spec_gov = importlib.util.spec_from_file_location("ci_governance_scope", gov_scope_path)
        mod_gov = importlib.util.module_from_spec(spec_gov)
        spec_gov.loader.exec_module(mod_gov)
        governance_targets = " ".join(mod_gov.resolve_governance_targets(paths, Path.cwd()))
    result.update(
        text_only=event_name == "pull_request" and text_only(event),
        macos_required=macos,
        macos_scope=macos_mode,
        windows_required=windows,
        native_required=macos or windows,
        governance_tests_required=governance_tests,
        governance_targets=governance_targets,
        paths_digest=hashlib.sha256("\0".join(paths).encode("utf-8", errors="surrogateescape")).hexdigest(),
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("event", type=Path)
    parser.add_argument("--event-name", required=True)
    parser.add_argument("--result", type=Path)
    args = parser.parse_args()
    try:
        result = resolve(json.loads(args.event.read_text()), args.event_name)
        if args.result is not None:
            repository = os.environ.get("GITHUB_REPOSITORY", "")
            run_id, attempt = os.environ.get("GITHUB_RUN_ID", ""), os.environ.get("GITHUB_RUN_ATTEMPT", "")
            if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository) or not all(re.fullmatch(r"[1-9]\d*", value) for value in (run_id, attempt)):
                raise ValueError("repository/run identity is required for evidence")
            result.update(repository=repository, run_id=int(run_id), run_attempt=int(attempt))
            with args.result.open("x", encoding="utf-8") as output:
                json.dump(result, output, sort_keys=True)
    except (OSError, ValueError, TypeError, RecursionError, subprocess.CalledProcessError):
        print("ci-pr-scope: cannot resolve exact event and diff", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
