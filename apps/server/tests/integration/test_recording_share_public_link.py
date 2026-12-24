import asyncio
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

import twobrain_rec_server.cabinet.web_routes.browser as browser_routes
from tests.contract.test_ingest_openapi_contract import auth_headers
from tests.fakes.auth_contexts import DEVICE_ID, ORG_ID, USER_ID, WORKSPACE_ID
from tests.fixtures.cabinet import SAFE_TRANSCRIPT_TEXT, create_ready_meeting
from tests.fixtures.cabinet_access import (
    SHARED_USER_ID,
    add_retained_playback_m4a,
    add_workspace_user,
    auth_headers_for,
    grant_meeting_to_user,
    set_artifact_policy,
    set_meeting_visibility,
)
from twobrain_rec_server.auth.dependencies import AUTH_SESSION_COOKIE_NAME
from twobrain_rec_server.cabinet import egress as egress_module
from twobrain_rec_server.cabinet.access import (
    create_share_invitation,
    open_invitation_delivery,
    revoke_share_grant,
    revoke_share_invitation,
)
from twobrain_rec_server.db.models import (
    ExternalIdentity,
    Meeting,
    MeetingOutcomeItem,
    MeetingOutcomeSet,
    MeetingShareGrant,
    MeetingShareInvitation,
    MeetingSummarySlot,
    ProcessingResult,
    PublishedMeetingSummary,
    RecordingCalendarContextLink,
    RegisteredDevice,
    TranscriptSegment,
    UserIdentity,
    Workspace,
    WorkspaceMembership,
)


def _independent_invitation_login(client, *, recipient_email, raw_token):
    """Sign in through the real email-code boundary and follow the invitation."""
    from tests.integration.test_web_owner_session_context import _bind_email_auth_attempt_cookie
    preview = client.get(f"/share-invitations/{raw_token}?workspace_id={WORKSPACE_ID}", headers={"Accept": "text/html"})
    state = re.search(r"state(?:=|%3D)([A-Za-z0-9_-]+)", preview.text)
    assert state is not None
    next_path = f"/share-invitations/continue?workspace_id={WORKSPACE_ID}&state={state.group(1)}"
    before = client.post("/share-invitations/continue/magic", params={"workspace_id": str(WORKSPACE_ID)},
        data={"state": state.group(1), "magic_csrf": "x" * 32}, follow_redirects=False)
    assert before.status_code in (401, 303)
    assert not before.cookies.get(AUTH_SESSION_COOKIE_NAME)
    start = client.post("/login/email/start", data={"email": recipient_email, "next": next_path})
    email_state = re.search(r'name="state" value="([^"]+)"', start.text)
    code = re.search(r"Код для локальной проверки: <strong>(\d{6})</strong>", start.text)
    assert email_state is not None and code is not None, start.text
    _bind_email_auth_attempt_cookie(client, start, state_nonce=email_state.group(1))
    wrong = client.post("/login/email/verify", data={"email": recipient_email, "code": "999999" if code.group(1) != "999999" else "000000", "state": email_state.group(1), "next": next_path}, follow_redirects=False)
    assert not wrong.cookies.get(AUTH_SESSION_COOKIE_NAME)
    verified = client.post("/login/email/verify", data={"email": recipient_email, "code": code.group(1), "state": email_state.group(1), "next": next_path}, follow_redirects=False)
    assert verified.status_code == 303, verified.text
    token = verified.cookies.get(AUTH_SESSION_COOKIE_NAME)
    assert token
    client.cookies.set(AUTH_SESSION_COOKIE_NAME, token)
    # Signing in claimed the invitation, so the continuation opens the meeting.
    return client.get(next_path, headers={"Accept": "text/html"}, follow_redirects=False)

def test_summary_only_user_cannot_open_full_meeting_routes(client) -> None:
    ready_id = create_ready_meeting(client)
    add_workspace_user(client)

    share = client.post(
        f"/api/v1/cabinet/meetings/{ready_id}/shares",
        headers=auth_headers(),
        json={
            "audience_type": "user",
            "audience_id": str(SHARED_USER_ID),
            "content_scope": "summary_only",
            "can_download": False,
            "can_export": False,
        },
    )

    assert share.status_code == 201
    html_summary = client.get(
        share.json()["share_url"],
        headers={**auth_headers_for(), "Accept": "text/html"},
    )
    assert html_summary.status_code == 200
    assert html_summary.headers["cache-control"] == "private, no-store"
    assert "Итоги встречи" in html_summary.text
    assert "audio" not in html_summary.text.lower()
    set_artifact_policy(client, ready_id, summary_download="allowed")
    assert (
        client.get(
            f"/api/v1/cabinet/meetings/{ready_id}", headers=auth_headers_for()
        ).status_code
        == 404
    )
    summary = client.get(
        f"/api/v1/cabinet/meetings/{ready_id}/shared-summary",
        headers=auth_headers_for(),
    )
    assert summary.status_code == 200
    assert set(summary.json()) == {
        "meeting_label",
        "occurred_at",
        "duration_seconds",
        "summary_sections",
        "protocol",
    }
    access = client.get(
        f"/api/v1/cabinet/meetings/{ready_id}/access",
        headers=auth_headers_for(),
    )
    assert access.status_code == 200
    scoped_access = access.json()["access"]
    assert scoped_access["state"] == "shared"
    assert scoped_access["content_scope"] == "summary_only"
    assert scoped_access["can_view"] is True
    assert scoped_access["can_view_full_meeting"] is False
    assert scoped_access["can_share"] is False
    assert scoped_access["can_download"] is False
    assert scoped_access["can_export"] is False
    assert (
        client.get(
            f"/api/v1/cabinet/meetings/{ready_id}/activity",
            headers=auth_headers_for(),
        ).status_code
        == 404
    )
    browser = client.get(
        f"/meetings/{ready_id}",
        headers=auth_headers_for(),
        follow_redirects=False,
    )
    assert browser.status_code == 200
    assert browser.headers["content-type"].startswith("text/html")
    assert browser.headers["cache-control"] == "private, no-store"
    assert "Итоги встречи" in browser.text
    embedded = client.get(
        f"/desktop/meetings/{ready_id}",
        headers=auth_headers_for(),
        follow_redirects=False,
    )
    assert embedded.status_code == 302
    assert embedded.headers["location"].startswith(
        f"/shared-meetings/{ready_id}?workspace_id="
    )


