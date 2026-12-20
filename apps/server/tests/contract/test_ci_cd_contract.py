from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
LOCAL_CI = ROOT / "infra/scripts/ci-local.sh"
REMOTE_CD = ROOT / "infra/scripts/cd-remote.sh"
FULL_CI_WORKFLOW = ROOT / ".github/workflows/release-full.yml"
FULL_CI_VALIDATOR = ROOT / "scripts/validate-full-ci-workflow.py"
MACOS_DIAGNOSTIC_WORKFLOW = ROOT / ".github/workflows/macos-diagnostic.yml"
MACOS_PR_WORKFLOW = ROOT / ".github/workflows/macos-pr.yml"
MACOS_TEST_RUNNER = ROOT / "apps/macos/Scripts/run-swift-tests.sh"
SIGNING_CUSTODY_TEST = ROOT / "apps/macos/Installer/Scripts/test-release-signing-custody.sh"


def test_macos_workflows_cache_swift_build_without_gating_validation() -> None:
    expected_key = (
        "swift-macos15-${{ runner.os }}-${{ runner.arch }}-spm6.0.3-xcode16.2-"
        "${{ hashFiles('apps/macos/Package.resolved') }}-"
        "${{ hashFiles('apps/macos/**/*.swift', 'apps/macos/Package.swift') }}-v2"
    )
    for workflow in (MACOS_PR_WORKFLOW, FULL_CI_WORKFLOW):
        text = workflow.read_text(encoding="utf-8")
        assert "actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9" in text
        assert "id: swift-cache" in text
        assert "apps/macos/.build" in text
        assert "~/.cache/org.swift.swiftpm" in text
        assert "~/Library/Caches/org.swift.swiftpm" in text
        assert expected_key in text
        assert "restore-keys: |\n            swift-macos15-${{ runner.os }}-${{ runner.arch }}-spm6.0.3-xcode16.2-\n" in text
        assert "Select installed Swift 6.0.3" in text
        # A cache hit must never replace or skip a validation step; it only
        # refreshes timestamps so llbuild can honor incremental state.
        assert "if: steps.swift-cache.outputs.cache-hit == 'true'" in text
        assert "find apps/macos/.build -exec touch {} +" in text
        for command in ("swift build --package-path apps/macos", "bash apps/macos/Scripts/run-swift-tests.sh"):
            assert command in text


def test_local_ci_evidence_uses_compiled_products_not_the_build_cache() -> None:
    text = LOCAL_CI.read_text(encoding="utf-8")
    assert "macos-build=$repo_root/apps/macos/.build" not in text
    for name in (
        "macos-product-two-brain-rec-app",
        "macos-product-contract-validation",
        "macos-tests",
    ):
        assert name in text
    assert "$repo_root/apps/macos/.build/debug/" in text

    # The .build tree persists between runs, so evidence may only be bound to
    # products this package actually builds; a leftover from an older checkout
    # must never satisfy the existence check.
    package = (ROOT / "apps/macos" / "Package.swift").read_text(encoding="utf-8")
    products = re.findall(r'"macos-product-[a-z0-9-]+:([A-Za-z0-9]+)"', text)
    assert products, "compiled-product evidence list is missing"
    for product in products:
        assert f'"{product}"' in package, f"artifact is not a package product: {product}"


def run(*args: str, cwd: Path = ROOT, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        env={**os.environ, **(env or {})},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )


