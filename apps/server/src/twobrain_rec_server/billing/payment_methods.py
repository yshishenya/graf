from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.db.models import BillingAuditEvent, BillingPaymentMethod

_PROVIDER_REFERENCE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}")
_KEY_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,31}")


class PaymentMethodEncryptionError(ValueError):
    """Fail-closed payment-method decryption error without secret detail."""


@dataclass(frozen=True, slots=True)
class SavedPaymentMethod:
    provider_ref: str
    kind: str
    masked_label: str


@dataclass(frozen=True, slots=True)
class SealedProviderReference:
    ciphertext: str = field(repr=False)
    key_version: str


@dataclass(frozen=True, slots=True)
class BillingEncryptionKeyring:
    """Current-write/previous-read key ring for saved provider references."""

    current_version: str
    keys: Mapping[str, bytes] = field(repr=False)

    def __post_init__(self) -> None:
        if not _KEY_VERSION_RE.fullmatch(self.current_version):
            raise PaymentMethodEncryptionError("payment-method key version is invalid")
        validated: dict[str, bytes] = {}
        for version, key in self.keys.items():
            if not _KEY_VERSION_RE.fullmatch(version):
                raise PaymentMethodEncryptionError("payment-method key version is invalid")
            try:
                Fernet(key)
            except (TypeError, ValueError) as exc:
                raise PaymentMethodEncryptionError("payment-method encryption key is invalid") from exc
            validated[version] = key
        if self.current_version not in validated:
            raise PaymentMethodEncryptionError("current payment-method key is unavailable")
        object.__setattr__(self, "keys", MappingProxyType(validated))

    def seal(self, provider_ref: str) -> SealedProviderReference:
        key = self.keys[self.current_version]
        return SealedProviderReference(
            ciphertext=seal_provider_reference(provider_ref, key),
            key_version=self.current_version,
        )

    def open(self, *, ciphertext: str, key_version: str) -> str:
        key = self.keys.get(key_version)
        if key is None:
            raise PaymentMethodEncryptionError("payment-method key version is unavailable")
        return open_provider_reference(ciphertext, key)

    def rotate(self, *, ciphertext: str, key_version: str) -> SealedProviderReference:
        provider_ref = self.open(ciphertext=ciphertext, key_version=key_version)
        if key_version == self.current_version:
            return SealedProviderReference(ciphertext=ciphertext, key_version=key_version)
        return self.seal(provider_ref)


def validate_payment_method_key_version(value: str) -> str:
    if not _KEY_VERSION_RE.fullmatch(value):
        raise PaymentMethodEncryptionError("payment-method key version is invalid")
    return value


def extract_saved_bank_card(payload: Mapping[str, Any]) -> SavedPaymentMethod | None:
    method = payload.get("payment_method")
    if not isinstance(method, Mapping) or method.get("type") != "bank_card" or method.get("saved") is not True:
        return None
    provider_ref = method.get("id")
    card = method.get("card")
    last4 = card.get("last4") if isinstance(card, Mapping) else None
    if not isinstance(provider_ref, str) or not _PROVIDER_REFERENCE_RE.fullmatch(provider_ref):
        return None
    if not isinstance(last4, str) or not re.fullmatch(r"\d{4}", last4):
        return None
    return SavedPaymentMethod(provider_ref, "bank_card", f"•••• {last4}")


def extract_payment_method_label(payload: Mapping[str, Any]) -> str | None:
    """Return only the immutable masked card label for invoice history."""
    method = payload.get("payment_method")
    card = method.get("card") if isinstance(method, Mapping) else None
    last4 = card.get("last4") if isinstance(card, Mapping) else None
    if not isinstance(method, Mapping) or method.get("type") != "bank_card":
        return None
    if not isinstance(last4, str) or not re.fullmatch(r"\d{4}", last4):
        return None
    return f"•••• {last4}"


def seal_provider_reference(provider_ref: str, key: bytes) -> str:
    if not _PROVIDER_REFERENCE_RE.fullmatch(provider_ref) or not key:
        raise ValueError("provider reference and encryption key are required")
    return Fernet(key).encrypt(provider_ref.encode("utf-8")).decode("ascii")


def open_provider_reference(ciphertext: str, key: bytes) -> str:
    if not ciphertext or not key:
        raise PaymentMethodEncryptionError("payment-method reference is unavailable")
    try:
        provider_ref = Fernet(key).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, ValueError) as exc:
        raise PaymentMethodEncryptionError("payment-method reference is unavailable") from exc
    if not _PROVIDER_REFERENCE_RE.fullmatch(provider_ref):
        raise PaymentMethodEncryptionError("payment-method reference is invalid")
    return provider_ref


def read_billing_encryption_key(path: Path | None) -> bytes | None:
    if path is None or not path.is_file():
        return None
    try:
        key = path.read_bytes().strip()
        Fernet(key)
    except (OSError, ValueError):
        return None
    return key