def test_summary_only_share_never_discloses_an_unaccepted_candidate(client) -> None:
    ready_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, ready_id))

    async def seed_candidate() -> None:
        async with client.app_state["sessionmaker"]() as db:
            meeting = await db.get(Meeting, ready_id)
            result = await db.scalar(
                select(ProcessingResult).where(ProcessingResult.meeting_id == ready_id)
            )
            assert meeting is not None and result is not None
            from tests.unit.test_meeting_protocol import protocol_fixture

            published = await db.get(MeetingOutcomeSet, meeting.current_outcome_set_id)
            published.protocol_json = protocol_fixture()
            published.protocol_json["title"] = "Полный опубликованный протокол"
            published.generator_version = "meeting-protocol-v1-about-v1"
            candidate = MeetingOutcomeSet(
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
                media_revision_id=result.media_revision_id,
                processing_result_id=result.id,
                candidate_id=uuid4(),
                status="available",
                summary_state="available",
                key_points_state="not_found",
                decisions_state="not_found",
                action_items_state="not_found",
                followups_state="not_found",
                risks_state="not_found",
                questions_state="not_found",
                evidence_state="not_found",
                source_kind="litellm",
                generator_kind="litellm",
                generator_version="fixture-private-candidate-v1",
                protocol_json={"title": "Непринятый приватный протокол"},
                lifecycle_state="active",
                revision_state="candidate",
                generated_at=datetime.now(UTC),
            )
            db.add(candidate)
            await db.flush()
            db.add(
                MeetingOutcomeItem(
                    workspace_id=meeting.workspace_id,
                    meeting_id=meeting.id,
                    outcome_set_id=candidate.id,
                    category="summary",
                    sequence=0,
                    state="available",
                    text="Непринятый приватный вариант.",
                    truth_label="supported",
                    source_refs_json=[],
                )
            )
            await db.commit()

    asyncio.run(seed_candidate())
    listing = client.get("/api/v1/cabinet/meetings", headers=auth_headers())
    assert listing.status_code == 200
    assert all(item["notes_action_truth"]["protocol"] is None for item in listing.json()["items"])
    add_workspace_user(client)
    share = client.post(
        f"/api/v1/cabinet/meetings/{ready_id}/shares",
        headers=auth_headers(),
        json={
            "audience_type": "user",
            "audience_id": str(SHARED_USER_ID),
            "content_scope": "summary_only",
            "can_download": False,
            "can_export": False,
        },
    )
    api_summary = client.get(
        f"/api/v1/cabinet/meetings/{ready_id}/shared-summary",
        headers=auth_headers_for(),
    )
    html_summary = client.get(
        share.json()["share_url"],
        headers={**auth_headers_for(), "Accept": "text/html"},
    )

    assert share.status_code == 201
    assert api_summary.status_code == 200
    assert html_summary.status_code == 200
    assert "Сохранённый итог." in api_summary.text
    assert "Полный опубликованный протокол" not in html_summary.text
    assert "О чем встреча" in html_summary.text
    assert "Полный опубликованный протокол" in api_summary.text
    assert "source_refs" not in api_summary.json()["protocol"].__str__()
    assert "quote" not in api_summary.json()["protocol"].__str__()
    assert "<table" in html_summary.text
    assert "Непринятый приватный протокол" not in api_summary.text
    assert "Непринятый приватный протокол" not in html_summary.text
    assert "Непринятый приватный вариант." not in api_summary.text
    assert "Непринятый приватный вариант." not in html_summary.text
    for headers in (auth_headers_for(), {**auth_headers_for(), "X-GRAF-Client": "desktop"}):
        canonical = client.get(
            f"/shared-meetings/{ready_id}?workspace_id={WORKSPACE_ID}", headers=headers
        )
        assert canonical.status_code == 200
        assert "Полный опубликованный протокол" not in canonical.text
        assert "О чем встреча" in canonical.text
        assert "Сделать макет" in canonical.text and "наверное, завтра" in canonical.text
        assert '<h2>Главное</h2>' in canonical.text
        assert '<h2>Ключевые обсуждения</h2>' in canonical.text
        assert "Непринятый приватный" not in canonical.text
        assert "data-source-segment" not in canonical.text
        assert "data-seek-seconds" not in canonical.text
    assert (
        client.get(
            f"/api/v1/cabinet/meetings/{ready_id}/downloads/summary",
            headers=auth_headers_for(),
        ).status_code
        == 409
    )


def test_summary_only_recipient_cannot_upgrade_own_share_grant(client) -> None:
    ready_id = create_ready_meeting(client)
    add_workspace_user(client)
    created = client.post(
        f"/api/v1/cabinet/meetings/{ready_id}/shares",
        headers=auth_headers(),
        json={
            "audience_type": "user",
            "audience_id": str(SHARED_USER_ID),
            "content_scope": "summary_only",
        },
    )
    assert created.status_code == 201

    escalated = client.post(
        f"/api/v1/cabinet/meetings/{ready_id}/shares",
        headers=auth_headers_for(),
        json={
            "audience_type": "user",
            "audience_id": str(SHARED_USER_ID),
            "content_scope": "full_meeting",
            "can_download": True,
            "can_export": True,
        },
    )
    access = client.get(
        f"/api/v1/cabinet/meetings/{ready_id}/access",
        headers=auth_headers_for(),
    )

    assert escalated.status_code == 404
    assert access.status_code == 200
    assert access.json()["access"]["content_scope"] == "summary_only"
    assert access.json()["access"]["can_download"] is False
    assert access.json()["access"]["can_export"] is False


def test_view_only_full_meeting_grant_cannot_download_or_export(client) -> None:
    from uuid import UUID

    ready_id = create_ready_meeting(client)
    user_id = UUID("30000000-0000-0000-0000-000000000121")
    device_id = UUID("40000000-0000-0000-0000-000000000121")
    add_workspace_user(client, user_id=user_id, device_id=device_id)
    viewer_headers = auth_headers_for(user_id=user_id, device_id=device_id)
    set_artifact_policy(
        client,
        ready_id,
        transcript_download="allowed",
        summary_download="allowed",
        package_export="allowed",
    )
    share = client.post(
        f"/api/v1/cabinet/meetings/{ready_id}/shares",
        headers=auth_headers(),
        json={
            "audience_type": "user",
            "audience_id": str(user_id),
            "content_scope": "full_meeting",
            "can_download": False,
            "can_export": False,
        },
    )
    assert share.status_code == 201

    assert (
        client.get(
            f"/api/v1/cabinet/meetings/{ready_id}/downloads/transcript",
            headers=viewer_headers,
        ).status_code
        == 409
    )
    capabilities = client.get(
        f"/api/v1/cabinet/meetings/{ready_id}/content-exports",
        headers=viewer_headers,
    )
    assert capabilities.status_code == 200
    assert capabilities.json()["transcript"]["state"] == "denied"
    processing_result_id = capabilities.json()["processing_result_id"]
    assert processing_result_id is not None
    export = client.post(
        f"/api/v1/cabinet/meetings/{ready_id}/content-exports",
        headers=viewer_headers,
        json={
            "content_scope": "transcript",
            "format": "txt",
            "processing_result_id": processing_result_id,
            "include_speaker_labels": True,
            "include_timestamps": True,
            "include_evidence": True,
        },
    )
    assert export.status_code == 409


def test_public_summary_link_rotation_and_revocation_invalidate_old_tokens(client) -> None:
    ready_id = create_ready_meeting(client)
    settings = client.app.state.settings
    previous = settings.share_public_links_enabled
    previous_abuse_gate = settings.share_public_links_abuse_gate_approved
    settings.share_public_links_enabled = True
    settings.share_public_links_abuse_gate_approved = True
    try:
        created = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares",
            headers=auth_headers(),
            json={
                "audience_type": "link",
                "content_scope": "summary_only",
                "can_download": False,
                "can_export": False,
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            },
        )
        assert created.status_code == 201
        old_url = created.json()["share_url"]
        assert client.get(old_url).status_code == 200
        html = client.get(old_url, headers={"Accept": "text/html"})
        assert html.status_code == 200
        assert html.headers["cache-control"] == "private, no-store"
        assert "Итоги встречи" in html.text

        grant_id = created.json()["grant"]["grant_id"]
        rotated = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares/{grant_id}/rotate",
            headers=auth_headers(),
        )
        assert rotated.status_code == 200
        new_url = rotated.json()["share_url"]
        assert client.get(old_url).status_code == 404
        assert client.get(new_url).status_code == 200

        revoked = client.delete(
            f"/api/v1/cabinet/meetings/{ready_id}/shares/{grant_id}",
            headers=auth_headers(),
        )
        assert revoked.status_code == 204
        assert client.get(new_url).status_code == 404
    finally:
        settings.share_public_links_enabled = previous
        settings.share_public_links_abuse_gate_approved = previous_abuse_gate


