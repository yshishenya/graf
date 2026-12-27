"""Viral summary sharing: email teasers, calendar roster helpers, inbox claim, referral & dedup."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import bindparam, func, or_, select, text
from sqlalchemy.dialects.postgresql import ARRAY, TEXT
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.billing.referrals import (
    REFERRAL_TOKEN_MAX_AGE_DAYS,
    create_referral_token,
    referral_token_hash,
)
from twobrain_rec_server.cabinet.access import (
    ACTIVE_CALENDAR_CONTEXT_STATES,
    invitation_address_hashes,
    normalize_invitation_address,
)
from twobrain_rec_server.db.models import (
    CalendarEventSnapshot,
    ConferenceLinkCandidate,
    ExternalIdentity,
    Meeting,
    MeetingShareGrant,
    MeetingShareInvitation,
    RecordingCalendarContextLink,
    ReferralLink,
    SummaryDeliveryBatch,
    SummaryRecipientDelivery,
    UserIdentity,
    Workspace,
    WorkspaceMembership,
)
from twobrain_rec_server.db.tenant_context import (
    ReferralLandingLookupContext,
    SharedWithMeLookupContext,
    apply_tenant_context,
)
from twobrain_rec_server.domain.languages import current_ui_lang
from twobrain_rec_server.domain.statuses import DeletionState
from twobrain_rec_server.i18n import t


def _is_pg(db: AsyncSession) -> bool:
    try:
        return db.get_bind().dialect.name == "postgresql"
    except Exception:
        return False


async def _restore_tenant_context(db: AsyncSession, previous: dict[str, str] | None) -> None:
    if previous is None:
        return
    db.info["tenant_context"] = previous
    if _is_pg(db) and previous:
        await db.execute(
            select(*(func.set_config(name, value, True) for name, value in previous.items()))
        )


AUTO_SHARE_MODES = frozenset({"manual", "colleagues_only", "all_attendees"})
MAX_AUTO_ATTENDEES = 15

FREE_EMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yandex.ru",
        "yandex.com",
        "ya.ru",
        "mail.ru",
        "bk.ru",
        "list.ru",
        "inbox.ru",
        "internet.ru",
        "icloud.com",
        "me.com",
        "mac.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "yahoo.com",
        "proton.me",
        "protonmail.com",
        "rambler.ru",
        "vk.com",
    }
)

_BOT_ADDRESS_PATTERNS = (
    re.compile(r"^noreply@", re.IGNORECASE),
    re.compile(r"^no-reply@", re.IGNORECASE),
    re.compile(r"@fireflies\.ai$", re.IGNORECASE),
    re.compile(r"@otter\.ai$", re.IGNORECASE),
    re.compile(r"@read\.ai$", re.IGNORECASE),
    re.compile(r"^fred@fireflies\.ai$", re.IGNORECASE),
)


def is_corporate_domain(domain: str | None) -> bool:
    if not domain:
        return False
    normalized = domain.strip().lower()
    return bool(normalized) and normalized not in FREE_EMAIL_DOMAINS


def _email_domain(email: str | None) -> str:
    if not email or "@" not in email:
        return ""
    return email.rsplit("@", 1)[1].strip().lower()


def is_bot_or_system_email(email: str) -> bool:
    return any(pattern.search(email) for pattern in _BOT_ADDRESS_PATTERNS)


def format_duration_ru(seconds: int | None, *, locale: str | None = None) -> str:
    total = max(0, int(seconds or 0))
    minutes = max(1, round(total / 60)) if total > 0 else 0
    is_en = (locale or "").lower().startswith("en") if locale is not None else current_ui_lang() == "en"
    if minutes >= 60:
        hours, rem = divmod(minutes, 60)
        if is_en:
            return f"{hours} h {rem} min" if rem else f"{hours} h"
        return f"{hours} ч {rem} мин" if rem else f"{hours} ч"
    return f"{minutes} min" if is_en else f"{minutes} мин"


def extract_summary_teaser(projection: dict | None) -> dict[str, object]:
    """Extract a short 2-3 sentence teaser and item counts from a published summary projection."""
    if not isinstance(projection, dict):
        return {
            "teaser_text": "",
            "decisions_count": 0,
            "actions_count": 0,
            "duration_label": None,
        }
    protocol = projection.get("protocol") if isinstance(projection.get("protocol"), dict) else None
    teaser_parts: list[str] = []
    decisions_count = 0
    actions_count = 0

    if protocol:
        for row in protocol.get("executive_summary") or []:
            text_val = (
                row.get("text")
                if isinstance(row, dict)
                else (row if isinstance(row, str) else "")
            )
            if isinstance(text_val, str) and text_val.strip():
                teaser_parts.append(text_val.strip())
            if len(" ".join(teaser_parts)) >= 240:
                break
        decisions_count = len(protocol.get("decisions") or [])
        actions_count = len(protocol.get("action_items") or [])

    if not teaser_parts:
        for section in projection.get("summary_sections") or []:
            if not isinstance(section, dict):
                continue
            cat = str(section.get("category") or "")
            if cat == "decisions":
                decisions_count += len(section.get("items") or []) or (
                    1 if section.get("text") else 0
                )
            elif cat == "action_items":
                actions_count += len(section.get("items") or []) or (
                    1 if section.get("text") else 0
                )
            if (
                not teaser_parts
                and isinstance(section.get("text"), str)
                and section["text"].strip()
            ):
                teaser_parts.append(section["text"].strip())

    raw_teaser = " ".join(teaser_parts).strip()
    if len(raw_teaser) > 260:
        raw_teaser = raw_teaser[:257].rsplit(" ", 1)[0].rstrip(".,;:") + "…"
    duration_seconds = projection.get("duration_seconds")
    duration_label = format_duration_ru(duration_seconds) if duration_seconds else None
    return {
        "teaser_text": raw_teaser,
        "decisions_count": decisions_count,
        "actions_count": actions_count,
        "duration_label": duration_label,
    }


def filter_calendar_roster_for_sharing(
    participants: list[dict],
    *,
    owner_emails: set[str],
    mode: str = "all_attendees",
    workspace_member_emails: set[str] | None = None,
) -> list[dict]:
    """Filter calendar participants for 1-click send or auto-send across all calendar providers."""
    normalized_owner_emails = {e.strip().lower() for e in owner_emails if e}
    owner_domains = {
        _email_domain(e) for e in normalized_owner_emails if is_corporate_domain(_email_domain(e))
    }
    member_emails = {e.strip().lower() for e in (workspace_member_emails or set()) if e}

    seen: set[str] = set()
    candidates: list[dict] = []
    for person in participants:
        kind = str(person.get("participant_kind") or "").lower()
        if kind in {"resource", "room", "group"}:
            continue
        response_status = str(person.get("response_status") or "unknown").lower()
        if response_status == "declined":
            continue
        raw_email = person.get("email")
        if not isinstance(raw_email, str) or not raw_email.strip():
            continue
        try:
            email = normalize_invitation_address(raw_email)
        except Exception:
            continue
        if email in normalized_owner_emails or email in seen or is_bot_or_system_email(email):
            continue
        seen.add(email)

        domain = _email_domain(email)
        is_colleague = email in member_emails or (
            is_corporate_domain(domain) and domain in owner_domains
        )
        is_external = not is_colleague
        if mode == "colleagues_only" and is_external:
            continue
        candidates.append(
            {
                "email": email,
                "display_name": (person.get("display_name") or "").strip() or email,
                "is_external": is_external,
                "response_status": response_status,
                "participant_kind": kind,
            }
        )
    return candidates


def evaluate_viral_autosend_guards(
    *,
    event: CalendarEventSnapshot | None,
    participants_count: int,
    duration_seconds: int | None,
    teaser_text: str,
    raw_participants: list[dict] | None = None,
) -> tuple[bool, str | None]:
    """Stop signals that downgrade auto-send to manual 1-click mode for a specific meeting."""
    if event is None:
        return False, "calendar_unavailable"
    if event.source_deleted_at is not None or event.source_status == "cancelled":
        return False, "calendar_unavailable"
    if (event.privacy_class or "").lower() in {"private", "confidential"}:
        return False, "calendar_private"
    extras = event.provider_extras_json or {}
    if extras.get("guestsCanSeeOtherGuests") is False:
        return False, "calendar_guests_hidden"
    if raw_participants is not None:
        human_count = 0
        for person in raw_participants:
            kind = str(person.get("participant_kind") or "").lower()
            if kind == "group":
                return False, "calendar_group_attendee"
            if kind in {"resource", "room"}:
                continue
            human_count += 1
        if max(participants_count, human_count) > MAX_AUTO_ATTENDEES:
            return False, "too_many_attendees"
    elif participants_count > MAX_AUTO_ATTENDEES:
        return False, "too_many_attendees"
    if duration_seconds is not None and duration_seconds < 120:
        return False, "summary_too_short"
    if not teaser_text.strip():
        return False, "summary_too_short"
    return True, None


def _normalize_instance_marker(
    *,
    recurrence_instance_id: str | None,
    original_start: datetime | None,
    starts_at: datetime | None,
) -> str:
    if original_start is not None:
        ts = (
            original_start.astimezone(UTC)
            if original_start.tzinfo
            else original_start.replace(tzinfo=UTC)
        )
        return ts.strftime("%Y%m%dT%H%M%SZ")
    if recurrence_instance_id:
        raw = recurrence_instance_id.strip()
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return parsed.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
        except ValueError:
            return raw.lower()
    if starts_at is not None:
        ts = starts_at.astimezone(UTC) if starts_at.tzinfo else starts_at.replace(tzinfo=UTC)
        return ts.strftime("%Y%m%d")
    return ""


def compute_meeting_dedup_key(
    *,
    event: CalendarEventSnapshot | None,
    conference_url_hashes: list[str] | tuple[str, ...],
    started_at: datetime | None,
) -> str | None:
    """Stable cross-workspace key to detect multiple GRAF users recording the same call."""
    if event is not None and event.ical_uid:
        instance = _normalize_instance_marker(
            recurrence_instance_id=event.recurrence_instance_id,
            original_start=event.original_start,
            starts_at=event.starts_at,
        )
        digest = sha256(f"{event.ical_uid.strip().lower()}:{instance}".encode()).hexdigest()[:32]
        return f"ical:{digest}"
    anchor = (event.starts_at if event is not None and event.starts_at else started_at)
    if conference_url_hashes and anchor is not None:
        ts = anchor.astimezone(UTC) if anchor.tzinfo else anchor.replace(tzinfo=UTC)
        # Round to nearest 30-min anchor so 09:59:50 and 10:00:10 land in the same bucket!
        bucket = int((ts.timestamp() + 900) // 1800)
        top_hash = sorted(conference_url_hashes)[0]
        digest = sha256(f"{top_hash}:{bucket}".encode()).hexdigest()[:32]
        return f"conf:{digest}"
    return None


def intervals_overlap_ratio(
    start_a: datetime | None,
    end_a: datetime | None,
    start_b: datetime | None,
    end_b: datetime | None,
) -> float:
    """Return overlap / min(dur_a, dur_b) when start times are within 25 minutes."""
    if not (start_a and end_a and start_b and end_b):
        return 0.0
    sa = start_a.astimezone(UTC) if start_a.tzinfo else start_a.replace(tzinfo=UTC)
    ea = end_a.astimezone(UTC) if end_a.tzinfo else end_a.replace(tzinfo=UTC)
    sb = start_b.astimezone(UTC) if start_b.tzinfo else start_b.replace(tzinfo=UTC)
    eb = end_b.astimezone(UTC) if end_b.tzinfo else end_b.replace(tzinfo=UTC)
    if ea <= sa or eb <= sb:
        return 0.0
    if abs((sa - sb).total_seconds()) > 25 * 60:
        return 0.0
    overlap = (min(ea, eb) - max(sa, sb)).total_seconds()
    if overlap <= 0:
        return 0.0
    min_dur = min((ea - sa).total_seconds(), (eb - sb).total_seconds())
    return overlap / min_dur if min_dur > 0 else 0.0


async def resolve_active_referral_token(
    db: AsyncSession,
    *,
    settings: object,
    inviter_user_id: UUID,
    workspace_id: UUID,
    ensure_active: bool = False,
    now: datetime | None = None,
) -> str | None:
    """Compute deterministic referral token and verify (or auto-issue on write) ReferralLink."""
    if not getattr(settings, "billing_checkout_enabled", False):
        return None
    secret_path = getattr(settings, "billing_referral_secret_file", None)
    try:
        secret = (
            secret_path.read_text(encoding="utf-8").strip()
            if secret_path is not None and secret_path.is_file()
            else ""
        )
    except OSError:
        secret = ""
    if not secret:
        return None

    token = create_referral_token(
        user_id=inviter_user_id,
        workspace_id=workspace_id,
        secret=secret,
    )
    token_hash = referral_token_hash(token)
    now = now or datetime.now(UTC)

    if ensure_active:
        workspace = await db.scalar(select(Workspace).where(Workspace.id == workspace_id))
        if (
            workspace is not None
            and workspace.kind == "personal"
            and workspace.owner_user_id == inviter_user_id
        ):
            link_record = await db.scalar(
                select(ReferralLink).where(
                    ReferralLink.token_hash == token_hash,
                    ReferralLink.workspace_id == workspace_id,
                    ReferralLink.inviter_user_id == inviter_user_id,
                )
            )
            expires_at = now + timedelta(days=REFERRAL_TOKEN_MAX_AGE_DAYS)
            if link_record is None:
                values = {
                    "id": uuid4(),
                    "workspace_id": workspace_id,
                    "inviter_user_id": inviter_user_id,
                    "token_hash": token_hash,
                    "campaign_version": "referral-v1",
                    "expires_at": expires_at,
                    "state": "active",
                }
                if _is_pg(db):
                    await db.execute(
                        pg_insert(ReferralLink)
                        .values(**values)
                        .on_conflict_do_nothing(index_elements=[ReferralLink.token_hash])
                    )
                else:
                    db.add(ReferralLink(**values))
                await db.flush()
                return token
            if link_record.state == "active" and (
                link_record.expires_at is None or link_record.expires_at > now
            ):
                return token
            link_record.state = "active"
            link_record.expires_at = expires_at
            await db.flush()
            return token

    previous_ctx = dict(db.info["tenant_context"]) if "tenant_context" in db.info else None
    try:
        if _is_pg(db):
            await apply_tenant_context(db, ReferralLandingLookupContext(token_hash=token_hash))
        active_id = await db.scalar(
            select(ReferralLink.id).where(
                ReferralLink.token_hash == token_hash,
                ReferralLink.state == "active",
                or_(ReferralLink.expires_at.is_(None), ReferralLink.expires_at > now),
            )
        )
        return token if active_id is not None else None
    finally:
        await _restore_tenant_context(db, previous_ctx)


async def resolve_verified_user_by_email(db: AsyncSession, email: str | None) -> UUID | None:
    """Resolve an active verified GRAF user ID across organizations without leaking PII."""
    if not email or not email.strip():
        return None
    normalized = email.strip().lower()
    if _is_pg(db):
        user_id = await db.scalar(
            text("SELECT rec_resolve_verified_user_by_email(:email)"),
            {"email": normalized},
        )
        return UUID(str(user_id)) if user_id is not None else None
    return await db.scalar(
        select(UserIdentity.id)
        .join(ExternalIdentity, ExternalIdentity.user_id == UserIdentity.id)
        .where(
            func.lower(func.trim(ExternalIdentity.email)) == normalized,
            ExternalIdentity.is_active.is_(True),
            ExternalIdentity.is_verified.is_(True),
            UserIdentity.status == "active",
            UserIdentity.merged_into_user_id.is_(None),
        )
        .limit(1)
    )


async def resolve_workspace_verified_emails(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    owner_user_id: UUID,
) -> tuple[set[str], set[str]]:
    """Return (owner_emails, workspace_member_emails) safely in both request and worker contexts."""
    if _is_pg(db):
        rows = (
            await db.execute(
                text("SELECT email, is_owner FROM rec_workspace_verified_emails(:ws, :owner)"),
                {"ws": workspace_id, "owner": owner_user_id},
            )
        ).all()
        owner_emails = {str(r[0]).strip().lower() for r in rows if r[0] and r[1]}
        member_emails = {str(r[0]).strip().lower() for r in rows if r[0]}
        return owner_emails, member_emails

    owner_emails = {
        em.strip().lower()
        for em in await db.scalars(
            select(ExternalIdentity.email).where(
                ExternalIdentity.user_id == owner_user_id,
                ExternalIdentity.is_active.is_(True),
                ExternalIdentity.is_verified.is_(True),
                ExternalIdentity.email.is_not(None),
            )
        )
        if em
    }
    member_emails = {
        em.strip().lower()
        for em in await db.scalars(
            select(ExternalIdentity.email)
            .join(WorkspaceMembership, WorkspaceMembership.user_id == ExternalIdentity.user_id)
            .where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.status == "active",
                ExternalIdentity.is_active.is_(True),
                ExternalIdentity.is_verified.is_(True),
                ExternalIdentity.email.is_not(None),
            )
        )
        if em
    }
    return owner_emails, member_emails


async def resolve_user_display_names(
    db: AsyncSession,
    user_ids: list[UUID] | set[UUID] | tuple[UUID, ...],
) -> dict[UUID, str]:
    """Batch-resolve user display names across organizations without N+1 or RLS emptiness."""
    unique_ids = list({uid for uid in user_ids if uid is not None})
    if not unique_ids:
        return {}
    if _is_pg(db):
        stmt = text(
            "SELECT user_id, display_name FROM rec_resolve_user_display_names(:ids)"
        ).bindparams(bindparam("ids", type_=ARRAY(PG_UUID(as_uuid=True))))
        rows = (await db.execute(stmt, {"ids": unique_ids})).all()
        return {
            (r[0] if isinstance(r[0], UUID) else UUID(str(r[0]))): str(r[1])
            for r in rows
            if r[0] and r[1]
        }
    rows = (
        await db.execute(
            select(UserIdentity.id, UserIdentity.display_name).where(
                UserIdentity.id.in_(unique_ids),
                UserIdentity.status == "active",
                UserIdentity.display_name.is_not(None),
            )
        )
    ).all()
    return {r[0]: str(r[1]).strip() for r in rows if r[1] and str(r[1]).strip()}


async def count_pending_invitations_for_address(
    db: AsyncSession,
    *,
    normalized_email: str,
    now: datetime | None = None,
) -> int:
    now = now or datetime.now(UTC)
    try:
        clean = normalize_invitation_address(normalized_email)
    except Exception:
        return 0
    hashes = list(invitation_address_hashes(clean))
    if not hashes:
        return 0
    if _is_pg(db):
        stmt = text(
            "SELECT rec_count_pending_invitations_by_hashes(:hashes, :now)"
        ).bindparams(bindparam("hashes", type_=ARRAY(TEXT())))
        count = await db.scalar(stmt, {"hashes": hashes, "now": now})
        return int(count or 0)
    count = await db.scalar(
        select(func.count(MeetingShareInvitation.id)).where(
            MeetingShareInvitation.normalized_address_hash.in_(hashes),
            MeetingShareInvitation.status.in_(("pending", "sending", "sent")),
            or_(
                MeetingShareInvitation.read_expires_at > now,
                MeetingShareInvitation.expires_at > now,
            ),
        )
    )
    return int(count or 0)


async def claim_pending_invitations_for_user(
    db: AsyncSession,
    *,
    user_id: UUID,
    verified_email: str,
    now: datetime | None = None,
) -> int:
    """Promote all pending email invitations for a verified address into active 'Shared with me' grants."""
    now = now or datetime.now(UTC)
    try:
        normalized = normalize_invitation_address(verified_email)
    except Exception:
        return 0
    hashes = list(invitation_address_hashes(normalized))
    if not hashes:
        return 0

    if _is_pg(db):
        stmt = text(
            "SELECT rec_claim_pending_invitations_for_user(:user_id, :hashes, :now)"
        ).bindparams(bindparam("hashes", type_=ARRAY(TEXT())))
        claimed = await db.scalar(stmt, {"user_id": user_id, "hashes": hashes, "now": now})
        return int(claimed or 0)

    invitations = list(
        await db.scalars(
            select(MeetingShareInvitation).where(
                MeetingShareInvitation.normalized_address_hash.in_(hashes),
                MeetingShareInvitation.status.in_(("pending", "sending", "sent")),
                or_(
                    MeetingShareInvitation.read_expires_at > now,
                    MeetingShareInvitation.expires_at > now,
                ),
            )
        )
    )
    claimed = 0
    for inv in invitations:
        grant_meta = {
            "source": "accepted_external_invitation",
            "recipient_address_hash": inv.normalized_address_hash,
        }
        if inv.invited_by_user_id != user_id:
            existing_grant = await db.scalar(
                select(MeetingShareGrant).where(
                    MeetingShareGrant.workspace_id == inv.workspace_id,
                    MeetingShareGrant.meeting_id == inv.meeting_id,
                    MeetingShareGrant.audience_type == "user",
                    MeetingShareGrant.audience_id == user_id,
                    MeetingShareGrant.status == "active",
                )
            )
            if existing_grant is None:
                db.add(
                    MeetingShareGrant(
                        id=uuid4(),
                        workspace_id=inv.workspace_id,
                        meeting_id=inv.meeting_id,
                        grant_type="user",
                        grantee_user_id=user_id,
                        audience_type="user",
                        audience_id=user_id,
                        content_scope=inv.content_scope,
                        published_summary_id=inv.published_summary_id,
                        can_comment=inv.can_comment,
                        can_edit=inv.can_edit,
                        can_download=inv.can_download,
                        can_export=inv.can_export,
                        created_by_user_id=inv.invited_by_user_id,
                        expires_at=inv.read_expires_at or inv.expires_at,
                        status="active",
                        metadata_json=grant_meta,
                    )
                )
            else:
                existing_grant.hidden_by_recipient_at = None
                existing_grant.metadata_json = grant_meta
                new_exp = inv.read_expires_at or inv.expires_at
                if existing_grant.expires_at is not None and new_exp is not None:
                    existing_grant.expires_at = max(existing_grant.expires_at, new_exp)
                if inv.published_summary_id is not None:
                    existing_grant.published_summary_id = inv.published_summary_id
        inv.status = "accepted"
        inv.resolved_user_id = user_id
        inv.accepted_at = now
        claimed += 1
    if claimed:
        await db.flush()
    return claimed


async def hide_shared_grant_for_recipient(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    grant_id: UUID,
    user_id: UUID,
    now: datetime | None = None,
) -> bool:
    """Hide a 'Shared with me' grant via narrow SECURITY DEFINER function without FOR UPDATE RLS."""
    now = now or datetime.now(UTC)
    if _is_pg(db):
        updated = await db.scalar(
            text(
                "SELECT public.rec_hide_shared_grant_for_recipient(:ws, :gid, :uid, :now)"
            ),
            {"ws": workspace_id, "gid": grant_id, "uid": user_id, "now": now},
        )
        return bool(updated)
    grant = await db.scalar(
        select(MeetingShareGrant).where(
            MeetingShareGrant.id == grant_id,
            MeetingShareGrant.workspace_id == workspace_id,
            MeetingShareGrant.grantee_user_id == user_id,
            MeetingShareGrant.audience_type == "user",
            MeetingShareGrant.status == "active",
            or_(MeetingShareGrant.expires_at.is_(None), MeetingShareGrant.expires_at > now),
        )
    )
    if grant is None:
        return False
    grant.hidden_by_recipient_at = grant.hidden_by_recipient_at or now
    await db.flush()
    return True


async def coordinate_autosend_dedup(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    batch_id: UUID,
) -> bool:
    """Elect primary auto-sender across parallel GRAF recordings of the same call."""
    if _is_pg(db):
        superseded = await db.scalar(
            text("SELECT rec_coordinate_autosend_dedup(:ws, :batch)"),
            {"ws": workspace_id, "batch": batch_id},
        )
        if superseded:
            await db.commit()
        return bool(superseded)

    batch = await db.get(SummaryDeliveryBatch, batch_id)
    if (
        batch is None
        or not batch.automatic
        or not batch.dedup_key
        or batch.state in ("cancelled", "requires_review", "completed")
    ):
        return False
    peers = list(
        await db.scalars(
            select(SummaryDeliveryBatch).where(
                SummaryDeliveryBatch.dedup_key == batch.dedup_key,
                SummaryDeliveryBatch.automatic.is_(True),
                SummaryDeliveryBatch.id != batch.id,
                SummaryDeliveryBatch.state.in_(("pending", "sending", "completed")),
                SummaryDeliveryBatch.suppressed_by_batch_id.is_(None),
            )
        )
    )
    if not peers:
        return False

    own_meeting = await db.get(Meeting, batch.meeting_id)
    own_dur = own_meeting.duration_seconds if own_meeting else 0
    own_org = bool((batch.auto_authority_json or {}).get("is_organizer"))
    own_rank = (0 if own_org else 1, -int(own_dur or 0), batch.created_at, str(batch.id))

    winner = None
    for peer in peers:
        if peer.state in ("sending", "completed"):
            winner = peer
            break
        peer_meeting = await db.get(Meeting, peer.meeting_id)
        peer_dur = peer_meeting.duration_seconds if peer_meeting else 0
        peer_org = bool((peer.auto_authority_json or {}).get("is_organizer"))
        peer_rank = (0 if peer_org else 1, -int(peer_dur or 0), peer.created_at, str(peer.id))
        if peer_rank < own_rank:
            winner = peer
            break
    if winner is None:
        return False

    names = await resolve_user_display_names(db, [winner.owner_user_id])
    winner_name = names.get(winner.owner_user_id) or t("коллега", "a colleague")
    batch.state = "cancelled"
    batch.failure_code = "deduplicated_by_colleague"
    batch.cancelled_at = datetime.now(UTC)
    batch.suppressed_by_batch_id = winner.id
    batch.suppressed_by_sender_name = winner_name[:160]
    pending_rows = list(
        await db.scalars(
            select(SummaryRecipientDelivery).where(
                SummaryRecipientDelivery.batch_id == batch.id,
                SummaryRecipientDelivery.workspace_id == workspace_id,
                SummaryRecipientDelivery.state == "pending",
            )
        )
    )
    for row in pending_rows:
        row.state = "cancelled"
        row.failure_code = "deduplicated_by_colleague"
    await db.commit()
    return True


async def preload_viewer_own_meetings_for_parallel_match(
    db: AsyncSession,
    *,
    viewer_user_id: UUID,
    min_started_at: datetime,
    max_started_at: datetime,
) -> list[dict[str, object]]:
    """Batch-load a user's own meetings + calendar metadata in [min-2h, max+2h] to avoid N+1."""
    previous_ctx = dict(db.info["tenant_context"]) if "tenant_context" in db.info else None
    try:
        if _is_pg(db):
            await apply_tenant_context(db, SharedWithMeLookupContext(user_id=viewer_user_id))
        window_start = min_started_at - timedelta(hours=2)
        window_end = max_started_at + timedelta(hours=2)
        own_meetings = list(
            await db.scalars(
                select(Meeting).where(
                    Meeting.created_by_user_id == viewer_user_id,
                    Meeting.deleted_at.is_(None),
                    or_(
                        Meeting.deletion_state.is_(None),
                        Meeting.deletion_state == DeletionState.NONE.value,
                    ),
                    Meeting.started_at.is_not(None),
                    Meeting.started_at >= window_start,
                    Meeting.started_at <= window_end,
                )
            )
        )
        if not own_meetings:
            return []

        meeting_ids = [m.id for m in own_meetings]
        links_and_events = (
            await db.execute(
                select(RecordingCalendarContextLink.meeting_id, CalendarEventSnapshot)
                .join(
                    CalendarEventSnapshot,
                    CalendarEventSnapshot.id
                    == RecordingCalendarContextLink.calendar_event_snapshot_id,
                )
                .where(
                    RecordingCalendarContextLink.meeting_id.in_(meeting_ids),
                    RecordingCalendarContextLink.context_state.in_(ACTIVE_CALENDAR_CONTEXT_STATES),
                )
            )
        ).all()
        event_by_meeting: dict[UUID, CalendarEventSnapshot] = {}
        for mid, ev in links_and_events:
            event_by_meeting.setdefault(mid, ev)

        event_ids = [ev.id for ev in event_by_meeting.values()]
        conf_by_event: dict[UUID, set[str]] = {}
        if event_ids:
            for eid, url_hash in (
                await db.execute(
                    select(
                        ConferenceLinkCandidate.calendar_event_snapshot_id,
                        ConferenceLinkCandidate.url_hash,
                    ).where(ConferenceLinkCandidate.calendar_event_snapshot_id.in_(event_ids))
                )
            ).all():
                if url_hash:
                    conf_by_event.setdefault(eid, set()).add(url_hash)

        preloaded: list[dict[str, object]] = []
        for m in own_meetings:
            ev = event_by_meeting.get(m.id)
            m_end = m.ended_at or (
                m.started_at + timedelta(seconds=max(0, int(m.duration_seconds or 0)))
            )
            preloaded.append(
                {
                    "meeting_id": m.id,
                    "workspace_id": m.workspace_id,
                    "title": m.title or t("Моя запись", "My recording"),
                    "duration_seconds": int(m.duration_seconds or 0),
                    "started_at": m.started_at,
                    "ended_at": m_end,
                    "ical_uid": (ev.ical_uid or "").strip().lower() if ev else "",
                    "conf_hashes": conf_by_event.get(ev.id, set()) if ev else set(),
                }
            )
        return preloaded
    finally:
        await _restore_tenant_context(db, previous_ctx)


