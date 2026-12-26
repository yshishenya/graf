from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken

DESKTOP_AUTH_HANDOFF_PROVIDER = "desktop_auth_handoff"
DESKTOP_AUTH_MANUAL_PROVIDER = "desktop_auth_manual"
DESKTOP_AUTH_HANDOFF_TTL_SECONDS = 120
ALLOWED_DESKTOP_AUTH_SCHEMES = frozenset({"grafrec", "grafrec-dev"})
ALLOWED_DESKTOP_OAUTH_PROVIDERS = frozenset({"yandex", "vk"})
ALLOWED_DESKTOP_VK_AUTH_PROVIDERS = frozenset({"mail_ru", "ok_ru"})

_SEALED_GRANT_PREFIX = "da1:"
_MANUAL_REF_PREFIX = "ref:"
_PKCE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43,128}$")
_PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
_MANUAL_CODE_RE = re.compile(r"^[0-9]{6}$")
_PROVIDER_TO_BYTE = {"yandex": b"y", "vk": b"v", "email": b"e", "browser": b"b"}
_BYTE_TO_PROVIDER = {value: key for key, value in _PROVIDER_TO_BYTE.items()}


@dataclass(frozen=True, slots=True)
class DesktopAuthRedirectMeta:
    next_path: str
    challenge: str


@dataclass(frozen=True, slots=True)
class DesktopAuthGrant:
    user_id: UUID
    workspace_id: UUID
    organization_id: UUID
    provider: str


def validate_pkce_challenge(value: str | None) -> str | None:
    if not value:
        return None
    stripped = value.strip()
    return stripped if _PKCE_CHALLENGE_RE.fullmatch(stripped) else None


def validate_pkce_verifier(value: str | None) -> str | None:
    if not value:
        return None
    stripped = value.strip()
    return stripped if _PKCE_VERIFIER_RE.fullmatch(stripped) else None


def compute_pkce_s256_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce_s256(verifier: str, expected_challenge: str) -> bool:
    if not validate_pkce_verifier(verifier) or not validate_pkce_challenge(expected_challenge):
        return False
    actual = compute_pkce_s256_challenge(verifier)
    return hmac.compare_digest(actual, expected_challenge)


def normalize_desktop_scheme(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().lower()
    return normalized if normalized in ALLOWED_DESKTOP_AUTH_SCHEMES else None


def normalize_manual_code(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"[\s-]+", "", value.strip())
    return digits if _MANUAL_CODE_RE.fullmatch(digits) else None


def generate_manual_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def format_manual_code(code: str) -> str:
    normalized = normalize_manual_code(code)
    if normalized is None:
        return code
    return f"{normalized[:3]} {normalized[3:]}"


def derive_manual_lookup_nonce(challenge: str, manual_code: str) -> str:
    """Связывает 6-значный резервный код с 256-битным PKCE-вызовом инициатора."""
    digest = hashlib.sha256(
        f"desktop-auth-manual:v1:{challenge}:{manual_code}".encode("ascii")
    ).hexdigest()
    return f"m:{digest[:48]}"


def seal_desktop_auth_grant(grant: DesktopAuthGrant, *, key: bytes) -> str:
    """Упаковывает грант десктоп-входа в компактный Fernet-токен (< 180 символов)."""
    provider_byte = _PROVIDER_TO_BYTE.get(grant.provider, b"b")
    payload = (
        grant.user_id.bytes
        + grant.workspace_id.bytes
        + grant.organization_id.bytes
        + provider_byte
    )
    return _SEALED_GRANT_PREFIX + Fernet(key).encrypt(payload).decode("ascii")


def open_desktop_auth_grant(value: str, *, key: bytes) -> DesktopAuthGrant | None:
    if not value.startswith(_SEALED_GRANT_PREFIX):
        return None
    try:
        raw = Fernet(key).decrypt(value[len(_SEALED_GRANT_PREFIX) :].encode("ascii"))
    except (InvalidToken, ValueError, UnicodeError):
        return None
    if len(raw) != 49:
        return None
    provider = _BYTE_TO_PROVIDER.get(raw[48:49], "browser")
    return DesktopAuthGrant(
        user_id=UUID(bytes=raw[0:16]),
        workspace_id=UUID(bytes=raw[16:32]),
        organization_id=UUID(bytes=raw[32:48]),
        provider=provider,
    )


def encode_manual_reference(exchange_code: str) -> str:
    return f"{_MANUAL_REF_PREFIX}{exchange_code}"


def decode_manual_reference(value: str | None) -> str | None:
    if not value or not value.startswith(_MANUAL_REF_PREFIX):
        return None
    ref = value[len(_MANUAL_REF_PREFIX) :].strip()
    return ref or None


def encode_desktop_redirect_meta(next_path: str, challenge: str) -> str:
    return f"{next_path}#pkce={challenge}"


def decode_desktop_redirect_meta(value: str | None) -> DesktopAuthRedirectMeta | None:
    if not value or "#pkce=" not in value:
        return None
    next_path, challenge = value.rsplit("#pkce=", 1)
    valid_challenge = validate_pkce_challenge(challenge)
    if not next_path.startswith("/") or valid_challenge is None:
        return None
    return DesktopAuthRedirectMeta(next_path=next_path, challenge=valid_challenge)