def run_stubbed_ci(
    changed_files: str,
    mode: str,
    *,
    diff_available: bool = True,
    fail_stage: str = "",
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    script = r'''
source "$1"
repo_root="${GRAF_TEST_REPO_ROOT:-$repo_root}"
uname() {
  # The lane-selection contract is platform-independent; model the macOS
  # branch explicitly so the contract is deterministic on GitHub's Linux runner.
  printf 'Darwin\n'
}
git() {
  # The fixture supplies a synthetic classified diff. Keep the checkout
  # snapshot clean so assertions exercise lane selection, not this test file's
  # own uncommitted edit.
  if [[ "$*" == "status --porcelain --untracked-files=all" ]]; then
    return 0
  fi
  command git "$@"
}
changed_files() {
  [[ "$GRAF_TEST_DIFF_AVAILABLE" == "true" ]] || return 1
  printf '%s\n' "$GRAF_TEST_CHANGED_FILES"
}
calendar_performance_test_path() {
  printf '%s\n' "$GRAF_TEST_PERFORMANCE_PROOF"
}
run_step() {
  local name="$1"
  if [[ "$name" == "Development process preflight" && "${GRAF_TEST_REAL_PREFLIGHT:-}" == "1" ]]; then
    shift
    "$@" || return $?
  fi
  if [[ "$name" == "related behavior tests" ]]; then
    # Use the real selector while leaving actual product execution to its
    # separate focused acceptance. Drop only --run from this fixture call.
    shift 2
    local paths="$1"
    shift 2
    behavior_tests "$paths" "$@" || return $?
  fi
  if [[ "$name" == "server lint" || "$name" == "python compile" ]]; then
    printf 'static_command=%s\n' "$*"
  fi
  if [[ "$name" == "server tests" || "$name" == "calendar performance proof" ]]; then
    printf 'server_test_gate=%s\n' "$4"
  fi
  if [[ "$name" == "changed server tests" || "$name" == "CI contracts" ]]; then
    printf 'test_command=%s\n' "$*"
  fi
  if [[ "$name" == "$GRAF_TEST_FAIL_STAGE" ]]; then
    printf 'ci_stage=%s status=fail duration_seconds=0\n' "$name"
    return 17
  fi
  printf 'ci_stage=%s status=pass duration_seconds=0\n' "$name"
}
main "$2"
'''
    return run(
        "bash",
        "-c",
        script,
        "contract",
        str(LOCAL_CI),
        mode,
        env={
            # This fixture owns its synthetic diff; explicit test overrides follow.
            "GRAF_CI_BASE_REF": "",
            "GRAF_PERFORMANCE_GATE": "auto",
            "GRAF_SKIP_GOVERNANCE_TESTS": "0",
            "GRAF_TEST_CHANGED_FILES": changed_files,
            "GRAF_TEST_DIFF_AVAILABLE": str(diff_available).lower(),
            "GRAF_TEST_FAIL_STAGE": fail_stage,
            "GRAF_TEST_PERFORMANCE_PROOF": (
                "tests/integration/test_calendar_auto_context_match.py"
            ),
            **(env or {}),
        },
    )


def test_local_ci_requires_an_explicit_lane_before_any_stage() -> None:
    result = run(str(LOCAL_CI))

    assert result.returncode == 2
    assert "usage:" in result.stdout
    assert "ci_stage=" not in result.stdout


def test_local_ci_help_is_explicit_and_runs_no_stage() -> None:
    result = run(str(LOCAL_CI), "--help")

    assert result.returncode == 0
    assert "--fast|--full" in result.stdout
    assert "ci_stage=" not in result.stdout


def test_shared_cabinet_change_selects_unchanged_behavior_proofs() -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js",
        "--fast",
    )

    assert result.returncode == 0, result.stdout
    assert "ci_stage=related behavior tests status=pass" in result.stdout
    plan = next(json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"'))
    assert plan["tests"] == [
        "tests/contract/test_cabinet_static_assets_contract.py",
        "tests/contract/test_settings_ui_contract.py",
    ]
    assert plan["covered_tests"] == ["tests/unit/test_settings_view_models.py"]
    assert "ci_stage=server tests status=pass" in result.stdout
    assert "coverage=partial next_gate=full_before_release" in result.stdout


def behavior_repo(tmp_path: Path) -> Path:
    """Small real Git/pytest fixture, without product imports or a database."""
    for relative in ("infra/scripts/ci-local.sh", "scripts/ci-behavior-tests.py"):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    for relative in (
        "contract/test_cabinet_static_assets_contract.py",
        "contract/test_settings_ui_contract.py",
        "unit/test_settings_view_models.py",
        "contract/test_calendar_auto_context_contract.py",
        "integration/test_calendar_auto_context_match.py",
        "contract/test_openapi_contract_drift.py",
        "contract/test_copy_convention_contract.py",
        "contract/test_account_routes.py",
    ):
        target = tmp_path / "apps/server/tests" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        name = ("test_cabinet_rail_node_harness_keeps_responsive_defaults_and_manual_state"
                if "static_assets" in relative else
                "test_sc017_one_hundred_warmed_atomic_consumptions_are_within_50ms_p95"
                if "integration/test_calendar" in relative else
                "test_runtime_openapi_matches_committed_contract"
                if "openapi_contract_drift" in relative else
                "test_account_close_routes_have_browser_and_desktop_variants_with_csrf_dependency"
                if "account_routes" in relative else "test_fixture")
        target.write_text(f"def {name}():\n    assert True\n")
    (tmp_path / ".gitignore").write_text(".venv/\n.pytest_cache/\n__pycache__/\n")
    for args in (("init", "-q"), ("config", "user.email", "ci-contract@example.test"),
                 ("config", "user.name", "CI Contract"), ("add", "."), ("commit", "-qm", "base")):
        assert run("git", *args, cwd=tmp_path).returncode == 0
    return tmp_path / "infra/scripts/ci-local.sh"


CALENDAR_PROOFS = [
    "tests/contract/test_calendar_auto_context_contract.py",
    "tests/integration/test_calendar_auto_context_match.py",
]


@pytest.mark.parametrize("path", [
    "src/twobrain_rec_server/calendar/matching.py",
    "src/twobrain_rec_server/calendar/consumption.py",
    "src/twobrain_rec_server/api/calendar.py",
    "src/twobrain_rec_server/db/models/calendar.py",
    "src/twobrain_rec_server/db/migrations/versions/0021_calendar_auto_context_match.py",
    *CALENDAR_PROOFS,
])
def test_calendar_changes_select_existing_contract_and_integration(path: str) -> None:
    result = run_stubbed_ci("apps/server/" + path, "--plan")
    assert result.returncode == 0, result.stdout
    plan = json.loads(result.stdout)
    api_contract = path == "src/twobrain_rec_server/api/calendar.py"
    assert plan["tests"] == sorted(CALENDAR_PROOFS + (
        ["tests/contract/test_openapi_contract_drift.py"] if api_contract else []
    ))
    assert [group["name"] for group in plan["groups"]] == (
        ["calendar-auto-context", "openapi-contract"] if api_contract
        else ["calendar-auto-context"]
    )
    assert "PostgreSQL" in plan["environment"] and "Docker" in plan["environment"]
    assert plan["coverage"] == "partial"


@pytest.mark.parametrize("path", [
    "apps/server/src/twobrain_rec_server/api/schemas.py",
    "apps/server/src/twobrain_rec_server/main.py",
    "specs/012-server-ingest-foundation/contracts/openapi.yaml",
])
def test_api_changes_select_the_openapi_contract_proof(path: str) -> None:
    result = run_stubbed_ci(path, "--plan")
    assert result.returncode == 0, result.stdout
    plan = json.loads(result.stdout)
    assert plan["tests"] == ["tests/contract/test_openapi_contract_drift.py"]
    assert [group["name"] for group in plan["groups"]] == ["openapi-contract"]
    assert "PostgreSQL" in plan["environment"] and "Docker" in plan["environment"]
    assert plan["coverage"] == "partial"


@pytest.mark.parametrize("path", [
    "apps/server/src/twobrain_rec_server/public/web.py",
    "apps/server/src/twobrain_rec_server/public/consent.py",
])
def test_public_web_changes_select_the_public_contract_proofs(path: str) -> None:
    """A redirect change reached only the release run, where its contract failed late."""
    result = run_stubbed_ci(path, "--plan")
    assert result.returncode == 0, result.stdout
    plan = json.loads(result.stdout)
    assert "public-web" in {group["name"] for group in plan["groups"]}
    assert "tests/contract/test_public_traffic_measurement_contract.py" in plan["tests"]
    assert "PostgreSQL" in plan["environment"]
    assert plan["coverage"] == "partial"


@pytest.mark.parametrize("fail_stage", ["", "related behavior tests"])
def test_contract_only_fast_runs_drift_once_and_propagates_failure(fail_stage: str) -> None:
    result = run_stubbed_ci("specs/012-server-ingest-foundation/contracts/openapi.yaml", "--fast", fail_stage=fail_stage)
    assert result.returncode == (17 if fail_stage else 0), result.stdout
    plans = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"')]
    assert [plan["tests"] for plan in plans] == [["tests/contract/test_openapi_contract_drift.py"]]
    assert result.stdout.count("ci_stage=related behavior tests ") == 1
    assert "ci_stage=server tests " not in result.stdout


def test_calendar_api_change_keeps_both_proof_owners() -> None:
    result = run_stubbed_ci("apps/server/src/twobrain_rec_server/api/calendar.py", "--plan")
    assert result.returncode == 0, result.stdout
    plan = json.loads(result.stdout)
    assert set(plan["tests"]) == set(CALENDAR_PROOFS) | {
        "tests/contract/test_openapi_contract_drift.py",
    }
    assert [group["name"] for group in plan["groups"]] == [
        "calendar-auto-context", "openapi-contract",
    ]


@pytest.mark.parametrize("path,group,target", [
    ("apps/server/src/twobrain_rec_server/cabinet/templates/cabinet/settings.html",
     "copy-conventions", "tests/contract/test_copy_convention_contract.py"),
    ("apps/server/src/twobrain_rec_server/cabinet/rendering.py",
     "copy-conventions", "tests/contract/test_copy_convention_contract.py"),
    ("apps/server/src/twobrain_rec_server/auth/account_merge.py",
     "account-routes", "tests/contract/test_account_routes.py"),
])
def test_copy_and_account_changes_select_their_contract_proofs(
    path: str, group: str, target: str,
) -> None:
    result = run_stubbed_ci(path, "--plan")
    assert result.returncode == 0, result.stdout
    plan = json.loads(result.stdout)
    assert target in plan["tests"]
    assert group in {item["name"] for item in plan["groups"]}
    assert "no database or Docker" in plan["environment"]


def test_mixed_calendar_behavior_files_have_one_owner_and_keep_unit_checks() -> None:
    paths = "\n".join([
        "apps/server/src/twobrain_rec_server/calendar/matching.py",
        "apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js",
        *("apps/server/" + target for target in CALENDAR_PROOFS),
        "unknown/file.bin",
    ])
    result = run_stubbed_ci(paths, "--fast")
    assert result.returncode == 0, result.stdout
    plan = next(json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"'))
    assert len(plan["tests"]) == len(set(plan["tests"])) == 4
    assert set(CALENDAR_PROOFS) <= set(plan["tests"])
    assert plan["covered_tests"] == ["tests/unit/test_settings_view_models.py"]
    assert "unknown/file.bin" in plan["changed_paths"]
    assert "ci_stage=changed server tests" not in result.stdout
    assert "ci_stage=calendar performance proof" not in result.stdout
    assert result.stdout.count("ci_stage=related behavior tests status=pass") == 1
    assert result.stdout.count("ci_stage=server tests status=pass") == 1
    assert "coverage=partial next_gate=full_before_release" in result.stdout


@pytest.mark.parametrize("covered", [CALENDAR_PROOFS[0], "tests/unit", "tests"])
def test_calendar_covered_union_is_disjoint_and_validated(tmp_path: Path, covered: str) -> None:
    behavior_repo(tmp_path)
    paths = ["apps/server/src/twobrain_rec_server/calendar/matching.py",
             "apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js"]
    result = subprocess.run(
        [sys.executable, str(tmp_path / "scripts/ci-behavior-tests.py"), "--plan", "--covered", covered],
        input="\n".join(paths + paths), text=True, capture_output=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    plan = json.loads(result.stdout)
    selected = set(plan["tests"])
    already = set(plan["covered_tests"])
    assert not selected & already
    assert len(plan["tests"]) + len(plan["covered_tests"]) == len(selected | already) == 5
    assert set(CALENDAR_PROOFS) <= selected | already
    assert plan["changed_paths"] == sorted(paths)
    assert already == {target for target in selected | already
                       if target == covered or target.startswith(covered + "/")}


def test_calendar_source_rename_keeps_old_path_and_unknown_destination(tmp_path: Path) -> None:
    runner = behavior_repo(tmp_path)
    source = tmp_path / "apps/server/src/twobrain_rec_server/calendar/matching.py"
    source.parent.mkdir(parents=True)
    source.write_text("# source\n")
    assert run("git", "add", ".", cwd=tmp_path).returncode == 0
    assert run("git", "commit", "-qm", "source", cwd=tmp_path).returncode == 0
    destination = tmp_path / "unknown calendar.py"
    source.rename(destination)
    result = run(str(runner), "--plan", cwd=tmp_path, env={"GRAF_CI_BASE_REF": "HEAD"})
    assert result.returncode == 0, result.stdout
    plan = json.loads(result.stdout)
    assert plan["changed_paths"] == sorted([str(source.relative_to(tmp_path)), destination.name])
    assert plan["tests"] == CALENDAR_PROOFS and plan["coverage"] == "partial"


@pytest.mark.parametrize("condition", ["missing", "empty", "syntax", "symlink",
                                       "performance_removed", "performance_renamed"])
def test_calendar_missing_or_invalid_proof_fails_before_runtime(tmp_path: Path, condition: str) -> None:
    runner = behavior_repo(tmp_path)
    source = tmp_path / "apps/server/src/twobrain_rec_server/calendar/matching.py"
    source.parent.mkdir(parents=True)
    source.write_text("# changed source\n")
    target = tmp_path / "apps/server" / CALENDAR_PROOFS[int(condition.startswith("performance_"))]
    if condition == "missing":
        target.unlink()
    elif condition == "empty":
        target.write_text("# no tests\n")
    elif condition == "syntax":
        target.write_text("def test_broken(:\n")
    elif condition.startswith("performance_"):
        original = target.read_text()
        target.write_text("def test_other():\n    assert True\n" if condition == "performance_removed"
                          else original.replace("test_sc017_", "test_renamed_"))
    else:
        outside = tmp_path.parent / (tmp_path.name + "-outside.py")
        outside.write_text(target.read_text())
        target.unlink()
        target.symlink_to(outside)
    result = run(str(runner), "--focused", cwd=tmp_path, env={"GRAF_CI_BASE_REF": "HEAD"})
    assert result.returncode != 0, result.stdout
    assert "ci_focused_result=fail" in result.stdout
    assert "server_venv_missing" not in result.stdout


@pytest.mark.parametrize("condition", ["pass", "skip", "deselect", "failure", "runner_failure",
                                       "performance_deselect", "performance_wrong_module"])
def test_calendar_executor_uses_isolated_runner_and_requires_execution(tmp_path: Path, condition: str) -> None:
    runner = behavior_repo(tmp_path)
    source = tmp_path / "apps/server/src/twobrain_rec_server/calendar/matching.py"
    source.parent.mkdir(parents=True)
    source.write_text("# changed source\n")
    target = tmp_path / "apps/server" / CALENDAR_PROOFS[0]
    if condition == "skip":
        target.write_text("import pytest\n@pytest.mark.skip(reason='fixture')\n" + target.read_text())
    elif condition == "failure":
        target.write_text(target.read_text().replace("assert True", "assert False"))
    elif condition == "deselect":
        (target.parent / "conftest.py").write_text(
            "def pytest_collection_modifyitems(items):\n"
            "    items[:] = [i for i in items if 'contract/test_calendar' not in i.nodeid]\n"
        )
    elif condition.startswith("performance_"):
        integration = tmp_path / "apps/server" / CALENDAR_PROOFS[1]
        integration.write_text(integration.read_text() + "\ndef test_other():\n    assert True\n")
        (integration.parent / "conftest.py").write_text(
            "def pytest_collection_modifyitems(items):\n"
            "    items[:] = [i for i in items if not ('integration/test_calendar' in i.nodeid "
            "and 'sc017' in i.name)]\n"
        )
        if condition == "performance_wrong_module":
            target.write_text(target.read_text() +
                              "\ndef test_sc017_one_hundred_warmed_atomic_consumptions_are_within_50ms_p95():\n"
                              "    assert True\n")
    python = tmp_path / "apps/server/.venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    spy = tmp_path / "apps/server/scripts/run_local_postgres_tests.sh"
    spy.parent.mkdir(parents=True)
    # This contract proves command wiring only; real PostgreSQL acceptance is separate.
    spy.write_text("#!/bin/bash\nexec " + shlex.quote(sys.executable) + " -c " + shlex.quote(
        "import json,os,subprocess,sys; from pathlib import Path; "
        "Path('runner-command.json').write_text(json.dumps({'args':sys.argv[1:],"
        "'gate':os.environ.get('GRAF_PERFORMANCE_GATE'),'filters':os.environ.get('PYTEST_ADDOPTS')})); "
        + ("sys.exit(17)" if condition == "runner_failure" else
           "sys.exit(subprocess.call([sys.executable,'-m','pytest',*sys.argv[2:]]))")
    ) + ' "$@"\n')
    result = run(str(runner), "--focused", cwd=tmp_path, env={
        "GRAF_CI_BASE_REF": "HEAD", "GRAF_PERFORMANCE_GATE": "report",
        "PYTEST_ADDOPTS": "-k should_not_filter",
    })
    command = json.loads((tmp_path / "apps/server/runner-command.json").read_text())
    assert command["args"][0] == "--focused" and "--partitioned" not in command["args"]
    assert command["gate"] == "required" and command["filters"] == ""
    assert command["args"].count("--junitxml") == 1
    assert command["args"][-2:] == CALENDAR_PROOFS
    if condition == "pass":
        assert result.returncode == 0 and "2 passed" in result.stdout, result.stdout
    else:
        assert result.returncode == (17 if condition == "runner_failure" else 1 if condition == "failure" else 2)
        assert "ci_focused_result=fail" in result.stdout


def test_local_plan_and_fast_share_groups_without_repeating_changed_files() -> None:
    paths = (
        "apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js\n"
        "apps/server/src/twobrain_rec_server/cabinet/web_routes/settings.py\n"
        "apps/server/tests/contract/test_cabinet_static_assets_contract.py\n"
        "apps/server/tests/contract/test_settings_ui_contract.py\n"
        "unknown/other.bin"
    )
    local = run_stubbed_ci(paths, "--plan")
    fast = run_stubbed_ci(paths, "--fast")
    assert local.returncode == fast.returncode == 0
    local_plan = json.loads(local.stdout)
    fast_plan = next(json.loads(line) for line in fast.stdout.splitlines() if line.startswith('{"'))
    assert local_plan["groups"] == fast_plan["groups"]
    assert set(local_plan["tests"]) == set(fast_plan["tests"] + fast_plan["covered_tests"])
    assert local_plan["scope"] == "working_tree_diagnostic"
    assert local_plan["coverage"] == "partial"
    assert fast.stdout.count("ci_stage=related behavior tests status=pass") == 1
    assert "ci_stage=changed server tests" not in fast.stdout
    assert fast.stdout.index("ci_stage=python compile") < fast.stdout.index("ci_stage=related behavior tests")
    assert fast.stdout.index("ci_stage=related behavior tests") < fast.stdout.index("ci_stage=server tests")


def test_plan_is_read_only_and_preserves_real_git_rename_and_special_paths(tmp_path: Path) -> None:
    runner = behavior_repo(tmp_path)
    original = tmp_path / "apps/server/src/twobrain_rec_server/cabinet/templates/old file.html"
    original.parent.mkdir(parents=True)
    original.write_text("before\n")
    assert run("git", "add", ".", cwd=tmp_path).returncode == 0
    assert run("git", "commit", "-qm", "source", cwd=tmp_path).returncode == 0
    base = run("git", "rev-parse", "HEAD", cwd=tmp_path).stdout.strip()
    renamed = original.with_name("меню $() `touch injected` ' \".html")
    original.rename(renamed)
    spies = tmp_path / ".venv/bin"
    spies.mkdir(parents=True)
    for name in ("docker", "uv", "pytest", "node", "curl", "gh", "swift"):
        executable = spies / name
        executable.write_text("#!/bin/sh\ntouch injected\nexit 99\n")
        executable.chmod(0o755)
    before = set(tmp_path.rglob("*"))
    result = run(str(runner), "--plan", cwd=tmp_path,
                 env={"GRAF_CI_BASE_REF": base, "PATH": f"{spies}:{os.environ['PATH']}"})
    assert result.returncode == 0, result.stdout
    plan = json.loads(result.stdout)
    assert plan["changed_paths"] == sorted([str(original.relative_to(tmp_path)), str(renamed.relative_to(tmp_path))])
    assert [group["name"] for group in plan["groups"]] == [
        "account-routes", "cabinet-shell", "copy-conventions", "settings",
    ]
    assert plan["dirty_worktree"] is True
    assert len(plan["tests"]) == 5
    assert set(tmp_path.rglob("*")) == before
    assert "ci_local_result" not in result.stdout and "ci_evidence_path" not in result.stdout
    invalid = renamed.with_name("line\nbreak.html")
    renamed.rename(invalid)
    rejected = run(str(runner), "--plan", cwd=tmp_path, env={"GRAF_CI_BASE_REF": base})
    assert rejected.returncode != 0
    assert "unsupported_changed_path" in rejected.stdout
    assert "ci_focused_result=pass" not in rejected.stdout


@pytest.mark.parametrize("condition", ["missing", "empty", "rail_removed"])
def test_missing_mandatory_behavior_proof_fails_before_execution(tmp_path: Path, condition: str) -> None:
    runner = behavior_repo(tmp_path)
    target = tmp_path / "apps/server/tests/contract/test_cabinet_static_assets_contract.py"
    if condition == "missing":
        target.unlink()
    else:
        target.write_text("" if condition == "empty" else "def test_other():\n    pass\n")
    result = run(str(runner), "--focused", cwd=tmp_path, env={"GRAF_CI_BASE_REF": "HEAD"})
    assert result.returncode != 0
    assert "required_test_" in result.stdout
    assert "server_venv_missing" not in result.stdout
    assert not (tmp_path / "apps/server/.venv").exists()


@pytest.mark.parametrize("condition", ["pass", "skip", "deselect", "failure"])
def test_focused_requires_executed_proof_despite_pytest_filters(tmp_path: Path, condition: str) -> None:
    runner = behavior_repo(tmp_path)
    target = tmp_path / "apps/server/tests/contract/test_cabinet_static_assets_contract.py"
    original = target.read_text()
    if condition == "skip":
        target.write_text("import pytest\n@pytest.mark.skip(reason='fixture')\n" + original)
    elif condition == "failure":
        target.write_text(original.replace("assert True", "assert False"))
    if condition == "deselect":
        (target.parent / "conftest.py").write_text(
            "def pytest_collection_modifyitems(items):\n    items[:] = [i for i in items if 'rail_node' not in i.name]\n"
        )
    source = tmp_path / "apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js"
    source.parent.mkdir(parents=True)
    source.write_text("// fixture\n")
    python = tmp_path / "apps/server/.venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    result = run(str(runner), "--focused", cwd=tmp_path, env={
        "GRAF_CI_BASE_REF": "HEAD", "PYTEST_ADDOPTS": "-k should_never_select_anything",
    })
    if condition == "pass":
        assert result.returncode == 0, result.stdout
        assert "3 passed" in result.stdout
        assert "ci_focused_result=pass" in result.stdout
    else:
        assert result.returncode != 0, result.stdout
        assert "ci_focused_result=fail" in result.stdout
        expected = {"skip": "required_behavior_test_skipped", "deselect": "required_test_file_not_executed",
                    "failure": "AssertionError"}
        assert expected[condition] in result.stdout
    assert not (tmp_path / ".dev/ci-evidence").exists()


def test_focused_empty_missing_runtime_and_bad_base_do_not_pass(tmp_path: Path) -> None:
    runner = behavior_repo(tmp_path)
    (tmp_path / "unknown.bin").write_text("fixture\n")
    empty = run(str(runner), "--focused", cwd=tmp_path, env={"GRAF_CI_BASE_REF": "HEAD"})
    assert empty.returncode == 2 and "no_focused_tests_selected" in empty.stdout
    invalid = run(str(runner), "--plan", cwd=tmp_path, env={"GRAF_CI_BASE_REF": "f" * 40})
    assert invalid.returncode != 0 and "invalid_diff_or_explicit_base" in invalid.stdout
    missing = run(str(runner), "--plan", cwd=tmp_path, env={"GRAF_CI_BASE_REF": ""})
    assert missing.returncode == 0 and json.loads(missing.stdout)["diff_available"] is False
    target = tmp_path / "apps/server/tests/contract/test_settings_ui_contract.py"
    target.write_text(target.read_text() + "\n")
    runtime = run(str(runner), "--focused", cwd=tmp_path, env={"GRAF_CI_BASE_REF": "HEAD"})
    assert runtime.returncode != 0 and "server_venv_missing" in runtime.stdout
    explicit_fast = run_stubbed_ci("", "--fast", diff_available=False, env={"GRAF_CI_BASE_REF": "f" * 40})
    assert explicit_fast.returncode != 0 and "ci_stage=" not in explicit_fast.stdout


@pytest.mark.parametrize("mode", ["--fast", "--full"])
@pytest.mark.parametrize("fail_stage", ["", "server lint", "python compile"])
def test_server_static_checks_precede_tests_and_fail_fast(mode: str, fail_stage: str) -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/calendar/matching.py\n"
        "apps/server/tests/contract/test_ci_cd_contract.py",
        mode, fail_stage=fail_stage,
    )
    stages = re.findall(r"ci_stage=(.*?) status=", result.stdout)
    server_tests = {"server tests", "changed server tests", "calendar performance proof", "related behavior tests"}
    assert stages.count("server lint") == 1
    assert "static_command=server lint bash -c cd apps/server && PYTHONPATH=src uv run --extra dev ruff check ." in result.stdout
    if fail_stage != "server lint":
        assert stages.count("python compile") == 1
        assert "static_command=python compile python3 -m compileall -q apps/server/src apps/server/tests apps/server/scripts" in result.stdout
    if fail_stage:
        assert result.returncode == 17, result.stdout
        assert not server_tests.intersection(stages)
        assert result.stdout.count("ci_local_result=fail") == 1
    else:
        assert result.returncode == 0, result.stdout
        selected = {"server tests", "changed server tests", "related behavior tests"} if mode == "--fast" else {"server tests"}
        assert selected.issubset(stages)
        assert stages.index("server lint") < stages.index("python compile")
        assert all(stages.index("python compile") < stages.index(stage) for stage in selected)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("apps/server/src/twobrain_rec_server/api/app.py", "server"),
        ("apps/server/src/twobrain_rec_server/calendar/matching.py", "server"),
        ("apps/server/src/twobrain_rec_server/domain/statuses.py", "server"),
        ("apps/server/src/twobrain_rec_server/auth/sessions.py", "server"),
        ("apps/server/src/twobrain_rec_server/api/auth.py", "server"),
        ("apps/server/tests/unit/test_sample.py", "server"),
        ("apps/server/tests/contract/test_sample.py", "server"),
        ("apps/server/tests/integration/test_sample.py", "server"),
        ("apps/macos/Sources/App.swift", "macos"),
        ("apps/macos/Package.resolved", "macos"),
        ("docs/user-guide.md", "docs"),
        ("changes/unreleased/F211.yaml", "docs"),
        ("changes/releases/v2026.09.14.1/F211.yaml", "docs"),
        ("changes/unreleased/F211.yaml.bak", "infra"),
        ("changes/releases/vfoo/F211.yaml", "unknown"),
        ("changes/scripts/build.py", "unknown"),
        ("docs/agent-guidance/release-and-validation.md", "governance"),
        ("AGENTS.md", "governance"),
        (".github/pull_request_template.md", "governance"),
        ("docs/deployments/2brain-rec/release-v1.md", "infra"),
        ("infra/scripts/ci-local.sh", "infra"),
        (".specify/extensions.yml", "infra"),
        ("unknown/surface.bin", "unknown"),
    ],
)
def test_fast_component_classification_is_fail_closed(path: str, expected: str) -> None:
    result = run(
        "bash",
        "-c",
        'source "$1"; classify_path "$2"',
        "contract",
        str(LOCAL_CI),
        path,
    )

    assert result.returncode == 0, result.stdout
    assert result.stdout.strip() == expected


