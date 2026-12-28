from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
CABINET_ROOT = REPO_ROOT / "apps/server/src/twobrain_rec_server/cabinet"
MEETING_DETAIL = CABINET_ROOT / "templates/cabinet/pages/meeting_detail_content.html"
MEETING_LIST = CABINET_ROOT / "templates/cabinet/pages/meeting_list_content.html"
SHARE_DIALOG = CABINET_ROOT / "templates/cabinet/fragments/meeting_share.html"
SEND_DIALOG = CABINET_ROOT / "templates/cabinet/fragments/meeting_send_summary.html"
GOVERNANCE_DIALOG = CABINET_ROOT / "templates/cabinet/fragments/meeting_governance.html"
RENDERING = CABINET_ROOT / "rendering.py"
POLICY_RENDERING = CABINET_ROOT / "review_policy_rendering.py"
JAVASCRIPT = CABINET_ROOT / "static/cabinet/cabinet.js"
STYLES = CABINET_ROOT / "static/cabinet/cabinet.css"


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_meeting_detail_has_exactly_two_keyboard_operable_content_tabs() -> None:
    page = _source(MEETING_DETAIL)
    script = _source(JAVASCRIPT)

    assert page.count('role="tab"') == 2
    assert '{{ _("Итоги", "AI Notes") }}</button>' in page
    assert '{{ _("Расшифровка", "Transcript") }}</button>' in page
    assert page.count('role="tabpanel"') == 2
    assert 'role="tablist"' in page
    assert "ArrowLeft" in script
    assert "ArrowRight" in script
    assert 'event.key === "Home"' in script
    assert 'event.key === "End"' in script
    assert "tab.tabIndex = selected ? 0 : -1" in script


def test_processing_recovery_updates_terminal_header_and_hides_pending_copy() -> None:
    page = _source(MEETING_DETAIL)
    script = _source(JAVASCRIPT)

    assert "data-meeting-status-label" in page
    assert "statusLabel.textContent" in script
    assert '"Нужна помощь"' in script
    assert "terminalProcessing" in script
    assert 'state === "blocked" && retryClass !== "unknown_outcome"' in script
    assert "processing_retry_deadline_exceeded" in script
    assert 'projection?.retry_class === "terminal"' in script
    assert "const shouldPoll = !terminalProjection && (" in script


def test_meeting_review_continuity_exposes_named_segments_resize_separator_and_sticky_header() -> None:
    page = _source(MEETING_DETAIL)
    rendering = _source(RENDERING)
    script = _source(JAVASCRIPT)
    styles = _source(STYLES)

    assert page.count("data-meeting-detail-header") == 1
    header = page.split("data-meeting-detail-header", 1)[1].split('class="detail-main"', 1)[0]
    assert 'class="meeting-detail-actions"' in header
    assert 'class="meeting-detail-identity"' in header
    assert 'class="meeting-detail-navigation"' in header
    assert 'id="meeting-share-host"' in header
    assert header.count('role="tablist"') == 1
    assert 'class="tabs meeting-detail-tabs"' in header
    assert "data-speaker-timeline-shell" in rendering
    assert "data-speaker-timeline-resize" in rendering
    assert 'role="separator"' in rendering
    assert 'aria-orientation="horizontal"' in rendering
    assert 'class="timeline-segment" data-lane-segment' in rendering
    assert 'aria-label="{escape(segment_label)}"' in rendering
    assert 'role="group" tabindex="0" aria-label="{escape(t("Дорожка' in rendering
    assert "стрелки перемещают позицию" in rendering
    assert "data-speaker-timeline-resize" in script
    assert "aria-valuemin" in script
    assert ".meeting-detail-header" in styles
    assert "top: calc(var(--meeting-detail-header-offset) - var(--meeting-detail-main-padding-top))" in styles
    assert "margin-top: calc(-1 * var(--meeting-detail-main-padding-top))" in styles
    assert "padding-top: var(--meeting-detail-main-padding-top)" in styles
    assert ".meeting-detail-tabs .tab.active { color: var(--text); background: var(--surface-3); }" in styles
    assert ".meeting-detail-tabs { display: inline-flex; flex-wrap: wrap; gap: 4px; }" in styles
    assert ".meeting-detail-tabs { display: contents; }" not in styles
    assert ".meeting-detail-tabs {\n  position: sticky" not in styles
    assert "scroll-margin-top" in styles


