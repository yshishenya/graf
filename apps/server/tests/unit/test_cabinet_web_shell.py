import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from twobrain_rec_server.api.schemas import (
    ArtifactDeletionState,
    ArtifactEgressState,
    CalendarContextCandidateView,
    ContentExportCapabilityResponse,
    ContentExportDefaults,
    ContentExportReadiness,
    DeletionVerificationReport,
    GovernanceActionState,
    GovernanceActionSummary,
    LifecycleActivityItem,
    LocalPurgeTask,
    MeetingAccessState,
    MeetingActivityResponse,
    MeetingCalendarContextSummary,
    MeetingFilterState,
    MeetingListItem,
    MeetingListResponse,
    MeetingProvenance,
    MeetingReviewResponse,
    MeetingUploadProgressState,
    NotesActionCategoryState,
    NotesActionTruthState,
    NotesReviewState,
    OutcomeItemView,
    OutcomeSourceReferenceView,
    PlaybackPreparationState,
    PlaybackReviewState,
    ProcessingReviewState,
    SharePanelState,
    SlotState,
    SpeakerLane,
    SpeakerLaneSegment,
    SpeakerReviewState,
    TranscriptReviewState,
    TranscriptSegmentView,
    TranscriptSpeakerTurnView,
)
from twobrain_rec_server.cabinet import view_models as cabinet_view_models
from twobrain_rec_server.cabinet.deletion_rendering import render_deletion_report_page
from twobrain_rec_server.cabinet.rendering import (
    render_calendar_settings_page,
    render_login_page,
    render_meeting_detail_page,
    render_meeting_list_page,
    render_meeting_unavailable_page,
    render_settings_page,
    render_shared_meeting_summary_page,
    render_signup_page,
)
from twobrain_rec_server.cabinet.templates import CABINET_STATIC_URL
from twobrain_rec_server.cabinet.view_models import calendar_settings_surface
from twobrain_rec_server.deletion.report import BOUNDED_DELETE_COPY
from twobrain_rec_server.domain.statuses import (
    DeletionArtifactState,
    DeletionControlScope,
    DeletionState,
    LocalPurgeTaskState,
    LocalPurgeTaskType,
)

SERVER_ROOT = Path(__file__).resolve().parents[2] / "src" / "twobrain_rec_server"
CABINET_CSS = SERVER_ROOT / "cabinet" / "static" / "cabinet" / "cabinet.css"
CABINET_JS = SERVER_ROOT / "cabinet" / "static" / "cabinet" / "cabinet.js"
CABINET_WEB = SERVER_ROOT / "cabinet" / "web.py"
CABINET_AUTH_TEMPLATES = SERVER_ROOT / "cabinet" / "templates" / "cabinet" / "auth"


def _cabinet_css() -> str:
    return CABINET_CSS.read_text()


def _cabinet_js() -> str:
    return CABINET_JS.read_text()


def test_shared_summary_localizes_and_orders_accepted_categories() -> None:
    page = render_shared_meeting_summary_page(
        meeting_title="Синтетическая встреча",
        occurred_at=datetime(2026, 8, 4, tzinfo=UTC),
        duration_seconds=600,
        summary_sections=[
            {"category": "decisions", "text": "Решение"},
            {"category": "summary", "text": "Краткий итог"},
            {
                "category": "action_items",
                "text": "Действие",
                "owner_text": "Алексей",
                "due_date_text": "завтра",
            },
            {"category": "legacy_internal", "text": "Не показывать"},
        ],
        authenticated=True,
    )

    assert page.index("Кратко") < page.index("Действия") < page.index("Решения")
    assert "Ответственный: Алексей" in page
    assert "Срок: завтра" in page
    assert "legacy_internal" not in page
    assert "Не показывать" not in page


def _governance() -> GovernanceActionSummary:
    return GovernanceActionSummary(
        share=GovernanceActionState(
            state="available", label="Share", reason="Login-required sharing", destructive=False
        ),
        export=GovernanceActionState(
            state="disabled", label="Export package", reason="No package", destructive=False
        ),
        download=GovernanceActionState(
            state="disabled", label="Download", reason="No artifact", destructive=False
        ),
        retention=GovernanceActionState(
            state="planned", label="Retention policy planned", reason="future", destructive=False
        ),
        delete=GovernanceActionState(
            state="planned",
            label="Delete this meeting everywhere GRAF controls",
            reason="future",
            destructive=True,
        ),
    )


def _access() -> MeetingAccessState:
    return MeetingAccessState(
        state="owner",
        label="Owner",
        reason="You own this meeting.",
        can_view=True,
        can_share=True,
        can_manage_team_visibility=True,
        can_download=True,
        can_export=True,
    )


def _artifacts() -> list[ArtifactEgressState]:
    return [
        ArtifactEgressState(
            artifact_class="transcript",
            state="processing",
            label="Transcript",
            reason="Transcript is still processing.",
            action="disabled",
        )
    ]


def _notes_truth() -> NotesActionTruthState:
    category = NotesActionCategoryState(
        state="processing",
        label="Outcomes processing",
        reason="Transcript and generated outcomes may still be processing.",
        readiness_impact="keeps_gap_open",
        copy_key="notes.outcomes.processing",
    )
    return NotesActionTruthState(
        summary=category,
        decisions=category,
        action_items=category,
        followups=category,
        source_basis="processing_status",
    )


def _item(*, calendar_context: MeetingCalendarContextSummary | None = None) -> MeetingListItem:
    return MeetingListItem(
        meeting_id=uuid4(),
        title="Проектный синк",
        started_at=datetime(2026, 6, 16, 8, 0, tzinfo=UTC),
        ended_at=None,
        duration_seconds=120,
        source="desktop_recording",
        status="processing",
        status_label="Processing",
        status_reason=None,
        primary_action="wait",
        transcript_available=False,
        diarization_available=False,
        notes_available=False,
        updated_at=None,
        access=_access(),
        artifacts=_artifacts(),
        governance=_governance(),
        calendar_context=calendar_context,
        future_slots=[
            SlotState(state="planned", label="Star", reason="future"),
            SlotState(state="planned", label="Tag", reason="future"),
        ],
    )


def _review(
    *, calendar_context: MeetingCalendarContextSummary | None = None
) -> MeetingReviewResponse:
    item = _item(calendar_context=calendar_context)
    return MeetingReviewResponse(
        meeting=item,
        provenance=MeetingProvenance(
            source_roles=["canonical_mixed"],
            processing_dependency="mediascribe",
            content_policy="authorized_detail_only",
        ),
        processing=ProcessingReviewState(
            state="processing",
            stage="mediascribe",
            reason_code=None,
            reason_label=None,
            content_available=False,
            transcript_available=False,
            diarization_available=False,
            summary_available=False,
            updated_at=None,
            next_action="wait",
        ),
        transcript=TranscriptReviewState(
            available=False,
            language=None,
            degraded_reason="processing",
            search_enabled=False,
            segments=[],
        ),
        speakers=SpeakerReviewState(
            available=False, assignment_state="reserved", degraded_reason="processing", speakers=[]
        ),
        calendar_context=calendar_context,
        notes=NotesReviewState(available=False, sections=[], unavailable_reason="processing"),
        playback=PlaybackReviewState(
            available=False, duration_seconds=120, speed_options=[0.75, 1.0, 1.25, 1.5, 2.0]
        ),
        governance=_governance(),
        access=_access(),
        share=SharePanelState(
            team_visibility="disabled",
            active_grants=[],
            copy_link_state="available",
            public_link_state="disabled_by_default",
        ),
        artifacts=_artifacts(),
        activity=MeetingActivityResponse(meeting_id=item.meeting_id, items=[]),
        notes_action_truth=_notes_truth(),
        deletion_truth_copy="Files already downloaded or exported are outside GRAF deletion control.",
        assistant=SlotState(state="planned", label="Assistant", reason="future"),
        template=SlotState(state="planned", label="Template", reason="future"),
    )


def _deletion_report() -> DeletionVerificationReport:
    expires_at = datetime.now(UTC) + timedelta(days=7)
    return DeletionVerificationReport(
        meeting_id=uuid4(),
        request_id=uuid4(),
        overall_state=DeletionState.DELETING,
        bounded_copy=BOUNDED_DELETE_COPY,
        artifact_states=[
            ArtifactDeletionState(
                artifact_class="audio_object",
                control_scope=DeletionControlScope.CONTROLLED,
                state=DeletionArtifactState.PURGE_REQUESTED,
                label="Server audio purge requested",
                safe_reason="artifact_lifecycle_state",
            )
        ],
        backup=ArtifactDeletionState(
            artifact_class="backup",
            control_scope=DeletionControlScope.BACKUP,
            state=DeletionArtifactState.PENDING_EXPIRY,
            label="Backup expiry pending",
            safe_reason="backup_expiry_pending",
        ),
        dependencies=[
            ArtifactDeletionState(
                artifact_class="mediascribe",
                control_scope=DeletionControlScope.EXTERNAL,
                state=DeletionArtifactState.UNKNOWN,
                label="External deletion support is not confirmed",
                safe_reason="dependency_unconfirmed",
            )
        ],
        post_egress_limits=[
            ArtifactDeletionState(
                artifact_class="post_egress_copy",
                control_scope=DeletionControlScope.POST_EGRESS,
                state=DeletionArtifactState.OUTSIDE_2BRAIN_CONTROL,
                label="Delivered copies are outside GRAF control",
                safe_reason="outside_control",
            )
        ],
        local_purge=[
            LocalPurgeTask(
                task_id=uuid4(),
                meeting_id=uuid4(),
                task_type=LocalPurgeTaskType.PURGE_LOCAL_BUFFERS,
                state=LocalPurgeTaskState.PENDING,
                safe_reason="delete_requested",
                expires_at=expires_at,
            ),
            LocalPurgeTask(
                task_id=uuid4(),
                meeting_id=uuid4(),
                task_type=LocalPurgeTaskType.PURGE_LOCAL_BUFFERS,
                state=LocalPurgeTaskState.ACKNOWLEDGED,
                safe_reason="local_buffers_purged",
                expires_at=expires_at,
            ),
            LocalPurgeTask(
                task_id=uuid4(),
                meeting_id=uuid4(),
                task_type=LocalPurgeTaskType.PURGE_LOCAL_BUFFERS,
                state=LocalPurgeTaskState.UNREACHABLE,
                safe_reason="device_unreachable",
                expires_at=expires_at,
            ),
        ],
        activity=[
            LifecycleActivityItem(
                event_id=uuid4(),
                event_type="deletion_requested",
                actor_label="Owner/Admin",
                outcome="accepted",
                safe_reason="user_request",
                created_at=datetime.now(UTC),
            ),
            LifecycleActivityItem(
                event_id=uuid4(),
                event_type="local_purge_acknowledged",
                actor_label="Desktop device",
                outcome="completed",
                safe_reason="local_buffers_purged",
                created_at=datetime.now(UTC),
            ),
        ],
    )


def test_list_shell_renders_dense_controls_without_marketing_copy() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        csrf_token="test-csrf-token",
    )

    assert "Мои встречи" in page
    assert "Ближайшие" not in page
    assert "Подключить календари" not in page
    assert "Пробный период" not in page
    assert "Пригласить" not in page
    assert 'data-playback-status-surface="list"' in page
    assert 'data-playback-state="unavailable"' not in page
    assert 'data-playback-reason="no_audio"' not in page
    assert "Командный синк" not in page
    assert "Записи встреч" not in page
    assert "<span>Загрузить запись</span>" in page
    assert "Загрузить медиа" not in page
    assert page.count('id="meeting-search"') == 1
    assert 'aria-label="Поиск встреч"' in page
    assert "data-filter-disclosure" in page
    assert "data-sort-disclosure" in page
    assert 'aria-label="Фильтры"' in page
    assert 'aria-label="Сортировка: Недавно обновленные"' in page
    assert 'value="updated_desc" selected>Недавно обновленные</option>' in page
    css = _cabinet_css()
    assert ".desktop-embedded .cabinet-workspace {\n  width: min(100%, 980px);\n  max-width: none;\n  margin-inline: auto;\n}" in css
    # Список встреч занимает ту же колонку, что календарь и топбар.
    assert (
        ".list-card.cabinet-card {\n  max-width: none;\n  border-color: var(--line-soft);"
        in css
    )
    assert ".list-card { max-width: 980px;" not in css
    assert "min-height: 64px;" in css
    assert (
        ".meeting-title {\n  display: block;\n  min-width: 0;\n  overflow: hidden;\n"
        "  text-overflow: ellipsis;\n  white-space: nowrap;" in css
    )
    assert (
        ".meeting-row.cabinet-row { grid-template-columns: 20px 20px minmax(0, 1fr) 32px auto;"
        in css
    )
    assert (
        ".cabinet-list-controls {\n  width: auto;\n  min-width: 0;\n  margin-left: auto;\n  display: flex;"
        in css
    )
    assert ":focus-visible" in css
    assert "hero" not in page.lower()
    assert "data-selection-toolbar" in page
    assert "data-manual-upload-open" in page
    assert "data-manual-upload-dialog" in page
    assert 'data-upload-endpoint="/api/v1/cabinet/media-uploads"' in page
    assert "data-manual-upload-dropzone" in page
    assert "data-manual-upload-file-card" in page
    assert "data-manual-upload-file-name" in page
    assert 'accept="audio/*' not in page
    assert "video/*" not in page
    for extension in (".rf64", ".w64", ".adts", ".flac", ".mkv"):
        assert extension in page
    assert "data-upload-activity-list" in page
    assert "data-manual-upload-validation" in page
    assert "data-manual-upload-percent" not in page
    assert "data-manual-upload-progress" not in page
    assert "data-manual-upload-accepted" not in page
    assert "Перетащите файл" in page
    assert "Перетащите файл сюда" not in page
    assert "Без аудио останутся расшифровка и итоги. Минуты тарифа спишутся." in page
    assert 'name="archive_audio"' in page
    assert 'id="archive_audio-switch"' in page
    assert 'for="archive_audio-switch"' in page
    assert 'role="switch"' in page
    assert 'data-manual-upload-archive' in page
    assert 'aria-describedby="manual-upload-archive-help"' in page
    assert 'id="manual-upload-archive-help" role="tooltip"' in page
    assert '<small class="muted">Без аудио' not in page
    assert 'name="duration_seconds"' in page
    assert 'type="hidden" name="duration_seconds"' in page
    assert 'type="number" name="duration_seconds"' not in page
    assert "Автозаполним" not in page
    assert "data-manual-upload-submit" in page
    assert 'aria-live="polite"' in page
    assert "data-selection-toggle" in page
    assert 'class="cabinet-list-controls"' in page
    assert 'method="get"' in page
    assert 'data-hx-target="#meeting-list-region"' in page
    assert 'data-hx-select="#meeting-list-region"' in page
    assert 'data-hx-sync="this:replace"' in page
    assert 'data-hx-replace-url="true"' in page
    assert 'data-hx-push-url="true"' not in page
    assert "data-clear-selection" in page
    assert "data-list-title" in page
    assert 'data-hx-history="false"' in page
    assert "Выбрано: 0" in page
    assert "Выбрать все видимые встречи" in page
    assert "data-selection-toggle-label" in page
    assert "Скачивание появится позже" not in page
    assert "data-download-disabled" not in page
    assert 'aria-label="Сохраненные"' not in page
    assert 'aria-label="Применить фильтры"' not in page
    assert 'class="toolbar-icons"' not in page
    assert '<input class="row-check selection-toggle" type="checkbox" data-selection-toggle' in page
    assert (
        ".selection-toolbar {\n  display: flex;\n  justify-content: flex-start;\n  align-items: center;\n"
        "  min-height: var(--control-height);\n  padding-left: 0;" in css
    )
    assert ".selection-toggle {\n  flex: 0 0 16px;" in css
    assert (
        ".row-check {\n  width: 16px;\n  height: 16px;\n  min-height: 16px;\n  cursor: pointer;"
        in css
    )
    assert "selectionToggle.indeterminate = rows.length > 0 && !allSelected" in _cabinet_js()
    assert ".row-check {\n  appearance: none;" not in css
    assert ".row-check:checked::after" not in css
    assert "line-height: var(--control-height);" in css
    assert ".icon-button {\n  width: 32px;\n  height: 32px;\n  min-height: 32px;" in css
    assert "padding: 0;" in css
    assert ".ui-icon {\n  width: 16px;\n  height: 16px;" in css
    assert ".row-icon .ui-icon { width: 14px; height: 14px; }" in css
    assert "stroke-width: 2;" in css
    assert 'data-icon="audio"' in page
    assert 'data-icon="bookmark"' not in page
    assert page.count("data-sidebar-download") == 1
    assert 'href="/download"' in page
    assert 'data-icon="filter"' in page
    assert 'data-icon="sort"' in page
    assert 'data-icon="trash"' in page
    assert "data-meeting-select" in page
    assert '<label class="row-select-hit">' in page
    assert '<label class="row-select-hit" aria-hidden="true">' not in page
    assert "data-row-delete" in page
    assert "data-row-delete-form" in page
    assert "data-hx-post=" not in page
    assert 'name="confirmation_boundary"' in page
    assert (
        'id="delete-feedback-region" class="delete-feedback-region" '
        'role="status" aria-live="polite" aria-atomic="true"' in page
    )
    assert ".delete-feedback-region:empty { display: none; }" in css
    assert '.cabinet-deletion-feedback[data-state="error"]' in css
    assert "Отчет удаления" not in page
    assert "data-delete-dialog" in page
    assert "Удалить запись?" in page
    assert 'class="dialog-error" data-delete-error hidden' in page
    assert 'role="status" aria-live="polite" data-delete-error' not in page
    assert "Удалить записи?" in page
    assert "Отмена" in page
    assert "Удалить" in page
    assert "Пометить непрочитанной" not in page
    assert "Mark as unread" not in page
    assert "□" not in page
    assert "≡" not in page
    assert "↕" not in page
    assert "⇩" not in page
    assert "⌫" not in page
    script = _cabinet_js()
    assert "Снять выбор" in script
    assert "const shouldSelectAll = selectedRows().length !== rows.length" in script
    assert "row.remove()" in script
    assert '"HX-Target"' not in script
    assert "deletion_feedback_missing" not in script
    assert "row.dataset.deletionRequested" not in script
    assert 'event.target.closest("a,button,input,.row-select-hit")' in script


