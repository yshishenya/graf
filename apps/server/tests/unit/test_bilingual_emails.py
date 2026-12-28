from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from email.header import decode_header, make_header
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlparse
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.exc import DBAPIError

from twobrain_rec_server.auth.email_delivery import (
    PostalEmailLoginClient,
    send_account_created_email,
    send_email_login_code,
    send_meeting_invitation,
    send_workspace_invitation_review_notice,
)
from twobrain_rec_server.billing.notifications import (
    BillingNotification,
    build_notification,
    notification_copy,
    render_billing_notification_email,
)
from twobrain_rec_server.billing.purchases import PurchaseError
from twobrain_rec_server.billing.refund_email import (
    build_question_mailto,
    build_refund_mailto,
)
from twobrain_rec_server.billing.storage_selection_notifications import (
    enqueue_storage_selection_notice,
)
from twobrain_rec_server.domain.languages import (
    reset_ui_locale_context,
    set_ui_locale_context,
)
from twobrain_rec_server.notifications.inbox import (
    COPY,
    authorized_card,
    default_meeting_title,
    localize_notification_card,
    notification_action_label,
    notification_category_label,
    notification_inbox_copy,
)

CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
YO_RE = re.compile(r"[Ёё]")

# Existing unit/integration tests pin exact Russian strings containing 'ё' on
# these legacy billing notification kinds (see tests/unit/test_billing_notifications.py).
_LEGACY_RU_YO_PINNED_KINDS = frozenset(
    {
        BillingNotification.STORAGE_SELECTION_CHANGED,
        BillingNotification.STORAGE_THRESHOLD,
        BillingNotification.RENEWAL_UPCOMING,
        BillingNotification.FAIR_USE_REVIEW,
        BillingNotification.SERVICE_RECONCILIATION,
        BillingNotification.AUTORENEWAL_DISABLED,
        BillingNotification.RENEWAL_UNKNOWN,
        BillingNotification.RENEWAL_METHOD_REQUIRED,
        BillingNotification.TRANSIENT_PURGE_INCIDENT,
    }
)


def _assert_no_cyrillic(text: str, *, label: str = "") -> None:
    match = CYRILLIC_RE.search(text)
    assert match is None, f"Unexpected Cyrillic in EN {label}: {text!r}"


def _assert_no_yo(text: str, *, label: str = "") -> None:
    match = YO_RE.search(text)
    assert match is None, f"Unexpected 'ё'/'Ё' in RU {label}: {text!r}"


def _make_capture_client() -> tuple[PostalEmailLoginClient, list[dict[str, object]]]:
    sent: list[dict[str, object]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"status": "success", "data": {"messages": {"a": {"id": "msg-1"}}}})

    client = PostalEmailLoginClient(
        api_url="http://postal-web:5000",
        api_key="postal-test-key",
        from_address="no-reply@rec.2brain.pro",
        from_name="GRAF",
        transport=httpx.MockTransport(handler),
    )
    return client, sent


def _decoded_header(raw: str) -> str:
    return str(make_header(decode_header(raw)))


# ---------------------------------------------------------------------------
# 1. All 6 Auth / Account / Sharing Emails in auth/email_delivery.py
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("ttl_seconds,expected_en_unit", [(60, "1 minute"), (900, "15 minutes")])
async def test_auth_email_1_login_code_bilingual(ttl_seconds: int, expected_en_unit: str) -> None:
    client, sent = _make_capture_client()

    await client.send_login_code(
        recipient_email="alex@example.test",
        code="654321",
        ttl_seconds=ttl_seconds,
        locale="ru-RU",
    )
    await client.send_login_code(
        recipient_email="alex@example.test",
        code="654321",
        ttl_seconds=ttl_seconds,
        locale="en-US",
    )

    ru, en = sent
    assert '<html lang="ru">' in str(ru["html_body"])
    assert ru["subject"] == "Код входа в GRAF"
    assert "654321" in str(ru["plain_body"])
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_yo(str(ru[part]), label=f"login_code.{part}")

    assert '<html lang="en">' in str(en["html_body"])
    assert expected_en_unit in str(en["plain_body"])
    assert expected_en_unit in str(en["html_body"])
    assert "654321" in str(en["plain_body"])
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_cyrillic(str(en[part]), label=f"login_code.{part}")
    _assert_no_cyrillic(_decoded_header(str(en["from"])), label="login_code.from")


@pytest.mark.anyio
async def test_auth_email_2_workspace_invitation_review_bilingual() -> None:
    client, sent = _make_capture_client()

    await client.send_workspace_invitation_review_notice(
        recipient_email="alex@example.test",
        locale="ru-RU",
    )
    await client.send_workspace_invitation_review_notice(
        recipient_email="alex@example.test",
        locale="en-US",
    )

    ru, en = sent
    assert '<html lang="ru">' in str(ru["html_body"])
    assert ru["subject"] == "Приглашение в команду GRAF"
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_yo(str(ru[part]), label=f"workspace_invite.{part}")

    assert '<html lang="en">' in str(en["html_body"])
    assert "confirmation" in str(en["plain_body"]).lower()
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_cyrillic(str(en[part]), label=f"workspace_invite.{part}")


