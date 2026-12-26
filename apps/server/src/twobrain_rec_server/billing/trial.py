from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.selectable import CTE

from twobrain_rec_server.auth.context import TenantScope
from twobrain_rec_server.auth.sessions import _as_aware_utc
from twobrain_rec_server.billing.catalog import TRIAL_STORAGE_BYTES
from twobrain_rec_server.billing.entitlements import effective_plan_code
from twobrain_rec_server.db.models import (
    ExternalIdentity,
    TrialActivation,
    UserIdentity,
    Workspace,
    WorkspaceMembership,
    WorkspaceSubscription,
)
from twobrain_rec_server.db.tenant_context import apply_tenant_scope

TRIAL_DAYS = 7
AUTO_TRIAL_POLICY_VERSION = "trial-v1"


def merged_user_lineage(user_id: UUID) -> CTE:
    """Return the current user and every historical source merged into it."""

    lineage = (
        select(UserIdentity.id.label("user_id"))
        .where(UserIdentity.id == user_id)
        .cte("merged_user_lineage", recursive=True)
    )
    source = aliased(UserIdentity)
    return lineage.union(
        select(source.id.label("user_id")).where(source.merged_into_user_id == lineage.c.user_id)
    )


async def trial_used_by_lineage(db: AsyncSession, *, user_id: UUID) -> bool:
    lineage = merged_user_lineage(user_id)
    used = await db.scalar(
        select(TrialActivation.id)
        .where(TrialActivation.user_id.in_(select(lineage.c.user_id)))
        .limit(1)
    )
    return used is not None


def require_trial_activation(
    *,
    identity_status: str,
    membership_role: str,
    workspace_kind: str,
    already_used: bool,
) -> None:
    """Fail closed before trial state is created or a subscription is changed."""
    if identity_status != "active":
        raise PermissionError("verified identity is required")
    if membership_role != "owner" or workspace_kind != "personal":
        raise PermissionError("personal workspace owner is required")
    if already_used:
        raise ValueError("trial is already used")


@dataclass(frozen=True, slots=True)
class TrialWindow:
    user_id: UUID
    starts_at: datetime
    ends_at: datetime
    policy_version: str

    @property
    def active(self) -> bool:
        return datetime.now(UTC) < self.ends_at


def activate_trial(
    *, user_id: UUID, now: datetime, policy_version: str, verified: bool, eligible: bool
) -> TrialWindow:
    if not verified:
        raise PermissionError("verified identity is required")
    if not eligible:
        raise ValueError("trial is already used")
    start = now.astimezone(UTC)
    return TrialWindow(user_id, start, start + timedelta(days=TRIAL_DAYS), policy_version)


def trial_plan_at(*, now: datetime, trial: TrialWindow | None) -> str:
    return (
        "trial"
        if trial is not None and trial.starts_at <= now.astimezone(UTC) < trial.ends_at
        else "free"
    )


async def auto_activate_trial_for_new_user(
    db: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    user_id: UUID,
    now: datetime,
) -> TrialActivation | None:
    """Активирует 7-дневный пробный период при первой регистрации нового пользователя.

    Сохраняет все инварианты защиты от повторного получения: проверяет линию
    слияний аккаунтов, подтверждённую идентичность и владение личным
    пространством. При гонке или невыполнении условий завершается fail-closed
    без прерывания регистрации.
    """
    await apply_tenant_scope(
        db,
        TenantScope(
            organization_id=organization_id,
            workspace_id=workspace_id,
            user_id=user_id,
            device_id=None,
        ),
    )
    identity = await db.scalar(select(UserIdentity).where(UserIdentity.id == user_id))
    workspace = await db.scalar(select(Workspace).where(Workspace.id == workspace_id))
    membership = await db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.status == "active",
        )
    )
    if (
        identity is None
        or identity.status != "active"
        or workspace is None
        or workspace.kind != "personal"
        or workspace.owner_user_id != user_id
        or membership is None
        or membership.role != "owner"
    ):
        return None
    verified_identity = await db.scalar(
        select(ExternalIdentity.id).where(
            ExternalIdentity.user_id == user_id,
            ExternalIdentity.is_active.is_(True),
            ExternalIdentity.is_verified.is_(True),
        )
    )
    if verified_identity is None:
        return None
    if await trial_used_by_lineage(db, user_id=user_id):
        return None
    subscription = await db.scalar(
        select(WorkspaceSubscription)
        .where(WorkspaceSubscription.workspace_id == workspace_id)
        .with_for_update()
    )
    if subscription is not None:
        if subscription.billing_owner_id not in {None, user_id}:
            return None
        if (
            subscription.paid_through is not None
            and _as_aware_utc(subscription.paid_through) > _as_aware_utc(now)
            or effective_plan_code(
                plan_code=subscription.plan_code,  # type: ignore[arg-type]
                state=subscription.state,
                now=_as_aware_utc(now),
                paid_through=(
                    _as_aware_utc(subscription.paid_through)
                    if subscription.paid_through is not None
                    else None
                ),
                trial_ends_at=(
                    _as_aware_utc(subscription.trial_ends_at)
                    if subscription.trial_ends_at is not None
                    else None
                ),
            )
            != "free"
        ):
            return None
    trial = activate_trial(
        user_id=user_id,
        now=now,
        policy_version=AUTO_TRIAL_POLICY_VERSION,
        verified=True,
        eligible=True,
    )
    activation = TrialActivation(
        user_id=user_id,
        workspace_id=workspace_id,
        starts_at=trial.starts_at,
        ends_at=trial.ends_at,
        policy_version=trial.policy_version,
    )
    from twobrain_rec_server.billing.trial_notifications import enqueue_trial_started

    try:
        async with db.begin_nested():
            db.add(activation)
            if subscription is None:
                db.add(
                    WorkspaceSubscription(
                        workspace_id=workspace_id,
                        billing_owner_id=user_id,
                        state="trial",
                        plan_code="trial",
                        capacity_bytes=TRIAL_STORAGE_BYTES,
                        trial_ends_at=trial.ends_at,
                    )
                )
            else:
                subscription.billing_owner_id = user_id
                subscription.state = "trial"
                subscription.plan_code = "trial"
                subscription.capacity_bytes = TRIAL_STORAGE_BYTES
                subscription.trial_ends_at = trial.ends_at
            await db.flush()
            await enqueue_trial_started(db, activation, now=now)
            await db.flush()
    except IntegrityError:
        return None
    return activation