def test_meeting_list_rows_render_only_projected_exception_status_and_trusted_time() -> None:
    ready = _item()
    ready.status = "ready"
    ready.status_label = "Готово"
    ready.primary_action = "open"
    ready.playback = PlaybackPreparationState(
        state="available",
        reason_code="canonical_ready",
        label="Аудио готово",
        can_play=True,
    )
    failed = _item()
    failed.title = "Синтетическая ошибка"
    failed.status = "failed"
    failed.status_label = "Нужна помощь"
    failed.primary_action = "retry_future"
    failed.playback = PlaybackPreparationState(
        state="unavailable",
        reason_code="no_audio",
        label="Аудио недоступно",
    )
    response = MeetingListResponse(
        items=[ready, failed],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )

    for embedded in (False, True):
        page = render_meeting_list_page(response, embedded=embedded, csrf_token="synthetic")
        list_region = page[
            page.index('id="meeting-list-region"') : page.index('<dialog class="delete-dialog"')
        ]

        assert "Готово" not in list_region
        assert "Аудио готово" not in list_region
        assert "Без календарного контекста" not in list_region
        assert list_region.count("Не удалось обработать") == 1
        assert list_region.count('data-status-kind="failed"') == 1
        assert "Расшифровка и итоги пока недоступны" in list_region
        assert 'aria-label="Выбрать встречу Проектный синк, 16.06.2026, 08:00 (UTC)"' in list_region
        assert "16.06.2026, 08:00 (UTC)" in list_region
        assert "Открыть встречу Проектный синк" in list_region


def test_meeting_list_uses_ordered_rows_with_separate_open_select_and_delete_controls() -> None:
    first = _item()
    first.status = "ready"
    first.status_label = "Готово"
    first.primary_action = "open"
    first.playback = PlaybackPreparationState(
        state="available",
        reason_code="canonical_ready",
        label="Аудио готово",
        can_play=True,
    )
    second = _item()
    second.title = "Запись"
    second.status = "ready"
    second.status_label = "Готово"
    second.primary_action = "open"
    second.playback = PlaybackPreparationState(
        state="available",
        reason_code="canonical_ready",
        label="Аудио готово",
        can_play=True,
    )
    response = MeetingListResponse(
        items=[first, second],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )

    page = render_meeting_list_page(response, csrf_token="synthetic")
    list_region = page[
        page.index('id="meeting-list-region"') : page.index('<dialog class="delete-dialog"')
    ]

    assert '<ol class="meeting-list" role="list"' in list_region
    assert list_region.count('<li class="meeting-row cabinet-row') == 2
    assert "<article" not in list_region
    assert "data-open-href=" not in list_region
    assert "data-meeting-title=" not in list_region
    assert list_region.count('<label class="row-select-hit">') == 2
    assert list_region.count('class="meeting-title"') == 2
    assert '<li class="meeting-row cabinet-row" tabindex=' not in list_region
    assert list_region.count("aria-describedby=") == 2
    assert 'data-meeting-select aria-label="Выбрать встречу' in list_region
    assert 'type="checkbox" tabindex="-1"' not in list_region
    assert 'data-row-delete aria-label="Удалить встречу' in list_region
    assert 'data-row-delete aria-hidden="true"' not in list_region
    assert 'aria-label="Выбрать встречу Проектный синк, 16.06.2026, 08:00 (UTC)"' in list_region
    assert 'aria-label="Удалить встречу Проектный синк, 16.06.2026, 08:00 (UTC)"' in list_region
    assert 'aria-label="Выбрать встречу Запись, 16.06.2026, 08:00 (UTC)"' in list_region
    assert 'aria-label="Удалить встречу Запись, 16.06.2026, 08:00 (UTC)"' in list_region
    assert 'aria-label="Встреча Проектный синк"' not in list_region
    second_id = str(second.meeting_id)
    assert (
        f'aria-label="Открыть встречу Запись, 16.06.2026, 08:00 (UTC)" '
        f'aria-describedby="meeting-{second_id}-duration meeting-{second_id}-readiness"'
        in list_region
    )
    assert (
        f'<li class="meeting-row cabinet-row" data-meeting-row data-meeting-id="{second_id}" '
        in list_region
    )


def test_meeting_list_hides_destructive_controls_from_read_only_viewers() -> None:
    item = _item()
    item.access = MeetingAccessState(
        state="shared",
        label="Shared",
        reason="Synthetic read-only access.",
        can_view=True,
        can_share=False,
        can_manage_team_visibility=False,
        can_download=True,
        can_export=True,
    )

    page = render_meeting_list_page(
        MeetingListResponse(
            items=[item],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
            generated_at=datetime.now(UTC),
        ),
        csrf_token="synthetic",
    )
    list_region = page[
        page.index('id="meeting-list-region"') : page.index('<dialog class="delete-dialog"')
    ]

    assert "data-meeting-select" not in list_region
    assert "data-row-delete" not in list_region
    assert list_region.count("row-contextual-placeholder") == 2
    assert "Открыть встречу Проектный синк" in list_region


def test_meeting_list_keeps_destructive_controls_for_privileged_team_viewers() -> None:
    item = _item()
    item.access = MeetingAccessState(
        state="team",
        label="Team",
        reason="Synthetic privileged team access.",
        can_view=True,
        can_share=True,
        can_manage_team_visibility=True,
        can_download=True,
        can_export=True,
    )

    page = render_meeting_list_page(
        MeetingListResponse(
            items=[item],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
            generated_at=datetime.now(UTC),
        ),
        csrf_token="synthetic",
    )
    list_region = page[
        page.index('id="meeting-list-region"') : page.index('<dialog class="delete-dialog"')
    ]

    assert "data-meeting-select" in list_region
    assert "data-row-delete" in list_region
    assert "row-contextual-placeholder" not in list_region


def test_meeting_list_css_reserves_context_columns_and_exposes_non_hover_access() -> None:
    css = _cabinet_css()

    assert (
        ".meeting-row.cabinet-row {\n"
        "  grid-template-columns: 32px 20px minmax(0, 1fr) 32px minmax(84px, auto);" in css
    )
    assert ".row-select-hit,\n.row-delete-form {\n  width: 32px;\n  height: 32px;" in css
    assert ".meeting-row.is-selected::before" in css
    assert ".meeting-row.cabinet-row:focus-visible" not in css
    assert "input:focus-visible," in css
    assert "button:focus-visible," in css
    assert "@media (hover: none), (pointer: coarse)" in css
    assert (
        "@media (max-width: 620px) {" in css
        and "grid-template-columns: 32px 20px minmax(0, 1fr) 32px;" in css
        and "grid-column: 3 / 5;" in css
        and "grid-row: 2;" in css
    )
    assert ".meeting-row:hover { transform: translateX(2px); }" not in css


def test_meeting_list_marks_exceptional_rows_and_keeps_full_safe_accessible_description() -> None:
    ready = _item()
    ready.status = "ready"
    ready.status_label = "Готово"
    ready.primary_action = "open"
    ready.playback = PlaybackPreparationState(
        state="available",
        reason_code="canonical_ready",
        label="Аудио готово",
        can_play=True,
    )
    exceptional = _item()
    exceptional.title = (
        "Очень длинное синтетическое название встречи для проверки сжатия строки "
        "без раскрытия данных"
    )
    exceptional.status = "failed"
    exceptional.status_label = "Нужна помощь"
    exceptional.primary_action = "retry_future"
    exceptional.started_at = None
    response = MeetingListResponse(
        items=[ready, exceptional],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )

    page = render_meeting_list_page(response, csrf_token="synthetic")
    ready_id = str(ready.meeting_id)
    exceptional_id = str(exceptional.meeting_id)

    assert (
        f'<li class="meeting-row cabinet-row" data-meeting-row '
        f'data-meeting-id="{ready_id}" ' in page
    )
    assert (
        f'<li class="meeting-row cabinet-row has-status" data-meeting-row '
        f'data-meeting-id="{exceptional_id}" ' in page
    )
    assert f'data-meeting-id="{ready_id}" tabindex=' not in page
    assert f'data-meeting-id="{exceptional_id}" tabindex=' not in page
    assert (
        'aria-label="Открыть встречу Очень длинное синтетическое название встречи '
        'для проверки сжатия строки без раскрытия данных" '
        f'aria-describedby="meeting-{exceptional_id}-duration '
        f'meeting-{exceptional_id}-status meeting-{exceptional_id}-time"' in page
    )
    assert f'id="meeting-{exceptional_id}-time">Без даты</span>' in page


def test_meeting_list_renders_exact_waiting_progress_action_and_empty_states() -> None:
    measured = _item()
    measured.title = "Измеряемая отправка"
    measured.status = "uploading"
    measured.primary_action = "wait"
    measured.upload = MeetingUploadProgressState(
        status="uploading",
        label="Отправляем",
        uploaded_bytes=40,
        total_bytes=100,
        progress_percent=40,
        is_active=True,
    )
    unmeasured = _item()
    unmeasured.title = "Отправка без процента"
    unmeasured.status = "uploading"
    unmeasured.primary_action = "wait"
    unmeasured.upload = MeetingUploadProgressState(
        status="uploading",
        label="Отправляем",
        uploaded_bytes=100,
        total_bytes=100,
        progress_percent=100,
        is_active=True,
    )
    terminal = _item()
    terminal.title = "Завершённая отправка"
    terminal.status = "ready"
    terminal.status_label = "Готово"
    terminal.primary_action = "open"
    terminal.upload = MeetingUploadProgressState(
        status="complete",
        label="Отправлено",
        uploaded_bytes=100,
        total_bytes=100,
        progress_percent=100,
        is_active=False,
    )
    terminal.playback = PlaybackPreparationState(
        state="available",
        reason_code="canonical_ready",
        label="Аудио готово",
        can_play=True,
    )
    choice = _item(
        calendar_context=MeetingCalendarContextSummary(
            state="ambiguous",
            label="Нужно выбрать встречу",
            needs_owner_action=True,
        )
    )
    choice.title = "Календарный выбор"
    preparing = _item()
    preparing.title = "Подготовка аудио"
    preparing.status = "ready"
    preparing.status_label = "Готово"
    preparing.primary_action = "open"
    preparing.playback = PlaybackPreparationState(
        state="preparing",
        reason_code="normalization_running",
        label="Аудио готовится автоматически",
    )
    without_audio = _item()
    without_audio.title = "Нет аудио"
    without_audio.status = "ready"
    without_audio.status_label = "Готово"
    without_audio.primary_action = "open"
    failed = _item()
    failed.title = "Ошибка обработки"
    failed.status = "failed"
    failed.status_label = "Нужна помощь"
    failed.primary_action = "retry_future"

    page = render_meeting_list_page(
        MeetingListResponse(
            items=[measured, unmeasured, terminal, choice, preparing, without_audio, failed],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
            generated_at=datetime.now(UTC),
        )
    )

    assert page.count("Отправляем 40%") == 1
    assert page.count('role="progressbar"') == 1
    assert 'aria-valuenow="40"' in page
    assert "Отправляем 100%" not in page
    assert page.count(">Отправляем</span>") == 1
    assert "Отправлено" not in page
    assert page.count(">Нужен выбор</span>") == 1
    assert page.count(">Выбрать встречу</a>") == 1
    assert 'aria-label="Выбрать встречу Календарный выбор, 16.06.2026, 08:00 (UTC)"' in page
    assert page.count(">Аудио готовится</span>") == 1
    assert page.count(">Без аудио</span>") == 1
    assert page.count(">Не удалось обработать</span>") == 1
    assert "data-list-loading-state" in page
    assert "Загружаем встречи…" in page

    first_empty = render_meeting_list_page(
        MeetingListResponse(
            items=[],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
            generated_at=datetime.now(UTC),
        )
    )
    refined_empty = render_meeting_list_page(
        MeetingListResponse(
            items=[],
            filters=MeetingFilterState(
                q="несуществующая встреча",
                status=None,
                access=None,
                sort="started_desc",
            ),
            generated_at=datetime.now(UTC),
        )
    )
    whitespace_empty = render_meeting_list_page(
        MeetingListResponse(
            items=[],
            filters=MeetingFilterState(
                q="   ",
                status=None,
                access=None,
                sort="started_desc",
            ),
            generated_at=datetime.now(UTC),
        )
    )

    assert "Пока нет встреч" in first_empty
    assert "Загрузите готовую запись." in first_empty
    assert "data-manual-upload-open" in first_empty
    assert 'href="/download">Скачать приложение</a>' in first_empty
    assert "Начните запись" not in first_empty
    assert "Ничего не найдено" in refined_empty
    assert "Измените запрос или сбросьте фильтры." in refined_empty
    assert 'aria-label="Сбросить поиск и фильтры"' in refined_empty
    assert "Пока нет встреч" in whitespace_empty
    assert "Ничего не найдено" not in whitespace_empty
    assert "Найдено:" not in whitespace_empty


def test_refined_result_count_discloses_when_the_visible_page_is_truncated() -> None:
    response = MeetingListResponse(
        items=[_item()],
        filters=MeetingFilterState(q="синк", status=None, access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )
    response._has_more = True

    page = render_meeting_list_page(response)

    assert "Найдено: больше 1" in page
    assert 'class="meeting-result-count" data-meeting-result-count' in page
    assert 'class="meeting-result-count" role="status"' not in page
    assert 'data-meeting-result-complete="false"' in page
    assert 'data-meeting-result-announcer role="status" aria-live="polite"' in page

    unfiltered = MeetingListResponse(
        items=[_item()],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )
    unfiltered._has_more = True

    unfiltered_page = render_meeting_list_page(unfiltered)

    assert "Найдено:" not in unfiltered_page
    assert 'data-meeting-result-complete="false"' in unfiltered_page
    assert "Показаны последние" not in unfiltered_page
    assert "data-meeting-list-more-link" in unfiltered_page


def test_truncated_meeting_list_offers_more_and_keeps_filters() -> None:
    response = MeetingListResponse(
        items=[_item() for _ in range(3)],
        filters=MeetingFilterState(q="синк", status="ready", access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )
    response._has_more = True

    page = render_meeting_list_page(
        response, poll_url="/meetings?q=%D1%81%D0%B8%D0%BD%D0%BA&status=ready&limit=50", limit=50
    )

    assert "Показаны последние" not in page
    assert "Показать еще" in page
    href = re.search(r'data-meeting-list-more-link href="([^"]+)"', page)
    assert href is not None
    assert "limit=100" in href.group(1)
    assert "status=ready" in href.group(1)
    assert "q=%D1%81%D0%B8%D0%BD%D0%BA" in href.group(1)
    assert href.group(1).count("limit=") == 1

    complete = MeetingListResponse(
        items=[_item()],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )
    assert "data-meeting-list-more" not in render_meeting_list_page(complete)

    capped = render_meeting_list_page(response, limit=1000)
    assert "data-meeting-list-more-link" not in capped
    assert "Уточните поиск или фильтры" in capped

    oldest_first = MeetingListResponse(
        items=[_item()],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="started_asc"),
        generated_at=datetime.now(UTC),
    )
    oldest_first._has_more = True
    assert "data-meeting-list-more-link" in render_meeting_list_page(oldest_first)


def test_expanded_meeting_list_marks_first_new_row_for_scroll() -> None:
    response = MeetingListResponse(
        items=[_item() for _ in range(60)],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )
    page = render_meeting_list_page(response, limit=100)

    assert page.count('id="meeting-list-first-new"') == 1
    assert "data-meeting-list-more" not in page


def test_deletion_feedback_precedes_list_and_client_focus_recovery_is_deterministic() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
            generated_at=datetime.now(UTC),
        ),
        csrf_token="synthetic",
    )
    script = _cabinet_js()

    assert page.index('id="delete-feedback-region"') < page.index('id="meeting-list-region"')
    assert 'feedback.setAttribute("role", "status")' not in script
    assert "announceDeletionResult" in script
    assert "Запись удалена из списка. Очистка данных GRAF продолжается." not in script
    for marker in [
        "deleteFocusFallbackIds",
        "captureDeletionFocusFallback",
        "nextRow",
        "previousRow",
        'const failureMessage = tr("list.delete_partial_failed", "Не удалось удалить {count} {unit}. Попробуйте еще раз."',
        "error.textContent = failureMessage",
        'publishDeletionFeedback(failureMessage, "error")',
        'confirm.textContent = tr("common.retry", "Повторить")',
        "pendingDeleteRows = failedRows",
        "requestMeetingListRefresh",
        "form.requestSubmit();",
        "listRefreshShouldRestoreFocus",
        "listRefreshFocusOrigin",
        "userMovedFocus",
        "pendingDeleteRows = pendingDeleteRows.map(row =>",
        "currentRowsByIdentity.get(recordingRowIdentity(row))",
        "authorizationRecoveryKind",
        'response.headers.get("X-GRAF-Cabinet-Recovery")',
        "renderMeetingListRecovery(recoveryKind)",
        "if (!pendingDeleteRows.length)",
        'event.target.closest("[data-delete-cancel]")',
    ]:
        assert marker in script
    assert "renderClientEmptyList" not in script
    assert "resultCount.textContent" not in script
    assert 'row.setAttribute("aria-selected"' not in script


def test_feature_104_removed_main_window_fragments_have_no_current_entry_point() -> None:
    sections = (
        SERVER_ROOT / "cabinet" / "templates" / "cabinet" / "components" / "sections.html"
    ).read_text()
    meeting_list = (
        SERVER_ROOT / "cabinet" / "templates" / "cabinet" / "pages" / "meeting_list_content.html"
    ).read_text()
    css = _cabinet_css()

    for marker in [
        "Пробный период 7 дней",
        "Пригласить",
        "Ближайшие встречи появятся",
        "Подключить календари",
        "Сохраненные",
        "Скачать выбранные записи",
        "selection_toolbar",
    ]:
        assert marker not in sections
        assert marker not in meeting_list

    assert "item.enabled" not in sections
    assert "item.count" not in sections

    for obsolete_selector in [
        ".trial {",
        ".upcoming {",
        ".metric-grid {",
        ".metric {",
        ".toolbar {",
        ".toolbar-icons {",
        ".cabinet-selection-toolbar,",
        ".first-run-download {",
        ".selection-actions {",
        ".selection-divider {",
        ".tooltip-wrap {",
        ".cabinet-sidebar-nav__count {",
        ".cabinet-list-control-icon {",
        ".desktop-embedded .cabinet-list-controls select,",
    ]:
        assert obsolete_selector not in css