@pytest.mark.anyio
@pytest.mark.parametrize("content_scope", ["summary_only", "full_meeting"])
async def test_auth_email_3_meeting_invitation_bilingual(content_scope: str) -> None:
    client, sent = _make_capture_client()
    occurred = datetime(2026, 7, 23, 10, 0, tzinfo=UTC)
    expires = occurred + timedelta(days=7)

    for locale in ("ru-RU", "en-US"):
        await client.send_meeting_invitation(
            recipient_email="guest@example.test",
            acceptance_url="https://graf.example.test/share-invitations/synthetic-token",
            delivery_key="del-inv-1",
            content_scope=content_scope,
            inviter_name="Alex",
            meeting_title="Weekly Sync",
            occurred_at=occurred,
            duration_seconds=4500,
            expires_at=expires,
            locale=locale,
        )
    # Also exercise fallback labels when inviter_name / meeting_title are None
    await client.send_meeting_invitation(
        recipient_email="guest@example.test",
        acceptance_url="https://graf.example.test/share-invitations/synthetic-token",
        delivery_key="del-inv-2",
        content_scope=content_scope,
        inviter_name=None,
        meeting_title=None,
        duration_seconds=900,
        locale="en-US",
    )

    ru, en, en_fallback = sent
    assert '<html lang="ru">' in str(ru["html_body"])
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_yo(str(ru[part]), label=f"meeting_invitation.{content_scope}.{part}")

    for msg in (en, en_fallback):
        assert '<html lang="en">' in str(msg["html_body"])
        assert "Open GRAF" in str(msg["html_body"])
        assert "guest@example.test" not in str(msg["plain_body"])
        assert "audio" not in str(msg["html_body"]).lower()
        assert "download" not in str(msg["plain_body"]).lower()
        assert "export" not in str(msg["plain_body"]).lower()
        for part in ("subject", "plain_body", "html_body"):
            _assert_no_cyrillic(str(msg[part]), label=f"meeting_invitation.{content_scope}.{part}")
    assert "1 h 15 min" in str(en["plain_body"])
    assert "Jul 23, 2026, 10:00 UTC" in str(en["plain_body"])
    assert "15 min" in str(en_fallback["plain_body"])
    assert "A GRAF user" in str(en_fallback["plain_body"])


@pytest.mark.anyio
@pytest.mark.parametrize("content_scope", ["summary_only", "full_meeting"])
async def test_auth_email_4_account_created_bilingual(content_scope: str) -> None:
    client, sent = _make_capture_client()

    for locale in ("ru-RU", "en-US"):
        await client.send_account_created_email(
            recipient_email="alex@example.test",
            meeting_title="Weekly Sync",
            content_scope=content_scope,
            graf_url="https://graf.example.test/meetings",
            settings_url="https://graf.example.test/settings",
            delivery_key="acct-created-1",
            locale=locale,
        )
    # Also verify fallback title + malformed address masking in EN
    await client.send_account_created_email(
        recipient_email="invalid-address",
        meeting_title=None,
        content_scope=content_scope,
        graf_url="https://graf.example.test/meetings",
        settings_url="https://graf.example.test/settings",
        delivery_key="acct-created-2",
        locale="en-US",
    )

    ru, en, en_fallback = sent
    assert '<html lang="ru">' in str(ru["html_body"])
    assert ru["subject"] == "Ваш аккаунт GRAF создан"
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_yo(str(ru[part]), label=f"account_created.{content_scope}.{part}")

    for msg in (en, en_fallback):
        assert '<html lang="en">' in str(msg["html_body"])
        assert "Open GRAF" in str(msg["html_body"])
        assert "Open account settings" in str(msg["html_body"])
        for part in ("subject", "plain_body", "html_body"):
            _assert_no_cyrillic(str(msg[part]), label=f"account_created.{content_scope}.{part}")
    assert "a***@example.test" in str(en["plain_body"])
    assert "alex@example.test" not in str(en["plain_body"])
    assert "your email address" in str(en_fallback["plain_body"])


