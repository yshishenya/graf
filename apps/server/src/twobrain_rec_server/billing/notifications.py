from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.billing.catalog import classify_storage_threshold
from twobrain_rec_server.db.models import BillingInvoice, BillingNotificationDelivery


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
    REFERRAL_CREDIT = "referral_credit"
    REFERRAL_AVAILABLE = "referral_available"
    REFERRAL_APPLIED = "referral_applied"
    REFERRAL_REVERSED = "referral_reversed"
    RENEWAL_UNKNOWN = "renewal_unknown"
    RENEWAL_UPCOMING = "renewal_upcoming"
    RENEWAL_ATTEMPT_FAILED = "renewal_attempt_failed"
    RENEWAL_LATE_SUCCESS = "renewal_late_success"
    RENEWAL_LATE_SUCCESS_REFUSED = "renewal_late_success_refused"
    RENEWAL_MANUAL_RESUME = "renewal_manual_resume"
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
        BillingNotification.RENEWAL_LATE_SUCCESS,
        BillingNotification.RENEWAL_LATE_SUCCESS_REFUSED,
        BillingNotification.RENEWAL_MANUAL_RESUME,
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


@dataclass(frozen=True, slots=True)
class NotificationDelivery:
    event_id: str
    recipient_id: str
    channel: str
    state: str = "pending"
    attempts: int = 0
    last_error_code: str | None = None


