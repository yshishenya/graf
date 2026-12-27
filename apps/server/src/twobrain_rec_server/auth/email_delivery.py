from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import formataddr
from html import escape
from typing import Any

import httpx

from twobrain_rec_server.config import Settings
from twobrain_rec_server.domain.languages import current_ui_locale, locale_to_lang
from twobrain_rec_server.i18n import t_plural

_EN_MONTHS: tuple[str, ...] = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
_RU_DURATION_HM_RE = re.compile(r"^(\d+)\s*ч\s*(\d+)\s*мин$")
_RU_DURATION_MS_RE = re.compile(r"^(\d+)\s*мин\s*(\d+)\s*сек$")
_RU_DURATION_H_RE = re.compile(r"^(\d+)\s*ч$")
_RU_DURATION_M_RE = re.compile(r"^(\d+)\s*мин$")
_RU_DURATION_S_RE = re.compile(r"^(\d+)\s*сек$")


def _resolve_email_lang(locale: str | None) -> str:
    resolved = locale if isinstance(locale, str) and locale.strip() else current_ui_locale()
    return locale_to_lang(resolved)


def _localize_duration_label(duration_label: str, *, lang: str) -> str:
    if lang != "en":
        return duration_label
    cleaned = duration_label.strip()
    if match := _RU_DURATION_HM_RE.fullmatch(cleaned):
        return f"{match.group(1)} h {match.group(2)} min"
    if match := _RU_DURATION_MS_RE.fullmatch(cleaned):
        return f"{match.group(1)} min {match.group(2)} sec"
    if match := _RU_DURATION_H_RE.fullmatch(cleaned):
        return f"{match.group(1)} h"
    if match := _RU_DURATION_M_RE.fullmatch(cleaned):
        return f"{match.group(1)} min"
    if match := _RU_DURATION_S_RE.fullmatch(cleaned):
        return f"{match.group(1)} sec"
    return duration_label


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

    async def send_login_code(
        self,
        *,
        recipient_email: str,
        code: str,
        ttl_seconds: int,
        locale: str | None = None,
    ) -> None:
        lang = _resolve_email_lang(locale)
        ttl_minutes = max(1, ttl_seconds // 60)
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": "Your GRAF sign-in code" if lang == "en" else "Код входа в GRAF",
            "plain_body": _plain_login_code_body(code=code, ttl_minutes=ttl_minutes, lang=lang),
            "html_body": _html_login_code_body(code=code, ttl_minutes=ttl_minutes, lang=lang),
            "tag": "email-login-code",
            "headers": {"X-2brain-Email-Purpose": "browser-login"},
        }
        await self._post_message(payload)

    async def send_workspace_invitation_review_notice(
        self,
        *,
        recipient_email: str,
        locale: str | None = None,
    ) -> None:
        lang = _resolve_email_lang(locale)
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": (
                "Invitation to a GRAF team"
                if lang == "en"
                else "Приглашение в команду GRAF"
            ),
            "plain_body": _plain_workspace_invitation_review_body(lang=lang),
            "html_body": _html_workspace_invitation_review_body(lang=lang),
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
        locale: str | None = None,
    ) -> None:
        lang = _resolve_email_lang(locale)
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
            lang=lang,
        )
        if lang == "en":
            subject = (
                "A meeting recording was shared with you in GRAF"
                if content_scope == "full_meeting"
                else "A meeting summary was shared with you in GRAF"
            )
        else:
            subject = (
                "Вам открыли запись встречи в GRAF"
                if content_scope == "full_meeting"
                else "Вам открыли итоги встречи в GRAF"
            )
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": subject,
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
        locale: str | None = None,
    ) -> None:
        lang = _resolve_email_lang(locale)
        plain_body, html_body = _account_created_email_bodies(
            recipient_email=recipient_email,
            meeting_title=meeting_title,
            content_scope=content_scope,
            graf_url=graf_url,
            settings_url=settings_url,
            lang=lang,
        )
        payload = {
            "to": [recipient_email],
            "from": formataddr((self.from_name, self.from_address)),
            "subject": (
                "Your GRAF account has been created"
                if lang == "en"
                else "Ваш аккаунт GRAF создан"
            ),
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
        locale: str | None = None,
    ) -> str | None:
        lang = _resolve_email_lang(locale)
        is_en = lang == "en"
        title = _safe_email_label(meeting_title, fallback="Meeting" if is_en else "Встреча")
        safe_sender = _safe_email_label(sender_name, fallback="") if sender_name else ""
        if is_en:
            from_display = f"{safe_sender} (via GRAF)" if safe_sender else self.from_name
            subject = f'Meeting summary: "{title}"'
            heading = (
                f"{safe_sender} shared a meeting summary"
                if safe_sender
                else "Your meeting summary is ready"
            )
        else:
            from_display = f"{safe_sender} (через GRAF)" if safe_sender else self.from_name
            subject = f"Итоги встречи «{title}»"
            heading = (
                f"{safe_sender} поделился итогами встречи"
                if safe_sender
                else "Итоги встречи готовы"
            )

        stats_parts: list[str] = []
        if duration_label:
            stats_parts.append(_localize_duration_label(duration_label, lang=lang))
        if decisions_count > 0:
            stats_parts.append(
                f"Decisions: {decisions_count}" if is_en else f"Решений: {decisions_count}"
            )
        if actions_count > 0:
            stats_parts.append(
                f"Action items: {actions_count}" if is_en else f"Задач: {actions_count}"
            )
        stats_line = " · ".join(stats_parts)

        safe_teaser = _safe_email_teaser(teaser_text) if teaser_text else ""

        plain_lines = [heading, f'"{title}"' if is_en else f"«{title}»"]
        if stats_line:
            plain_lines.append(stats_line)
        if safe_teaser:
            plain_lines.extend(["", safe_teaser])
        cta_target = referral_url or read_url
        if is_en:
            plain_lines.extend(["", f"Open full summary: {read_url}"])
            if pending_count > 1:
                plain_lines.append(
                    f"{pending_count} meetings have been shared with you in GRAF — open to save them to your workspace."
                )
            plain_lines.extend(
                [
                    "",
                    f"Recorded with GRAF — meeting summaries without bots in your call. Try it free: {cta_target}",
                ]
            )
            if automatic and opt_out_url:
                plain_lines.append(
                    f"Unsubscribe from automatic emails from this sender: {opt_out_url}"
                )
        else:
            plain_lines.extend(["", f"Открыть полные итоги: {read_url}"])
            if pending_count > 1:
                pending_unit = t_plural(pending_count, "встречей", "встречами", "встречами", "meeting", "meetings", locale="ru-RU")
                plain_lines.append(
                    f"С вами поделились уже {pending_count} {pending_unit} в GRAF — откройте, чтобы сохранить их в свой кабинет."
                )
            plain_lines.extend(
                ["", f"Записано в GRAF — итоги встреч без ботов в звонке. Попробовать: {cta_target}"]
            )
            if automatic and opt_out_url:
                plain_lines.append(
                    f"Отключить автоматические письма от этого отправителя: {opt_out_url}"
                )
        plain = "\n".join(plain_lines)

        html_parts = [f"<h1>{escape(heading)}</h1>", f"<p><strong>{escape(title)}</strong></p>"]
        if stats_line:
            html_parts.append(f"<p>{escape(stats_line)}</p>")
        if safe_teaser:
            html_parts.append(f"<blockquote>{escape(safe_teaser)}</blockquote>")
        if is_en:
            html_parts.append(
                f'<p><a href="{escape(read_url, quote=True)}">Open full summary</a></p>'
            )
            if pending_count > 1:
                html_parts.append(
                    f"<p>{pending_count} meetings have been shared with you in GRAF — open to save them to your workspace.</p>"
                )
            html_parts.append(
                f'<p>Recorded with GRAF — meeting summaries without bots in your call. <a href="{escape(cta_target, quote=True)}">Try it free</a></p>'
            )
            if automatic and opt_out_url:
                html_parts.append(
                    f'<p><a href="{escape(opt_out_url, quote=True)}">Unsubscribe from automatic emails</a></p>'
                )
        else:
            html_parts.append(
                f'<p><a href="{escape(read_url, quote=True)}">Открыть полные итоги</a></p>'
            )
            if pending_count > 1:
                pending_unit = t_plural(pending_count, "встречей", "встречами", "встречами", "meeting", "meetings", locale="ru-RU")
                html_parts.append(
                    f"<p>С вами поделились уже {pending_count} {pending_unit} в GRAF — откройте, чтобы сохранить их в свой кабинет.</p>"
                )
            html_parts.append(
                f'<p>Записано в GRAF — итоги встреч без ботов в звонке. <a href="{escape(cta_target, quote=True)}">Попробовать бесплатно</a></p>'
            )
            if automatic and opt_out_url:
                html_parts.append(
                    f'<p><a href="{escape(opt_out_url, quote=True)}">Отключить автоматические письма</a></p>'
                )
        html = f'<!doctype html><html lang="{lang}"><body>{"".join(html_parts)}</body></html>'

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
        locale: str | None = None,
    ) -> str | None:
        lang = _resolve_email_lang(locale)
        is_en = lang == "en"
        title = _safe_email_label(meeting_title, fallback="Meeting" if is_en else "Встреча")
        masked_requester = _mask_email_address(requester_email, lang=lang)
        if is_en:
            subject = f'Access request for meeting "{title}" in GRAF'
            plain = (
                f'User {requester_email} requested access to the meeting "{title}".\n\n'
                f"The invitation was opened under a different account ({masked_requester}). "
                f'You can grant access in the "Share meeting" dialog:\n{meeting_url}'
            )
            html = (
                '<!doctype html><html lang="en"><body>'
                "<h1>Meeting access request</h1>"
                f"<p>User <strong>{escape(requester_email)}</strong> requested access to the meeting "
                f'<strong>"{escape(title)}"</strong>.</p>'
                f'<p><a href="{escape(meeting_url, quote=True)}">Open meeting and manage access</a></p>'
                "</body></html>"
            )
        else:
            subject = f"Запрос доступа к встрече «{title}» в GRAF"
            plain = (
                f"Пользователь {requester_email} запросил доступ к встрече «{title}».\n\n"
                f"Приглашение было открыто под другим аккаунтом ({masked_requester}). "
                f"Вы можете выдать доступ в окне «Поделиться встречей»:\n{meeting_url}"
            )
            html = (
                '<!doctype html><html lang="ru"><body>'
                "<h1>Запрос доступа к встрече</h1>"
                f"<p>Пользователь <strong>{escape(requester_email)}</strong> запросил доступ к встрече "
                f"<strong>«{escape(title)}»</strong>.</p>"
                f'<p><a href="{escape(meeting_url, quote=True)}">Открыть встречу и настроить доступ</a></p>'
                "</body></html>"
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
    lang: str = "ru",
) -> tuple[str, str]:
    is_en = lang == "en"
    inviter = _safe_email_label(
        inviter_name,
        fallback="A GRAF user" if is_en else "Пользователь GRAF",
    )
    title = _safe_email_label(meeting_title, fallback="Meeting" if is_en else "Встреча")
    safe_title = escape(title)
    safe_inviter = escape(inviter)
    recording_access = content_scope == "full_meeting"
    if is_en:
        access_label = "a meeting recording" if recording_access else "a meeting summary"
        access_details = (
            "Available meeting materials can be viewed in GRAF."
            if recording_access
            else "Access is limited to the summary of this meeting."
        )
        details: list[str] = [f"Meeting: {title}"]
        html_details: list[str] = [f"<strong>{safe_title}</strong>"]
        if occurred_at is not None:
            date_label = _meeting_invitation_datetime(occurred_at, lang="en")
            details.append(f"Date: {date_label}")
            html_details.append(f"<span>Date: {escape(date_label)}</span>")
        if duration_seconds is not None:
            duration_label = _meeting_invitation_duration(duration_seconds, lang="en")
            details.append(f"Duration: {duration_label}")
            html_details.append(f"<span>Duration: {escape(duration_label)}</span>")
        if expires_at is not None:
            expiry_label = _meeting_invitation_datetime(expires_at, lang="en")
            details.append(f"Invitation expires: {expiry_label}")
            html_details.append(f"<span>Link expires: {escape(expiry_label)}</span>")
        plain = (
            f"{inviter} shared {access_label} with you in GRAF.\n\n"
            + "\n".join(details)
            + "\n\nOpen the one-time link to sign in or create a GRAF account.\n"
            + f"{acceptance_url}\n\n"
            + access_details
            + " Your active workspace will not change."
        )
        html = (
            '<!doctype html><html lang="en"><body>'
            '<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Arial,sans-serif;'
            'max-width:560px;color:#373941;line-height:1.5">'
            f"<p><strong>{safe_inviter}</strong> shared {escape(access_label)} with you in GRAF.</p>"
            '<div style="border:1px solid #dfe1e7;border-radius:12px;padding:18px 20px;">'
            + "<br>".join(html_details)
            + "</div>"
            '<p style="margin:24px 0"><a href="'
            + safe_url
            + '" style="display:inline-block;background:#7657f5;color:#fff;border-radius:10px;'
            'padding:12px 20px;text-decoration:none;font-weight:700">Open GRAF</a></p>'
            '<p style="color:#646a78;font-size:14px">This one-time link takes you to GRAF sign-in or sign-up.'
            f" {escape(access_details)} Your active workspace will not change.</p>"
            "</div></body></html>"
        )
        return plain, html

    access_label = "запись встречи" if recording_access else "итоги встречи"
    access_details = (
        "Доступные материалы встречи можно посмотреть в GRAF."
        if recording_access
        else "Доступ ограничен итогами этой встречи."
    )
    details = [f"Встреча: {title}"]
    html_details = [f"<strong>{safe_title}</strong>"]
    if occurred_at is not None:
        date_label = _meeting_invitation_datetime(occurred_at, lang="ru")
        details.append(f"Дата: {date_label}")
        html_details.append(f"<span>Дата: {escape(date_label)}</span>")
    if duration_seconds is not None:
        duration_label = _meeting_invitation_duration(duration_seconds, lang="ru")
        details.append(f"Продолжительность: {duration_label}")
        html_details.append(f"<span>Продолжительность: {escape(duration_label)}</span>")
    if expires_at is not None:
        expiry_label = _meeting_invitation_datetime(expires_at, lang="ru")
        details.append(f"Приглашение действует до: {expiry_label}")
        html_details.append(f"<span>Ссылка действует до: {escape(expiry_label)}</span>")
    plain = (
        f"{inviter} открыл(а) вам {access_label} в GRAF.\n\n"
        + "\n".join(details)
        + "\n\nОткройте одноразовую ссылку, чтобы войти или создать аккаунт GRAF.\n"
        + f"{acceptance_url}\n\n"
        + access_details
        + " Рабочая область не меняется."
    )
    html = (
        '<!doctype html><html lang="ru"><body>'
        '<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Arial,sans-serif;'
        'max-width:560px;color:#373941;line-height:1.5">'
        f"<p><strong>{safe_inviter}</strong> открыл(а) вам {escape(access_label)} в GRAF.</p>"
        '<div style="border:1px solid #dfe1e7;border-radius:12px;padding:18px 20px;">'
        + "<br>".join(html_details)
        + "</div>"
        '<p style="margin:24px 0"><a href="'
        + safe_url
        + '" style="display:inline-block;background:#7657f5;color:#fff;border-radius:10px;'
        'padding:12px 20px;text-decoration:none;font-weight:700">Открыть GRAF</a></p>'
        "<p style=\"color:#646a78;font-size:14px\">Одноразовая ссылка ведет на вход или регистрацию GRAF."
        f" {escape(access_details)} Рабочая область не меняется.</p>"
        "</div></body></html>"
    )
    return plain, html


