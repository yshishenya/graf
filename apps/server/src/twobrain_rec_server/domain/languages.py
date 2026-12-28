"""Canonical language configuration for UI, transcription (MediaScribe), and AI summaries."""

from __future__ import annotations

import re
from collections.abc import Mapping
from contextvars import ContextVar, Token
from typing import Final

_CURRENT_UI_LOCALE: ContextVar[str | None] = ContextVar("graf_ui_locale", default=None)
_CURRENT_UI_LOCALE_MODE: ContextVar[str] = ContextVar("graf_ui_locale_mode", default="manual")

# --- Interface (UI) Locales ---
DEFAULT_UI_LOCALE: Final = "ru-RU"
SUPPORTED_UI_LOCALES: Final[tuple[str, ...]] = ("ru-RU", "en-US")
UI_LOCALE_MODES: Final[tuple[str, ...]] = ("auto", "manual")
DEFAULT_UI_LOCALE_MODE: Final = "manual"

# --- Transcription (MediaScribe / GigaAM-Multilingual-v2) ---
# All 21 languages supported by ai-sage/GigaAM-Multilingual-v2.
DEFAULT_TRANSCRIPTION_LANGUAGE: Final = "ru-en"
MAX_TRANSCRIPTION_SUBSET_LANGUAGES: Final = 6

MEDIASCRIBE_SUPPORTED_LANGUAGES: Final[tuple[str, ...]] = (
    "ru",
    "en",
    "kk",
    "ky",
    "uz",
    "be",
    "fr",
    "es",
    "ba",
    "ka",
    "hy",
    "ro",
    "tk",
    "az",
    "tg",
    "de",
    "it",
    "nl",
    "pl",
    "pt",
    "tt",
)
_MEDIASCRIBE_LANGUAGE_SET: Final = frozenset(MEDIASCRIBE_SUPPORTED_LANGUAGES)
_LANGUAGE_ALIASES: Final[dict[str, str]] = {
    "kz": "kk",
    "ru-ru": "ru",
    "en-us": "en",
    "en-gb": "en",
}

# Primary transcription presets shown in settings / reprocess / manual upload selectors.
TRANSCRIPTION_LANGUAGE_PRESETS: Final[tuple[str, ...]] = (
    "ru-en",
    "ru",
    "en",
    "auto",
    "ru-kk",
    "ru-uz",
    "ru-be",
    "kk",
    "uz",
    "be",
    "ky",
    "hy",
    "ka",
    "az",
    "tg",
    "tk",
    "tt",
    "ba",
    "de",
    "fr",
    "es",
    "it",
    "nl",
    "pl",
    "pt",
    "ro",
)

# Human-readable names (Russian adheres strictly to GRAF no-ё convention).
LANGUAGE_LABELS_RU: Final[dict[str, str]] = {
    "ru-en": "Авто (Русский + Английский)",
    "auto": "Авто (все 21 язык, включая СНГ)",
    "ru-kk": "Русский + Казахский",
    "ru-uz": "Русский + Узбекский",
    "ru-be": "Русский + Белорусский",
    "mixed": "Смешанный язык",
    "ru": "Русский",
    "en": "Английский",
    "kk": "Казахский",
    "ky": "Кыргызский",
    "uz": "Узбекский",
    "be": "Белорусский",
    "hy": "Армянский",
    "ka": "Грузинский",
    "az": "Азербайджанский",
    "tg": "Таджикский",
    "tk": "Туркменский",
    "tt": "Татарский",
    "ba": "Башкирский",
    "de": "Немецкий",
    "fr": "Французский",
    "es": "Испанский",
    "it": "Итальянский",
    "nl": "Нидерландский",
    "pl": "Польский",
    "pt": "Португальский",
    "ro": "Румынский",
}

LANGUAGE_LABELS_EN: Final[dict[str, str]] = {
    "ru-en": "Auto (Russian + English)",
    "auto": "Auto (all 21 languages, incl. CIS)",
    "ru-kk": "Russian + Kazakh",
    "ru-uz": "Russian + Uzbek",
    "ru-be": "Russian + Belarusian",
    "mixed": "Mixed languages",
    "ru": "Russian",
    "en": "English",
    "kk": "Kazakh",
    "ky": "Kyrgyz",
    "uz": "Uzbek",
    "be": "Belarusian",
    "hy": "Armenian",
    "ka": "Georgian",
    "az": "Azerbaijani",
    "tg": "Tajik",
    "tk": "Turkmen",
    "tt": "Tatar",
    "ba": "Bashkir",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "nl": "Dutch",
    "pl": "Polish",
    "pt": "Portuguese",
    "ro": "Romanian",
}

# --- Summary Output Language ---
DEFAULT_SUMMARY_OUTPUT_LANGUAGE: Final = "auto"
SUMMARY_OUTPUT_LANGUAGE_MODES: Final[tuple[str, ...]] = ("auto", "ru", "en")

_ACCEPT_LANG_TOKEN = re.compile(r"^\s*([A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*|\*)(?:\s*;\s*q=([0-9.]+))?\s*$")


