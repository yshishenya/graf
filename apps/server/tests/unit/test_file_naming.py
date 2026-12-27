from __future__ import annotations

import unicodedata
from datetime import UTC, datetime
from uuid import UUID

import pytest

from twobrain_rec_server.billing.storage import (
    CANONICAL_PLAYBACK_PROFILE,
    is_canonical_playback_object_key,
    is_chargeable_playback_artifact,
)
from twobrain_rec_server.storage.file_naming import (
    DEFAULT_FILE_CONTEXT,
    ascii_fallback_filename,
    build_canonical_file_stem,
    build_content_disposition,
    resolved_playback_download_filename,
    sanitize_file_stem,
    sanitize_file_stem_component,
)
from twobrain_rec_server.storage.object_keys import build_playback_attempt_object_key


def test_file_stem_preserves_cyrillic_and_kyrgyz_nfc_characters() -> None:
    started = datetime(2026, 12, 21, 14, 30, tzinfo=UTC)
    # Mix NFD decomposed Russian + Kyrgyz letters to verify canonical NFC output.
    raw_kyrgyz_nfd = unicodedata.normalize("NFD", "Жылдык жыйын ң ө ү айыл")

    stem = build_canonical_file_stem(
        started_at=started,
        timezone_offset_minutes=300,  # +05:00 local time
        context_label=raw_kyrgyz_nfd,
        unique_seed="dir-1|sess-1",
    )

    assert unicodedata.is_normalized("NFC", stem)
    assert stem.startswith("2026-12-21_19-30_Жылдык_жыйын_ң_ө_ү_айыл_")
    assert len(stem.encode("utf-8")) <= 140
    assert stem == sanitize_file_stem(stem)


def test_file_stem_blocks_traversal_bidi_reserved_and_unsafe_metadata() -> None:
    assert sanitize_file_stem("../secret") is None
    assert sanitize_file_stem("foo\\bar") is None
    assert sanitize_file_stem("CON") is None
    assert sanitize_file_stem("https://secret.example/token=abc") is None
    assert sanitize_file_stem_component("Meeting \u202eexe") == "Meeting_exe"
    assert sanitize_file_stem_component("NUL") == DEFAULT_FILE_CONTEXT
    assert sanitize_file_stem_component("user@example.com") == DEFAULT_FILE_CONTEXT


def test_content_disposition_uses_rfc5987_for_unicode_and_keeps_ascii_clean() -> None:
    ascii_header = build_content_disposition("inline", "meeting-review.m4a")
    assert ascii_header == 'inline; filename="meeting-review.m4a"'

    unicode_header = build_content_disposition(
        "attachment",
        "2026-12-21_19-30_Жылдык_жыйын_ң_ө_ү_abcdef.m4a",
    )
    unicode_header.encode("latin-1")  # Must never fail Starlette latin-1 header encoding.
    assert 'filename="2026-12-21_19-30_Zhyldyk_zhyiyn_n_o_u_abcdef.m4a"' in unicode_header
    assert "filename*=UTF-8''" in unicode_header


def test_playback_object_key_and_billing_support_named_m4a_and_reject_tmp() -> None:
    scope = {
        "organization_id": UUID("10000000-0000-0000-0000-000000000001"),
        "workspace_id": UUID("20000000-0000-0000-0000-000000000001"),
        "meeting_id": UUID("30000000-0000-0000-0000-000000000001"),
        "media_revision_id": UUID("40000000-0000-0000-0000-000000000001"),
        "attempt_id": UUID("50000000-0000-0000-0000-000000000001"),
    }
    named_key = build_playback_attempt_object_key(
        **scope, file_stem="2026-12-21_19-30_Созвон_ңөү_a1b2c3"
    )
    legacy_key = build_playback_attempt_object_key(**scope)

    assert named_key.endswith("/2026-12-21_19-30_Созвон_ңөү_a1b2c3.m4a")
    assert legacy_key.endswith("/meeting-review.m4a")
    assert is_canonical_playback_object_key(named_key)
    assert is_canonical_playback_object_key(legacy_key)
    assert not is_canonical_playback_object_key(f"{named_key}.tmp")
    assert not is_canonical_playback_object_key("org/ws/meetings/m/.hidden.m4a")
    assert is_chargeable_playback_artifact(
        track_role="playback",
        status="stored",
        normalization_profile_version=CANONICAL_PLAYBACK_PROFILE,
        storage_object_key=named_key,
    )
    assert (
        resolved_playback_download_filename(
            canonical_file_stem=None, storage_object_key=named_key
        )
        == "2026-12-21_19-30_Созвон_ңөү_a1b2c3.m4a"
    )