def test_public_summary_link_pins_default_revision_across_refresh(client) -> None:
    ready_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, ready_id))
    settings = client.app.state.settings
    previous_enabled = settings.share_public_links_enabled
    previous_gate = settings.share_public_links_abuse_gate_approved
    settings.share_public_links_enabled = True
    settings.share_public_links_abuse_gate_approved = True
    try:
        created = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares",
            headers=auth_headers(),
            json={
                "audience_type": "link",
                "content_scope": "summary_only",
                "can_download": False,
                "can_export": False,
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            },
        )
        assert created.status_code == 201, created.text
        share_url = created.json()["share_url"]
        grant_id = UUID(created.json()["grant"]["grant_id"])

        async def read_pin() -> str:
            async with client.app_state["sessionmaker"]() as db:
                grant = await db.get(MeetingShareGrant, grant_id)
                assert grant is not None
                return grant.metadata_json["summary_revision"]["outcome_set_id"]

        pinned_id = asyncio.run(read_pin())

        async def refresh() -> UUID:
            async with client.app_state["sessionmaker"]() as db:
                meeting = await db.get(Meeting, ready_id)
                result = await db.scalar(
                    select(ProcessingResult).where(ProcessingResult.meeting_id == ready_id)
                )
                assert meeting is not None and result is not None
                refreshed = MeetingOutcomeSet(
                    workspace_id=meeting.workspace_id,
                    meeting_id=meeting.id,
                    media_revision_id=result.media_revision_id,
                    processing_result_id=result.id,
                    status="available",
                    summary_state="available",
                    key_points_state="not_found",
                    decisions_state="not_found",
                    action_items_state="not_found",
                    followups_state="not_found",
                    risks_state="not_found",
                    questions_state="not_found",
                    evidence_state="available",
                    source_kind="extractive_generator",
                    generator_kind="deterministic_extractive",
                    generator_version="fixture-share-refresh-v2",
                    template_key="graf-auto-v1",
                    template_version=1,
                    content_hash="fixture-share-refresh-hash-v2",
                    lifecycle_state="active",
                    revision_state="accepted",
                    generated_at=datetime.now(UTC),
                )
                db.add(refreshed)
                await db.flush()
                db.add(
                    MeetingOutcomeItem(
                        workspace_id=meeting.workspace_id,
                        meeting_id=meeting.id,
                        outcome_set_id=refreshed.id,
                        category="summary",
                        sequence=0,
                        state="available",
                        text="Обновлённый итог.",
                        truth_label="supported",
                        source_refs_json=[],
                    )
                )
                meeting.current_outcome_set_id = refreshed.id
                await db.commit()
                return refreshed.id

        refreshed_id = asyncio.run(refresh())
        assert pinned_id != str(refreshed_id)
        after = client.get(share_url)
        assert after.status_code == 200, after.text
        assert "Сохранённый итог." in after.text
        assert "Обновлённый итог." not in after.text

        async def default_slot() -> MeetingSummarySlot | None:
            async with client.app_state["sessionmaker"]() as db:
                return await db.scalar(
                    select(MeetingSummarySlot).where(
                        MeetingSummarySlot.meeting_id == ready_id,
                        MeetingSummarySlot.is_meeting_default.is_(True),
                    )
                )

        slot = asyncio.run(default_slot())
        assert slot is not None
        assert str(slot.current_outcome_set_id) == pinned_id
    finally:
        settings.share_public_links_enabled = previous_enabled
        settings.share_public_links_abuse_gate_approved = previous_gate


def test_revoked_user_grant_can_be_recreated_and_revoked_again(client) -> None:
    ready_id = create_ready_meeting(client)
    add_workspace_user(client)
    payload = {
        "audience_type": "user",
        "audience_id": str(SHARED_USER_ID),
        "content_scope": "full_meeting",
        "can_download": False,
        "can_export": False,
    }

    first = client.post(
        f"/api/v1/cabinet/meetings/{ready_id}/shares",
        headers=auth_headers(),
        json=payload,
    )
    assert first.status_code == 201
    first_grant_id = first.json()["grant"]["grant_id"]
    assert (
        client.delete(
            f"/api/v1/cabinet/meetings/{ready_id}/shares/{first_grant_id}",
            headers=auth_headers(),
        ).status_code
        == 204
    )

    second = client.post(
        f"/api/v1/cabinet/meetings/{ready_id}/shares",
        headers=auth_headers(),
        json=payload,
    )
    assert second.status_code == 201
    second_grant_id = second.json()["grant"]["grant_id"]
    assert second_grant_id != first_grant_id
    assert (
        client.delete(
            f"/api/v1/cabinet/meetings/{ready_id}/shares/{second_grant_id}",
            headers=auth_headers(),
        ).status_code
        == 204
    )


def test_revoked_public_link_can_be_recreated(client) -> None:
    ready_id = create_ready_meeting(client)
    settings = client.app.state.settings
    previous = settings.share_public_links_enabled
    previous_abuse_gate = settings.share_public_links_abuse_gate_approved
    settings.share_public_links_enabled = True
    settings.share_public_links_abuse_gate_approved = True
    payload = {
        "audience_type": "link",
        "content_scope": "summary_only",
        "can_download": False,
        "can_export": False,
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }
    try:
        first = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares",
            headers=auth_headers(),
            json=payload,
        )
        assert first.status_code == 201
        assert (
            client.delete(
                f"/api/v1/cabinet/meetings/{ready_id}/shares/"
                f"{first.json()['grant']['grant_id']}",
                headers=auth_headers(),
            ).status_code
            == 204
        )

        second = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares",
            headers=auth_headers(),
            json=payload,
        )
        assert second.status_code == 201
        assert second.json()["grant"]["grant_id"] != first.json()["grant"]["grant_id"]
        assert client.get(second.json()["share_url"]).status_code == 200
    finally:
        settings.share_public_links_enabled = previous
        settings.share_public_links_abuse_gate_approved = previous_abuse_gate


def test_expired_and_revoked_invitations_can_be_recreated(client) -> None:
    ready_id = create_ready_meeting(client)

    async def exercise_cycles() -> tuple[MeetingShareInvitation, ...]:
        async with client.app_state["sessionmaker"]() as db:
            meeting = await db.get(Meeting, ready_id)
            assert meeting is not None
            key = Fernet.generate_key()
            first_expired = await create_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                address="invitee@example.com",
                content_scope="summary_only",
                can_download=False,
                can_export=False,
                encryption_key=key,
                ttl_seconds=1,
            )
            first_expired.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()
            replacement = await create_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                address="invitee@example.com",
                content_scope="summary_only",
                can_download=False,
                can_export=False,
                encryption_key=key,
                ttl_seconds=3600,
            )
            await db.commit()
            await revoke_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                invitation_id=replacement.id,
            )
            await db.commit()
            after_revoke = await create_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                address="invitee@example.com",
                content_scope="summary_only",
                can_download=False,
                can_export=False,
                encryption_key=key,
                ttl_seconds=3600,
            )
            await db.commit()
            outcome_unknown = await create_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                address="unknown@example.com",
                content_scope="summary_only",
                can_download=False,
                can_export=False,
                encryption_key=key,
                ttl_seconds=3600,
            )
            outcome_unknown.status = "outcome_unknown"
            outcome_unknown.failure_code = "postal_delivery_outcome_unknown"
            await db.commit()
            await revoke_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                invitation_id=outcome_unknown.id,
            )
            await db.commit()
            return first_expired, replacement, after_revoke, outcome_unknown

    first_expired, replacement, after_revoke, outcome_unknown = asyncio.run(exercise_cycles())
    assert first_expired.status == "expired"
    assert first_expired.encrypted_delivery_address == ""
    assert replacement.status == "revoked"
    assert replacement.encrypted_delivery_address == ""
    assert len({first_expired.id, replacement.id, after_revoke.id}) == 3
    assert after_revoke.status == "pending"
    assert outcome_unknown.status == "revoked"