def test_sharing_panel_and_modal_dialogs_are_named_and_restore_focus() -> None:
    share = _source(SHARE_DIALOG)
    send = _source(SEND_DIALOG)
    governance = _source(GOVERNANCE_DIALOG)
    policy = _source(POLICY_RENDERING)
    rendering = _source(RENDERING)
    script = _source(JAVASCRIPT)

    assert 'aria-labelledby="share-dialog-title"' in share
    assert 'aria-modal="false"' in share
    assert 'role="combobox"' in share
    assert 'role="listbox"' in share
    assert 'aria-labelledby="send-dialog-title-{{ meeting_id }}"' in send
    assert 'data-share-recipient-input' in send
    assert 'data-share-recipient-results' in send
    assert "aria-label=\"{{ _('Получатели', 'Recipients') }}\"" in send
    assert 'data-summary-share-send' in send
    assert "aria-label=\"{{ _('Найденные люди', 'Matching people') }}\"" in send
    assert 'role="combobox"' in send
    assert 'role="listbox"' in send
    summary_script = _source(CABINET_ROOT / "static/cabinet/summary-sharing.js")
    assert "options[0].focus()" in summary_script
    assert "option.setAttribute('role', 'option')" in summary_script
    assert "opener?.focus({preventScroll:true})" in summary_script
    assert "dialog.show()" in summary_script
    assert "dialog.showModal()" in summary_script
    assert 'aria-labelledby="meeting-details-title"' in governance
    assert 'aria-modal="true"' in governance
    assert 'aria-haspopup="menu"' in rendering
    assert 'aria-controls="meeting-context-more"' in rendering
    assert 'aria-expanded="false"' in rendering
    assert 'role="menu"' in governance
    assert 'role="menuitem"' in governance
    assert 'aria-labelledby="meeting-delete-title"' in policy
    assert 'tabindex="-1" data-meeting-delete-dialog-title' in policy
    assert 'tabindex="1"' not in "".join((share, send, governance, policy))
    assert "const modalFocusTargets" in script
    assert "const trapModalFocus" in script
    assert 'event.key !== "Tab"' in script
    assert "opener.focus({ preventScroll: true })" in script
    assert "returnFocus.focus({ preventScroll: true })" in script
    assert 'dialog.querySelector("[data-meeting-delete-dialog-title]")?.focus' in script


def test_more_menu_has_complete_keyboard_model_and_visible_return_target() -> None:
    governance = _source(GOVERNANCE_DIALOG)
    script = _source(JAVASCRIPT)
    css = _source(STYLES)

    for key in ("ArrowUp", "ArrowDown", "Home", "End", "Escape"):
        assert key in script
    assert "menuItems" in script
    assert "const restoreMeetingActionFocus = (target) => {" in script
    assert "const visibleTarget = isUsableFocusTarget(target)" in script
    assert "document.querySelector('[data-meeting-panel-open=\"more\"]')" in script
    assert "visibleTarget?.focus({ preventScroll: true })" in script
    assert 'data-meeting-panel-open="details"' in governance
    assert "data-meeting-panel-close" in governance
    assert ".meeting-action-item" in css
    assert "min-height: 48px" in css


