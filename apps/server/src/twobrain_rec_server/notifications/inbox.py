"""One card per domain object, updated in the domain owner's transaction."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.db.models import Meeting
from twobrain_rec_server.db.models.notifications import ServerNotification
from twobrain_rec_server.domain.languages import current_ui_locale, locale_to_lang

COPY: dict[str, tuple[str, str]] = {
    'transcript_ready': ('Расшифровка готова', 'Итоги еще не подготовлены.'),
    'result_ready': ('Итоги готовы', 'Можно прочитать и поделиться.'),
    'summary_failed': ('Не удалось собрать итоги', 'Расшифровка на месте — можно повторить.'),
    'processing_failed': ('Не удалось обработать запись', 'Проверьте запись и повторите обработку.'),
    'no_speech': ('Речь не распознана', 'Проверьте звук или загрузите другой файл.'),
    'mentioned': ('Упоминание в комментарии', 'Вас отметили в обсуждении встречи.'),
    'shared': ('Доступ к встрече', 'С вами поделились материалами.'),
}
COPY_RU = COPY
COPY_EN: dict[str, tuple[str, str]] = {
    'transcript_ready': ('Transcript ready', 'AI Notes are not generated yet.'),
    'result_ready': ('AI Notes ready', 'Ready to read and share.'),
    'summary_failed': ('Could not generate AI Notes', 'The transcript is saved — you can try again.'),
    'processing_failed': ('Could not process recording', 'Check the recording and try processing again.'),
    'no_speech': ('No speech detected', 'Check the audio or upload another file.'),
    'mentioned': ('Mentioned in a comment', 'You were mentioned in a meeting discussion.'),
    'shared': ('Meeting shared with you', 'Meeting materials were shared with you.'),
}
ACTION_LABELS_RU: dict[str, str] = {
    'transcript_ready': 'Открыть встречу',
    'result_ready': 'Открыть встречу',
    'summary_failed': 'Повторить итоги',
    'processing_failed': 'Повторить обработку',
    'no_speech': 'Проверить запись',
    'mentioned': 'Открыть комментарий',
    'shared': 'Открыть встречу',
}
ACTION_LABELS_EN: dict[str, str] = {
    'transcript_ready': 'Open meeting',
    'result_ready': 'Open meeting',
    'summary_failed': 'Retry AI Notes',
    'processing_failed': 'Retry processing',
    'no_speech': 'Review recording',
    'mentioned': 'Open comment',
    'shared': 'Open meeting',
}
CATEGORY_LABELS_RU: dict[str, str] = {
    'result': 'Обработка',
    'share': 'Общий доступ',
    'comment': 'Комментарии',
}
CATEGORY_LABELS_EN: dict[str, str] = {
    'result': 'Processing',
    'share': 'Sharing',
    'comment': 'Comments',
}
_RU_TITLE_TO_KIND: dict[str, str] = {title: kind for kind, (title, _body) in COPY_RU.items()}
_RU_BODY_TO_KIND: dict[str, str] = {body: kind for kind, (_title, body) in COPY_RU.items()}
ACTION_KINDS = frozenset({'summary_failed', 'processing_failed', 'no_speech'})


def _resolve_inbox_lang(locale: str | None) -> str:
    resolved = locale if isinstance(locale, str) and locale.strip() else current_ui_locale()
    return locale_to_lang(resolved)


def notification_inbox_copy(kind: str, *, locale: str | None = None) -> tuple[str, str]:
    table = COPY_EN if _resolve_inbox_lang(locale) == 'en' else COPY_RU
    if kind not in table:
        raise ValueError('unsupported notification event')
    return table[kind]


def notification_action_label(kind: str, *, locale: str | None = None) -> str:
    lang = _resolve_inbox_lang(locale)
    table = ACTION_LABELS_EN if lang == 'en' else ACTION_LABELS_RU
    return table.get(kind, 'Open meeting' if lang == 'en' else 'Открыть встречу')


def notification_category_label(family: str, *, locale: str | None = None) -> str:
    lang = _resolve_inbox_lang(locale)
    table = CATEGORY_LABELS_EN if lang == 'en' else CATEGORY_LABELS_RU
    return table.get(family, 'Notifications' if lang == 'en' else 'Уведомления')


def default_meeting_title(*, locale: str | None = None) -> str:
    return 'Meeting' if _resolve_inbox_lang(locale) == 'en' else 'Встреча'


def localize_notification_card(
    card: Mapping[str, Any],
    *,
    locale: str | None = None,
) -> dict[str, Any]:
    """Resolve localized title, body, action, and category labels for an inbox card."""
    lang = _resolve_inbox_lang(locale)
    result = dict(card)
    kind = result.get('kind')
    if not isinstance(kind, str) or kind not in COPY_RU:
        raw_title = result.get('title')
        raw_body = result.get('body')
        kind = (
            _RU_TITLE_TO_KIND.get(raw_title) if isinstance(raw_title, str) else None
        ) or (
            _RU_BODY_TO_KIND.get(raw_body) if isinstance(raw_body, str) else None
        )
    if isinstance(kind, str) and kind in COPY_RU:
        title, body = notification_inbox_copy(kind, locale=locale)
        result['title'] = title
        result['body'] = body
        result['action_label'] = notification_action_label(kind, locale=locale)
    family = result.get('family')
    if not isinstance(family, str) or family not in CATEGORY_LABELS_RU:
        if kind == 'shared':
            family = 'share'
        elif kind == 'mentioned':
            family = 'comment'
        elif isinstance(kind, str) and kind in COPY_RU:
            family = 'result'
    if isinstance(family, str):
        result['category_label'] = notification_category_label(family, locale=locale)
    meeting_title = result.get('meeting_title')
    if lang == 'en' and (not meeting_title or meeting_title == 'Встреча'):
        result['meeting_title'] = 'Meeting'
    elif lang != 'en' and not meeting_title:
        result['meeting_title'] = 'Встреча'
    return result


def apply_event(row: ServerNotification, *, kind: str, source_revision: str, now: datetime) -> None:
    if kind not in COPY:
        raise ValueError('unsupported notification event')
    # A retry with the same visible outcome never renews attention or retention.
    if row.kind == kind:
        return
    was_action = bool(row.requires_action)
    row.kind = kind
    row.source_revision = source_revision
    row.revision = (row.revision or 0) + 1
    row.updated_at = now
    row.requires_action = kind in ACTION_KINDS
    row.resolved_at = now if was_action and not row.requires_action else None
    row.expires_at = None if row.requires_action else now + timedelta(days=30)


def acknowledge_revision(row: ServerNotification, revision: int) -> None:
    if isinstance(revision, bool) or revision < 1 or revision > row.revision:
        raise ValueError('invalid shown revision')
    row.read_revision = max(row.read_revision or 0, revision)


async def record_event(db: AsyncSession, *, meeting: Meeting, kind: str, source_revision: str,
                       recipient_id: UUID | None = None, share_id: UUID | None = None) -> None:
    """Caller holds the meeting fence and owns commit, including deletion/source checks."""
    if kind not in COPY:
        raise ValueError('unsupported notification event')
    if (kind == 'shared') != (share_id is not None) or (share_id is not None and recipient_id is None):
        raise ValueError('notification source does not match event family')
    if meeting.deleted_at or meeting.deletion_state not in {None, 'none'}:
        return
    recipient = recipient_id or meeting.created_by_user_id
    family = 'share' if share_id else 'result'
    source_id = share_id or meeting.id
    row = await db.scalar(select(ServerNotification).where(
        ServerNotification.recipient_id == recipient,
        ServerNotification.workspace_id == meeting.workspace_id,
        ServerNotification.family == family,
        ServerNotification.source_id == source_id,
    ).with_for_update())
    now = datetime.now(UTC)
    if row is None:
        row = ServerNotification(recipient_id=recipient, workspace_id=meeting.workspace_id,
                                 meeting_id=meeting.id, family=family, source_id=source_id,
                                 kind='', revision=0, read_revision=0, requires_action=False,
                                 created_at=now)
        db.add(row)
    apply_event(row, kind=kind, source_revision=source_revision, now=now)
    await db.flush()


def encode_cursor(marker: tuple[datetime, UUID], *, binding: str, secret: str, now: datetime) -> str:
    payload = json.dumps([marker[0].isoformat(), str(marker[1]), binding, int(now.timestamp())], separators=(',', ':')).encode()
    data = base64.urlsafe_b64encode(payload).decode().rstrip('=')
    signature = hmac.new(secret.encode(), b'graf-inbox-v1:'+data.encode(), hashlib.sha256).hexdigest()
    return data+'.'+signature


def decode_cursor(cursor: str, *, binding: str, secret: str, now: datetime) -> tuple[datetime, UUID]:
    try:
        if len(cursor) > 2048:
            raise ValueError('cursor too long')
        data, signature = cursor.rsplit('.', 1)
        expected = hmac.new(secret.encode(), b'graf-inbox-v1:'+data.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError('invalid signature')
        timestamp, identifier, bound, issued = json.loads(base64.urlsafe_b64decode(data+'='*(-len(data)%4)))
        if bound != binding or not 0 <= now.timestamp()-issued <= 3600:
            raise ValueError('stale or foreign cursor')
        parsed = datetime.fromisoformat(timestamp)
        if parsed.tzinfo is None:
            raise ValueError('invalid date')
        return parsed, UUID(identifier)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError('invalid cursor') from exc


async def authorized_card(db, row, *, tenant_scope, sessionmaker, locale: str | None = None):
    """Revalidate the object; an inbox row itself never grants meeting access."""
    from twobrain_rec_server.cabinet.access import (
        decide_meeting_access,
        recipient_share_access_proof,
    )
    from twobrain_rec_server.db.models import MeetingShareGrant
    from twobrain_rec_server.db.tenant_context import TenantDatabaseContext, apply_tenant_context

    if row.recipient_id != tenant_scope.user_id:
        return None
    if row.family == 'comment':
        from twobrain_rec_server.db.models import (
            MeetingComment,
            MeetingCommentMention,
        )
        proof = await recipient_share_access_proof(sessionmaker, recipient_scope=tenant_scope, owner_workspace_id=row.workspace_id)
        if not proof.user_is_active:
            return None
        async with sessionmaker() as source_db:
            await apply_tenant_context(source_db, TenantDatabaseContext(
                organization_id=UUID(int=0), workspace_id=row.workspace_id, user_id=UUID(int=0)))
            meeting = await source_db.get(Meeting, row.meeting_id)
            comment = await source_db.get(MeetingComment, row.source_id)
            mention = await source_db.scalar(select(MeetingCommentMention.id).where(
                MeetingCommentMention.comment_id == row.source_id, MeetingCommentMention.user_id == tenant_scope.user_id,
                MeetingCommentMention.meeting_id == row.meeting_id, MeetingCommentMention.workspace_id == row.workspace_id))
            if meeting is None or comment is None or mention is None:
                return None
            decision = await decide_meeting_access(source_db, meeting, workspace_id=row.workspace_id,
                viewer_user_id=tenant_scope.user_id, recipient_proof=proof)
            from twobrain_rec_server.processing.store import latest_media_revision_for_meeting
            media = await latest_media_revision_for_meeting(source_db, workspace_id=row.workspace_id, meeting_id=meeting.id)
            if not decision.can_view or not decision.can_view_full_meeting or media is None or comment.media_revision_id != media.id:
                return None
        path = (f'/meetings/{meeting.id}?comment_id={comment.id}' if row.workspace_id == tenant_scope.workspace_id
                else f'/shared-meetings/{meeting.id}?workspace_id={row.workspace_id}&comment_id={comment.id}')
    elif row.family == 'result':
        if row.workspace_id != tenant_scope.workspace_id:
            return None
        meeting = await db.get(Meeting, row.meeting_id)
        if meeting is None or meeting.created_by_user_id != tenant_scope.user_id:
            return None
        path = f'/meetings/{meeting.id}'
    else:
        proof = await recipient_share_access_proof(sessionmaker, recipient_scope=tenant_scope, owner_workspace_id=row.workspace_id)
        if not proof.user_is_active:
            return None
        async with sessionmaker() as source_db:
            await apply_tenant_context(source_db, TenantDatabaseContext(
                organization_id=UUID(int=0), workspace_id=row.workspace_id, user_id=UUID(int=0)))
            meeting = await source_db.get(Meeting, row.meeting_id)
            grant = await source_db.get(MeetingShareGrant, row.source_id)
            if (meeting is None or grant is None or grant.status != 'active'
                    or grant.grantee_user_id != tenant_scope.user_id
                    or grant.meeting_id != row.meeting_id or grant.workspace_id != row.workspace_id
                    or (grant.expires_at and grant.expires_at <= datetime.now(UTC))):
                return None
            decision = await decide_meeting_access(source_db, meeting, workspace_id=row.workspace_id,
                viewer_user_id=tenant_scope.user_id, recipient_proof=proof)
            if not decision.can_view:
                return None
        path = f'/shared-meetings/{meeting.id}?workspace_id={row.workspace_id}'
    if meeting.deleted_at or meeting.deletion_state not in {None, 'none'}:
        return None
    title, body = notification_inbox_copy(row.kind, locale=locale)
    return dict(id=str(row.id), revision=row.revision, kind=row.kind, title=title, body=body,
                action_label=notification_action_label(row.kind, locale=locale),
                category_label=notification_category_label(row.family, locale=locale),
                meeting_title=meeting.title or default_meeting_title(locale=locale), href=path,
                requires_action=row.requires_action, unseen=row.read_revision < row.revision,
                personal=row.family in {'share', 'comment'}, created_at=row.created_at.isoformat(),
                updated_at=row.updated_at.isoformat(), resolved=row.resolved_at is not None)


async def purge_expired(db: AsyncSession, *, limit: int = 1000) -> None:
    from sqlalchemy import delete
    expired = select(ServerNotification.id).where(
        ServerNotification.expires_at <= datetime.now(UTC),
        ServerNotification.requires_action.is_(False),
    ).limit(limit)
    await db.execute(delete(ServerNotification).where(ServerNotification.id.in_(expired)))
    await db.commit()
