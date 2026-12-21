from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from twobrain_rec_server.auth.email_delivery import PostalEmailLoginClient
from twobrain_rec_server.cabinet.access import hash_invitation_address, hash_share_token
from twobrain_rec_server.cabinet.summary_autosend import preferences_view, update_preferences
from twobrain_rec_server.cabinet.viral_sharing import (
    claim_pending_invitations_for_user,
    compute_meeting_dedup_key,
    evaluate_viral_autosend_guards,
    extract_summary_teaser,
    filter_calendar_roster_for_sharing,
    find_parallel_user_meeting,
    intervals_overlap_ratio,
)
from twobrain_rec_server.db.models import (
    Meeting,
    MeetingShareGrant,
    MeetingShareInvitation,
    Organization,
    RegisteredDevice,
    UserIdentity,
    Workspace,
)
from twobrain_rec_server.db.models.summary_sharing import (
    PublishedMeetingSummary,
    SummaryDeliveryBatch,
    SummaryRecipientDelivery,
)
from twobrain_rec_server.db.tenant_context import MaintenanceTenantContext, apply_tenant_context
from twobrain_rec_server.workflows.summary_delivery import _coordinate_autosend_dedup


def test_extract_summary_teaser_and_counts():
    projection = {
        "duration_seconds": 2520,
        "protocol": {
            "executive_summary": [
                {"text": "Согласовали запуск пилота с клиентом в январе."},
                {"text": "Бюджет утверждён без изменений."},
            ],
            "decisions": [{"text": "Запуск 15 января"}, {"text": "Ответственный — Анна"}],
            "action_items": [{"task": "Прислать договор"}],
        },
        "summary_sections": [],
    }
    teaser = extract_summary_teaser(projection)
    assert "Согласовали запуск пилота" in teaser["teaser_text"]
    assert teaser["decisions_count"] == 2
    assert teaser["actions_count"] == 1
    assert teaser["duration_label"] == "42 мин"


def test_filter_calendar_roster_respects_mode_bots_and_corporate_domains():
    participants = [
        {"email": "owner@acme.ru", "display_name": "Owner", "participant_kind": "organizer", "response_status": "accepted"},
        {"email": "colleague@acme.ru", "display_name": "Colleague", "participant_kind": "required_attendee", "response_status": "needsAction"},
        {"email": "client@partner.com", "display_name": "Client", "participant_kind": "required_attendee", "response_status": "tentative"},
        {"email": "declined@acme.ru", "display_name": "Declined", "participant_kind": "optional_attendee", "response_status": "declined"},
        {"email": "room1@acme.ru", "display_name": "Room", "participant_kind": "room", "response_status": "accepted"},
        {"email": "fred@fireflies.ai", "display_name": "Fireflies", "participant_kind": "optional_attendee", "response_status": "accepted"},
    ]
    all_list = filter_calendar_roster_for_sharing(
        participants,
        owner_emails={"owner@acme.ru"},
        mode="all_attendees",
    )
    assert [r["email"] for r in all_list] == ["colleague@acme.ru", "client@partner.com"]
    assert all_list[0]["is_external"] is False
    assert all_list[1]["is_external"] is True

    colleagues = filter_calendar_roster_for_sharing(
        participants,
        owner_emails={"owner@acme.ru"},
        mode="colleagues_only",
    )
    assert [r["email"] for r in colleagues] == ["colleague@acme.ru"]


def test_viral_autosend_guards_stop_signals():
    public_event = SimpleNamespace(
        source_deleted_at=None,
        source_status="confirmed",
        privacy_class="public",
        provider_extras_json={},
    )
    ok, reason = evaluate_viral_autosend_guards(
        event=public_event, participants_count=4, duration_seconds=600, teaser_text="Итоги."
    )
    assert ok is True and reason is None

    private_event = SimpleNamespace(
        source_deleted_at=None,
        source_status="confirmed",
        privacy_class="private",
        provider_extras_json={},
    )
    ok, reason = evaluate_viral_autosend_guards(
        event=private_event, participants_count=4, duration_seconds=600, teaser_text="Итоги."
    )
    assert ok is False and reason == "calendar_private"

    ok, reason = evaluate_viral_autosend_guards(
        event=public_event, participants_count=20, duration_seconds=600, teaser_text="Итоги."
    )
    assert ok is False and reason == "too_many_attendees"

    ok, reason = evaluate_viral_autosend_guards(
        event=public_event, participants_count=3, duration_seconds=45, teaser_text="Итоги."
    )
    assert ok is False and reason == "summary_too_short"


def test_dedup_key_and_intervals_overlap():
    now = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
    event = SimpleNamespace(
        ical_uid="event-123@google.com",
        recurrence_instance_id="20261221T100000Z",
        original_start=None,
        starts_at=now,
    )
    key = compute_meeting_dedup_key(event=event, conference_url_hashes=[], started_at=now)
    assert key is not None and key.startswith("ical:")

    # Meeting A: 49 min, Meeting B: 41 min starting 4 min later -> 100% of shorter meeting
    ratio = intervals_overlap_ratio(
        now,
        now + timedelta(minutes=49),
        now + timedelta(minutes=4),
        now + timedelta(minutes=45),
    )
    assert ratio >= 0.99


