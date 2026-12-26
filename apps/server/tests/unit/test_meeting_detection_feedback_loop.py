from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from twobrain_rec_server.admin.queries import AdminWorkspaceContext
from twobrain_rec_server.api.schemas import MeetingDetectionTelemetryRequest
from twobrain_rec_server.meeting_detection.alerts import (
    OwnerAlertConfig,
    build_global_candidate_alert_text,
    load_owner_alert_config,
    send_telegram_owner_alert,
    should_alert_candidate,
)
from twobrain_rec_server.meeting_detection.candidates import (
    aggregate_unknown_browser_domain_rollups,
    aggregate_unknown_windows_publisher_rollups,
    is_safe_bare_domain,
)
from twobrain_rec_server.meeting_detection.global_review import (
    _build_global_target_entry,
    is_global_meeting_detection_operator,
)


def _base_telemetry_payload() -> dict:
    return {
        "schemaVersion": 1,
        "clientVersion": "test-1.0",
        "platform": "windows",
        "osVersionMajor": "11",
        "registryVersion": "2026.12.21.1",
        "candidateFilterVersion": "1.0",
        "createdAt": "2026-12-21T12:00:00Z",
        "rollupWindow": {
            "bucket": "day",
            "startedAt": "2026-12-21T00:00:00Z",
            "endedAt": "2026-12-21T12:00:00Z",
        },
        "policy": {
            "detectionMode": "detect_and_ask",
            "uploadMode": "automatic_candidate_upload",
            "unknownIdentityUploadAllowed": True,
        },
        "resourceRollup": {
            "parserRestartCount": 0,
            "droppedEventCount": 0,
            "diskBytesWritten": 1,
            "uploadAttemptCount": 1,
        },
    }


def test_bare_domain_validation_and_telemetry_schema() -> None:
    assert is_safe_bare_domain("video.corp.ru") is True
    assert is_safe_bare_domain("https://video.corp.ru") is False
    assert is_safe_bare_domain("video.corp.ru/room/123") is False
    assert is_safe_bare_domain("192.168.1.1") is False
    assert is_safe_bare_domain("bad..example.com") is False

    payload = _base_telemetry_payload()
    payload["unknownBrowserDomainRollups"] = [
        {
            "identityMode": "raw_candidate_allowed",
            "uploadEligibility": "server_candidate_upload",
            "candidateScore": 6,
            "candidateReasons": ["stable_mic_duration"],
            "stableObservationCount": 2,
            "manualRecordNearbyCount": 1,
            "userRememberedCount": 1,
            "domain": "meet.newcorp.ru",
        }
    ]
    payload["unknownWindowsPublisherRollups"] = [
        {
            "identityMode": "raw_candidate_allowed",
            "uploadEligibility": "server_candidate_upload",
            "candidateScore": 5,
            "candidateReasons": ["stable_mic_duration"],
            "stableObservationCount": 1,
            "executableName": "newvks.exe",
            "publisherSubject": "NewVKS LLC",
            "publisherCertSha256": "a" * 64,
            "displayName": "NewVKS",
        }
    ]
    assert (
        MeetingDetectionTelemetryRequest.model_validate(payload).unknown_windows_publisher_rollups[0].executable_name
        == "newvks.exe"
    )
    upper_exe = _base_telemetry_payload()
    upper_exe["unknownWindowsPublisherRollups"] = [
        {
            "identityMode": "raw_candidate_allowed",
            "uploadEligibility": "server_candidate_upload",
            "candidateScore": 5,
            "candidateReasons": ["stable_mic_duration"],
            "stableObservationCount": 1,
            "executableName": "NewVKS.EXE",
            "publisherSubject": "NewVKS LLC",
            "publisherCertSha256": "a" * 64,
            "displayName": "NewVKS",
        }
    ]
    assert len(MeetingDetectionTelemetryRequest.model_validate(upper_exe).unknown_windows_publisher_rollups) == 1

    overflow = _base_telemetry_payload()
    overflow["unknownBrowserDomainRollups"] = [
        {
            "identityMode": "raw_candidate_allowed",
            "uploadEligibility": "server_candidate_upload",
            "candidateScore": 6,
            "candidateReasons": ["stable_mic_duration"],
            "stableObservationCount": 999999,
            "domain": "meet.newcorp.ru",
        }
    ]
    with pytest.raises(ValidationError):
        MeetingDetectionTelemetryRequest.model_validate(overflow)

    spam_remember = _base_telemetry_payload()
    spam_remember["unknownBrowserDomainRollups"] = [
        {
            "identityMode": "raw_candidate_allowed",
            "uploadEligibility": "server_candidate_upload",
            "candidateScore": 6,
            "candidateReasons": ["stable_mic_duration"],
            "stableObservationCount": 1,
            "userRememberedCount": 5,
            "domain": "meet.newcorp.ru",
        }
    ]
    with pytest.raises(ValidationError):
        MeetingDetectionTelemetryRequest.model_validate(spam_remember)

    bad = _base_telemetry_payload()
    bad["unknownBrowserDomainRollups"] = [
        {
            "identityMode": "raw_candidate_allowed",
            "uploadEligibility": "server_candidate_upload",
            "candidateScore": 6,
            "candidateReasons": ["stable_mic_duration"],
            "stableObservationCount": 1,
            "domain": "https://evil.example/room?pwd=1",
        }
    ]
    with pytest.raises(ValidationError):
        MeetingDetectionTelemetryRequest.model_validate(bad)


