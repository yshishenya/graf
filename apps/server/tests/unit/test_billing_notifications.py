from datetime import UTC, datetime

import pytest

from twobrain_rec_server.billing.notifications import (
    BillingNotification,
    NotificationOutbox,
    build_notification,
    notification_copy,
    payment_success_payload,
)
from twobrain_rec_server.db.models import BillingInvoice


def test_notification_event_allowlist_strips_private_fields_and_renders_safe_copy() -> None:
    event = build_notification(
        event_id="payment:invoice-1:succeeded",
        kind=BillingNotification.PAYMENT_SUCCEEDED,
        payload={
            "invoice": "INV-2026-0001",
            "action_path": "/billing",
            "email": "private@example.test",
            "provider_id": "pay_secret",
        },
    )

    assert event.safe_payload == {"invoice": "INV-2026-0001", "action_path": "/billing"}
    assert "INV-2026-0001" in notification_copy(event)[1]
    assert "private@example.test" not in notification_copy(event)[1]


def test_mandatory_notice_bypasses_marketing_preference_but_optional_notice_does_not() -> None:
    outbox = NotificationOutbox()
    mandatory = build_notification(
        event_id="payment:1:failed",
        kind=BillingNotification.PAYMENT_FAILED,
        payload={},
    )
    optional = build_notification(
        event_id="trial:1:ending",
        kind=BillingNotification.TRIAL_ENDING,
        payload={},
    )

    assert outbox.enqueue(mandatory, recipient_id="user-1", marketing_allowed=False) is not None
    assert outbox.enqueue(optional, recipient_id="user-1", marketing_allowed=False) is None


def test_outbox_is_idempotent_and_caps_retry_attempts() -> None:
    outbox = NotificationOutbox()
    event = build_notification(
        event_id="receipt:1:available",
        kind=BillingNotification.RECEIPT_AVAILABLE,
        payload={"invoice": "INV-1"},
    )

    first = outbox.enqueue(event, recipient_id="user-1")
    duplicate = outbox.enqueue(event, recipient_id="user-1")
    assert first == duplicate
    assert first is not None

    for _ in range(5):
        result = outbox.mark_failed(
            event_id=event.event_id,
            recipient_id="user-1",
            channel="email",
            error_code="smtp_unavailable",
        )
    assert result.state == "failed"
    assert result.attempts == 5


def test_outbox_rejects_invalid_recipient_and_channel() -> None:
    outbox = NotificationOutbox()
    event = build_notification(
        event_id="trial:1:expired",
        kind=BillingNotification.TRIAL_EXPIRED,
        payload={},
    )

    with pytest.raises(ValueError):
        outbox.enqueue(event, recipient_id=" ")
    with pytest.raises(ValueError):
        outbox.enqueue(event, recipient_id="user-1", channel="sms")


def test_refused_late_success_copy_requires_static_support_contact() -> None:
    event = build_notification(
        event_id="renewal:invoice-1:late-success-refused",
        kind=BillingNotification.RENEWAL_LATE_SUCCESS_REFUSED,
        payload={"invoice": "INV-1", "action_path": "/billing/history"},
    )

    title, body = notification_copy(event, support_email="billing@example.test")

    assert "после отключения продления" in title
    assert "billing@example.test" in body
    assert "не включен" in body


def test_renewal_attempt_failure_copy_states_the_access_end_date() -> None:
    event = build_notification(
        event_id="renewal:invoice-1:attempt-failed",
        kind=BillingNotification.RENEWAL_ATTEMPT_FAILED,
        payload={
            "invoice": "INV-RNW-1",
            "access_until": "10.08.2026 03:00",
            "action_path": "/billing/subscription",
            "email": "private@example.test",
        },
    )

    assert event.safe_payload == {
        "invoice": "INV-RNW-1",
        "access_until": "10.08.2026 03:00",
        "action_path": "/billing/subscription",
    }
    title, body = notification_copy(event)
    assert "не прошло" in title
    assert "Доступ отключится 10.08.2026 03:00 МСК" in body
    assert "INV-RNW-1" in body
    assert "private@example.test" not in body


