from __future__ import annotations

import re

from twobrain_rec_server.cabinet import view_models as cabinet_view_models
from twobrain_rec_server.cabinet.templates import render_template, trusted_component_html
from twobrain_rec_server.domain.languages import current_ui_lang
from twobrain_rec_server.domain.speaker_turns import UNKNOWN_SPEAKER_LABEL, unknown_speaker_label


def _page_shell(
    title: str,
    content: str | None = None,
    *,
    embedded: bool,
    page_template: str = "cabinet/pages/shell.html",
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    content_source: str = "cabinet.shell",
    active_nav: str = "meetings",
    profile=None,
    **context,
) -> str:
    navigation = cabinet_view_models.cabinet_navigation(active=active_nav, embedded=embedded)
    settings_active = context.pop("settings_active", "overview")
    settings_navigation = context.pop(
        "settings_navigation",
        cabinet_view_models.settings_category_navigation(
            embedded=embedded,
            active=settings_active,
        ),
    )
    content_template = context.pop("content_template", None)
    if content is None and content_template:
        content = render_template(
            content_template,
            embedded=embedded,
            navigation=navigation,
            settings_navigation=settings_navigation,
            settings_active=settings_active,
            csrf_token=csrf_token,
            **context,
        )
        content_source = "cabinet.shell"
    if content is not None:
        context["content"] = trusted_component_html(content, source=content_source)
    resolved_profile = profile or getattr(context.get("account_surface"), "profile", None)
    shell = render_template(
        page_template,
        embedded=embedded,
        navigation=navigation,
        settings_navigation=settings_navigation,
        settings_active=settings_active,
        profile=resolved_profile,
        csrf_token=csrf_token,
        **context,
    )
    resolved_surface_mode = "desktop_embedded" if embedded else "standalone_browser"
    asset_profile = context.pop("asset_profile", None)
    if asset_profile is None:
        if page_template == "cabinet/pages/public_reader_shell.html":
            asset_profile = "public_reader"
        elif page_template == "cabinet/pages/public_summary_shell.html":
            asset_profile = "public_summary"
        else:
            asset_profile = "cabinet"
    return render_template(
        "cabinet/base.html",
        title=title,
        surface_mode=resolved_surface_mode,
        asset_profile=asset_profile,
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=resolved_profile,
        content=trusted_component_html(shell, source="cabinet.shell"),
    )