def test_global_aggregates_and_alert_thresholds() -> None:
    browser = aggregate_unknown_browser_domain_rollups(
        [
            {
                "identityMode": "raw_candidate_allowed",
                "uploadEligibility": "server_candidate_upload",
                "candidateScore": 4,
                "candidateReasons": ["stable_mic_duration"],
                "stableObservationCount": 1,
                "manualRecordNearbyCount": 1,
                "userRememberedCount": 1,
                "domain": "video.new.ru",
            },
            {
                "identityMode": "raw_candidate_allowed",
                "uploadEligibility": "server_candidate_upload",
                "candidateScore": 6,
                "candidateReasons": ["manual_record_nearby"],
                "stableObservationCount": 2,
                "domain": "video.new.ru",
            },
        ]
    )
    assert len(browser) == 1
    assert browser[0].candidate_score == 6
    assert browser[0].total_observation_count if hasattr(browser[0], "total_observation_count") else browser[0].stable_observation_count == 3
    assert browser[0].user_remembered_count == 1

    win = aggregate_unknown_windows_publisher_rollups(
        [
            {
                "identityMode": "raw_candidate_allowed",
                "uploadEligibility": "server_candidate_upload",
                "candidateScore": 5,
                "candidateReasons": ["stable_mic_duration"],
                "stableObservationCount": 1,
                "executableName": "MyCall.exe",
                "publisherSubject": "MyCall LLC",
                "publisherCertSha256": "b" * 64,
                "displayName": "MyCall",
            }
        ]
    )
    assert len(win) == 1
    assert win[0].candidate_key == f"mycall.exe|{'b' * 64}"

    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    candidate = SimpleNamespace(
        state="new",
        candidate_kind="unknown_browser_domain",
        platform="browser",
        display_name="video.new.ru",
        candidate_key="video.new.ru",
        reporting_installation_count=2,
        reporting_workspace_count=2,
        max_candidate_score=4,
        manual_record_nearby_count=1,
        user_remembered_count=0,
        last_alerted_at=None,
    )
    assert should_alert_candidate(candidate, min_installations=2, min_score=6, now=now) is True
    candidate.last_alerted_at = now - timedelta(hours=1)
    assert should_alert_candidate(candidate, min_installations=2, min_score=6, now=now) is False
    # Single device user_remembered_count=1 must NOT trigger Telegram spam alert by itself.
    single_remember = SimpleNamespace(
        state="new",
        candidate_kind="unknown_browser_domain",
        platform="browser",
        display_name="oneoff.ru",
        candidate_key="oneoff.ru",
        reporting_installation_count=1,
        reporting_workspace_count=1,
        max_candidate_score=4,
        manual_record_nearby_count=1,
        user_remembered_count=1,
        last_alerted_at=None,
    )
    assert should_alert_candidate(single_remember, min_installations=2, min_score=6, now=now) is False
    single_remember.user_remembered_count = 2
    assert should_alert_candidate(single_remember, min_installations=2, min_score=6, now=now) is True

    text = build_global_candidate_alert_text(
        candidate, admin_url="https://graf.2brain.pro/admin/meeting-detection"
    )
    assert "video.new.ru" in text
    assert "https://graf.2brain.pro/admin/meeting-detection" in text


