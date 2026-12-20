#!/usr/bin/env python3
"""Select existing behavior proofs; Git diff remains owned by ci-local.sh."""

from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
CABINET = "apps/server/src/twobrain_rec_server/cabinet/"
PUBLIC = "apps/server/src/twobrain_rec_server/public/"
ASSETS = "tests/contract/test_cabinet_static_assets_contract.py"
OPENAPI_DRIFT = "tests/contract/test_openapi_contract_drift.py"
COPY_CONVENTION = "tests/contract/test_copy_convention_contract.py"
ACCOUNT_ROUTES = "tests/contract/test_account_routes.py"
OPENAPI_CONTRACT = "specs/012-server-ingest-foundation/contracts/openapi.yaml"
RAIL_TEST = "test_cabinet_rail_node_harness_keeps_responsive_defaults_and_manual_state"
COPY_MODULES = tuple(CABINET + name for name in (
    "rendering.py",
    "view_models.py",
    "deletion_rendering.py",
    "meeting_protocol.py",
    "rendering_shared.py",
))
ACCOUNT_MODULES = (
    "apps/server/src/twobrain_rec_server/auth/account_closure.py",
    "apps/server/src/twobrain_rec_server/auth/account_merge.py",
    "apps/server/src/twobrain_rec_server/auth/workspace_onboarding.py",
    CABINET + "auth_rendering.py",
    CABINET + "web_routes/account_merge.py",
    CABINET + "web_routes/provider_links.py",
)
# Every public page, redirect and measurement contract. A change under public/ used
# to reach only the full release run, where the redirect contract failed late.
PUBLIC_WEB = tuple(f"tests/contract/{name}" for name in (
    "test_public_analytics_consent_enforcement.py",
    "test_public_guide_navigation.py",
    "test_public_guides_hub.py",
    "test_public_organic_measurement.py",
    "test_public_traffic_measurement_contract.py",
    "test_public_yandex_webmaster_verification.py",
))
GROUPS = {
    "cabinet-shell": (ASSETS,),
    "settings": (
        "tests/contract/test_settings_ui_contract.py",
        "tests/unit/test_settings_view_models.py",
    ),
    "calendar-auto-context": (
        "tests/contract/test_calendar_auto_context_contract.py",
        "tests/integration/test_calendar_auto_context_match.py",
    ),
    "openapi-contract": (OPENAPI_DRIFT,),
    "copy-conventions": (COPY_CONVENTION,),
    "account-routes": (ACCOUNT_ROUTES,),
    "public-web": PUBLIC_WEB,
}
# Proofs that build the real application and therefore need the disposable
# PostgreSQL runner; the remaining groups run without a database.
DATABASE_TARGETS = frozenset({OPENAPI_DRIFT, *PUBLIC_WEB})
REQUIRED_TESTS = {
    ASSETS: RAIL_TEST,
    GROUPS["calendar-auto-context"][1]:
        "test_sc017_one_hundred_warmed_atomic_consumptions_are_within_50ms_p95",
    OPENAPI_DRIFT: "test_runtime_openapi_matches_committed_contract",
    ACCOUNT_ROUTES: "test_account_close_routes_have_browser_and_desktop_variants_with_csrf_dependency",
}


F301_DATABASE = frozenset({
    "tests/integration/test_billing_fair_use_operator.py",
    "tests/integration/test_billing_notification_flow.py",
    "tests/integration/test_billing_return.py",
    "tests/integration/test_billing_rls.py",
    "tests/integration/test_billing_usability.py",
    "tests/integration/test_deployment_backup_snapshot.py",
    "tests/integration/test_meeting_comments_browser.py",
    "tests/integration/test_playback_normalization_postgres.py",
    "tests/integration/test_postgres_migrations.py",
    "tests/integration/test_provider_refund_observation.py",
    "tests/integration/test_smoke_cleanup_deadlock.py",
    "tests/integration/test_product_analytics_autocapture_pages.py",
})


