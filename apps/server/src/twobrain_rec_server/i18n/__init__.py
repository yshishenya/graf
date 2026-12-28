"""Server-side bilingual (ru-RU / en-US) localization for GRAF Web Cabinet, API, and JS."""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from typing import Any

from starlette.requests import Request
from starlette.responses import Response

from twobrain_rec_server.domain.languages import (
    DEFAULT_UI_LOCALE,
    DEFAULT_UI_LOCALE_MODE,
    current_ui_lang,
    current_ui_locale,
    current_ui_locale_mode,
    locale_to_lang,
    normalize_ui_locale,
    normalize_ui_locale_mode,
    reset_ui_locale_context,
    resolve_accept_language,
    set_ui_locale_context,
)
from twobrain_rec_server.i18n.cabinet_en import CABINET_EN, CABINET_PATTERN_RULES
from twobrain_rec_server.i18n.js_catalog import JS_I18N

LOCALE_COOKIE = "graf_locale"
LOCALE_HEADER = "X-GRAF-Locale"

_REQUEST_AUTO_LOCALE: ContextVar[str | None] = ContextVar("graf_request_auto_locale", default=None)
_REQUEST_EXPLICIT_HEADER_LOCALE: ContextVar[str | None] = ContextVar(
    "graf_request_explicit_header_locale", default=None
)
_WHITESPACE_RE = re.compile(r"\s+")


def _valid_explicit_locale(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().replace("_", "-").lower()
    if cleaned == "ru" or cleaned.startswith("ru-"):
        return "ru-RU"
    if cleaned == "en" or cleaned.startswith("en-"):
        return "en-US"
    return None


def resolve_request_locale(request: Request) -> tuple[str, str, str | None]:
    """Return (effective_locale, mode, auto_detected_locale) for an incoming HTTP request.

    Priority for unauthenticated/public requests:
    1. Explicit `graf_locale` cookie (set by user toggling RU/EN on login/public pages).
    2. Explicit `X-GRAF-Locale` header (native desktop/API clients without cookie override).
    3. `Accept-Language` header (browser/OS auto-detection).
    4. Default `ru-RU`.
    """
    header_locale = _valid_explicit_locale(request.headers.get(LOCALE_HEADER))
    accept_header = request.headers.get("Accept-Language")
    accept_locale = (
        resolve_accept_language(accept_header, fallback=DEFAULT_UI_LOCALE)
        if accept_header
        else None
    )
    auto_locale = header_locale or accept_locale
    cookie_locale = _valid_explicit_locale(request.cookies.get(LOCALE_COOKIE))
    if cookie_locale is not None:
        return cookie_locale, "manual", auto_locale or cookie_locale
    if header_locale is not None:
        return header_locale, "auto", header_locale
    if accept_locale is not None:
        return accept_locale, "auto", accept_locale
    return DEFAULT_UI_LOCALE, DEFAULT_UI_LOCALE_MODE, None


async def locale_middleware(request: Request, call_next):
    resolved_locale, resolved_mode, auto_locale = resolve_request_locale(request)
    header_locale = _valid_explicit_locale(request.headers.get(LOCALE_HEADER))
    tokens = set_ui_locale_context(resolved_locale, mode=resolved_mode)
    auto_token = _REQUEST_AUTO_LOCALE.set(auto_locale)
    header_token = _REQUEST_EXPLICIT_HEADER_LOCALE.set(header_locale)
    try:
        return await call_next(request)
    finally:
        _REQUEST_EXPLICIT_HEADER_LOCALE.reset(header_token)
        _REQUEST_AUTO_LOCALE.reset(auto_token)
        reset_ui_locale_context(tokens)


def apply_user_locale_preference(
    *,
    locale: str | None,
    locale_mode: str | None = None,
) -> str:
    """Apply authenticated user's persisted locale preference to the active request context.

    Priority:
    1. When `locale_mode == 'manual'`, persisted `user.locale` wins (even if a desktop
       WebView reload still carries the previous `X-GRAF-Locale` header before reading
       the updated `<meta name="graf-locale">`).
    2. When `locale_mode == 'auto'`, follow detected `X-GRAF-Locale` / `Accept-Language`
       (falling back to persisted `user.locale`).
    """
    mode = normalize_ui_locale_mode(locale_mode)
    if mode == "manual":
        effective = normalize_ui_locale(locale)
        set_ui_locale_context(effective, mode="manual")
        return effective
    detected = _REQUEST_EXPLICIT_HEADER_LOCALE.get() or _REQUEST_AUTO_LOCALE.get()
    effective = detected or normalize_ui_locale(locale)
    set_ui_locale_context(effective, mode="auto")
    return effective


def set_locale_cookie(response: Response, locale: str | None, *, secure: bool = False) -> None:
    if locale is None:
        response.delete_cookie(LOCALE_COOKIE, path="/", secure=secure, samesite="lax")
        return
    normalized = normalize_ui_locale(locale)
    response.set_cookie(
        key=LOCALE_COOKIE,
        value=normalized,
        max_age=31536000,
        path="/",
        samesite="lax",
        secure=secure,
        httponly=False,
    )


def _format_safely(template: str, kwargs: dict[str, Any]) -> str:
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        return template


def t(
    ru_text: str,
    en_text: str | None = None,
    *,
    locale: str | None = None,
    **kwargs: Any,
) -> str:
    """Translate a UI string for the active (or specified) locale."""
    lang = locale_to_lang(locale) if locale is not None else current_ui_lang()
    if lang != "en":
        return _format_safely(ru_text, kwargs)
    if en_text is not None:
        return _format_safely(en_text, kwargs)
    direct = CABINET_EN.get(ru_text)
    if direct is not None:
        return _format_safely(direct, kwargs)
    collapsed = _WHITESPACE_RE.sub(" ", ru_text).strip()
    if collapsed != ru_text:
        mapped = CABINET_EN.get(collapsed)
        if mapped is not None:
            return _format_safely(mapped, kwargs)
    for pattern, replacement in CABINET_PATTERN_RULES:
        if pattern.fullmatch(collapsed):
            translated = pattern.sub(replacement, collapsed)
            return _format_safely(translated, kwargs)
    return _format_safely(ru_text, kwargs)


def t_plural(
    count: int,
    ru_one: str,
    ru_few: str,
    ru_many: str,
    en_one: str,
    en_other: str,
    *,
    locale: str | None = None,
) -> str:
    """Select the grammatically correct plural form for Russian or English."""
    lang = locale_to_lang(locale) if locale is not None else current_ui_lang()
    n = abs(int(count))
    if lang == "en":
        return en_one if n == 1 else en_other
    mod100 = n % 100
    mod10 = n % 10
    if 11 <= mod100 <= 14:
        return ru_many
    if mod10 == 1:
        return ru_one
    if 2 <= mod10 <= 4:
        return ru_few
    return ru_many


def js_i18n_json(locale: str | None = None) -> str:
    """Serialize JS client strings for the active locale into a script-safe JSON string."""
    lang = locale_to_lang(locale) if locale is not None else current_ui_lang()
    payload = JS_I18N.get(lang, JS_I18N["ru"])
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        encoded.replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


__all__ = [
    "LOCALE_COOKIE",
    "LOCALE_HEADER",
    "apply_user_locale_preference",
    "current_ui_lang",
    "current_ui_locale",
    "current_ui_locale_mode",
    "js_i18n_json",
    "locale_middleware",
    "resolve_request_locale",
    "set_locale_cookie",
    "t",
    "t_plural",
]
