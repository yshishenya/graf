from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from cryptography.fernet import Fernet

from twobrain_rec_server.billing.entitlements import recurring_actor_matches_current_owner
from twobrain_rec_server.billing.payment_methods import (
    BillingEncryptionKeyring,
    PaymentMethodEncryptionError,
    ensure_keyring_covers_payment_methods,
    load_billing_encryption_keyring,
)
from twobrain_rec_server.config import Settings


def test_payment_method_keyring_writes_current_and_reads_previous_key() -> None:
    previous_key = Fernet.generate_key()
    current_key = Fernet.generate_key()
    previous_only = BillingEncryptionKeyring("billing-v1", {"billing-v1": previous_key})
    previous = previous_only.seal("pm_previous_123")
    keyring = BillingEncryptionKeyring(
        "billing-v2",
        {"billing-v1": previous_key, "billing-v2": current_key},
    )

    current = keyring.seal("pm_current_456")

    assert current.key_version == "billing-v2"
    assert keyring.open(ciphertext=current.ciphertext, key_version=current.key_version) == "pm_current_456"
    assert keyring.open(ciphertext=previous.ciphertext, key_version=previous.key_version) == "pm_previous_123"


def test_payment_method_keyring_rotation_reencrypts_with_current_key() -> None:
    previous_key = Fernet.generate_key()
    current_key = Fernet.generate_key()
    previous = BillingEncryptionKeyring("billing-v1", {"billing-v1": previous_key}).seal("pm_rotate_123")
    keyring = BillingEncryptionKeyring(
        "billing-v2",
        {"billing-v1": previous_key, "billing-v2": current_key},
    )

    rotated = keyring.rotate(ciphertext=previous.ciphertext, key_version=previous.key_version)

    assert rotated.key_version == "billing-v2"
    assert rotated.ciphertext != previous.ciphertext
    assert keyring.open(ciphertext=rotated.ciphertext, key_version=rotated.key_version) == "pm_rotate_123"


def test_payment_method_keyring_fails_closed_for_unknown_or_wrong_key() -> None:
    current_key = Fernet.generate_key()
    sealed = BillingEncryptionKeyring("billing-v2", {"billing-v2": current_key}).seal("pm_secret_123")

    with pytest.raises(PaymentMethodEncryptionError, match="version is unavailable"):
        BillingEncryptionKeyring("billing-v3", {"billing-v3": Fernet.generate_key()}).open(
            ciphertext=sealed.ciphertext,
            key_version="billing-v2",
        )
    with pytest.raises(PaymentMethodEncryptionError, match="reference is unavailable"):
        BillingEncryptionKeyring("billing-v2", {"billing-v2": Fernet.generate_key()}).open(
            ciphertext=sealed.ciphertext,
            key_version="billing-v2",
        )


def test_payment_method_crypto_objects_do_not_expose_keys_or_ciphertext_in_repr() -> None:
    key = Fernet.generate_key()
    keyring = BillingEncryptionKeyring("billing-v1", {"billing-v1": key})
    sealed = keyring.seal("pm_private_123")

    assert key.decode("ascii") not in repr(keyring)
    assert sealed.ciphertext not in repr(sealed)
    assert "pm_private_123" not in repr(sealed)


def test_recurring_authority_does_not_transfer_to_a_new_workspace_owner() -> None:
    checkout_owner = UUID("11111111-1111-4111-8111-111111111111")
    replacement_owner = UUID("22222222-2222-4222-8222-222222222222")

    assert recurring_actor_matches_current_owner(
        snapshot_actor=str(checkout_owner),
        current_owner_id=checkout_owner,
    )
    assert not recurring_actor_matches_current_owner(
        snapshot_actor=str(checkout_owner),
        current_owner_id=replacement_owner,
    )
    assert not recurring_actor_matches_current_owner(
        snapshot_actor=None,
        current_owner_id=replacement_owner,
    )