def _safe_email_label(value: str | None, *, fallback: str) -> str:
    label = " ".join((value or fallback).split())[:160]
    return fallback if "@" in label else label or fallback


def _safe_email_teaser(value: str | None, *, max_len: int = 260) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        return ""
    # Redact any embedded email addresses rather than dropping the whole teaser
    cleaned = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[email]", cleaned)
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rsplit(" ", 1)[0].rstrip(".,;:") + "…"
    return cleaned


def _meeting_invitation_datetime(value: datetime, *, lang: str = "ru") -> str:
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if lang == "en":
        month = _EN_MONTHS[aware.month - 1]
        return f"{month} {aware.day}, {aware.year}, {aware:%H:%M} UTC"
    return aware.strftime("%d.%m.%Y, %H:%M UTC")


def _meeting_invitation_duration(seconds: int, *, lang: str = "ru") -> str:
    minutes = max(0, int(seconds)) // 60
    if lang == "en":
        if minutes < 60:
            return f"{minutes} min"
        hours, remainder = divmod(minutes, 60)
        return f"{hours} h {remainder} min" if remainder else f"{hours} h"
    if minutes < 60:
        return f"{minutes} мин"
    hours, remainder = divmod(minutes, 60)
    return f"{hours} ч {remainder} мин" if remainder else f"{hours} ч"