def test_external_invitation_accepts_from_another_workspace_and_resolves_share(
    client, tmp_path
) -> None:
    client.app.state.settings.share_external_invitations_enabled = True
    from uuid import UUID

    ready_id = create_ready_meeting(client)
    recipient_user_id = UUID("30000000-0000-0000-0000-000000000221")
    recipient_workspace_id = UUID("20000000-0000-0000-0000-000000000221")
    recipient_device_id = UUID("40000000-0000-0000-0000-000000000221")
    recipient_email = "external-invitee@example.com"
    key = Fernet.generate_key()
    key_path = tmp_path / "share.key"
    key_path.write_bytes(key)
    client.app.state.settings.credential_encryption_key_file = key_path

    async def seed_invitation() -> str:
        async with client.app_state["sessionmaker"]() as db:
            db.add_all(
                [
                    UserIdentity(
                        id=recipient_user_id,
                        organization_id=ORG_ID,
                        external_subject=str(recipient_user_id),
                        display_name="External Invitee",
                        status="active",
                    ),
                    Workspace(
                        id=recipient_workspace_id,
                        organization_id=ORG_ID,
                        slug="external-invitee-workspace",
                        name="External Invitee Workspace",
                        kind="corporate",
                    ),
                ]
            )
            await db.flush()
            db.add_all(
                [
                    WorkspaceMembership(
                        workspace_id=recipient_workspace_id,
                        user_id=recipient_user_id,
                        role="owner",
                        status="active",
                    ),
                    RegisteredDevice(
                        id=recipient_device_id,
                        workspace_id=recipient_workspace_id,
                        user_id=recipient_user_id,
                        device_public_id="external-invitee-device",
                        status="active",
                    ),
                    ExternalIdentity(
                        user_id=recipient_user_id,
                        provider="test",
                        provider_subject="external-invitee-subject",
                        email=recipient_email,
                        is_verified=True,
                    ),
                ]
            )
            meeting = await db.get(Meeting, ready_id)
            assert meeting is not None
            invitation = await create_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                address=recipient_email,
                content_scope="summary_only",
                can_download=False,
                can_export=False,
                encryption_key=key,
                ttl_seconds=3600,
            )
            _, raw_token = open_invitation_delivery(
                invitation.encrypted_delivery_address,
                key=key,
            )
            await db.commit()
            return raw_token

    raw_token = asyncio.run(seed_invitation())
    anonymous_preview = client.get(
        f"/share-invitations/{raw_token}?workspace_id={WORKSPACE_ID}",
        headers={"Accept": "text/html"},
    )
    assert anonymous_preview.status_code == 200
    assert "Войти и открыть итоги" in anonymous_preview.text
    assert "Итоги встречи доступны" in anonymous_preview.text
    assert "Сведения о встрече" in anonymous_preview.text
    assert raw_token not in anonymous_preview.text
    assert "Войти и открыть итоги" in anonymous_preview.text
    assert "data-share-invitation-auto-accept-form" not in anonymous_preview.text
    state_match = re.search(r"state(?:=|%3D)([A-Za-z0-9_-]+)", anonymous_preview.text)
    assert state_match is not None
    recipient_headers = auth_headers_for(
        user_id=recipient_user_id,
        device_id=recipient_device_id,
        workspace_id=recipient_workspace_id,
    )
    wrong_account = client.get(
        f"/share-invitations/continue?workspace_id={WORKSPACE_ID}&state={state_match.group(1)}",
        headers=auth_headers(),
        follow_redirects=False,
    )
    assert wrong_account.status_code == 303
    assert "share_recipient_mismatch" in wrong_account.headers["location"]
    assert state_match.group(1) in wrong_account.headers["location"]
    continued = client.get(
        f"/share-invitations/continue?workspace_id={WORKSPACE_ID}&state={state_match.group(1)}",
        headers=recipient_headers,
    )
    assert continued.status_code == 200
    assert "data-share-invitation-auto-accept-form" not in continued.text
    assert "Открыть итоги" in continued.text
    explicit = client.post(f"/api/v1/cabinet/share-invitations/{raw_token}/accept?workspace_id={WORKSPACE_ID}", headers=recipient_headers)
    assert explicit.status_code == 200, explicit.text
    shared_with_me = client.get("/shared-with-me", headers=recipient_headers)
    assert shared_with_me.status_code == 200
    assert f"/shared-meetings/{ready_id}" in shared_with_me.text
    assert "External Invitee Workspace" not in shared_with_me.text
    listed_target = client.get(
        f"/shared-meetings/{ready_id}?workspace_id={WORKSPACE_ID}",
        headers=recipient_headers,
    )
    assert listed_target.status_code == 200
    assert "Итоги встречи" in listed_target.text
    assert (
        client.get(
            f"/share-invitations/continue?workspace_id={WORKSPACE_ID}&state={state_match.group(1)}",
            headers=recipient_headers,
        ).status_code
        == 404
    )

    async def seed_second_invitation() -> str:
        async with client.app_state["sessionmaker"]() as db:
            meeting = await db.get(Meeting, ready_id)
            assert meeting is not None
            invitation = await create_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                address=recipient_email,
                content_scope="summary_only",
                can_download=False,
                can_export=False,
                encryption_key=key,
                ttl_seconds=3600,
            )
            _, token = open_invitation_delivery(
                invitation.encrypted_delivery_address,
                key=key,
            )
            await db.commit()
            return token

    direct_raw_token = asyncio.run(seed_second_invitation())
    direct_redirect = client.get(
        f"/share-invitations/{direct_raw_token}?workspace_id={WORKSPACE_ID}",
        headers=recipient_headers,
        follow_redirects=False,
    )
    assert direct_redirect.status_code == 303
    assert direct_raw_token not in direct_redirect.headers["location"]
    direct_summary = client.get(direct_redirect.headers["location"], headers=recipient_headers)
    assert direct_summary.status_code == 200
    assert "Открыть итоги" in direct_summary.text

    api_raw_token = asyncio.run(seed_second_invitation())
    accepted = client.post(
        f"/api/v1/cabinet/share-invitations/{api_raw_token}/accept",
        params={"workspace_id": str(WORKSPACE_ID)},
        headers=recipient_headers,
    )
    assert accepted.status_code == 200
    assert raw_token not in accepted.json()["share_url"]
    resolved = client.get(accepted.json()["share_url"], headers=recipient_headers)
    assert resolved.status_code == 200
    assert set(resolved.json()) == {
        "meeting_label",
        "occurred_at",
        "duration_seconds",
        "summary_sections",
        "protocol",
    }
    replay = client.post(
        f"/api/v1/cabinet/share-invitations/{api_raw_token}/accept",
        params={"workspace_id": str(WORKSPACE_ID)},
        headers=recipient_headers,
    )
    assert replay.status_code == 200
    assert replay.json()["share_url"] == accepted.json()["share_url"]

    form_raw_token = asyncio.run(seed_second_invitation())
    form_acceptance = client.post(
        f"/api/v1/cabinet/share-invitations/{form_raw_token}/accept",
        params={"workspace_id": str(WORKSPACE_ID)},
        headers={
            **recipient_headers,
            "Accept": "text/html",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={},
        follow_redirects=False,
    )
    assert form_acceptance.status_code == 200
    assert "location" not in form_acceptance.headers
    assert form_raw_token not in form_acceptance.text
    assert "Итоги встречи" in form_acceptance.text

    async def owner_membership() -> WorkspaceMembership | None:
        async with client.app_state["sessionmaker"]() as db:
            return await db.get(WorkspaceMembership, (WORKSPACE_ID, recipient_user_id))

    assert asyncio.run(owner_membership()) is None


def test_external_invitation_email_auth_creates_account_and_opens_summary(client, tmp_path) -> None:
    client.app.state.settings.share_external_invitations_enabled = True
    ready_id = create_ready_meeting(client)
    recipient_email = "new-invitee@example.com"
    key = Fernet.generate_key()
    key_path = tmp_path / "share.key"
    key_path.write_bytes(key)
    client.app.state.settings.credential_encryption_key_file = key_path

    async def seed_invitation() -> str:
        async with client.app_state["sessionmaker"]() as db:
            meeting = await db.get(Meeting, ready_id)
            assert meeting is not None
            invitation = await create_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                address=recipient_email,
                content_scope="summary_only",
                can_download=False,
                can_export=False,
                encryption_key=key,
                ttl_seconds=3600,
            )
            _, token = open_invitation_delivery(
                invitation.encrypted_delivery_address,
                key=key,
            )
            await db.commit()
            return token

    raw_token = asyncio.run(seed_invitation())
    accepted = _independent_invitation_login(client, recipient_email=recipient_email, raw_token=raw_token)
    assert accepted.status_code == 303, accepted.text
    assert accepted.headers["location"] == f"/shared-meetings/{ready_id}?workspace_id={WORKSPACE_ID}"
    summary_page = client.get(accepted.headers["location"], headers={"Accept": "text/html"})
    assert summary_page.status_code == 200
    assert "Итоги встречи" in summary_page.text
    assert raw_token not in summary_page.text
    recipient_cookies = list(client.cookies.jar)
    client.cookies.clear()
    someone_else = client.get(str(accepted.request.url), headers=auth_headers(), follow_redirects=False)
    assert someone_else.status_code == 404
    for cookie in recipient_cookies:
        client.cookies.jar.set_cookie(cookie)

    # Already signed in: a new invitation is accepted explicitly, and only with the CSRF token.
    second_token = asyncio.run(seed_invitation())
    consent = client.get(
        f"/share-invitations/{second_token}?workspace_id={WORKSPACE_ID}", headers={"Accept": "text/html"}
    )
    csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', consent.text)
    assert consent.status_code == 200 and csrf is not None, consent.text
    accept_url = f"/api/v1/cabinet/share-invitations/{second_token}/accept?workspace_id={WORKSPACE_ID}"
    assert client.post(accept_url).status_code == 403
    assert client.post(accept_url, headers={"X-CSRF-Token": csrf.group(1)}).status_code == 200

    async def read_bootstrap_result() -> tuple[
        ExternalIdentity, WorkspaceMembership, MeetingShareGrant, MeetingShareInvitation
    ]:
        async with client.app_state["sessionmaker"]() as db:
            identity = await db.scalar(
                select(ExternalIdentity).where(ExternalIdentity.email == recipient_email)
            )
            assert identity is not None
            assert identity.is_verified is True
            personal_membership = await db.scalar(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.user_id == identity.user_id,
                    WorkspaceMembership.status == "active",
                )
            )
            assert personal_membership is not None
            owner_membership = await db.get(WorkspaceMembership, (WORKSPACE_ID, identity.user_id))
            assert owner_membership is None
            grant = await db.scalar(
                select(MeetingShareGrant).where(
                    MeetingShareGrant.workspace_id == WORKSPACE_ID,
                    MeetingShareGrant.meeting_id == ready_id,
                    MeetingShareGrant.audience_id == identity.user_id,
                    MeetingShareGrant.status == "active",
                )
            )
            assert grant is not None
            invitation = await db.scalar(
                select(MeetingShareInvitation).where(
                    MeetingShareInvitation.workspace_id == WORKSPACE_ID,
                    MeetingShareInvitation.meeting_id == ready_id,
                    MeetingShareInvitation.status == "accepted",
                )
            )
            assert invitation is not None
            return identity, personal_membership, grant, invitation

    identity, personal_membership, grant, invitation = asyncio.run(read_bootstrap_result())
    assert personal_membership.workspace_id != WORKSPACE_ID
    assert grant.content_scope == "summary_only"
    assert grant.can_download is False
    assert grant.can_export is False
    assert invitation.account_created_email_status == "not_applicable"