def normalize_ui_locale(value: str | None, *, default: str = DEFAULT_UI_LOCALE) -> str:
    """Normalize a locale string to one of SUPPORTED_UI_LOCALES."""
    if not value or not isinstance(value, str):
        return default
    cleaned = value.strip().replace("_", "-").lower()
    if not cleaned:
        return default
    if cleaned == "ru" or cleaned.startswith("ru-"):
        return "ru-RU"
    if cleaned == "en" or cleaned.startswith("en-"):
        return "en-US"
    return default


def normalize_ui_locale_mode(value: str | None, *, default: str = DEFAULT_UI_LOCALE_MODE) -> str:
    if not value or not isinstance(value, str):
        return default
    cleaned = value.strip().lower()
    return cleaned if cleaned in UI_LOCALE_MODES else default


def resolve_accept_language(
    header_value: str | None,
    *,
    fallback: str = DEFAULT_UI_LOCALE,
) -> str:
    """Resolve an HTTP Accept-Language header into 'ru-RU' or 'en-US'.

    Russian preferences (`ru`, `ru-*`) resolve to `ru-RU`. Any explicit
    non-Russian language preference (such as `en-US`, `en`, `de-DE`, `kk`)
    resolves to `en-US` unless Russian has a higher q-value. An absent or
    wildcard-only header preserves `fallback` (`ru-RU` by default) so legacy
    non-browser API clients keep backwards-compatible behavior.
    """
    if not header_value or not isinstance(header_value, str):
        return fallback
    ranked: list[tuple[float, int, str]] = []
    for index, raw_part in enumerate(header_value.split(",")):
        match = _ACCEPT_LANG_TOKEN.match(raw_part)
        if not match:
            continue
        tag = match.group(1).lower()
        q_raw = match.group(2)
        try:
            q = 1.0 if q_raw is None else float(q_raw)
        except ValueError:
            continue
        if q <= 0.0:
            continue
        ranked.append((min(q, 1.0), -index, tag))
    if not ranked:
        return fallback
    ranked.sort(reverse=True)
    saw_explicit_non_ru = False
    for _q, _neg_idx, tag in ranked:
        if tag == "*":
            continue
        primary = tag.split("-", 1)[0]
        if primary == "ru":
            return "ru-RU"
        if primary == "en":
            return "en-US"
        saw_explicit_non_ru = True
        # First explicit non-Russian language wins if no higher-priority ru/en exists.
        return "en-US"
    return "en-US" if saw_explicit_non_ru else fallback


def locale_to_lang(locale: str | None) -> str:
    return "en" if normalize_ui_locale(locale) == "en-US" else "ru"


def current_ui_locale() -> str:
    return _CURRENT_UI_LOCALE.get() or DEFAULT_UI_LOCALE


def has_ui_locale_context() -> bool:
    return _CURRENT_UI_LOCALE.get() is not None


def current_ui_lang() -> str:
    return locale_to_lang(current_ui_locale())


def current_ui_locale_mode() -> str:
    return _CURRENT_UI_LOCALE_MODE.get()


def set_ui_locale_context(
    locale: str | None,
    *,
    mode: str | None = None,
) -> tuple[Token[str | None], Token[str]]:
    normalized_locale = normalize_ui_locale(locale)
    normalized_mode = (
        normalize_ui_locale_mode(mode) if mode is not None else _CURRENT_UI_LOCALE_MODE.get()
    )
    return (
        _CURRENT_UI_LOCALE.set(normalized_locale),
        _CURRENT_UI_LOCALE_MODE.set(normalized_mode),
    )


def reset_ui_locale_context(tokens: tuple[Token[str | None], Token[str]]) -> None:
    locale_token, mode_token = tokens
    _CURRENT_UI_LOCALE.reset(locale_token)
    _CURRENT_UI_LOCALE_MODE.reset(mode_token)


