from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from twobrain_rec_server.calendar.conference_links import classify_conference_link
from twobrain_rec_server.calendar.matching import _request_fingerprint, evaluate_calendar_match
from twobrain_rec_server.ingest.meetings import MEETING_TITLE_SOURCES
from twobrain_rec_server.meeting_detection.registry import (
    MeetingTargetRegistryError,
    validate_registry_document,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
CATALOG_0120 = (
    REPO_ROOT
    / "apps/server/src/twobrain_rec_server/db/migrations/data/0120_meeting_target_registry.json"
)
MACOS_BASELINE = REPO_ROOT / "apps/macos/RecApp/Resources/meeting-target-registry-baseline.json"


def test_0120_catalog_matches_macos_baseline_and_validates() -> None:
    server_doc = json.loads(CATALOG_0120.read_text(encoding="utf-8"))
    macos_doc = json.loads(MACOS_BASELINE.read_text(encoding="utf-8"))
    assert server_doc == macos_doc
    validated = validate_registry_document(server_doc)
    assert validated["schemaVersion"] == 1
    assert validated["registryVersion"] == "2026.12.21.1"
    browser_targets = [t for t in validated["targets"] if t["targetFamily"] == "browser_meeting"]
    assert len(browser_targets) >= 25
    assert len(validated["nonTargetRules"]) >= 30
    # Strict backward compatibility with already-shipped schemaVersion=1 clients.
    for bt in browser_targets:
        assert bt["requiredSignals"] == ["browser_metadata", "calendar_or_join_intent"]
        assert bt["mode"] == "manual_or_browser_only"
    # Ensure vkurse.ru is not duplicated across browser targets.
    vkurse_owners = [t["id"] for t in browser_targets if "vkurse.ru" in t.get("hostDomains", [])]
    assert vkurse_owners == ["vkurse_web"]
    ids = {t["id"] for t in validated["targets"]}
    for expected in ("yandex_telemost_web", "google_meet_web", "kontur_talk_web", "mts_link_web", "trueconf_web", "dion_web", "jitsi_web"):
        assert expected in ids


def test_conference_links_cover_russian_and_self_hosted_services() -> None:
    assert classify_conference_link("https://dion.vc/event/123").provider_family == "dion"
    assert classify_conference_link("https://jazz.sber.ru/room").provider_family == "salutejazz"
    assert classify_conference_link("https://meet.jit.si/sync").provider_family == "jitsi_meet"
    assert classify_conference_link("https://ktalk.ru/abc").provider_family == "kontur_talk"
    assert classify_conference_link("https://vkurse.ru/v2/join/1").provider_family == "vkurse"
    # Non-call workspace links must not be flagged as meetings.
    assert classify_conference_link("https://bitrix24.ru/prices").provider_family == "generic"
    assert classify_conference_link("https://corp.bitrix24.ru/video/room1").provider_family == "bitrix24"


def test_new_title_sources_registered() -> None:
    assert {"browser_tab", "window_title", "ai_generated"}.issubset(MEETING_TITLE_SOURCES)


def test_calendar_match_disambiguates_overlapping_events_by_provider_family() -> None:
    now = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
    source_id = uuid4()
    source = SimpleNamespace(
        id=source_id,
        selected=True,
        connection_state="active",
        sync_state="synced",
        last_successful_sync_at=now - timedelta(minutes=5),
        last_sync_finished_at=now - timedelta(minutes=5),
        sync_horizon_start=now - timedelta(days=1),
        sync_horizon_end=now + timedelta(days=1),
        selected_calendar_count=1,
        external_calendar_id="primary",
    )
    ev_zoom = SimpleNamespace(
        id=uuid4(),
        calendar_source_id=source_id,
        external_calendar_id="primary",
        starts_at=now - timedelta(minutes=2),
        ends_at=now + timedelta(minutes=28),
        title="Zoom Sales Call",
        title_state="available",
        safe_to_use_as_title=True,
        all_day=False,
        privacy_class="default",
        status="confirmed",
        participants=(),
        participant_count=3,
        conference_summary_json={"meeting_link_present": True, "provider_family": "zoom"},
        conference_links=[{"provider_family": "zoom", "url_hash": "sha256:zoom"}],
    )
    ev_meet = SimpleNamespace(
        id=uuid4(),
        calendar_source_id=source_id,
        external_calendar_id="primary",
        starts_at=now - timedelta(minutes=2),
        ends_at=now + timedelta(minutes=28),
        title="Meet Engineering Sync",
        title_state="available",
        safe_to_use_as_title=True,
        all_day=False,
        privacy_class="default",
        status="confirmed",
        participants=(),
        participant_count=4,
        conference_summary_json={"meeting_link_present": True, "provider_family": "google_meet"},
        conference_links=[{"provider_family": "google_meet", "url_hash": "sha256:meet"}],
    )

    ambiguous = evaluate_calendar_match(
        sources=[source],
        events=[ev_zoom, ev_meet],
        recording_started_at=now,
        evaluated_at=now,
    )
    assert ambiguous.attempt_state == "ambiguous"

    disambiguated = evaluate_calendar_match(
        sources=[source],
        events=[ev_zoom, ev_meet],
        recording_started_at=now,
        evaluated_at=now,
        detected_provider_family="google_meet",
    )
    assert disambiguated.attempt_state == "matched_auto"
    assert disambiguated.matched_event_id == ev_meet.id
    assert disambiguated.safe_reason_code == "provider_family_disambiguated"


def test_second_pass_review_regressions() -> None:
    import pytest

    server_doc = json.loads(CATALOG_0120.read_text(encoding="utf-8"))
    for target in server_doc["targets"]:
        rp = target.get("roomPathPatterns", [])
        assert not any(p in ("/", "/v2/", "/online/", "/w/", "/s/") for p in rp), target["id"]

    # Non-call /online/ path on bitrix24 must stay generic.
    assert classify_conference_link("https://corp.bitrix24.ru/online/news").provider_family == "generic"

    # _request_fingerprint treats "generic" identically to None.
    now = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
    fp_none = _request_fingerprint(
        local_recording_id="rec-1",
        recording_started_at=now,
        decision_intent="auto",
        selected_event_id=None,
        detected_provider_family=None,
    )
    fp_generic = _request_fingerprint(
        local_recording_id="rec-1",
        recording_started_at=now,
        decision_intent="auto",
        selected_event_id=None,
        detected_provider_family="generic",
    )
    assert fp_none == fp_generic

    # schemaVersion=1 must reject extended signals and non-list falsy fields.
    bad_bundle = json.loads(json.dumps(server_doc))
    bad_bundle["targets"][0]["nativeBundleIds"] = ""
    with pytest.raises(MeetingTargetRegistryError):
        validate_registry_document(bad_bundle)

    bad_patterns = json.loads(json.dumps(server_doc))
    bt = next(t for t in bad_patterns["targets"] if t["targetFamily"] == "browser_meeting")
    bt["requiredSignals"] = ["browser_metadata", "window_metadata"]
    with pytest.raises(MeetingTargetRegistryError):
        validate_registry_document(bad_patterns)
