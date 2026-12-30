import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.account_closure import ensure_account_membership_activation_allowed
from twobrain_rec_server.auth.audit import write_onboarding_audit_event
from twobrain_rec_server.auth.sessions import (
    DESKTOP_BILLING_HANDOFF_DEVICE_PREFIX,
    IssuedAuthSession,
    create_login_device,
    fingerprint_identity,
    is_billing_handoff_device,
    is_session_token_valid,
    issue_auth_session,
    resolve_session_device,
)
from twobrain_rec_server.db.models import (
    AuthSession,
    AuthSessionDeviceBinding,
    ExternalIdentity,
    Workspace,
    WorkspaceInvitation,
    WorkspaceJoinOffer,
    WorkspaceMembership,
)
from twobrain_rec_server.db.tenant_context import (
    TenantDatabaseContext,
    WorkspaceAuthContext,
    apply_tenant_context,
)
from twobrain_rec_server.domain.languages import current_ui_lang

PERSONAL_WORKSPACE_NAME = "Мое пространство"
PERSONAL_WORKSPACE_NAME_EN = "My workspace"
# Историческое написание сохранено для совместимости с уже созданными пространствами.
LEGACY_PERSONAL_WORKSPACE_NAMES = frozenset({"Мое пространство", "Моё пространство", "My workspace"})

@dataclass(frozen=True, slots=True)
class WorkspaceJoinOfferView:
    id: UUID
    workspace_name: str
    invited_role: str
    expires_at: datetime

    @property
    def invited_role_label(self) -> str:
        if current_ui_lang() == "en":
            return {"owner": "Owner", "admin": "Admin", "member": "Member"}.get(
                self.invited_role, "Member"
            )
        return {
            "owner": "Владелец",
            "admin": "Администратор",
            "member": "Участник",
        }.get(self.invited_role, "Участник")


@dataclass(frozen=True, slots=True)
class WorkspaceAccessView:
    id: UUID
    name: str
    kind: str
    role: str
    active: bool

    @property
    def role_label(self) -> str:
        if current_ui_lang() == "en":
            return {"owner": "Owner", "admin": "Admin", "member": "Member"}.get(
                self.role, "Member"
            )
        return {
            "owner": "Владелец",
            "admin": "Администратор",
            "member": "Участник",
        }.get(self.role, "Участник")


@dataclass(frozen=True, slots=True)
class ActivatedWorkspaceSession:
    workspace: WorkspaceAccessView
    issued_session: IssuedAuthSession


async def ensure_personal_workspace(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
) -> Workspace:
    """Create or reuse a user's private workspace without touching corporate access."""

    await ensure_account_membership_activation_allowed(db, user_id=user_id)
    workspace = await db.scalar(
        select(Workspace).where(
            Workspace.organization_id == organization_id,
            Workspace.owner_user_id == user_id,
            Workspace.kind == "personal",
        )
    )
    if workspace is None:
        try:
            async with db.begin_nested():
                candidate = Workspace(
                    organization_id=organization_id,
                    owner_user_id=user_id,
                    kind="personal",
                    slug=f"personal-{user_id.hex}",
                    name=(
                        PERSONAL_WORKSPACE_NAME_EN
                        if current_ui_lang() == "en"
                        else PERSONAL_WORKSPACE_NAME
                    ),
                )
                db.add(candidate)
                await db.flush()
            workspace = candidate
        except IntegrityError:
            workspace = await db.scalar(
                select(Workspace).where(
                    Workspace.organization_id == organization_id,
                    Workspace.owner_user_id == user_id,
                    Workspace.kind == "personal",
                )
            )
            if workspace is None:
                raise
    elif workspace.name not in LEGACY_PERSONAL_WORKSPACE_NAMES:
        workspace.name = PERSONAL_WORKSPACE_NAME

    membership = await db.get(
        WorkspaceMembership,
        {"workspace_id": workspace.id, "user_id": user_id},
    )
    if membership is None:
        try:
            async with db.begin_nested():
                db.add(
                    WorkspaceMembership(
                        workspace_id=workspace.id,
                        user_id=user_id,
                        role="owner",
                        status="active",
                    )
                )
                await db.flush()
        except IntegrityError:
            membership = await db.get(
                WorkspaceMembership,
                {"workspace_id": workspace.id, "user_id": user_id},
            )
            if membership is None:
                raise
            membership.status = "active"
            membership.role = "owner"
    elif membership.status != "active" or membership.role != "owner":
        membership.status = "active"
        membership.role = "owner"

    return workspace


