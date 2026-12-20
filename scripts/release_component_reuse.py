#!/usr/bin/env python3
"""Safely reuse already-verified release-full components when component subtrees are unchanged."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]

COMPONENT_PATHS: dict[str, tuple[str, ...]] = {
    "macos": (
        "apps/macos",
        "apps/server/src/twobrain_rec_server/cabinet",
        "apps/server/src/twobrain_rec_server/api",
        "apps/server/tests/fixtures/calendar_join_host_policy.json",
        "apps/server/src/twobrain_rec_server/db/migrations/data/0030_meeting_target_registry.json",
        "specs/012-server-ingest-foundation/contracts/openapi.yaml",
        "tests/macos",
        "qa/macos",
        "contracts",
        "scripts/check_notification_retirement.py",
        "infra/scripts/dev-harness.sh",
        ".github/workflows/release-full.yml",
    ),
    "server": (
        "apps/server",
        "apps/windows",
        "apps/macos",
        "infra",
        "docs",
        "specs",
        "contracts",
        "scripts",
        ".github",
        ".specify",
        "pyproject.toml",
        "AGENTS.md",
        "CHANGELOG.md",
        "README.md",
        "CONTRIBUTING.md",
        ".gitignore",
    ),
}


def _git(*args: str, cwd: Path = ROOT, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=check,
    )


def subtree_digest(component: str, sha: str, cwd: Path = ROOT) -> str:
    """Compute a deterministic digest of all git tree/blob objects belonging to `component`."""
    paths = COMPONENT_PATHS[component]
    hasher = hashlib.sha256()
    for rel in paths:
        res = _git("rev-parse", "--verify", f"{sha}:{rel}", cwd=cwd, check=False)
        obj = res.stdout.strip() if res.returncode == 0 else "absent"
        hasher.update(f"{rel}={obj}\n".encode("utf-8"))
    return hasher.hexdigest()


def trees_identical(component: str, donor_sha: str, target_sha: str, cwd: Path = ROOT) -> bool:
    """Verify ancestor lineage, identical subtree digests, and empty git diff for `component`."""
    if donor_sha == target_sha:
        return True
    anc = _git("merge-base", "--is-ancestor", donor_sha, target_sha, cwd=cwd, check=False)
    if anc.returncode != 0:
        return False
    if subtree_digest(component, donor_sha, cwd=cwd) != subtree_digest(component, target_sha, cwd=cwd):
        return False
    diff = _git("diff", "--quiet", donor_sha, target_sha, "--", *COMPONENT_PATHS[component], cwd=cwd, check=False)
    return diff.returncode == 0


def _gh_json(args: list[str]) -> dict | None:
    res = subprocess.run(["gh", *args], text=True, capture_output=True, check=False)
    if res.returncode != 0:
        return None
    try:
        value = json.loads(res.stdout)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _has_active_artifact(repo: str, name: str) -> bool:
    data = _gh_json(["api", f"repos/{repo}/actions/artifacts?name={name}&per_page=10"])
    if not data:
        return False
    artifacts = data.get("artifacts", [])
    return any(isinstance(a, dict) and a.get("name") == name and a.get("expired") is False for a in artifacts)


def try_reuse(
    *,
    component: str,
    slot: str,
    sha: str,
    repo: str,
    result_file: Path,
    report_dir: Path | None,
    shard: str | None,
    run_id: str = "",
) -> bool:
    """Look up a passing ancestor release-full run with unchanged subtrees and copy its artifacts."""
    if not repo or not os.environ.get("GH_TOKEN"):
        return False
    base_group = "macos" if component == "macos" else "server"
    runs_data = _gh_json([
        "api",
        f"repos/{repo}/actions/workflows/release-full.yml/runs?branch=master&status=completed&per_page=15",
    ])
    if not runs_data:
        return False
    for run in runs_data.get("workflow_runs", []):
        if not isinstance(run, dict):
            continue
        if run.get("event") != "workflow_dispatch" or run.get("conclusion") != "success":
            continue
        donor_sha = str(run.get("head_sha", "")).lower()
        donor_run_id = run.get("id")
        if len(donor_sha) != 40 or not isinstance(donor_run_id, int):
            continue
        if donor_sha == sha or not trees_identical(base_group, donor_sha, sha):
            continue
        if not _has_active_artifact(repo, f"graf-full-ci-rc-sha-{donor_sha}"):
            continue
        artifact_name = f"graf-full-component-{base_group}-rc-sha-{donor_sha}-{donor_run_id}"
        if slot:
            artifact_name = f"{artifact_name}-{slot}"
        if not _has_active_artifact(repo, artifact_name):
            continue
        with tempfile.TemporaryDirectory(prefix="graf-reuse-") as tmp:
            dl = subprocess.run(
                ["gh", "run", "download", str(donor_run_id), "--repo", repo, "-n", artifact_name, "-D", tmp],
                capture_output=True,
                text=True,
                check=False,
            )
            if dl.returncode != 0:
                continue
            tmp_path = Path(tmp)
            candidates = list(tmp_path.rglob(result_file.name))
            if len(candidates) != 1:
                continue
            donor_result = json.loads(candidates[0].read_text(encoding="utf-8"))
            expected_component = "macos_app" if component == "macos" else "server"
            if (
                donor_result.get("component") != expected_component
                or donor_result.get("status") != "passed"
                or donor_result.get("skipped_gates") != []
                or str(donor_result.get("requested_sha", "")).lower() != donor_sha
                or str(donor_result.get("observed_sha_start", "")).lower() != donor_sha
                or str(donor_result.get("observed_sha_end", "")).lower() != donor_sha
                or str(donor_result.get("run_id", "")) != str(donor_run_id)
            ):
                continue
            if shard is not None:
                if report_dir is None or "/" not in shard:
                    continue
                shard_idx, shard_total = shard.split("/", 1)
                if not (shard_idx.isdigit() and shard_total.isdigit() and int(shard_total) > 0):
                    continue
                donor_shard = donor_result.get("shard")
                if donor_shard is not None and str(donor_shard) != shard:
                    continue
                full_files = list(tmp_path.rglob(f"parallel-full-nodeids-{shard_idx}.txt"))
                slice_files = list(tmp_path.rglob(f"shard-nodeids-{shard_idx}.txt"))
                if len(full_files) != 1 or len(slice_files) != 1:
                    continue
                if full_files[0].stat().st_size == 0 or slice_files[0].stat().st_size == 0:
                    continue
                report_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(full_files[0], report_dir / f"parallel-full-nodeids-{shard_idx}.txt")
                shutil.copy2(slice_files[0], report_dir / f"shard-nodeids-{shard_idx}.txt")
            donor_result["requested_sha"] = sha
            donor_result["observed_sha_start"] = sha
            donor_result["observed_sha_end"] = sha
            if run_id:
                donor_result["run_id"] = run_id
            donor_result["reused_from_sha"] = donor_sha
            donor_result["reused_from_run_id"] = donor_run_id
            result_file.parent.mkdir(parents=True, exist_ok=True)
            result_file.write_text(json.dumps(donor_result, sort_keys=True) + "\n", encoding="utf-8")
            print(f"component_reused=true component={component} slot={slot or 'default'} donor_sha={donor_sha} donor_run_id={donor_run_id}")
            return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    digest_cmd = sub.add_parser("digest")
    digest_cmd.add_argument("--component", choices=("macos", "server"), required=True)
    digest_cmd.add_argument("--sha", default="HEAD")
    check_cmd = sub.add_parser("check")
    check_cmd.add_argument("--component", choices=("macos", "server-strict", "server-performance", "server-parallel"), required=True)
    check_cmd.add_argument("--slot", default="")
    check_cmd.add_argument("--sha", required=True)
    check_cmd.add_argument("--repository", required=True)
    check_cmd.add_argument("--result-file", type=Path, required=True)
    check_cmd.add_argument("--report-dir", type=Path)
    check_cmd.add_argument("--shard")
    check_cmd.add_argument("--run-id", default="")
    args = parser.parse_args(argv)
    if args.cmd == "digest":
        print(subtree_digest(args.component, args.sha))
        return 0
    ok = try_reuse(
        component=args.component,
        slot=args.slot,
        sha=args.sha.lower(),
        repo=args.repository,
        result_file=args.result_file,
        report_dir=args.report_dir,
        shard=args.shard,
        run_id=args.run_id,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
