"""Russian presentation helpers for the admin panel.

Raw database codes (`failed_terminal`, `policy_blocked`, ...) and raw numbers
(seconds, bytes) never go straight into the page: templates call these helpers.
The visible convention of the admin panel is to avoid the letter «ё».
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_DASH = "—"

LABELS: dict[str, dict[str, str]] = {
    "processing": {
        "not_submitted": "Не отправлена",
        "pending_processing": "Ожидает обработки",
        "starting": "Запускается",
        "workflow_started": "Обработка запущена",
        "submitting": "Отправляется",
        "submitted": "Отправлена",
        "polling": "Идет обработка",
        "waiting_retry": "Ждет повтора",
        "blocked_unknown": "Остановлена, причина неизвестна",
        "importing": "Загружается результат",
        "processed": "Готово",
        "blocked": "Остановлена",
        "failed_retryable": "Ошибка, будет повтор",
        "failed_terminal": "Ошибка, повтора не будет",
        "canceled": "Отменена",
    },
    "deletion": {
        "none": "Не удаляется",
        "requested": "Удаление запрошено",
        "deleting": "Удаляется",
        "active_purge_complete": "Удалено, ждет окончания срока резервных копий",
        "pending_backup_expiry": "Ждет окончания срока резервных копий",
        "complete": "Удалено",
        "retryable_failed": "Ошибка удаления, будет повтор",
        "terminal_failed": "Ошибка удаления",
        "policy_blocked": "Удаление остановлено правилами",
        "post_egress_limit": "Ограничено после выдачи данных",
        "local_purge_unverified": "Копии на устройствах не подтверждены",
    },
    "retention": {
        "not_configured": "Срок хранения не настроен",
        "active": "Срок хранения действует",
        "unsafe": "Срок хранения небезопасен",
        "blocked": "Срок хранения остановлен",
        "expired": "Срок хранения истек",
    },
    "access": {
        "allowed": "Разрешен",
        "denied_cross_workspace": "Другое рабочее пространство",
        "denied_not_admin": "Нужны права администратора",
        "unavailable_missing_artifact": "Нет файлов",
        "unavailable_deletion_active": "Встреча удаляется",
        "unavailable_retention_or_lifecycle_block": "Остановлен правилами хранения",
        "unavailable_post_egress_limit": "Ограничен после выдачи данных",
        "denied_audit_unavailable": "Журнал аудита недоступен",
    },
    "artifact": {
        "audio": "Аудио",
        "transcript": "Расшифровка",
        "summary": "Краткое содержание",
        "package": "Пакет для выгрузки",
        "meeting": "Встреча",
    },
    "egress_state": {
        "available": "Доступно",
        "policy_blocked": "Запрещено правилами",
        "missing": "Отсутствует",
        "processing": "Готовится",
        "preparing": "Готовится",
        "failed": "Ошибка",
        "deleted": "Удалено",
        "deletion_in_progress": "Удаляется",
        "owner_only": "Только владелец",
        "audit_unavailable": "Журнал аудита недоступен",
        "denied": "Отказано",
        "metadata_only": "Только сведения",
        "unavailable": "Недоступно",
    },
    "egress_action": {
        "download": "Скачивание",
        "export": "Выгрузка",
        "disabled": "Отключено",
    },
    "reason": {
        # Причины ограничений на выдачу данных.
        "meeting_deletion_active": "Встреча удаляется",
        "policy_allowed": "Разрешено правилами",
        "server_mediated_review_playback": "Воспроизведение через сервер",
        "policy_filtered_package": "Пакет собран по правилам доступа",
        "export_revision_stale": "Версия выгрузки устарела",
        "transcript_unavailable": "Расшифровка недоступна",
        "stored_summary_revision_unpinned": "Версия краткого содержания не зафиксирована",
        "stored_summary_not_publishable": "Краткое содержание нельзя выдать",
        "stored_summary_missing": "Краткого содержания нет",
        "ready_package_downloaded": "Готовый пакет уже скачан",
        "playback_range_not_satisfiable": "Запрошенный фрагмент недоступен",
        "no_allowed_artifacts": "Нет разрешенных файлов",
        "missing_playback_artifact": "Нет файла для воспроизведения",
        "export_generation_failed": "Не удалось собрать выгрузку",
        "export_expired": "Выгрузка устарела",
        "diarization_not_confirmed": "Разделение по говорящим не подтверждено",
        "combined_components_unavailable": "Не хватает частей для общей выгрузки",
        "reconciliation_pending": "Идет сверка данных",
        "canonical_ready": "Готово",
        "audio_not_archived": "Аудио не сохранено в архиве",
        "no_audio": "Нет аудио",
        "meeting_deleted": "Встреча удалена",
        "canonical_artifact_missing": "Нет итогового файла",
        "access_denied": "Нет доступа",
        # Причины действий администраторов и удаления.
        "user_request": "По просьбе пользователя",
        "retention_expired": "Истек срок хранения",
        "policy_blocked": "Остановлено правилами рабочего пространства",
        "retry": "Повторная попытка",
        "account_close": "Закрытие аккаунта",
        "policy_violation": "Нарушение правил",
        "employee_left": "Сотрудник ушел из компании",
        "role_change": "Сменились обязанности",
        "security": "Безопасность аккаунта",
        "other": "Другая причина",
        "admin_revoke": "Отозвано администратором",
        "admin_marked_non_target": "Администратор: это не программа для встреч",
        "runtime_validation_needed": "Нужна проверка во время работы",
        "owner_membership_changed": "Изменился состав владельцев",
        "same_target": "Тот же сервис",
    },
    "quota_risk": {
        "not_configured": "Лимит не настроен",
        "ok": "В пределах лимита",
        "near_limit": "Близко к лимиту",
        "exceeded": "Лимит превышен",
    },
    "quota_policy": {
        "not_configured": "Лимиты не настроены",
        "active": "Лимиты действуют",
        "inactive": "Лимиты отключены",
        "display_only": "Только показ, без ограничений",
    },
    "freshness": {
        "fresh": "Данные актуальны",
        "incomplete": "Данные неполные",
        "unknown": "Нет данных",
        "unavailable": "Нет данных",
        "source_backed": "Считается по данным системы",
    },
    "metric_family": {
        "adoption": "Подключение",
        "usage": "Использование",
        "funnel": "Путь встреч",
        "reliability": "Надежность",
        "governance": "Контроль и аудит",
    },
    "metric_source": {
        "identity": "Учетные записи",
        "usage_rollup": "Сводки использования",
        "meeting_store": "Хранилище встреч",
        "normalization_store": "Подготовка аудио",
        "processing_recovery": "Восстановление обработки",
        "audit_journal": "Журнал аудита",
        "billing_reconciliation": "Сверка платежей",
        "billing_notifications": "Письма об оплате",
        "billing_storage": "Резерв хранилища",
    },
    "metric_denominator": {
        "workspace members": "участники рабочего пространства",
        "workspace usage days": "дни использования",
        "meetings": "встречи",
        "playback normalization jobs": "задачи подготовки аудио",
        "processing workflows": "задачи обработки",
        "admin audit events": "события аудита",
        "billing operations": "платежные операции",
        "billing notification deliveries": "отправки писем об оплате",
        "storage reservations": "резервы хранилища",
        "observed provider refunds": "возвраты по данным платежной системы",
    },
    "metric_definition": {
        "active_users": "Число участников с активным доступом",
        "recording_minutes": "Сумма минут записи по дневным сводкам",
        "server_known_meetings": "Встречи, принятые сервером",
        "problem_meetings": "Встречи, у которых обработка остановилась или закончилась ошибкой",
        "playback_normalization_backlog": "Записи, которым еще нужен готовый звук",
        "processing_retryable_backlog": "Задачи обработки, ожидающие повтора или восстановления",
        "admin_audit_events": "Число записей в журнале действий администраторов",
        "billing_unknown_operations": "Платежи, исход которых ждет подтверждения ЮKassa",
        "billing_notification_failures": "Письма об оплате, которые не удалось отправить или идет повтор",
        "billing_storage_reserved_bytes": "Объем хранилища, зарезервированный под архив воспроизведения",
        "billing_observed_refunds": "Возвраты, подтвержденные платежной системой (только наблюдение)",
    },
    "provider": {
        "email": "Почта",
        "email_magic_link": "Почта (ссылка для входа)",
        "yandex": "Яндекс",
        "vk": "ВКонтакте",
    },
    "platform": {
        "macos": "macOS",
        "windows": "Windows",
        "web": "Браузер",
    },
    "audit_source": {
        "admin_audit_events": "Действия администраторов",
        "auth_audit_events": "Вход и аккаунты",
        "meeting_egress_audit_events": "Выдача данных встреч",
        "meeting_lifecycle_audit_events": "Жизненный цикл встреч",
    },
    "audit_object": {
        "user": "Пользователь",
        "invitation": "Приглашение",
        "meeting": "Встреча",
        "auth": "Вход",
        "meeting_detection_candidate": "Кандидат ВКС",
        "meeting_detection_registry_version": "Версия списка программ ВКС",
        "workspace_subscription": "Подписка",
    },
    "audit_outcome": {
        "accepted": "Принято",
        "allowed": "Разрешено",
        "completed": "Выполнено",
        "success": "Успешно",
        "denied": "Отказано",
        "failed": "Ошибка",
        "failure": "Неудача",
        "blocked": "Остановлено",
        "skipped": "Пропущено",
    },
    "audit_action": {
        # Действия администраторов.
        "invite_created": "Создано приглашение",
        "invite_revoked": "Приглашение отозвано",
        "invite_resent": "Приглашение отправлено еще раз",
        "membership_updated": "Изменены роль или статус пользователя",
        "file_review_accessed": "Открыт просмотр встречи",
        "publish_registry_version": "Опубликован список программ ВКС",
        "mark_non_target": "Программа отмечена как не для встреч",
        "merge_existing_target": "Кандидат ВКС объединен с известной программой",
        "add_diagnostic_only_draft": "Создан черновик программы ВКС",
        "request_runtime_validation": "Запрошена проверка программы ВКС",
        "request_package_validation": "Запрошена проверка пакета программы ВКС",
        # Выдача данных встреч.
        "content_export_requested": "Запрошена выгрузка содержимого",
        "content_export_completed": "Выгрузка содержимого готова",
        "content_export_failed": "Выгрузка содержимого не удалась",
        "content_export_denied": "В выгрузке содержимого отказано",
        "export_requested": "Запрошена выгрузка",
        "export_completed": "Выгрузка готова",
        "export_denied": "В выгрузке отказано",
        "download_requested": "Запрошено скачивание",
        "download_stream_prepared": "Скачивание подготовлено",
        "download_denied": "В скачивании отказано",
        "playback_requested": "Запрошено воспроизведение",
        "playback_stream_prepared": "Воспроизведение подготовлено",
        "playback_denied": "В воспроизведении отказано",
        # Жизненный цикл встреч.
        "deletion_requested": "Запрошено удаление встречи",
        "retention_evaluated": "Проверен срок хранения",
        "retention_policy_blocked": "Срок хранения остановлен правилами",
        "local_purge_acknowledged": "Удаление копий на устройстве подтверждено",
        "local_purge_expired": "Время подтверждения удаления на устройстве истекло",
        "recording_origin_canceled": "Запись отменена на устройстве",
        "playback_normalization_cancelled": "Подготовка аудио отменена",
        "playback_normalization_temp_cleaned": "Временные файлы подготовки аудио очищены",
        # Вход и учетные записи.
        "workspace_join_offer_accepted": "Принято приглашение в рабочее пространство",
        "workspace_join_offer_rejected": "Приглашение отклонено",
        "workspace_session_activated": "Вход в рабочее пространство",
        "provider_link_started": "Начато подключение способа входа",
        "provider_link_callback_verified": "Способ входа подтвержден",
        "provider_link_callback_rejected": "Подключение способа входа отклонено",
        "provider_link_confirmed": "Способ входа подключен",
        "provider_link_conflict": "Конфликт при подключении способа входа",
        "provider_link_expired": "Срок подключения способа входа истек",
        "provider_callback_success": "Успешный вход через внешний сервис",
        "provider_callback_failed": "Неудачный вход через внешний сервис",
        "browser_logout": "Выход из кабинета",
    },
    "candidate_state": {
        "new": "Новый",
        "non_target": "Не программа для встреч",
        "merged": "Объединен с известной программой",
        "diagnostic_only_draft": "Черновик, только диагностика",
        "validation_needed": "Ждет проверки",
        "promoted_global": "Опубликовано для всех",
        "merged_global": "Объединено для всех",
        "non_target_global": "Исключено для всех",
    },
    "candidate_kind": {
        "unknown_native_app": "Программа macOS",
        "unknown_browser_domain": "Браузерный домен",
        "unknown_windows_publisher": "Программа Windows",
    },
    "candidate_reason": {
        "stable_mic_duration": "Долго работает с микрофоном",
        "repeated_observation": "Замечено несколько раз",
        "manual_record_nearby": "Рядом начинали запись вручную",
        "calendar_or_join_hint": "Есть признаки встречи в календаре",
        "vks_name_token": "В названии есть слова про встречи",
        "known_vks_vendor": "Известный разработчик ВКС",
        "known_registry_neighbor": "Похоже на известную программу",
        "long_duration_bucket": "Долгие сеансы",
    },
    "support_mode": {
        "prompt_enabled": "Подсказка включена",
        "diagnostic_only": "Только диагностика",
        "disabled": "Выключено",
    },
    "registry_status": {
        "draft": "Черновик",
        "published": "Опубликован",
    },
    "registry_source": {
        "admin": "Администратор",
        "admin_candidate_review": "Разбор кандидатов",
        "global_admin_review": "Глобальный разбор кандидатов",
        "migration": "Миграция",
    },
    "outcome_key": {
        "observed": "замечено",
        "promptEligible": "можно было предложить запись",
        "prompted": "предложено",
    },
}

# Выбор причины в формах: порядок важен, первое значение «Не указана».
MEMBERSHIP_REASON_CHOICES: tuple[tuple[str, str], ...] = (
    ("", "Не указана"),
    ("policy_violation", LABELS["reason"]["policy_violation"]),
    ("employee_left", LABELS["reason"]["employee_left"]),
    ("role_change", LABELS["reason"]["role_change"]),
    ("security", LABELS["reason"]["security"]),
    ("other", LABELS["reason"]["other"]),
)
MEMBERSHIP_REASON_CODES = frozenset(code for code, _ in MEMBERSHIP_REASON_CHOICES if code)

DELETION_REASON_CHOICES: tuple[tuple[str, str], ...] = (
    ("user_request", LABELS["reason"]["user_request"]),
    ("retention_expired", LABELS["reason"]["retention_expired"]),
    ("policy_blocked", LABELS["reason"]["policy_blocked"]),
)

INVITATION_PROVIDER_CHOICES: tuple[tuple[str, str], ...] = (
    ("", "Любой способ входа"),
    ("email", LABELS["provider"]["email"]),
    ("yandex", LABELS["provider"]["yandex"]),
    ("vk", LABELS["provider"]["vk"]),
)

AUDIT_OUTCOME_CHOICES: tuple[str, ...] = (
    "completed",
    "allowed",
    "accepted",
    "success",
    "denied",
    "failed",
    "failure",
    "blocked",
    "skipped",
)
AUDIT_OBJECT_CHOICES: tuple[str, ...] = (
    "user",
    "invitation",
    "meeting",
    "auth",
    "meeting_detection_candidate",
    "meeting_detection_registry_version",
)

PROCESSING_FILTER_CODES: tuple[str, ...] = tuple(LABELS["processing"])
DELETION_FILTER_CODES: tuple[str, ...] = tuple(LABELS["deletion"])
FILE_TYPE_CODES: tuple[str, ...] = ("audio", "transcript", "summary", "meeting")
METRIC_FAMILY_CODES: tuple[str, ...] = tuple(LABELS["metric_family"])

# Сообщения после действий. В адрес попадают только короткие коды.
NOTICE_TEXT: dict[str, str] = {
    "invitation_created": "Приглашение создано. Оно действует 7 дней.",
    "invitation_revoked": "Приглашение отозвано.",
    "invitation_resent": "Приглашение продлено, на почту отправлено напоминание о входе.",
    "membership_updated": "Изменения сохранены.",
    "membership_unchanged": "Вы ничего не изменили.",
    "candidate_non_target": "Программа отмечена как не предназначенная для встреч.",
    "candidate_validation": "Проверка запрошена.",
    "global_candidate_promoted": "Сервис опубликован в общем списке для всех клиентов.",
    "global_candidate_merged": "Сигнал объединен с существующим сервисом в общем списке.",
    "global_candidate_non_target": "Добавлено глобальное правило исключения.",
    "global_rule_toggled": "Статус глобального правила обновлен.",
    "review_logged": "Открытие встречи записано в журнал аудита.",
    "export_requested": "Пакет для выгрузки запрошен. Состояние файлов показано ниже.",
    "deletion_requested": "Удаление встречи запрошено. Оно выполняется в фоне.",
}
ERROR_TEXT: dict[str, str] = {
    "last_owner_protection": (
        "Нельзя понизить или заблокировать последнего активного владельца. "
        "Сначала назначьте другого владельца."
    ),
    "admin_role_authority_forbidden": (
        "Администратор не может менять владельцев и других администраторов."
    ),
    "admin_forbidden": "У вас нет прав на это действие.",
    "admin_user_not_found": "Пользователь не найден в этом рабочем пространстве.",
    "invitation_duplicate_active": "Для этого контакта уже есть действующее приглашение.",
    "invalid_invitation_target": "Проверьте контакт: он указан неверно.",
    "invitation_already_completed": "Приглашение уже принято, отозвать его нельзя.",
    "invitation_expired": "Срок приглашения истек. Создайте новое приглашение.",
    "invitation_not_found": "Приглашение не найдено.",
    "invitation_resend_unavailable": "Отправить еще раз можно только приглашение на почту.",
    "invitation_delivery_unavailable": "Письмо сейчас не удалось отправить. Попробуйте позже.",
    "workspace_invitation_unavailable": (
        "Приглашения доступны только в корпоративном рабочем пространстве."
    ),
    "meeting_detection_candidate_not_found": "Программа не найдена в очереди.",
    "meeting_not_found": "Встреча не найдена в этом рабочем пространстве.",
    "confirm_required": "Поставьте галочку «Понимаю последствия» и повторите действие.",
    "status_403": "У вас нет прав на это действие.",
    "status_404": "Нужный объект не найден.",
    "status_409": "Сейчас это действие недоступно. Обновите страницу и проверьте состояние.",
    "status_422": "Проверьте введенные данные и повторите действие.",
    "status_503": "Сервис временно недоступен. Попробуйте позже.",
    "action_failed": "Не удалось выполнить действие. Попробуйте еще раз.",
}


def admin_label(group: str, value: object, default: str | None = None) -> str:
    """Return the Russian label of ``value`` or the raw value as the last resort."""
    if value is None or value == "":
        return default if default is not None else _DASH
    text = str(value)
    label = LABELS.get(group, {}).get(text)
    if label is not None:
        return label
    return default if default is not None else text


def reason_label(value: object) -> str:
    """Labels for reason codes, also accepting access-outcome codes."""
    if value is None or value == "":
        return _DASH
    text = str(value)
    return LABELS["reason"].get(text) or LABELS["access"].get(text) or text


def outcome_counts_text(outcomes: Mapping[str, Any] | None) -> str:
    if not outcomes:
        return _DASH
    return ", ".join(
        f"{LABELS['outcome_key'].get(str(key), str(key))}: {value}"
        for key, value in outcomes.items()
    )


def format_duration(seconds: object) -> str:
    """3721 -> «1 ч 02 мин», 125 -> «2 мин 05 сек», 45 -> «45 сек»."""
    total = _non_negative_int(seconds)
    if total is None:
        return _DASH
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} ч {minutes:02d} мин"
    if minutes:
        return f"{minutes} мин {secs:02d} сек" if secs else f"{minutes} мин"
    return f"{secs} сек"


def format_minutes(minutes: object) -> str:
    """Whole minutes with a unit: 45 -> «45 мин», 125 -> «2 ч 05 мин»."""
    total = _non_negative_int(minutes)
    if total is None:
        return _DASH
    hours, rest = divmod(total, 60)
    if hours:
        return f"{hours} ч {rest:02d} мин"
    return f"{rest} мин"


def format_bytes(value: object) -> str:
    """Decimal units (base 1000): 100000000 -> «100 МБ», 1500 -> «1,5 КБ»."""
    total = _non_negative_int(value)
    if total is None:
        return _DASH
    if total < 1000:
        return f"{total} Б"
    size = float(total)
    for unit in ("КБ", "МБ", "ГБ", "ТБ"):
        size /= 1000
        text = f"{size:.1f}"
        # 999,95 КБ округляется до «1000,0»: переходим к следующей единице.
        if float(text) < 1000 or unit == "ТБ":
            text = text.replace(".", ",")
            if text.endswith(",0"):
                text = text[:-2]
            return f"{text} {unit}"
    return f"{total} Б"  # pragma: no cover - the loop always returns


def name_or_id(names: Mapping[str, str] | None, identifier: object) -> str:
    """Display name with the identifier as a fallback."""
    if identifier is None or identifier == "":
        return _DASH
    key = str(identifier)
    return (names or {}).get(key) or key


def _non_negative_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None
    return max(number, 0)


def error_code_for_problem(status: int, code: str) -> str:
    """Short error code that is safe to put in a redirect address."""
    if code in ERROR_TEXT:
        return code
    fallback = f"status_{status}"
    return fallback if fallback in ERROR_TEXT else "action_failed"