def f301_selection(paths: list[str]) -> dict | None:
    """Trial-only mapping; the default mandatory check is unchanged."""
    if os.environ.get("GRAF_CI_F301_SELECTION") != "1":
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "ci_pr_selection", Path(__file__).resolve().with_name("ci_pr_selection.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.select(paths)


def requires_database(targets: list[str]) -> bool:
    """One shared predicate for planning and execution."""
    return bool(F301_DATABASE & set(targets))


def select_tests(paths: list[str], covered: list[str], root: Path = ROOT) -> dict:
    matches: dict[str, list[str]] = {}
    trial = f301_selection(paths)
    extra = {}
    if trial is not None:
        for group in trial["groups"]:
            extra[f"f301-{group['name']}"] = tuple(group["tests"])
        if trial["expanded_all"]:
            extra["f301-unknown-expanded"] = tuple(trial["tests"])
    for path in sorted(set(filter(None, paths))):
        if Path(path).is_absolute() or ".." in Path(path).parts or any(ord(c) < 32 or ord(c) == 127 for c in path):
            raise ValueError("unsupported_changed_path")
        shared = path.startswith((CABINET + "static/", CABINET + "js/", CABINET + "templates/", CABINET + "rendering"))
        settings = path.startswith(CABINET + "view_models") or path == CABINET + "web_routes/settings.py"
        calendar = path.startswith("apps/server/src/twobrain_rec_server/calendar/") or path in {
            "apps/server/src/twobrain_rec_server/api/calendar.py",
            "apps/server/src/twobrain_rec_server/db/models/calendar.py",
            "apps/server/src/twobrain_rec_server/db/migrations/versions/0021_calendar_auto_context_match.py",
        }
        openapi = path.startswith("apps/server/src/twobrain_rec_server/api/") or path in {
            "apps/server/src/twobrain_rec_server/main.py", OPENAPI_CONTRACT,
        }
        public_web = path.startswith(PUBLIC)
        copy = path.startswith((CABINET + "templates/", PUBLIC + "templates/")) or path in COPY_MODULES
        account = path in ACCOUNT_MODULES or path.startswith((CABINET + "templates/", PUBLIC + "templates/"))
        for group, targets in GROUPS.items():
            if ((shared and group in {"cabinet-shell", "settings"})
                    or (settings and group == "settings")
                    or (calendar and group == "calendar-auto-context")
                    or (openapi and group == "openapi-contract")
                    or (copy and group == "copy-conventions")
                    or (account and group == "account-routes")
                    or (public_web and group == "public-web")
                    or path in {"apps/server/" + t for t in targets}):
                matches.setdefault(group, []).append(path)
    selected = sorted({target for group in matches for target in GROUPS[group]}
                      | {target for targets in extra.values() for target in targets})
    for target in selected:
        file = root / "apps/server" / target
        if not file.is_file() or not file.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"required_test_file_missing: {target}")
        names = {node.name for node in ast.parse(file.read_text(encoding="utf-8")).body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")}
        if not names or (target in REQUIRED_TESTS and REQUIRED_TESTS[target] not in names):
            raise ValueError(f"required_test_proof_missing: {target}")
    covered_tests = [target for target in selected if any(
        target == item or target.startswith(item.rstrip("/") + "/") for item in covered
    )]
    database_required = ("calendar-auto-context" in matches or any(
        target in DATABASE_TARGETS for target in selected
    ) or requires_database(selected))
    return {
        "changed_paths": sorted(set(filter(None, paths))),
        "groups": ([{"name": group, "matched_paths": matches[group], "tests": list(GROUPS[group])}
                    for group in sorted(matches)]
                   + [{"name": name, "matched_paths": trial["unknown_paths"] if name.endswith("expanded") else
                       next(g["matched_paths"] for g in trial["groups"] if f"f301-{g['name']}" == name),
                       "tests": list(targets)} for name, targets in sorted(extra.items())]),
        "tests": [target for target in selected if target not in covered_tests],
        "covered_tests": covered_tests,
        "environment": (["prepared server .venv", "Node.js", "PostgreSQL", "MinIO", "Docker"]
                        if database_required else
                        ["prepared server .venv", "Node.js", "no database or Docker"]),
        "scope": "working_tree_diagnostic",
        "coverage": "partial",
        "next_gate": "f301_trial_shadow" if trial is not None else "governance-fast_then_release-full",
        "joint_scenarios": trial["joint_scenarios"] if trial is not None else [],
    }


def check_execution(report: Path, targets: list[str]) -> None:
    cases = ET.parse(report).findall(".//testcase")
    if any(case.find("skipped") is not None for case in cases):
        raise ValueError("required_behavior_test_skipped")
    for target in targets:
        executed = [case for case in cases
                    if case.get("classname", "").split(".")[-1] == Path(target).stem]
        if not executed:
            raise ValueError(f"required_test_file_not_executed: {target}")
        if target in REQUIRED_TESTS and not any(
            case.get("name") == REQUIRED_TESTS[target] for case in executed
        ):
            raise ValueError(f"required_test_case_not_executed: {target}::{REQUIRED_TESTS[target]}")


def execute(targets: list[str]) -> int:
    interpreter = ROOT / "apps/server/.venv/bin/python"
    if not interpreter.is_file():
        raise ValueError("server_venv_missing: prepare apps/server with uv sync --frozen --extra dev")
    if ASSETS in targets and shutil.which("node") is None:
        raise ValueError("node_missing: cabinet behavior tests require Node.js")
    with tempfile.TemporaryDirectory(prefix="graf-behavior-tests-") as directory:
        report = Path(directory) / "junit.xml"
        calendar = any(target in GROUPS["calendar-auto-context"] for target in targets)
        database = (calendar or any(target in DATABASE_TARGETS for target in targets)
                    or requires_database(targets))
        command = (["bash", str(ROOT / "apps/server/scripts/run_local_postgres_tests.sh"), "--focused"]
                   if database else [str(interpreter), "-m", "pytest"])
        result = subprocess.run(
            [*command, "-q", "-o", "addopts=", "--junitxml", str(report), *targets],
            cwd=ROOT / "apps/server",
            env={**os.environ, "PYTHONPATH": "src", "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_ADDOPTS": "",
                 **({"GRAF_PERFORMANCE_GATE": "required"} if calendar else {})},
            check=False,
        )
        if result.returncode:
            return result.returncode
        check_execution(report, targets)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--targets", action="store_true")
    parser.add_argument("--covered", action="append", default=[])
    parser.add_argument("--allow-empty", action="store_true")
    parser.add_argument("--diff-unavailable", action="store_true")
    args = parser.parse_args()
    started = time.monotonic()
    status = 2
    try:
        # The runner decodes Git's NUL stream and rejects control characters.
        plan = select_tests(sys.stdin.read().split("\n"), args.covered)
        if args.targets:
            if plan["tests"]:
                print("\n".join(plan["tests"]))
            return 0
        plan.update(
            head_sha=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            base_ref=os.environ.get("GRAF_CI_BASE_REF") or "origin/master",
            dirty_worktree=bool(subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT)),
            diff_available=not args.diff_unavailable,
        )
        print(json.dumps(plan, ensure_ascii=True, sort_keys=True), flush=True)
        if not args.run:
            return 0
        if not plan["tests"]:
            if args.allow_empty:
                print("ci_behavior_selection=not_applicable_or_covered")
                return 0
            raise ValueError("no_focused_tests_selected: use the feature quickstart; this is not a test PASS")
        status = execute(plan["tests"])
    except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError, ET.ParseError) as exc:
        print(f"ci_behavior_error={exc}", file=sys.stderr)
    if args.run:
        print(f"ci_focused_result={'pass' if status == 0 else 'fail'} duration_seconds={time.monotonic() - started:.2f} "
              "scope=working_tree_diagnostic coverage=partial next_gate=governance-fast_then_release-full")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
