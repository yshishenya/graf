from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ci_fast_unit_scope_isolates_domains_and_falls_back() -> None:
    mod = _load("ci_fast_unit_scope", "scripts/ci_fast_unit_scope.py")
    all_units = sorted((ROOT / "apps/server/tests/unit").glob("test_*.py"))

    billing_targets = mod.resolve_unit_targets(
        ["apps/server/src/twobrain_rec_server/billing/catalog.py"], ROOT
    )
    assert billing_targets and "tests/unit/test_billing_domain.py" in billing_targets
    assert len(billing_targets) < len(all_units)

    cabinet_targets = mod.resolve_unit_targets(
        ["apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js"], ROOT
    )
    assert "tests/unit/test_settings_view_models.py" in cabinet_targets
    assert "tests/unit/test_cabinet_web_shell.py" in cabinet_targets
    assert "tests/unit/test_billing_money_path_e2e.py" in cabinet_targets
    assert "tests/unit/test_billing_domain.py" in cabinet_targets
    assert "tests/unit/test_content_export_request_runtime.py" in cabinet_targets
    assert len(cabinet_targets) < len(all_units)

    pa_targets = mod.resolve_unit_targets(
        ["apps/server/src/twobrain_rec_server/product_analytics/activation_fence.py"], ROOT
    )
    assert "tests/unit/test_local_retention.py" in pa_targets
    assert "tests/unit/test_result_visibility.py" in pa_targets
    assert len(pa_targets) < len(all_units)

    cal_targets = mod.resolve_unit_targets(
        ["apps/server/src/twobrain_rec_server/calendar/normalize.py"], ROOT
    )
    assert "tests/unit/test_cabinet_view_models.py" in cal_targets
    assert len(cal_targets) < len(all_units)

    # Shared core, domain entities, or unknown paths must keep full unit-suite coverage.
    for fallback_path in (
        "apps/server/src/twobrain_rec_server/domain/statuses.py",
        "apps/server/src/twobrain_rec_server/db/models/meeting.py",
        "apps/server/src/twobrain_rec_server/api/auth.py",
        "apps/server/src/twobrain_rec_server/config.py",
        "unknown/new_binary.dat",
    ):
        assert mod.resolve_unit_targets([fallback_path], ROOT) == [], fallback_path


def test_ci_governance_scope_isolates_areas_and_falls_back() -> None:
    mod = _load("ci_governance_scope", "scripts/ci_governance_scope.py")

    dev_targets = mod.resolve_governance_targets(["scripts/dev-harness.py"], ROOT)
    assert "tests/governance/test_dev_promotion_transaction.py" in dev_targets
    assert "tests/governance/test_graf_local_adapter.py" in dev_targets
    assert "tests/governance/test_windows_pr_junit.py" not in dev_targets

    win_targets = mod.resolve_governance_targets([".github/workflows/windows-pr.yml"], ROOT)
    assert win_targets == sorted({
        "tests/governance/test_install_ci_ffmpeg.py",
        "tests/governance/test_pr_scope.py",
        "tests/governance/test_windows_pr_junit.py",
    })

    rel_targets = mod.resolve_governance_targets([".github/workflows/release-full.yml"], ROOT)
    for expected in (
        "tests/governance/test_ci_guard.py",
        "tests/governance/test_ci_pipeline_optimizations.py",
        "tests/governance/test_install_ci_ffmpeg.py",
        "tests/governance/test_master_full_workflow.py",
        "tests/governance/test_manual_deploy.py",
        "tests/governance/test_ci_event_identity.py",
        "tests/governance/test_validator_safety.py",
    ):
        assert expected in rel_targets

    cd_targets = mod.resolve_governance_targets(["infra/scripts/cd-remote.sh"], ROOT)
    for expected in (
        "tests/governance/test_ci_guard.py",
        "tests/governance/test_release_images.py",
        "tests/governance/test_release_sha_proof.py",
        "tests/governance/test_dev_runtime_identity.py",
    ):
        assert expected in cd_targets

    meta_targets = mod.resolve_governance_targets(["scripts/validate-pr-metadata.py"], ROOT)
    for expected in (
        "tests/governance/test_ci_guard.py",
        "tests/governance/test_validator_safety.py",
        "tests/governance/test_governance_workflow.py",
        "tests/governance/test_release_candidate.py",
        "tests/governance/test_release_train.py",
    ):
        assert expected in meta_targets

    for full_path in (
        "scripts/ci-pr-scope.py",
        ".github/workflows/governance-fast.yml",
        ".specify/memory/constitution.md",
        "tests/governance/shared_helper.py",
    ):
        assert mod.resolve_governance_targets([full_path], ROOT) == ["tests/governance"], full_path