def test_reprocess_confirmation_is_named_traps_focus_and_returns_to_exact_opener() -> None:
    governance = _source(GOVERNANCE_DIALOG)
    detail = _source(MEETING_DETAIL)
    script = _source(JAVASCRIPT)

    assert 'aria-haspopup="dialog"' in governance
    assert 'aria-controls="processing-reprocess-dialog"' in governance
    assert 'aria-labelledby="processing-reprocess-dialog-title"' in governance
    assert 'aria-describedby="processing-reprocess-dialog-copy"' in governance
    assert 'aria-modal="true"' in governance
    assert "data-processing-reprocess-cancel" in governance
    assert 'data-processing-reprocess-error role="alert"' in governance
    assert "Подготовить новую версию?" in governance
    assert (
        "Имена спикеров, заданные вручную, будут сброшены после успешной обработки."
        in governance
    )
    assert 'data-processing-reprocess-open aria-describedby="processing-recovery-copy"' in detail
    assert 'dialog.addEventListener("cancel"' in script
    assert "trapModalFocus(dialog, event)" in script
    assert "processingReprocessReturnFocus" in script
    assert "restoreProcessingReprocessFocus" in script
    assert "processingReprocessReturnFocus.focus({ preventScroll: true })" in script


def test_replacement_uses_one_polite_live_region_without_intermediate_copy() -> None:
    detail = _source(MEETING_DETAIL)
    script = _source(JAVASCRIPT)

    assert 'data-processing-countdown aria-live="off"' in detail
    assert 'data-processing-live role="status" aria-live="polite" aria-atomic="true"' in detail
    assert "data-processing-reprocess-continuity" not in detail
    assert "data-processing-replacement-active" in detail
    assert "countdown.textContent = processingCountdownCopy" in script
    countdown = script[
        script.index("const renderProcessingCountdown") :
        script.index("const scheduleProcessingRecoveryPolling")
    ]
    assert "announceProcessingChange" not in countdown
    replacement = script[
        script.index("const replacementAttemptOrdinal") :
        script.index('if (projection?.manual_action === "retry_preparation")')
    ]
    assert "Готовим новую версию" in replacement
    assert "Временная ошибка" not in replacement
    assert "Ждем актуальный статус" not in replacement


def test_format_selector_exposes_one_labelled_listbox_with_bounded_quick_choices() -> None:
    source = _source(RENDERING) + _source(MEETING_DETAIL) + _source(JAVASCRIPT)

    assert "data-summary-format-button" in source
    assert 'aria-haspopup="listbox"' in source
    assert "data-summary-format-listbox" in source
    assert 'role="listbox"' in source
    assert 'role="option"' in source
    assert 'data-recommended-limit="4"' in source
    assert "Все форматы…" in source
    assert "data-summary-format-popover" in source
    assert "data-summary-format-back" in source
    assert "data-summary-format-description" in source
    assert "data-summary-format-dialog" not in _source(MEETING_DETAIL)
    for key in ("ArrowUp", "ArrowDown", "Home", "End", "Escape"):
        assert key in source


def test_async_status_is_polite_and_normal_states_have_at_most_one_primary_action() -> None:
    page = _source(MEETING_DETAIL)
    share = _source(SHARE_DIALOG)
    send = _source(SEND_DIALOG)
    rendering = _source(RENDERING)

    assert 'role="status"' in page
    assert 'aria-live="polite"' in page
    assert (share + send).count('aria-live="polite"') >= 2
    assert rendering.count("class=\"primary\"") <= 1
    assert share.count('class="primary"') <= 1


