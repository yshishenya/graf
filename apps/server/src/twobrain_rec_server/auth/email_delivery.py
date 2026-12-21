from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import formataddr
from html import escape
from typing import Any

import httpx

from twobrain_rec_server.auth.email_templates import (
    BRAND_PURPLE,
    render_brand_email,
    render_code_box,
    render_meta_card,
    render_notice_box,
    render_plain_email,
)
from twobrain_rec_server.config import Settings


class EmailLoginDeliveryError(RuntimeError):
    def __init__(
        self,
        reason_code: str,
        *,
        retryable: bool = True,
        status_code: int | None = None,
        outcome_unknown: bool = False,
    ) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code
        self.retryable = retryable
        self.status_code = status_code
        self.outcome_unknown = outcome_unknown


@dataclass(frozen=True, slots=True)
class PostalEmailLoginClient:
    api_url: str
    api_key: str
    from_address: str
    from_name: str = "GRAF"
    host_header: str | None = None
    timeout_seconds: int = 10
    transport: httpx.AsyncBaseTransport | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> PostalEmailLoginClient:
        if settings.postal_api_url is None:
            raise EmailLoginDeliveryError("postal_config_missing", retryable=False)
        if settings.postal_api_key_file is None:
            raise EmailLoginDeliveryError("postal_config_missing", retryable=False)
        if settings.email_login_from_address is None:
            raise EmailLoginDeliveryError("postal_config_missing", retryable=False)
        try:
            api_key = settings.postal_api_key_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise EmailLoginDeliveryError("postal_config_missing", retryable=False) from exc
        if not api_key:
            raise EmailLoginDeliveryError("postal_config_missing", retryable=False)
        return cls(
            api_url=str(settings.postal_api_url).rstrip("/"),
            api_key=api_key,
            from_address=settings.email_login_from_address.strip(),
            from_name=settings.email_login_from_name.strip() or "GRAF",
            host_header=settings.postal_host_header.strip() if settings.postal_host_header else None,
            timeout_seconds=settings.postal_request_timeout_seconds,
        )

    async def send_login_code(self, *, recipient_email: str, code: str, ttl_seconds: int) -> None:
        ttl_minutes = max(1, ttl_seconds // 60)
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": "Код входа в GRAF",
            "plain_body": _plain_login_code_body(code=code, ttl_minutes=ttl_minutes),
            "html_body": _html_login_code_body(code=code, ttl_minutes=ttl_minutes),
            "tag": "email-login-code",
            "headers": {"X-2brain-Email-Purpose": "browser-login"},
        }
        await self._post_message(payload)

    async def send_workspace_invitation_review_notice(self, *, recipient_email: str) -> None:
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": "Приглашение в команду GRAF",
            "plain_body": _plain_workspace_invitation_review_body(),
            "html_body": _html_workspace_invitation_review_body(),
            "tag": "workspace-invitation-review",
            "headers": {"X-2brain-Email-Purpose": "workspace-invitation-review"},
        }
        await self._post_message(payload)

    async def send_billing_notification(
        self,
        *,
        recipient_email: str,
        subject: str,
        plain_body: str,
        html_body: str,
        delivery_key: str,
    ) -> None:
        """Send bounded transactional billing copy through the existing Postal path."""
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": subject[:160],
            "plain_body": plain_body[:4000],
            "html_body": html_body[:12000],
            "tag": "billing-transactional",
            "headers": {
                "X-2brain-Email-Purpose": "billing-transactional",
                "X-2brain-Delivery-Key": delivery_key,
            },
        }
        await self._post_message(payload)

    async def send_meeting_invitation(
        self,
        *,
        recipient_email: str,
        acceptance_url: str,
        delivery_key: str,
        content_scope: str = "summary_only",
        inviter_name: str | None = None,
        meeting_title: str | None = None,
        occurred_at: datetime | None = None,
        duration_seconds: int | None = None,
        expires_at: datetime | None = None,
    ) -> None:
        safe_url = escape(acceptance_url, quote=True)
        plain_body, html_body = _meeting_invitation_bodies(
            acceptance_url=acceptance_url,
            safe_url=safe_url,
            content_scope=content_scope,
            inviter_name=inviter_name,
            meeting_title=meeting_title,
            occurred_at=occurred_at,
            duration_seconds=duration_seconds,
            expires_at=expires_at,
        )
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": (
                "Вам открыли запись встречи в GRAF"
                if content_scope == "full_meeting"
                else "Вам открыли итоги встречи в GRAF"
            ),
            "plain_body": plain_body,
            "html_body": html_body,
            "tag": "meeting-share-invitation",
            "headers": {
                "X-2brain-Email-Purpose": "meeting-share-invitation",
                "X-2brain-Delivery-Key": delivery_key,
            },
        }
        await self._post_message(payload)

    async def send_account_created_email(
        self,
        *,
        recipient_email: str,
        meeting_title: str | None,
        content_scope: str = "summary_only",
        graf_url: str,
        settings_url: str,
        delivery_key: str,
    ) -> None:
        plain_body, html_body = _account_created_email_bodies(
            recipient_email=recipient_email,
            meeting_title=meeting_title,
            content_scope=content_scope,
            graf_url=graf_url,
            settings_url=settings_url,
        )
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": "Ваш аккаунт GRAF создан",
            "plain_body": plain_body,
            "html_body": html_body,
            "tag": "account-created",
            "headers": {
                "X-2brain-Email-Purpose": "account-created",
                "X-2brain-Delivery-Key": delivery_key,
            },
        }
        await self._post_message(payload)

    async def send_summary_delivery(
        self,
        *,
        recipient_email: str,
        read_url: str,
        delivery_key: str,
        meeting_title: str,
        automatic: bool = False,
        opt_out_url: str | None = None,
        sender_name: str | None = None,
        teaser_text: str | None = None,
        decisions_count: int = 0,
        actions_count: int = 0,
        duration_label: str | None = None,
        pending_count: int = 0,
        referral_url: str | None = None,
    ) -> str | None:
        title = _safe_email_label(meeting_title, fallback="Встреча")
        safe_sender = _safe_email_label(sender_name, fallback="") if sender_name else ""
        from_display = f"{safe_sender} (через GRAF)" if safe_sender else self.from_name
        subject = f"Итоги встречи «{title}»"
        heading = (
            f"{safe_sender} поделился итогами встречи"
            if safe_sender
            else "Итоги встречи готовы"
        )

        stats_parts: list[str] = []
        if duration_label:
            stats_parts.append(duration_label)
        if decisions_count > 0:
            stats_parts.append(f"Решений: {decisions_count}")
        if actions_count > 0:
            stats_parts.append(f"Задач: {actions_count}")
        stats_line = " · ".join(stats_parts)

        safe_teaser = _safe_email_teaser(teaser_text) if teaser_text else ""

        plain_lines = [f"Встреча: «{title}»"]
        if stats_line:
            plain_lines.append(stats_line)
        if safe_teaser:
            plain_lines.extend(["", f"Кратко: {safe_teaser}"])
        plain_lines.extend(["", f"Открыть полные итоги: {read_url}"])
        if pending_count > 1:
            plain_lines.extend([
                "",
                f"С вами поделились уже {pending_count} встречами в GRAF — откройте, чтобы сохранить их в свой кабинет.",
            ])
        cta_target = referral_url or read_url
        footer_plain = [f"Записано в GRAF — итоги встреч без ботов в звонке. Попробовать: {cta_target}"]
        if automatic and opt_out_url:
            footer_plain.append(
                f"Отключить автоматические письма от этого отправителя: {opt_out_url}"
            )
        plain = render_plain_email(heading=heading, lines=plain_lines, footer_lines=footer_plain)

        meta_rows = [stats_line] if stats_line else []
        blocks = [render_meta_card(title=title, rows=meta_rows, quote=safe_teaser or None)]
        if pending_count > 1:
            blocks.append(
                render_notice_box(
                    f"С вами поделились уже {pending_count} встречами в GRAF",
                    "Откройте ссылку и сохраните их в свой личный кабинет, чтобы всё было под рукой.",
                )
            )
        footer_note = (
            f'Записано в GRAF — итоги встреч без ботов в звонке. '
            f'<a href="{escape(cta_target, quote=True)}" style="color:{BRAND_PURPLE};'
            f'font-weight:600;text-decoration:underline;">Попробовать бесплатно</a>'
        )
        html = render_brand_email(
            heading=heading,
            preheader=safe_teaser or f"Итоги встречи «{title}»" + (f" · {stats_line}" if stats_line else ""),
            eyebrow="Автоматическая рассылка итогов" if automatic else "Итоги встречи",
            intro_html=(
                "Ниже — короткий обзор. Полный протокол доступен по кнопке; запись и расшифровка остаются закрыты.",
            ),
            blocks_html=blocks,
            cta_label="Открыть полные итоги →",
            cta_url=read_url,
            footer_note=footer_note,
            footer_link_label="Отключить автоматические письма от этого отправителя" if (automatic and opt_out_url) else None,
            footer_link_url=opt_out_url if (automatic and opt_out_url) else None,
        )

        return await self._post_message(
            {
                "to": [recipient_email],
                "from": formataddr((from_display, self.from_address)),
                "subject": subject,
                "plain_body": plain,
                "html_body": html,
                "tag": "meeting-summary",
                "headers": {
                    "X-2brain-Email-Purpose": "meeting-summary",
                    "X-2brain-Delivery-Key": delivery_key,
                },
            }
        )

    async def send_share_access_request_notification(
        self,
        *,
        owner_email: str,
        requester_email: str,
        meeting_title: str,
        meeting_url: str,
    ) -> str | None:
        title = _safe_email_label(meeting_title, fallback="Встреча")
        masked_requester = _mask_email_address(requester_email)
        subject = f"Запрос доступа к встрече «{title}» в GRAF"
        plain = render_plain_email(
            heading="Запрос доступа к встрече",
            lines=[
                f"Пользователь {requester_email} запросил доступ к встрече «{title}».",
                f"Приглашение было открыто под другим аккаунтом ({masked_requester}).",
                "",
                "Вы можете выдать доступ в окне «Поделиться встречей»:",
                meeting_url,
            ],
        )
        html = render_brand_email(
            heading="Запрос доступа к встрече",
            preheader=f"{requester_email} просит доступ к встрече «{title}»",
            eyebrow="Настройки доступа",
            intro_html=(
                f"Пользователь <strong>{escape(requester_email)}</strong> открыл приглашение под другим аккаунтом ({escape(masked_requester)}) и просит доступ к встрече.",
            ),
            blocks_html=(render_meta_card(title=title),),
            cta_label="Открыть встречу и настроить доступ",
            cta_url=meeting_url,
            footnote_html="Если вы не узнаёте этот адрес, просто проигнорируйте письмо — доступ не изменится.",
        )
        return await self._post_message(
            {
                "to": [owner_email],
                "from": formataddr((self.from_name, self.from_address)),
                "subject": subject,
                "plain_body": plain,
                "html_body": html,
                "tag": "share-access-request",
                "headers": {"X-2brain-Email-Purpose": "share-access-request"},
            }
        )

    async def _post_message(self, payload: dict[str, Any]) -> str | None:
        timeout = httpx.Timeout(self.timeout_seconds)
        headers = {"X-Server-API-Key": self.api_key, "Content-Type": "application/json"}
        if self.host_header:
            headers["Host"] = self.host_header
        try:
            async with httpx.AsyncClient(
                base_url=self.api_url,
                timeout=timeout,
                headers=headers,
                transport=self.transport,
            ) as client:
                response = await client.post("/api/v1/send/message", json=payload)
        except httpx.TimeoutException as exc:
            raise EmailLoginDeliveryError(
                "postal_timeout", retryable=False, outcome_unknown=True
            ) from exc
        except httpx.RequestError as exc:
            raise EmailLoginDeliveryError(
                "postal_request_failed", retryable=False, outcome_unknown=True
            ) from exc
        if response.status_code >= 500:
            raise EmailLoginDeliveryError(
                "postal_http_error",
                retryable=False,
                outcome_unknown=True,
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            raise EmailLoginDeliveryError("postal_http_error", retryable=True, status_code=response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise EmailLoginDeliveryError(
                "postal_malformed_response", retryable=False, outcome_unknown=True
            ) from exc
        if not isinstance(data, dict) or data.get("status") not in ("success", "error"):
            raise EmailLoginDeliveryError(
                "postal_malformed_response", retryable=False, outcome_unknown=True
            )
        if data["status"] == "error":
            raise EmailLoginDeliveryError("postal_delivery_rejected", retryable=True)
        # Postal may return recipient message identifiers. They are evidence of
        # acceptance only, never a claim that the recipient opened the message.
        message_data = data.get("data")
        messages = message_data.get("messages") if isinstance(message_data, dict) else None
        if isinstance(messages, dict):
            for receipt in messages.values():
                if isinstance(receipt, dict) and receipt.get("id") is not None:
                    return str(receipt["id"])[:240]
        return None


def _meeting_invitation_bodies(
    *,
    acceptance_url: str,
    safe_url: str,
    content_scope: str = "summary_only",
    inviter_name: str | None,
    meeting_title: str | None,
    occurred_at: datetime | None,
    duration_seconds: int | None,
    expires_at: datetime | None,
) -> tuple[str, str]:
    inviter = _safe_email_label(inviter_name, fallback="Пользователь GRAF")
    title = _safe_email_label(meeting_title, fallback="Встреча")
    safe_inviter = escape(inviter)
    recording_access = content_scope == "full_meeting"
    access_label = "запись встречи" if recording_access else "итоги встречи"
    access_details = (
        "Доступные материалы встречи можно посмотреть в GRAF."
        if recording_access
        else "Доступ ограничен итогами этой встречи."
    )
    details: list[str] = [f"Встреча: {title}"]
    meta_rows: list[str] = []
    if occurred_at is not None:
        date_label = _meeting_invitation_datetime(occurred_at)
        details.append(f"Дата: {date_label}")
        meta_rows.append(f"Дата: {date_label}")
    if duration_seconds is not None:
        duration_label = _meeting_invitation_duration(duration_seconds)
        details.append(f"Продолжительность: {duration_label}")
        meta_rows.append(f"Продолжительность: {duration_label}")
    if expires_at is not None:
        expiry_label = _meeting_invitation_datetime(expires_at)
        details.append(f"Приглашение действует до: {expiry_label}")
        meta_rows.append(f"Ссылка действует до: {expiry_label}")
    plain = render_plain_email(
        heading=f"{inviter} открыл(а) вам {access_label} в GRAF",
        lines=[
            *details,
            "",
            "Откройте одноразовую ссылку, чтобы войти или создать аккаунт GRAF:",
            acceptance_url,
            "",
            f"{access_details} Рабочая область не меняется.",
        ],
    )
    html = render_brand_email(
        heading=f"{inviter} открыл(а) вам {access_label}",
        preheader=f"{title} — доступ в GRAF",
        eyebrow="Приглашение к встрече",
        intro_html=(
            f"<strong>{safe_inviter}</strong> поделился материалами встречи в GRAF.",
        ),
        blocks_html=(render_meta_card(title=title, rows=meta_rows),),
        cta_label="Открыть GRAF",
        cta_url=acceptance_url,
        footnote_html=(
            f"Одноразовая ссылка ведёт на вход или регистрацию GRAF. "
            f"{escape(access_details)} Рабочая область не меняется."
        ),
    )
    return plain, html


def _safe_email_label(value: str | None, *, fallback: str) -> str:
    label = " ".join((value or fallback).split())[:160]
    return fallback if "@" in label else label or fallback


def _safe_email_teaser(value: str | None, *, max_len: int = 260) -> str:
    import re

    cleaned = " ".join((value or "").split())
    if not cleaned:
        return ""
    # Redact any embedded email addresses rather than dropping the whole teaser
    cleaned = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[email]", cleaned)
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rsplit(" ", 1)[0].rstrip(".,;:") + "…"
    return cleaned


def _meeting_invitation_datetime(value: datetime) -> str:
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.strftime("%d.%m.%Y, %H:%M UTC")


def _meeting_invitation_duration(seconds: int) -> str:
    minutes = max(0, int(seconds)) // 60
    if minutes < 60:
        return f"{minutes} мин"
    hours, remainder = divmod(minutes, 60)
    return f"{hours} ч {remainder} мин" if remainder else f"{hours} ч"


def _mask_email_address(address: str) -> str:
    local, _, domain = address.strip().lower().partition("@")
    if not local or not domain:
        return "ваш адрес"
    masked_local = f"{local[0]}***" if len(local) > 1 else "*"
    return f"{masked_local}@{domain}"


def _account_created_email_bodies(
    *,
    recipient_email: str,
    meeting_title: str | None,
    content_scope: str = "summary_only",
    graf_url: str,
    settings_url: str,
) -> tuple[str, str]:
    title = _safe_email_label(meeting_title, fallback="Встреча")
    masked_email = _mask_email_address(recipient_email)
    safe_title = escape(title)
    safe_email = escape(masked_email)
    access_label = "записи" if content_scope == "full_meeting" else "итогам"
    safe_access_label = escape(access_label)
    plain = render_plain_email(
        heading="Ваш аккаунт GRAF создан",
        lines=[
            f"Вам открыли доступ к {access_label} встречи «{title}». GRAF создал личный аккаунт для этого доступа.",
            f"GRAF автоматически создал бесплатный аккаунт на адрес {masked_email}.",
            "",
            "Пароль создавать не нужно. Для входа используется одноразовая ссылка из письма-приглашения.",
            "",
            f"Открыть GRAF: {graf_url}",
            f"Открыть настройки аккаунта: {settings_url}",
            "",
            "Если вы не ожидали этого письма, вы можете отозвать доступ к встрече или обратиться в поддержку.",
        ],
    )
    html = render_brand_email(
        heading="Ваш аккаунт GRAF создан",
        preheader=f"Бесплатный аккаунт для {masked_email} готов",
        eyebrow="Добро пожаловать",
        intro_html=(
            f"Вам открыли доступ к {safe_access_label} встречи <strong>«{safe_title}»</strong>. GRAF создал личный бесплатный аккаунт на адрес <strong>{safe_email}</strong>.",
        ),
        blocks_html=(
            render_notice_box(
                "Пароль создавать не нужно.",
                "Для входа используется одноразовая ссылка из письма-приглашения.",
            ),
        ),
        cta_label="Открыть GRAF",
        cta_url=graf_url,
        secondary_label="Открыть настройки аккаунта",
        secondary_url=settings_url,
        footnote_html="Если вы не ожидали этого письма, вы можете отозвать доступ к встрече или обратиться в поддержку.",
    )
    return plain, html


async def send_email_login_code(
    *,
    settings: Settings,
    recipient_email: str,
    code: str,
    ttl_seconds: int,
) -> None:
    if not settings.email_login_delivery_enabled:
        raise EmailLoginDeliveryError("postal_delivery_disabled", retryable=False)
    client = PostalEmailLoginClient.from_settings(settings)
    await client.send_login_code(recipient_email=recipient_email, code=code, ttl_seconds=ttl_seconds)


async def send_workspace_invitation_review_notice(
    *,
    settings: Settings,
    recipient_email: str,
) -> None:
    if not settings.email_login_delivery_enabled:
        raise EmailLoginDeliveryError("postal_delivery_disabled", retryable=False)
    client = PostalEmailLoginClient.from_settings(settings)
    await client.send_workspace_invitation_review_notice(recipient_email=recipient_email)


async def send_billing_notification(
    *,
    settings: Settings,
    recipient_email: str,
    subject: str,
    plain_body: str,
    html_body: str,
    delivery_key: str,
) -> None:
    if not settings.email_login_delivery_enabled:
        raise EmailLoginDeliveryError("postal_delivery_disabled", retryable=False)
    client = PostalEmailLoginClient.from_settings(settings)
    await client.send_billing_notification(
        recipient_email=recipient_email,
        subject=subject,
        plain_body=plain_body,
        html_body=html_body,
        delivery_key=delivery_key,
    )


async def send_meeting_invitation(
    *,
    settings: Settings,
    recipient_email: str,
    acceptance_url: str,
    delivery_key: str,
    content_scope: str = "summary_only",
    inviter_name: str | None = None,
    meeting_title: str | None = None,
    occurred_at: datetime | None = None,
    duration_seconds: int | None = None,
    expires_at: datetime | None = None,
) -> None:
    if not settings.email_login_delivery_enabled:
        raise EmailLoginDeliveryError("postal_delivery_disabled", retryable=False)
    client = PostalEmailLoginClient.from_settings(settings)
    await client.send_meeting_invitation(
        recipient_email=recipient_email,
        acceptance_url=acceptance_url,
        delivery_key=delivery_key,
        content_scope=content_scope,
        inviter_name=inviter_name,
        meeting_title=meeting_title,
        occurred_at=occurred_at,
        duration_seconds=duration_seconds,
        expires_at=expires_at,
    )


async def send_account_created_email(
    *,
    settings: Settings,
    recipient_email: str,
    meeting_title: str | None,
    content_scope: str = "summary_only",
    graf_url: str,
    settings_url: str,
    delivery_key: str,
) -> None:
    if not settings.email_login_delivery_enabled:
        raise EmailLoginDeliveryError("postal_delivery_disabled", retryable=False)
    client = PostalEmailLoginClient.from_settings(settings)
    await client.send_account_created_email(
        recipient_email=recipient_email,
        meeting_title=meeting_title,
        content_scope=content_scope,
        graf_url=graf_url,
        settings_url=settings_url,
        delivery_key=delivery_key,
    )


def _plain_login_code_body(*, code: str, ttl_minutes: int) -> str:
    return render_plain_email(
        heading="Подтвердите вход в GRAF",
        lines=[
            "Ваш код подтверждения:",
            "",
            code,
            "",
            f"Код действует {ttl_minutes} минут. Не пересылайте это письмо: оно открывает доступ к вашему кабинету GRAF.",
            "Если вы не запрашивали вход или регистрацию, просто проигнорируйте это письмо.",
        ],
    )


def _html_login_code_body(*, code: str, ttl_minutes: int) -> str:
    return render_brand_email(
        heading="Подтвердите вход",
        preheader=f"Ваш код подтверждения: {code}",
        eyebrow="Безопасный вход",
        intro_html=("Введите этот одноразовый код в окне входа в кабинет GRAF:",),
        blocks_html=(render_code_box(code),),
        footnote_html=(
            f"Код действует {ttl_minutes} минут. Не пересылайте это письмо: оно открывает доступ к вашему кабинету GRAF. "
            "Если вы не запрашивали вход или регистрацию, просто проигнорируйте его."
        ),
    )


def _plain_workspace_invitation_review_body() -> str:
    return render_plain_email(
        heading="Приглашение в команду GRAF",
        lines=[
            "У вас есть приглашение в команду GRAF.",
            "Войдите в GRAF под этой почтой и самостоятельно решите, принимать ли приглашение.",
            "Без вашего подтверждения доступ к команде не будет создан.",
        ],
    )


def _html_workspace_invitation_review_body() -> str:
    return render_brand_email(
        heading="У вас есть приглашение в команду GRAF",
        preheader="Войдите под этой почтой и самостоятельно решите, принимать ли приглашение",
        eyebrow="Командный доступ",
        intro_html=(
            "Войдите в GRAF под этой почтой и самостоятельно решите, принимать ли приглашение.",
        ),
        blocks_html=(
            render_notice_box(
                "Решение за вами",
                "Без вашего подтверждения доступ к команде не будет создан.",
            ),
        ),
    )
