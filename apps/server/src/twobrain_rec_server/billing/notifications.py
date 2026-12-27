from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from html import escape
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.admin.presentation import format_bytes
from twobrain_rec_server.billing.catalog import classify_storage_threshold
from twobrain_rec_server.db.models import BillingInvoice, BillingNotificationDelivery
from twobrain_rec_server.domain.languages import current_ui_locale, locale_to_lang


class BillingNotification(StrEnum):
    TRIAL_STARTED = "trial_started"
    TRIAL_ENDING = "trial_ending"
    TRIAL_EXPIRED = "trial_expired"
    PAYMENT_SUCCEEDED = "payment_succeeded"
    PAYMENT_FAILED = "payment_failed"
    SERVICE_RECONCILIATION = "service_reconciliation"
    AUTORENEWAL_DISABLED = "autorenewal_disabled"
    AUTORENEWAL_ENABLED = "autorenewal_enabled"
    STORAGE_SELECTION_CHANGED = "storage_selection_changed"
    STORAGE_THRESHOLD = "storage_threshold"
    RECEIPT_AVAILABLE = "receipt_available"
    REFERRAL_AVAILABLE = "referral_available"
    REFERRAL_APPLIED = "referral_applied"
    REFERRAL_REVERSED = "referral_reversed"
    RENEWAL_UNKNOWN = "renewal_unknown"
    RENEWAL_UPCOMING = "renewal_upcoming"
    RENEWAL_ATTEMPT_FAILED = "renewal_attempt_failed"
    RENEWAL_METHOD_REQUIRED = "renewal_method_required"
    TRANSIENT_PURGE_INCIDENT = "transient_purge_incident"
    FAIR_USE_REVIEW = "fair_use_review"
    ACCOUNT_CLOSE = "account_close"


REFERRAL_NOTICE_KINDS = frozenset({
    BillingNotification.REFERRAL_AVAILABLE,
    BillingNotification.REFERRAL_APPLIED,
    BillingNotification.REFERRAL_REVERSED,
})


MANDATORY_NOTIFICATION_KINDS = frozenset(
    {
        BillingNotification.TRIAL_EXPIRED,
        BillingNotification.PAYMENT_SUCCEEDED,
        BillingNotification.PAYMENT_FAILED,
        BillingNotification.SERVICE_RECONCILIATION,
        BillingNotification.AUTORENEWAL_DISABLED,
        BillingNotification.AUTORENEWAL_ENABLED,
        BillingNotification.STORAGE_SELECTION_CHANGED,
        BillingNotification.RECEIPT_AVAILABLE,
        BillingNotification.RENEWAL_UNKNOWN,
        BillingNotification.RENEWAL_UPCOMING,
        BillingNotification.RENEWAL_ATTEMPT_FAILED,
        BillingNotification.RENEWAL_METHOD_REQUIRED,
        BillingNotification.TRANSIENT_PURGE_INCIDENT,
        BillingNotification.FAIR_USE_REVIEW,
        BillingNotification.ACCOUNT_CLOSE,
    }
)


@dataclass(frozen=True, slots=True)
class NotificationEvent:
    event_id: str
    kind: BillingNotification
    safe_payload: dict[str, str]


STORAGE_SELECTION_EMAIL_CHANNEL = "storage_email"


class DurableNotificationOutbox:
    """Transactional DB outbox; the caller commits with the business mutation."""

    async def enqueue(
        self,
        db: AsyncSession,
        event: NotificationEvent,
        *,
        workspace_id: UUID,
        recipient_id: UUID,
        channel: str = "email",
        marketing_allowed: bool = True,
    ) -> BillingNotificationDelivery | None:
        if channel not in {"email", "in_app"} and not (
            channel == STORAGE_SELECTION_EMAIL_CHANNEL
            and event.kind == BillingNotification.STORAGE_SELECTION_CHANGED
        ):
            raise ValueError("notification channel is invalid")
        if (
            channel == "email"
            and not marketing_allowed
            and event.kind not in MANDATORY_NOTIFICATION_KINDS
        ):
            return None
        row = await db.scalar(
            select(BillingNotificationDelivery)
            .where(
                BillingNotificationDelivery.workspace_id == workspace_id,
                BillingNotificationDelivery.event_id == event.event_id,
                BillingNotificationDelivery.recipient_id == recipient_id,
                BillingNotificationDelivery.channel == channel,
            )
            .with_for_update()
        )
        if row is not None:
            return row
        row = BillingNotificationDelivery(
            workspace_id=workspace_id,
            event_id=event.event_id,
            recipient_id=recipient_id,
            channel=channel,
            template_key=event.kind.value,
            state="pending",
            safe_payload=event.safe_payload,
        )
        db.add(row)
        await db.flush()
        return row

    async def mark_failed(
        self,
        db: AsyncSession,
        *,
        workspace_id: UUID,
        event_id: str,
        recipient_id: UUID,
        channel: str,
        error_code: str,
        retryable: bool = True,
    ) -> BillingNotificationDelivery:
        row = await db.scalar(
            select(BillingNotificationDelivery)
            .where(
                BillingNotificationDelivery.workspace_id == workspace_id,
                BillingNotificationDelivery.event_id == event_id,
                BillingNotificationDelivery.recipient_id == recipient_id,
                BillingNotificationDelivery.channel == channel,
            )
            .with_for_update()
        )
        if row is None:
            raise ValueError("notification delivery is missing")
        row.attempts += 1
        row.last_error_code = error_code[:64]
        row.state = "retry" if retryable and row.attempts < 5 else "failed"
        return row

    async def mark_delivered(
        self,
        db: AsyncSession,
        *,
        workspace_id: UUID,
        event_id: str,
        recipient_id: UUID,
        channel: str,
    ) -> BillingNotificationDelivery:
        row = await db.scalar(
            select(BillingNotificationDelivery)
            .where(
                BillingNotificationDelivery.workspace_id == workspace_id,
                BillingNotificationDelivery.event_id == event_id,
                BillingNotificationDelivery.recipient_id == recipient_id,
                BillingNotificationDelivery.channel == channel,
            )
            .with_for_update()
        )
        if row is None:
            raise ValueError("notification delivery is missing")
        row.state = "delivered"
        row.delivered_at = datetime.now(UTC)
        return row


