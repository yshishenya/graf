from pathlib import Path

from sqlalchemy import JSON

import twobrain_rec_server.db.models as models
import twobrain_rec_server.db.models.support as support_models
from twobrain_rec_server.db.models.support import SupportIncident

REPO_ROOT = Path(__file__).resolve().parents[4]
MIGRATION_PATH = (
    REPO_ROOT
    / "apps/server/src/twobrain_rec_server/db/migrations/versions/0012_support_incidents.py"
)
DROP_LEGACY_MIGRATION_PATH = (
    REPO_ROOT
    / "apps/server/src/twobrain_rec_server/db/migrations/versions/0118_drop_github_support_legacy.py"
)


def _constraint_names(model: type) -> set[str]:
    return {constraint.name for constraint in model.__table__.constraints if constraint.name}


def _index_names(model: type) -> set[str]:
    return {index.name for index in model.__table__.indexes if index.name}


def test_support_incident_model_has_safe_dedupe_storage_contract() -> None:
    table = SupportIncident.__table__

    assert {
        "workspace_id",
        "reporter_user_id",
        "device_id",
        "incident_number",
        "dedupe_key",
        "problem_code",
        "failure_category",
        "retry_class",
        "status",
        "affected_count",
        "safe_affected_identities",
        "latest_safe_report_json",
        "latest_safe_report_fingerprint",
        "last_idempotency_key_fingerprint",
        "last_idempotency_report_fingerprint",
        "redaction_result",
    }.issubset(table.c.keys())
    for removed_column in (
        "github_repo",
        "github_issue_number",
        "github_issue_url",
        "github_issue_state",
        "github_last_synced_at",
        "github_failure_code",
    ):
        assert removed_column not in table.c
    assert not hasattr(support_models, "SUPPORT_INCIDENT_GITHUB_REPO")
    assert not hasattr(support_models, "SupportIncidentRateLimitBucket")
    assert not hasattr(models, "SupportIncidentRateLimitBucket")
    assert "uq_support_incidents_workspace_dedupe" in _constraint_names(SupportIncident)
    assert "ix_support_incidents_workspace_status" in _index_names(SupportIncident)
    assert "ix_support_incidents_github_issue" not in _index_names(SupportIncident)
    assert table.c.status.default.arg == "system_recorded"
    assert isinstance(table.c.safe_affected_identities.type, JSON)
    assert isinstance(table.c.latest_safe_report_json.type, JSON)
    assert not table.c.workspace_id.nullable
    assert not table.c.dedupe_key.nullable
    assert table.c.incident_number.nullable
    assert table.c.last_idempotency_key_fingerprint.nullable
    assert table.c.last_idempotency_report_fingerprint.nullable

    unsafe_name_parts = {
        "audio",
        "email",
        "meeting_title",
        "raw_path",
        "signed_url",
        "token",
        "transcript",
    }
    assert not any(
        unsafe_name_part in column.name
        for column in table.c
        for unsafe_name_part in unsafe_name_parts
    )


def test_support_incident_migration_declares_tables_indexes_and_rls() -> None:
    migration = MIGRATION_PATH.read_text()

    for expected in {
        "support_incidents",
        "support_incident_rate_limit_buckets",
        "last_idempotency_key_fingerprint",
        "last_idempotency_report_fingerprint",
        "uq_support_incidents_workspace_dedupe",
        "uq_support_incident_rate_limit_scope",
        "enable row level security",
        "force row level security",
    }:
        assert expected in migration
    assert 'down_revision: str | None = "0011_recording_display_timezone"' in migration


def test_drop_github_support_legacy_migration_declares_drop_and_downgrade_rls() -> None:
    migration = DROP_LEGACY_MIGRATION_PATH.read_text()

    for expected in {
        'revision: str = "0118_drop_github_support_legacy"',
        'down_revision: str | None = "0117_storage_cancel_history"',
        "support_incident_rate_limit_buckets",
        "ix_support_incident_rate_limit_blocked_until",
        "ix_support_incidents_github_issue",
        "uq_support_incident_rate_limit_scope",
        'server_default="system_recorded"',
        'server_default="pending_github"',
        "github_repo",
        "github_issue_number",
        "github_issue_url",
        "github_issue_state",
        "github_last_synced_at",
        "github_failure_code",
        "enable row level security",
        "force row level security",
        "disable row level security",
        "no force row level security",
    }:
        assert expected in migration