@pytest.mark.anyio
async def test_auth_email_5_summary_delivery_bilingual_and_duration_translation() -> None:
    client, sent = _make_capture_client()

    for locale in ("ru-RU", "en-US"):
        await client.send_summary_delivery(
            recipient_email="guest@example.test",
            read_url="https://graf.example.test/share-invitations/tok",
            delivery_key="sum-1",
            meeting_title="Weekly Sync",
            automatic=True,
            opt_out_url="https://graf.example.test/opt-out/x",
            sender_name="Alex",
            teaser_text="Agreed with partner@example.test to ship on Friday.",
            decisions_count=2,
            actions_count=3,
            duration_label="1 ч 15 мин",
            pending_count=3,
            referral_url="https://graf.example.test/r/ref1",
            locale=locale,
        )
    # Also test without sender_name and with Russian minutes duration
    await client.send_summary_delivery(
        recipient_email="guest@example.test",
        read_url="https://graf.example.test/share-invitations/tok",
        delivery_key="sum-2",
        meeting_title="",
        sender_name=None,
        duration_label="35 мин",
        locale="en-US",
    )

    ru, en, en_minimal = sent
    assert '<html lang="ru">' in str(ru["html_body"])
    assert "Alex (через GRAF)" in _decoded_header(str(ru["from"]))
    assert "1 ч 15 мин" in str(ru["plain_body"])
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_yo(str(ru[part]), label=f"summary_delivery.{part}")

    assert '<html lang="en">' in str(en["html_body"])
    assert "Alex (via GRAF)" in _decoded_header(str(en["from"]))
    assert "1 h 15 min" in str(en["plain_body"])
    assert "Decisions: 2 · Action items: 3" in str(en["plain_body"])
    assert "Agreed with [email] to ship on Friday." in str(en["plain_body"])
    assert "Unsubscribe from automatic emails" in str(en["html_body"])
    for msg in (en, en_minimal):
        assert '<html lang="en">' in str(msg["html_body"])
        _assert_no_cyrillic(_decoded_header(str(msg["from"])), label="summary_delivery.from")
        for part in ("subject", "plain_body", "html_body"):
            _assert_no_cyrillic(str(msg[part]), label=f"summary_delivery.{part}")
    assert "35 min" in str(en_minimal["plain_body"])


@pytest.mark.anyio
async def test_auth_email_6_share_access_request_bilingual() -> None:
    client, sent = _make_capture_client()

    for locale in ("ru-RU", "en-US"):
        await client.send_share_access_request_notification(
            owner_email="owner@example.test",
            requester_email="alex@example.test",
            meeting_title="Weekly Sync",
            meeting_url="https://graf.example.test/meetings/m-1",
            locale=locale,
        )

    ru, en = sent
    assert '<html lang="ru">' in str(ru["html_body"])
    assert "Запрос доступа" in str(ru["subject"])
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_yo(str(ru[part]), label=f"share_access_request.{part}")

    assert '<html lang="en">' in str(en["html_body"])
    assert "Access request" in str(en["subject"])
    assert "a***@example.test" in str(en["plain_body"])
    for part in ("subject", "plain_body", "html_body"):
        _assert_no_cyrillic(str(en[part]), label=f"share_access_request.{part}")


@pytest.mark.anyio
async def test_auth_email_contextvar_locale_default_and_module_wrappers(monkeypatch: pytest.MonkeyPatch) -> None:
    client, sent = _make_capture_client()
    monkeypatch.setattr(PostalEmailLoginClient, "from_settings", classmethod(lambda cls, _settings: client))
    settings = SimpleNamespace(email_login_delivery_enabled=True)

    tokens = set_ui_locale_context("en-US")
    try:
        await send_email_login_code(
            settings=settings,  # type: ignore[arg-type]
            recipient_email="alex@example.test",
            code="111222",
            ttl_seconds=600,
        )
        await send_workspace_invitation_review_notice(
            settings=settings,  # type: ignore[arg-type]
            recipient_email="alex@example.test",
        )
        await send_meeting_invitation(
            settings=settings,  # type: ignore[arg-type]
            recipient_email="alex@example.test",
            acceptance_url="https://graf.example.test/share-invitations/tok",
            delivery_key="k1",
            meeting_title="Weekly Sync",
        )
        await send_account_created_email(
            settings=settings,  # type: ignore[arg-type]
            recipient_email="alex@example.test",
            meeting_title="Weekly Sync",
            graf_url="https://graf.example.test/meetings",
            settings_url="https://graf.example.test/settings",
            delivery_key="k2",
        )
    finally:
        reset_ui_locale_context(tokens)

    assert len(sent) == 4
    for idx, msg in enumerate(sent):
        assert '<html lang="en">' in str(msg["html_body"]), f"Wrapper {idx} missing lang=en"
        for part in ("subject", "plain_body", "html_body"):
            _assert_no_cyrillic(str(msg[part]), label=f"wrapper[{idx}].{part}")


# ---------------------------------------------------------------------------
# 2. All 21 Billing / Storage / Referral / Fair-Use Emails in billing/notifications.py
# ---------------------------------------------------------------------------