def parse_previous_billing_key_specs(raw: str) -> tuple[tuple[str, Path], ...]:
    """Parse ``version=/path/to/key,version2=/path/to/key2`` for multi-step rotation."""
    entries: list[tuple[str, Path]] = []
    seen_versions: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        if "=" not in item:
            raise PaymentMethodEncryptionError("previous key specification must be version=path")
        version, path_text = item.split("=", 1)
        version = version.strip()
        path_text = path_text.strip()
        if not _KEY_VERSION_RE.fullmatch(version):
            raise PaymentMethodEncryptionError("payment-method key version is invalid")
        if not path_text:
            raise PaymentMethodEncryptionError("previous key path must be non-empty")
        if version in seen_versions:
            raise PaymentMethodEncryptionError("duplicate previous key version")
        seen_versions.add(version)
        entries.append((version, Path(path_text)))
    return tuple(entries)


def load_billing_encryption_keyring(
    settings: object,
    *,
    key_reader: Callable[[Path | None], bytes | None] = read_billing_encryption_key,
) -> BillingEncryptionKeyring | None:
    current_version = (
        getattr(settings, "billing_payment_method_key_version", "billing-v1") or "billing-v1"
    )
    dedicated_path = getattr(settings, "billing_payment_method_encryption_key_file", None)
    shared_path = getattr(settings, "credential_encryption_key_file", None)
    if dedicated_path is not None:
        # "billing-v1" is reserved for the shared credential_encryption_key_file;
        # a dedicated billing key must use a distinct version so legacy billing-v1
        # records remain readable.
        if current_version == "billing-v1":
            return None
        current_key = key_reader(dedicated_path)
        if current_key is None:
            return None
    else:
        # Never allow rotating saved payment methods by replacing the shared
        # credential key that also protects calendars and share links.
        if current_version != "billing-v1":
            return None
        current_key = key_reader(shared_path)
        if current_key is None:
            return None
    keys: dict[str, bytes] = {current_version: current_key}
    previous_path = getattr(settings, "billing_payment_method_previous_key_file", None)
    previous_version = (
        getattr(settings, "billing_payment_method_previous_key_version", "billing-v1")
        or "billing-v1"
    )
    if previous_path is not None:
        if previous_version in keys:
            return None
        previous_key = key_reader(previous_path)
        if previous_key is None:
            return None
        keys[previous_version] = previous_key
    extra_previous_raw = getattr(settings, "billing_payment_method_previous_keys", "") or ""
    if extra_previous_raw.strip():
        try:
            extra_specs = parse_previous_billing_key_specs(extra_previous_raw)
        except PaymentMethodEncryptionError:
            return None
        for extra_version, extra_path in extra_specs:
            if extra_version in keys:
                return None
            extra_key = key_reader(extra_path)
            if extra_key is None:
                return None
            keys[extra_version] = extra_key
    # Keep legacy billing-v1 methods readable when moving to a dedicated billing
    # key while the shared credential key stays untouched for other features.
    if dedicated_path is not None and "billing-v1" not in keys and shared_path is not None:
        legacy_v1_key = key_reader(shared_path)
        if legacy_v1_key is None:
            return None
        keys["billing-v1"] = legacy_v1_key
    try:
        return BillingEncryptionKeyring(current_version=current_version, keys=keys)
    except PaymentMethodEncryptionError:
        return None


def unreadable_payment_method_key_versions(
    key_versions: Iterable[str],
    keyring: BillingEncryptionKeyring,
) -> frozenset[str]:
    return frozenset(version for version in key_versions if version not in keyring.keys)


def ensure_keyring_covers_payment_methods(
    methods: Iterable[Any],
    keyring: BillingEncryptionKeyring,
) -> None:
    """Fail closed before retiring any key still referenced by non-revoked methods."""
    versions = (
        str(method.key_version)
        for method in methods
        if getattr(method, "state", None) != "revoked"
    )
    missing = sorted(unreadable_payment_method_key_versions(versions, keyring))
    if missing:
        joined = ", ".join(missing)
        raise PaymentMethodEncryptionError(
            f"payment-method keyring is missing active key versions: {joined}"
        )


async def rotate_workspace_payment_methods(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    keyring: BillingEncryptionKeyring,
) -> int:
    """Re-encrypt all non-revoked saved methods for one workspace to the current key."""
    rows = list(
        (
            await db.scalars(
                select(BillingPaymentMethod)
                .where(
                    BillingPaymentMethod.workspace_id == workspace_id,
                    BillingPaymentMethod.state != "revoked",
                )
                .with_for_update()
            )
        ).all()
    )
    ensure_keyring_covers_payment_methods(rows, keyring)
    rotated_count = 0
    for method in rows:
        if method.key_version == keyring.current_version:
            continue
        sealed = keyring.rotate(
            ciphertext=method.encrypted_provider_ref,
            key_version=method.key_version,
        )
        method.encrypted_provider_ref = sealed.ciphertext
        method.key_version = sealed.key_version
        db.add(
            BillingAuditEvent(
                workspace_id=workspace_id,
                actor_user_id=None,
                action="payment_method.rotate_encryption_key",
                target_kind="billing_payment_method",
                target_ref=str(method.id),
                outcome="rotated",
                reason_code="key_version_rotated",
            )
        )
        rotated_count += 1
    if rotated_count:
        await db.flush()
    return rotated_count