def test_empty_meeting_list_reuses_toolbar_upload_and_native_recording() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )

    assert "Пока нет встреч" in page
    assert "Загрузите готовую запись." in page
    assert "Начните запись" not in page
    assert "Первый запуск" not in page
    assert "Установите GRAF" not in page
    assert page.count("data-sidebar-download") == 1
    # Пустое состояние даёт свои действия: загрузку и (в вебе) скачивание приложения.
    assert page.count('href="/download"') == 2
    assert "data-manual-upload-empty-open" not in page
    assert page.count("data-manual-upload-open") == 2
    assert "Подключить календари" not in page


def test_non_empty_meeting_list_does_not_show_first_run_download_handoff() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )

    assert "Первый запуск" not in page
    assert 'href="/download">Скачать приложение</a>' not in page
    assert page.count("data-sidebar-download") == 1


def test_active_list_filters_expose_one_reset_without_extra_request_control() -> None:
    response = MeetingListResponse(
        items=[_item()],
        filters=MeetingFilterState(q="синк", status="processing", access=None, sort="updated_desc"),
        generated_at=datetime.now(UTC),
    )

    for embedded, expected_href in (
        (False, "/meetings?sort=updated_desc"),
        (True, "/desktop/meetings?sort=updated_desc"),
    ):
        page = render_meeting_list_page(response, embedded=embedded)

        assert page.count('id="meeting-search"') == 1
        assert page.count("data-filter-reset") == 1
        assert f'href="{expected_href}"' in page
        assert 'aria-label="Сбросить поиск и фильтры"' in page
        assert 'aria-label="Фильтры: 1"' in page
        assert 'aria-label="Применить фильтры"' not in page
        assert (
            'data-hx-trigger="input changed delay:150ms from:#meeting-search, '
            'change from:select, submit"' in page
        )


def test_meeting_list_dynamic_selection_keeps_one_shell_boundary() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )

    assert page.count("data-cabinet-shell") == 1
    assert page.count('id="cabinet-sidebar" data-cabinet-navigation') == 1
    assert page.count('id="meeting-list-region"') == 1
    assert 'data-hx-target="#meeting-list-region"' in page
    assert 'data-hx-select="#meeting-list-region"' in page


def test_web_shell_uses_base_template_and_static_assets() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )

    assert f'href="{CABINET_STATIC_URL}/cabinet.css?v=' in page
    assert f'src="{CABINET_STATIC_URL}/htmx-2.0.10.min.js"' in page
    assert f'src="{CABINET_STATIC_URL}/cabinet.js?v=' in page
    assert f'src="{CABINET_STATIC_URL}/graf-wordmark-dark.png"' in page
    assert f'src="{CABINET_STATIC_URL}/graf-icon.png"' in page
    assert f'src="{CABINET_STATIC_URL}/graf-logo.svg"' not in page
    assert "Бесплатный" not in page
    assert '<body data-surface-mode="standalone_browser"' in page
    assert 'data-icon="audio"' in page
    assert 'fill="none" stroke="currentColor" stroke-width="2"' in page
    assert "<style>" not in page
    assert "max-width: min(1120px, calc(100vw - 48px))" not in page
    assert ".meeting-row.cabinet-row" not in page


def test_full_cabinet_pages_share_one_primary_sidebar_contract() -> None:
    list_page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )
    detail_page = render_meeting_detail_page(_review())
    deletion_page = render_deletion_report_page("Синтетическая встреча", _deletion_report())
    settings_page = render_settings_page()
    calendar_settings_page = render_calendar_settings_page(
        calendar_settings_surface(provider_payloads=[], sources=[]),
    )

    for page in (list_page, detail_page, deletion_page):
        assert page.count("data-cabinet-shell") == 1
        assert page.count('data-shell-scroll="contained"') == 1
        assert '<a class="skip-link" href="#cabinet-main">К содержимому</a>' in page
        assert page.count('id="cabinet-sidebar" data-cabinet-navigation') == 1
        assert page.count('aria-label="Навигация кабинета"') == 1
        assert page.count('aria-current="page"') == 1
        assert 'data-active-nav="meetings"' in page
        assert 'href="/meetings"' in page
        assert 'href="/settings"' in page
        assert "Пробный период" not in page
        assert "Пригласить" not in page
        assert "GRAF" in page

    assert settings_page.count("data-cabinet-shell") == 1
    assert settings_page.count('data-shell-scroll="contained"') == 1
    assert '<a class="skip-link" href="#cabinet-main">К содержимому</a>' in settings_page
    assert settings_page.count('id="cabinet-sidebar" data-cabinet-navigation') == 1
    assert settings_page.count('aria-label="Навигация кабинета"') == 1
    assert settings_page.count('aria-current="page"') == 1
    assert 'data-active-nav="settings"' in settings_page
    assert 'href="/settings/integrations/calendar"' in settings_page

    assert calendar_settings_page.count("data-cabinet-shell") == 1
    assert calendar_settings_page.count('data-shell-scroll="contained"') == 1
    assert (
        '<a class="skip-link" href="#calendar-settings-region">К содержимому</a>'
        in calendar_settings_page
    )
    assert calendar_settings_page.count('id="cabinet-sidebar" data-cabinet-navigation') == 1
    assert calendar_settings_page.count('aria-label="Навигация кабинета"') == 1
    assert calendar_settings_page.count('aria-current="page"') == 1
    assert 'data-active-nav="settings"' in calendar_settings_page
    assert 'href="/settings/integrations/calendar"' in calendar_settings_page


def test_meeting_unavailable_page_uses_safe_shell_and_matching_list_link() -> None:
    for embedded, list_path in ((False, "/meetings"), (True, "/desktop/meetings")):
        page = render_meeting_unavailable_page(embedded=embedded)

        assert page.count("data-cabinet-shell") == 1
        assert '<main id="cabinet-main" class="cabinet-main cabinet-state-page" tabindex="-1">' in page
        assert 'class="cabinet-state cabinet-state--unavailable cabinet-unavailable cabinet-card"' in page
        assert 'data-cabinet-state' in page
        assert "Встреча больше недоступна" in page
        assert "Запись удалена или доступ закрыт." in page
        assert "Страница недоступна" not in page
        assert "у вас нет доступа" not in page
        assert f'href="{list_path}"' in page
        assert 'class="cabinet-link cabinet-link--primary"' in page
        assert "new-button" not in page
        assert "meeting_not_found" not in page
        assert "11111111-1111-1111-1111-111111111111" not in page


def test_meeting_detail_page_embeds_shared_runtime_recovery_template() -> None:
    page = render_meeting_detail_page(_review())

    assert '<template data-meeting-detail-recovery-template>' in page
    assert 'class="cabinet-state cabinet-state--unavailable cabinet-unavailable cabinet-card"' in page
    assert 'id="meeting-detail-recovery-title"' in page
    assert 'aria-live="polite" aria-atomic="true"' in page
    assert "new-button" not in page


def test_terminal_no_speech_detail_does_not_render_processing_transcript_placeholder() -> None:
    review = _review()
    review.processing = review.processing.model_copy(
        update={"state": "failed", "reason_code": "no_recognizable_speech"}
    )
    page = render_meeting_detail_page(review)

    assert 'data-transcript-pending' not in page
    assert 'data-processing-state="failed"' in page
    assert 'data-processing-reason-code="no_recognizable_speech"' in page


def test_partial_transcript_detail_renders_diarization_placeholder() -> None:
    review = _review()
    review.provenance = review.provenance.model_copy(update={"media_revision_id": uuid4()})
    review.processing = review.processing.model_copy(update={"state": "partial"})
    review.transcript = review.transcript.model_copy(update={"degraded_reason": "diarization_pending"})

    page = render_meeting_detail_page(review)

    assert 'data-transcript-pending' in page
    assert "Здесь появится расшифровка." in page
    pending = re.search(r'<div[^>]*data-transcript-pending>.*?</div>', page, re.S).group()
    assert "Спикеры еще определяются" not in pending
    assert "Расшифровка появится после завершения диаризации." not in pending
    assert 'data-playback-transcript hidden aria-hidden="true"' in page


def test_list_polls_only_requested_summary_work() -> None:
    from types import SimpleNamespace

    for state in ("not_requested", "queued", "generating", "blocked_dependency", "failed"):
        item = _item().model_copy(update={
            "status": "ready", "primary_action": "open", "transcript_available": True,
            "summary_status": state,
            "notes_action_truth": cabinet_view_models.notes_action_truth_state(
                status="ready", result=SimpleNamespace(summary_status=state),
            ),
        })
        page = render_meeting_list_page(MeetingListResponse(
            items=[item], filters=MeetingFilterState(), generated_at=datetime.now(UTC),
        ))
        pending = state in {"queued", "generating", "blocked_dependency"}
        assert f'data-summary-pending="{str(pending).lower()}"' in page, state


def test_processing_summary_copy_can_distinguish_stored_output_from_not_requested() -> None:
    review = _review()
    review.notes_action_truth = review.notes_action_truth.model_copy(
        update={"source_basis": "stored_output"}
    )
    page = render_meeting_detail_page(review)

    assert 'data-stored-outcomes-available="true"' in page
    assert 'data-processing-summary-status role="status" aria-live="off"' in page


def test_meeting_detail_page_uses_manual_upload_receipt_date() -> None:
    review = _review()
    review = review.model_copy(
        update={
            "meeting": review.meeting.model_copy(
                update={
                    "source": "manual_upload",
                    "started_at": None,
                    "uploaded_at": datetime(2026, 6, 26, 21, 30, tzinfo=UTC),
                }
            )
        }
    )

    page = render_meeting_detail_page(review)

    assert "26.06.2026, 21:30 (UTC)" in page
    assert "Загружено <time" in page
    assert "Без даты" not in page


def test_legacy_render_helpers_keep_full_page_contract_after_template_refactor() -> None:
    list_page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )
    detail_page = render_meeting_detail_page(_review())
    deletion_page = render_deletion_report_page("Синтетическая встреча", _deletion_report())

    for page in (list_page, detail_page, deletion_page):
        assert "<!doctype html>" in page
        assert '<html lang="ru">' in page
        assert '<body data-surface-mode="standalone_browser"' in page
        assert 'class="app-shell" data-shell-scroll="contained" data-cabinet-shell' in page
        assert '<a class="skip-link" href="#cabinet-main">К содержимому</a>' in page
        assert f'href="{CABINET_STATIC_URL}/cabinet.css?v=' in page
        assert f'src="{CABINET_STATIC_URL}/cabinet.js?v=' in page


def test_legacy_embedded_render_helpers_keep_webview_shell_contract() -> None:
    list_page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        embedded=True,
    )
    detail_page = render_meeting_detail_page(_review(), embedded=True)

    for page in (list_page, detail_page):
        assert "<!doctype html>" in page
        assert (
            'class="app-shell desktop-embedded" data-shell-scroll="contained" data-cabinet-shell'
            in page
        )
        assert '<body data-surface-mode="desktop_embedded"' in page
        assert 'href="/desktop/meetings"' in page

    assert "data-manual-upload-open" in list_page
    assert (
        'class="icon-button manual-upload-trigger" type="button" data-manual-upload-open'
        in list_page
    )
    assert "data-manual-upload-dialog" in list_page
    assert 'data-upload-surface="desktop_embedded"' in list_page
    assert 'href="/desktop/upload"' not in list_page
    assert "Администрирование" not in list_page
    assert "Экспорт" not in list_page
    assert "Record live" not in list_page + detail_page
    assert "Screen Recording" not in list_page + detail_page


def test_web_shell_keeps_sidebar_pinned_without_scrollbar() -> None:
    css = _cabinet_css()

    assert (
        ".app-shell {\n"
        "  height: 100vh;\n"
        "  min-height: 0;\n"
        "  overflow: hidden;\n"
        "  display: grid;\n"
        "  grid-template-columns: var(--app-sidebar-width) minmax(0, 1fr);\n"
        "  grid-template-rows: minmax(0, 1fr) auto;\n"
        "}"
    ) in css
    assert (
        ".app-shell.desktop-embedded {\n"
        "  grid-template-columns: var(--app-sidebar-width) minmax(0, 1fr);\n"
        "}"
    ) in css
    assert ".sidebar {\n  grid-row: 1 / -1;\n  position: sticky;" in css
    assert "  height: 100vh;\n  overflow-x: hidden;\n  overflow-y: auto;" in css
    assert (
        ".main,\n.cabinet-main {\n  grid-column: 2;\n  grid-row: 1;\n  height: 100%;\n  min-height: 0;\n  overflow-y: auto;\n}"
    ) in css
    assert "max-height: calc(var(--profile-menu-viewport-height, 100vh) - var(--profile-menu-bottom, 60px) - 8px);" in css
    assert '.app-shell[data-mobile-scroll="page"] {' in css
    assert (
        ".desktop-embedded .main {\n  --meeting-detail-main-padding-top: 22px;\n\n  padding: var(--meeting-detail-main-padding-top)"
        in css
    )
    assert ".desktop-embedded .cabinet-main {\n  padding: 20px clamp(16px, 3vw, 36px) 48px;" in css
    assert (
        'html:not([data-cabinet-js="ready"]) .app-shell:not(.desktop-embedded) {\n'
        "    grid-template-rows: auto minmax(0, 1fr) auto;"
    ) in css
    assert (
        'html:not([data-cabinet-js="ready"]) '
        ".app-shell:not(.desktop-embedded) > noscript {\n"
        "    grid-column: 1;\n"
        "    grid-row: 1;"
    ) in css


def test_embedded_window_breakpoints_keep_sidebar_stable_until_tight_width() -> None:
    css = _cabinet_css()

    assert "  flex-wrap: nowrap;\n  justify-content: space-between;" in css
    assert "  width: auto;\n  min-width: 0;" in css
    assert (
        "@media (max-width: 980px) {\n"
        "  .app-shell { grid-template-columns: 1fr; }\n"
        "  .app-shell.desktop-embedded { grid-template-columns: var(--app-sidebar-width) minmax(0, 1fr); }"
    ) in css
    assert "  .desktop-embedded .sidebar { display: flex; }" in css
    assert "  .desktop-embedded .cabinet-rail-toggle { display: none; }" in css
    assert (
        'html[data-cabinet-js="ready"] .app-shell[data-cabinet-shell]:not(.is-rail-pinned) {\n'
        "  grid-template-columns: var(--app-rail-width) minmax(0, 1fr);\n"
        "}"
    ) in css
    narrow_rules = css.split("@media (max-width: 720px) {", 1)[1].split("\n}", 1)[0]
    assert ".app-shell" not in narrow_rules
    assert "    width: var(--app-rail-width);" in css
    assert "  .desktop-embedded .sidebar:hover," not in css
    assert ".desktop-embedded.is-rail-pinned .sidebar {" in css
    assert "--playback-inline-start" not in css
    assert (
        'html:not([data-cabinet-js="ready"]) '
        ".app-shell:not(.desktop-embedded) > .playback-bar {\n    grid-column: 1;"
    ) in css
    assert ".cabinet-main { padding: 18px 14px; }" in css
    assert ".desktop-embedded .main { padding: var(--meeting-detail-main-padding-top) 14px 18px; }" in css
    assert ".desktop-embedded .cabinet-main { padding: 18px 14px; }" in css
    assert "--app-sidebar-width: 172px" not in css


def test_embedded_shell_exposes_compact_rail_toggle_and_lucide_nav_icons() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        embedded=True,
    )

    assert '<aside class="sidebar" id="cabinet-sidebar" data-cabinet-navigation>' in page
    assert page.count('id="cabinet-sidebar" data-cabinet-navigation') == 1
    assert page.count('aria-label="Навигация кабинета"') == 1
    assert page.count('aria-current="page"') == 1
    assert 'href="#">' not in page
    assert "data-cabinet-rail-toggle" in page
    assert 'aria-controls="cabinet-sidebar"' in page
    assert 'aria-expanded="false"' in page
    assert 'data-icon="panel-left-open"' in page
    assert 'aria-current="page"' in page
    assert 'class="cabinet-sidebar-header"' in page
    assert 'class="cabinet-brand-link"' in page
    assert 'href="/desktop/meetings"' in page
    assert 'href="/desktop/settings"' in page
    assert 'class="cabinet-sidebar-nav__item cabinet-sidebar-nav__item--utility"' in page
    for icon in ("search", "calendar-days", "users-round", "settings"):
        assert f'data-icon="{icon}"' in page
    for removed_icon in ("list-checks", "activity"):
        assert f'data-icon="{removed_icon}"' not in page


def test_settings_shell_exposes_calendar_in_sidebar() -> None:
    page = render_settings_page()

    assert 'data-active-nav="settings"' in page
    assert 'data-settings-primary-nav-item="calendar"' in page
    assert ">Календари</span>" in page
    assert 'href="/settings/integrations/calendar"' in page
    assert 'href="/desktop/settings/integrations/calendar"' not in page


def test_calendar_settings_reuses_common_cabinet_shell() -> None:
    page = render_calendar_settings_page(
        calendar_settings_surface(provider_payloads=[], sources=[]), embedded=True
    )

    assert page.count("data-cabinet-shell") == 1
    assert '<aside class="sidebar" id="cabinet-sidebar" data-cabinet-navigation>' in page
    assert "data-cabinet-rail-toggle" in page
    assert 'data-active-nav="settings"' in page
    assert 'href="/desktop/settings/integrations/calendar"' in page
    assert page.count('class="sidebar-foot"') == 1
    assert "Пробный период" not in page
    assert "GRAF" in page


