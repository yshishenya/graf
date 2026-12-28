from __future__ import annotations

import re
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.admin.audit import write_admin_audit_event
from twobrain_rec_server.admin.queries import AdminWorkspaceContext
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.db.models import (
    GlobalMeetingDetectionCandidate,
    MeetingDetectionNonTargetRule,
    MeetingTargetRegistryVersion,
)
from twobrain_rec_server.meeting_detection.candidates import is_safe_bare_domain
from twobrain_rec_server.meeting_detection.redaction import forbidden_content_findings
from twobrain_rec_server.meeting_detection.registry import (
    TARGET_ID_RE,
    _replace_registry_entries,
    registry_etag,
    validate_registry_document,
)

DEFAULT_BROWSER_ROOM_PATHS = [
    "/meet/",
    "/room/",
    "/call/",
    "/j/",
    "/join/",
    "/conf/",
    "/conference/",
    "/webinar/",
]
DEFAULT_BROWSER_EXCLUDE_PATHS = [
    "/pricing",
    "/tariffs",
    "/about",
    "/blog",
    "/docs",
    "/support",
    "/download",
    "/login",
    "/settings",
]


def is_global_meeting_detection_operator(
    context: AdminWorkspaceContext,
    settings: Any,
) -> bool:
    if context.actor_role != "owner":
        return False
    raw_allowlist = str(
        getattr(settings, "meeting_detection_global_operator_user_ids", "") or ""
    ).strip()
    if raw_allowlist:
        allowed_ids = {item.strip().lower() for item in raw_allowlist.split(",") if item.strip()}
        return str(context.actor_user_id).lower() in allowed_ids
    env = str(getattr(settings, "env", "") or "").strip().lower()
    return env in {"development", "local", "test"}


async def load_global_meeting_detection_review(
    db: AsyncSession,
    *,
    is_operator: bool,
    limit: int = 50,
) -> dict[str, Any]:
    if not is_operator:
        return {
            "is_global_operator": False,
            "global_candidates": [],
            "global_non_target_rules": [],
            "global_targets": [],
        }
    candidates = (
        await db.scalars(
            select(GlobalMeetingDetectionCandidate)
            .order_by(
                GlobalMeetingDetectionCandidate.user_remembered_count.desc(),
                GlobalMeetingDetectionCandidate.reporting_installation_count.desc(),
                GlobalMeetingDetectionCandidate.max_candidate_score.desc(),
                GlobalMeetingDetectionCandidate.updated_at.desc(),
            )
            .limit(limit)
        )
    ).all()
    rules = (
        await db.scalars(
            select(MeetingDetectionNonTargetRule)
            .where(MeetingDetectionNonTargetRule.workspace_id.is_(None))
            .order_by(
                MeetingDetectionNonTargetRule.active.desc(),
                MeetingDetectionNonTargetRule.platform,
                MeetingDetectionNonTargetRule.rule_value,
            )
            .limit(200)
        )
    ).all()
    latest_global = await _latest_global_published_row(db)
    target_options: list[dict[str, str]] = []
    if latest_global is not None:
        for target in latest_global.document_json.get("targets", []):
            target_options.append(
                {
                    "id": str(target["id"]),
                    "display_name": str(target["displayName"]),
                    "platform": str(target["platform"]),
                    "target_family": str(target["targetFamily"]),
                }
            )
        target_options.sort(key=lambda item: item["display_name"].lower())
    return {
        "is_global_operator": True,
        "global_candidates": [_safe_global_candidate_row(row) for row in candidates],
        "global_non_target_rules": [_global_rule_row(row) for row in rules],
        "global_targets": target_options,
    }