def test_ci_pr_scope_detects_cabinet_only_and_skips_non_macos_workflows() -> None:
    scope = _load("ci_pr_scope", "scripts/ci-pr-scope.py")

    assert scope.macos_scope(["apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js"]) == "cabinet_only"
    assert scope.macos_scope(["apps/server/src/twobrain_rec_server/cabinet/../../api/auth.py"]) == "full"
    assert scope.macos_scope(["apps/macos/Package.swift"]) == "full"
    assert scope.macos_scope([".github/workflows/release-full.yml"]) == "none"
    assert not scope.macos_required([".github/workflows/release-full.yml"])


def test_release_component_reuse_fail_closed_and_subtree_sensitivity(tmp_path: Path) -> None:
    reuse = _load("release_component_reuse", "scripts/release_component_reuse.py")

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    git("config", "user.name", "Reuse Contract")
    git("config", "user.email", "reuse@example.test")
    (tmp_path / "apps/macos").mkdir(parents=True)
    (tmp_path / "apps/windows").mkdir(parents=True)
    (tmp_path / "apps/macos/a.swift").write_text("// one\n")
    (tmp_path / "apps/windows/a.cpp").write_text("// one\n")
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")

    (tmp_path / "apps/windows/a.cpp").write_text("// two\n")
    git("add", ".")
    git("commit", "-qm", "windows only")
    win_sha = git("rev-parse", "HEAD")
    assert reuse.trees_identical("macos", base, win_sha, cwd=tmp_path)
    assert not reuse.trees_identical("server", base, win_sha, cwd=tmp_path)

    (tmp_path / "tests/macos").mkdir(parents=True)
    (tmp_path / "tests/macos/fixture.json").write_text("{}\n")
    git("add", ".")
    git("commit", "-qm", "macos fixture change")
    fixture_sha = git("rev-parse", "HEAD")
    assert not reuse.trees_identical("macos", win_sha, fixture_sha, cwd=tmp_path)
    assert reuse.trees_identical("server", win_sha, fixture_sha, cwd=tmp_path)

    (tmp_path / "apps/macos/a.swift").write_text("// two\n")
    git("add", ".")
    git("commit", "-qm", "macos change")
    mac_sha = git("rev-parse", "HEAD")
    assert not reuse.trees_identical("macos", fixture_sha, mac_sha, cwd=tmp_path)
    assert not reuse.trees_identical("server", fixture_sha, mac_sha, cwd=tmp_path)

    (tmp_path / "infra/server").mkdir(parents=True)
    (tmp_path / "infra/server/Dockerfile").write_text("FROM python:3.13\n")
    git("add", ".")
    git("commit", "-qm", "infra dockerfile")
    infra_sha = git("rev-parse", "HEAD")
    assert not reuse.trees_identical("server", mac_sha, infra_sha, cwd=tmp_path)

    assert not reuse.try_reuse(
        component="macos",
        slot="",
        sha=mac_sha,
        repo="",
        result_file=tmp_path / "macos-result.json",
        report_dir=None,
        shard=None,
    )


def test_ci_local_and_runner_handle_empty_and_whitespace_fast_unit_targets_under_bash3() -> None:
    res = subprocess.run(
        [
            "/bin/bash",
            "-c",
            (
                "set -euo pipefail; "
                "f() { local fast_unit_targets=(); local fast_targets_str=''; "
                "if (( ${#fast_unit_targets[@]} > 0 )); then fast_targets_str=\"${fast_unit_targets[*]}\"; fi; "
                "GRAF_FAST_UNIT_TARGETS=\"$fast_targets_str\" true; }; f; "
                "GRAF_FAST_UNIT_TARGETS='   '; selection=(-q tests/unit); fast_targets=(tests/unit); "
                "if [[ -n \"${GRAF_FAST_UNIT_TARGETS:-}\" ]]; then read -r -a fast_targets <<< \"$GRAF_FAST_UNIT_TARGETS\"; "
                "if (( ${#fast_targets[@]} > 0 )); then selection=(-q \"${fast_targets[@]}\"); else fast_targets=(tests/unit); fi; fi; "
                "printf '%s\\n' \"${selection[*]}\""
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert res.stdout.strip() == "-q tests/unit"


def test_run_governance_shard_accepts_target_subset(tmp_path: Path) -> None:
    shard_mod = _load("run_governance_shard", "scripts/run-governance-shard.py")
    ev = tmp_path / "evidence"
    for idx in range(4):
        code = shard_mod.run_shard(
            f"{idx}/4",
            ev,
            1,
            ["tests/governance/test_pr_scope.py", "tests/governance/test_windows_pr_junit.py"],
        )
        assert code == 0
    assert shard_mod.verify_shards(ev, 4) == 0
    collected = (ev / "governance-full-nodeids-0.txt").read_text().splitlines()
    assert json.dumps(collected) and all("test_dev_" not in node for node in collected)