async def create_or_reuse_join_offer(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID,
    invitation_id: UUID,
    workspace_name: str,
    invited_role: str,
    expires_at: datetime,
) -> WorkspaceJoinOffer:
    offer = await db.scalar(
        select(WorkspaceJoinOffer).where(
            WorkspaceJoinOffer.user_id == user_id,
            WorkspaceJoinOffer.invitation_id == invitation_id,
        )
    )
    if offer is None:
        offer = WorkspaceJoinOffer(
            workspace_id=workspace_id,
            user_id=user_id,
            invitation_id=invitation_id,
            workspace_name=workspace_name,
            invited_role=invited_role,
            status="offered",
            expires_at=expires_at,
        )
        db.add(offer)
        await db.flush()
    return offer


async def list_active_workspaces(
    db: AsyncSession,
    *,
    organization_id: UUID,
    current_workspace_id: UUID,
    internal_workspace_id: UUID,
    user_id: UUID,
) -> tuple[WorkspaceAccessView, ...]:
    """List only server-verified active spaces for the current user.

    `auth_bootstrap` is a bounded server context: it can read this user's
    memberships in the current organization, but it cannot create or change a
    cross-workspace membership.  The matching RLS policy is introduced with
    the active-space migration.
    """

    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=internal_workspace_id,
            organization_id=organization_id,
            user_id=user_id,
            context_kind="auth_bootstrap",
        ),
    )
    rows = (
        await db.execute(
            select(Workspace, WorkspaceMembership)
            .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
            .where(
                Workspace.organization_id == organization_id,
                Workspace.id != internal_workspace_id,
                WorkspaceMembership.user_id == user_id,
                WorkspaceMembership.status == "active",
                or_(
                    Workspace.kind == "corporate",
                    and_(
                        Workspace.kind == "personal",
                        Workspace.owner_user_id == user_id,
                        WorkspaceMembership.role == "owner",
                    ),
                ),
            )
            .order_by(Workspace.kind.desc(), Workspace.name, Workspace.id)
        )
    ).all()
    return tuple(
        WorkspaceAccessView(
            id=workspace.id,
            name=(
                PERSONAL_WORKSPACE_NAME_EN
                if current_ui_lang() == "en"
                else PERSONAL_WORKSPACE_NAME
            )
            if workspace.kind == "personal"
            else workspace.name,
            kind=workspace.kind,
            role=membership.role,
            active=workspace.id == current_workspace_id,
        )
        for workspace, membership in rows
    )


