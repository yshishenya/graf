"""Shared cross-platform UTF-8/NFC file naming helpers.

Creates one immutable human-readable file stem at recording creation (`t = 0`)
and preserves the same normalized basename across storage keys and HTTP egress
headers without exposing raw directory IDs or unsafe metadata patterns.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from typing import Literal
from urllib.parse import quote

from twobrain_rec_server.domain.metadata_text import contains_forbidden_metadata_text

DEFAULT_FILE_CONTEXT = "Запись"
LEGACY_PLAYBACK_FILENAME = "meeting-review.m4a"
MAX_CONTEXT_UTF8_BYTES = 80
MAX_FILE_STEM_UTF8_BYTES = 140

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{index}" for index in range(1, 10)),
        *(f"lpt{index}" for index in range(1, 10)),
    }
)
_FS_FORBIDDEN_CHARS = frozenset('/\\:*?"<>|\'')
_ASCII_SAFE_FILENAME_RE = re.compile(r"^(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")

_TRANSLITERATION_MAP: dict[str, str] = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "yo",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "i",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "kh",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
    "ң": "n",
    "ө": "o",
    "ү": "u",
    "ә": "a",
    "ғ": "g",
    "қ": "q",
    "ұ": "u",
    "һ": "h",
    "і": "i",
    "є": "ye",
    "ї": "yi",
    "ґ": "g",
    "ў": "u",
}


def _truncate_utf8_bytes(value: str, max_bytes: int) -> str:
    """Truncate NFC text cleanly at UTF-8 character/base-scalar boundaries."""

    normalized = value
    while normalized and unicodedata.combining(normalized[0]):
        normalized = normalized[1:]
    if len(normalized.encode("utf-8")) <= max_bytes:
        return normalized
    chunks: list[str] = []
    used = 0
    for ch in normalized:
        if not chunks and unicodedata.combining(ch):
            continue
        encoded_len = len(ch.encode("utf-8"))
        if used + encoded_len > max_bytes:
            # Never leave a dangling combining mark attached to dropped text.
            while chunks and unicodedata.combining(chunks[-1]):
                removed = chunks.pop()
                used -= len(removed.encode("utf-8"))
            break
        chunks.append(ch)
        used += encoded_len
    return "".join(chunks)


def _strip_disallowed_chars(value: str, *, keep_dots: bool) -> str:
    nfc = unicodedata.normalize("NFC", value)
    out: list[str] = []
    prev_sep = False
    for ch in nfc:
        category = unicodedata.category(ch)
        if category in {"Cc", "Cf", "Cs", "Co", "Cn"} or ch in _FS_FORBIDDEN_CHARS:
            if not prev_sep:
                out.append("_")
                prev_sep = True
            continue
        if ch.isspace() or ch in {"_", "-"}:
            sep = "-" if ch == "-" else "_"
            if not prev_sep:
                out.append(sep)
                prev_sep = True
            continue
        if ch == "." and keep_dots:
            # Never create `..` traversal patterns.
            if out and out[-1] == ".":
                continue
            out.append(".")
            prev_sep = False
            continue
        if category.startswith(("L", "N", "M")):
            if unicodedata.combining(ch) and not out:
                continue
            out.append(ch)
            prev_sep = False
            continue
        if not prev_sep:
            out.append("_")
            prev_sep = True
    cleaned = "".join(out).strip("._-")
    cleaned = re.sub(r"_{2,}", "_", cleaned)
    cleaned = re.sub(r"-{2,}", "-", cleaned)
    cleaned = cleaned.strip("._-")
    while cleaned and unicodedata.combining(cleaned[0]):
        cleaned = cleaned[1:]
    return cleaned.strip("._-")


def sanitize_file_stem_component(raw: str | None) -> str:
    """Return a cross-platform NFC filename component safe for APFS, NTFS, and S3."""

    if raw is None:
        return DEFAULT_FILE_CONTEXT
    text = unicodedata.normalize("NFC", str(raw)).strip()
    if not text or contains_forbidden_metadata_text(text):
        return DEFAULT_FILE_CONTEXT
    cleaned = _strip_disallowed_chars(text, keep_dots=False)
    cleaned = _truncate_utf8_bytes(cleaned, MAX_CONTEXT_UTF8_BYTES).strip("._-")
    if not cleaned or cleaned.casefold() in _WINDOWS_RESERVED_NAMES:
        return DEFAULT_FILE_CONTEXT
    return cleaned


def sanitize_file_stem(raw: str | None) -> str | None:
    """Validate and normalize an existing full file stem without extension."""

    if raw is None:
        return None
    text = unicodedata.normalize("NFC", str(raw)).strip()
    if (
        not text
        or "/" in text
        or "\\" in text
        or ".." in text
        or contains_forbidden_metadata_text(text)
    ):
        return None
    cleaned = _strip_disallowed_chars(text, keep_dots=False)
    cleaned = _truncate_utf8_bytes(cleaned, MAX_FILE_STEM_UTF8_BYTES).strip("._-")
    if not cleaned or cleaned.casefold() in _WINDOWS_RESERVED_NAMES:
        return None
    return cleaned


def build_canonical_file_stem(
    *,
    started_at: datetime | None,
    timezone_offset_minutes: int | None,
    context_label: str | None,
    unique_seed: str,
) -> str:
    """Generate an immutable `YYYY-MM-DD_HH-MM_<context>_<6-hex>` file stem."""

    moment = started_at or datetime(1970, 1, 1, 0, 0, tzinfo=UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    if timezone_offset_minutes is not None and -14 * 60 <= timezone_offset_minutes <= 14 * 60:
        local_tz = timezone(timedelta(minutes=timezone_offset_minutes))
        local_moment = moment.astimezone(local_tz)
    else:
        local_moment = moment.astimezone(UTC)
    date_prefix = local_moment.strftime("%Y-%m-%d_%H-%M")
    suffix = sha256(unique_seed.encode("utf-8")).hexdigest()[:6]
    context = sanitize_file_stem_component(context_label)
    candidate = f"{date_prefix}_{context}_{suffix}"
    if len(candidate.encode("utf-8")) > MAX_FILE_STEM_UTF8_BYTES:
        max_ctx = max(8, MAX_FILE_STEM_UTF8_BYTES - len(date_prefix.encode("utf-8")) - len(suffix.encode("utf-8")) - 2)
        context = _truncate_utf8_bytes(context, max_ctx).strip("._-") or DEFAULT_FILE_CONTEXT
        candidate = f"{date_prefix}_{context}_{suffix}"
    return unicodedata.normalize("NFC", candidate)


def resolved_playback_download_filename(
    *,
    canonical_file_stem: str | None,
    storage_object_key: str | None = None,
) -> str:
    """Return canonical `<file_stem>.m4a` when set, else legacy `meeting-review.m4a`."""

    safe_stem = sanitize_file_stem(canonical_file_stem)
    if safe_stem:
        return f"{safe_stem}.m4a"
    if storage_object_key:
        leaf = unicodedata.normalize("NFC", storage_object_key.rsplit("/", 1)[-1])
        if leaf.endswith(".m4a") and not leaf.startswith(".") and leaf != LEGACY_PLAYBACK_FILENAME:
            stem = sanitize_file_stem(leaf[:-4])
            if stem:
                return f"{stem}.m4a"
    return LEGACY_PLAYBACK_FILENAME


def ascii_fallback_filename(filename: str) -> str:
    """Return a strict ASCII fallback filename for legacy HTTP `filename=` parsing."""

    nfc = unicodedata.normalize("NFC", filename).strip()
    if "." in nfc:
        stem, extension = nfc.rsplit(".", 1)
        clean_ext = "".join(ch for ch in extension if ch.isascii() and ch.isalnum())[:16]
    else:
        stem, clean_ext = nfc, ""
    out: list[str] = []
    prev_sep = False
    for ch in stem:
        mapped = _TRANSLITERATION_MAP.get(ch.lower())
        if mapped is not None:
            piece = mapped.capitalize() if ch.isupper() and mapped else mapped
            for ascii_ch in piece:
                if ascii_ch.isalnum():
                    out.append(ascii_ch)
                    prev_sep = False
            continue
        if ch.isascii() and ch.isalnum():
            out.append(ch)
            prev_sep = False
        elif ch == "-":
            if not prev_sep:
                out.append("-")
                prev_sep = True
        elif not prev_sep:
            out.append("_")
            prev_sep = True
    ascii_stem = "".join(out).strip("._-")
    if not ascii_stem or ascii_stem.casefold() in _WINDOWS_RESERVED_NAMES:
        ascii_stem = "graf-recording"
    ascii_stem = ascii_stem[:80].strip("._-") or "graf-recording"
    return f"{ascii_stem}.{clean_ext}" if clean_ext else ascii_stem


def build_content_disposition(
    disposition: Literal["inline", "attachment"],
    filename: str,
) -> str:
    """Build RFC 6266/5987 Content-Disposition without failing Starlette latin-1 encoding."""

    nfc = unicodedata.normalize("NFC", filename).strip()
    if _ASCII_SAFE_FILENAME_RE.match(nfc):
        return f'{disposition}; filename="{nfc}"'
    fallback = ascii_fallback_filename(nfc)
    encoded = quote(nfc, safe="._-")
    return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{encoded}"