def match_parallel_meeting_from_preloaded(
    preloaded_candidates: list[dict[str, object]],
    *,
    source_meeting: Meeting,
    source_event: CalendarEventSnapshot | None = None,
    source_conference_hashes: set[str] | None = None,
) -> dict[str, object] | None:
    """Match a shared meeting against preloaded own recordings in memory (O(K), zero queries)."""
    if source_meeting.started_at is None or not preloaded_candidates:
        return None
    src_start = (
        source_meeting.started_at.astimezone(UTC)
        if source_meeting.started_at.tzinfo
        else source_meeting.started_at.replace(tzinfo=UTC)
    )
    source_end = source_meeting.ended_at or (
        src_start + timedelta(seconds=max(0, int(source_meeting.duration_seconds or 0)))
    )
    source_ical = (source_event.ical_uid or "").strip().lower() if source_event else ""
    source_conf = set(source_conference_hashes or set())

    for cand in preloaded_candidates:
        if cand["meeting_id"] == source_meeting.id:
            continue
        raw_cs = cand["started_at"]
        cand_start = raw_cs.astimezone(UTC) if raw_cs.tzinfo else raw_cs.replace(tzinfo=UTC)
        if abs((src_start - cand_start).total_seconds()) > 90 * 60:
            continue
        cand_end = cand["ended_at"]
        cand_ical = cand["ical_uid"]
        cand_conf = cand["conf_hashes"]

        if source_ical and cand_ical and cand_ical == source_ical:
            return {
                "meeting_id": str(cand["meeting_id"]),
                "workspace_id": str(cand["workspace_id"]),
                "title": cand["title"],
                "duration_seconds": cand["duration_seconds"],
                "match_reason": "ical_uid",
            }
        if (
            source_conf
            and cand_conf
            and (source_conf & cand_conf)
            and intervals_overlap_ratio(src_start, source_end, cand_start, cand_end) > 0
        ):
            return {
                "meeting_id": str(cand["meeting_id"]),
                "workspace_id": str(cand["workspace_id"]),
                "title": cand["title"],
                "duration_seconds": cand["duration_seconds"],
                "match_reason": "conference_link",
            }
        # Only fall back to time overlap if neither ical_uid nor conference URLs conflict!
        if source_ical and cand_ical and source_ical != cand_ical:
            continue
        if source_conf and cand_conf and not (source_conf & cand_conf):
            continue
        if intervals_overlap_ratio(src_start, source_end, cand_start, cand_end) >= 0.5:
            return {
                "meeting_id": str(cand["meeting_id"]),
                "workspace_id": str(cand["workspace_id"]),
                "title": cand["title"],
                "duration_seconds": cand["duration_seconds"],
                "match_reason": "time_overlap",
            }
    return None