def _billing_event_cases() -> list[tuple[str, BillingNotification, dict[str, object], str | None]]:
    """Every BillingNotification enum member plus key phases/variants."""
    return [
        (
            "trial_started",
            BillingNotification.TRIAL_STARTED,
            {"trial_starts_at": "01.11.2026 12:00", "trial_ends_at": "08.11.2026 12:00", "action_path": "/billing"},
            None,
        ),
        (
            "trial_started_fallback",
            BillingNotification.TRIAL_STARTED,
            {},
            None,
        ),
        (
            "trial_ending",
            BillingNotification.TRIAL_ENDING,
            {"trial_starts_at": "01.11.2026 12:00", "trial_ends_at": "08.11.2026 12:00", "action_path": "/billing"},
            None,
        ),
        (
            "trial_expired",
            BillingNotification.TRIAL_EXPIRED,
            {"trial_starts_at": "01.11.2026 12:00", "trial_ends_at": "08.11.2026 12:00", "action_path": "/billing"},
            None,
        ),
        (
            "payment_succeeded",
            BillingNotification.PAYMENT_SUCCEEDED,
            {
                "invoice": "INV-2026-0001",
                "amount_minor": "125001",
                "currency": "RUB",
                "service_periods": "03.12.2026 03:00 — 03.01.2027 03:00",
                "planned_service_periods": "01.12.2026 03:00 — 01.01.2027 03:00",
                "renewal_timing": "after_cutoff",
                "action_path": "/billing/history",
            },
            None,
        ),
        (
            "payment_succeeded_minimal",
            BillingNotification.PAYMENT_SUCCEEDED,
            {},
            None,
        ),
        (
            "payment_failed",
            BillingNotification.PAYMENT_FAILED,
            {"invoice": "INV-2026-0002", "access_until": "10.08.2026 03:00", "action_path": "/billing"},
            None,
        ),
        (
            "payment_failed_no_date",
            BillingNotification.PAYMENT_FAILED,
            {},
            None,
        ),
        (
            "service_reconciliation",
            BillingNotification.SERVICE_RECONCILIATION,
            {"invoice": "INV-2026-0003", "action_path": "/billing/history"},
            None,
        ),
        (
            "autorenewal_disabled",
            BillingNotification.AUTORENEWAL_DISABLED,
            {"action_path": "/billing"},
            None,
        ),
        (
            "autorenewal_enabled_timestamp",
            BillingNotification.AUTORENEWAL_ENABLED,
            {
                "amount_minor": "100000",
                "currency": "RUB",
                "next_attempt_label": "01.11.2026, 12:30 (UTC+03:00)",
                "action_path": "/billing",
            },
            None,
        ),
        (
            "autorenewal_enabled_ru_sentinel",
            BillingNotification.AUTORENEWAL_ENABLED,
            {
                "amount_minor": "100000",
                "currency": "RUB",
                "next_attempt_label": "после подтверждения возобновления, в ближайшее время",
                "action_path": "/billing",
            },
            None,
        ),
        (
            "autorenewal_enabled_empty",
            BillingNotification.AUTORENEWAL_ENABLED,
            {},
            None,
        ),
        (
            "storage_selection_scheduled_month",
            BillingNotification.STORAGE_SELECTION_CHANGED,
            {
                "storage_selection_phase": "scheduled",
                "storage_selection_operation_id": "a" * 32,
                "storage_selection_version": "1",
                "storage_selection_saved_at": "2026-11-12T09:10:11+00:00",
                "storage_target_capacity_bytes": "5000000000",
                "storage_current_capacity_bytes": "10000000000",
                "storage_cycle": "month",
                "storage_next_amount_minor": "100001",
                "storage_effective_at": "2026-12-12T09:10:12+00:00",
                "action_path": "/billing/storage",
            },
            None,
        ),
        (
            "storage_selection_scheduled_year",
            BillingNotification.STORAGE_SELECTION_CHANGED,
            {
                "storage_selection_phase": "scheduled",
                "storage_selection_operation_id": "b" * 32,
                "storage_selection_version": "2",
                "storage_selection_saved_at": "2026-11-12T09:10:11+00:00",
                "storage_target_capacity_bytes": "50000000000",
                "storage_current_capacity_bytes": "5000000000",
                "storage_cycle": "year",
                "storage_next_amount_minor": "1000000",
                "storage_effective_at": "2027-11-12T09:10:12+00:00",
                "action_path": "/billing/storage",
            },
            None,
        ),
        (
            "storage_selection_canceled",
            BillingNotification.STORAGE_SELECTION_CHANGED,
            {
                "storage_selection_phase": "canceled",
                "storage_selection_operation_id": "c" * 32,
                "storage_selection_version": "3",
                "storage_selection_saved_at": "2026-11-12T09:10:11+00:00",
                "storage_target_capacity_bytes": "5000000000",
                "action_path": "/billing/storage",
            },
            None,
        ),
        (
            "storage_selection_empty",
            BillingNotification.STORAGE_SELECTION_CHANGED,
            {},
            None,
        ),
        (
            "storage_threshold_80",
            BillingNotification.STORAGE_THRESHOLD,
            {
                "storage_level": "80",
                "storage_used_bytes": "200000000",
                "storage_capacity_bytes": "250000000",
                "storage_observed_at": "11.11.2026 03:00",
                "action_path": "/billing/usage",
            },
            None,
        ),
        (
            "storage_threshold_95",
            BillingNotification.STORAGE_THRESHOLD,
            {
                "storage_level": "95",
                "storage_used_bytes": "237500000",
                "storage_capacity_bytes": "250000000",
                "storage_observed_at": "11.11.2026 03:00",
                "action_path": "/billing/usage",
            },
            None,
        ),
        (
            "storage_threshold_100",
            BillingNotification.STORAGE_THRESHOLD,
            {
                "storage_level": "100",
                "storage_used_bytes": "250000000",
                "storage_capacity_bytes": "250000000",
                "storage_observed_at": "11.11.2026 03:00",
                "action_path": "/billing/usage",
            },
            None,
        ),
        (
            "storage_threshold_empty",
            BillingNotification.STORAGE_THRESHOLD,
            {},
            None,
        ),
        (
            "receipt_available",
            BillingNotification.RECEIPT_AVAILABLE,
            {"invoice": "INV-2026-0004", "action_path": "/billing/history"},
            None,
        ),
        (
            "referral_available",
            BillingNotification.REFERRAL_AVAILABLE,
            {"referral_expiry": "15.12.2026 12:00"},
            None,
        ),
        (
            "referral_available_empty",
            BillingNotification.REFERRAL_AVAILABLE,
            {},
            None,
        ),
        (
            "referral_applied",
            BillingNotification.REFERRAL_APPLIED,
            {
                "referral_days": "14",
                "referral_start": "01.12.2026 12:00",
                "referral_end": "15.12.2026 12:00",
            },
            None,
        ),
        (
            "referral_applied_empty",
            BillingNotification.REFERRAL_APPLIED,
            {},
            None,
        ),
        (
            "referral_reversed",
            BillingNotification.REFERRAL_REVERSED,
            {"referral_reversed": "02.12.2026 12:00"},
            None,
        ),
        (
            "referral_reversed_empty",
            BillingNotification.REFERRAL_REVERSED,
            {},
            None,
        ),
        (
            "renewal_unknown",
            BillingNotification.RENEWAL_UNKNOWN,
            {"invoice": "INV-2026-0005", "action_path": "/billing"},
            None,
        ),
        (
            "renewal_upcoming_full",
            BillingNotification.RENEWAL_UPCOMING,
            {
                "amount_minor": "100000",
                "currency": "RUB",
                "cycle": "month",
                "scheduled_at": "01.11.2026 03:00",
                "access_until": "04.11.2026 03:00",
                "last4": "4242",
                "action_path": "/billing",
            },
            None,
        ),
        (
            "renewal_upcoming_empty",
            BillingNotification.RENEWAL_UPCOMING,
            {},
            None,
        ),
        (
            "renewal_attempt_failed_full",
            BillingNotification.RENEWAL_ATTEMPT_FAILED,
            {"invoice": "INV-2026-0006", "access_until": "10.08.2026 03:00", "action_path": "/billing"},
            None,
        ),
        (
            "renewal_attempt_failed_empty",
            BillingNotification.RENEWAL_ATTEMPT_FAILED,
            {},
            None,
        ),
        (
            "renewal_method_required_full",
            BillingNotification.RENEWAL_METHOD_REQUIRED,
            {"access_until": "30.12.2026 15:00", "action_path": "/billing/payment-method"},
            None,
        ),
        (
            "renewal_method_required_empty",
            BillingNotification.RENEWAL_METHOD_REQUIRED,
            {},
            None,
        ),
        (
            "transient_purge_incident_full",
            BillingNotification.TRANSIENT_PURGE_INCIDENT,
            {"due_at": "30.12.2026 15:00"},
            "support@example.test",
        ),
        (
            "transient_purge_incident_empty",
            BillingNotification.TRANSIENT_PURGE_INCIDENT,
            {},
            None,
        ),
        (
            "fair_use_default",
            BillingNotification.FAIR_USE_REVIEW,
            {"capability": "storage", "reason": "automated_bulk", "review_by": "11.11.2026 12:00"},
            None,
        ),
        (
            "fair_use_notice",
            BillingNotification.FAIR_USE_REVIEW,
            {
                "phase": "notice",
                "fair_use_review_id": "01234567-89ab-cdef-0123-456789abcdef",
                "capability": "server_processing",
                "reason": "resale",
                "review_by": "11.11.2026 12:00",
            },
            None,
        ),
        (
            "fair_use_appealed",
            BillingNotification.FAIR_USE_REVIEW,
            {
                "phase": "appealed",
                "fair_use_review_id": "01234567-89ab-cdef-0123-456789abcdef",
                "capability": "exports",
                "reason": "limit_circumvention",
                "review_by": "11.11.2026 12:00",
            },
            None,
        ),
        (
            "fair_use_cleared",
            BillingNotification.FAIR_USE_REVIEW,
            {
                "phase": "cleared",
                "fair_use_review_id": "01234567-89ab-cdef-0123-456789abcdef",
                "capability": "server_processing",
                "reason": "security_abuse",
                "review_by": "11.11.2026 12:00",
            },
            None,
        ),
        (
            "fair_use_confirmed",
            BillingNotification.FAIR_USE_REVIEW,
            {
                "phase": "confirmed",
                "fair_use_review_id": "01234567-89ab-cdef-0123-456789abcdef",
                "capability": "server_processing",
                "reason": "resale",
                "review_by": "11.11.2026 12:00",
            },
            None,
        ),
        (
            "fair_use_overdue",
            BillingNotification.FAIR_USE_REVIEW,
            {
                "phase": "overdue",
                "fair_use_review_id": "01234567-89ab-cdef-0123-456789abcdef",
                "capability": "server_processing",
                "reason": "resale",
                "review_by": "11.11.2026 12:00",
            },
            None,
        ),
        (
            "account_close_scheduled",
            BillingNotification.ACCOUNT_CLOSE,
            {
                "phase": "scheduled",
                "account_close_request_id": "abcdef0123456789abcdef0123456789",
                "account_close_requested_at": "2026-11-12T09:10:11+00:00",
                "account_close_finalize_at": "2026-11-19T09:10:11+00:00",
            },
            None,
        ),
        (
            "account_close_canceled",
            BillingNotification.ACCOUNT_CLOSE,
            {
                "phase": "canceled",
                "account_close_request_id": "abcdef0123456789abcdef0123456789",
                "account_close_requested_at": "2026-11-12T09:10:11+00:00",
                "account_close_finalize_at": "2026-11-19T09:10:11+00:00",
                "account_close_canceled_at": "2026-11-12T10:11:12+00:00",
            },
            None,
        ),
        (
            "account_close_empty",
            BillingNotification.ACCOUNT_CLOSE,
            {},
            None,
        ),
    ]