@pytest.mark.parametrize("scenario", ["archive", "product", "infra", "invalid"])
def test_changelog_metadata_uses_only_necessary_fast_checks(tmp_path: Path, scenario: str) -> None:
    runner = behavior_repo(tmp_path)
    for name in ("check-development-process.py", "validate-changelog-fragments.py", "emit-ci-evidence.py"):
        shutil.copy2(ROOT / "scripts" / name, tmp_path / "scripts" / name)
    fragment = tmp_path / "changes/unreleased/F211.yaml"
    fragment.parent.mkdir(parents=True)
    fragment.write_text(
        'schema_version: 1\nfeature_id: 211\ncategory: Ops\nsummary: "Проверка процесса"\n'
        'issue: 6986\ntasks: [T094]\ncompatibility: "Без изменений"\n'
        'known_limitations: ["Нет"]\nrelease_notes: "Проверка фрагмента"\n'
    )
    for args in (("add", "."), ("commit", "-qm", "metadata"),
                 ("update-ref", "refs/remotes/origin/master", "HEAD")):
        assert run("git", *args, cwd=tmp_path).returncode == 0
    if scenario == "archive":
        archived = tmp_path / "changes/releases/v2026.09.14.1/F211.yaml"
        archived.parent.mkdir(parents=True)
        fragment.rename(archived)
        (tmp_path / "CHANGELOG.md").write_text("# Проверенный выпуск\n")
    else:
        fragment.write_text(fragment.read_text().replace("category: Ops", "category: Invalid")
                            if scenario == "invalid" else fragment.read_text() + "# Изменение\n")
        if scenario in {"product", "infra"}:
            extra = tmp_path / ("apps/server/src/twobrain_rec_server/domain/statuses.py"
                                if scenario == "product" else "infra/scripts/example.sh")
            extra.parent.mkdir(parents=True, exist_ok=True)
            extra.write_text("# Проверяемое изменение\n")
    selected = run("bash", "-c", 'source "$1"; changed_files', "contract", str(runner),
                   env={"GRAF_CI_BASE_REF": "origin/master"})
    assert selected.returncode == 0, selected.stdout
    if scenario == "archive":
        assert set(selected.stdout.splitlines()) == {
            "CHANGELOG.md", "changes/unreleased/F211.yaml", "changes/releases/v2026.09.14.1/F211.yaml",
        }
    assert not (tmp_path / ".specify/feature.json").exists()
    result = run_stubbed_ci(selected.stdout, "--fast", env={
        "GRAF_TEST_REPO_ROOT": str(tmp_path), "GRAF_TEST_REAL_PREFLIGHT": "1",
    })
    if scenario == "invalid":
        assert result.returncode != 0, result.stdout
        assert "invalid category" in result.stdout
        assert "ci_stage=Spec Kit governance" not in result.stdout
        assert "ci_local_result=pass" not in result.stdout
    else:
        assert result.returncode == 0, result.stdout
        assert "development-process: OK feature=repository-only" in result.stdout
        assert ("ci_stage=governance tests" in result.stdout) == (scenario == "infra")
        assert ("ci_stage=CI contracts" in result.stdout) == (scenario == "infra")
        assert ("ci_stage=server tests" in result.stdout) == (scenario == "product")
        assert result.stdout.count("ci_stage=Development process preflight status=pass") == 1