def test_external_full_invitation_opens_recording_package_and_rechecks_revoke(
    client, tmp_path
) -> None:
    client.app.state.settings.share_external_invitations_enabled = True
    ready_id = create_ready_meeting(client)
    audio_body = add_retained_playback_m4a(client, ready_id, b"shared-recording-m4a")
    set_artifact_policy(
        client,
        ready_id,
        audio_download="allowed",
        transcript_download="allowed",
        summary_download="allowed",
        package_export="allowed",
    )
    asyncio.run(_seed_external_full_summary(client, ready_id))

    async def seed_calendar_context() -> None:
        async with client.app_state["sessionmaker"]() as db:
            context = await db.scalar(
                select(RecordingCalendarContextLink).where(
                    RecordingCalendarContextLink.workspace_id == WORKSPACE_ID,
                    RecordingCalendarContextLink.meeting_id == ready_id,
                )
            )
            assert context is not None
            context.context_state = "matched_auto"
            context.matched_title = "Synthetic calendar context"
            context.matched_title_state = "available"
            await db.commit()

    asyncio.run(seed_calendar_context())
    recipient_email = "recording-invitee@example.com"
    key = Fernet.generate_key()
    key_path = tmp_path / "full-share.key"
    key_path.write_bytes(key)
    client.app.state.settings.credential_encryption_key_file = key_path

    async def seed_invitation() -> str:
        async with client.app_state["sessionmaker"]() as db:
            meeting = await db.get(Meeting, ready_id)
            assert meeting is not None
            invitation = await create_share_invitation(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                address=recipient_email,
                content_scope="full_meeting",
                can_download=True,
                can_export=True,
                encryption_key=key,
                ttl_seconds=3600,
            )
            _, token = open_invitation_delivery(
                invitation.encrypted_delivery_address,
                key=key,
            )
            await db.commit()
            return token

    raw_token = asyncio.run(seed_invitation())
    accepted = _independent_invitation_login(client, recipient_email=recipient_email, raw_token=raw_token)
    assert accepted.status_code == 303, accepted.text
    shared_url = accepted.headers["location"]
    assert shared_url == f"/shared-meetings/{ready_id}?workspace_id={WORKSPACE_ID}"

    page = client.get(shared_url, headers={"Accept": "text/html"})
    assert page.status_code == 200
    assert "Итоги" in page.text
    assert "Расшифровка" in page.text
    assert SAFE_TRANSCRIPT_TEXT in page.text
    assert f"/api/v1/cabinet/shared-meetings/{ready_id}/playback" in page.text
    assert f"/api/v1/cabinet/shared-meetings/{ready_id}/downloads/audio" in page.text
    assert f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports" in page.text
    assert 'data-media-revision-id=""' in page.text
    assert "Сведения о встрече" not in page.text
    csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page.text)
    assert csrf is not None

    desktop_page = client.get(shared_url, headers={"X-GRAF-Client": "desktop"})
    assert desktop_page.status_code == 200
    assert "desktop-embedded" in desktop_page.text
    assert 'href="/desktop/meetings"' in desktop_page.text
    assert f"/api/v1/cabinet/shared-meetings/{ready_id}/playback" in desktop_page.text

    capabilities = client.get(
        f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports",
        params={"workspace_id": str(WORKSPACE_ID)},
    )
    assert capabilities.status_code == 200
    capability_payload = capabilities.json()
    assert capability_payload["transcript"]["state"] == "available"
    assert capability_payload["summary"]["state"] == "available"
    assert capability_payload["combined"]["state"] == "available"
    assert capability_payload["formats"]["transcript"] == [
        "txt",
        "md",
        "csv",
        "xlsx",
        "json",
        "srt",
        "vtt",
    ]
    assert capability_payload["formats"]["summary"] == ["txt", "md", "xlsx", "json"]
    assert capability_payload["formats"]["combined"] == ["txt", "md", "xlsx", "json"]

    recipient_proofs = []
    original_decide = egress_module.decide_meeting_access

    async def observe_recipient_proof(*args, **kwargs):
        recipient_proofs.append(kwargs.get("recipient_proof"))
        return await original_decide(*args, **kwargs)

    with patch.object(egress_module, "decide_meeting_access", side_effect=observe_recipient_proof):
        playback = client.get(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/playback",
            params={"workspace_id": str(WORKSPACE_ID)},
        )
        assert playback.status_code == 200
        assert playback.content == audio_body

        download = client.get(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/downloads/audio",
            params={"workspace_id": str(WORKSPACE_ID)},
            headers={"X-GRAF-Client": "desktop"},
        )
        assert download.status_code == 200
        assert download.content == audio_body
        assert "attachment" in download.headers["content-disposition"]

        transcript_download = client.get(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/downloads/transcript",
            params={"workspace_id": str(WORKSPACE_ID)},
        )
        assert transcript_download.status_code == 200
        assert transcript_download.headers["content-disposition"].startswith("attachment;")
        assert SAFE_TRANSCRIPT_TEXT in transcript_download.text

        transcript_export = client.post(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports",
            params={"workspace_id": str(WORKSPACE_ID)},
            headers={"X-CSRF-Token": csrf.group(1)},
            json={
                "content_scope": "transcript",
                "format": "txt",
                "processing_result_id": capability_payload["processing_result_id"],
            },
        )
        assert transcript_export.status_code == 200
        assert transcript_export.headers["content-disposition"].startswith("attachment;")
        assert SAFE_TRANSCRIPT_TEXT in transcript_export.text

        summary_export = client.post(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports",
            params={"workspace_id": str(WORKSPACE_ID)},
            headers={"X-CSRF-Token": csrf.group(1)},
            json={
                "content_scope": "summary",
                "format": "txt",
                "processing_result_id": capability_payload["processing_result_id"],
                "outcome_set_id": capability_payload["outcome_set_id"],
            },
        )
        assert summary_export.status_code == 200
        assert summary_export.headers["content-disposition"].startswith("attachment;")
        assert "Сохранённый итог." in summary_export.text

        # Sign-in auto-claims the invitation without a pin; only the shown revision exports.
        stale_export = client.post(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports",
            params={"workspace_id": str(WORKSPACE_ID)},
            headers={"X-CSRF-Token": csrf.group(1)},
            json={
                "content_scope": "summary",
                "format": "txt",
                "processing_result_id": capability_payload["processing_result_id"],
                "outcome_set_id": str(uuid4()),
            },
        )
        assert stale_export.status_code == 409
        assert stale_export.json()["code"] == "summary_revision_stale"

        # Claiming a second, summary-email invitation stamps its publication on the same
        # full-meeting grant; the recipient still sees the full page and its summary.
        async def attach_publication() -> None:
            async with client.app_state["sessionmaker"]() as db:
                grant = await db.scalar(
                    select(MeetingShareGrant).where(MeetingShareGrant.meeting_id == ready_id)
                )
                publication = PublishedMeetingSummary(
                    workspace_id=WORKSPACE_ID,
                    meeting_id=ready_id,
                    owner_user_id=USER_ID,
                    source_outcome_id=UUID(capability_payload["outcome_set_id"]),
                    template_key="general",
                    projection_json={"occurred_at": "2026-01-01T00:00:00+00:00"},
                )
                db.add(publication)
                await db.flush()
                grant.published_summary_id = publication.id
                await db.commit()

        asyncio.run(attach_publication())
        published_export = client.post(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports",
            params={"workspace_id": str(WORKSPACE_ID)},
            headers={"X-CSRF-Token": csrf.group(1)},
            json={
                "content_scope": "summary",
                "format": "txt",
                "processing_result_id": capability_payload["processing_result_id"],
                "outcome_set_id": capability_payload["outcome_set_id"],
            },
        )
        assert published_export.status_code == 200, published_export.text
        assert "Сохранённый итог." in published_export.text

        combined_export = client.post(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports",
            params={"workspace_id": str(WORKSPACE_ID)},
            headers={"X-CSRF-Token": csrf.group(1)},
            json={
                "content_scope": "combined",
                "format": "json",
                "processing_result_id": capability_payload["processing_result_id"],
                "outcome_set_id": capability_payload["outcome_set_id"],
            },
        )
        assert combined_export.status_code == 200
        assert combined_export.headers["content-disposition"].startswith("attachment;")
        assert SAFE_TRANSCRIPT_TEXT in combined_export.text

    assert recipient_proofs and all(proof is not None for proof in recipient_proofs)

    async def revoke_grant() -> None:
        async with client.app_state["sessionmaker"]() as db:
            identity = await db.scalar(
                select(ExternalIdentity).where(ExternalIdentity.email == recipient_email)
            )
            assert identity is not None
            grant = await db.scalar(
                select(MeetingShareGrant).where(
                    MeetingShareGrant.workspace_id == WORKSPACE_ID,
                    MeetingShareGrant.meeting_id == ready_id,
                    MeetingShareGrant.audience_id == identity.user_id,
                    MeetingShareGrant.status == "active",
                )
            )
            meeting = await db.get(Meeting, ready_id)
            assert grant is not None and meeting is not None
            await revoke_share_grant(
                db,
                workspace_id=WORKSPACE_ID,
                meeting=meeting,
                actor_user_id=USER_ID,
                device_id=DEVICE_ID,
                grant_id=grant.id,
            )
            await db.commit()

    asyncio.run(revoke_grant())
    assert client.get(shared_url, headers={"Accept": "text/html"}).status_code == 404
    assert (
        client.get(
            f"/api/v1/cabinet/shared-meetings/{ready_id}/downloads/audio",
            params={"workspace_id": str(WORKSPACE_ID)},
        ).status_code
        == 404
    )


