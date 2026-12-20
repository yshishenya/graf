#!/usr/bin/env python3
"""Select existing tests/unit files for narrow server domains in --fast mode."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

# Map isolated server package prefixes to glob patterns under apps/server/tests/unit.
# Any change outside these packages (db, auth, api, storage, core helpers, or deleted
# files) intentionally returns an empty list so --fast falls back to all tests/unit.
DOMAIN_UNIT_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("apps/server/src/twobrain_rec_server/cabinet/", (
        "test_cabinet_*.py",
        "test_meeting_*.py",
        "test_settings_*.py",
        "test_summary_templates.py",
        "test_billing_copy_and_redaction.py",
        "test_deletion_report_view_models.py",
        "test_notes_action_truth_view_models.py",
        "test_recording_workflow_*.py",
        "test_result_view*.py",
        "test_result_visibility.py",
        "test_user_time.py",
        "test_account_*.py",
        "test_provider_links.py",
        "test_notification_*.py",
        "test_billing_money_path_e2e.py",
        "test_summary_projection.py",
        "test_transcript_*.py",
        "test_public_*.py",
    )),
    ("apps/server/src/twobrain_rec_server/public/", (
        "test_public_*.py",
        "test_product_analytics_*.py",
        "test_product_gate_url_truth.py",
        "test_referral_landing.py",
        "test_registration_measurement.py",
        "test_browser_*.py",
    )),
    ("apps/server/src/twobrain_rec_server/billing/", (
        "test_billing_*.py",
        "test_fair_use.py",
        "test_free_usage_ledger.py",
        "test_initial_checkout_recovery.py",
        "test_checkout_idempotency.py",
        "test_payment_methods.py",
        "test_promo_campaign_cli.py",
        "test_promotions.py",
        "test_renewal_charge.py",
        "test_trial.py",
        "test_referral*.py",
    )),
    ("apps/server/src/twobrain_rec_server/admin/", (
        "test_admin_*.py",
        "test_activation_operator*.py",
        "test_artifact_egress_*.py",
        "test_promo_campaign_cli.py",
    )),
    ("apps/server/src/twobrain_rec_server/outcomes/", (
        "test_meeting_outcomes_*.py",
        "test_meeting_protocol*.py",
        "test_outcome_prompts.py",
        "test_gepa_prompt_optimizer.py",
        "test_prompt_optimization*.py",
        "test_summary_*.py",
        "test_trusted_outcome_publication_boundary.py",
        "test_notes_action_truth_view_models.py",
        "test_settings_outcomes.py",
        "test_langfuse_observability.py",
        "test_litellm_gateway.py",
    )),
    ("apps/server/src/twobrain_rec_server/product_analytics/", (
        "test_product_*.py",
        "test_activation_*.py",
        "test_public_analytics.py",
        "test_public_visit_attribution.py",
        "test_registration_measurement.py",
    )),
    ("apps/server/src/twobrain_rec_server/calendar/", (
        "test_*calendar*.py",
        "test_caldav_provider.py",
        "test_google_calendar_provider.py",
    )),
)


def _is_non_server_path(path: str) -> bool:
    return path.startswith((
        "apps/macos/",
        "apps/windows/",
        "docs/",
        "specs/",
        "changes/",
        "tests/",
        "scripts/",
        "infra/",
        ".github/",
    )) or path in {"AGENTS.md", "README.md", "CHANGELOG.md", "CONTRIBUTING.md"}


def resolve_unit_targets(paths: list[str], root: Path) -> list[str]:
    """Return existing relative tests/unit paths, or [] to run full tests/unit."""
    unit_dir = root / "apps/server/tests/unit"
    if not unit_dir.is_dir():
        return []
    patterns: list[str] = []
    domains: set[str] = set()
    seen_server_change = False
    for path in sorted(set(filter(None, paths))):
        if not path.startswith("apps/server/"):
            if _is_non_server_path(path):
                continue
            return []
        if path.startswith(("apps/server/tests/contract/", "apps/server/tests/integration/")):
            continue
        if path.startswith("apps/server/tests/unit/") and (root / path).is_file():
            continue
        seen_server_change = True
        matched = False
        for prefix, domain_patterns in DOMAIN_UNIT_PATTERNS:
            if path.startswith(prefix):
                patterns.extend(domain_patterns)
                domains.add(prefix.rstrip("/").rsplit("/", 1)[-1])
                matched = True
                break
        if not matched:
            return []
    if not seen_server_change or not patterns:
        return []
    selected: set[str] = set()
    for pattern in dict.fromkeys(patterns):
        for candidate in unit_dir.glob(pattern):
            if candidate.is_file() and candidate.name.startswith("test_"):
                selected.add(f"tests/unit/{candidate.name}")
    # Also include any cross-named unit test file importing or referencing the changed domain package.
    needles = tuple(
        needle
        for domain in sorted(domains)
        for needle in (f"twobrain_rec_server.{domain}", f"twobrain_rec_server import {domain}", f"{domain}/")
    )
    for candidate in unit_dir.glob("test_*.py"):
        rel = f"tests/unit/{candidate.name}"
        if rel in selected or not candidate.is_file():
            continue
        text = candidate.read_text(encoding="utf-8", errors="ignore")
        if any(needle in text for needle in needles):
            selected.add(rel)
    return sorted(selected)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    paths = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
    for target in resolve_unit_targets(paths, args.root):
        print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
