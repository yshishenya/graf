from __future__ import annotations

import re
from email.utils import parseaddr
from urllib.parse import quote, unquote

from twobrain_rec_server.domain.languages import current_ui_locale, locale_to_lang

_SUPPORT_EMAIL_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}")
_SAFE_INVOICE_RE = re.compile(r"[A-Z0-9][A-Z0-9-]{2,79}")


def _resolve_lang(locale: str | None) -> str:
    resolved = locale if isinstance(locale, str) and locale.strip() else current_ui_locale()
    return locale_to_lang(resolved)


def normalize_support_email(value: str | None) -> str | None:
    if not value or any(ord(char) < 32 or ord(char) == 127 for char in value + unquote(value)):
        return None
    address = parseaddr(value)[1].strip()
    if not address or not _SUPPORT_EMAIL_RE.fullmatch(address):
        return None
    return address


def build_support_mailto(support_email: str | None) -> str | None:
    address = normalize_support_email(support_email)
    return f"mailto:{quote(address, safe='@.')}" if address else None


def _payment_mailto(
    *,
    support_email: str,
    safe_invoice_number: str,
    subject_prefix: str,
    locale: str | None = None,
) -> str:
    destination = build_support_mailto(support_email)
    if destination is None:
        raise ValueError("support email is invalid")
    reference = safe_invoice_number.strip()
    decoded_reference = unquote(reference)
    if (
        not reference
        or any(char in decoded_reference for char in "\r\n")
        or not _SAFE_INVOICE_RE.fullmatch(reference)
    ):
        raise ValueError("invoice reference is invalid")
    if len(reference) > 80:
        raise ValueError("invoice reference is too long")
    lang = _resolve_lang(locale)
    subject = quote(f"{subject_prefix} {reference}")
    if lang == "en":
        body = quote(
            f"Payment reference: {reference}\n\n"
            "Please describe your request. Do not include banking details, YooKassa IDs, "
            "links, or meeting content."
        )
    else:
        body = quote(
            f"Номер платежа: {reference}\n\n"
            "Опишите запрос. Не отправляйте данные карты, идентификаторы ЮKassa, "
            "ссылки или содержимое встреч."
        )
    return f"{destination}?subject={subject}&body={body}"


def build_refund_mailto(
    *,
    support_email: str,
    safe_invoice_number: str,
    locale: str | None = None,
) -> str:
    lang = _resolve_lang(locale)
    return _payment_mailto(
        support_email=support_email,
        safe_invoice_number=safe_invoice_number,
        subject_prefix="Refund request for payment" if lang == "en" else "Возврат по платежу",
        locale=locale,
    )


def build_question_mailto(
    *,
    support_email: str,
    safe_invoice_number: str,
    locale: str | None = None,
) -> str:
    lang = _resolve_lang(locale)
    return _payment_mailto(
        support_email=support_email,
        safe_invoice_number=safe_invoice_number,
        subject_prefix="Question about payment" if lang == "en" else "Вопрос об оплате",
        locale=locale,
    )
