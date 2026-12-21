from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from twobrain_rec_server.meeting_detection.redaction import forbidden_content_findings

logger = logging.getLogger(__name__)

# Как долго не слать повторное уведомление об одном и том же кандидате (24 часа).
ALERT_COOLDOWN = timedelta(hours=24)
# Максимум уведомлений за один входящий пакет телеметрии, чтобы не заспамить Telegram.
MAX_ALERTS_PER_BATCH = 3

_KIND_LABELS = {
    "unknown_native_app": "нативное приложение",
    "unknown_browser_domain": "браузерный домен",
    "unknown_windows_publisher": "приложение Windows (подписанное)",
}


@dataclass(frozen=True, slots=True)
class OwnerAlertConfig:
    bot_token: str
    chat_id: str
    min_installations: int = 2
    min_score: int = 6
    admin_url: str | None = None
    proxy_url: str | None = None


def load_owner_alert_config(settings: Any) -> OwnerAlertConfig | None:
    if settings is None:
        return None
    token_file: Path | None = getattr(
        settings, "meeting_detection_alert_telegram_bot_token_file", None
    )
    chat_id = (getattr(settings, "meeting_detection_alert_telegram_chat_id", None) or "").strip()
    if token_file is None or not chat_id:
        return None
    try:
        token = token_file.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not token:
        return None
    raw_proxy = (getattr(settings, "meeting_detection_alert_telegram_proxy_url", None) or "").strip()
    proxy_url: str | None = None
    if raw_proxy:
        if not raw_proxy.startswith(("http://", "https://")):
            logger.warning("meeting_detection.owner_alert_invalid_proxy_scheme")
            return None
        proxy_url = raw_proxy
    admin_base = (getattr(settings, "meeting_detection_admin_base_url", None) or "").strip()
    admin_url = (
        f"{admin_base.rstrip('/')}/admin/meeting-detection"
        if admin_base.startswith("https://")
        else None
    )
    return OwnerAlertConfig(
        bot_token=token,
        chat_id=chat_id,
        min_installations=max(1, int(getattr(settings, "meeting_detection_alert_min_installations", 2))),
        min_score=max(1, int(getattr(settings, "meeting_detection_alert_min_score", 6))),
        admin_url=admin_url,
        proxy_url=proxy_url,
    )


def should_alert_candidate(
    candidate: Any,
    *,
    min_installations: int = 2,
    min_score: int = 6,
    now: datetime | None = None,
) -> bool:
    if getattr(candidate, "state", None) != "new":
        return False
    current = now or datetime.now(UTC)
    last_alerted = getattr(candidate, "last_alerted_at", None)
    if last_alerted is not None:
        aware = last_alerted if last_alerted.tzinfo is not None else last_alerted.replace(tzinfo=UTC)
        if current - aware < ALERT_COOLDOWN:
            return False
    return (
        int(getattr(candidate, "reporting_installation_count", 0) or 0) >= min_installations
        or int(getattr(candidate, "max_candidate_score", 0) or 0) >= min_score
        or int(getattr(candidate, "user_remembered_count", 0) or 0) >= min_installations
    )


def build_global_candidate_alert_text(candidate: Any, *, admin_url: str | None = None) -> str:
    kind = str(getattr(candidate, "candidate_kind", "unknown_native_app"))
    kind_label = _KIND_LABELS.get(kind, kind)
    platform = str(getattr(candidate, "platform", "unknown"))
    raw_name = str(getattr(candidate, "display_name", "") or "—")
    raw_key = str(getattr(candidate, "candidate_key", "") or "—")
    safe_name = "[redacted]" if forbidden_content_findings(raw_name) else raw_name
    safe_key = "[redacted]" if forbidden_content_findings(raw_key) else raw_key
    installs = int(getattr(candidate, "reporting_installation_count", 0) or 0)
    workspaces = int(getattr(candidate, "reporting_workspace_count", 0) or 0)
    score = int(getattr(candidate, "max_candidate_score", 0) or 0)
    manual = int(getattr(candidate, "manual_record_nearby_count", 0) or 0)
    remembered = int(getattr(candidate, "user_remembered_count", 0) or 0)
    lines = [
        "GRAF: новый кандидат сервиса ВКС",
        f"Тип: {kind_label} ({platform})",
        f"Название: {safe_name}",
        f"Идентификатор: {safe_key}",
        f"Установок: {installs} (пространств: {workspaces})",
        f"Оценка: {score}, ручных записей рядом: {manual}, запомнили: {remembered}",
    ]
    if admin_url and admin_url.startswith("https://"):
        lines.append(f"Проверка: {admin_url}")
    return "\n".join(lines)


async def send_telegram_owner_alert(config: OwnerAlertConfig, text: str) -> bool:
    endpoint = f"https://api.telegram.org/bot{config.bot_token}/sendMessage"
    try:
        client_kwargs: dict[str, Any] = {"timeout": 5.0}
        if config.proxy_url:
            client_kwargs["proxy"] = config.proxy_url
        async with httpx.AsyncClient(**client_kwargs) as client:
            response = await client.post(
                endpoint,
                json={
                    "chat_id": config.chat_id,
                    "text": text,
                    "disable_web_page_preview": True,
                },
            )
        if 200 <= response.status_code < 300:
            return True
        logger.warning(
            "meeting_detection.owner_alert_non_2xx status_code=%s",
            response.status_code,
        )
        return False
    except Exception:
        logger.warning("meeting_detection.owner_alert_failed")
        return False
