from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from twobrain_rec_server.admin.queries import AdminWorkspaceContext
from twobrain_rec_server.auth.context import TenantScope
from twobrain_rec_server.db.models import (
    GlobalMeetingDetectionCandidate,
    MeetingDetectionNonTargetRule,
    MeetingTargetRegistryVersion,
    Organization,
    RegisteredDevice,
    UserIdentity,
    Workspace,
)
from twobrain_rec_server.db.tenant_context import apply_tenant_scope
from twobrain_rec_server.meeting_detection.global_review import (
    mark_global_candidate_non_target,
    merge_global_candidate,
    promote_global_candidate,
    toggle_global_non_target_rule,
)
from twobrain_rec_server.meeting_detection.registry import get_latest_published_registry
from twobrain_rec_server.meeting_detection.telemetry import submit_meeting_detection_telemetry


def _payload(now: datetime, *, domain: str, exe: str, pub_sha: str) -> dict:
    return {
        "schemaVersion": 1,
        "clientVersion": "test-1.0",
        "platform": "windows",
        "osVersionMajor": "11",
        "registryVersion": "2026.12.21.1",
        "candidateFilterVersion": "1.0",
        "createdAt": now.isoformat().replace("+00:00", "Z"),
        "rollupWindow": {
            "bucket": "day",
            "startedAt": (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
            "endedAt": now.isoformat().replace("+00:00", "Z"),
        },
        "policy": {
            "detectionMode": "detect_and_ask",
            "uploadMode": "automatic_candidate_upload",
            "unknownIdentityUploadAllowed": True,
        },
        "targetRollups": [],
        "unknownNativeAppRollups": [],
        "unknownBrowserDomainRollups": [
            {
                "identityMode": "raw_candidate_allowed",
                "uploadEligibility": "server_candidate_upload",
                "candidateScore": 5,
                "candidateReasons": ["stable_mic_duration"],
                "stableObservationCount": 2,
                "manualRecordNearbyCount": 1,
                "userRememberedCount": 1,
                "domain": domain,
            }
        ],
        "unknownWindowsPublisherRollups": [
            {
                "identityMode": "raw_candidate_allowed",
                "uploadEligibility": "server_candidate_upload",
                "candidateScore": 6,
                "candidateReasons": ["stable_mic_duration"],
                "stableObservationCount": 1,
                "executableName": exe,
                "publisherSubject": "NewVKS LLC",
                "publisherCertSha256": pub_sha,
                "displayName": "NewVKS",
            }
        ],
        "resourceRollup": {
            "parserRestartCount": 0,
            "droppedEventCount": 0,
            "diskBytesWritten": 1,
            "uploadAttemptCount": 1,
        },
    }


async def _seed_tenant(db) -> tuple[TenantScope, AdminWorkspaceContext]:
    org_id = uuid4()
    ws_id = uuid4()
    user_id = uuid4()
    device_id = uuid4()
    org = Organization(id=org_id, slug=f"org-{org_id.hex[:8]}", name="Test Org")
    ws = Workspace(
        id=ws_id,
        organization_id=org_id,
        slug=f"ws-{ws_id.hex[:8]}",
        name=f"Test WS {ws_id.hex[:6]}",
        kind="corporate",
    )
    user = UserIdentity(
        id=user_id,
        organization_id=org_id,
        external_subject=f"sub-{user_id.hex[:10]}",
        display_name="Owner",
    )
    device = RegisteredDevice(
        id=device_id,
        workspace_id=ws_id,
        user_id=user_id,
        device_public_id=f"dev-{device_id.hex[:12]}",
        platform="windows",
    )
    db.add(org)
    await db.flush()
    db.add(user)
    await db.flush()
    db.add(ws)
    await db.flush()
    db.add(device)
    await db.flush()
    scope = TenantScope(
        organization_id=org_id,
        workspace_id=ws_id,
        user_id=user_id,
        device_id=device_id,
    )
    ctx = AdminWorkspaceContext(
        workspace_id=ws_id,
        workspace_name=ws.name,
        actor_user_id=user_id,
        actor_role="owner",
    )
    return scope, ctx


def test_global_feedback_loop_aggregates_promotes_merges_and_toggles_non_target(client) -> None:
    async def scenario() -> None:
        now = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
        domain = f"call-{uuid4().hex[:6]}.example.ru"
        pub_sha = uuid4().hex + uuid4().hex
        sessionmaker = client.app_state["sessionmaker"]

        async with sessionmaker() as db:
            scope1, ctx1 = await _seed_tenant(db)
            scope2, _ = await _seed_tenant(db)

            await apply_tenant_scope(db, scope1)
            await submit_meeting_detection_telemetry(
                tenant_scope=scope1,
                db=db,
                payload=_payload(now, domain=domain, exe="newvks.exe", pub_sha=pub_sha),
                idempotency_key=f"key-1-{uuid4().hex}",
                received_at=now,
            )
            # Repeat next day from SAME device -> distinct counts stay 1/1, observations add up.
            await submit_meeting_detection_telemetry(
                tenant_scope=scope1,
                db=db,
                payload=_payload(
                    now + timedelta(days=1), domain=domain, exe="newvks.exe", pub_sha=pub_sha
                ),
                idempotency_key=f"key-2-{uuid4().hex}",
                received_at=now + timedelta(days=1),
            )

            await apply_tenant_scope(db, scope2)
            await submit_meeting_detection_telemetry(
                tenant_scope=scope2,
                db=db,
                payload=_payload(now, domain=domain, exe="newvks.exe", pub_sha=pub_sha),
                idempotency_key=f"key-3-{uuid4().hex}",
                received_at=now,
            )

            browser_row = await db.scalar(
                select(GlobalMeetingDetectionCandidate).where(
                    GlobalMeetingDetectionCandidate.candidate_kind == "unknown_browser_domain",
                    GlobalMeetingDetectionCandidate.candidate_key == domain,
                )
            )
            win_row = await db.scalar(
                select(GlobalMeetingDetectionCandidate).where(
                    GlobalMeetingDetectionCandidate.candidate_kind == "unknown_windows_publisher",
                    GlobalMeetingDetectionCandidate.candidate_key == f"newvks.exe|{pub_sha}",
                )
            )
            assert browser_row is not None
            assert browser_row.reporting_workspace_count == 2
            assert browser_row.reporting_installation_count == 2
            assert browser_row.total_observation_count == 6
            # Same device repeating next day must NOT double-count user_remembered_count.
            assert browser_row.user_remembered_count == 2
            assert win_row is not None
            assert win_row.reporting_installation_count == 2

            # Promote browser domain globally; clients in scope2 fetch it via published registry.
            await apply_tenant_scope(db, scope1)
            promoted = await promote_global_candidate(
                db,
                context=ctx1,
                is_operator=True,
                candidate_id=browser_row.id,
                market="russia",
            )
            assert promoted["candidate"]["state"] == "promoted_global"
            latest = await get_latest_published_registry(db, workspace_id=scope2.workspace_id)
            assert any(domain in t.get("hostDomains", []) for t in latest.document["targets"])

            # Duplicate target_id promote must fail closed with 409.
            from twobrain_rec_server.api.problems import ProblemDetail

            try:
                await promote_global_candidate(
                    db,
                    context=ctx1,
                    is_operator=True,
                    candidate_id=browser_row.id,
                    target_id=promoted["candidate"]["promoted_target_id"],
                )
                raise AssertionError("Expected 409 for duplicate target_id")
            except ProblemDetail as exc:
                assert exc.status == 409

            # Merge Windows publisher candidate into an existing native target (even platform='macos').
            global_reg = await db.scalar(
                select(MeetingTargetRegistryVersion).where(
                    MeetingTargetRegistryVersion.workspace_id.is_(None),
                    MeetingTargetRegistryVersion.status == "published",
                )
            )
            assert global_reg is not None
            target_id = next(
                t["id"]
                for t in global_reg.document_json["targets"]
                if t["targetFamily"] == "native_app"
                and t["platform"] in ("windows", "cross_platform", "macos")
            )
            merged = await merge_global_candidate(
                db,
                context=ctx1,
                is_operator=True,
                candidate_id=win_row.id,
                target_id=target_id,
            )
            assert merged["candidate"]["state"] == "merged_global"

            # Global non-target mark & reversible toggle.
            await mark_global_candidate_non_target(
                db, context=ctx1, is_operator=True, candidate_id=browser_row.id
            )
            rule = await db.scalar(
                select(MeetingDetectionNonTargetRule).where(
                    MeetingDetectionNonTargetRule.workspace_id.is_(None),
                    MeetingDetectionNonTargetRule.rule_value == domain,
                )
            )
            assert rule is not None and rule.active is True
            toggled = await toggle_global_non_target_rule(
                db, context=ctx1, is_operator=True, rule_id=rule.id
            )
            assert toggled["active"] is False
            toggled_back = await toggle_global_non_target_rule(
                db, context=ctx1, is_operator=True, rule_id=rule.id
            )
            assert toggled_back["active"] is True

            # P1 regression: duplicate workspace + global non-target rule must NOT cause 503;
            # workspace rule overrides global and appears exactly once.
            db.add(
                MeetingDetectionNonTargetRule(
                    workspace_id=scope1.workspace_id,
                    platform=rule.platform,
                    rule_kind=rule.rule_kind,
                    rule_value=rule.rule_value,
                    reason_code="workspace_override_reason",
                    created_by_user_id=ctx1.actor_user_id,
                    active=True,
                )
            )
            await db.flush()
            merged_registry = await get_latest_published_registry(
                db, workspace_id=scope1.workspace_id
            )
            matching_rules = [
                r
                for r in merged_registry.document["nonTargetRules"]
                if (r["platform"], r["ruleKind"], r["ruleValue"])
                == (rule.platform, rule.rule_kind, rule.rule_value)
            ]
            assert len(matching_rules) == 1
            assert matching_rules[0]["reasonCode"] == "workspace_override_reason"

            # DB partial unique index blocks duplicate global (workspace_id IS NULL) rows.
            with pytest.raises(IntegrityError):
                async with db.begin_nested():
                    db.add(
                        MeetingDetectionNonTargetRule(
                            workspace_id=None,
                            platform=rule.platform,
                            rule_kind=rule.rule_kind,
                            rule_value=rule.rule_value,
                            reason_code="duplicate_global_attempt",
                            created_by_user_id=ctx1.actor_user_id,
                            active=True,
                        )
                    )
                    await db.flush()

    asyncio.run(scenario())