def _mask_email_address(address: str, *, lang: str = "ru") -> str:
    local, _, domain = address.strip().lower().partition("@")
    if not local or not domain:
        return "your email address" if lang == "en" else "ваш адрес"
    masked_local = f"{local[0]}***" if len(local) > 1 else "*"
    return f"{masked_local}@{domain}"


def _account_created_email_bodies(
    *,
    recipient_email: str,
    meeting_title: str | None,
    content_scope: str = "summary_only",
    graf_url: str,
    settings_url: str,
    lang: str = "ru",
) -> tuple[str, str]:
    is_en = lang == "en"
    title = _safe_email_label(meeting_title, fallback="Meeting" if is_en else "Встреча")
    masked_email = _mask_email_address(recipient_email, lang=lang)
    safe_title = escape(title)
    safe_email = escape(masked_email)
    safe_graf_url = escape(graf_url, quote=True)
    safe_settings_url = escape(settings_url, quote=True)
    if is_en:
        access_label = "the recording of" if content_scope == "full_meeting" else "the summary of"
        safe_access_label = escape(access_label)
        plain = (
            f'You were granted access to {access_label} "{title}". GRAF created a personal account for this access.\n\n'
            f"GRAF automatically created a free account for {masked_email}.\n\n"
            "No password is needed. Sign in using the one-time link from the invitation email.\n\n"
            "Open GRAF:\n"
            f"{graf_url}\n\n"
            "Open account settings:\n"
            f"{settings_url}\n\n"
            "If you were not expecting this email, you can revoke access to the meeting "
            "or contact support."
        )
        html = (
            '<!doctype html><html lang="en"><body>'
            '<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Arial,sans-serif;'
            'max-width:560px;color:#373941;line-height:1.5">'
            '<div style="color:#111820;font-size:28px;line-height:1;font-weight:850;'
            'letter-spacing:-1px;margin:0 0 28px">GRAF</div>'
            f'<p>You were granted access to {safe_access_label} <strong>"{safe_title}"</strong>. '
            "GRAF created a personal account for this access.</p>"
            f"<p>GRAF automatically created a free account for <strong>{safe_email}</strong>.</p>"
            '<div style="border:1px solid #dfe1e7;border-radius:12px;padding:16px 18px;'
            'background:#f7f7f8;margin:24px 0">'
            "<strong>No password is needed.</strong><br>"
            "Sign in using the one-time link from the invitation email."
            "</div>"
            f'<p style="margin:24px 0 12px"><a href="{safe_graf_url}" style="display:inline-block;'
            'background:#7657f5;color:#fff;border-radius:10px;padding:12px 20px;'
            'text-decoration:none;font-weight:700">Open GRAF</a></p>'
            f'<p style="margin:0 0 28px"><a href="{safe_settings_url}" style="color:#7657f5;'
            'font-weight:700">Open account settings</a></p>'
            '<p style="color:#646a78;font-size:14px">If you were not expecting this email, you can '
            "revoke access to the meeting or contact support.</p>"
            "</div></body></html>"
        )
        return plain, html

    access_label = "записи" if content_scope == "full_meeting" else "итогам"
    safe_access_label = escape(access_label)
    plain = (
        f"Вам открыли доступ к {access_label} встречи «{title}». GRAF создал личный аккаунт для этого доступа.\n\n"
        f"GRAF автоматически создал бесплатный аккаунт на адрес {masked_email}.\n\n"
        "Пароль создавать не нужно. Для входа используется одноразовая ссылка из письма-приглашения.\n\n"
        "Открыть GRAF:\n"
        f"{graf_url}\n\n"
        "Открыть настройки аккаунта:\n"
        f"{settings_url}\n\n"
        "Если вы не ожидали этого письма, вы можете отозвать доступ к встрече "
        "или обратиться в поддержку."
    )
    html = (
        '<!doctype html><html lang="ru"><body>'
        '<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Arial,sans-serif;'
        'max-width:560px;color:#373941;line-height:1.5">'
        '<div style="color:#111820;font-size:28px;line-height:1;font-weight:850;'
        'letter-spacing:-1px;margin:0 0 28px">GRAF</div>'
        f"<p>Вам открыли доступ к {safe_access_label} встречи <strong>«{safe_title}»</strong>. "
        "GRAF создал личный аккаунт для этого доступа.</p>"
        f"<p>GRAF автоматически создал бесплатный аккаунт на адрес <strong>{safe_email}</strong>.</p>"
        '<div style="border:1px solid #dfe1e7;border-radius:12px;padding:16px 18px;'
        'background:#f7f7f8;margin:24px 0">'
        "<strong>Пароль создавать не нужно.</strong><br>"
        "Для входа используется одноразовая ссылка из письма-приглашения."
        "</div>"
        f'<p style="margin:24px 0 12px"><a href="{safe_graf_url}" style="display:inline-block;'
        'background:#7657f5;color:#fff;border-radius:10px;padding:12px 20px;'
        'text-decoration:none;font-weight:700">Открыть GRAF</a></p>'
        f'<p style="margin:0 0 28px"><a href="{safe_settings_url}" style="color:#7657f5;'
        'font-weight:700">Открыть настройки аккаунта</a></p>'
        '<p style="color:#646a78;font-size:14px">Если вы не ожидали этого письма, вы можете '
        "отозвать доступ к встрече или обратиться в поддержку.</p>"
        "</div></body></html>"
    )
    return plain, html