def test_calendar_settings_omits_redundant_auto_context_explanation() -> None:
    page = render_calendar_settings_page(
        calendar_settings_surface(provider_payloads=[], sources=[]),
        embedded=True,
    )

    copy = (
        "Эти фильтры управляют подсказками и списком ближайших встреч. "
        "Приватные события и события на весь день не используются для "
        "автоматического контекста записи."
    )
    assert copy not in page
    assert 'data-settings-autosave' in page


def test_sidebar_markup_lives_in_reusable_sections_macro() -> None:
    pages_dir = SERVER_ROOT / "cabinet" / "templates" / "cabinet" / "pages"
    sections_template = (
        SERVER_ROOT / "cabinet" / "templates" / "cabinet" / "components" / "sections.html"
    ).read_text()

    assert all(
        '<aside class="sidebar"' not in path.read_text() for path in pages_dir.glob("*.html")
    )
    assert sections_template.count('<aside class="sidebar"') == 1
    assert "{% macro cabinet_sidebar(" in sections_template
    assert "{{ cabinet_sidebar(" in sections_template


def test_cabinet_rail_toggle_js_contract() -> None:
    js = _cabinet_js()

    assert "data-cabinet-rail-toggle" in js
    assert "is-rail-pinned" in js
    assert 'event.key === "Escape"' in js
    assert 'toggle.setAttribute("aria-expanded"' in js
    assert 'toggle.setAttribute("data-tooltip", label)' not in js


def test_cabinet_rail_collapses_at_surface_breakpoint_without_resize_handler() -> None:
    js = _cabinet_js()

    for marker in (
        'shell.classList.contains("is-rail-pinned")',
        'const expandedMedia = window.matchMedia(',
        'shell.classList.contains("desktop-embedded")',
        '"(min-width: 900px)" : "(min-width: 981px)"',
        'expandedMedia.addEventListener("change", syncViewport)',
        'sessionStorage.getItem(railKey)',
        '"graf-settings-rail" : "graf-cabinet-rail"',
    ):
        assert marker in js
    assert "if (!event.matches) setRailPinned(shell, toggle, false)" not in js

    rail_source = js[js.index("const initCabinetRail") : js.index("let cabinetTooltipsReady")]
    assert 'window.addEventListener("resize"' not in rail_source
    assert 'sidebar.querySelectorAll("a[href]")' not in rail_source
    assert 'document.addEventListener("click"' not in rail_source


def test_calendar_display_refresh_avoids_page_reload_and_retry_limit() -> None:
    js = _cabinet_js()
    refresh = js[js.index("const refreshCalendarDisplay"):js.index("const initSettingsFormState")]
    assert "window.location.reload" not in refresh
    assert 'window.addEventListener("online"' in refresh
    assert 'document.addEventListener("visibilitychange"' in refresh
    assert "30000" in refresh
    assert "refreshAttempt" not in js
    assert "graf-calendar-sync-refresh" not in js


def test_feature_159_shared_shell_toggle_has_one_truthful_focusable_contract() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )
    toggle = re.search(r"<button[^>]+data-cabinet-rail-toggle[^>]*>", page)
    assert toggle is not None
    markup = toggle.group(0)
    assert page.count("data-cabinet-rail-toggle") == 1
    assert 'aria-controls="cabinet-sidebar"' in markup
    assert 'aria-expanded="false"' in markup
    assert 'aria-label="Показать боковую панель"' in markup
    assert 'title="Показать боковую панель"' in markup
    assert "data-tooltip=" not in markup
    assert 'data-rail-tooltip="Показать боковую панель"' in page

    js = _cabinet_js()
    for marker in (
        "Скрыть боковую панель",
        "Показать боковую панель",
        "toggle.focus({ preventScroll: true })",
        'shell.dataset.railReady = "true"',
    ):
        assert marker in js
    assert (
        'aria-label="{{ item.label }}"'
        in (
            SERVER_ROOT / "cabinet" / "templates" / "cabinet" / "components" / "sections.html"
        ).read_text()
    )


def test_feature_159_search_contract_reserves_icon_text_and_clear_space() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(
                q="русский запрос", status=None, access=None, sort="updated_desc"
            ),
            generated_at=datetime.now(UTC),
        )
    )
    assert page.count('id="meeting-search"') == 1
    assert 'aria-label="Поиск встреч"' in page
    css = _cabinet_css()
    assert (
        '.cabinet-search-control input[type="search"] {\n  padding-inline-start: 40px;\n  padding-inline-end: 34px;'
        in css
    )
    assert "pointer-events: none;" in css
    assert "min-width: 16px;" in css


def test_feature_159_download_and_profile_surface_contract_is_surface_aware() -> None:
    web = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        profile=cabinet_view_models.AccountProfileView(
            display_name="Длинное синтетическое имя пользователя",
            primary_email="synthetic-owner@example.test",
        ),
    )
    embedded = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        embedded=True,
        profile=cabinet_view_models.AccountProfileView(
            display_name="Длинное синтетическое имя пользователя",
            primary_email="synthetic-owner@example.test",
        ),
    )
    assert web.count("data-sidebar-download") == 1
    assert embedded.count("data-sidebar-download") == 0
    assert "data-profile-menu-root" in web
    assert "data-profile-menu-trigger" in web
    assert "data-profile-menu" in web
    assert 'aria-label="Открыть меню профиля"' in web
    for page, account_href, settings_href, quit_marker in (
        (web, "/settings/account", "/settings", False),
        (embedded, "/desktop/settings/account", "/desktop/settings", True),
    ):
        menu_match = re.search(
            r'<div class="sidebar-profile-menu"[^>]*>.*?</div>\n    </div>\n  </div>\n</aside>',
            page,
            flags=re.DOTALL,
        )
        assert menu_match is not None
        menu = menu_match.group(0)
        ordered_labels = (
            "Длинное синтетическое имя пользователя", "Вид", "Выйти",
        )
        assert all(menu.index(label) < menu.index(ordered_labels[index + 1]) for index, label in enumerate(ordered_labels[:-1]))
        assert ">Аккаунт</strong>" not in menu
        assert menu.count('role="separator"') == 2
        # Пункты-заглушки без действия не показываем, пока у них нет ссылок.
        assert menu.count('aria-disabled="true"') == 0
        assert "disabled" not in menu.replace("<fieldset data-settings-inputs disabled>", "")
        assert f'href="{account_href}"' in menu
        assert f'href="{settings_href}"' not in menu
        assert ('data-graf-app-quit' in menu) is quit_marker
        assert ("Закрыть GRAF" in menu) is quit_marker
        if quit_marker:
            assert menu.index("Выйти") < menu.index("Закрыть GRAF")
        for label in (
            "Сообщить о проблеме", "Записать сетевой журнал", "Диагностика сети",
            "Начало работы", "Что нового", "Центр помощи", "Конфиденциальность и обмен данными",
            "Техническая поддержка", "Обратная связь", "ТГ-канал",
        ):
            assert label not in menu
    assert 'data-account-preferences data-settings-autosave' in web
    assert 'data-account-preferences data-settings-autosave' in embedded
    assert 'aria-haspopup="menu"' not in web
    assert 'role="menu"' not in web
    assert 'role="menuitem"' not in web
    assert "Длинное синтетическое имя пользователя" in web
    assert "synthetic-owner@example.test" in web
    assert "provider_subject" not in web
    assert "candidate_identity_subject" not in web


def test_profile_menu_theme_and_disabled_action_contract_is_shared() -> None:
    script = _cabinet_js()
    css = _cabinet_css()
    sections = (
        SERVER_ROOT / "cabinet" / "templates" / "cabinet" / "components" / "sections.html"
    ).read_text()

    autosave = (SERVER_ROOT / "cabinet" / "static" / "cabinet" / "settings-autosave.js").read_text()
    assert "accountPreferencesAutoSave" not in script
    assert "form[data-settings-autosave]" in autosave
    assert "const url=new URL(form.action,location.href).href" in autosave
    assert "const queue=create(url," in autosave
    assert 'data-account-preferences-return' in sections
    assert 'data-settings-form-status' in sections
    assert 'data-profile-menu popover="manual" hidden' in sections
    assert "menu.showPopover()" in script
    assert "menu.hidePopover()" in script
    assert 'menu.matches(":popover-open")' in script
    assert 'style.setProperty("--profile-menu-bottom"' in script
    assert ".sidebar-profile-menu__item--disabled" in css
    assert ".sidebar-profile-menu__theme-form .theme-picker__options" in css
    assert ".sidebar-profile-menu__submenu" in css
    assert "inset: var(--profile-submenu-top, 8px) auto auto var(--profile-submenu-left, 8px);" in css
    assert "@media (max-width: 520px) {" in css
    assert "@media (max-width: 520px), (max-height: 620px) {" not in css
    assert ".sidebar-profile-menu__submenu[popover]" in css
    assert 'submenu.popover = "manual"' in script
    assert 'submenu.hidePopover()' in script
    assert 'menu.addEventListener("scroll"' in script
    assert "width: min(248px, calc(var(--profile-menu-viewport-width, 100vw) - 16px));" in css
    assert "inset: auto auto var(--profile-menu-bottom, calc(12px + 48px)) 8px;" in css
    assert "height: max-content;" in css
    assert "grid-auto-rows: max-content;" in css
    assert "align-content: start;" in css
    assert "syncDisclosurePosition" in script


def test_saved_theme_is_applied_to_the_full_cabinet_page() -> None:
    response = MeetingListResponse(
        items=[],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
        generated_at=datetime.now(UTC),
    )

    light = render_meeting_list_page(
        response,
        profile=cabinet_view_models.AccountProfileView(display_name="Тест", theme="light"),
    )
    system = render_meeting_list_page(
        response,
        profile=cabinet_view_models.AccountProfileView(display_name="Тест", theme="system"),
    )

    assert '<html lang="ru" data-theme="light">' in light
    assert '<html lang="ru" data-theme=' not in system


def test_feature_159_settings_use_one_primary_sidebar_and_canonical_meetings_return() -> None:
    for embedded, meetings_href in ((False, "/meetings"), (True, "/desktop/meetings")):
        page = render_settings_page(embedded=embedded, category="account")
        assert page.count("data-settings-primary-nav>") == 1
        assert page.count("data-settings-primary-nav-item") == 10
        assert f'href="{meetings_href}"' in page
        assert page.count('data-settings-primary-nav-item="account"') == 1
        primary_sidebar = re.search(
            r'<nav class="cabinet-sidebar-nav cabinet-sidebar-nav--settings".*?</nav>',
            page,
            flags=re.DOTALL,
        )
        assert primary_sidebar is not None
        assert primary_sidebar.group(0).count('aria-current="page"') == 1
        assert (
            page.count(
                '<nav class="cabinet-sidebar-nav cabinet-sidebar-nav--settings" '
                'aria-label="Навигация кабинета"'
            )
            == 1
        )

def test_list_shell_renders_audio_video_transcript_and_upload_icons() -> None:
    audio = _item()
    audio.artifacts = [
        ArtifactEgressState(
            artifact_class="audio",
            state="available",
            label="Audio",
            reason=None,
            action="download",
        )
    ]
    video = _item()
    video.source = "video_recording"
    text = _item()
    text.transcript_available = True
    text.artifacts = [
        ArtifactEgressState(
            artifact_class="transcript",
            state="available",
            label="Transcript",
            reason=None,
            action="download",
        )
    ]
    upload = _item()
    upload.source = "manual_upload"
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[audio, video, text, upload],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )

    assert 'data-icon="audio"' in page
    assert 'data-icon="video"' in page
    assert 'data-icon="transcript"' in page
    assert 'data-icon="upload"' in page
    assert 'data-media-kind="аудио"' in page
    assert 'data-media-kind="видео"' in page
    assert 'data-media-kind="расшифровка"' in page
    assert 'data-media-kind="медиа"' in page
    assert "▣" not in page


def test_list_shell_renders_server_upload_progress_in_recording_row() -> None:
    item = _item()
    item.status = "uploading"
    item.status_label = "Uploading"
    item.upload = MeetingUploadProgressState(
        status="uploading",
        label="Отправляем",
        uploaded_bytes=24,
        total_bytes=40,
        progress_percent=60,
        is_active=True,
    )

    page = render_meeting_list_page(
        MeetingListResponse(
            items=[item],
            filters=MeetingFilterState(
                q="uploading", status=None, access=None, sort="updated_desc"
            ),
            generated_at=datetime.now(UTC),
        ),
        poll_url="/meetings?q=uploading",
    )

    assert "Отправляем 60%" in page
    assert 'aria-label="Прогресс отправки записи"' in page
    assert 'aria-valuenow="60"' in page
    assert 'style="width: 60%"' in page
    assert "data-upload-progress-active" in page
    assert 'data-upload-progress-percent="60"' in page
    assert "data-upload-progress-announcer" in page
    assert 'aria-live="polite" aria-atomic="true"' in page
    assert 'hx-trigger="every 1s"' in page
    assert 'hx-get="/meetings?q=uploading"' in page
    assert "◁" not in page


def test_list_shell_projects_processing_without_replacing_the_full_list() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        poll_url="/meetings",
    )

    assert "Проектный синк" in page
    assert "Спикеры определяются · расшифровка готовится" in page
    assert "data-upload-progress-poll" not in page
    assert 'hx-trigger="every 1s"' not in page


def test_list_shell_projects_submitted_recordings_without_full_list_poll() -> None:
    item = _item()
    item.status = "submitted"
    item.status_label = "Submitted"
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[item],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="started_desc"),
            generated_at=datetime.now(UTC),
        ),
        poll_url="/meetings",
    )

    assert "Обрабатывается" in page
    assert "Спикеры определяются · расшифровка готовится" in page
    assert "data-upload-progress-poll" not in page
    assert 'hx-trigger="every 1s"' not in page


def test_list_shell_stops_polling_terminal_private_failure_states() -> None:
    terminal_meeting = _item()
    terminal_meeting.status = "submitted"
    terminal_meeting.status_label = "Submitted"
    terminal_meeting._presentation_meeting_status = "expired"
    terminal_upload = _item()
    terminal_upload.status = "uploading"
    terminal_upload.status_label = "Uploading"
    terminal_upload.upload = MeetingUploadProgressState(
        status="expired",
        label="Нужна помощь",
        uploaded_bytes=24,
        total_bytes=40,
        is_active=False,
    )

    for item in (terminal_meeting, terminal_upload):
        page = render_meeting_list_page(
            MeetingListResponse(
                items=[item],
                filters=MeetingFilterState(
                    q=None,
                    status=None,
                    access=None,
                    sort="started_desc",
                ),
                generated_at=datetime.now(UTC),
            ),
            poll_url="/meetings",
        )

        assert "Не удалось обработать" in page
        assert "Спикеры определяются · расшифровка готовится" not in page
        assert "data-upload-progress-poll" not in page
        assert 'hx-trigger="every 1s"' not in page


def test_desktop_empty_list_polls_for_new_local_uploads() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        embedded=True,
        poll_url="/desktop/meetings",
    )

    assert "Пока нет встреч" in page
    assert 'hx-trigger="every 1s"' in page
    assert 'hx-get="/desktop/meetings"' in page


@pytest.mark.parametrize(
    ("poll_step", "interval"),
    [(0, 1), (59, 1), (60, 3), (159, 3), (160, 10), (5000, 10), (-4, 1)],
)
def test_meeting_list_polling_slows_down_the_longer_it_waits(poll_step: int, interval: int) -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        embedded=True,
        poll_url="/desktop/meetings",
        poll_step=poll_step,
    )

    assert f'hx-trigger="every {interval}s"' in page
    assert f'"poll": {max(0, poll_step) + 1}' in page


def test_ready_meeting_list_polls_while_playback_is_preparing() -> None:
    item = _item().model_copy(
        update={
            "status": "ready",
            "playback": PlaybackReviewState(
                state="preparing",
                reason_code="normalization_running",
                label="Аудио готовится",
                automatic_recovery=True,
            ),
        }
    )
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[item],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        poll_url="/meetings",
    )

    assert "data-upload-progress-poll" in page
    assert 'hx-get="/meetings"' in page


def test_list_delete_ui_keeps_bounded_copy_and_metadata_only_surface() -> None:
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )

    assert "GRAF" in page
    assert "везде, где ее контролирует GRAF" in page
    assert "Это действие нельзя отменить" in page
    assert "Обсудили запуск кабинета встреч" not in page
    assert "fixture-mediascribe-private-job-id" not in page
    assert "storage_object_key" not in page
    assert "signed_url" not in page


def test_list_delete_script_json_encodes_bounded_copy(monkeypatch) -> None:
    monkeypatch.setattr(
        "twobrain_rec_server.cabinet.rendering.BOUNDED_DELETE_COPY", 'Delete "quoted"\ncopy'
    )

    page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )
    script = _cabinet_js()

    assert 'name="confirmation_boundary"' in page
    assert "Delete &quot;quoted&quot;" in page
    assert 'confirmation_boundary: "Delete' not in script
    assert "new FormData(form)" in script
    assert "fetch(form.action" in script
    assert "if (!response.ok)" in script
    assert '"HX-Request": "true"' in script
    assert "playbackRecoveryRequest = fetch(pollUrl" in script


def test_detail_shell_renders_tabs_and_gated_actions() -> None:
    page = render_meeting_detail_page(_review())

    assert page.count("data-meeting-detail-header") == 1
    header = page.split("data-meeting-detail-header", 1)[1].split('class="detail-main"', 1)[0]
    assert 'class="meeting-detail-actions"' in header
    assert 'class="meeting-detail-identity"' in header
    assert 'id="meeting-share-host"' in header
    assert header.count('role="tablist"') == 1
    assert "Итоги" in page
    assert "Расшифровка" in page
    assert 'role="tablist" aria-label="Содержимое встречи"' in page
    assert 'data-detail-tab="recording"' in page
    assert 'aria-selected="true" aria-controls="detail-panel-recording"' in page
    assert 'data-detail-panel="outcomes" data-summary-current-result tabindex="-1" hidden' in page
    assert 'data-detail-panel="recording"' in page
    assert '<h2 class="sr-only">Итоги</h2>' in page
    assert "const activateDetailTab = (name, { updateUrl = true } = {})" in _cabinet_js()
    assert "Расшифровка готовится" in page
    assert "Поделиться" in page
    assert "data-share-dialog-open" in page
    assert "Еще" in page
    assert 'data-meeting-panel-open="more"' in page
    assert "Видимость для команды" not in page
    assert "Публичные ссылки" not in page
    assert 'data-boundary-copy="Files already downloaded' in page
    assert "Удалить встречу…" not in page
    assert "Request deletion" not in page
    assert "Удалить встречу?" not in page