def test_billing_test_matrix_covers_all_21_enum_kinds() -> None:
    covered = {kind for _name, kind, _payload, _support in _billing_event_cases()}
    assert covered == set(BillingNotification)
    assert len(BillingNotification) == 21


@pytest.mark.parametrize(
    "case_name,kind,payload,support_email",
    _billing_event_cases(),
    ids=[case[0] for case in _billing_event_cases()],
)
def test_all_21_billing_notifications_bilingual_html_and_plain(
    case_name: str,
    kind: BillingNotification,
    payload: dict[str, object],
    support_email: str | None,
) -> None:
    event = build_notification(event_id=f"test:{case_name}", kind=kind, payload=payload)
    action_path = event.safe_payload.get("action_path")
    action_url = f"https://graf.example.test{action_path}" if isinstance(action_path, str) else None

    ru_title, ru_plain, ru_html = render_billing_notification_email(
        event,
        action_url=action_url,
        support_email=support_email,
        locale="ru-RU",
    )
    en_title, en_plain, en_html = render_billing_notification_email(
        event,
        action_url=action_url,
        support_email=support_email,
        locale="en-US",
    )

    # HTML language attributes
    assert '<html lang="ru">' in ru_html
    assert '<html lang="en">' in en_html

    # Action CTA localization (worker button copy)
    if action_url is not None:
        assert "Открыть кабинет" in ru_plain
        assert "Открыть кабинет" in ru_html
        assert "Open GRAF" in en_plain
        assert "Open GRAF" in en_html
    else:
        assert "Открыть кабинет" not in ru_html
        assert "Open GRAF" not in en_html

    # English must contain zero Cyrillic anywhere
    _assert_no_cyrillic(en_title, label=f"{case_name}.en_title")
    _assert_no_cyrillic(en_plain, label=f"{case_name}.en_plain")
    _assert_no_cyrillic(en_html, label=f"{case_name}.en_html")

    # Russian non-legacy kinds must contain zero 'ё'/'Ё'
    if kind not in _LEGACY_RU_YO_PINNED_KINDS:
        _assert_no_yo(ru_title, label=f"{case_name}.ru_title")
        _assert_no_yo(ru_plain, label=f"{case_name}.ru_plain")
        _assert_no_yo(ru_html, label=f"{case_name}.ru_html")

    # Russian and English copy must be distinct
    assert ru_title != en_title
    assert ru_plain != en_plain