def test_team_member_with_summary_email_grant_exports_the_summary_they_see(client) -> None:
    ready_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, ready_id))
    set_artifact_policy(client, ready_id, summary_download="allowed")
    set_meeting_visibility(client, ready_id, "team_visible")
    add_workspace_user(client)
    grant_meeting_to_user(client, ready_id)

    async def claim_like_summary_email() -> None:
        async with client.app_state["sessionmaker"]() as db:
            grant = await db.scalar(
                select(MeetingShareGrant).where(MeetingShareGrant.meeting_id == ready_id)
            )
            publication = PublishedMeetingSummary(
                workspace_id=WORKSPACE_ID,
                meeting_id=ready_id,
                owner_user_id=USER_ID,
                source_outcome_id=uuid4(),
                template_key="general",
                projection_json={"occurred_at": "2026-01-01T00:00:00+00:00"},
            )
            db.add(publication)
            await db.flush()
            grant.published_summary_id = publication.id
            grant.content_scope = "summary_only"
            await db.commit()

    asyncio.run(claim_like_summary_email())
    url = f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports"
    params = {"workspace_id": str(WORKSPACE_ID)}
    offered = client.get(url, params=params, headers=auth_headers_for())
    assert offered.status_code == 200, offered.text
    exported = client.post(url, params=params, headers=auth_headers_for(), json={
        "content_scope": "summary",
        "format": "txt",
        "processing_result_id": offered.json()["processing_result_id"],
        "outcome_set_id": offered.json()["outcome_set_id"],
    })
    assert exported.status_code == 200, exported.text
    assert "Сохранённый итог." in exported.text


