from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256
from html import unescape
from ipaddress import IPv4Address, ip_address
from socket import inet_aton
from urllib.parse import unquote, urlparse

URL_RE = re.compile(r"https?://[^\s<>'\"]+")


@dataclass(frozen=True, slots=True)
class ClassifiedConferenceLink:
    provider_family: str
    url_hash: str
    redacted_url_preview: str
    contains_passcode: bool
    open_url: str


PROVIDER_HOSTS = (
    ("meet.google.com", "google_meet"),
    ("teams.microsoft.com", "microsoft_teams"),
    ("teams.live.com", "microsoft_teams"),
    ("telemost.yandex.ru", "yandex_telemost"),
    ("telemost.yandex.com", "yandex_telemost"),
    ("mts-link.ru", "mts_link"),
    ("webinar.ru", "mts_link"),
    ("talk.kontur.ru", "kontur_talk"),
    ("ktalk.ru", "kontur_talk"),
    ("trueconf.ru", "trueconf"),
    ("trueconf.com", "trueconf"),
    ("trueconf.online", "trueconf"),
    ("jazz.sber.ru", "salutejazz"),
    ("jazz.sberbank.ru", "salutejazz"),
    ("salutejazz.ru", "salutejazz"),
    ("calls.vk.com", "vk_calls"),
    ("sferum.ru", "sferum"),
    ("dion.vc", "dion"),
    ("iva.ru", "iva_connect"),
    ("ivcs.su", "iva_connect"),
    ("vkurse.ru", "vkurse"),
    ("vinteo.com", "vinteo"),
    ("vinteo.ru", "vinteo"),
    ("videomost.com", "videomost"),
    ("videomost.ru", "videomost"),
    ("express.ms", "express"),
    ("pachca.com", "pachca"),
    ("pruffme.com", "pruffme"),
    ("zoom.us", "zoom"),
    ("zoom.com", "zoom"),
    ("webex.com", "webex"),
    ("meet.jit.si", "jitsi_meet"),
    ("8x8.vc", "jitsi_meet"),
    ("whereby.com", "whereby"),
    ("daily.co", "daily"),
    ("meet.livekit.io", "livekit"),
    ("gather.town", "gather"),
    ("call.element.io", "element_call"),
    ("bitrix24.ru", "bitrix24"),
    ("bitrix24.com", "bitrix24"),
    ("bitrix24.net", "bitrix24"),
)


def classify_conference_link(url: str) -> ClassifiedConferenceLink:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    path = (parsed.path or "").lower()
    provider = next(
        (
            family
            for domain, family in PROVIDER_HOSTS
            if host == domain or host.endswith("." + domain)
        ),
        "generic",
    )
    # General-purpose workspace domains must include a call/meeting path segment.
    if provider in {"bitrix24", "pachca"} and not any(
        token in path for token in ("/video/", "/call/", "/calls/", "/meet/", "/room/")
    ):
        provider = "generic"
    return ClassifiedConferenceLink(
        provider_family=provider,
        url_hash=f"sha256:{sha256(url.encode('utf-8')).hexdigest()}",
        redacted_url_preview=safe_link_preview(url),
        contains_passcode="passcode" in url.lower() or "pwd=" in url.lower(),
        open_url=url,
    )


def safe_open_meeting_url(value: str | None) -> str | None:
    url = (value or "").strip()
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        _port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
        or "\\" in parsed.netloc
    ):
        return None
    try:
        hostname = unquote(hostname).encode("idna").decode("ascii").rstrip(".").lower()
    except UnicodeError:
        return None
    if hostname == "localhost" or hostname.endswith(".localhost"):
        return None
    try:
        if not ip_address(hostname).is_global:
            return None
    except ValueError:
        # Browsers interpret legacy numeric hosts (127.1, integer, hex, octal)
        # as IPv4 too. Do not let those spellings bypass the non-global check.
        try:
            if not IPv4Address(inet_aton(hostname)).is_global:
                return None
        except (OSError, ValueError):
            pass
    return url


def safe_link_preview(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return f"{host}/..." if host else "unknown/..."


def extract_conference_link_candidates(*texts: str | None) -> list[ClassifiedConferenceLink]:
    seen: set[str] = set()
    candidates: list[ClassifiedConferenceLink] = []
    for text in texts:
        if not text:
            continue
        for raw_url in URL_RE.findall(unescape(text)):
            url = raw_url.rstrip(").,;")
            if safe_open_meeting_url(url) is None:
                continue
            if url in seen:
                continue
            seen.add(url)
            candidates.append(classify_conference_link(url))
    return candidates


def conference_link_dicts(*fields: tuple[str, str | None]) -> list[dict]:
    """Use one URL policy and prefer recognizable call links over agenda links."""
    links: dict[str, dict] = {}
    for source_field, text in fields:
        for candidate in extract_conference_link_candidates(text):
            if safe_open_meeting_url(candidate.open_url) is None:
                continue
            links.setdefault(
                candidate.url_hash,
                {
                    "provider_family": candidate.provider_family,
                    "source_field": source_field,
                    "url_hash": candidate.url_hash,
                    "redacted_url_preview": candidate.redacted_url_preview,
                    "contains_passcode": candidate.contains_passcode,
                    "sensitivity_class": "meeting_link",
                    "open_url": candidate.open_url,
                },
            )
    return sorted(links.values(), key=lambda link: link["provider_family"] == "generic")