@pytest.mark.asyncio
async def test_email_teaser_payload():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured["json"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"status": "success", "data": {"message_id": "msg-1"}})

    client = PostalEmailLoginClient(
        api_url="https://postal.test",
        api_key="test-key",
        from_address="noreply@rec.2brain.pro",
        from_name="GRAF",
        transport=httpx.MockTransport(handler),
    )
    await client.send_summary_delivery(
        recipient_email="guest@example.com",
        read_url="https://rec.2brain.pro/share-invitations/tok",
        delivery_key="del-1",
        meeting_title="Синхронизация Q1",
        automatic=True,
        opt_out_url="https://rec.2brain.pro/opt-out/x",
        sender_name="Анна Иванова",
        teaser_text="Договорились с client@partner.com о запуске в январе.",
        decisions_count=2,
        actions_count=3,
        duration_label="35 мин",
        pending_count=3,
        referral_url="https://rec.2brain.pro/r/ref1",
    )
    body = captured["json"]
    from email.header import decode_header, make_header

    decoded_from = str(make_header(decode_header(body["from"])))
    assert "Анна Иванова (через GRAF)" in decoded_from
    assert "Синхронизация Q1" in body["subject"]
    assert "Договорились с [email] о запуске в январе." in body["plain_body"]
    assert "Решений: 2 · Задач: 3" in body["plain_body"]
    assert "уже 3 встречами" in body["plain_body"]
    assert "https://rec.2brain.pro/r/ref1" in body["html_body"]