def test_renewal_attempt_failure_is_mandatory_and_drops_an_unusable_date() -> None:
    outbox = NotificationOutbox()
    event = build_notification(
        event_id="renewal:1:attempt-failed",
        kind=BillingNotification.RENEWAL_ATTEMPT_FAILED,
        payload={"invoice": "INV-1", "access_until": "скоро"},
    )

    assert event.safe_payload == {"invoice": "INV-1"}
    assert outbox.enqueue(event, recipient_id="user-1", marketing_allowed=False) is not None
    _, body = notification_copy(event)
    assert "в конце оплаченного периода" in body


@pytest.mark.parametrize("access_until", ["10.08.2026 03:00", "завтра", None])
def test_final_failure_copy_uses_only_a_valid_historical_cutoff(access_until) -> None:
    event = build_notification(
        event_id="renewal:1:failed",
        kind=BillingNotification.PAYMENT_FAILED,
        payload={"invoice": "INV-1", "access_until": access_until, "email": "private@example.test"},
    )
    title, body = notification_copy(event)
    assert title == "Продление не состоялось"
    assert "был выбран бесплатный тариф" in body
    assert "Актуальный статус и доступные действия — в кабинете" in body
    assert "private@example.test" not in body
    if access_until == "10.08.2026 03:00":
        assert "Оплаченный период завершился 10.08.2026 03:00 МСК" in body
    else:
        assert "access_until" not in event.safe_payload
        assert "Оплаченный период завершился;" in body


@pytest.mark.parametrize("cycle,period", [("month", "месяц"), ("year", "год")])
def test_upcoming_copy_preserves_exact_price_and_historical_schedule(cycle, period):
    event = build_notification(
        event_id="renewal:period:upcoming", kind=BillingNotification.RENEWAL_UPCOMING,
        payload={
            "amount_minor": "1234567890123456789", "currency": "RUB", "cycle": cycle,
            "scheduled_at": "01.11.2026 03:00", "access_until": "04.11.2026 03:00",
            "last4": "0042", "action_path": "/billing/subscription",
            "masked_label": "private@example.test", "provider_id": "private-provider",
        },
    )
    title, body = notification_copy(event)
    assert title == "Напоминание о продлении"
    assert f"Тариф «Личный», период: {period}" in body
    assert "12 345 678 901 234 567,89 ₽" in body
    assert "по расписанию на момент события" in body
    assert "01.11.2026 03:00 МСК" in body and "04.11.2026 03:00 МСК" in body
    assert "•••• 0042" in body and "private" not in body
    assert "masked_label" not in event.safe_payload and "provider_id" not in event.safe_payload
    assert NotificationOutbox().enqueue(event, recipient_id="owner", marketing_allowed=False)


@pytest.mark.parametrize("payload", [
    {}, {"amount_minor": "-1", "currency": "USD", "cycle": "week", "last4": "12345"},
    {"amount_minor": "1.00", "last4": "１２３４", "scheduled_at": "soon"},
    {"amount_minor": True, "last4": "private@example.test"},
    {"amount_minor": "0", "last4": "1234\n"},
])
def test_upcoming_rejects_untrusted_fields_and_uses_generic_method(payload):
    event = build_notification(
        event_id="renewal:period:upcoming", kind=BillingNotification.RENEWAL_UPCOMING,
        payload=payload,
    )
    assert event.safe_payload == {}
    _, body = notification_copy(event)
    assert "сохранённый способ оплаты" in body
    assert "указана в кабинете" in body



def test_success_snapshot_preserves_money_and_separate_service_intervals():
    invoice = BillingInvoice(safe_number="INV-SNAPSHOT", amount_minor=125001, currency="RUB")
    event = build_notification(
        event_id="payment:1:succeeded", kind=BillingNotification.PAYMENT_SUCCEEDED,
        payload=payment_success_payload(invoice, action_path="/billing/history", periods=[
            (datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)),
            (datetime(2026, 12, 15, tzinfo=UTC), datetime(2027, 1, 15, tzinfo=UTC)),
        ]),
    )
    assert event.safe_payload["service_periods"] == (
        "01.11.2026 03:00 — 01.12.2026 03:00; 15.12.2026 03:00 — 15.01.2027 03:00"
    )
    _, body = notification_copy(event)
    assert "1 250,01 ₽" in body and "МСК" in body and "INV-SNAPSHOT" in body
    assert "Чек и актуальный статус — в истории платежей" in body
    assert "чек доступен" not in body.lower()