async def activate_workspace_session(
    db: AsyncSession,
    *,
    organization_id: UUID,
    current_workspace_id: UUID,
    internal_workspace_id: UUID,
    user_id: UUID,
    current_session_id: UUID,
    target_workspace_id: UUID,
) -> ActivatedWorkspaceSession:
    """Replace a browser session only after verifying its target membership.

    The prior session is invalidated before the tenant context changes.  A
    failed transaction rolls that change back, so a request cannot be left
    without both its old and replacement session.  Existing recordings and
    upload sessions retain their original workspace IDs.
    """

    if target_workspace_id == internal_workspace_id:
        raise ProblemDetail(
            status=404,
            code="workspace_activation_unavailable",
            title="Workspace activation unavailable",
        )

    current_session = await db.scalar(
        select(AuthSession).where(AuthSession.id == current_session_id).with_for_update()
    )
    if (
        current_session is None
        or current_session.user_id != user_id
        or current_session.workspace_id != current_workspace_id
        or not is_session_token_valid(current_session, datetime.now(UTC))
    ):
        raise ProblemDetail(
            status=401, code="auth_session_invalid", title="Auth session is invalid"
        )

    spaces = await list_active_workspaces(
        db,
        organization_id=organization_id,
        current_workspace_id=current_workspace_id,
        internal_workspace_id=internal_workspace_id,
        user_id=user_id,
    )
    target = next((space for space in spaces if space.id == target_workspace_id), None)
    if target is None:
        raise ProblemDetail(
            status=404,
            code="workspace_activation_unavailable",
            title="Workspace activation unavailable",
        )
    if target.id == current_workspace_id:
        issued = IssuedAuthSession(
            id=current_session.id,
            token="",
            token_hash=current_session.session_token_hash,
            expires_at=current_session.expires_at,
        )
        return ActivatedWorkspaceSession(workspace=target, issued_session=issued)

    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=organization_id,
            workspace_id=current_workspace_id,
            user_id=user_id,
            auth_session_id=current_session_id,
        ),
    )
    replacement_fingerprint = current_session.claims_fingerprint
    if current_session.provider in {"email", "yandex", "vk"}:
        identities = list(
            await db.scalars(
                select(ExternalIdentity).where(
                    ExternalIdentity.user_id == user_id,
                    ExternalIdentity.provider == current_session.provider,
                    ExternalIdentity.is_active.is_(True),
                )
            )
        )
        identity = next(
            (
                item
                for item in identities
                if current_session.claims_fingerprint is not None
                and (item.provider != "email" or item.is_verified)
                and hmac.compare_digest(
                    current_session.claims_fingerprint,
                    fingerprint_identity(
                        (item.email or item.provider_subject).strip().lower()
                        if item.provider == "email" else item.provider_subject,
                        item.provider,
                        current_workspace_id,
                    ),
                )
            ),
            None,
        )
        if identity is None:
            raise ProblemDetail(
                status=401,
                code="auth_session_invalid",
                title="Auth session is invalid",
            )
        replacement_fingerprint = fingerprint_identity(
            (identity.email or identity.provider_subject).strip().lower()
            if identity.provider == "email" else identity.provider_subject,
            identity.provider,
            target.id,
        )
    allowed, current_device = await resolve_session_device(db, current_session)
    if not allowed:
        raise ProblemDetail(status=403, code="device_untrusted", title="Session device is unavailable")
    metadata = ((current_device.platform, current_device.client_version)
                if current_device is not None else ("unknown", None))
    source_expiry = current_session.expires_at
    current_session.status = "replaced"
    await db.flush()
    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=organization_id,
            workspace_id=target.id,
            user_id=user_id,
        ),
    )
    device = await create_login_device(
        db,
        metadata=metadata,
        workspace_id=target.id,
        user_id=user_id,
        public_id_prefix=(
            DESKTOP_BILLING_HANDOFF_DEVICE_PREFIX
            if is_billing_handoff_device(current_device)
            else "login"
        ),
    )
    issued = await issue_auth_session(
        db,
        user_id=user_id,
        workspace_id=target.id,
        device_id=device.id,
        provider=current_session.provider,
        claims_fingerprint=replacement_fingerprint,
        issued_at=current_session.issued_at,
        expires_at=source_expiry,
    )
    db.add(
        AuthSessionDeviceBinding(
            auth_session_id=issued.id,
            registered_device_id=device.id,
            device_state="trusted",
            last_heartbeat_at=datetime.now(UTC),
        )
    )
    await db.flush()
    await write_onboarding_audit_event(
        db,
        workspace_id=target.id,
        user_id=user_id,
        event_type="workspace_session_activated",
        metadata={"workspace_kind": target.kind},
    )
    return ActivatedWorkspaceSession(workspace=target, issued_session=issued)


async def list_workspace_join_offers(
    db: AsyncSession,
    *,
    organization_id: UUID,
    current_workspace_id: UUID,
    internal_workspace_id: UUID | None,
    user_id: UUID,
) -> tuple[WorkspaceJoinOfferView, ...]:
    """Return only the current user's still-actionable offer labels."""
    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=organization_id,
            workspace_id=current_workspace_id,
            user_id=user_id,
        ),
    )
    query = (
        select(WorkspaceJoinOffer)
        .join(Workspace, Workspace.id == WorkspaceJoinOffer.workspace_id)
        .where(
            WorkspaceJoinOffer.user_id == user_id,
            WorkspaceJoinOffer.status == "offered",
            Workspace.organization_id == organization_id,
            Workspace.kind == "corporate",
        )
        .order_by(WorkspaceJoinOffer.workspace_name, WorkspaceJoinOffer.id)
    )
    if internal_workspace_id is not None:
        query = query.where(WorkspaceJoinOffer.workspace_id != internal_workspace_id)
    offers = list(await db.scalars(query))
    views: list[WorkspaceJoinOfferView] = []
    for offer in offers:
        if not join_offer_is_actionable(offer):
            offer.status = "expired"
            continue
        views.append(
            WorkspaceJoinOfferView(
                id=offer.id,
                workspace_name=offer.workspace_name,
                invited_role=offer.invited_role,
                expires_at=offer.expires_at,
            )
        )
    return tuple(views)