@pytest.mark.parametrize("old_revision_state", ["accepted", "superseded"])
def test_full_meeting_grant_exports_the_current_summary_after_regeneration(
    client, old_revision_state
) -> None:
    ready_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, ready_id))
    set_artifact_policy(client, ready_id, summary_download="allowed", transcript_download="allowed")
    add_workspace_user(client)
    grant_meeting_to_user(client, ready_id)

    async def pin_then_regenerate() -> tuple[str, str]:
        async with client.app_state["sessionmaker"]() as db:
            grant = await db.scalar(
                select(MeetingShareGrant).where(MeetingShareGrant.meeting_id == ready_id)
            )
            slot = await db.scalar(
                select(MeetingSummarySlot).where(MeetingSummarySlot.meeting_id == ready_id)
            )
            old = await db.get(MeetingOutcomeSet, slot.current_outcome_set_id)
            # Accepting an invitation or sharing by name pins the revision of that moment.
            grant.metadata_json = {"summary_revision": {
                "template_key": slot.template_key, "outcome_set_id": str(old.id)}}
            copied = {
                column.name: getattr(old, column.name)
                for column in MeetingOutcomeSet.__table__.columns
                if column.name != "id"
            }
            old.revision_state = old_revision_state
            old.lifecycle_state = "superseded" if old_revision_state == "superseded" else "active"
            await db.flush()
            new = MeetingOutcomeSet(**{**copied, "content_hash": "fixture-regenerated-summary"})
            db.add(new)
            await db.flush()
            item = await db.scalar(
                select(MeetingOutcomeItem).where(MeetingOutcomeItem.outcome_set_id == old.id)
            )
            db.add(MeetingOutcomeItem(**{
                **{c.name: getattr(item, c.name) for c in MeetingOutcomeItem.__table__.columns
                   if c.name != "id"},
                "outcome_set_id": new.id,
                "text": "Пересозданный итог.",
            }))
            slot.current_outcome_set_id = new.id
            meeting = await db.get(Meeting, ready_id)
            meeting.current_outcome_set_id = new.id
            await db.commit()
            return str(old.id), str(new.id)

    old_id, new_id = asyncio.run(pin_then_regenerate())
    url = f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports"
    params = {"workspace_id": str(WORKSPACE_ID)}
    offered = client.get(url, params=params, headers=auth_headers_for())
    assert offered.status_code == 200, offered.text
    assert offered.json()["outcome_set_id"] == new_id

    def export(outcome_set_id: str):
        return client.post(url, params=params, headers=auth_headers_for(), json={
            "content_scope": "summary",
            "format": "txt",
            "processing_result_id": offered.json()["processing_result_id"],
            "outcome_set_id": outcome_set_id,
        })

    exported = export(new_id)
    assert exported.status_code == 200, exported.text
    assert "Пересозданный итог." in exported.text
    assert export(old_id).json()["code"] == "summary_revision_stale"
    transcript = client.post(url, params=params, headers=auth_headers_for(), json={
        "content_scope": "transcript",
        "format": "txt",
        "processing_result_id": offered.json()["processing_result_id"],
    })
    assert transcript.status_code == 200, transcript.text
    if old_revision_state != "accepted":
        return

    # The other side of the boundary: summary-only access still reads its pinned revision.
    async def narrow_to_summary() -> None:
        async with client.app_state["sessionmaker"]() as db:
            grant = await db.scalar(
                select(MeetingShareGrant).where(MeetingShareGrant.meeting_id == ready_id)
            )
            grant.content_scope = "summary_only"
            await db.commit()

    asyncio.run(narrow_to_summary())
    url = f"/api/v1/cabinet/meetings/{ready_id}/content-exports"
    pinned = export(old_id)
    assert pinned.status_code == 200, pinned.text
    assert "Сохранённый итог." in pinned.text
    assert export(new_id).json()["code"] == "summary_revision_stale"


@pytest.mark.parametrize("has_pin", [False, True])
def test_published_summary_only_grant_cannot_export_the_live_summary(client, has_pin) -> None:
    ready_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, ready_id))
    set_artifact_policy(client, ready_id, summary_download="allowed")
    add_workspace_user(client)
    grant_meeting_to_user(client, ready_id)

    async def publish_summary_only() -> str:
        async with client.app_state["sessionmaker"]() as db:
            grant = await db.scalar(
                select(MeetingShareGrant).where(MeetingShareGrant.meeting_id == ready_id)
            )
            slot = await db.scalar(
                select(MeetingSummarySlot).where(MeetingSummarySlot.meeting_id == ready_id)
            )
            publication = PublishedMeetingSummary(
                workspace_id=WORKSPACE_ID,
                meeting_id=ready_id,
                owner_user_id=USER_ID,
                source_outcome_id=slot.current_outcome_set_id,
                template_key=slot.template_key,
                projection_json={"occurred_at": "2026-01-01T00:00:00+00:00"},
            )
            db.add(publication)
            await db.flush()
            grant.published_summary_id = publication.id
            grant.content_scope = "summary_only"
            if has_pin:
                grant.metadata_json = {"summary_revision": {
                    "template_key": slot.template_key,
                    "outcome_set_id": str(slot.current_outcome_set_id)}}
            await db.commit()
            return str(slot.current_outcome_set_id)

    live_id = asyncio.run(publish_summary_only())
    url = f"/api/v1/cabinet/meetings/{ready_id}/content-exports"
    async def result_id() -> str:
        async with client.app_state["sessionmaker"]() as db:
            return str(await db.scalar(
                select(ProcessingResult.id).where(ProcessingResult.meeting_id == ready_id)))

    exported = client.post(url, headers=auth_headers_for(), json={
        "content_scope": "summary",
        "format": "txt",
        "processing_result_id": asyncio.run(result_id()),
        "outcome_set_id": live_id,
    })
    # The page shows only the frozen publication, so the live revision must not leave.
    assert exported.status_code == 409, exported.text
    assert exported.json()["code"] == "summary_default_missing"
    offered = client.get(url, headers=auth_headers_for())
    assert offered.json().get("code") == "summary_default_missing", offered.text