@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("delete_state", ["available", "disabled"])
def test_detail_delete_dialog_is_brief_and_preserves_confirmation_form(
    embedded: bool, delete_state: str
) -> None:
    review = _review()
    review.governance.delete.state = delete_state
    page = render_meeting_detail_page(review, embedded=embedded, csrf_token="synthetic-csrf")
    match = re.search(r'<dialog id="meeting-delete-dialog".*?</dialog>', page, re.S)
    if delete_state != "available":
        assert match is None
        return

    assert match is not None
    dialog = match.group()
    base = "/desktop/meetings" if embedded else "/meetings"
    assert f'action="{base}/{review.meeting.meeting_id}/deletion-requests"' in dialog
    assert 'name="csrf_token" value="synthetic-csrf"' in dialog
    assert 'name="confirmation_boundary" value="Delete this meeting everywhere GRAF controls."' in dialog
    assert 'aria-labelledby="meeting-delete-title"' in dialog
    assert "Встреча будет удалена из GRAF. Восстановить ее не получится." in dialog
    assert "Удаление не затронет скачанные и отправленные копии." not in dialog
    assert dialog.count("<p") == 1
    assert dialog.count("<button") == 2
    assert 'type="button" data-meeting-delete-dialog-cancel>Отмена</button>' in dialog
    assert 'type="submit" class="danger-button" data-meeting-delete-dialog-confirm>Удалить</button>' in dialog
    assert "<a " not in dialog
    assert all(name not in dialog for name in ("Generation Call", "Langfuse", "Temporal History"))


def test_detail_shell_explains_disabled_share_without_hover_only_copy() -> None:
    review = _review()
    review.governance.share.state = "disabled"

    page = render_meeting_detail_page(review)

    assert 'aria-describedby="meeting-share-disabled-reason"' in page
    assert 'id="meeting-share-disabled-reason">Поделиться пока недоступно' in page
    assert 'title="Поделиться пока недоступно' not in page


def test_detail_shell_hides_more_when_no_action_or_detail_is_available() -> None:
    review = _review()
    review.content_exports = None
    review.governance.download.state = "disabled"
    review.governance.delete.state = "planned"
    review.artifacts = []
    review.activity.items = []
    review.speakers.speakers = []
    review.provenance.media_revision_id = None
    review.provenance.local_media_revision_id = None
    review.calendar_context = None
    review.deletion_truth_copy = ""

    page = render_meeting_detail_page(review)

    assert 'data-meeting-panel-open="more"' not in page
    assert 'id="meeting-context-more"' not in page


def test_playback_panel_reference_controls_and_true_short_segments() -> None:
    review = _review()
    review.playback = PlaybackReviewState(available=True, duration_seconds=7200, playback_path="/synthetic.wav")
    review.speakers = SpeakerReviewState(available=True, assignment_state="available", speakers=[
        SpeakerLane(speaker_key="alpha", label="А", talk_time_percent=20,
                    segments=[SpeakerLaneSegment(start_seconds=2, end_seconds=2.05)]),
        SpeakerLane(speaker_key="beta", label="Б", talk_time_percent=80,
                    segments=[SpeakerLaneSegment(start_seconds=3, end_seconds=4)]),
    ])
    page = render_meeting_detail_page(review)
    for marker in ("data-playback-timeline-toggle", "data-playback-listen-toggle", "data-playback-next",
                   "data-playback-speed-menu", "data-listen-speaker", "data-playback-avatar"):
        assert marker in page
    assert page.count("data-playback-speed-option=") == 5
    assert page.index('data-speaker-lane="beta"') < page.index('data-speaker-lane="alpha"')
    assert 'timeline-lane speaker-color-1" data-speaker-lane="alpha"' in page
    assert "width:0.000694%" in page
    assert 'data-playback-progress type="range" min="0" max="7200" step="0.01"' in page
    assert page.count("<audio ") == 1
    assert "data-playback-trim" not in page


def test_playback_panel_documents_keyboard_shortcuts_in_a_labelled_dialog() -> None:
    review = _review()
    review.playback = PlaybackReviewState(available=True, duration_seconds=600, playback_path="/synthetic.wav")

    page = render_meeting_detail_page(review)

    assert 'data-playback-shortcuts-open aria-haspopup="dialog" aria-label="Горячие клавиши плеера"' in page
    dialog = page[page.index('<dialog class="playback-shortcuts-dialog"'):]
    dialog = dialog[: dialog.index("</dialog>")]
    assert 'aria-labelledby="playback-shortcuts-title"' in dialog
    assert 'id="playback-shortcuts-title"' in dialog
    for text in ("Пробел", "Назад на 15 секунд", "Вперед на 15 секунд", "К предыдущей реплике", "К следующей реплике"):
        assert text in dialog
    assert 'method="dialog"' in dialog
    assert "ё" not in dialog.lower()


def test_meeting_detail_has_a_transcript_search_that_stays_hidden_without_transcript() -> None:
    ready = _review()
    ready.transcript.available = True
    page = render_meeting_detail_page(ready)

    form = page[page.index('<form class="transcript-search"'):]
    form = form[: form.index("</form>")]
    assert 'role="search"' in form
    assert 'aria-label="Поиск по расшифровке"' in form
    assert 'for="transcript-search-input"' in form
    assert 'id="transcript-search-input"' in form
    assert " hidden" not in form.split(">", 1)[0]
    assert 'aria-label="Предыдущее совпадение"' in form
    assert 'aria-label="Следующее совпадение"' in form
    assert page.index("data-transcript-search") < page.index("data-playback-transcript")
    assert "ё" not in form.lower()

    pending = _review()
    pending.transcript.available = False
    hidden_page = render_meeting_detail_page(pending)
    hidden_form = hidden_page[hidden_page.index('<form class="transcript-search"'):]
    assert " hidden" in hidden_form.split(">", 1)[0]


def test_detail_shell_renders_playback_player_and_seekable_timestamps() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        duration_seconds=120,
        speed_options=[0.75, 1.0, 1.25, 1.5, 2.0],
        unavailable_reason="none",
        playback_path=f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback",
        policy_label="Аудио доступно для проверки",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    review.transcript = TranscriptReviewState(
        available=True,
        language="ru",
        search_enabled=True,
        segments=[
            TranscriptSegmentView(
                segment_id="safe-segment-1",
                sequence=0,
                start_seconds=0.0,
                end_seconds=10.0,
                timestamp_label="00:00",
                speaker_label="SPEAKER_00",
                source_role="canonical_mixed",
                text="Безопасный синтетический текст.",
                seekable=True,
                seek_seconds=0.0,
            ),
            TranscriptSegmentView(
                segment_id="safe-segment-2",
                sequence=1,
                start_seconds=12.5,
                end_seconds=20.0,
                timestamp_label="00:12",
                speaker_label="SPEAKER_01",
                source_role="canonical_mixed",
                text="Еще один безопасный синтетический текст.",
                seekable=True,
                seek_seconds=12.5,
            ),
        ],
    )

    page = render_meeting_detail_page(review)

    assert 'class="playback-bar detail-playback"' in page
    assert 'aria-label="Воспроизведение записи"' in page
    assert "data-playback-transcript" in page
    assert 'data-playback-live-status role="status" aria-live="polite"' in page
    assert "data-playback-shell" in page
    assert '<audio class="playback-audio" data-playback-player preload="metadata"' in page
    assert '<audio data-playback-player controls preload="metadata"' not in page
    assert f'src="/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback"' in page
    assert 'data-source-mode="stored_review_m4a"' in page
    assert "data-playback-toggle" in page
    assert 'data-playback-toggle aria-label="Воспроизвести"' in page
    assert 'data-playback-play-icon' in page
    assert 'data-playback-pause-icon hidden' in page
    assert "data-playback-error" in page
    assert 'role="status" aria-live="polite" hidden' in page
    assert "Воспроизведение временно недоступно." in page
    assert 'data-playback-skip="-15"' in page
    assert 'data-playback-skip="15"' in page
    assert "data-playback-current" in page
    assert "data-playback-duration" in page
    assert "data-playback-speed-toggle" in page
    assert 'data-seek-seconds="0.0"' in page
    assert 'data-seek-seconds="12.5"' in page
    assert 'class="timestamp timestamp-seek"' in page
    script = _cabinet_js()
    assert "player.currentTime = Math.max(0, seconds);" in script
    assert "void player.play().catch(() => reportPlaybackFailure(player));" in script
    assert 'toggle.setAttribute("aria-label", tr("detail.playback_play", "Воспроизвести"));' in script
    assert "syncTime();" in script
    assert (
        'toggle?.setAttribute("aria-label", playing ? tr("detail.playback_pause", "Приостановить") : tr("detail.playback_play", "Воспроизвести"))' in script
    )
    assert 'player.addEventListener("error", () => reportPlaybackFailure(player))' in script
    assert "recoverySignature(currentPlayback) === recoverySignature(nextPlayback)" in script
    assert "currentPlayback.replaceWith(nextPlayback)" in script
    assert "currentTranscript.replaceWith(nextTranscript)" in script
    assert "[404, 410].includes(response.status)" in script
    assert "renderMeetingDetailRecovery(detail, recoveryKind)" in script
    assert "recoverMeetingDetailFromResponse(response)" in script
    assert 'new URL(response.url, window.location.href).pathname === "/login"' in script
    assert "detail.replaceWith(recovery)" in script
    assert 'querySelector(".playback-bar")' in script
    assert "player?.pause?.()" in script
    assert 'player?.removeAttribute?.("src")' in script
    assert "player?.load?.()" in script
    assert "playback?.remove()" in script
    assert 'document.querySelector("[data-meeting-detail-recovery-template]")' in script
    assert "cloneNode(true)" in script
    assert 'document.createElement("h1")' not in script
    assert 'state.setAttribute("aria-labelledby", title.id)' in script
    assert "document.title = `${copy[0]} - GRAF`" in script
    assert "neutralizePrivateLocation(listPath)" in script
    assert "window.location.replace(neutralPath)" in script
    assert "if (!detail.isConnected) return" in script
    assert "if (!response.ok)" in script
    assert "showPlaybackRecoveryNotice(detail)" in script
    assert "clearPlaybackRecoveryNotice(detail)" in script
    assert "Не удалось обновить статус. GRAF попробует снова автоматически." in script
    assert "dataset.playbackRecoveryCopy" in script
    assert "stopPlaybackRecoveryPolling()" in script


def test_detail_shell_prefers_derived_turns_and_keeps_raw_fallback_safe() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        duration_seconds=120,
        speed_options=[0.75, 1.0, 1.25, 1.5, 2.0],
        unavailable_reason="none",
        playback_path=f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback",
        policy_label="Аудио доступно для проверки",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    review.transcript = TranscriptReviewState(
        available=True,
        language="ru",
        search_enabled=True,
        segments=[
            TranscriptSegmentView(
                segment_id="raw-only-id",
                sequence=0,
                start_seconds=10.0,
                end_seconds=11.0,
                timestamp_label="00:10",
                speaker_label="SPEAKER_00",
                source_role="canonical_mixed",
                text="raw fragment must not be rendered when a turn exists",
                seekable=True,
                seek_seconds=10.0,
            )
        ],
        speaker_turns=[
            TranscriptSpeakerTurnView(
                turn_id="turn-id",
                sequence=0,
                start_seconds=10.0,
                end_seconds=12.0,
                timestamp_label="00:10",
                speaker_label="SPEAKER_00",
                source_role="canonical_mixed",
                text="<synthetic merged turn>",
                source_segment_ids=["raw-only-id", "raw-second-id"],
                seekable=True,
                seek_seconds=10.0,
            )
        ],
    )

    page = render_meeting_detail_page(review)

    assert "&lt;synthetic merged turn&gt;" in page
    assert "raw fragment must not be rendered when a turn exists" not in page
    assert 'data-seek-seconds="10.0"' in page
    assert 'data-source-segments="raw-only-id raw-second-id"' in page
    assert "data-playback-transcript" in page


def test_cabinet_web_py_no_longer_owns_inline_page_scripts() -> None:
    source = CABINET_WEB.read_text()

    assert "<script" not in source
    assert "_meeting_list_script" not in source
    assert "_detail_tabs_script" not in source
    assert "_playback_script" not in source
    assert "_render_code_entry_script" not in source
    assert "_render_auth_transition_script" not in source


def test_auth_page_composition_lives_in_templates() -> None:
    source = CABINET_WEB.read_text()

    assert 'class="auth-page"' not in source
    assert 'class="auth-panel"' not in source
    assert (CABINET_AUTH_TEMPLATES / "login.html").exists()
    assert (CABINET_AUTH_TEMPLATES / "signup.html").exists()
    assert (CABINET_AUTH_TEMPLATES / "email_code.html").exists()


def test_auth_pages_do_not_render_dead_controls_or_internal_jargon() -> None:
    login = render_login_page(workspace_id=uuid4(), providers=[])
    signup = render_signup_page(workspace_id=uuid4(), providers=[])
    unconfigured_login = render_login_page(workspace_id=None, providers=[])
    unconfigured_signup = render_signup_page(workspace_id=None, providers=[])

    for page in (login, signup):
        assert 'href="#"' not in page
        assert 'aria-disabled="true"' not in page
        assert "SSO" not in page
        assert "OAuth" not in page
        assert "Зачем GRAF доступ к календарю?" not in page
        # Неработающие «скоро»-провайдеры не показываются на экране входа.
        assert "Появятся скоро" not in page
        assert "auth-planned" not in page
    for page in (unconfigured_login, unconfigured_signup):
        assert "серверные настройки" not in page
        assert "временно недоступ" in page


def test_login_methods_sentence_lists_every_enabled_provider() -> None:
    from types import SimpleNamespace

    providers = [
        SimpleNamespace(provider="yandex", enabled=True, label="Yandex"),
        SimpleNamespace(provider="vk", enabled=True, label="VK"),
    ]
    both = render_login_page(workspace_id=uuid4(), providers=providers)
    assert "Войти можно через Яндекс ID, VK ID, Mail.ru, Одноклассники или по коду из письма." in both

    yandex_only = render_login_page(workspace_id=uuid4(), providers=providers[:1])
    assert "Mail.ru" not in yandex_only.split("auth-signup")[1]
    assert "Войти можно через Яндекс ID или по коду из письма." in yandex_only

    none = render_login_page(workspace_id=uuid4(), providers=[])
    assert "Войти можно по коду из письма." in none


def test_email_code_page_states_the_real_code_lifetime() -> None:
    from twobrain_rec_server.cabinet.auth_rendering import render_email_code_page

    page = render_email_code_page(
        email="synthetic@example.test",
        state_nonce="synthetic-nonce",
        next_path="/meetings",
        code_ttl_seconds=900,
    )
    assert "Код действует 15 минут." in page
    assert "ограниченное время" not in page
    assert "Код действует 1 минуту." in render_email_code_page(
        email="synthetic@example.test", state_nonce="n", next_path="/meetings", code_ttl_seconds=60
    )
    unknown = render_email_code_page(
        email="", state_nonce="", next_path="/meetings", error="email_code_expired"
    )
    assert 'placeholder="name@company.ru"' in unknown
    assert "you@example.com" not in unknown


def test_auth_pages_link_to_current_product_terms_and_privacy_notice() -> None:
    login = render_login_page(workspace_id=uuid4(), providers=[])
    signup = render_signup_page(workspace_id=uuid4(), providers=[])

    for page in (login, signup):
        assert (
            '<a class="mini-link" href="/privacy">'
            "Политикой обработки персональных данных</a>" in page
        )
        assert "Политикой конфиденциальности</span>" not in page

    assert '<a class="mini-link" href="/terms">Условиями использования</a>' in login
    assert '<a class="mini-link" href="/terms">Условия использования</a>' in signup
    assert "Перед входом ознакомьтесь" in login
    assert "Создавая аккаунт, вы принимаете" in signup
    assert "Для регистрации по почте" in signup


def test_login_page_links_to_app_download_handoff() -> None:
    page = render_login_page(workspace_id=uuid4(), providers=[], next_path="/meetings")

    assert 'class="auth-download auth-download--browser"' in page
    assert page.count('href="/download"') == 1
    assert "Скачать приложение" in page
    assert "Приложение нужно для записи встреч." not in page


def test_embedded_login_does_not_offer_app_download() -> None:
    page = render_login_page(
        workspace_id=uuid4(),
        providers=[],
        next_path="/desktop/meetings",
        error="auth_session_invalid",
    )

    assert "/download" not in page
    assert "Скачать приложение" not in page
    assert "Сессия не найдена. Войдите снова." in page
    assert 'action="/login/email/start"' in page


def _review_with_renameable_turns(*, can_rename: bool, shared: bool = False) -> MeetingReviewResponse:
    review = _review()
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="available",
        can_rename=can_rename,
        speakers=[
            SpeakerLane(
                speaker_key="spk_stable_a",
                label="SPEAKER_00",
                display_name="Анна",
                talk_time_percent=60,
                can_rename=True,
            ),
            SpeakerLane(
                speaker_key="spk_stable_b",
                label="SPEAKER_01",
                talk_time_percent=40,
                can_rename=False,
            ),
        ],
    )
    review.transcript = TranscriptReviewState(
        available=True,
        language="ru",
        search_enabled=True,
        speaker_turns=[
            TranscriptSpeakerTurnView(
                turn_id=f"turn-{index}",
                sequence=index,
                start_seconds=index * 10,
                end_seconds=index * 10 + 8,
                timestamp_label=f"00:{index * 10:02d}",
                speaker_key=key,
                speaker_label=label,
                source_role="canonical_mixed",
                text=f"Синтетическая реплика {index}.",
            )
            for index, (key, label) in enumerate(
                [("spk_stable_a", "Анна"), ("spk_stable_b", "SPEAKER_01"), ("spk_stable_a", "Анна")]
            )
        ],
    )
    return review


