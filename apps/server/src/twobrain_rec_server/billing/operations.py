from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

from twobrain_rec_server.config import Settings
from twobrain_rec_server.i18n import t


class OperationOutcome(StrEnum):
    SUCCESS = "success"
    CANCELED = "canceled"
    UNKNOWN = "unknown"


class BillingCheckoutDisabled(RuntimeError):
    pass


# Any non-terminal operation must be resolved before another money mutation.
# In particular, manual/reconciliation states are not safe retry signals: the
# provider may already have accepted the original request.
CHECKOUT_BLOCKING_STATES = frozenset(
    {
        "scheduled",
        "provider_pending",
        "sent",
        "processing",
        "unknown",
        "pending_reconciliation",
        "method_required",
        "reconciliation_gap",
        "manual_resolution",
    }
)

# A provider-key expiry is a terminal local observation outcome, not a provider
# cancellation. It must not block a fresh initial checkout, while the provider
# id (when known) remains available for late GET/webhook reconciliation.
INITIAL_CHECKOUT_OBSERVATION_EXPIRED = "observation_expired"


def blocks_new_checkout(operation_state: str) -> bool:
    """Unknown payment truth must reconcile before another charge is allowed."""
    return operation_state in CHECKOUT_BLOCKING_STATES


def billing_checkout_allowed(settings: Settings, workspace_id: UUID) -> bool:
    allowed = getattr(settings, "billing_checkout_workspace_ids", None)
    return bool(settings.billing_checkout_enabled) and (
        allowed is None or workspace_id in allowed
    )


def require_billing_enabled(*, checkout_enabled: bool) -> None:
    if not checkout_enabled:
        raise BillingCheckoutDisabled(
            t("Оплата временно недоступна", "Billing is temporarily unavailable")
        )


def classify_provider_outcome(
    *, status_code: int | None, provider_status: str | None
) -> OperationOutcome:
    if status_code is None or status_code >= 500:
        return OperationOutcome.UNKNOWN
    if provider_status in {"succeeded", "paid"}:
        return OperationOutcome.SUCCESS
    if provider_status in {"canceled", "cancelled"}:
        return OperationOutcome.CANCELED
    return OperationOutcome.UNKNOWN


def provider_key_is_expired(*, expires_at: datetime | None, now: datetime | None = None) -> bool:
    if expires_at is None:
        return False
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return expires_at <= current