def normalize_transcription_language(value: str | None) -> str | None:
    """Validate and canonicalize a MediaScribe language specifier.

    Accepts:
    - None / empty -> None (caller uses default)
    - 'auto' -> 'auto'
    - single supported ISO code ('ru', 'en', 'kk', ..., alias 'kz' -> 'kk')
    - hyphen-separated subset of up to 6 unique supported codes ('ru-en', 'ru-kk')

    Raises ValueError on unsupported or malformed values.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("invalid_transcription_language")
    cleaned = value.strip().lower().replace("_", "-")
    if not cleaned:
        return None
    if cleaned == "auto":
        return "auto"
    if cleaned in _LANGUAGE_ALIASES:
        return _LANGUAGE_ALIASES[cleaned]
    parts = [part.strip() for part in cleaned.split("-") if part.strip()]
    if not parts or len(parts) > MAX_TRANSCRIPTION_SUBSET_LANGUAGES:
        raise ValueError("invalid_transcription_language")
    canonical: list[str] = []
    for part in parts:
        mapped = _LANGUAGE_ALIASES.get(part, part)
        if mapped not in _MEDIASCRIBE_LANGUAGE_SET:
            raise ValueError(f"unsupported_transcription_language:{part}")
        if mapped not in canonical:
            canonical.append(mapped)
    return "-".join(canonical)


def transcription_language_label(code: str | None, *, locale: str | None = None) -> str:
    """Human-readable label for a transcription language code or preset."""
    is_en = (locale_to_lang(locale) if locale is not None else current_ui_lang()) == "en"
    labels = LANGUAGE_LABELS_EN if is_en else LANGUAGE_LABELS_RU
    if not code:
        return labels[DEFAULT_TRANSCRIPTION_LANGUAGE]
    key = code.strip().lower().replace("_", "-")
    if key in _LANGUAGE_ALIASES:
        key = _LANGUAGE_ALIASES[key]
    if key in labels:
        return labels[key]
    if "-" in key:
        parts = [labels.get(_LANGUAGE_ALIASES.get(p, p), p.upper()) for p in key.split("-") if p]
        if parts:
            return " + ".join(parts)
    return code.upper()


def transcription_language_options(*, locale: str | None = None) -> list[dict[str, str]]:
    """Return ordered language choices for settings / upload / reprocess selectors."""
    return [
        {"value": code, "label": transcription_language_label(code, locale=locale)}
        for code in TRANSCRIPTION_LANGUAGE_PRESETS
    ]


def normalize_summary_output_language(
    value: str | None,
    *,
    allow_auto: bool = True,
    default: str = DEFAULT_SUMMARY_OUTPUT_LANGUAGE,
) -> str:
    if not value or not isinstance(value, str):
        return default if allow_auto else "ru"
    cleaned = value.strip().lower().replace("_", "-")
    if cleaned == "auto" and allow_auto:
        return "auto"
    if cleaned == "ru" or cleaned.startswith("ru-"):
        return "ru"
    if cleaned == "en" or cleaned.startswith("en-"):
        return "en"
    if cleaned in _MEDIASCRIBE_LANGUAGE_SET:
        return cleaned
    return default if allow_auto else "ru"


def resolve_summary_output_language(
    *,
    requested: str | None,
    transcript_language: str | None = None,
    detected_languages: Mapping[str, float] | None = None,
    user_locale: str | None = None,
) -> str:
    """Resolve concrete LLM output language ('ru', 'en', or detected CIS code).

    Rules:
    1. Explicit non-'auto' requested language ('ru', 'en', or supported code) wins.
    2. When requested is 'auto' or None:
       - If detected_languages has a clear dominant language (share >= 0.65), use it.
       - Else if transcript_language is a concrete supported code (not 'mixed'/'auto'), use it.
       - Else (mixed ~50/50 or unknown), follow the viewer/owner UI locale ('en' or 'ru').
    """
    normalized_req = (
        normalize_summary_output_language(requested, allow_auto=True, default="auto")
        if requested is not None
        else "auto"
    )
    if normalized_req != "auto":
        return normalized_req

    if isinstance(detected_languages, Mapping) and detected_languages:
        scored: list[tuple[float, str]] = []
        for raw_code, raw_share in detected_languages.items():
            if not isinstance(raw_code, str) or not isinstance(raw_share, (int, float)):
                continue
            code = _LANGUAGE_ALIASES.get(raw_code.strip().lower(), raw_code.strip().lower())
            if code in _MEDIASCRIBE_LANGUAGE_SET and raw_share > 0:
                scored.append((float(raw_share), code))
        if scored:
            scored.sort(reverse=True)
            top_share, top_code = scored[0]
            if top_share >= 0.65:
                return top_code

    if isinstance(transcript_language, str) and transcript_language.strip():
        cleaned = transcript_language.strip().lower().replace("_", "-")
        mapped = _LANGUAGE_ALIASES.get(cleaned, cleaned.split("-", 1)[0])
        if mapped in _MEDIASCRIBE_LANGUAGE_SET:
            return mapped

    return locale_to_lang(user_locale)


def summary_language_label(code: str | None, *, locale: str | None = None) -> str:
    is_en = (locale_to_lang(locale) if locale is not None else current_ui_lang()) == "en"
    if not code or code == "auto":
        return "Auto (match transcript)" if is_en else "Авто (как в расшифровке)"
    return transcription_language_label(code, locale=locale)


def summary_language_options(*, locale: str | None = None) -> list[dict[str, str]]:
    return [
        {"value": code, "label": summary_language_label(code, locale=locale)}
        for code in SUMMARY_OUTPUT_LANGUAGE_MODES
    ]


def protocol_display_lang(output_language: str | None, *, fallback_locale: str | None = None) -> str:
    """Resolve UI heading language ('ru' or 'en') for a rendered protocol or export."""
    if isinstance(output_language, str) and output_language.strip():
        cleaned = output_language.strip().lower()
        if cleaned == "en" or cleaned.startswith("en-"):
            return "en"
        if cleaned == "ru" or cleaned.startswith("ru-"):
            return "ru"
    if fallback_locale is not None:
        return locale_to_lang(fallback_locale)
    return current_ui_lang()