def test_transcript_speaker_label_opens_inline_rename_with_same_route() -> None:
    review = _review_with_renameable_turns(can_rename=True)
    page = render_meeting_detail_page(review, csrf_token="csrf-test")
    meeting_id = review.meeting.meeting_id
    route = f"/meetings/{meeting_id}/speakers/spk_stable_a"

    # Реплики разрешенного спикера: метка стала кнопкой с тем же адресом, что у отдельной формы.
    assert page.count("data-speaker-rename-open") == 2
    assert page.count(f'data-speaker-rename-action="{route}"') == 2
    assert 'data-speaker-name-value="Анна"' in page
    assert 'aria-expanded="false" title="Переименовать спикера"' in page
    assert "переименовать спикера</span>" in page
    # Спикер без права переименования остается обычным текстом.
    assert "spk_stable_b" in page
    assert 'data-speaker-rename-action="/meetings/' + str(meeting_id) + '/speakers/spk_stable_b' not in page
    assert '<span class="speaker-label">SPEAKER_01</span>' in page
    # Поиск по расшифровке читает только .text: метка спикера в него не попадает.
    assert page.count('<div class="text"') == 3

    embedded = render_meeting_detail_page(review, embedded=True, csrf_token="csrf-test")
    assert f'data-speaker-rename-action="/desktop/meetings/{meeting_id}/speakers/spk_stable_a"' in embedded


def test_transcript_speaker_label_stays_text_without_rename_right() -> None:
    page = render_meeting_detail_page(_review_with_renameable_turns(can_rename=False))
    assert "data-speaker-rename-open" not in page
    assert '<span class="speaker-label">Анна</span>' in page


def test_transcript_inline_rename_script_uses_shared_form_contract() -> None:
    script = _cabinet_js()
    assert "openInlineSpeakerRename" in script
    assert "speakerNameErrorText" in script
    css = _cabinet_css()
    assert ".speaker-rename:focus-visible" in css


def test_detail_shell_renders_speaker_timeline_segments() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        duration_seconds=120,
        speed_options=[0.75, 1.0, 1.25, 1.5, 2.0],
        unavailable_reason="none",
        playback_path=f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback",
        policy_label="Аудио доступно для проверки",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="reserved",
        degraded_reason=None,
        speakers=[
            SpeakerLane(
                speaker_key="speaker_00",
                label="SPEAKER_00",
                talk_time_percent=35,
                source_roles=["canonical_mixed"],
                segments=[SpeakerLaneSegment(start_seconds=0.0, end_seconds=12.0)],
            ),
            SpeakerLane(
                speaker_key="speaker_01",
                label="SPEAKER_01",
                talk_time_percent=65,
                source_roles=["canonical_mixed"],
                segments=[SpeakerLaneSegment(start_seconds=30.0, end_seconds=90.0)],
            ),
        ],
    )
    review.transcript = TranscriptReviewState(
        available=True,
        language="ru",
        search_enabled=True,
        speaker_turns=[
            TranscriptSpeakerTurnView(
                turn_id="synthetic-turn",
                sequence=0,
                start_seconds=0,
                end_seconds=40,
                timestamp_label="00:00",
                speaker_key="speaker_00",
                speaker_label="Очень длинное имя спикера для проверки подписи",
                source_role="canonical_mixed",
                text="Безопасный синтетический текст.",
                seekable=True,
                seek_seconds=0,
            )
        ],
    )

    page = render_meeting_detail_page(review)

    assert "data-speaker-timeline" in page
    assert 'data-speaker-timeline-default-height="120"' in page
    assert 'aria-valuemin="48" aria-valuemax="120" aria-valuenow="120"' in page
    assert page.count("data-speaker-timeline-hint") == 0
    assert page.index("</main>") < page.index("data-playback-shell")
    assert 'data-lane-segment' in page
    assert 'data-speaker-lane="speaker_00"' in page
    assert 'data-speaker-lane="speaker_01"' in page
    assert page.count("data-timeline-track") == 2
    assert (
        'aria-label="Дорожка SPEAKER_00: стрелки перемещают позицию"'
        in page
    )
    assert page.count("data-timeline-playhead") == 2
    assert 'if (!event.detail) return' in _cabinet_js()
    assert "track.click();" not in _cabinet_js()
    assert page.count("data-lane-segment") == 2
    assert 'title="SPEAKER_00 00:00-00:12"' in page
    assert 'aria-label="SPEAKER_01 00:30-01:30"' in page
    css = _cabinet_css()
    assert "--timeline-label-width: 86px" in css
    assert (
        "grid-template-columns: var(--timeline-label-width) minmax(0, 1fr) var(--timeline-value-width)"
        in css
    )
    assert ".playback-range-thumb" in css
    assert "width: 16px" in css
    assert "--playback-clearance" not in css
    assert ".timeline-lane.is-active" in css
    assert ".segment.is-current" in css
    assert ".speaker {" in css and "color: var(--muted)" in css
    assert ".text { color: var(--text)" in css
    assert ".speaker-color-1 { --speaker-color: var(--speaker-color-1, #8f7fff); }" in css
    assert "background: var(--speaker-color)" in css
    assert ".speaker-color-6 { --speaker-color: var(--speaker-color-6, var(--pink)); }" in css
    assert "--speaker-color-1: #4f3ad0;" in css
    assert "--speaker-color-5: #0a6b62;" in css
    assert 'class="timeline-lane speaker-color-1"' in page
    assert 'class="timeline-lane speaker-color-2"' in page
    assert page.count("speaker-color-1") >= 4
    assert 'class="segment speaker-color-1"' in page
    assert "left:0.000000%" in page
    assert "width:10.000000%" in page
    assert "left:25.000000%" in page
    assert "width:50.000000%" in page
    script = _cabinet_js()
    assert 'const seekTo = (seconds, { follow = true, autoplay = false, sourceIds = "" } = {}) =>' in script
    assert 'detailMain.style.setProperty("--playback-clearance"' not in script
    assert "new ResizeObserver(syncPlaybackClearance).observe(shell)" not in script
    assert 'const followTranscript = (seconds, sourceIds = "") =>' in script
    assert 'lane.classList.toggle("is-active"' in script


def test_speaker_timeline_resize_contract_scales_with_synthetic_row_count() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        can_play=True,
        state="available",
        duration_seconds=240,
        speed_options=[1.0],
        playback_path="/synthetic-review.m4a",
        policy_label="Аудио доступно для проверки",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )

    def speaker(index: int) -> SpeakerLane:
        return SpeakerLane(
            speaker_key=f"speaker_{index:02d}",
            label=f"SPEAKER_{index:02d}",
            talk_time_percent=100 // max(1, index + 1),
            segments=[SpeakerLaneSegment(start_seconds=float(index), end_seconds=float(index + 1))],
        )

    rendered = {}
    for count in (1, 2, 3, 4, 12, 40):
        review.speakers = SpeakerReviewState(
            available=True,
            assignment_state="available",
            can_rename=True,
            speakers=[speaker(index) for index in range(count)],
        )
        rendered[count] = render_meeting_detail_page(review, embedded=count >= 12)

    for count, page in rendered.items():
        assert f'data-speaker-timeline-count="{count}"' in page
        assert page.count("data-speaker-timeline-resize") == 1
        assert "data-speaker-timeline-shell" in page

    assert 'class="app-shell desktop-embedded"' in rendered[12]


def test_detail_shell_renders_speaker_name_editor_only_for_authorized_review() -> None:
    review = _review()
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="reserved",
        can_rename=True,
        speakers=[
            SpeakerLane(
                speaker_key="speaker_00",
                label="Мария",
                display_name="Мария",
                talk_time_percent=100,
                segments=[SpeakerLaneSegment(start_seconds=0, end_seconds=10)],
            )
        ],
    )

    editable = render_meeting_detail_page(review, csrf_token="synthetic-csrf")
    workspace_id = uuid4()
    shared_review = review.model_copy(update={"playback": PlaybackReviewState(available=True, duration_seconds=20, playback_path="/synthetic.m4a", source_mode="stored_review_m4a", included_sources=["canonical_mixed"])})
    for embedded in (False, True):
        shared = render_meeting_detail_page(shared_review, embedded=embedded, shared_workspace_id=workspace_id)
        prefix = "/desktop/meetings" if embedded else "/meetings"
        assert f'action="{prefix}/{review.meeting.meeting_id}/speakers/speaker_00?workspace_id={workspace_id}"' in shared
        assert f'hx-get="{prefix}/{review.meeting.meeting_id}/share?workspace_id={workspace_id}"' in shared
    review.speakers.can_rename = False
    readonly = render_meeting_detail_page(review, csrf_token="synthetic-csrf")

    assert "data-speaker-name-form" in editable
    assert 'name="display_name" value="Мария"' in editable
    assert 'name="csrf_token" value="synthetic-csrf"' in editable
    assert f'action="/meetings/{review.meeting.meeting_id}/speakers/speaker_00"' in editable
    assert "data-speaker-name-error" in editable
    assert "initSpeakerNameForms" in _cabinet_js()
    assert "data-speaker-name-form" not in readonly
    assert "Мария" in readonly


def test_playback_timeline_keeps_full_width_lanes_and_separate_speaker_manager() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        can_play=True,
        state="available",
        duration_seconds=40,
        speed_options=[1.0],
        playback_path="/synthetic.wav",
        policy_label="Аудио доступно",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="available",
        can_rename=True,
        speakers=[
            SpeakerLane(
                speaker_key="speaker_00",
                label="Очень длинное имя спикера для проверки подписи",
                talk_time_percent=100,
                segments=[SpeakerLaneSegment(start_seconds=0, end_seconds=40)],
            )
        ],
    )

    page = render_meeting_detail_page(review, csrf_token="synthetic-csrf")
    css = _cabinet_css()
    script = _cabinet_js()

    assert 'class="timeline-scale playback-scale"' in page
    assert 'class="timeline-scale lane-scale"' in page
    assert "data-speaker-name-open" in page
    assert "Очень длинное имя спикера для проверки подписи" in page
    assert "data-speaker-manager" in page
    assert "data-speaker-manager-toggle" in page
    assert 'aria-controls="speaker-manager-popover"' in page
    assert 'id="speaker-manager-popover"' in page
    assert 'aria-controls="speaker-manager-form-speaker_00"' in page
    assert 'id="speaker-manager-form-speaker_00"' in page
    assert page.count("data-speaker-name-form") == 1
    assert ".timeline-scale" in css
    assert ".playback-scale .playback-progress" in css
    assert ".playback-range-thumb" in css
    assert "grid-column: 2;" in css
    assert ".lane-scale" in css
    assert ".timeline-speaker-name {" not in css
    assert ".speaker-manager-popover" in css
    assert ".speaker-manager-popover[hidden]" in css
    assert "row-gap: 1px;" in css
    assert "max-height: 120px;" in css
    assert "overflow-wrap: anywhere;" in css
    assert "data-speaker-name-open" in script
    assert "data-speaker-manager-toggle" in script
    assert "data-speaker-name-cancel" in script
    assert 'event.key !== "Escape"' in script


def test_speaker_ui_counts_only_confirmed_people_and_labels_talk_time() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        can_play=True,
        state="available",
        duration_seconds=40,
        speed_options=[1.0],
        playback_path="/synthetic.wav",
        policy_label="Аудио доступно",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="reserved",
        can_rename=True,
        speakers=[
            SpeakerLane(
                speaker_key="speaker_00",
                label="SPEAKER_00",
                talk_time_percent=90,
                segments=[SpeakerLaneSegment(start_seconds=0, end_seconds=36)],
            ),
            SpeakerLane(
                speaker_key="unknown",
                label="Спикер не определен",
                talk_time_percent=10,
                segments=[SpeakerLaneSegment(start_seconds=36, end_seconds=40)],
                confirmed=False,
                can_rename=False,
            ),
        ],
    )

    page = render_meeting_detail_page(review, csrf_token="synthetic-csrf")

    assert "Спикеры · 1" in page
    assert "Спикеры · 2" not in page
    assert 'title="Доля распознанной речи"' in page
    assert page.count("speaker-manager-marker ") == 1
    assert 'timeline-lane speaker-color-1" data-speaker-lane="speaker_00"' in page
    assert 'timeline-lane speaker-color-0" data-speaker-lane="unknown"' in page
    assert 'data-speaker-attribution-notice' not in page


def test_degraded_transcript_explains_that_text_is_preserved() -> None:
    review = _review()
    review.transcript = TranscriptReviewState(
        available=True,
        search_enabled=True,
        result_state="degraded_provider_result",
    )

    page = render_meeting_detail_page(review)

    assert 'data-speaker-attribution-notice' in page
    assert "Текст записи сохранен" in page
    assert "Надежно разделить голоса не удалось" in page


def test_degraded_transcript_keeps_confirmed_speakers_and_explains_only_unknown_part() -> None:
    review = _review()
    review.transcript = TranscriptReviewState(
        available=True,
        search_enabled=True,
        result_state="degraded_provider_result",
    )
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="reserved",
        speakers=[
            SpeakerLane(
                speaker_key="confirmed",
                label="SPEAKER_00",
                talk_time_percent=95,
                segments=[SpeakerLaneSegment(start_seconds=0, end_seconds=38)],
            ),
            SpeakerLane(
                speaker_key="unknown",
                label="Спикер не определен",
                talk_time_percent=5,
                segments=[SpeakerLaneSegment(start_seconds=38, end_seconds=40)],
                confirmed=False,
                can_rename=False,
            ),
        ],
    )

    page = render_meeting_detail_page(review)

    assert "Часть речи без имени" in page
    assert "Остальные реплики и имена не изменены." in page
    assert "Разделение по спикерам для этой записи недоступно." not in page


def test_degraded_provider_only_transcript_uses_neutral_current_copy() -> None:
    review = _review()
    review.transcript = TranscriptReviewState(
        available=True,
        search_enabled=True,
        result_state="degraded_provider_result",
    )
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="reserved",
        speakers=[
            SpeakerLane(
                speaker_key="confirmed",
                label="SPEAKER_00",
                talk_time_percent=100,
                segments=[SpeakerLaneSegment(start_seconds=0, end_seconds=40)],
            )
        ],
    )

    page = render_meeting_detail_page(review)

    assert "Спикеры показаны" in page
    assert "Реплики и имена показаны по доступным данным." in page
    assert "старой записи" not in page


def test_detail_shell_renders_unavailable_playback_without_audio_element() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=False,
        duration_seconds=120,
        unavailable_reason="policy_disabled",
        playback_path=None,
        policy_label="Аудио закрыто политикой доступа",
        source_mode="none",
        included_sources=[],
    )

    page = render_meeting_detail_page(review)

    assert 'class="playback-bar detail-playback is-unavailable"' in page
    assert 'data-playback-state="unavailable"' in page
    assert 'data-playback-reason="no_audio"' in page
    assert 'data-source-mode="none"' in page
    assert "Аудио закрыто политикой доступа" in page
    assert "data-speaker-timeline-hint" not in page
    assert "<audio" not in page


def test_detail_shell_renders_all_non_playable_states_without_repair_controls() -> None:
    cases = (
        (
            "preparing",
            "normalization_retry_wait",
            "Подготовка занимает больше времени. GRAF продолжит автоматически",
            True,
        ),
        ("unavailable", "unsupported_media", "Формат файла не поддерживается", False),
        ("deleting", "meeting_deleting", "Аудио удаляется", False),
        ("deleted", "meeting_deleted", "Аудио удалено", False),
    )

    for state, reason_code, label, automatic_recovery in cases:
        review = _review()
        review.playback = PlaybackReviewState(
            state=state,
            reason_code=reason_code,
            label=label,
            automatic_recovery=automatic_recovery,
            can_play=False,
            action="disabled",
            available=False,
            duration_seconds=120,
            unavailable_reason=(
                "processing"
                if state == "preparing"
                else "deleting"
                if state == "deleting"
                else "deleted"
                if state == "deleted"
                else "failed"
            ),
        )

        page = render_meeting_detail_page(review)

        assert f'data-playback-state="{state}"' in page
        assert f'data-playback-reason="{reason_code}"' in page
        assert 'aria-label="Воспроизведение записи"' in page
        assert label in page
        assert "<audio" not in page
        forbidden_controls = (
            "data-playback-retry",
            "reprocess-playback",
            "start-playback-backfill",
            ">повторить<",
            ">загрузить заново<",
        )
        assert not any(marker in page.casefold() for marker in forbidden_controls)
        if state == "preparing":
            assert 'aria-live="polite"' in page
    assert "data-playback-player" not in page


def test_terminal_playback_copy_renders_as_plain_status_without_user_work() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        state="unavailable",
        reason_code="corrupt_source",
        label=cabinet_view_models.playback_reason_copy("corrupt_source", locale="ru"),
        can_play=False,
        action="disabled",
        available=False,
        duration_seconds=120,
        unavailable_reason="failed",
    )

    page = render_meeting_detail_page(review)

    assert "Файл поврежден и не может быть воспроизведен" in page
    assert 'role="status" tabindex="0"' in page
    assert "<audio" not in page
    forbidden = (
        "retry",
        "reprocess-playback",
        "backfill",
        "повторить",
        "загрузить заново",
        "обратитесь к администратору",
    )
    assert not any(marker in page.casefold() for marker in forbidden)


def test_detail_shell_keeps_simple_outcomes_copy_without_internal_feature_labels() -> None:
    review = _review()
    review.notes = NotesReviewState(
        available=False, sections=[], unavailable_reason="generation_future"
    )

    page = render_meeting_detail_page(review)

    assert page.count("Итоги готовятся") == 1
    assert page.count('class="notes-aggregate-state"') == 1
    assert 'data-outcome-category="summary"' not in page
    assert "AI notes are reserved for a later feature" not in page
    assert "No generated summary is shown yet" not in page
    assert "Итоги встречи" in page
    assert "<h3>Ассистент</h3>" not in page
    assert '<button type="button" disabled>Ассистент</button>' not in page
    assert "feature 016" not in page.lower()
    assert "feature:016" not in page.lower()
    assert "016-meeting-detail" not in page