def test_fast_lane_runs_the_union_of_known_components_once() -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/domain/statuses.py\napps/macos/Sources/App.swift\ndocs/user-guide.md",
        "--fast",
    )

    assert result.returncode == 0, result.stdout
    assert "ci_lane requested=fast effective=fast components=server,macos,docs" in result.stdout
    assert result.stdout.count("ci_stage=server tests ") == 1
    assert result.stdout.count("ci_stage=macOS Swift tests ") == 1
    assert result.stdout.count("ci_stage=active CI documentation consistency ") == 1


def test_macos_xctest_process_boundary_matches_local_and_github() -> None:
    command = "bash apps/macos/Scripts/run-swift-tests.sh"
    local_ci = LOCAL_CI.read_text(encoding="utf-8")
    workflow = FULL_CI_WORKFLOW.read_text(encoding="utf-8")
    runner = MACOS_TEST_RUNNER.read_text(encoding="utf-8")

    assert local_ci.count(command) == 2
    assert command in workflow
    assert 'Select installed Swift 6.0.3' in workflow
    assert "unset _SWIFTPM_SKIP_TESTS_LIST" in runner
    assert "swift test --package-path apps/macos list" in runner
    assert '[[ -z "$test_list" ]]' in runner
    assert "swift test --package-path apps/macos --skip-build" in runner
    assert "--parallel" not in runner


def test_macos_signing_scan_uses_native_runner_tooling() -> None:
    custody = SIGNING_CUSTODY_TEST.read_text(encoding="utf-8")

    assert "/usr/bin/grep -ERnI -e" in custody
    assert "if rg " not in custody


def test_macos_xctest_runner_rejects_empty_discovery(tmp_path: Path) -> None:
    fake_swift = tmp_path / "swift"
    fake_swift.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_swift.chmod(0o755)

    result = run(str(MACOS_TEST_RUNNER), env={"PATH": f"{tmp_path}:{os.environ['PATH']}"})

    assert result.returncode == 1
    assert "no tests discovered" in result.stdout


@pytest.mark.parametrize(
    "changed_files",
    [
        "apps/server/src/twobrain_rec_server/api/app.py",
        "apps/server/tests/contract/test_ci_cd_contract.py",
        "apps/server/tests/integration/test_calendar_auto_context_match.py",
        "infra/scripts/ci-local.sh",
        "unknown/surface.bin",
    ],
)
def test_explicit_fast_never_escalates_to_full(changed_files: str) -> None:
    result = run_stubbed_ci(changed_files, "--fast")

    assert result.returncode == 0, result.stdout
    assert "ci_lane requested=fast effective=fast" in result.stdout
    assert "next_gate=full_before_release" in result.stdout
    assert "effective=full" not in result.stdout


def test_unknown_and_unavailable_diffs_report_partial_fast_coverage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRAF_CI_BASE_REF", "a" * 40)
    unknown = run_stubbed_ci("unknown/surface.bin", "--fast")
    unavailable = run_stubbed_ci("", "--fast", diff_available=False)

    assert "components=unknown" in unknown.stdout
    assert "coverage=partial next_gate=full_before_release" in unknown.stdout
    assert "reason=unknown_path path=unknown/surface.bin" in unknown.stdout
    assert "components=unknown" in unavailable.stdout
    assert "coverage=partial next_gate=full_before_release" in unavailable.stdout
    assert "reason=diff_unavailable" in unavailable.stdout