def payment_success_payload(
    invoice: BillingInvoice,
    *,
    periods: Iterable[tuple[datetime, datetime]],
    action_path: str,
) -> dict[str, object]:
    """Snapshot confirmed actual periods plus the immutable planned interval."""
    zone = ZoneInfo("Europe/Moscow")
    payload: dict[str, object] = {
        "invoice": invoice.safe_number,
        "amount_minor": str(invoice.amount_minor),
        "currency": invoice.currency,
        "service_periods": "; ".join(
            f"{start.astimezone(zone):%d.%m.%Y %H:%M} — {end.astimezone(zone):%d.%m.%Y %H:%M}"
            for start, end in periods
        ),
        "action_path": action_path,
    }
    snapshot = invoice.plan_snapshot if isinstance(invoice.plan_snapshot, dict) else {}
    planned_start = snapshot.get("planned_service_starts_at")
    planned_end = snapshot.get("planned_service_ends_at")
    if isinstance(planned_start, str) and isinstance(planned_end, str):
        try:
            start = datetime.fromisoformat(planned_start)
            end = datetime.fromisoformat(planned_end)
        except ValueError:
            pass
        else:
            if start.tzinfo is not None and end.tzinfo is not None and start < end:
                payload["planned_service_periods"] = (
                    f"{start.astimezone(zone):%d.%m.%Y %H:%M} — "
                    f"{end.astimezone(zone):%d.%m.%Y %H:%M}"
                )
    purchased_duration = snapshot.get("purchased_duration")
    if isinstance(purchased_duration, str):
        payload["purchased_duration"] = purchased_duration
    return payload


_RU_NEXT_ATTEMPT_IMMEDIATE = "после подтверждения возобновления, в ближайшее время"


def _resolve_notification_lang(locale: str | None) -> str:
    resolved = locale if isinstance(locale, str) and locale.strip() else current_ui_locale()
    return locale_to_lang(resolved)


def _format_storage_bytes(value: int, *, lang: str) -> str:
    if lang != "en":
        return format_bytes(value)
    total = max(int(value), 0)
    if total < 1000:
        return f"{total} B"
    size = float(total)
    for unit in ("KB", "MB", "GB", "TB"):
        size /= 1000
        text = f"{size:.1f}"
        if float(text) < 1000 or unit == "TB":
            if text.endswith(".0"):
                text = text[:-2]
            return f"{text} {unit}"
    return f"{total} B"


def _format_rub_amount(amount_minor: int, *, lang: str) -> str:
    rubles, kopecks = divmod(amount_minor, 100)
    if lang == "en":
        return f"{rubles:,}.{kopecks:02d} RUB"
    return f"{rubles:,}".replace(",", " ") + f",{kopecks:02d} ₽"


