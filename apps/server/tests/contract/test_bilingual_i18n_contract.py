"""End-to-end contract tests for GRAF bilingual (ru-RU / en-US) & 21-language support."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from starlette.requests import Request

from twobrain_rec_server.api.schemas import (
    ArtifactDeletionState,
    ArtifactEgressState,
    ContentExportCapabilityResponse,
    ContentExportReadiness,
    DeletionArtifactState,
    DeletionControlScope,
    DeletionState,
    DeletionVerificationReport,
    MeetingFilterState,
    MeetingListResponse,
    PlaybackPreparationState,
    SharePanelState,
)
from twobrain_rec_server.cabinet import rendering, view_models
from twobrain_rec_server.cabinet.auth_rendering import (
    render_email_code_page,
    render_login_page,
    render_signup_page,
)
from twobrain_rec_server.cabinet.deletion_rendering import (
    render_deletion_index,
    render_deletion_report_page,
)
from twobrain_rec_server.cabinet.exports import (
    CanonicalExportTurn,
    ExportSelection,
    ExportSnapshot,
    RawExportSegment,
    SummaryExportItem,
    SummaryExportRevision,
    render_content_export,
)
from twobrain_rec_server.cabinet.rendering_shared import _ui_text
from twobrain_rec_server.domain.languages import (
    MEDIASCRIBE_SUPPORTED_LANGUAGES,
    TRANSCRIPTION_LANGUAGE_PRESETS,
    normalize_transcription_language,
    protocol_display_lang,
    reset_ui_locale_context,
    resolve_accept_language,
    resolve_summary_output_language,
    set_ui_locale_context,
    summary_language_label,
    transcription_language_label,
)
from twobrain_rec_server.i18n import (
    apply_user_locale_preference,
    resolve_request_locale,
)
from twobrain_rec_server.i18n.cabinet_en import CABINET_EN
from twobrain_rec_server.i18n.js_catalog import JS_I18N

CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")
SCRIPT_JSON_RE = re.compile(
    r'<script[^>]*id="graf-i18n"[^>]*>.*?</script>',
    re.DOTALL | re.IGNORECASE,
)


def _strip_allowed_en_cyrillic(html: str) -> str:
    """Remove only explicit Russian-autonym controls (e.g. 'Русский' toggle/option labels)."""
    cleaned = SCRIPT_JSON_RE.sub("", html)
    # The language switcher button and language <option> intentionally display 'Русский' as an autonym.
    cleaned = cleaned.replace(">Русский<", "><")
    cleaned = cleaned.replace("Русский (ru-RU)", "")
    return cleaned


def _assert_no_cyrillic_in_en(html: str, *, surface: str) -> None:
    cleaned = _strip_allowed_en_cyrillic(html)
    matches = CYRILLIC_RE.findall(cleaned)
    if matches:
        # Locate surrounding snippet for fast diagnosis.
        snippets = [
            cleaned[max(0, m.start() - 40) : min(len(cleaned), m.end() + 40)]
            for m in list(CYRILLIC_RE.finditer(cleaned))[:5]
        ]
        pytest.fail(f"Leaked Cyrillic in en-US render of {surface}: {snippets!r}")


def _make_request(
    *,
    headers: dict[str, str] | None = None,
    cookies: dict[str, str] | None = None,
) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        raw_headers.append((b"cookie", cookie_str.encode("latin-1")))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/meetings",
        "headers": raw_headers,
        "query_string": b"",
    }
    return Request(scope)


def _sample_protocol() -> dict:
    return {
        "title": "Weekly product sync",
        "date_and_time": "2026-12-27 10:00",
        "input_type": "Meeting",
        "meeting_type": "Weekly product sync",
        "participants": ["Alex", "Jordan"],
        "executive_summary": [
            {"text": "Agreed on Q3 bilingual release scope.", "source_refs": []},
        ],
        "objectives": [
            {"text": "Finalize bilingual UI and transcription rollout.", "source_refs": []},
        ],
        "decisions": [
            {"text": "Ship bilingual UI and GigaAM-Multilingual-v2.", "source_refs": []},
        ],
        "action_items": [
            {
                "task": "Run final verification suite",
                "owner_text": "Alex",
                "due_date_text": "Friday",
                "source_refs": [],
            },
            {
                "task": "Publish release notes",
                "owner_text": "",
                "due_date_text": "",
                "source_refs": [],
            },
        ],
        "topics": [
            {
                "title": "Transcription languages",
                "context": [{"text": "Users run bilingual calls.", "source_refs": []}],
                "discussion": [{"text": "Default ru-en covers mixed calls.", "source_refs": []}],
                "proposals": [{"text": "Expose CIS language presets.", "source_refs": []}],
                "outcome": [{"text": "Ship ru-en default with 21 languages.", "source_refs": []}],
            }
        ],
        "open_questions": [{"text": "Add Kazakh preset?", "source_refs": []}],
        "next_steps": [{"text": "Verify GPU memory budget.", "source_refs": []}],
        "notes": [{"text": "Follow up next Tuesday.", "source_refs": []}],
    }


def _sample_review() -> object:
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    meeting_id = uuid4()
    ws_id = uuid4()
    user_id = uuid4()
    rev_id = uuid4()
    result_id = uuid4()
    meeting = SimpleNamespace(
        id=meeting_id,
        workspace_id=ws_id,
        created_by_user_id=user_id,
        title="Weekly Product Sync",
        title_source="user_confirmed",
        title_updated_at=now,
        local_recording_id="rec-en-1",
        started_at=now,
        ended_at=now + timedelta(minutes=25),
        created_at=now,
        updated_at=now,
        duration_seconds=1500,
        status="ready",
        processing_status="processed",
        deletion_state="none",
        deleted_at=None,
        deletion_epoch=0,
        recording_display_timezone_offset_minutes=0,
    )
    media_revision = SimpleNamespace(
        id=rev_id,
        local_media_revision_id="rev-1",
        source_kind="initial_mixed_recording",
    )
    result = SimpleNamespace(
        id=result_id,
        workspace_id=ws_id,
        meeting_id=meeting_id,
        media_revision_id=rev_id,
        processing_workflow_id=uuid4(),
        status="imported",
        language="en",
        transcript_status="available",
        diarization_status="available",
        summary_status="available",
        segment_count=2,
        diarization_segment_count=2,
        failure_reason=None,
    )
    t_seg1 = SimpleNamespace(
        id=uuid4(),
        workspace_id=ws_id,
        meeting_id=meeting_id,
        processing_result_id=result_id,
        sequence=1,
        start_seconds=Decimal("0.0"),
        end_seconds=Decimal("10.0"),
        source_role="mic",
        source_role_original="mic",
        text="Welcome everyone to the bilingual sync.",
    )
    t_seg2 = SimpleNamespace(
        id=uuid4(),
        workspace_id=ws_id,
        meeting_id=meeting_id,
        processing_result_id=result_id,
        sequence=2,
        start_seconds=Decimal("10.5"),
        end_seconds=Decimal("22.0"),
        source_role="incoming",
        source_role_original="incoming",
        text="Thanks, let's review the release plan.",
    )
    d_seg1 = SimpleNamespace(
        id=uuid4(),
        workspace_id=ws_id,
        meeting_id=meeting_id,
        processing_result_id=result_id,
        sequence=1,
        start_seconds=Decimal("0.0"),
        end_seconds=Decimal("10.0"),
        source_role="mic",
        speaker_label="SPEAKER_00",
        text="Welcome everyone to the bilingual sync.",
    )
    d_seg2 = SimpleNamespace(
        id=uuid4(),
        workspace_id=ws_id,
        meeting_id=meeting_id,
        processing_result_id=result_id,
        sequence=2,
        start_seconds=Decimal("10.5"),
        end_seconds=Decimal("22.0"),
        source_role="incoming",
        speaker_label="SPEAKER_01",
        text="Thanks, let's review the release plan.",
    )
    outcome_set = SimpleNamespace(
        id=uuid4(),
        media_revision_id=rev_id,
        status="available",
        lifecycle_state="active",
        template_key="graf-auto-v1",
        template_id=None,
        template_version=1,
        summary_state="available",
        key_points_state="available",
        decisions_state="available",
        action_items_state="available",
        followups_state="not_found",
        risks_state="unavailable",
        questions_state="not_found",
        evidence_state="not_found",
        protocol_json=_sample_protocol(),
        generator_kind="llm",
        generator_version="protocol-about-v2",
        generated_at=now,
        latency_ms=420,
    )
    content_exports = ContentExportCapabilityResponse(
        processing_result_id=result_id,
        outcome_set_id=outcome_set.id,
        transcript=ContentExportReadiness(state="available", reason=None),
        summary=ContentExportReadiness(state="available", reason=None),
        combined=ContentExportReadiness(state="available", reason=None),
        formats={
            "transcript": ["txt", "md", "srt", "vtt", "json", "csv", "xlsx"],
            "summary": ["txt", "md", "json", "csv", "xlsx"],
            "combined": ["txt", "md", "json", "csv", "xlsx"],
        },
        duration_seconds=1500,
    )
    playback = PlaybackPreparationState(
        state="available",
        reason_code="canonical_ready",
        label=view_models.playback_reason_copy("canonical_ready"),
        can_play=True,
    )
    return view_models.build_review_response(
        meeting,
        media_revision=media_revision,
        result=result,
        workflow=None,
        transcript_segments=[t_seg1, t_seg2],
        diarization_segments=[d_seg1, d_seg2],
        dependency=None,
        artifacts=[
            ArtifactEgressState(
                artifact_class="transcript",
                label="Transcript",
                state="available",
                action="download",
                reason="Ready for download",
            )
        ],
        content_exports=content_exports,
        review_playback=playback,
        outcome_set=outcome_set,
        outcome_items=[],
        share=SharePanelState(
            team_visibility="disabled",
            copy_link_state="disabled",
            public_link_state="disabled_by_default",
        ),
        can_rename_speakers=True,
        reprocess_available=True,
    )


# ---------------------------------------------------------------------------
# 1. Domain language logic & 21-language validation
# ---------------------------------------------------------------------------


def test_supported_languages_and_normalization() -> None:
    assert len(MEDIASCRIBE_SUPPORTED_LANGUAGES) == 21
    for code in MEDIASCRIBE_SUPPORTED_LANGUAGES:
        assert normalize_transcription_language(code) == code

    assert normalize_transcription_language(None) is None
    assert normalize_transcription_language("") is None
    assert normalize_transcription_language("auto") == "auto"
    assert normalize_transcription_language("kz") == "kk"
    assert normalize_transcription_language("RU_EN") == "ru-en"
    assert normalize_transcription_language("ru-kz-en-ru") == "ru-kk-en"
    assert normalize_transcription_language("ru-en-kk-uz-be-ky") == "ru-en-kk-uz-be-ky"

    with pytest.raises(ValueError):
        normalize_transcription_language("ru-en-kk-uz-be-ky-de")  # > 6
    with pytest.raises(ValueError):
        normalize_transcription_language("xx-invalid")


def test_accept_language_resolution() -> None:
    assert resolve_accept_language("ru-RU,ru;q=0.9,en-US;q=0.8") == "ru-RU"
    assert resolve_accept_language("en-US,en;q=0.9,ru;q=0.5") == "en-US"
    assert resolve_accept_language("en-GB,en;q=0.9") == "en-US"
    assert resolve_accept_language("kk-KZ,kk;q=0.9") == "en-US"
    assert resolve_accept_language("de-DE;q=0.5,ru;q=0.9") == "ru-RU"
    assert resolve_accept_language("") == "ru-RU"
    assert resolve_accept_language("*") == "ru-RU"
    assert resolve_accept_language(None) == "ru-RU"


def test_summary_output_language_resolution() -> None:
    assert (
        resolve_summary_output_language(
            requested="en", transcript_language="ru", detected_languages={"ru": 0.99}, user_locale="ru-RU"
        )
        == "en"
    )
    assert (
        resolve_summary_output_language(
            requested="ru", transcript_language="en", detected_languages={"en": 0.99}, user_locale="en-US"
        )
        == "ru"
    )
    assert (
        resolve_summary_output_language(
            requested="auto", detected_languages={"en": 0.80, "ru": 0.20}, user_locale="ru-RU"
        )
        == "en"
    )
    assert (
        resolve_summary_output_language(
            requested="auto", detected_languages={"kk": 0.72, "ru": 0.28}, user_locale="ru-RU"
        )
        == "kk"
    )
    # Balanced bilingual (no language >= 0.65) falls back to UI locale when transcript_language is mixed.
    assert (
        resolve_summary_output_language(
            requested="auto",
            transcript_language="mixed",
            detected_languages={"ru": 0.52, "en": 0.48},
            user_locale="en-US",
        )
        == "en"
    )
    assert (
        resolve_summary_output_language(
            requested="auto",
            transcript_language="mixed",
            detected_languages={"ru": 0.52, "en": 0.48},
            user_locale="ru-RU",
        )
        == "ru"
    )


def test_language_labels_respect_active_contextvar() -> None:
    tokens = set_ui_locale_context("en-US", mode="manual")
    try:
        for preset in TRANSCRIPTION_LANGUAGE_PRESETS:
            label = transcription_language_label(preset)
            assert label
            assert not CYRILLIC_RE.search(label), f"Preset {preset!r} leaked Cyrillic: {label!r}"
        assert summary_language_label("auto") == "Auto (match transcript)"
        assert protocol_display_lang(None) == "en"
    finally:
        reset_ui_locale_context(tokens)


# ---------------------------------------------------------------------------
# 2. Request & User Locale Precedence (Web + macOS + Windows)
# ---------------------------------------------------------------------------


def test_locale_precedence_supports_desktop_reload_and_public_switch() -> None:
    # Public page: cookie wins over X-GRAF-Locale & Accept-Language.
    req = _make_request(
        headers={"Accept-Language": "ru-RU", "X-GRAF-Locale": "ru-RU"},
        cookies={"graf_locale": "en-US"},
    )
    locale, mode, _auto = resolve_request_locale(req)
    assert locale == "en-US"
    assert mode == "manual"

    # Authenticated manual user switching from ru-RU to en-US inside desktop WebView
    # whose reload request still carries stale X-GRAF-Locale: ru-RU.
    tokens = set_ui_locale_context("ru-RU", mode="auto")
    try:
        from twobrain_rec_server.i18n import (
            _REQUEST_AUTO_LOCALE,
            _REQUEST_EXPLICIT_HEADER_LOCALE,
        )

        t_auto = _REQUEST_AUTO_LOCALE.set("ru-RU")
        t_hdr = _REQUEST_EXPLICIT_HEADER_LOCALE.set("ru-RU")
        try:
            # Manual user preference MUST win over stale header!
            assert apply_user_locale_preference(locale="en-US", locale_mode="manual") == "en-US"
            # Auto user preference follows desktop header!
            assert apply_user_locale_preference(locale="en-US", locale_mode="auto") == "ru-RU"
        finally:
            _REQUEST_EXPLICIT_HEADER_LOCALE.reset(t_hdr)
            _REQUEST_AUTO_LOCALE.reset(t_auto)
    finally:
        reset_ui_locale_context(tokens)


# ---------------------------------------------------------------------------
# 3. Catalog Integrity (CABINET_EN & JS_I18N)
# ---------------------------------------------------------------------------


def test_cabinet_en_catalog_hygiene() -> None:
    assert CABINET_EN
    # Legacy constant UNKNOWN_SPEAKER_LABEL is pinned by existing RU speaker-turn tests.
    allowed_legacy_yo = {"Спикер не определён"}
    for ru_key, en_val in CABINET_EN.items():
        assert ru_key.strip(), "Empty Russian key in CABINET_EN"
        assert en_val.strip(), f"Empty English value for {ru_key!r}"
        if ru_key not in allowed_legacy_yo:
            assert "ё" not in ru_key and "Ё" not in ru_key, f"Forbidden ё in CABINET_EN key: {ru_key!r}"
        assert not CYRILLIC_RE.search(en_val), f"Cyrillic in CABINET_EN value: {en_val!r}"
        assert set(PLACEHOLDER_RE.findall(ru_key)) == set(
            PLACEHOLDER_RE.findall(en_val)
        ), f"Placeholder mismatch for {ru_key!r} -> {en_val!r}"


def test_js_i18n_catalog_parity_and_hygiene() -> None:
    ru_map = JS_I18N["ru"]
    en_map = JS_I18N["en"]
    assert set(ru_map.keys()) == set(en_map.keys()), "RU and EN JS_I18N key sets diverged"
    for key in ru_map:
        ru_val = ru_map[key]
        en_val = en_map[key]
        assert isinstance(ru_val, str) and ru_val.strip(), f"Empty RU JS key {key!r}"
        assert isinstance(en_val, str) and en_val.strip(), f"Empty EN JS key {key!r}"
        assert "ё" not in ru_val and "Ё" not in ru_val, f"Forbidden ё in JS RU key {key!r}: {ru_val!r}"
        assert not CYRILLIC_RE.search(en_val), f"Cyrillic in JS EN key {key!r}: {en_val!r}"
        assert set(PLACEHOLDER_RE.findall(ru_val)) == set(
            PLACEHOLDER_RE.findall(en_val)
        ), f"Placeholder mismatch in JS key {key!r}: {ru_val!r} vs {en_val!r}"


# ---------------------------------------------------------------------------
# 4. Zero-Cyrillic Full Page Rendering Under en-US + Desktop Bridge Invariance
# ---------------------------------------------------------------------------


def test_all_cabinet_pages_render_clean_english_without_cyrillic() -> None:
    tokens = set_ui_locale_context("en-US", mode="manual")
    try:
        review = _sample_review()
        profile = view_models.AccountProfileView(
            display_name="Alex Mercer",
            primary_email="alex@example.com",
            locale="en-US",
            locale_mode="manual",
            timezone="UTC",
            transcription_language="ru-en",
            summary_output_language="auto",
        )
        list_resp = MeetingListResponse(
            items=[review.meeting],
            filters=MeetingFilterState(sort="started_desc"),
            generated_at=datetime(2026, 12, 27, 10, 30, tzinfo=UTC),
        )
        empty_list_resp = MeetingListResponse(
            items=[],
            filters=MeetingFilterState(sort="started_desc"),
            generated_at=datetime(2026, 12, 27, 10, 30, tzinfo=UTC),
        )
        cal_surface = view_models.calendar_settings_surface(
            provider_payloads=[
                {"provider_family": "google_calendar", "runtime_available": True},
                {"provider_family": "caldav_yandex", "runtime_available": True},
            ],
            sources=[],
            notice_codes=["connect_success", "sync_completed"],
        )
        account_surface = view_models.AccountSettingsSurface(profile=profile)

        pages: dict[str, str] = {
            "meeting_list": rendering.render_meeting_list_page(
                list_resp,
                embedded=False,
                calendar_surface=cal_surface,
                csrf_token="csrf-tok",
                profile=profile,
                upload_limits=rendering.ManualUploadLimits(max_bytes=500_000_000, max_duration_seconds=7200),
            ),
            "meeting_list_empty_embedded": rendering.render_meeting_list_page(
                empty_list_resp,
                embedded=True,
                calendar_surface=cal_surface,
                csrf_token="csrf-tok",
                profile=profile,
            ),
            "meeting_detail": rendering.render_meeting_detail_page(
                review,
                embedded=False,
                csrf_token="csrf-tok",
                profile=profile,
            ),
            "meeting_unavailable": rendering.render_meeting_unavailable_page(
                embedded=False, csrf_token="csrf-tok", profile=profile
            ),
            "shared_with_me_empty": rendering.render_shared_with_me_page(
                (), embedded=False, csrf_token="csrf-tok", profile=profile
            ),
            "settings_account": rendering.render_settings_page(
                category="account",
                embedded=False,
                csrf_token="csrf-tok",
                profile=profile,
                account_surface=account_surface,
                preferences_result="saved",
            ),
            "settings_recording_embedded": rendering.render_settings_page(
                category="recording",
                embedded=True,
                csrf_token="csrf-tok",
                profile=profile,
            ),
            "settings_notifications_embedded": rendering.render_settings_page(
                category="notifications",
                embedded=True,
                csrf_token="csrf-tok",
                profile=profile,
                notification_result="saved",
            ),
            "settings_summaries": rendering.render_settings_page(
                category="summaries",
                embedded=False,
                csrf_token="csrf-tok",
                profile=profile,
            ),
            "settings_workspace": rendering.render_settings_page(
                category="workspace",
                embedded=False,
                csrf_token="csrf-tok",
                profile=profile,
            ),
            "settings_calendar": rendering.render_calendar_settings_page(
                cal_surface, embedded=False, csrf_token="csrf-tok", profile=profile
            ),
            "share_invitation_accept": rendering.render_share_invitation_accept_page(
                share_token="tok-1",
                workspace_id=str(uuid4()),
                csrf_token="csrf-tok",
                meeting_title="Weekly Product Sync",
                meeting_occurred_at=datetime(2026, 12, 27, 10, 0, tzinfo=UTC),
                meeting_duration_seconds=1500,
                invitation_expires_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
                authenticated=True,
            ),
            "share_invitation_unavailable": rendering.render_share_invitation_unavailable_page(),
            "shared_meeting_summary": rendering.render_shared_meeting_summary_page(
                meeting_title="Weekly Product Sync",
                occurred_at=datetime(2026, 12, 27, 10, 0, tzinfo=UTC),
                duration_seconds=1500,
                summary_sections=[],
                protocol=_sample_protocol(),
                authenticated=False,
            ),
            "shared_summary_unavailable": rendering.render_shared_summary_unavailable_page(
                temporary=False
            ),
            "summary_sharing_form": rendering.render_summary_sharing_form(
                meeting_id=uuid4(),
                csrf_token="csrf-tok",
                template_key="graf-auto-v1",
            ),
            "public_meeting_reader": rendering.render_public_meeting_reader(
                projection={
                    "meeting_label": "Weekly Product Sync",
                    "occurred_at": datetime(2026, 12, 27, 10, 0, tzinfo=UTC),
                    "duration_seconds": 1500,
                    "summary_sections": [],
                    "protocol": _sample_protocol(),
                    "transcript": [
                        {
                            "start_ms": 0,
                            "end_ms": 5000,
                            "time": "00:00",
                            "speaker": "Speaker 1",
                            "speaker_key": "spk1",
                            "text": "Hello team.",
                        }
                    ],
                    "speakers": [
                        {
                            "speaker_key": "spk1",
                            "label": "Speaker 1",
                            "talk_time_percent": 100,
                            "confirmed": True,
                        }
                    ],
                    "playback_available": True,
                },
                playback_url="/api/v1/public-playback",
                continue_url="/login?next=%2Fmeetings",
                native_url="graf://meetings/1",
                authenticated=False,
            ),
            "deletion_report": render_deletion_report_page(
                "Weekly Product Sync",
                DeletionVerificationReport(
                    meeting_id=uuid4(),
                    request_id=uuid4(),
                    overall_state=DeletionState.ACTIVE_PURGE_COMPLETE,
                    bounded_copy="Delete this meeting everywhere GRAF controls.",
                    artifact_states=[
                        ArtifactDeletionState(
                            artifact_class="audio",
                            label="Server audio",
                            control_scope=DeletionControlScope.CONTROLLED,
                            state=DeletionArtifactState.PURGED,
                        )
                    ],
                    backup=ArtifactDeletionState(
                        artifact_class="backup",
                        label="Database backup",
                        control_scope=DeletionControlScope.BACKUP,
                        state=DeletionArtifactState.PENDING_EXPIRY,
                    ),
                    dependencies=[],
                    post_egress_limits=[],
                    local_purge=[],
                    activity=[],
                ),
                embedded=False,
                profile=profile,
                csrf_token="csrf-tok",
            ),
            "deletion_index": render_deletion_index(
                [], page=1, has_more=False, embedded=False, profile=profile, csrf_token="csrf-tok"
            ),
            "auth_login": render_login_page(workspace_id=uuid4(), providers=[]),
            "auth_signup": render_signup_page(workspace_id=uuid4(), providers=[]),
            "auth_email_code": render_email_code_page(
                email="alex@example.com",
                state_nonce="nonce-1",
                next_path="/meetings",
                code_ttl_seconds=600,
            ),
        }

        for name, html in pages.items():
            _assert_no_cyrillic_in_en(html, surface=name)
            assert '<html lang="en">' in html, f"{name}: wrong <html lang>"
            assert '<meta name="graf-locale" content="en-US">' in html, f"{name}: missing graf-locale meta"
            assert '<meta name="graf-locale-mode" content="manual">' in html, f"{name}: missing graf-locale-mode meta"
            assert "i18n-en.js" in html, f"{name}: missing external i18n-en.js script"

        # Desktop bridge URL invariance check in embedded navigation!
        embedded_html = pages["settings_recording_embedded"]
        assert 'href="/desktop/settings/recording"' in embedded_html
        assert 'href="/desktop/settings/notifications"' in embedded_html
        assert "/en/desktop/" not in embedded_html
        assert "/desktop/settings/recording?" not in embedded_html
        assert "/desktop/settings/notifications?" not in embedded_html

        # Deletion truth copy check!
        assert _ui_text("Delete this meeting everywhere GRAF controls.") == "Delete this meeting everywhere GRAF controls."
    finally:
        reset_ui_locale_context(tokens)


def test_all_seven_export_formats_render_clean_english() -> None:
    import io

    import openpyxl

    tokens = set_ui_locale_context("en-US", mode="manual")
    try:
        meeting_id = uuid4()
        result_id = uuid4()
        outcome_set_id = uuid4()
        raw_segments = (
            RawExportSegment(
                segment_id=str(uuid4()),
                sequence=1,
                start_ms=0,
                end_ms=10000,
                text="Welcome everyone to the bilingual sync.",
                source_role="mic",
                source_role_original="mic",
                speaker_key="spk1",
                speaker_label="Alex",
                attribution_state="assigned",
                timing_state="valid",
                omission_reason=None,
            ),
        )
        canonical_turns = (
            CanonicalExportTurn(
                turn_id="turn-1",
                sequence=1,
                start_ms=0,
                end_ms=10000,
                text="Welcome everyone to the bilingual sync.",
                speaker_key="spk1",
                speaker_label="Alex",
                attribution_state="assigned",
                source_role="mic",
                source_segment_ids=(raw_segments[0].segment_id,),
                overlap=False,
            ),
        )
        summary = SummaryExportRevision(
            outcome_set_id=str(outcome_set_id),
            processing_result_id=str(result_id),
            revision_token="rev-1",
            status="available",
            category_states={
                "summary": "available",
                "key_points": "available",
                "decisions": "available",
                "action_items": "available",
                "followups": "not_found",
                "risks": "unavailable",
                "questions": "not_found",
                "evidence": "not_found",
            },
            source_kind="canonical",
            generator_kind="llm",
            generator_version="protocol-about-v2",
            content_hash="abc123",
            items=(
                SummaryExportItem(
                    category="action_items",
                    sequence=1,
                    state="available",
                    text="Run final verification suite",
                    owner="Alex",
                    due_date="Friday",
                    truth_label="Observed in transcript",
                    source_references=(),
                    evidence_turn_ids=("turn-1",),
                    unresolved_references=(),
                ),
            ),
            protocol=_sample_protocol(),
            output_language="en",
        )
        for scope, formats in (
            ("summary", ("txt", "md", "json", "csv", "xlsx")),
            ("transcript", ("txt", "md", "srt", "vtt", "json", "csv", "xlsx")),
            ("combined", ("txt", "md", "json", "csv", "xlsx")),
        ):
            for fmt in formats:
                selection = ExportSelection(
                    content_scope=scope,
                    format=fmt,
                    processing_result_id=result_id,
                    outcome_set_id=outcome_set_id if scope in {"summary", "combined"} else None,
                    include_speaker_labels=True,
                    include_timestamps=True,
                )
                snapshot = ExportSnapshot(
                    selection=selection,
                    meeting_id=str(meeting_id),
                    meeting_title="Weekly Product Sync",
                    language="en",
                    duration_seconds=1500,
                    processing_result_id=str(result_id),
                    processing_result_version=1,
                    media_revision_id=str(uuid4()),
                    raw_segments=raw_segments,
                    canonical_turns=canonical_turns,
                    summary=summary if scope in {"summary", "combined"} else None,
                    meeting_url="https://graf.example/meetings/1",
                    locale="en-US",
                )
                exported = render_content_export(snapshot)
                assert exported.body, f"Empty export for {scope}/{fmt}"
                if fmt == "xlsx":
                    wb = openpyxl.load_workbook(io.BytesIO(exported.body), data_only=True)
                    for sheet_name in wb.sheetnames:
                        assert not CYRILLIC_RE.search(sheet_name), (
                            f"Leaked Cyrillic in {scope}/xlsx sheet name: {sheet_name!r}"
                        )
                        ws = wb[sheet_name]
                        for row in ws.iter_rows(values_only=True):
                            for cell in row:
                                if isinstance(cell, str):
                                    assert not CYRILLIC_RE.search(cell), (
                                        f"Leaked Cyrillic in {scope}/xlsx cell ({sheet_name}): {cell!r}"
                                    )
                else:
                    text = exported.body.decode("utf-8")
                    assert not CYRILLIC_RE.search(text), f"Leaked Cyrillic in {scope}/{fmt} export: {text[:300]!r}"
                    if fmt == "json":
                        parsed = json.loads(text)
                        assert parsed
    finally:
        reset_ui_locale_context(tokens)