def test_load_billing_encryption_keyring_supports_rotation_and_fails_closed(tmp_path: Path) -> None:
    v1_key = Fernet.generate_key()
    v2_key = Fernet.generate_key()
    v3_key = Fernet.generate_key()
    shared_v1_file = tmp_path / "shared-credential-v1.key"
    v2_file = tmp_path / "billing-v2.key"
    v3_file = tmp_path / "billing-v3.key"
    shared_v1_file.write_bytes(v1_key)
    v2_file.write_bytes(v2_key)
    v3_file.write_bytes(v3_key)

    default_ring = load_billing_encryption_keyring(
        SimpleNamespace(credential_encryption_key_file=shared_v1_file)
    )
    assert default_ring is not None
    assert default_ring.current_version == "billing-v1"
    assert set(default_ring.keys) == {"billing-v1"}

    # Rotating billing without a dedicated billing key must fail closed so
    # credential_encryption_key_file stays intact for calendars and sharing.
    assert (
        load_billing_encryption_keyring(
            SimpleNamespace(
                credential_encryption_key_file=v2_file,
                billing_payment_method_key_version="billing-v2",
                billing_payment_method_previous_key_file=shared_v1_file,
                billing_payment_method_previous_key_version="billing-v1",
            )
        )
        is None
    )
    with pytest.raises(ValueError, match="billing_payment_method_encryption_key_file"):
        Settings(
            env="production",
            credential_encryption_key_file=shared_v1_file,
            billing_payment_method_key_version="billing-v2",
        )

    # A dedicated billing key must not reuse billing-v1 (reserved for the shared key).
    assert (
        load_billing_encryption_keyring(
            SimpleNamespace(
                credential_encryption_key_file=shared_v1_file,
                billing_payment_method_encryption_key_file=v2_file,
                billing_payment_method_key_version="billing-v1",
            )
        )
        is None
    )
    with pytest.raises(ValueError, match="other than billing-v1"):
        Settings(
            credential_encryption_key_file=shared_v1_file,
            billing_payment_method_encryption_key_file=v2_file,
            billing_payment_method_key_version="billing-v1",
        )

    # Dedicated billing-v2 automatically keeps legacy billing-v1 readable from
    # the untouched shared credential key.
    dual_ring = load_billing_encryption_keyring(
        SimpleNamespace(
            credential_encryption_key_file=shared_v1_file,
            billing_payment_method_encryption_key_file=v2_file,
            billing_payment_method_key_version="billing-v2",
        )
    )
    assert dual_ring is not None
    assert dual_ring.current_version == "billing-v2"
    v1_ciphertext = BillingEncryptionKeyring("billing-v1", {"billing-v1": v1_key}).seal(
        "pm_v1_123"
    ).ciphertext
    v2_ciphertext = dual_ring.seal("pm_v2_456").ciphertext
    assert dual_ring.open(ciphertext=v1_ciphertext, key_version="billing-v1") == "pm_v1_123"

    # Multi-step rotation v1 -> v2 -> v3 retains all active versions simultaneously.
    triple_ring = load_billing_encryption_keyring(
        SimpleNamespace(
            credential_encryption_key_file=shared_v1_file,
            billing_payment_method_encryption_key_file=v3_file,
            billing_payment_method_key_version="billing-v3",
            billing_payment_method_previous_keys=f"billing-v2={v2_file}",
        )
    )
    assert triple_ring is not None
    assert triple_ring.current_version == "billing-v3"
    assert set(triple_ring.keys) == {"billing-v1", "billing-v2", "billing-v3"}
    assert triple_ring.open(ciphertext=v1_ciphertext, key_version="billing-v1") == "pm_v1_123"
    assert triple_ring.open(ciphertext=v2_ciphertext, key_version="billing-v2") == "pm_v2_456"

    # Active methods referencing a missing key block retirement; revoked rows do not.
    only_v3 = BillingEncryptionKeyring("billing-v3", {"billing-v3": v3_key})
    with pytest.raises(PaymentMethodEncryptionError, match="billing-v1"):
        ensure_keyring_covers_payment_methods(
            [SimpleNamespace(key_version="billing-v1", state="active")],
            only_v3,
        )
    ensure_keyring_covers_payment_methods(
        [
            SimpleNamespace(key_version="billing-v1", state="revoked"),
            SimpleNamespace(key_version="billing-v3", state="active"),
        ],
        only_v3,
    )

    # Missing or unreadable previous key file fails closed.
    assert (
        load_billing_encryption_keyring(
            SimpleNamespace(
                credential_encryption_key_file=shared_v1_file,
                billing_payment_method_encryption_key_file=v2_file,
                billing_payment_method_key_version="billing-v2",
                billing_payment_method_previous_key_file=tmp_path / "missing.key",
                billing_payment_method_previous_key_version="billing-v1",
            )
        )
        is None
    )

    # Corrupt previous key file fails closed.
    corrupt_file = tmp_path / "corrupt.key"
    corrupt_file.write_text("not-a-fernet-key", encoding="utf-8")
    assert (
        load_billing_encryption_keyring(
            SimpleNamespace(
                credential_encryption_key_file=shared_v1_file,
                billing_payment_method_encryption_key_file=v2_file,
                billing_payment_method_key_version="billing-v2",
                billing_payment_method_previous_key_file=corrupt_file,
                billing_payment_method_previous_key_version="billing-v1",
            )
        )
        is None
    )

    # Duplicate version fails closed both in loader and in Settings validation.
    assert (
        load_billing_encryption_keyring(
            SimpleNamespace(
                credential_encryption_key_file=shared_v1_file,
                billing_payment_method_encryption_key_file=v2_file,
                billing_payment_method_key_version="billing-v2",
                billing_payment_method_previous_key_file=shared_v1_file,
                billing_payment_method_previous_key_version="billing-v2",
            )
        )
        is None
    )
    assert (
        load_billing_encryption_keyring(
            SimpleNamespace(
                credential_encryption_key_file=shared_v1_file,
                billing_payment_method_encryption_key_file=v3_file,
                billing_payment_method_key_version="billing-v3",
                billing_payment_method_previous_keys=f"billing-v2={v2_file},billing-v2={shared_v1_file}",
            )
        )
        is None
    )
    with pytest.raises(ValueError, match="must differ"):
        Settings(
            billing_payment_method_encryption_key_file=v2_file,
            billing_payment_method_key_version="billing-v2",
            billing_payment_method_previous_key_file=shared_v1_file,
            billing_payment_method_previous_key_version="billing-v2",
        )
    with pytest.raises(ValueError, match="duplicate key version"):
        Settings(
            billing_payment_method_encryption_key_file=v3_file,
            billing_payment_method_key_version="billing-v3",
            billing_payment_method_previous_keys=f"billing-v3={v2_file}",
        )
    with pytest.raises(ValueError, match="billing_payment_method_key_version is invalid"):
        Settings(billing_payment_method_key_version="bad version!")
