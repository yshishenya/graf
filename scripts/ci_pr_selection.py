"""Trial selector for the F301 control set; disabled unless explicitly enabled.

It maps changed paths to the historical failing test files. An unknown or shared
server path expands to all 32 control files plus the joint scenarios; a verified
empty diff stays empty; an unavailable base is an input error, not "no tests".
"""

from __future__ import annotations

from pathlib import Path
import re


CONTROL_FILES = (
    "tests/contract/test_account_routes.py",
    "tests/contract/test_activation_milestone_delivery.py",
    "tests/contract/test_activation_milestone_ledger.py",
    "tests/contract/test_copy_convention_contract.py",
    "tests/contract/test_meeting_sharing_contract.py",
    "tests/contract/test_openapi_contract_drift.py",
    "tests/contract/test_playback_normalization_contract.py",
    "tests/contract/test_product_analytics_measurement_contract.py",
    "tests/contract/test_product_analytics_provider_rollback.py",
    "tests/contract/test_product_analytics_provider_smoke_contract.py",
    "tests/contract/test_product_analytics_provider_smoke_output.py",
    "tests/contract/test_public_analytics_consent_enforcement.py",
    "tests/contract/test_public_guide_navigation.py",
    "tests/contract/test_public_guides_hub.py",
    "tests/contract/test_public_organic_measurement.py",
    "tests/contract/test_public_traffic_measurement_contract.py",
    "tests/contract/test_public_yandex_webmaster_verification.py",
    "tests/contract/test_recording_workflow_accessibility.py",
    "tests/contract/test_rls_table_inventory_contract.py",
    "tests/integration/test_billing_fair_use_operator.py",
    "tests/integration/test_billing_notification_flow.py",
    "tests/integration/test_billing_return.py",
    "tests/integration/test_billing_rls.py",
    "tests/integration/test_billing_usability.py",
    "tests/integration/test_deployment_backup_snapshot.py",
    "tests/integration/test_meeting_comments_browser.py",
    "tests/integration/test_playback_normalization_postgres.py",
    "tests/integration/test_postgres_migrations.py",
    "tests/integration/test_product_analytics_autocapture_pages.py",
    "tests/integration/test_provider_refund_observation.py",
    "tests/integration/test_smoke_cleanup_deadlock.py",
    "tests/unit/test_billing_reconciliation_activity.py",
)
JOINT_SCENARIOS = (
    "tests/integration/test_provider_refund_observation.py",
    "tests/integration/test_billing_rls.py",
)
SERVER = "apps/server/src/twobrain_rec_server/"
RULES = (
    ("db", (
        re.compile(re.escape(SERVER + "db/")),
        re.compile(r"^scripts/bootstrap_runtime_database_roles\.py$"),
        re.compile(r"^scripts/cleanup_smoke_artifacts\.py$"),
    ), (
        "tests/contract/test_activation_milestone_delivery.py",
        "tests/contract/test_activation_milestone_ledger.py",
        "tests/contract/test_rls_table_inventory_contract.py",
        "tests/integration/test_deployment_backup_snapshot.py",
        "tests/integration/test_playback_normalization_postgres.py",
        "tests/integration/test_postgres_migrations.py",
        "tests/integration/test_smoke_cleanup_deadlock.py",
    )),
    ("billing", (
        re.compile(re.escape(SERVER + "billing/")),
        re.compile(re.escape(SERVER + "cabinet/web_routes/billing")),
        re.compile(re.escape(SERVER + "cabinet/templates/") + r".*billing"),
    ), (
        "tests/integration/test_billing_fair_use_operator.py",
        "tests/integration/test_billing_notification_flow.py",
        "tests/integration/test_billing_return.py",
        "tests/integration/test_billing_rls.py",
        "tests/integration/test_billing_usability.py",
        "tests/integration/test_provider_refund_observation.py",
        "tests/unit/test_billing_reconciliation_activity.py",
    )),
    ("analytics", (
        re.compile(re.escape(SERVER + "public/")),
        re.compile(re.escape(SERVER + "product_analytics/")),
        re.compile(re.escape(SERVER + "api/product_analytics")),
        re.compile(r"^infra/scripts/posthog-"),
    ), (
        "tests/contract/test_product_analytics_measurement_contract.py",
        "tests/contract/test_product_analytics_provider_rollback.py",
        "tests/contract/test_product_analytics_provider_smoke_contract.py",
        "tests/contract/test_product_analytics_provider_smoke_output.py",
        "tests/contract/test_public_analytics_consent_enforcement.py",
        "tests/contract/test_public_guide_navigation.py",
        "tests/contract/test_public_guides_hub.py",
        "tests/contract/test_public_organic_measurement.py",
        "tests/contract/test_public_traffic_measurement_contract.py",
        "tests/contract/test_public_yandex_webmaster_verification.py",
        "tests/integration/test_product_analytics_autocapture_pages.py",
    )),
    ("sharing", (
        re.compile(re.escape(SERVER + "cabinet/static/summary-sharing.js")),
        re.compile(re.escape(SERVER + "cabinet/templates/meeting_share")),
        re.compile(re.escape(SERVER + "api/cabinet")),
        re.compile(re.escape(SERVER + "cabinet/web_routes/meeting")),
    ), (
        "tests/contract/test_meeting_sharing_contract.py",
        "tests/contract/test_playback_normalization_contract.py",
        "tests/contract/test_recording_workflow_accessibility.py",
        "tests/integration/test_meeting_comments_browser.py",
    )),
    ("macos", (re.compile(r"^apps/macos/"),), ("tests/contract/test_account_routes.py",)),
)
# Paths that are deliberately outside the server selection.
IGNORED = re.compile(r"^(?:docs/|specs/|changes/|AGENTS\.md$|README\.md$|CHANGELOG\.md$)")
SERVER_PATH = re.compile(re.escape(SERVER))


def _safe(path):
    if (
        Path(path).is_absolute()
        or ".." in Path(path).parts
        or any(ord(char) < 32 or ord(char) == 127 for char in path)
    ):
        raise ValueError("unsupported_changed_path")


def select(paths, base_available=True):
    if not base_available:
        raise ValueError("base_unavailable")
    changed = sorted({path for path in paths if path})
    for path in changed:
        _safe(path)
    groups, tests, unknown = {}, set(), []
    for path in changed:
        matched = False
        for name, patterns, targets in RULES:
            if any(pattern.search(path) for pattern in patterns):
                groups.setdefault(name, []).append(path)
                tests.update(targets)
                matched = True
        if matched or IGNORED.match(path) or path in {f"apps/server/{t}" for t in CONTROL_FILES}:
            continue
        if SERVER_PATH.match(path):
            unknown.append(path)
    expanded = bool(unknown)
    if expanded:
        tests.update(CONTROL_FILES)
    return {
        "changed_paths": changed,
        "groups": [{"name": name, "matched_paths": sorted(groups[name]), "tests": sorted(
            {t for n, _, targets in RULES if n == name for t in targets})} for name in sorted(groups)],
        "tests": sorted(tests),
        "unknown_paths": unknown,
        "expanded_all": expanded,
        "joint_scenarios": list(JOINT_SCENARIOS) if expanded else [],
    }