async def promote_global_candidate(
    db: AsyncSession,
    *,
    context: AdminWorkspaceContext,
    is_operator: bool,
    candidate_id: UUID,
    target_id: str | None = None,
    display_name: str | None = None,
    market: str = "global",
    enable_prompt: bool = False,
    reason_code: str | None = None,
) -> dict[str, Any]:
    _require_operator(is_operator)
    candidate = await _load_global_candidate(db, candidate_id=candidate_id)
    latest = await _latest_global_published_row(db)
    if latest is None:
        raise ProblemDetail(
            status=503,
            code="meeting_detection_registry_unavailable",
            title="Global published registry is unavailable",
        )
    safe_market = market if market in {"global", "russia", "enterprise", "unknown"} else "global"
    resolved_target_id = _normalize_target_id(target_id, candidate)
    resolved_name = _safe_display_name(display_name, candidate)
    new_target = _build_global_target_entry(
        candidate=candidate,
        target_id=resolved_target_id,
        display_name=resolved_name,
        market=safe_market,
        enable_prompt=enable_prompt,
    )
    document = deepcopy(latest.document_json)
    document.pop("nonTargetRules", None)
    if any(item["id"] == resolved_target_id for item in document["targets"]):
        raise ProblemDetail(
            status=409,
            code="meeting_detection_target_already_exists",
            title="Target ID already exists in global registry",
        )
    document["registryVersion"] = _next_registry_version()
    document["generatedAt"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    targets = list(document["targets"])
    targets.append(new_target)
    document["targets"] = targets
    validated = validate_registry_document(document)
    version_row = await _publish_global_document(
        db,
        context=context,
        document=validated,
        source="global_admin_review",
        action="promote_global_candidate",
        target_id=str(candidate.id),
        reason_code=reason_code or "global_candidate_promoted",
    )
    candidate.state = "promoted_global"
    candidate.promoted_target_id = resolved_target_id
    candidate.updated_at = datetime.now(UTC)
    await db.flush()
    return {
        "candidate": _safe_global_candidate_row(candidate),
        "registry_version": version_row.registry_version,
    }


async def merge_global_candidate(
    db: AsyncSession,
    *,
    context: AdminWorkspaceContext,
    is_operator: bool,
    candidate_id: UUID,
    target_id: str,
    reason_code: str | None = None,
) -> dict[str, Any]:
    _require_operator(is_operator)
    candidate = await _load_global_candidate(db, candidate_id=candidate_id)
    latest = await _latest_global_published_row(db)
    if latest is None:
        raise ProblemDetail(
            status=503,
            code="meeting_detection_registry_unavailable",
            title="Global published registry is unavailable",
        )
    document = deepcopy(latest.document_json)
    document.pop("nonTargetRules", None)
    target = next((item for item in document["targets"] if item["id"] == target_id), None)
    if target is None:
        raise ProblemDetail(
            status=422,
            code="meeting_detection_target_not_found",
            title="Target not found in global registry",
        )
    if candidate.candidate_kind == "unknown_browser_domain":
        if target.get("targetFamily") != "browser_meeting":
            raise ProblemDetail(
                status=422,
                code="meeting_detection_merge_incompatible",
                title="Browser domain can only merge into a browser target",
            )
        domains = list(target.get("hostDomains", []))
        domain = candidate.candidate_key.lower()
        if is_safe_bare_domain(domain) and domain not in domains:
            domains.append(domain)
        target["hostDomains"] = domains
    elif candidate.candidate_kind == "unknown_native_app":
        if target.get("targetFamily") != "native_app" or target.get("platform") != candidate.platform:
            raise ProblemDetail(
                status=422,
                code="meeting_detection_merge_incompatible",
                title="Native candidate platform does not match target",
            )
        bundle_ids = list(target.get("nativeBundleIds", []))
        if candidate.candidate_key not in {b.lower() for b in bundle_ids}:
            bundle_ids.append(candidate.candidate_key)
        target["nativeBundleIds"] = bundle_ids
    elif candidate.candidate_kind == "unknown_windows_publisher":
        if target.get("targetFamily") != "native_app" or target.get("platform") not in {
            "windows",
            "cross_platform",
            "macos",
        }:
            raise ProblemDetail(
                status=422,
                code="meeting_detection_merge_incompatible",
                title="Windows candidate requires a native app target",
            )
        exes = list(target.get("windowsProcessNames", []))
        if candidate.executable_name and candidate.executable_name.lower() not in {e.lower() for e in exes}:
            exes.append(candidate.executable_name)
        target["windowsProcessNames"] = exes
        pubs = list(target.get("windowsPublishers", []))
        if candidate.signing_team_id and candidate.signing_team_id not in pubs:
            pubs.append(candidate.signing_team_id)
        target["windowsPublishers"] = pubs
    else:
        raise ProblemDetail(status=422, code="invalid_candidate_kind", title="Unsupported candidate kind")

    document["registryVersion"] = _next_registry_version()
    document["generatedAt"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    validated = validate_registry_document(document)
    version_row = await _publish_global_document(
        db,
        context=context,
        document=validated,
        source="global_admin_review",
        action="merge_global_candidate",
        target_id=str(candidate.id),
        reason_code=reason_code or "global_candidate_merged",
    )
    candidate.state = "merged_global"
    candidate.promoted_target_id = target_id
    candidate.updated_at = datetime.now(UTC)
    await db.flush()
    return {
        "candidate": _safe_global_candidate_row(candidate),
        "registry_version": version_row.registry_version,
    }


async def mark_global_candidate_non_target(
    db: AsyncSession,
    *,
    context: AdminWorkspaceContext,
    is_operator: bool,
    candidate_id: UUID,
    reason_code: str | None = None,
) -> dict[str, Any]:
    _require_operator(is_operator)
    candidate = await _load_global_candidate(db, candidate_id=candidate_id)
    platform, rule_kind, rule_value = _non_target_rule_tuple(candidate)
    existing = await db.scalar(
        select(MeetingDetectionNonTargetRule).where(
            MeetingDetectionNonTargetRule.workspace_id.is_(None),
            MeetingDetectionNonTargetRule.platform == platform,
            MeetingDetectionNonTargetRule.rule_kind == rule_kind,
            MeetingDetectionNonTargetRule.rule_value == rule_value,
        )
    )
    safe_reason = reason_code or "global_admin_marked_non_target"
    if existing is None:
        db.add(
            MeetingDetectionNonTargetRule(
                workspace_id=None,
                platform=platform,
                rule_kind=rule_kind,
                rule_value=rule_value,
                reason_code=safe_reason,
                created_by_user_id=context.actor_user_id,
                active=True,
            )
        )
    else:
        existing.active = True
        existing.reason_code = safe_reason
    candidate.state = "non_target_global"
    candidate.updated_at = datetime.now(UTC)
    await write_admin_audit_event(
        db,
        workspace_id=context.workspace_id,
        actor_user_id=context.actor_user_id,
        actor_role=context.actor_role,
        action="mark_global_non_target",
        target_kind="meeting_detection_candidate",
        target_id=str(candidate.id),
        outcome="completed",
        reason_code=safe_reason,
        metadata={
            "scope": "global",
            "rule_kind": "domain_match" if rule_kind == "display_name_token" else rule_kind,
        },
    )
    await db.flush()
    return _safe_global_candidate_row(candidate)


async def toggle_global_non_target_rule(
    db: AsyncSession,
    *,
    context: AdminWorkspaceContext,
    is_operator: bool,
    rule_id: UUID,
) -> dict[str, Any]:
    _require_operator(is_operator)
    rule = await db.scalar(
        select(MeetingDetectionNonTargetRule).where(
            MeetingDetectionNonTargetRule.id == rule_id,
            MeetingDetectionNonTargetRule.workspace_id.is_(None),
        )
    )
    if rule is None:
        raise ProblemDetail(
            status=404,
            code="meeting_detection_non_target_rule_not_found",
            title="Global non-target rule not found",
        )
    rule.active = not rule.active
    action = "restore_global_non_target_rule" if rule.active else "disable_global_non_target_rule"
    await write_admin_audit_event(
        db,
        workspace_id=context.workspace_id,
        actor_user_id=context.actor_user_id,
        actor_role=context.actor_role,
        action=action,
        target_kind="meeting_detection_candidate",
        target_id=str(rule.id),
        outcome="completed",
        reason_code=action,
        metadata={"scope": "global", "active": rule.active},
    )
    await db.flush()
    return _global_rule_row(rule)


def _require_operator(is_operator: bool) -> None:
    if not is_operator:
        raise ProblemDetail(
            status=403,
            code="admin_forbidden",
            title="Global meeting detection operator access required",
        )


async def _load_global_candidate(
    db: AsyncSession,
    *,
    candidate_id: UUID,
) -> GlobalMeetingDetectionCandidate:
    row = await db.get(GlobalMeetingDetectionCandidate, candidate_id)
    if row is None:
        raise ProblemDetail(
            status=404,
            code="meeting_detection_candidate_not_found",
            title="Global candidate not found",
        )
    return row


async def _latest_global_published_row(db: AsyncSession) -> MeetingTargetRegistryVersion | None:
    return await db.scalar(
        select(MeetingTargetRegistryVersion)
        .where(
            MeetingTargetRegistryVersion.workspace_id.is_(None),
            MeetingTargetRegistryVersion.status == "published",
        )
        .order_by(
            MeetingTargetRegistryVersion.published_at.desc(),
            MeetingTargetRegistryVersion.created_at.desc(),
        )
        .limit(1)
    )


async def _publish_global_document(
    db: AsyncSession,
    *,
    context: AdminWorkspaceContext,
    document: dict[str, Any],
    source: str,
    action: str,
    target_id: str,
    reason_code: str,
) -> MeetingTargetRegistryVersion:
    now = datetime.now(UTC)
    new_row = MeetingTargetRegistryVersion(
        workspace_id=None,
        registry_version=document["registryVersion"],
        schema_version=document["schemaVersion"],
        status="published",
        source=source,
        published_at=now,
        published_by_user_id=context.actor_user_id,
        document_json=document,
        etag=registry_etag(document),
    )
    db.add(new_row)
    await db.flush()
    old_rows = (
        await db.scalars(
            select(MeetingTargetRegistryVersion).where(
                MeetingTargetRegistryVersion.workspace_id.is_(None),
                MeetingTargetRegistryVersion.status == "published",
                MeetingTargetRegistryVersion.id != new_row.id,
            )
        )
    ).all()
    for old_row in old_rows:
        old_row.status = "superseded"
    await _replace_registry_entries(db, row=new_row, document=document)
    await write_admin_audit_event(
        db,
        workspace_id=context.workspace_id,
        actor_user_id=context.actor_user_id,
        actor_role=context.actor_role,
        action=action,
        target_kind="meeting_detection_registry_version",
        target_id=target_id,
        outcome="completed",
        reason_code=reason_code,
        metadata={
            "scope": "global",
            "registry_version": new_row.registry_version,
        },
    )
    return new_row


def _build_global_target_entry(
    *,
    candidate: GlobalMeetingDetectionCandidate,
    target_id: str,
    display_name: str,
    market: str,
    enable_prompt: bool,
) -> dict[str, Any]:
    if candidate.candidate_kind == "unknown_browser_domain":
        domain = candidate.candidate_key.lower()
        family = re.sub(r"[^a-z0-9_]", "_", target_id)[:80]
        return {
            "id": target_id,
            "displayName": display_name,
            "market": market,
            "platform": "browser",
            "targetFamily": "browser_meeting",
            "hostDomains": [domain],
            "roomPathPatterns": list(DEFAULT_BROWSER_ROOM_PATHS),
            "excludePathPatterns": list(DEFAULT_BROWSER_EXCLUDE_PATHS),
            "browserServicePatterns": [
                {
                    "serviceFamily": family,
                    "hostCategory": "first_party",
                    "patternClass": "meeting_room",
                }
            ],
            # Strictly compatible with already-shipped schemaVersion=1 clients.
            "mode": "manual_or_browser_only",
            "evidence": "runtime_start_verified",
            "requiredSignals": ["browser_metadata", "calendar_or_join_intent"],
            "comments": "Promoted from global candidate review.",
        }
    if candidate.candidate_kind == "unknown_windows_publisher":
        mode = "prompt_enabled" if enable_prompt else "diagnostic_only"
        entry: dict[str, Any] = {
            "id": target_id,
            "displayName": display_name,
            "market": market,
            "platform": "windows",
            "targetFamily": "native_app",
            "windowsProcessNames": [candidate.executable_name] if candidate.executable_name else [],
            "windowsPublishers": [candidate.signing_team_id] if candidate.signing_team_id else [],
            "mode": mode,
            "evidence": "runtime_start_verified",
            "requiredSignals": ["windows_future_adapter"],
            "comments": "Promoted from global Windows candidate review.",
        }
        return entry
    mode = "prompt_enabled" if enable_prompt else "diagnostic_only"
    entry = {
        "id": target_id,
        "displayName": display_name,
        "market": market,
        "platform": "macos",
        "targetFamily": "native_app",
        "nativeBundleIds": [candidate.candidate_key],
        "mode": mode,
        "evidence": "runtime_start_verified",
        "requiredSignals": ["macos_audio_hal_assertion"],
        "comments": "Promoted from global candidate review.",
    }
    if candidate.signing_team_id and re.match(r"^[A-Za-z0-9]{4,20}$", candidate.signing_team_id):
        entry["signingTeamIds"] = [candidate.signing_team_id]
    return entry


def _non_target_rule_tuple(candidate: GlobalMeetingDetectionCandidate) -> tuple[str, str, str]:
    if candidate.candidate_kind == "unknown_browser_domain":
        return ("browser", "display_name_token", candidate.candidate_key.lower())
    if candidate.candidate_kind == "unknown_windows_publisher":
        return ("windows", "windows_process_name", candidate.executable_name or candidate.candidate_key)
    return ("macos", "bundle_id", candidate.candidate_key)


def _normalize_target_id(raw: str | None, candidate: GlobalMeetingDetectionCandidate) -> str:
    base = (raw or "").strip().lower()
    if not base:
        prefix = "web_" if candidate.candidate_kind == "unknown_browser_domain" else ""
        slug = re.sub(r"[^a-z0-9]+", "_", (candidate.executable_name or candidate.candidate_key).lower()).strip("_")
        base = f"{prefix}{slug}"[:70]
    if len(base) < 3:
        base = f"target_{base}"
    if not TARGET_ID_RE.match(base):
        raise ProblemDetail(
            status=422,
            code="meeting_detection_invalid_target_id",
            title="Invalid target identifier",
        )
    return base


def _safe_display_name(raw: str | None, candidate: GlobalMeetingDetectionCandidate) -> str:
    value = (raw or candidate.display_name or candidate.candidate_key).strip()[:80]
    if not value or forbidden_content_findings(value):
        raise ProblemDetail(
            status=422,
            code="meeting_detection_invalid_display_name",
            title="Invalid target display name",
        )
    return value


def _next_registry_version(now: datetime | None = None) -> str:
    current = now or datetime.now(UTC)
    return f"{current:%Y.%m.%d}.{int(current.timestamp() * 1000)}"


def _safe_global_candidate_row(row: GlobalMeetingDetectionCandidate) -> dict[str, Any]:
    name = row.display_name or "—"
    key = row.candidate_key
    publisher = row.signing_team_id
    return {
        "candidate_id": str(row.id),
        "platform": row.platform,
        "candidate_kind": row.candidate_kind,
        "candidate_key": "[redacted]" if forbidden_content_findings(key) else key,
        "display_name": "[redacted]" if forbidden_content_findings(name) else name,
        "signing_team_id": (
            "[redacted]" if isinstance(publisher, str) and forbidden_content_findings(publisher) else publisher
        ),
        "publisher_cert_sha256": row.publisher_cert_sha256,
        "executable_name": row.executable_name,
        "state": row.state,
        "max_candidate_score": row.max_candidate_score,
        "candidate_reasons": row.candidate_reasons_json or [],
        "reporting_workspace_count": row.reporting_workspace_count,
        "reporting_installation_count": row.reporting_installation_count,
        "total_observation_count": row.total_observation_count,
        "manual_record_nearby_count": row.manual_record_nearby_count,
        "calendar_or_join_hint_count": row.calendar_or_join_hint_count,
        "user_remembered_count": row.user_remembered_count,
        "promoted_target_id": row.promoted_target_id,
    }


def _global_rule_row(row: MeetingDetectionNonTargetRule) -> dict[str, Any]:
    return {
        "rule_id": str(row.id),
        "platform": row.platform,
        "rule_kind": row.rule_kind,
        "rule_value": "[redacted]" if forbidden_content_findings(row.rule_value) else row.rule_value,
        "reason_code": row.reason_code,
        "active": bool(row.active),
    }