@pytest.mark.parametrize("label", [
    "01.11.2026, 12:30 (UTC)", "01.11.2026, 12:30 (UTC+03:00)",
    "01.11.2026, 12:30 (UTC-04:30)",
    "после подтверждения возобновления, в ближайшее время",
])
def test_resume_copy_preserves_accepted_amount_and_explicit_zone(label):
    event = build_notification(
        event_id="subscription:1:authority:3", kind=BillingNotification.AUTORENEWAL_ENABLED,
        payload={"amount_minor": "125000", "currency": "RUB", "next_attempt_label": label},
    )
    _, body = notification_copy(event)
    assert label in body and "1 250,00 ₽" in body and "МСК" not in body
    assert "Вы подтвердили включение" in body and "Актуальное состояние" in body


@pytest.mark.parametrize("key,kind,value", [
    ("service_periods", BillingNotification.PAYMENT_SUCCEEDED, value)
    for value in [None, 1, "private@example.test", "0" * 4097,
        "01.11.2026 03:00 — 01.11.2025 03:00",
        "31.02.2026 03:00 — 01.12.2026 03:00",
        "01.11.2026 03:00 — 01.12.2026 03:00\nprivate"]
] + [
    ("next_attempt_label", BillingNotification.AUTORENEWAL_ENABLED, value)
    for value in [None, True, "private@example.test", "0" * 4097,
        "31.02.2026, 12:30 (UTC)", "01.11.2026, 12:30 (UTC+24:00)",
        "01.11.2026, 12:30 (UTC)\n"]
])
def test_confirmation_snapshot_rejects_invalid_or_private_dates(key, kind, value):
    event = build_notification(event_id="diagnostic", kind=kind, payload={key: value})
    assert key not in event.safe_payload
    assert "private" not in notification_copy(event)[1]


@pytest.mark.parametrize("kind", [BillingNotification.PAYMENT_SUCCEEDED,
                                  BillingNotification.AUTORENEWAL_ENABLED])
@pytest.mark.parametrize("payload", [
    {}, {"amount_minor": "-1", "currency": "USD"},
    {"amount_minor": "1.00", "email": "private@example.test"},
    {"amount_minor": True}, {"amount_minor": "0"},
])
def test_old_or_invalid_confirmation_payload_directs_to_cabinet(kind, payload):
    event = build_notification(event_id="diagnostic", kind=kind, payload=payload)
    _, body = notification_copy(event)
    assert "указана в кабинете" in body and "private" not in body and "₽" not in body


@pytest.mark.parametrize(
    "kind", [BillingNotification.TRIAL_STARTED, BillingNotification.TRIAL_ENDING,
             BillingNotification.TRIAL_EXPIRED]
)
def test_trial_copy_uses_both_dates_and_no_private_fields(kind):
    event = build_notification(
        event_id="trial:synthetic",
        kind=kind,
        payload={
            "trial_starts_at": "03.11.2026 12:00",
            "trial_ends_at": "10.11.2026 12:00",
            "action_path": "/billing",
            "email": "private@example.test",
        },
    )
    assert set(event.safe_payload) == {"trial_starts_at", "trial_ends_at", "action_path"}
    _, body = notification_copy(event)
    assert "03.11.2026 12:00 МСК" in body and "10.11.2026 12:00 МСК" in body
    assert "один раз" in body and "без карты и автоматического списания" in body
    assert ("«Бесплатный»" in body) is (kind == BillingNotification.TRIAL_EXPIRED)

    invalid = build_notification(
        event_id=event.event_id, kind=kind,
        payload={"trial_starts_at": "31.11.2026 12:00", "trial_ends_at": "provider:secret"},
    )
    assert not invalid.safe_payload
    assert "provider" not in notification_copy(invalid)[1]