@pytest.mark.asyncio
async def test_inbox_claim_parallel_meeting_and_batch_dedup(postgres_worker_database_url):
    import asyncio

    from sqlalchemy.pool import NullPool

    from tests.fixtures.postgres_test_database import _run_alembic_upgrade_head

    await asyncio.to_thread(_run_alembic_upgrade_head, postgres_worker_database_url)
    engine = create_async_engine(postgres_worker_database_url, poolclass=NullPool)
    Session = async_sessionmaker(engine, expire_on_commit=False)

    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    org_id = uuid4()
    ws1, ws2 = uuid4(), uuid4()
    u1, u2 = uuid4(), uuid4()
    d1, d2 = uuid4(), uuid4()
    m1, m2 = uuid4(), uuid4()

    async with Session() as db:
        await apply_tenant_context(
            db,
            MaintenanceTenantContext(
                operation_name="summary_delivery_reconciliation",
                actor_id="test",
                reason_category="test",
                feature_area="sharing",
            ),
        )
        db.add(Organization(id=org_id, slug="org", name="Org"))
        await db.flush()
        db.add_all(
            [
                Workspace(id=ws1, organization_id=org_id, slug="ws1", name="WS1"),
                Workspace(id=ws2, organization_id=org_id, slug="ws2", name="WS2"),
                UserIdentity(
                    id=u1,
                    organization_id=org_id,
                    external_subject="sub-1",
                    display_name="Анна",
                ),
                UserIdentity(
                    id=u2,
                    organization_id=org_id,
                    external_subject="sub-2",
                    display_name="Борис",
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                RegisteredDevice(
                    id=d1, workspace_id=ws1, user_id=u1, device_public_id="mac-1"
                ),
                RegisteredDevice(
                    id=d2, workspace_id=ws2, user_id=u2, device_public_id="mac-2"
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                Meeting(
                    id=m1,
                    workspace_id=ws1,
                    created_by_user_id=u1,
                    device_id=d1,
                    local_recording_id="rec-1",
                    title="Планерка",
                    started_at=now,
                    ended_at=now + timedelta(minutes=49),
                    duration_seconds=49 * 60,
                ),
                Meeting(
                    id=m2,
                    workspace_id=ws2,
                    created_by_user_id=u2,
                    device_id=d2,
                    local_recording_id="rec-2",
                    title="Встреча 12:04",
                    started_at=now + timedelta(minutes=4),
                    ended_at=now + timedelta(minutes=45),
                    duration_seconds=41 * 60,
                ),
            ]
        )
        await db.flush()

        # Preferences test
        pref = await update_preferences(
            db,
            workspace_id=ws1,
            owner_user_id=u1,
            expected_version=0,
            auto_share_mode="all_attendees",
            viral_copy_footer_enabled=False,
        )
        assert pref.auto_share_mode == "all_attendees"
        assert pref.viral_copy_footer_enabled is False
        view = await preferences_view(db, workspace_id=ws1, owner_user_id=u1)
        assert view["auto_share_mode"] == "all_attendees"
        assert view["viral_copy_footer_enabled"] is False

        # Pending invitation claim
        inv = MeetingShareInvitation(
            id=uuid4(),
            workspace_id=ws1,
            meeting_id=m1,
            invited_by_user_id=u1,
            normalized_address_hash=hash_invitation_address("boris@acme.ru"),
            encrypted_delivery_address="x",
            encrypted_recipient_address="x",
            token_hash=hash_share_token("tok-claim-1"),
            content_scope="summary_only",
            status="sent",
            expires_at=now + timedelta(days=7),
            read_expires_at=now + timedelta(days=30),
        )
        db.add(inv)
        await db.flush()

        claimed = await claim_pending_invitations_for_user(
            db, user_id=u2, verified_email="boris@acme.ru", now=now
        )
        assert claimed == 1
        grant = await db.get(
            MeetingShareGrant,
            (
                await db.scalars(
                    __import__("sqlalchemy").select(MeetingShareGrant.id)
                )
            ).first(),
        )
        assert grant is not None and grant.grantee_user_id == u2

        # Parallel user meeting detection
        m1_obj = await db.get(Meeting, m1)
        parallel = await find_parallel_user_meeting(
            db, viewer_user_id=u2, source_meeting=m1_obj
        )
        assert parallel is not None
        assert parallel["meeting_id"] == str(m2)
        assert parallel["match_reason"] == "time_overlap"

        # Auto-send batch deduplication
        snap1 = PublishedMeetingSummary(
            id=uuid4(),
            workspace_id=ws1,
            meeting_id=m1,
            owner_user_id=u1,
            source_outcome_id=uuid4(),
            template_key="graf-auto-v1",
            schema_version=1,
            projection_json={"meeting_label": "Планерка", "occurred_at": now.isoformat(), "duration_seconds": 2940, "summary_sections": []},
        )
        snap2 = PublishedMeetingSummary(
            id=uuid4(),
            workspace_id=ws2,
            meeting_id=m2,
            owner_user_id=u2,
            source_outcome_id=uuid4(),
            template_key="graf-auto-v1",
            schema_version=1,
            projection_json={"meeting_label": "Встреча", "occurred_at": now.isoformat(), "duration_seconds": 2460, "summary_sections": []},
        )
        db.add_all([snap1, snap2])
        await db.flush()

        b1_id, b2_id = uuid4(), uuid4()
        db.add_all(
            [
                SummaryDeliveryBatch(
                    id=b1_id,
                    workspace_id=ws1,
                    meeting_id=m1,
                    owner_user_id=u1,
                    published_summary_id=snap1.id,
                    idempotency_key="auto-1",
                    request_fingerprint="fp1",
                    state="pending",
                    automatic=True,
                    dedup_key="ical:same-call",
                    auto_authority_json={"is_organizer": True},
                    scheduled_at=now,
                    deadline_at=now + timedelta(hours=24),
                ),
                SummaryDeliveryBatch(
                    id=b2_id,
                    workspace_id=ws2,
                    meeting_id=m2,
                    owner_user_id=u2,
                    published_summary_id=snap2.id,
                    idempotency_key="auto-2",
                    request_fingerprint="fp2",
                    state="pending",
                    automatic=True,
                    dedup_key="ical:same-call",
                    auto_authority_json={"is_organizer": False},
                    scheduled_at=now,
                    deadline_at=now + timedelta(hours=24),
                ),
            ]
        )
        db.add(
            SummaryRecipientDelivery(
                id=uuid4(),
                workspace_id=ws2,
                batch_id=b2_id,
                normalized_address_hash="h1",
                encrypted_address="e1",
                state="pending",
            )
        )
        await db.commit()

        suppressed = await _coordinate_autosend_dedup(db, workspace_id=ws2, batch_id=b2_id)
        assert suppressed is True
        b2 = await db.get(SummaryDeliveryBatch, b2_id)
        assert b2.state == "cancelled"
        assert b2.failure_code == "deduplicated_by_colleague"
        assert b2.suppressed_by_sender_name == "Анна"

    await engine.dispose()


@pytest.mark.asyncio
async def test_rls_app_role_calendar_isolation_and_cross_org_helpers(
    postgres_worker_database_url,
):
    """Prove non-superuser twobrain_rec_app enforces tenant isolation under shared_with_me_lookup."""
    import asyncio

    from sqlalchemy import select
    from sqlalchemy.pool import NullPool

    from tests.fixtures.postgres_test_database import _run_alembic_upgrade_head
    from tests.integration.test_rls_postgres_policies import _exact_app_role_engine
    from twobrain_rec_server.cabinet.viral_sharing import (
        claim_pending_invitations_for_user,
        find_shared_parallel_meetings_for_owner_meeting,
        resolve_user_display_names,
        resolve_verified_user_by_email,
    )
    from twobrain_rec_server.db.models import (
        CalendarEventSnapshot,
        CalendarSource,
        ExternalCalendar,
        ExternalIdentity,
        RecordingCalendarContextLink,
        WorkspaceMembership,
    )
    from twobrain_rec_server.db.tenant_context import (
        SharedWithMeLookupContext,
        TenantDatabaseContext,
    )

    await asyncio.to_thread(_run_alembic_upgrade_head, postgres_worker_database_url)
    admin_engine = create_async_engine(postgres_worker_database_url, poolclass=NullPool)
    AdminSession = async_sessionmaker(admin_engine, expire_on_commit=False)

    now = datetime.now(UTC)
    org_a, org_b = uuid4(), uuid4()
    ws_a, ws_b = uuid4(), uuid4()
    user_a, user_b = uuid4(), uuid4()
    dev_a, dev_b = uuid4(), uuid4()
    meet_a, meet_b = uuid4(), uuid4()
    src_a, src_b = uuid4(), uuid4()
    cal_a, cal_b = uuid4(), uuid4()
    ev_a, ev_b = uuid4(), uuid4()

    async with AdminSession() as db:
        db.add_all(
            [
                Organization(id=org_a, slug="org-a-rls", name="Org A"),
                Organization(id=org_b, slug="org-b-rls", name="Org B"),
            ]
        )
        await db.flush()
        db.add_all(
            [
                UserIdentity(
                    id=user_a, organization_id=org_a, external_subject="ua", display_name="Алиса"
                ),
                UserIdentity(
                    id=user_b, organization_id=org_b, external_subject="ub", display_name="Борис"
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                Workspace(
                    id=ws_a,
                    organization_id=org_a,
                    slug="wsa",
                    name="WSA",
                    kind="personal",
                    owner_user_id=user_a,
                ),
                Workspace(
                    id=ws_b,
                    organization_id=org_b,
                    slug="wsb",
                    name="WSB",
                    kind="personal",
                    owner_user_id=user_b,
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                WorkspaceMembership(workspace_id=ws_a, user_id=user_a, role="owner", status="active"),
                WorkspaceMembership(workspace_id=ws_b, user_id=user_b, role="owner", status="active"),
                ExternalIdentity(
                    id=uuid4(),
                    user_id=user_a,
                    provider="email_code",
                    provider_subject="alice@org-a.ru",
                    email="alice@org-a.ru",
                    is_verified=True,
                    is_active=True,
                ),
                ExternalIdentity(
                    id=uuid4(),
                    user_id=user_b,
                    provider="email_code",
                    provider_subject="boris@org-b.ru",
                    email="boris@org-b.ru",
                    is_verified=True,
                    is_active=True,
                ),
                RegisteredDevice(id=dev_a, workspace_id=ws_a, user_id=user_a, device_public_id="da"),
                RegisteredDevice(id=dev_b, workspace_id=ws_b, user_id=user_b, device_public_id="db"),
            ]
        )
        await db.flush()
        db.add_all(
            [
                Meeting(
                    id=meet_a,
                    workspace_id=ws_a,
                    created_by_user_id=user_a,
                    device_id=dev_a,
                    local_recording_id="ra",
                    title="Звонок Алисы",
                    started_at=now - timedelta(minutes=45),
                    ended_at=now - timedelta(minutes=5),
                    duration_seconds=2400,
                ),
                Meeting(
                    id=meet_b,
                    workspace_id=ws_b,
                    created_by_user_id=user_b,
                    device_id=dev_b,
                    local_recording_id="rb",
                    title="Секретный звонок Бориса",
                    started_at=now - timedelta(minutes=42),
                    ended_at=now - timedelta(minutes=4),
                    duration_seconds=2280,
                ),
                CalendarSource(
                    id=src_a,
                    workspace_id=ws_a,
                    owner_user_id=user_a,
                    provider_family="google_calendar",
                    auth_mode="oauth",
                ),
                CalendarSource(
                    id=src_b,
                    workspace_id=ws_b,
                    owner_user_id=user_b,
                    provider_family="google_calendar",
                    auth_mode="oauth",
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                ExternalCalendar(
                    id=cal_a,
                    calendar_source_id=src_a,
                    workspace_id=ws_a,
                    provider_calendar_id="primary-a",
                    display_label="A",
                    selected=True,
                ),
                ExternalCalendar(
                    id=cal_b,
                    calendar_source_id=src_b,
                    workspace_id=ws_b,
                    provider_calendar_id="primary-b",
                    display_label="B",
                    selected=True,
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                CalendarEventSnapshot(
                    id=ev_a,
                    workspace_id=ws_a,
                    calendar_source_id=src_a,
                    external_calendar_id=cal_a,
                    ical_uid="shared-call@ical",
                    starts_at=now - timedelta(minutes=45),
                    ends_at=now,
                    title="Событие Алисы",
                ),
                CalendarEventSnapshot(
                    id=ev_b,
                    workspace_id=ws_b,
                    calendar_source_id=src_b,
                    external_calendar_id=cal_b,
                    ical_uid="shared-call@ical",
                    starts_at=now - timedelta(minutes=45),
                    ends_at=now,
                    title="Личное событие Бориса",
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                RecordingCalendarContextLink(
                    id=uuid4(),
                    workspace_id=ws_a,
                    meeting_id=meet_a,
                    calendar_event_snapshot_id=ev_a,
                    context_state="matched_auto",
                ),
                RecordingCalendarContextLink(
                    id=uuid4(),
                    workspace_id=ws_b,
                    meeting_id=meet_b,
                    calendar_event_snapshot_id=ev_b,
                    context_state="matched_auto",
                ),
                MeetingShareInvitation(
                    id=uuid4(),
                    workspace_id=ws_b,
                    meeting_id=meet_b,
                    invited_by_user_id=user_b,
                    normalized_address_hash=hash_invitation_address("alice@org-a.ru"),
                    encrypted_delivery_address="x",
                    encrypted_recipient_address="x",
                    token_hash=hash_share_token("rls-claim-tok"),
                    content_scope="summary_only",
                    status="sent",
                    expires_at=now + timedelta(days=7),
                    read_expires_at=now + timedelta(days=30),
                ),
            ]
        )
        await db.commit()

    try:
        async with _exact_app_role_engine(postgres_worker_database_url) as app_engine:
            AppSession = async_sessionmaker(app_engine, expire_on_commit=False)
            async with AppSession() as app_db:
                # 1. Under shared_with_me_lookup as user_a, user_b's calendar snapshot MUST be invisible!
                await apply_tenant_context(app_db, SharedWithMeLookupContext(user_id=user_a))
                visible_events = list(await app_db.scalars(select(CalendarEventSnapshot.id)))
                assert visible_events == [ev_a], f"Cross-tenant calendar leak: {visible_events}"

                # 2. Cross-org helpers work under non-superuser twobrain_rec_app
                await apply_tenant_context(
                    app_db,
                    TenantDatabaseContext(
                        organization_id=org_a,
                        workspace_id=ws_a,
                        user_id=user_a,
                        context_kind="request",
                    ),
                )
                resolved_b = await resolve_verified_user_by_email(app_db, "boris@org-b.ru")
                assert resolved_b == user_b
                names = await resolve_user_display_names(app_db, [user_a, user_b])
                assert names[user_b] == "Борис"

                # 3. Claim pending cross-org invitation under twobrain_rec_app
                claimed = await claim_pending_invitations_for_user(
                    app_db, user_id=user_a, verified_email="alice@org-a.ru", now=now
                )
                assert claimed == 1
                await app_db.commit()

                # 4. Reverse parallel cross-link on Alice's own meeting shows Boris's shared recording!
                await apply_tenant_context(
                    app_db,
                    TenantDatabaseContext(
                        organization_id=org_a,
                        workspace_id=ws_a,
                        user_id=user_a,
                        context_kind="request",
                    ),
                )
                alice_meeting = await app_db.get(Meeting, meet_a)
                reverse_links = await find_shared_parallel_meetings_for_owner_meeting(
                    app_db,
                    viewer_user_id=user_a,
                    owner_meeting=alice_meeting,
                )
                assert len(reverse_links) == 1
                assert reverse_links[0]["sender_name"] == "Борис"
                assert reverse_links[0]["meeting_id"] == str(meet_b)

                # 5. Cross-org recipient sees meeting in list_shared_with_me_meetings (proves metadata_json + _share_grant_recipient_is_valid!)
                from twobrain_rec_server.auth.context import TenantScope
                from twobrain_rec_server.cabinet.queries import list_shared_with_me_meetings
                from twobrain_rec_server.cabinet.viral_sharing import (
                    hide_shared_grant_for_recipient,
                )

                alice_scope = TenantScope(
                    organization_id=org_a,
                    workspace_id=ws_a,
                    user_id=user_a,
                    device_id=dev_a,
                )
                shared_items = await list_shared_with_me_meetings(
                    AppSession,
                    recipient_scope=alice_scope,
                    embedded=True,
                )
                assert len(shared_items) == 1
                assert shared_items[0].sender_label == "Борис"
                assert shared_items[0].parallel_meeting_href == f"/desktop/meetings/{meet_a}"

                # 6. Prove shared_with_me_lookup CANNOT escalate content_scope via direct UPDATE, while narrow hide helper works!
                from uuid import UUID

                from sqlalchemy import update

                await apply_tenant_context(app_db, SharedWithMeLookupContext(user_id=user_a))
                escalation = await app_db.execute(
                    update(MeetingShareGrant)
                    .where(MeetingShareGrant.id == UUID(shared_items[0].grant_id))
                    .values(content_scope="full_meeting")
                )
                assert escalation.rowcount == 0
                hidden_ok = await hide_shared_grant_for_recipient(
                    app_db,
                    workspace_id=ws_b,
                    grant_id=UUID(shared_items[0].grant_id),
                    user_id=user_a,
                )
                assert hidden_ok is True
                await app_db.commit()

                after_hide = await list_shared_with_me_meetings(
                    AppSession,
                    recipient_scope=alice_scope,
                )
                assert len(after_hide) == 0
    finally:
        await admin_engine.dispose()


def test_http_viral_sharing_end_to_end(client, tmp_path):
    """End-to-end HTTP proof: send-all, referral cookie, cold summary read, prefilled signup, mismatch & hide."""
    import asyncio
    from uuid import UUID

    from cryptography.fernet import Fernet
    from sqlalchemy import select

    from tests.contract.test_ingest_openapi_contract import auth_headers
    from tests.fakes.auth_contexts import USER_ID, WORKSPACE_ID
    from tests.fixtures.cabinet import create_ready_meeting
    from tests.fixtures.cabinet_access import add_workspace_user, auth_headers_for
    from tests.integration.test_recording_share_public_link import _seed_external_full_summary
    from twobrain_rec_server.db.models import (
        CalendarEventSnapshot,
        CalendarParticipant,
        CalendarSource,
        ExternalCalendar,
        ExternalIdentity,
        RecordingCalendarContextLink,
    )
    from twobrain_rec_server.workflows.summary_delivery import deliver_summary_batch

    key_file = tmp_path / "sharing.key"
    key_file.write_bytes(Fernet.generate_key())
    ref_secret = tmp_path / "referral.secret"
    ref_secret.write_text("test-referral-secret-0123456789abcdef", encoding="utf-8")

    settings = client.app.state.settings
    settings.credential_encryption_key_file = key_file
    settings.billing_checkout_enabled = True
    settings.billing_referral_secret_file = ref_secret
    settings.share_public_links_enabled = True
    settings.share_public_links_abuse_gate_approved = True
    settings.share_external_invitations_enabled = True
    settings.public_base_url = "https://graf.example.test"

    meeting_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, meeting_id))
    m_uuid = UUID(str(meeting_id))

    other_user_id, other_device_id = uuid4(), uuid4()
    add_workspace_user(
        client,
        user_id=other_user_id,
        device_id=other_device_id,
        display_name="Другой Пользователь",
    )

    async def seed_calendar():
        from twobrain_rec_server.billing.referrals import (
            create_referral_token,
            referral_token_hash,
        )
        from twobrain_rec_server.db.models import ReferralLink

        now = datetime.now(UTC)
        async with client.app.state.db_sessionmaker() as db:
            tok = create_referral_token(
                user_id=USER_ID,
                workspace_id=WORKSPACE_ID,
                secret=ref_secret.read_text(encoding="utf-8").strip(),
            )
            db.add(
                ReferralLink(
                    id=uuid4(),
                    workspace_id=WORKSPACE_ID,
                    inviter_user_id=USER_ID,
                    token_hash=referral_token_hash(tok),
                    campaign_version="referral-v1",
                    state="active",
                    expires_at=now + timedelta(days=30),
                )
            )
            src_id, cal_id, ev_id = uuid4(), uuid4(), uuid4()
            db.add(
                CalendarSource(
                    id=src_id,
                    workspace_id=WORKSPACE_ID,
                    owner_user_id=USER_ID,
                    provider_family="yandex_caldav",
                    auth_mode="app_password",
                    connection_state="active",
                )
            )
            await db.flush()
            db.add(
                ExternalCalendar(
                    id=cal_id,
                    calendar_source_id=src_id,
                    workspace_id=WORKSPACE_ID,
                    provider_calendar_id="cal-1",
                    display_label="Рабочий",
                    selected=True,
                    visibility="available",
                )
            )
            await db.flush()
            db.add(
                CalendarEventSnapshot(
                    id=ev_id,
                    workspace_id=WORKSPACE_ID,
                    calendar_source_id=src_id,
                    external_calendar_id=cal_id,
                    ical_uid="e2e-viral@graf",
                    source_status="confirmed",
                    privacy_class="public",
                    starts_at=now - timedelta(minutes=30),
                    ends_at=now,
                    title="Демо продукта",
                )
            )
            await db.flush()
            existing_m1_link = await db.scalar(
                select(RecordingCalendarContextLink).where(
                    RecordingCalendarContextLink.workspace_id == WORKSPACE_ID,
                    RecordingCalendarContextLink.meeting_id == m_uuid,
                )
            )
            if existing_m1_link is None:
                db.add(
                    RecordingCalendarContextLink(
                        id=uuid4(),
                        workspace_id=WORKSPACE_ID,
                        meeting_id=m_uuid,
                        calendar_event_snapshot_id=ev_id,
                        context_state="matched_auto",
                    )
                )
            else:
                existing_m1_link.calendar_event_snapshot_id = ev_id
                existing_m1_link.context_state = "matched_auto"
            db.add(
                CalendarParticipant(
                    id=uuid4(),
                    calendar_event_snapshot_id=ev_id,
                    workspace_id=WORKSPACE_ID,
                    participant_kind="required_attendee",
                    response_status="accepted",
                    email="guest@partner.com",
                    display_name="Гость Партнёра",
                )
            )
            # Ensure owner has a verified email so self-filtering is exercised
            has_owner_email = await db.scalar(
                select(ExternalIdentity.id).where(ExternalIdentity.user_id == USER_ID)
            )
            if not has_owner_email:
                db.add(
                    ExternalIdentity(
                        id=uuid4(),
                        user_id=USER_ID,
                        provider="email_code",
                        provider_subject="owner@acme.ru",
                        email="owner@acme.ru",
                        is_verified=True,
                        is_active=True,
                    )
                )
            db.add(
                ExternalIdentity(
                    id=uuid4(),
                    user_id=other_user_id,
                    provider="email_code",
                    provider_subject="mismatch@acme.ru",
                    email="mismatch@acme.ru",
                    is_verified=True,
                    is_active=True,
                )
            )
            await db.commit()

    asyncio.run(seed_calendar())

    # 1. Attendees endpoint
    att_resp = client.get(
        f"/api/v1/cabinet/meetings/{meeting_id}/summary-sharing/attendees",
        headers=auth_headers(),
    )
    assert att_resp.status_code == 200, att_resp.text
    att_json = att_resp.json()
    assert [a["email"] for a in att_json["attendees"]] == ["guest@partner.com"]

    # 2. 1-click Send All
    send_resp = client.post(
        f"/api/v1/cabinet/meetings/{meeting_id}/summary-sharing/send-all",
        headers=auth_headers(),
        json={"template_key": "graf-auto-v1", "idempotency_key": "e2e-send-all-1"},
    )
    assert send_resp.status_code == 200, send_resp.text
    batch_id = UUID(send_resp.json()["batch_id"])

    sent_payloads = []

    class FakeMail:
        async def send_summary_delivery(self, **kwargs):
            sent_payloads.append(kwargs)
            return "msg-e2e-1"

    asyncio.run(
        deliver_summary_batch(
            client.app.state.db_sessionmaker,
            settings=settings,
            workspace_id=WORKSPACE_ID,
            batch_id=batch_id,
            mail_client=FakeMail(),
        )
    )
    assert len(sent_payloads) == 1
    mail = sent_payloads[0]
    assert mail["recipient_email"] == "guest@partner.com"
    assert mail["referral_url"] and "/r/r1_" in mail["referral_url"]

    # 3. Cold anonymous GET on /share-invitations/{token}: instant summary + referral cookie + prefilled signup CTA
    share_path = mail["read_url"].split("https://graf.example.test")[-1]
    cold = client.get(share_path)
    assert cold.status_code == 200, cold.text
    assert "Сохранить как guest@partner.com" in cold.text
    assert "graf_referral_token" in cold.cookies
    assert "mode=email" in cold.text and "email=guest%40partner.com" in cold.text

    # 4. Signup page pre-fills email input
    signup = client.get("/sign-up?mode=email&email=guest%40partner.com&next=/shared-with-me")
    assert signup.status_code == 200
    assert 'value="guest@partner.com"' in signup.text

    # 5. Mismatch logged-in user sees reconciliation banner and can request access
    mismatch_headers = auth_headers_for(
        user_id=other_user_id,
        device_id=other_device_id,
    )
    mismatch_page = client.get(share_path, headers=mismatch_headers)
    assert mismatch_page.status_code == 200
    assert "data-email-mismatch-banner" in mismatch_page.text
    assert "/settings/account/email-link/start" in mismatch_page.text

    token_part = share_path.split("/share-invitations/")[1].split("?")[0]
    req_access = client.post(
        f"/api/v1/cabinet/share-invitations/{token_part}/request-access?workspace_id={WORKSPACE_ID}",
        headers=mismatch_headers,
    )
    assert req_access.status_code == 200, req_access.text
    assert req_access.json()["requested"] is True


def test_global_autosend_guard_and_suppress_auto(client, tmp_path):
    """Global auto_share_mode schedules batch, passes guard_auto_batch, and cancels on suppress-auto."""
    import asyncio
    from uuid import UUID

    from cryptography.fernet import Fernet
    from sqlalchemy import select

    from tests.contract.test_ingest_openapi_contract import auth_headers
    from tests.fakes.auth_contexts import USER_ID, WORKSPACE_ID
    from tests.fixtures.cabinet import create_ready_meeting
    from tests.integration.test_recording_share_public_link import _seed_external_full_summary
    from twobrain_rec_server.cabinet.summary_autosend import (
        guard_auto_batch,
        list_autosend_readiness_candidates,
        reconcile_meeting_autosend,
    )
    from twobrain_rec_server.db.models import (
        CalendarEventSnapshot,
        CalendarParticipant,
        CalendarSource,
        ExternalCalendar,
        RecordingCalendarContextLink,
    )

    key_file = tmp_path / "sharing.key"
    key_file.write_bytes(Fernet.generate_key())
    settings = client.app.state.settings
    settings.credential_encryption_key_file = key_file
    settings.share_external_invitations_enabled = True
    settings.public_base_url = "https://graf.example.test"

    meeting2_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, meeting2_id))
    m2_uuid = UUID(str(meeting2_id))

    async def verify_global_autosend():
        now = datetime.now(UTC)
        async with client.app.state.db_sessionmaker() as db:
            m2_row = await db.get(Meeting, m2_uuid)
            m2_row.duration_seconds = 900
            m2_row.ended_at = now
            src_id, cal_id, ev_id = uuid4(), uuid4(), uuid4()
            db.add(
                CalendarSource(
                    id=src_id,
                    workspace_id=WORKSPACE_ID,
                    owner_user_id=USER_ID,
                    provider_family="yandex_caldav",
                    auth_mode="app_password",
                    connection_state="active",
                )
            )
            await db.flush()
            db.add(
                ExternalCalendar(
                    id=cal_id,
                    calendar_source_id=src_id,
                    workspace_id=WORKSPACE_ID,
                    provider_calendar_id="cal-auto",
                    display_label="Рабочий",
                    selected=True,
                    visibility="available",
                )
            )
            await db.flush()
            db.add(
                CalendarEventSnapshot(
                    id=ev_id,
                    workspace_id=WORKSPACE_ID,
                    calendar_source_id=src_id,
                    external_calendar_id=cal_id,
                    ical_uid="global-auto@graf",
                    source_status="confirmed",
                    privacy_class="public",
                    starts_at=now - timedelta(minutes=30),
                    ends_at=now,
                    title="Авто-синк",
                )
            )
            await db.flush()
            existing_link = await db.scalar(
                select(RecordingCalendarContextLink).where(
                    RecordingCalendarContextLink.workspace_id == WORKSPACE_ID,
                    RecordingCalendarContextLink.meeting_id == m2_uuid,
                )
            )
            if existing_link is None:
                db.add(
                    RecordingCalendarContextLink(
                        id=uuid4(),
                        workspace_id=WORKSPACE_ID,
                        meeting_id=m2_uuid,
                        calendar_event_snapshot_id=ev_id,
                        context_state="matched_auto",
                    )
                )
            else:
                existing_link.calendar_event_snapshot_id = ev_id
                existing_link.context_state = "matched_auto"
            db.add(
                CalendarParticipant(
                    id=uuid4(),
                    calendar_event_snapshot_id=ev_id,
                    workspace_id=WORKSPACE_ID,
                    participant_kind="required_attendee",
                    response_status="accepted",
                    email="guest@partner.com",
                    display_name="Гость",
                )
            )
            await update_preferences(
                db,
                workspace_id=WORKSPACE_ID,
                owner_user_id=USER_ID,
                expected_version=0,
                auto_share_mode="all_attendees",
                now=now - timedelta(hours=1),
            )
            await db.commit()

            candidates = await list_autosend_readiness_candidates(db)
            assert (WORKSPACE_ID, m2_uuid) in candidates

            auto_batch = await reconcile_meeting_autosend(
                db,
                settings=settings,
                workspace_id=WORKSPACE_ID,
                meeting_id=m2_uuid,
                now=now,
            )
            assert auto_batch is not None
            assert auto_batch.automatic is True
            assert auto_batch.auto_rule_id is None
            assert (auto_batch.auto_authority_json or {}).get("global_auto") is True
            # Full 5-minute cancel window is always preserved!
            assert auto_batch.scheduled_at >= now + timedelta(minutes=4, seconds=55)
            await db.commit()

            guard_due = await guard_auto_batch(
                db,
                batch=auto_batch,
                now=auto_batch.scheduled_at + timedelta(seconds=1),
                settings=settings,
            )
            assert guard_due.allowed is True, guard_due.reason_code

            # Narrowing mode to colleagues_only blocks external guest recipient!
            recip = await db.scalar(
                select(SummaryRecipientDelivery).where(
                    SummaryRecipientDelivery.batch_id == auto_batch.id
                )
            )
            await update_preferences(
                db,
                workspace_id=WORKSPACE_ID,
                owner_user_id=USER_ID,
                expected_version=1,
                auto_share_mode="colleagues_only",
                now=now,
            )
            await db.commit()
            guard_narrowed = await guard_auto_batch(
                db,
                batch=auto_batch,
                recipient=recip,
                now=auto_batch.scheduled_at + timedelta(seconds=1),
                settings=settings,
            )
            assert guard_narrowed.allowed is False
            assert guard_narrowed.reason_code == "recipient_excluded_by_mode"

    asyncio.run(verify_global_autosend())

    sup_resp = client.post(
        f"/api/v1/cabinet/meetings/{meeting2_id}/summary-sharing/suppress-auto",
        headers=auth_headers(),
    )
    assert sup_resp.status_code == 200
    assert sup_resp.json()["suppressed"] is True