@pytest.mark.parametrize(
    "changed_file",
    [
        "apps/server/src/twobrain_rec_server/api/app.py",
        "apps/server/src/twobrain_rec_server/auth/sessions.py",
        "apps/macos/Sources/App.swift",
        "infra/scripts/ci-local.sh",
        "AGENTS.md",
        "docs/agent-guidance/release-and-validation.md",
    ],
)
def test_high_risk_and_shared_diffs_report_partial_fast_coverage(changed_file: str) -> None:
    result = run_stubbed_ci(changed_file, "--fast")

    assert result.returncode == 0, result.stdout
    assert "effective=fast" in result.stdout
    assert "coverage=partial next_gate=full_before_release" in result.stdout
    assert "reason=high_risk_or_shared_path" in result.stdout


def test_deployment_evidence_runs_its_bounded_scanner() -> None:
    result = run_stubbed_ci(
        "docs/deployments/2brain-rec/release-v2026.08.31.2.md",
        "--fast",
    )

    assert result.returncode == 0, result.stdout
    assert "effective=fast components=infra" in result.stdout
    assert "coverage=partial next_gate=full_before_release" in result.stdout
    assert "ci_stage=deployment evidence scan status=pass" in result.stdout


def test_changed_contract_and_integration_tests_run_focused_once() -> None:
    result = run_stubbed_ci(
        "apps/server/tests/contract/test_ci_cd_contract.py\n"
        "apps/server/tests/integration/test_calendar_auto_context_match.py",
        "--fast",
    )

    assert result.returncode == 0, result.stdout
    assert result.stdout.count("ci_stage=changed server tests status=pass") == 1
    assert "ci_stage=server tests status=pass" not in result.stdout
    assert "effective=fast components=server" in result.stdout


def test_changed_unit_test_runs_focused_without_full_unit_suite() -> None:
    result = run_stubbed_ci(
        "apps/server/tests/unit/test_cabinet_audit_fixes.py",
        "--fast",
    )

    assert result.returncode == 0, result.stdout
    assert result.stdout.count("ci_stage=changed server tests status=pass") == 1
    assert "ci_stage=server tests status=pass" not in result.stdout
    assert "tests/unit/test_cabinet_audit_fixes.py" in result.stdout


def test_template_only_change_runs_behavior_proofs_without_all_unit_tests() -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/cabinet/templates/cabinet/settings.html",
        "--fast",
    )

    assert result.returncode == 0, result.stdout
    assert result.stdout.count("ci_stage=related behavior tests status=pass") == 1
    assert "ci_stage=server tests status=pass" not in result.stdout


