from __future__ import annotations

from collections.abc import Iterable
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy import (
    Integer,
    Select,
    String,
    and_,
    asc,
    bindparam,
    case,
    cast,
    column,
    desc,
    exists,
    func,
    literal,
    nullslast,
    or_,
    select,
    true,
    tuple_,
    values,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from twobrain_rec_server.api.schemas import (
    AccessState,
    MeetingActivityItem,
    MeetingActivityResponse,
    MeetingCalendarContextResponse,
    MeetingFilterState,
    MeetingListResponse,
    MeetingReviewResponse,
    MeetingReviewStatus,
    MeetingUploadProgressState,
    PreviousRecurringMeetingView,
)
from twobrain_rec_server.auth.context import TenantScope
from twobrain_rec_server.auth.policy import read_auth_providers
from twobrain_rec_server.auth.provider_links import (
    RECOVERY_CAPABLE_PROVIDERS,
    recovery_safe_unlink_allowed,
)
from twobrain_rec_server.auth.providers import build_provider_registry
from twobrain_rec_server.cabinet.access import (
    ShareRecipientAccessProof,
    batch_active_user_grants,
    batch_workspace_audience_grants,
    decide_meeting_access,
    recipient_share_access_proof,
    share_panel_state,
)
from twobrain_rec_server.cabinet.egress import (
    _default_artifact_policy,
    _validate_canonical_artifact,
    activity_response,
    artifact_egress_states,
    batch_archive_audio_for_revisions,
    batch_artifact_policies,
    batch_canonical_artifacts,
    batch_current_outcome_sets,
    batch_effective_complete_results,
    batch_latest_accepted_media_revisions,
    batch_normalization_jobs,
    batch_result_media_presence,
    content_export_capabilities,
    current_outcome_set,
    review_playback_state,
)
from twobrain_rec_server.cabinet.read_prefetch import (
    CabinetReadPrefetch,
    active_read_prefetch,
    clear_read_prefetch,
    install_read_prefetch,
)
from twobrain_rec_server.cabinet.speakers import speaker_names_for_result
from twobrain_rec_server.cabinet.user_time import display_timezone_name
from twobrain_rec_server.cabinet.view_models import (
    AUTHORITATIVE_TITLE_SOURCES,
    PROVIDER_LINK_LABELS,
    MeetingListTimeBasis,
    ProviderLinkSettingsSurface,
    ProviderLinkStartOption,
    SharedWithMeMeetingItem,
    build_list_item,
    build_review_response,
    format_duration,
    meeting_list_presentation_status,
    meeting_list_time_label,
    meeting_list_title,
    meeting_source,
    normalize_meeting_list_sort,
    previous_recurring_meeting_readiness,
    provider_link_settings_surface,
    safe_title,
)
from twobrain_rec_server.calendar.audit import calendar_context_activity_projections
from twobrain_rec_server.calendar.google import google_oauth_config_from_settings
from twobrain_rec_server.calendar.owner_content import (
    attach_owner_content,
    owner_content_key_from_settings,
)
from twobrain_rec_server.calendar.service import (
    SELECTABLE_CALENDAR_VISIBILITIES,
    calendar_event_matches_preferences,
    get_calendar_settings_preferences,
    get_meeting_calendar_context_response,
    list_owner_context_correction_candidates,
    list_provider_presets,
)
from twobrain_rec_server.db.models import (
    AccountClosureRequest,
    AuthSession,
    AuthSessionDeviceBinding,
    CalendarEventSnapshot,
    CalendarParticipant,
    CalendarSettingsPreference,
    CalendarSource,
    DiarizationSegment,
    ExternalCalendar,
    ExternalIdentity,
    MediaRevision,
    Meeting,
    MeetingArtifactPolicy,
    MeetingOutcomeGenerationAttempt,
    MeetingOutcomeSet,
    MeetingShareGrant,
    MeetingSpeakerName,
    MeetingSummarySlot,
    PlaybackNormalizationJob,
    ProcessingDependencyState,
    ProcessingResult,
    ProcessingWorkflow,
    RecordingCalendarContextLink,
    RegisteredDevice,
    SummaryTemplate,
    TrackArtifact,
    TranscriptSegment,
    UploadPart,
    UploadSession,
    UserIdentity,
    Workspace,
    WorkspaceProviderLinkState,
)
from twobrain_rec_server.db.tenant_context import (
    SharedWithMeLookupContext,
    TenantDatabaseContext,
    apply_tenant_context,
)
from twobrain_rec_server.domain.media_filenames import MEDIA_FILENAME_EXTENSION_ALTERNATION
from twobrain_rec_server.domain.statuses import (
    DeletionState,
    MediaRevisionSourceKind,
    MediaRevisionStatus,
    UploadSessionStatus,
)
from twobrain_rec_server.i18n import t
from twobrain_rec_server.normalization.statuses import CANONICAL_PROFILE_VERSION
from twobrain_rec_server.outcomes.progress import (
    batch_latest_summary_attempts,
    batch_pinned_egress_outcomes,
    summary_progress,
)
from twobrain_rec_server.outcomes.service import load_outcome_items
from twobrain_rec_server.outcomes.templates import built_in_template_for_version
from twobrain_rec_server.processing.fences import lock_meeting_fence
from twobrain_rec_server.processing.results import (
    complete_processing_result_clause,
    effective_processing_result_query,
    result_is_complete,
)
from twobrain_rec_server.processing.store import load_processing_source

WEB_STATUS_FILTER_GROUPS: dict[MeetingReviewStatus, frozenset[MeetingReviewStatus]] = {
    "processing": frozenset({"local_only", "uploading", "processing", "submitted"}),
    "failed": frozenset({"failed", "blocked", "unavailable"}),
}
GENERATED_TITLE_MONTH_FRAGMENTS = frozenset(
    {
        "янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек",
        "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
    }
)
GENERATED_CAPTURE_TITLE_SQL_RE = (
    r"^(current( display)? system audio|system audio|yandex telemost|zoom(\.us)?|meeting)"
    r"[[:space:]]*-[[:space:]]*[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"([ T][0-9]{1,2}:[0-9]{2})?$"
)
GENERATED_MANUAL_UPLOAD_SQL_RE = r"^manual[-_]upload([-_][a-z0-9]+)+$"

# The meeting list prefetches per-meeting reads in batches before its loop. The
# loop can consume more rows than the page shows, because a status filter and
# the access decision run inside it, so the batch reaches past the page size.
# This factor bounds that reach: rows beyond it fall back to the per-meeting
# helpers rather than making the batched read scale with the whole workspace.
_LIST_PREFETCH_PAGE_FACTOR = 4


async def get_provider_link_start_options(
    db: AsyncSession,
    tenant_scope: TenantScope,
) -> tuple[ProviderLinkStartOption, ...]:
    snapshot = await read_auth_providers(
        db,
        tenant_scope.workspace_id,
        adapters=build_provider_registry(),
        persist_defaults=True,
    )
    return tuple(
        ProviderLinkStartOption(
            provider=entry.provider,
            label=PROVIDER_LINK_LABELS.get(entry.provider, entry.label),
        )
        for entry in snapshot.providers
        if entry.enabled
    )


async def get_provider_link_settings_surface(
    db: AsyncSession,
    tenant_scope: TenantScope,
    *,
    link_state_id: UUID,
) -> ProviderLinkSettingsSurface | None:
    link = await db.scalar(
        select(WorkspaceProviderLinkState).where(
            WorkspaceProviderLinkState.id == link_state_id,
            WorkspaceProviderLinkState.workspace_id == tenant_scope.workspace_id,
            WorkspaceProviderLinkState.initiating_user_id == tenant_scope.user_id,
        )
    )
    return provider_link_settings_surface(link) if link is not None else None


async def get_account_settings_surface(
    db: AsyncSession,
    tenant_scope: TenantScope,
):
    from datetime import UTC, datetime

    from twobrain_rec_server.auth.account_closure import close_view
    from twobrain_rec_server.cabinet.view_models import account_settings_surface

    user = await db.get(UserIdentity, tenant_scope.user_id)

    identities = tuple(
        await db.scalars(
            select(ExternalIdentity)
            .where(
                ExternalIdentity.user_id == tenant_scope.user_id,
                ExternalIdentity.is_active.is_(True),
            )
            .order_by(ExternalIdentity.created_at.asc())
        )
    )
    verified_recovery_count = sum(
        1
        for identity in identities
        if identity.is_verified and identity.provider in RECOVERY_CAPABLE_PROVIDERS
    )
    devices = tuple(
        await db.scalars(
            select(RegisteredDevice)
            .where(
                RegisteredDevice.workspace_id == tenant_scope.workspace_id,
                RegisteredDevice.user_id == tenant_scope.user_id,
            )
            .order_by(RegisteredDevice.created_at.desc())
        )
    )
    sessions = tuple(
        await db.scalars(
            select(AuthSession)
            .where(
                AuthSession.workspace_id == tenant_scope.workspace_id,
                AuthSession.user_id == tenant_scope.user_id,
            )
            .order_by(AuthSession.last_seen_at.desc(), AuthSession.created_at.desc())
        )
    )
    bindings = tuple(await db.scalars(
        select(AuthSessionDeviceBinding).where(
            AuthSessionDeviceBinding.auth_session_id.in_([row.id for row in sessions]),
        )
    )) if sessions else ()
    closure = await db.scalar(
        select(AccountClosureRequest)
        .where(
            AccountClosureRequest.workspace_id == tenant_scope.workspace_id,
            AccountClosureRequest.requested_by_user_id == tenant_scope.user_id,
            AccountClosureRequest.state.in_(("scheduled", "finalizing")),
        )
        .order_by(AccountClosureRequest.requested_at.desc())
    )
    return account_settings_surface(
        profile=_account_profile_view(user, identities),
        identities=identities,
        devices=devices,
        sessions=sessions,
        bindings=bindings,
        current_session_id=tenant_scope.auth_session_id,
        current_device_id=tenant_scope.device_id,
        can_unlink_provider=lambda identity: recovery_safe_unlink_allowed(
            verified_identity_count=verified_recovery_count
            + int(identity.is_verified and identity.provider not in RECOVERY_CAPABLE_PROVIDERS),
            target_is_verified=identity.is_verified,
        ),
        account_close=(close_view(closure, now=datetime.now(UTC)) if closure else None),
    )


def _account_profile_view(user: UserIdentity | None, identities: tuple[ExternalIdentity, ...]):
    from twobrain_rec_server.cabinet.view_models import AccountProfileView

    return AccountProfileView(
        display_name=(user.display_name or "") if user else "",
        primary_email=next(
            (identity.email for identity in identities if identity.email and identity.is_verified),
            None,
        ),
        locale=(getattr(user, "locale", "ru-RU") if user else "ru-RU"),
        locale_mode=(getattr(user, "locale_mode", "manual") if user else "manual"),
        transcription_language=(getattr(user, "transcription_language", "ru-en") if user else "ru-en"),
        summary_output_language=(getattr(user, "summary_output_language", "auto") if user else "auto"),
        timezone=(getattr(user, "timezone", None) if user else None),
        theme=(getattr(user, "theme", "system") if user else "system"),
    )


async def get_account_profile_view(db: AsyncSession, tenant_scope: TenantScope):
    user = await db.get(UserIdentity, tenant_scope.user_id)
    identities = tuple(
        await db.scalars(
            select(ExternalIdentity)
            .where(
                ExternalIdentity.user_id == tenant_scope.user_id,
                ExternalIdentity.is_active.is_(True),
            )
            .order_by(ExternalIdentity.created_at.asc())
        )
    )
    return _account_profile_view(user, identities)


async def get_calendar_settings_surface(
    db: AsyncSession,
    tenant_scope: TenantScope,
    *,
    settings: object | None = None,
    credential_encryption_key: bytes | None = None,
    notice_codes: tuple[str, ...] = (),
):
    from twobrain_rec_server.cabinet.view_models import calendar_settings_surface

    sources = list(
        await db.scalars(
            select(CalendarSource)
            .where(
                CalendarSource.workspace_id == tenant_scope.workspace_id,
                CalendarSource.owner_user_id == tenant_scope.user_id,
                CalendarSource.disconnected_at.is_(None),
                CalendarSource.connection_state != "disconnected",
            )
            .order_by(CalendarSource.created_at.desc())
        )
    )
    source_ids = [source.id for source in sources]
    calendars_by_source: dict[object, list[ExternalCalendar]] = {
        source.id: [] for source in sources
    }
    if source_ids:
        calendars = list(
            await db.scalars(
                select(ExternalCalendar)
                .where(
                    ExternalCalendar.workspace_id == tenant_scope.workspace_id,
                    ExternalCalendar.calendar_source_id.in_(source_ids),
                )
                .order_by(ExternalCalendar.display_label.asc())
            )
        )
        for calendar in calendars:
            calendars_by_source.setdefault(calendar.calendar_source_id, []).append(calendar)
    preference = await get_calendar_settings_preferences(db, tenant_scope)
    preview = await _calendar_settings_preview_events(
        db,
        tenant_scope,
        source_ids=source_ids,
        preference=preference,
    )
    attach_owner_content(
        preview, credential_encryption_key or owner_content_key_from_settings(settings)
    )
    surface = calendar_settings_surface(
        provider_payloads=list_provider_presets(
            google_available=(
                google_oauth_config_from_settings(settings) is not None
                if settings is not None
                else None
            ),
            allow_uncertified_google=(
                settings is not None
                and getattr(settings, "env", "production").lower() == "development"
            ),
        ),
        sources=sources,
        calendars_by_source=calendars_by_source,
        preference=preference,
        preview_events=preview,
        notice_codes=notice_codes,
    )
    from dataclasses import replace

    from twobrain_rec_server.cabinet.view_models import (
        calendar_preview_sync_confidence,
        calendar_sync_health_state,
        upcoming_preview_item,
    )
    from twobrain_rec_server.calendar.series import overview_events, series_key

    overview, more = await overview_events(db, tenant_scope, preference)
    attach_owner_content(
        overview, credential_encryption_key or owner_content_key_from_settings(settings)
    )
    source_sync_by_id = {source.id: calendar_sync_health_state(source) for source in sources}
    cards = tuple(
        replace(
            upcoming_preview_item(
                event,
                sync_confidence_state=calendar_preview_sync_confidence(
                    [source_sync_by_id.get(event.calendar_source_id, "current")]
                ),
            ),
            series_key=series_key(event, tenant_scope.user_id),
        )
        for event in overview
    )
    return replace(surface, overview=cards, overview_loaded=True, overview_partial=more)


async def _calendar_settings_preview_events(
    db: AsyncSession,
    tenant_scope: TenantScope,
    *,
    source_ids: list[UUID],
    preference: CalendarSettingsPreference | None,
) -> list[CalendarEventSnapshot]:
    if not source_ids:
        return []
    selected_calendar_ids = list(
        await db.scalars(
            select(ExternalCalendar.id).where(
                ExternalCalendar.workspace_id == tenant_scope.workspace_id,
                ExternalCalendar.calendar_source_id.in_(source_ids),
                ExternalCalendar.selected.is_(True),
                ExternalCalendar.visibility.in_(SELECTABLE_CALENDAR_VISIBILITIES),
            )
        )
    )
    if not selected_calendar_ids:
        return []
    now = datetime.now(UTC)
    query = (
        select(CalendarEventSnapshot)
        .where(
            CalendarEventSnapshot.workspace_id == tenant_scope.workspace_id,
            CalendarEventSnapshot.calendar_source_id.in_(source_ids),
            CalendarEventSnapshot.external_calendar_id.in_(selected_calendar_ids),
            CalendarEventSnapshot.source_deleted_at.is_(None),
            CalendarEventSnapshot.ends_at > now,
        )
        .order_by(CalendarEventSnapshot.starts_at.asc())
    )
    if preference is None or not preference.include_all_day_events:
        query = query.where(CalendarEventSnapshot.all_day.is_(False))
    if preference is None or not preference.include_private_free_busy_prompt_candidates:
        query = query.where(
            CalendarEventSnapshot.privacy_class.notin_({"free_busy", "free_busy_only"}),
        )
    rows = list(await db.scalars(query.limit(81)))
    return [event for event in rows if calendar_event_matches_preferences(event, preference)][:8]


async def _prefetch_meeting_list_reads(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    viewer_user_id: UUID,
    meetings: list[Meeting],
) -> CabinetReadPrefetch:
    """Load, for a whole page of meetings, the rows the loop renders per meeting.

    Order follows the dependency chain of the single-meeting helpers: media
    revisions first, then workflows/results for (meeting, revision) pairs, then
    everything derived from those rows.
    """
    prefetch = CabinetReadPrefetch(workspace_id=workspace_id, viewer_user_id=viewer_user_id)
    install_read_prefetch(db, prefetch)
    meeting_ids = [meeting.id for meeting in meetings]
    if not meeting_ids:
        return prefetch

    # 1. Membership and grants for the whole page (one read each).
    await batch_active_user_grants(
        db,
        workspace_id=workspace_id,
        meeting_ids=meeting_ids,
        grantee_user_id=viewer_user_id,
        prefetch=prefetch,
    )
    await batch_workspace_audience_grants(
        db, workspace_id=workspace_id, meeting_ids=meeting_ids, prefetch=prefetch
    )
    await batch_workspace_audience_grants(
        db,
        workspace_id=workspace_id,
        meeting_ids=meeting_ids,
        full_meeting_only=True,
        prefetch=prefetch,
    )

    # 2. Latest revisions, then workflows and results for the (meeting, revision)
    # pairs they resolve.
    revisions = await batch_latest_media_revisions(
        db, workspace_id=workspace_id, meeting_ids=meeting_ids, prefetch=prefetch
    )
    pairs = [
        (meeting_id, revision.id if (revision := revisions.get(meeting_id)) is not None else None)
        for meeting_id in meeting_ids
    ]
    await batch_latest_workflows(db, workspace_id=workspace_id, pairs=pairs, prefetch=prefetch)
    await batch_latest_results(db, workspace_id=workspace_id, pairs=pairs, prefetch=prefetch)

    # 3. Outcome sets and summary slots, then the accepted revision each meeting
    # projects for playback and artifact egress.
    await batch_current_outcome_sets(
        db, workspace_id=workspace_id, meeting_ids=meeting_ids, prefetch=prefetch
    )
    await batch_latest_accepted_media_revisions(
        db, workspace_id=workspace_id, meeting_ids=meeting_ids, prefetch=prefetch
    )

    # 4. Effective complete results, artifact policy, stored audio reads.
    await batch_effective_complete_results(
        db, workspace_id=workspace_id, pairs=pairs, prefetch=prefetch
    )
    await batch_artifact_policies(
        db, workspace_id=workspace_id, meeting_ids=meeting_ids, prefetch=prefetch
    )
    accepted_pairs = [
        (meeting_id, revision.id)
        for meeting_id, revision in prefetch.accepted_media_revisions.items()
        if revision is not None
    ]
    await batch_archive_audio_for_revisions(
        db, workspace_id=workspace_id, pairs=accepted_pairs, prefetch=prefetch
    )
    await batch_normalization_jobs(
        db, workspace_id=workspace_id, pairs=accepted_pairs, prefetch=prefetch
    )
    await batch_canonical_artifacts(
        db,
        workspace_id=workspace_id,
        jobs=[job for job in prefetch.normalization_jobs.values() if job is not None],
        prefetch=prefetch,
    )

    # 5. Transcript/diarization presence for the effective results. Presence is
    # asked per (result, meeting) pair because a segment carries both keys and
    # the single-meeting probe required them to agree.
    await batch_result_media_presence(
        db,
        workspace_id=workspace_id,
        result_pairs=[
            (result.id, meeting_id)
            for meeting_id, result in prefetch.effective_results.items()
            if result is not None
        ],
        prefetch=prefetch,
    )

    # 6. Upload progress and calendar context.
    await batch_latest_upload_progress(
        db, workspace_id=workspace_id, meeting_ids=meeting_ids, prefetch=prefetch
    )
    calendar_links = await batch_calendar_context_links(
        db, workspace_id=workspace_id, meeting_ids=meeting_ids, prefetch=prefetch
    )

    # 7. Previous recurring meeting candidates, then their own access, revision,
    # result and outcome-set reads.
    previous_links = await batch_previous_recurring_links(
        db, workspace_id=workspace_id, current_links=calendar_links, prefetch=prefetch
    )
    previous_meeting_ids = sorted(
        {
            candidate[1].id
            for candidate in previous_links.values()
            if candidate is not None
        },
        key=str,
    )
    if previous_meeting_ids:
        await batch_active_user_grants(
            db,
            workspace_id=workspace_id,
            meeting_ids=previous_meeting_ids,
            grantee_user_id=viewer_user_id,
            prefetch=prefetch,
        )
        await batch_workspace_audience_grants(
            db, workspace_id=workspace_id, meeting_ids=previous_meeting_ids, prefetch=prefetch
        )
        await batch_workspace_audience_grants(
            db,
            workspace_id=workspace_id,
            meeting_ids=previous_meeting_ids,
            full_meeting_only=True,
            prefetch=prefetch,
        )
        previous_revisions = await batch_latest_media_revisions(
            db, workspace_id=workspace_id, meeting_ids=previous_meeting_ids, prefetch=prefetch
        )
        previous_pairs = [
            (
                meeting_id,
                revision.id
                if (revision := previous_revisions.get(meeting_id)) is not None
                else None,
            )
            for meeting_id in previous_meeting_ids
        ]
        await batch_latest_results(
            db, workspace_id=workspace_id, pairs=previous_pairs, prefetch=prefetch
        )
        await batch_current_outcome_sets(
            db, workspace_id=workspace_id, meeting_ids=previous_meeting_ids, prefetch=prefetch
        )

    # 8. Summary progress inputs for the listed meetings.
    pinned_requests: list[tuple[UUID, str, UUID]] = []
    attempt_requests: list[tuple[UUID, str, UUID, UUID | None]] = []
    for meeting_id in meeting_ids:
        slot = prefetch.summary_slots.get((meeting_id, None))
        if slot is None:
            continue
        if slot.current_outcome_set_id is not None:
            pinned_requests.append((meeting_id, slot.template_key, slot.current_outcome_set_id))
        revision = prefetch.media_revisions.get(meeting_id)
        result = prefetch.results.get(
            (meeting_id, revision.id if revision is not None else None)
        )
        if result is not None:
            attempt_requests.append(
                (meeting_id, slot.template_key, result.id, result.media_revision_id)
            )
    await batch_pinned_egress_outcomes(
        db, workspace_id=workspace_id, requests=pinned_requests, prefetch=prefetch
    )
    await batch_latest_summary_attempts(
        db, workspace_id=workspace_id, requests=attempt_requests, prefetch=prefetch
    )
    return prefetch


async def list_cabinet_meetings(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    viewer_user_id: UUID,
    storage: object | None = None,
    q: str | None = None,
    status: MeetingReviewStatus | None = None,
    group_status_filter: bool = False,
    visible_title_search: bool = False,
    access: AccessState | None = None,
    sort: str = "updated_desc",
    unknown_sort_fallback: str = "updated_desc",
    normalize_response_sort: bool = False,
    limit: int = 50,
) -> MeetingListResponse:
    requested_sort = sort
    sort = normalize_meeting_list_sort(sort, fallback=unknown_sort_fallback)
    visible_time_basis: MeetingListTimeBasis = (
        "updated" if sort in {"updated_desc", "updated_asc"} else "meeting"
    )
    query = select(Meeting).where(
        Meeting.workspace_id == workspace_id,
        Meeting.deleted_at.is_(None),
        or_(Meeting.deletion_state.is_(None), Meeting.deletion_state == DeletionState.NONE.value),
    )
    if (
        q
        and (
            search_filter := _meeting_search_candidate_filter(
                q,
                include_visible_time=visible_title_search,
                visible_time_basis=visible_time_basis,
            )
        )
        is not None
    ):
        query = query.where(search_filter)
    query = _apply_sort(query, sort)
    meetings = (await db.scalars(query)).all()
    matching_statuses = (
        WEB_STATUS_FILTER_GROUPS.get(status, frozenset({status}))
        if status is not None and group_status_filter
        else frozenset({status})
        if status is not None
        else None
    )

    # Batch the per-meeting reads for the loop, in bounded chunks.
    #
    # The loop keeps at most `limit + 1` meetings, but a status filter and the
    # access decision are applied inside it, and `title_asc` sorts the whole
    # result before trimming. Reading the entire workspace at once would scale
    # the batched read with the workspace, and covering only one fixed window
    # would send every later meeting back to the per-meeting helpers, turning a
    # large page into one query per row. Instead the loop extends the batch in
    # chunks as it advances, so every read stays bounded and no meeting falls
    # back to a query of its own.
    prefetch_chunk = max(limit, 1) * _LIST_PREFETCH_PAGE_FACTOR + 1
    meeting_list = list(meetings)
    prefetched_through = len(meeting_list[:prefetch_chunk])
    await _prefetch_meeting_list_reads(
        db,
        workspace_id=workspace_id,
        viewer_user_id=viewer_user_id,
        meetings=meeting_list[:prefetch_chunk],
    )
    try:
        items = []
        for meeting_index, meeting in enumerate(meeting_list):
            if meeting_index >= prefetched_through:
                next_through = meeting_index + prefetch_chunk
                await _prefetch_meeting_list_reads(
                    db,
                    workspace_id=workspace_id,
                    viewer_user_id=viewer_user_id,
                    meetings=meeting_list[prefetched_through:next_through],
                )
                prefetched_through = next_through
            decision = await decide_meeting_access(
                db,
                meeting,
                workspace_id=workspace_id,
                viewer_user_id=viewer_user_id,
            )
            if not decision.can_view:
                continue
            if access is not None and decision.state != access:
                continue
            media_revision = await _latest_media_revision(
                db, workspace_id=workspace_id, meeting_id=meeting.id
            )
            source = meeting_source(media_revision)
            if q and not _meeting_matches_query(
                meeting,
                q,
                source=source,
                visible_title_only=visible_title_search,
                visible_time_basis=visible_time_basis,
            ):
                continue
            media_revision_id = media_revision.id if media_revision is not None else None
            workflow = await _latest_workflow(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting.id,
                media_revision_id=media_revision_id,
            )
            result = await _latest_result(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting.id,
                media_revision_id=media_revision_id,
            )
            outcome_set = await _current_outcome_set(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting.id,
                processing_result_id=result.id if result is not None else None,
            )
            artifacts = await artifact_egress_states(
                db, meeting=meeting, access=decision, result=result
            )
            playback = await review_playback_state(
                db,
                meeting=meeting,
                access=decision,
                storage=storage,
            )
            upload_progress = await _latest_upload_progress(db, meeting)
            calendar_context = await _calendar_context_link(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting.id,
            )
            previous_recurring_meeting = await _previous_recurring_meeting(
                db,
                workspace_id=workspace_id,
                viewer_user_id=viewer_user_id,
                meeting_id=meeting.id,
                current_link=calendar_context,
            )
            item = build_list_item(
                meeting,
                summary_progress_state=await summary_progress(db, meeting=meeting, result=result),
                media_revision=media_revision,
                result=result,
                workflow=workflow,
                access=decision.to_schema(),
                artifacts=artifacts,
                outcome_set=outcome_set,
                outcome_items=[],
                upload=upload_progress,
                calendar_context=calendar_context,
                previous_recurring_meeting=previous_recurring_meeting,
                playback=playback,
            )
            if visible_title_search:
                item.title = meeting_list_title(meeting, source=source)
            filter_status = (
                meeting_list_presentation_status(item) if group_status_filter else item.status
            )
            if matching_statuses is not None and filter_status not in matching_statuses:
                continue
            items.append(item)
            if sort != "title_asc" and len(items) > limit:
                break
        if sort == "title_asc":
            items.sort(key=lambda item: (item.title.casefold(), str(item.meeting_id)))
        has_more = len(items) > limit
        response = MeetingListResponse(
            items=items[:limit],
            filters=MeetingFilterState(
                q=q,
                status=status,
                access=access,
                sort=sort if normalize_response_sort else requested_sort,
            ),
            generated_at=datetime.now(UTC),
        )
        response._has_more = has_more
        return response
    finally:
        clear_read_prefetch(db)


async def shared_meeting_display_metadata(
    db: AsyncSession, *, meeting: Meeting, published_projection: dict | None = None
) -> tuple[str, datetime | None, bool]:
    """HTML metadata only; shared transport projections keep their existing contract."""
    revision = await _latest_media_revision(db, workspace_id=meeting.workspace_id, meeting_id=meeting.id)
    source = meeting_source(revision)
    uploaded = meeting.started_at is None and source == "manual_upload"
    instant = meeting.started_at or (meeting.created_at if uploaded else None)
    # The separate semantic timestamp owns localization, including first visits to share links.
    title = meeting_list_title(meeting, source=source, include_recording_time=False)
    if published_projection is not None:
        title = str(published_projection["meeting_label"])
        if instant is not None:
            instant = datetime.fromisoformat(str(published_projection["occurred_at"]))
    return title[:160], instant, uploaded


async def list_shared_with_me_meetings(
    sessionmaker,
    *,
    recipient_scope: TenantScope,
    limit: int = 50,
    embedded: bool = False,
) -> tuple[SharedWithMeMeetingItem, ...]:
    """List only recipient grants that still pass the existing access decision."""
    from datetime import timedelta

    from twobrain_rec_server.cabinet.access import ACTIVE_CALENDAR_CONTEXT_STATES
    from twobrain_rec_server.cabinet.viral_sharing import (
        match_parallel_meeting_from_preloaded,
        preload_viewer_own_meetings_for_parallel_match,
        resolve_user_display_names,
    )
    from twobrain_rec_server.db.models import ConferenceLinkCandidate

    now = datetime.now(UTC)
    own_prefix = "/desktop" if embedded else ""
    async with sessionmaker() as lookup_db:
        await apply_tenant_context(
            lookup_db,
            SharedWithMeLookupContext(user_id=recipient_scope.user_id),
        )
        grants = list(
            await lookup_db.scalars(
                select(MeetingShareGrant)
                .where(
                    MeetingShareGrant.grantee_user_id == recipient_scope.user_id,
                    MeetingShareGrant.audience_type == "user",
                    MeetingShareGrant.status == "active",
                    MeetingShareGrant.hidden_by_recipient_at.is_(None),
                    MeetingShareGrant.expires_at.is_(None) | (MeetingShareGrant.expires_at > now),
                )
                .order_by(MeetingShareGrant.created_at.desc())
                .limit(limit)
            )
        )
        sender_names = await resolve_user_display_names(
            lookup_db,
            [g.created_by_user_id for g in grants],
        )
        # Preload viewer's own meetings ONCE across all workspaces (O(1) queries)!
        preloaded_own_meetings = (
            await preload_viewer_own_meetings_for_parallel_match(
                lookup_db,
                viewer_user_id=recipient_scope.user_id,
                min_started_at=now - timedelta(days=365),
                max_started_at=now + timedelta(days=1),
            )
            if grants
            else []
        )
    grants_by_workspace: dict[UUID, list[MeetingShareGrant]] = {}
    for grant in grants:
        grants_by_workspace.setdefault(grant.workspace_id, []).append(grant)

    rows: dict[UUID, tuple[datetime | None, tuple[int, int, int], SharedWithMeMeetingItem]] = {}
    for workspace_id, workspace_grants in grants_by_workspace.items():
        proof = await recipient_share_access_proof(
            sessionmaker,
            recipient_scope=recipient_scope,
            owner_workspace_id=workspace_id,
        )
        if not proof.user_is_active:
            continue
        async with sessionmaker() as source_db:
            await apply_tenant_context(
                source_db,
                TenantDatabaseContext(
                    organization_id=UUID(int=0),
                    workspace_id=workspace_id,
                    user_id=UUID(int=0),
                ),
            )
            meeting_ids = [grant.meeting_id for grant in workspace_grants]
            meetings = {
                meeting.id: meeting
                for meeting in await source_db.scalars(
                    select(Meeting).where(
                        Meeting.workspace_id == workspace_id,
                        Meeting.id.in_(meeting_ids),
                        Meeting.deleted_at.is_(None),
                        or_(
                            Meeting.deletion_state.is_(None),
                            Meeting.deletion_state == DeletionState.NONE.value,
                        ),
                    )
                )
            }
            try:
                if len(meetings) > 1:
                    prefetch = CabinetReadPrefetch(
                        workspace_id=workspace_id, viewer_user_id=recipient_scope.user_id
                    )
                    install_read_prefetch(source_db, prefetch)
                    await batch_active_user_grants(
                        source_db,
                        workspace_id=workspace_id,
                        meeting_ids=meetings,
                        grantee_user_id=recipient_scope.user_id,
                        prefetch=prefetch,
                    )
                    await batch_workspace_audience_grants(
                        source_db,
                        workspace_id=workspace_id,
                        meeting_ids=meetings,
                        prefetch=prefetch,
                    )
                    await batch_workspace_audience_grants(
                        source_db,
                        workspace_id=workspace_id,
                        meeting_ids=meetings,
                        full_meeting_only=True,
                        prefetch=prefetch,
                    )
                    await batch_latest_media_revisions(
                        source_db,
                        workspace_id=workspace_id,
                        meeting_ids=meetings,
                        prefetch=prefetch,
                    )
                missing_creator_ids = [
                    m.created_by_user_id
                    for m in meetings.values()
                    if m.created_by_user_id not in sender_names
                ]
                if missing_creator_ids:
                    sender_names.update(
                        await resolve_user_display_names(source_db, missing_creator_ids)
                    )
                source_event_by_meeting: dict[UUID, CalendarEventSnapshot] = {}
                source_conf_by_event: dict[UUID, set[str]] = {}
                if preloaded_own_meetings and meetings:
                    source_links = (
                        await source_db.execute(
                            select(
                                RecordingCalendarContextLink.meeting_id,
                                CalendarEventSnapshot,
                            )
                            .join(
                                CalendarEventSnapshot,
                                CalendarEventSnapshot.id
                                == RecordingCalendarContextLink.calendar_event_snapshot_id,
                            )
                            .where(
                                RecordingCalendarContextLink.workspace_id == workspace_id,
                                RecordingCalendarContextLink.meeting_id.in_(list(meetings)),
                                RecordingCalendarContextLink.context_state.in_(
                                    ACTIVE_CALENDAR_CONTEXT_STATES
                                ),
                            )
                        )
                    ).all()
                    for mid, ev in source_links:
                        source_event_by_meeting.setdefault(mid, ev)
                    source_event_ids = [ev.id for ev in source_event_by_meeting.values()]
                    if source_event_ids:
                        for eid, url_hash in (
                            await source_db.execute(
                                select(
                                    ConferenceLinkCandidate.calendar_event_snapshot_id,
                                    ConferenceLinkCandidate.url_hash,
                                ).where(
                                    ConferenceLinkCandidate.workspace_id == workspace_id,
                                    ConferenceLinkCandidate.calendar_event_snapshot_id.in_(
                                        source_event_ids
                                    ),
                                )
                            )
                        ).all():
                            if url_hash:
                                source_conf_by_event.setdefault(eid, set()).add(url_hash)
                for grant in workspace_grants:
                    meeting = meetings.get(grant.meeting_id)
                    if meeting is None:
                        continue
                    decision = await decide_meeting_access(
                        source_db,
                        meeting,
                        workspace_id=workspace_id,
                        viewer_user_id=recipient_scope.user_id,
                        recipient_proof=proof,
                    )
                    if not decision.can_view:
                        continue
                    rank = (
                        int(decision.can_view_full_meeting),
                        int(decision.can_download),
                        int(decision.can_export),
                    )
                    revision = await _latest_media_revision(
                        source_db, workspace_id=workspace_id, meeting_id=meeting.id
                    )
                    source = meeting_source(revision)
                    occurred_at = meeting.started_at or (
                        meeting.created_at if source == "manual_upload" else None
                    )
                    sender_label = sender_names.get(
                        meeting.created_by_user_id,
                        sender_names.get(grant.created_by_user_id, ""),
                    )
                    parallel_href = None
                    parallel_duration_label = None
                    if meeting.started_at is not None and preloaded_own_meetings:
                        src_ev = source_event_by_meeting.get(meeting.id)
                        src_conf = source_conf_by_event.get(src_ev.id, set()) if src_ev else set()
                        parallel = match_parallel_meeting_from_preloaded(
                            preloaded_own_meetings,
                            source_meeting=meeting,
                            source_event=src_ev,
                            source_conference_hashes=src_conf,
                        )
                        if parallel is not None:
                            parallel_href = f"{own_prefix}/meetings/{parallel['meeting_id']}"
                            parallel_duration_label = format_duration(
                                int(parallel.get("duration_seconds") or 0)
                            )
                    card = SharedWithMeMeetingItem(
                        title=meeting_list_title(meeting, source=source),
                        time_label=meeting_list_time_label(
                            occurred_at,
                            timezone_offset_minutes=meeting.recording_display_timezone_offset_minutes,
                            time_basis="upload"
                            if meeting.started_at is None and source == "manual_upload"
                            else "meeting",
                        ),
                        duration_label=format_duration(meeting.duration_seconds),
                        status_label=(
                            t("В обработке", "Processing")
                            if meeting.processing_status in {"submitted", "processing", "uploading"}
                            else t("Готово", "Ready")
                        ),
                        access_label=(
                            t("Полный доступ", "Full access")
                            if decision.can_view_full_meeting
                            else t("Только итоги", "AI Notes only")
                        ),
                        href=(
                            f"/shared-meetings/{meeting.id}?"
                            f"{urlencode({'workspace_id': str(workspace_id)})}"
                        ),
                        grant_id=str(grant.id),
                        workspace_id=str(workspace_id),
                        sender_label=sender_label,
                        sender_user_id=str(meeting.created_by_user_id),
                        parallel_meeting_href=parallel_href,
                        parallel_meeting_duration_label=parallel_duration_label,
                    )
                    previous = rows.get(meeting.id)
                    if previous is None or rank > previous[1]:
                        rows[meeting.id] = (occurred_at, rank, card)
            finally:
                clear_read_prefetch(source_db)
    return tuple(
        card
        for _, _, card in sorted(
            (rows[meeting_id] for meeting_id in sorted(rows, key=str)),
            key=lambda row: (row[0] is not None, row[0] or datetime.min.replace(tzinfo=UTC)),
            reverse=True,
        )
    )


def _meeting_matches_query(
    meeting: Meeting,
    query: str,
    *,
    source: str | None,
    visible_title_only: bool,
    visible_time_basis: MeetingListTimeBasis,
) -> bool:
    normalized_query = " ".join(query.casefold().split())
    if not normalized_query:
        return True
    visible_title = (
        meeting_list_title(meeting, source=source)
        if visible_title_only
        else safe_title(meeting, source=source)
    )
    if visible_title_only:
        visible_duration = format_duration(meeting.duration_seconds)
        visible_time_value = (
            meeting.updated_at
            if visible_time_basis == "updated"
            else meeting.started_at
        )
        visible_time_label_basis: MeetingListTimeBasis = visible_time_basis
        if (
            visible_time_basis == "meeting"
            and visible_time_value is None
            and source == "manual_upload"
        ):
            visible_time_value = meeting.created_at
            visible_time_label_basis = "upload"
        visible_time = meeting_list_time_label(
            visible_time_value,
            timezone_offset_minutes=meeting.recording_display_timezone_offset_minutes,
            time_basis=visible_time_label_basis,
        )
        candidates = (
            visible_title,
            visible_duration,
            visible_time,
            f"{visible_title} {visible_duration}",
            f"{visible_title} {visible_time}",
            f"{visible_duration} {visible_time}",
            f"{visible_title} {visible_duration} {visible_time}",
        )
    else:
        candidates = (meeting.title, meeting.local_recording_id, visible_title)
    return any(
        normalized_query in " ".join(candidate.casefold().split())
        for candidate in candidates
        if candidate
    )


def _meeting_search_candidate_filter(
    query: str,
    *,
    include_visible_time: bool = False,
    visible_time_basis: MeetingListTimeBasis = "meeting",
):
    normalized_query = " ".join(query.casefold().split())
    if not normalized_query:
        return None

    pattern = _escaped_contains_pattern(normalized_query)
    normalized_title = func.regexp_replace(
        func.btrim(Meeting.title),
        "[[:space:]]+",
        " ",
        "g",
    )
    normalized_local_id = func.regexp_replace(
        func.replace(Meeting.local_recording_id, "_", " "),
        "[[:space:]]+",
        " ",
        "g",
    )
    direct_matches = or_(
        Meeting.title.ilike(pattern, escape="\\"),
        Meeting.local_recording_id.ilike(pattern, escape="\\"),
        func.replace(Meeting.title, "_", " ").ilike(pattern, escape="\\"),
        func.replace(Meeting.local_recording_id, "_", " ").ilike(pattern, escape="\\"),
        normalized_title.ilike(pattern, escape="\\"),
        normalized_local_id.ilike(pattern, escape="\\"),
    )
    display_only_candidates = []
    if not include_visible_time and _query_can_match_generated_recording_title(normalized_query):
        display_only_candidates.append(Meeting.title_source.notin_(AUTHORITATIVE_TITLE_SOURCES))
    if normalized_query in "загруженная запись" or normalized_query in "uploaded recording":
        display_only_candidates.append(
            or_(
                Meeting.title.ilike("manual-upload-%"),
                Meeting.title.ilike("manual_upload_%"),
                Meeting.local_recording_id.ilike("manual-upload-%"),
                Meeting.local_recording_id.ilike("manual_upload_%"),
                exists(
                    select(MediaRevision.id).where(
                        MediaRevision.workspace_id == Meeting.workspace_id,
                        MediaRevision.meeting_id == Meeting.id,
                        MediaRevision.source_kind == MediaRevisionSourceKind.MANUAL_UPLOAD.value,
                    )
                ),
            )
        )
    if include_visible_time:
        display_only_candidates.append(
            _meeting_visible_row_search_expression(
                time_basis=visible_time_basis,
            ).ilike(pattern, escape="\\")
        )
    return or_(direct_matches, *display_only_candidates)


def _meeting_visible_row_search_expression(*, time_basis: MeetingListTimeBasis):
    """Build a SQL-only coarse projection for visible date/duration searches.

    The exact match remains in `_meeting_matches_query`; this expression prevents
    projected-field searches from expanding into per-meeting access/media queries.
    """

    from twobrain_rec_server.domain.languages import current_ui_lang

    is_en = current_ui_lang() == "en"
    upload_fallback = and_(Meeting.started_at.is_(None), _manual_upload_condition())
    timestamp_value = Meeting.updated_at if time_basis == "updated" else _meeting_time_expression()
    localized_timestamp = func.timezone(literal(display_timezone_name()), timestamp_value)
    date_prefix = (
        literal("Updated " if is_en else "Обновлено ")
        if time_basis == "updated"
        else case(
            (upload_fallback, literal("Uploaded " if is_en else "Загружено ")),
            else_=literal(""),
        )
    )
    time_label = case(
        (timestamp_value.is_(None), literal("No date" if is_en else "Без даты")),
        else_=func.concat(
            date_prefix,
            func.to_char(
                localized_timestamp,
                literal("MM/DD/YYYY, HH24:MI" if is_en else "DD.MM.YYYY, HH24:MI"),
            ),
            literal(" (UTC)" if display_timezone_name() == "UTC" else ""),
        ),
    )

    duration_seconds = func.greatest(Meeting.duration_seconds, 0)
    duration_hours = cast(func.floor(duration_seconds / 3600), Integer)
    duration_minutes = cast(func.floor((duration_seconds % 3600) / 60), Integer)
    total_minutes = cast(func.floor(duration_seconds / 60), Integer)
    duration_label = case(
        (
            duration_hours > 0,
            func.concat(
                cast(duration_hours, String),
                literal(" h" if is_en else " ч"),
                case(
                    (
                        duration_minutes > 0,
                        func.concat(
                            literal(" "),
                            cast(duration_minutes, String),
                            literal(" min" if is_en else " мин"),
                        ),
                    ),
                    else_=literal(""),
                ),
            ),
        ),
        (
            total_minutes > 0,
            func.concat(cast(total_minutes, String), literal(" min" if is_en else " мин")),
        ),
        else_=func.concat(cast(duration_seconds, String), literal(" s" if is_en else " с")),
    )

    raw_title = func.nullif(func.btrim(Meeting.title), "")
    title = func.left(raw_title, 500)
    unsafe_title = or_(
        raw_title.op("~*")(
            r"https?://|www\.|[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|"
            r"token=|password|bearer[[:space:]]|(^|[^A-Z0-9])sk-[A-Z0-9_-]{8,}|"
            r"\m([A-Z0-9-]+\.)+[A-Z]{2,}/[^[:space:]<>'\"]+"
        ),
        raw_title.op("~")(r"[[:cntrl:]]"),
    )
    safe_title_value = case((unsafe_title, None), else_=title)
    normalized_title = func.regexp_replace(
        safe_title_value,
        "[[:space:]]+",
        " ",
        "g",
    )
    leaf_title = func.regexp_replace(normalized_title, r"^.*[\\/]", "", "g")
    authoritative_title = case(
        (
            or_(
                normalized_title.like("/%"),
                normalized_title.like("\\%"),
                normalized_title.op("~")(r"^[A-Za-z]:[\\/]"),
            ),
            leaf_title,
        ),
        else_=normalized_title,
    )
    normalized_file_title = func.regexp_replace(
        func.replace(leaf_title, "_", " "),
        "[[:space:]]+",
        " ",
        "g",
    )
    cleaned_file_title = func.regexp_replace(
        normalized_file_title,
        rf"\.({MEDIA_FILENAME_EXTENSION_ALTERNATION})$",
        "",
        "i",
    )
    manual_revision_exists = exists(
        select(MediaRevision.id).where(
            MediaRevision.workspace_id == Meeting.workspace_id,
            MediaRevision.meeting_id == Meeting.id,
            MediaRevision.source_kind == MediaRevisionSourceKind.MANUAL_UPLOAD.value,
        )
    )
    generated_manual_title = safe_title_value.op("~*")(GENERATED_MANUAL_UPLOAD_SQL_RE)
    generated_manual_without_title = and_(
        safe_title_value.is_(None),
        or_(
            Meeting.local_recording_id.op("~*")(GENERATED_MANUAL_UPLOAD_SQL_RE),
            manual_revision_exists,
        ),
    )
    generated_capture_title = and_(
        or_(
            Meeting.title_source.is_(None),
            Meeting.title_source.notin_(AUTHORITATIVE_TITLE_SOURCES),
        ),
        safe_title_value.op("~*")(GENERATED_CAPTURE_TITLE_SQL_RE),
    )
    fallback_looking_title = and_(
        or_(
            Meeting.title_source.is_(None),
            Meeting.title_source.notin_(AUTHORITATIVE_TITLE_SOURCES),
        ),
        safe_title_value == "Запись без названия",
    )
    visible_title = case(
        (
            and_(
                Meeting.title_source.in_(AUTHORITATIVE_TITLE_SOURCES),
                safe_title_value.is_not(None),
            ),
            authoritative_title,
        ),
        (
            or_(generated_manual_title, generated_manual_without_title),
            literal("Uploaded recording" if is_en else "Загруженная запись"),
        ),
        (
            or_(safe_title_value.is_(None), generated_capture_title, fallback_looking_title),
            literal("Recording" if is_en else "Запись"),
        ),
        (
            safe_title_value.op("~*")(rf"\.({MEDIA_FILENAME_EXTENSION_ALTERNATION})$"),
            func.coalesce(
                func.nullif(func.btrim(cleaned_file_title), ""),
                literal("Uploaded recording" if is_en else "Загруженная запись"),
            ),
        ),
        else_=normalized_title,
    )
    return func.concat(
        visible_title,
        literal(" "),
        duration_label,
        literal(" "),
        time_label,
        literal(" | "),
        visible_title,
        literal(" "),
        time_label,
        literal(" | "),
        duration_label,
        literal(" "),
        time_label,
    )


def _escaped_contains_pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _query_can_match_generated_recording_title(normalized_query: str) -> bool:
    if (
        normalized_query in "запись без названия"
        or normalized_query.startswith("запись")
        or normalized_query in "untitled recording"
        or normalized_query.startswith("recording")
    ):
        return True
    if any(fragment in normalized_query for fragment in GENERATED_TITLE_MONTH_FRAGMENTS):
        return True
    if any(character.isdigit() for character in normalized_query):
        return True
    return "," in normalized_query or ":" in normalized_query


def _upload_progress_state(
    session: UploadSession | None, uploaded: int
) -> MeetingUploadProgressState | None:
    if session is None:
        return None
    status = str(session.status)
    active_statuses = {
        UploadSessionStatus.PENDING.value,
        UploadSessionStatus.UPLOADING.value,
        UploadSessionStatus.RETRYING.value,
        UploadSessionStatus.FINALIZING.value,
    }
    is_active = status in active_statuses
    if not is_active and status == UploadSessionStatus.FINALIZED.value:
        return None

    total = _expected_upload_total_bytes(session.expected_track_sizes)
    progress_percent = None
    if is_active and total > 0:
        progress_percent = max(0, min(100, round((uploaded / total) * 100)))
    return MeetingUploadProgressState(
        status=status,
        label=_upload_progress_label(status),
        uploaded_bytes=max(0, uploaded),
        total_bytes=max(0, total),
        progress_percent=progress_percent,
        is_active=is_active,
    )


async def batch_latest_upload_progress(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_ids: Iterable[UUID],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, UploadSession | None]:
    """Batch variant of `_latest_upload_progress` for a set of meetings."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    meeting_ids = list(dict.fromkeys(meeting_ids))
    sessions: dict[UUID, UploadSession | None] = {meeting_id: None for meeting_id in meeting_ids}
    if meeting_ids:
        rows = await db.scalars(
            select(UploadSession)
            .where(
                UploadSession.workspace_id == workspace_id,
                UploadSession.meeting_id.in_(meeting_ids),
            )
            .distinct(UploadSession.meeting_id)
            .order_by(
                UploadSession.meeting_id,
                UploadSession.created_at.desc(),
                UploadSession.id.desc(),
            )
        )
        for row in rows:
            sessions[row.meeting_id] = row
    # The single helper computes accepted part bytes for every session that is
    # not finalized; finalized sessions return before the sum.
    pending_session_ids = [
        session.id
        for session in sessions.values()
        if session is not None and str(session.status) != UploadSessionStatus.FINALIZED.value
    ]
    part_bytes: dict[UUID, int] = {}
    if pending_session_ids:
        rows = await db.execute(
            select(
                UploadPart.upload_session_id,
                func.coalesce(func.sum(UploadPart.byte_length), 0),
            )
            .where(
                UploadPart.upload_session_id.in_(pending_session_ids),
                UploadPart.status == "accepted",
            )
            .group_by(UploadPart.upload_session_id)
        )
        part_bytes = {session_id: int(total or 0) for session_id, total in rows}
    if prefetch is not None:
        prefetch.upload_sessions.update(sessions)
        prefetch.upload_part_bytes.update(part_bytes)
    return sessions


async def _latest_upload_progress(
    db: AsyncSession, meeting: Meeting
) -> MeetingUploadProgressState | None:
    prefetch = active_read_prefetch(db)
    if prefetch is not None and meeting.id in prefetch.upload_sessions:
        session = prefetch.upload_sessions[meeting.id]
        if session is None:
            return None
        return _upload_progress_state(session, prefetch.upload_part_bytes.get(session.id, 0))
    session = await db.scalar(
        select(UploadSession)
        .where(
            UploadSession.workspace_id == meeting.workspace_id,
            UploadSession.meeting_id == meeting.id,
        )
        .order_by(UploadSession.created_at.desc())
        .limit(1)
    )
    if session is None:
        return None
    uploaded = int(
        await db.scalar(
            select(func.coalesce(func.sum(UploadPart.byte_length), 0)).where(
                UploadPart.upload_session_id == session.id,
                UploadPart.status == "accepted",
            )
        )
        or 0
    )
    return _upload_progress_state(session, uploaded)


def _expected_upload_total_bytes(expected_track_sizes: object) -> int:
    if not isinstance(expected_track_sizes, dict):
        return 0
    total = 0
    for value in expected_track_sizes.values():
        if isinstance(value, int | float):
            total += max(0, int(value))
    return total


def _upload_progress_label(status: str) -> str:
    if status in {
        UploadSessionStatus.PENDING.value,
        UploadSessionStatus.UPLOADING.value,
        UploadSessionStatus.RETRYING.value,
        UploadSessionStatus.FINALIZING.value,
    }:
        return t("Отправляем", "Uploading")
    if status in {
        UploadSessionStatus.FAILED.value,
        UploadSessionStatus.ABORTED.value,
        UploadSessionStatus.EXPIRED.value,
    }:
        return t("Нужна помощь", "Needs attention")
    if status == UploadSessionStatus.DEGRADED.value:
        return t("Готово с замечаниями", "Ready with notes")
    return t("Готово", "Ready")


@contextmanager
def _meeting_review_read_scope(db: AsyncSession):
    previous = active_read_prefetch(db)
    clear_read_prefetch(db)
    try:
        yield
    finally:
        clear_read_prefetch(db)
        if previous is not None:
            install_read_prefetch(db, previous)


@lru_cache(maxsize=4)
def _meeting_review_prefetch_query(has_template_key: bool, has_source_result: bool):
    """Reuse only the SQL structure. Each snapshot supplies its own values."""
    workspace_id = bindparam("review_workspace_id", type_=Workspace.id.type)
    meeting_id = bindparam("review_meeting_id", type_=Meeting.id.type)
    viewer_user_id = bindparam("review_viewer_user_id", type_=UserIdentity.id.type)

    def one(model, query):
        return aliased(model, query.limit(1).lateral())

    revision = one(MediaRevision, select(MediaRevision).where(
        MediaRevision.workspace_id == workspace_id, MediaRevision.meeting_id == meeting_id,
        MediaRevision.status == "accepted", MediaRevision.immutable.is_(True),
    ).order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc()))
    workflow = one(ProcessingWorkflow, select(ProcessingWorkflow).where(
        ProcessingWorkflow.workspace_id == workspace_id,
        ProcessingWorkflow.meeting_id == meeting_id,
        ProcessingWorkflow.media_revision_id.is_not_distinct_from(revision.id),
    ).order_by(ProcessingWorkflow.attempt_ordinal.desc(), ProcessingWorkflow.created_at.desc(), ProcessingWorkflow.id.desc()))
    result_query = effective_processing_result_query(
        workspace_id=workspace_id, meeting_id=meeting_id, media_revision_id=revision.id,
    )
    result = one(ProcessingResult, result_query.order_by(None).order_by(
        ProcessingWorkflow.attempt_ordinal.desc(), nullslast(ProcessingResult.imported_at.desc()),
        ProcessingResult.result_version.desc(), ProcessingResult.created_at.desc(),
        ProcessingResult.id.desc(),
    ))
    effective = one(ProcessingResult, result_query)
    default_slot = one(MeetingSummarySlot, select(MeetingSummarySlot).where(
        MeetingSummarySlot.workspace_id == workspace_id,
        MeetingSummarySlot.meeting_id == meeting_id,
        MeetingSummarySlot.is_meeting_default.is_(True),
    ))
    rows = {"revision": revision, "workflow": workflow, "result": result,
            "effective": effective, "default_slot": default_slot}
    slots = {"default": default_slot}
    if has_template_key:
        template_key = bindparam("review_template_key", type_=MeetingSummarySlot.template_key.type)
        selected_slot = one(MeetingSummarySlot, select(MeetingSummarySlot).where(
            MeetingSummarySlot.workspace_id == workspace_id,
            MeetingSummarySlot.meeting_id == meeting_id,
            MeetingSummarySlot.template_key == template_key,
        ))
        rows["selected_slot"] = slots["selected"] = selected_slot
    outcome_models = []
    for prefix, slot in slots.items():
        outcome = one(MeetingOutcomeSet, select(MeetingOutcomeSet).where(
            MeetingOutcomeSet.workspace_id == workspace_id,
            MeetingOutcomeSet.meeting_id == meeting_id,
            MeetingOutcomeSet.id == slot.current_outcome_set_id,
            MeetingOutcomeSet.lifecycle_state == "active",
        ))
        outcome_result = one(ProcessingResult, select(ProcessingResult).where(
            ProcessingResult.workspace_id == workspace_id,
            ProcessingResult.meeting_id == meeting_id,
            ProcessingResult.id == outcome.processing_result_id,
            ProcessingResult.status == "imported",
        ))
        template = one(SummaryTemplate, select(SummaryTemplate).where(
            SummaryTemplate.workspace_id == workspace_id,
            SummaryTemplate.id == outcome.template_id,
        ))
        rows.update({prefix + "_outcome": outcome, prefix + "_outcome_result": outcome_result,
                     prefix + "_template": template})
        outcome_models.append(outcome)
    default_outcome = outcome_models[0]
    accepted = one(MediaRevision, select(MediaRevision).where(
        MediaRevision.workspace_id == workspace_id, MediaRevision.meeting_id == meeting_id,
        MediaRevision.status == "accepted",
        or_(default_slot.current_outcome_set_id.is_(None), and_(
            MediaRevision.id == default_outcome.media_revision_id,
            MediaRevision.immutable.is_(True),
        )),
    ).order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc()))
    policy = one(MeetingArtifactPolicy, select(MeetingArtifactPolicy).where(
        MeetingArtifactPolicy.workspace_id == workspace_id,
        MeetingArtifactPolicy.meeting_id == meeting_id,
    ))
    normalization = one(PlaybackNormalizationJob, select(PlaybackNormalizationJob).where(
        PlaybackNormalizationJob.workspace_id == workspace_id,
        PlaybackNormalizationJob.meeting_id == meeting_id,
        PlaybackNormalizationJob.media_revision_id == accepted.id,
        PlaybackNormalizationJob.profile_version == CANONICAL_PROFILE_VERSION,
    ))
    canonical = one(TrackArtifact, select(TrackArtifact).where(
        TrackArtifact.workspace_id == workspace_id,
        TrackArtifact.meeting_id == meeting_id,
        TrackArtifact.media_revision_id == accepted.id,
        TrackArtifact.id == normalization.canonical_track_artifact_id,
    ))
    archive = select(UploadSession.archive_audio).where(
        UploadSession.workspace_id == workspace_id, UploadSession.meeting_id == meeting_id,
        UploadSession.media_revision_id == accepted.id, UploadSession.status == "finalized",
    ).order_by(UploadSession.created_at.desc(), UploadSession.id.desc()).limit(1).lateral()
    calendar = one(RecordingCalendarContextLink, select(RecordingCalendarContextLink).where(
        RecordingCalendarContextLink.workspace_id == workspace_id,
        RecordingCalendarContextLink.meeting_id == meeting_id,
    ))
    dependency = one(ProcessingDependencyState, select(ProcessingDependencyState).where(
        ProcessingDependencyState.workspace_id == workspace_id,
        ProcessingDependencyState.meeting_id == meeting_id,
    ).order_by(ProcessingDependencyState.updated_at.desc(), ProcessingDependencyState.id.desc()))
    personal_default = one(SummaryTemplate, select(SummaryTemplate).where(
        SummaryTemplate.workspace_id == workspace_id,
        SummaryTemplate.id == Workspace.default_summary_template_id,
        SummaryTemplate.owner_user_id == viewer_user_id,
        SummaryTemplate.template_key == Workspace.default_summary_template_key,
        SummaryTemplate.version == Workspace.default_summary_template_version,
        SummaryTemplate.status == "active",
    ))
    attempt_key = (func.coalesce(func.nullif(template_key, ""), default_slot.template_key)
                   if has_template_key else default_slot.template_key)
    attempt_result_id = (bindparam("review_source_result_id", type_=ProcessingResult.id.type)
                         if has_source_result else result.id)
    attempt = one(MeetingOutcomeGenerationAttempt, select(MeetingOutcomeGenerationAttempt).where(
        MeetingOutcomeGenerationAttempt.workspace_id == workspace_id,
        MeetingOutcomeGenerationAttempt.meeting_id == meeting_id,
        MeetingOutcomeGenerationAttempt.template_key == attempt_key,
        MeetingOutcomeGenerationAttempt.processing_result_id == attempt_result_id,
        MeetingOutcomeGenerationAttempt.media_revision_id == revision.id,
    ).order_by(MeetingOutcomeGenerationAttempt.created_at.desc(), MeetingOutcomeGenerationAttempt.id.desc()))
    rows.update({"accepted": accepted, "policy": policy, "normalization": normalization,
                 "canonical": canonical, "calendar": calendar,
                 "dependency": dependency, "personal_default": personal_default, "attempt": attempt})
    query = select(Workspace, *rows.values(), archive.c.archive_audio).select_from(Workspace).where(
        Workspace.id == workspace_id
    )
    for model in rows.values():
        query = query.outerjoin(model, true())
    query = query.outerjoin(archive, true())
    return query.execution_options(populate_existing=True), tuple(rows)


async def _prefetch_meeting_review_reads(
    db: AsyncSession,
    *,
    meeting: Meeting,
    viewer_user_id: UUID,
    selected_summary_template_key: str | None,
    source_result_id: UUID | None,
) -> CabinetReadPrefetch:
    """One row of bounded single-meeting reads; collections stay separate."""
    workspace_id, meeting_id = meeting.workspace_id, meeting.id
    query, row_names = _meeting_review_prefetch_query(
        selected_summary_template_key is not None, source_result_id is not None,
    )
    params = {
        "review_workspace_id": workspace_id,
        "review_meeting_id": meeting_id,
        "review_viewer_user_id": viewer_user_id,
        "review_template_key": selected_summary_template_key,
        "review_source_result_id": source_result_id,
    }
    loaded = (await db.execute(query, params)).one()
    workspace, *values, archive_audio = loaded
    data = dict(zip(row_names, values, strict=True))
    prefetch = CabinetReadPrefetch(workspace_id=workspace_id, viewer_user_id=viewer_user_id,
                                  cache_access=False)
    install_read_prefetch(db, prefetch)
    prefetch.workspaces[workspace_id] = workspace
    prefetch.dependencies[meeting_id] = data["dependency"]
    for prefix, key in (("default", None), ("selected", selected_summary_template_key)):
        if prefix == "selected" and selected_summary_template_key is None:
            continue
        slot, outcome, outcome_result = (data[prefix + suffix] for suffix in
                                         ("_slot", "_outcome", "_outcome_result"))
        prefetch.summary_slots[(meeting_id, key)] = slot
        prefetch.outcome_candidates[(meeting_id, key)] = (slot, outcome, outcome_result)
        resolved = await current_outcome_set(db, workspace_id=workspace_id,
                                            meeting_id=meeting_id, processing_result_id=None,
                                            template_key=key)
        prefetch.outcome_resolutions[(meeting_id, key)] = (
            (resolved, outcome_result) if resolved is not None else None
        )
        if slot is not None and slot.current_outcome_set_id is not None:
            prefetch.pinned_outcomes[(meeting_id, slot.current_outcome_set_id)] = resolved
        template = data[prefix + "_template"]
        if outcome is not None and outcome.template_id is not None:
            prefetch.summary_templates[outcome.template_id] = template
    if workspace.default_summary_template_id is not None:
        prefetch.summary_templates.setdefault(workspace.default_summary_template_id, data["personal_default"])
    latest = data["revision"]
    pair = (meeting_id, latest.id if latest is not None else None)
    prefetch.media_revisions[meeting_id] = latest
    prefetch.workflows[pair] = data["workflow"]
    prefetch.results[pair] = data["result"]
    prefetch.effective_results[meeting_id] = data["effective"]
    accepted_row = data["accepted"]
    default = data["default_slot"]
    if (default is not None and default.current_outcome_set_id is not None
            and prefetch.outcome_resolutions[(meeting_id, None)] is None):
        accepted_row = None
    prefetch.accepted_media_revisions[meeting_id] = accepted_row
    prefetch.artifact_policies[meeting_id] = (
        data["policy"] if data["policy"] is not None
        else _default_artifact_policy(workspace_id, meeting_id)
    )
    prefetch.calendar_links[meeting_id] = data["calendar"]
    if accepted_row is not None:
        accepted_pair = (meeting_id, accepted_row.id)
        prefetch.archive_audio[accepted_pair] = True if archive_audio is None else archive_audio
        job = data["normalization"]
        prefetch.normalization_jobs[accepted_pair] = job
        if job is not None:
            prefetch.canonical_artifacts[job.id] = _validate_canonical_artifact(job, data["canonical"])
    selected_result = data["result"]
    if source_result_id is None and selected_result is not None:
        slot = prefetch.summary_slots[(meeting_id, selected_summary_template_key)]
        key = selected_summary_template_key or (slot.template_key if slot is not None else None)
        if key is not None:
            prefetch.summary_attempts[(meeting_id, key, selected_result.id,
                                       selected_result.media_revision_id)] = data["attempt"]
    return prefetch


async def get_cabinet_meeting_review(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    viewer_user_id: UUID,
    selected_summary_template_key: str | None = None,
    source_result_id: UUID | None = None,
    storage: object | None = None,
    include_calendar_correction_candidates: bool = False,
    external_invitations_enabled: bool = False,
    invitation_encryption_key: bytes | None = None,
    recipient_proof: ShareRecipientAccessProof | None = None,
    result_view_selection: dict | None = None,
    lock_for_result_view: bool = False,
) -> MeetingReviewResponse | None:
    if result_view_selection is not None:
        result_view_selection.clear()
    with _meeting_review_read_scope(db):
        if lock_for_result_view:
            meeting = await lock_meeting_fence(db, workspace_id=workspace_id, meeting_id=meeting_id)
        else:
            meeting = await db.scalar(
                select(Meeting).where(
                    Meeting.workspace_id == workspace_id,
                    Meeting.id == meeting_id,
                )
            )
        if meeting is None or (lock_for_result_view and (
            meeting.created_by_user_id != viewer_user_id
            or meeting.deletion_state != "none"
            or meeting.deleted_at is not None
            or meeting.deletion_requested_at is not None
        )):
            return None
        decision = await decide_meeting_access(
            db,
            meeting,
            workspace_id=workspace_id,
            viewer_user_id=viewer_user_id,
            recipient_proof=recipient_proof,
        )
        if not decision.can_view:
            return None
        prefetch = await _prefetch_meeting_review_reads(
            db, meeting=meeting, viewer_user_id=viewer_user_id,
            selected_summary_template_key=selected_summary_template_key, source_result_id=source_result_id,
        )
        media_revision = await _latest_media_revision(
            db, workspace_id=workspace_id, meeting_id=meeting_id
        )
        media_revision_id = media_revision.id if media_revision is not None else None
        workflow = await _latest_workflow(
            db,
            workspace_id=workspace_id,
            meeting_id=meeting_id,
            media_revision_id=media_revision_id,
        )
        result = await _latest_result(
            db,
            workspace_id=workspace_id,
            meeting_id=meeting_id,
            media_revision_id=media_revision_id,
        )
        if source_result_id is not None:
            if not decision.can_view_full_meeting:
                return None
            # Keep playback on the same audio revision. A deleted/replaced recording
            # must never resolve an old source link against different audio.
            result = await db.scalar(select(ProcessingResult).where(
                ProcessingResult.id == source_result_id,
                ProcessingResult.workspace_id == workspace_id,
                ProcessingResult.meeting_id == meeting_id,
                ProcessingResult.media_revision_id == media_revision_id,
                ProcessingResult.status == "imported",
            ))
            if result is None:
                return None
        transcript_segments: list[TranscriptSegment] = []
        diarization_segments: list[DiarizationSegment] = []
        if result is not None:
            transcript_segments = (
                await db.scalars(
                    select(TranscriptSegment)
                    .where(
                        TranscriptSegment.workspace_id == workspace_id,
                        TranscriptSegment.meeting_id == meeting_id,
                        TranscriptSegment.processing_result_id == result.id,
                    )
                    .order_by(TranscriptSegment.sequence.asc(), TranscriptSegment.start_seconds.asc())
                )
            ).all()
            diarization_segments = (
                await db.scalars(
                    select(DiarizationSegment)
                    .where(
                        DiarizationSegment.workspace_id == workspace_id,
                        DiarizationSegment.meeting_id == meeting_id,
                        DiarizationSegment.processing_result_id == result.id,
                    )
                    .order_by(DiarizationSegment.sequence.asc(), DiarizationSegment.start_seconds.asc())
                )
            ).all()
        if prefetch is not None and result is not None:
            prefetch.result_media_presence[result.id] = bool(transcript_segments and diarization_segments)
        speaker_names = speaker_names_for_result(
            (
                await db.scalars(
                    select(MeetingSpeakerName).where(
                        MeetingSpeakerName.workspace_id == workspace_id,
                        MeetingSpeakerName.meeting_id == meeting_id,
                    )
                )
            ).all(),
            result_imported_at=result.imported_at if result is not None else None,
        )
        outcome_set = None
        if selected_summary_template_key:
            outcome_set = await _current_outcome_set(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting_id,
                processing_result_id=None,
                template_key=selected_summary_template_key,
            )
        if outcome_set is None:
            outcome_set = await _current_outcome_set(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting_id,
                # The default slot is the summary's revision fence.  The transcript
                # may already have a newer imported result; passing that result ID
                # here would make a valid last-known-good summary disappear.
                processing_result_id=None,
            )
        outcome_template_name = None
        if outcome_set is not None and outcome_set.template_id is not None:
            outcome_template = (
                prefetch.summary_templates.get(outcome_set.template_id) if prefetch is not None
                else await db.scalar(
                select(SummaryTemplate).where(
                    SummaryTemplate.workspace_id == workspace_id,
                    SummaryTemplate.id == outcome_set.template_id,
                )
            ))
            outcome_template_name = outcome_template.name if outcome_template is not None else None
        default_summary_template_key = "graf-auto-v1"
        default_summary_template_name = None
        workspace = (prefetch.workspaces[workspace_id] if prefetch is not None
                     else await db.scalar(select(Workspace).where(Workspace.id == workspace_id)))
        if workspace is not None:
            default_definition = built_in_template_for_version(
                workspace.default_summary_template_key,
                workspace.default_summary_template_version,
            )
            if workspace.default_summary_template_id is None and default_definition is not None:
                default_summary_template_key = default_definition.key
            elif workspace.default_summary_template_id is not None:
                personal_default = (prefetch.summary_templates.get(workspace.default_summary_template_id)
                                    if prefetch is not None else await db.scalar(
                    select(SummaryTemplate).where(
                        SummaryTemplate.workspace_id == workspace_id,
                        SummaryTemplate.id == workspace.default_summary_template_id,
                        SummaryTemplate.owner_user_id == viewer_user_id,
                        SummaryTemplate.template_key == workspace.default_summary_template_key,
                        SummaryTemplate.version == workspace.default_summary_template_version,
                        SummaryTemplate.status == "active",
                    )
                ))
                if (personal_default is not None
                    and personal_default.owner_user_id == viewer_user_id
                    and personal_default.template_key == workspace.default_summary_template_key
                    and personal_default.version == workspace.default_summary_template_version
                    and personal_default.status == "active"):
                    default_summary_template_key = personal_default.template_key
                    default_summary_template_name = personal_default.name
        if selected_summary_template_key:
            default_summary_template_key = selected_summary_template_key
        dependency = (prefetch.dependencies[meeting_id] if prefetch is not None else await db.scalar(
            select(ProcessingDependencyState)
            .where(
                ProcessingDependencyState.workspace_id == workspace_id,
                ProcessingDependencyState.meeting_id == meeting_id,
            )
            .order_by(ProcessingDependencyState.updated_at.desc())
        ))
        calendar_context = await _calendar_context_link(
            db,
            workspace_id=workspace_id,
            meeting_id=meeting_id,
        )
        calendar_context_detail = await get_meeting_calendar_context_read_model(
            db,
            workspace_id=workspace_id,
            viewer_user_id=viewer_user_id,
            meeting_id=meeting_id,
            recipient_proof=recipient_proof,
        )
        if include_calendar_correction_candidates and calendar_context_detail.can_change:
            correction_candidates = await list_owner_context_correction_candidates(
                db,
                workspace_id=workspace_id,
                owner_user_id=viewer_user_id,
                meeting_id=meeting_id,
            )
            calendar_context_detail = calendar_context_detail.model_copy(
                update={
                    "candidate_count": len(correction_candidates),
                    "candidates": correction_candidates,
                }
            )
        reprocess_available = bool(
            source_result_id is None
            and decision.state == "owner"
            and result_is_complete(result)
            and media_revision is not None
            and await load_processing_source(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting_id,
                media_revision_id=media_revision.id,
            )
            is not None
        )
        response = build_review_response(
            meeting,
            summary_progress_state=await summary_progress(
                db, meeting=meeting, result=result, template_key=selected_summary_template_key,
            ),
            media_revision=media_revision,
            result=result,
            workflow=workflow,
            transcript_segments=transcript_segments,
            diarization_segments=diarization_segments,
            dependency=dependency,
            access=decision.to_schema(),
            share=await share_panel_state(
                db,
                meeting,
                decision,
                external_invitations_enabled=external_invitations_enabled,
                invitation_encryption_key=invitation_encryption_key,
            ),
            artifacts=await artifact_egress_states(db, meeting=meeting, access=decision, result=result),
            content_exports=await content_export_capabilities(
                db,
                meeting=meeting,
                access=decision,
                result=result,
                pinned_summary_revision=(
                    (selected_summary_template_key, outcome_set.id)
                    if selected_summary_template_key
                    and outcome_set is not None
                    and outcome_set.template_key == selected_summary_template_key
                    else None
                ),
            ),
            review_playback=await review_playback_state(
                db,
                meeting=meeting,
                access=decision,
                storage=storage,
            ),
            calendar_roster=await _calendar_roster_state(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting_id,
                link=calendar_context,
            ),
            calendar_context=calendar_context,
            calendar_context_detail=calendar_context_detail,
            activity=await _meeting_activity_response(
                db,
                workspace_id=workspace_id,
                meeting_id=meeting_id,
                viewer_user_id=viewer_user_id,
            ),
            outcome_set=outcome_set,
            outcome_template_name=outcome_template_name,
            default_summary_template_key=default_summary_template_key,
            default_summary_template_name=default_summary_template_name,
            outcome_items=await load_outcome_items(db, outcome_set=outcome_set),
            speaker_names=speaker_names,
            can_rename_speakers=source_result_id is None and (decision.state == "owner" or decision.can_edit or decision.role in {"owner", "admin"}),
            reprocess_available=reprocess_available,
        )

        if result_view_selection is not None and media_revision is not None:
            from twobrain_rec_server.cabinet.result_visibility import ResultViewRenderSelection
            from twobrain_rec_server.ingest.media_revisions import source_fingerprint_for_revision

            try:
                fingerprint = source_fingerprint_for_revision(media_revision)
            except ValueError:
                fingerprint = None
            if fingerprint is not None:
                outcome_reference = None
                for pair in prefetch.outcome_resolutions.values():
                    if pair is not None and outcome_set is not None and pair[0].id == outcome_set.id:
                        resolved, pinned = pair
                        if pinned is not None:
                            outcome_reference = (resolved.id, pinned.id, pinned.result_version)
                        break
                result_view_selection["selection"] = ResultViewRenderSelection(
                    owner_id=meeting.created_by_user_id, workspace_id=meeting.workspace_id,
                    meeting_id=meeting.id, media_revision_id=media_revision.id,
                    source_fingerprint=fingerprint, deletion_epoch=meeting.deletion_epoch,
                    transcript=(result.id, result.result_version) if result is not None else None,
                    outcome=outcome_reference,
                )
        return response


async def _meeting_activity_response(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    viewer_user_id: UUID,
) -> MeetingActivityResponse:
    base = await activity_response(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        viewer_user_id=viewer_user_id,
    )
    calendar_items = [
        MeetingActivityItem(
            event_id=projection.event_id,
            event_type=projection.event_type,
            actor_label=("You" if projection.actor_user_id == viewer_user_id else "User"),
            artifact_class=None,
            outcome="completed",
            reason=projection.reason,
            created_at=projection.created_at,
        )
        for projection in await calendar_context_activity_projections(
            db,
            workspace_id=workspace_id,
            meeting_id=meeting_id,
        )
    ]
    items = sorted(
        [*base.items, *calendar_items],
        key=lambda item: (item.created_at, str(item.event_id)),
        reverse=True,
    )[:50]
    return MeetingActivityResponse(
        meeting_id=meeting_id,
        redaction_state="metadata_only",
        items=items,
    )


async def batch_calendar_context_links(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_ids: Iterable[UUID],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, RecordingCalendarContextLink | None]:
    """Batch variant of `_calendar_context_link` for a set of meetings."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    meeting_ids = list(dict.fromkeys(meeting_ids))
    result: dict[UUID, RecordingCalendarContextLink | None] = {
        meeting_id: None for meeting_id in meeting_ids
    }
    if meeting_ids:
        rows = await db.scalars(
            select(RecordingCalendarContextLink).where(
                RecordingCalendarContextLink.workspace_id == workspace_id,
                RecordingCalendarContextLink.meeting_id.in_(meeting_ids),
            )
        )
        for row in rows:
            result[row.meeting_id] = row
    if prefetch is not None:
        prefetch.calendar_links.update(result)
    return result


async def _calendar_context_link(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
) -> RecordingCalendarContextLink | None:
    prefetch = active_read_prefetch(db)
    if prefetch is not None and meeting_id in prefetch.calendar_links:
        return prefetch.calendar_links[meeting_id]
    return await db.scalar(
        select(RecordingCalendarContextLink).where(
            RecordingCalendarContextLink.workspace_id == workspace_id,
            RecordingCalendarContextLink.meeting_id == meeting_id,
        )
    )


async def get_meeting_calendar_context_read_model(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    viewer_user_id: UUID,
    meeting_id: UUID,
    recipient_proof: ShareRecipientAccessProof | None = None,
) -> MeetingCalendarContextResponse:
    """Return current context plus one independently authorized series pointer."""

    response = await get_meeting_calendar_context_response(
        db,
        workspace_id=workspace_id,
        viewer_user_id=viewer_user_id,
        meeting_id=meeting_id,
        recipient_proof=recipient_proof,
    )
    current_link = await _calendar_context_link(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
    )
    previous = await _previous_recurring_meeting(
        db,
        workspace_id=workspace_id,
        viewer_user_id=viewer_user_id,
        meeting_id=meeting_id,
        current_link=current_link,
        recipient_proof=recipient_proof,
    )
    return response.model_copy(update={"previous_recurring_meeting": previous})


def _previous_recurring_candidate_ready(
    current_link: RecordingCalendarContextLink | None,
) -> bool:
    return bool(
        current_link is not None
        and current_link.context_state in {"matched_auto", "matched_user"}
        and current_link.recurring_series_key_sha256 is not None
        and current_link.matched_event_starts_at is not None
    )


async def batch_previous_recurring_links(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    current_links: dict[UUID, RecordingCalendarContextLink | None],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, tuple[RecordingCalendarContextLink, Meeting] | None]:
    """Batch variant of the candidate lookup in `_previous_recurring_meeting`.

    Candidates are limited to the recurring series keys present on the page, so
    the read stays bounded by the listed meetings and fenced by `workspace_id`.
    """
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    result: dict[UUID, tuple[RecordingCalendarContextLink, Meeting] | None] = {
        meeting_id: None for meeting_id in current_links
    }
    series_keys = {
        link.recurring_series_key_sha256
        for link in current_links.values()
        if _previous_recurring_candidate_ready(link)
    }
    series_keys.discard(None)
    if series_keys:
        # One predecessor per current meeting, in one query.
        #
        # Selecting every link of every series on the page made the read grow
        # with the history of a series, even though a meeting points at exactly
        # one previous meeting. Asking once per meeting replaced that with one
        # round trip per row. The comparison belongs in the database, so the
        # current meetings are handed to it as a row set and the newest earlier
        # link of the same series is joined back for each of them.
        current_rows = values(
            column("meeting_id", RecordingCalendarContextLink.meeting_id.type),
            column(
                "series_key",
                RecordingCalendarContextLink.recurring_series_key_sha256.type,
            ),
            column(
                "starts_at",
                RecordingCalendarContextLink.matched_event_starts_at.type,
            ),
            name="current_recurring_rows",
        ).data(
            [
                (meeting_id, link.recurring_series_key_sha256, link.matched_event_starts_at)
                for meeting_id, link in current_links.items()
                if _previous_recurring_candidate_ready(link)
            ]
        )
        candidate = (
            select(
                current_rows.c.meeting_id.label("current_meeting_id"),
                RecordingCalendarContextLink.id.label("link_id"),
                func.row_number()
                .over(
                    partition_by=current_rows.c.meeting_id,
                    order_by=(
                        RecordingCalendarContextLink.matched_event_starts_at.desc(),
                        RecordingCalendarContextLink.id.desc(),
                    ),
                )
                .label("predecessor_rank"),
            )
            .join(
                RecordingCalendarContextLink,
                and_(
                    RecordingCalendarContextLink.workspace_id == workspace_id,
                    RecordingCalendarContextLink.context_state.in_(
                        {"matched_auto", "matched_user"}
                    ),
                    RecordingCalendarContextLink.recurring_series_key_sha256
                    == current_rows.c.series_key,
                    RecordingCalendarContextLink.meeting_id != current_rows.c.meeting_id,
                    RecordingCalendarContextLink.matched_event_starts_at.is_not(None),
                    RecordingCalendarContextLink.matched_event_starts_at < current_rows.c.starts_at,
                ),
            )
            .subquery()
        )
        rows = await db.execute(
            select(candidate.c.current_meeting_id, Meeting, RecordingCalendarContextLink)
            .join(RecordingCalendarContextLink, RecordingCalendarContextLink.id == candidate.c.link_id)
            .join(Meeting, Meeting.id == RecordingCalendarContextLink.meeting_id)
            .where(
                Meeting.workspace_id == workspace_id,
                candidate.c.predecessor_rank == 1,
            )
        )
        for current_meeting_id, meeting, link in rows:
            result[current_meeting_id] = (link, meeting)
    if prefetch is not None:
        prefetch.previous_links.update(result)
    return result


async def _previous_recurring_meeting(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    viewer_user_id: UUID,
    meeting_id: UUID,
    current_link: RecordingCalendarContextLink | None,
    recipient_proof: ShareRecipientAccessProof | None = None,
) -> PreviousRecurringMeetingView | None:
    if not _previous_recurring_candidate_ready(current_link):
        return None

    prefetch = active_read_prefetch(db)
    if prefetch is not None and meeting_id in prefetch.previous_links:
        row = prefetch.previous_links[meeting_id]
    else:
        row = (
            await db.execute(
                select(RecordingCalendarContextLink, Meeting)
                .join(
                    Meeting,
                    Meeting.id == RecordingCalendarContextLink.meeting_id,
                )
                .where(
                    RecordingCalendarContextLink.workspace_id == workspace_id,
                    Meeting.workspace_id == workspace_id,
                    RecordingCalendarContextLink.meeting_id != meeting_id,
                    RecordingCalendarContextLink.context_state.in_(
                        {"matched_auto", "matched_user"}
                    ),
                    RecordingCalendarContextLink.recurring_series_key_sha256
                    == current_link.recurring_series_key_sha256,
                    RecordingCalendarContextLink.matched_event_starts_at
                    < current_link.matched_event_starts_at,
                )
                .order_by(
                    RecordingCalendarContextLink.matched_event_starts_at.desc(),
                    RecordingCalendarContextLink.id.desc(),
                )
                .limit(1)
            )
        ).first()
    if row is None:
        return None
    _previous_link, previous_meeting = row
    access = await decide_meeting_access(
        db,
        previous_meeting,
        workspace_id=workspace_id,
        viewer_user_id=viewer_user_id,
        recipient_proof=recipient_proof,
    )
    if not access.can_view or previous_meeting.started_at is None:
        return None

    media_revision = await _latest_media_revision(
        db,
        workspace_id=workspace_id,
        meeting_id=previous_meeting.id,
    )
    result = await _latest_result(
        db,
        workspace_id=workspace_id,
        meeting_id=previous_meeting.id,
        media_revision_id=media_revision.id if media_revision is not None else None,
    )
    outcome_set = await _current_outcome_set(
        db,
        workspace_id=workspace_id,
        meeting_id=previous_meeting.id,
        processing_result_id=result.id if result is not None else None,
    )
    started_at = previous_meeting.started_at
    started_at = (
        started_at.replace(tzinfo=UTC) if started_at.tzinfo is None else started_at.astimezone(UTC)
    )
    return PreviousRecurringMeetingView(
        meeting_id=previous_meeting.id,
        safe_title=safe_title(previous_meeting, include_recording_time=False),
        started_at=started_at,
        readiness_state=previous_recurring_meeting_readiness(
            previous_meeting,
            result=result,
            outcome_set=outcome_set,
        ),
    )


async def _calendar_roster_state(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    link: RecordingCalendarContextLink | None = None,
):
    link = link or await _calendar_context_link(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
    )
    if link is None:
        return None
    from twobrain_rec_server.cabinet.view_models import (
        calendar_roster_snapshot_state,
        calendar_roster_state,
    )

    snapshot = calendar_roster_snapshot_state(link)
    if snapshot is not None:
        return snapshot
    if link.context_state != "legacy_linked" or link.calendar_event_snapshot_id is None:
        return None
    participants = (
        await db.scalars(
            select(CalendarParticipant)
            .where(
                CalendarParticipant.workspace_id == workspace_id,
                CalendarParticipant.calendar_event_snapshot_id == link.calendar_event_snapshot_id,
            )
            .order_by(
                CalendarParticipant.participant_kind.asc(),
                CalendarParticipant.display_name.asc(),
            )
        )
    ).all()
    return calendar_roster_state(participants)


def _manual_upload_condition():
    latest_source = (
        select(MediaRevision.source_kind)
        .where(
            MediaRevision.workspace_id == Meeting.workspace_id,
            MediaRevision.meeting_id == Meeting.id,
            MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
            MediaRevision.immutable.is_(True),
        )
        .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
        .limit(1)
        .correlate(Meeting)
        .scalar_subquery()
    )
    return latest_source == MediaRevisionSourceKind.MANUAL_UPLOAD.value


def _meeting_time_expression():
    return case(
        (and_(Meeting.started_at.is_(None), _manual_upload_condition()), Meeting.created_at),
        else_=Meeting.started_at,
    )


def _apply_sort(query: Select[tuple[Meeting]], sort: str) -> Select[tuple[Meeting]]:
    meeting_time = _meeting_time_expression()
    sorters = {
        "updated_desc": nullslast(desc(Meeting.updated_at)),
        "updated_asc": nullslast(asc(Meeting.updated_at)),
        "started_desc": nullslast(desc(meeting_time)),
        "started_asc": nullslast(asc(meeting_time)),
        "duration_desc": desc(Meeting.duration_seconds),
        "duration_asc": asc(Meeting.duration_seconds),
    }
    if sort == "title_asc":
        return query.order_by(Meeting.id.asc())
    return query.order_by(sorters.get(sort, nullslast(desc(meeting_time))), Meeting.id.asc())


async def batch_latest_workflows(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    pairs: Iterable[tuple[UUID, UUID | None]],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[tuple[UUID, UUID | None], ProcessingWorkflow | None]:
    """Batch variant of `_latest_workflow` for a set of (meeting, revision) pairs."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    result: dict[tuple[UUID, UUID | None], ProcessingWorkflow | None] = {
        (meeting_id, media_revision_id): None for meeting_id, media_revision_id in pairs
    }
    if result:
        # Ask only for the revision pairs the caller needs. Filtering by meeting
        # alone would read one workflow for every historical revision of every
        # listed meeting, even though a page renders only its current revision.
        requested_revision_ids = {
            media_revision_id for _, media_revision_id in result if media_revision_id is not None
        }
        rows = await db.scalars(
            select(ProcessingWorkflow)
            .where(
                ProcessingWorkflow.workspace_id == workspace_id,
                ProcessingWorkflow.meeting_id.in_({meeting_id for meeting_id, _ in result}),
                ProcessingWorkflow.media_revision_id.in_(requested_revision_ids),
            )
            .distinct(ProcessingWorkflow.meeting_id, ProcessingWorkflow.media_revision_id)
            .order_by(
                ProcessingWorkflow.meeting_id,
                ProcessingWorkflow.media_revision_id,
                ProcessingWorkflow.attempt_ordinal.desc(),
                ProcessingWorkflow.created_at.desc(),
                ProcessingWorkflow.id.desc(),
            )
        )
        for row in rows:
            key = (row.meeting_id, row.media_revision_id)
            if key in result:
                result[key] = row
    if prefetch is not None:
        prefetch.workflows.update(result)
    return result


async def _latest_workflow(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    media_revision_id: UUID | None = None,
) -> ProcessingWorkflow | None:
    prefetch = active_read_prefetch(db)
    cache_key = (meeting_id, media_revision_id)
    if prefetch is not None and cache_key in prefetch.workflows:
        return prefetch.workflows[cache_key]
    query = select(ProcessingWorkflow).where(
        ProcessingWorkflow.workspace_id == workspace_id,
        ProcessingWorkflow.meeting_id == meeting_id,
    )
    query = query.where(
        ProcessingWorkflow.media_revision_id == media_revision_id
        if media_revision_id is not None
        else ProcessingWorkflow.media_revision_id.is_(None)
    )
    return await db.scalar(
        query.order_by(
            ProcessingWorkflow.attempt_ordinal.desc(),
            ProcessingWorkflow.created_at.desc(),
        )
    )


async def batch_latest_results(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    pairs: Iterable[tuple[UUID, UUID | None]],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[tuple[UUID, UUID | None], ProcessingResult | None]:
    """Batch variant of `_latest_result` for a set of (meeting, revision) pairs."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    result: dict[tuple[UUID, UUID | None], ProcessingResult | None] = {
        pair: None for pair in pairs
    }
    # A missing revision is intentionally an empty result set in the single
    # helper, so only real revisions participate in the batch query.
    revision_pairs = [pair for pair in result if pair[1] is not None]
    if revision_pairs:
        rows = await db.scalars(
            select(ProcessingResult)
            .join(
                ProcessingWorkflow,
                ProcessingWorkflow.id == ProcessingResult.processing_workflow_id,
            )
            .where(
                ProcessingResult.workspace_id == workspace_id,
                tuple_(ProcessingResult.meeting_id, ProcessingResult.media_revision_id).in_(
                    revision_pairs
                ),
                complete_processing_result_clause(),
            )
            .distinct(ProcessingResult.meeting_id, ProcessingResult.media_revision_id)
            .order_by(
                ProcessingResult.meeting_id,
                ProcessingResult.media_revision_id,
                ProcessingWorkflow.attempt_ordinal.desc(),
                nullslast(ProcessingResult.imported_at.desc()),
                ProcessingResult.result_version.desc(),
                ProcessingResult.created_at.desc(),
                ProcessingResult.id.desc(),
            )
        )
        for row in rows:
            key = (row.meeting_id, row.media_revision_id)
            if key in result:
                result[key] = row
    if prefetch is not None:
        prefetch.results.update(result)
    return result


async def _latest_result(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    media_revision_id: UUID | None = None,
) -> ProcessingResult | None:
    prefetch = active_read_prefetch(db)
    cache_key = (meeting_id, media_revision_id)
    if prefetch is not None and cache_key in prefetch.results:
        return prefetch.results[cache_key]
    query = effective_processing_result_query(
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        media_revision_id=media_revision_id,
    )
    # Within one workflow, imported_at is the durable publication order. A
    # later result_version may be an unpromoted/provider replacement; keep the
    # already published artifact until its own outcome lineage is accepted.
    return await db.scalar(
        query.order_by(None).order_by(
            ProcessingWorkflow.attempt_ordinal.desc(),
            nullslast(ProcessingResult.imported_at.desc()),
            ProcessingResult.result_version.desc(),
            ProcessingResult.created_at.desc(),
            ProcessingResult.id.desc(),
        )
    )


async def batch_latest_media_revisions(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_ids: Iterable[UUID],
    prefetch: CabinetReadPrefetch | None = None,
) -> dict[UUID, MediaRevision | None]:
    """Batch variant of `_latest_media_revision` for a set of meetings."""
    if prefetch is None:
        prefetch = active_read_prefetch(db)
    result: dict[UUID, MediaRevision | None] = {meeting_id: None for meeting_id in meeting_ids}
    if result:
        rows = await db.scalars(
            select(MediaRevision)
            .where(
                MediaRevision.workspace_id == workspace_id,
                MediaRevision.meeting_id.in_(result),
                MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
                MediaRevision.immutable.is_(True),
            )
            .distinct(MediaRevision.meeting_id)
            .order_by(
                MediaRevision.meeting_id,
                MediaRevision.revision_number.desc(),
                MediaRevision.updated_at.desc(),
            )
        )
        for row in rows:
            result[row.meeting_id] = row
    if prefetch is not None:
        prefetch.media_revisions.update(result)
    return result


async def _latest_media_revision(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
) -> MediaRevision | None:
    prefetch = active_read_prefetch(db)
    if prefetch is not None and meeting_id in prefetch.media_revisions:
        return prefetch.media_revisions[meeting_id]
    return await db.scalar(
        select(MediaRevision)
        .where(
            MediaRevision.workspace_id == workspace_id,
            MediaRevision.meeting_id == meeting_id,
            MediaRevision.status == MediaRevisionStatus.ACCEPTED.value,
            MediaRevision.immutable.is_(True),
        )
        .order_by(MediaRevision.revision_number.desc(), MediaRevision.updated_at.desc())
    )


async def _current_outcome_set(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
    processing_result_id: UUID | None,
    template_key: str | None = None,
) -> MeetingOutcomeSet | None:
    accepted = await current_outcome_set(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        processing_result_id=processing_result_id,
        template_key=template_key,
    )
    return accepted


async def latest_processing_result(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    meeting_id: UUID,
) -> ProcessingResult | None:
    media_revision = await _latest_media_revision(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
    )
    if media_revision is None:
        return None
    # Browser processing reads are pinned to the meeting's accepted default
    # summary slot. This keeps a newer unpromoted provider row from replacing
    # the artifact currently selected by the owner.
    if default_result_id := await db.scalar(
        select(MeetingOutcomeSet.processing_result_id)
        .join(
            MeetingSummarySlot,
            MeetingSummarySlot.current_outcome_set_id == MeetingOutcomeSet.id,
        )
        .where(
            MeetingSummarySlot.workspace_id == workspace_id,
            MeetingSummarySlot.meeting_id == meeting_id,
            MeetingSummarySlot.is_meeting_default.is_(True),
            MeetingSummarySlot.template_key == MeetingOutcomeSet.template_key,
            MeetingOutcomeSet.revision_state == "accepted",
            MeetingOutcomeSet.status.in_({"available", "partial"}),
            MeetingOutcomeSet.processing_result_id.is_not(None),
        )
    ):
        pinned = await db.scalar(
            select(ProcessingResult).where(
                ProcessingResult.id == default_result_id,
                ProcessingResult.workspace_id == workspace_id,
                ProcessingResult.meeting_id == meeting_id,
                ProcessingResult.media_revision_id == media_revision.id,
                ProcessingResult.status == "imported",
            )
        )
        if pinned is not None:
            return pinned
    return await _latest_result(
        db,
        workspace_id=workspace_id,
        meeting_id=meeting_id,
        media_revision_id=media_revision.id,
    )
