"""OAuth Client ID Metadata Documents (CIMD) validation and SSRF-safe fetching.

Implements the MCP authorization spec (draft-ietf-oauth-client-id-metadata-document):
- HTTPS URL client_id with a non-empty path and public DNS host;
- manual DNS resolution with IP blocklisting and IP-pinned TLS (SNI + cert verification);
- redirects disabled, strict timeout and body size limit, Cache-Control clamping.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote, urlsplit

import httpx

MAX_CIMD_URL_LENGTH = 2000
MAX_CIMD_BODY_BYTES = 16 * 1024
MAX_CIMD_REDIRECT_URIS = 5
CIMD_FETCH_TIMEOUT_SECONDS = 3.0
MIN_CACHE_TTL_SECONDS = 5 * 60
DEFAULT_CACHE_TTL_SECONDS = 60 * 60
MAX_CACHE_TTL_SECONDS = 24 * 60 * 60
STALE_IF_ERROR_WINDOW = timedelta(hours=24)

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_MAX_AGE_RE = re.compile(r"(?:^|,)\s*max-age\s*=\s*(\d+)\b", re.IGNORECASE)
_RFC1123_HOST_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
_MAX_CONNECT_ATTEMPTS = 4


@dataclass(frozen=True, slots=True)
class ParsedCIMDUrl:
    url: str
    ascii_host: str
    target_path: str


@dataclass(frozen=True, slots=True)
class CIMDMetadata:
    client_id: str
    client_name: str
    verified_host: str
    redirect_uris: tuple[str, ...]
    expires_at: datetime


CIMDFetcher = Callable[[ParsedCIMDUrl], Awaitable[CIMDMetadata | None]]


def is_cimd_client_id(client_id: str) -> bool:
    return client_id.startswith("https://")


def parse_cimd_url(client_id: str) -> ParsedCIMDUrl | None:
    """Validate that client_id is a strict CIMD HTTPS URL with a non-root public host path."""
    if not client_id or len(client_id) > MAX_CIMD_URL_LENGTH:
        return None
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F or ch == "\\" for ch in client_id):
        return None
    try:
        parsed = urlsplit(client_id)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme != "https":
        return None
    if "@" in parsed.netloc or parsed.fragment or not parsed.hostname:
        return None
    if port not in (None, 443):
        return None
    # Per draft-ietf-oauth-client-id-metadata-document §4.1: path must be non-empty and not "/".
    if not parsed.path or parsed.path == "/" or "//" in parsed.path:
        return None
    segments = parsed.path.split("/")
    if any(seg in (".", "..") or unquote(seg) in (".", "..") for seg in segments):
        return None

    raw_host = parsed.hostname.rstrip(".").lower()
    if not raw_host or "." not in raw_host:
        return None
    # Reject raw IP literals (including shorthand/octal/hex numeric forms) as CIMD hosts.
    try:
        ipaddress.ip_address(raw_host)
        return None
    except ValueError:
        pass
    try:
        ascii_host = raw_host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if (
        not ascii_host
        or len(ascii_host) > 253
        or not _RFC1123_HOST_RE.fullmatch(ascii_host)
        or ascii_host.endswith(".local")
        or ascii_host.endswith(".internal")
    ):
        return None
    # Reject all-numeric / octal / hex IPv4-like hosts (e.g. 0177.0.0.1, 127.1, 0x7f.1).
    host_labels = ascii_host.split(".")
    if host_labels[-1].isdigit() or all(
        label.isdigit() or label.startswith("0x") for label in host_labels
    ):
        return None

    target_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    return ParsedCIMDUrl(url=client_id, ascii_host=ascii_host, target_path=target_path)


def is_public_ip(raw_ip: str) -> bool:
    """Return True only for globally routable unicast IP addresses."""
    try:
        addr = ipaddress.ip_address(raw_ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT_NETWORK:
        return False
    return (
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


def _clean_cimd_client_name(raw_name: object, fallback_host: str) -> str | None:
    if raw_name is None:
        return fallback_host[:80]
    if not isinstance(raw_name, str):
        return None
    name = raw_name.strip()
    if len(name) > 80 or any(unicodedata.category(ch).startswith("C") for ch in name):
        return None
    return name or fallback_host[:80]


def _cache_ttl_seconds(cache_control: str | None) -> int:
    if not cache_control:
        return DEFAULT_CACHE_TTL_SECONDS
    lower = cache_control.lower()
    if "no-store" in lower or "no-cache" in lower:
        return MIN_CACHE_TTL_SECONDS
    match = _MAX_AGE_RE.search(cache_control)
    if not match:
        return DEFAULT_CACHE_TTL_SECONDS
    value = int(match.group(1))
    return max(MIN_CACHE_TTL_SECONDS, min(MAX_CACHE_TTL_SECONDS, value))


def validate_cimd_payload(
    *,
    parsed_url: ParsedCIMDUrl,
    payload: object,
    redirect_uri_allowed: Callable[[str], bool],
    cache_control: str | None = None,
    now: datetime | None = None,
) -> CIMDMetadata | None:
    """Validate parsed JSON metadata against CIMD & GRAF public-client rules."""
    if not isinstance(payload, dict):
        return None
    if payload.get("client_id") != parsed_url.url:
        return None

    auth_method = payload.get("token_endpoint_auth_method", "none")
    if auth_method != "none":
        return None

    grant_types = payload.get("grant_types")
    if grant_types is not None and (
        not isinstance(grant_types, list) or "authorization_code" not in grant_types
    ):
        return None
    response_types = payload.get("response_types")
    if response_types is not None and (
        not isinstance(response_types, list) or "code" not in response_types
    ):
        return None

    raw_uris = payload.get("redirect_uris")
    if not isinstance(raw_uris, list) or not 0 < len(raw_uris) <= MAX_CIMD_REDIRECT_URIS:
        return None
    uris: list[str] = []
    for item in raw_uris:
        if not isinstance(item, str) or not redirect_uri_allowed(item):
            return None
        uris.append(item)

    client_name = _clean_cimd_client_name(payload.get("client_name"), parsed_url.ascii_host)
    if client_name is None:
        return None

    resolved_now = now or datetime.now(UTC)
    ttl = timedelta(seconds=_cache_ttl_seconds(cache_control))
    return CIMDMetadata(
        client_id=parsed_url.url,
        client_name=client_name,
        verified_host=parsed_url.ascii_host,
        redirect_uris=tuple(uris),
        expires_at=resolved_now + ttl,
    )


async def _resolve_public_ips(ascii_host: str) -> list[str]:
    """Resolve DNS and fail closed if ANY returned address is non-public."""
    loop = asyncio.get_running_loop()
    flags = getattr(socket, "AI_ADDRCONFIG", 0)
    try:
        infos = await asyncio.wait_for(
            loop.getaddrinfo(ascii_host, 443, type=socket.SOCK_STREAM, flags=flags),
            timeout=CIMD_FETCH_TIMEOUT_SECONDS,
        )
    except OSError:
        if flags == 0:
            return []
        try:
            infos = await asyncio.wait_for(
                loop.getaddrinfo(ascii_host, 443, type=socket.SOCK_STREAM),
                timeout=CIMD_FETCH_TIMEOUT_SECONDS,
            )
        except (OSError, TimeoutError):
            return []
    except TimeoutError:
        return []
    ipv4: list[str] = []
    ipv6: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        ip = str(sockaddr[0])
        if not is_public_ip(ip):
            return []
        target = ipv6 if ":" in ip else ipv4
        if ip not in target:
            target.append(ip)
    # Prefer IPv4 first so dual-stack hosts work cleanly on IPv4-only Docker hosts.
    return [*ipv4, *ipv6]


async def fetch_cimd_document(
    parsed_url: ParsedCIMDUrl,
    *,
    redirect_uri_allowed: Callable[[str], bool],
    proxy_url: str | None = None,
) -> CIMDMetadata | None:
    """Fetch a CIMD JSON document with strict SSRF, timeout, and size limits.

    When ``proxy_url`` is configured by the operator (e.g. an EU egress proxy for hosts
    that geo-block direct fetches), DNS is still pre-validated against private/non-public
    addresses before opening an HTTP CONNECT tunnel through the proxy.
    """
    ips = await _resolve_public_ips(parsed_url.ascii_host)
    if not ips:
        return None

    timeout = httpx.Timeout(CIMD_FETCH_TIMEOUT_SECONDS)
    chunks: bytearray | None = None
    cache_control: str | None = None
    client_kwargs: dict[str, object] = {
        "timeout": timeout,
        "follow_redirects": False,
        "trust_env": False,
    }
    if proxy_url:
        client_kwargs["proxy"] = proxy_url
    try:
        async with (
            asyncio.timeout(CIMD_FETCH_TIMEOUT_SECONDS),
            httpx.AsyncClient(**client_kwargs) as client,
        ):
            if proxy_url:
                targets: list[tuple[str, dict[str, str], dict[str, object]]] = [
                    (
                        parsed_url.url,
                        {
                            "Accept": "application/json",
                            "Accept-Encoding": "identity",
                            "User-Agent": "GRAF-MCP-OAuth/1.0",
                        },
                        {},
                    )
                ]
            else:
                targets = []
                for pinned_ip in ips[:_MAX_CONNECT_ATTEMPTS]:
                    connect_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
                    targets.append(
                        (
                            f"https://{connect_host}:443{parsed_url.target_path}",
                            {
                                "Host": parsed_url.ascii_host,
                                "Accept": "application/json",
                                "Accept-Encoding": "identity",
                                "User-Agent": "GRAF-MCP-OAuth/1.0",
                            },
                            {"sni_hostname": parsed_url.ascii_host},
                        )
                    )

            for connect_url, headers, extensions in targets:
                try:
                    async with client.stream(
                        "GET",
                        connect_url,
                        headers=headers,
                        extensions=extensions or None,
                    ) as response:
                        if response.status_code != 200:
                            return None
                        content_encoding = response.headers.get("content-encoding", "").strip().lower()
                        if content_encoding and content_encoding != "identity":
                            return None
                        content_type = (
                            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                        )
                        if content_type != "application/json":
                            return None
                        buf = bytearray()
                        async for chunk in response.aiter_raw():
                            buf.extend(chunk)
                            if len(buf) > MAX_CIMD_BODY_BYTES:
                                return None
                        chunks = buf
                        cache_control = response.headers.get("cache-control")
                        break
                except (httpx.ConnectError, OSError):
                    # Try next validated public IP (e.g. IPv4/IPv6 fallback) within total timeout.
                    continue
    except (httpx.HTTPError, OSError, TimeoutError):
        return None

    if chunks is None:
        return None

    try:
        payload = json.loads(chunks.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    return validate_cimd_payload(
        parsed_url=parsed_url,
        payload=payload,
        redirect_uri_allowed=redirect_uri_allowed,
        cache_control=cache_control,
    )