def test_billing_english_specific_invariants() -> None:
    # RUB currency formatting preserved without changing math
    pay_event = build_notification(
        event_id="pay:1",
        kind=BillingNotification.PAYMENT_SUCCEEDED,
        payload={"amount_minor": "125001", "currency": "RUB", "invoice": "INV-1"},
    )
    _, en_pay_body = notification_copy(pay_event, locale="en-US")
    assert "1,250.01 RUB" in en_pay_body
    assert "INV-1" in en_pay_body

    # Storage capacity formatted in English GB/MB units
    storage_event = build_notification(
        event_id="storage:1",
        kind=BillingNotification.STORAGE_THRESHOLD,
        payload={
            "storage_level": "95",
            "storage_used_bytes": "237500000",
            "storage_capacity_bytes": "250000000",
            "storage_observed_at": "11.11.2026 03:00",
        },
    )
    _, en_storage_body = notification_copy(storage_event, locale="en-US")
    assert "237.5 MB of 250 MB" in en_storage_body

    # Russian sentinel next_attempt_label translated cleanly in EN
    resume_event = build_notification(
        event_id="resume:1",
        kind=BillingNotification.AUTORENEWAL_ENABLED,
        payload={
            "amount_minor": "100000",
            "currency": "RUB",
            "next_attempt_label": "после подтверждения возобновления, в ближайшее время",
        },
    )
    _, en_resume_body = notification_copy(resume_event, locale="en-US")
    assert "shortly after renewal confirmation" in en_resume_body
    _assert_no_cyrillic(en_resume_body, label="autorenewal_enabled.sentinel")

    # Deletion truth: transient purge incident states delay fact only
    purge_event = build_notification(
        event_id="purge:1",
        kind=BillingNotification.TRANSIENT_PURGE_INCIDENT,
        payload={"due_at": "30.12.2026 15:00"},
    )
    _, en_purge_body = notification_copy(purge_event, support_email="support@example.test", locale="en-US")
    assert "was not deleted on time" in en_purge_body
    assert "logged for review" in en_purge_body
    assert "automatically" not in en_purge_body.lower()
    assert "continues" not in en_purge_body.lower()

    # Contextvar default works when locale=None
    tokens = set_ui_locale_context("en-US")
    try:
        title, body = notification_copy(pay_event)
    finally:
        reset_ui_locale_context(tokens)
    assert title == "Payment confirmed"
    _assert_no_cyrillic(title + body, label="contextvar_billing")