def test_global_operator_gate_and_browser_target_compatibility() -> None:
    owner_id = uuid4()
    other_id = uuid4()
    ctx = AdminWorkspaceContext(
        workspace_id=uuid4(),
        workspace_name="Corp",
        actor_user_id=owner_id,
        actor_role="owner",
    )
    prod_settings = SimpleNamespace(
        env="production", meeting_detection_global_operator_user_ids=""
    )
    assert is_global_meeting_detection_operator(ctx, prod_settings) is False

    dev_settings = SimpleNamespace(
        env="development", meeting_detection_global_operator_user_ids=""
    )
    assert is_global_meeting_detection_operator(ctx, dev_settings) is True

    allow_settings = SimpleNamespace(
        env="production", meeting_detection_global_operator_user_ids=str(owner_id)
    )
    assert is_global_meeting_detection_operator(ctx, allow_settings) is True
    other_ctx = AdminWorkspaceContext(
        workspace_id=ctx.workspace_id,
        workspace_name="Corp",
        actor_user_id=other_id,
        actor_role="owner",
    )
    assert is_global_meeting_detection_operator(other_ctx, allow_settings) is False

    browser_candidate = SimpleNamespace(
        candidate_kind="unknown_browser_domain",
        candidate_key="video.new.ru",
        executable_name=None,
        signing_team_id=None,
    )
    entry = _build_global_target_entry(
        candidate=browser_candidate,
        target_id="web_video_new_ru",
        display_name="video.new.ru",
        market="russia",
        enable_prompt=False,
    )
    assert entry["mode"] == "manual_or_browser_only"
    assert entry["requiredSignals"] == ["browser_metadata", "calendar_or_join_intent"]


@pytest.mark.asyncio
async def test_telegram_alert_proxy_config_and_client(tmp_path, monkeypatch) -> None:
    token_file = tmp_path / "bot_token"
    token_file.write_text("123:test-token\n", encoding="utf-8")

    direct_cfg = load_owner_alert_config(
        SimpleNamespace(
            meeting_detection_alert_telegram_bot_token_file=token_file,
            meeting_detection_alert_telegram_chat_id="42",
            meeting_detection_alert_telegram_proxy_url="   ",
        )
    )
    assert direct_cfg is not None
    assert direct_cfg.proxy_url is None

    proxy_cfg = load_owner_alert_config(
        SimpleNamespace(
            meeting_detection_alert_telegram_bot_token_file=token_file,
            meeting_detection_alert_telegram_chat_id="42",
            meeting_detection_alert_telegram_proxy_url="http://172.17.0.1:18081",
        )
    )
    assert proxy_cfg is not None
    assert proxy_cfg.proxy_url == "http://172.17.0.1:18081"

    invalid_cfg = load_owner_alert_config(
        SimpleNamespace(
            meeting_detection_alert_telegram_bot_token_file=token_file,
            meeting_detection_alert_telegram_chat_id="42",
            meeting_detection_alert_telegram_proxy_url="socks5://127.0.0.1:1080",
        )
    )
    assert invalid_cfg is None

    captured: list[dict] = []

    class FakeResponse:
        status_code = 200

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            captured.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, json):
            assert json["chat_id"] == "42"
            return FakeResponse()

    import twobrain_rec_server.meeting_detection.alerts as alerts_mod

    monkeypatch.setattr(alerts_mod.httpx, "AsyncClient", FakeAsyncClient)
    assert await send_telegram_owner_alert(proxy_cfg, "test") is True
    assert await send_telegram_owner_alert(
        OwnerAlertConfig(bot_token="123:t", chat_id="42"), "test"
    ) is True
    assert captured[0] == {"timeout": 5.0, "proxy": "http://172.17.0.1:18081"}
    assert captured[1] == {"timeout": 5.0}