UI_TEXT: dict[str, str] = {
    "Access": "Доступ",
    "Access state is unavailable.": "Статус доступа недоступен.",
    "Action Items": "Действия",
    "Assistant": "Ассистент",
    "Available": "Доступно",
    "Can view": "Может смотреть",
    "Blocked": "Заблокировано",
    "Copy link": "Ссылка",
    "Decisions": "Решения",
    "Delete planned": "Удаление запланировано",
    "Delete this meeting everywhere GRAF controls": "Удалить встречу в системах GRAF",
    "Delete this meeting everywhere GRAF controls.": "Удалить встречу везде, где ее контролирует GRAF.",
    "Disabled": "Выключено",
    "Disabled by policy": "Заблокировано",
    "Download": "Скачать",
    "Evidence": "Фрагменты",
    "Export": "Экспорт",
    "Export package": "Экспорт",
    "Export ready": "Экспорт готов",
    "Failed": "Сбой",
    "Files already downloaded or exported are outside GRAF deletion control.": "Уже скачанные или экспортированные файлы находятся вне последующего удаления в GRAF.",
    "Files already downloaded or exported are outside later GRAF revocation. Deleting a meeting can remove what GRAF controls, not copies already saved elsewhere.": "Уже скачанные или экспортированные файлы находятся вне последующего отзыва в GRAF. Удаление встречи может убрать то, что контролирует GRAF, но не копии, уже сохраненные где-то еще.",
    "Follow-ups": "Продолжение",
    "Incoming system": "Входящий звук",
    "Interface language": "Язык интерфейса",
    "Key points": "Ключевое",
    "Local only": "Только локально",
    "Local microphone": "Микрофон",
    "Meeting processing needs operator review before outcomes can be trusted.": "Обработку встречи нужно проверить оператору, прежде чем доверять итогам.",
    "More": "Еще",
    "No access activity yet.": "Событий доступа пока нет.",
    "No active user grants.": "Активных доступов для пользователей нет.",
    "No exportable artifacts yet.": "Файлы для выгрузки пока недоступны.",
    "No lifecycle activity yet.": "Событий жизненного цикла пока нет.",
    "No lifecycle rows yet.": "Строк жизненного цикла пока нет.",
    "No local purge acknowledgement has been received yet.": "Подтверждение локальной очистки еще не получено.",
    "Not available": "Недоступно",
    "Notes": "Итоги",
    "On": "Вкл",
    "Off": "Выкл",
    "Open in browser": "Открыть в браузере",
    "Outcome deferred": "Итоги отложены",
    "Outcome source": "Источник итогов",
    "Outcomes blocked": "Итоги заблокированы",
    "Outcomes deferred": "Итоги отложены",
    "Outcomes not requested": "Итоги не запрошены",
    "Outcomes processing": "Итоги готовятся",
    "Outcomes unavailable": "Итоги недоступны",
    "Owner": "Владелец",
    "owner": "владелец",
    "Partial": "Частично готово",
    "Processing": "Расшифровка",
    "Transcription service could not accept this media file.": "Сервис расшифровки не принял этот медиафайл.",
    "Public links": "Публичные ссылки",
    "Questions": "Вопросы",
    "Ready": "Готово",
    "Report": "Отчет",
    "Request deletion": "Запросить удаление",
    "Retention policy planned": "Правила хранения",
    "Retention controls will show policy truth before activation.": "Правила хранения появятся после активации политики.",
    "Risks": "Риски",
    "Share": "Поделиться",
    "Sharing is unavailable for this meeting.": "Поделиться этой встречей сейчас нельзя.",
    "Speaker lanes are reserved until diarization is available.": "Спикеры появятся, когда мы определим, кто говорит.",
    "Star": "Избранное",
    "Submitted": "Загружено",
    "Summary": "Кратко",
    "Summary output language": "Язык итогов",
    "Summary unavailable": "Краткое резюме недоступно",
    "Tag": "Тег",
    "Team": "Команда",
    "Team visibility": "Видимость для команды",
    "Template": "Шаблон",
    "Transcript": "Расшифровка",
    "Transcript language": "Язык расшифровки",
    "Transcript and generated outcomes may still be processing.": "Расшифровка и итоги еще могут обрабатываться.",
    "Transcript is still processing.": "Расшифровка еще готовится.",
    "Transcript review is available, but generated meeting outcomes are not part of this stored result.": "Расшифровка доступна, но сгенерированные итоги не входят в этот сохраненный результат.",
    "Uploading": "Загружается",
    "Unavailable": "Недоступно",
    "You own this meeting.": "Это ваша встреча.",
    "accepted": "принято",
    "acknowledged": "подтверждено",
    "active": "активен",
    "artifact lifecycle state": "состояние файла",
    "auth required": "нужен вход",
    "auth_required": "нужен вход",
    "allowed": "разрешено",
    "available": "доступно",
    "backup expiry pending": "ожидает срока хранения резервной копии",
    "Backup expiry pending": "ожидает срока хранения резервной копии",
    "backup_expiry_pending": "ожидает срока хранения резервной копии",
    "Retention policy snapshot recorded": "правила хранения зафиксированы",
    "policy_snapshot_recorded": "правила хранения зафиксированы",
    "policy_snapshot_missing": "правила хранения не зафиксированы",
    "System": "Система",
    "completed": "готово",
    "delete requested": "удаление запрошено",
    "delete_requested": "удаление запрошено",
    "deletion requested": "удаление запрошено",
    "deletion_requested": "удаление запрошено",
    "Desktop device": "Десктоп",
    "dependency unconfirmed": "зависимость не подтверждена",
    "dependency_unconfirmed": "зависимость не подтверждена",
    "disabled": "выключено",
    "disabled by default": "выключено по умолчанию",
    "disabled_by_default": "выключено по умолчанию",
    "download completed": "скачивание завершено",
    "download requested": "скачивание запрошено",
    "download stream prepared": "поток скачивания подготовлен",
    "enabled": "включено",
    "external deletion support is not confirmed": "удаление во внешнем сервисе не подтверждено",
    "External deletion support is not confirmed": "Удаление во внешнем сервисе не подтверждено",
    "local purge acknowledged": "локальная очистка подтверждена",
    "local_purge_acknowledged": "локальная очистка подтверждена",
    "local buffers purged": "локальные буферы очищены",
    "local_buffers_purged": "локальные буферы очищены",
    "metadata only": "только метаданные",
    "Owner/Admin": "Владелец/админ",
    "outside graf control": "вне контроля GRAF",
    "outside_control": "вне контроля GRAF",
    "pending": "ожидает",
    "Outside GRAF control after delivery": "Вне контроля GRAF после передачи",
    "Delivered copies are outside GRAF control": "Переданные копии находятся вне контроля GRAF",
    "Delivered copies are outside GRAF control, including texts read by AI agents": "Переданные копии, в том числе тексты, прочитанные ИИ-агентами, находятся вне контроля GRAF",
    "Planned; this does not promise deletion outside GRAF control.": "Запланировано; это не обещает удаление вне контроля GRAF.",
    "policy blocked": "по политике",
    "policy_blocked": "по политике",
    "playback stream prepared": "поток воспроизведения подготовлен",
    "prepared": "подготовлено",
    "processing": "обработка",
    "purge_local_buffers": "локальные буферы",
    "purge_local_exports": "локальные экспорты",
    "confirm_local_expiry": "подтвердить локальное истечение",
    "Server audio purge requested": "Очистка серверного аудио запрошена",
    "unreachable": "недоступно",
    "none": "не запрошено",
    "requested": "запрошено",
    "deleting": "удаляется",
    "active purge complete": "данные на сервере удалены",
    "pending backup expiry": "ждем окончания срока резервных копий",
    "complete": "завершено",
    "retryable failed": "нужна повторная попытка",
    "terminal failed": "не удалось удалить",
    "post egress limit": "остались копии вне GRAF",
    "local purge unverified": "очистка на устройстве не подтверждена",
    "not started": "не начато",
    "purge requested": "очистка запрошена",
    "purged": "очищено",
    "metadata retained": "остались только служебные данные",
    "observability retained": "остались только служебные записи",
    "pending expiry": "ждем окончания срока хранения",
    "delete confirmed": "удаление подтверждено",
    "delete not supported": "удаление не поддерживается",
    "unknown": "состояние неизвестно",
    "not applicable": "не применимо",
    "local pending": "ждем очистки на устройстве",
    "local acknowledged": "очищено на устройстве",
    "local unreachable": "устройство недоступно",
    "local expiry relied upon": "ждем окончания срока хранения на устройстве",
    "outside 2brain control": "копии вне GRAF",
    "Deletion requested": "Удаление запрошено",
    "Deleting": "Удаляется",
    "Waiting for backup expiry": "Ждем окончания срока резервных копий",
    "Deletion complete": "Удаление завершено",
    "Server purge complete": "Данные на сервере удалены",
    "Deletion needs retry": "Удаление нужно повторить",
    "Deletion failed": "Не удалось удалить",
    "Deletion blocked by policy": "Удаление запрещено правилами",
    "Post-egress limits remain": "Остались копии вне GRAF",
    "Local purge unverified": "Очистка на устройстве не подтверждена",
    "claimed": "взято в работу",
    "failed": "не удалось",
    "expired": "срок истек",
    "denied": "отказано",
    "skipped": "пропущено",
    "blocked": "заблокировано",
    "Workspace policy disables this artifact egress.": "Политика рабочего пространства запрещает выгрузку этого файла.",
    "You": "Вы",
}