def _notification_copy_en(
    event: NotificationEvent,
    *,
    support_email: str | None = None,
) -> tuple[str, str]:
    payload = event.safe_payload
    if event.kind == BillingNotification.STORAGE_SELECTION_CHANGED:
        snapshot = build_notification(event_id=event.event_id, kind=event.kind, payload=payload).safe_payload
        if not snapshot:
            return "Storage selection", "Check the current terms and status in storage settings."
        saved = datetime.fromisoformat(snapshot["storage_selection_saved_at"]).astimezone(ZoneInfo("Europe/Moscow"))
        when = saved.strftime("%d.%m.%Y %H:%M:%S MSK")
        target = _format_storage_bytes(int(snapshot["storage_target_capacity_bytes"]), lang="en")
        tail = "Check the current terms and status in storage settings."
        if snapshot["storage_selection_phase"] == "canceled":
            return "Storage selection cancellation saved", (
                f"You canceled your saved storage selection on {when}. Removed upcoming selection: {target}. "
                "This action did not create a payment, did not reduce paid entitlements, "
                f"and did not confirm a new price. {tail}"
            )
        effective = datetime.fromisoformat(snapshot["storage_effective_at"]).astimezone(ZoneInfo("Europe/Moscow"))
        price = _format_rub_amount(int(snapshot["storage_next_amount_minor"]), lang="en")
        cycle = {"month": "monthly", "year": "yearly"}[snapshot["storage_cycle"]]
        current_capacity = _format_storage_bytes(int(snapshot["storage_current_capacity_bytes"]), lang="en")
        return "Storage selection saved", (
            f"You saved a storage selection on {when}. In the accepted estimate: "
            f"current capacity {current_capacity}, selected capacity {target}; "
            f"billing cycle: {cycle}, total price {price}. Start of the next unpaid period "
            f"was listed as {effective:%d.%m.%Y %H:%M:%S} MSK. "
            "Saving this selection did not create a payment now and did not change previously paid entitlements. " + tail
        )
    if event.kind == BillingNotification.ACCOUNT_CLOSE:
        snapshot = build_notification(event_id=event.event_id, kind=event.kind, payload=payload).safe_payload
        if not snapshot:
            return "Account closure", "Check the current status in account settings."
        dates = {
            key: datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M:%S MSK")
            for key, value in snapshot.items() if key.endswith("_at")
        }
        requested, finalize = dates["account_close_requested_at"], dates["account_close_finalize_at"]
        if snapshot["phase"] == "canceled":
            return "Account closure cancellation saved", (
                f"You canceled account closure on {dates['account_close_canceled_at']}. "
                f"Closure was originally scheduled on {requested}, with a cancellation deadline of {finalize}. "
                "Check the current status in account settings."
            )
        return "Account closure scheduled", (
            f"You scheduled account closure on {requested}. Cancellation deadline: {finalize}. "
            "Check the current status and details in account settings."
        )
    if event.kind == BillingNotification.STORAGE_THRESHOLD:
        snapshot = build_notification(event_id=event.event_id, kind=event.kind, payload=payload).safe_payload
        if not snapshot:
            return "Storage usage", "Check your current usage in your account."
        used_str = _format_storage_bytes(int(snapshot["storage_used_bytes"]), lang="en")
        cap_str = _format_storage_bytes(int(snapshot["storage_capacity_bytes"]), lang="en")
        return (
            f"Storage: {snapshot['storage_level']}% threshold reached",
            f"As of {snapshot['storage_observed_at']} MSK, {used_str} of {cap_str} was in use. "
            "Review your current usage and options to free up or restore space in your account. "
            "If you have multiple workspaces, select the right workspace using the workspace switcher.",
        )
    amount = payload.get("amount_minor")
    if amount and payload.get("currency") == "RUB":
        price = _format_rub_amount(int(amount), lang="en")
    else:
        price = "shown in your account"
    if event.kind == BillingNotification.RENEWAL_UPCOMING:
        cycle = {"month": "monthly", "year": "yearly"}.get(payload.get("cycle"), "shown in your account")
        method = f"•••• {payload['last4']}" if "last4" in payload else "saved payment method"
        scheduled = f"{payload['scheduled_at']} MSK" if "scheduled_at" in payload else "shown in your account"
        end = f"{payload['access_until']} MSK" if "access_until" in payload else "shown in your account"
        return (
            "Upcoming renewal reminder",
            f"Personal plan, billing cycle: {cycle}. Scheduled amount at the time of this notice: {price}. "
            f"First scheduled charge attempt: {scheduled}; "
            f"end of paid period: {end}. Payment method: {method}. "
            "Check your current status and manage renewal in your account.",
        )
    invoice = event.safe_payload.get("invoice")
    suffix = f" Payment reference: {invoice}." if invoice else ""
    fair_use_capability = {
        "server_processing": "meeting processing",
        "storage": "storage",
        "exports": "data export",
    }.get(event.safe_payload.get("capability", ""), "one of the features")
    fair_use_reason = {
        "automated_bulk": "automated bulk processing",
        "resale": "resale or third-party service provision",
        "limit_circumvention": "circumvention of technical limits",
        "security_abuse": "suspected security abuse",
    }.get(event.safe_payload.get("reason", ""), "verifiable non-personal usage")
    fair_use_deadline = (
        f"{event.safe_payload['review_by']} MSK"
        if "review_by" in event.safe_payload
        else "within 24 hours"
    )
    if event.kind == BillingNotification.FAIR_USE_REVIEW and payload.get("phase") in {
        "notice", "appealed", "cleared", "confirmed", "overdue",
    }:
        title, result = {
            "notice": ("Usage review opened", "The start of the review has been recorded."),
            "appealed": ("Appeal received", "Your first appeal has been recorded."),
            "cleared": ("Review outcome recorded", "The grounds were not confirmed or no longer apply."),
            "confirmed": ("Review outcome recorded", "The grounds were confirmed following review."),
            "overdue": ("Review deadline passed", "The review deadline has passed and no decision has been recorded yet."),
        }[payload["phase"]]
        if payload["phase"] == "overdue":
            return title, (
                f"{result} This does not confirm the grounds. Feature: {fair_use_capability}. "
                f"Reason: {fair_use_reason}. Review deadline was: {fair_use_deadline}. "
                "Check your current status, submit an appeal, or contact support in your account."
            )
        return title, (
            f"{result} Feature: {fair_use_capability}. Reason: {fair_use_reason}. "
            f"Initial review deadline: {fair_use_deadline}. "
            "Your current status and available actions are shown in your account. "
            "A recorded outcome does not confirm whether any restriction is currently active or lifted."
        )
    renewal_access_until = (
        f"on {event.safe_payload['access_until']} MSK"
        if "access_until" in event.safe_payload
        else "at the end of your paid period"
    )
    ended_at = f" on {event.safe_payload['access_until']} MSK" if "access_until" in event.safe_payload else ""
    purge_support = (
        f" For details, contact support at {support_email}."
        if support_email and "\n" not in support_email and "\r" not in support_email
        else " For details, contact GRAF support."
    )
    trial_title = {
        BillingNotification.TRIAL_STARTED: "Your trial has started",
        BillingNotification.TRIAL_ENDING: "Your trial is ending soon",
        BillingNotification.TRIAL_EXPIRED: "Your trial has ended",
    }.get(event.kind)
    if trial_title:
        start, end = payload.get("trial_starts_at"), payload.get("trial_ends_at")
        if not start or not end:
            return trial_title, "Check your trial dates and current plan in your account."
        dates = f"Start: {start} MSK. End: {end} MSK."
        terms = "The trial is available once, with no card required and no automatic charge."
        free = (
            ' After it ends, your account switches to the "Free" plan.'
            if event.kind == BillingNotification.TRIAL_EXPIRED else ""
        )
        return trial_title, f"{dates} {terms}{free}"
    raw_next_attempt = payload.get("next_attempt_label")
    if not raw_next_attempt:
        next_attempt = "shown in subscription settings"
    elif raw_next_attempt == _RU_NEXT_ATTEMPT_IMMEDIATE:
        next_attempt = "shortly after renewal confirmation"
    else:
        next_attempt = raw_next_attempt
    referral_expiry = payload.get("referral_expiry")
    referral_days = payload.get("referral_days")
    referral_start = payload.get("referral_start")
    referral_end = payload.get("referral_end")
    referral_reversed = payload.get("referral_reversed")
    copy = {
        BillingNotification.SERVICE_RECONCILIATION: (
            "Verifying delivery of your paid service",
            f"Your payment was confirmed, but service activation requires verification. The payment has been sent for financial reconciliation. Check details and support options in your payment history.{suffix}",
        ),
        BillingNotification.AUTORENEWAL_DISABLED: (
            "Auto-renewal disabled",
            "Future automatic charges are turned off. Your paid access remains active until the end of the current period. If a payment has already been submitted, its status continues to be checked in payment history.",
        ),
        BillingNotification.AUTORENEWAL_ENABLED: (
            "Auto-renewal enabled",
            f"You confirmed enabling auto-renewal. Accepted amount: {price}. "
            f"Next scheduled attempt in the accepted offer: {next_attempt}. "
            "Check your current status or cancel anytime in subscription settings.",
        ),
        BillingNotification.PAYMENT_SUCCEEDED: (
            "Payment confirmed",
            f"Your payment has been confirmed. Amount: {price}. "
            + (f"Granted service periods: {payload['service_periods']} MSK."
               if "service_periods" in payload else "The service period is shown in your payment history.")
            + (f" Planned period: {payload['planned_service_periods']} MSK."
               if payload.get("planned_service_periods")
               and payload.get("planned_service_periods") != payload.get("service_periods")
               else "")
            + (" In GRAF, the new paid period started after the previous period ended."
               if payload.get("renewal_timing") == "after_cutoff" else "")
            + f"{suffix} Check your receipt and current status in payment history.",
        ),
        BillingNotification.PAYMENT_FAILED: (
            "Renewal unsuccessful",
            f"Your paid period ended{ended_at}; "
            "your account moved to the Free plan. "
            "No further automatic charge attempts are scheduled after this period ends. "
            "Check your current status and available actions in your account.",
        ),
        BillingNotification.RECEIPT_AVAILABLE: (
            "Receipt available",
            "Open your payment history to view your receipt.",
        ),
        BillingNotification.REFERRAL_AVAILABLE: (
            "Referral bonus available",
            f"You can apply this bonus until {referral_expiry} MSK." if referral_expiry
            else "Check the bonus expiration date in your account.",
        ),
        BillingNotification.REFERRAL_APPLIED: (
            "Referral bonus applied",
            f"Days added: {referral_days}. Bonus period: from {referral_start} to {referral_end} MSK."
            if referral_days and referral_start and referral_end
            else "Check your bonus period in your account.",
        ),
        BillingNotification.REFERRAL_REVERSED: (
            "Referral bonus reversed",
            f"Bonus reversal was recorded on {referral_reversed} MSK." if referral_reversed
            else "Check your account for details about the bonus adjustment.",
        ),
        BillingNotification.RENEWAL_UNKNOWN: (
            "Renewal status at period end",
            "At the end of your paid period, your account moved to the Free plan because "
            "the payment result was not yet known. "
            "No duplicate charge was created. "
            "Check the current payment and plan status in your account.",
        ),
        BillingNotification.RENEWAL_ATTEMPT_FAILED: (
            "Renewal charge failed",
            f"The renewal payment did not go through.{suffix} "
            f"Access will end {renewal_access_until}. "
            "Check your payment card in your account to renew your subscription.",
        ),
        BillingNotification.RENEWAL_METHOD_REQUIRED: (
            "Payment method required for renewal",
            "No saved payment method was found when checking renewal, "
            "so automatic renewal cannot charge your account. "
            + (f"End of paid period: {event.safe_payload['access_until']} MSK."
               if "access_until" in event.safe_payload
               else "The end of your paid period is shown in your account.")
            + ' Add a payment method in the "Payment method" section of your account.',
        ),
        BillingNotification.TRANSIENT_PURGE_INCIDENT: (
            "Temporary audio was not deleted on time",
            "A temporary recording file processed without audio archiving was scheduled for deletion "
            + (f"by {event.safe_payload['due_at']} MSK" if "due_at" in event.safe_payload
               else "within the scheduled window")
            + ", but was not deleted on time. The delay has been logged for review. "
            "Your completed result (transcript and notes) is unaffected."
            + purge_support,
        ),
        BillingNotification.FAIR_USE_REVIEW: (
            "Usage review in progress",
            f'The "{fair_use_capability}" feature may be temporarily restricted. '
            f"Reason: {fair_use_reason}. Review deadline: {fair_use_deadline}. "
            "Open your account to submit an appeal or contact support.",
        ),
    }
    return copy[event.kind]