@pytest.mark.parametrize("level,used", [("80", "200000000"), ("95", "237500000"), ("100", "250000000")])
def test_storage_notice_preserves_a_historical_exact_snapshot(level, used):
    payload = {
        "storage_level": level, "storage_used_bytes": used,
        "storage_capacity_bytes": "250000000", "storage_observed_at": "11.11.2026 03:00",
        "action_path": "/billing/usage",
    }
    event = build_notification(
        event_id="storage:synthetic:1", kind=BillingNotification.STORAGE_THRESHOLD,
        payload={**payload, "email": "private@example.test", "provider_id": "private-provider"},
    )
    assert event.safe_payload == payload
    title, body = notification_copy(event)
    assert level + "%" in title + body
    assert f"По состоянию на 11.11.2026 03:00 МСК было занято {used} из 250000000 байт" in body
    assert "выберите нужное пространство" in body.lower()
    assert "private" not in body and "увеличьте" not in body.lower()
    assert NotificationOutbox().enqueue(event, recipient_id="owner", marketing_allowed=False) is None
    mandatory = build_notification(
        event_id="storage:selection:1", kind=BillingNotification.STORAGE_SELECTION_CHANGED, payload={},
    )
    assert NotificationOutbox().enqueue(mandatory, recipient_id="owner", marketing_allowed=False)


@pytest.mark.parametrize("key,value", [
    ("storage_used_bytes", v) for v in [None, True, -1, "-1", "1.5", "01", "9" * 20, "9223372036854775808", "200000000\n"]
] + [
    ("storage_capacity_bytes", v) for v in [None, True, "0", "-1", "250000000\n"]
] + [
    ("storage_level", v) for v in [None, 80, "normal", "95", "100", "80%"]
] + [
    ("storage_observed_at", v) for v in [None, "soon", "31.02.2026 12:00", "01.11.2026 25:00", "01.11.2026 12:00\n"]
])
def test_storage_snapshot_rejects_malformed_or_inconsistent_history(key, value):
    payload = {"storage_used_bytes": "200000000", "storage_capacity_bytes": "250000000",
               "storage_level": "80", "storage_observed_at": "01.11.2026 12:00"}
    payload[key] = value
    event = build_notification(event_id="storage:diagnostic", kind=BillingNotification.STORAGE_THRESHOLD, payload=payload)
    assert event.safe_payload == {}


@pytest.mark.parametrize("phase,title,result", [
    ("notice", "Проверка использования принята", "Сохранено начало проверки."),
    ("appealed", "Апелляция принята", "Сохранена первая апелляция."),
    ("cleared", "Результат проверки сохранён", "Основание не подтверждено или больше не применяется."),
    ("confirmed", "Результат проверки сохранён", "Основание подтверждено по результатам рассмотрения."),
])
def test_fair_use_phase_copy_keeps_source_link_private_and_deadline_historical(phase, title, result):
    review_id = "01234567-89ab-cdef-0123-456789abcdef"
    event = build_notification(
        event_id=f"fair_use.review:synthetic:{phase}", kind=BillingNotification.FAIR_USE_REVIEW,
        payload={"phase": phase, "fair_use_review_id": review_id,
                 "capability": "server_processing", "reason": "resale",
                 "review_by": "11.11.2026 12:00", "action_path": "/billing/unsafe",
                 "evidence_ref": "incident:private", "operator_ref": "op-" + "a" * 32,
                 "email": "private@example.test"},
    )
    assert event.safe_payload == {"phase": phase, "fair_use_review_id": review_id,
                                  "capability": "server_processing", "reason": "resale",
                                  "review_by": "11.11.2026 12:00", "action_path": "/account/fair-use"}
    actual_title, body = notification_copy(event)
    assert actual_title == title and result in body
    assert "Первоначальный срок рассмотрения: 11.11.2026 12:00 МСК" in body
    assert "Действующее состояние и доступные действия указаны в кабинете" in body
    assert "не подтверждает фактическое включение или снятие ограничения" in body
    assert review_id not in body and "incident:private" not in body and "op-" + "a" * 32 not in body
    assert "private@example.test" not in body
    assert NotificationOutbox().enqueue(event, recipient_id="synthetic", marketing_allowed=False)