@pytest.mark.parametrize("infra", [False, True])
@pytest.mark.parametrize("fail_stage", ["", "CI contracts"])
def test_ci_contracts_have_one_owner(infra: bool, fail_stage: str) -> None:
    contracts = ["tests/contract/test_ci_cd_contract.py", "tests/contract/test_local_postgres_test_runner.py"]
    other = "tests/integration/test_calendar_auto_context_match.py"
    changed = "\n".join("apps/server/" + path for path in [*contracts, other])
    if infra:
        changed += "\ninfra/scripts/ci-local.sh"
    result = run_stubbed_ci(changed, "--fast", fail_stage=fail_stage)
    # Each selected file occurs in exactly one executable test command.
    commands = result.stdout.split("test_command=", 1)[1]
    plan = next(json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"'))
    for path in contracts:
        assert commands.count(path) == 1, result.stdout
    assert plan["tests"].count(other) == 1
    assert commands.count(other) == 0, result.stdout
    assert result.stdout.count("ci_stage=related behavior tests status=pass") == 1
    assert result.returncode == (17 if infra and fail_stage else 0), result.stdout
    if infra and fail_stage:
        assert "ci_stage=production compose config" not in result.stdout
        assert "ci_local_result=fail" in result.stdout


def test_infra_contract_command_fails_if_required_file_disappears(tmp_path: Path) -> None:
    script = LOCAL_CI.read_text()
    command = re.search(r'run_step "CI contracts" bash -c "(.*?)" \|\|', script, re.S).group(1)
    assert "pytest -v --durations=15" in command
    server = tmp_path / "apps/server"
    (server / "tests/contract").mkdir(parents=True)
    (server / "tests/contract/test_ci_cd_contract.py").write_text("def test_present(): assert True\n")
    # Execute the real selected pytest command, using the prepared environment.
    command = command.replace("uv run --extra dev pytest", shlex.quote(sys.executable) + " -m pytest")
    result = run("bash", "-c", command, cwd=tmp_path)
    assert result.returncode != 0
    # xdist collects inside workers, so a removed required file ends as "no
    # tests ran" with a non-zero exit instead of the serial-mode error text.  The
    # file that is still present must not be reported as passed in its place.
    assert "passed" not in result.stdout
    assert "no tests ran" in result.stdout or "file or directory not found" in result.stdout


def test_parallel_governance_and_contract_suites_use_pinned_xdist() -> None:
    fast_workflow = (ROOT / ".github/workflows/governance-fast.yml").read_text(encoding="utf-8")
    assert '"pytest-xdist==3.8.0"' in fast_workflow
    static = FULL_CI_WORKFLOW.read_text(encoding="utf-8")
    assert "pytest -q -n 4 tests/governance" in static
    local_ci = LOCAL_CI.read_text(encoding="utf-8")
    assert "governance_pytest+=(-n 4)" in local_ci
    command = re.search(
        r'run_step "CI contracts" bash -c "(.*?)" \|\|', local_ci, re.S,
    ).group(1)
    assert "pytest -v --durations=15 -n 4" in command


@pytest.mark.parametrize("failure", ["", "lint", "compile"])
def test_release_full_static_commands_run_before_tests(tmp_path: Path, failure: str) -> None:
    step = FULL_CI_WORKFLOW.read_text().split("      - name: Run Ubuntu static and governance component\n", 1)[1]
    body = textwrap.dedent(step.split("        run: |\n", 1)[1].split("\n      - name:", 1)[0])
    wrappers = r'''
record() { printf '%s\n' "$*" >> "$RUNNER_TEMP/commands"; }
python3() {
  if [[ "$1" == - ]]; then command "$TEST_PYTHON" "$@"; return $?; fi
  record python3 "$@"
  if [[ "$*" == *compileall* && "$TEST_FAILURE" == compile ]]; then return 17; fi
}
uv() {
  record uv "$@"
  if [[ "$*" == *"ruff check"* && "$TEST_FAILURE" == lint ]]; then return 17; fi
}
pytest() { record pytest "$@"; }
bash() { record bash "$@"; }
sh() { record sh "$@"; }
docker() { record docker "$@"; }
git() { record git "$@"; }
'''
    # The scanner is a script, not a shell builtin: provide only its filesystem stub.
    (tmp_path / "infra/scripts").mkdir(parents=True)
    (tmp_path / "apps/server").mkdir(parents=True)
    scanner = tmp_path / "infra/scripts/scan-deployment-evidence.sh"
    scanner.write_text("#!/bin/sh\nexit 0\n")
    scanner.chmod(0o755)
    result = run("bash", "-c", wrappers + body, cwd=tmp_path, env={
        "RUNNER_TEMP": str(tmp_path), "REQUESTED_SHA": "a" * 40, "GITHUB_RUN_ID": "123",
        "TEST_PYTHON": sys.executable, "TEST_FAILURE": failure,
    })
    commands = (tmp_path / "commands").read_text().splitlines()
    tests = [i for i, command in enumerate(commands) if "pytest" in command or "run_local_postgres_tests.sh" in command]
    lint = [i for i, command in enumerate(commands) if "ruff check" in command]
    compile_steps = [i for i, command in enumerate(commands) if "compileall" in command]
    assert len(lint) == 1
    if failure != "lint":
        assert len(compile_steps) == 1
    # The static component owns no PostgreSQL work: that belongs to the phase jobs.
    assert not [command for command in commands if "run_local_postgres_tests.sh" in command]
    assert result.returncode == (17 if failure else 0), result.stdout
    terminal = json.loads((tmp_path / "server-static-result.json").read_text())
    assert terminal["component"] == "server"
    assert terminal["status"] == ("failed" if failure else "passed")
    if failure:
        assert tests == []
    else:
        assert tests and lint[0] < compile_steps[0] < min(tests)


def test_apt_jobs_use_supported_ubuntu() -> None:
    """Задания с APT-помощником используют поддерживаемую им Ubuntu 24.04."""
    import yaml

    callers = set()
    for name in ("governance-fast.yml", "release-full.yml"):
        workflow = ROOT / ".github/workflows" / name
        jobs = yaml.load(workflow.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["jobs"]
        for job_id, job in jobs.items():
            if any("infra/scripts/prepare-ci-apt.sh" in step.get("run", "") for step in job.get("steps", [])):
                callers.add((name, job_id))
                assert job["runs-on"] == "ubuntu-24.04", (name, job_id, job["runs-on"])
    assert callers == {
        ("governance-fast.yml", "governance-fast-lane"),
        ("release-full.yml", "server-parallel"),
    }


def release_full_jobs() -> dict:
    import yaml

    return yaml.load(FULL_CI_WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["jobs"]


def release_full_step_run(jobs: dict, job: str, name: str) -> str:
    step = next(item for item in jobs[job]["steps"] if item.get("name") == name)
    # Fold shell line continuations so one command stays comparable as one string.
    return " ".join(str(step["run"]).replace("\\\n", " ").split())


def test_release_full_keeps_history_for_the_jobs_whose_tests_need_it() -> None:
    """Only the reservation job may skip history.

    62 governance tests (`test_stopped_*`) run `git merge-base --is-ancestor` against
    frozen commits hundreds of revisions back, so `server-static` must keep the full
    history; `governance-fast` already does.  A shallow clone there would fail the
    release run itself, not the pull request.  The reservation job only compares
    SHAs and fetches `origin/master` explicitly, so it needs no history.
    """
    jobs = release_full_jobs()

    def checkout_depth(job: str) -> str:
        step = next(
            item for item in jobs[job]["steps"]
            if str(item.get("uses", "")).startswith("actions/checkout@")
        )
        return step["with"]["fetch-depth"]

    assert checkout_depth("reserve") == "1"
    for job in ("server-static", "server-strict", "server-performance", "server-parallel", "macos-full"):
        assert checkout_depth(job) == "0", job


def test_release_full_splits_postgres_work_across_parallel_jobs() -> None:
    """Релизная серверная проверка делится на статику, короткие фазы и части parallel.

    Разбиение ускоряет критический путь, но не имеет права ни потерять, ни
    повторить случай, поэтому контракт закрепляет состав задач, команды фаз и
    доказательство покрытия в агрегирующей задаче.
    """
    jobs = release_full_jobs()
    assert set(jobs) == {
        "reserve", "server-static", "server-strict", "server-performance", "server-parallel", "macos-full", "aggregate",
    }

    static = release_full_step_run(jobs, "server-static", "Run Ubuntu static and governance component")
    for command in (
        "PYTHONPATH=src uv run --extra dev ruff check .",
        "python3 -m compileall -q apps/server/src apps/server/tests apps/server/scripts",
        "python3 scripts/check_spec_kit_governance.py",
        "pytest -q -n 4 tests/governance",
        "from dev_harness.validators import self_test",
        "sh apps/macos/Scripts/validate-no-legacy-audio-driver.sh",
        "docker compose -f infra/docker-compose.yml config",
        "infra/scripts/scan-deployment-evidence.sh docs/deployments/2brain-rec",
        "python3 scripts/check-development-process.py",
        "python3 scripts/validate-full-ci-workflow.py .github/workflows/release-full.yml",
        "git diff --check",
    ):
        assert static.count(command) == 1, command
    assert "run_local_postgres_tests.sh" not in static
    assert "verify_rls_hardening.py" not in static
    toolchain = next(
        item for item in jobs["server-static"]["steps"]
        if item.get("name") == "Install frozen test toolchain"
    )
    assert '"pytest-xdist==3.8.0"' in toolchain["run"]

    strict = release_full_step_run(jobs, "server-strict", "Run Ubuntu postgres strict component")
    assert (
        "GRAF_TEST_WORKERS=4 bash apps/server/scripts/run_local_postgres_tests.sh "
        "--focused --partitioned --phases strict -q"
    ) in strict
    assert "verify_rls_hardening.py" in strict

    performance = release_full_step_run(jobs, "server-performance", "Run Ubuntu postgres performance component")
    assert (
        "GRAF_TEST_WORKERS=4 GRAF_PERFORMANCE_GATE=required "
        "bash apps/server/scripts/run_local_postgres_tests.sh "
        "--focused --partitioned --phases performance -q"
    ) in performance

    assert not any(
        "ms-playwright" in str(step.get("with", {}).get("path", ""))
        for step in jobs["server-static"]["steps"]
    )
    for job_name in ("server-strict", "server-performance"):
        assert not any(
            "prepare-ci-browser.py" in str(step.get("run", ""))
            or "ms-playwright" in str(step.get("with", {}).get("path", ""))
            or "specify-cli" in str(step.get("run", ""))
            or "speckit-bootstrap" in str(step.get("run", ""))
            for step in jobs[job_name]["steps"]
        ), job_name
    assert not any(
        "specify-cli" in str(step.get("run", ""))
        or "speckit-bootstrap" in str(step.get("run", ""))
        for step in jobs["server-parallel"]["steps"]
    )

    assert jobs["server-parallel"]["strategy"]["matrix"]["shard"] == [str(index) for index in range(6)]
    parallel = release_full_step_run(jobs, "server-parallel", "Run Ubuntu postgres parallel shard component")
    assert (
        "GRAF_TEST_WORKERS=4 bash apps/server/scripts/run_local_postgres_tests.sh "
        "--focused --partitioned --phases parallel --shard ${{ matrix.shard }}/6 -q"
    ) in parallel
    assert "parallel-full-nodeids" in parallel and "shard-nodeids" in parallel


def test_release_full_artifacts_and_aggregate_prove_shard_coverage() -> None:
    """Агрегатор обязан скачать все части и доказать, что они покрывают набор целиком."""
    jobs = release_full_jobs()
    assert jobs["aggregate"]["needs"] == [
        "reserve", "server-static", "server-strict", "server-performance", "server-parallel", "macos-full",
    ]
    for job in ("reserve", "server-static", "server-strict", "server-performance", "server-parallel", "macos-full"):
        assert f"needs.{job}.result" in jobs["aggregate"]["steps"][0]["run"]

    uploads = [
        step["with"]["name"]
        for job in jobs.values()
        for step in job.get("steps", [])
        if step.get("uses") == "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" and step.get("with", {}).get("name")
    ]
    # Duplicate artifact names fail the matrix job, so the split must keep them unique.
    assert len(uploads) == len(set(uploads))
    shard_upload = next(
        step for step in jobs["server-parallel"]["steps"]
        if step.get("with", {}).get("name", "").startswith("graf-full-component-server-")
    )
    assert "server-shard-${{ matrix.shard }}-result.json" in shard_upload["with"]["path"]
    assert "parallel-full-nodeids-${{ matrix.shard }}.txt" in shard_upload["with"]["path"]
    assert "shard-nodeids-${{ matrix.shard }}.txt" in shard_upload["with"]["path"]
    download = next(step for step in jobs["aggregate"]["steps"] if step.get("uses") == "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333")
    assert download["with"]["merge-multiple"] == "true"
    assert download["with"]["pattern"] == "graf-full-component-*-${{ needs.reserve.outputs.artifact_key }}-*"

    proof = release_full_step_run(jobs, "aggregate", "Validate component results and emit authoritative evidence")
    for marker in (
        "server-static-result.json",
        "server-strict-result.json",
        "server-performance-result.json",
        "server-shard-0-result.json",
        "server-shard-3-result.json",
        "server-shard-5-result.json",
        "macos-result.json",
        "shard coverage evidence missing for shard",
        "shards collected different test sets",
        "shard union does not cover the full parallel test set",
        "shard union repeats test cases",
    ):
        assert marker in proof, marker
    assert 'for index in range(6):' in proof


def test_release_full_python_heredocs_compile_after_yaml_stripping() -> None:
    """Блоки python внутри workflow обязаны компилироваться после снятия отступа YAML."""
    jobs = release_full_jobs()
    compiled = 0
    for job_name, job in jobs.items():
        for step in job.get("steps", []):
            script = str(step.get("run", ""))
            for body in re.findall(r"<<'PY'\n(.*?)\n\s*PY\b", script, re.S):
                compile(body, f"{job_name}/{step.get('name')}", "exec")
                compiled += 1
    assert compiled >= 7


@pytest.mark.parametrize("evidence", [True, False])
def test_release_full_shard_result_is_fail_closed_without_coverage_evidence(
    tmp_path: Path, evidence: bool
) -> None:
    """Часть без доказательства покрытия не имеет права отчитаться успехом."""
    body = textwrap.dedent(
        FULL_CI_WORKFLOW.read_text()
        .split("      - name: Run Ubuntu postgres parallel shard component\n", 1)[1]
        .split("        run: |\n", 1)[1]
        .split("\n      - name:", 1)[0]
    ).replace("${{ matrix.shard }}", "2")
    wrappers = r'''
bash() {
  printf '%s\n' "$*" >> "$RUNNER_TEMP/commands"
  if [[ "$EVIDENCE" == 1 ]]; then
    mkdir -p "$GRAF_TEST_REPORT_DIR"
    printf 'tests/unit/test_a.py::test_a\n' > "$GRAF_TEST_REPORT_DIR/parallel-full-nodeids-2.txt"
    printf 'tests/unit/test_a.py::test_a\n' > "$GRAF_TEST_REPORT_DIR/shard-nodeids-2.txt"
  fi
}
python3() { command "$TEST_PYTHON" "$@"; }
'''
    result = run("bash", "-c", wrappers + body, cwd=tmp_path, env={
        "RUNNER_TEMP": str(tmp_path), "REQUESTED_SHA": "a" * 40, "GITHUB_RUN_ID": "123",
        "GRAF_TEST_REPORT_DIR": str(tmp_path / "test-timings"),
        "EVIDENCE": "1" if evidence else "0", "TEST_PYTHON": sys.executable,
    })
    commands = (tmp_path / "commands").read_text()
    assert "run_local_postgres_tests.sh" in commands
    assert "--phases parallel --shard 2/6 -q" in commands
    value = json.loads((tmp_path / "server-shard-2-result.json").read_text())
    assert value["component"] == "server"
    assert value["skipped_gates"] == []
    assert value["requested_sha"] == "a" * 40
    assert value["observed_sha_start"] == value["observed_sha_end"] == "a" * 40
    if evidence:
        assert result.returncode == 0, result.stdout
        assert value["status"] == "passed"
    else:
        assert result.returncode != 0, result.stdout
        assert value["status"] == "failed"
        assert "missing shard coverage evidence" in result.stdout


def test_removed_server_test_uses_bounded_unit_fallback() -> None:
    result = run_stubbed_ci("apps/server/tests/contract/test_removed.py", "--fast")

    assert result.returncode == 0, result.stdout
    assert "reason=removed_server_test_path" in result.stdout
    assert "effective=fast components=server" in result.stdout
    assert "coverage=partial next_gate=full_before_release" in result.stdout
    assert "ci_stage=server tests status=pass" in result.stdout
    assert "ci_stage=changed server tests status=pass" not in result.stdout


def test_explicit_full_requires_related_performance_gate() -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/calendar/matching.py",
        "--full",
    )

    assert result.returncode == 0, result.stdout
    assert "ci_lane requested=full effective=full components=full" in result.stdout
    assert "performance_gate=required" in result.stdout


def test_synchronized_full_requires_performance_when_the_diff_is_empty() -> None:
    result = run_stubbed_ci("", "--full")

    assert result.returncode == 0, result.stdout
    assert "reason=synchronized_full_requires_performance" in result.stdout
    assert "performance_gate=required" in result.stdout


@pytest.mark.parametrize("command", ["diff", "ls-files"])
@pytest.mark.parametrize("mode", ["--plan", "--focused"])
def test_git_collection_failure_never_selects_partial_behavior_tests(command: str, mode: str) -> None:
    script = r'''
source "$1"
merge_base_commit() { printf 'HEAD\n'; }
git() {
  case "$*" in
    *diff*--name-only*)
      [[ "$GRAF_TEST_GIT_FAILURE" != "diff" ]] || return 128
      printf '%s\0' 'apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js'
      ;;
    *ls-files*--others*) return 128 ;;
    *) command git "$@" ;;
  esac
}
behavior_tests() { printf 'unexpected_behavior_selection\n'; }
focused_main "$2"
'''
    result = run("bash", "-c", script, "contract", str(LOCAL_CI), mode,
                 env={"GRAF_TEST_GIT_FAILURE": command, "GRAF_CI_BASE_REF": ""})

    assert result.returncode == 2, result.stdout
    assert "ci_selection_error=invalid_diff_or_explicit_base" in result.stdout
    assert "unexpected_behavior_selection" not in result.stdout


def test_changed_files_disables_rename_detection_for_both_endpoints() -> None:
    script = LOCAL_CI.read_text(encoding="utf-8")

    assert "diff --no-renames --name-only" in script


def test_whitespace_check_covers_commits_since_the_merge_base(tmp_path: Path) -> None:
    run("git", "init", "-q", cwd=tmp_path)
    run("git", "config", "user.email", "ci-contract@example.test", cwd=tmp_path)
    run("git", "config", "user.name", "CI Contract", cwd=tmp_path)
    tracked = tmp_path / "tracked.txt"
    tracked.write_text("clean\n", encoding="utf-8")
    run("git", "add", "tracked.txt", cwd=tmp_path)
    run("git", "commit", "-qm", "base", cwd=tmp_path)
    tracked.write_text("trailing whitespace \n", encoding="utf-8")
    run("git", "add", "tracked.txt", cwd=tmp_path)
    run("git", "commit", "-qm", "bad whitespace", cwd=tmp_path)

    result = run(
        "bash",
        "-c",
        'source "$1"; repo_root="$2"; check_diff_whitespace',
        "contract",
        str(LOCAL_CI),
        str(tmp_path),
        env={"GRAF_CI_BASE_REF": "HEAD~1"},
    )

    assert result.returncode != 0
    assert "trailing whitespace" in result.stdout


def test_shell_syntax_check_includes_untracked_changed_scripts(tmp_path: Path) -> None:
    valid_script = tmp_path / "infra/scripts/a-valid.sh"
    invalid_script = tmp_path / "infra/scripts/z-invalid.sh"
    valid_script.parent.mkdir(parents=True)
    valid_script.write_text("#!/usr/bin/env bash\ntrue\n", encoding="utf-8")
    invalid_script.write_text("if then\n", encoding="utf-8")
    run("git", "init", "-q", cwd=tmp_path)
    run("git", "add", "infra/scripts/a-valid.sh", cwd=tmp_path)

    result = run(
        "bash",
        "-c",
        'source "$1"; repo_root="$2"; cd "$repo_root"; check_shell_syntax "$3"',
        "contract",
        str(LOCAL_CI),
        str(tmp_path),
        "infra/scripts/z-invalid.sh",
    )

    assert result.returncode != 0
    # bash prints diagnostics in the runner's own language, so this asserts the
    # offending file from the fixture rather than an English phrase. Matching
    # "syntax error" failed on a non-English machine even though the syntax
    # check itself worked correctly.
    assert "z-invalid.sh" in result.stdout


def test_whitespace_check_includes_untracked_non_shell_files(tmp_path: Path) -> None:
    run("git", "init", "-q", cwd=tmp_path)
    untracked = tmp_path / "docs/new-guide.md"
    untracked.parent.mkdir(parents=True)
    untracked.write_text("trailing whitespace \n", encoding="utf-8")

    result = run(
        "bash",
        "-c",
        'source "$1"; repo_root="$2"; check_diff_whitespace "$3"',
        "contract",
        str(LOCAL_CI),
        str(tmp_path),
        "docs/new-guide.md",
    )

    assert result.returncode != 0
    assert "trailing whitespace" in result.stdout


def test_fast_calendar_lane_runs_bounded_required_performance_proof() -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/calendar/matching.py",
        "--fast",
    )

    assert result.returncode == 0, result.stdout
    assert "reason=performance_path_requires_focused_proof" in result.stdout
    assert "requested=fast effective=fast components=server" in result.stdout
    assert "performance_gate=required" in result.stdout
    plan = next(json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"'))
    assert plan["tests"] == CALENDAR_PROOFS
    assert "ci_stage=related behavior tests status=pass" in result.stdout
    assert "ci_stage=calendar performance proof" not in result.stdout


def test_missing_calendar_performance_proof_is_not_passed_to_pytest() -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/calendar/matching.py\n"
        "apps/server/tests/integration/test_removed.py",
        "--fast",
        env={"GRAF_TEST_PERFORMANCE_PROOF": "tests/integration/test_removed.py"},
    )

    assert result.returncode == 0, result.stdout
    assert "ci_stage=server tests status=pass" in result.stdout
    assert "ci_stage=calendar performance proof" not in result.stdout
    assert "coverage=partial next_gate=full_before_release" in result.stdout


def test_explicit_required_performance_keeps_fast_bounded() -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/domain/statuses.py",
        "--fast",
        env={"GRAF_PERFORMANCE_GATE": "required"},
    )

    assert result.returncode == 0, result.stdout
    assert "reason=explicit_performance_requires_focused_proof" in result.stdout
    assert "requested=fast effective=fast components=server" in result.stdout
    assert "server_test_gate=required" in result.stdout


