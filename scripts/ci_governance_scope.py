#!/usr/bin/env python3
"""Select existing tests/governance files matching changed CI/tooling paths."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ALL_GOVERNANCE = ["tests/governance"]

SHARED_OR_GLOBAL_FILES = frozenset({
    ".github/workflows/governance-fast.yml",
    ".github/pr-check-policy.json",
    "scripts/ci-pr-scope.py",
    "scripts/ci_governance_scope.py",
    "scripts/run-governance-shard.py",
    "scripts/emit-ci-evidence.py",
    "scripts/emit-ci-receipt.py",
    "scripts/validate-ci-evidence.py",
    "scripts/validate-ci-receipt.py",
    "scripts/validate-governance-workflow.py",
    "scripts/ci-event-identity.py",
    "scripts/check-development-process.py",
    "scripts/check_spec_kit_governance.py",
    "infra/scripts/ci-local.sh",
    "AGENTS.md",
    "Makefile",
    "pyproject.toml",
    "infra/docker-compose.yml",
})

AREA_PATTERNS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        (
            "scripts/dev-harness",
            "infra/scripts/dev-harness",
            "infra/scripts/start-dev-",
            "infra/scripts/install-dev-",
            "harness/",
        ),
        ("test_dev_*.py", "test_graf_local_adapter.py", "test_pr_scope.py"),
    ),
    (
        (".github/workflows/windows-", "scripts/validate-windows"),
        ("test_windows_pr_junit.py", "test_install_ci_ffmpeg.py", "test_pr_scope.py"),
    ),
    (
        (".github/workflows/macos-",),
        ("test_release_app_update.py", "test_release_artifacts.py", "test_pr_scope.py", "test_ci_pipeline_optimizations.py"),
    ),
    (
        (
            ".github/workflows/release-full",
            ".github/workflows/master-full",
            "scripts/ship",
            "scripts/release",
            "scripts/publish",
            "scripts/validate-full-ci-workflow.py",
        ),
        (
            "test_release_*.py",
            "test_ship_*.py",
            "test_publish_*.py",
            "test_manual_deploy.py",
            "test_ci_event_identity.py",
            "test_master_full_workflow.py",
            "test_governance_workflow.py",
            "test_ci_guard.py",
            "test_install_ci_ffmpeg.py",
            "test_validator_safety.py",
            "test_ci_pipeline_optimizations.py",
            "test_pr_scope.py",
        ),
    ),
    (
        (
            "infra/scripts/cd-remote",
            "infra/scripts/rehearse-",
            "infra/scripts/prune-",
            "infra/server/",
            "docs/deployments/",
        ),
        (
            "test_manual_deploy.py",
            "test_remote_deploy_session.py",
            "test_rehearse_restore_on_host.py",
            "test_release_images.py",
            "test_release_sha_proof.py",
            "test_dev_runtime_identity.py",
            "test_ci_guard.py",
            "test_prune_*.py",
            "test_governance_workflow.py",
            "test_pr_scope.py",
        ),
    ),
    (
        (
            ".github/workflows/pr-metadata",
            "scripts/sync-pr-metadata",
            "scripts/validate-pr-",
            "scripts/validate-issue-",
            "scripts/verify-merge-group-mapping",
        ),
        (
            "test_pr_*.py",
            "test_sync_pr_metadata.py",
            "test_issue_canon_ids.py",
            "test_merge_group_mapping.py",
            "test_ci_guard.py",
            "test_validator_safety.py",
            "test_governance_workflow.py",
            "test_release_candidate.py",
            "test_release_train.py",
            "test_ci_pipeline_optimizations.py",
        ),
    ),
)


def _is_non_governance_path(path: str) -> bool:
    if path.startswith(("apps/macos/", "apps/windows/", "apps/server/")):
        return True
    if path.startswith(("docs/", "specs/")) and not path.startswith(
        ("docs/deployments/", "specs/249-notification-control-design/", "specs/269-dev-storage-hygiene/")
    ):
        return True
    return path.startswith("changes/") and path.endswith(".yaml")


def resolve_governance_targets(paths: list[str], root: Path) -> list[str]:
    """Return specific governance test files for isolated areas, or ['tests/governance']."""
    gov_dir = root / "tests/governance"
    if not gov_dir.is_dir() or not paths:
        return list(ALL_GOVERNANCE)
    selected: set[str] = set()
    matched_any = False
    for path in sorted(set(filter(None, paths))):
        if ".." in path.split("/") or any(ord(c) < 32 for c in path):
            return list(ALL_GOVERNANCE)
        if _is_non_governance_path(path):
            continue
        if path in SHARED_OR_GLOBAL_FILES or path.startswith(("tests/governance/fixtures/", ".specify/", ".agents/")):
            return list(ALL_GOVERNANCE)
        if path.startswith("tests/governance/") and path.endswith(".py"):
            name = Path(path).name
            if name.startswith("test_") and (root / path).is_file():
                selected.add(path)
                selected.add("tests/governance/test_pr_scope.py")
                matched_any = True
                continue
            return list(ALL_GOVERNANCE)
        area_hit = False
        for prefixes, patterns in AREA_PATTERNS:
            if path.startswith(prefixes):
                for pattern in patterns:
                    for candidate in gov_dir.glob(pattern):
                        if candidate.is_file():
                            selected.add(f"tests/governance/{candidate.name}")
                area_hit = True
                matched_any = True
                break
        if not area_hit:
            return list(ALL_GOVERNANCE)
    existing = sorted(path for path in selected if (root / path).is_file())
    if not matched_any or not existing:
        return list(ALL_GOVERNANCE)
    return existing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    paths = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
    print(" ".join(resolve_governance_targets(paths, args.root)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