@pytest.mark.parametrize("key,value", [
    ("phase", value) for value in ["restricted", "NOTICE", "notice\n", True]
] + [
    ("fair_use_review_id", value) for value in ["0123456789abcdef0123456789abcdef",
        "01234567-89AB-CDEF-0123-456789ABCDEF", "private@example.test", None]
] + [
    ("review_by", value) for value in ["31.02.2026 12:00", "11.11.2026 25:00",
        "１１.１１.２０２６ １２:００", "11.11.2026 12:00\n", None]
])
def test_fair_use_payload_rejects_untrusted_phase_link_and_deadline(key, value):
    event = build_notification(event_id="fair_use.review:synthetic", kind=BillingNotification.FAIR_USE_REVIEW,
                               payload={key: value})
    assert key not in event.safe_payload
    assert event.safe_payload["action_path"] == "/account/fair-use"
    assert "private" not in notification_copy(event)[1]


def _account_close_payload(phase="scheduled"):
    payload = {
        "phase": phase,
        "account_close_request_id": "abcdef0123456789abcdef0123456789",
        "account_close_requested_at": "2026-11-12T09:10:11.123456+00:00",
        "account_close_finalize_at": "2026-11-19T09:10:11.123456+00:00",
        "action_path": "/untrusted?token=secret",
        "email": "private@example.test", "invoice": "INV-SECRET",
    }
    if phase == "canceled":
        payload["account_close_canceled_at"] = "2026-11-12T10:11:12.123456+00:00"
    return payload


@pytest.mark.parametrize("phase", ["scheduled", "canceled"])
def test_account_close_notice_is_historical_mandatory_and_has_one_safe_action(phase):
    payload = _account_close_payload(phase)
    event = build_notification(event_id="account.close:synthetic", kind=BillingNotification.ACCOUNT_CLOSE, payload=payload)
    expected = {key: value for key, value in payload.items() if key not in {"action_path", "email", "invoice"}}
    assert event.safe_payload == expected | {"action_path": "/settings/account"}
    title, body = notification_copy(event)
    assert "12.11.2026 12:10:11 МСК" in body
    assert "19.11.2026 12:10:11 МСК" in body
    assert "Проверьте текущий статус" in body
    if phase == "canceled":
        assert "Вы отменили закрытие аккаунта 12.11.2026 13:11:12 МСК" in body
    else:
        assert "Вы запланировали закрытие аккаунта" in body
    for private in (payload["account_close_request_id"], "private@example.test", "INV-SECRET", "token=", "списания", "удалены"):
        assert private not in title + body
    assert NotificationOutbox().enqueue(event, recipient_id="owner", marketing_allowed=False) is not None


@pytest.mark.parametrize("key,value", [
    ("phase", None), ("phase", "completed"), ("phase", []),
    ("account_close_request_id", 1), ("account_close_request_id", "A" * 32),
    ("account_close_request_id", "a" * 31), ("account_close_request_id", "a" * 32 + "\n"),
    ("account_close_requested_at", None), ("account_close_requested_at", True),
    ("account_close_requested_at", "2026-11-12"),
    ("account_close_requested_at", "2026-11-12T09:10:11"),
    ("account_close_requested_at", "2026-11-12T09:10:11Z"),
    ("account_close_requested_at", "2026-11-12T12:10:11+03:00"),
    ("account_close_requested_at", "2026-11-12T09:10:11.1+00:00"),
    ("account_close_requested_at", "0001-01-01T00:00:00+01:00"),
    ("account_close_finalize_at", "9999-12-31T23:59:59+00:00"),
    ("account_close_finalize_at", "not-a-date"),
    ("account_close_canceled_at", None),
])
def test_account_close_builder_rejects_incomplete_noncanonical_or_unrenderable_dates(key, value):
    payload = _account_close_payload("canceled") | {key: value}
    event = build_notification(event_id="account.close:synthetic", kind=BillingNotification.ACCOUNT_CLOSE, payload=payload)
    assert event.safe_payload == {}
    assert notification_copy(event) == ("Закрытие аккаунта", "Проверьте текущий статус в настройках аккаунта.")


def test_account_close_scheduled_snapshot_discards_cancel_date_and_accepts_whole_seconds():
    payload = _account_close_payload() | {"account_close_canceled_at": "invalid"}
    for key in ("account_close_requested_at", "account_close_finalize_at"):
        payload[key] = payload[key].replace(".123456", "")
    event = build_notification(event_id="account.close:synthetic", kind=BillingNotification.ACCOUNT_CLOSE, payload=payload)
    assert "account_close_canceled_at" not in event.safe_payload
    assert "12.11.2026 12:10:11 МСК" in notification_copy(event)[1]