class NotificationOutbox:
    """Idempotent metadata-only outbox primitive; persistence is supplied by support outbox."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], NotificationDelivery] = {}

    def enqueue(
        self,
        event: NotificationEvent,
        *,
        recipient_id: str,
        channel: str = "email",
        marketing_allowed: bool = True,
    ) -> NotificationDelivery | None:
        if not recipient_id.strip() or channel not in {"email", "in_app"}:
            raise ValueError("notification recipient or channel is invalid")
        if (
            channel == "email"
            and not marketing_allowed
            and event.kind not in MANDATORY_NOTIFICATION_KINDS
        ):
            return None
        key = (event.event_id, recipient_id, channel)
        existing = self._rows.get(key)
        if existing is not None:
            return existing
        row = NotificationDelivery(event.event_id, recipient_id, channel)
        self._rows[key] = row
        return row

    def mark_delivered(
        self, *, event_id: str, recipient_id: str, channel: str
    ) -> NotificationDelivery:
        key = (event_id, recipient_id, channel)
        row = self._rows[key]
        delivered = NotificationDelivery(
            row.event_id,
            row.recipient_id,
            row.channel,
            "delivered",
            row.attempts,
            row.last_error_code,
        )
        self._rows[key] = delivered
        return delivered

    def mark_failed(
        self,
        *,
        event_id: str,
        recipient_id: str,
        channel: str,
        error_code: str,
        retryable: bool = True,
    ) -> NotificationDelivery:
        key = (event_id, recipient_id, channel)
        row = self._rows[key]
        attempts = row.attempts + 1
        failed = NotificationDelivery(
            row.event_id,
            row.recipient_id,
            row.channel,
            "retry" if retryable and attempts < 5 else "failed",
            attempts,
            error_code[:64],
        )
        self._rows[key] = failed
        return failed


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


def notification_copy(
    event: NotificationEvent,
    *,
    support_email: str | None = None,
) -> tuple[str, str]:
    """Russian-first copy built only from allowlisted event fields."""
    payload = event.safe_payload
    if event.kind == BillingNotification.STORAGE_SELECTION_CHANGED:
        snapshot = build_notification(event_id=event.event_id, kind=event.kind, payload=payload).safe_payload
        if not snapshot:
            return "Выбор хранилища", "Актуальные условия и состояние проверьте в управлении хранилищем."
        saved = datetime.fromisoformat(snapshot["storage_selection_saved_at"]).astimezone(ZoneInfo("Europe/Moscow"))
        when = saved.strftime("%d.%m.%Y %H:%M:%S МСК")
        target = snapshot["storage_target_capacity_bytes"]
        tail = "Актуальные условия и состояние проверьте в управлении хранилищем."
        if snapshot["storage_selection_phase"] == "canceled":
            return "Отмена выбора хранилища сохранена", (
                f"Вы отменили сохранённый выбор хранилища {when}. Удалённый будущий выбор: {target} байт. "
                "Это действие не создавало платёж, не сокращало оплаченные права "
                f"и не подтверждало новую цену. {tail}"
            )
        effective = datetime.fromisoformat(snapshot["storage_effective_at"]).astimezone(ZoneInfo("Europe/Moscow"))
        rubles, kopecks = divmod(int(snapshot["storage_next_amount_minor"]), 100)
        price = f"{rubles:,}".replace(",", " ") + f",{kopecks:02d} ₽"
        cycle = {"month": "месяц", "year": "год"}[snapshot["storage_cycle"]]
        return "Выбор хранилища сохранён", (
            f"Вы сохранили выбор хранилища {when}. В принятом расчёте: "
            f"исходный объём {snapshot['storage_current_capacity_bytes']} байт, выбранный объём {target} байт; "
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
            f"{snapshot['storage_used_bytes']} из {snapshot['storage_capacity_bytes']} байт. "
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
    support_instruction = (
        f" Напишите в поддержку: {support_email}."
        if support_email and "\n" not in support_email and "\r" not in support_email
        else " Обратитесь в поддержку через историю платежей."
    )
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
        BillingNotification.STORAGE_SELECTION_CHANGED: (
            "Выбор объёма обновлён",
            "Изменён выбор хранилища для следующего ещё не оплаченного периода. Текущий оплаченный объём сохранён. Проверьте объём, дату и полную цену в кабинете.",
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
        BillingNotification.STORAGE_THRESHOLD: (
            "Заканчивается место",
            "Проверьте использование хранилища или увеличьте его емкость.",
        ),
        BillingNotification.RECEIPT_AVAILABLE: (
            "Чек доступен",
            "Откройте историю платежей, чтобы посмотреть чек.",
        ),
        BillingNotification.REFERRAL_CREDIT: (
            "Начислен реферальный бонус",
            "Дополнительные дни применены к вашему оплачиваемому периоду.",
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
        BillingNotification.RENEWAL_LATE_SUCCESS: (
            "Продление подтверждено поздно",
            "Мы восстановили оплаченный период. Проверьте дату следующего списания.",
        ),
        BillingNotification.RENEWAL_LATE_SUCCESS_REFUSED: (
            "Платеж подтвержден после отключения продления",
            "Платный период не включен, потому что разрешение на продление было отозвано."
            + support_instruction,
        ),
        BillingNotification.RENEWAL_MANUAL_RESUME: (
            "Подписку можно возобновить",
            "Продление не подтверждено. Если хотите снова включить автопродление, откройте управление подпиской.",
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
        BillingNotification.ACCOUNT_CLOSE: (
            "Закрытие аккаунта",
            "Проверьте запланированную дату и последствия удаления данных в кабинете.",
        ),
    }
    return copy[event.kind]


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
        BillingNotification.STORAGE_SELECTION_CHANGED: set(),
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
        BillingNotification.RENEWAL_LATE_SUCCESS: {"invoice"},
        BillingNotification.RENEWAL_LATE_SUCCESS_REFUSED: {"invoice"},
        BillingNotification.RENEWAL_MANUAL_RESUME: {"invoice"},
        BillingNotification.RENEWAL_METHOD_REQUIRED: {"access_until"},
        BillingNotification.TRANSIENT_PURGE_INCIDENT: {"due_at"},
        BillingNotification.TRIAL_STARTED: {"trial_starts_at", "trial_ends_at"},
        BillingNotification.TRIAL_ENDING: {"trial_starts_at", "trial_ends_at"},
        BillingNotification.TRIAL_EXPIRED: {"trial_starts_at", "trial_ends_at"},
        BillingNotification.STORAGE_THRESHOLD: set(),
        BillingNotification.REFERRAL_CREDIT: set(),
        BillingNotification.REFERRAL_AVAILABLE: {"referral_expiry"},
        BillingNotification.REFERRAL_APPLIED: {"referral_days", "referral_start", "referral_end"},
        BillingNotification.REFERRAL_REVERSED: {"referral_reversed"},
        BillingNotification.FAIR_USE_REVIEW: {"capability", "reason", "review_by", "phase", "fair_use_review_id"},
        BillingNotification.ACCOUNT_CLOSE: set(),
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
            if key in {"review_by", "access_until", "scheduled_at", "referral_expiry",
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