@pytest.mark.parametrize("content_scope", ["summary_only", "full_meeting"])
def test_summary_type_routes_require_the_full_meeting(client, content_scope) -> None:
    ready_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, ready_id))
    add_workspace_user(client)
    grant_meeting_to_user(client, ready_id)

    async def set_scope() -> None:
        async with client.app_state["sessionmaker"]() as db:
            grant = await db.scalar(
                select(MeetingShareGrant).where(MeetingShareGrant.meeting_id == ready_id)
            )
            grant.content_scope = content_scope
            await db.commit()

    asyncio.run(set_scope())
    base = f"/api/v1/cabinet/meetings/{ready_id}"
    headers = auth_headers_for()
    responses = [
        client.get(f"{base}/summary-types", headers=headers),
        client.get(f"{base}/summaries/graf-auto-v1", headers=headers),
        client.post(f"{base}/summaries/graf-auto-v1/ensure", headers=headers,
                    json={"idempotency_key": "summary-scope-check-0001"}),
        client.post(f"{base}/summaries/graf-auto-v1/refresh", headers=headers,
                    json={"idempotency_key": "summary-scope-check-0002", "template_version": 1}),
    ]
    if content_scope == "full_meeting":
        assert [r.status_code for r in responses] == [200, 200, 202, 403], [r.text for r in responses]
        return
    # These routes return any format with its transcript references, beyond the shared summary.
    assert [r.status_code for r in responses] == [404, 404, 404, 404], [r.text for r in responses]
    assert all("Сохранённый итог." not in r.text for r in responses)


async def _seed_external_full_summary(client, meeting_id) -> None:
    async with client.app_state["sessionmaker"]() as db:
        result = await db.scalar(
            select(ProcessingResult).where(
                ProcessingResult.meeting_id == meeting_id,
                ProcessingResult.status == "imported",
            )
        )
        meeting = await db.get(Meeting, meeting_id)
        segment = await db.scalar(
            select(TranscriptSegment)
            .where(TranscriptSegment.meeting_id == meeting_id)
            .order_by(TranscriptSegment.sequence.asc())
        )
        assert result is not None and meeting is not None and segment is not None
        outcome_set = MeetingOutcomeSet(
            workspace_id=meeting.workspace_id,
            meeting_id=meeting_id,
            media_revision_id=result.media_revision_id,
            processing_result_id=result.id,
            status="available",
            summary_state="available",
            key_points_state="not_found",
            decisions_state="available",
            action_items_state="available",
            followups_state="not_found",
            risks_state="not_found",
            questions_state="not_found",
            evidence_state="available",
            source_kind="extractive_generator",
            generator_kind="deterministic_extractive",
            generator_version="fixture-share-egress-v1",
            template_key="graf-auto-v1",
            template_version=1,
            content_hash="fixture-share-egress-summary-hash",
            lifecycle_state="active",
            generated_at=datetime.now(UTC),
            revision_state="accepted",
        )
        db.add(outcome_set)
        await db.flush()
        outcome_set.accepted_at = outcome_set.generated_at
        meeting.current_outcome_set_id = outcome_set.id
        slot = MeetingSummarySlot(
            workspace_id=meeting.workspace_id,
            meeting_id=meeting_id,
            template_key="graf-auto-v1",
            current_outcome_set_id=outcome_set.id,
            current_binding_class="verified_complete",
            is_meeting_default=True,
            default_resolution_source="explicit_meeting",
            default_resolution_version="slot-fixture-v1",
            default_resolved_at=datetime.now(UTC),
        )
        db.add(slot)
        db.add(
            MeetingOutcomeItem(
                workspace_id=meeting.workspace_id,
                meeting_id=meeting_id,
                outcome_set_id=outcome_set.id,
                category="summary",
                sequence=0,
                state="available",
                text="Сохранённый итог.",
                truth_label="supported",
                source_refs_json=[
                    {
                        "transcript_segment_id": str(segment.id),
                        "sequence": segment.sequence,
                        "start_seconds": float(segment.start_seconds),
                        "end_seconds": float(segment.end_seconds),
                        "evidence_kind": "segment",
                    }
                ],
            )
        )
        await db.commit()


def test_account_created_notification_failure_cannot_break_committed_acceptance(
    monkeypatch,
) -> None:
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=SimpleNamespace(email_login_delivery_enabled=True),
                temporal_client=object(),
            )
        )
    )

    async def fail_workflow_start(**_kwargs):
        raise RuntimeError("synthetic workflow outage")

    async def fail_status_update(**_kwargs):
        raise RuntimeError("synthetic status-store outage")

    monkeypatch.setattr(browser_routes, "start_account_created_email_workflow", fail_workflow_start)
    monkeypatch.setattr(
        browser_routes,
        "_mark_account_created_email_dispatch_failure",
        fail_status_update,
    )

    asyncio.run(
        browser_routes._dispatch_account_created_email(
            request,
            sessionmaker=object(),
            invitation_id=USER_ID,
            workspace_id=WORKSPACE_ID,
            organization_id=ORG_ID,
            user_id=USER_ID,
        )
    )


def test_enabled_broader_audiences_have_no_dead_share_paths(client) -> None:
    from uuid import UUID

    ready_id = create_ready_meeting(client)
    workspace_user_id = UUID("30000000-0000-0000-0000-000000000321")
    workspace_device_id = UUID("40000000-0000-0000-0000-000000000321")
    add_workspace_user(
        client,
        user_id=workspace_user_id,
        device_id=workspace_device_id,
    )
    settings = client.app.state.settings
    previous = (
        settings.share_workspace_audience_enabled,
        settings.share_team_audience_enabled,
        settings.share_public_links_enabled,
        settings.share_public_links_abuse_gate_approved,
    )
    settings.share_workspace_audience_enabled = True
    settings.share_team_audience_enabled = True
    settings.share_public_links_enabled = True
    settings.share_public_links_abuse_gate_approved = True
    try:
        workspace_share = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares",
            headers=auth_headers(),
            json={
                "audience_type": "workspace",
                "audience_id": str(WORKSPACE_ID),
                "content_scope": "summary_only",
                "can_download": False,
                "can_export": False,
            },
        )
        assert workspace_share.status_code == 201
        assert workspace_share.json()["share_url"] == f"/meetings/{ready_id}"
        assert (
            client.get(
                workspace_share.json()["share_url"],
                headers=auth_headers_for(
                    user_id=workspace_user_id,
                    device_id=workspace_device_id,
                ),
            ).status_code
            == 200
        )

        team_share = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares",
            headers=auth_headers(),
            json={
                "audience_type": "team",
                "audience_id": "50000000-0000-0000-0000-000000000321",
                "content_scope": "summary_only",
                "can_download": False,
                "can_export": False,
            },
        )
        assert team_share.status_code == 409
        assert team_share.json()["code"] == "share_team_audience_unavailable"

        full_public = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares",
            headers=auth_headers(),
            json={
                "audience_type": "link",
                "content_scope": "full_meeting",
                "can_download": False,
                "can_export": False,
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            },
        )
        assert full_public.status_code == 422
        assert full_public.json()["code"] == "public_share_scope_invalid"
    finally:
        (
            settings.share_workspace_audience_enabled,
            settings.share_team_audience_enabled,
            settings.share_public_links_enabled,
            settings.share_public_links_abuse_gate_approved,
        ) = previous


def test_public_link_resolution_does_not_depend_on_process_local_state(client) -> None:
    ready_id = create_ready_meeting(client)
    settings = client.app.state.settings
    previous = settings.share_public_links_enabled
    previous_abuse_gate = settings.share_public_links_abuse_gate_approved
    settings.share_public_links_enabled = True
    settings.share_public_links_abuse_gate_approved = True
    try:
        created = client.post(
            f"/api/v1/cabinet/meetings/{ready_id}/shares",
            headers=auth_headers(),
            json={
                "audience_type": "link",
                "content_scope": "summary_only",
                "can_download": False,
                "can_export": False,
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            },
        )
        assert created.status_code == 201
        share_url = created.json()["share_url"]

        assert client.get(share_url).status_code == 200
        assert client.get(share_url).status_code == 200
        assert client.get(share_url).status_code == 200
    finally:
        settings.share_public_links_enabled = previous
        settings.share_public_links_abuse_gate_approved = previous_abuse_gate