async def find_parallel_user_meeting(
    db: AsyncSession,
    *,
    viewer_user_id: UUID,
    source_meeting: Meeting,
    source_event: CalendarEventSnapshot | None = None,
    source_conference_hashes: set[str] | None = None,
) -> dict[str, object] | None:
    """Detect if viewer_user_id recorded the same meeting in their own workspace without merging data."""
    if source_meeting.started_at is None:
        return None
    preloaded = await preload_viewer_own_meetings_for_parallel_match(
        db,
        viewer_user_id=viewer_user_id,
        min_started_at=source_meeting.started_at,
        max_started_at=source_meeting.started_at,
    )
    return match_parallel_meeting_from_preloaded(
        preloaded,
        source_meeting=source_meeting,
        source_event=source_event,
        source_conference_hashes=source_conference_hashes,
    )


async def find_shared_parallel_meetings_for_owner_meeting(
    db: AsyncSession,
    *,
    viewer_user_id: UUID,
    owner_meeting: Meeting,
) -> list[dict[str, object]]:
    """Reverse lookup: find colleagues' shared recordings of this same call for own meeting detail UI."""
    if owner_meeting.started_at is None:
        return []
    started_at = (
        owner_meeting.started_at.astimezone(UTC)
        if owner_meeting.started_at.tzinfo
        else owner_meeting.started_at.replace(tzinfo=UTC)
    )
    ended_at = owner_meeting.ended_at or (
        started_at + timedelta(seconds=max(60, int(owner_meeting.duration_seconds or 0)))
    )
    if ended_at.tzinfo is None:
        ended_at = ended_at.replace(tzinfo=UTC)

    own_event = await db.scalar(
        select(CalendarEventSnapshot)
        .join(
            RecordingCalendarContextLink,
            RecordingCalendarContextLink.calendar_event_snapshot_id == CalendarEventSnapshot.id,
        )
        .where(
            RecordingCalendarContextLink.workspace_id == owner_meeting.workspace_id,
            RecordingCalendarContextLink.meeting_id == owner_meeting.id,
            RecordingCalendarContextLink.context_state.in_(ACTIVE_CALENDAR_CONTEXT_STATES),
        )
        .limit(1)
    )
    ical_uid = (own_event.ical_uid or "").strip().lower() if own_event else ""
    conf_hashes: list[str] = []
    if own_event is not None:
        conf_hashes = [
            h
            for h in await db.scalars(
                select(ConferenceLinkCandidate.url_hash).where(
                    ConferenceLinkCandidate.calendar_event_snapshot_id == own_event.id,
                    ConferenceLinkCandidate.workspace_id == owner_meeting.workspace_id,
                )
            )
            if h
        ]

    if _is_pg(db):
        stmt = text(
            """
            SELECT
                grant_id,
                shared_workspace_id,
                shared_meeting_id,
                content_scope,
                duration_seconds,
                sender_name,
                match_reason
            FROM rec_find_shared_parallel_grants(
                :viewer_id,
                :meeting_id,
                :started_at,
                :ended_at,
                :ical_uid,
                :conf_hashes
            )
            """
        ).bindparams(bindparam("conf_hashes", type_=ARRAY(TEXT())))
        rows = (
            await db.execute(
                stmt,
                {
                    "viewer_id": viewer_user_id,
                    "meeting_id": owner_meeting.id,
                    "started_at": started_at,
                    "ended_at": ended_at,
                    "ical_uid": ical_uid or None,
                    "conf_hashes": conf_hashes,
                },
            )
        ).all()
        results: list[dict[str, object]] = []
        for r in rows:
            scope_label = (
                t("полная запись", "full recording")
                if r[3] == "full_meeting"
                else t("только итоги", "AI Notes only")
            )
            results.append(
                {
                    "grant_id": str(r[0]),
                    "workspace_id": str(r[1]),
                    "meeting_id": str(r[2]),
                    "href": f"/shared-meetings/{r[2]}?workspace_id={r[1]}",
                    "content_scope": str(r[3]),
                    "scope_label": scope_label,
                    "duration_seconds": int(r[4] or 0),
                    "duration_label": format_duration_ru(int(r[4] or 0)),
                    "sender_name": str(r[5] or t("Коллега", "Colleague")),
                    "match_reason": str(r[6]),
                }
            )
        return results
    return []