def test_detail_shell_renders_stored_outcomes_with_long_content_and_playback_spacing() -> None:
    review = _review()
    review.transcript = review.transcript.model_copy(update={"available": True, "search_enabled": True})
    review.playback = PlaybackReviewState(
        available=True,
        duration_seconds=120,
        speed_options=[0.75, 1.0, 1.25, 1.5, 2.0],
        unavailable_reason="none",
        playback_path=f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback",
        policy_label="Аудио доступно для проверки",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    summary = NotesActionCategoryState(
        state="available",
        label="Итоги готовы",
        reason="Сохраненный итог доступен и связан с расшифровкой.",
        readiness_impact="closes_gap",
        copy_key="notes.summary.available",
        items=[
            OutcomeItemView(
                category="summary",
                sequence=0,
                text=(
                    "Синтетический длинный итог встречи занимает несколько строк, "
                    "чтобы проверить переносы, ширину карточки и совместимость с нижним плеером."
                ),
                truth_label="supported",
                source_refs=[
                    OutcomeSourceReferenceView(
                        sequence=1,
                        start_seconds=12.5,
                        end_seconds=20.0,
                        evidence_kind="segment",
                        seekable=True,
                    )
                ],
            )
        ],
    )
    deferred = NotesActionCategoryState(
        state="not_found",
        label="Не найдено",
        reason="В расшифровке нет надежной опоры для этой категории.",
        readiness_impact="closes_gap",
        copy_key="notes.outcomes.not_found",
    )
    review.notes_action_truth = NotesActionTruthState(
        summary=summary,
        key_points=deferred,
        decisions=deferred,
        action_items=deferred,
        followups=deferred,
        risks=deferred,
        questions=deferred,
        evidence=summary,
        source_basis="stored_output",
    )

    page = render_meeting_detail_page(review)

    assert 'data-outcome-source-basis="stored_output"' in page
    assert 'data-outcome-category="summary"' in page
    assert 'data-outcome-state="available"' in page
    assert "Синтетический длинный итог встречи" in page
    assert "Источник: 00:12" in page
    assert "Ключевое" not in page
    css = _cabinet_css()
    assert ".notes-more" in css
    assert ".notes-primary-outcomes" in css
    assert 'class="playback-bar detail-playback"' in page


def test_detail_shell_renders_simple_outcomes_with_metadata_and_sources() -> None:
    review = _review()
    review.transcript = review.transcript.model_copy(update={"available": True, "search_enabled": True})
    review.template = SlotState(
        state="available",
        label="Протокол встречи",
        reason="graf-meeting-minutes-v1",
        template_version=1,
    )
    review.playback = PlaybackReviewState(
        available=True,
        duration_seconds=120,
        playback_path=f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback",
    )

    def available(
        label: str, category: str, items: list[OutcomeItemView]
    ) -> NotesActionCategoryState:
        return NotesActionCategoryState(
            state="available",
            label=label,
            reason="Сохранённый результат связан с расшифровкой.",
            readiness_impact="closes_gap",
            copy_key=f"notes.{category}.available",
            items=items,
        )

    empty = NotesActionCategoryState(
        state="not_found",
        label="Не найдено",
        reason="В расшифровке нет надёжной опоры для этой категории.",
        readiness_impact="closes_gap",
        copy_key="notes.outcomes.not_found",
    )
    review.notes_action_truth = NotesActionTruthState(
        summary=available(
            "Итоги готовы",
            "summary",
            [
                OutcomeItemView(
                    category="summary",
                    sequence=0,
                    text="Команда согласовала следующий шаг.",
                    truth_label="supported",
                    source_refs=[
                        OutcomeSourceReferenceView(
                            sequence=0,
                            transcript_segment_id=uuid4(),
                            start_seconds=12.5,
                            end_seconds=20.0,
                            evidence_kind="segment",
                            seekable=True,
                        ),
                        OutcomeSourceReferenceView(
                            sequence=1,
                            transcript_segment_id=uuid4(),
                            start_seconds=24.0,
                            end_seconds=28.0,
                            evidence_kind="segment",
                            seekable=True,
                        ),
                        OutcomeSourceReferenceView(
                            sequence=2,
                            transcript_segment_id=uuid4(),
                            start_seconds=36.0,
                            end_seconds=40.0,
                            evidence_kind="segment",
                            seekable=True,
                        ),
                    ],
                ),
            ],
        ),
        key_points=empty,
        decisions=available(
            "Решения",
            "decisions",
            [
                OutcomeItemView(
                    category="decisions",
                    sequence=0,
                    text="Проверить план на следующей встрече.",
                    truth_label="supported",
                ),
            ],
        ),
        action_items=available(
            "Действия",
            "action_items",
            [
                OutcomeItemView(
                    category="action_items",
                    sequence=0,
                    text="Подготовить план миграции.",
                    owner_text="Алексей",
                    due_date_text="до пятницы",
                    truth_label="supported",
                    source_refs=[
                        OutcomeSourceReferenceView(
                            sequence=1,
                            start_seconds=45.0,
                            end_seconds=52.0,
                            evidence_kind="segment",
                            seekable=True,
                        ),
                    ],
                ),
                OutcomeItemView(
                    category="action_items",
                    sequence=1,
                    text="Проверить доступы.",
                    truth_label="supported",
                ),
            ],
        ),
        followups=empty,
        risks=empty,
        questions=empty,
        evidence=empty,
        source_basis="stored_output",
    )
    review.content_exports = ContentExportCapabilityResponse(
        processing_result_id=uuid4(),
        outcome_set_id=uuid4(),
        transcript=ContentExportReadiness(state="available"),
        summary=ContentExportReadiness(state="available"),
        combined=ContentExportReadiness(state="available"),
        formats={
            "transcript": ["txt", "md"],
            "summary": ["txt", "md"],
            "combined": ["txt", "md"],
        },
        defaults=ContentExportDefaults(),
        language="ru",
        duration_seconds=120,
    )

    page = render_meeting_detail_page(review)

    assert (
        page.index('data-outcome-category="summary"')
        < page.index('data-outcome-category="decisions"')
        < page.index('data-outcome-category="action_items"')
    )
    assert 'data-outcome-category="key_points"' not in page
    assert 'data-outcome-category="followups"' not in page
    assert "Алексей" in page
    assert "до пятницы" in page
    assert "Ответственный не определен" not in page
    assert "Срок не определен" not in page
    assert 'data-outcome-truth-label="supported"' in page
    assert 'data-seek-seconds="12.5"' in page
    assert 'data-seek-seconds="24.0"' in page
    assert 'data-seek-seconds="36.0"' in page
    assert '<summary aria-label="Другие источники: 2">Еще 2</summary>' in page
    assert 'data-seek-seconds="45.0"' in page
    assert 'aria-label="Открыть источник 00:12 в расшифровке"' in page
    assert "data-export-dialog-open" in page
    assert 'data-export-scope="summary"' not in page
    assert 'class="notes-more"' not in page


def test_detail_shell_hides_source_controls_without_a_valid_destination() -> None:
    review = _review()
    source_segment_id = uuid4()
    available = NotesActionCategoryState(
        state="available",
        label="Итоги готовы",
        reason="Сохранённый результат связан с расшифровкой.",
        readiness_impact="closes_gap",
        copy_key="notes.summary.available",
        items=[
            OutcomeItemView(
                category="summary",
                sequence=0,
                text="Команда согласовала следующий шаг.",
                truth_label="supported",
                source_refs=[
                    OutcomeSourceReferenceView(
                        sequence=0,
                        transcript_segment_id=source_segment_id,
                        start_seconds=12.5,
                        end_seconds=20.0,
                        evidence_kind="segment",
                        seekable=True,
                    )
                ],
            )
        ],
    )
    unavailable = NotesActionCategoryState(
        state="not_found",
        label="Не найдено",
        reason="В расшифровке нет надёжной опоры для этой категории.",
        readiness_impact="closes_gap",
        copy_key="notes.outcomes.not_found",
    )
    review.notes_action_truth = NotesActionTruthState(
        summary=available,
        decisions=unavailable,
        action_items=unavailable,
        followups=unavailable,
        source_basis="stored_output",
    )

    page = render_meeting_detail_page(review)

    assert "Команда согласовала следующий шаг." in page
    assert f'data-source-segment="{source_segment_id}"' not in page
    assert 'data-seek-seconds="12.5"' not in page


def test_detail_shell_keeps_source_controls_for_provider_only_transcript_turns() -> None:
    review = _review()
    source_segment_id = uuid4()
    review.transcript = TranscriptReviewState(
        available=True,
        search_enabled=True,
        segments=[],
        speaker_turns=[
            TranscriptSpeakerTurnView(
                turn_id="provider-only-turn",
                sequence=0,
                start_seconds=12.5,
                end_seconds=20.0,
                timestamp_label="00:12",
                speaker_label="SPEAKER_00",
                source_role="canonical_mixed",
                text="Синтетический фрагмент.",
                source_segment_ids=[str(source_segment_id)],
                seekable=False,
            )
        ],
    )
    available = NotesActionCategoryState(
        state="available",
        label="Итоги готовы",
        reason="Сохранённый результат связан с расшифровкой.",
        readiness_impact="closes_gap",
        copy_key="notes.summary.available",
        items=[
            OutcomeItemView(
                category="summary",
                sequence=0,
                text="Синтетический итог.",
                truth_label="supported",
                source_refs=[
                    OutcomeSourceReferenceView(
                        sequence=0,
                        transcript_segment_id=source_segment_id,
                        start_seconds=12.5,
                        end_seconds=20.0,
                        evidence_kind="segment",
                        seekable=True,
                    )
                ],
            )
        ],
    )
    unavailable = NotesActionCategoryState(
        state="not_found",
        label="Не найдено",
        reason="В расшифровке нет опоры для этой категории.",
        readiness_impact="closes_gap",
        copy_key="notes.outcomes.not_found",
    )
    review.notes_action_truth = NotesActionTruthState(
        summary=available,
        decisions=unavailable,
        action_items=unavailable,
        followups=unavailable,
        source_basis="stored_output",
    )

    page = render_meeting_detail_page(review)

    assert f'data-source-segment="{source_segment_id}"' in page
    assert 'data-seek-seconds="12.5"' in page
    assert f'data-source-segments="{source_segment_id}"' in page


def test_detail_shell_does_not_render_non_available_outcome_items() -> None:
    review = _review()
    blocked = NotesActionCategoryState(
        state="blocked",
        label="Заблокировано",
        reason="Итоги требуют проверки перед показом.",
        readiness_impact="keeps_gap_open",
        copy_key="notes.outcomes.blocked",
        items=[
            OutcomeItemView(
                category="summary",
                sequence=0,
                text="Секретный синтетический результат.",
                truth_label="blocked",
            )
        ],
    )
    review.notes_action_truth = NotesActionTruthState(
        summary=blocked,
        key_points=blocked,
        decisions=blocked,
        action_items=blocked,
        followups=blocked,
        risks=blocked,
        questions=blocked,
        evidence=blocked,
        source_basis="blocked",
    )

    page = render_meeting_detail_page(review)

    assert "Секретный синтетический результат." not in page
    assert 'class="outcome-item"' not in page
    assert "Заблокировано" in page
    assert "Источник: заблокировано" in page


def test_detail_tabs_write_both_supported_url_hashes() -> None:
    script = _cabinet_js()

    assert "history.replaceState" in script
    assert 'window.location.hash === "#outcomes"' in script
    assert r'/^#recording(?:\?position_ms=[0-9]{1,8})?$/.test(window.location.hash)' in script


def test_detail_shell_exposes_active_review_player_timeline_and_mobile_safe_contract() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        duration_seconds=180,
        speed_options=[0.75, 1.0, 1.25, 1.5, 2.0],
        unavailable_reason="none",
        playback_path=f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback",
        policy_label="Аудио доступно для проверки",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    review.transcript = TranscriptReviewState(
        available=True,
        language="ru",
        search_enabled=True,
        segments=[
            TranscriptSegmentView(
                segment_id="safe-review-segment-1",
                sequence=0,
                start_seconds=0.0,
                end_seconds=8.0,
                timestamp_label="00:00",
                speaker_label="SPEAKER_00",
                source_role="canonical_mixed",
                text="Безопасная синтетическая строка для проверки review.",
                seekable=True,
                seek_seconds=0.0,
            )
        ],
    )
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="reserved",
        degraded_reason=None,
        speakers=[
            SpeakerLane(
                speaker_key="speaker_00",
                label="SPEAKER_00",
                talk_time_percent=60,
                source_roles=["canonical_mixed"],
                segments=[SpeakerLaneSegment(start_seconds=0.0, end_seconds=8.0)],
            )
        ],
    )
    category = NotesActionCategoryState(
        state="not_found",
        label="Не найдено",
        reason="Синтетический review не содержит надежного решения.",
        readiness_impact="closes_gap",
        copy_key="notes.outcomes.not_found",
    )
    review.notes_action_truth = NotesActionTruthState(
        summary=category,
        key_points=category,
        decisions=category,
        action_items=category,
        followups=category,
        risks=category,
        questions=category,
        evidence=category,
        source_basis="stored_output",
    )

    page = render_meeting_detail_page(review)

    assert 'class="tab active" role="tab" id="detail-tab-outcomes"' in page
    assert 'aria-selected="true" aria-controls="detail-panel-outcomes"' in page
    assert 'data-detail-panel="outcomes"' in page
    assert "Полезных итогов не найдено" in page
    assert "data-playback-shell" in page
    assert "data-playback-player" in page
    assert "data-playback-progress" in page
    assert 'data-seek-seconds="0.0"' in page
    assert "data-speaker-timeline" in page
    assert 'data-speaker-lane="speaker_00"' in page
    assert page.count("data-lane-segment") == 1
    assert 'data-outcome-source-basis="stored_output"' in page
    assert "data-outcome-category=" not in page
    css = _cabinet_css()
    assert "@media (max-width: 980px)" in css
    assert "@media (max-width: 540px)" in css
    assert "--playback-clearance" not in css
    assert ".detail-playback { --timeline-label-width: 68px; --timeline-value-width: 34px; }" in css
    assert ".speaker-timeline { gap: 4px; }" in css


def test_052_owner_review_keeps_recording_playback_timeline_and_outcomes_separate() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        duration_seconds=180,
        speed_options=[0.75, 1.0, 1.25, 1.5, 2.0],
        unavailable_reason="none",
        playback_path=f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback",
        policy_label="Аудио доступно для проверки",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    review.speakers = SpeakerReviewState(
        available=True,
        assignment_state="reserved",
        degraded_reason=None,
        speakers=[
            SpeakerLane(
                speaker_key="speaker_00",
                label="SPEAKER_00",
                talk_time_percent=60,
                source_roles=["canonical_mixed"],
                segments=[SpeakerLaneSegment(start_seconds=0.0, end_seconds=8.0)],
            )
        ],
    )
    category = NotesActionCategoryState(
        state="available",
        label="Итоги готовы",
        reason="Сохраненный итог доступен и связан с расшифровкой.",
        readiness_impact="closes_gap",
        copy_key="notes.summary.available",
    )
    review.notes_action_truth = NotesActionTruthState(
        summary=category,
        key_points=category,
        decisions=category,
        action_items=category,
        followups=category,
        risks=category,
        questions=category,
        evidence=category,
        source_basis="stored_output",
    )

    page = render_meeting_detail_page(review)

    assert 'class="tab active" role="tab" id="detail-tab-outcomes"' in page
    assert 'id="detail-tab-outcomes" aria-selected="true"' in page
    assert 'data-detail-panel="outcomes"' in page
    assert 'data-detail-panel="recording" hidden' in page
    assert "data-playback-shell" in page
    assert 'data-source-mode="stored_review_m4a"' in page
    assert "data-speaker-timeline" in page
    assert 'data-outcome-source-basis="stored_output"' in page
    assert "60%" in page
    assert 'window.location.hash === "#outcomes"' in _cabinet_js()
    assert page.count("data-outcome-category=") == 8


def test_098_auto_calendar_context_renders_once_in_web_and_embedded_list_and_detail() -> None:
    # FR-033/FR-043/FR-048: all cabinet surfaces reuse one exact product label.
    summary = MeetingCalendarContextSummary(
        state="matched_auto",
        label="Из календаря",
        title_source="calendar",
        needs_owner_action=False,
    )
    item = _item(calendar_context=summary)
    list_response = MeetingListResponse(
        items=[item],
        filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
        generated_at=datetime.now(UTC),
    )
    review = _review(calendar_context=summary)

    pages = {
        "web-list": render_meeting_list_page(list_response),
        "embedded-list": render_meeting_list_page(list_response, embedded=True),
        "web-detail": render_meeting_detail_page(review),
        "embedded-detail": render_meeting_detail_page(review, embedded=True),
    }

    assert pages["web-list"].count("Из календаря") == 0
    assert pages["embedded-list"].count("Из календаря") == 0
    assert pages["web-detail"].count("Из календаря") == 1
    assert pages["embedded-detail"].count("Из календаря") == 1
    for page in pages.values():
        assert "calendar context title" not in page.lower()
        assert "attendee@example.test" not in page


def test_098_private_skip_reason_renders_only_in_owner_detail() -> None:
    # FR-010/FR-033/FR-042: protected reason is absent from list/accessibility text.
    generic = MeetingCalendarContextSummary(
        state="skipped_private",
        label="Без контекста календаря",
        title_source="generic",
        needs_owner_action=False,
    )
    owner = MeetingCalendarContextSummary(
        state="skipped_private",
        label="Без контекста календаря",
        reason_label="Приватное событие пропущено",
        title_source="generic",
        needs_owner_action=False,
    )

    list_page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item(calendar_context=generic)],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        )
    )
    detail_page = render_meeting_detail_page(_review(calendar_context=owner))

    assert "Приватное событие пропущено" not in list_page
    assert detail_page.count("Приватное событие пропущено") == 1