UI_TEXT_EN: dict[str, str] = {
    "auth_required": "sign-in required",
    "auth required": "sign-in required",
    "backup_expiry_pending": "waiting for backup expiry",
    "backup expiry pending": "waiting for backup expiry",
    "Backup expiry pending": "Waiting for backup expiry",
    "policy_snapshot_recorded": "retention policy recorded",
    "policy_snapshot_missing": "retention policy not recorded",
    "delete_requested": "deletion requested",
    "delete requested": "deletion requested",
    "deletion_requested": "deletion requested",
    "deletion requested": "deletion requested",
    "dependency_unconfirmed": "dependency unconfirmed",
    "disabled_by_default": "disabled by default",
    "disabled by default": "disabled by default",
    "local_purge_acknowledged": "local purge confirmed",
    "local purge acknowledged": "local purge confirmed",
    "local_buffers_purged": "local buffers purged",
    "local buffers purged": "local buffers purged",
    "outside_control": "outside GRAF control",
    "outside graf control": "outside GRAF control",
    "policy_blocked": "blocked by policy",
    "policy blocked": "blocked by policy",
    "purge_local_buffers": "local buffers",
    "purge_local_exports": "local exports",
    "confirm_local_expiry": "confirm local expiry",
    "artifact lifecycle state": "file lifecycle state",
    "Outcomes blocked": "AI Notes blocked",
    "Outcomes deferred": "AI Notes deferred",
    "Outcomes not requested": "AI Notes not requested",
    "Outcomes processing": "AI Notes generating",
    "Outcomes unavailable": "AI Notes unavailable",
    "Outcome source": "AI Notes source",
    "Post-egress limits remain": "Copies remain outside GRAF",
    "Workspace policy disables this artifact egress.": "Workspace policy disables exporting this file.",
    "none": "not requested",
    "active purge complete": "server data deleted",
    "pending backup expiry": "waiting for backup expiry",
    "retryable failed": "retry needed",
    "terminal failed": "deletion failed",
    "post egress limit": "copies remain outside GRAF",
    "local purge unverified": "device purge unverified",
    "metadata retained": "metadata only retained",
    "observability retained": "audit records only retained",
    "pending expiry": "waiting for retention expiry",
    "unknown": "status unknown",
    "local pending": "waiting for device purge",
    "local acknowledged": "purged on device",
    "local unreachable": "device unreachable",
    "local expiry relied upon": "waiting for device retention expiry",
    "outside 2brain control": "copies outside GRAF",
    "Спикер не определен": "Unknown speaker",
    UNKNOWN_SPEAKER_LABEL: "Unknown speaker",
}