def test_failing_stage_emits_one_final_failure() -> None:
    result = run_stubbed_ci(
        "apps/server/src/twobrain_rec_server/api/app.py",
        "--fast",
        fail_stage="server tests",
    )

    assert result.returncode == 17
    assert result.stdout.count("ci_local_result=fail") == 1


def test_local_full_remains_diagnostic_with_candidate_file(tmp_path: Path) -> None:
    token = uuid.uuid4().hex[:12]
    source_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    passed_candidate = tmp_path / "passed-candidate.json"
    failed_candidate = tmp_path / "failed-candidate.json"
    passed_id = f"rc-20260901T000001Z-{token}"
    failed_id = f"rc-20260901T000002Z-{token}"
    passed_candidate.write_text(
        json.dumps({"candidate_id": passed_id, "source_sha": source_sha}) + "\n",
        encoding="utf-8",
    )
    failed_candidate.write_text(
        json.dumps({"candidate_id": failed_id, "source_sha": source_sha}) + "\n",
        encoding="utf-8",
    )
    passed = run_stubbed_ci(
        "",
        "--full",
        env={
            "GRAF_CI_CANDIDATE_ID": passed_id,
            "GRAF_CI_CANDIDATE_FILE": str(passed_candidate),
            "GRAF_CI_EVIDENCE_PATH": str(tmp_path / "passed-evidence.json"),
        },
    )
    diagnostic = run_stubbed_ci("", "--full")
    failed = run_stubbed_ci(
        "",
        "--full",
        fail_stage="server tests",
        env={
            "GRAF_CI_CANDIDATE_ID": failed_id,
            "GRAF_CI_CANDIDATE_FILE": str(failed_candidate),
            "GRAF_CI_EVIDENCE_PATH": str(tmp_path / "failed-evidence.json"),
        },
    )

    assert passed.returncode == 0, passed.stdout
    assert "ci_lane requested=full effective=full" in passed.stdout
    assert "next_gate=full_in_progress" in passed.stdout
    assert "ci_local_result=pass mode=full" in passed.stdout
    assert "next_gate=full_diagnostic_only" in passed.stdout
    assert "authoritative-full" not in passed.stdout
    passed_evidence = json.loads((tmp_path / "passed-evidence.json").read_text(encoding="utf-8"))
    assert passed_evidence["candidate_id"] == passed_id
    assert "authoritative_full" not in passed_evidence
    assert (tmp_path / "passed-evidence.json").name != f"authoritative-{passed_id}.json"

    blocked_path = tmp_path / f"authoritative-{passed_id}.json"
    rewritten = run_stubbed_ci(
        "",
        "--full",
        env={
            "GRAF_CI_CANDIDATE_ID": passed_id,
            "GRAF_CI_CANDIDATE_FILE": str(passed_candidate),
            "GRAF_CI_EVIDENCE_PATH": str(blocked_path),
        },
    )
    assert rewritten.returncode == 0, rewritten.stdout
    assert not blocked_path.exists()
    assert "reason=local_full_never_authoritative" in rewritten.stdout

    assert diagnostic.returncode == 0, diagnostic.stdout
    assert "ci_local_result=pass mode=full" in diagnostic.stdout
    assert "next_gate=full_diagnostic_only" in diagnostic.stdout

    assert failed.returncode == 17
    assert "ci_lane requested=full effective=full" in failed.stdout
    assert "next_gate=full_in_progress" in failed.stdout
    assert "ci_local_result=fail mode=full" in failed.stdout
    assert "next_gate=full_failed" in failed.stdout
    assert "release_ready" not in failed.stdout