def _storage_selection_payload(phase="scheduled"):
    payload = {
        "storage_selection_phase": phase, "storage_selection_operation_id": "a" * 32,
        "storage_selection_version": "1", "storage_selection_saved_at": "2026-11-12T09:10:11+00:00",
        "storage_target_capacity_bytes": "5000000000", "action_path": "/billing/storage",
    }
    if phase == "scheduled":
        payload.update(storage_current_capacity_bytes="10000000000", storage_cycle="month",
                       storage_next_amount_minor="100001", storage_effective_at="2026-12-12T09:10:12+00:00")
    return payload


@pytest.mark.parametrize("phase", ["scheduled", "canceled"])
def test_storage_selection_copy_has_exact_historical_values_and_mandatory_action(phase):
    payload = _storage_selection_payload(phase)
    event = build_notification(event_id="storage:history", kind=BillingNotification.STORAGE_SELECTION_CHANGED,
                               payload=payload | {"email": "private@example.test", "provider_id": "secret", "invoice": "secret"})
    assert event.safe_payload == payload
    title, body = notification_copy(event)
    assert "12.11.2026 12:10:11 МСК" in body and "5000000000 байт" in body
    assert "Актуальные условия и состояние" in body and "не создавало платёж" in body
    if phase == "scheduled":
        assert "10000000000 байт" in body and "1 000,01 ₽" in body
        assert "12.12.2026 12:10:12 МСК" in body and "период месяц" in body
    else:
        assert "не подтверждало новую цену" in body and "₽" not in body
        assert "12.12.2026" not in body
    for private in ("a" * 32, "private", "secret", "provider", "token=", "чек"):
        assert private not in title + body
    assert NotificationOutbox().enqueue(event, recipient_id="owner", marketing_allowed=False)


@pytest.mark.parametrize("key,value", [
    (key, value)
    for key in ("storage_selection_version", "storage_target_capacity_bytes", "storage_current_capacity_bytes", "storage_next_amount_minor")
    for value in (None, True, 1, 1.0, "0", "01", "+1", "-1", "1.0", "1\n", "9" * 20, "9223372036854775808")
] + [
    ("storage_selection_version", "2147483648"),
    ("storage_target_capacity_bytes", "4999999999"), ("storage_target_capacity_bytes", "5000000001"),
    ("storage_target_capacity_bytes", "505000000000"),
    ("storage_selection_phase", []), ("storage_selection_phase", "applied"),
    ("storage_cycle", []), ("storage_cycle", "none"),
    ("storage_selection_operation_id", 1), ("storage_selection_operation_id", "A" * 32),
    ("storage_selection_operation_id", "a" * 31), ("storage_selection_operation_id", "a" * 32 + "\n"),
    ("storage_selection_saved_at", "2026-11-12T09:10:11Z"),
    ("storage_selection_saved_at", "2026-11-12T12:10:11+03:00"),
    ("storage_selection_saved_at", "2026-11-12T09:10:11.1+00:00"),
    ("storage_selection_saved_at", "2026-11-12T09:10:11"),
    ("storage_effective_at", "2026-11-12T09:10:11+00:00"),
    ("storage_effective_at", "9999-12-31T23:00:00+00:00"),
    ("action_path", "/billing/storage?token=secret"), ("action_path", "/billing"),
])
def test_storage_selection_snapshot_rejects_malformed_or_partial_values(key, value):
    payload = _storage_selection_payload()
    payload[key] = value
    event = build_notification(event_id="storage:bad", kind=BillingNotification.STORAGE_SELECTION_CHANGED, payload=payload)
    assert event.safe_payload == {}