def _copy_convention(value: str) -> str:
    """Presentation-only convention: user-visible strings carry no U+0451."""
    return value.replace(chr(0x451), chr(0x435)).replace(chr(0x401), chr(0x415))


#: Доменные метки, которые являются продуктовой копией, а не данными пользователя.
PRODUCT_COPY = frozenset({UNKNOWN_SPEAKER_LABEL})


def _ui_text(value: str | None) -> str:
    if value is None:
        return ""
    normalized = value.replace("_", " ")
    if current_ui_lang() == "en":
        if value in UI_TEXT_EN:
            return UI_TEXT_EN[value]
        if normalized in UI_TEXT_EN:
            return UI_TEXT_EN[normalized]
        underscored = value.lower().replace(" ", "_")
        if underscored in UI_TEXT_EN:
            return UI_TEXT_EN[underscored]
        if value in UI_TEXT:
            return normalized if "_" in value else value
        if normalized in UI_TEXT:
            return normalized
        if value in PRODUCT_COPY or normalized in PRODUCT_COPY:
            return unknown_speaker_label("en-US")
        return normalized
    mapped = UI_TEXT.get(value)
    if mapped is None:
        mapped = UI_TEXT.get(normalized)
    if mapped is not None:
        return _copy_convention(mapped)
    # Служебные доменные метки — продуктовая копия, её показываем по конвенции.
    if value in PRODUCT_COPY or normalized in PRODUCT_COPY:
        return _copy_convention(normalized)
    # Остальное — пользовательские данные (имя спикера, название встречи).
    return normalized


UI_UNKNOWN_STATE = "Состояние неизвестно"
UI_UNKNOWN_STATE_EN = "Status unknown"
_INTERNAL_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:/ \-]+$")


def _ui_state_text(value: str | None) -> str:
    """Подпись внутреннего состояния; неизвестное значение не показываем как сырой код."""
    is_en = current_ui_lang() == "en"
    unknown_label = UI_UNKNOWN_STATE_EN if is_en else UI_UNKNOWN_STATE
    if value is None or value == "":
        return unknown_label
    normalized = value.replace("_", " ")
    if is_en:
        if value in UI_TEXT_EN or normalized in UI_TEXT_EN or value in UI_TEXT or normalized in UI_TEXT:
            return _ui_text(value)
        if _INTERNAL_IDENTIFIER.match(normalized):
            return unknown_label
        return _ui_text(value)
    text = _ui_text(value)
    if _INTERNAL_IDENTIFIER.match(text) and text.casefold() == normalized.casefold():
        return unknown_label
    return text


def _base_path(embedded: bool) -> str:
    return "/desktop/meetings" if embedded else "/meetings"


def _settings_path(embedded: bool) -> str:
    return "/desktop/settings/summaries" if embedded else "/settings/summaries"