def test_cd_dry_run_declares_authoritative_full_gate() -> None:
    result = run(str(REMOTE_CD), "--dry-run", "--branch", "211-optimize-ci-cd")

    assert result.returncode == 0, result.stdout
    assert "local_ci=authoritative_full_required" in result.stdout
    assert "steps=clean_worktree,branch_sync,pinned_sha,local_ci,remote_fetch,backup" in result.stdout


def test_cd_execute_runs_full_after_sync_and_before_remote_gates() -> None:
    script = REMOTE_CD.read_text(encoding="utf-8")

    clean = script.index('git status --porcelain --untracked-files=all')
    retry_helper = script.index('fetch_origin_retry() {')
    sync = script.index('fetch_origin_retry origin "$BRANCH"')
    full = script.index('ci-local.sh --full')
    post_full_sync = script.index('fetch_origin_retry origin "$BRANCH"', sync + 1)
    remote = script.index('remote_script=$(cat')
    assert retry_helper < clean < sync < full < post_full_sync < remote
    assert "git fetch \"$@\"" in script
    assert "deploy: git fetch attempt" in script
    assert "candidate_changed_during_full" in script
    assert "reason=worktree_status_failed" in script
    assert "reason=worktree_status_failed_after_full" in script
    assert '[[ -n "$(git status' not in script
    assert "local_ci=full_passed" in script
    assert "ci-receipt" not in script
    assert "--skip-local-ci" in script
    assert "cd-remote-runtime.sh" in script


def test_active_documentation_has_no_ambiguous_bare_ci_command() -> None:
    active = [
        ROOT / "AGENTS.md",
        ROOT / ".github/pull_request_template.md",
        ROOT / "docs/agent-guidance/release-and-validation.md",
        ROOT / "docs/agent-guidance/spec-kit-flow.md",
        ROOT / "infra/scripts/README.md",
    ]
    active.extend(path for path in (ROOT / "README.md", ROOT / "CONTRIBUTING.md") if path.is_file())
    active.extend(sorted((ROOT / "docs/agent-guidance").rglob("*.md")))
    ambiguous: list[str] = []
    for path in dict.fromkeys(active):
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "infra/scripts/ci-local.sh" in line and not any(mode in line for mode in ("--fast", "--full", "--plan", "--focused")):
                ambiguous.append(f"{path.relative_to(ROOT)}:{line_number}")

    assert ambiguous == []


def test_active_documentation_matches_bounded_fast_contract() -> None:
    release_guidance = (ROOT / "docs/agent-guidance/release-and-validation.md").read_text(
        encoding="utf-8"
    )
    operator_readme = (ROOT / "infra/scripts/README.md").read_text(encoding="utf-8")
    pull_request_template = (ROOT / ".github/pull_request_template.md").read_text(encoding="utf-8")
    quickstart = (ROOT / "specs/211-optimize-ci-cd/quickstart.md").read_text(encoding="utf-8")

    assert "always remains bounded" in release_guidance
    assert "never changes to `effective=full`" in operator_readme
    assert "coverage, next gate, result, duration" in pull_request_template
    assert 'git diff --check "$(git merge-base origin/master HEAD)" HEAD' in quickstart
    assert 'bash -n "$script"' in quickstart
    flow = (ROOT / "docs/agent-guidance/spec-kit-flow.md").read_text(encoding="utf-8")
    for lane in ("Active Spec Kit slice", "Significant feature / architecture", "High-risk product area"):
        row = next(line for line in flow.splitlines() if line.startswith(f"| {lane} |"))
        assert "GitHub `governance-fast`" in row
        assert "ci-local.sh --fast" not in row
    assert "then the fast lane before the PR" not in release_guidance
    assert "finish with `infra/scripts/ci-local.sh --fast`" not in release_guidance
    assert "ready slice or PR: required GitHub `governance-fast`" in release_guidance
    assert all(f"`{name}`" in pull_request_template for name in ("governance-fast", "macos-pr", "pr-metadata"))
    assert "только ручная диагностика/offline fallback" in pull_request_template


def test_github_full_workflow_contract_is_self_validating() -> None:
    result = run("python3", str(FULL_CI_VALIDATOR), "--self-test")

    assert result.returncode == 0, result.stdout
    assert "full-ci-workflow self-test: OK" in result.stdout


def test_github_full_workflow_is_manual_exact_sha_and_metadata_only() -> None:
    workflow = FULL_CI_WORKFLOW.read_text(encoding="utf-8")

    assert "workflow_dispatch:" in workflow
    assert "pull_request:" not in workflow
    assert "candidate_id:" in workflow and "requested_sha:" in workflow
    assert "cancel-in-progress: false" in workflow
    assert "permissions:\n  contents: read\n  actions: read" in workflow
    assert "ref: ${{ inputs.requested_sha }}" in workflow
    assert '[[ "${master_sha,,}" == "${REQUESTED_SHA,,}" ]]' in workflow
    assert "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in workflow
    assert "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333" in workflow
    assert "candidate_already_reserved" in workflow
    assert "graf-full-lock-${{ steps.identity.outputs.artifact_key }}" in workflow
    assert "graf-full-ci-${{ needs.reserve.outputs.artifact_key }}" in workflow
    assert 'result_path="$RUNNER_TEMP/server-static-result.json"' in workflow
    assert 'path: ${{ runner.temp }}/server-static-result.json' in workflow
    assert 'result_path="$RUNNER_TEMP/server-strict-result.json"' in workflow
    assert 'result_path="$RUNNER_TEMP/server-performance-result.json"' in workflow
    assert 'result_path="$RUNNER_TEMP/server-shard-${{ matrix.shard }}-result.json"' in workflow
    assert 'result_path="$RUNNER_TEMP/macos-result.json"' in workflow
    assert 'path: ${{ runner.temp }}/macos-result.json' in workflow
    for result in (
        "server-static-result.json", "server-strict-result.json", "server-performance-result.json",
        "server-shard-0-result.json", "server-shard-1-result.json",
        "server-shard-2-result.json", "server-shard-3-result.json",
        "macos-result.json",
    ):
        assert f'"{result}":' in workflow, result
        assert f'--artifact "{result.removesuffix(".json")}=$component_dir/{result}"' in workflow, result
    assert "timeout-minutes: 10" in workflow
    assert "timeout-minutes: 45" in workflow
    assert '[[ "$(uname -m)" == "arm64" ]]' in workflow
    assert '"skipped_gates": [],' in workflow
    assert "--authoritative-full" in workflow
    assert "--component-sha" in workflow
    assert "gh release" not in workflow
    assert "cd-remote.sh" not in workflow


def test_macos_diagnostic_workflow_is_exact_sha_and_non_authoritative() -> None:
    workflow = MACOS_DIAGNOSTIC_WORKFLOW.read_text(encoding="utf-8")

    assert "workflow_dispatch:" in workflow
    assert "requested_sha:" in workflow
    assert "pull_request:" not in workflow
    assert "candidate_id:" not in workflow
    assert "permissions:\n  contents: read" in workflow
    assert "ref: ${{ inputs.requested_sha }}" in workflow
    assert "persist-credentials: false" in workflow
    assert '[[ "$REQUESTED_SHA" =~ ^[0-9a-f]{40}$ ]]' in workflow
    assert '[[ "$checkout_sha" == "$REQUESTED_SHA" ]]' in workflow
    assert not re.search(r"\$\{[^}\n]*,,[^}\n]*\}", workflow)
    assert "runs-on: macos-15" in workflow
    assert 'Select installed Swift 6.0.3' in workflow
    assert "bash apps/macos/Scripts/run-swift-tests.sh" in workflow
    assert "run_local_postgres_tests.sh" not in workflow
    assert "emit-ci-evidence.py" not in workflow
    assert "authoritative-full" not in workflow
    assert "upload-artifact" not in workflow
    assert "cd-remote.sh" not in workflow
    assert "secrets." not in workflow
    assert "environment:" not in workflow
    assert "id-token:" not in workflow


def test_release_full_worker_count_stays_within_runner_support() -> None:
    """Релиз не может запросить потоков больше, чем допускает набор.

    Число потоков каждой релизной задачи с базой поднимается, чтобы полнее
    использовать раннер, но выход за диапазон остаётся ошибкой конфигурации, а
    отказ от параллелизма вернул бы длинный критический путь.
    """
    runner = (ROOT / "apps/server/scripts/run_local_postgres_tests.sh").read_text()
    cap = re.search(r"workers > (\d+)", runner)
    assert cap is not None, "скрипт набора должен ограничивать число потоков сверху"
    limit = int(cap.group(1))

    jobs = release_full_jobs()
    requested = {}
    for job, name in (
        ("server-strict", "Run Ubuntu postgres strict component"),
        ("server-performance", "Run Ubuntu postgres performance component"),
        ("server-parallel", "Run Ubuntu postgres parallel shard component"),
    ):
        match = re.search(
            r"GRAF_TEST_WORKERS=(\d+) (?:GRAF_PERFORMANCE_GATE=required )?bash apps/server/scripts/run_local_postgres_tests\.sh",
            release_full_step_run(jobs, job, name),
        )
        assert match is not None, f"{job} должна задавать число потоков явно"
        requested[job] = int(match.group(1))

    assert requested["server-strict"] == requested["server-performance"] == requested["server-parallel"], (
        "все релизные задачи с базой должны использовать одинаковое число потоков"
    )
    workers = requested["server-strict"]

    assert 1 <= workers <= limit, (
        f"релизная задача просит {workers} потоков при допустимых 1–{limit}"
    )
    assert workers > 1, "релиз должен использовать параллелизм, а не один поток"