# ---------------------------------------------------------------------------
# 3. Refund / Payment Question mailto links in billing/refund_email.py
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("builder", [build_refund_mailto, build_question_mailto])
def test_refund_and_question_mailto_bilingual(builder) -> None:
    ru_uri = builder(
        support_email="support@example.test",
        safe_invoice_number="INV-2026-0001",
        locale="ru-RU",
    )
    en_uri = builder(
        support_email="support@example.test",
        safe_invoice_number="INV-2026-0001",
        locale="en-US",
    )

    ru_params = parse_qs(urlparse(ru_uri).query)
    en_params = parse_qs(urlparse(en_uri).query)
    ru_subject = unquote(ru_params["subject"][0])
    ru_body = unquote(ru_params["body"][0])
    en_subject = unquote(en_params["subject"][0])
    en_body = unquote(en_params["body"][0])

    assert "INV-2026-0001" in ru_subject and "INV-2026-0001" in ru_body
    assert "INV-2026-0001" in en_subject and "INV-2026-0001" in en_body
    assert "card" not in en_uri.lower()
    assert "amount" not in en_uri.lower()
    _assert_no_yo(ru_subject + ru_body, label=f"{builder.__name__}.ru")
    _assert_no_cyrillic(en_subject + en_body, label=f"{builder.__name__}.en")

    tokens = set_ui_locale_context("en-US")
    try:
        ctx_uri = builder(support_email="support@example.test", safe_invoice_number="INV-2026-0001")
    finally:
        reset_ui_locale_context(tokens)
    assert ctx_uri == en_uri


# ---------------------------------------------------------------------------
# 4. Storage Selection Lock Notice Error in billing/storage_selection_notifications.py
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_storage_selection_lock_error_bilingual(monkeypatch: pytest.MonkeyPatch) -> None:
    async def raise_lock_not_available(_db, _op_id):
        orig = SimpleNamespace(sqlstate="55P03")
        raise DBAPIError("SELECT 1", {}, orig)

    monkeypatch.setattr(
        "twobrain_rec_server.billing.storage_selection_notifications._source",
        raise_lock_not_available,
    )
    operation = SimpleNamespace(id=uuid4())

    with pytest.raises(PurchaseError) as ru_exc:
        await enqueue_storage_selection_notice(None, operation, locale="ru-RU")  # type: ignore[arg-type]
    assert "Повторите действие" in str(ru_exc.value)
    _assert_no_yo(str(ru_exc.value), label="storage_selection.ru")

    with pytest.raises(PurchaseError) as en_exc:
        await enqueue_storage_selection_notice(None, operation, locale="en-US")  # type: ignore[arg-type]
    assert "try again" in str(en_exc.value).lower()
    _assert_no_cyrillic(str(en_exc.value), label="storage_selection.en")