async def decide_workspace_join_offer(
    db: AsyncSession,
    *,
    organization_id: UUID,
    current_workspace_id: UUID,
    internal_workspace_id: UUID,
    user_id: UUID,
    offer_id: UUID,
    action: str,
) -> tuple[WorkspaceJoinOffer, bool]:
    """Accept or reject an offer without trusting any client tenancy input."""
    if action not in {"accept", "reject"}:
        raise ValueError("unsupported workspace join offer action")
    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=organization_id,
            workspace_id=current_workspace_id,
            user_id=user_id,
        ),
    )
    offer = await db.scalar(
        select(WorkspaceJoinOffer)
        .where(
            WorkspaceJoinOffer.id == offer_id,
            WorkspaceJoinOffer.user_id == user_id,
        )
        .with_for_update()
    )
    if offer is None:
        raise ProblemDetail(
            status=404, code="workspace_join_offer_not_found", title="Join offer not found"
        )
    if offer.workspace_id == internal_workspace_id:
        raise ProblemDetail(
            status=409, code="workspace_join_offer_unavailable", title="Join offer unavailable"
        )
    expected_status = "accepted" if action == "accept" else "rejected"
    if offer.status == expected_status:
        return offer, True
    if offer.status == "expired" or not join_offer_is_actionable(offer):
        offer.status = "expired"
        raise ProblemDetail(
            status=409, code="workspace_join_offer_unavailable", title="Join offer unavailable"
        )
    if offer.status != "offered":
        raise ProblemDetail(
            status=409, code="workspace_join_offer_unavailable", title="Join offer unavailable"
        )
    if action == "accept":
        await ensure_account_membership_activation_allowed(db, user_id=user_id)
    if action == "reject":
        offer.status = "rejected"
        await apply_tenant_context(
            db,
            WorkspaceAuthContext(
                workspace_id=offer.workspace_id,
                organization_id=organization_id,
                user_id=user_id,
                context_kind="auth_bootstrap",
            ),
        )
        await write_onboarding_audit_event(
            db,
            workspace_id=offer.workspace_id,
            user_id=user_id,
            event_type="workspace_join_offer_rejected",
            metadata={"offer_id": str(offer.id), "action": action, "status": offer.status},
        )
        return offer, False

    await apply_tenant_context(
        db,
        WorkspaceAuthContext(
            workspace_id=offer.workspace_id,
            organization_id=organization_id,
            user_id=user_id,
            context_kind="auth_bootstrap",
        ),
    )
    invitation = await db.scalar(
        select(WorkspaceInvitation)
        .where(WorkspaceInvitation.id == offer.invitation_id)
        .with_for_update()
    )
    if invitation is None or invitation.workspace_id != offer.workspace_id:
        await _mark_join_offer_unavailable(
            db,
            offer,
            organization_id=organization_id,
            current_workspace_id=current_workspace_id,
            user_id=user_id,
            status="revoked",
        )
    workspace = await db.get(Workspace, offer.workspace_id)
    if workspace is None or workspace.kind != "corporate":
        await _mark_join_offer_unavailable(
            db,
            offer,
            organization_id=organization_id,
            current_workspace_id=current_workspace_id,
            user_id=user_id,
            status="revoked",
        )
    if invitation.status != "pending":
        await _mark_join_offer_unavailable(
            db,
            offer,
            organization_id=organization_id,
            current_workspace_id=current_workspace_id,
            user_id=user_id,
            status="expired" if invitation.status == "expired" else "revoked",
        )
    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        invitation.status = "expired"
        await _mark_join_offer_unavailable(
            db,
            offer,
            organization_id=organization_id,
            current_workspace_id=current_workspace_id,
            user_id=user_id,
            status="expired",
        )
    membership = await db.get(
        WorkspaceMembership,
        {"workspace_id": offer.workspace_id, "user_id": user_id},
    )
    if membership is None:
        membership = WorkspaceMembership(
            workspace_id=offer.workspace_id,
            user_id=user_id,
            role=invitation.invited_role,
            status="active",
        )
        db.add(membership)
    elif membership.status != "active":
        membership.status = "active"
        membership.role = invitation.invited_role
    invitation.status = "completed"
    invitation.completed_by_user_id = user_id
    invitation.completed_membership_id = f"{offer.workspace_id}:{user_id}"
    invitation.completed_at = datetime.now(UTC)
    await write_onboarding_audit_event(
        db,
        workspace_id=offer.workspace_id,
        user_id=user_id,
        event_type="workspace_join_offer_accepted",
        metadata={"offer_id": str(offer.id), "invitation_id": str(invitation.id), "action": action},
    )
    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=organization_id,
            workspace_id=offer.workspace_id,
            user_id=user_id,
        ),
    )
    offer.status = "accepted"
    return offer, False


async def _mark_join_offer_unavailable(
    db: AsyncSession,
    offer: WorkspaceJoinOffer,
    *,
    organization_id: UUID,
    current_workspace_id: UUID,
    user_id: UUID,
    status: str,
) -> None:
    await apply_tenant_context(
        db,
        TenantDatabaseContext(
            organization_id=organization_id,
            workspace_id=current_workspace_id,
            user_id=user_id,
        ),
    )
    offer.status = status
    raise ProblemDetail(
        status=409, code="workspace_join_offer_unavailable", title="Join offer unavailable"
    )

def join_offer_is_actionable(offer: WorkspaceJoinOffer, *, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    expires_at = offer.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    return offer.status == "offered" and expires_at > now