@pytest.mark.parametrize("phase", ["scheduled", "canceled"])
def test_storage_selection_snapshot_requires_every_phase_field_and_preserves_integer_limits(phase):
    payload = _storage_selection_payload(phase)
    for key in payload:
        event = build_notification(event_id="storage:missing", kind=BillingNotification.STORAGE_SELECTION_CHANGED,
                                   payload={k: v for k, v in payload.items() if k != key})
        assert event.safe_payload == {}, key
    payload["storage_selection_version"] = "2147483647"
    if phase == "scheduled":
        payload.update(storage_target_capacity_bytes="500000000000", storage_cycle="year",
                       storage_current_capacity_bytes="9223372036854775807", storage_next_amount_minor="9223372036854775807")
    else:
        payload["storage_target_capacity_bytes"] = "9223372036854775807"
        payload.update(storage_cycle="secret", storage_effective_at="secret", storage_next_amount_minor="secret")
    event = build_notification(event_id="storage:limit", kind=BillingNotification.STORAGE_SELECTION_CHANGED, payload=payload)
    assert event.safe_payload["storage_selection_version"] == "2147483647"
    if phase == "canceled":
        assert set(event.safe_payload) == set(_storage_selection_payload(phase))
    assert "secret" not in notification_copy(event)[1]


def test_method_required_event_is_allowlisted_and_not_a_refund_event() -> None:
    from twobrain_rec_server.billing.events import (
        BillingEvent,
        event_id_for,
        notification_kind_for,
    )

    assert notification_kind_for("renewal.method_required") is BillingNotification.RENEWAL_METHOD_REQUIRED
    assert BillingEvent("renewal.method_required").value == "renewal.method_required"
    assert event_id_for(
        event_type="renewal.method_required",
        subject_ref="renewal:" + "a" * 32 + ":20261230T120000Z",
    ) == "renewal.method_required:renewal:" + "a" * 32 + ":20261230T120000Z"


def test_method_required_copy_is_bounded_neutral_and_private() -> None:
    event = build_notification(
        event_id="renewal.method_required:synthetic",
        kind=BillingNotification.RENEWAL_METHOD_REQUIRED,
        payload={
            "access_until": "30.12.2026 15:00",
            "action_path": "/billing/payment-method",
            "email": "private@example.test",
            "provider_id": "pay_secret",
            "amount_minor": "100000",
            "last4": "4242",
            "invoice": "INV-1",
        },
    )

    assert event.safe_payload == {
        "access_until": "30.12.2026 15:00",
        "action_path": "/billing/payment-method",
    }
    title, body = notification_copy(event)
    assert title == "Нужен способ оплаты для продления"
    assert "сохранённый способ оплаты не найден" in body
    assert "Конец оплаченного периода: 30.12.2026 15:00 МСК" in body
    for forbidden in ("private@example.test", "pay_secret", "4242", "INV-1", "возврат", "не списан"):
        assert forbidden not in body


@pytest.mark.parametrize("access_until", ["31.02.2026 10:00", "завтра", "30.12.2026", None, 5])
def test_method_required_invalid_date_uses_a_truthful_fallback(access_until) -> None:
    event = build_notification(
        event_id="renewal.method_required:synthetic",
        kind=BillingNotification.RENEWAL_METHOD_REQUIRED,
        payload={"access_until": access_until, "action_path": "/billing/payment-method"},
    )

    assert "access_until" not in event.safe_payload
    _, body = notification_copy(event)
    assert "Срок оплаченного периода указан в кабинете" in body
    assert "МСК" not in body


def test_method_required_is_mandatory_even_when_optional_mail_is_off() -> None:
    event = build_notification(
        event_id="renewal.method_required:synthetic",
        kind=BillingNotification.RENEWAL_METHOD_REQUIRED,
        payload={"access_until": "30.12.2026 15:00"},
    )
    outbox = NotificationOutbox()

    assert outbox.enqueue(event, recipient_id="user-1", marketing_allowed=False) is not None

def test_transient_purge_incident_event_is_allowlisted() -> None:
    from twobrain_rec_server.billing.events import notification_kind_for

    assert (
        notification_kind_for("transient_purge.incident")
        is BillingNotification.TRANSIENT_PURGE_INCIDENT
    )


def test_transient_purge_incident_copy_is_bounded_and_private() -> None:
    event = build_notification(
        event_id="transient_purge:" + "a" * 32 + ":overdue",
        kind=BillingNotification.TRANSIENT_PURGE_INCIDENT,
        payload={
            "due_at": "30.12.2026 15:00",
            "action_path": "/meetings",
            "meeting_title": "Секретная встреча",
            "storage_key": "organizations/x/workspaces/y/meetings/z",
            "email": "private@example.test",
        },
    )

    assert event.safe_payload == {"due_at": "30.12.2026 15:00"}
    title, body = notification_copy(event, support_email="support@example.test")
    assert title == "Временное аудио не удалено вовремя"
    assert "до 30.12.2026 15:00 МСК" in body
    assert "не был удалён вовремя" in body
    assert "Задержка зафиксирована для проверки" in body
    assert "транскрипт и заметки" in body
    assert "support@example.test" in body
    for forbidden in (
        "Секретная", "organizations/", "private@example.test", "автоматически", "продолжается",
    ):
        assert forbidden not in body