async def send_email_login_code(
    *,
    settings: Settings,
    recipient_email: str,
    code: str,
    ttl_seconds: int,
    locale: str | None = None,
) -> None:
    if not settings.email_login_delivery_enabled:
        raise EmailLoginDeliveryError("postal_delivery_disabled", retryable=False)
    client = PostalEmailLoginClient.from_settings(settings)
    await client.send_login_code(
        recipient_email=recipient_email,
        code=code,
        ttl_seconds=ttl_seconds,
        locale=locale,
    )


async def send_workspace_invitation_review_notice(
    *,
    settings: Settings,
    recipient_email: str,
    locale: str | None = None,
) -> None:
    if not settings.email_login_delivery_enabled:
        raise EmailLoginDeliveryError("postal_delivery_disabled", retryable=False)
    client = PostalEmailLoginClient.from_settings(settings)
    await client.send_workspace_invitation_review_notice(
        recipient_email=recipient_email,
        locale=locale,
    )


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
    locale: str | None = None,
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
        locale=locale,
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
    locale: str | None = None,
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
        locale=locale,
    )


def _plain_login_code_body(*, code: str, ttl_minutes: int, lang: str = "ru") -> str:
    if lang == "en":
        unit = "minute" if ttl_minutes == 1 else "minutes"
        return (
            "Confirm your GRAF sign-in\n\n"
            "Your verification code:\n\n"
            f"{code}\n\n"
            f"This code expires in {ttl_minutes} {unit}. "
            "If you did not request to sign in or create an account, you can safely ignore this email."
        )
    ru_unit = t_plural(ttl_minutes, "минуту", "минуты", "минут", "minute", "minutes", locale="ru-RU")
    return (
        "Подтвердите вход в GRAF\n\n"
        "Ваш код подтверждения:\n\n"
        f"{code}\n\n"
        f"Код действует {ttl_minutes} {ru_unit}. "
        "Если вы не запрашивали вход или регистрацию, просто игнорируйте это письмо."
    )