def test_create_meeting_accepts_cyrillic_file_stem_and_serves_rfc5987_download(client) -> None:
    from hashlib import sha256

    from tests.contract.test_ingest_openapi_contract import auth_headers
    from tests.fixtures.artifacts import track_descriptor
    from tests.fixtures.cabinet_access import add_retained_playback_m4a, set_artifact_policy
    from tests.fixtures.processing import deterministic_canonical_wav_bytes

    stem = "2026-12-21_19-30_Жылдык_жыйын_ңөү_c87864"
    response = client.post(
        "/api/v1/meetings",
        headers=auth_headers(),
        json={
            "local_recording_id": "unicode-naming-001",
            "title": "Жылдык жыйын",
            "title_source": "user_confirmed",
            "file_stem": stem,
            "duration_seconds": 120,
        },
    )
    assert response.status_code == 200
    meeting_id = response.json()["meeting_id"]
    session = client.post(
        f"/api/v1/meetings/{meeting_id}/upload-sessions",
        headers=auth_headers(),
        json={"expected_tracks": ["manifest", "media", "playback"]},
    ).json()
    artifacts = {
        "manifest": b"{}",
        "media": deterministic_canonical_wav_bytes(),
        "playback": b"\x00\x00\x00\x18ftypM4A kyrgyz",
    }
    tracks: list[dict[str, object]] = []
    for role in ("manifest", "media", "playback"):
        data = artifacts[role]
        upload = client.put(
            f"/api/v1/upload-sessions/{session['session_id']}/tracks/{role}/parts/0",
            headers=auth_headers()
            | {"X-Byte-Offset": "0", "X-Content-SHA256": sha256(data).hexdigest()},
            content=data,
        )
        assert upload.status_code == 200
        tracks.append(track_descriptor(role, data=data, duration_seconds=120))
    finalize = client.post(
        f"/api/v1/upload-sessions/{session['session_id']}/finalize",
        headers=auth_headers(),
        json={"manifest_sha256": tracks[0]["sha256"], "tracks": tracks, "archive_audio": True},
    )
    assert finalize.status_code == 200

    set_artifact_policy(client, UUID(meeting_id), audio_download="allowed")
    add_retained_playback_m4a(
        client,
        UUID(meeting_id),
        b"\x00\x00\x00\x18ftypM4A kyrgyz",
    )

    download = client.get(
        f"/api/v1/cabinet/meetings/{meeting_id}/downloads/audio",
        headers=auth_headers(),
    )
    assert download.status_code == 200
    header = download.headers["content-disposition"]
    assert ascii_fallback_filename(f"{stem}.m4a") in header
    assert "filename*=UTF-8''" in header

    playback = client.get(
        f"/api/v1/cabinet/meetings/{meeting_id}/playback",
        headers=auth_headers(),
    )
    assert playback.status_code == 200
    assert "filename*=UTF-8''" in playback.headers["content-disposition"]
    assert ascii_fallback_filename(f"{stem}.m4a") in playback.headers["content-disposition"]


def test_file_naming_strips_leading_combining_marks_and_blocks_dotdot_disposition() -> None:
    assert sanitize_file_stem_component("\u0301") == "Запись"
    assert sanitize_file_stem_component("\u0301\u0308Встреча") == "Встреча"
    assert sanitize_file_stem("\u0301\u0308abc") == "abc"
    disposition = build_content_disposition("attachment", "foo..bar.m4a")
    assert "filename*=UTF-8''" in disposition
    assert ".." not in disposition.split(";")[1]


@pytest.mark.parametrize("bad_stem", ["../etc/passwd", "https://evil.example/a", "foo\\bar"])
def test_create_meeting_rejects_unsafe_file_stem(client, bad_stem: str) -> None:
    from tests.contract.test_ingest_openapi_contract import auth_headers

    response = client.post(
        "/api/v1/meetings",
        headers=auth_headers(),
        json={
            "local_recording_id": f"bad-stem-{hash(bad_stem)}",
            "title": "Safe title",
            "file_stem": bad_stem,
            "duration_seconds": 60,
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == "unsafe_file_stem"