# ---------------------------------------------------------------------------
# 5. In-App Notification Inbox in notifications/inbox.py
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", sorted(COPY.keys()))
def test_inbox_copy_and_action_labels_bilingual(kind: str) -> None:
    ru_title, ru_body = notification_inbox_copy(kind, locale="ru-RU")
    en_title, en_body = notification_inbox_copy(kind, locale="en-US")
    ru_action = notification_action_label(kind, locale="ru-RU")
    en_action = notification_action_label(kind, locale="en-US")

    _assert_no_yo(ru_title + ru_body + ru_action, label=f"inbox.{kind}.ru")
    _assert_no_cyrillic(en_title + en_body + en_action, label=f"inbox.{kind}.en")
    assert ru_title != en_title
    assert ru_body != en_body
    assert ru_action != en_action


@pytest.mark.parametrize("family", ["result", "share", "comment", "unknown"])
def test_inbox_category_labels_bilingual(family: str) -> None:
    ru_cat = notification_category_label(family, locale="ru-RU")
    en_cat = notification_category_label(family, locale="en-US")
    _assert_no_yo(ru_cat, label=f"inbox.category.{family}.ru")
    _assert_no_cyrillic(en_cat, label=f"inbox.category.{family}.en")
    assert ru_cat != en_cat


def test_localize_notification_card_handles_semantic_kind_and_legacy_ru_rows() -> None:
    assert default_meeting_title(locale="ru-RU") == "Встреча"
    assert default_meeting_title(locale="en-US") == "Meeting"

    legacy_card = {
        "id": "n-1",
        "title": "Итоги готовы",
        "body": "Можно прочитать и поделиться.",
        "meeting_title": "Встреча",
    }
    en_card = localize_notification_card(legacy_card, locale="en-US")
    assert en_card["title"] == "AI Notes ready"
    assert en_card["body"] == "Ready to read and share."
    assert en_card["action_label"] == "Open meeting"
    assert en_card["category_label"] == "Processing"
    assert en_card["meeting_title"] == "Meeting"
    for field in ("title", "body", "action_label", "category_label", "meeting_title"):
        _assert_no_cyrillic(str(en_card[field]), label=f"legacy_card.{field}")


@pytest.mark.anyio
async def test_authorized_card_bilingual_explicit_and_contextvar() -> None:
    user_id = uuid4()
    workspace_id = uuid4()
    meeting_id = uuid4()
    now = datetime.now(UTC)

    meeting = SimpleNamespace(
        id=meeting_id,
        created_by_user_id=user_id,
        title=None,
        deleted_at=None,
        deletion_state="none",
    )

    class _FakeDb:
        async def get(self, _model, _id):
            return meeting

    row = SimpleNamespace(
        id=uuid4(),
        recipient_id=user_id,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        family="result",
        source_id=meeting_id,
        kind="summary_failed",
        revision=2,
        read_revision=1,
        requires_action=True,
        created_at=now,
        updated_at=now,
        resolved_at=None,
    )
    scope = SimpleNamespace(user_id=user_id, workspace_id=workspace_id)

    ru_card = await authorized_card(_FakeDb(), row, tenant_scope=scope, sessionmaker=None, locale="ru-RU")
    assert ru_card is not None
    assert ru_card["title"] == "Не удалось собрать итоги"
    assert ru_card["meeting_title"] == "Встреча"
    assert ru_card["action_label"] == "Повторить итоги"
    assert ru_card["category_label"] == "Обработка"
    for field in ("title", "body", "meeting_title", "action_label", "category_label"):
        _assert_no_yo(str(ru_card[field]), label=f"authorized_card.ru.{field}")

    tokens = set_ui_locale_context("en-US")
    try:
        en_card = await authorized_card(_FakeDb(), row, tenant_scope=scope, sessionmaker=None)
    finally:
        reset_ui_locale_context(tokens)
    assert en_card is not None
    assert en_card["title"] == "Could not generate AI Notes"
    assert en_card["meeting_title"] == "Meeting"
    assert en_card["action_label"] == "Retry AI Notes"
    assert en_card["category_label"] == "Processing"
    for field in ("title", "body", "meeting_title", "action_label", "category_label"):
        _assert_no_cyrillic(str(en_card[field]), label=f"authorized_card.en.{field}")


def test_worker_passes_recipient_locale_to_billing_and_share_email_builders() -> None:
    import inspect

    from twobrain_rec_server.workflows import worker

    billing_src = inspect.getsource(worker.run_billing_notification_reconciler)
    assert "UserIdentity.locale" in billing_src
    assert "render_billing_notification_email(" in billing_src
    assert "locale=recipient_locale" in billing_src

    invite_src = inspect.getsource(worker.deliver_meeting_invitation_activity)
    assert "invitee_identity" in invite_src
    assert "locale=invitee_locale or (inviter.locale if inviter is not None else None)" in invite_src

    acct_src = inspect.getsource(worker.send_account_created_email_activity)
    assert "UserIdentity.locale" in acct_src
    assert "locale=recipient_locale" in acct_src
