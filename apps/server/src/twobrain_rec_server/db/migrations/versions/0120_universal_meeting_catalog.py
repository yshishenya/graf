"""universal meeting catalog: expanded browser targets, metadata fields, and global non-target rules

Revision ID: 0120_universal_meeting_catalog
Revises: 0119_viral_summary_sharing
Create Date: 2026-12-21
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "0120_universal_meeting_catalog"
down_revision: str | None = "0119_viral_summary_sharing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REGISTRY_VERSION = "2026.12.21.1"
REGISTRY_DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "0120_meeting_target_registry.json"
MIGRATION_RULE_REASON_SUFFIX = ""


def _registry_versions_table() -> sa.TableClause:
    return sa.table(
        "meeting_target_registry_versions",
        sa.column("id", sa.Uuid()),
        sa.column("workspace_id", sa.Uuid()),
        sa.column("registry_version", sa.String()),
        sa.column("schema_version", sa.Integer()),
        sa.column("status", sa.String()),
        sa.column("source", sa.String()),
        sa.column("published_at", sa.DateTime(timezone=True)),
        sa.column("published_by_user_id", sa.Uuid()),
        sa.column("document_json", sa.JSON()),
        sa.column("etag", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )


def _registry_entries_table() -> sa.TableClause:
    return sa.table(
        "meeting_target_registry_entries",
        sa.column("id", sa.Uuid()),
        sa.column("registry_version_id", sa.Uuid()),
        sa.column("target_id", sa.String()),
        sa.column("display_name", sa.String()),
        sa.column("market", sa.String()),
        sa.column("platform", sa.String()),
        sa.column("target_family", sa.String()),
        sa.column("mode", sa.String()),
        sa.column("evidence", sa.String()),
        sa.column("native_bundle_ids", sa.JSON()),
        sa.column("windows_process_names", sa.JSON()),
        sa.column("browser_service_patterns", sa.JSON()),
        sa.column("required_signals", sa.JSON()),
        sa.column("comments", sa.String()),
    )


def _non_target_rules_table() -> sa.TableClause:
    return sa.table(
        "meeting_detection_non_target_rules",
        sa.column("id", sa.Uuid()),
        sa.column("workspace_id", sa.Uuid()),
        sa.column("platform", sa.String()),
        sa.column("rule_kind", sa.String()),
        sa.column("rule_value", sa.String()),
        sa.column("reason_code", sa.String()),
        sa.column("created_by_user_id", sa.Uuid()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("active", sa.Boolean()),
    )


def _load_document() -> dict:
    return json.loads(REGISTRY_DATA_PATH.read_text(encoding="utf-8"))


def _etag(document: dict) -> str:
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _entries(registry_version_id: UUID, document: dict) -> list[dict]:
    return [
        {
            "id": uuid4(),
            "registry_version_id": registry_version_id,
            "target_id": target["id"],
            "display_name": target["displayName"],
            "market": target["market"],
            "platform": target["platform"],
            "target_family": target["targetFamily"],
            "mode": target["mode"],
            "evidence": target["evidence"],
            "native_bundle_ids": target.get("nativeBundleIds", []),
            "windows_process_names": target.get("windowsProcessNames", []),
            "browser_service_patterns": target.get("browserServicePatterns", []),
            "required_signals": target["requiredSignals"],
            "comments": target.get("comments"),
        }
        for target in document["targets"]
    ]


def upgrade() -> None:
    versions = _registry_versions_table()
    entries = _registry_entries_table()
    non_targets = _non_target_rules_table()
    connection = op.get_bind()
    document = _load_document()
    published_at = datetime.now(UTC)

    # Idempotency: skip if this exact migration version is already recorded.
    already_exists = connection.execute(
        sa.select(versions.c.id).where(
            versions.c.workspace_id.is_(None),
            versions.c.registry_version == REGISTRY_VERSION,
            versions.c.source == "migration",
        )
    ).first()
    if already_exists is None:
        registry_id = uuid4()
        connection.execute(
            versions.update()
            .where(versions.c.workspace_id.is_(None))
            .where(versions.c.status == "published")
            .values(status="superseded", updated_at=published_at)
        )
        connection.execute(
            versions.insert().values(
                id=registry_id,
                workspace_id=None,
                registry_version=document["registryVersion"],
                schema_version=document["schemaVersion"],
                status="published",
                source="migration",
                published_at=published_at,
                published_by_user_id=None,
                document_json=document,
                etag=_etag(document),
                created_at=published_at,
                updated_at=published_at,
            )
        )
        connection.execute(entries.insert(), _entries(registry_id, document))

    for rule in document.get("nonTargetRules", []):
        existing = connection.execute(
            sa.select(non_targets.c.id).where(
                non_targets.c.workspace_id.is_(None),
                non_targets.c.platform == rule["platform"],
                non_targets.c.rule_kind == rule["ruleKind"],
                non_targets.c.rule_value == rule["ruleValue"],
            )
        ).first()
        if existing is None:
            connection.execute(
                non_targets.insert().values(
                    id=uuid4(),
                    workspace_id=None,
                    platform=rule["platform"],
                    rule_kind=rule["ruleKind"],
                    rule_value=rule["ruleValue"],
                    reason_code=rule["reasonCode"],
                    created_by_user_id=None,
                    created_at=published_at,
                    active=True,
                )
            )


def downgrade() -> None:
    versions = _registry_versions_table()
    entries = _registry_entries_table()
    connection = op.get_bind()

    target_ids = list(
        connection.execute(
            sa.select(versions.c.id).where(
                versions.c.workspace_id.is_(None),
                versions.c.registry_version == REGISTRY_VERSION,
                versions.c.source == "migration",
            )
        ).scalars()
    )
    if target_ids:
        connection.execute(entries.delete().where(entries.c.registry_version_id.in_(target_ids)))
        connection.execute(versions.delete().where(versions.c.id.in_(target_ids)))

    # Restore whichever prior global version was most recently published.
    prior_id = connection.execute(
        sa.select(versions.c.id)
        .where(
            versions.c.workspace_id.is_(None),
            versions.c.status.in_(("superseded", "published")),
            versions.c.registry_version != REGISTRY_VERSION,
        )
        .order_by(versions.c.published_at.desc(), versions.c.created_at.desc())
        .limit(1)
    ).scalar()
    if prior_id is not None:
        connection.execute(
            versions.update()
            .where(versions.c.id == prior_id)
            .values(status="published", updated_at=datetime.now(UTC))
        )
    # Deliberately keep global non_target_rules on downgrade: pre-existing rows cannot
    # be distinguished safely without a migration-source column, and extra exclusions are fail-safe.