@pytest.mark.parametrize("due_at", ["31.02.2026 10:00", "скоро", "30.12.2026", None, 7])
def test_transient_purge_incident_invalid_date_uses_a_truthful_fallback(due_at) -> None:
    event = build_notification(
        event_id="transient_purge:synthetic:overdue",
        kind=BillingNotification.TRANSIENT_PURGE_INCIDENT,
        payload={"due_at": due_at},
    )

    assert event.safe_payload == {}
    _, body = notification_copy(event)
    assert "в установленный срок" in body
    assert "МСК" not in body
    assert "до до" not in body


def test_transient_purge_incident_is_mandatory_even_when_optional_mail_is_off() -> None:
    event = build_notification(
        event_id="transient_purge:synthetic:overdue",
        kind=BillingNotification.TRANSIENT_PURGE_INCIDENT,
        payload={"due_at": "30.12.2026 15:00"},
    )

    assert NotificationOutbox().enqueue(
        event, recipient_id="user-1", marketing_allowed=False,
    ) is not None


def test_fair_use_overdue_phase_is_a_bounded_fact_not_a_confirmation() -> None:
    event = build_notification(
        event_id="fair_use.review:" + "a" * 32 + ":overdue",
        kind=BillingNotification.FAIR_USE_REVIEW,
        payload={
            "phase": "overdue",
            "fair_use_review_id": "11111111-1111-4111-8111-111111111111",
            "capability": "server_processing",
            "reason": "resale",
            "review_by": "13.12.2026 12:00",
            "evidence_ref": "incident:secret",
        },
    )

    assert event.safe_payload["phase"] == "overdue"
    assert "evidence_ref" not in event.safe_payload
    title, body = notification_copy(event)
    assert title == "Срок проверки истёк"
    assert "решение пока не сохранено" in body
    assert "Это не подтверждает основание" in body
    assert "13.12.2026 12:00 МСК" in body
    for forbidden in ("incident:secret", "подтверждено по результатам", "возмещ"):
        assert forbidden not in body


def test_payment_success_payload_keeps_planned_and_actual_periods_separate() -> None:
    invoice = BillingInvoice(
        safe_number="INV-FR105",
        amount_minor=1200,
        currency="RUB",
        plan_snapshot={
            "purchased_duration": "month",
            "planned_service_starts_at": "2026-12-01T00:00:00+00:00",
            "planned_service_ends_at": "2027-01-01T00:00:00+00:00",
        },
    )

    payload = payment_success_payload(
        invoice,
        periods=[(
            datetime(2026, 12, 3, tzinfo=UTC),
            datetime(2027, 1, 3, tzinfo=UTC),
        )],
        action_path="/billing",
    )

    event = build_notification(
        event_id="payment:fr105:succeeded",
        kind=BillingNotification.PAYMENT_SUCCEEDED,
        payload=payload,
    )
    assert event.safe_payload["planned_service_periods"] == "01.12.2026 03:00 — 01.01.2027 03:00"
    assert event.safe_payload["service_periods"] == "03.12.2026 03:00 — 03.01.2027 03:00"
    assert "Запланированный период" in notification_copy(event)[1]


def test_payment_success_payload_omits_invalid_planned_period() -> None:
    invoice = BillingInvoice(
        safe_number="INV-FR105-INVALID",
        amount_minor=1200,
        currency="RUB",
        plan_snapshot={
            "planned_service_starts_at": "not-a-date",
            "planned_service_ends_at": "2027-01-01T00:00:00+00:00",
        },
    )
    payload = payment_success_payload(
        invoice,
        periods=[(
            datetime(2026, 12, 3, tzinfo=UTC),
            datetime(2027, 1, 3, tzinfo=UTC),
        )],
        action_path="/billing",
    )
    assert "planned_service_periods" not in payload
