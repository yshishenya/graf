"""Account-close policy and durable cooling-window operations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.agent_access.revocation import revoke_user_connections
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.account_closure_notifications import enqueue_account_close_notice
from twobrain_rec_server.billing.storage import lock_storage_workspace
from twobrain_rec_server.db.models import (
    AccountClosureRequest,
    AuthSession,
    ProductActivationMilestone,
    RegisteredDevice,
    StorageNotificationState,
    UserIdentity,
    Workspace,
    WorkspaceMembership,
    WorkspaceSubscription,
)
from twobrain_rec_server.i18n import t
from twobrain_rec_server.product_analytics.acquisition import delete_account_acquisition_attribute
from twobrain_rec_server.product_analytics.milestones import delete_account_activation_decisions

ACCOUNT_CLOSE_COOLING_DAYS = 7
ACCOUNT_CLOSE_POLICY_VERSION = "account-close-v1"
ACTIVE_CLOSURE_STATES = frozenset(("scheduled", "finalizing", "blocked"))
FINALIZATION_WORKSPACE_IDS_KEY = "content_workspace_ids"


@dataclass(frozen=True, slots=True)
class AccountCloseView:
    state: str
    requested_at: datetime
    finalize_at: datetime
    policy_version: str
    can_cancel: bool


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def account_close_content_workspace_ids(
    db: AsyncSession,
    *,
    primary_workspace_id: UUID,
    user_id: UUID,
) -> tuple[UUID, ...]:
    workspace_ids = tuple(
        await db.scalars(
            select(Workspace.id)
            .where(
                or_(
                    Workspace.id == primary_workspace_id,
                    and_(
                        Workspace.kind == "linked",
                        Workspace.owner_user_id == user_id,
                    ),
                )
            )
            .order_by(Workspace.id)
            .with_for_update()
        )
    )
    content_workspace_ids = tuple(sorted({primary_workspace_id, *workspace_ids}, key=str))
    other_owned_workspace = await db.scalar(
        select(Workspace.id)
        .where(
            Workspace.owner_user_id == user_id,
            Workspace.id.not_in(content_workspace_ids),
        )
        .limit(1)
        .with_for_update()
    )
    if other_owned_workspace is not None:
        raise ProblemDetail(
            status=409,
            code="account_close_transfer_required",
            title=t(
                "Перед закрытием передайте другие пространства",
                "Transfer your other workspaces before closing your account",
            ),
        )
    other_active_member = await db.scalar(
        select(WorkspaceMembership.workspace_id)
        .where(
            WorkspaceMembership.workspace_id.in_(content_workspace_ids),
            WorkspaceMembership.user_id != user_id,
            WorkspaceMembership.status == "active",
        )
        .limit(1)
        .with_for_update()
    )
    if other_active_member is not None:
        raise ProblemDetail(
            status=409,
            code="account_close_transfer_required",
            title=t(
                "Перед закрытием передайте пространство участникам",
                "Transfer workspace ownership to another member before closing your account",
            ),
        )
    return content_workspace_ids


async def ensure_account_membership_activation_allowed(
    db: AsyncSession,
    *,
    user_id: UUID,
) -> None:
    """Serialize membership activation against irreversible account close."""

    request = await db.scalar(
        select(AccountClosureRequest)
        .where(
            AccountClosureRequest.requested_by_user_id == user_id,
            AccountClosureRequest.state.in_(ACTIVE_CLOSURE_STATES),
        )
        .order_by(AccountClosureRequest.requested_at.desc())
        .limit(1)
        .with_for_update()
    )
    if request is not None and (
        request.state == "finalizing"
        or (
            request.state == "blocked"
            and FINALIZATION_WORKSPACE_IDS_KEY in (request.metadata_json or {})
        )
    ):
        raise ProblemDetail(
            status=409,
            code="account_close_finalizing",
            title=t("Закрытие аккаунта уже началось", "Account closure is already in progress"),
        )
    identity = await db.scalar(
        select(UserIdentity).where(UserIdentity.id == user_id).with_for_update()
    )
    if identity is None or identity.status != "active":
        raise ProblemDetail(
            status=409,
            code="account_membership_activation_unavailable",
            title=t("Этот профиль больше нельзя активировать", "This account can no longer be activated"),
        )


def _frozen_content_workspace_ids(request: AccountClosureRequest) -> tuple[UUID, ...]:
    raw_ids = (request.metadata_json or {}).get(FINALIZATION_WORKSPACE_IDS_KEY)
    if raw_ids is None:
        return ()
    if not isinstance(raw_ids, list):
        raise ProblemDetail(
            status=409,
            code="account_close_scope_invalid",
            title=t(
                "Не удалось подтвердить состав закрываемых пространств",
                "Could not verify the workspaces included in account closure",
            ),
        )
    try:
        workspace_ids = tuple(sorted({UUID(value) for value in raw_ids}, key=str))
    except (TypeError, ValueError, AttributeError):
        workspace_ids = ()
    if not workspace_ids or request.workspace_id not in workspace_ids:
        raise ProblemDetail(
            status=409,
            code="account_close_scope_invalid",
            title=t(
                "Не удалось подтвердить состав закрываемых пространств",
                "Could not verify the workspaces included in account closure",
            ),
        )
    return workspace_ids


async def begin_account_close_finalization(
    db: AsyncSession,
    *,
    request_id: UUID,
    now: datetime,
) -> tuple[AccountCloseView, tuple[UUID, ...]]:
    """Freeze the deletion scope before any internally committing purge."""

    request = await db.scalar(
        select(AccountClosureRequest)
        .where(AccountClosureRequest.id == request_id)
        .with_for_update()
    )
    if request is None:
        raise ProblemDetail(
            status=404,
            code="account_close_not_found",
            title=t("Запрос закрытия не найден", "Account closure request not found"),
        )
    now_utc = _utc(now)
    if request.state in {"canceled", "completed"}:
        return close_view(request, now=now_utc), ()
    if now_utc < _utc(request.finalize_at):
        raise ProblemDetail(
            status=409,
            code="account_close_cooling_active",
            title=t("Период отмены еще не завершен", "Cancellation window is still active"),
        )
    content_workspace_ids = _frozen_content_workspace_ids(request)
    if not content_workspace_ids:
        content_workspace_ids = await account_close_content_workspace_ids(
            db,
            primary_workspace_id=request.workspace_id,
            user_id=request.requested_by_user_id,
        )
    identity = await db.get(UserIdentity, request.requested_by_user_id, with_for_update=True)
    if identity is None:
        raise ProblemDetail(
            status=409,
            code="account_close_identity_missing",
            title=t("Не удалось подтвердить закрываемый профиль", "Could not verify the account being closed"),
        )
    identity.status = "closed"
    await db.execute(delete(StorageNotificationState).where(
        StorageNotificationState.workspace_id.in_(content_workspace_ids),
    ))
    # Close queued transports in the same commit as access, before async fanout.
    # A late delivery finish cannot reopen a cancelled attempt.
    for provider in ("posthog", "yandex"):
        await db.execute(update(ProductActivationMilestone).where(
            ProductActivationMilestone.account_id == identity.id,
            getattr(ProductActivationMilestone, f"{provider}_state").in_(
                ("pending", "pre_send_retry", "dispatching")
            ),
        ).values(**{
            f"{provider}_state": "cancelled",
            f"{provider}_reason": "purpose_withdrawn",
            "updated_at": now_utc,
        }))
    request.state = "finalizing"
    request.failure_reason = None
    request.metadata_json = {
        **(request.metadata_json or {}),
        FINALIZATION_WORKSPACE_IDS_KEY: [str(value) for value in content_workspace_ids],
        "finalization_started_at": now_utc.isoformat(),
    }
    await db.flush()
    return close_view(request, now=now_utc), content_workspace_ids


async def _owner_workspace(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID,
) -> Workspace:
    workspace = await db.scalar(
        select(Workspace).where(Workspace.id == workspace_id).with_for_update()
    )
    membership = await db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.status == "active",
        )
    )
    if (
        workspace is None
        or workspace.kind != "personal"
        or workspace.owner_user_id != user_id
        or membership is None
        or membership.role != "owner"
    ):
        raise ProblemDetail(
            status=403,
            code="account_close_owner_required",
            title=t("Только владелец может закрыть аккаунт", "Only the owner can close this account"),
        )
    active_members = await db.scalar(
        select(func.count())
        .select_from(WorkspaceMembership)
        .where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.status == "active",
        )
    )
    if int(active_members or 0) != 1:
        raise ProblemDetail(
            status=409,
            code="account_close_transfer_required",
            title=t(
                "Перед закрытием передайте пространство участникам",
                "Transfer workspace ownership to another member before closing your account",
            ),
        )
    return workspace


def close_view(request: AccountClosureRequest, *, now: datetime) -> AccountCloseView:
    now_utc = _utc(now)
    return AccountCloseView(
        state=request.state,
        requested_at=_utc(request.requested_at),
        finalize_at=_utc(request.finalize_at),
        policy_version=request.policy_version,
        can_cancel=request.state in {"scheduled", "blocked"}
        and now_utc < _utc(request.finalize_at),
    )


async def schedule_account_close(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID,
    now: datetime,
    request_key: str | None = None,
) -> AccountCloseView:
    """Schedule a seven-day cooling period and turn off future renewal."""

    await lock_storage_workspace(db, workspace_id)
    workspace = await _owner_workspace(db, workspace_id=workspace_id, user_id=user_id)
    await account_close_content_workspace_ids(
        db,
        primary_workspace_id=workspace.id,
        user_id=user_id,
    )
    # Agents stop when closing is requested, and again at the end of the cooling window.
    await revoke_user_connections(db, user_id, "account_closure")
    now_utc = _utc(now)
    existing = await db.scalar(
        select(AccountClosureRequest)
        .where(
            AccountClosureRequest.workspace_id == workspace_id,
            AccountClosureRequest.requested_by_user_id == user_id,
            AccountClosureRequest.state.in_(ACTIVE_CLOSURE_STATES),
        )
        .order_by(AccountClosureRequest.requested_at.desc())
        .with_for_update()
    )
    if existing is not None:
        return close_view(existing, now=now_utc)

    subscription = await db.scalar(
        select(WorkspaceSubscription)
        .where(WorkspaceSubscription.workspace_id == workspace_id)
        .with_for_update()
    )
    if subscription is not None and subscription.recurring_allowed:
        subscription.recurring_allowed = False
        subscription.recurring_authority_version += 1
    request = AccountClosureRequest(
        workspace_id=workspace.id,
        requested_by_user_id=user_id,
        request_key=request_key or f"account-close:{uuid4().hex}",
        state="scheduled",
        policy_version=ACCOUNT_CLOSE_POLICY_VERSION,
        requested_at=now_utc,
        finalize_at=now_utc + timedelta(days=ACCOUNT_CLOSE_COOLING_DAYS),
        metadata_json={"renewal_disabled": True, "cooling_days": ACCOUNT_CLOSE_COOLING_DAYS},
    )
    db.add(request)
    await db.flush()
    await enqueue_account_close_notice(db, request, phase="scheduled")
    return close_view(request, now=now_utc)


async def cancel_account_close(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID,
    now: datetime,
) -> AccountCloseView:
    request = await db.scalar(
        select(AccountClosureRequest)
        .where(
            AccountClosureRequest.workspace_id == workspace_id,
            AccountClosureRequest.requested_by_user_id == user_id,
            AccountClosureRequest.state.in_(("scheduled", "blocked")),
        )
        .order_by(AccountClosureRequest.requested_at.desc())
        .with_for_update()
    )
    if request is None:
        raise ProblemDetail(
            status=404,
            code="account_close_not_scheduled",
            title=t("Закрытие аккаунта не запланировано", "Account closure is not scheduled"),
        )
    now_utc = _utc(now)
    if now_utc >= _utc(request.finalize_at):
        raise ProblemDetail(
            status=409,
            code="account_close_cooling_expired",
            title=t("Период отмены уже завершен", "Cancellation window has already ended"),
        )
    request.state = "canceled"
    request.canceled_at = now_utc
    await db.flush()
    await enqueue_account_close_notice(db, request, phase="canceled")
    return close_view(request, now=now_utc)


async def finalize_account_close(
    db: AsyncSession,
    *,
    request_id: UUID,
    now: datetime,
) -> AccountCloseView:
    """Revoke access and paid entitlements after the cooling window.

    Meeting deletion fan-out is deliberately an explicit next stage owned by
    the deletion reconciler; this function never claims those external rows
    are erased.  It only applies the immediate account-access boundary.
    """

    now_utc = _utc(now)
    view, _ = await begin_account_close_finalization(db, request_id=request_id, now=now_utc)
    if view.state in {"canceled", "completed"}:
        return view
    request = await db.get(AccountClosureRequest, request_id)
    assert request is not None
    await lock_storage_workspace(db, request.workspace_id)
    subscription = await db.scalar(
        select(WorkspaceSubscription)
        .where(WorkspaceSubscription.workspace_id == request.workspace_id)
        .with_for_update()
    )
    if subscription is not None:
        subscription.state = "free"
        subscription.plan_code = "free"
        subscription.cycle = "none"
        subscription.capacity_bytes = 250_000_000
        subscription.paid_through = None
        subscription.trial_ends_at = None
        subscription.recurring_allowed = False
        subscription.recurring_authority_version += 1
    identity = await db.get(UserIdentity, request.requested_by_user_id, with_for_update=True)
    if identity is not None:
        identity.status = "closed"
    sessions = (
        await db.scalars(
            select(AuthSession).where(AuthSession.user_id == request.requested_by_user_id)
        )
    ).all()
    for session in sessions:
        session.status = "revoked"
    await revoke_user_connections(db, request.requested_by_user_id, "account_closure")
    devices = (
        await db.scalars(
            select(RegisteredDevice).where(RegisteredDevice.user_id == request.requested_by_user_id)
        )
    ).all()
    for device in devices:
        device.status = "revoked"
        device.registration_state = "revoked"
    await db.execute(
        WorkspaceMembership.__table__.update()
        .where(
            WorkspaceMembership.user_id == request.requested_by_user_id,
        )
        .values(status="inactive")
    )
    activation_purged_count = await delete_account_activation_decisions(
        db, account_id=request.requested_by_user_id,
    )
    acquisition_purged_count = await delete_account_acquisition_attribute(
        db,
        account_id=request.requested_by_user_id,
    )
    request.state = "completed"
    request.finalized_at = now_utc
    request.metadata_json = {
        **(request.metadata_json or {}),
        "access_revoked_at": now_utc.isoformat(),
        "activation_decisions_purged_at": now_utc.isoformat(),
        "activation_decisions_purged_count": activation_purged_count,
        "acquisition_attributes_purged_at": now_utc.isoformat(),
        "acquisition_attributes_purged_count": acquisition_purged_count,
        "meeting_deletion_boundary": "delegated_to_deletion_reconciler",
    }
    await db.flush()
    return close_view(request, now=now_utc)


async def list_due_account_closures(
    db: AsyncSession,
    *,
    now: datetime,
    limit: int = 100,
) -> tuple[UUID, ...]:
    """Return due request IDs for a maintenance/Temporal finalizer."""

    rows = await db.scalars(
        select(AccountClosureRequest.id)
        .where(
            AccountClosureRequest.state.in_(("scheduled", "finalizing", "blocked")),
            AccountClosureRequest.finalize_at <= _utc(now),
        )
        .order_by(AccountClosureRequest.finalize_at, AccountClosureRequest.id)
        .limit(max(1, min(limit, 500)))
    )
    return tuple(rows)