def _html_login_code_body(*, code: str, ttl_minutes: int, lang: str = "ru") -> str:
    escaped_code = escape(code)
    if lang == "en":
        unit = "minute" if ttl_minutes == 1 else "minutes"
        heading = "Confirm sign-in"
        intro = "Your verification code:"
        expiry = (
            f"This code expires in {ttl_minutes} {unit}. "
            "Do not forward this email — it grants access to your GRAF workspace."
        )
        ignore = (
            "If you did not request to sign in or create an account, "
            "you can safely ignore this email."
        )
        tagline = "Self-hosted meeting recording and transcription workspace"
    else:
        ru_unit = t_plural(ttl_minutes, "минуту", "минуты", "минут", "minute", "minutes", locale="ru-RU")
        heading = "Подтвердите вход"
        intro = "Ваш код подтверждения:"
        expiry = (
            f"Код действует {ttl_minutes} {ru_unit}. Не пересылайте это письмо: "
            "оно открывает доступ к вашему кабинету GRAF."
        )
        ignore = "Если вы не запрашивали вход или регистрацию, просто проигнорируйте это письмо."
        tagline = "Самостоятельный кабинет записи и расшифровки встреч"
    return f"""
    <!doctype html>
    <html lang="{lang}">
      <body style="margin:0;background:#f7f7f8;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;color:#373941;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f7f7f8;padding:44px 16px;">
          <tr>
            <td align="center">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#ffffff;border-radius:0;padding:0;">
                <tr>
                  <td align="center" style="padding:36px 36px 16px;">
                    <div style="display:inline-block;color:#111820;font-size:24px;line-height:1;font-weight:850;letter-spacing:0;">GRAF</div>
                    <div style="width:42px;height:4px;border-radius:999px;background:#8b5cf6;margin:10px auto 0;"></div>
                  </td>
                </tr>
                <tr>
                  <td align="center" style="padding:0 36px;">
                    <h1 style="margin:0 0 22px;font-size:28px;line-height:1.2;font-weight:760;color:#42434a;">{heading}</h1>
                    <p style="margin:0 0 18px;font-size:16px;line-height:1.5;color:#555862;">{intro}</p>
                    <div style="background:#f0f0f2;border-radius:4px;padding:18px 24px;margin:0 auto 24px;max-width:360px;font-size:28px;line-height:1;font-weight:780;letter-spacing:3px;color:#3a3c43;">{escaped_code}</div>
                    <p style="margin:0 0 18px;font-size:16px;line-height:1.5;color:#555862;">{expiry}</p>
                    <p style="margin:0 0 28px;font-size:15px;line-height:1.5;color:#555862;">{ignore}</p>
                  </td>
                </tr>
                <tr>
                  <td align="center" style="border-top:1px solid #e5e5e7;padding:18px 36px 34px;color:#777b84;font-size:12px;line-height:1.5;">
                    <div style="font-weight:700;color:#555862;">GRAF</div>
                    <div>{tagline}</div>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        </table>
      </body>
    </html>
    """


