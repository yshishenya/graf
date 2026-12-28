"""Owner-only title edits, serialized with calendar and deletion writers."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.db.models import Meeting
from twobrain_rec_server.domain.metadata_text import contains_forbidden_metadata_text
from twobrain_rec_server.i18n import t
from twobrain_rec_server.processing.fences import (
    lock_meeting_fence,
    meeting_is_deleted_or_deleting,
    normalize_db_timestamp,
)

TITLE_ERRORS = {
    "meeting_title_empty": "Введите название встречи",
    "meeting_title_too_long": "Название должно содержать не больше 500 символов",
    "unsafe_meeting_title": "Укажите название без ссылок, адресов почты, секретных данных и пути к файлу",
    "meeting_title_conflict": "Название уже изменено в другом окне. Нажмите Enter, чтобы сохранить свое, или Esc, чтобы оставить текущее",
}

_TITLE_ERRORS_EN = {
    "meeting_title_empty": "Enter a meeting title",
    "meeting_title_too_long": "Title must be 500 characters or fewer",
    "unsafe_meeting_title": "Use a title without links, email addresses, secrets, or file paths",
    "meeting_title_conflict": "This title was changed in another window. Press Enter to save yours, or Esc to keep the current one",
}


def localized_title_error(code: str) -> str:
    ru = TITLE_ERRORS.get(code, code)
    en = _TITLE_ERRORS_EN.get(code, ru)
    return t(ru, en)


def meeting_title_version(meeting: Meeting) -> str:
    stamp = normalize_db_timestamp(meeting.title_updated_at)
    state = [
        str(meeting.id),
        meeting.title,
        meeting.title_source,
        stamp.isoformat() if stamp else None,
    ]
    return hashlib.sha256(json.dumps(state, ensure_ascii=True).encode()).hexdigest()


async def save_meeting_title(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    user_id: UUID,
    title: str,
    expected_version: str,
) -> Meeting:
    meeting = await lock_meeting_fence(db, workspace_id=workspace_id, meeting_id=meeting_id)
    if meeting is None or meeting.created_by_user_id != user_id or meeting.deleted_at is not None:
        raise ProblemDetail(status=404, code="meeting_not_found", title=t("Встреча больше недоступна", "Meeting is no longer available"))
    if meeting_is_deleted_or_deleting(meeting):
        raise ProblemDetail(status=409, code="meeting_deletion_active", title=t("Встреча удаляется", "Meeting is being deleted"))
    clean = title.strip()
    code = (
        "meeting_title_empty"
        if not clean
        else "meeting_title_too_long"
        if len(clean) > 500
        else "unsafe_meeting_title"
        if (
            contains_forbidden_metadata_text(title)
            or re.search(r"[\x80-\x9f\u2028\u2029]", title)
            or clean.startswith(("/", "\\"))
            or re.match(r"^[A-Za-z]:[/\\]", clean)
        )
        else None
    )
    if code:
        raise ProblemDetail(status=422, code=code, title=localized_title_error(code))
    # A lost response can safely be retried without changing the version again.
    if meeting.title == clean and meeting.title_source == "user_confirmed":
        return meeting
    if expected_version != meeting_title_version(meeting):
        raise ProblemDetail(
            status=409, code="meeting_title_conflict", title=localized_title_error("meeting_title_conflict")
        )
    previous = normalize_db_timestamp(meeting.title_updated_at)
    now = datetime.now(UTC)
    meeting.title = clean
    meeting.title_source = "user_confirmed"
    meeting.title_updated_at = max(now, previous + timedelta(microseconds=1)) if previous else now
    await db.flush()
    return meeting


async def apply_ai_generated_title_if_replaceable(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    candidate_title: str,
) -> bool:
    """Apply an AI-suggested title only when no user/calendar/window/tab title exists."""
    clean = candidate_title.strip()
    if (
        not clean
        or len(clean) > 500
        or contains_forbidden_metadata_text(clean)
        or re.search(r"[\x80-\x9f\u2028\u2029]", clean)
        or clean.startswith(("/", "\\"))
        or re.match(r"^[A-Za-z]:[/\\]", clean)
    ):
        return False
    meeting = await lock_meeting_fence(db, workspace_id=workspace_id, meeting_id=meeting_id)
    if meeting is None or meeting.deleted_at is not None or meeting_is_deleted_or_deleting(meeting):
        return False
    if meeting.title_source not in {"app_context", "generic"}:
        return False
    previous = normalize_db_timestamp(meeting.title_updated_at)
    now = datetime.now(UTC)
    meeting.title = clean
    meeting.title_source = "ai_generated"
    meeting.title_updated_at = max(now, previous + timedelta(microseconds=1)) if previous else now
    await db.flush()
    return True