def test_processing_recovery_projection_keeps_artifacts_independent_and_refresh_safe() -> None:
    detail = _source(MEETING_DETAIL)
    meeting_list = _source(MEETING_LIST)
    script = _source(JAVASCRIPT)
    styles = _source(STYLES)

    assert "data-processing-status-url" in detail
    assert "data-processing-replacement-active" in detail
    assert "data-processing-published-attempt" in detail
    assert "data-processing-recovery data-processing-replacement=" in detail
    assert 'aria-labelledby="processing-recovery-title"' in detail
    assert 'data-state="{% if processing_state in [\'failed\', \'blocked\', \'unavailable\'] %}terminal{% elif processing_state == \'ready\' %}ready{% else %}active{% endif %}"' in detail
    assert "{% if processing_state == 'ready' %} hidden{% endif %}" in detail
    assert "processing_reason_label" in detail
    assert 'data-processing-check aria-describedby="processing-recovery-copy"' in detail
    assert 'data-processing-attempt-url=' in detail
    assert 'data-processing-new-attempt aria-describedby="processing-recovery-copy"' in detail
    assert "data-processing-upload-another" in detail
    assert "Загрузить другой файл" in detail
    assert "Проверить обработку" in detail
    assert "Начать обработку заново" in detail
    assert "К списку встреч" in detail
    assert 'data-transcript-pending' in detail
    assert 'data-playback-transcript{% if media_revision_id and not transcript_available %} hidden aria-hidden="true"{% endif %}' in detail
    assert 'data-processing-summary-status role="status" aria-live="off"' in detail
    assert 'data-processing-list-announcer role="status" aria-live="polite"' in meeting_list
    assert "data-processing-stepper" in detail
    assert 'data-processing-step="upload"' in detail
    assert 'data-processing-step="transcript"' in detail
    assert 'data-processing-step="summary"' in detail
    assert "data-processing-skeleton" in detail
    assert "updateProcessingStepper" in script
    assert "processingLiveState" in script
    assert '.processing-recovery[data-state="active"] { border-color: var(--line); background: var(--surface); }' in styles
    assert ".processing-stepper li.is-active .processing-stepper__dot" in styles
    assert "prefers-reduced-motion: reduce" in styles

    for marker in (
        "processingArtifactVisible",
        "processingServerSecondsRemaining",
        "server_time",
        "next_attempt_at",
        "next_attempt_source",
        "retry_class",
        "attempt_in_flight",
        "manual_action",
        "processingNewAttemptAllowed",
        "runProcessingNewAttempt",
        "unknown_outcome",
        "Не удалось подтвердить отправку, поэтому GRAF проверяет исходную попытку и не создает дубликат.",
        "Обработка временно приостановлена",
        "Проверяем статус обработки.",
        "processingRecoveryCountdownTimer = window.setInterval(update, 1000)",
        "fetch(statusUrl",
        "document.addEventListener(\"visibilitychange\"",
    ):
        assert marker in script
    assert "processingSafeNewAttemptReasons" not in script
    assert "fetch(statusUrl" in script
    assert "preserveProjection" not in script
    assert '"Content-Type": "application/json"' in script
    assert "command_id: processingClientCommandId()" in script
    assert "schedule_generation: Number.parseInt(detail.dataset.processingScheduleGeneration" in script
    assert "processingRecoveryActionRequest !== null" in script
    assert '"replacement-active"' in script
    assert "transcriptReady = processingTranscriptReady(projection)" in script
    assert "const transcriptVisible = transcriptReady;" in script
    assert 'const terminalTranscript = ["failed", "unavailable"].includes(transcriptState)' in script
    assert "pending.hidden = transcriptVisible || terminalTranscript" in script
    assert "updateProcessingExportVisibility(transcriptReady)" in script
    assert 'manual_action === "upload_another"' in script
    assert 'manualAction === "retry_preparation"' in script
    assert '"Повторить подготовку"' in script
    assert "processingTerminalFailure(projection)" in script
    assert "refreshProcessingDetailContentOnce" in script
    assert 'manual_action === "contact_support"' in script
    assert 'projectionState === "canceled"' in script
    assert 'title: tr("processing.stopped_title", "Обработка остановлена")' in script
    assert (
        "processingRecoveryActionRequest !== null || processingTerminalFailure(projection)"
        in script
    )
    assert "@media (prefers-reduced-motion: reduce)" in styles
    assert "@media (forced-colors: active)" in styles
    assert ".processing-stage-list" in styles
    assert '[data-processing-replacement-active="true"] .meeting-detail-tabs' in styles
    assert '[data-processing-replacement-active="true"] [data-meeting-status-label]' in styles
    assert '[data-processing-replacement-active="true"] + .detail-playback' in styles


def test_workflow_surfaces_cover_responsive_theme_motion_contrast_and_visible_focus() -> None:
    css = _source(STYLES)

    assert "@media (max-width: 620px)" in css
    assert "@media (prefers-color-scheme: light)" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert "@media (prefers-contrast: more)" in css
    assert "@media (forced-colors: active)" in css
    assert "overscroll-behavior: contain" in css
    assert ":focus-visible" in css
    assert "outline: 2px solid var(--focus-ring)" in css
    assert "transition: all" not in css