def _plain_workspace_invitation_review_body(*, lang: str = "ru") -> str:
    if lang == "en":
        return (
            "You have an invitation to join a GRAF team.\n\n"
            "Sign in to GRAF with this email address to review and decide whether to accept the invitation. "
            "No team access will be granted without your confirmation."
        )
    return (
        "У вас есть приглашение в команду GRAF.\n\n"
        "Войдите в GRAF под этой почтой и самостоятельно решите, принимать ли приглашение. "
        "Без вашего подтверждения доступ к команде не будет создан."
    )


def _html_workspace_invitation_review_body(*, lang: str = "ru") -> str:
    if lang == "en":
        return """
    <!doctype html>
    <html lang="en">
      <body>
        <h1>You have an invitation to join a GRAF team</h1>
        <p>Sign in to GRAF with this email address to review and decide whether to accept the invitation.</p>
        <p>No team access will be granted without your confirmation.</p>
      </body>
    </html>
    """
    return """
    <!doctype html>
    <html lang="ru">
      <body>
        <h1>У вас есть приглашение в команду GRAF</h1>
        <p>Войдите в GRAF под этой почтой и самостоятельно решите, принимать ли приглашение.</p>
        <p>Без вашего подтверждения доступ к команде не будет создан.</p>
      </body>
    </html>
    """