def notification_copy(
    event: NotificationEvent,
    *,
    support_email: str | None = None,
    locale: str | None = None,
) -> tuple[str, str]:
    """Localized transactional copy built only from allowlisted event fields."""
    if _resolve_notification_lang(locale) == "en":
        return _notification_copy_en(event, support_email=support_email)
    payload = event.safe_payload
    if event.kind == BillingNotification.STORAGE_SELECTION_CHANGED:
        snapshot = build_notification(event_id=event.event_id, kind=event.kind, payload=payload).safe_payload
        if not snapshot:
            return "Выбор хранилища", "Актуальные условия и состояние проверьте в управлении хранилищем."
        saved = datetime.fromisoformat(snapshot["storage_selection_saved_at"]).astimezone(ZoneInfo("Europe/Moscow"))
        when = saved.strftime("%d.%m.%Y %H:%M:%S МСК")
        target = format_bytes(int(snapshot["storage_target_capacity_bytes"]))
        tail = "Актуальные условия и состояние проверьте в управлении хранилищем."
        if snapshot["storage_selection_phase"] == "canceled":
            return "Отмена выбора хранилища сохранена", (
                f"Вы отменили сохранённый выбор хранилища {when}. Удалённый будущий выбор: {target}. "
                "Это действие не создавало платёж, не сокращало оплаченные права "
                f"и не подтверждало новую цену. {tail}"
            )
        effective = datetime.fromisoformat(snapshot["storage_effective_at"]).astimezone(ZoneInfo("Europe/Moscow"))
        rubles, kopecks = divmod(int(snapshot["storage_next_amount_minor"]), 100)
        price = f"{rubles:,}".replace(",", " ") + f",{kopecks:02d} ₽"
        cycle = {"month": "месяц", "year": "год"}[snapshot["storage_cycle"]]
        return "Выбор хранилища сохранён", (
            f"Вы сохранили выбор хранилища {when}. В принятом расчёте: "
            f"исходный объём {format_bytes(int(snapshot['storage_current_capacity_bytes']))}, выбранный объём {target}; "
            f"период {cycle}, полная цена {price}. Начало следующего неоплаченного периода "
            f"было указано как {effective:%d.%m.%Y %H:%M:%S} МСК. "
            "Это сохранение выбора не создавало платёж сейчас и не меняло ранее оплаченные права. " + tail
        )
    if event.kind == BillingNotification.ACCOUNT_CLOSE:
        snapshot = build_notification(event_id=event.event_id, kind=event.kind, payload=payload).safe_payload
        if not snapshot:
            return "Закрытие аккаунта", "Проверьте текущий статус в настройках аккаунта."
        dates = {
            key: datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M:%S МСК")
            for key, value in snapshot.items() if key.endswith("_at")
        }
        requested, finalize = dates["account_close_requested_at"], dates["account_close_finalize_at"]
        if snapshot["phase"] == "canceled":
            return "Отмена закрытия аккаунта сохранена", (
                f"Вы отменили закрытие аккаунта {dates['account_close_canceled_at']}. "
                f"Планирование было сохранено {requested}, крайний срок отмены — {finalize}. "
                "Проверьте текущий статус в настройках аккаунта."
            )
        return "Планирование закрытия аккаунта сохранено", (
            f"Вы запланировали закрытие аккаунта {requested}. Крайний срок отмены: {finalize}. "
            "Проверьте текущий статус и последствия в настройках аккаунта."
        )
    if event.kind == BillingNotification.STORAGE_THRESHOLD:
        snapshot = build_notification(event_id=event.event_id, kind=event.kind, payload=payload).safe_payload
        if not snapshot:
            return "Использование хранилища", "Актуальное использование указано в кабинете."
        return (
            f"Хранилище: достигнут порог {snapshot['storage_level']}%",
            f"По состоянию на {snapshot['storage_observed_at']} МСК было занято "
            f"{format_bytes(int(snapshot['storage_used_bytes']))} из {format_bytes(int(snapshot['storage_capacity_bytes']))}. "
            "Посмотрите актуальное использование и способы освободить или восстановить объём в кабинете. "
            "Если пространств несколько, выберите нужное пространство штатным переключателем.",
        )
    amount = payload.get("amount_minor")
    if amount and payload.get("currency") == "RUB":
        rubles, kopecks = divmod(int(amount), 100)
        price = f"{rubles:,}".replace(",", " ") + f",{kopecks:02d} ₽"
    else:
        price = "указана в кабинете"
    if event.kind == BillingNotification.RENEWAL_UPCOMING:
        cycle = {"month": "месяц", "year": "год"}.get(payload.get("cycle"), "указан в кабинете")
        method = f"•••• {payload['last4']}" if "last4" in payload else "сохранённый способ оплаты"
        scheduled = payload.get("scheduled_at", "указана в кабинете")
        end = payload.get("access_until", "указан в кабинете")
        return (
            "Напоминание о продлении",
            f"Тариф «Личный», период: {cycle}. Сумма по расписанию на момент события: {price}. "
            f"Первая попытка по этому расписанию: {scheduled} МСК; "
            f"конец оплаченного периода: {end} МСК. Способ оплаты: {method}. "
            "Актуальный статус и управление — в кабинете.",
        )
    invoice = event.safe_payload.get("invoice")
    suffix = f" Номер платежа: {invoice}." if invoice else ""
    fair_use_capability = {
        "server_processing": "обработка встреч",
        "storage": "хранилище",
        "exports": "экспорт данных",
    }.get(event.safe_payload.get("capability", ""), "одна из функций")
    fair_use_reason = {
        "automated_bulk": "автоматизированная массовая обработка",
        "resale": "перепродажа или предоставление сервиса третьим лицам",
        "limit_circumvention": "обход технических ограничений",
        "security_abuse": "подозрение на злоупотребление безопасностью",
    }.get(event.safe_payload.get("reason", ""), "доказуемая неперсональная эксплуатация")
    fair_use_deadline = event.safe_payload.get("review_by", "в течение 24 часов")
    if event.kind == BillingNotification.FAIR_USE_REVIEW and payload.get("phase") in {
        "notice", "appealed", "cleared", "confirmed", "overdue",
    }:
        title, result = {
            "notice": ("Проверка использования принята", "Сохранено начало проверки."),
            "appealed": ("Апелляция принята", "Сохранена первая апелляция."),
            "cleared": ("Результат проверки сохранён", "Основание не подтверждено или больше не применяется."),
            "confirmed": ("Результат проверки сохранён", "Основание подтверждено по результатам рассмотрения."),
            "overdue": ("Срок проверки истёк", "Срок рассмотрения истёк, решение пока не сохранено."),
        }[payload["phase"]]
        if payload["phase"] == "overdue":
            return title, (
                f"{result} Это не подтверждает основание. Функция: {fair_use_capability}. "
                f"Причина: {fair_use_reason}. Срок рассмотрения был: {fair_use_deadline} МСК. "
                "Состояние и возможность подать апелляцию или обратиться в поддержку указаны в кабинете."
            )
        return title, (
            f"{result} Функция: {fair_use_capability}. Причина: {fair_use_reason}. "
            f"Первоначальный срок рассмотрения: {fair_use_deadline} МСК. "
            "Действующее состояние и доступные действия указаны в кабинете. "
            "Сохранённый результат не подтверждает фактическое включение или снятие ограничения."
        )
    renewal_access_until = event.safe_payload.get("access_until", "в конце оплаченного периода")
    ended_at = f" {event.safe_payload['access_until']} МСК" if "access_until" in event.safe_payload else ""
    purge_support = (
        f" За подробностями напишите в поддержку: {support_email}."
        if support_email and "\n" not in support_email and "\r" not in support_email
        else " За подробностями обратитесь в поддержку GRAF."
    )
    trial_title = {
        BillingNotification.TRIAL_STARTED: "Пробный период начался",
        BillingNotification.TRIAL_ENDING: "Пробный период скоро закончится",
        BillingNotification.TRIAL_EXPIRED: "Пробный период закончился",
    }.get(event.kind)
    if trial_title:
        start, end = payload.get("trial_starts_at"), payload.get("trial_ends_at")
        if not start or not end:
            return trial_title, "Даты и действующий тариф указаны в кабинете."
        dates = f"Начало: {start} МСК. Окончание: {end} МСК."
        terms = "Пробный период доступен один раз, без карты и автоматического списания."
        free = (
            " По окончании действует «Бесплатный» тариф."
            if event.kind == BillingNotification.TRIAL_EXPIRED else ""
        )
        return trial_title, f"{dates} {terms}{free}"
    referral_expiry = payload.get("referral_expiry")
    referral_days = payload.get("referral_days")
    referral_start = payload.get("referral_start")
    referral_end = payload.get("referral_end")
    referral_reversed = payload.get("referral_reversed")
    copy = {
        BillingNotification.SERVICE_RECONCILIATION: (
            "Проверяем предоставление оплаченной услуги",
            f"Оплата подтверждена, но предоставление услуги требует проверки. Платёж передан на финансовую сверку. Подробности и помощь — в истории платежей.{suffix}",
        ),
        BillingNotification.AUTORENEWAL_DISABLED: (
            "Автопродление отключено",
            "Новые автоматические списания отключены. Оплаченный доступ сохранён. Если платёж уже отправлен, его результат продолжает проверяться в истории.",
        ),
        BillingNotification.AUTORENEWAL_ENABLED: (
            "Автопродление включено",
            f"Вы подтвердили включение автопродления. Принятая сумма: {price}. "
            "Ближайшая попытка в принятом предложении: "
            f"{payload.get('next_attempt_label', 'указана в управлении подпиской')}. "
            "Актуальное состояние и отмена — в управлении подпиской.",
        ),
        BillingNotification.PAYMENT_SUCCEEDED: (
            "Платеж подтвержден",
            f"Оплата была подтверждена. Сумма: {price}. "
            + (f"Предоставленные периоды: {payload['service_periods']} МСК."
               if "service_periods" in payload else "Период указан в истории платежей.")
            + (f" Запланированный период: {payload['planned_service_periods']} МСК."
               if payload.get("planned_service_periods")
               and payload.get("planned_service_periods") != payload.get("service_periods")
               else "")
            + (" В GRAF новый оплаченный период начался после окончания предыдущего периода."
               if payload.get("renewal_timing") == "after_cutoff" else "")
            + f"{suffix} Чек и актуальный статус — в истории платежей.",
        ),
        BillingNotification.PAYMENT_FAILED: (
            "Продление не состоялось",
            f"Оплаченный период завершился{ended_at}; "
            "при переходе был выбран бесплатный тариф. "
            "Повторные автоматические попытки после окончания этого периода не планируются. "
            "Актуальный статус и доступные действия — в кабинете.",
        ),
        BillingNotification.RECEIPT_AVAILABLE: (
            "Чек доступен",
            "Откройте историю платежей, чтобы посмотреть чек.",
        ),
        BillingNotification.REFERRAL_AVAILABLE: (
            "Реферальный бонус доступен",
            f"Бонус можно применить до {referral_expiry} МСК." if referral_expiry
            else "Проверьте срок действия бонуса в кабинете.",
        ),
        BillingNotification.REFERRAL_APPLIED: (
            "Реферальный бонус применен",
            f"Добавлено дней: {referral_days}. Период бонуса: с {referral_start} до {referral_end} МСК."
            if referral_days and referral_start and referral_end
            else "Проверьте период бонуса в кабинете.",
        ),
        BillingNotification.REFERRAL_REVERSED: (
            "Реферальный бонус отменен",
            f"Отмена бонуса зафиксирована {referral_reversed} МСК." if referral_reversed
            else "Подробности об изменении бонуса доступны в кабинете.",
        ),
        BillingNotification.RENEWAL_UNKNOWN: (
            "Статус продления на конец периода",
            "При окончании оплаченного периода был включён бесплатный тариф: "
            "результат платежа ещё не был известен. "
            "Повторное списание при этом не создавалось. "
            "Актуальный статус платежа и тарифа — в кабинете.",
        ),
        BillingNotification.RENEWAL_ATTEMPT_FAILED: (
            "Списание не прошло",
            f"Оплата за продление не прошла.{suffix} "
            f"Доступ отключится {renewal_access_until} МСК. "
            "Проверьте карту в кабинете, чтобы продлить подписку.",
        ),
        BillingNotification.RENEWAL_METHOD_REQUIRED: (
            "Нужен способ оплаты для продления",
            "При проверке продления сохранённый способ оплаты не найден, "
            "поэтому автоматическое продление не сможет списать оплату. "
            + (f"Конец оплаченного периода: {event.safe_payload['access_until']} МСК."
               if "access_until" in event.safe_payload
               else "Срок оплаченного периода указан в кабинете.")
            + " Добавьте способ оплаты в разделе «Способ оплаты» кабинета.",
        ),
        BillingNotification.TRANSIENT_PURGE_INCIDENT: (
            "Временное аудио не удалено вовремя",
            "Временный файл записи, обработанной без сохранения аудио, должен был быть удалён "
            + (f"до {event.safe_payload['due_at']} МСК" if "due_at" in event.safe_payload
               else "в установленный срок")
            + ", но не был удалён вовремя. Задержка зафиксирована для проверки. "
            "Готовый результат (транскрипт и заметки) не затронут."
            + purge_support,
        ),
        BillingNotification.FAIR_USE_REVIEW: (
            "Проверяем использование",
            f"Функция «{fair_use_capability}» временно может быть ограничена. "
            f"Причина: {fair_use_reason}. Срок проверки: {fair_use_deadline} МСК. "
            "Откройте кабинет, чтобы подать апелляцию или обратиться в поддержку.",
        ),
    }
    return copy[event.kind]