def test_098_ambiguity_chooser_uses_safe_native_controls_and_graf_primitives() -> None:
    # FR-014/FR-033/FR-037; SC-003/SC-013: owner choice is explicit, safe and keyboard-native.
    context = MeetingCalendarContextSummary(
        state="ambiguous",
        label="Нужно выбрать встречу",
        title_source="generic",
        needs_owner_action=True,
    )
    candidates = [
        CalendarContextCandidateView(
            event_id=UUID("98000000-0000-0000-0000-000000000001"),
            safe_title="Синтетический дизайн-ревью",
            starts_at=datetime(2026, 7, 13, 9, 0, tzinfo=UTC),
            ends_at=datetime(2026, 7, 13, 10, 0, tzinfo=UTC),
            safe_source_label="Рабочий календарь",
        ),
        CalendarContextCandidateView(
            event_id=UUID("98000000-0000-0000-0000-000000000002"),
            safe_title="Синтетический планинг",
            starts_at=datetime(2026, 7, 13, 9, 30, tzinfo=UTC),
            ends_at=datetime(2026, 7, 13, 10, 30, tzinfo=UTC),
            safe_source_label="Рабочий календарь",
        ),
    ]
    # T050 is deliberately test-first: attach the planned bounded projection without
    # weakening the current strict response schema before T052/T055/T056 implement it.
    object.__setattr__(context, "candidates", candidates)
    object.__setattr__(context, "can_change", True)
    object.__setattr__(context, "can_clear", False)

    page = render_meeting_detail_page(
        _review(calendar_context=context),
        csrf_token="synthetic-calendar-context-csrf",
    )

    assert "Несколько встреч подходят по времени. GRAF ничего не выбрал." in page
    assert "data-calendar-context-chooser" in page
    chooser_tag = page[page.rfind("<section", 0, page.index("data-calendar-context-chooser")) :]
    assert 'class="' in chooser_tag
    chooser_classes = chooser_tag.split(">", 1)[0].split('class="', 1)[1].split('"', 1)[0].split()
    assert "panel" in chooser_classes
    assert "<fieldset" in page
    assert "<legend>Выберите встречу</legend>" in page
    assert page.count('type="radio"') == 2  # chooser only; no profile was supplied
    assert page.count('name="event_id"') == 2
    assert 'aria-describedby="calendar-context-choice-help"' in page
    assert 'id="calendar-context-chooser-heading"' in page
    assert 'tabindex="-1"' in page
    assert "autofocus" in page
    assert 'id="calendar-context-result"' in page
    assert 'aria-live="polite"' in page
    assert "Сохранить выбор" in page
    assert "Продолжить без календаря" in page
    assert "Синтетический дизайн-ревью" in page
    assert "Синтетический планинг" in page
    assert page.count("Рабочий календарь") == 2
    assert "09:00" in page
    assert "10:30" in page
    assert "private-candidate-title" not in page
    assert "hidden-calendar-attendee@example.test" not in page
    assert "passcode=" not in page


def test_098_calendar_context_state_copy_has_bounded_ru_en_pairs() -> None:
    # FR-033/FR-042/FR-051: ambiguity/correction copy is localized product language, not enum text.
    expected = {
        "matched_user": ("Выбрано вами", "Selected by you"),
        "ambiguous": ("Нужно выбрать встречу", "Choose a meeting"),
        "no_context": ("Без календарного контекста", "No calendar context"),
        "declined_by_user": (
            "Вы начали запись без календарного контекста",
            "You started recording without calendar context",
        ),
        "cleared_by_user": ("Контекст убран вами", "Context removed by you"),
    }

    for state, (ru_copy, en_copy) in expected.items():
        assert cabinet_view_models.calendar_context_state_copy(state, locale="ru") == ru_copy
        assert cabinet_view_models.calendar_context_state_copy(state, locale="en") == en_copy


def test_embedded_shell_removes_native_capture_controls_and_copy() -> None:
    list_page = render_meeting_list_page(
        MeetingListResponse(
            items=[_item()],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        embedded=True,
    )
    detail_page = render_meeting_detail_page(_review(), embedded=True)
    html = list_page + detail_page

    assert "desktop-embedded" in html
    assert "Recording &amp; Transcript" not in html
    for forbidden in [
        "Record live",
        "Stop",
        "Screen Recording",
        "Noise",
        "Accent",
        "Krisp Devices",
    ]:
        assert forbidden not in html


def test_embedded_detail_preserves_playback_player_and_timestamp_seek() -> None:
    review = _review()
    review.playback = PlaybackReviewState(
        available=True,
        duration_seconds=120,
        speed_options=[0.75, 1.0, 1.25, 1.5, 2.0],
        unavailable_reason="none",
        playback_path=f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback",
        policy_label="Аудио доступно для проверки",
        source_mode="stored_review_m4a",
        included_sources=["canonical_mixed"],
    )
    review.transcript = TranscriptReviewState(
        available=True,
        language="ru",
        search_enabled=True,
        segments=[
            TranscriptSegmentView(
                segment_id="safe-segment-embedded",
                sequence=0,
                start_seconds=12.5,
                end_seconds=20.0,
                timestamp_label="00:12",
                speaker_label="SPEAKER_00",
                source_role="canonical_mixed",
                text="Безопасный синтетический текст.",
                seekable=True,
                seek_seconds=12.5,
            )
        ],
    )

    page = render_meeting_detail_page(review, embedded=True)

    assert 'class="app-shell desktop-embedded"' in page
    assert 'class="playback-bar detail-playback"' in page
    assert "data-playback-shell" in page
    assert '<audio class="playback-audio" data-playback-player preload="metadata"' in page
    assert '<audio data-playback-player controls preload="metadata"' not in page
    assert f'src="/api/v1/cabinet/meetings/{review.meeting.meeting_id}/playback"' in page
    assert 'data-source-mode="stored_review_m4a"' in page
    assert "data-playback-toggle" in page
    assert 'data-playback-skip="-15"' in page
    assert 'data-playback-skip="15"' in page
    assert 'data-seek-seconds="12.5"' in page
    assert "player.currentTime = Math.max(0, seconds);" in _cabinet_js()
    assert "void player.play().catch(() => reportPlaybackFailure(player));" in _cabinet_js()


def test_120_meeting_detail_renders_one_accessible_metadata_only_export_dialog() -> None:
    review = _review()
    review.transcript = review.transcript.model_copy(update={"available": True, "search_enabled": True})
    result_id = uuid4()
    review.content_exports = ContentExportCapabilityResponse(
        processing_result_id=result_id,
        outcome_set_id=None,
        transcript=ContentExportReadiness(state="available"),
        summary=ContentExportReadiness(state="missing", reason="stored_summary_missing"),
        combined=ContentExportReadiness(state="missing", reason="combined_components_unavailable"),
        formats={
            "transcript": ["txt", "md", "csv", "xlsx", "json", "srt", "vtt"],
            "summary": ["txt", "md", "xlsx", "json"],
            "combined": ["txt", "md", "xlsx", "json"],
        },
        defaults=ContentExportDefaults(),
        language="ru",
        duration_seconds=3661,
    )

    page = render_meeting_detail_page(review, csrf_token="synthetic-csrf")
    embedded_page = render_meeting_detail_page(
        review,
        csrf_token="synthetic-csrf",
        embedded=True,
    )

    # One dialog ("Экспорт и файлы"), reachable from the actions menu and from "Сведения → Файлы".
    assert page.count("data-export-dialog-open") == 2
    assert page.count('id="content-export-dialog"') == 1
    assert page.count('aria-controls="content-export-dialog"') == 2
    assert "Экспорт и файлы" in page
    assert 'aria-labelledby="content-export-title"' in page
    assert 'id="content-export-title" tabindex="-1" data-export-dialog-title' in page
    assert f'data-processing-result-id="{result_id}"' in page
    assert '<select name="content_scope" data-export-scope>' in page
    assert '<select name="format" data-export-format>' in page
    assert "Расшифровка" in page
    assert "Итоги" in page
    assert "недоступно" in page
    assert page.count("<optgroup") == 4
    assert "Файл останется на компьютере после удаления встречи из GRAF." not in page
    assert "SAFE_TRANSCRIPT_TEXT" not in page
    assert "data-export-status" in page
    assert 'aria-live="polite"' in page
    assert "data-export-scope-pills" in page
    assert "data-export-format-pills" in page
    assert "data-export-options-row" in page
    assert "<summary>Дополнительно</summary>" not in page
    assert "Технические детали" not in page
    assert "data-export-technical-details" not in page
    assert "data-export-preview" not in page
    assert "Ревизия" not in page
    assert "Длительность" not in page
    assert "Хранение файла" not in page
    assert 'class="primary" data-export-submit>Скачать файл</button>' in page
    assert 'class="primary" data-export-submit>Сохранить…</button>' in embedded_page
    assert "data-export-copy" in page
    for rendered in (page, embedded_page):
        assert 'name="include_evidence"' not in rendered
        assert "Добавлять ссылки на фрагменты" not in rendered
        assert 'name="include_timestamps"' in rendered
    assert "setBusy(true)" in _cabinet_js()
    assert 'requestExport("txt", selectedScope)' in _cabinet_js()
    assert "navigator.clipboard.writeText" in _cabinet_js()
    assert "subtitle_timing_unavailable" in _cabinet_js()
    assert "export_generation_failed" in _cabinet_js()
    assert "audit_unavailable" in _cabinet_js()
    assert "format.replaceChildren(...groups)" in _cabinet_js()
    assert "select:not([disabled])" in _cabinet_js()
    assert "URL.createObjectURL(blob)" in _cabinet_js()
    assert "returnFocus?.isConnected" in _cabinet_js()
    assert "@media (prefers-reduced-motion: reduce)" in _cabinet_css()
    assert "@media (forced-colors: active)" in _cabinet_css()


def test_deletion_report_shell_renders_metadata_only_lifecycle_truth() -> None:
    page = render_deletion_report_page("Sensitive customer sync", _deletion_report())

    assert "Отчет удаления" in page
    assert "Файлы под контролем GRAF" in page
    assert "Внешние зависимости" in page
    assert "Ограничения после выгрузки" in page
    assert "Очистка на устройстве" in page
    assert "События удаления" in page
    assert "удаление запрошено" in page
    assert "локальная очистка подтверждена" in page
    assert "Владелец/админ" in page
    assert "Десктоп" in page
    assert "ожидает" in page
    assert "подтверждено" in page
    assert "недоступно" in page
    assert BOUNDED_DELETE_COPY in page
    assert "Sensitive customer sync" in page
    assert "storage_object_key" not in page
    assert "external_job_id" not in page
    assert "/Users/" not in page
    assert "SAFE_TRANSCRIPT_TEXT" not in page


def test_home_upcoming_meta_avoids_leading_dot_and_preserves_sync_status() -> None:
    from dataclasses import replace

    start = datetime(2026, 9, 8, 10, 0, tzinfo=UTC)
    surface = replace(
        calendar_settings_surface(provider_payloads=[], sources=[]),
        overview_loaded=True,
        overview=(
            cabinet_view_models.UpcomingPreviewItemView(
                event_id="evt-stale",
                title="Встреча со ссылкой и устаревшими данными",
                title_state="available",
                starts_at=start,
                ends_at=start + timedelta(minutes=30),
                source_ids=("src-1",),
                meeting_link_present=True,
                open_meeting_available=False,
                sync_confidence_state="stale",
            ),
            cabinet_view_models.UpcomingPreviewItemView(
                event_id="evt-repeat",
                title="Повторяющаяся встреча без ссылки",
                title_state="available",
                starts_at=start + timedelta(hours=1),
                ends_at=start + timedelta(hours=1, minutes=30),
                source_ids=("src-1",),
                meeting_link_present=False,
                open_meeting_available=False,
                sync_confidence_state="updating",
                series_key="series-1",
            ),
        ),
    )
    page = render_meeting_list_page(
        MeetingListResponse(
            items=[],
            filters=MeetingFilterState(q=None, status=None, access=None, sort="updated_desc"),
            generated_at=datetime.now(UTC),
        ),
        calendar_surface=surface,
    )
    assert "<small>Данные могут быть устаревшими</small>" in page
    assert "<small> · данные могут быть устаревшими</small>" not in page
    assert "· без ссылки · обновляется</small>" in page


def test_recovery_login_without_active_providers_omits_method_heading_and_keeps_login_link() -> None:
    page = render_login_page(
        workspace_id=uuid4(),
        providers=[],
        next_path="/settings/account",
        error="ambiguous_email_recovery_required",
        recovery_mode=True,
    )
    assert "Способ входа" not in page
    assert 'href="/login?next=%2Fsettings%2Faccount"' in page
    assert "Вернуться на экран обычного входа" in page


def test_billing_usage_approaching_threshold_omits_dangling_or_when_billing_disabled() -> None:
    from twobrain_rec_server.cabinet.templates import render_template

    common = {
        "embedded": False,
        "plan_code": "free",
        "billing_owner": True,
        "processing_unlimited": False,
        "processing_reserved": 0,
        "processing_used_label": "250 минут",
        "free_processing_limit_label": "300 минут",
        "processing_remaining_label": "50 минут",
        "processing_reset_at_label": "01.01.2027, 00:00 (МСК)",
        "processing_threshold": "approaching",
        "storage_used_label": "0 МБ",
        "storage_reserved_label": "0 МБ",
        "storage_available_label": "250 МБ",
        "storage_capacity_label": "250 МБ",
        "storage_threshold": "normal",
    }
    trial_only = render_template(
        "cabinet/pages/billing_usage_content.html",
        **common,
        trial_eligible=True,
        billing_enabled=False,
    )
    assert '>Начать 7 дней бесплатно</a>. Подождать сброса можно без перехода.' in trial_only
    assert "или  Подождать" not in trial_only

    both = render_template(
        "cabinet/pages/billing_usage_content.html",
        **common,
        trial_eligible=True,
        billing_enabled=True,
    )
    assert (
        '>Начать 7 дней бесплатно</a> или <a href="/billing">Выбрать «Личный»</a>. '
        "Подождать сброса можно без перехода."
    ) in both

    neither = render_template(
        "cabinet/pages/billing_usage_content.html",
        **common,
        trial_eligible=False,
        billing_enabled=False,
    )
    assert "01.01.2027, 00:00 (МСК). Подождать сброса можно без перехода." in neither


def test_rebuilt_auth_screens_render_theme_wordmarks_provider_metadata_and_embedded_wait() -> None:
    from types import SimpleNamespace

    from twobrain_rec_server.cabinet.auth_rendering import render_email_code_page
    from twobrain_rec_server.cabinet.templates import render_template
    from twobrain_rec_server.domain.languages import (
        reset_ui_locale_context,
        set_ui_locale_context,
    )

    providers = [
        SimpleNamespace(provider="yandex", enabled=True, label="Yandex"),
        SimpleNamespace(provider="vk", enabled=True, label="VK"),
    ]
    browser_login = render_login_page(workspace_id=uuid4(), providers=providers, next_path="/meetings")
    embedded_login = render_login_page(
        workspace_id=uuid4(), providers=providers, next_path="/desktop/meetings"
    )
    signup = render_signup_page(workspace_id=uuid4(), providers=providers, next_path="/meetings")
    email_code = render_email_code_page(
        email="synthetic@example.test",
        state_nonce="synthetic-nonce",
        next_path="/meetings",
        code_ttl_seconds=900,
    )
    desktop_complete = render_template(
        "cabinet/auth/desktop_auth_complete.html",
        deep_link="graf://auth?code=123456",
        manual_code="482915",
        manual_code_formatted="482 915",
        ttl_minutes=5,
    )
    referral = render_template(
        "cabinet/auth/referral_landing.html",
        state="valid",
        expires_at_label="15 января 2027",
    )

    for page in (browser_login, embedded_login, signup, email_code, desktop_complete, referral):
        assert f'src="{CABINET_STATIC_URL}/graf-wordmark-dark.png"' in page
        assert f'src="{CABINET_STATIC_URL}/graf-wordmark-light.png"' in page
        assert 'role="img" aria-label="GRAF"' in page
        assert "brand-wordmark__image--dark" in page
        assert "brand-wordmark__image--light" in page

    for provider_id in ("yandex", "vk", "mail_ru", "ok_ru"):
        assert f'data-provider="{provider_id}"' in browser_login
    assert '<span class="provider-mark" aria-hidden="true">' in browser_login
    assert 'class="auth-provider__label"' in browser_login
    assert "data-auth-methods-stage" in embedded_login
    assert "desktop-browser-auth-wait__spinner" in embedded_login
    assert "auth-trial-badge" in embedded_login
    assert 'class="auth-download__icon"' in browser_login
    assert email_code.count('placeholder=" "') == 6
    assert 'class="auth-code-actions"' in email_code
    assert 'class="auth-status-badge auth-status-badge--success"' in desktop_complete
    assert '<details class="desktop-browser-auth-manual-disclosure desktop-auth-fallback-disclosure">' in desktop_complete
    assert '<details class="desktop-browser-auth-manual-disclosure desktop-auth-fallback-disclosure" open' not in desktop_complete
    assert "auth-benefits" in referral

    tokens = set_ui_locale_context(locale="en-US", mode="manual")
    try:
        en_login = render_login_page(workspace_id=uuid4(), providers=providers, next_path="/meetings")
        en_complete = render_template(
            "cabinet/auth/desktop_auth_complete.html",
            deep_link="graf://auth?code=123456",
            manual_code="482915",
            manual_code_formatted="482 915",
            ttl_minutes=5,
        )
        assert "Sign in in one click or with an email code." in en_login
        assert "Код скопирован" not in en_complete
        assert "Скопируйте код вручную" not in en_complete
    finally:
        reset_ui_locale_context(tokens)

    cabinet_js = (
        Path(__file__).resolve().parents[2]
        / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js"
    ).read_text(encoding="utf-8")
    assert "is-desktop-oauth-waiting" in cabinet_js
    assert "lastDesktopOAuthTrigger" in cabinet_js
    assert "if (event.defaultPrevented) return;" in cabinet_js
    assert 'window.addEventListener("pageshow"' in cabinet_js
    assert 'link.querySelector(".auth-provider__label")' in cabinet_js