def render_billing_notification_email(
    event: NotificationEvent,
    *,
    action_url: str | None = None,
    support_email: str | None = None,
    locale: str | None = None,
) -> tuple[str, str, str]:
    """Render localized subject, plain-text body, and HTML body for a billing email."""
    from twobrain_rec_server.auth.email_templates import (
        render_brand_email,
        render_plain_email,
    )

    lang = _resolve_notification_lang(locale)
    title, body = notification_copy(event, support_email=support_email, locale=locale)
    action_label = "Open GRAF" if lang == "en" else "Открыть кабинет"
    eyebrow = "GRAF Notification" if lang == "en" else "Уведомление GRAF"
    plain = render_plain_email(
        heading=title,
        lines=[body] if action_url is None else [body, "", f"{action_label}: {action_url}"],
        lang=lang,
    )
    html = render_brand_email(
        heading=title,
        preheader=body[:140],
        eyebrow=eyebrow,
        intro_html=(escape(body),),
        cta_label=action_label if action_url else None,
        cta_url=action_url,
        lang=lang,
    )
    return title, plain, html


def build_notification(
    *, event_id: str, kind: BillingNotification, payload: dict[str, object]
) -> NotificationEvent:
    if kind == BillingNotification.STORAGE_SELECTION_CHANGED:
        if not isinstance(payload, dict):
            return NotificationEvent(event_id, kind, {})
        phase = payload.get("storage_selection_phase")
        operation_id = payload.get("storage_selection_operation_id")
        if (phase not in ("scheduled", "canceled") or not isinstance(operation_id, str)
                or not re.fullmatch(r"[0-9a-f]{32}", operation_id)
                or payload.get("action_path") != "/billing/storage"):
            return NotificationEvent(event_id, kind, {})
        safe = {"storage_selection_phase": phase, "storage_selection_operation_id": operation_id,
                "action_path": "/billing/storage"}
        numeric = {"storage_selection_version": 2147483647,
                   "storage_target_capacity_bytes": 9223372036854775807}
        dates = ["storage_selection_saved_at"]
        if phase == "scheduled":
            if payload.get("storage_cycle") not in ("month", "year"):
                return NotificationEvent(event_id, kind, {})
            safe["storage_cycle"] = payload["storage_cycle"]
            numeric.update(storage_current_capacity_bytes=9223372036854775807,
                           storage_next_amount_minor=9223372036854775807)
            dates.append("storage_effective_at")
        for key, maximum in numeric.items():
            value = payload.get(key)
            if (not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value)
                    or int(value) > maximum):
                return NotificationEvent(event_id, kind, {})
            safe[key] = value
        for key in dates:
            value = payload.get(key)
            if not isinstance(value, str) or len(value) > 32:
                return NotificationEvent(event_id, kind, {})
            try:
                stamp = datetime.fromisoformat(value)
                if stamp.tzinfo is None or stamp.astimezone(UTC).isoformat() != value:
                    return NotificationEvent(event_id, kind, {})
                stamp.astimezone(ZoneInfo("Europe/Moscow"))
            except (ValueError, OverflowError):
                return NotificationEvent(event_id, kind, {})
            safe[key] = value
        if phase == "scheduled" and (
            not 5_000_000_000 <= int(safe["storage_target_capacity_bytes"]) <= 500_000_000_000
            or int(safe["storage_target_capacity_bytes"]) % 5_000_000_000
            or datetime.fromisoformat(safe["storage_effective_at"]) <= datetime.fromisoformat(safe["storage_selection_saved_at"])
        ):
            return NotificationEvent(event_id, kind, {})
        return NotificationEvent(event_id, kind, safe)
    if kind == BillingNotification.ACCOUNT_CLOSE:
        phase, request_id = payload.get("phase"), payload.get("account_close_request_id")
        if phase not in ("scheduled", "canceled") or not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id):
            return NotificationEvent(event_id, kind, {})
        safe = {"phase": phase, "account_close_request_id": request_id}
        keys = ["account_close_requested_at", "account_close_finalize_at"]
        if phase == "canceled":
            keys.append("account_close_canceled_at")
        for key in keys:
            value = payload.get(key)
            if not isinstance(value, str) or len(value) > 32:
                return NotificationEvent(event_id, kind, {})
            try:
                stamp = datetime.fromisoformat(value)
                if stamp.tzinfo is None or stamp.astimezone(UTC).isoformat() != value:
                    return NotificationEvent(event_id, kind, {})
                stamp.astimezone(ZoneInfo("Europe/Moscow"))
            except (ValueError, OverflowError):
                return NotificationEvent(event_id, kind, {})
            safe[key] = value
        safe["action_path"] = "/settings/account"
        return NotificationEvent(event_id, kind, safe)
    if kind == BillingNotification.STORAGE_THRESHOLD:
        safe = {}
        for key in ("storage_used_bytes", "storage_capacity_bytes"):
            value = payload.get(key)
            if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,18}", value):
                return NotificationEvent(event_id, kind, {})
            if int(value) > 9223372036854775807 or (key == "storage_capacity_bytes" and int(value) == 0):
                return NotificationEvent(event_id, kind, {})
            safe[key] = value
        observed = payload.get("storage_observed_at")
        if not isinstance(observed, str) or not re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4} [0-9]{2}:[0-9]{2}", observed):
            return NotificationEvent(event_id, kind, {})
        try:
            datetime.strptime(observed, "%d.%m.%Y %H:%M")
        except ValueError:
            return NotificationEvent(event_id, kind, {})
        band = classify_storage_threshold(used_bytes=int(safe["storage_used_bytes"]), capacity_bytes=int(safe["storage_capacity_bytes"]))
        level = {"80%": "80", "95%": "95", "full": "100"}.get(band)
        if level is None or payload.get("storage_level") != level:
            return NotificationEvent(event_id, kind, {})
        safe.update(storage_level=level, storage_observed_at=observed, action_path="/billing/usage")
        return NotificationEvent(event_id, kind, safe)
    allowed_keys = {
        BillingNotification.AUTORENEWAL_DISABLED: set(),
        BillingNotification.AUTORENEWAL_ENABLED: {"amount_minor", "currency", "next_attempt_label"},
        BillingNotification.PAYMENT_SUCCEEDED: {
            "invoice", "amount_minor", "currency", "service_periods",
            "planned_service_periods", "purchased_duration", "renewal_timing",
        },
        BillingNotification.SERVICE_RECONCILIATION: {"invoice"},
        BillingNotification.PAYMENT_FAILED: {"invoice", "access_until"},
        BillingNotification.RECEIPT_AVAILABLE: {"invoice"},
        BillingNotification.RENEWAL_UNKNOWN: {"invoice"},
        BillingNotification.RENEWAL_UPCOMING: {
            "amount_minor", "currency", "cycle", "scheduled_at", "access_until", "last4",
        },
        BillingNotification.RENEWAL_ATTEMPT_FAILED: {"invoice", "access_until"},
        BillingNotification.RENEWAL_METHOD_REQUIRED: {"access_until"},
        BillingNotification.TRANSIENT_PURGE_INCIDENT: {"due_at"},
        BillingNotification.TRIAL_STARTED: {"trial_starts_at", "trial_ends_at"},
        BillingNotification.TRIAL_ENDING: {"trial_starts_at", "trial_ends_at"},
        BillingNotification.TRIAL_EXPIRED: {"trial_starts_at", "trial_ends_at"},
        BillingNotification.REFERRAL_AVAILABLE: {"referral_expiry"},
        BillingNotification.REFERRAL_APPLIED: {"referral_days", "referral_start", "referral_end"},
        BillingNotification.REFERRAL_REVERSED: {"referral_reversed"},
        BillingNotification.FAIR_USE_REVIEW: {"capability", "reason", "review_by", "phase", "fair_use_review_id"},
    }[kind]
    safe: dict[str, str] = {}
    for key in allowed_keys:
        value = payload.get(key)
        if (
            key in {"trial_starts_at", "trial_ends_at"}
            or (kind == BillingNotification.FAIR_USE_REVIEW and key == "review_by")
            or (kind == BillingNotification.RENEWAL_METHOD_REQUIRED and key == "access_until")
            or (kind == BillingNotification.TRANSIENT_PURGE_INCIDENT and key == "due_at")
        ):
            if isinstance(value, str) and re.fullmatch(
                r"[0-9]{2}\.[0-9]{2}\.[0-9]{4} [0-9]{2}:[0-9]{2}", value
            ):
                try:
                    datetime.strptime(value, "%d.%m.%Y %H:%M")
                except ValueError:
                    continue
                safe[key] = value
            continue
        if key in {"service_periods", "planned_service_periods", "next_attempt_label"}:
            if not isinstance(value, str) or len(value) > 4096:
                continue
            stamp = r"[0-9]{2}\.[0-9]{2}\.[0-9]{4} [0-9]{2}:[0-9]{2}"
            if key in {"service_periods", "planned_service_periods"}:
                if not re.fullmatch(rf"{stamp} — {stamp}(?:; {stamp} — {stamp})*", value):
                    continue
                try:
                    periods = [
                        [datetime.strptime(part, "%d.%m.%Y %H:%M") for part in pair.split(" — ")]
                        for pair in value.split("; ")
                    ]
                    if any(start > end for start, end in periods):
                        continue
                except ValueError:
                    continue
            elif value != "после подтверждения возобновления, в ближайшее время":
                if not re.fullmatch(
                    r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}, [0-9]{2}:[0-9]{2} "
                    r"\(UTC(?:[+-][0-9]{2}:[0-9]{2})?\)", value,
                ):
                    continue
                try:
                    datetime.strptime(
                        value.replace("UTC)", "+00:00)").replace("UTC", ""),
                        "%d.%m.%Y, %H:%M (%z)",
                    )
                except ValueError:
                    continue
            safe[key] = value
            continue
        pattern = {
            "amount_minor": r"[1-9][0-9]{0,18}",
            "currency": r"RUB",
            "cycle": r"month|year",
            "last4": r"[0-9]{4}",
            "referral_days": r"[1-9][0-9]{0,2}",
            "renewal_timing": r"after_cutoff",
            "phase": r"notice|appealed|cleared|confirmed|overdue",
            "fair_use_review_id": r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        }.get(key) or (
            r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}"
            if key in {"access_until", "scheduled_at", "referral_expiry",
                       "referral_start", "referral_end", "referral_reversed"}
            else r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}"
        )
        if isinstance(value, str) and re.fullmatch(pattern, value):
            safe[key] = value
    action_path = payload.get("action_path")
    if kind == BillingNotification.FAIR_USE_REVIEW:
        safe["action_path"] = "/account/fair-use"
    elif kind in REFERRAL_NOTICE_KINDS:
        safe["action_path"] = "/referrals"
    elif kind == BillingNotification.TRANSIENT_PURGE_INCIDENT:
        pass  # No cabinet page exists for this incident; the letter carries no link.
    elif isinstance(action_path, str) and re.fullmatch(
        r"/(?:account|settings|billing|meetings)(?:/[A-Za-z0-9_-]+){0,8}",
        action_path,
    ):
        safe["action_path"] = action_path
    return NotificationEvent(event_id, kind, safe)
