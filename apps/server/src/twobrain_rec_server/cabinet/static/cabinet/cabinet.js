(() => {
  document.documentElement.dataset.cabinetJs = "ready";

  const tr = (key, fallback, vars) => (globalThis.window?.grafT
    ? globalThis.window.grafT(key, vars || null, fallback)
    : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
  const isEnglishLocale = () => Boolean(globalThis.window?.GRAF_I18N?.isEnglish?.());
  const trPlural = (count, ruForms, enForms) => (globalThis.window?.GRAF_I18N?.plural
    ? globalThis.window.GRAF_I18N.plural(count, ruForms, enForms)
    : plural(Math.abs(Math.trunc(Number(count) || 0)), ruForms[0], ruForms[1], ruForms[2]));

  // The native bootstrap supplies a presentation hint, never bridge authority.
  // No marker preserves the existing Mac copy, including older desktop clients.
  const platformText = (mac, windows) => window.GRAFDesktopPlatform === "windows" ? windows : mac;
  const applyPlatformCopy = (root = document) => {
    if (window.GRAFDesktopPlatform !== "windows") return;
    const apply = element => { element.textContent = element.dataset.platformCopy; };
    if (root instanceof Element && root.matches("[data-platform-copy]")) apply(root);
    root.querySelectorAll("[data-platform-copy]").forEach(apply);
  };
  window.GRAFPlatform = {refresh: () => applyPlatformCopy()};
  applyPlatformCopy();

  // A backdrop click closes a dialog only when the press also started on the
  // backdrop: releasing the mouse after selecting text must not discard the form.
  const closeOnBackdropClick = (dialog, close) => {
    let pressedOnBackdrop = null;
    dialog.addEventListener("mousedown", (event) => { pressedOnBackdrop = event.target === dialog; });
    dialog.addEventListener("click", (event) => {
      const startedOnBackdrop = pressedOnBackdrop !== false;
      pressedOnBackdrop = null;
      if (event.target === dialog && startedOnBackdrop) close();
    });
  };

  // One confirmation dialog for every risky action (static/cabinet/confirm-dialog.js).
  // Without that script the native prompt keeps the action behind an explicit answer.
  const askToConfirm = (options) => window.GRAFConfirm
    ? window.GRAFConfirm.ask(options)
    : Promise.resolve(window.confirm([options.title, options.message].filter(Boolean).join(" ")));

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";
  let pendingDeleteRows = [];
  let pendingDeleteSelection = [];
  let deleteReturnFocus = null;
  let deleteReturnMeetingId = "";
  let deleteFocusFallbackIds = [];
  let listRefreshFocusMeetingIds = [];
  let listRefreshShouldRestoreFocus = false;
  let listRefreshFocusOrigin = null;
  let listRefreshFocusSelector = "";
  let playbackRecoveryTimer = null;
  let playbackRecoveryRequest = null;
  let calendarUpcomingRefreshTimer = null;
  let processingRecoveryCountdownTimer = null;
  let processingRecoveryPollTimer = null;
  let processingRecoveryRequest = null;
  let processingRecoveryStatusController = null;
  let processingRecoveryActionRequest = null;
  let processingRecoveryGeneration = 0;
  let processingReprocessReturnFocus = null;
  const processingListProjectionRequests = new Map();
  const processingListProjectionLastFetchedAt = new Map();
  const processingListProjectionStates = new Map();
  let processingListProjectionPollTimer = null;
  const resetProcessingListProjectionState = ({ preserveSnapshots = false } = {}) => {
    if (processingListProjectionPollTimer) window.clearTimeout(processingListProjectionPollTimer);
    processingListProjectionPollTimer = null;
    processingListProjectionRequests.forEach((entry, meetingId) => {
      entry.controller?.abort();
      if (preserveSnapshots) processingListProjectionLastFetchedAt.delete(meetingId);
    });
    processingListProjectionRequests.clear();
    if (!preserveSnapshots) {
      processingListProjectionLastFetchedAt.clear();
      processingListProjectionStates.clear();
    }
  };
  const selectedMeetingIds = new Set();
  const announcedUploadProgressBuckets = new Map();
  const announcedUploadProgressMetadata = new Map();
  const uploadProgressTrackingTtlMs = 5 * 60 * 1000;
  let uploadProgressTrackingPruneTimer = null;
  let meetingResultCountShouldAnnounce = false;
  let meetingResultCountHadRefinement = false;
  let meetingResultCountAnnouncementVersion = 0;
  let meetingListRequestGeneration = 0;
  let activeMeetingListRequests = 0;
  const authoritativeMeetingListRequests = new WeakSet();
  const authoritativeMeetingListRequestGenerations = new WeakMap();
  const progressPollRequestGenerations = new WeakMap();
  const meetingListRequestFocusRecoveries = new WeakMap();
  const handledMeetingListAuthorizationRequests = new WeakSet();
  const observedDetachedMeetingListRequests = new WeakSet();
  let scrubManualUploadPrivateState = () => false;
  let revokeManualUploadMeeting = () => {};
  const speakerTimelineResizeHandlers = new WeakMap();
  const accessLossProblemCodes = new Set([
    "auth_session_rejected",
    "device_quarantined",
    "device_revoked",
    "device_untrusted",
    "workspace_scope_denied",
  ]);
  const detailActionProblemCodes = new Set([
    "csrf_token_invalid",
    "csrf_token_missing",
    "export_forbidden",
    "export_policy_denied",
    "speaker_not_found",
  ]);
  const summaryActionProblemCodes = new Set([
    "summary_candidate_not_found",
    "summary_candidate_state_invalid",
    "summary_candidate_unavailable",
    "summary_current_revision_missing",
    "summary_default_missing",
    "summary_dependency_unavailable",
    "summary_dispatch_state_invalid",
    "summary_generation_ambiguous",
    "summary_generation_blocked",
    "summary_generation_deferred",
    "summary_generation_forbidden",
    "summary_generation_in_progress",
    "summary_generation_unavailable",
    "summary_prompt_revoked",
    "summary_resolution_forbidden",
    "summary_result_invalid",
    "summary_revision_conflict",
    "summary_transcript_snapshot_invalid",
    "summary_transcript_too_large",
    "summary_type_not_found",
    "summary_type_retired",
    "summary_type_unavailable",
    "meeting_deleting",
    "meeting_deletion_active",
    "meeting_deleted",
    "summary_candidate_expired",
    "summary_source_revision_stale",
  ]);
  const sharingActionProblemCodes = new Set([
    "comment_permission_forbidden",
    "invalid_comment_permission",
    "grantee_not_found",
    "invalid_share_audience",
    "invitation_delivery_unavailable",
    "meeting_not_found",
    "public_share_scope_invalid",
    "share_expiry_required",
    "share_forbidden",
    "share_grant_not_found",
    "share_invitations_disabled",
    "share_not_found",
    "share_policy_blocked",
    "share_team_audience_unavailable",
  ]);

  const meetingDetailRecoveredError = () => {
    const error = new Error("meeting_detail_recovered");
    error.meetingDetailRecovered = true;
    return error;
  };

  const isMeetingDetailRecoveredError = (error) => error?.meetingDetailRecovered === true;

  const clearMeetingHistoryCache = () => {
    try {
      sessionStorage.removeItem("htmx-history-cache");
    } catch {
      // The page still blocks new history snapshots when storage is unavailable.
    }
  };

  const neutralizePrivateLocation = (neutralPath) => {
    try {
      history.replaceState(null, "", neutralPath);
    } catch {
      window.location.replace(neutralPath);
    }
  };
  clearMeetingHistoryCache();

  const plural = (value, one, few, many) => {
    const mod10 = value % 10;
    const mod100 = value % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
    return many;
  };

  const currentList = () => document.querySelector("[data-meeting-list]");
  const allRows = () => Array.from(currentList()?.querySelectorAll("[data-meeting-row]") || []);
  const GENERATED_CAPTURE_TITLE_RE = /^(?:current(?: display)? system audio|system audio|yandex telemost|zoom(?:\.us)?|meeting)\s*[-—]\s*\d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d{2})?$/i;
  const formatMeetingListDate = (value) => window.GRAFTime.format(value);
  const localRecordingDisplayTitle = (item) => {
    const rawTitle = (item.title || "").trim();
    if (typeof item.generatedTitlePrefix === "string") {
      return `${item.generatedTitlePrefix}${formatMeetingListDate(item.startedAt)}`;
    }
    if (!GENERATED_CAPTURE_TITLE_RE.test(rawTitle)) return rawTitle || tr("common.recording", "Запись");
    const date = formatMeetingListDate(item.startedAt);
    const noDate = tr("common.no_date", "Без даты");
    return date === noDate || date === "Без даты"
      ? tr("common.recording", "Запись")
      : tr("local.recording_dated", "Запись {date}", { date });
  };
  const meetingListSort = () => document.querySelector("#meeting-sort")?.value || "started_desc";
  const sortMeetingRows = (list) => {
    const sort = meetingListSort();
    const key = sort.startsWith("updated") ? "sortUpdated" : sort.startsWith("duration") ? "sortDuration" : "sortStarted";
    const value = (row) => {
      if (sort === "title_asc") return (row.dataset.sortTitle || "").toLowerCase();
      const raw = row.dataset[key];
      if (!raw) return null;
      const number = key === "sortDuration" ? Number(raw) : Date.parse(raw);
      return Number.isFinite(number) ? number : null;
    };
    const focused = document.activeElement;
    const sorted = Array.from(list.querySelectorAll("[data-meeting-row]")).sort((left, right) => {
      const a = value(left), b = value(right);
      if (a === null && b !== null) return 1;
      if (a !== null && b === null) return -1;
      const order = a === b ? 0 : a < b ? -1 : 1;
      if (order) return order * (sort.endsWith("_desc") ? -1 : 1);
      const leftId = left.dataset.meetingId || left.dataset.grafLocalRecordingId || "";
      const rightId = right.dataset.meetingId || right.dataset.grafLocalRecordingId || "";
      return leftId < rightId ? -1 : leftId > rightId ? 1 : 0;
    });
    let previous = null;
    for (const row of sorted) {
      const next = previous ? previous.nextElementSibling : list.firstElementChild;
      if (row !== next) list.insertBefore(row, next);
      previous = row;
    }
    if (focused instanceof HTMLElement && focused.isConnected && document.activeElement !== focused) {
      focused.focus({preventScroll: true});
    }
  };
  const localRecordingDurationLabel = (value) =>
    typeof value === "number" && Number.isFinite(value) && value >= 0
      ? window.GRAFTime.formatDuration(value) : "";
  const localRecordingDateLabel = (value) => value && Number.isFinite(Date.parse(value))
    ? formatMeetingListDate(value) : platformText(formatMeetingListDate(value), tr("local.on_this_pc", "На этом компьютере"));
  const localRecordingMatches = (item) => {
    const access = document.querySelector("#meeting-access")?.value;
    const status = document.querySelector("#meeting-status")?.value;
    // Local custody does not prove server processing/readiness or team access.
    if ((access && access !== "owner") || status) return false;
    const query = (document.querySelector("#meeting-search")?.value || "").trim().toLowerCase().replace(/\s+/g, " ");
    if (!query) return true;
    const title = localRecordingDisplayTitle(item);
    const duration = localRecordingDurationLabel(item.durationSeconds);
    const time = localRecordingDateLabel(meetingListSort().startsWith("updated") ? item.updatedAt : item.startedAt);
    return [title, duration, time, `${title} ${duration}`, `${title} ${time}`, `${duration} ${time}`, `${title} ${duration} ${time}`]
      .some((text) => text.toLowerCase().replace(/\s+/g, " ").includes(query));
  };
  const updateMixedResultCount = () => {
    const host = currentList();
    let empty = host?.querySelector("[data-deletion-empty]");
    if (host && allRows().length === 0 && !host.querySelector(".empty-state")) {
      empty = document.createElement("p");
      empty.className = "empty-state";
      empty.dataset.deletionEmpty = "";
      empty.textContent = tr("local.empty", "Записей пока нет.");
      host.append(empty);
    } else if (allRows().length) { empty?.remove(); }
    if (host) for (const state of host.querySelectorAll('.empty-state')) state.hidden = localRecordingState !== 'ready' || allRows().length > 0;
    const count = document.querySelector("[data-meeting-result-count]");
    if (count) {
      const incomplete = document.querySelector('[data-meeting-result-complete="false"]');
      const localState = localRecordingState === 'ready' ? '' : localRecordingState === 'checking'
        ? tr("local.state_checking_suffix", " · локальные записи проверяются")
        : tr("local.state_unavailable_suffix", " · локальные записи недоступны");
      count.textContent = incomplete
        ? tr("local.found_more", "Найдено: больше {count}{state}", { count: allRows().length, state: localState })
        : tr("local.found", "Найдено: {count}{state}", { count: allRows().length, state: localState });
    }
  };
  let localRecordingRows = [];
  let localRecordingState = 'ready';
  let visibleRecordingsFrame = null;
  const supportsRecordingDeletionBridge = () =>
    window.GRAFRecordingDeletionBridgeVersion === 1 || window.GRAFRecordingDeletionBridgeVersion === 2;
  const publishVisibleRecordings = () => {
    if (visibleRecordingsFrame !== null || !window.webkit?.messageHandlers?.grafLocalRecording
        || (window.GRAFRecordingDeletionBridgeVersion !== 1 && window.GRAFRecordingDeletionBridgeVersion !== 2)) return;
    visibleRecordingsFrame = window.requestAnimationFrame(() => {
      visibleRecordingsFrame = null;
      const bridge = window.webkit?.messageHandlers?.grafLocalRecording;
      if (!bridge || (window.GRAFRecordingDeletionBridgeVersion !== 1 && window.GRAFRecordingDeletionBridgeVersion !== 2)) return;
      const detailId = document.querySelector('main[data-meeting-id]')?.dataset.meetingId?.toLowerCase();
      const visibleRows = document.hidden ? [] : allRows().filter(row => {
        const rect = row.getBoundingClientRect();
        let top = 0, bottom = window.innerHeight, left = 0, right = window.innerWidth;
        for (let parent = row.parentElement; parent; parent = parent.parentElement) {
          const style = getComputedStyle(parent), bounds = parent.getBoundingClientRect();
          if (/(auto|scroll|hidden|clip)/.test(style.overflowY)) { top = Math.max(top, bounds.top); bottom = Math.min(bottom, bounds.bottom); }
          if (/(auto|scroll|hidden|clip)/.test(style.overflowX)) { left = Math.max(left, bounds.left); right = Math.min(right, bounds.right); }
        }
        return rect.width > 0 && rect.height > 0 && rect.bottom > top && rect.right > left
          && rect.top < bottom && rect.left < right;
      });
      const localIds = new Set(visibleRows.map(row => row.dataset.grafLocalRecordingId));
      const meetingIds = new Set(visibleRows.map(row => row.dataset.meetingId?.toLowerCase()));
      const ids = localRecordingRows.filter(item => !document.hidden && (detailId
        ? item.meetingId?.toLowerCase() === detailId
        : localIds.has(item.id) || item.meetingId && meetingIds.has(item.meetingId.toLowerCase())))
        .slice(0, 100).map(item => item.id);
      bridge.postMessage({action: 'visibleRecordings', version: 1, ids});
    });
  };
  document.addEventListener('scroll', publishVisibleRecordings, {capture: true, passive: true});
  document.addEventListener('visibilitychange', publishVisibleRecordings);
  window.addEventListener('resize', publishVisibleRecordings);
  const pendingLocalRecordingHandoffs = new Set();
  const requestedLocalRecordingHandoffs = new Set();
  const localRecordingIsRenderable = (item) =>
    !item.localDeletionPending
    && localRecordingMatches(item)
    && (!item.meetingId || pendingLocalRecordingHandoffs.has(item.meetingId));
  const localRecordingMarkup = new WeakMap();
  const renderLocalRecordingRows = ({ authoritativeResponse = false } = {}) => {
    const host = currentList();
    if (!host) return;
    const focused = document.activeElement;
    const focusedLocal = focused?.closest("[data-graf-local-recording-row]")?.dataset.grafLocalRecordingId;
    const focusedControl = focused?.matches("[data-meeting-select]") ? "[data-meeting-select]:not(:disabled)"
      : focused?.matches("[data-row-delete]") ? "[data-row-delete]:not(:disabled)"
      : focused?.dataset.grafLocalRecordingAction === "save" ? '[data-graf-local-recording-action="save"]:not(:disabled)'
      : focused?.dataset.grafLocalRecordingAction === "send" ? '[data-graf-local-recording-action="send"]:not(:disabled)'
      : '[data-meeting-open]:not(:disabled), [data-graf-local-recording-action="open"]:not(:disabled), [data-graf-local-recording-action="save"]:not(:disabled), [data-graf-local-recording-action="send"]:not(:disabled)';
    const existingRows = new Map([...host.querySelectorAll("[data-graf-local-recording-row]")].map(row => [row.dataset.grafLocalRecordingId, row]));
    let transferredFocus = null;
    const restoreLocalFocus = () => {
      if (!focusedLocal || document.activeElement === focused && focused.isConnected) return;
      const row = transferredFocus?.isConnected ? transferredFocus
        : allRows().find(row => row.dataset.grafLocalRecordingId === focusedLocal);
      const target = [row?.querySelector(focusedControl), rowPrimaryFocusTarget(row),
        ...allRows().map(rowPrimaryFocusTarget), document.querySelector("[data-list-title]")]
        .find(target => isUsableFocusTarget(target) && !target.matches(':disabled, [aria-disabled="true"]'));
      target?.focus({preventScroll: true});
    };
    const serverRows = new Map(
      allRows()
        .filter(row => row.dataset.meetingId)
        .map(row => [row.dataset.meetingId, row]),
    );
    for (const item of localRecordingRows) {
      const meetingId = typeof item.meetingId === "string" ? item.meetingId : "";
      if (!meetingId) continue;
      const serverRow = serverRows.get(meetingId);
      if (serverRow) {
        const selected = selectedMeetingIds.has(`local:${item.id}`) || selectedMeetingIds.has(meetingId);
        selectedMeetingIds.delete(`local:${item.id}`);
        if (selected) selectedMeetingIds.add(meetingId);
        if (focusedLocal === item.id) transferredFocus = serverRow;
        pendingLocalRecordingHandoffs.delete(meetingId);
        requestedLocalRecordingHandoffs.delete(meetingId);
      } else if (authoritativeResponse) {
        pendingLocalRecordingHandoffs.delete(meetingId);
        requestedLocalRecordingHandoffs.delete(meetingId);
      }
    }
    applyNativeDeletionOperations(nativeDeletionOperations);
    // A server identity belongs to the server result set, including filters and pagination.
    // Its absence must never turn a retained local copy into a new user recording.
    const localOnly = localRecordingRows.filter(localRecordingIsRenderable);
    const visibleIds = new Set(localOnly.map(item => item.id));
    for (const [id, row] of existingRows) if (!visibleIds.has(id)) row.remove();
    let list = host.querySelector("ol.meeting-list");
    const emptyState = host.querySelector(":scope > .empty-state");
    if (!localOnly.length) {
      if (list?.hasAttribute("data-graf-local-recording-list") && !list.querySelector("[data-meeting-row]")) list.remove();
      if (emptyState) emptyState.hidden = false;
      updateMixedResultCount();
      restoreLocalFocus();
      publishVisibleRecordings();
      return;
    }
    if (!list) {
      list = document.createElement("ol");
      list.className = "meeting-list";
      list.setAttribute("role", "list");
      list.setAttribute("aria-label", tr("common.meetings", "Встречи"));
      list.dataset.grafLocalRecordingList = "";
      host.append(list);
    }
    if (emptyState) emptyState.hidden = true;
    localOnly.forEach((item) => {
      const row = document.createElement("li");
      row.className = "meeting-row cabinet-row is-local-recording";
      row.dataset.meetingRow = "";
      row.dataset.grafLocalRecordingRow = "";
      row.dataset.grafLocalRecordingId = item.id;
      row.dataset.sortStarted = item.startedAt || "";
      row.dataset.sortUpdated = item.updatedAt || "";
      const savedDuration = localRecordingDurationLabel(item.durationSeconds);
      row.dataset.sortDuration = savedDuration ? String(item.durationSeconds) : "";

      const leading = document.createElement("span");
      leading.className = "row-leading";
      const selection = document.createElement("label");
      selection.className = "row-select-hit";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      if (item.canDelete) checkbox.className = "row-check";
      checkbox.dataset.meetingSelect = "";
      checkbox.disabled = !item.canDelete;
      checkbox.checked = selectedMeetingIds.has(`local:${item.id}`);
      checkbox.setAttribute("aria-label", tr("local.select_recording", "Выбрать запись {title}", { title: localRecordingDisplayTitle(item) }));
      selection.append(checkbox);
      const icon = document.createElement("span");
      icon.className = "row-icon";
      icon.dataset.mediaKind = "recording";
      icon.setAttribute("aria-hidden", "true");
      icon.innerHTML = '<svg class="ui-icon" data-icon="audio" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z"></path><path d="M16 9a5 5 0 0 1 0 6"></path><path d="M19.364 18.364a9 9 0 0 0 0-12.728"></path></svg>';
      leading.append(selection, icon);
      const content = document.createElement("div");
      content.className = "meeting-content";
      const heading = document.createElement("span");
      heading.className = "meeting-heading";
      const supportsSave = Boolean(item.canSave);
      const supportsLegacyOpen = !supportsSave && Boolean(item.canOpen);
      const title = document.createElement(supportsLegacyOpen ? "button" : "strong");
      title.className = `meeting-title row-title${supportsLegacyOpen ? " local-recording-open" : ""}`;
      const displayTitle = localRecordingDisplayTitle(item);
      row.dataset.sortTitle = displayTitle;
      title.textContent = displayTitle;
      if (supportsLegacyOpen) {
        title.type = "button";
        title.dataset.meetingOpen = "";
        title.dataset.grafLocalRecordingAction = "open";
        title.dataset.grafLocalRecordingId = item.id;
        title.setAttribute("aria-label", tr("local.open_recording", "Открыть локальную запись {title}", { title: displayTitle }));
      }
      const duration = document.createElement("span");
      duration.className = "meeting-duration muted";
      const sessionDuration = localRecordingDurationLabel(item.sessionDurationSeconds);
      duration.textContent = item.showsPartialDuration && savedDuration && sessionDuration && savedDuration !== sessionDuration
        ? tr("local.saved_partial_duration", "Сохранено {saved} из {total}", { saved: savedDuration, total: sessionDuration })
        : savedDuration || tr("local.duration_unknown", "Длительность неизвестна");
      heading.append(title, duration);
      const meta = document.createElement("span");
      meta.className = "row-meta";
      meta.textContent = item.status;
      content.append(heading, meta);
      const actions = document.createElement("div");
      actions.className = "local-recording-actions";
      if (supportsSave) {
        const save = document.createElement("button");
        save.className = "button quiet upload-activity-action";
        save.type = "button";
        save.textContent = tr("local.save_audio", "Сохранить аудио");
        save.setAttribute("aria-label", tr("local.save_audio_aria", "Сохранить аудио {title}", { title: displayTitle }));
        save.dataset.grafLocalRecordingAction = "save";
        save.dataset.grafLocalRecordingId = item.id;
        actions.append(save);
      }
      if (item.canSend) {
        const send = document.createElement("button");
        send.className = "button quiet upload-activity-action";
        send.type = "button";
        send.textContent = tr("common.send", "Отправить");
        send.setAttribute("aria-label", tr("local.send_recording", "Отправить запись {title}", { title: displayTitle }));
        send.dataset.grafLocalRecordingAction = "send";
        send.dataset.grafLocalRecordingId = item.id;
        actions.append(send);
      }
      let deleteSlot = null;
      if (item.canDelete) {
        deleteSlot = document.createElement("span");
        deleteSlot.className = "row-delete-form";
        const remove = document.createElement("button");
        remove.className = "row-delete icon-button";
        remove.type = "button";
        remove.innerHTML = '<svg class="ui-icon" data-icon="trash" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 11v6"></path><path d="M14 11v6"></path><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"></path><path d="M3 6h18"></path><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>';
        remove.setAttribute("aria-label", tr("local.delete_recording", "Удалить локальную запись {title}", { title: displayTitle }));
        remove.dataset.rowDelete = "";
        remove.dataset.grafLocalRecordingId = item.id;
        deleteSlot.append(remove);
      }
      const time = document.createElement("time");
      time.className = "meeting-date";
      time.id = `graf-local-time-${item.id}`;
      const primaryActionControl = supportsLegacyOpen ? title : actions.querySelector('[data-graf-local-recording-action="save"], [data-graf-local-recording-action="send"]');
      if (primaryActionControl) primaryActionControl.setAttribute("aria-describedby", time.id);
      const timeValue = meetingListSort().startsWith("updated") ? item.updatedAt : item.startedAt;
      if (timeValue && Number.isFinite(Date.parse(timeValue))) time.dateTime = timeValue;
      time.textContent = timeValue && Number.isFinite(Date.parse(timeValue))
        ? (meetingListSort().startsWith("updated")
          ? tr("local.updated_at", "Обновлено {date}", { date: localRecordingDateLabel(timeValue) })
          : localRecordingDateLabel(timeValue))
        : localRecordingDateLabel(timeValue);
      const rowChildren = [leading, content];
      if (actions.childElementCount) rowChildren.push(actions);
      if (deleteSlot) rowChildren.push(deleteSlot);
      rowChildren.push(time);
      row.append(...rowChildren);
      // Compare the complete rendered output, including localized dates and sort
      // context, while ignoring transient selection/focus mutations on the live row.
      const markup = row.outerHTML;
      const existing = existingRows.get(item.id);
      if (existing && localRecordingMarkup.get(existing) === markup) return;
      localRecordingMarkup.set(row, markup);
      if (existing?.isConnected) existing.replaceWith(row);
      else list.append(row);
    });
    sortMeetingRows(list);
    updateMixedResultCount();
    restoreLocalFocus();
    publishVisibleRecordings();
  };
  let nativeDeletionOperations = [];
  const nativeDeletionReplies = new Map();
  const recordingRowIdentity = (row) => row.dataset.meetingId || `local:${row.dataset.grafLocalRecordingId}`;
  const applyNativeDeletionOperations = (operations) => {
    for (const operation of operations) {
      if (operation.phase === "rejected") continue;
      const id = operation.target?.meeting?._0 || operation.receipt?.meeting_id;
      if (!id) continue;
      revokeManualUploadMeeting(id);
      const detail = document.querySelector("main[data-meeting-id]");
      if (detail?.dataset.meetingId === id) renderMeetingDetailRecovery(detail, operation.phase === "accepted" || operation.phase === "verified" ? "deleted" : "deleting");
      for (const row of allRows().filter(row => row.dataset.meetingId === id)) {
        selectedMeetingIds.delete(recordingRowIdentity(row));
        if (["accepted", "verified"].includes(operation.phase)) {
          row.remove();
        } else {
          row.querySelectorAll("button, input").forEach(control => { control.disabled = true; });
          row.querySelectorAll("a").forEach(link => { link.removeAttribute("href"); link.setAttribute("aria-disabled", "true"); });
          const status = row.querySelector(".row-meta");
          if (status) status.textContent = tr("local.deletion_pending_confirm", "Удаление ожидает подтверждения");
        }
      }
    }
  };
  const renderNativeDeletionStatus = (operations) => {
    let details = document.querySelector("[data-native-deletion-status]");
    const localPending = localRecordingRows.filter(item => item.localDeletionPending);
    // На главном экране списка встреч статус удаления не показываем: он живет на странице отчетов.
    const host = document.querySelector(".deletion-index");
    if (!host || (!operations.length && !localPending.length)) { details?.remove(); return; }
    if (!details) {
      details = document.createElement("details");
      details.dataset.nativeDeletionStatus = "";
      details.className = "cabinet-fragment";
      const summary = document.createElement("summary");
      summary.textContent = tr("common.deletions", "Удаления");
      details.append(summary, document.createElement("ul"));
      host.after(details);
    }
      const list = details.querySelector("ul");
      list.replaceChildren();
    for (const item of localPending) {
      const row = document.createElement("li");
      row.textContent = platformText(
        tr("local.cleanup_pending_mac", "{title}: очистка файлов на этом Mac еще не завершена. Повторим попытку автоматически.", { title: localRecordingDisplayTitle(item) }),
        tr("local.cleanup_pending_pc", "{title}: очистка файлов на этом компьютере еще не завершена. Повторим попытку автоматически.", { title: localRecordingDisplayTitle(item) }),
      );
      list.append(row);
    }
    for (const operation of operations.slice(-100).reverse()) {
      const row = document.createElement("li");
      const labels = {
        queued: tr("local.del_queued", "Удаление ожидает подключения"),
        sending: tr("common.deleting", "Удаляем…"),
        resolving: tr("local.del_resolving", "Проверяем, принято ли удаление"),
        accepted: tr("local.del_accepted", "Запись удалена из списка. Очистка проверяется отдельно."),
        verified: platformText(
          tr("local.del_verified_mac", "Данные этой записи очищены на этом Mac"),
          tr("local.del_verified_pc", "Данные этой записи очищены на этом компьютере"),
        ),
        rejected: tr("local.del_rejected", "Нет права удалить запись"),
      };
      const waiting = {
        connection: tr("local.del_wait_connection", "Ожидаем подключения для подтверждения удаления"),
        authentication: tr("local.del_wait_auth", "Войдите в исходный аккаунт для продолжения удаления"),
        rateLimit: tr("local.del_wait_rate", "Сервер попросил подождать. Повторим запрос автоматически"),
        serverUpdate: tr("local.del_wait_update", "Для завершения удаления требуется обновление сервера"),
        localCleanup: platformText(
          tr("local.del_wait_cleanup_mac", "Запись удалена из списка. Не удалось очистить файлы на этом Mac; повторим попытку"),
          tr("local.del_wait_cleanup_pc", "Запись удалена из списка. Не удалось очистить файлы на этом компьютере; повторим попытку"),
        ),
      };
      row.textContent = waiting[operation.waitReason] || labels[operation.phase] || tr("local.del_unknown", "Состояние удаления неизвестно");
      const meetingId = operation.receipt?.meeting_id;
      if (typeof meetingId === "string" && /^[0-9a-f-]{36}$/i.test(meetingId)) {
        const report = document.createElement("a");
        report.href = `/desktop/meetings/${meetingId}/deletion-report`;
        report.textContent = " " + tr("local.del_status_link", "Состояние удаления");
        row.append(report);
      }
      list.append(row);
    }
  };
  const renderDetailLocalPlayback = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const detail = document.querySelector('main[data-meeting-id]');
    const existing = document.querySelector('[data-detail-local-playback]');
    const playback = detailPlayback(detail);
    const row = localRecordingRows.find(item => !item.canSave && item.canOpen && item.meetingId?.toLowerCase() === detail?.dataset.meetingId?.toLowerCase());
    if (!row || !playback || ['deleted', 'deleting'].includes(playback.dataset.playbackState) || playback.dataset.playbackReason === 'access_denied') { existing?.remove(); return; }
    if (existing?.dataset.grafLocalRecordingId === row.id && existing.parentElement === playback) return;
    existing?.remove();
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'button';
    button.dataset.detailLocalPlayback = '';
    button.dataset.grafLocalRecordingAction = 'open';
    button.dataset.grafLocalRecordingId = row.id;
    button.textContent = platformText(tr("local.listen_mac", "Слушать запись с этого Mac"), tr("local.listen_pc", "Слушать запись с этого компьютера"));
    playback.append(button);
  };
  window.GRAFLocalRecordings = {
    deletionCompleted(requestId, result) {
      nativeDeletionReplies.get(requestId)?.(result);
      nativeDeletionReplies.delete(requestId);
    },
    update(rows, operations = [], recoveryRequired = false, state = 'ready') {
      localRecordingState = ['ready', 'checking', 'unavailable'].includes(state) ? state : 'unavailable';
      let inventoryState = document.querySelector('[data-local-inventory-state]');
      if (localRecordingState === 'ready') inventoryState?.remove();
      else {
        if (!inventoryState) {
          inventoryState = document.createElement('p');
          inventoryState.dataset.localInventoryState = '';
          inventoryState.setAttribute('role', 'status');
          document.querySelector('#meeting-list-region')?.after(inventoryState);
        }
        inventoryState.textContent = localRecordingState === 'checking'
          ? tr("local.inventory_checking", "Локальные записи проверяются. Показано последнее подтвержденное состояние.")
          : tr("local.inventory_unavailable", "Не удалось подтвердить список локальных записей. Это не означает, что записей нет. Используйте диагностику GRAF.");
      }
      const nextRows = Array.isArray(rows) ? rows : [];
      const previousRowsById = new Map(localRecordingRows.map(item => [item.id, item]));
      const visibleServerMeetingIds = new Set(allRows().map(row => row.dataset.meetingId).filter(Boolean));
      const newHandoffMeetingIds = new Set();
      for (const item of nextRows) {
        const previous = previousRowsById.get(item.id);
        const meetingId = typeof item.meetingId === "string" ? item.meetingId : "";
        const previousMeetingId = typeof previous?.meetingId === "string" ? previous.meetingId : "";
        if (previousMeetingId && previousMeetingId !== meetingId) {
          pendingLocalRecordingHandoffs.delete(previousMeetingId);
          requestedLocalRecordingHandoffs.delete(previousMeetingId);
        }
        // A WebView can be initialized after the native transition. Any linked
        // row first observed without a server row still needs one reconciliation.
        const firstObservedLinkedHandoff = !previous && meetingId;
        const transitionToHandoff = previous && !previousMeetingId && meetingId;
        if ((transitionToHandoff || firstObservedLinkedHandoff)
            && !visibleServerMeetingIds.has(meetingId)) {
          pendingLocalRecordingHandoffs.add(meetingId);
          newHandoffMeetingIds.add(meetingId);
        }
      }
      const nextMeetingIds = new Set(nextRows.map(item => item.meetingId).filter(Boolean));
      for (const meetingId of pendingLocalRecordingHandoffs) {
        // The native snapshot is the lifetime boundary for an alias. Once its
        // local item disappears, no browser state needs to keep waiting.
        if (!nextMeetingIds.has(meetingId)) {
          pendingLocalRecordingHandoffs.delete(meetingId);
          requestedLocalRecordingHandoffs.delete(meetingId);
        }
      }
      let recovery = document.querySelector("[data-local-account-recovery]");
      if (!recoveryRequired) recovery?.remove();
      else if (!recovery) {
        recovery = document.createElement("p");
        recovery.dataset.localAccountRecovery = "";
        recovery.setAttribute("role", "status");
        recovery.textContent = tr("local.account_recovery", "Некоторые локальные записи скрыты: их аккаунт не подтвержден. Войдите в исходный аккаунт и дождитесь подключения. Если записи не появились, используйте диагностику GRAF. Файлы сохранены.");
        document.querySelector("#meeting-list-region")?.after(recovery);
      }
      const rejected = operations.some(operation => operation.phase === "rejected" && nativeDeletionOperations.some(previous => previous.id === operation.id && previous.phase !== "rejected"));
      nativeDeletionOperations = Array.isArray(operations) ? operations : [];
      localRecordingRows = nextRows;
      renderLocalRecordingRows();
      applyNativeDeletionOperations(nativeDeletionOperations);
      renderDetailLocalPlayback();
      publishVisibleRecordings();
      renderNativeDeletionStatus(nativeDeletionOperations);
      updateMixedResultCount();
      reconcileMeetingSelection();
      const formAvailable = document.querySelector(".cabinet-list-controls") instanceof HTMLFormElement;
      const handoffMeetingIds = new Set(
        [...newHandoffMeetingIds, ...pendingLocalRecordingHandoffs]
          .filter(id => pendingLocalRecordingHandoffs.has(id)
            && !requestedLocalRecordingHandoffs.has(id)
            && !visibleServerMeetingIds.has(id)
            && formAvailable),
      );
      if (handoffMeetingIds.size) {
        const active = document.activeElement;
        const restoreFocus = active instanceof HTMLElement
          && Boolean(active.closest("#meeting-list-region, [data-meeting-list]"));
        const activeRow = active instanceof HTMLElement ? active.closest("[data-meeting-row]") : null;
        const activeLocalMeetingId = activeRow?.dataset.grafLocalRecordingId
          ? localRecordingRows.find(item => item.id === activeRow.dataset.grafLocalRecordingId)?.meetingId
          : "";
        const focusMeetingIds = [...new Set([
          activeRow ? recordingRowIdentity(activeRow) : "",
          activeLocalMeetingId,
        ].filter(Boolean))];
        if (requestMeetingListRefresh({ focusMeetingIds, restoreFocus })) {
          handoffMeetingIds.forEach(id => requestedLocalRecordingHandoffs.add(id));
        }
      } else if (rejected) requestMeetingListRefresh();
    },
  };
  const requestNativeDeletion = (selectionEntries) => new Promise((resolve) => {
    const requestId = crypto.randomUUID();
    const timer = setTimeout(() => {
      nativeDeletionReplies.delete(requestId);
      resolve({unknown: true});
    }, 35000);
    nativeDeletionReplies.set(requestId, (result) => { clearTimeout(timer); resolve(result); });
    const normalized = selectionEntries.map((entry) => {
      if (entry && typeof entry === "object" && (entry.kind === "local" || entry.kind === "server")) {
        return entry;
      }
      if (entry instanceof Element) {
        if (entry.hasAttribute("data-graf-local-recording-row")) {
          return {
            kind: "local",
            localId: entry.dataset.grafLocalRecordingId || "",
            meetingId: "",
            confirmedLocalOnly: false,
          };
        }
        return {
          kind: "server",
          localId: "",
          meetingId: entry.dataset.meetingId || "",
          confirmedLocalOnly: false,
        };
      }
      return null;
    }).filter(Boolean);
    const version = window.GRAFRecordingDeletionBridgeVersion === 2 ? 2 : 1;
    const localIds = normalized.filter(entry => entry.kind === "local" && entry.localId).map(entry => entry.localId);
    const localOnlyIds = normalized
      .filter(entry => entry.kind === "local" && entry.confirmedLocalOnly && entry.localId)
      .map(entry => entry.localId);
    const meetingIds = normalized.filter(entry => entry.kind === "server" && entry.meetingId).map(entry => entry.meetingId);
    const payload = { action: "deleteSelection", version, requestId, localIds, meetingIds };
    if (version === 2) payload.localOnlyIds = localOnlyIds;
    window.webkit.messageHandlers.grafLocalRecording.postMessage(payload);
  });
  const rowPrimaryFocusTarget = (row) => row?.querySelector('[data-meeting-open], [data-graf-local-recording-action="open"]:not(:disabled), [data-graf-local-recording-action="save"]:not(:disabled), [data-graf-local-recording-action="send"]:not(:disabled)')
    || row?.querySelector("[data-meeting-select]:not(:disabled)")
    || row?.querySelector("[data-row-delete]:not(:disabled)") || null;
  const selectableRows = () => allRows().filter((row) => row.querySelector("[data-meeting-select]:not(:disabled)"));
  const selectedRows = () => selectableRows().filter((row) => row.querySelector("[data-meeting-select]")?.checked);
  const deletingLabel = (value) => tr("local.deleting_count", "Вы удаляете {count} {unit}.", {
    count: value,
    unit: trPlural(value, ["запись", "записи", "записей"], ["recording", "recordings"]),
  });

  const publishDeletionFeedback = (message, state = "warning") => {
    const target = document.querySelector("#delete-feedback-region");
    if (!target) return;
    const feedback = document.createElement("section");
    feedback.className = "cabinet-fragment cabinet-deletion-feedback";
    feedback.dataset.cabinetFragment = "deletion-feedback";
    feedback.dataset.state = state;
    const copy = document.createElement("p");
    copy.textContent = message;
    feedback.append(copy);
    target.replaceChildren(feedback);
  };

  const announceDeletionResult = (message) => {
    const announcer = document.querySelector("[data-meeting-result-announcer]");
    if (!announcer) return;
    announcer.textContent = "";
    window.requestAnimationFrame(() => {
      if (announcer.isConnected) announcer.textContent = message;
    });
  };

  const pruneUploadProgressTracking = () => {
    const cutoff = Date.now() - uploadProgressTrackingTtlMs;
    announcedUploadProgressMetadata.forEach((metadata, meetingId) => {
      if (Number.isFinite(metadata?.lastSeenAt) && metadata.lastSeenAt >= cutoff) return;
      announcedUploadProgressMetadata.delete(meetingId);
      announcedUploadProgressBuckets.delete(meetingId);
    });
  };

  const scheduleUploadProgressTrackingPrune = () => {
    if (uploadProgressTrackingPruneTimer !== null) return;
    uploadProgressTrackingPruneTimer = globalThis.setTimeout(() => {
      uploadProgressTrackingPruneTimer = null;
      pruneUploadProgressTracking();
      if (announcedUploadProgressMetadata.size) scheduleUploadProgressTrackingPrune();
    }, uploadProgressTrackingTtlMs);
  };

  const rememberUploadProgressMetadata = (meetingId, title) => {
    announcedUploadProgressMetadata.set(meetingId, { title, lastSeenAt: Date.now() });
    scheduleUploadProgressTrackingPrune();
  };

  const announceUploadProgress = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    pruneUploadProgressTracking();
    const announcer = document.querySelector("[data-upload-progress-announcer]");
    if (!announcer) return;
    const rows = allRows();
    const rowsByMeetingId = new Map(rows.map((row) => [row.dataset.meetingId || "", row]));
    const activeMeetingIds = new Set();
    const messages = [];
    rows.forEach((row) => {
      const status = row.querySelector("[data-upload-progress-active][data-upload-progress-percent]");
      const compactStatus = row.querySelector(".meeting-status[data-status-kind]");
      const meetingId = row.dataset.meetingId || "";
      const percent = Number.parseInt(status?.dataset.uploadProgressPercent || "", 10);
      if (!meetingId) return;
      if (!status || !Number.isFinite(percent)) {
        if (compactStatus?.dataset.statusKind === "uploading") {
          activeMeetingIds.add(meetingId);
          const title = row.querySelector(".row-title")?.textContent?.trim()
            || announcedUploadProgressMetadata.get(meetingId)?.title
            || tr("common.meeting", "Встреча");
          rememberUploadProgressMetadata(meetingId, title);
          const previousState = announcedUploadProgressBuckets.get(meetingId);
          if (Number.isFinite(previousState?.bucket)) {
            messages.push(`${title}: ${compactStatus.textContent.trim()}`);
          }
          announcedUploadProgressBuckets.set(meetingId, { bucket: null });
        }
        return;
      }
      activeMeetingIds.add(meetingId);
      const title = row.querySelector(".row-title")?.textContent?.trim()
        || announcedUploadProgressMetadata.get(meetingId)?.title
        || tr("common.meeting", "Встреча");
      rememberUploadProgressMetadata(meetingId, title);
      const bucket = Math.floor(Math.max(0, Math.min(99, percent)) / 10) * 10;
      const previousBucket = announcedUploadProgressBuckets.get(meetingId)?.bucket;
      if (previousBucket !== undefined && previousBucket !== bucket) {
        messages.push(`${title}: ${status.textContent.trim()}`);
      }
      announcedUploadProgressBuckets.set(meetingId, { bucket });
    });
    Array.from(announcedUploadProgressBuckets.keys()).forEach((meetingId) => {
      if (activeMeetingIds.has(meetingId)) return;
      const row = rowsByMeetingId.get(meetingId);
      if (!row) return;
      const status = row?.querySelector(".meeting-status[data-status-kind]");
      if (status?.dataset.statusKind === "uploading") return;
      if (row && status?.textContent?.trim()) {
        const title = row.querySelector(".row-title")?.textContent?.trim()
          || announcedUploadProgressMetadata.get(meetingId)?.title
          || tr("common.meeting", "Встреча");
        messages.push(`${title}: ${status.textContent.trim()}`);
      } else if (row) {
        const title = row.querySelector(".row-title")?.textContent?.trim()
          || announcedUploadProgressMetadata.get(meetingId)?.title
          || tr("common.meeting", "Встреча");
        messages.push(tr("list.upload_completed", "{title}: Отправка завершена", { title }));
      }
      announcedUploadProgressBuckets.delete(meetingId);
      announcedUploadProgressMetadata.delete(meetingId);
    });
    announcer.textContent = messages.join(". ");
  };

  const announceMeetingResultCount = () => {
    if (!meetingResultCountShouldAnnounce) return;
    meetingResultCountShouldAnnounce = false;
    const announcer = document.querySelector("[data-meeting-result-announcer]");
    const count = document.querySelector("[data-meeting-result-count]")?.textContent?.trim() || "";
    const resultIsComplete = document.querySelector("[data-list-current-content]")
      ?.dataset.meetingResultComplete === "true";
    if (!announcer) return;
    meetingResultCountAnnouncementVersion += 1;
    const announcementVersion = meetingResultCountAnnouncementVersion;
    const message = count || (meetingResultCountHadRefinement
      ? resultIsComplete
        ? tr("list.showing_all", "Показаны все встречи")
        : tr("list.showing_first_part", "Показана первая часть встреч без поиска и фильтров")
      : "");
    meetingResultCountHadRefinement = false;
    if (!message) return;
    announcer.textContent = "";
    window.requestAnimationFrame(() => {
      if (
        announcer.isConnected
        && announcementVersion === meetingResultCountAnnouncementVersion
      ) announcer.textContent = message;
    });
  };

  const clearMeetingListAnnouncements = () => {
    meetingResultCountShouldAnnounce = false;
    meetingResultCountHadRefinement = false;
    meetingResultCountAnnouncementVersion += 1;
    document.querySelector("[data-upload-progress-announcer]")?.replaceChildren();
    document.querySelector("[data-upload-activity-announcer]")?.replaceChildren();
    document.querySelector("[data-meeting-result-announcer]")?.replaceChildren();
    announcedUploadProgressBuckets.clear();
    announcedUploadProgressMetadata.clear();
    if (uploadProgressTrackingPruneTimer !== null) {
      globalThis.clearTimeout(uploadProgressTrackingPruneTimer);
      uploadProgressTrackingPruneTimer = null;
    }
  };

  const listInteractionIsActive = () => {
    return Boolean(document.querySelector(
      "[data-delete-dialog][open], [data-meeting-delete-dialog][open], [data-manual-upload-dialog][open], [data-content-export-dialog][open]",
    ));
  };

  const isUsableFocusTarget = (target) => target instanceof HTMLElement &&
    target.isConnected &&
    target.closest("[hidden], [aria-hidden='true']") === null;

  const restoreMeetingActionFocus = (target) => {
    const visibleTarget = isUsableFocusTarget(target)
      ? target
      : document.querySelector('[data-meeting-panel-open="more"]');
    visibleTarget?.focus({ preventScroll: true });
  };

  const restoreListRefreshFocus = (recovery = null, { force = false } = {}) => {
    if (!listRefreshShouldRestoreFocus) return false;
    const active = document.activeElement;
    const userMovedFocus = !force
      && active instanceof HTMLElement
      && active.isConnected
      && active !== document.body
      && active !== document.documentElement
      && active !== listRefreshFocusOrigin;
    if (userMovedFocus) {
      listRefreshFocusMeetingIds = [];
      listRefreshShouldRestoreFocus = false;
      listRefreshFocusOrigin = null;
      listRefreshFocusSelector = "";
      return false;
    }
    const focusRow = listRefreshFocusMeetingIds
      .map((meetingId) => allRows().find((row) => recordingRowIdentity(row) === meetingId))
      .find(Boolean);
    let focusTarget = (listRefreshFocusSelector ? focusRow?.querySelector(listRefreshFocusSelector) : null)
      || rowPrimaryFocusTarget(focusRow)
      || document.querySelector("[data-list-title]");
    if (recovery instanceof HTMLElement) {
      focusTarget = recovery.querySelector("[data-list-retry], [data-list-sign-in]") || recovery;
      if (focusTarget === recovery) recovery.tabIndex = -1;
    }
    focusTarget?.focus({ preventScroll: true });
    listRefreshFocusMeetingIds = [];
    listRefreshShouldRestoreFocus = false;
    listRefreshFocusOrigin = null;
    listRefreshFocusSelector = "";
    return true;
  };

  const modalFocusTargets = (dialog) => Array.from(dialog.querySelectorAll(
    'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
  )).filter((element) => isUsableFocusTarget(element) && !element.matches(":disabled"));

  const trapModalFocus = (dialog, event, { cycleAll = false } = {}) => {
    if (event.key !== "Tab" || !dialog.open) return;
    const elements = modalFocusTargets(dialog);
    if (!elements.length) return;
    const current = elements.indexOf(document.activeElement);
    const next = event.shiftKey
      ? (current <= 0 ? elements.length - 1 : current - 1)
      : (current < 0 || current === elements.length - 1 ? 0 : current + 1);
    if (
      cycleAll ||
      (event.shiftKey && current <= 0) ||
      (!event.shiftKey && (current < 0 || current === elements.length - 1))
    ) {
      event.preventDefault();
      elements[next].focus({ preventScroll: true });
    }
  };

  const updateSelection = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const list = currentList();
    const toolbar = document.querySelector("[data-selection-toolbar]");
    const countLabel = document.querySelector("[data-selection-count]");
    const selectionToggle = document.querySelector("[data-selection-toggle]");
    const selectionToggleLabel = document.querySelector("[data-selection-toggle-label]");
    if (!list || !toolbar || !countLabel) return;
    const rows = selectedRows();
    const total = selectableRows().length;
    const allSelected = total > 0 && rows.length === total;
    const toolbarOwnedFocus = rows.length === 0
      && document.activeElement instanceof HTMLElement
      && toolbar.contains(document.activeElement);
    if (toolbarOwnedFocus) {
      (rowPrimaryFocusTarget(allRows()[0]) || document.querySelector("[data-list-title]"))
        ?.focus({ preventScroll: true });
    }
    selectedMeetingIds.clear();
    rows.forEach((row) => selectedMeetingIds.add(recordingRowIdentity(row)));
    countLabel.textContent = tr("list.selected_count", "Выбрано: {count}", { count: rows.length });
    toolbar.hidden = rows.length === 0;
    if (selectionToggle) {
      selectionToggle.checked = allSelected;
      selectionToggle.indeterminate = rows.length > 0 && !allSelected;
      selectionToggle.setAttribute(
        "aria-label",
        allSelected
          ? tr("list.deselect_all_aria", "Снять выбор со всех видимых встреч")
          : tr("list.select_all_aria", "Выбрать все видимые встречи"),
      );
    }
    if (selectionToggleLabel) {
      selectionToggleLabel.textContent = allSelected
        ? tr("list.deselect_all", "Снять выбор")
        : tr("list.select_all", "Выбрать все");
    }
    const clearButton = toolbar.querySelector("[data-clear-selection]");
    if (clearButton) clearButton.hidden = allSelected;
    allRows().forEach((row) => {
      const selected = row.querySelector("[data-meeting-select]")?.checked === true;
      row.classList.toggle("is-selected", selected);
    });
  };

  const reconcileMeetingSelection = () => {
    allRows().forEach((row) => {
      const checkbox = row.querySelector("[data-meeting-select]");
      if (checkbox) checkbox.checked = selectedMeetingIds.has(recordingRowIdentity(row));
    });
    updateSelection();
  };

  const scrubSessionMeetingMetadata = (neutralPath) => {
    const manualUploadWasOpen = scrubManualUploadPrivateState({ authorizationLost: true });
    const deleteDialogWasOpen = document.querySelector("[data-delete-dialog]")?.hasAttribute("open") === true;
    if (
      deleteDialogWasOpen
      || pendingDeleteRows.length
      || deleteReturnFocus
      || deleteReturnMeetingId
      || deleteFocusFallbackIds.length
    ) closeDeleteDialog({ restoreFocus: false });
    clearMeetingListAnnouncements();
    document.querySelector(".upcoming")?.remove();
    document.querySelector("[data-upload-activity-list]")?.replaceChildren();
    document.querySelector("#delete-feedback-region")?.replaceChildren();
    const search = document.querySelector("#meeting-search");
    if (search) search.value = "";
    clearMeetingHistoryCache();
    try {
      sessionStorage.removeItem("htmx-current-path-for-history");
    } catch {
      // The neutral URL still replaces the private query when storage is unavailable.
    }
    neutralizePrivateLocation(neutralPath);
    return manualUploadWasOpen || deleteDialogWasOpen;
  };

  const renderMeetingListRecovery = (kind, requestEvent = null) => {
    const authorizationLost = ["session", "workspace", "access"].includes(kind);
    if (authorizationLost) {
      meetingListRequestGeneration += 1;
      resetProcessingListProjectionState();
    }
    const target = document.querySelector("#meeting-list-region");
    if (!target) return;
    const copy = {
      offline: {
        title: tr("list.recovery.offline_title", "Нет подключения"),
        description: platformText(
          tr("list.recovery.offline_desc_mac", "Запись на Mac продолжает работать."),
          tr("list.recovery.offline_desc_win", "Запись в Windows продолжает работать."),
        ),
        action: tr("common.retry", "Повторить"),
      },
      service: {
        title: tr("list.recovery.service_title", "Не удалось загрузить встречи"),
        description: tr("list.recovery.service_desc", "Попробуйте еще раз."),
        action: tr("common.retry", "Повторить"),
      },
      session: {
        title: tr("list.recovery.session_title", "Нужно войти снова"),
        description: tr("list.recovery.session_desc", "Сессия завершилась."),
        action: tr("common.sign_in", "Войти"),
      },
      workspace: {
        title: tr("list.recovery.workspace_title", "Нужно выбрать пространство"),
        description: tr("list.recovery.workspace_desc", "Доступ к выбранному пространству больше не подтвержден."),
        action: tr("list.recovery.workspace_action", "Войти и выбрать пространство"),
      },
      access: {
        title: tr("list.recovery.access_title", "Нет доступа к встречам"),
        description: tr("list.recovery.access_desc", "Обратитесь к владельцу рабочего пространства."),
        action: null,
      },
    }[kind];
    if (!copy) return;
    const recovery = document.createElement("section");
    recovery.className = "list-recovery-state";
    recovery.setAttribute("role", "status");
    recovery.setAttribute("aria-live", "polite");
    const title = document.createElement("strong");
    title.textContent = copy.title;
    const description = document.createElement("span");
    description.textContent = copy.description;
    const listPath = location.pathname.startsWith("/desktop/")
      ? "/desktop/meetings"
      : "/meetings";
    recovery.append(title, description);
    if (copy.action) {
      const requiresSignIn = kind === "session" || kind === "workspace";
      const action = document.createElement(requiresSignIn ? "a" : "button");
      action.className = "button quiet list-recovery-action";
      action.textContent = copy.action;
      if (requiresSignIn) {
        action.href = `/login?next=${encodeURIComponent(listPath)}`;
        action.setAttribute("data-list-sign-in", "");
      } else {
        action.type = "button";
        action.setAttribute("data-list-retry", "");
      }
      recovery.append(action);
    }
    let manualUploadWasOpen = false;
    if (["session", "workspace", "access"].includes(kind)) {
      manualUploadWasOpen = scrubSessionMeetingMetadata(listPath);
      selectedMeetingIds.clear();
    } else {
      clearMeetingListAnnouncements();
    }
    target.removeAttribute("aria-busy");
    let loading = target.querySelector("[data-list-loading-state]");
    let current = target.querySelector("[data-list-current-content]");
    if (!loading || !current) {
      loading = document.createElement("div");
      loading.className = "list-loading-state";
      loading.setAttribute("data-list-loading-state", "");
      loading.setAttribute("role", "status");
      loading.setAttribute("aria-live", "polite");
      loading.hidden = true;
      loading.textContent = tr("list.loading", "Загружаем встречи…");
      current = document.createElement("div");
      current.setAttribute("data-list-current-content", "");
      target.replaceChildren(loading, current);
    }
    loading.hidden = true;
    current.hidden = false;
    current.replaceChildren(recovery);
    if (["offline", "service"].includes(kind)
      && localRecordingRows.some(localRecordingIsRenderable)) {
      const localHost = document.createElement("section");
      localHost.className = "list-card cabinet-card";
      localHost.setAttribute("aria-label", platformText(
        tr("list.local_heading_mac", "Записи на этом Mac"),
        tr("list.local_heading_pc", "Записи на этом компьютере"),
      ));
      const localNotice = document.createElement("p");
      localNotice.className = "muted";
      localNotice.textContent = platformText(
        tr("list.local_notice_mac", "Запись сохранена на этом Mac и останется здесь до повторной проверки списка."),
        tr("list.local_notice_pc", "Запись сохранена на этом компьютере и останется здесь до повторной проверки списка."),
      );
      localHost.append(localNotice);
      localHost.setAttribute("data-meeting-list", "");
      current.append(localHost);
      renderLocalRecordingRows();
    }
    const toolbar = document.querySelector("[data-selection-toolbar]");
    if (toolbar) toolbar.hidden = true;
    if (
      !restoreMeetingListRequestFocus(requestEvent, recovery, { force: authorizationLost })
      && !restoreListRefreshFocus(recovery, { force: authorizationLost })
      && manualUploadWasOpen
    ) {
      const focusTarget = recovery.querySelector("[data-list-retry], [data-list-sign-in]") || recovery;
      if (focusTarget === recovery) recovery.tabIndex = -1;
      focusTarget.focus({ preventScroll: true });
    }
    return recovery;
  };

  const showMeetingListLoading = () => {
    const target = document.querySelector("#meeting-list-region");
    const loading = target?.querySelector("[data-list-loading-state]");
    const current = target?.querySelector("[data-list-current-content]");
    if (!target || !loading || !current) return;
    target.setAttribute("aria-busy", "true");
    loading.hidden = false;
    if (document.activeElement instanceof HTMLElement
      && document.activeElement.closest("[data-list-retry]")) {
      loading.tabIndex = -1;
      loading.focus({ preventScroll: true });
    }
    const pendingLocalIds = new Set(localRecordingRows
      .filter(item => item.meetingId && pendingLocalRecordingHandoffs.has(item.meetingId))
      .map(item => item.id));
    const hasVisiblePendingHandoff = [...current.querySelectorAll("[data-graf-local-recording-row]")]
      .some(row => pendingLocalIds.has(row.dataset.grafLocalRecordingId));
    // A new search or filter keeps the current rows on screen (dimmed by CSS) instead of
    // swapping them for a skeleton: the list no longer flashes and its height does not jump.
    const hasCurrentRows = current.querySelectorAll("[data-meeting-row]").length > 0;
    current.hidden = !(hasVisiblePendingHandoff || hasCurrentRows);
    const toolbar = document.querySelector("[data-selection-toolbar]");
    if (toolbar) toolbar.hidden = true;
  };

  const requestTargetsMeetingList = (event) => {
    const source = event.detail?.elt || event.target;
    const target = event.detail?.target;
    return target?.id === "meeting-list-region" ||
      (source instanceof Element && Boolean(source.closest(".cabinet-list-controls, [data-list-retry]")));
  };

  const requestIsMeetingListProgressPoll = (event) => {
    const source = event.detail?.requestConfig?.elt || event.detail?.elt || event.target;
    return source instanceof Element && source.matches("[data-upload-progress-poll]");
  };

  const beginAuthoritativeMeetingListRequest = (event) => {
    const request = event.detail?.xhr;
    if (!request || typeof request !== "object" || authoritativeMeetingListRequests.has(request)) return;
    meetingListRequestGeneration += 1;
    resetProcessingListProjectionState();
    activeMeetingListRequests += 1;
    authoritativeMeetingListRequests.add(request);
    authoritativeMeetingListRequestGenerations.set(request, meetingListRequestGeneration);
  };

  const finishAuthoritativeMeetingListRequest = (event) => {
    const request = event.detail?.xhr;
    if (!request || !authoritativeMeetingListRequests.delete(request)) return;
    activeMeetingListRequests = Math.max(0, activeMeetingListRequests - 1);
  };

  const rememberProgressPollGeneration = (event) => {
    const request = event.detail?.xhr;
    if (request && typeof request === "object") {
      progressPollRequestGenerations.set(request, meetingListRequestGeneration);
    }
  };

  const rememberMeetingListRequestFocus = (event) => {
    const request = event.detail?.xhr;
    const active = document.activeElement;
    if (!request || typeof request !== "object") return;
    const previousSnapshot = meetingListRequestFocusRecoveries.get(request);
    if (
      previousSnapshot?.kind === "retry"
      && active instanceof HTMLElement
      && active.closest("[data-list-loading-state]")
    ) return;
    meetingListRequestFocusRecoveries.delete(request);
    if (!(active instanceof HTMLElement)) return;
    const row = active.closest("[data-meeting-row]");
    const meetingId = row?.dataset.meetingId || "";
    if (row && meetingId) {
      let selector = "";
      if (active !== row) {
        selector = [
          "[data-meeting-open]",
          "[data-meeting-select]",
          "[data-row-delete]",
          ".calendar-context-list-action",
        ].find((candidate) => active.matches(candidate)) || "";
        if (!selector) return;
      }
      meetingListRequestFocusRecoveries.set(request, {
        kind: "row",
        meetingIds: [meetingId],
        origin: active,
        selector,
      });
      return;
    }
    if (active.closest("[data-selection-toolbar]")) {
      const selector = [
        "[data-selection-toggle]",
        "[data-clear-selection]",
        "[data-selection-delete]",
      ].find((candidate) => active.matches(candidate)) || "";
      meetingListRequestFocusRecoveries.set(request, {
        kind: "toolbar",
        meetingIds: Array.from(selectedMeetingIds),
        origin: active,
        selector,
      });
      return;
    }
    if (active.closest("[data-list-retry]")) {
      meetingListRequestFocusRecoveries.set(request, {
        kind: "retry",
        meetingIds: [],
        origin: active,
        selector: "",
      });
    }
  };

  const restoreMeetingListRequestFocus = (event, recovery = null, { force = false } = {}) => {
    const request = event?.detail?.xhr;
    if (!request || typeof request !== "object") return false;
    const snapshot = meetingListRequestFocusRecoveries.get(request);
    if (!snapshot) return false;
    meetingListRequestFocusRecoveries.delete(request);
    const active = document.activeElement;
    const retryLoadingOwnsFocus = snapshot.kind === "retry"
      && active instanceof HTMLElement
      && Boolean(active.closest("[data-list-loading-state]"));
    const userMovedFocus = !force
      && isUsableFocusTarget(active)
      && active !== document.body
      && active !== document.documentElement
      && active !== snapshot.origin
      && !retryLoadingOwnsFocus;
    if (userMovedFocus) return false;
    let focusTarget = null;
    if (snapshot.kind === "toolbar") {
      const toolbar = document.querySelector("[data-selection-toolbar]");
      focusTarget = toolbar?.querySelector(
        snapshot.selector || "[data-selection-toggle], [data-clear-selection], [data-selection-delete]",
      );
      if (!isUsableFocusTarget(focusTarget)) focusTarget = null;
    } else {
      const row = snapshot.meetingIds
        .map((meetingId) => allRows().find((candidate) => candidate.dataset.meetingId === meetingId))
        .find(Boolean);
      focusTarget = row
        ? (snapshot.selector ? row.querySelector(snapshot.selector) : null)
          || rowPrimaryFocusTarget(row)
        : null;
    }
    if (recovery instanceof HTMLElement) {
      focusTarget = recovery.querySelector("[data-list-retry], [data-list-sign-in]") || recovery;
      if (focusTarget === recovery) recovery.tabIndex = -1;
    }
    focusTarget ||= document.querySelector("[data-list-title]");
    focusTarget?.focus({ preventScroll: true });
    return Boolean(focusTarget);
  };

  const progressPollIsStale = (event) => {
    const request = event.detail?.xhr;
    const startedAt = request && typeof request === "object"
      ? progressPollRequestGenerations.get(request)
      : undefined;
    return activeMeetingListRequests > 0
      || (startedAt !== undefined && startedAt !== meetingListRequestGeneration);
  };

  const authoritativeMeetingListRequestIsStale = (event) => {
    const request = event.detail?.xhr;
    const startedAt = request && typeof request === "object"
      ? authoritativeMeetingListRequestGenerations.get(request)
      : undefined;
    return startedAt !== undefined && startedAt !== meetingListRequestGeneration;
  };

  const authorizationRecoveryKind = (
    status,
    recoveryHeader = "",
    problemCode = "",
    unknownForbiddenMeansAccess = false,
  ) => {
    if (status === 401) return "session";
    if (status !== 403) return "";
    if (recoveryHeader === "reselect-space") return "workspace";
    if (problemCode === "auth_session_invalid") return "session";
    if (
      problemCode === "workspace_scope_denied"
      && (location.pathname.startsWith("/desktop/") || document.body?.dataset?.surfaceMode === "desktop_embedded")
    ) return "workspace";
    if (unknownForbiddenMeansAccess || accessLossProblemCodes.has(problemCode)) return "access";
    return "";
  };

  const responseProblemCode = async (response) => {
    try {
      const payload = await response.clone().json();
      return typeof payload.code === "string" ? payload.code : "";
    } catch {
      return "";
    }
  };

  const xhrProblemCode = (xhr) => {
    try {
      const payload = JSON.parse(xhr?.responseText || "{}");
      return typeof payload.code === "string" ? payload.code : "";
    } catch {
      return "";
    }
  };

  const isShareRequest = (source, target) => (
    (source instanceof Element && source.closest("[data-share-dialog-open]"))
    || (target instanceof Element && (
      target.id === "meeting-share-host" || target.closest("#meeting-share-host, [data-share-dialog]")
    ))
  );

  const meetingListAuthorizationRecoveryKind = (event) => {
    const xhr = event.detail?.xhr;
    const status = Number(xhr?.status || 0);
    if (status !== 401 && status !== 403) return "";
    return authorizationRecoveryKind(
      status,
      xhr?.getResponseHeader?.("X-GRAF-Cabinet-Recovery") || "",
      status === 403 ? xhrProblemCode(xhr) : "",
      true,
    );
  };

  const handleMeetingListRequestError = (event) => {
    if (!requestTargetsMeetingList(event)) return;
    const authorizationRecovery = meetingListAuthorizationRecoveryKind(event);
    const ignored = requestIsMeetingListProgressPoll(event)
      ? progressPollIsStale(event) || listInteractionIsActive()
      : authoritativeMeetingListRequestIsStale(event);
    finishAuthoritativeMeetingListRequest(event);
    if (authorizationRecovery) {
      const request = event.detail?.xhr;
      if (request && handledMeetingListAuthorizationRequests.has(request)) return;
      if (request && typeof request === "object") handledMeetingListAuthorizationRequests.add(request);
      rememberMeetingListRequestFocus(event);
      renderMeetingListRecovery(authorizationRecovery, event);
      return;
    }
    if (ignored) return;
    rememberMeetingListRequestFocus(event);
    const xhr = event.detail?.xhr;
    const status = Number(xhr?.status || 0);
    if (status >= 400 && status < 500 && status !== 401 && status !== 403) {
      meetingResultCountShouldAnnounce = false;
      meetingResultCountHadRefinement = false;
      const target = document.querySelector("#meeting-list-region");
      target?.removeAttribute("aria-busy");
      const loading = target?.querySelector("[data-list-loading-state]");
      const current = target?.querySelector("[data-list-current-content]");
      if (loading) loading.hidden = true;
      if (current) current.hidden = false;
      restoreMeetingListRequestFocus(event, current?.querySelector(".list-recovery-state"));
      restoreListRefreshFocus();
      return;
    }
    const kind = navigator.onLine ? "service" : "offline";
    renderMeetingListRecovery(kind, event);
  };

  const observeDetachedMeetingListRequest = (event) => {
    const request = event.detail?.xhr;
    const source = event.detail?.elt || event.target;
    if (
      !request
      || typeof request !== "object"
      || typeof request.addEventListener !== "function"
      || !(source instanceof Element)
      || observedDetachedMeetingListRequests.has(request)
    ) return;
    observedDetachedMeetingListRequests.add(request);
    request.addEventListener("readystatechange", () => {
      if (
        request.readyState !== 4
        || ![401, 403].includes(Number(request.status))
        || source.isConnected !== false
      ) return;
      handleMeetingListRequestError(event);
    });
  };

  const captureDeletionFocusFallback = (rows) => {
    const orderedRows = allRows();
    const deletingIds = new Set(rows.map(recordingRowIdentity));
    const anchorRow = orderedRows.find((row) => recordingRowIdentity(row) === deleteReturnMeetingId)
      || rows[0];
    const anchorIndex = orderedRows.indexOf(anchorRow);
    const nextRow = orderedRows.slice(anchorIndex + 1).find(
      (row) => !deletingIds.has(recordingRowIdentity(row)),
    );
    const previousRow = orderedRows.slice(0, Math.max(anchorIndex, 0)).reverse().find(
      (row) => !deletingIds.has(recordingRowIdentity(row)),
    );
    deleteFocusFallbackIds = [nextRow, previousRow].filter(Boolean).map(recordingRowIdentity);
  };

  const openDeleteDialog = (rows) => {
    const dialog = document.querySelector("[data-delete-dialog]");
    if (!dialog) return;
    const title = dialog.querySelector("[data-delete-title]");
    const count = dialog.querySelector("[data-delete-count]");
    const error = dialog.querySelector("[data-delete-error]");
    deleteReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    deleteReturnMeetingId = deleteReturnFocus?.closest("[data-meeting-row]")
      ? recordingRowIdentity(deleteReturnFocus.closest("[data-meeting-row]")) : "";
    pendingDeleteRows = rows.filter(Boolean);
    if (!pendingDeleteRows.length) return;
    pendingDeleteSelection = pendingDeleteRows.map((row) => {
      if (row.hasAttribute("data-graf-local-recording-row")) {
        const localId = row.dataset.grafLocalRecordingId || "";
        const localItem = localRecordingRows.find(item => item.id === localId);
        return {
          row,
          kind: "local",
          localId,
          meetingId: "",
          confirmedLocalOnly: localItem?.deletionIsLocalOnly === true,
        };
      }
      return {
        row,
        kind: "server",
        localId: "",
        meetingId: row.dataset.meetingId || "",
        confirmedLocalOnly: false,
      };
    });
    captureDeletionFocusFallback(pendingDeleteRows);
    document.querySelector("#delete-feedback-region")?.replaceChildren();
    if (error) error.hidden = true;
    if (title) title.textContent = pendingDeleteSelection.length === 1 ? dialog.dataset.titleOne : dialog.dataset.titleMany;
    if (count) {
      const localCount = pendingDeleteSelection.filter(entry => entry.kind === "local" && entry.confirmedLocalOnly).length;
      count.textContent = deletingLabel(pendingDeleteSelection.length)
        + (localCount
          ? " " + platformText(
              tr("list.delete_local_only_mac", "Только на этом Mac: {count}.", { count: localCount }),
              tr("list.delete_local_only_pc", "Только на этом компьютере: {count}.", { count: localCount }),
            ) + (localCount === pendingDeleteSelection.length ? " " + tr("list.delete_never_uploaded", "Эти записи еще не отправлялись на сервер.") : "")
          : "")
        + (localCount < pendingDeleteSelection.length
          ? " " + tr("list.delete_on_server", "На сервере или ожидают его подтверждения: {count}.", { count: pendingDeleteSelection.length - localCount })
          : "");
    }
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    dialog.querySelector("[data-delete-cancel]")?.focus({ preventScroll: true });
  };

  const closeDeleteDialog = ({ restoreFocus = true } = {}) => {
    const dialog = document.querySelector("[data-delete-dialog]");
    pendingDeleteRows = [];
    pendingDeleteSelection = [];
    if (!dialog) return;
    if (typeof dialog.close === "function") dialog.close();
    else dialog.removeAttribute("open");
    const currentReturnRow = allRows().find((row) => recordingRowIdentity(row) === deleteReturnMeetingId);
    const rowDeleteControl = deleteReturnFocus?.matches("[data-meeting-select]")
      ? currentReturnRow?.querySelector("[data-meeting-select]")
      : currentReturnRow?.querySelector("[data-row-delete]") || rowPrimaryFocusTarget(currentReturnRow);
    const fallbackRow = deleteFocusFallbackIds
      .map((meetingId) => allRows().find((row) => recordingRowIdentity(row) === meetingId))
      .find(Boolean);
    const fallbackControl = rowPrimaryFocusTarget(fallbackRow);
    const returnControl = isUsableFocusTarget(deleteReturnFocus)
      ? deleteReturnFocus
      : isUsableFocusTarget(rowDeleteControl) ? rowDeleteControl : null;
    if (restoreFocus && returnControl) {
      returnControl.focus({ preventScroll: true });
    } else if (restoreFocus && fallbackControl) {
      fallbackControl.focus({ preventScroll: true });
    } else if (restoreFocus) {
      document.querySelector("[data-list-title]")?.focus({ preventScroll: true });
    }
    deleteReturnFocus = null;
    deleteReturnMeetingId = "";
    deleteFocusFallbackIds = [];
  };

  const submitDeletionForm = async (form) => {
    const headers = {
      "HX-Request": "true"
    };
    if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
    const response = await fetch(form.action, {
      method: "POST",
      body: new FormData(form),
      credentials: "same-origin",
      headers
    });
    const problemCode = [403, 404].includes(response.status)
      ? await responseProblemCode(response)
      : "";
    if (response.status === 404 && problemCode === "meeting_not_found") return "missing";
    const recoveryKind = authorizationRecoveryKind(
      response.status,
      response.headers.get("X-GRAF-Cabinet-Recovery") || "",
      problemCode,
    );
    if (recoveryKind) return recoveryKind;
    if (!response.ok) throw new Error("deletion_request_failed");
    return "";
  };

  const requestMeetingListRefresh = ({ focusMeetingIds = [], restoreFocus = false } = {}) => {
    const form = document.querySelector(".cabinet-list-controls");
    if (!(form instanceof HTMLFormElement)) return false;
    listRefreshFocusMeetingIds = focusMeetingIds.filter(Boolean);
    listRefreshShouldRestoreFocus = restoreFocus;
    const active = document.activeElement;
    listRefreshFocusOrigin = restoreFocus && active instanceof HTMLElement ? active : null;
    const focusRow = active instanceof HTMLElement ? active.closest("[data-meeting-row]") : null;
    listRefreshFocusSelector = restoreFocus && focusRow
      ? ["[data-meeting-open]", "[data-meeting-select]", "[data-row-delete]", ".calendar-context-list-action"]
        .find((selector) => active.matches(selector)) || ""
      : "";
    form.requestSubmit();
    return true;
  };

  const syncMeetingListRefinementState = (form) => {
    const status = form?.querySelector("#meeting-status");
    const access = form?.querySelector("#meeting-access");
    const search = form?.querySelector("#meeting-search");
    const sort = form?.querySelector("#meeting-sort");
    const filterDisclosure = form?.querySelector("[data-filter-disclosure]");
    const reset = form?.querySelector("[data-filter-reset]");
    const activeFilterCount = Number(Boolean(status?.value)) + Number(Boolean(access?.value));
    filterDisclosure?.classList.toggle("is-active", activeFilterCount > 0);
    const filterSummary = filterDisclosure?.querySelector("summary");
    const visibleFilterLabel = filterSummary?.querySelector(".cabinet-control-label");
    const filterLabel = activeFilterCount > 0
      ? tr("list.filters_count", "Фильтры: {count}", { count: activeFilterCount })
      : tr("list.filters", "Фильтры");
    if (filterSummary) filterSummary.setAttribute("aria-label", filterLabel);
    if (visibleFilterLabel) visibleFilterLabel.textContent = filterLabel;
    if (reset) reset.hidden = !(search?.value.trim() || activeFilterCount > 0);
    const sortLabel = sort?.selectedOptions[0]?.textContent?.trim();
    if (sortLabel) {
      const visibleSortLabel = form?.querySelector("[data-sort-disclosure] .cabinet-control-label");
      if (visibleSortLabel) visibleSortLabel.textContent = sortLabel;
      form?.querySelector("[data-sort-disclosure] > summary")
        ?.setAttribute("aria-label", tr("list.sort_aria", "Сортировка: {label}", { label: sortLabel }));
    }
  };

  const initMeetingList = () => {
    if (!currentList() || document.body.dataset.cabinetMeetingListReady === "true") {
      updateSelection();
      return;
    }
    document.body.dataset.cabinetMeetingListReady = "true";
    const deleteDialog = document.querySelector("[data-delete-dialog]");
    deleteDialog?.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeDeleteDialog();
    });
    document.body.addEventListener("htmx:beforeRequest", (event) => {
      const isProgressPoll = requestIsMeetingListProgressPoll(event);
      if (isProgressPoll) {
        if (activeMeetingListRequests > 0 || listInteractionIsActive()) {
          event.preventDefault();
          return;
        }
        observeDetachedMeetingListRequest(event);
        rememberProgressPollGeneration(event);
        rememberMeetingListRequestFocus(event);
        return;
      }
      if (requestTargetsMeetingList(event)) {
        beginAuthoritativeMeetingListRequest(event);
        observeDetachedMeetingListRequest(event);
        rememberMeetingListRequestFocus(event);
        const triggeringEvent = event.detail?.requestConfig?.triggeringEvent;
        const triggeringTarget = triggeringEvent?.target;
        const refinementSelector = "#meeting-search, #meeting-status, #meeting-access, [data-filter-reset]";
        const requestShouldAnnounce = (
          triggeringTarget instanceof Element
          && Boolean(triggeringTarget.closest(refinementSelector))
        ) || (
          triggeringEvent?.type === "submit"
          && document.activeElement instanceof Element
          && Boolean(document.activeElement.closest(refinementSelector))
        );
        if (requestShouldAnnounce) {
          meetingResultCountShouldAnnounce = true;
          meetingResultCountHadRefinement ||= Boolean(
            document.querySelector("[data-meeting-result-count]"),
          );
        }
        showMeetingListLoading();
      }
    });
    document.body.addEventListener("htmx:beforeSwap", (event) => {
      if (!requestTargetsMeetingList(event)) return;
      if (meetingListAuthorizationRecoveryKind(event)) return;
      const staleProgressPoll = requestIsMeetingListProgressPoll(event)
        && (progressPollIsStale(event) || listInteractionIsActive());
      const staleAuthoritativeRequest = !requestIsMeetingListProgressPoll(event)
        && authoritativeMeetingListRequestIsStale(event);
      if (staleProgressPoll || staleAuthoritativeRequest) {
        event.preventDefault();
        if (event.detail) event.detail.shouldSwap = false;
        return;
      }
      meetingListRequestGeneration += 1;
      resetProcessingListProjectionState({
        preserveSnapshots: requestIsMeetingListProgressPoll(event),
      });
      rememberMeetingListRequestFocus(event);
    });
    document.body.addEventListener("htmx:afterRequest", finishAuthoritativeMeetingListRequest);
    document.body.addEventListener("htmx:sendError", handleMeetingListRequestError);
    document.body.addEventListener("htmx:timeout", handleMeetingListRequestError);
    document.body.addEventListener("htmx:responseError", handleMeetingListRequestError);
    document.body.addEventListener("change", (event) => {
      if (event.target.closest("[data-meeting-select]")) updateSelection();
    });
    document.body.addEventListener("click", async (event) => {
      const reset = event.target.closest("[data-filter-reset]");
      if (reset) {
        event.preventDefault();
        const form = reset.closest("form") || document.querySelector(".cabinet-list-controls");
        if (!(form instanceof HTMLFormElement)) return;
        const search = form.querySelector("#meeting-search");
        const status = form.querySelector("#meeting-status");
        const access = form.querySelector("#meeting-access");
        if (search) search.value = "";
        if (status) status.value = "";
        if (access) access.value = "";
        syncMeetingListRefinementState(form);
        requestMeetingListRefresh({ restoreFocus: true });
        return;
      }
      if (event.target.closest("[data-list-retry]")) {
        const form = document.querySelector(".cabinet-list-controls");
        if (form instanceof HTMLFormElement) {
          form.requestSubmit();
        }
        return;
      }
      const deleteButton = event.target.closest("[data-row-delete]");
      if (deleteButton) {
        openDeleteDialog([deleteButton.closest("[data-meeting-row]")]);
        return;
      }
      if (event.target.closest("[data-selection-delete]")) {
        openDeleteDialog(selectedRows());
        return;
      }
      if (event.target.closest("[data-clear-selection]")) {
        const returnRow = selectedRows()[0];
        allRows().forEach((row) => {
          const checkbox = row.querySelector("[data-meeting-select]");
          if (checkbox) checkbox.checked = false;
        });
        updateSelection();
        ((returnRow?.isConnected ? rowPrimaryFocusTarget(returnRow) : null)
          || document.querySelector("[data-list-title]"))?.focus({ preventScroll: true });
        return;
      }
      if (event.target.closest("[data-delete-cancel]")) {
        closeDeleteDialog();
        return;
      }
      const selectionToggle = event.target.closest("[data-selection-toggle]");
      if (selectionToggle) {
        const rows = selectableRows();
        const shouldSelectAll = selectedRows().length !== rows.length;
        rows.forEach((row) => {
          const checkbox = row.querySelector("[data-meeting-select]");
          if (checkbox) checkbox.checked = shouldSelectAll;
        });
        updateSelection();
        if (!shouldSelectAll) {
          (rowPrimaryFocusTarget(rows[0]) || document.querySelector("[data-list-title]"))
            ?.focus({ preventScroll: true });
        }
        return;
      }
      const confirm = event.target.closest("[data-delete-confirm]");
      if (confirm) {
        if (!pendingDeleteRows.length) return;
        const dialog = document.querySelector("[data-delete-dialog]");
        const error = dialog?.querySelector("[data-delete-error]");
        if (error) error.hidden = true;
        document.querySelector("#delete-feedback-region")?.replaceChildren();
        confirm.disabled = true;
        confirm.textContent = tr("common.deleting", "Удаляем…");
        const selection = [...pendingDeleteSelection];
        const localOnlyScopeChanged = selection.some((entry) => {
          if (entry.kind !== "local" || !entry.confirmedLocalOnly) return false;
          const current = localRecordingRows.find(item => item.id === entry.localId);
          return !current || current.deletionIsLocalOnly !== true || Boolean(current.meetingId);
        });
        if (localOnlyScopeChanged) {
          confirm.disabled = false;
          confirm.textContent = tr("common.delete", "Удалить");
          const scopeMessage = tr("list.delete_scope_changed", "Одна из локальных записей начала отправляться на сервер, поэтому область удаления изменилась. Удаление не выполнено — проверьте список и выберите записи заново.");
          closeDeleteDialog();
          announceDeletionResult(scopeMessage);
          publishDeletionFeedback(scopeMessage, "warning");
          requestMeetingListRefresh({ restoreFocus: true });
          updateSelection();
          return;
        }
        const bridgeVersion = window.GRAFRecordingDeletionBridgeVersion;
        const hasBridge = supportsRecordingDeletionBridge()
          && Boolean(window.webkit?.messageHandlers?.grafLocalRecording);
        if (selection.some(entry => entry.kind === "local") && !hasBridge) {
          confirm.disabled = false;
          confirm.textContent = tr("common.delete", "Удалить");
          if (error) { error.textContent = tr("list.delete_update_app", "Для удаления локальных записей обновите приложение GRAF."); error.hidden = false; }
          return;
        }
        if (selection.some(entry => entry.confirmedLocalOnly) && bridgeVersion !== 2) {
          confirm.disabled = false;
          confirm.textContent = tr("common.delete", "Удалить");
          if (error) { error.textContent = tr("list.delete_update_app_scope", "Для удаления локальных записей с проверкой области обновите приложение GRAF."); error.hidden = false; }
          return;
        }
        if (hasBridge) {
          if (selection.length > 100) {
            confirm.disabled = false;
            confirm.textContent = tr("common.delete", "Удалить");
            if (error) { error.textContent = tr("list.delete_max_100", "Выберите не более 100 записей."); error.hidden = false; }
            return;
          }
          const result = await requestNativeDeletion(selection);
          confirm.disabled = false;
          confirm.textContent = tr("common.delete", "Удалить");
          closeDeleteDialog();
          if (result.saved) {
            const message = tr("list.delete_native_summary", "Удалено из списка: {accepted}. Ожидают подтверждения: {pending}. Отклонено: {rejected}.", {
              accepted: result.accepted,
              pending: result.pending,
              rejected: result.rejected,
            });
            announceDeletionResult(message);
            if (result.pending || result.rejected) publishDeletionFeedback(message + " " + tr("list.delete_cleanup_hint", "Состояние очистки доступно в разделе «Удаления»."), "warning");
            if (result.accepted === selection.length) {
              selection.forEach(entry => { selectedMeetingIds.delete(recordingRowIdentity(entry.row)); entry.row.remove(); });
            }
            updateMixedResultCount();
            if (!document.activeElement || document.activeElement === document.body) {
              (rowPrimaryFocusTarget(allRows()[0]) || document.querySelector("[data-list-title]"))?.focus({preventScroll: true});
            }
            requestMeetingListRefresh({ restoreFocus: true });
          } else if (result.scopeChanged) {
            const scopeMessage = tr("list.delete_scope_changed", "Одна из локальных записей начала отправляться на сервер, поэтому область удаления изменилась. Удаление не выполнено — проверьте список и выберите записи заново.");
            announceDeletionResult(scopeMessage);
            publishDeletionFeedback(scopeMessage, "warning");
            requestMeetingListRefresh({ restoreFocus: true });
          } else {
            publishDeletionFeedback(result.unknown
              ? tr("list.delete_app_timeout", "Ответ приложения пока не получен. Проверьте раздел «Удаления» перед повторной попыткой.")
              : tr("list.delete_save_failed", "Не удалось сохранить запрос удаления. Повторите попытку."), "error");
          }
          updateSelection();
          return;
        }
        const failedRows = [];
        let deletedCount = 0;
        let missingCount = 0;
        for (const row of pendingDeleteRows) {
          const form = row.querySelector("[data-row-delete-form]");
          if (!form) {
            failedRows.push(row);
            continue;
          }
          try {
            const deletionResult = await submitDeletionForm(form);
            if (deletionResult === "missing") {
              selectedMeetingIds.delete(row.dataset.meetingId);
              revokeManualUploadMeeting(row.dataset.meetingId);
              row.replaceChildren();
              row.removeAttribute("data-meeting-id");
              row.remove();
              missingCount += 1;
              continue;
            }
            if (deletionResult) {
              closeDeleteDialog({ restoreFocus: false });
              renderMeetingListRecovery(deletionResult);
              return;
            }
            const checkbox = row.querySelector("[data-meeting-select]");
            if (checkbox) checkbox.checked = false;
            revokeManualUploadMeeting(row.dataset.meetingId);
            row.remove();
            deletedCount += 1;
          } catch (_err) {
            failedRows.push(row);
          }
        }
        confirm.disabled = false;
        confirm.textContent = tr("common.delete", "Удалить");
        updateSelection();
        if (failedRows.length && error) {
          const failures = failedRows.length;
          const failureMessage = tr("list.delete_partial_failed", "Не удалось удалить {count} {unit}. Попробуйте еще раз.", {
            count: failures,
            unit: trPlural(failures, ["запись", "записи", "записей"], ["recording", "recordings"]),
          });
          error.textContent = failureMessage;
          error.hidden = false;
          pendingDeleteRows = failedRows;
          pendingDeleteSelection = pendingDeleteSelection.filter(entry => failedRows.includes(entry.row));
          confirm.textContent = tr("common.retry", "Повторить");
          publishDeletionFeedback(failureMessage, "error");
          if (deletedCount + missingCount > 0) requestMeetingListRefresh();
          return;
        }
        if (deletedCount > 0) {
          const message = deletedCount === 1
            ? tr("list.delete_one_done", "Запись удалена из списка.")
            : tr("list.delete_many_done", "{deleted_verb} {count} {unit} из списка.", {
                deleted_verb: trPlural(deletedCount, ["Удалена", "Удалено", "Удалено"], ["Removed", "Removed"]),
                count: deletedCount,
                unit: trPlural(deletedCount, ["запись", "записи", "записей"], ["recording", "recordings"]),
              });
          announceDeletionResult(message);
        } else if (missingCount > 0) {
          announceDeletionResult(tr("list.delete_missing_done", "Встреча больше недоступна. Список обновлен."));
        }
        const refreshFocusMeetingIds = [...deleteFocusFallbackIds];
        closeDeleteDialog({ restoreFocus: false });
        if (deletedCount + missingCount > 0 && requestMeetingListRefresh({
          focusMeetingIds: refreshFocusMeetingIds,
          restoreFocus: true,
        })) return;
        document.querySelector("[data-list-title]")?.focus({ preventScroll: true });
        return;
      }
      const row = event.target.closest("[data-meeting-row]");
      if (!row || event.target.closest("a,button,input,.row-select-hit")) return;
      const primaryLink = row.querySelector("[data-meeting-open]");
      primaryLink?.click();
    });
    reconcileMeetingSelection();
  };

  const initListDisclosures = () => {
    const form = document.querySelector(".cabinet-list-controls");
    if (form && form.dataset.refinementReady !== "true") {
      form.dataset.refinementReady = "true";
      const syncRefinementState = () => syncMeetingListRefinementState(form);
      form.addEventListener("input", syncRefinementState);
      form.addEventListener("change", syncRefinementState);
      syncRefinementState();
    }
    document.querySelectorAll("[data-filter-disclosure], [data-sort-disclosure]").forEach((details) => {
      if (details.dataset.disclosureReady === "true") return;
      details.dataset.disclosureReady = "true";
      let keyboardBrowsing = false;
      details.addEventListener("toggle", () => {
        if (!details.open) {
          keyboardBrowsing = false;
          return;
        }
        document.querySelectorAll("[data-filter-disclosure], [data-sort-disclosure]").forEach((peer) => {
          if (peer !== details) peer.open = false;
        });
      });
      if (details.hasAttribute("data-sort-disclosure")) {
        details.addEventListener("pointerdown", () => {
          keyboardBrowsing = false;
        });
        details.addEventListener("focusout", () => {
          keyboardBrowsing = false;
        });
        details.addEventListener("keydown", (event) => {
          if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].includes(event.key)
            || (event.key.length === 1 && event.key !== " " && !event.metaKey && !event.ctrlKey && !event.altKey)) {
            keyboardBrowsing = true;
          } else if (event.key === "Enter" || event.key === " ") {
            if (event.key === "Enter" && keyboardBrowsing && details.open && event.target instanceof HTMLSelectElement) {
              const hadFocus = details.contains(document.activeElement);
              details.open = false;
              if (hadFocus) details.querySelector("summary")?.focus({ preventScroll: true });
            }
            keyboardBrowsing = false;
          }
        });
        details.addEventListener("keyup", (event) => {
          if (event.key === "Enter" || event.key === "Tab") {
            keyboardBrowsing = false;
          }
        });
        details.addEventListener("change", (event) => {
          if (keyboardBrowsing && event.target instanceof HTMLSelectElement) return;
          keyboardBrowsing = false;
          const hadFocus = details.contains(document.activeElement);
          details.open = false;
          if (hadFocus) details.querySelector("summary")?.focus({ preventScroll: true });
        });
      }
    });
    if (document.body.dataset.listDisclosureDismissReady !== "true") {
      document.body.dataset.listDisclosureDismissReady = "true";
      document.body.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog[open]")) return;
        const details = event.target instanceof Element
          ? event.target.closest("[data-filter-disclosure], [data-sort-disclosure]")
          : null;
        const openDisclosure = details?.open
          ? details
          : document.querySelector("[data-filter-disclosure][open], [data-sort-disclosure][open]");
        if (!openDisclosure) return;
        // Mark the key as handled so the sidebar does not fold on the same press.
        event.preventDefault();
        event.stopPropagation();
        const hadFocus = openDisclosure.contains(document.activeElement);
        openDisclosure.open = false;
        if (hadFocus) openDisclosure.querySelector("summary")?.focus({ preventScroll: true });
      });
      document.body.addEventListener("click", (event) => {
        if (!(event.target instanceof Element)) return;
        const filterChoice = event.target.closest("[data-filter-choice]");
        if (filterChoice instanceof HTMLButtonElement) {
          const selectId = filterChoice.dataset.targetSelect;
          const select = selectId ? document.getElementById(selectId) : null;
          if (select instanceof HTMLSelectElement) {
            select.value = filterChoice.dataset.value || "";
            filterChoice.closest(".krisp-menu-group")?.querySelectorAll("[data-filter-choice]").forEach((btn) => {
              btn.classList.toggle("is-selected", btn === filterChoice);
            });
            select.dispatchEvent(new Event("change", { bubbles: true }));
          }
          const details = filterChoice.closest("details");
          if (details) details.open = false;
          return;
        }
        const sortChoice = event.target.closest("[data-sort-choice]");
        if (sortChoice instanceof HTMLButtonElement) {
          const select = document.getElementById("meeting-sort");
          if (select instanceof HTMLSelectElement) {
            select.value = sortChoice.dataset.value || "started_desc";
            sortChoice.closest("[data-sort-disclosure]")?.querySelectorAll("[data-sort-choice]").forEach((btn) => {
              btn.classList.toggle("is-selected", btn === sortChoice);
            });
            select.dispatchEvent(new Event("change", { bubbles: true }));
          }
          const details = sortChoice.closest("details");
          if (details) details.open = false;
          return;
        }
        if (event.target.closest("[data-filter-disclosure], [data-sort-disclosure]")) return;
        document.querySelectorAll("[data-filter-disclosure][open], [data-sort-disclosure][open]").forEach((details) => {
          details.open = false;
        });
      });
    }
  };


  // Автоподгрузка списка: когда конец виден, сама запрашивает следующую порцию.
  // Без скрипта или после ошибки остается обычная ссылка «Показать еще».
  const initMeetingListAutoLoad = () => {
    if (document.body.dataset.meetingListAutoLoadReady !== "true") {
      document.body.dataset.meetingListAutoLoadReady = "true";
      document.body.addEventListener("htmx:afterSettle", () => initMeetingListAutoLoad());
    }
    const link = document.querySelector("[data-meeting-list-more-link]");
    const more = link?.closest("[data-meeting-list-more]");
    if (!link || !more || more.hasAttribute("data-meeting-list-more-armed")) return;
    if (!("IntersectionObserver" in window) || typeof window.htmx?.ajax !== "function") return;
    more.setAttribute("data-meeting-list-more-armed", "");
    const url = new URL(link.href, window.location.href);
    url.hash = "";
    const observer = new IntersectionObserver((entries) => {
      if (!entries.some(entry => entry.isIntersecting) || more.dataset.loading === "true") return;
      more.dataset.loading = "true";
      observer.disconnect();
      const scroller = document.querySelector(".cabinet-main");
      const prevScrollTop = scroller ? scroller.scrollTop : window.scrollY;
      window.htmx.ajax("GET", url.pathname + url.search, {
        target: "#meeting-list-region",
        select: "#meeting-list-region",
        swap: "outerHTML show:none",
      }).then(() => {
        if (scroller) scroller.scrollTop = prevScrollTop;
        else window.scrollTo(window.scrollX, prevScrollTop);
      }).catch(() => {
        more.removeAttribute("data-meeting-list-more-armed");
        more.dataset.loading = "false";
      });
    }, { rootMargin: "0px 0px 400px 0px" });
    observer.observe(more);
  };
  const initCodeForms = () => {
    document.querySelectorAll("[data-code-form]").forEach((form) => {
      if (form.dataset.codeReady === "true") return;
      form.dataset.codeReady = "true";
      const slots = Array.from(form.querySelectorAll("[data-code-slot]"));
      const hidden = form.querySelector("[data-code-hidden]");
      if (slots.length !== 6 || !hidden) return;
      hidden.disabled = false;
      let submitted = false;
      const sanitize = (value) => String(value || "").replace(/\D/g, "").slice(0, 6);
      const sync = () => {
        hidden.value = slots.map((slot) => slot.value).join("");
      };
      const isComplete = () => slots.every((slot) => /^\d$/.test(slot.value));
      const focusSlot = (index) => slots[Math.max(0, Math.min(index, slots.length - 1))]?.focus();
      const maybeSubmit = () => {
        if (submitted || !isComplete()) return;
        sync();
        submitted = true;
        if (form.requestSubmit) {
          form.requestSubmit();
        } else {
          form.submit();
        }
      };
      const fillFromStart = (value) => {
        const digits = sanitize(value);
        const commit = () => {
          slots.forEach((slot, index) => { slot.value = digits[index] || ""; });
          sync();
          focusSlot(Math.min(digits.length, slots.length - 1));
          maybeSubmit();
        };
        commit();
        window.setTimeout(commit, 0);
      };
      slots.forEach((slot, index) => {
        slot.addEventListener("focus", () => {
          if (typeof slot.select === "function") slot.select();
        });
        slot.addEventListener("mouseup", (event) => {
          if (slot.value && typeof event.preventDefault === "function") event.preventDefault();
        });
        slot.addEventListener("input", () => {
          const digits = sanitize(slot.value);
          if (digits.length > 1) {
            fillFromStart(digits);
            return;
          }
          const commit = () => {
            slot.value = digits;
            sync();
            if (digits && slots[index + 1]) focusSlot(index + 1);
            maybeSubmit();
          };
          commit();
          window.setTimeout(commit, 0);
        });
        slot.addEventListener("keydown", (event) => {
          if (event.key === "Backspace") {
            event.preventDefault();
            if (slot.value) slot.value = "";
            else if (slots[index - 1]) {
              slots[index - 1].value = "";
              focusSlot(index - 1);
            }
            sync();
            return;
          }
          if (event.key === "Delete") {
            event.preventDefault();
            slot.value = "";
            sync();
            return;
          }
          if (event.key === "ArrowLeft") {
            event.preventDefault();
            focusSlot(index - 1);
          } else if (event.key === "ArrowRight") {
            event.preventDefault();
            focusSlot(index + 1);
          } else if (event.key === "Home") {
            event.preventDefault();
            focusSlot(0);
          } else if (event.key === "End") {
            event.preventDefault();
            focusSlot(slots.length - 1);
          }
        });
        slot.addEventListener("paste", (event) => {
          const pasted = event.clipboardData?.getData("text") || window.clipboardData?.getData("Text") || "";
          const digits = sanitize(pasted);
          if (!digits) return;
          event.preventDefault();
          fillFromStart(digits);
        });
      });
      form.addEventListener("submit", (event) => {
        sync();
        if (!isComplete()) {
          event.preventDefault();
          submitted = false;
          focusSlot(slots.findIndex((slot) => !/^\d$/.test(slot.value)));
          return;
        }
        submitted = true;
      });
      slots[0]?.focus();
    });
  };

  const initOutcomeFocus = () => {
    const outcome = document.querySelector("[data-outcome-focus]:not([data-outcome-focused])");
    if (!outcome) return;
    outcome.dataset.outcomeFocused = "true";
    outcome.focus();
  };

  const initBillingFocus = () => {
    const page = document.querySelector("main.billing-page");
    if (!page || page.dataset.focusReady === "true") return;
    page.dataset.focusReady = "true";
    if (window.location.hash || (document.activeElement && document.activeElement !== document.body)) return;
    const target = page.querySelector('[role="alert"]:not([hidden])') || page.querySelector("h1");
    if (!target) return;
    target.tabIndex = -1;
    target.focus();
  };

  // A tab-local display preference, never payment authority or offer acceptance.
  const billingRenewalPreferenceKey = (root = document) => {
    const scope = ["graf-time-user", "graf-workspace", "graf-time-session"].map(name =>
      root.querySelector(`meta[name="${name}"]`)?.content || "");
    return scope.every(Boolean) ? `graf-checkout-renewal:${scope.join(":")}` : null;
  };
  let billingRenewalPreference = null;

  const renderBillingRenewalChoice = (page, enabled) => {
    page.querySelectorAll("[data-billing-renewal-on], [data-billing-next-attempt]")
      .forEach(element => { element.hidden = !enabled; });
    page.querySelectorAll("[data-billing-renewal-off]")
      .forEach(element => { element.hidden = enabled; });
    const label = page.querySelector("[data-billing-renewal-label]");
    if (label) label.textContent = tr("billing.auto_renewal", "Автопродление");
    const nextLabel = page.querySelector("[data-billing-next-label]");
    if (nextLabel) nextLabel.textContent = tr("billing.next_charge", "Следующее списание");
  };

  const initBillingRenewalChoice = () => {
    const page = document.querySelector("main.billing-checkout-page");
    if (!page) return;
    const checkbox = page.querySelector('input[name="recurring_consent"]');
    const key = billingRenewalPreferenceKey();
    let enabled = checkbox?.checked ?? true;
    if (checkbox?.dataset.renewalReady && checkbox.dataset.renewalScope !== (key || "")) {
      enabled = checkbox.defaultChecked;
    }
    if (!key || billingRenewalPreference?.key !== key) billingRenewalPreference = null;
    if (billingRenewalPreference) enabled = billingRenewalPreference.enabled;
    else if (key) {
      try {
        const saved = sessionStorage.getItem(key);
        if (saved === "true" || saved === "false") enabled = saved === "true";
      } catch (_) { /* The current native checkbox remains usable without storage. */ }
    }
    if (key) billingRenewalPreference = { key, enabled };
    if (checkbox) {
      checkbox.checked = enabled;
      checkbox.dataset.renewalScope = key || "";
      if (checkbox.dataset.renewalReady !== "true") {
        checkbox.dataset.renewalReady = "true";
        checkbox.addEventListener("change", () => {
          const currentKey = billingRenewalPreferenceKey();
          billingRenewalPreference = currentKey ? { key: currentKey, enabled: checkbox.checked } : null;
          if (currentKey) {
            try { sessionStorage.setItem(currentKey, String(checkbox.checked)); } catch (_) { /* Optional storage. */ }
          }
          renderBillingRenewalChoice(page, checkbox.checked);
        });
      }
    }
    renderBillingRenewalChoice(page, enabled);
  };

  let billingPreviewRequest = null;
  const finishBillingPreview = (state, failed = false) => {
    if (billingPreviewRequest !== state) return;
    billingPreviewRequest = null;
    if (!state.page.isConnected) return;
    state.page.removeAttribute("aria-busy");
    state.page.dataset.billingPreviewState = failed ? "recovery" : "ready";
    state.controls.forEach(([control, disabled]) => { control.disabled = disabled; });
    if (!failed) return;
    state.page.querySelectorAll('form[action="/billing/checkout/start"] button')
      .forEach(button => { button.disabled = true; });
    const status = state.page.querySelector("[data-billing-preview-status]");
    if (status) {
      status.hidden = false;
      status.setAttribute("role", "alert");
      status.textContent = [401, 403].includes(state.xhr.status) || state.invalidContext
        ? tr("billing.preview_session_changed", "Сеанс или доступ изменился. Откройте оплату заново.")
        : state.xhr.status === 429 ? tr("billing.preview_rate_limited", "Слишком много попыток. Повторите проверку позже.")
        : tr("billing.preview_failed", "Не удалось проверить сумму. Нажмите «Применить», чтобы повторить проверку.");
    }
    const recovery = state.page.querySelector("[data-billing-preview-recovery]");
    if (recovery) recovery.hidden = false;
    state.page.querySelector(state.focus)?.focus({ preventScroll: true });
  };
  document.body.addEventListener("submit", (event) => {
    if (event.target.matches?.('form[action="/billing/checkout/start"]')
        && ["checking", "recovery"].includes(event.target.closest("main")?.dataset.billingPreviewState)) {
      event.preventDefault();
    }
  }, true);
  document.body.addEventListener("htmx:beforeRequest", (event) => {
    if (event.detail?.elt?.id !== "billing-promo-preview") return;
    const page = event.detail.elt.closest("main.billing-checkout-page");
    if (!page || billingPreviewRequest) { event.preventDefault(); return; }
    const active = document.activeElement;
    const action = event.detail.requestConfig?.parameters?.preview_action;
    const state = {
      page, xhr: event.detail.xhr, key: billingRenewalPreferenceKey(),
      focus: active?.id === "billing-promo" ? "#billing-promo"
        : `[form="billing-promo-preview"][value="${["month", "year"].includes(action) ? action : "apply"}"]`,
      controls: [...page.querySelectorAll("input, button")].map(control => [control, control.disabled]),
    };
    billingPreviewRequest = state;
    state.xhr.grafBillingPreview = state;
    // HTMX events from a removed form may no longer reach the document body.
    state.xhr.addEventListener("loadend", () => finishBillingPreview(state, true), { once: true });
    page.dataset.billingPreviewState = "checking";
    page.setAttribute("aria-busy", "true");
    const offer = page.querySelector('input[name="offer_consent"]');
    if (offer) offer.checked = false;
    state.controls.forEach(([control]) => { control.disabled = true; });
    const status = page.querySelector("[data-billing-preview-status]");
    if (status) { status.hidden = false; status.setAttribute("role", "status"); status.textContent = tr("billing.preview_checking", "Проверяем сумму…"); }
  });
  document.body.addEventListener("htmx:beforeSwap", (event) => {
    const state = event.detail?.xhr?.grafBillingPreview;
    if (!state) return;
    const response = new DOMParser().parseFromString(event.detail.serverResponse || "", "text/html");
    const responseKey = billingRenewalPreferenceKey(response);
    const valid = billingPreviewRequest === state && state.page.isConnected
      && event.detail.target === state.page && event.detail.shouldSwap
      && state.xhr.status === 200 && state.key && state.key === billingRenewalPreferenceKey()
      && state.key === responseKey && response.querySelector("main#cabinet-main.billing-checkout-page");
    if (!valid) {
      event.detail.shouldSwap = false;
      state.invalidContext = state.xhr.status === 200;
      finishBillingPreview(state, true);
    }
  });
  document.body.addEventListener("htmx:afterSwap", (event) => {
    const state = event.detail?.xhr?.grafBillingPreview;
    if (!state || billingPreviewRequest !== state) return;
    finishBillingPreview(state);
    const page = document.querySelector("main.billing-checkout-page");
    if (!page) return;
    page.dataset.focusReady = "true";
    const cycle = page.querySelector('#billing-promo-preview input[name="cycle"]')?.value;
    if (["month", "year"].includes(cycle)) history.replaceState(history.state, "", `/billing/checkout?cycle=${cycle}`);
    const focusTarget = page.querySelector(state.focus);
    const disclosure = focusTarget?.closest("details");
    if (disclosure) disclosure.open = true;
    focusTarget?.focus({ preventScroll: true });
    const status = page.querySelector("[data-billing-preview-status]");
    const amount = page.querySelector(".billing-order-summary__total dd")?.textContent.trim();
    if (status && amount && !page.querySelector("#billing-checkout-error")) {
      status.hidden = false;
      status.textContent = tr("billing.preview_updated", "Расчет обновлен. К оплате {amount}.", { amount });
    }
  });
  ["htmx:afterRequest", "htmx:sendError", "htmx:timeout", "htmx:swapError"].forEach(name => {
    document.body.addEventListener(name, event => {
      const state = event.detail?.xhr?.grafBillingPreview;
      if (state) finishBillingPreview(state, true);
    });
  });

  // The bounded return check survives HTMX replacement within this document.
  const billingStatusLedgers = new Map();
  let billingStatusRequest = null;
  let billingStatusLedger = null;
  let billingStatusContextStopped = false;
  const billingStatusPage = () => document.querySelector("main#cabinet-main.billing-operation-status-page");
  const billingStatusKey = (page, root = document) => {
    const scope = billingRenewalPreferenceKey(root);
    return scope && page?.dataset.billingInvoice ? `${scope}:${page.dataset.billingInvoice}` : null;
  };
  const stopBillingStatus = (ledger, blocked = false) => {
    if (!ledger) return;
    ledger.stopped = true;
    ledger.blocked ||= blocked;
    window.clearTimeout(ledger.timer);
    window.clearTimeout(ledger.deadlineTimer);
    window.clearTimeout(ledger.controlTimer);
  };
  // This timer updates only the manual control; it never starts a payment check.
  const updateBillingStatusControl = (ledger) => {
    if (!ledger) return;
    window.clearTimeout(ledger.controlTimer);
    const page = billingStatusPage();
    if (!page || billingStatusKey(page) !== ledger.key) return;
    const button = page.querySelector("#billing-status-check");
    if (!button || ledger.blocked || billingStatusRequest) return;
    const now = performance.now();
    const remaining = ledger.lastStarted === null ? 0 : Math.max(0, ledger.lastStarted + 10000 - now);
    const waiting = remaining > 0;
    const expired = now - ledger.started >= 60000;
    const ended = expired || ledger.stopped || ledger.attempts >= 6;
    button.setAttribute("aria-disabled", String(waiting));
    button.classList.toggle("primary", !waiting);
    button.classList.toggle("quiet", waiting);
    button.classList.toggle("is-disabled", waiting);
    const message = page.querySelector("[data-billing-status-message]");
    const cooldown = page.querySelector("[data-billing-status-cooldown]");
    // Ending automatic observation takes precedence over the manual cooldown.
    // If both apply, keep the ending and explain the short wait separately.
    if (cooldown) cooldown.hidden = !(waiting && ended);
    if (ended && message) {
      message.hidden = false;
      delete message.dataset.billingCooldown;
      message.removeAttribute("aria-live");
      const endingMessage = tr("billing.status_pending_end", "Подтверждение пока не получено. Проверьте оплату позже. Повторно платить не нужно.");
      if (message.textContent !== endingMessage) message.textContent = endingMessage;
    }
    if (waiting) {
      button.setAttribute("aria-describedby", ended
        ? "billing-status-message billing-status-cooldown" : "billing-status-message");
      if (!ended && message) {
        message.hidden = false;
        message.dataset.billingCooldown = "true";
        // The unchanged financial result is announced by the main status region.
        // Keep repetitive cooldown feedback readable through aria-describedby.
        message.setAttribute("aria-live", "off");
        message.textContent = tr("billing.status_cooldown", "Следующая проверка станет доступна через несколько секунд.");
      }
      if (!document.hidden) ledger.controlTimer = window.setTimeout(() => updateBillingStatusControl(ledger), remaining);
    } else {
      button.removeAttribute("aria-describedby");
      if (!ended && message?.dataset.billingCooldown === "true") {
        message.hidden = true;
        delete message.dataset.billingCooldown;
        message.removeAttribute("aria-live");
      }
    }
  };
  const recoverBillingStatus = (state) => {
    stopBillingStatus(state.ledger, true);
    const page = billingStatusPage();
    // Recover only the original node; an unrelated replacement is left alone.
    if (!page || page !== state.page || !page.isConnected) return;
    if (billingStatusKey(page) !== state.key) {
      billingStatusContextStopped = true;
      state.invalidContext = true;
    }
    const cooldown = page.querySelector("[data-billing-status-cooldown]");
    if (cooldown) cooldown.hidden = true;
    const message = page.querySelector("[data-billing-status-message]");
    if (message) {
      message.hidden = false;
      message.removeAttribute("aria-live");
      message.setAttribute("role", "alert");
      message.textContent = state.invalidContext || [401, 403].includes(state.xhr.status)
        ? tr("billing.status_session_changed", "Сеанс или доступ изменился. Откройте результат оплаты заново.")
        : state.xhr.status === 429 ? tr("billing.status_rate_limited", "Слишком много проверок. Откройте результат оплаты позже.")
        : tr("billing.status_failed", "Не удалось проверить оплату. Обновите результат. Повторно платить не нужно.");
    }
    page.querySelectorAll("form button").forEach(button => { button.disabled = true; });
    const recovery = page.querySelector("[data-billing-status-recovery]");
    if (recovery) recovery.hidden = false;
  };
  const finishBillingStatus = (state, failed = false) => {
    if (billingStatusRequest !== state) return;
    billingStatusRequest = null;
    state.page.removeAttribute("aria-busy");
    state.controls.forEach(([control, disabled]) => { control.disabled = disabled; });
    if (failed) recoverBillingStatus(state);
  };
  const initBillingStatusRefresh = ({ deferScheduling = false } = {}) => {
    const page = billingStatusPage();
    const key = billingStatusKey(page);
    if (!page || !key || document.hidden) {
      if (page && !key) {
        if (billingStatusLedger) billingStatusContextStopped = true;
        page.querySelectorAll("form button").forEach(button => { button.disabled = true; });
        const cooldown = page.querySelector("[data-billing-status-cooldown]");
        if (cooldown) cooldown.hidden = true;
        const message = page.querySelector("[data-billing-status-message]");
        if (message) {
          message.hidden = false;
          message.removeAttribute("aria-live");
          message.setAttribute("role", "alert");
          message.textContent = tr("billing.status_session_changed", "Сеанс или доступ изменился. Откройте результат оплаты заново.");
        }
        const recovery = page.querySelector("[data-billing-status-recovery]");
        if (recovery) recovery.hidden = false;
      }
      stopBillingStatus(billingStatusLedger, Boolean(billingStatusRequest));
      return;
    }
    if (billingStatusLedger && billingStatusLedger.key !== key) {
      billingStatusContextStopped = true;
      stopBillingStatus(billingStatusLedger, true);
      if (billingStatusRequest) return;
    }
    let ledger = billingStatusLedgers.get(key);
    if (!ledger) {
      ledger = { key, started: performance.now(), attempts: 0, lastStarted: null,
        stopped: billingStatusContextStopped, blocked: billingStatusContextStopped,
        timer: null, deadlineTimer: null, automatic: false };
      billingStatusLedgers.set(key, ledger);
      // The deadline limits new starts; an in-flight check keeps its own 15s timeout.
      ledger.deadlineTimer = window.setTimeout(() => {
        stopBillingStatus(ledger);
        if (billingStatusLedger === ledger && !billingStatusRequest && !document.hidden) {
          initBillingStatusRefresh();
        }
      }, 60000);
    }
    billingStatusLedger = ledger;
    if (billingStatusContextStopped) stopBillingStatus(ledger, true);
    if (page.dataset.billingStatusError === "true") {
      stopBillingStatus(ledger, true);
    } else if (page.dataset.billingAutoCheck !== "true") {
      stopBillingStatus(ledger);
      return;
    }
    if (ledger.blocked) {
      page.querySelectorAll("form button").forEach(button => { button.disabled = true; });
      const cooldown = page.querySelector("[data-billing-status-cooldown]");
      if (cooldown) cooldown.hidden = true;
      if (billingStatusContextStopped) {
        const message = page.querySelector("[data-billing-status-message]");
        if (message) {
          message.hidden = false;
          message.removeAttribute("aria-live");
          message.setAttribute("role", "alert");
          message.textContent = tr("billing.status_session_changed", "Сеанс или доступ изменился. Откройте результат оплаты заново.");
        }
      }
      const recovery = page.querySelector("[data-billing-status-recovery]");
      if (recovery) recovery.hidden = false;
    }
    if (ledger.blocked || billingStatusRequest) return;
    if (ledger.attempts >= 6 || performance.now() - ledger.started >= 60000) {
      stopBillingStatus(ledger);
      updateBillingStatusControl(ledger);
      return;
    }
    updateBillingStatusControl(ledger);
    if (ledger.stopped || deferScheduling) return;
    window.clearTimeout(ledger.timer);
    const delay = ledger.lastStarted === null ? 0 : Math.max(0, ledger.lastStarted + 10000 - performance.now());
    ledger.timer = window.setTimeout(() => {
      const current = billingStatusPage();
      if (!current || billingStatusKey(current) !== key || document.hidden) {
        stopBillingStatus(ledger, true);
        return;
      }
      ledger.automatic = true;
      window.htmx?.trigger(current.querySelector("#billing-status-refresh"), "billing-status-check");
      ledger.automatic = false;
    }, delay);
  };
  document.body.addEventListener("htmx:beforeRequest", (event) => {
    if (event.detail?.elt?.id !== "billing-status-refresh") return;
    const page = event.detail.elt.closest("main.billing-operation-status-page");
    const key = billingStatusKey(page);
    const ledger = billingStatusLedgers.get(key);
    const now = performance.now();
    if (!ledger || ledger.blocked || billingStatusRequest || document.hidden || !page?.isConnected
        || key !== billingStatusLedger?.key
        || (ledger.automatic && (ledger.stopped || ledger.attempts >= 6 || now - ledger.started >= 60000))
        || (ledger.lastStarted !== null && now - ledger.lastStarted < 10000)) {
      event.preventDefault();
      updateBillingStatusControl(ledger);
      return;
    }
    window.clearTimeout(ledger.timer);
    window.clearTimeout(ledger.controlTimer);
    ledger.lastStarted = now;
    ledger.attempts++;
    const active = document.activeElement;
    const state = { page, key, ledger, xhr: event.detail.xhr, invalidContext: false,
      restoreFocus: page.contains(active), focusId: active?.id,
      controls: [...page.querySelectorAll("form button")].map(control => [control, control.disabled]) };
    state.disabledFocus = state.controls.some(([control]) => control === active);
    billingStatusRequest = state;
    state.xhr.grafBillingStatus = state;
    state.xhr.addEventListener("loadend", () => finishBillingStatus(state, true), { once: true });
    page.setAttribute("aria-busy", "true");
    state.controls.forEach(([control]) => { control.disabled = true; });
  });
  document.body.addEventListener("focusin", () => {
    if (billingStatusRequest) billingStatusRequest.disabledFocus = false;
  });
  document.body.addEventListener("htmx:beforeSwap", (event) => {
    const state = event.detail?.xhr?.grafBillingStatus;
    if (!state) return;
    const response = new DOMParser().parseFromString(event.detail.serverResponse || "", "text/html");
    const pages = response.querySelectorAll("main#cabinet-main");
    const incoming = pages.length === 1 && pages[0].matches(".billing-operation-status-page") ? pages[0] : null;
    const valid = billingStatusRequest === state && state.page.isConnected && !document.hidden
      && event.detail.target === state.page && event.detail.shouldSwap && state.xhr.status === 200
      && !state.ledger.blocked && state.key === billingStatusKey(billingStatusPage())
      && state.key === billingStatusKey(incoming, response);
    if (!valid) {
      event.detail.shouldSwap = false;
      state.invalidContext = state.xhr.status === 200;
      finishBillingStatus(state, true);
      return;
    }
    // Capture the user's current choice just before replacement, not at request start.
    // Keep a disabled button's focus only if native disabling moved it to body
    // and the user has not focused another element while the request was running.
    const active = document.activeElement;
    if (active !== document.body || !state.disabledFocus) {
      state.restoreFocus = state.page.contains(active);
      state.focusId = active?.id;
    }
    state.page.querySelectorAll("details[id]").forEach(details => {
      const replacement = incoming.querySelector(`#${details.id}`);
      if (replacement) replacement.open = details.open;
    });
    const status = incoming.querySelector('[role="status"]');
    const currentStatus = state.page.querySelector('[role="status"]');
    if (status && currentStatus && status.textContent.replace(/\s+/g, " ").trim()
        === currentStatus.textContent.replace(/\s+/g, " ").trim()) {
      status.setAttribute("aria-live", "off");
    }
    event.detail.serverResponse = response.documentElement.outerHTML;
  });
  document.body.addEventListener("htmx:afterSwap", (event) => {
    const state = event.detail?.xhr?.grafBillingStatus;
    if (!state || billingStatusRequest !== state) return;
    finishBillingStatus(state);
    const page = billingStatusPage();
    if (!page) return;
    page.dataset.focusReady = "true";
    if (state.restoreFocus) {
      const focus = state.focusId ? document.getElementById(state.focusId) : null;
      (focus || page).focus({ preventScroll: true });
    }
  });
  // HTMX has prepared the replacement form by this phase, including after a slow reply.
  document.body.addEventListener("htmx:afterSettle", () => initBillingStatusRefresh());
  ["htmx:afterRequest", "htmx:sendError", "htmx:timeout", "htmx:swapError"].forEach(name => {
    document.body.addEventListener(name, event => {
      const state = event.detail?.xhr?.grafBillingStatus;
      if (state) finishBillingStatus(state, true);
    });
  });
  const stopBillingStatusOnDeparture = () => {
    stopBillingStatus(billingStatusLedger, Boolean(billingStatusRequest));
    if (billingStatusRequest) {
      recoverBillingStatus(billingStatusRequest);
      billingStatusRequest.xhr.abort();
    }
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopBillingStatusOnDeparture();
    else updateBillingStatusControl(billingStatusLedger);
  });
  window.addEventListener("pagehide", stopBillingStatusOnDeparture);

  const recordingLinkVersion = (params) => {
    const versions = params.getAll("media_version");
    return versions.length === 1 && /^[0-9a-f]{24}$/.test(versions[0]) ? versions[0] : null;
  };

  const initAuthTransition = () => {
    const page = document.querySelector(".auth-page");
    if (!page || page.dataset.authTransitionReady === "true") return;
    page.dataset.authTransitionReady = "true";
    // HTTP redirects inherit the reader fragment; forms must carry it in safe next.
    const fragment = window.location.hash;
    const inheritedPosition = /^#recording\?position_ms=([0-9]{1,8})$/.exec(fragment);
    const inherit = ["#outcomes", "#recording"].includes(fragment)
      || (inheritedPosition && Number(inheritedPosition[1]) <= 86400000);
    const withContext = (value) => {
      if (!value || value.startsWith("//")) return value;
      try {
        const target = new URL(value, window.location.origin);
        if (target.origin !== window.location.origin || target.username || target.password
            || !/^\/shared-meetings\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(target.pathname)) return value;
        const contextualFragment = target.hash || (inherit ? fragment : "");
        if (/^#recording\?position_ms=/.test(contextualFragment)) {
          const position = /^#recording\?position_ms=([0-9]{1,8})$/.exec(contextualFragment);
          if (!position || Number(position[1]) > 86400000 || !recordingLinkVersion(target.searchParams)) {
            return target.pathname + target.search + "#recording";
          }
        }
        return target.hash || !contextualFragment ? value : target.pathname + target.search + contextualFragment;
      } catch { return value; }
    };
    page.querySelectorAll('.auth-form input[name="next"]').forEach((input) => {
      input.value = withContext(input.value);
    });
    page.querySelectorAll('a[href]').forEach((link) => {
      let target;
      try { target = new URL(link.href, window.location.href); } catch { return; }
      if (target.origin !== window.location.origin || !/^\/(?:login|sign-up)(?:\/|$)/.test(target.pathname)) return;
      const next = target.searchParams.get("next");
      const contextual = withContext(next);
      if (contextual === next) return;
      target.searchParams.set("next", contextual);
      link.href = target.href;
    });
    window.addEventListener("pageshow", () => {
      document.body.classList.remove("auth-leaving");
    });
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    page.addEventListener("click", (event) => {
      if (event.defaultPrevented) return;
      const link = event.target.closest("a[href]");
      if (!link) return;
      if (link.getAttribute("aria-disabled") === "true") return;
      if (link.target || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const url = new URL(link.href, window.location.href);
      if (url.origin !== window.location.origin) return;
      event.preventDefault();
      document.body.classList.add("auth-leaving");
      window.setTimeout(() => { window.location.href = url.href; }, 130);
    });
  };

  let sharedLinkUrl = "";
  let sharedLinkMetadata;
  let sharedLinkContext;
  const cancelSharedLinkSeek = () => {
    sharedLinkMetadata?.events.abort();
    sharedLinkMetadata = undefined;
  };

  const activateDetailTab = (name, { updateUrl = true } = {}) => {
    const tabs = Array.from(document.querySelectorAll("[data-detail-tab]"));
    const panels = Array.from(document.querySelectorAll("[data-detail-panel]"));
    tabs.forEach((tab) => {
      const selected = tab.dataset.detailTab === name;
      tab.classList.toggle("active", selected);
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.tabIndex = selected ? 0 : -1;
    });
    panels.forEach((panel) => {
      const selected = panel.dataset.detailPanel === name;
      panel.classList.toggle("active", selected);
      panel.hidden = !selected;
    });
    const controls = document.querySelector("[data-summary-format-controls]");
    if (controls) {
      controls.hidden = name !== "outcomes";
      if (controls.hidden) {
        const popover = controls.querySelector("[data-summary-format-popover]");
        if (popover) {
          if (popover.matches(":popover-open")) popover.hidePopover();
          popover.hidden = true;
        }
        controls.querySelector("[data-summary-format-button]")?.setAttribute("aria-expanded", "false");
        const info = controls.querySelector(".summary-format-info");
        if (info) info.open = false;
      }
    }
    document.querySelector(".detail-page-main")?.dispatchEvent(new Event("detail-tab-change"));
    if (updateUrl && ["outcomes", "recording"].includes(name)) {
      const hash = `#${name}`;
      cancelSharedLinkSeek();
      if (window.location.hash !== hash) {
        window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}${hash}`);
      }
      sharedLinkUrl = window.location.href;
    }
  };

  const initDetailTabs = () => {
    const tabs = Array.from(document.querySelectorAll("[data-detail-tab]"));
    const panels = Array.from(document.querySelectorAll("[data-detail-panel]"));
    if (!tabs.length || !panels.length) return;
    tabs.forEach((tab) => {
      if (tab.dataset.detailTabReady === "true") return;
      tab.dataset.detailTabReady = "true";
      tab.addEventListener("click", () => activateDetailTab(tab.dataset.detailTab || "recording"));
      tab.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const current = tabs.indexOf(tab);
        const next = event.key === "Home" ? 0
          : event.key === "End" ? tabs.length - 1
          : (current + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        activateDetailTab(tabs[next].dataset.detailTab || "recording");
        tabs[next].focus();
      });
    });
    if (window.location.hash === "#outcomes") activateDetailTab("outcomes", { updateUrl: false });
    if (/^#recording(?:\?position_ms=[0-9]{1,8})?$/.test(window.location.hash)) activateDetailTab("recording", { updateUrl: false });
  };

  const processingOwnsField = (object, field) => (
    object !== null
    && typeof object === "object"
    && Object.prototype.hasOwnProperty.call(object, field)
  );

  const processingNewAttemptAllowed = (projection) => (
    projection?.retry_class === "terminal"
    && projection?.manual_action === "new_attempt"
    && projection?.attempt_in_flight !== true
  );

  const processingClientCommandId = () => {
    const randomId = typeof window.crypto?.randomUUID === "function"
      ? window.crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
    return `processing-check-${randomId}`;
  };

  const processingArtifactVisible = (projection, name) => {
    const artifacts = projection?.artifacts;
    if (processingOwnsField(artifacts, name)) return artifacts[name]?.visible === true;
    return projection?.[`${name}_available`] === true;
  };

  const processingArtifactState = (projection, name, fallback = "processing") => {
    const artifacts = projection?.artifacts;
    if (processingOwnsField(artifacts, name)) return String(artifacts[name]?.state || fallback);
    if (name === "summary") return String(projection?.summary_status || fallback);
    return processingArtifactVisible(projection, name) ? "available" : fallback;
  };

  const processingTimestamp = (value) => {
    if (typeof value !== "string" && !(value instanceof Date)) return null;
    const timestamp = new Date(value).getTime();
    return Number.isFinite(timestamp) ? timestamp : null;
  };

  const processingServerSecondsRemaining = (projection, now = Date.now(), clientServerOffset = 0) => {
    const deadline = processingTimestamp(projection?.next_attempt_at);
    const serverTime = processingTimestamp(projection?.server_time);
    if (deadline === null || serverTime === null) return null;
    const offset = Number.isFinite(clientServerOffset) ? clientServerOffset : 0;
    return Math.max(0, Math.ceil((deadline - (now + offset)) / 1000));
  };

  const processingCountdownDuration = (seconds) => {
    const bounded = Math.max(0, Math.floor(seconds));
    const hours = Math.floor(bounded / 3600);
    const minutes = Math.floor((bounded % 3600) / 60);
    const rest = bounded % 60;
    return hours > 0
      ? `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`
      : `${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
  };

  const processingCountdownCopy = (seconds, source, nextAttemptAt = null, replacement = false) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (replacement && Number.isFinite(seconds) && processingTimestamp(nextAttemptAt) !== null) {
      const time = window.GRAFTime.format(nextAttemptAt, { showZone: true });
      return tr("processing.countdown_replacement", "GRAF повторит попытку автоматически в {time} (через {duration}).", { time, duration: processingCountdownDuration(seconds) });
    }
    const prefix = source === "server_fallback"
      ? tr("processing.countdown_approx", "Примерно через")
      : tr("processing.countdown_next", "Следующая проверка через");
    if (!Number.isFinite(seconds) || seconds <= 0) return tr("processing.countdown_now", "Следующая проверка доступна сейчас.");
    if (seconds >= 3600) {
      const hours = Math.floor(seconds / 3600);
      const minutes = Math.floor((seconds % 3600) / 60);
      return minutes
        ? tr("processing.countdown_hm", "{prefix} {hours} ч {minutes} мин.", { prefix, hours, minutes })
        : tr("processing.countdown_h", "{prefix} {hours} ч.", { prefix, hours });
    }
    if (seconds >= 60) return tr("processing.countdown_m", "{prefix} {minutes} мин.", { prefix, minutes: Math.floor(seconds / 60) });
    return tr("processing.countdown_s", "{prefix} {seconds} сек.", { prefix, seconds });
  };

  const processingSummaryState = (projection) => {
    const artifacts = projection?.artifacts;
    if (processingOwnsField(artifacts, "summary")) {
      return String(artifacts.summary?.state || projection?.summary_status || "");
    }
    return String(projection?.summary_status || "");
  };

  const processingSummaryPending = (state) => [
    "queued",
    "pending",
    "processing",
    "running",
    "generating",
    "submitted",
    "blocked_dependency",
  ].includes(String(state || "").toLowerCase());

  const processingTranscriptReady = (projection) => (
    processingArtifactVisible(projection, "transcript")
    && processingArtifactVisible(projection, "diarization")
  );

  const processingProjectionTerminal = (projection) => {
    const retryClass = String(projection?.retry_class || "none");
    const state = String(projection?.state || "").toLowerCase();
    return retryClass === "terminal"
      || ["failed_terminal", "canceled"].includes(state)
      || (state === "blocked" && retryClass !== "unknown_outcome");
  };
  const processingTerminalFailure = processingProjectionTerminal;

  const processingProjectionMatchesDetail = (detail, projection) => {
    const meetingId = String(detail.dataset.meetingId || "");
    const responseMeetingId = String(projection?.meeting_id || "");
    if (meetingId && responseMeetingId && meetingId !== responseMeetingId) return false;
    const mediaRevisionId = String(detail.dataset.mediaRevisionId || "");
    const responseRevisionId = String(projection?.media_revision_id || "");
    return !mediaRevisionId || !responseRevisionId || mediaRevisionId === responseRevisionId;
  };

  const processingProjectionIsStale = (detail, projection) => {
    const current = processingTimestamp(detail.dataset.processingProjectionUpdatedAt);
    const incoming = processingTimestamp(projection?.updated_at);
    return current !== null && incoming !== null && incoming < current;
  };

  const updateProcessingExportVisibility = (transcriptVisible) => {
    document.querySelectorAll("[data-content-export-form]").forEach((form) => {
      const scope = form.querySelector("[data-export-scope]");
      if (!scope) return;
      ["transcript", "combined"].forEach((scopeName) => {
        const option = scope.querySelector(`option[value="${scopeName}"]`);
        if (!option) return;
        if (!option.dataset.processingServerDisabled) {
          option.dataset.processingServerDisabled = option.disabled ? "true" : "false";
        }
        option.disabled = option.dataset.processingServerDisabled === "true" || !transcriptVisible;
      });
      if (scope.selectedOptions?.[0]?.disabled) {
        const available = Array.from(scope.options).find((option) => !option.disabled);
        if (available) {
          scope.value = available.value;
          scope.dispatchEvent(new Event("change"));
        }
      }
      form.dataset.processingTranscriptVisible = transcriptVisible ? "true" : "false";
      form.dispatchEvent(new Event("export-availability-change"));
    });
  };

  const stopProcessingRecoveryCountdown = () => {
    if (processingRecoveryCountdownTimer !== null) {
      globalThis.clearInterval(processingRecoveryCountdownTimer);
      processingRecoveryCountdownTimer = null;
    }
  };

  const resetProcessingRecoveryCountdown = (detail) => {
    stopProcessingRecoveryCountdown();
    const countdown = detail.querySelector("[data-processing-countdown]");
    if (!countdown) return;
    countdown.hidden = true;
    countdown.textContent = "";
    delete countdown.dataset.seconds;
  };

  const processingServerClockOffset = (detail) => {
    const offset = Number(detail.dataset.processingServerClockOffsetMs);
    return Number.isFinite(offset) ? offset : 0;
  };

  const stopProcessingRecoveryPolling = () => {
    if (processingRecoveryPollTimer !== null) {
      globalThis.clearTimeout(processingRecoveryPollTimer);
      processingRecoveryPollTimer = null;
    }
  };

  const scheduleProcessingStatusRetry = (
    generation = processingRecoveryGeneration,
    delay = 15000,
  ) => {
    stopProcessingRecoveryPolling();
    processingRecoveryPollTimer = window.setTimeout(() => {
      processingRecoveryPollTimer = null;
      if (
        !document.hidden
        && generation === processingRecoveryGeneration
        && processingRecoveryActionRequest === null
      ) {
        void refreshProcessingStatus({ force: true, generation });
      }
    }, delay);
  };

  const announceProcessingChange = (detail, message, signature = message) => {
    const live = detail.querySelector("[data-processing-live]");
    if (!live || !message || detail.dataset.processingAnnouncement === signature) return;
    detail.dataset.processingAnnouncement = signature;
    live.textContent = "";
    window.requestAnimationFrame(() => {
      if (live.isConnected && detail.dataset.processingAnnouncement === signature) {
        live.textContent = message;
      }
    });
  };

  const updateProcessingStage = (detail, name, state, label) => {
    const item = detail.querySelector(`[data-processing-stage-item="${name}"]`);
    if (!item) return;
    item.dataset.stageState = state;
    item.classList.toggle("is-ready", state === "ready");
    item.classList.toggle("is-active", state === "active");
    item.classList.toggle("is-unavailable", state === "unavailable");
    const status = item.querySelector("[data-processing-stage-status]");
    if (status) status.textContent = label;
  };

  const updateProcessingStepper = (recovery, { transcriptReady, summaryState, copyState }) => {
    if (!recovery) return;
    const setStep = (name, stepState) => {
      const step = recovery.querySelector(`[data-processing-step="${name}"]`);
      if (!step) return;
      step.classList.toggle("is-ready", stepState === "ready");
      step.classList.toggle("is-active", stepState === "active");
      step.classList.toggle("is-paused", stepState === "paused");
      step.classList.toggle("is-pending", stepState === "pending");
      step.classList.toggle("is-unavailable", stepState === "unavailable");
    };
    setStep("upload", "ready");
    const transcriptState = transcriptReady
      ? "ready"
      : copyState === "terminal"
      ? "unavailable"
      : copyState === "retryable" || copyState === "unknown"
      ? "paused"
      : "active";
    setStep("transcript", transcriptState);
    const summaryStepState = ["available", "partial"].includes(summaryState)
      ? "ready"
      : ["failed", "unavailable"].includes(summaryState)
      ? "unavailable"
      : transcriptReady && processingSummaryPending(summaryState)
      ? "active"
      : "pending";
    setStep("summary", summaryStepState);
    const skeleton = recovery.querySelector("[data-processing-skeleton]");
    if (skeleton) {
      skeleton.hidden = !(copyState === "active" && !transcriptReady);
    }
  };

  const processingSummaryCopy = (state, hasStoredOutput = false, transcriptReady = false) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const pendingCopy = tr("processing.summary_pending", "Итоги готовятся отдельно. Расшифровка может быть доступна раньше.");
    return {
      available: [tr("processing.summary_available", "Итоги готовы."), "success"],
      partial: [
        transcriptReady
          ? tr("processing.summary_partial_with_transcript", "Итоги доступны частично. Расшифровка остается доступной.")
          : tr("processing.summary_partial", "Итоги доступны частично."),
        "warning",
      ],
      queued: [pendingCopy, "pending"],
      pending: [pendingCopy, "pending"],
      processing: [pendingCopy, "pending"],
      running: [pendingCopy, "pending"],
      generating: [pendingCopy, "pending"],
      blocked_dependency: [tr("processing.summary_delayed", "Подготовка итогов задерживается. Продолжим автоматически."), "pending"],
      submitted: [pendingCopy, "pending"],
      failed: [
        transcriptReady
          ? tr("processing.summary_failed_with_transcript", "Не удалось подготовить итоги. Расшифровка сохранена.")
          : tr("processing.summary_failed", "Не удалось подготовить итоги."),
        "failed",
      ],
      unavailable: [
        transcriptReady
          ? tr("processing.summary_unavailable_with_transcript", "Итоги пока недоступны. Расшифровка сохранена.")
          : tr("processing.summary_unavailable", "Итоги пока недоступны."),
        "warning",
      ],
      not_requested: [
        hasStoredOutput
          ? tr("processing.summary_not_requested_stored", "Сохраненные итоги доступны. Новые итоги еще не запрошены.")
          : transcriptReady
          ? tr("processing.summary_not_requested_with_transcript", "Итоги еще не запрошены. Расшифровка остается доступной.")
          : tr("processing.summary_not_requested", "Итоги еще не запрошены."),
        "warning",
      ],
    }[String(state || "").toLowerCase()] || null;
  };

  const processingTerminalReasonCopy = (() => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    return {
      invalid_audio_payload: tr("processing.reason.invalid_audio_payload", "Файл записи не является декодируемым аудио или поврежден."),
      mediascribe_validation_failed: tr("processing.reason.mediascribe_validation_failed", "Сервис транскрипции отклонил файл: проверьте формат и повторите обработку."),
      mediascribe_payload_too_large: tr("processing.reason.mediascribe_payload_too_large", "Файл записи превышает допустимый размер."),
      mediascribe_auth_failed: tr("processing.reason.mediascribe_auth_failed", "Сервис транскрипции отклонил доступ; повторить можно после проверки настройки сервера."),
      mediascribe_malformed_response: tr("processing.reason.mediascribe_malformed_response", "Сервис транскрипции вернул некорректный ответ. Повторите обработку; если ошибка повторится, напишите в поддержку."),
    };
  })();

  const processingRecoveryCopy = (projection, transcriptReady, replacementPublished = false) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const retryClass = String(projection?.retry_class || "none");
    const reason = String(projection?.reason_code || "").toLowerCase();
    const reasonCopy = processingTerminalReasonCopy[reason] || "";
    const projectionState = String(projection?.state || "").toLowerCase();
    const inFlight = projection?.attempt_in_flight === true;
    const replacementAttemptOrdinal = Number(projection?.attempt_ordinal ?? 0);
    const replacement = Number.isSafeInteger(replacementAttemptOrdinal)
      && replacementAttemptOrdinal > 1
      && (projection?.content_available === true || transcriptReady);
    if (replacement && processingTerminalFailure(projection)) {
      return {
        state: "terminal",
        title: tr("processing.replacement_failed_title", "Не удалось подготовить новую версию"),
        copy: tr("processing.replacement_failed_copy", "Текущая версия не изменилась."),
        canCheck: false,
        canStartNewAttempt: false,
        canReprocess: true,
        reprocessLabel: tr("processing.try_again", "Попробовать снова"),
        showRefresh: false,
        showCountdown: false,
      };
    }
    if (replacement && (!replacementPublished || inFlight || projectionState !== "processed")) {
      return {
        state: "active",
        title: tr("processing.replacement_active_title", "Готовим новую версию"),
        copy: "",
        canCheck: false,
        showRefresh: false,
        showCountdown: false,
      };
    }
    if (projection?.manual_action === "retry_preparation") {
      return {
        state: "retryable",
        title: tr("processing.prep_paused_title", "Подготовка записи временно приостановлена"),
        copy: tr("processing.prep_paused_copy", "GRAF повторит подготовку автоматически. Можно запустить попытку раньше — параллельная обработка не создастся."),
        canCheck: !inFlight,
        checkLabel: tr("processing.retry_prep", "Повторить подготовку"),
        busyLabel: tr("processing.starting_prep", "Запускаем подготовку…"),
        showRefresh: false,
        showCountdown: true,
      };
    }
    if (projection?.manual_action === "upload_another") {
      const storageFull = reason === "storage_capacity_exceeded";
      return {
        state: "terminal",
        title: storageFull
          ? tr("processing.storage_full_title", "Недостаточно места для аудио")
          : tr("processing.prep_failed_title", "Не удалось подготовить запись"),
        copy: storageFull
          ? tr("processing.storage_full_copy", "Загрузите запись без сохранения аудио — расшифровка и итоги останутся доступны. Освободить или увеличить хранилище можно позже.")
          : reasonCopy
          ? `${reasonCopy} ${tr("processing.upload_another_hint", "Загрузите другую копию или файл в другом формате.")}`
          : tr("processing.upload_another_copy", "Этот файл не удалось обработать. Загрузите другую копию или файл в другом формате."),
        canCheck: false,
        canStartNewAttempt: false,
        canUploadAnother: true,
        uploadWithoutArchive: storageFull,
        showRefresh: false,
      };
    }
    if (projection?.manual_action === "contact_support") {
      const accessFailure = [
        "blocked_config",
        "blocked_unauthorized",
        "mediascribe_auth_failed",
      ].includes(reason);
      return {
        state: "terminal",
        title: accessFailure
          ? tr("processing.asr_unavailable_title", "Сервис расшифровки временно недоступен")
          : tr("processing.need_help_title", "Нужна помощь с обработкой"),
        copy: reasonCopy || (accessFailure
          ? tr("processing.asr_unavailable_copy", "GRAF не может продолжить из-за настройки доступа к сервису расшифровки. Запись сохранена; вернитесь позже или к списку встреч.")
          : tr("processing.need_help_copy", "Автоматическое продолжение недоступно. Запись сохранена; обновите статус позже или вернитесь к списку встреч.")),
        canCheck: false,
        canStartNewAttempt: false,
        showRefresh: true,
      };
    }
    if (
      reason === "blocked_free_processing_exhausted"
      && projection?.manual_action === "new_attempt"
    ) {
      return {
        state: "terminal",
        title: tr("processing.quota_exhausted_title", "Лимит расшифровки исчерпан"),
        copy: tr("processing.quota_exhausted_copy", "Для этой записи не хватило доступного времени расшифровки. После обновления лимита запустите обработку заново."),
        canCheck: false,
        canStartNewAttempt: processingNewAttemptAllowed(projection),
        showRefresh: false,
      };
    }
    if (projectionState === "canceled") {
      return {
        state: "terminal",
        title: tr("processing.canceled_title", "Обработка отменена"),
        copy: tr("processing.canceled_copy", "Обработка этой записи остановлена. Вернитесь к списку встреч, чтобы продолжить работу."),
        canCheck: false,
        canStartNewAttempt: false,
        showRefresh: false,
      };
    }
    if (projectionState === "blocked" || (projectionState === "failed_terminal" && retryClass !== "terminal")) {
      return {
        state: "terminal",
        title: tr("processing.stopped_title", "Обработка остановлена"),
        copy: reasonCopy || tr("processing.stopped_copy", "Автоматическое продолжение недоступно. Обновите страницу или вернитесь к списку встреч."),
        canCheck: false,
        canStartNewAttempt: false,
        showRefresh: true,
      };
    }
    if (retryClass === "unknown_outcome") {
      return {
        state: "unknown",
        title: tr("processing.unknown_title", "Проверяем исходную попытку"),
        copy: tr("processing.unknown_copy", "Не удалось подтвердить отправку, поэтому GRAF проверяет исходную попытку и не создает дубликат."),
        canCheck: projection?.manual_action === "check_now" && !inFlight,
        showRefresh: projection?.manual_action !== "check_now",
        showCountdown: projection?.next_attempt_at != null,
      };
    }
    if (retryClass === "terminal") {
      if (reason === "no_recognizable_speech") {
        return {
          state: "terminal",
          title: tr("processing.no_speech_title", "Речь не распознана"),
          copy: tr("processing.no_speech_retry_copy", "В записи не найдено распознаваемой речи. Доступные результаты сохранены; при необходимости можно начать обработку заново."),
          canCheck: false,
          canStartNewAttempt: processingNewAttemptAllowed(projection),
          showRefresh: true,
        };
      }
      const canStartNewAttempt = processingNewAttemptAllowed(projection);
      return {
        state: "terminal",
        title: tr("processing.no_result_title", "Обработка завершилась без результата"),
        copy: reasonCopy
          ? `${reasonCopy}${canStartNewAttempt ? ` ${tr("processing.start_over_button_hint", "Если нужно, начните обработку заново кнопкой ниже.")}` : ""}`
          : canStartNewAttempt
          ? tr("processing.no_result_retry_copy", "Доступные результаты сохранены. Если нужно, начните обработку заново кнопкой ниже.")
          : tr("processing.no_result_auto_unavailable", "Автоматический перезапуск недоступен. Обновите страницу позже или вернитесь к списку встреч."),
        canCheck: false,
        canStartNewAttempt,
        showRefresh: true,
      };
    }
    if (retryClass === "retryable") {
      if (inFlight) {
        return {
          state: "active",
          title: tr("processing.in_progress_title", "Обработка продолжается"),
          copy: tr("processing.in_progress_checking_copy", "GRAF уже проверяет запись. Дождитесь результата или обновите страницу позже."),
          canCheck: false,
          canStartNewAttempt: false,
          showRefresh: false,
          showCountdown: false,
        };
      }
      if (["processing_retry_deadline_exceeded", "mediascribe_poll_limit_exceeded"].includes(reason)) {
        return {
          state: "retryable",
          title: tr("processing.unconfirmed_title", "Результат еще не подтвержден"),
          copy: reasonCopy || tr("processing.unconfirmed_copy", "Сервис расшифровки не сообщил об ошибке. Автоматическое ожидание остановлено; проверьте обработку вручную."),
          canCheck: projection?.manual_action === "check_now" && !inFlight,
          canStartNewAttempt: false,
          showRefresh: true,
          showCountdown: false,
        };
      }
      const canCheck = projection?.manual_action === "check_now" && !inFlight;
      if (!canCheck) {
        return {
          state: "terminal",
          title: tr("processing.needs_attention_title", "Обработка требует внимания"),
          copy: tr("processing.needs_attention_copy", "GRAF не может безопасно повторить эту операцию автоматически. Обновите страницу позже или вернитесь к списку встреч."),
          canCheck: false,
          canStartNewAttempt: false,
          showRefresh: true,
          showCountdown: false,
        };
      }
      return {
        state: "retryable",
        title: tr("processing.paused_title", "Обработка временно приостановлена"),
        copy: tr("processing.paused_copy", "Запись сохранена. GRAF попробует проверить ее автоматически."),
        canCheck,
        canStartNewAttempt: false,
        showRefresh: projection?.manual_action !== "check_now",
        showCountdown: true,
      };
    }
    if (inFlight) {
      return {
        state: "active",
        title: tr("processing.in_progress_title", "Обработка продолжается"),
        copy: tr("processing.in_progress_speakers_copy", "GRAF проверяет запись. Спикеры и итог могут появиться по отдельности."),
        canCheck: false,
        showRefresh: false,
      };
    }
    if (transcriptReady) return null;
    if (reason === "no_recognizable_speech") {
      return {
        state: "terminal",
        title: tr("processing.no_speech_title", "Речь не распознана"),
        copy: tr("processing.no_speech_copy", "В записи не найдено распознаваемой речи. Доступные результаты сохранены."),
        canCheck: false,
        canStartNewAttempt: processingNewAttemptAllowed(projection),
        showRefresh: true,
      };
    }
    return {
      state: "active",
      title: tr("processing.active_title", "Обработка записи"),
      copy: tr("processing.active_speakers_copy", "Мы еще определяем, кто говорит. Расшифровка появится, когда это закончится."),
      canCheck: false,
      canStartNewAttempt: false,
      showRefresh: false,
    };
  };

  const renderProcessingCountdown = (detail, projection) => {
    stopProcessingRecoveryCountdown();
    const countdown = detail.querySelector("[data-processing-countdown]");
    if (!countdown || !["retryable", "unknown_outcome"].includes(projection?.retry_class)) {
      if (countdown) {
        countdown.hidden = true;
        countdown.textContent = "";
        delete countdown.dataset.seconds;
      }
      return null;
    }
    const update = () => {
      const seconds = processingServerSecondsRemaining(
        projection,
        Date.now(),
        processingServerClockOffset(detail),
      );
      if (seconds === null) {
        countdown.hidden = true;
        countdown.textContent = "";
        delete countdown.dataset.seconds;
        return null;
      }
      countdown.hidden = false;
      countdown.textContent = processingCountdownCopy(
        seconds,
        projection?.next_attempt_source,
        projection?.next_attempt_at,
        Number(projection?.attempt_ordinal ?? detail.dataset.processingAttemptOrdinal ?? 0) > 1
          && (
            projection?.content_available === true
            || detail.dataset.processingTranscriptContentReady === "true"
            || detail.dataset.processingTranscriptVisible === "true"
          ),
      );
      countdown.dataset.seconds = String(seconds);
      return seconds;
    };
    const seconds = update();
    if (seconds !== null && seconds > 0) {
      processingRecoveryCountdownTimer = window.setInterval(update, 1000);
    }
    return seconds;
  };

  const scheduleProcessingRecoveryPolling = (detail, projection) => {
    stopProcessingRecoveryPolling();
    if (processingRecoveryActionRequest !== null || processingTerminalFailure(projection)) return;
    const transcriptReady = typeof processingTranscriptReady === "function"
      ? processingTranscriptReady(projection)
      : false;
    const summaryState = processingSummaryState(projection);
    const terminalProjection = processingTerminalFailure(projection);
    const attemptOrdinal = Number(projection?.attempt_ordinal ?? 0);
    const replacementContentPending = Number.isSafeInteger(attemptOrdinal)
      && attemptOrdinal > 1
      && String(projection?.state || "").toLowerCase() === "processed"
      && detail.dataset.processingPublishedAttempt !== String(attemptOrdinal);
    const shouldPoll = !terminalProjection && (
      (typeof processingTranscriptReady === "function" && !transcriptReady)
      || processingSummaryPending(summaryState)
      || projection?.retry_class === "retryable" && projection?.next_attempt_at != null
      || projection?.retry_class === "unknown_outcome"
      || projection?.attempt_in_flight === true
      || replacementContentPending
    );
    if (!shouldPoll || !detail.dataset.processingStatusUrl) return;
    const remaining = processingServerSecondsRemaining(
      projection,
      Date.now(),
      processingServerClockOffset(detail),
    );
    const delay = document.hidden || remaining === null
      ? 15000
      : projection?.attempt_in_flight === true || processingSummaryPending(summaryState)
      ? 15000
      : remaining > 0
      ? Math.max(1000, remaining * 1000)
      : 1000;
    processingRecoveryPollTimer = window.setTimeout(() => {
      void refreshProcessingStatus();
    }, delay);
  };

  const refreshPlaybackContent = (current, next) => {
    if (!current.querySelector("[data-playback-player]") || !next.querySelector("[data-playback-player]")
      || !current.dataset.meetingId || !current.dataset.mediaRevisionId
      || ["meetingId", "workspaceId", "mediaRevisionId", "sourceMode"].some(key => current.dataset[key] !== next.dataset[key])) return false;
    // Keep the live audio, comments and draft attached; only transcript-owned controls change.
    for (const selector of [".playback-speaker-overview", "[data-playback-avatars]", "[data-playback-listen-menu]"]) {
      const target = current.querySelector(selector), replacement = next.querySelector(selector);
      if (target && replacement) target.replaceChildren(...replacement.childNodes);
    }
    const timeline = current.querySelector("[data-speaker-timeline]"), nextTimeline = next.querySelector("[data-speaker-timeline]");
    if (timeline && nextTimeline) {
      const intervalDialog = current.querySelector("[data-timeline-interval-dialog]");
      const active = document.activeElement;
      const focusedOpener = active?.matches("[data-timeline-intervals]") && timeline.contains(active);
      const restoreFocus = focusedOpener || intervalDialog?.contains(active);
      const speakerKey = focusedOpener ? active.closest("[data-speaker-lane]").dataset.speakerKey : intervalDialog?.dataset.speakerKey;
      if (intervalDialog?.open) intervalDialog.close();
      const wrapper = nextTimeline.closest("[data-speaker-timeline-shell]");
      if (wrapper && !timeline.closest("[data-speaker-timeline-shell]")) timeline.replaceWith(wrapper);
      else {
        timeline.replaceChildren(...nextTimeline.childNodes);
        Object.assign(timeline.dataset, nextTimeline.dataset);
      }
      if (restoreFocus) {
        const lane = Array.from(current.querySelectorAll("[data-speaker-lane]")).find(node => node.dataset.speakerKey === speakerKey);
        (lane?.querySelector("[data-timeline-intervals]") || current.querySelector("[data-playback-toggle]"))?.focus();
      }
    }
    const manager = current.querySelector("[data-speaker-manager]"), nextManager = next.querySelector("[data-speaker-manager]");
    if (nextManager) {
      if (!manager) current.querySelector(".playback-tools")?.append(nextManager);
      else if (current.dataset.processingResultId !== next.dataset.processingResultId) manager.replaceWith(nextManager);
    } else manager?.remove();
    for (const selector of ["[data-playback-timeline-toggle]", "[data-playback-next]"]) {
      const target = current.querySelector(selector), replacement = next.querySelector(selector);
      if (target && replacement) target.disabled = replacement.disabled;
    }
    for (const selector of [".speaker-timeline-resize-row", "[data-playback-carousel]", "[data-playback-comment]"]) {
      const target = current.querySelector(selector), replacement = next.querySelector(selector);
      if (target && replacement) target.hidden = replacement.hidden;
    }
    const listen = current.querySelector("[data-playback-listen-toggle]")?.parentElement;
    const nextListen = next.querySelector("[data-playback-listen-toggle]")?.parentElement;
    if (listen && nextListen) listen.hidden = nextListen.hidden;
    for (const key of ["processingResultId", "commentsAvailable", "commentsCanComment", "playbackReason"]) current.dataset[key] = next.dataset[key] || "";
    speakerTimelineResizeHandlers.get(current.querySelector("[data-speaker-timeline-shell]"))?.();
    current.dataset.playbackContextChanged = "true";
    return true;
  };

  const refreshProcessingDetailContentOnce = async (
    detail,
    projection,
    { resetRetryBudget = false, forceSummary = false, summaryTemplate = null } = {},
  ) => {
    if (detail.dataset.requestedSummaryTemplate && !forceSummary) return false;
    if (forceSummary && summaryTemplate) detail.dataset.requestedSummaryTemplate = summaryTemplate;
    if (resetRetryBudget) delete detail.dataset.processingContentRefreshRetryCount;
    const transcriptReady = processingTranscriptReady(projection);
    const summaryReady = ["available", "partial"].includes(processingSummaryState(projection).toLowerCase());
    const summaryDisplayState = summaryReady ? "available"
      : processingSummaryPending(processingSummaryState(projection)) ? "processing"
      : ["failed", "unavailable"].includes(processingSummaryState(projection)) ? "unavailable" : "deferred";
    const refreshSummaryState = transcriptReady && detail.dataset.summaryRenderedState
      && detail.dataset.summaryRenderedState !== summaryDisplayState;
    const attemptOrdinal = Number(projection?.attempt_ordinal ?? 0);
    const refreshReplacement = Number.isSafeInteger(attemptOrdinal)
      && attemptOrdinal > 1
      && String(projection?.state || "").toLowerCase() === "processed"
      && detail.dataset.processingPublishedAttempt !== String(attemptOrdinal);
    const refreshTranscript = transcriptReady
      && detail.dataset.processingTranscriptContentReady !== "true";
    const refreshSummary = forceSummary || (summaryReady
      && detail.dataset.processingSummaryContentReady !== "true");
    if (!refreshTranscript && !refreshSummary && !refreshReplacement && !refreshSummaryState) return false;
    let pollUrl = detail.dataset.playbackPollUrl;
    if (!pollUrl) return false;
    if (summaryTemplate) {
      const url = new URL(pollUrl, window.location.href);
      url.searchParams.set("summary_format", summaryTemplate);
      pollUrl = url.href;
    }
    const titleVersion = detail.querySelector("[name='expected_version']")?.value;
    const refreshGeneration = processingRecoveryGeneration;
    const refreshScheduleGeneration = detail.dataset.processingScheduleGeneration || "0";
    const refreshClaim = [
      refreshGeneration,
      refreshScheduleGeneration,
      projection?.updated_at || "",
      transcriptReady,
      summaryReady,
      refreshReplacement,
      summaryDisplayState,
      summaryTemplate,
    ].join("|");
    if (detail.dataset.processingContentRefreshClaim === refreshClaim) return false;
    detail.dataset.processingContentRefreshClaim = refreshClaim;
    const refreshIsCurrent = () => (
      detail.isConnected
      && refreshGeneration === processingRecoveryGeneration
      && (detail.dataset.processingScheduleGeneration || "0") === refreshScheduleGeneration
      && detail.dataset.processingContentRefreshClaim === refreshClaim
      && processingProjectionMatchesDetail(detail, projection)
      && (!summaryTemplate || detail.dataset.requestedSummaryTemplate === summaryTemplate)
    );
    const releaseRefreshClaim = () => {
      if (detail.dataset.processingContentRefreshClaim === refreshClaim) {
        delete detail.dataset.processingContentRefreshClaim;
      }
    };
    const discardStaleRefresh = () => {
      if (refreshIsCurrent()) return false;
      releaseRefreshClaim();
      return true;
    };
    const retryFragmentRefresh = () => {
      releaseRefreshClaim();
      const retryCount = Number(detail.dataset.processingContentRefreshRetryCount || "0") + 1;
      if (retryCount > 3) {
        delete detail.dataset.processingContentRefreshRetryCount;
        stopProcessingRecoveryPolling();
        processingRecoveryPollTimer = window.setTimeout(() => {
          processingRecoveryPollTimer = null;
          if (detail.isConnected && refreshGeneration === processingRecoveryGeneration
            && (!summaryTemplate || detail.dataset.requestedSummaryTemplate === summaryTemplate)) {
            if (forceSummary) void refreshProcessingDetailContentOnce(detail, projection, { forceSummary, summaryTemplate });
            else void refreshProcessingStatus({ force: true, generation: refreshGeneration });
          }
        }, 15000);
        return;
      }
      detail.dataset.processingContentRefreshRetryCount = String(retryCount);
      if (processingRecoveryPollTimer !== null) stopProcessingRecoveryPolling();
      window.setTimeout(() => {
        if (detail.isConnected && (!summaryTemplate || detail.dataset.requestedSummaryTemplate === summaryTemplate)) {
          void refreshProcessingDetailContentOnce(detail, projection, { forceSummary, summaryTemplate });
        }
      }, Math.min(2000 * retryCount, 8000));
    };
    try {
      const response = await fetch(pollUrl, {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          "HX-Request": "true",
          ...(detail.dataset.cabinetEmbedded === "true" ? { "X-GRAF-Client": "desktop" } : {}),
        },
      });
      if (discardStaleRefresh() || await recoverMeetingDetailFromResponse(response)) return false;
      if (!response.ok) {
        retryFragmentRefresh();
        return false;
      }
      const responseText = await response.text();
      if (discardStaleRefresh()) return false;
      const fragment = new DOMParser().parseFromString(responseText, "text/html");
      const nextDetail = fragment.querySelector("[data-playback-poll-url]");
      const currentPlayback = detail.nextElementSibling?.matches?.(".detail-playback")
        ? detail.nextElementSibling
        : null;
      const nextPlayback = fragment.querySelector(".detail-playback");
      const sharedVersionChanged = detail === sharedLinkContext?.detail
        && nextDetail?.dataset.shareMediaVersion !== detail.dataset.shareMediaVersion;
      if (!nextDetail || ((refreshReplacement || sharedVersionChanged) && (!currentPlayback || !nextPlayback))) {
        retryFragmentRefresh();
        return false;
      }
      if (forceSummary && (nextDetail.dataset.summaryRenderedState !== "available"
        || (summaryTemplate && nextDetail.querySelector("[data-summary-format-controls]")?.dataset.currentTemplateKey !== summaryTemplate))) {
        retryFragmentRefresh();
        return false;
      }
      nextDetail.dataset.processingTranscriptContentReady =
        refreshTranscript ? "true" : detail.dataset.processingTranscriptContentReady || "false";
      nextDetail.dataset.processingSummaryContentReady =
        refreshSummary ? "true" : detail.dataset.processingSummaryContentReady || "false";
      if (refreshReplacement) {
        nextDetail.dataset.processingPublishedAttempt = String(attemptOrdinal);
      }
      if (discardStaleRefresh()) return false;
      if (titleVersion !== detail.querySelector("[name='expected_version']")?.value) {
        retryFragmentRefresh();
        return false;
      }
      const refreshTouchesPlayback = Boolean(
        currentPlayback && nextPlayback && (refreshReplacement || refreshTranscript || sharedVersionChanged)
      );
      const playbackContentWillReplace = Boolean(
        refreshTouchesPlayback && (
          refreshReplacement
          || (typeof currentPlayback.querySelector === "function" && !currentPlayback.querySelector("[data-playback-player]"))
          || (typeof nextPlayback.querySelector === "function" && !nextPlayback.querySelector("[data-playback-player]"))
          || !currentPlayback.dataset?.meetingId
          || !currentPlayback.dataset?.mediaRevisionId
          || ["meetingId", "workspaceId", "mediaRevisionId", "sourceMode"].some(
            (key) => currentPlayback.dataset?.[key] !== nextPlayback.dataset?.[key]
          )
        )
      );
      const activeCommentDraft = playbackContentWillReplace
        && typeof currentPlayback.querySelector === "function"
        && Boolean(currentPlayback.querySelector(".playback-comment-editor, .playback-comments textarea"));
      const blockingDialogSelector = playbackContentWillReplace
        ? "dialog[open]"
        : "dialog[open]:not([data-timeline-interval-dialog])";
      const busyDialogOrForm = Boolean(
        (typeof detail.querySelector === "function"
          && detail.querySelector("dialog[open], [data-speaker-inline-form], [data-speaker-name-form]:not([hidden])"))
        || (refreshTouchesPlayback
          && typeof currentPlayback.querySelector === "function"
          && currentPlayback.querySelector("[data-speaker-inline-form], [data-speaker-name-form]:not([hidden])"))
        || activeCommentDraft
        || (typeof document !== "undefined"
          && typeof document.querySelector === "function"
          && document.querySelector(blockingDialogSelector))
      );
      if (busyDialogOrForm) {
        updateSharedLinkPosition(detail);
        retryFragmentRefresh();
        return false;
      }
      if (titleEditorActive() && !meetingTitleEditor.refreshDetail(nextDetail)) {
        updateSharedLinkPosition(detail);
        retryFragmentRefresh();
        return false;
      }
      releaseRefreshClaim();
      stopProcessingRecoveryCountdown();
      stopProcessingRecoveryPolling();
      const selectedTab = detail.querySelector('[data-detail-tab][aria-selected="true"]')?.dataset.detailTab;
      const focusedID = detail.contains?.(document.activeElement) ? document.activeElement?.id : null;
      if (refreshReplacement) {
        currentPlayback?.querySelector("audio")?.pause();
        if (currentPlayback && nextPlayback) currentPlayback.replaceWith(nextPlayback);
      } else if ((refreshTranscript || sharedVersionChanged) && currentPlayback && nextPlayback
          && !refreshPlaybackContent(currentPlayback, nextPlayback)) {
        currentPlayback.querySelector("audio")?.pause();
        currentPlayback.replaceWith(nextPlayback);
      }
      if (!titleEditorActive()) detail.replaceWith(nextDetail);
      updateSharedLinkPosition(detail, nextDetail);
      window.setTimeout(() => {
        initCabinet();
        if (selectedTab && typeof activateDetailTab === "function") activateDetailTab(selectedTab, { updateUrl: false });
        if (focusedID) document.getElementById(focusedID)?.focus({ preventScroll: true });
      }, 0);
      return true;
    } catch {
      retryFragmentRefresh();
      return false;
    }
  };

  const renderProcessingProjection = (detail, projection) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (!processingProjectionMatchesDetail(detail, projection) || processingProjectionIsStale(detail, projection)) return false;
    const updatedAt = processingTimestamp(projection?.updated_at);
    if (updatedAt !== null) detail.dataset.processingProjectionUpdatedAt = projection.updated_at;
    if (typeof projection?.workflow_id === "string" && projection.workflow_id) {
      detail.dataset.processingWorkflowId = projection.workflow_id;
    }
    const attemptOrdinal = Number(projection?.attempt_ordinal);
    if (Number.isSafeInteger(attemptOrdinal) && attemptOrdinal > 0) {
      detail.dataset.processingAttemptOrdinal = String(attemptOrdinal);
    }
    const scheduleGeneration = Number(projection?.schedule_generation);
    detail.dataset.processingScheduleGeneration = Number.isSafeInteger(scheduleGeneration) && scheduleGeneration >= 0
      ? String(scheduleGeneration)
      : "0";
    detail.dataset.processingReasonCode = String(projection?.reason_code || "").toLowerCase();
    detail.dataset.processingManualAction = String(projection?.manual_action || "none");
    detail.dataset.processingTerminal = processingTerminalFailure(projection) ? "true" : "false";
    const serverTime = processingTimestamp(projection?.server_time);
    if (serverTime !== null) {
      detail.dataset.processingServerClockOffsetMs = String(serverTime - Date.now());
    } else {
      delete detail.dataset.processingServerClockOffsetMs;
    }
    delete detail.dataset.processingRecoveryError;
    const transcriptReady = processingTranscriptReady(projection);
    const statusLabel = detail.querySelector("[data-meeting-status-label]");
    const projectionState = String(projection?.state || "").toLowerCase();
    const retryClass = String(projection?.retry_class || "none");
    const reason = String(projection?.reason_code || "").toLowerCase();
    if (statusLabel) {
      statusLabel.textContent = retryClass === "terminal"
        || ["failed_terminal", "blocked", "canceled"].includes(projectionState)
        ? tr("processing.badge_need_help", "Нужна помощь")
        : ["processing_retry_deadline_exceeded", "mediascribe_poll_limit_exceeded"].includes(reason)
        ? tr("processing.badge_need_check", "Нужна проверка")
        : transcriptReady && projectionState === "processed"
        ? tr("processing.badge_ready", "Готово")
        : tr("processing.badge_processing", "Обрабатывается");
    }
    const transcriptState = processingArtifactState(projection, "transcript");
    const transcriptVisible = transcriptReady;
    const terminalTranscript = ["failed", "unavailable"].includes(transcriptState);
    const transcript = detail.querySelector("[data-playback-transcript]");
    const pending = detail.querySelector("[data-transcript-pending]");
    if (transcript) {
      transcript.hidden = !transcriptVisible;
      transcript.setAttribute("aria-hidden", transcriptVisible ? "false" : "true");
    }
    const terminalProcessing = processingTerminalFailure(projection);
    if (pending) pending.hidden = transcriptVisible || terminalTranscript || terminalProcessing;
    detail.dataset.processingTranscriptVisible = transcriptVisible ? "true" : "false";
    const replacementAttempt = Number(
      projection?.attempt_ordinal ?? detail.dataset.processingAttemptOrdinal ?? 0,
    ) > 1 && (
      projection?.content_available === true
      || detail.dataset.processingTranscriptContentReady === "true"
      || detail.dataset.processingTranscriptVisible === "true"
    );
    const replacementPublished = detail.dataset.processingPublishedAttempt === String(attemptOrdinal);
    const replacementActive = replacementAttempt
      && !terminalProcessing
      && (projectionState !== "processed" || !replacementPublished);
    detail.dataset.processingReplacementActive = replacementActive ? "true" : "false";
    if (replacementActive) {
      const popover = detail.querySelector("[data-summary-format-popover]");
      if (popover) {
        if (popover.matches(":popover-open")) popover.hidePopover();
        popover.hidden = true;
      }
      detail.querySelector("[data-summary-format-button]")?.setAttribute("aria-expanded", "false");
    }
    updateProcessingExportVisibility(transcriptReady);
    detail.dataset.processingRetryClass = String(projection?.retry_class || "none");
    detail.dataset.processingSummaryStatus = processingSummaryState(projection);

    const sourceState = String(projection?.state || "").toLowerCase() === "not_submitted"
      ? "active"
      : "ready";
    updateProcessingStage(
      detail,
      "source",
      sourceState,
      sourceState === "ready" ? tr("common.saved", "Сохранено") : tr("processing.stage_awaiting_send", "Ожидаем отправку"),
    );
    updateProcessingStage(
      detail,
      "transcript",
      transcriptReady ? "ready" : ["failed", "unavailable"].includes(transcriptState) ? "unavailable" : "active",
      transcriptReady
        ? tr("processing.stage_ready", "Готово")
        : ["failed", "unavailable"].includes(transcriptState)
        ? tr("processing.stage_unavailable", "Недоступно")
        : tr("processing.stage_preparing_singular", "Готовится"),
    );
    const diarizationState = processingArtifactState(projection, "diarization");
    updateProcessingStage(
      detail,
      "diarization",
      processingArtifactVisible(projection, "diarization")
        ? "ready"
        : ["failed", "unavailable"].includes(diarizationState) ? "unavailable" : "active",
      processingArtifactVisible(projection, "diarization")
        ? tr("processing.stage_ready", "Готово")
        : ["failed", "unavailable"].includes(diarizationState)
        ? tr("processing.stage_unavailable", "Недоступно")
        : tr("processing.stage_diarizing", "Определяются"),
    );
    const summaryState = processingSummaryState(projection);
    const summaryCopy = processingSummaryCopy(
      summaryState,
      detail.dataset.storedOutcomesAvailable === "true",
      transcriptReady,
    );
    const summaryStatus = detail.querySelector("[data-processing-summary-status]");
    if (summaryStatus) {
      summaryStatus.hidden = !summaryCopy;
      summaryStatus.textContent = summaryCopy?.[0] || "";
      summaryStatus.dataset.state = summaryCopy?.[1] || "";
    }
    updateProcessingStage(
      detail,
      "summary",
      ["available", "partial"].includes(summaryState) ? "ready"
        : ["failed", "unavailable"].includes(summaryState) ? "unavailable"
        : "active",
      summaryState === "available" ? tr("processing.stage_ready", "Готово")
        : summaryState === "partial" ? tr("processing.stage_partial", "Доступно частично")
        : ["failed", "unavailable"].includes(summaryState) ? tr("processing.stage_unavailable", "Недоступно")
        : summaryState === "not_requested" ? tr("processing.stage_not_requested", "Не запрошены") : tr("processing.stage_preparing_plural", "Готовятся"),
    );

    const recovery = detail.querySelector("[data-processing-recovery]");
    if (!recovery) return true;
    const copy = processingRecoveryCopy(projection, transcriptReady, replacementPublished);
    recovery.dataset.processingReplacement = replacementAttempt ? "true" : "false";
    if (replacementActive) {
      detail.nextElementSibling?.querySelector?.("audio")?.pause();
    }
    const showSurface = copy !== null;
    recovery.hidden = !showSurface;
    recovery.dataset.state = copy?.state || "ready";
    updateProcessingStepper(recovery, {
      transcriptReady,
      summaryState,
      copyState: copy?.state || "ready",
    });
    const title = recovery.querySelector("[data-processing-recovery-title]");
    const message = recovery.querySelector("[data-processing-recovery-copy]");
    if (title) title.textContent = copy?.title || tr("processing.complete_title", "Обработка завершена");
    if (message) message.textContent = copy?.copy || "";
    const countdownSeconds = processingRecoveryActionRequest !== null || copy?.showCountdown !== true
      ? null
      : renderProcessingCountdown(detail, projection);
    if (countdownSeconds === null || copy?.showCountdown !== true) {
      resetProcessingRecoveryCountdown(detail);
    }
    const check = recovery.querySelector("[data-processing-check]");
    const newAttempt = recovery.querySelector("[data-processing-new-attempt]");
    const reprocess = recovery.querySelector("[data-processing-reprocess-open]");
    const uploadAnother = recovery.querySelector("[data-processing-upload-another]");
    const refresh = recovery.querySelector("[data-processing-refresh]");
    const busyAction = recovery.dataset.processingBusyAction || "";
    const busy = processingRecoveryRequest !== null
      || processingRecoveryActionRequest !== null
      || projection?.attempt_in_flight === true;
    recovery.setAttribute("aria-busy", busy ? "true" : "false");
    if (check) {
      check.hidden = !copy?.canCheck && !(busy && busyAction === "check");
      check.disabled = busy || !copy?.canCheck;
      check.setAttribute("aria-busy", busy && busyAction === "check" ? "true" : "false");
      check.textContent = busy && busyAction === "check"
        ? copy?.busyLabel || tr("processing.checking", "Проверяем…")
        : copy?.checkLabel || tr("processing.check_action", "Проверить обработку");
    }
    if (newAttempt) {
      newAttempt.hidden = !copy?.canStartNewAttempt && !(busy && busyAction === "new_attempt");
      newAttempt.disabled = busy || !copy?.canStartNewAttempt;
      newAttempt.setAttribute("aria-busy", busy && busyAction === "new_attempt" ? "true" : "false");
      newAttempt.textContent = busy && busyAction === "new_attempt"
        ? tr("processing.starting", "Запускаем…")
        : tr("processing.start_over", "Начать обработку заново");
    }
    if (reprocess) {
      const canReprocess = copy?.canReprocess === true
        && detail.dataset.processingReprocessAvailable === "true";
      reprocess.hidden = !canReprocess && !(busy && busyAction === "reprocess");
      reprocess.disabled = busy || !canReprocess;
      reprocess.setAttribute("aria-busy", busy && busyAction === "reprocess" ? "true" : "false");
      reprocess.textContent = copy?.reprocessLabel || tr("processing.reprocess_action", "Повторно обработать запись");
    }
    if (uploadAnother) {
      uploadAnother.hidden = !copy?.canUploadAnother;
      uploadAnother.href = copy?.uploadWithoutArchive
        ? uploadAnother.dataset.noArchiveHref
        : uploadAnother.dataset.defaultHref;
      uploadAnother.textContent = copy?.uploadWithoutArchive
        ? tr("processing.upload_without_audio", "Загрузить без сохранения аудио")
        : tr("processing.upload_another_file", "Загрузить другой файл");
    }
    if (refresh) refresh.hidden = !copy?.showRefresh;
    const summaryAnnouncement = summaryCopy?.[0] || "";
    const announcement = replacementActive
      ? tr("processing.announce_replacement_active", "Готовим новую версию.")
      : replacementAttempt && terminalProcessing
      ? tr("processing.announce_replacement_failed", "Не удалось подготовить новую версию. Текущая версия не изменилась.")
      : transcriptReady
      ? `${tr("processing.announce_transcript_ready", "Расшифровка и спикеры готовы.")}${summaryAnnouncement ? ` ${summaryAnnouncement}` : ""}`
      : `${copy?.title || tr("processing.active_title", "Обработка записи")}. ${copy?.copy || ""}`;
    const signature = replacementActive
      ? "replacement-active"
      : [
        projection?.state,
        projection?.retry_class,
        projection?.attempt_in_flight,
        transcriptReady,
        processingArtifactVisible(projection, "diarization"),
        summaryState,
      ].join("|");
    announceProcessingChange(detail, announcement, signature);
    scheduleProcessingRecoveryPolling(detail, projection);
    return true;
  };

  const focusProcessingRecovery = (detail) => {
    const focus = () => {
      if (!detail.isConnected) return;
      const check = detail.querySelector("[data-processing-check]");
      const newAttempt = detail.querySelector("[data-processing-new-attempt]");
      const reprocess = detail.querySelector("[data-processing-reprocess-open]");
      const title = detail.querySelector("[data-processing-recovery-title]");
      const titleVisible = title && !title.hidden && !title.closest("[hidden]");
      const target = check && !check.hidden && !check.disabled
        ? check
        : newAttempt && !newAttempt.hidden && !newAttempt.disabled
        ? newAttempt
        : reprocess && !reprocess.hidden && !reprocess.disabled
        ? reprocess
        : titleVisible
        ? title
        : detail;
      try {
        target.focus({ preventScroll: true });
      } catch {
        target.focus();
      }
    };
    if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(focus);
    else focus();
  };

  const setProcessingRecoveryBusy = (detail, busy, action = "check") => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const recovery = detail.querySelector("[data-processing-recovery]");
    if (!recovery) return;
    recovery.setAttribute("aria-busy", busy ? "true" : "false");
    if (busy) recovery.dataset.processingBusyAction = action;
    else delete recovery.dataset.processingBusyAction;
    const check = recovery.querySelector("[data-processing-check]");
    const newAttempt = recovery.querySelector("[data-processing-new-attempt]");
    const reprocess = recovery.querySelector("[data-processing-reprocess-open]");
    if (check) {
      if (busy && action === "check") check.hidden = false;
      check.disabled = busy;
      check.setAttribute("aria-busy", busy && action === "check" ? "true" : "false");
      const preparing = detail.dataset.processingManualAction === "retry_preparation";
      check.textContent = busy && action === "check"
        ? preparing ? tr("processing.starting_prep", "Запускаем подготовку…") : tr("processing.checking", "Проверяем…")
        : preparing ? tr("processing.retry_prep", "Повторить подготовку") : tr("processing.check_action", "Проверить обработку");
    }
    if (newAttempt) {
      if (busy && action === "new_attempt") newAttempt.hidden = false;
      newAttempt.disabled = busy;
      newAttempt.setAttribute("aria-busy", busy && action === "new_attempt" ? "true" : "false");
      newAttempt.textContent = busy && action === "new_attempt"
        ? tr("processing.starting", "Запускаем…")
        : tr("processing.start_over", "Начать обработку заново");
    }
    if (reprocess) {
      if (busy && action === "reprocess") reprocess.hidden = false;
      reprocess.disabled = busy;
      reprocess.setAttribute("aria-busy", busy && action === "reprocess" ? "true" : "false");
      reprocess.textContent = tr("processing.reprocess_action", "Повторно обработать запись");
    }
  };

  const processingRecoveryActionFailureCopy = (status, manualAction) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const preparation = manualAction === "retry_preparation";
    if (status === 401 || status === 403) {
      return [
        preparation
          ? tr("processing.prep_retry_failed_title", "Не удалось повторить подготовку")
          : tr("processing.check_failed_title", "Не удалось проверить обработку"),
        tr("processing.session_unconfirmed", "Сессия больше не подтверждена. Обновите страницу и войдите снова."),
      ];
    }
    if (status >= 500) {
      return [
        preparation
          ? tr("processing.prep_unavailable_title", "Подготовка временно недоступна")
          : tr("processing.service_unavailable_title", "Сервис обработки временно недоступен"),
        preparation
          ? tr("processing.prep_not_started_later", "Новая попытка подготовки не запущена. Попробуйте еще раз позже.")
          : tr("processing.check_not_started_later", "Проверка не запущена. Попробуйте еще раз позже или обновите страницу."),
      ];
    }
    return [
      preparation
        ? tr("processing.prep_retry_failed_title", "Не удалось повторить подготовку")
        : tr("processing.check_failed_title", "Не удалось проверить обработку"),
      preparation
        ? tr("processing.prep_retry_hint", "Новая попытка не запущена. Нажмите «Повторить подготовку» еще раз позже.")
        : tr("processing.check_retry_hint", "Проверка не завершилась. Нажмите «Проверить обработку» еще раз или обновите страницу."),
    ];
  };

  const renderProcessingRecoveryFailure = (
    detail,
    {
      title = null,
      message = null,
      signature = "status-fetch-failed",
      failedAction = "check",
    } = {},
  ) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const resolvedTitle = title ?? tr("processing.status_update_failed", "Не удалось обновить статус обработки");
    resetProcessingRecoveryCountdown(detail);
    stopProcessingRecoveryPolling();
    const recovery = detail.querySelector("[data-processing-recovery]");
    if (!recovery) return;
    delete recovery.dataset.processingBusyAction;
    const transcript = detail.querySelector("[data-playback-transcript]");
    const pending = detail.querySelector("[data-transcript-pending]");
    const transcriptWasVisible = detail.dataset.processingTranscriptVisible === "true";
    if (transcript) {
      transcript.hidden = !transcriptWasVisible;
      transcript.setAttribute("aria-hidden", transcriptWasVisible ? "false" : "true");
    }
    if (pending) pending.hidden = transcriptWasVisible;
    updateProcessingExportVisibility(transcriptWasVisible);
    detail.dataset.processingRecoveryError = "true";
    recovery.hidden = false;
    recovery.dataset.state = "unknown";
    recovery.setAttribute("aria-busy", "false");
    const titleNode = recovery.querySelector("[data-processing-recovery-title]");
    const messageNode = recovery.querySelector("[data-processing-recovery-copy]");
    if (titleNode) titleNode.textContent = resolvedTitle;
    const resolvedMessage = message || (
      transcriptWasVisible
        ? tr("processing.status_check_temp_unavailable", "Проверка временно недоступна. Расшифровка и спикеры остаются доступны; попробуйте проверить статус еще раз позже.")
        : tr("processing.status_check_refresh_hint", "Обновите страницу или нажмите «Проверить обработку» еще раз. Расшифровка появится после подтверждения готовности спикеров.")
    );
    if (messageNode) messageNode.textContent = resolvedMessage;
    const check = recovery.querySelector("[data-processing-check]");
    if (check) {
      check.hidden = failedAction !== "check";
      check.disabled = failedAction !== "check";
      check.setAttribute("aria-busy", "false");
      check.textContent = detail.dataset.processingManualAction === "retry_preparation"
        ? tr("processing.retry_prep", "Повторить подготовку")
        : tr("processing.check_action", "Проверить обработку");
    }
    const newAttempt = recovery.querySelector("[data-processing-new-attempt]");
    if (newAttempt) {
      const canStartNewAttempt = failedAction === "new_attempt"
        && processingNewAttemptAllowed({
          retry_class: detail.dataset.processingRetryClass,
          manual_action: detail.dataset.processingManualAction,
          reason_code: detail.dataset.processingReasonCode,
          attempt_in_flight: false,
        });
      newAttempt.hidden = !canStartNewAttempt;
      newAttempt.disabled = false;
      newAttempt.setAttribute("aria-busy", "false");
      newAttempt.textContent = tr("processing.start_over", "Начать обработку заново");
    }
    const uploadAnother = recovery.querySelector("[data-processing-upload-another]");
    if (uploadAnother) {
      uploadAnother.hidden = detail.dataset.processingManualAction !== "upload_another";
    }
    const refresh = recovery.querySelector("[data-processing-refresh]");
    if (refresh) refresh.hidden = false;
    announceProcessingChange(detail, `${resolvedTitle}. ${resolvedMessage}`, signature);
  };

  const abortProcessingRecoveryStatusRequest = () => {
    const request = processingRecoveryRequest;
    if (!request) return;
    processingRecoveryStatusController?.abort();
    if (processingRecoveryRequest === request) processingRecoveryRequest = null;
    processingRecoveryStatusController = null;
  };

  const refreshProcessingStatus = async ({ force = false, generation = processingRecoveryGeneration } = {}) => {
    const recovery = document.querySelector("[data-processing-recovery]");
    const detail = recovery?.closest("[data-processing-status-url]");
    const statusUrl = detail?.dataset.processingStatusUrl;
    if (!detail || !statusUrl || processingRecoveryActionRequest !== null) return false;
    if (!force && detail.dataset.processingTerminal === "true") return false;
    if (generation !== processingRecoveryGeneration) return false;
    if (processingRecoveryRequest) {
      if (!force) return false;
      abortProcessingRecoveryStatusRequest();
    }
    stopProcessingRecoveryPolling();
    const requestGeneration = generation;
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const requestOptions = {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" },
    };
    if (controller) requestOptions.signal = controller.signal;
    const request = fetch(statusUrl, requestOptions);
    processingRecoveryRequest = request;
    processingRecoveryStatusController = controller;
    try {
      const statusResponse = await request;
      if (requestGeneration !== processingRecoveryGeneration || processingRecoveryRequest !== request) return false;
      if (processingRecoveryRequest === request) processingRecoveryRequest = null;
      if (!detail.isConnected) return false;
      if (await recoverMeetingDetailFromResponse(statusResponse)) return false;
      if (
        requestGeneration !== processingRecoveryGeneration
        || (processingRecoveryRequest !== null && processingRecoveryRequest !== request)
      ) return false;
      if (!statusResponse.ok) throw new Error(`processing_status_${statusResponse.status}`);
      const projection = await statusResponse.json();
      if (!projection || typeof projection !== "object" || !processingProjectionMatchesDetail(detail, projection)) {
        throw new Error("processing_status_invalid");
      }
      const rendered = renderProcessingProjection(detail, projection);
      if (rendered && typeof refreshProcessingDetailContentOnce === "function") {
        await refreshProcessingDetailContentOnce(detail, projection, { resetRetryBudget: true });
      }
      if (!rendered && requestGeneration === processingRecoveryGeneration) {
        processingRecoveryPollTimer = window.setTimeout(() => {
          void refreshProcessingStatus({ force: true });
        }, 1000);
      }
      return rendered;
    } catch (error) {
      if (error?.name === "AbortError" || requestGeneration !== processingRecoveryGeneration) return false;
      if (processingRecoveryRequest !== null && processingRecoveryRequest !== request) return false;
      if (processingRecoveryRequest === request) processingRecoveryRequest = null;
      if (detail.isConnected && detail.dataset.processingTerminal !== "true") {
        if (detail.dataset.processingReplacementActive !== "true") {
          renderProcessingRecoveryFailure(detail);
        }
        processingRecoveryPollTimer = window.setTimeout(() => {
          processingRecoveryPollTimer = null;
          if (
            requestGeneration === processingRecoveryGeneration
            && processingRecoveryActionRequest === null
          ) {
            void refreshProcessingStatus({ force: true, generation: requestGeneration });
          }
        }, 15000);
      }
      return false;
    } finally {
      if (processingRecoveryRequest === request) processingRecoveryRequest = null;
      if (processingRecoveryStatusController === controller) processingRecoveryStatusController = null;
    }
  };

  const processingProjectionFromActionPayload = (detail, payload) => {
    const candidates = [payload?.projection, payload?.processing, payload];
    return candidates.find((candidate) => (
      candidate
      && typeof candidate === "object"
      && (processingOwnsField(candidate, "state")
        || processingOwnsField(candidate, "retry_class")
        || processingOwnsField(candidate, "artifacts"))
      && processingProjectionMatchesDetail(detail, candidate)
    )) || null;
  };

  const runProcessingManualCheck = async (detail, recovery) => {
    if (processingRecoveryActionRequest !== null) return;
    const generation = ++processingRecoveryGeneration;
    resetProcessingRecoveryCountdown(detail);
    stopProcessingRecoveryPolling();
    abortProcessingRecoveryStatusRequest();
    const countdown = recovery.querySelector("[data-processing-countdown]");
    if (countdown) countdown.hidden = true;
    setProcessingRecoveryBusy(detail, true);
    announceProcessingChange(detail, tr("processing.checking_status", "Проверяем статус обработки."), `manual-check-${generation}`);
    const checkUrl = detail.dataset.processingCheckUrl
      || `/api/v1/meetings/${encodeURIComponent(detail.dataset.meetingId || "")}/processing/check`;
    if (!csrfToken || !detail.dataset.meetingId || !checkUrl) {
      const [title] = processingRecoveryActionFailureCopy(
        403,
        detail.dataset.processingManualAction,
      );
      renderProcessingRecoveryFailure(detail, {
        title,
        message: tr("processing.session_not_confirmed", "Сессия не подтверждена. Обновите страницу и войдите снова."),
        signature: `manual-check-failed-${generation}`,
      });
      scheduleProcessingStatusRetry(generation, 1000);
      focusProcessingRecovery(detail);
      return;
    }
    const request = fetch(checkUrl, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify({
        command_id: processingClientCommandId(),
        schedule_generation: Number.parseInt(detail.dataset.processingScheduleGeneration || "0", 10) || 0,
        media_revision_id: detail.dataset.mediaRevisionId || null,
        attempt_ordinal: Number.parseInt(detail.dataset.processingAttemptOrdinal || "0", 10) || null,
      }),
    });
    processingRecoveryActionRequest = request;
    let recoveryHandled = false;
    try {
      const response = await request;
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: detailActionProblemCodes })) {
        recoveryHandled = true;
        return;
      }
      const payload = response.status === 204 ? null : await response.json().catch(() => null);
      if (!response.ok) {
        if (response.status === 409) {
          processingRecoveryActionRequest = null;
          await refreshProcessingStatus({ force: true, generation });
          return;
        }
        const error = new Error(`processing_check_${response.status}`);
        error.status = response.status;
        throw error;
      }
      const projection = processingProjectionFromActionPayload(detail, payload);
      if (projection) renderProcessingProjection(detail, projection);
      processingRecoveryActionRequest = null;
      await refreshProcessingStatus({ force: true, generation });
    } catch (error) {
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      processingRecoveryActionRequest = null;
      const [title, message] = processingRecoveryActionFailureCopy(
        Number(error?.status || 0),
        detail.dataset.processingManualAction,
      );
      renderProcessingRecoveryFailure(detail, {
        title,
        message,
        signature: `manual-check-failed-${generation}`,
      });
      scheduleProcessingStatusRetry(generation);
    } finally {
      if (processingRecoveryActionRequest === request) processingRecoveryActionRequest = null;
      if (generation === processingRecoveryGeneration && !recoveryHandled && detail.isConnected) {
        focusProcessingRecovery(detail);
      }
    }
  };

  const runProcessingNewAttempt = async (detail, recovery) => {
    if (processingRecoveryActionRequest !== null) return;
    const generation = ++processingRecoveryGeneration;
    resetProcessingRecoveryCountdown(detail);
    stopProcessingRecoveryPolling();
    abortProcessingRecoveryStatusRequest();
    setProcessingRecoveryBusy(detail, true, "new_attempt");
    announceProcessingChange(detail, tr("processing.starting_new_attempt", "Запускаем новую обработку записи."), `new-attempt-${generation}`);
    const attemptUrl = detail.dataset.processingAttemptUrl
      || `/api/v1/meetings/${encodeURIComponent(detail.dataset.meetingId || "")}/processing/attempt`;
    if (!csrfToken || !detail.dataset.meetingId || !attemptUrl) {
      renderProcessingRecoveryFailure(detail, {
        title: tr("processing.new_attempt_failed_title", "Не удалось начать обработку заново"),
        message: tr("processing.session_not_confirmed", "Сессия не подтверждена. Обновите страницу и войдите снова."),
        signature: `new-attempt-failed-${generation}`,
        failedAction: "new_attempt",
      });
      scheduleProcessingStatusRetry(generation, 1000);
      focusProcessingRecovery(detail);
      return;
    }
    const request = fetch(attemptUrl, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        "X-CSRF-Token": csrfToken,
      },
    });
    processingRecoveryActionRequest = request;
    let recoveryHandled = false;
    try {
      const response = await request;
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: detailActionProblemCodes })) {
        recoveryHandled = true;
        return;
      }
      const payload = response.status === 204 ? null : await response.json().catch(() => null);
      if (!response.ok) {
        if (response.status === 409) {
          if (payload?.code === "processing_quota_exceeded") {
            processingRecoveryActionRequest = null;
            renderProcessingRecoveryFailure(detail, {
              title: tr("processing.quota_not_refreshed_title", "Лимит расшифровки еще не обновился"),
              message: tr("processing.quota_not_refreshed_copy", "Новая попытка не запущена. Дождитесь обновления лимита и нажмите «Начать обработку заново» еще раз."),
              signature: `new-attempt-quota-${generation}`,
              failedAction: "new_attempt",
            });
            return;
          }
          processingRecoveryActionRequest = null;
          await refreshProcessingStatus({ force: true, generation });
          return;
        }
        const error = new Error(`processing_attempt_${response.status}`);
        error.status = response.status;
        throw error;
      }
      const projection = processingProjectionFromActionPayload(detail, payload);
      if (projection) renderProcessingProjection(detail, projection);
      processingRecoveryActionRequest = null;
      await refreshProcessingStatus({ force: true, generation });
    } catch (error) {
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      processingRecoveryActionRequest = null;
      renderProcessingRecoveryFailure(detail, {
        title: tr("processing.new_attempt_failed_title", "Не удалось начать обработку заново"),
        message: Number(error?.status || 0) === 409
          ? tr("processing.new_attempt_unavailable_copy", "Новая попытка сейчас недоступна. Обновите страницу, чтобы увидеть актуальный статус.")
          : tr("processing.new_attempt_retry_later_copy", "Новая попытка не запущена. Обновите страницу и попробуйте еще раз позже."),
        signature: `new-attempt-failed-${generation}`,
        failedAction: "new_attempt",
      });
      scheduleProcessingStatusRetry(generation);
    } finally {
      if (processingRecoveryActionRequest === request) processingRecoveryActionRequest = null;
      if (generation === processingRecoveryGeneration && !recoveryHandled && detail.isConnected) {
        focusProcessingRecovery(detail);
      }
    }
  };

  const restoreProcessingReprocessFocus = () => {
    if (!(processingReprocessReturnFocus instanceof HTMLElement)) return;
    const menu = processingReprocessReturnFocus.closest('[role="menu"]');
    if (menu?.hidden) {
      menu.hidden = false;
      document.querySelector('[data-meeting-panel-open="more"]')
        ?.setAttribute("aria-expanded", "true");
    }
    if (isUsableFocusTarget(processingReprocessReturnFocus)) {
      processingReprocessReturnFocus.focus({ preventScroll: true });
    } else {
      restoreMeetingActionFocus(processingReprocessReturnFocus);
    }
    processingReprocessReturnFocus = null;
  };

  const setProcessingReprocessDialogBusy = (dialog, busy) => {
    const form = dialog.querySelector("[data-processing-reprocess-form]");
    const submit = dialog.querySelector("[data-processing-reprocess-submit]");
    form?.setAttribute("aria-busy", busy ? "true" : "false");
    if (submit) {
      submit.disabled = busy;
      submit.textContent = busy
        ? tr("processing.reprocess_busy", "Готовим…")
        : tr("processing.reprocess_submit", "Подготовить");
    }
    dialog.querySelectorAll("[data-processing-reprocess-cancel]").forEach((button) => {
      button.disabled = busy;
    });
  };

  const setProcessingReprocessError = (dialog, message = "") => {
    const error = dialog.querySelector("[data-processing-reprocess-error]");
    if (!error) return;
    error.hidden = !message;
    error.textContent = message;
  };

  const runProcessingReprocess = async (detail, dialog) => {
    if (processingRecoveryActionRequest !== null) return;
    const submit = dialog.querySelector("[data-processing-reprocess-submit]");
    const reprocessUrl = detail.dataset.processingReprocessUrl;
    if (
      !csrfToken
      || !detail.dataset.meetingId
      || !detail.dataset.processingWorkflowId
      || !detail.dataset.mediaRevisionId
      || !reprocessUrl
    ) {
      setProcessingReprocessError(
        dialog,
        tr("processing.reprocess_version_unconfirmed", "Не удалось подтвердить актуальную версию встречи. Обновите страницу и попробуйте снова."),
      );
      return;
    }
    const generation = ++processingRecoveryGeneration;
    resetProcessingRecoveryCountdown(detail);
    stopProcessingRecoveryPolling();
    abortProcessingRecoveryStatusRequest();
    setProcessingRecoveryBusy(detail, true, "reprocess");
    setProcessingReprocessDialogBusy(dialog, true);
    setProcessingReprocessError(dialog);
    const languageSelect = dialog.querySelector("[data-reprocess-language]")
      || detail.querySelector("[data-reprocess-language]")
      || document.querySelector("[data-reprocess-language]");
    const reprocessLanguage = languageSelect?.value?.trim() || "";
    const requestBody = {
      expected_workflow_id: detail.dataset.processingWorkflowId,
      expected_media_revision_id: detail.dataset.mediaRevisionId,
    };
    if (reprocessLanguage) requestBody.language = reprocessLanguage;
    const request = fetch(reprocessUrl, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify(requestBody),
    });
    processingRecoveryActionRequest = request;
    let recoveryHandled = false;
    try {
      const response = await request;
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: detailActionProblemCodes })) {
        recoveryHandled = true;
        return;
      }
      const payload = response.status === 204 ? null : await response.json().catch(() => null);
      if (!response.ok) {
        const failure = new Error(`processing_reprocess_${response.status}`);
        failure.status = response.status;
        throw failure;
      }
      processingRecoveryActionRequest = null;
      const projection = processingProjectionFromActionPayload(detail, payload);
      if (projection) renderProcessingProjection(detail, projection);
      setProcessingReprocessDialogBusy(dialog, false);
      dialog.close();
      processingReprocessReturnFocus = null;
      await refreshProcessingStatus({ force: true, generation });
      if (detail.isConnected) focusProcessingRecovery(detail);
    } catch (error) {
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      processingRecoveryActionRequest = null;
      setProcessingRecoveryBusy(detail, false, "reprocess");
      setProcessingReprocessDialogBusy(dialog, false);
      setProcessingReprocessError(
        dialog,
        Number(error?.status || 0) === 409
          ? tr("processing.reprocess_stale", "Страница встречи устарела. Закройте окно, обновите статус и подтвердите запуск снова.")
          : Number(error?.status || 0) === 401 || Number(error?.status || 0) === 403
          ? tr("processing.session_unconfirmed", "Сессия больше не подтверждена. Обновите страницу и войдите снова.")
          : tr("processing.reprocess_failed", "Повторная обработка не запущена. Попробуйте еще раз позже."),
      );
      submit?.focus({ preventScroll: true });
      scheduleProcessingStatusRetry(generation);
    } finally {
      if (processingRecoveryActionRequest === request) processingRecoveryActionRequest = null;
      if (recoveryHandled) processingReprocessReturnFocus = null;
    }
  };

  const initProcessingReprocess = () => {
    const dialog = document.querySelector("[data-processing-reprocess-dialog]");
    const detail = document.querySelector("[data-processing-reprocess-url]");
    if (!dialog || !detail || typeof dialog.showModal !== "function") return;
    const closeDialog = (restoreFocus = true) => {
      if (processingRecoveryActionRequest !== null) return;
      if (dialog.open) dialog.close();
      setProcessingReprocessDialogBusy(dialog, false);
      setProcessingReprocessError(dialog);
      if (restoreFocus) restoreProcessingReprocessFocus();
      else processingReprocessReturnFocus = null;
    };
    document.querySelectorAll("[data-processing-reprocess-open]").forEach((opener) => {
      if (opener.dataset.processingReprocessReady === "true") return;
      opener.dataset.processingReprocessReady = "true";
      opener.addEventListener("click", () => {
        processingReprocessReturnFocus = opener;
        setProcessingReprocessDialogBusy(dialog, false);
        setProcessingReprocessError(dialog);
        dialog.showModal();
        dialog.querySelector("#processing-reprocess-dialog-title")?.focus({ preventScroll: true });
      });
    });
    if (dialog.dataset.processingReprocessReady === "true") return;
    dialog.dataset.processingReprocessReady = "true";
    dialog.querySelectorAll("[data-processing-reprocess-cancel]").forEach((button) => {
      button.addEventListener("click", () => closeDialog(true));
    });
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeDialog(true);
    });
    closeOnBackdropClick(dialog, () => closeDialog(true));
    const keepFocusInsideDialog = (event) => trapModalFocus(dialog, event);
    dialog.addEventListener("keydown", keepFocusInsideDialog);
    dialog.querySelector("[data-processing-reprocess-form]")?.addEventListener("submit", (event) => {
      event.preventDefault();
      void runProcessingReprocess(detail, dialog);
    });
  };

  const initProcessingRecovery = () => {
    const recovery = document.querySelector("[data-processing-recovery]");
    const detail = recovery?.closest("[data-processing-status-url]");
    if (!recovery || !detail?.dataset.processingStatusUrl) {
      stopProcessingRecoveryCountdown();
      stopProcessingRecoveryPolling();
      return;
    }
    if (recovery.dataset.processingRecoveryReady === "true") return;
    recovery.dataset.processingRecoveryReady = "true";
    const transcript = detail.querySelector("[data-playback-transcript]");
    if (detail.dataset.processingTranscriptContentReady == null) {
      detail.dataset.processingTranscriptContentReady = transcript && !transcript.hidden
        ? "true"
        : "false";
    }
    if (detail.dataset.processingSummaryContentReady == null) {
      detail.dataset.processingSummaryContentReady = detail.dataset.storedOutcomesAvailable === "true"
        ? "true"
        : "false";
    }
    if (detail.dataset.processingTranscriptVisible == null) {
      detail.dataset.processingTranscriptVisible = transcript && !transcript.hidden
        ? "true"
        : "false";
    }
    updateProcessingExportVisibility(detail.dataset.processingTranscriptVisible === "true");
    recovery.querySelector("[data-processing-recovery-copy]")?.setAttribute("id", "processing-recovery-copy");
    recovery.querySelector("[data-processing-check]")?.addEventListener("click", () => {
      void runProcessingManualCheck(detail, recovery);
    });
    recovery.querySelector("[data-processing-new-attempt]")?.addEventListener("click", () => {
      void runProcessingNewAttempt(detail, recovery);
    });
    recovery.querySelector("[data-processing-refresh]")?.addEventListener("click", () => window.location.reload());
    if (document.body.dataset.processingRecoveryListeners !== "true") {
      document.body.dataset.processingRecoveryListeners = "true";
      window.addEventListener("online", () => {
        if (processingRecoveryActionRequest === null) void refreshProcessingStatus();
      });
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && processingRecoveryActionRequest === null) void refreshProcessingStatus();
      });
    }
    void refreshProcessingStatus();
  };

  const renderProcessingListProjection = (row, projection, generation) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const rowMeetingId = String(row?.dataset.meetingId || "");
    if (
      !row?.isConnected
      || !currentList()?.contains(row)
      || !rowMeetingId
      || String(projection?.meeting_id || "") !== rowMeetingId
      || generation !== meetingListRequestGeneration
    ) return;
    const retryClass = String(projection?.retry_class || "none");
    const state = String(projection?.state || "").toLowerCase();
    const transcriptReady = processingTranscriptReady(projection);
    const summaryState = processingSummaryState(projection);
    if (
      retryClass === "terminal"
      || ["blocked", "failed_terminal", "canceled"].includes(state)
      || (state === "processed" && (
        !processingSummaryPending(summaryState)
        || (transcriptReady && row.dataset.processingTranscriptVisible !== "true")
      ))
    ) {
      const restoreFocus = row.contains(document.activeElement);
      if (requestMeetingListRefresh({ focusMeetingIds: [rowMeetingId], restoreFocus })) return;
    }
    const replacement = Number(projection?.attempt_ordinal ?? 0) > 1
      && projection?.content_available === true;
    const summaryListLabel = summaryState === "available"
      ? tr("processing.list_summary_ready", "итоги готовы")
      : summaryState === "partial"
      ? tr("processing.list_summary_partial", "итоги доступны частично")
      : processingSummaryPending(summaryState)
      ? tr("processing.list_summary_preparing", "итоги готовятся")
      : tr("processing.list_summary_unavailable", "итоги недоступны");
    const text = replacement && !processingTerminalFailure(projection)
      ? tr("processing.list_replacement_active", "Готовится новая версия")
      : retryClass === "retryable"
      ? tr("processing.paused_title", "Обработка временно приостановлена")
      : retryClass === "unknown_outcome"
      ? tr("processing.unknown_title", "Проверяем исходную попытку")
      : retryClass === "terminal"
      ? tr("processing.list_needs_attention", "Требует внимания")
      : transcriptReady
      ? tr("processing.list_transcript_ready", "Расшифровка готова · {summary}", { summary: summaryListLabel })
      : tr("processing.list_transcribing", "Расшифровка…");
    const liveState = replacement && !processingTerminalFailure(projection)
      ? "active"
      : retryClass === "retryable"
      ? "retryable"
      : retryClass === "unknown_outcome"
      ? "retryable"
      : retryClass === "terminal"
      ? "terminal"
      : !transcriptReady || processingSummaryPending(summaryState)
      ? "active"
      : "";
    const node = row.querySelector(".meeting-content-readiness");
    if (node) node.dataset.processingListStatus = "true";
    if (!node) return;
    const signature = `${row.dataset.meetingId || ""}|${text}|${retryClass}|${transcriptReady}|${summaryState}`;
    const previous = processingListProjectionStates.get(row.dataset.meetingId || "")?.signature;
    node.textContent = text;
    node.dataset.processingRetryClass = retryClass;
    node.dataset.processingLiveState = liveState;
    row.dataset.processingTranscriptVisible = transcriptReady ? "true" : "false";
    processingListProjectionStates.set(row.dataset.meetingId || "", { signature, projection });
    if (previous && previous !== signature) {
      const announcer = document.querySelector("[data-processing-list-announcer]");
      if (announcer) announcer.textContent = tr("processing.list_updated", "Статусы обработки встреч обновлены.");
    }
  };

  const requestProcessingListProjection = (row) => {
    const meetingId = String(row.dataset.meetingId || "");
    if (!meetingId) return;
    const generation = meetingListRequestGeneration;
    const now = Date.now();
    const existing = processingListProjectionRequests.get(meetingId);
    if (existing?.generation === generation) return;
    if (existing) {
      existing.controller?.abort();
      processingListProjectionRequests.delete(meetingId);
    }
    if (now - (processingListProjectionLastFetchedAt.get(meetingId) || 0) < 5000) return;
    processingListProjectionLastFetchedAt.set(meetingId, now);
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const request = fetch(`/api/v1/meetings/${encodeURIComponent(meetingId)}/processing`, {
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" },
      ...(controller ? { signal: controller.signal } : {}),
    });
    const entry = { controller, generation };
    processingListProjectionRequests.set(meetingId, entry);
    void request.then(async (response) => {
      if (!response.ok) return;
      const projection = await response.json();
      if (projection && typeof projection === "object") {
        renderProcessingListProjection(row, projection, generation);
      }
    }).catch(() => {}).finally(() => {
      if (processingListProjectionRequests.get(meetingId) === entry) {
        processingListProjectionRequests.delete(meetingId);
      }
    });
  };

  const initProcessingListProjection = () => {
    const list = currentList();
    if (!list) return;
    const rows = allRows().filter((row) => {
      const kind = row.querySelector(".meeting-status[data-status-kind]")?.dataset.statusKind || "";
      return kind === "processing" || row.dataset.summaryPending === "true";
    });
    if (!rows.length) {
      resetProcessingListProjectionState();
      return;
    }
    const activeMeetingIds = new Set(rows.map((row) => row.dataset.meetingId || ""));
    processingListProjectionStates.forEach((_state, meetingId) => {
      if (!activeMeetingIds.has(meetingId)) {
        processingListProjectionStates.delete(meetingId);
        processingListProjectionLastFetchedAt.delete(meetingId);
      }
    });
    rows.forEach((row) => {
      const snapshot = processingListProjectionStates.get(row.dataset.meetingId || "")?.projection;
      if (snapshot) renderProcessingListProjection(row, snapshot, meetingListRequestGeneration);
      requestProcessingListProjection(row);
    });
    if (!processingListProjectionPollTimer) {
      processingListProjectionPollTimer = window.setTimeout(() => {
        processingListProjectionPollTimer = null;
        initProcessingListProjection();
      }, 5000);
    }
  };

  const initSummaryFormats = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    document.querySelectorAll("[data-summary-format-controls]").forEach((controls) => {
      if (controls.dataset.summaryFormatReady === "true") return;
      const button = controls.querySelector("[data-summary-format-button]");
      const info = controls.querySelector(".summary-format-info");
      const refreshButton = controls.querySelector("[data-summary-refresh-button]");
      const listbox = controls.querySelector("[data-summary-format-listbox]");
      const pendingLabel = controls.querySelector("[data-summary-pending-format-label]");
      const status = document.querySelector("[data-summary-candidate-status]");
      const statusLive = status?.querySelector("[data-summary-candidate-live]");
      const statusActions = status?.querySelector("[data-summary-candidate-actions]");
      const popover = controls.querySelector("[data-summary-format-popover]");
      const allFormats = controls.querySelector("[data-summary-format-all]");
      const back = controls.querySelector("[data-summary-format-back]");
      const settings = controls.querySelector("[data-summary-format-settings]");
      const description = controls.querySelector("[data-summary-format-description]");
      const personalHost = controls.querySelector("[data-summary-personal-options]");
      const loadStatus = controls.querySelector("[data-summary-format-load-status]");
      let personalLoading = false;
      let personalLoaded = false;
      const meetingId = controls.dataset.meetingId || "";
      const candidateStorageKey = `graf-summary-candidate-${meetingId}`;
      let currentOutcomeSetId = controls.dataset.currentOutcomeSetId || null;
      let refreshBaselineOutcomeSetId = currentOutcomeSetId;
      let activeTemplate = null;
      let pollingTimer = null;
      let pollAttempts = 0;
      let pollDeadline = 0;
      let pollDelay = 1500;
      let activeRequestIntent = "manual_format";
      let activeRequestIntentId = null;
      let candidateRequestGeneration = 0;
      let candidateRequestInFlightGeneration = null;
      const acceptedFocusKey = `graf-summary-focus-${meetingId}`;
      if (!button || !listbox || !popover) return;
      controls.dataset.summaryFormatReady = "true";
      const options = () => Array.from(listbox.querySelectorAll('[role="option"]'));
      const visibleOptions = () => options().filter((option) => !option.disabled && !option.closest("[hidden]"));
      const close = ({ restoreFocus = true } = {}) => {
        if (popover.matches(":popover-open")) popover.hidePopover();
        popover.hidden = true;
        button.setAttribute("aria-expanded", "false");
        if (restoreFocus && button.isConnected) button.focus({ preventScroll: true });
      };
      const focusOption = (option) => {
        options().forEach((item) => { item.tabIndex = item === option ? 0 : -1; });
        option?.focus({ preventScroll: true });
        if (!option) return;
        const row = option.getBoundingClientRect();
        const list = listbox.getBoundingClientRect();
        const scale = list.height / listbox.offsetHeight || 1;
        // WebKit can truncate fractional scroll offsets at increased zoom.
        if (row.top < list.top) listbox.scrollTop -= Math.ceil((list.top - row.top) / scale);
        else if (row.bottom > list.bottom) listbox.scrollTop += Math.ceil((row.bottom - list.bottom) / scale);
      };
      const focusCurrentFormat = () => {
        const items = visibleOptions();
        focusOption(items.find((item) => item.getAttribute("aria-selected") === "true") || items[0]);
      };
      const sizePopover = () => {
        if (popover.hidden) return;
        const anchor = button.getBoundingClientRect();
        const scale = anchor.width / button.offsetWidth || 1;
        popover.style.maxHeight = `${Math.max(0, Math.min(440, (window.innerHeight - 24) / scale))}px`;
        const bounds = popover.getBoundingClientRect();
        popover.style.left = `${Math.max(12, Math.min(anchor.left, window.innerWidth - bounds.width - 12)) / scale}px`;
        popover.style.top = `${Math.max(12, Math.min(anchor.bottom + 7, window.innerHeight - bounds.height - 12)) / scale}px`;
      };
      const open = (full = false) => {
        if (info) info.open = false;
        popover.hidden = false;
        if (!popover.matches(":popover-open")) popover.showPopover();
        button.setAttribute("aria-expanded", "true");
        listbox.querySelectorAll("[data-summary-format-extra]").forEach((option) => { option.hidden = !full; });
        if (personalHost) personalHost.hidden = !full || !personalHost.children.length;
        if (allFormats) allFormats.hidden = full;
        if (back) back.hidden = !full;
        if (settings) settings.hidden = !full;
        if (loadStatus) loadStatus.hidden = !full || !loadStatus.textContent;
        sizePopover();
        focusCurrentFormat();
      };
      const setBusy = (busy) => {
        if (busy) close({ restoreFocus: false });
        button.disabled = busy;
        controls.querySelectorAll("[data-summary-refresh-button], [data-summary-output-language]").forEach((control) => {
          control.disabled = busy;
        });
        controls.setAttribute("aria-busy", busy ? "true" : "false");
      };
      const selectedOutputLanguage = (trigger = null) => {
        const buttonLang = trigger?.dataset?.outputLanguage?.trim?.() || "";
        if (buttonLang) return buttonLang;
        const select = controls.querySelector("[data-summary-output-language]")
          || document.querySelector("[data-summary-output-language]");
        return select?.value?.trim?.() || "";
      };
      const reloadAfterSummaryChange = (template = activeTemplate) => {
        const templateKey = typeof template === "string" ? template : template?.key;
        const detail = controls.closest("[data-processing-status-url]");
        if (!detail?.isConnected) return;
        void refreshProcessingDetailContentOnce(detail, {
          meeting_id: detail.dataset.meetingId,
          media_revision_id: detail.dataset.mediaRevisionId,
          summary_status: "available",
        }, { forceSummary: true, summaryTemplate: templateKey });
      };
      const showStatus = (message, state = "generating", actions = []) => {
        if (!status || !statusLive || !statusActions) return;
        status.hidden = false;
        status.dataset.state = state;
        statusLive.textContent = message;
        statusActions.replaceChildren();
        const validActions = actions.filter((item) => (
          item
          && typeof item.text === "string"
          && typeof item.action === "function"
        ));
        if (!validActions.length) return;
        validActions.forEach(({ text, action, primary = false }) => {
          const actionButton = document.createElement("button");
          actionButton.type = "button";
          actionButton.textContent = text;
          if (primary) actionButton.className = "button";
          actionButton.addEventListener("click", action);
          statusActions.append(actionButton);
        });
      };
      const candidateErrorCopy = (code) => ({
        summary_transcript_too_large: tr("summary.err.transcript_too_large", "Расшифровка слишком большая для этого действия."),
        summary_transcript_unavailable: tr("summary.err.transcript_unavailable", "Расшифровка пока недоступна. Обновите страницу и попробуйте снова."),
        summary_source_unavailable: tr("summary.err.source_unavailable", "Источник итогов пока недоступен. Обновите страницу и попробуйте снова."),
        transcript_unavailable: tr("summary.err.transcript_unavailable", "Расшифровка пока недоступна. Обновите страницу и попробуйте снова."),
        source_unavailable: tr("summary.err.source_unavailable", "Источник итогов пока недоступен. Обновите страницу и попробуйте снова."),
        summary_transcript_snapshot_invalid: tr("summary.err.transcript_snapshot_invalid", "Расшифровка изменилась. Обновите страницу и попробуйте снова."),
        summary_transcript_changed: tr("summary.err.transcript_changed", "Расшифровка изменилась. Обновите страницу и запросите новый вариант."),
        outcome_transcript_changed: tr("summary.err.transcript_changed", "Расшифровка изменилась. Обновите страницу и запросите новый вариант."),
        summary_dependency_unavailable: tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."),
        summary_generation_unavailable: tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."),
        summary_generation_deferred: tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."),
        summary_generation_retries_exhausted: tr("summary.err.retries_exhausted", "Не удалось завершить подготовку с нескольких попыток. Текущие итоги сохранены."),
        summary_generation_ambiguous: tr("summary.err.ambiguous", "Не удалось подтвердить ответ модели. Обновите статус и повторите позже."),
        summary_generation_blocked: tr("summary.err.blocked", "Это действие сейчас недоступно для выбранных итогов. Обновите страницу."),
        summary_prompt_resolution_conflict: tr("summary.err.prompt_conflict", "Настройки формата изменились. Обновите страницу и попробуйте снова."),
        summary_prompt_invalid: tr("summary.err.prompt_invalid", "Настройки выбранного формата недоступны. Выберите другой формат."),
        summary_prompt_revoked: tr("summary.err.prompt_revoked", "Настройки выбранного формата обновились или недоступны. Выберите формат еще раз."),
        summary_prompt_snapshot_corrupt: tr("summary.err.prompt_invalid", "Настройки выбранного формата недоступны. Выберите другой формат."),
        summary_prompt_not_selected: tr("summary.err.prompt_not_selected", "Не удалось определить настройки формата. Выберите формат еще раз."),
        prompt_invalid: tr("summary.err.prompt_invalid", "Настройки выбранного формата недоступны. Выберите другой формат."),
        summary_generation_in_progress: tr("summary.err.in_progress", "Другой вариант уже готовится. Обновите статус через несколько секунд."),
        generation_in_progress: tr("summary.err.in_progress", "Другой вариант уже готовится. Обновите статус через несколько секунд."),
        generation_call_not_completed: tr("summary.err.call_incomplete", "Ответ модели не был сохранен полностью. Обновите статус."),
        generation_call_content_incomplete: tr("summary.err.call_incomplete", "Ответ модели не был сохранен полностью. Обновите статус."),
        generation_call_content_hash_mismatch: tr("summary.err.hash_mismatch", "Не удалось проверить сохраненный ответ. Обновите статус."),
        content_unavailable: tr("summary.err.call_incomplete", "Ответ модели не был сохранен полностью. Обновите статус."),
        input_too_large: tr("summary.err.input_too_large", "Расшифровка слишком большая для генерации итогов. Расшифровка и текущие итоги сохранены."),
        summary_revision_conflict: tr("summary.err.revision_conflict", "Итоги уже изменились. Обновите страницу."),
        revision_changed: tr("summary.err.revision_conflict", "Итоги уже изменились. Обновите страницу."),
        summary_result_invalid: tr("summary.err.result_invalid", "Модель вернула неподтвержденный результат. Можно попробовать другой вариант."),
        result_invalid: tr("summary.err.result_invalid", "Модель вернула неподтвержденный результат. Можно попробовать другой вариант."),
        source_changed: tr("summary.err.transcript_changed", "Расшифровка изменилась. Обновите страницу и запросите новый вариант."),
        template_unavailable: tr("summary.err.template_unavailable", "Этот формат больше недоступен. Выберите другой формат."),
        summary_type_not_found: tr("summary.err.type_not_found", "Выбранный формат не найден. Выберите другой активный формат."),
        summary_type_unavailable: tr("summary.err.type_unavailable", "Выбранный формат больше недоступен. Выберите другой активный формат."),
        summary_type_retired: tr("summary.err.type_retired", "Этот формат больше не поддерживается. Выберите другой активный формат."),
        provider_outcome_unknown: tr("summary.err.provider_unknown", "Не удалось подтвердить ответ модели. Проверьте статус и повторите позже."),
        temporary_unavailable: tr("summary.err.temporary_unavailable", "Сервис временно недоступен. Текущие итоги сохранены."),
        prompt_unavailable: tr("summary.err.prompt_unavailable", "Настройки формата временно недоступны. Текущие итоги сохранены."),
        provider_unavailable: tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."),
        summary_request_unavailable: tr("summary.err.request_unavailable", "Не удалось связаться с сервисом итогов. Текущие итоги сохранены."),
        summary_poll_unavailable: tr("summary.err.poll_unavailable", "Не удалось обновить статус нового варианта. Текущие итоги сохранены."),
        summary_candidate_not_found: tr("summary.err.candidate_not_found", "Новый вариант больше недоступен. Обновите страницу."),
        summary_generation_forbidden: tr("summary.err.forbidden", "У вас больше нет доступа к созданию итогов."),
        generation_failed: tr("summary.err.generation_failed", "Не удалось проверить новый вариант. Обновите страницу."),
        meeting_deleting: tr("summary.err.meeting_deleting", "Встреча удаляется. Новый вариант создать нельзя."),
        meeting_deleted: tr("summary.err.meeting_deleted", "Встреча удалена."),
        cancelled: tr("summary.err.cancelled", "Подготовка нового варианта отменена."),
        dismissed: tr("summary.err.dismissed", "Вариант закрыт. Текущие итоги сохранены."),
        meeting_deletion_active: tr("summary.err.meeting_deletion_active", "Встреча удаляется. Новый вариант больше недоступен."),
        summary_candidate_expired: tr("summary.err.candidate_expired", "Вариант устарел. Текущие итоги сохранены."),
        summary_same_format_noop: tr("summary.err.same_format_noop", "Этот формат уже выбран. Нажмите «Обновить итоги», чтобы создать новый вариант."),
        summary_template_unavailable: tr("summary.err.type_unavailable", "Выбранный формат больше недоступен. Выберите другой активный формат."),
        summary_refresh_intent_missing: tr("summary.err.refresh_intent_missing", "Не удалось подтвердить обновление. Выберите «Обновить итоги» еще раз."),
        summary_source_revision_stale: tr("summary.err.source_revision_stale", "Расшифровка изменилась. Текущие итоги сохранены.")
      }[code] || tr("summary.err.generic", "Не удалось подготовить новый вариант. Текущие итоги сохранены."));
      const retryCandidateAction = (candidate = {}) => {
        if (typeof candidate === "string") {
          if ([
            "meeting_deleting", "meeting_deletion_active", "meeting_deleted",
            "summary_candidate_expired", "summary_candidate_not_found",
            "summary_candidate_state_invalid", "summary_candidate_unavailable",
            "summary_resolution_forbidden", "summary_revision_conflict",
            "summary_same_format_noop", "summary_source_revision_stale",
            "summary_generation_in_progress"
          ].includes(candidate)) {
            return { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true };
          }
          if (candidate === "summary_template_unavailable") {
            return { text: tr("summary.action.choose_format", "Выбрать формат"), action: openFormatPicker, primary: true };
          }
          return { text: tr("summary.action.refresh_notes", "Обновить итоги"), action: () => requestCurrentRefresh(), primary: true };
        }
        if (candidate.next_action === "new_candidate") {
          const template = templateFromCandidate(candidate) || activeTemplate;
          return {
            text: tr("summary.action.create_new_variant", "Создать новый вариант"),
            action: () => template && requestCandidate(template, {
              requestIntent: "manual_refresh",
              requestIntentId: newRequestIntentId()
            }),
            primary: true
          };
        }
        if (candidate.retryable) {
          const template = templateFromCandidate(candidate) || activeTemplate;
          return {
            text: tr("summary.action.try_again", "Попробовать еще раз"),
            action: () => template && requestCandidate(template, {
              requestIntent: "manual_refresh",
              requestIntentId: newRequestIntentId()
            }),
            primary: true
          };
        }
        if (candidate.next_action === "refresh" || candidate.next_action === "refresh_status") {
          return { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true };
        }
        return null;
      };
      const candidateErrorAction = (code, template, error = null) => {
        const transientTransportFailure = !code
          || error?.name === "TypeError"
          || error?.status >= 500
          || [408, 425, 429].includes(error?.status);
        if (transientTransportFailure) {
          return {
            text: tr("summary.action.try_again", "Попробовать еще раз"),
            action: () => template && requestCandidate(template, {
              requestIntent: "manual_refresh",
              requestIntentId: newRequestIntentId()
            }),
            primary: true
          };
        }
        if ([
          "summary_revision_conflict",
          "summary_transcript_changed",
          "outcome_transcript_changed",
          "summary_prompt_resolution_conflict",
          "summary_prompt_revoked",
          "summary_template_unavailable",
          "summary_type_not_found",
          "summary_type_unavailable",
          "summary_type_retired",
          "summary_transcript_unavailable",
          "summary_source_unavailable",
          "summary_prompt_invalid",
          "summary_prompt_snapshot_corrupt",
          "summary_prompt_not_selected",
          "summary_generation_in_progress",
          "summary_generation_blocked",
          "summary_generation_ambiguous",
          "generation_call_not_completed",
          "generation_call_content_incomplete",
          "generation_call_content_hash_mismatch",
          "summary_candidate_not_found",
          "summary_generation_forbidden"
        ].includes(code)) {
          return { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true };
        }
        if ([
          "summary_dependency_unavailable",
          "summary_generation_unavailable",
          "summary_generation_deferred",
          "summary_generation_retries_exhausted",
          "summary_result_invalid",
          "summary_dispatch_unavailable",
          "summary_dispatch_retries_exhausted",
          "summary_request_unavailable",
          "summary_poll_unavailable",
          "langfuse_prompt_unavailable",
          "langfuse_credential_unavailable",
          "prompt_snapshot_export_unavailable",
          "litellm_endpoint_unavailable",
          "litellm_unavailable",
          "litellm_retryable_response"
        ].includes(code)) {
          return {
            text: tr("summary.action.try_again", "Попробовать еще раз"),
            action: () => template && requestCandidate(template, {
              requestIntent: "manual_refresh",
              requestIntentId: newRequestIntentId()
            }),
            primary: true
          };
        }
        return null;
      };
      const openFormatPicker = () => {
        open(true);
        void loadPersonalFormats();
      };
      const retryTerminalCandidateAction = (code = "") => retryCandidateAction(code);
      const templateFromCandidate = (candidate) => {
        if (!candidate) return null;
        const safeCandidate = candidate || {};
        const provenance = safeCandidate.provenance || {};
        const candidateKey = provenance.template_key || safeCandidate.template_key || "";
        const candidateId = provenance.template_id || safeCandidate.template_id || null;
        const candidateVersion = Number(provenance.template_version || candidate.template_version || "1");
        if (!candidateKey || !Number.isInteger(candidateVersion)) return null;
        const option = options().find((item) => (
          item.dataset.templateKey === candidateKey
          && Number(item.dataset.templateVersion || "1") === candidateVersion
          && (item.dataset.templateId || null) === candidateId
        ));
        if (option) return templateFrom(option);
        return {
          id: candidateId,
          key: candidateKey,
          version: candidateVersion,
          name: candidate?.format_name || candidate?.template_name || candidateKey
        };
      };
      const resumeCandidatePolling = (candidate, generation = candidateRequestGeneration) => {
        if (generation !== candidateRequestGeneration) return;
        pollAttempts = 0;
        pollDeadline = Date.now() + 5 * 60 * 1000;
        pollDelay = 1500;
        setBusy(true);
        showStatus(tr("summary.status.checking_version", "Проверяем новую версию. Текущие итоги остаются доступны."));
        schedulePoll(candidate, generation);
      };
      const mutate = async (url, method, body) => {
        const response = await fetch(url, {
          method,
          credentials: "same-origin",
          cache: "no-store",
          headers: {
            "Content-Type": "application/json",
            ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {})
          },
          body: body === undefined ? undefined : JSON.stringify(body)
        });
        if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: summaryActionProblemCodes })) {
          throw meetingDetailRecoveredError();
        }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
          const error = new Error(payload.code || (response.status >= 500 ? "summary_request_unavailable" : "summary_request_failed"));
          error.status = response.status;
          throw error;
        }
        return payload;
      };
      const renderCandidate = (candidate, generation = candidateRequestGeneration) => {
        if (generation !== candidateRequestGeneration) return false;
        if (Object.prototype.hasOwnProperty.call(candidate, "current_outcome_set_id")) {
          currentOutcomeSetId = candidate.current_outcome_set_id || null;
        }
        if (candidate.state === "generating") {
          if (candidate.reason_code === "temporary_unavailable") {
            window.clearTimeout(pollingTimer);
            pollingTimer = null;
            setBusy(false);
            if (pendingLabel) pendingLabel.hidden = true;
            const retry = retryCandidateAction(candidate);
            showStatus(candidateErrorCopy(candidate.reason_code), "failed", retry ? [retry] : []);
            return;
          }
          window.sessionStorage.setItem(candidateStorageKey, JSON.stringify({
            poll_url: candidate.poll_url,
            template: activeTemplate,
            requestIntent: activeRequestIntent,
            requestIntentId: activeRequestIntentId,
            pollAttempts,
            pollDeadline,
            pollDelay
          }));
          if (pendingLabel) {
            pendingLabel.hidden = false;
            pendingLabel.textContent = activeTemplate?.name
              ? tr("summary.pending_named", "Готовим вариант: {name}", { name: activeTemplate.name })
              : tr("summary.pending_generic", "Готовим новый вариант");
          }
          showStatus(tr("summary.status.preparing_format", "Готовим формат «{name}». Текущие итоги остаются доступны.", {
            name: candidate.format_name || activeTemplate?.name || tr("summary.notes_genitive", "итогов"),
          }));
          return;
        }
        window.clearTimeout(pollingTimer);
        window.sessionStorage.removeItem(candidateStorageKey);
        pollingTimer = null;
        setBusy(false);
        if (pendingLabel) pendingLabel.hidden = true;
        if (candidate.state === "ready") {
          showStatus(
            tr("summary.status.ready_reload", "Новая версия «{name}» проверена. Обновите экран, чтобы увидеть результат.", {
              name: candidate.format_name || activeTemplate?.name || tr("summary.notes_genitive", "итогов"),
            }),
            "ready",
            [{ text: tr("summary.action.refresh_view", "Обновить экран"), action: reloadAfterSummaryChange, primary: true }],
          );
          return;
        }
        if (candidate.state === "accepted") {
          showStatus(tr("summary.status.accepted", "Итоги обновлены. Обновляем экран."), "ready");
          window.setTimeout(reloadAfterSummaryChange, 0);
          return;
        }
        if (candidate.state === "expired") {
          const retry = retryCandidateAction(candidate) || {
            text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
          };
          showStatus(tr("summary.status.expired", "Новая версия устарела. Текущие итоги сохранены — запустите обновление еще раз."), "failed", [
            retry
          ]);
          return;
        }
        if (candidate.state === "stale") {
          const retry = retryCandidateAction(candidate) || {
            text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
          };
          showStatus(tr("summary.status.stale", "Расшифровка изменилась, поэтому новая версия закрыта. Текущие итоги сохранены."), "failed", [
            retry
          ]);
          return;
        }
        if (candidate.state === "blocked") {
          const retry = retryCandidateAction(candidate) || {
            text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
          };
          showStatus(tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."), "failed", [
            retry
          ]);
          return;
        }
        if (candidate.state === "closed") {
          const retry = retryCandidateAction(candidate) || {
            text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
          };
          showStatus(tr("summary.status.closed", "Вариант закрыт, текущие итоги сохранены."), "failed", [
            retry
          ]);
          return;
        }
        const retry = retryCandidateAction(candidate) || {
          text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
        };
        showStatus(tr("summary.err.generic", "Не удалось подготовить новый вариант. Текущие итоги сохранены."), "failed", [retry]);
        return true;
      };
      const schedulePoll = (candidate, generation = candidateRequestGeneration) => {
        const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
        if (generation !== candidateRequestGeneration || !controls.isConnected) return;
        window.clearTimeout(pollingTimer);
        pollingTimer = null;
        if (document.hidden) {
          setBusy(false);
          showStatus(tr("summary.status.paused_background", "Проверка приостановлена в фоне. Она продолжится при возвращении."), "generating", [
            { text: tr("common.continue", "Продолжить"), action: () => resumeCandidatePolling(candidate, generation), primary: true }
          ]);
          return;
        }
        if (pollAttempts >= 40 || (pollDeadline && Date.now() >= pollDeadline)) {
          pollDelay = 15000;
          showStatus(tr("summary.status.slow", "Подготовка занимает больше обычного. Продолжим проверять автоматически."), "slow");
        }
        pollingTimer = window.setTimeout(() => {
          pollingTimer = null;
          pollCandidate(candidate, generation);
        }, pollDelay);
      };
      const pollCandidate = async (candidate, generation = candidateRequestGeneration) => {
        if (generation !== candidateRequestGeneration || !controls.isConnected) return;
        if (document.hidden) {
          pollingTimer = null;
          setBusy(false);
          showStatus(tr("summary.status.paused_background", "Проверка приостановлена в фоне. Она продолжится при возвращении."), "generating", [
            { text: tr("common.continue", "Продолжить"), action: () => resumeCandidatePolling(candidate, generation), primary: true }
          ]);
          return;
        }
        pollAttempts += 1;
        try {
          const response = await fetch(candidate.poll_url, { credentials: "same-origin", cache: "no-store" });
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: summaryActionProblemCodes })) {
            throw meetingDetailRecoveredError();
          }
          if (!response.ok) {
            const payload = await response.json().catch(() => ({}));
            const error = new Error(payload.code || (response.status === 404
              ? "summary_candidate_not_found"
              : "summary_poll_failed"));
            error.status = response.status;
            throw error;
          }
          const next = await response.json();
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          renderCandidate(next, generation);
          if (next.state === "generating") {
            pollDelay = Math.min(10000, Math.round(pollDelay * 1.5));
            schedulePoll(next, generation);
          }
        } catch (error) {
          if (isMeetingDetailRecoveredError(error)) return;
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          pollingTimer = null;
          setBusy(false);
          const code = error instanceof Error ? error.message : "";
          const transientPollFailure = !code
            || error instanceof TypeError
            || code === "summary_poll_failed"
            || code === "summary_poll_unavailable"
            || code === "summary_request_unavailable"
            || error?.status >= 500
            || [408, 425, 429].includes(error?.status);
          const retry = transientPollFailure
            ? {
                text: tr("summary.action.check_again", "Проверить снова"),
                action: () => resumeCandidatePolling(candidate, generation),
                primary: true
              }
            : retryTerminalCandidateAction(code);
          showStatus(
            transientPollFailure
              ? tr("summary.status.poll_failed", "Не удалось обновить новый вариант. Текущие итоги сохранены.")
              : candidateErrorCopy(code),
            "failed",
            retry ? [retry] : []
          );
          if (transientPollFailure) {
            pollDelay = 15000;
            schedulePoll(candidate, generation);
          }
        }
      };
      const requestCandidate = async (template, {
        requestIntent = "manual_format",
        requestIntentId = null,
        outputLanguage = null
      } = {}) => {
        if (!template || !meetingId) return;
        const generation = ++candidateRequestGeneration;
        candidateRequestInFlightGeneration = generation;
        activeTemplate = template;
        activeRequestIntent = requestIntent;
        activeRequestIntentId = requestIntentId;
        const currentTemplateKey = controls.dataset.currentTemplateKey || "";
        const currentTemplateVersion = Number(controls.dataset.currentTemplateVersion || "1");
        const resolvedOutputLanguage = outputLanguage || selectedOutputLanguage();
        if (
          requestIntent === "manual_format"
          && (!resolvedOutputLanguage || resolvedOutputLanguage === "auto")
          && template.key === currentTemplateKey
          && template.version === currentTemplateVersion
        ) {
          candidateRequestInFlightGeneration = null;
          setBusy(false);
          showStatus(
            tr("summary.err.same_format_noop", "Этот формат уже выбран. Нажмите «Обновить итоги», чтобы создать новый вариант."),
            "ready",
            [{
              text: tr("summary.action.refresh_notes", "Обновить итоги"),
              action: () => requestCurrentRefresh(),
              primary: true
            }]
          );
          return;
        }
        setBusy(true);
        if (pendingLabel) {
          pendingLabel.hidden = false;
          pendingLabel.textContent = tr("summary.pending_named", "Готовим вариант: {name}", { name: template.name });
        }
        showStatus(tr("summary.status.preparing_format", "Готовим формат «{name}». Текущие итоги остаются доступны.", { name: template.name }));
        try {
          const expectedCurrentOutcomeSetId = await currentOutcomeSetIdForTemplate(template);
          const body = {
            template_key: template.key,
            template_id: template.id || null,
            template_version: template.version,
            expected_current_outcome_set_id: expectedCurrentOutcomeSetId,
            request_intent: requestIntent
          };
          if (requestIntentId) body.request_intent_id = requestIntentId;
          if (resolvedOutputLanguage) body.output_language = resolvedOutputLanguage;
          const candidate = await mutate(
            `/api/v1/cabinet/meetings/${meetingId}/summary-candidates`,
            "POST",
            body
          );
          if (candidate.state === "generating") {
            pollAttempts = 0;
            pollDeadline = Date.now() + 5 * 60 * 1000;
            pollDelay = 1500;
          }
          if (generation !== candidateRequestGeneration) return;
          renderCandidate(candidate, generation);
          if (candidate.state === "generating") schedulePoll(candidate, generation);
        } catch (error) {
          if (isMeetingDetailRecoveredError(error)) return;
          if (generation !== candidateRequestGeneration) return;
          setBusy(false);
          if (pendingLabel) pendingLabel.hidden = true;
          const code = error instanceof Error ? error.message : "";
          const retry = code === "summary_template_unavailable"
            ? retryCandidateAction(code)
            : candidateErrorAction(code, activeTemplate, error)
              || { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true };
          showStatus(candidateErrorCopy(code), "failed", [retry]);
        } finally {
          if (generation === candidateRequestGeneration) candidateRequestInFlightGeneration = null;
        }
      };
      const currentTemplate = async () => {
        const key = controls.dataset.currentTemplateKey || "";
        const version = Number(controls.dataset.currentTemplateVersion || "1");
        const name = controls.dataset.currentTemplateName || tr("summary.notes_genitive", "итогов");
        const local = options().find((option) => option.dataset.templateKey === key);
        if (local) return templateFrom(local);
        try {
          const response = await fetch("/api/v1/cabinet/summary-templates", {
            credentials: "same-origin",
            cache: "no-store"
          });
          if (response.ok) {
            const payload = await response.json();
            const template = [...(payload.recommended || []), ...(payload.personal || [])]
              .find((candidate) => candidate.template_key === key);
            if (template) {
              return {
                id: template.template_id || null,
                key: template.template_key,
                version: Number(template.version),
                name: template.name
              };
            }
          }
        } catch (_error) {
          // The picker still provides active alternatives when refresh lookup fails.
        }
        return { id: controls.dataset.currentTemplateId || null, key, version, name };
      };
      const currentOutcomeSetIdForTemplate = async (template) => {
        if (!template?.key) return null;
        const currentKey = controls.dataset.currentTemplateKey || "";
        const currentVersion = Number(controls.dataset.currentTemplateVersion || "1");
        if (template.key === currentKey && template.version === currentVersion) {
          return currentOutcomeSetId;
        }
        const response = await fetch(
          `/api/v1/cabinet/meetings/${meetingId}/summaries/${encodeURIComponent(template.key)}`,
          { credentials: "same-origin", cache: "no-store" }
        );
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
          const error = new Error(payload.code || "summary_poll_unavailable");
          error.status = response.status;
          throw error;
        }
        return payload.current_outcome_set_id || null;
      };
       const pollSummaryRefresh = async (template, generation) => {
        const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
        if (generation !== candidateRequestGeneration || !controls.isConnected) return;
        if (document.hidden) {
          pollingTimer = window.setTimeout(() => pollSummaryRefresh(template, generation), 15000);
          return;
        }
        try {
          const response = await fetch(
            `/api/v1/cabinet/meetings/${meetingId}/summaries/${encodeURIComponent(template.key)}`,
            { credentials: "same-origin", cache: "no-store" }
          );
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: summaryActionProblemCodes })) {
            throw meetingDetailRecoveredError();
          }
          const payload = await response.json().catch(() => ({}));
          if (!response.ok) {
            const error = new Error(payload.code || "summary_poll_unavailable");
            error.status = response.status;
            throw error;
          }
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          currentOutcomeSetId = payload.current_outcome_set_id || currentOutcomeSetId;
          const state = payload.catalog_entry?.generation_state;
          const retryWaiting = ["blocked", "deferred"].includes(state)
            && Boolean(payload.attempt?.poll_after_ms);
          if (["preparing", "updating"].includes(state) || retryWaiting) {
            showStatus(tr("summary.status.refreshing", "Обновляем итоги. Текущие итоги остаются доступны."));
            pollingTimer = window.setTimeout(() => pollSummaryRefresh(template, generation), Date.now() > pollDeadline ? 15000 : 3000);
            return;
          }
          pollingTimer = null;
          candidateRequestInFlightGeneration = null;
          setBusy(false);
          if (payload.current_outcome_set_id && payload.current_outcome_set_id !== refreshBaselineOutcomeSetId && state === "idle") {
            showStatus(tr("summary.status.accepted", "Итоги обновлены. Обновляем экран."), "ready");
            window.setTimeout(() => reloadAfterSummaryChange(template), 0);
          } else {
            showStatus(tr("summary.status.refresh_incomplete", "Обновление не завершено. Текущие итоги сохранены."), "failed", [
              { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true }
            ]);
          }
        } catch (error) {
          if (isMeetingDetailRecoveredError(error) || generation !== candidateRequestGeneration || !controls.isConnected) return;
          if (error instanceof TypeError || !error.status || error.status >= 500 || [408, 425, 429].includes(error.status)) {
            showStatus(tr("summary.status.offline_retry", "Связь временно недоступна. Продолжим проверять автоматически."), "slow");
            pollingTimer = window.setTimeout(() => pollSummaryRefresh(template, generation), 15000);
            return;
          }
          pollingTimer = null;
          candidateRequestInFlightGeneration = null;
          setBusy(false);
          const code = error instanceof Error ? error.message : "summary_poll_unavailable";
          showStatus(candidateErrorCopy(code), "failed", [
            { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true }
          ]);
        }
      };
      const requestSummaryRefresh = async (template, requestIntentId, generation, outputLanguage = "") => {
        if (!template?.key || generation !== candidateRequestGeneration) return;
        activeTemplate = template;
        activeRequestIntent = "manual_refresh";
        activeRequestIntentId = requestIntentId;
        setBusy(true);
        showStatus(tr("summary.status.refreshing", "Обновляем итоги. Текущие итоги остаются доступны."));
        try {
          refreshBaselineOutcomeSetId = await currentOutcomeSetIdForTemplate(template);
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          const resolvedOutputLanguage = outputLanguage || selectedOutputLanguage();
          const refreshBody = {
            schema_version: 1,
            idempotency_key: requestIntentId,
            expected_current_outcome_set_id: refreshBaselineOutcomeSetId,
            template_id: template.id || null,
            template_version: template.version,
            generation_options: resolvedOutputLanguage ? { output_language: resolvedOutputLanguage } : {}
          };
          if (resolvedOutputLanguage) refreshBody.output_language = resolvedOutputLanguage;
          const payload = await mutate(
            `/api/v1/cabinet/meetings/${meetingId}/summaries/${encodeURIComponent(template.key)}/refresh`,
            "POST",
            refreshBody
          );
          if (generation !== candidateRequestGeneration) return;
          currentOutcomeSetId = payload.current_outcome_set_id || currentOutcomeSetId;
          pollAttempts = 0;
          pollDeadline = Date.now() + 5 * 60 * 1000;
          pollDelay = 1200;
          showStatus(tr("summary.status.refreshing", "Обновляем итоги. Текущие итоги остаются доступны."));
          pollingTimer = window.setTimeout(() => pollSummaryRefresh(template, generation), pollDelay);
        } catch (error) {
          if (isMeetingDetailRecoveredError(error) || generation !== candidateRequestGeneration) return;
          setBusy(false);
          candidateRequestInFlightGeneration = null;
          const code = error instanceof Error ? error.message : "summary_request_unavailable";
          showStatus(candidateErrorCopy(code), "failed", [
            { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true }
          ]);
        }
       };
      const requestCurrentRefresh = async (trigger = null) => {
        // Invalidate an in-flight history load before resolving the current template.
        const refreshGeneration = ++candidateRequestGeneration;
        candidateRequestInFlightGeneration = refreshGeneration;
        const outputLanguage = selectedOutputLanguage(trigger instanceof Element ? trigger : null);
        const template = await currentTemplate();
        if (refreshGeneration !== candidateRequestGeneration) return;
        if (!template.key) {
          candidateRequestInFlightGeneration = null;
          openFormatPicker();
          return;
        }
        await requestSummaryRefresh(template, newRequestIntentId(), refreshGeneration, outputLanguage);
      };
      const newRequestIntentId = () => typeof window.crypto?.randomUUID === "function"
          ? window.crypto.randomUUID()
          : (() => {
              const bytes = new Uint8Array(16);
              if (typeof window.crypto?.getRandomValues === "function") {
                window.crypto.getRandomValues(bytes);
              } else {
                for (let index = 0; index < bytes.length; index += 1) {
                  bytes[index] = Math.floor(Math.random() * 256);
                }
              }
              bytes[6] = (bytes[6] & 0x0f) | 0x40;
              bytes[8] = (bytes[8] & 0x3f) | 0x80;
              const hex = [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
              return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
            })();
      const requestTemplateVariant = async (template, outputLanguage = "") => {
        if (!template?.key || !meetingId) return;
        const generation = ++candidateRequestGeneration;
        candidateRequestInFlightGeneration = generation;
        setBusy(true);
        const resolvedOutputLanguage = outputLanguage || selectedOutputLanguage();
        try {
          if (!resolvedOutputLanguage || resolvedOutputLanguage === "auto") {
            const response = await fetch(
              `/api/v1/cabinet/meetings/${meetingId}/summaries/${encodeURIComponent(template.key)}`,
              { credentials: "same-origin", cache: "no-store" }
            );
            if (generation !== candidateRequestGeneration || !controls.isConnected) return;
            if (response.ok) {
              const payload = await response.json().catch(() => ({}));
              if (generation !== candidateRequestGeneration || !controls.isConnected) return;
              if (
                payload?.current_outcome_set_id
                && (!payload?.catalog_entry || payload.catalog_entry.result_state === "ready")
              ) {
                activeTemplate = template;
                if (candidateRequestInFlightGeneration === generation) candidateRequestInFlightGeneration = null;
                setBusy(false);
                reloadAfterSummaryChange(template);
                return;
              }
            }
          }
        } catch (_error) {
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
        }
        await requestCandidate(template, { requestIntent: "manual_format", outputLanguage: resolvedOutputLanguage });
      };
      const refreshButtons = controls.querySelectorAll("[data-summary-refresh-button]");
      refreshButtons.forEach((btn) => {
        btn.addEventListener("click", () => requestCurrentRefresh(btn));
      });
      if (!refreshButtons.length && refreshButton) {
        refreshButton.addEventListener("click", () => requestCurrentRefresh(refreshButton));
      }
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && pollingTimer === null && candidateRequestInFlightGeneration === null) {
          const stored = window.sessionStorage.getItem(candidateStorageKey);
          if (!stored) return;
          try {
            const resumed = JSON.parse(stored);
            if (resumed?.poll_url) {
              activeTemplate = resumed.template?.key && Number.isInteger(resumed.template?.version)
                ? resumed.template
                : null;
              activeRequestIntent = resumed.requestIntent || "manual_format";
              activeRequestIntentId = resumed.requestIntentId || null;
              pollAttempts = Number(resumed.pollAttempts || 0);
              pollDeadline = Number(resumed.pollDeadline || (Date.now() + 5 * 60 * 1000));
              pollDelay = Number(resumed.pollDelay || 1500);
              setBusy(true);
              schedulePoll({ poll_url: resumed.poll_url }, candidateRequestGeneration);
            }
          } catch (_error) {
            // The normal request path will recreate the durable candidate state.
          }
        }
      });
      const isCurrentFormat = (template) => {
        if (!template || !currentOutcomeSetId) return false;
        const currentKey = controls.dataset.currentSummaryFormatKey || "";
        if (currentKey !== template.key) return false;
        const currentTemplateId = controls.dataset.currentSummaryFormatTemplateId || "";
        const currentVersion = Number(controls.dataset.currentSummaryFormatVersion || "0");
        if (template.id) {
          return Boolean(currentTemplateId)
            && currentTemplateId === template.id
            && currentVersion === template.version;
        }
        return currentVersion === template.version;
      };
      const showCurrentFormatAction = (template) => {
        activeTemplate = template;
        showStatus(
          tr("summary.status.already_selected", "Этот формат уже выбран. Если хотите обновить итоги, создайте новый вариант."),
          "ready",
          [{
            text: tr("summary.action.create_new_variant", "Создать новый вариант"),
            action: () => requestCurrentRefresh(),
            primary: true
          }]
        );
      };
      const templateFrom = (option) => ({
        id: option.dataset.templateId || null,
        key: option.dataset.templateKey,
        version: Number(option.dataset.templateVersion || "1"),
        name: option.dataset.templateName || option.textContent.trim()
      });
      const personalFormatOption = (template) => {
        const option = document.createElement("button");
        const safeName = typeof template.name === "string" && template.name.trim()
          ? template.name.trim()
          : tr("summary.personal_format", "Личный формат");
        option.type = "button";
        option.tabIndex = -1;
        option.setAttribute("role", "option");
        option.setAttribute("aria-describedby", "summary-format-description");
        option.dataset.summaryFormatOption = "";
        option.dataset.templateId = template.template_id || "";
        option.dataset.templateKey = template.template_key || "";
        option.dataset.templateVersion = String(Number(template.version) || 1);
        option.dataset.templateName = safeName;
        option.dataset.templatePurpose = typeof template.purpose === "string" && template.purpose.trim()
          ? template.purpose.trim() : tr("summary.personal_format_purpose", "Личный формат итогов");
        const icon = document.createElement("span");
        icon.className = "summary-format-icon";
        icon.setAttribute("aria-hidden", "true");
        // Same neutral document icon the server renders for formats without their own icon.
        const svgNamespace = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(svgNamespace, "svg");
        svg.setAttribute("class", "ui-icon");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("fill", "none");
        svg.setAttribute("stroke", "currentColor");
        svg.setAttribute("stroke-width", "2");
        svg.setAttribute("stroke-linecap", "round");
        svg.setAttribute("stroke-linejoin", "round");
        for (const pathData of ["M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8l6 6v12a2 2 0 0 1-2 2z", "M14 2v6h6"]) {
          const path = document.createElementNS(svgNamespace, "path");
          path.setAttribute("d", pathData);
          svg.appendChild(path);
        }
        icon.appendChild(svg);
        const name = document.createElement("span");
        name.className = "summary-format-name";
        name.textContent = safeName;
        const marker = document.createElement("span");
        marker.className = "summary-format-check";
        marker.setAttribute("aria-hidden", "true");
        marker.textContent = "✓";
        option.append(icon, name, marker);
        option.setAttribute("aria-selected", isCurrentFormat(templateFrom(option)) ? "true" : "false");
        return option;
      };
      const loadPersonalFormats = async () => {
        if (!personalHost || personalLoading || personalLoaded) return;
        personalLoading = true;
        if (loadStatus) {
          loadStatus.textContent = tr("summary.loading_personal", "Загружаем личные форматы…");
          loadStatus.hidden = false;
        }
        try {
          const response = await fetch("/api/v1/cabinet/summary-templates", { credentials: "same-origin", cache: "no-store" });
          if (!response.ok) throw new Error("personal_formats_unavailable");
          const templates = await response.json();
          if (!controls.isConnected) return;
          const personal = Array.isArray(templates.personal) ? templates.personal : [];
          personalHost.replaceChildren(...personal.filter((template) => template && typeof template === "object").map(personalFormatOption));
          personalHost.hidden = !back || back.hidden || !personalHost.children.length;
          personalLoaded = true;
          if (loadStatus) { loadStatus.textContent = ""; loadStatus.hidden = true; }
        } catch (_error) {
          if (!controls.isConnected || !loadStatus) return;
          loadStatus.textContent = tr("summary.personal_load_failed_picker", "Личные форматы не загрузились. Откройте «Все форматы» еще раз или перейдите в настройки.");
          loadStatus.hidden = !back || back.hidden;
        } finally {
          personalLoading = false;
          if (controls.isConnected) sizePopover();
        }
      };
      const applyServerCandidate = (candidate) => {
        currentOutcomeSetId = candidate.current_outcome_set_id || currentOutcomeSetId;
        activeTemplate = templateFromCandidate(candidate);
        renderCandidate(candidate);
        if (candidate.state === "generating") {
          pollingTimer = window.setTimeout(() => pollCandidate(candidate), 1200);
        }
      };
      button.addEventListener("click", () => popover.hidden ? open() : close());
      info?.addEventListener("toggle", () => {
        if (info.open) close({ restoreFocus: false });
      });
      controls.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        if (info?.open) {
          event.preventDefault();
          event.stopPropagation();
          info.open = false;
          info.querySelector("summary")?.focus({ preventScroll: true });
        } else if (!popover.hidden) {
          event.preventDefault();
          event.stopPropagation();
          close();
        }
      });
      button.addEventListener("keydown", (event) => {
        if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        open();
        const items = visibleOptions();
        const target = event.key === "ArrowUp" || event.key === "End"
          ? items[items.length - 1]
          : items[0];
        focusOption(target);
      });
      listbox.addEventListener("keydown", (event) => {
        const option = event.target.closest?.('[role="option"]');
        if (!option) return;
        if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const items = visibleOptions();
        const current = items.indexOf(option);
        const next = event.key === "Home" ? 0
          : event.key === "End" ? items.length - 1
          : (current + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        focusOption(items[next]);
      });
      listbox.addEventListener("click", (event) => {
        const option = event.target.closest?.("[data-summary-format-option]");
        if (!option || option.disabled || button.disabled || option.closest("[hidden]")) return;
        close();
        const template = templateFrom(option);
        const optionLang = selectedOutputLanguage(option);
        if (isCurrentFormat(template) && (!optionLang || optionLang === "auto")) {
          showCurrentFormatAction(template);
          return;
        }
        requestTemplateVariant(template, optionLang);
      });
      popover.addEventListener("pointerdown", (event) => {
        const target = event.target.closest?.("button, a");
        if (!target || target.disabled || event.button !== 0) return;
        // WebKit does not focus buttons on click; keep the menu focus inside until selection.
        event.preventDefault();
        target.focus({ preventScroll: true });
      });
      allFormats?.addEventListener("click", openFormatPicker);
      back?.addEventListener("click", () => open());
      const describeOption = (event) => {
        const option = event.target.closest?.("[data-summary-format-option]");
        if (!option || !description) return;
        description.textContent = option.dataset.templatePurpose || tr("summary.personal_format_purpose", "Личный формат итогов");
        if (event.type === "focusin") {
          options().forEach((item) => { item.tabIndex = item === option ? 0 : -1; });
        }
      };
      listbox.addEventListener("focusin", describeOption);
      listbox.addEventListener("mouseover", describeOption);
      controls.addEventListener("focusout", () => {
        window.setTimeout(() => {
          if (!popover.hidden && !popover.contains(document.activeElement) && document.activeElement !== button) close({ restoreFocus: false });
        }, 0);
      });
      window.addEventListener("resize", sizePopover);
      document.addEventListener("scroll", sizePopover, true);
      document.addEventListener("click", (event) => {
        if (!popover.hidden && event.target instanceof Node && !controls.contains(event.target)) {
          close({ restoreFocus: false });
        }
        if (info?.open && event.target instanceof Node && !info.contains(event.target)) info.open = false;
      });
      const resumeCandidate = window.sessionStorage.getItem(candidateStorageKey);
      const resumeCachedCandidate = () => {
        if (!resumeCandidate) return false;
        let resumed = { poll_url: resumeCandidate, template: null };
        try {
          const stored = JSON.parse(resumeCandidate);
          if (stored && typeof stored.poll_url === "string") resumed = stored;
        } catch (_error) {
          // A pre-121 URL-only value can still be polled; server state remains authoritative.
        }
        activeTemplate = resumed.template || null;
        activeRequestIntent = resumed.requestIntent || "manual_format";
        activeRequestIntentId = resumed.requestIntentId || null;
        pollAttempts = Number(resumed.pollAttempts || 0);
        pollDeadline = Number(resumed.pollDeadline || (Date.now() + 5 * 60 * 1000));
        pollDelay = Number(resumed.pollDelay || 1500);
        setBusy(true);
        showStatus(tr("summary.status.checking_version", "Проверяем новую версию. Текущие итоги остаются доступны."));
        pollCandidate({ poll_url: resumed.poll_url });
        return true;
      };
      const initialCandidateLoadGeneration = candidateRequestGeneration;
      const showCandidateHistoryFailure = () => showStatus(
        tr("summary.status.history_failed", "Не удалось проверить сохраненные варианты. Текущие итоги доступны."),
        "attention",
        [{ text: tr("common.retry", "Повторить"), action: () => window.location.reload(), primary: true }]
      );
      fetch(`/api/v1/cabinet/meetings/${meetingId}/summary-candidates`, {
        credentials: "same-origin",
        cache: "no-store"
      }).then((response) => response.ok ? response.json() : null).then((payload) => {
        if (initialCandidateLoadGeneration !== candidateRequestGeneration || !controls.isConnected) return;
        const candidates = Array.isArray(payload) ? payload : (Array.isArray(payload?.candidates) ? payload.candidates : []);
        const acceptedIndex = candidates.findIndex((candidate) => (
          candidate.state === "accepted"
          && candidate.outcome_set_id
          && candidate.outcome_set_id === candidate.current_outcome_set_id
        ));
        const current = candidates.find((candidate, index) => [
          "generating", "ready", "blocked"
        ].includes(candidate.state) || (
          ["failed", "stale", "expired"].includes(candidate.state)
          && (acceptedIndex < 0 || index < acceptedIndex)
        ));
        if (current) {
          window.clearTimeout(pollingTimer);
          applyServerCandidate(current);
          return;
        }
        const latestFailure = candidates.find((candidate) => candidate.state === "failed");
        if (latestFailure && acceptedIndex < 0 && !currentOutcomeSetId) {
          applyServerCandidate(latestFailure);
          return;
        }
        if (!resumeCachedCandidate() && payload === null) {
          showCandidateHistoryFailure();
        }
      }).catch(() => {
        if (!resumeCachedCandidate()) {
          showCandidateHistoryFailure();
        }
      });
      if (window.sessionStorage.getItem(acceptedFocusKey) === "current") {
        window.sessionStorage.removeItem(acceptedFocusKey);
        window.requestAnimationFrame(() => {
          activateDetailTab("outcomes");
          document.querySelector("[data-summary-current-result]")?.focus({ preventScroll: false });
        });
      }
    });
  };

  const initSummaryTemplateSettings = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    document.querySelectorAll("[data-summary-template-settings]").forEach((settings) => {
      if (settings.dataset.summaryTemplateReady === "true") return;
      settings.dataset.summaryTemplateReady = "true";
      const endpoint = settings.dataset.templateEndpoint;
      const defaultEndpoint = settings.dataset.summaryDefaultEndpoint;
      const defaultSelect = settings.querySelector("[data-summary-default-template]");
      const defaultHelp = settings.querySelector("[data-summary-default-help]");
      const list = settings.querySelector("[data-summary-personal-template-list]");
      const status = settings.querySelector("[data-summary-template-settings-status]");
      const dialog = settings.querySelector("[data-summary-template-dialog]");
      const form = dialog?.querySelector("[data-summary-template-form]");
      const error = dialog?.querySelector("[data-summary-template-form-error]");
      const title = dialog?.querySelector("[data-summary-template-dialog-title]");
      let editingTemplate = null, editorQueue = null, defaultQueue = null;
      const templateValues = (t) => Object.fromEntries(["name","purpose","sections","output_language","detail_level"].map(k=>[k,t[k]]));
      const acknowledged = (payload, values) => ({saved:true, actor:payload.actor, workspace:payload.workspace, values, version:payload.version});
      const verifiedList = async () => {
        const payload=await request(endpoint);
        const scope=window.GRAFSettings.headers();
        if(payload.actor!==scope["X-Graf-Expected-Actor"]||payload.workspace!==scope["X-Graf-Expected-Workspace"]||!Array.isArray(payload.personal))throw new Error("scope");
        return payload;
      };
      const showSaveStatus = (element, queue, state, message) => {
        if(!element)return; element.hidden=!message;element.textContent=message;
        if(["error","conflict"].includes(state)){const retry=document.createElement("button");retry.type="button";retry.className="button quiet";retry.textContent=state==="conflict"?tr("autosave.apply_mine","Применить мой выбор"):tr("common.retry","Повторить");retry.onclick=()=>queue.retry(state==="conflict");element.append(" ",retry);window.GRAFSettings.offerRemote(element,queue,state);}
      };
      let returnFocus = null;
      let returnFocusTemplateId = null;
      let closingDialog = false;
      let canManageDefault = false;
      const setStatus = (message) => { if (status) status.textContent = message; };
      const setError = (message = "") => {
        if (!error) return;
        error.textContent = message;
        error.hidden = !message;
        if (message) error.focus({ preventScroll: true });
      };
      const request = async (url, method = "GET", body) => {
        const response = await window.GRAFSettings.request(url, {
          method, headers: {...window.GRAFSettings.headers(), ...(body === undefined ? {} : {"Content-Type":"application/json"})},
          body: body === undefined ? undefined : JSON.stringify(body)
        });
        const payload = response.status === 204 ? null : await response.json();
        return payload;
      };
      const focusTrigger = (returnFocus) => {
        if (returnFocus?.isConnected) returnFocus.focus({ preventScroll: true });
      };
      const closeDialog = async () => {
        if (closingDialog) return;
        closingDialog = true;
        try {
          if (editingTemplate && !await window.GRAFSettings.prepareToLeave()) return;
          if (!(dialog instanceof HTMLDialogElement)) return;
          editorQueue?.dispose?.();
          editorQueue = null;
          const restoreId = returnFocusTemplateId;
          const restoreFallback = returnFocus;
          const shouldReload = Boolean(editingTemplate);
          editingTemplate = null;
          returnFocusTemplateId = null;
          returnFocus = null;
          dialog.close();
          if (shouldReload) await loadTemplates();
          if (dialog.open) return;
          const active = document.activeElement;
          if (active && active !== document.body && active !== document.documentElement) return;
          const restoredTrigger = restoreId && list
            ? [...list.querySelectorAll("[data-template-actions-id]")].find(
                (node) => node.dataset.templateActionsId === restoreId
              )
            : null;
          focusTrigger(restoredTrigger instanceof HTMLElement ? restoredTrigger : restoreFallback);
        } finally {
          closingDialog = false;
        }
      };
      const setSections = (sections) => {
        form?.querySelectorAll('input[name="sections"]').forEach((input) => {
          input.checked = sections.includes(input.value);
        });
      };
      const openEditor = (trigger, template = null) => {
        if (!(dialog instanceof HTMLDialogElement) || !form) return;
        returnFocus = trigger;
        editingTemplate = template?.template_id ? template : null;
        returnFocusTemplateId = editingTemplate ? String(editingTemplate.template_id) : null;
        form.reset();
        setError();
        const name = form.elements.namedItem("name");
        const purpose = form.elements.namedItem("purpose");
        const language = form.elements.namedItem("output_language");
        const detail = form.elements.namedItem("detail_level");
        if (title) title.textContent = editingTemplate
          ? tr("summary.template.edit_title", "Изменить формат")
          : tr("summary.template.new_title", "Новый формат");
        if (template) {
          if (name) name.value = editingTemplate
            ? template.name
            : tr("summary.template.copy_suffix", "{name} — копия", { name: template.name }).slice(0, 80);
          if (purpose) purpose.value = template.purpose;
          if (language) language.value = template.output_language || "ru";
          if (detail) detail.value = template.detail_level || "standard";
          initSettingsComboboxes();
          setSections(template.sections || ["summary", "action_items"]);
        }
        const submit=form.querySelector('[data-summary-template-submit]');
        submit.hidden=!!editingTemplate;
        form.querySelector('[data-summary-template-dialog-cancel]').textContent=editingTemplate
          ? tr("common.done", "Готово")
          : tr("common.cancel", "Отмена");
        editorQueue?.dispose?.();
        editorQueue=null;
        if(editingTemplate) {
          const templateKey=editingTemplate.template_key;
          editorQueue=window.GRAFSettings.create(`${endpoint}:${templateKey}`, {
            initial:templateValues(editingTemplate), version:editingTemplate.version,
            valid:()=>form.checkValidity() && form.querySelectorAll('input[name="sections"]:checked').length>0,
            render(state,message,values){
              if(editingTemplate?.template_key!==templateKey)return;
              showSaveStatus(error,editorQueue,state,message);
              window.GRAFSettings.write(form,values);
              initSettingsComboboxes();
            },
            async save(fields,values,previous,version){
              const updated=await request(`${endpoint}/${editingTemplate.template_id}`,'PATCH',{...values,expected_version:Number(version)});
              if(!updated.template_id||updated.template_key!==templateKey||updated.version<=Number(version))throw new Error('unavailable');
              editingTemplate=updated;
              return acknowledged(updated,templateValues(updated));
            },
            async load(){
              const payload=await verifiedList();
              const current=payload.personal.find(t=>t.template_key===templateKey);if(!current)throw new Error('unavailable');
              editingTemplate=current;return {values:templateValues(current),version:current.version};
            }
          });
        }
        dialog.showModal();
        name?.focus({ preventScroll: true });
      };
      const templateErrorCopy = (code) => ({
        summary_template_conflict: tr("summary.template.err_conflict", "Формат уже изменился. Обновите список и повторите."),
        summary_template_limit: tr("summary.template.err_limit", "Достигнут лимит личных форматов."),
        summary_template_not_found: tr("summary.template.err_not_found", "Формат больше недоступен.")
      }[code] || tr("summary.template.err_generic", "Не удалось сохранить формат. Проверьте поля и попробуйте снова."));
      const mutateTemplate = async (template, action) => {
        try {
          const summaries = list ? Array.from(list.querySelectorAll("summary[data-template-actions-id]")) : [];
          const currentIdx = template?.template_id
            ? summaries.findIndex((node) => node.dataset.templateActionsId === String(template.template_id))
            : -1;
          const neighborId = currentIdx >= 0
            ? (summaries[currentIdx + 1]?.dataset.templateActionsId || summaries[currentIdx - 1]?.dataset.templateActionsId || "")
            : "";
          setStatus(tr("common.saving", "Сохраняем…"));
          if (action === "duplicate") {
            await request(`${endpoint}/${template.template_id}/duplicate`, "POST");
          } else if (action === "archive") {
            await request(`${endpoint}/${template.template_id}/archive`, "POST");
          } else if (action === "delete") {
            const confirmed = await askToConfirm({
              title: tr("summary.template.delete_title", "Удалить формат?"),
              message: tr("summary.template.delete_message", "Формат «{name}» будет удален. Старые итоги встреч сохранятся.", { name: template.name }),
              confirmLabel: tr("common.delete", "Удалить"),
              tone: "danger"
            });
            if (!confirmed) { setStatus(""); return; }
            await request(`${endpoint}/${template.template_id}`, "DELETE");
          }
          await loadTemplates();
          if (!document.activeElement || document.activeElement === document.body || !document.activeElement.isConnected) {
            const nextSummaries = list ? Array.from(list.querySelectorAll("summary[data-template-actions-id]")) : [];
            const targetId = action === "duplicate" && template?.template_id ? String(template.template_id) : neighborId;
            const restoreNode = (targetId && nextSummaries.find((node) => node.dataset.templateActionsId === targetId))
              || nextSummaries[0]
              || createButton;
            restoreNode?.focus({ preventScroll: true });
          }
          setStatus(
            action === "duplicate"
              ? tr("summary.template.duplicated", "Копия создана.")
              : action === "archive"
              ? tr("summary.template.archived", "Формат скрыт.")
              : tr("summary.template.deleted", "Формат удален.")
          );
        } catch (requestError) {
          setStatus(templateErrorCopy(requestError instanceof Error ? requestError.message : ""));
        }
      };
      const menuIconSvg = (kind) => {
        const paths = {
          edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
          copy: '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
          default: '<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/>',
          hide: '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><path d="m1 1 22 22"/>',
          delete: '<path d="M10 11v6"/><path d="M14 11v6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
          lock: '<rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
          doc: '<path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8l6 6v12a2 2 0 0 1-2 2z"/><path d="M14 2v6h6"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>'
        };
        const span = document.createElement("span");
        span.innerHTML = `<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[kind] || ""}</svg>`;
        return span.firstElementChild;
      };
      const syncDefaultBadges = (activeKey) => {
        settings.querySelectorAll(".summary-template-row[data-template-key]").forEach((card) => {
          const isDefault = Boolean(activeKey) && card.dataset.templateKey === activeKey;
          const badge = card.querySelector("[data-summary-default-badge]");
          if (badge) badge.hidden = !isDefault;
          const setDefaultBtn = card.querySelector("[data-summary-template-set-default]");
          if (setDefaultBtn) setDefaultBtn.hidden = !canManageDefault || isDefault;
        });
      };
      const setTemplateAsDefault = (templateKey) => {
        if (!defaultSelect || !canManageDefault || !templateKey) return;
        defaultSelect.value = templateKey;
        settingsCombos.get(defaultSelect)?.sync();
        syncDefaultBadges(templateKey);
        defaultQueue?.edit({ template_key: templateKey });
      };
      const renderTemplates = (templates) => {
        if (!list) return;
        if (!templates.length) {
          list.replaceChildren();
          return;
        }
        list.replaceChildren(...templates.map((template) => {
          const row = document.createElement("article");
          row.className = "summary-template-row";
          if (template.template_key) row.dataset.templateKey = String(template.template_key);
          const copy = document.createElement("div");
          copy.className = "summary-template-row__body settings-list-item__content";
          const head = document.createElement("span");
          head.className = "summary-template-row__head";
          const iconWrap = document.createElement("span");
          iconWrap.className = "summary-template-row__icon";
          iconWrap.dataset.formatTone = "personal";
          iconWrap.setAttribute("aria-hidden", "true");
          iconWrap.append(menuIconSvg("doc"));
          const name = document.createElement("strong");
          name.className = "settings-list-item__title";
          const purpose = document.createElement("span");
          purpose.className = "settings-list-item__desc";
          name.textContent = template.name;
          purpose.textContent = template.purpose;
          head.append(iconWrap, name);
          copy.append(head, purpose);

          const footer = document.createElement("div");
          footer.className = "summary-template-row__footer";
          const scope = document.createElement("span");
          scope.className = "summary-template-row__scope";
          const scopeText = document.createElement("span");
          scopeText.textContent = tr("summary.template.scope_personal", "Личный");
          scope.append(menuIconSvg("lock"), scopeText);

          const end = document.createElement("span");
          end.className = "summary-template-row__end";
          const defaultBadge = document.createElement("span");
          defaultBadge.className = "summary-template-default-badge";
          defaultBadge.dataset.summaryDefaultBadge = "";
          defaultBadge.hidden = !defaultSelect || defaultSelect.value !== template.template_key;
          const badgeLabel = document.createElement("span");
          badgeLabel.textContent = tr("summary.template.badge_default", "По умолчанию");
          defaultBadge.append(menuIconSvg("default"), badgeLabel);

          const actions = document.createElement("details");
          actions.className = "summary-template-actions";
          const summary = document.createElement("summary");
          if (template.template_id) {
            summary.dataset.templateActionsId = String(template.template_id);
          }
          summary.textContent = "⋯";
          summary.setAttribute("aria-label", tr("summary.template.actions_aria", "Действия с форматом «{name}»", { name: template.name }));
          const menu = document.createElement("div");
          menu.className = "summary-template-actions__menu";
          actions.append(summary, menu);
          [
            [tr("common.edit", "Изменить"), "edit", () => openEditor(summary, template), false, false],
            [tr("common.duplicate", "Копировать"), "copy", () => mutateTemplate(template, "duplicate"), false, false],
            [tr("summary.template.set_default", "Сделать по умолчанию"), "default", () => setTemplateAsDefault(template.template_key), false, true],
            [tr("common.hide", "Скрыть"), "hide", () => mutateTemplate(template, "archive"), false, false],
            [tr("common.delete", "Удалить"), "delete", () => mutateTemplate(template, "delete"), true, false]
          ].forEach(([text, iconKind, handler, isDanger, isSetDefault]) => {
            if (isDanger) {
              const sep = document.createElement("div");
              sep.className = "summary-template-actions__sep";
              sep.setAttribute("role", "separator");
              menu.append(sep);
            }
            const button = document.createElement("button");
            button.type = "button";
            button.className = isDanger ? "button quiet summary-template-actions__delete" : "button quiet";
            if (isSetDefault) {
              button.dataset.summaryTemplateSetDefault = "";
              button.hidden = !canManageDefault || Boolean(defaultSelect && defaultSelect.value === template.template_key);
            }
            const labelSpan = document.createElement("span");
            labelSpan.textContent = text;
            button.append(menuIconSvg(iconKind), labelSpan);
            button.addEventListener("click", () => {
              const hadFocus = actions.contains(document.activeElement);
              actions.open = false;
              if (hadFocus) summary.focus({ preventScroll: true });
              handler();
            });
            menu.append(button);
          });
          actions.addEventListener("toggle", () => {
            if (!actions.open) return;
            settings.querySelectorAll(".summary-template-actions[open]").forEach((peer) => {
              if (peer !== actions) peer.open = false;
            });
          });
          copy.addEventListener("click", () => openEditor(summary, template));
          end.append(defaultBadge, actions);
          footer.append(scope, end);
          row.append(copy, footer);
          return row;
        }));
      };
      if (document.body.dataset.summaryTemplateActionsReady !== "true") {
        document.body.dataset.summaryTemplateActionsReady = "true";
        document.body.addEventListener("click", (event) => {
          if (!(event.target instanceof Element)) return;
          if (event.target.closest(".summary-template-actions")) return;
          document.querySelectorAll(".summary-template-actions[open]").forEach((details) => {
            details.open = false;
          });
        });
        document.body.addEventListener("keydown", (event) => {
          if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog[open]")) return;
          const openMenu = (event.target instanceof Element ? event.target.closest(".summary-template-actions[open]") : null)
            || document.querySelector(".summary-template-actions[open]");
          if (!openMenu) return;
          event.preventDefault();
          event.stopPropagation();
          const hadFocus = openMenu.contains(document.activeElement);
          openMenu.open = false;
          if (hadFocus) openMenu.querySelector("summary")?.focus({ preventScroll: true });
        });
      }
      const loadTemplates = async () => {
        try {
          const payload = await verifiedList();
          const personal = payload.personal || [];
          renderTemplates(personal);
          if (defaultSelect) {
            canManageDefault = payload.can_manage_default === true;
            defaultSelect.querySelectorAll("option[data-personal-template]").forEach((option) => option.remove());
            personal.forEach((template) => {
              const option = document.createElement("option");
              option.value = template.template_key;
              option.textContent = tr("summary.template.personal_option", "{name} — личный", { name: template.name });
              option.dataset.personalTemplate = "";
              option.dataset.templateId = template.template_id;
              option.dataset.templateVersion = String(template.version);
              defaultSelect.append(option);
            });
            if(!defaultQueue) {
              defaultQueue=window.GRAFSettings.create(defaultEndpoint, {
                initial:{template_key:payload.default_template_key},
                render(state,message,values){defaultSelect.value=values.template_key;settingsCombos.get(defaultSelect)?.sync();syncDefaultBadges(values.template_key);showSaveStatus(status,defaultQueue,state,message);},
                async save(fields,values){
                  const option=Array.from(defaultSelect.options).find(o=>o.value===values.template_key);
                  const result=await request(defaultEndpoint,'PUT',{template_key:values.template_key,template_id:option?.dataset.templateId||null,template_version:Number(option?.dataset.templateVersion||1)});
                  if(result.template_key!==values.template_key)throw new Error('unavailable');
                  return acknowledged(result,{template_key:result.template_key});
                },
                async load(){const latest=await verifiedList();return {values:{template_key:latest.default_template_key}};}
              });
            }
            defaultSelect.value = defaultQueue.attach({template_key:payload.default_template_key}).template_key;
            defaultSelect.disabled = !canManageDefault;
            settingsCombos.get(defaultSelect)?.sync();
            syncDefaultBadges(defaultSelect.value);
          }
          if (defaultHelp) {
            defaultHelp.textContent = payload.can_manage_default
              ? ""
              : tr("summary.template.owner_only", "Изменить может владелец пространства.");
          }
        } catch (_error) {
          setStatus(tr("summary.template.load_failed_retry", "Личные форматы не загрузились. Повторите попытку."));
          if (list) {
            list.replaceChildren();
            const message = document.createElement("p");
            message.className = "muted";
            message.textContent = tr("summary.template.load_failed", "Не удалось загрузить личные форматы.");
            const retry = document.createElement("button");
            retry.type = "button";
            retry.className = "button quiet";
            retry.textContent = tr("common.retry", "Повторить");
            retry.addEventListener("click", () => {
              setStatus(tr("summary.loading_personal", "Загружаем личные форматы…"));
              loadTemplates();
            });
            list.append(message, retry);
          }
        }
      };
      defaultSelect?.addEventListener("change", () => {
        syncDefaultBadges(defaultSelect.value);
        defaultQueue?.edit({template_key:defaultSelect.value});
      });
      let composing=false;
      const updateEditor=event=>{
        if(!editorQueue||composing||event.isComposing)return;
        const data=new FormData(form);
        editorQueue.edit({name:String(data.get('name')||''),purpose:String(data.get('purpose')||''),sections:data.getAll('sections'),output_language:data.get('output_language'),detail_level:data.get('detail_level')},event.type==='input'?500:0);
      };
      form?.addEventListener('input',updateEditor);form?.addEventListener('change',updateEditor);
      form?.addEventListener('compositionstart',()=>composing=true);
      form?.addEventListener('compositionend',event=>{composing=false;updateEditor(event);});
      settings.querySelector("[data-summary-template-create]")?.addEventListener("click", (event) => {
        openEditor(event.currentTarget);
      });
      const openBuiltInCopy = (row, opener) => {
        if (!row) return;
        openEditor(opener || row, {
          name: row.dataset.templateName,
          purpose: row.dataset.templatePurpose,
          sections: (row.dataset.templateSections || "").split(",").filter(Boolean),
          output_language: "ru",
          detail_level: "standard"
        });
      };
      settings.querySelectorAll("[data-summary-template-built-in]").forEach((row) => {
        const actions = row.querySelector(".summary-template-actions");
        const summary = actions?.querySelector("summary");
        actions?.addEventListener("toggle", () => {
          if (!actions.open) return;
          settings.querySelectorAll(".summary-template-actions[open]").forEach((peer) => {
            if (peer !== actions) peer.open = false;
          });
        });
        row.querySelector(".summary-template-row__body")?.addEventListener("click", () => {
          openBuiltInCopy(row, summary || row);
        });
      });
      settings.querySelectorAll("[data-summary-template-copy]").forEach((button) => {
        button.addEventListener("click", () => {
          const row = button.closest("[data-summary-template-built-in]");
          const actions = button.closest(".summary-template-actions");
          const opener = actions?.querySelector("summary") || button;
          if (actions) actions.open = false;
          openBuiltInCopy(row, opener);
        });
      });
      settings.querySelectorAll("[data-summary-template-set-default]").forEach((button) => {
        button.addEventListener("click", () => {
          const actions = button.closest(".summary-template-actions");
          const summary = actions?.querySelector("summary");
          const hadFocus = Boolean(actions && actions.contains(document.activeElement));
          if (actions) actions.open = false;
          if (hadFocus) summary?.focus({ preventScroll: true });
          setTemplateAsDefault(button.dataset.templateKey || "");
        });
      });
      dialog?.querySelectorAll("[data-summary-template-dialog-close], [data-summary-template-dialog-cancel]").forEach((button) => {
        button.addEventListener("click", closeDialog);
      });
      dialog?.addEventListener("cancel", (event) => {
        event.preventDefault();
        closeDialog();
      });
      if (dialog) closeOnBackdropClick(dialog, () => closeDialog());
      dialog?.addEventListener("keydown", (event) => trapModalFocus(dialog, event));
      form?.addEventListener("keydown", event => {
        if(event.key==='Enter' && event.target instanceof HTMLInputElement && !event.isComposing){
          event.preventDefault();editorQueue?.flush();
        }
      });
      form?.addEventListener("submit", async (event) => {
        event.preventDefault();
        if(editorQueue){await editorQueue.flush();return;}
        const data = new FormData(form);
        const sections = data.getAll("sections");
        if (!sections.length) {
          setError(tr("summary.template.sections_required", "Выберите хотя бы один раздел."));
          return;
        }
        const payload = {
          name: String(data.get("name") || "").trim(),
          purpose: String(data.get("purpose") || "").trim(),
          sections,
          output_language: String(data.get("output_language") || "ru"),
          detail_level: String(data.get("detail_level") || "standard"),
          ...(editingTemplate ? { expected_version: editingTemplate.version } : {})
        };
        const submit = form.querySelector("[data-summary-template-submit]");
        if (submit) submit.disabled = true;
        try {
          await request(
            editingTemplate ? `${endpoint}/${editingTemplate.template_id}` : endpoint,
            editingTemplate ? "PATCH" : "POST",
            payload
          );
          await closeDialog();
          await loadTemplates();
          setStatus(editingTemplate
            ? tr("summary.template.updated", "Формат обновлен.")
            : tr("summary.template.created", "Формат создан."));
        } catch (requestError) {
          setError(templateErrorCopy(requestError instanceof Error ? requestError.message : ""));
        } finally {
          if (submit) submit.disabled = false;
        }
      });
      loadTemplates();
    });
  };

  const initMeetingContextPanels = () => {
    const triggers = Array.from(document.querySelectorAll("[data-meeting-panel-open]"));
    const panels = Array.from(document.querySelectorAll("[data-meeting-context-panel]"));
    if (!triggers.length || !panels.length) return;
    const triggerFor = (panel) => triggers.find(
      (trigger) => trigger.dataset.meetingPanelOpen === panel.dataset.meetingContextPanel
    );
    const panelIsOpen = (panel) => panel instanceof HTMLDialogElement ? panel.open : !panel.hidden;
    const menuItems = (panel) => Array.from(panel.querySelectorAll('[role="menuitem"]'))
      .filter((item) => isUsableFocusTarget(item) && !item.matches(":disabled"));
    const focusMenuItem = (panel, index) => {
      const items = menuItems(panel);
      if (!items.length) return;
      items[(index + items.length) % items.length].focus({ preventScroll: true });
    };
    const closePanel = (panel, restoreFocus = false) => {
      if (panel instanceof HTMLDialogElement) {
        if (panel.open) panel.close();
      } else {
        panel.hidden = true;
      }
      const trigger = triggerFor(panel);
      if (trigger?.getAttribute("aria-haspopup") === "menu") trigger.setAttribute("aria-expanded", "false");
      if (restoreFocus) restoreMeetingActionFocus(trigger);
    };
    const closePanels = () => panels.forEach((panel) => closePanel(panel));
    const openPanel = (panel, edge = 0) => {
      closePanels();
      const trigger = triggerFor(panel);
      if (trigger?.getAttribute("aria-haspopup") === "menu") trigger.setAttribute("aria-expanded", "true");
      if (panel instanceof HTMLDialogElement && typeof panel.showModal === "function") {
        panel.showModal();
        modalFocusTargets(panel)[0]?.focus({ preventScroll: true });
      } else {
        panel.hidden = false;
        focusMenuItem(panel, edge);
      }
    };
    triggers.forEach((trigger) => {
      if (trigger.dataset.meetingPanelReady === "true") return;
      trigger.dataset.meetingPanelReady = "true";
      const panel = panels.find((candidate) => candidate.dataset.meetingContextPanel === trigger.dataset.meetingPanelOpen);
      if (!panel) return;
      trigger.addEventListener("click", () => {
        if (panelIsOpen(panel)) {
          closePanel(panel, true);
          return;
        }
        openPanel(panel);
      });
      if (trigger.getAttribute("role") !== "menuitem") {
        trigger.addEventListener("keydown", (event) => {
          if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
          event.preventDefault();
          openPanel(panel, event.key === "ArrowUp" ? -1 : 0);
        });
      }
      if (!(panel instanceof HTMLDialogElement) || panel.dataset.meetingDialogReady === "true") return;
      panel.dataset.meetingDialogReady = "true";
      panel.querySelector("[data-meeting-panel-close]")?.addEventListener("click", () => closePanel(panel, true));
      panel.addEventListener("cancel", (event) => {
        event.preventDefault();
        closePanel(panel, true);
      });
      panel.addEventListener("click", (event) => {
        if (event.target === panel) closePanel(panel, true);
      });
      panel.addEventListener("keydown", (event) => trapModalFocus(panel, event));
    });
    panels.filter((panel) => panel.getAttribute("role") === "menu").forEach((panel) => {
      if (panel.dataset.meetingMenuReady === "true") return;
      panel.dataset.meetingMenuReady = "true";
      panel.addEventListener("keydown", (event) => {
        const item = event.target.closest?.('[role="menuitem"]');
        if (!item) return;
        const items = menuItems(panel);
        const current = items.indexOf(item);
        if (event.key === "Escape") {
          event.preventDefault();
          closePanel(panel, true);
        } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          focusMenuItem(panel, current + (event.key === "ArrowDown" ? 1 : -1));
        } else if (event.key === "Home" || event.key === "End") {
          event.preventDefault();
          focusMenuItem(panel, event.key === "End" ? -1 : 0);
        }
      });
      panel.addEventListener("click", (event) => {
        const item = event.target.closest?.('[role="menuitem"]');
        if (!item) return;
        if (item.matches("a[href]")) {
          window.setTimeout(() => closePanel(panel), 0);
          return;
        }
        closePanel(panel);
      });
    });
    if (document.body.dataset.meetingPanelEscapeReady === "true") return;
    document.body.dataset.meetingPanelEscapeReady = "true";
    document.addEventListener("click", (event) => {
      const openPanel = panels.find((panel) => panel.getAttribute("role") === "menu" && panelIsOpen(panel));
      if (!openPanel || event.target.closest?.("[data-meeting-context-panel], [data-meeting-panel-open]")) return;
      const opensDestination = event.target.closest?.(
        "[data-share-dialog-open], [data-export-dialog-open], [data-meeting-delete-dialog-open]"
      );
      closePanel(openPanel, !opensDestination);
    });
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      const openPanel = panels.find((panel) => panel.getAttribute("role") === "menu" && panelIsOpen(panel));
      if (openPanel) closePanel(openPanel, true);
    });
  };

  const formatTime = (seconds) => {
    if (!Number.isFinite(seconds) || seconds < 0) return "00:00";
    const rounded = Math.floor(seconds);
    const minutes = Math.floor(rounded / 60);
    const rest = String(rounded % 60).padStart(2, "0");
    return `${String(minutes).padStart(2, "0")}:${rest}`;
  };

  const reportPlaybackFailure = (player) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const shell = player?.closest?.("[data-playback-shell]");
    const playbackError = shell?.querySelector("[data-playback-error]");
    if (playbackError) playbackError.hidden = false;
    const toggle = shell?.querySelector("[data-playback-toggle]");
    if (!toggle) return;
    const playIcon = toggle.querySelector("[data-playback-play-icon]");
    const pauseIcon = toggle.querySelector("[data-playback-pause-icon]");
    if (playIcon) playIcon.hidden = false;
    if (pauseIcon) pauseIcon.hidden = true;
    toggle.setAttribute("aria-label", tr("detail.playback_play", "Воспроизвести"));
  };

  const scrollTranscriptTurnIntoView = (turn, behavior = "auto") => {
    const main = turn.closest(".detail-page-main");
    if (!main) { turn.scrollIntoView({ block: "center", behavior }); return; }
    const bounds = main.getBoundingClientRect();
    const header = main.querySelector("[data-meeting-detail-header]");
    const top = header && getComputedStyle(header).position === "sticky"
      ? Math.max(bounds.top, header.getBoundingClientRect().bottom) : bounds.top;
    const height = Math.max(0, bounds.bottom - top);
    const target = turn.getBoundingClientRect().height > height
      ? turn.querySelector(".text") || turn : turn;
    const rect = target.getBoundingClientRect();
    main.scrollTo({
      top: main.scrollTop + rect.top - top - Math.max(0, (height - rect.height) / 2),
      behavior,
    });
  };

  const initSharedLinkPosition = ({ seek = true } = {}) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const sharedMain = document.querySelector("[data-share-media-version]");
    if (sharedMain === sharedLinkContext?.detail) return;
    const pendingSeek = Boolean(sharedLinkMetadata
      && sharedLinkMetadata.url === window.location.href
      && sharedLinkMetadata.version === sharedMain?.dataset.shareMediaVersion);
    sharedLinkContext?.events.abort();
    sharedLinkContext = undefined;
    cancelSharedLinkSeek();
    sharedLinkUrl = "";
    if (!sharedMain?.dataset.shareMediaVersion) return;
    const events = new AbortController();
    const defaultSharedTab = sharedMain?.querySelector('[data-detail-tab][aria-selected="true"]')?.dataset.detailTab;
    const syncSharedPosition = (seek = true) => {
      if (!sharedMain.isConnected) return;
      const url = window.location.href;
      if (seek && url === sharedLinkUrl) return;
      const pendingSeek = Boolean(sharedLinkMetadata
        && sharedLinkMetadata.url === url
        && sharedLinkMetadata.version === sharedMain.dataset.shareMediaVersion);
      sharedLinkUrl = url;
      cancelSharedLinkSeek();

      const fragment = /^#recording(?:\?position_ms=([0-9]{1,8}))?$/.exec(window.location.hash);
      const tab = fragment ? "recording" : window.location.hash === "#outcomes" ? "outcomes"
        : !window.location.hash ? defaultSharedTab : null;
      if (seek && tab) activateDetailTab(tab, { updateUrl: false });

      const params = new URLSearchParams(window.location.search);
      const expected = recordingLinkVersion(params);
      const existing = sharedMain.querySelector("[data-shared-version-notice]");
      if (params.has("media_version") && expected !== sharedMain.dataset.shareMediaVersion) {
        if (!existing) {
          const notice = document.createElement("aside");
          notice.className = "public-reader__notice";
          notice.dataset.sharedVersionNotice = "";
          notice.setAttribute("role", "status");
          notice.append(document.createTextNode(tr("detail.shared_version_updated", "Запись обновилась. Старая позиция не применена.") + " "));
          const refresh = document.createElement("a");
          refresh.textContent = tr("detail.shared_open_from_start", "Открыть новую запись с начала");
          const target = new URL(url);
          target.searchParams.delete("media_version");
          target.hash = "recording";
          refresh.href = target.href;
          notice.append(refresh);
          sharedMain.prepend(notice);
        }
        return;
      }
      existing?.remove();
      if ((!seek && !pendingSeek) || !expected || !fragment?.[1] || Number(fragment[1]) > 86400000) return;

      const seconds = Number(fragment[1]) / 1000;
      const player = document.querySelector("[data-playback-player]");
      const apply = () => {
        if (!sharedMain.isConnected || sharedMain.dataset.shareMediaVersion !== expected
            || window.location.href !== url || document.querySelector("[data-playback-player]") !== player) return;
        cancelSharedLinkSeek();
        if (player) {
          try {
            player.currentTime = Math.min(Number.isFinite(player.duration) ? player.duration : seconds, seconds);
          } catch (_) { reportPlaybackFailure(player); }
        }
        const turn = [...sharedMain.querySelectorAll("[data-transcript-turn]")].find(
          row => Number(row.dataset.startSeconds) <= seconds && Number(row.dataset.endSeconds) > seconds
        );
        if (turn) scrollTranscriptTurnIntoView(turn);
      };
      if (!player || player.readyState >= 1) apply();
      else {
        const metadata = new AbortController();
        sharedLinkMetadata = { events: metadata, url, version: expected };
        player.addEventListener("loadedmetadata", apply, { once: true, signal: metadata.signal });
      }
    };
    sharedLinkContext = { detail: sharedMain, events, sync: syncSharedPosition };
    syncSharedPosition(seek || pendingSeek);
    for (const event of ["hashchange", "popstate"]) {
      window.addEventListener(event, () => syncSharedPosition(), { signal: events.signal });
    }
  };

  const updateSharedLinkPosition = (detail, nextDetail) => {
    if (detail !== sharedLinkContext?.detail) return;
    if (detail.isConnected) {
      detail.dataset.shareMediaVersion = nextDetail?.dataset.shareMediaVersion || "";
      sharedLinkContext.sync(false);
    } else initSharedLinkPosition({ seek: false });
  };

  const initSourceNavigation = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (document.body.dataset.sourceNavigationReady === "true") return;
    document.body.dataset.sourceNavigationReady = "true";
    let sourceReturnTarget = null;
    let sourceReturnScrollTop = 0;
    const clearSourceReturn = () => {
      sourceReturnTarget = null;
      const returnButton = document.querySelector("[data-source-return]");
      if (returnButton) returnButton.hidden = true;
    };
    document.addEventListener("keydown", (event) => {
      if (event.target.closest?.("[data-detail-tab]") && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) clearSourceReturn();
    });
    document.addEventListener("click", (event) => {
      if (event.target.closest?.("[data-detail-tab]")) clearSourceReturn();
      if (event.target.closest?.("[data-source-return]")) {
        const target = sourceReturnTarget;
        activateDetailTab("outcomes");
        clearSourceReturn();
        window.requestAnimationFrame(() => {
          if (!target?.isConnected) return;
          const main = target.closest(".detail-page-main");
          if (main) main.scrollTop = sourceReturnScrollTop;
          target.focus({ preventScroll: true });
        });
        return;
      }
      const control = event.target.closest?.("[data-seek-seconds]");
      if (!control) return;
      const seconds = Number.parseFloat(control.dataset.seekSeconds || "0");
      if (!Number.isFinite(seconds)) return;
      cancelSharedLinkSeek();
      const sourceJump = control.hasAttribute("data-source-segment");
      if (sourceJump) {
        sourceReturnTarget = control;
        sourceReturnScrollTop = control.closest(".detail-page-main")?.scrollTop || 0;
        const returnButton = document.querySelector("[data-source-return]");
        if (returnButton) returnButton.hidden = false;
        activateDetailTab("recording");
      }
      const player = document.querySelector("[data-playback-player]");
      if (player) {
        try {
          player.currentTime = Math.max(0, seconds);
          void player.play().catch(() => reportPlaybackFailure(player));
        } catch (_error) {
          reportPlaybackFailure(player);
        }
      }
      if (!sourceJump) return;
      const turns = Array.from(document.querySelectorAll("[data-transcript-turn]"));
      const sourceSegment = (control.dataset.sourceSegment || "").trim();
      const exactTarget = sourceSegment
        ? turns.find((turn) => (
            (turn.dataset.sourceSegments || "").split(/\s+/).includes(sourceSegment)
          ))
        : null;
      const target = exactTarget || turns.reduce((match, turn) => {
        const start = Number.parseFloat(turn.dataset.startSeconds || "0");
        return Number.isFinite(start) && start <= seconds ? turn : match;
      }, turns[0] || null);
      if (!target) return;
      window.requestAnimationFrame(() => {
        scrollTranscriptTurnIntoView(target);
        target.focus({ preventScroll: true });
        const live = document.querySelector("[data-playback-live-status]");
        if (live) live.textContent = tr("detail.source_opened", "Открыт источник {time} в расшифровке.", { time: formatTime(seconds) });
      });
    });
    const sourceId = new URLSearchParams(window.location.hash.slice(1)).get("graf-source");
    if (sourceId) {
      const target = Array.from(document.querySelectorAll("[data-transcript-turn]")).find(
        (turn) => (turn.dataset.sourceSegments || "").split(/\s+/).includes(sourceId),
      );
      const live = document.querySelector("[data-playback-live-status]");
      if (!target) {
        if (live) live.textContent = tr("detail.source_unavailable", "Источник этой версии недоступен в текущей расшифровке.");
        return;
      }
      // Exact segment identity only: a newer transcript must not resolve by guessed time.
      activateDetailTab("recording", { updateUrl: false });
      const seconds = Number(target.dataset.startSeconds);
      const player = document.querySelector("[data-playback-player]");
      if (player && Number.isFinite(seconds)) {
        try {
          player.currentTime = Math.max(0, seconds);
        } catch (_error) {
          reportPlaybackFailure(player);
        }
      }
      // Initial navigation must wait for the first header/player ResizeObserver layout.
      window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
        scrollTranscriptTurnIntoView(target);
        target.focus({ preventScroll: true });
        if (live) live.textContent = tr("detail.source_opened", "Открыт источник {time} в расшифровке.", { time: formatTime(Number(target.dataset.startSeconds)) });
      }));
    }
  };

  const DEFAULT_TIMELINE_HEIGHT = 120;
  const TIMELINE_RESIZE_STEP = 24;
  const resizeSpeakerTimelines = () => {
    document.querySelectorAll("[data-speaker-timeline-shell]").forEach((shell) => {
      speakerTimelineResizeHandlers.get(shell)?.();
    });
  };

  const initSpeakerTimelineResize = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (document.body.dataset.speakerTimelineResizeViewportReady !== "true") {
      document.body.dataset.speakerTimelineResizeViewportReady = "true";
      window.addEventListener("resize", resizeSpeakerTimelines, { passive: true });
    }
    document.querySelectorAll("[data-speaker-timeline-shell]").forEach((shell) => {
      if (shell.dataset.speakerTimelineResizeReady === "true") return;
      const timeline = shell.querySelector("[data-speaker-timeline]");
      const playback = shell.closest("[data-playback-shell]");
      const handle = playback?.querySelector("[data-speaker-timeline-resize]");
      if (!timeline || !handle || !playback) return;
      const resizeRow = typeof handle.closest === "function"
        ? handle.closest(".speaker-timeline-resize-row")
        : null;
      const setHandleHidden = (isHidden) => {
        handle.hidden = isHidden;
        if (resizeRow) resizeRow.hidden = isHidden;
      };
      shell.dataset.speakerTimelineResizeReady = "true";

      const defaultHeight = Number.parseFloat(
        timeline.dataset.speakerTimelineDefaultHeight || String(DEFAULT_TIMELINE_HEIGHT),
      ) || DEFAULT_TIMELINE_HEIGHT;
      let minimumHeight = 48;
      let currentHeight = minimumHeight;
      let baselineBarTop = playback.getBoundingClientRect().top;
      let drag = null;

      const measureNaturalHeight = () => {
        const inlineHeight = timeline.style.height;
        const inlineMaxHeight = timeline.style.maxHeight;
        timeline.style.height = "auto";
        timeline.style.maxHeight = "none";
        const measuredHeight = Math.ceil(
          Number(timeline.scrollHeight)
            || Number(timeline.getBoundingClientRect?.().height)
            || 0,
        );
        timeline.style.height = inlineHeight;
        timeline.style.maxHeight = inlineMaxHeight;
        return measuredHeight;
      };
      const refreshNaturalHeight = () => {
        const measuredHeight = measureNaturalHeight();
        minimumHeight = Math.min(48, measuredHeight || 48);
        return measuredHeight;
      };
      const contentHeight = () => Math.max(
        minimumHeight,
        Number(timeline.scrollHeight) || minimumHeight,
      );
      const viewportHeight = () => Math.max(
        minimumHeight,
        Math.floor(minimumHeight + Math.max(0, baselineBarTop - 12)),
      );
      const maximumHeight = () => Math.max(
        minimumHeight,
        Math.min(contentHeight(), viewportHeight()),
      );
      const applyHeight = (requestedHeight) => {
        const naturalHeight = contentHeight();
        if (naturalHeight <= minimumHeight + 1) {
          currentHeight = minimumHeight;
          timeline.style.height = "";
          timeline.style.maxHeight = "";
          setHandleHidden(true);
          handle.setAttribute("aria-valuemin", String(minimumHeight));
          handle.setAttribute("aria-valuemax", String(minimumHeight));
          handle.setAttribute("aria-valuenow", String(minimumHeight));
          handle.setAttribute("aria-valuetext", tr("detail.timeline_default_height", "Стандартная высота"));
          shell.dataset.speakerTimelineExpandable = "false";
          delete shell.dataset.speakerTimelineHeight;
          return;
        }
        const maxHeight = maximumHeight();
        currentHeight = Math.max(minimumHeight, Math.min(maxHeight, requestedHeight));
        setHandleHidden(shell.classList.contains("is-collapsed"));
        handle.setAttribute("aria-valuemin", String(minimumHeight));
        handle.setAttribute("aria-valuemax", String(maxHeight));
        handle.setAttribute("aria-valuenow", String(currentHeight));
        handle.setAttribute(
          "aria-valuetext",
          currentHeight <= minimumHeight
            ? tr("detail.timeline_default_height", "Стандартная высота")
            : tr("detail.timeline_height_of", "{current} пикселей из {max}", { current: Math.round(currentHeight), max: Math.round(maxHeight) }),
        );
        shell.dataset.speakerTimelineExpandable = "true";
        shell.dataset.speakerTimelineHeight = String(currentHeight);
        timeline.style.height = `${currentHeight}px`;
        timeline.style.maxHeight = `${currentHeight}px`;
      };
      const resetViewportBaseline = () => {
        const previousHeight = currentHeight;
        timeline.style.height = "";
        timeline.style.maxHeight = "";
        setHandleHidden(false);
        baselineBarTop = playback.getBoundingClientRect().top;
        refreshNaturalHeight();
        applyHeight(previousHeight);
      };
      const stopDrag = (event) => {
        if (!drag) return;
        if (event?.pointerId !== undefined && drag.pointerId !== event.pointerId) return;
        drag = null;
        handle.classList.remove("is-dragging");
        document.body?.classList.remove("is-resizing-speaker-timeline");
        document.removeEventListener("pointermove", moveDrag);
        document.removeEventListener("pointerup", stopDrag);
        document.removeEventListener("pointercancel", stopDrag);
      };
      const moveDrag = (event) => {
        if (!drag) return;
        applyHeight(drag.startHeight + drag.startY - event.clientY);
      };
      handle.addEventListener("pointerdown", (event) => {
        if (event.button !== undefined && event.button !== 0) return;
        event.preventDefault();
        handle.focus({ preventScroll: true });
        drag = {
          pointerId: event.pointerId,
          startY: event.clientY,
          startHeight: currentHeight,
        };
        handle.classList.add("is-dragging");
        document.body?.classList.add("is-resizing-speaker-timeline");
        handle.setPointerCapture?.(event.pointerId);
        document.addEventListener("pointermove", moveDrag);
        document.addEventListener("pointerup", stopDrag);
        document.addEventListener("pointercancel", stopDrag);
      });
      handle.addEventListener("keydown", (event) => {
        let requestedHeight = null;
        if (event.key === "ArrowUp") requestedHeight = currentHeight + TIMELINE_RESIZE_STEP;
        if (event.key === "ArrowDown") requestedHeight = currentHeight - TIMELINE_RESIZE_STEP;
        if (event.key === "Home") requestedHeight = minimumHeight;
        if (event.key === "End") requestedHeight = maximumHeight();
        if (requestedHeight === null) return;
        event.preventDefault();
        applyHeight(requestedHeight);
      });
      speakerTimelineResizeHandlers.set(shell, resetViewportBaseline);
      timeline.style.height = "";
      timeline.style.maxHeight = "";
      setHandleHidden(true);
      baselineBarTop = playback.getBoundingClientRect().top;
      refreshNaturalHeight();
      applyHeight(Math.min(defaultHeight, measureNaturalHeight()));
      const collapse = playback.querySelector("[data-playback-timeline-toggle]");
      if (collapse && shell.classList.contains("is-collapsed")) {
        shell.inert = true;
        setHandleHidden(true);
        collapse.setAttribute("aria-expanded", "false");
        collapse.setAttribute("aria-label", tr("detail.timeline_show", "Показать дорожки"));
      } else {
        setHandleHidden(contentHeight() <= minimumHeight + 1);
      }
      collapse?.addEventListener("click", () => {
        const collapsed = shell.classList.toggle("is-collapsed");
        shell.inert = collapsed;
        setHandleHidden(collapsed || contentHeight() <= minimumHeight + 1);
        collapse.setAttribute("aria-expanded", String(!collapsed));
        collapse.setAttribute(
          "aria-label",
          collapsed ? tr("detail.timeline_show", "Показать дорожки") : tr("detail.timeline_hide", "Скрыть дорожки"),
        );
      });
    });
  };

  const mergePlaybackIntervals = (intervals) => {
    const ordered = intervals.filter(([start, end]) => Number.isFinite(start) && Number.isFinite(end) && end > Math.max(0, start))
      .map(([start, end]) => [Math.max(0, start), end]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const merged = [];
    for (const interval of ordered) {
      const previous = merged[merged.length - 1];
      if (previous && interval[0] <= previous[1]) previous[1] = Math.max(previous[1], interval[1]);
      else merged.push(interval);
    }
    return merged;
  };

  const initPlayback = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    document.querySelectorAll("[data-playback-shell]").forEach((shell) => {
      window.GRAFPlaybackComments?.init(shell);
      if (shell.dataset.playbackReady === "true") {
        if (shell.dataset.playbackContextChanged === "true") {
          delete shell.dataset.playbackContextChanged;
          shell.dispatchEvent(new Event("graf:playback-context-updated"));
        }
        return;
      }
      shell.dataset.playbackReady = "true";
      const player = shell.querySelector("[data-playback-player]");
      if (!player) return;
      player.controls = false;
      const sourceBlocked = () => shell.closest('[data-source-changed="true"]');
      const toggle = shell.querySelector("[data-playback-toggle]");
      const current = shell.querySelector("[data-playback-current]");
      const duration = shell.querySelector("[data-playback-duration]");
      const progress = shell.querySelector("[data-playback-progress]");
      const speedToggle = shell.querySelector("[data-playback-speed-toggle]");
      const playbackError = shell.querySelector("[data-playback-error]");
      const lanes = () => Array.from(shell.querySelectorAll("[data-speaker-lane]"));
      const avatars = () => Array.from(shell.querySelectorAll("[data-playback-avatar]"));
      const transcriptTurns = () => Array.from(document.querySelectorAll("[data-transcript-turn]"));
      const selectedSpeakers = new Set();
      let allowedIntervals = [];
      let highlightTimer;
      let selectionTimer;
      const live = shell.querySelector("[data-playback-listen-status]");
      const setToggleState = (playing) => {
        const playIcon = toggle?.querySelector("[data-playback-play-icon]");
        const pauseIcon = toggle?.querySelector("[data-playback-pause-icon]");
        if (playIcon) playIcon.hidden = playing;
        if (pauseIcon) pauseIcon.hidden = !playing;
        toggle?.setAttribute("aria-label", playing ? tr("detail.playback_pause", "Приостановить") : tr("detail.playback_play", "Воспроизвести"));
      };
      const playbackDuration = () => Number.isFinite(player.duration) && player.duration > 0
        ? player.duration : Number.parseFloat(progress?.max || "0") || 0;
      const currentTranscriptTurn = (seconds) => {
        const turns = transcriptTurns();
        const active = turns.filter((turn) => Number(turn.dataset.startSeconds) <= seconds && seconds < Number(turn.dataset.endSeconds));
        const selectedIds = (shell.dataset.playbackSourceSegments || "").split(/\s+/).filter(Boolean);
        return active.find((turn) => selectedIds.some((id) => (turn.dataset.sourceSegments || "").split(/\s+/).includes(id))) || active.at(-1)
          || turns.filter((turn) => Number(turn.dataset.startSeconds) <= seconds).at(-1) || null;
      };
      const followTranscript = (seconds, sourceIds = "") => {
        const ids = sourceIds.split(/\s+/).filter(Boolean);
        const turn = transcriptTurns().find((turn) => ids.some((id) => (turn.dataset.sourceSegments || "").split(/\s+/).includes(id)))
          || currentTranscriptTurn(seconds);
        const publicReader = shell.closest('[data-public-sharing]');
        if (publicReader) publicReader.dispatchEvent(new CustomEvent('graf:public-recording', { detail: { seconds } }));
        if (!turn) return;
        if (!publicReader) activateDetailTab("recording");
        scrollTranscriptTurnIntoView(turn, window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");
        transcriptTurns().forEach((item) => item.classList.remove("is-source-highlight"));
        turn.classList.add("is-source-highlight");
        window.clearTimeout(highlightTimer);
        highlightTimer = window.setTimeout(() => turn.classList.remove("is-source-highlight"), 2000);
      };
      const syncTime = () => {
        if (current) current.textContent = formatTime(player.currentTime);
        if (progress) { progress.value = String(player.currentTime || 0); progress.setAttribute("aria-valuetext", formatTime(player.currentTime)); }
        if (duration) duration.textContent = formatTime(playbackDuration());
        const max = playbackDuration();
        shell.style.setProperty("--playback-position", `${max > 0 ? Math.max(0, Math.min(100, player.currentTime / max * 100)) : 0}%`);
        const activeKeys = new Set();
        lanes().forEach((lane) => {
          const active = Array.from(lane.querySelectorAll("[data-lane-segment]")).some((segment) => Number(segment.dataset.startSeconds) <= player.currentTime && player.currentTime < Number(segment.dataset.endSeconds));
          lane.classList.toggle("is-active", active);
          if (active) { lane.setAttribute("aria-current", "true"); activeKeys.add(lane.dataset.speakerKey); }
          else lane.removeAttribute("aria-current");
        });
        avatars().forEach((avatar) => avatar.classList.toggle("is-active", activeKeys.has(avatar.dataset.playbackAvatar)));
        const activeTurn = currentTranscriptTurn(player.currentTime);
        transcriptTurns().forEach((turn) => turn.classList.toggle("is-current", turn === activeTurn));
      };
      const enforceSelection = () => {
        if (!selectedSpeakers.size) return true;
        const interval = allowedIntervals.find(([, end]) => player.currentTime < end);
        if (!interval) {
          player.pause();
          if (live) live.textContent = tr("detail.playback_selected_ended", "Речь выбранных спикеров закончилась.");
          return false;
        }
        if (player.currentTime < interval[0]) player.currentTime = interval[0];
        return true;
      };
      const scheduleSelectionBoundary = () => {
        window.clearTimeout(selectionTimer);
        if (player.paused || !selectedSpeakers.size) return;
        if (!enforceSelection()) return;
        const interval = allowedIntervals.find(([, end]) => player.currentTime < end);
        if (!interval) return;
        selectionTimer = window.setTimeout(() => {
          if (!shell.isConnected) return;
          enforceSelection(); syncTime(); scheduleSelectionBoundary();
        }, Math.max(10, (interval[1] - player.currentTime) / player.playbackRate * 1000));
      };
      const play = () => {
        if (sourceBlocked()) return;
        if (playbackError) playbackError.hidden = true;
        if (!enforceSelection()) return;
        try { void player.play().catch(() => reportPlaybackFailure(player)); }
        catch (_error) { reportPlaybackFailure(player); }
      };
      const seekTo = (seconds, { follow = true, autoplay = false, sourceIds = "" } = {}) => {
        if (!Number.isFinite(seconds) || sourceBlocked()) return;
        cancelSharedLinkSeek();
        try { player.currentTime = Math.max(0, Math.min(playbackDuration() || Infinity, seconds)); }
        catch (_error) { reportPlaybackFailure(player); return; }
        shell.dataset.playbackSourceSegments = sourceIds;
        syncTime();
        if (follow) followTranscript(player.currentTime, sourceIds);
        if (autoplay) play();
      };
      const navigateSpeech = (direction, speakerKey = null, autoplay = false) => {
        const turns = transcriptTurns().filter((turn) => !speakerKey || turn.dataset.speakerKey === speakerKey)
          .sort((a, b) => Number(a.dataset.startSeconds) - Number(b.dataset.startSeconds));
        const target = direction > 0
          ? turns.find((turn) => Number(turn.dataset.startSeconds) > player.currentTime)
          : turns.filter((turn) => Number(turn.dataset.startSeconds) < player.currentTime).at(-1);
        if (target) seekTo(Number(target.dataset.startSeconds), { autoplay, sourceIds: target.dataset.sourceSegments });
        else if (live) live.textContent = direction > 0
          ? tr("detail.playback_no_next", "Следующей реплики нет.")
          : tr("detail.playback_no_prev", "Предыдущей реплики нет.");
      };
      const syncSelection = () => {
        allowedIntervals = mergePlaybackIntervals(lanes().filter((lane) => selectedSpeakers.has(lane.dataset.speakerKey))
          .flatMap((lane) => Array.from(lane.querySelectorAll("[data-lane-segment]"), (segment) => [Number(segment.dataset.startSeconds), Number(segment.dataset.endSeconds)])));
        shell.querySelectorAll("[data-speaker-lane], .playback-speaker-interval").forEach((lane) => lane.classList.toggle("is-unselected", selectedSpeakers.size > 0 && !selectedSpeakers.has(lane.dataset.speakerKey)));
        const all = shell.querySelector("[data-listen-all]");
        if (all) all.checked = !selectedSpeakers.size;
        shell.querySelectorAll("[data-listen-speaker]").forEach((input) => { input.checked = selectedSpeakers.has(input.dataset.listenSpeaker); });
        const count = shell.querySelector("[data-listen-count]");
        if (count) { count.hidden = !selectedSpeakers.size; count.textContent = String(selectedSpeakers.size); }
        if (live) live.textContent = selectedSpeakers.size
          ? tr("detail.playback_selected_speakers", "Выбрано спикеров: {count}. Остальные пропускаются.", { count: selectedSpeakers.size })
          : tr("detail.playback_all_speakers", "Прослушиваются все спикеры.");
      };
      const menus = [
        [speedToggle, shell.querySelector("[data-playback-speed-menu]")],
        [shell.querySelector("[data-playback-listen-toggle]"), shell.querySelector("[data-playback-listen-menu]")],
      ].filter(([button, menu]) => button && menu);
      const closeMenus = (restore = false) => menus.forEach(([button, menu]) => {
        if (menu.hidden) return;
        menu.hidden = true; button.setAttribute("aria-expanded", "false");
        if (restore) button.focus({ preventScroll: true });
      });
      menus.forEach(([button, menu]) => {
        button.addEventListener("click", () => {
          const opening = menu.hidden;
          closeMenus(); menu.hidden = !opening; button.setAttribute("aria-expanded", String(opening));
          if (opening) menu.querySelector('[aria-checked="true"], input:checked, button, input')?.focus();
        });
        menu.addEventListener("keydown", (event) => {
          if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
          const items = Array.from(menu.querySelectorAll("button,input"));
          const index = items.indexOf(document.activeElement);
          const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : (index + (["ArrowLeft", "ArrowUp"].includes(event.key) ? -1 : 1) + items.length) % items.length;
          event.preventDefault(); items[next]?.focus();
        });
      });
      shell.querySelectorAll("[data-playback-speed-option]").forEach((button) => button.addEventListener("click", () => {
        player.playbackRate = Number(button.dataset.playbackSpeedOption);
        closeMenus(true);
      }));
      player.addEventListener("ratechange", () => {
        scheduleSelectionBoundary();
        if (speedToggle) speedToggle.textContent = `${player.playbackRate}×`;
        shell.querySelectorAll("[data-playback-speed-option]").forEach((button) => button.setAttribute("aria-checked", String(Number(button.dataset.playbackSpeedOption) === player.playbackRate)));
      });
      shell.addEventListener("change", (event) => {
        const input = event.target;
        if (input.matches("[data-listen-all]")) selectedSpeakers.clear();
        else if (input.matches("[data-listen-speaker]")) {
          if (input.checked) selectedSpeakers.add(input.dataset.listenSpeaker); else selectedSpeakers.delete(input.dataset.listenSpeaker);
        } else return;
        syncSelection(); play();
      });
      const togglePlayback = () => { if (player.paused) play(); else player.pause(); };
      toggle?.addEventListener("click", togglePlayback);
      shell.querySelectorAll("[data-playback-skip]").forEach((button) => button.addEventListener("click", () => seekTo(player.currentTime + Number(button.dataset.playbackSkip))));
      shell.querySelector("[data-playback-next]")?.addEventListener("click", () => navigateSpeech(1));
      progress?.addEventListener("input", () => seekTo(Number(progress.value)));
      const intervalDialog = shell.querySelector("[data-timeline-interval-dialog]");
      const intervalTime = (seconds) => {
        const milliseconds = Math.round(Number(seconds) * 1000);
        const fraction = milliseconds % 1000;
        const sep = globalThis.window?.GRAF_I18N?.isEnglish?.() ? "." : ",";
        return formatTime(Math.floor(milliseconds / 1000)) + (fraction ? `${sep}${String(fraction).padStart(3, "0")}` : "");
      };
      const seekInterval = (segment) => seekTo(Number(segment.dataset.startSeconds), { sourceIds: segment.dataset.sourceSegments });
      shell.addEventListener("click", (event) => {
        const opener = event.target.closest("[data-timeline-intervals]");
        if (opener && intervalDialog && !sourceBlocked()) {
          const lane = opener.closest("[data-speaker-lane]");
          const segments = Array.from(lane.querySelectorAll("[data-lane-segment]"))
            .sort((a, b) => Number(a.dataset.startSeconds) - Number(b.dataset.startSeconds));
          intervalDialog.dataset.speakerKey = lane.dataset.speakerKey;
          intervalDialog.setAttribute("aria-label", opener.getAttribute("aria-label"));
          intervalDialog.querySelector("[data-timeline-interval-list]").replaceChildren(...segments.map(segment => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "button quiet";
            button.dataset.timelineIntervalChoice = "";
            button.textContent = `${intervalTime(segment.dataset.startSeconds)} – ${intervalTime(segment.dataset.endSeconds)}`;
            button.addEventListener("click", () => { intervalDialog.close(); seekInterval(segment); });
            return button;
          }));
          opener.focus({ preventScroll: true });
          intervalDialog.showModal();
          return;
        }
        const avatar = event.target.closest("[data-playback-avatar]");
        if (avatar) { selectedSpeakers.clear(); syncSelection(); navigateSpeech(1, avatar.dataset.playbackAvatar, true); return; }
        const track = event.target.closest("[data-timeline-track]");
        if (!track) return;
        if (!event.detail) return;
        const segment = Array.from(track.querySelectorAll("[data-lane-segment]")).findLast(node => {
          const { left, right } = node.getBoundingClientRect();
          return event.clientX >= left && event.clientX < right;
        });
        if (segment) { seekInterval(segment); return; }
        const rect = track.getBoundingClientRect();
        if (rect.width) seekTo(playbackDuration() * Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)));
      });
      const shortcutsDialog = shell.querySelector("[data-playback-shortcuts-dialog]");
      if (shortcutsDialog) closeOnBackdropClick(shortcutsDialog, () => shortcutsDialog.close());
      shell.querySelector("[data-playback-shortcuts-open]")?.addEventListener("click", () => {
        if (shortcutsDialog && typeof shortcutsDialog.showModal === "function" && !shortcutsDialog.open) shortcutsDialog.showModal();
      });
      shell.addEventListener("keydown", (event) => {
        if (!event.target.matches("[data-timeline-track]") || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault(); event.stopPropagation();
        seekTo(event.key === "Home" ? 0 : event.key === "End" ? playbackDuration() : player.currentTime + (event.key === "ArrowLeft" ? -15 : 15));
      });
      shell.addEventListener("pointermove", (event) => {
        const track = event.target.closest("[data-timeline-track]");
        if (!track) return;
        const rect = track.getBoundingClientRect();
        shell.style.setProperty("--playback-hover-position", `${Math.max(0, Math.min(100, (event.clientX - rect.left) / rect.width * 100))}%`);
        shell.classList.add("is-timeline-hover");
      });
      shell.addEventListener("pointerout", (event) => {
        if (event.target.closest("[data-timeline-track]") && !event.relatedTarget?.closest?.("[data-timeline-track]")) shell.classList.remove("is-timeline-hover");
      });
      const carousel = shell.querySelector("[data-playback-avatars]");
      const syncCarousel = () => shell.querySelectorAll("[data-avatar-scroll]").forEach((button) => {
        button.disabled = !carousel || (Number(button.dataset.avatarScroll) < 0 ? carousel.scrollLeft <= 1 : carousel.scrollLeft + carousel.clientWidth >= carousel.scrollWidth - 1);
      });
      shell.querySelectorAll("[data-avatar-scroll]").forEach((button) => button.addEventListener("click", () => {
        carousel?.scrollBy({ left: Number(button.dataset.avatarScroll) * Math.max(32, carousel.clientWidth), behavior: "auto" });
      }));
      carousel?.addEventListener("scroll", syncCarousel, { passive: true });
      if (carousel && typeof ResizeObserver !== "undefined") {
        const observer = new ResizeObserver(() => { if (!shell.isConnected) observer.disconnect(); else syncCarousel(); });
        observer.observe(carousel);
      }
      syncCarousel();
      shell.addEventListener("graf:playback-context-updated", () => {
        const keys = new Set(lanes().map(lane => lane.dataset.speakerKey));
        selectedSpeakers.forEach(key => { if (!keys.has(key)) selectedSpeakers.delete(key); });
        syncSelection(); syncTime(); syncCarousel(); scheduleSelectionBoundary();
      });
      player.addEventListener("loadedmetadata", () => { if (progress && Number.isFinite(player.duration)) progress.max = String(player.duration); syncTime(); });
      player.addEventListener("timeupdate", () => { if (!player.paused) enforceSelection(); syncTime(); scheduleSelectionBoundary(); });
      player.addEventListener("seeked", scheduleSelectionBoundary);
      player.addEventListener("play", () => { if (enforceSelection()) setToggleState(true); scheduleSelectionBoundary(); });
      player.addEventListener("pause", () => { window.clearTimeout(selectionTimer); setToggleState(false); });
      player.addEventListener("ended", () => { player.pause(); seekTo(0, { follow: false }); setToggleState(false); });
      player.addEventListener("error", () => reportPlaybackFailure(player));
      const keyboard = (event) => {
        if (!shell.isConnected) { document.removeEventListener("keydown", keyboard); document.removeEventListener("click", outside); return; }
        if (event.defaultPrevented) return;
        if (event.key === "Escape" && menus.some(([, menu]) => !menu.hidden)) { event.preventDefault(); closeMenus(true); return; }
        if (event.altKey || event.ctrlKey || event.metaKey || event.target.closest?.('input,textarea,select,[contenteditable="true"],[role="menu"],[role="dialog"],dialog,[data-playback-listen-menu]') || document.querySelector('dialog[open], [role="dialog"][aria-modal="true"]') || menus.some(([, menu]) => !menu.hidden)) return;
        if (event.key === " " && event.target.closest?.("button,a[href],[role=button]")) return;
        if (![" ", "ArrowLeft", "ArrowRight"].includes(event.key)) return;
        event.preventDefault();
        if (event.key === " ") { if (!event.repeat) togglePlayback(); }
        else if (event.shiftKey) navigateSpeech(event.key === "ArrowLeft" ? -1 : 1);
        else seekTo(player.currentTime + (event.key === "ArrowLeft" ? -15 : 15));
      };
      const outside = (event) => {
        if (!shell.isConnected) { document.removeEventListener("keydown", keyboard); document.removeEventListener("click", outside); return; }
        if (!event.target.closest?.(".playback-menu-anchor")) closeMenus();
      };
      document.addEventListener("keydown", keyboard);
      document.addEventListener("click", outside);
      syncTime();
    });
  };

  const initCalendarSettings = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    document.querySelectorAll("[data-calendar-local-datetime], [data-calendar-local-time]").forEach((element) => {
      element.textContent = window.GRAFTime.format(element.getAttribute("datetime"));
    });
    const mutationCopy = {
      connect: tr("calendar.checking_access", "Проверяем доступ…"),
      selection: tr("calendar.saving_selection", "Сохраняем выбор…"),
      sync: tr("calendar.syncing", "Синхронизируем календарь…"),
      disconnect: tr("calendar.disconnecting", "Отключаем календарь…"),
    };
    const initCalendarMutation = (form) => {
      if (!(form instanceof HTMLFormElement) || form.dataset.calendarMutationReady === "true") return;
      form.dataset.calendarMutationReady = "true";
      const kind = form.dataset.calendarMutation || "mutation";
      const submit = form.querySelector("[data-calendar-mutation-submit], button[type='submit']");
      const status = form.querySelector("[data-calendar-mutation-status]");
      const selectionLimit = Number.parseInt(form.dataset.calendarSelectionLimit || "", 10);
      const selectedCalendarCount = () => form.querySelectorAll(
        "input[name='selected_provider_calendar_ids']:checked"
      ).length;
      const showSelectionLimit = () => {
        if (!status) return;
        status.dataset.preserveMessage = "true";
        status.textContent = tr("calendar.selection_limit", "Можно выбрать до {limit} календарей.", { limit: selectionLimit });
        status.hidden = false;
      };
      form.addEventListener("submit", async (event) => {
        if (form.hasAttribute("data-settings-autosave")) return;
        if (Number.isFinite(selectionLimit) && selectedCalendarCount() > selectionLimit) {
          event.preventDefault();
          showSelectionLimit();
          status?.focus?.({ preventScroll: true });
          return;
        }
        if (kind === "sync") event.preventDefault();
        form.dataset.state = "submitting";
        form.setAttribute("aria-busy", "true");
        if (submit) {
          submit.disabled = true;
          submit.dataset.originalLabel = submit.textContent || "";
          submit.textContent = mutationCopy[kind] || tr("calendar.submitting", "Выполняем…");
        }
        if (status) {
          status.textContent = mutationCopy[kind] || tr("calendar.submitting", "Выполняем…");
          status.hidden = false;
        }
        if (kind === "sync") {
          const controller = new AbortController();
          const timeout = window.setTimeout(() => controller.abort(), 10000);
          try {
            const formData = new FormData(form);
            const csrfToken = String(
              formData.get("csrf_token")
              || document.querySelector("meta[name='csrf-token']")?.getAttribute("content")
              || ""
            );
            const headers = { "Accept": "text/html" };
            if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
            const response = await fetch(form.action, {
              method: "POST",
              body: new URLSearchParams(formData),
              credentials: "same-origin",
              signal: controller.signal,
              headers,
            });
            if (!response.ok || (response.redirected && !new URL(response.url).pathname.endsWith("/settings/integrations/calendar"))) throw new Error("calendar_sync_failed");
            const result = new DOMParser().parseFromString(await response.text(), "text/html");
            if (status) status.textContent = result.querySelector(".calendar-notice")?.textContent?.trim()
              || tr("calendar.sync_requested", "Синхронизация запрошена. Состояние обновится автоматически.");
            form.dataset.syncPending = "true";
          } catch (_) {
            if (status) status.textContent = tr("calendar.sync_failed", "Не удалось запросить синхронизацию. Повторите попытку.");
          } finally {
            window.clearTimeout(timeout);
            form.dataset.state = "idle";
            form.removeAttribute("aria-busy");
            if (submit) {
              submit.disabled = false;
              submit.textContent = submit.dataset.originalLabel || tr("calendar.sync_button", "Синхронизировать");
            }
            void refreshCalendarDisplay();
          }
        }
      });
      form.addEventListener("invalid", () => {
        if (!status) return;
        status.textContent = tr("calendar.check_required", "Проверьте обязательные поля.");
        status.hidden = false;
      }, true);
      form.addEventListener("input", () => {
        if (!status || form.hasAttribute("data-settings-autosave") || form.dataset.state === "submitting") return;
        delete status.dataset.preserveMessage;
        status.textContent = "";
        status.hidden = true;
      });
      if (Number.isFinite(selectionLimit)) {
        form.addEventListener("change", (event) => {
          const target = event.target;
          if (!(target instanceof HTMLInputElement)
            || target.name !== "selected_provider_calendar_ids"
            || !target.checked
            || selectedCalendarCount() <= selectionLimit) return;
          target.checked = false;
          showSelectionLimit();
        });
        form.addEventListener("keyup", (event) => {
          const target = event.target;
          if (!(target instanceof HTMLInputElement)
            || target.name !== "selected_provider_calendar_ids"
            || (event.key !== " " && event.key !== "Spacebar")
            || target.checked
            || selectedCalendarCount() !== selectionLimit) return;
          showSelectionLimit();
        });
      }
    };
    document.querySelectorAll("[data-calendar-mutation]").forEach(initCalendarMutation);
    const resultRegion = document.querySelector("[data-calendar-has-result='true'] .calendar-notice");
    if (resultRegion && window.location.search && !resultRegion.dataset.focused) {
      resultRegion.dataset.focused = "true";
      window.setTimeout(() => resultRegion.focus({ preventScroll: true }), 0);
    }
    const dialogOpeners = new WeakMap();
    const restoreDialogFocus = (dialog) => {
      const opener = dialogOpeners.get(dialog);
      dialogOpeners.delete(dialog);
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
    const openCalendarDialog = (dialog, opener) => {
      if (!dialog) return;
      if (opener) dialogOpeners.set(dialog, opener);
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      const firstField = dialog.querySelector("input:not([type='hidden']), button[type='submit'], button:not([data-calendar-provider-close])");
      firstField?.focus({ preventScroll: true });
    };
    const closeCalendarDialog = (dialog) => {
      if (!dialog) return;
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      dialog.querySelector("form")?.reset();
      restoreDialogFocus(dialog);
    };
    document.querySelectorAll("[data-calendar-provider-open]").forEach((button) => {
      if (button.dataset.calendarProviderOpenReady === "true") return;
      button.dataset.calendarProviderOpenReady = "true";
      button.addEventListener("click", () => {
        const dialogId = button.dataset.calendarProviderOpen || "";
        openCalendarDialog(document.getElementById(dialogId), button);
      });
    });
    document.querySelectorAll("[data-calendar-provider-close]").forEach((button) => {
      if (button.dataset.calendarProviderCloseReady === "true") return;
      button.dataset.calendarProviderCloseReady = "true";
      button.addEventListener("click", () => {
        closeCalendarDialog(button.closest("[data-calendar-provider-dialog]"));
      });
    });
    document.querySelectorAll("[data-calendar-provider-dialog]").forEach((dialog) => {
      if (dialog.dataset.calendarProviderDialogReady === "true") return;
      dialog.dataset.calendarProviderDialogReady = "true";
      dialog.addEventListener("close", () => {
        dialog.querySelector("form")?.reset();
        restoreDialogFocus(dialog);
      });
      dialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        closeCalendarDialog(dialog);
      });
      dialog.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        closeCalendarDialog(dialog);
      });
      closeOnBackdropClick(dialog, () => closeCalendarDialog(dialog));
    });
    document.querySelectorAll("[data-calendar-disconnect-cancel]").forEach((button) => {
      if (button.dataset.calendarCancelReady === "true") return;
      button.dataset.calendarCancelReady = "true";
      button.addEventListener("click", () => {
        const details = button.closest("details");
        if (details) details.open = false;
      });
    });
  };

  let calendarRefreshInFlight = false;
  let calendarRefreshListenersReady = false;
  let lastCalendarRefreshAt = 0;

  // Only server-rendered display regions are replaced. Forms and dialogs retain
  // their DOM identity, entered values and focus while a provider is syncing.
  const refreshCalendarDisplay = async () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (calendarRefreshInFlight || document.hidden || !navigator.onLine) return;
    if (!document.querySelector("[data-calendar-live]")) return;
    calendarRefreshInFlight = true;
    const pageURL = window.location.href;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    let domChanged = false;
    try {
      const response = await fetch(pageURL, {
        credentials: "same-origin", cache: "no-store", signal: controller.signal,
        headers: { "Accept": "text/html" },
      });
      if (window.location.href !== pageURL) return;
      if (!response.ok || response.redirected) throw new Error("calendar_refresh_failed");
      const next = new DOMParser().parseFromString(await response.text(), "text/html");
      document.querySelectorAll("[data-calendar-live]").forEach((region) => {
        const replacement = [...next.querySelectorAll("[data-calendar-live]")]
          .find((item) => item.dataset.calendarLive === region.dataset.calendarLive);
        if (!replacement) return;
        const showTitleNext = replacement.dataset.calendarShowTitle || '';
        const showTimeNext = replacement.dataset.calendarShowTime || '';
        const refreshAtNext = replacement.dataset.calendarUpcomingRefreshAt || '';
        const unchanged = (region.dataset.calendarShowTitle || '') === showTitleNext
          && (region.dataset.calendarShowTime || '') === showTimeNext
          && (region.dataset.calendarUpcomingRefreshAt || '') === refreshAtNext
          && region.innerHTML === replacement.innerHTML;
        if (unchanged) return;
        domChanged = true;
        const active = document.activeElement;
        const samePrivacy = region.dataset.calendarShowTitle === replacement.dataset.calendarShowTitle
          && region.dataset.calendarShowTime === replacement.dataset.calendarShowTime;
        const preservedSeries = samePrivacy ? [...region.querySelectorAll('[data-calendar-series]')]
          .filter(panel => panel.open || panel.contains(active)) : [];
        const seriesFocus = preservedSeries.some(panel => panel.contains(active)) ? active : null;
        const focusedLink = region.contains(active) && active instanceof HTMLAnchorElement
          ? active.getAttribute("href") : null;
        // Preserve the details element itself (and its open state).
        if (active === region.querySelector(":scope > summary")) {
          active.innerHTML = replacement.querySelector(":scope > summary")?.innerHTML || active.innerHTML;
          [...region.children].filter((child) => child.tagName !== "SUMMARY").forEach((child) => child.remove());
          [...replacement.children].filter((child) => child.tagName !== "SUMMARY").forEach((child) => region.append(child.cloneNode(true)));
        } else {
          region.innerHTML = replacement.innerHTML;
        }
        preservedSeries.forEach(panel => {
          const nextPanel = [...region.querySelectorAll('[data-calendar-series]')]
            .find(item => item.dataset.calendarSeries === panel.dataset.calendarSeries);
          if (nextPanel) {
            nextPanel.replaceWith(panel);
            if (seriesFocus && panel.contains(seriesFocus)) seriesFocus.focus({preventScroll:true});
            panel.dispatchEvent(new CustomEvent('graf:calendar-series-refresh',{bubbles:true}));
          }
        });
        region.dataset.calendarShowTitle = showTitleNext;
        region.dataset.calendarShowTime = showTimeNext;
        if (refreshAtNext) region.dataset.calendarUpcomingRefreshAt = refreshAtNext;
        else delete region.dataset.calendarUpcomingRefreshAt;
        if (focusedLink && !seriesFocus?.isConnected) {
          const link = [...region.querySelectorAll("a[href]")]
            .find((item) => item.getAttribute("href") === focusedLink);
          (link || region.querySelector("summary"))?.focus({ preventScroll: true });
        }
      });
      document.querySelectorAll("[data-calendar-source]").forEach((source) => {
        const replacement = [...next.querySelectorAll("[data-calendar-source]")]
          .find((item) => item.dataset.calendarSource === source.dataset.calendarSource);
        if (!replacement) return;
        if (source.dataset.state !== replacement.dataset.state) {
          source.dataset.state = replacement.dataset.state;
          domChanged = true;
        }
        const sync = source.querySelector("[data-calendar-mutation='sync'] button[type='submit']");
        const nextSync = replacement.querySelector("[data-calendar-mutation='sync'] button[type='submit']");
        if (sync && nextSync && sync.form?.dataset.state !== "submitting") {
          if (sync.disabled !== nextSync.disabled || sync.textContent !== nextSync.textContent) domChanged = true;
          sync.disabled = nextSync.disabled;
          sync.setAttribute("aria-disabled", String(nextSync.disabled));
          sync.textContent = nextSync.textContent;
          if (sync.form?.dataset.syncPending === "true" && !["queued", "syncing"].includes(replacement.dataset.syncState)) {
            const status = sync.form.querySelector("[data-calendar-mutation-status]");
            if (status) status.textContent = replacement.dataset.syncState === "synced"
              ? tr("calendar.updated", "Календарь обновлен.")
              : replacement.querySelector(".calendar-source-card__states")?.textContent?.trim() || tr("calendar.check_connection", "Проверьте состояние подключения.");
            delete sync.form.dataset.syncPending;
            domChanged = true;
          }
        }
        const form = source.querySelector(".calendar-selection-form");
        const nextForm = replacement.querySelector(".calendar-selection-form");
        if ((!form || (form.dataset.state === "pristine" && !form.contains(document.activeElement))) && Boolean(form) !== Boolean(nextForm)) {
          const pickerRegion = source.querySelector("[data-calendar-picker-region]");
          const nextPickerRegion = replacement.querySelector("[data-calendar-picker-region]");
          if (pickerRegion && nextPickerRegion && pickerRegion.innerHTML !== nextPickerRegion.innerHTML) {
            pickerRegion.innerHTML = nextPickerRegion.innerHTML;
            domChanged = true;
          }
        }
        if (form && nextForm && form.dataset.state === "pristine" && !form.contains(document.activeElement)) {
          const picker = form.querySelector(".calendar-picker");
          const nextPicker = nextForm.querySelector(".calendar-picker");
          if (picker && nextPicker && picker.innerHTML !== nextPicker.innerHTML) {
            picker.innerHTML = nextPicker.innerHTML;
            // Reset baseline after a provider catalog update, without replacing the form.
            form.dispatchEvent(new CustomEvent("calendar:baseline"));
            domChanged = true;
          }
        }
      });
      lastCalendarRefreshAt = Date.now();
      if (domChanged) {
        initCalendarSettings();
        initSettingsFormState();
      }
      document.querySelectorAll("[data-calendar-refresh-status]").forEach((status) => { status.hidden = true; });
    } catch (_) {
      document.querySelectorAll("[data-calendar-refresh-status]").forEach((status) => {
        status.textContent = tr("calendar.refresh_failed", "Не удалось обновить календарь. Проверьте соединение или вход в GRAF. Повторим автоматически.");
        status.hidden = false;
      });
    } finally {
      window.clearTimeout(timeout);
      calendarRefreshInFlight = false;
    }
  };

  const initCalendarUpcomingRefresh = () => {
    if (calendarUpcomingRefreshTimer !== null) window.clearTimeout(calendarUpcomingRefreshTimer);
    calendarUpcomingRefreshTimer = null;
    if (!document.querySelector("[data-calendar-live]")) return;
    if (!calendarRefreshListenersReady) {
      calendarRefreshListenersReady = true;
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && Date.now() - lastCalendarRefreshAt >= 5000) void refreshCalendarDisplay();
      });
      window.addEventListener("online", () => { void refreshCalendarDisplay(); });
    }
    calendarUpcomingRefreshTimer = window.setTimeout(async () => {
      calendarUpcomingRefreshTimer = null;
      await refreshCalendarDisplay();
      initCalendarUpcomingRefresh();
    }, 30000);
  };

  let settingsComboID = 0;
  const settingsCombos = new WeakMap();
  const normalizeSettingSearch = value => value.toLowerCase().normalize('NFKC').replace(/[−–]/g, '-').replace(/\s+/g, ' ').trim();
  const createSettingsCombobox = (source, getOptions, onChoose, filterInput = false) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (settingsCombos.has(source)) return settingsCombos.get(source);
    const wrapper = document.createElement('span');
    wrapper.className = 'settings-combobox';
    wrapper.classList.toggle('settings-combobox--filter', filterInput);
    source.before(wrapper);
    const input = filterInput ? source : document.createElement('input');
    if (!filterInput) {
      source.hidden = true;
      source.tabIndex = -1;
      const labels = Array.from(source.labels || []);
      input.id = `settings-combo-${++settingsComboID}`;
      input.setAttribute('aria-label', source.getAttribute('aria-label') || labels.map(label => {
        const copy = label.cloneNode(true);
        copy.querySelectorAll('select, input, .settings-combobox').forEach(control => control.remove());
        return copy.textContent.trim();
      }).join(' ') || tr('settings.choose_option', 'Выберите вариант'));
      for (const attr of ['aria-labelledby', 'aria-describedby']) {
        if (source.hasAttribute(attr)) input.setAttribute(attr, source.getAttribute(attr));
      }
      labels.filter(label => label.htmlFor === source.id && source.id).forEach(label => { label.htmlFor = input.id; });
      input.type = 'text';
      input.autocomplete = 'off';
      wrapper.append(input, source);
    } else {
      input.id ||= `settings-combo-${++settingsComboID}`;
      wrapper.append(input);
    }
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-expanded', 'false');
    const toggle = document.createElement('button');
    toggle.type = 'button'; toggle.tabIndex = -1;
    toggle.className = 'settings-combobox__toggle';
    toggle.setAttribute('aria-label', tr('settings.show_options', 'Показать варианты'));
    const toggleIcon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    toggleIcon.setAttribute('class', 'ui-icon');
    toggleIcon.setAttribute('viewBox', '0 0 24 24');
    toggleIcon.setAttribute('fill', 'none');
    toggleIcon.setAttribute('stroke', 'currentColor');
    toggleIcon.setAttribute('stroke-width', '2');
    toggleIcon.setAttribute('stroke-linecap', 'round');
    toggleIcon.setAttribute('stroke-linejoin', 'round');
    toggleIcon.setAttribute('aria-hidden', 'true');
    if (filterInput) {
      const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      circle.setAttribute('cx', '11');
      circle.setAttribute('cy', '11');
      circle.setAttribute('r', '7');
      const handle = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      handle.setAttribute('d', 'm20 20-3.5-3.5');
      toggleIcon.append(circle, handle);
    } else {
      const togglePath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      togglePath.setAttribute('d', 'm6 9 6 6 6-6');
      toggleIcon.appendChild(togglePath);
    }
    toggle.appendChild(toggleIcon);
    const popup = document.createElement('span');
    popup.className = 'settings-combobox__popup'; popup.hidden = true;
    if (typeof popup.showPopover === 'function') popup.popover = 'manual';
    const list = document.createElement('span');
    list.id = `${input.id}-options`; list.setAttribute('role', 'listbox');
    input.setAttribute('aria-controls', list.id);
    const status = document.createElement('span');
    status.className = 'settings-combobox__status'; status.dataset.comboboxStatus = '';
    status.setAttribute('role', 'status');
    popup.append(list, status); wrapper.append(toggle, popup);
    let query = '', matches = [], active = -1, restoringFocus = false, composing = false;
    const selectedLabel = () => source.selectedOptions?.[0]?.textContent || '';
    const close = () => {
      if (popup.popover) popup.hidePopover();
      popup.hidden = true; input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant'); active = -1;
      if (!filterInput) input.value = selectedLabel();
    };
    const highlight = () => {
      Array.from(list.children).forEach((item, index) => item.classList.toggle('is-active', index === active));
      const item = list.children[active];
      if (item) { input.setAttribute('aria-activedescendant', item.id); item.scrollIntoView({block: 'nearest'}); }
      else input.removeAttribute('aria-activedescendant');
    };
    const choose = index => {
      const option = matches[index];
      if (!option || option.disabled || input.disabled) return;
      onChoose(option.value);
      close();
    };
    const draw = () => {
      matches = getOptions().filter(option => normalizeSettingSearch(filterInput ? option.label : `${option.label} ${option.value}`).includes(query));
      active = -1; list.replaceChildren(); input.removeAttribute('aria-activedescendant');
      matches.forEach((option, index) => {
        const item = document.createElement('span');
        item.id = `${list.id}-${index}`; item.setAttribute('role', 'option');
        item.setAttribute('aria-selected', String(!filterInput && option.value === source.value));
        if (option.disabled) item.setAttribute('aria-disabled', 'true');
        const check = document.createElement('span');
        check.className = 'settings-combobox__check';
        check.setAttribute('aria-hidden', 'true');
        check.textContent = !filterInput && option.value === source.value ? '✓' : '';
        item.append(check, document.createTextNode(option.label));
        item.addEventListener('pointerdown', event => event.preventDefault());
        item.addEventListener('click', event => { event.preventDefault(); choose(index); });
        list.append(item);
      });
      status.textContent = matches.length ? '' : tr('settings.no_matches', 'Совпадений нет. Измените запрос.');
      status.hidden = matches.length > 0;
      popup.scrollTop = 0;
    };
    const reveal = () => {
      popup.hidden = false;
      if (popup.popover && !popup.matches(':popover-open')) popup.showPopover();
      const rect = input.getBoundingClientRect();
      const below = Math.max(0, window.innerHeight - rect.bottom - 12);
      const above = Math.max(0, rect.top - 12);
      const width = Math.max(0, Math.min(rect.width, window.innerWidth - 16));
      popup.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))}px`;
      popup.style.width = `${width}px`;
      // Reserve a non-overlay scrollbar before measuring wrapped text.
      popup.style.maxHeight = 'none';
      popup.style.overflowY = 'scroll';
      const rows = Array.from(list.children).slice(0, 8);
      const measure = () => rows.length ? rows.map(row => row.getBoundingClientRect().height) : [status.getBoundingClientRect().height];
      let heights = measure();
      const desired = heights.reduce((sum, height) => sum + height, 2);
      const upwards = below < desired && above > below;
      const available = upwards ? above : below;
      if (matches.length <= 8 && desired <= available) {
        popup.style.overflowY = 'auto';
        heights = measure();
      }
      let height = 2;
      for (const rowHeight of heights) {
        if (height + rowHeight > available) break;
        height += rowHeight;
      }
      // Only an exceptionally tall row/small viewport needs partial-row scrolling.
      popup.style.maxHeight = `${height > 2 ? height : available}px`;
      popup.style.top = upwards ? 'auto' : `${rect.bottom + 4}px`;
      popup.style.bottom = upwards ? `${window.innerHeight - rect.top + 4}px` : 'auto';
      input.setAttribute('aria-expanded', 'true');
    };
    const open = () => {
      if (input.disabled) return;
      query = filterInput ? normalizeSettingSearch(input.value) : ''; draw(); reveal();
      if (!filterInput) {
        if (!composing) input.select();
        active = matches.findIndex(option => option.value === source.value && !option.disabled);
        highlight();
      }
    };
    input.addEventListener('compositionstart', () => { composing = true; });
    input.addEventListener('compositionend', () => { composing = false; });
    input.addEventListener('focus', () => { if (!restoringFocus && !filterInput && !composing) input.select(); });
    // Prevent the browser's caret placement from undoing selection on a reopening click.
    input.addEventListener('mousedown', event => {
      if (event.button === 0 && popup.hidden && !filterInput && !composing) {
        event.preventDefault(); input.focus();
      }
    });
    input.addEventListener('click', () => { if (popup.hidden) open(); });
    input.addEventListener('input', () => {
      query = normalizeSettingSearch(input.value); draw();
      reveal();
    });
    input.addEventListener('blur', close);
    input.addEventListener('keydown', event => {
      if (event.isComposing) return;
      if (event.key === 'Escape') { if (!popup.hidden) { event.preventDefault(); event.stopPropagation(); close(); } }
      else if (event.key === 'Tab') close();
      else if (event.key === 'Enter' && !popup.hidden) {
        event.preventDefault();
        choose(active >= 0 ? active : matches.findIndex(option => !option.disabled));
      } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (popup.hidden) open();
        const step = event.key === 'ArrowDown' ? 1 : -1;
        let next = active < 0 ? (step > 0 ? 0 : matches.length - 1) : active + step;
        while (next >= 0 && next < matches.length && matches[next].disabled) next += step;
        if (next >= 0 && next < matches.length) active = next;
        highlight();
      }
    });
    toggle.addEventListener('pointerdown', event => event.preventDefault());
    toggle.addEventListener('click', () => {
      if (input.disabled) return;
      const wasOpen = !popup.hidden;
      input.focus();
      if (wasOpen) close(); else open();
    });
    const defaultAccessibleLabel = input.getAttribute('aria-label');
    const sync = () => {
      if (!filterInput) {
        input.disabled = source.matches(':disabled');
        input.setAttribute('aria-label', source.getAttribute('aria-label') || defaultAccessibleLabel);
      }
      toggle.disabled = input.disabled;
      if (input.disabled) close();
      else if (popup.hidden && !filterInput) input.value = selectedLabel();
      else if (!popup.hidden) {
        const activeValue = matches[active]?.value;
        draw(); reveal();
        active = matches.findIndex(option => option.value === activeValue && !option.disabled);
        highlight();
      }
    };
    const api = { sync, input, close, restoreFocus() { restoringFocus = true; input.focus({preventScroll: true}); restoringFocus = false; } };
    settingsCombos.set(input, api);
    popup.addEventListener('settings:close', close);
    settingsCombos.set(source, api);
    source.addEventListener('change', sync);
    source.addEventListener('settings:sync', sync);
    source.form?.addEventListener('reset', () => window.setTimeout(() => { close(); sync(); }, 0));
    new MutationObserver(sync).observe(source, {childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'selected', 'aria-label']});
    sync();
    return api;
  };
  // Close on viewport movement, but keep keyboard scrolling inside the menu and text scrolling inside its input.
  const closeMovedSettingsComboboxes = event => {
    document.querySelectorAll('.settings-combobox__popup:not([hidden])').forEach(popup => {
      if (event.type === 'scroll' && event.target instanceof HTMLInputElement && popup.parentElement?.contains(event.target)) return;
      if (!(event.target instanceof Node) || !popup.contains(event.target)) popup.dispatchEvent(new Event('settings:close'));
    });
  };
  document.addEventListener('scroll', closeMovedSettingsComboboxes, true);
  window.addEventListener('resize', closeMovedSettingsComboboxes);
  window.addEventListener('blur', closeMovedSettingsComboboxes);
  document.addEventListener('visibilitychange', event => { if (document.hidden) closeMovedSettingsComboboxes(event); });
  const initSettingsComboboxes = () => {
    document.querySelectorAll('[data-settings-combobox]').forEach(select => {
      createSettingsCombobox(select,
        () => Array.from(select.options, option => ({value: option.value, label: option.textContent, disabled: option.disabled})),
        value => { if (select.value !== value) { select.value = value; select.dispatchEvent(new Event('change', {bubbles: true})); } }
      ).sync();
    });
  };

  // Native settings use the same draft/confirmation queue as server preferences.
  const nativeSettingsQueue = (root, handler, nonce, snapshotValues, render, status, retry) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    let queue = null, snapshot = null, loading = null, queueIdentity = null;
    status.id ||= `${handler}-status`;
    root.querySelectorAll('input, select').forEach(input=>input.setAttribute('aria-describedby',status.id));
    const post = async (action='read', fields={}) => {
      const identity=nonce(), bridge=window.webkit?.messageHandlers?.[handler];
      if(!identity||!bridge)throw new Error('unavailable');
      let timer;
      try {
        const value=await Promise.race([bridge.postMessage({version:1,nonce:identity,action,...fields}),
          new Promise((_,reject)=>timer=setTimeout(()=>reject(new Error('timeout')),15000))]);
        if(!root.isConnected||nonce()!==identity||value?.version!==1)throw new Error('scope');
        if(typeof value.error==='string'&&value.error.trim()&&!Array.isArray(value.targets)&&!value.preferences){
          const error=new Error('native_error');error.nativeMessage=value.error.trim();throw error;
        }
        snapshotValues(value); // Validate the native payload before showing it.
        snapshot=value;return value;
      }finally{clearTimeout(timer);}
    };
    const disconnect=()=>{queue?.dispose();queue=null;snapshot=null;loading=null;};
    const load = async () => {
      const owner=nonce();
      if(queueIdentity!==owner){disconnect();queueIdentity=owner;}
      if(loading)return;
      if(queue?.pending()){if(await queue.flush())return load();return;}
      const editingScope=(typeof root.closest==='function'&&root.closest('.settings-page'))||root;
      const editing=editingScope.querySelector('input[role="combobox"][aria-expanded="true"]:focus');
      if(editing){editing.addEventListener('blur',load,{once:true});return;}
      loading=(async()=>{
        try {
          const current=await post();const values=snapshotValues(current);
          if(!window.GRAFSettings)throw new Error('unavailable');
          const queueNonce=nonce();
          if(!queue)queue=window.GRAFSettings.create(`native:${handler}:${queueNonce}`, {
            initial:values,
            valid:()=>nonce()===queueNonce&&(handler==='grafRecordingSettings'||snapshot?.canEdit===true),
            render(state,message,draft){
              if(nonce()!==queueNonce)return;
              render({...snapshot, ... (handler==='grafRecordingSettings'?{targets:snapshot.targets.map(t=>({...t,rule:draft[t.id]}))}:{preferences:draft})});
              root.dataset.state=state;status.textContent=message;retry.hidden=!['error','conflict'].includes(state);window.GRAFSettings.offerRemote(status,queue,state);
              retry.textContent=state==='conflict'?tr('autosave.apply_mine','Применить мой выбор'):tr('common.retry','Повторить');
            },
            async save(fields,all){
              if(nonce()!==queueNonce)throw new Error('scope');
              let result;
              if(handler==='grafRecordingSettings'&&Object.keys(fields).length===Object.keys(all).length&&new Set(Object.values(all)).size===1)result=await post('setAll',{rule:Object.values(all)[0]});
              else for(const [field,value] of Object.entries(fields)) {
                result=await post('set',handler==='grafRecordingSettings'?{targetID:field,rule:value}:{field,value});
                if(result.error)throw new Error('unavailable');
              }
              if(!result||result.error)throw new Error('unavailable');
              const scope=window.GRAFSettings.headers();
              return {saved:true,actor:scope['X-Graf-Expected-Actor'],workspace:scope['X-Graf-Expected-Workspace'],values:snapshotValues(result)};
            },
            async load(){if(nonce()!==queueNonce)throw new Error('scope');const current=await post();if(current.error)throw new Error('unavailable');return {values:snapshotValues(current)};}
          });
          queue.refresh(values);render(current);status.textContent=current.error||'';retry.hidden=!current.error;
        }catch(_){if(nonce()===owner){status.textContent=platformText(tr('settings.native_load_failed_mac','Не удалось загрузить настройки этого Mac.'), tr('settings.native_load_failed_pc','Не удалось загрузить настройки этого компьютера.'));retry.hidden=false;}}
        finally{if(nonce()===owner)loading=null;}
      })();await loading;
    };
    retry.addEventListener('click',()=>queue?.pending()?queue.retry(root.dataset.state==='conflict'):load());
    return {load,disconnect,edit:values=>queue?.edit(values),async action(action,fields={}){
      if(queue?.pending()&&!await queue.flush()){if(snapshot)render(snapshot);return {ok:false,message:''};}
      try{const current=await post(action,fields);render(current);const msg=current.error||current.message||'';status.textContent=msg;return {ok:!current.error,message:msg};}
      catch(error){if(snapshot)render(snapshot);const msg=error?.nativeMessage||tr('settings.native_action_failed','Не удалось выполнить действие. Повторите попытку.');status.textContent=msg;return {ok:false,message:msg};}
    }};
  };

  let recordingSettingsNonce = null;
  const initRecordingSettings = () => {
    const root=document.querySelector('[data-recording-settings]');if(!root||root.dataset.ready==='true')return;
    root.dataset.ready='true';
    const controls=root.querySelector('[data-recording-settings-controls]'),list=root.querySelector('[data-recording-settings-targets]');
    const all=root.querySelector('[data-recording-settings-all]'),search=root.querySelector('[data-recording-settings-search]');
    const status=root.querySelector('[data-recording-settings-status]'),retry=root.querySelector('[data-recording-settings-retry]');
    const micSection=document.querySelector('[data-recording-microphone-section]');
    const micSelect=document.querySelector('[data-recording-microphone-select]');
    const micStatus=document.querySelector('[data-recording-microphone-status]');
    const micNote=document.querySelector('[data-recording-microphone-note]');
    const cacheSection=document.querySelector('[data-recording-local-cache-section]');
    const cacheSummary=document.querySelector('[data-recording-local-cache-summary]');
    const cacheFree=document.querySelector('[data-recording-local-cache-free]');
    const cacheWarning=document.querySelector('[data-recording-local-cache-warning]');
    const cacheOpen=document.querySelector('[data-recording-local-cache-open]');
    const rows=new Map();let targets=[];
    const filter=()=>{const query=normalizeSettingSearch(search.value);let visible=0;for(const row of rows.values()){row.hidden=!normalizeSettingSearch(row.firstElementChild.textContent).includes(query);if(!row.hidden)visible++;}root.querySelector('[data-recording-settings-empty]').hidden=visible>0||!rows.size;};
    const appCombo=createSettingsCombobox(search,
      ()=>Array.from(rows.values(),row=>({value:row.firstElementChild.textContent,label:row.firstElementChild.textContent})),
      value=>{search.value=value;filter();},true);
    const values=snapshot=>{
      if(!Array.isArray(snapshot.targets)||snapshot.targets.some(t=>typeof t.id!=='string'||typeof t.name!=='string'||!['always','ask','never'].includes(t.rule)))throw new Error('unsupported');
      return Object.fromEntries(snapshot.targets.map(t=>[t.id,t.rule]));
    };
    const renderMicrophone=microphone=>{
      if(!micSection||!micSelect)return;
      if(!microphone||typeof microphone!=='object'||!Array.isArray(microphone.inputs)){micSection.hidden=true;return;}
      const selected=typeof microphone.selectedID==='string'?microphone.selectedID:'';
      const defaultLabel=typeof microphone.defaultLabel==='string'&&microphone.defaultLabel?microphone.defaultLabel:platformText(tr('settings.recording_default_mic_mac','По умолчанию macOS'),tr('settings.recording_default_mic_win','По умолчанию Windows'));
      const items=[{id:'',name:defaultLabel},...microphone.inputs.filter(item=>item&&typeof item.id==='string'&&typeof item.name==='string')];
      if(selected&&!items.some(item=>item.id===selected))items.push({id:selected,name:tr('settings.recording_mic_unavailable','Выбранный микрофон недоступен')});
      const signature=items.map(item=>`${item.id}\u0000${item.name}`).join('\u0001');
      if(micSelect.dataset.optionsSignature!==signature){
        micSelect.replaceChildren(...items.map(item=>{const option=document.createElement('option');option.value=item.id;option.textContent=item.name;return option;}));
        micSelect.dataset.optionsSignature=signature;
      }
      micSelect.value=selected;
      micSelect.disabled=microphone.disabled===true;
      micSelect.dispatchEvent(new Event('settings:sync'));
      if(micStatus)micStatus.textContent=typeof microphone.status==='string'&&microphone.status?microphone.status:tr('settings.recording_mic_status_default','Используется при ручной и автоматической записи.');
      if(micNote){const note=typeof microphone.note==='string'?microphone.note.trim():'';micNote.dataset.tone='warning';micNote.textContent=note;micNote.hidden=!note;}
      micSection.hidden=false;
    };
    const renderLocalCache=localCache=>{
      if(!cacheSection)return;
      if(!localCache||typeof localCache!=='object'){cacheSection.hidden=true;return;}
      const summary=typeof localCache.summary==='string'?localCache.summary.trim():'';
      const freeSpace=typeof localCache.freeSpace==='string'?localCache.freeSpace.trim():'';
      const warning=typeof localCache.warning==='string'?localCache.warning.trim():'';
      if(cacheSummary)cacheSummary.textContent=summary||tr('settings.recording_local_cache_default','Временные аудиокопии хранятся локально до подтверждения сервером.');
      if(cacheFree){cacheFree.textContent=freeSpace;cacheFree.hidden=!freeSpace;}
      if(cacheWarning){cacheWarning.textContent=warning;cacheWarning.hidden=!warning;}
      if(cacheOpen)cacheOpen.hidden=localCache.canOpenManager!==true;
      cacheSection.hidden=false;
    };
    const render=snapshot=>{
      targets=snapshot.targets;
      for(const [id,row] of rows)if(!targets.some(t=>t.id===id)){row.remove();rows.delete(id);}
      for(const [index,target] of targets.entries()){
        let row=rows.get(target.id);
        if(!row){row=document.createElement('label');row.className='settings-control-row';const name=document.createElement('span');name.className='settings-control-row__title';const select=root.querySelector('[data-recording-settings-select]').content.firstElementChild.cloneNode(true);select.dataset.recordingTarget=target.id;select.setAttribute('aria-describedby',status.id);row.append(name,select);rows.set(target.id,row);}
        if(list.children[index]!==row)list.insertBefore(row,list.children[index]||null);
        row.dataset.rule=target.rule;
        const appTitle=row.firstElementChild;appTitle.textContent=target.name;appTitle.dataset.appInitial=([...target.name.trim()][0]||'•').toUpperCase();
        const select=row.querySelector('select');select.setAttribute('aria-label',tr('settings.autorecord_aria','Автозапись: {name}',{name:target.name}));select.value=target.rule;
      }
      renderMicrophone(snapshot.microphone);
      renderLocalCache(snapshot.localCache);
      const rules=new Set(targets.map(t=>t.rule));all.value=rules.size===1?targets[0].rule:'';all.disabled=!targets.length;controls.hidden=false;filter();appCombo.sync();initSettingsComboboxes();
      micSelect?.dispatchEvent(new Event('settings:sync'));
    };
    const controller=nativeSettingsQueue(root,'grafRecordingSettings',()=>recordingSettingsNonce,values,render,status,retry);
    search.addEventListener('input',filter);
    root.addEventListener('change',event=>{if(event.target===all)controller.edit(Object.fromEntries(targets.map(t=>[t.id,all.value])));else if(event.target.dataset.recordingTarget)controller.edit({[event.target.dataset.recordingTarget]:event.target.value});});
    let micSavedTimer=null;
    micSelect?.addEventListener('change',async()=>{
      if(micSavedTimer){window.clearTimeout(micSavedTimer);micSavedTimer=null;}
      const res=await controller.action('setMicrophone',{microphoneID:micSelect.value});
      if(!micNote)return;
      if(!res.ok&&res.message){
        micNote.dataset.tone='warning';
        micNote.textContent=res.message;
        micNote.hidden=false;
      }else if(res.ok&&micNote.hidden){
        micNote.dataset.tone='ok';
        micNote.textContent=tr('settings.recording_mic_saved','Микрофон сохранен.');
        micNote.hidden=false;
        micSavedTimer=window.setTimeout(()=>{if(micNote.dataset.tone==='ok'){micNote.textContent='';micNote.hidden=true;}},2200);
      }
    });
    cacheOpen?.addEventListener('click',()=>{void controller.action('openLocalCache');});
    root.addEventListener('graf:recording-settings-refresh',controller.load);controller.load();
  };
  window.GRAFRecordingSettings={connect(nonce){recordingSettingsNonce=nonce;initRecordingSettings();this.refresh();},refresh(){document.querySelector('[data-recording-settings]')?.dispatchEvent(new Event('graf:recording-settings-refresh'));}};

  let hotkeySettingsNonce = null;
  const initHotkeySettings = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const root=document.querySelector('[data-hotkey-settings]');if(!root||root.dataset.ready==='true')return;
    root.dataset.ready='true';
    const recordBtn=root.querySelector('[data-hotkey-record]');
    const capsEl=root.querySelector('[data-hotkey-caps]');
    const hintEl=root.querySelector('[data-hotkey-hint]');
    const resetBtn=root.querySelector('[data-hotkey-reset]');
    const toggleBtn=root.querySelector('[data-hotkey-toggle]');
    const feedback=root.querySelector('[data-hotkey-feedback]');
    const messageEl=root.querySelector('[data-hotkey-message]');
    let capturing=false;let current=null;let busy=false;
    const isModifierCode=code=>/^(Control|Alt|Shift|Meta)(Left|Right)$/.test(code)||code==='CapsLock';
    const post=async(action='read',extra={})=>{
      const handler=window.webkit?.messageHandlers?.grafHotkeySettings;
      if(!handler||!hotkeySettingsNonce)throw new Error('unavailable');
      return await handler.postMessage({version:1,nonce:hotkeySettingsNonce,action,...extra});
    };
    const renderCaps=(list,disabled=false)=>{
      capsEl.replaceChildren();
      if(disabled||!Array.isArray(list)||!list.length){
        const span=document.createElement('span');span.className='hotkey-recorder__empty';span.textContent=tr('hotkey.unassigned','Не назначено');capsEl.append(span);return;
      }
      for(const cap of list){const kbd=document.createElement('kbd');kbd.className='hotkey-cap';kbd.textContent=cap;capsEl.append(kbd);}
    };
    const render=(snapshot,{persist=true}={})=>{
      if(!snapshot||snapshot.version!==1)return;
      if(persist&&!snapshot.rejected)current=snapshot;
      root.hidden=false;
      const isDisabled=snapshot.mode==='disabled';
      renderCaps(snapshot.keyCaps,isDisabled);
      capsEl.hidden=capturing;hintEl.hidden=!capturing;
      recordBtn.classList.toggle('is-capturing',capturing);
      recordBtn.classList.toggle('has-conflict',snapshot.conflict===true&&!capturing);
      recordBtn.setAttribute('aria-pressed',capturing?'true':'false');
      resetBtn.hidden=snapshot.mode==='default';
      toggleBtn.textContent=isDisabled?tr('hotkey.enable','Включить'):tr('hotkey.disable','Выключить');
      const tone=['ok','info','warning','error','muted'].includes(snapshot.tone)?snapshot.tone:'ok';
      const isAlert=tone==='error'||tone==='warning';
      feedback.dataset.tone=tone;
      feedback.setAttribute('role',isAlert?'alert':'status');
      feedback.setAttribute('aria-live',isAlert?'assertive':'polite');
      messageEl.textContent=snapshot.message||'';
      feedback.hidden=!snapshot.message;
    };
    const showActionError=msg=>{
      if(current)render({...current,tone:'error',conflict:true,message:msg},{persist:false});
    };
    const setCapturing=async next=>{
      if(capturing===next)return;
      capturing=next;
      if(current)render(current,{persist:false});
      try{await post('suspend',{active:next});}catch(_){}
      if(next)recordBtn.focus();
    };
    const load=async()=>{
      try{const snapshot=await post('read');render(snapshot);}catch(_){root.hidden=true;}
    };
    recordBtn.addEventListener('click',()=>{if(!busy)void setCapturing(!capturing);});
    recordBtn.addEventListener('blur',()=>{if(capturing)void setCapturing(false);});
    recordBtn.addEventListener('keydown',async event=>{
      if(!capturing){
        if(event.key==='Enter'||event.key===' '){event.preventDefault();await setCapturing(true);}
        return;
      }
      event.preventDefault();event.stopPropagation();
      if(event.code==='Escape'){await setCapturing(false);return;}
      if(isModifierCode(event.code))return;
      busy=true;
      let snapshot=null;
      try{
        snapshot=await post('set',{code:event.code,ctrl:event.ctrlKey,alt:event.altKey,shift:event.shiftKey,meta:event.metaKey});
        capturing=false;
        let resumed=null;
        try{resumed=await post('suspend',{active:false});}catch(_){}
        render(snapshot.rejected?snapshot:(resumed||snapshot),{persist:!snapshot.rejected});
      }catch(_){
        capturing=false;
        try{await post('suspend',{active:false});}catch(_){}
        showActionError(tr('hotkey.save_failed','Не удалось сохранить сочетание. Повторите попытку.'));
      }finally{busy=false;}
    });
    resetBtn.addEventListener('click',async()=>{
      if(busy)return;busy=true;
      try{
        capturing=false;
        try{await post('suspend',{active:false});}catch(_){}
        render(await post('reset'));
      }catch(_){
        showActionError(tr('hotkey.reset_failed','Не удалось сбросить сочетание. Повторите попытку.'));
      }finally{busy=false;}
    });
    toggleBtn.addEventListener('click',async()=>{
      if(busy||!current)return;busy=true;
      try{
        capturing=false;
        try{await post('suspend',{active:false});}catch(_){}
        render(await post(current.mode==='disabled'?'reset':'disable'));
      }catch(_){
        showActionError(tr('hotkey.toggle_failed','Не удалось изменить состояние клавиши. Повторите попытку.'));
      }finally{busy=false;}
    });
    root.addEventListener('graf:hotkey-settings-refresh',load);
    load();
  };
  window.GRAFHotkeySettings={connect(nonce){hotkeySettingsNonce=nonce;initHotkeySettings();this.refresh();},refresh(){document.querySelector('[data-hotkey-settings]')?.dispatchEvent(new Event('graf:hotkey-settings-refresh'));}};

  let notificationSettingsNonce = null;
  const initLocalNotificationSettings = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const root=document.querySelector('[data-local-notification-settings]');if(!root||root.dataset.ready==='true')return;
    root.dataset.ready='true';
    const controls=root.querySelector('[data-local-notification-controls]'),status=root.querySelector('[data-local-notification-status]');
    const retry=root.querySelector('[data-local-notification-retry]'),reload=root.querySelector('[data-local-notification-reload]');
    const fields=[...controls.querySelectorAll('[data-local-notification-field]')];
    const preferenceKeys=['reminders','offsetMinutes','showTitles','showShortRecordings','showSummaryReady','sound','quiet'];
    const values=snapshot=>{
      const prefs=snapshot?.preferences;
      if(snapshot?.version!==2||!prefs||Object.keys(prefs).length!==7||Object.keys(prefs).some(key=>!preferenceKeys.includes(key))||
        !['reminders','showTitles','showShortRecordings','showSummaryReady','sound','quiet'].every(key=>typeof prefs[key]==='boolean')||![0,1,5].includes(prefs.offsetMinutes)||
        typeof snapshot.canEdit!=='boolean'||typeof snapshot.message!=='string'||
        Object.keys(snapshot).some(key=>!['version','preferences','canEdit','message','error'].includes(key))||
        ('error' in snapshot&&(typeof snapshot.error!=='string'||!snapshot.error)))throw new Error('unsupported');
      return prefs;
    };
    const renderAvailability=snapshot=>{
      controls.disabled=!snapshot.canEdit;reload.hidden=snapshot.canEdit;initSettingsComboboxes();
    };
    const render=snapshot=>{
      for(const input of fields){const field=input.dataset.localNotificationField;if(input.type==='checkbox')input.checked=snapshot.preferences[field];else input.value=String(snapshot.preferences[field]);input.disabled=field==='offsetMinutes'&&!snapshot.preferences.reminders;}
      renderAvailability(snapshot);
    };
    // This document has one v2 transport and the shared autosave draft queue.
    let queue=null,snapshot=null,loading=null,refreshPending=false,identity=notificationSettingsNonce,generation=0,serial=Promise.resolve();
    const renderRemote=response=>{
      // Edits may arrive while read/preview waits. Only the draft queue owns
      // their displayed values and save status until they are confirmed.
      if(queue?.pending()){renderAvailability(response);return false;}
      // Both read and preview carry confirmed preferences. Keep the queue's
      // baseline aligned with what is displayed, without creating an edit.
      queue?.refresh(values(response));
      render(response);return true;
    };
    status.id||='grafNotificationSettings-status';
    fields.forEach(input=>input.setAttribute('aria-describedby',[input.getAttribute('aria-describedby'),status.id].filter(Boolean).join(' ')));
    const current=(owner,epoch)=>root.isConnected&&owner===notificationSettingsNonce&&epoch===generation;
    const disconnect=()=>{generation++;queue?.dispose();queue=null;snapshot=null;loading=null;refreshPending=false;serial=Promise.resolve();};
    const post=(action='read',patch={})=>{
      const owner=notificationSettingsNonce,epoch=generation;
      const operation=serial.then(async()=>{
        const bridge=window.webkit?.messageHandlers?.grafNotificationSettings;
        if(!owner||!bridge||!current(owner,epoch))throw new Error('scope');
        if(action!=='read'&&snapshot?.canEdit!==true)throw new Error('unavailable');
        let timer;
        try{
          const response=await Promise.race([bridge.postMessage({version:2,nonce:owner,action,...patch}),
            new Promise((_,reject)=>timer=setTimeout(()=>reject(new Error('timeout')),15000))]);
          if(!current(owner,epoch))throw new Error('scope');
          values(response);snapshot=response;return response;
        }finally{clearTimeout(timer);}
      });
      serial=operation.catch(()=>{});return operation;
    };
    const load=async()=>{
      if(identity!==notificationSettingsNonce){disconnect();identity=notificationSettingsNonce;}
      if(loading){refreshPending=true;return loading;}
      if(queue?.pending()){if(await queue.flush())return load();return;}
      const editingScope=(typeof root.closest==='function'&&root.closest('.settings-page'))||root;
      const editing=editingScope.querySelector('input[role="combobox"][aria-expanded="true"]:focus');
      if(editing){editing.addEventListener('blur',load,{once:true});return;}
      const owner=notificationSettingsNonce,epoch=generation;
      loading=(async()=>{
        try{
          const response=await post();
          if(!window.GRAFSettings)throw new Error('unavailable');
          if(!queue)queue=window.GRAFSettings.create(`native:grafNotificationSettings:${owner}`,{
            initial:values(response),valid:()=>current(owner,epoch)&&snapshot?.canEdit===true,
            render(state,message,draft){
              if(!current(owner,epoch))return;
              render({...snapshot,preferences:draft});root.dataset.state=state;
              status.textContent=message;retry.hidden=!['error','conflict'].includes(state);
              retry.textContent=state==='conflict'?tr('autosave.apply_mine','Применить мой выбор'):tr('common.retry','Повторить');
              window.GRAFSettings.offerRemote(status,queue,state);
            },
            async save(changes){
              let result;
              for(const [field,value] of Object.entries(changes)){
                if(!current(owner,epoch)||!snapshot?.canEdit||!preferenceKeys.includes(field))throw new Error('scope');
                result=await post('set',{field,value});
                if(result.error||!result.canEdit)throw new Error('unavailable');
              }
              if(!result||!current(owner,epoch))throw new Error('scope');
              const scope=window.GRAFSettings.headers();
              return {saved:true,actor:scope['X-Graf-Expected-Actor'],workspace:scope['X-Graf-Expected-Workspace'],values:values(result)};
            },
            async load(){
              if(!current(owner,epoch))throw new Error('scope');
              const result=await post();if(result.error||!result.canEdit)throw new Error('unavailable');return {values:values(result)};
            }
          });
          if(!renderRemote(response))return;
          status.textContent=response.error||response.message||(!response.canEdit?tr('settings.notifications_unavailable','Настройки недоступны. Обновите окно настроек после входа в GRAF.'):'');
          retry.hidden=!response.error;
        }catch(_){if(current(owner,epoch)){controls.disabled=true;initSettingsComboboxes();status.textContent=platformText(tr('settings.notifications_load_failed_mac','Не удалось загрузить настройки этого Mac. Обновите окно настроек или повторите попытку.'), tr('settings.notifications_load_failed_pc','Не удалось загрузить настройки этого компьютера. Обновите окно настроек или повторите попытку.'));retry.hidden=false;}}
        finally{if(current(owner,epoch)){loading=null;if(refreshPending){refreshPending=false;void load();}}}
      })();return loading;
    };
    const preview=async()=>{
      const owner=notificationSettingsNonce,epoch=generation;
      if(queue?.pending()&&!await queue.flush())return;
      if(!current(owner,epoch)||!snapshot?.canEdit)return;
      try{const result=await post('test');if(renderRemote(result))status.textContent=result.error||result.message;}
      catch(_){if(current(owner,epoch))status.textContent=tr('settings.notifications_test_failed','Не удалось показать проверочное уведомление. Повторите попытку.');}
    };
    retry.addEventListener('click',()=>queue?.pending()?queue.retry(root.dataset.state==='conflict'):load());
    root.addEventListener('change',event=>{const input=event.target,field=input.dataset.localNotificationField;if(fields.includes(input)&&snapshot?.canEdit)queue?.edit({[field]:input.type==='checkbox'?input.checked:Number(input.value)});});
    controls.querySelectorAll('[data-local-notification-action="test"]').forEach(button=>button.addEventListener('click',preview));
    root.addEventListener('graf:notification-settings-refresh',load);
    root.addEventListener('graf:notification-settings-disconnect',()=>{disconnect();controls.disabled=true;fields.forEach(input=>{if(input.type==='checkbox')input.checked=false;else input.value='';settingsCombos.get(input)?.close();});initSettingsComboboxes();status.textContent=tr('settings.account_changed_reload','Аккаунт изменился. Обновите страницу настроек.');reload.hidden=false;retry.hidden=true;});
    window.addEventListener('focus',()=>{if(root.isConnected)load();});load();
  };
  window.GRAFNotificationSettings={connect(nonce){notificationSettingsNonce=nonce;initLocalNotificationSettings();this.refresh();},refresh(){document.querySelector('[data-local-notification-settings]')?.dispatchEvent(new Event('graf:notification-settings-refresh'));},disconnect(){notificationSettingsNonce=null;document.querySelector('[data-local-notification-settings]')?.dispatchEvent(new Event('graf:notification-settings-disconnect'));}};

  const initSettingsFormState = () => window.GRAFSettings?.init();

  const initAccountPreferences = () => {
    document.querySelectorAll("[data-account-preferences]").forEach((form) => {
      if (form.dataset.accountPreferencesReady === "true") return;
      form.dataset.accountPreferencesReady = "true";
      const timezoneSelect = form.querySelector("[data-timezone-select]");
      const preview = form.querySelector("[data-timezone-preview]");
      const updateTimezonePreview = () => {
        if (!timezoneSelect || !preview) return;
        preview.hidden = false;
        preview.textContent = tr("settings.timezone_now", "Сейчас: {time}", {
          time: window.GRAFTime.format(new Date(), { timeZone: timezoneSelect.value, showZone: true }),
        });
      };
      timezoneSelect?.addEventListener("change", updateTimezonePreview);
      updateTimezonePreview();

    });
  };

  const initSettingsConfirmations = () => {
    document.querySelectorAll("[data-session-confirmation]").forEach((panel) => {
      if (panel.dataset.confirmReady === "true") return;
      panel.dataset.confirmReady = "true";
      const cancel = () => {
        const target = document.getElementById(panel.dataset.returnFocus) || document.getElementById("account-sessions-title");
        panel.remove();
        target?.focus();
      };
      panel.querySelector("[data-session-cancel]")?.addEventListener("click", (event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        cancel();
      });
      panel.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        cancel();
      });
    });
    document.querySelectorAll("[data-confirm]").forEach((button) => {
      if (button.dataset.confirmReady === "true") return;
      button.dataset.confirmReady = "true";
      button.addEventListener("click", async (event) => {
        // The re-dispatched click below already has the answer.
        if (button.dataset.confirmAnswered === "true") {
          delete button.dataset.confirmAnswered;
          return;
        }
        event.preventDefault();
        const confirmed = await askToConfirm({
          title: button.dataset.confirm || tr("confirm.default_title_q", "Подтвердить действие?"),
          message: button.dataset.confirmDetail || "",
          confirmLabel: button.dataset.confirmLabel || tr("common.confirm", "Подтвердить"),
          tone: button.dataset.confirmTone || "default"
        });
        if (!confirmed || !button.isConnected) return;
        if (button.form && button.type === "submit") {
          button.form.requestSubmit(button);
          return;
        }
        button.dataset.confirmAnswered = "true";
        button.click();
      });
    });
  };

  const authUploadFailure = (code) => [
    "csrf_token_missing",
    "csrf_token_invalid",
    "auth_session_required_for_manual_upload",
    "auth_session_invalid",
    "auth_session_expired"
  ].includes(code);
  const conflictUploadFailure = (code) => [
    "media_revision_fingerprint_conflict",
    "media_revision_not_accepting_uploads",
    "meeting_not_accepting_uploads",
    "idempotency_conflict"
  ].includes(code);
  const manualUploadLimits = () => {
    const dialog = document.querySelector("[data-manual-upload-dialog]");
    const number = (value) => {
      const parsed = Number.parseInt(value || "", 10);
      return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
    };
    return {
      bytes: number(dialog?.dataset.uploadMaxBytes),
      bytesLabel: dialog?.dataset.uploadMaxBytesLabel || "",
      duration: number(dialog?.dataset.uploadMaxDuration),
      durationLabel: dialog?.dataset.uploadMaxDurationLabel || ""
    };
  };
  const uploadFailureMessage = (code) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const limits = manualUploadLimits();
    return ({
      empty_media_upload: tr("upload.err_empty", "Файл пустой"),
      upload_part_bytes_exceeded: limits.bytesLabel
        ? tr("upload.err_too_large_limit", "Файл больше {limit}", { limit: limits.bytesLabel })
        : tr("upload.err_too_large", "Файл слишком большой"),
      recording_duration_exceeded: limits.durationLabel
        ? tr("upload.err_too_long_limit", "Запись длиннее {limit}", { limit: limits.durationLabel })
        : tr("upload.err_too_long", "Запись слишком длинная"),
      unsafe_meeting_title: tr("upload.err_unsafe_title", "Измените название")
    })[code] || tr("upload.err_generic", "Не удалось загрузить. Повторите попытку");
  };

  // Decimal units (base 1000) localized for RU / EN, matching the rest of the cabinet.
  const formatBytes = (value) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (!Number.isFinite(value) || value <= 0) return "";
    const en = Boolean(globalThis.window?.GRAF_I18N?.isEnglish?.());
    const decimal = (amount, digits) => {
      const text = amount.toFixed(digits);
      const trimmed = text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
      return en ? trimmed : trimmed.replace(".", ",");
    };
    if (value < 1000) return `${value} ${tr("upload.unit_bytes", "байт")}`;
    if (value < 1000 * 1000) return `${Math.round(value / 1000)} ${tr("upload.unit_kb", "КБ")}`;
    if (value < 1000 * 1000 * 1000) return `${decimal(value / 1e6, value < 1e7 ? 1 : 0)} ${tr("upload.unit_mb", "МБ")}`;
    return `${decimal(value / 1e9, 2)} ${tr("upload.unit_gb", "ГБ")}`;
  };
  const formatUploadDuration = (seconds) => window.GRAFTime?.formatDuration
    ? window.GRAFTime.formatDuration(seconds)
    : `${Math.floor(seconds / 60)} ${tr("time.minutes_short", "мин")}`;

  const readMediaDuration = (file) => new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const media = document.createElement(file.type?.startsWith("video/") ? "video" : "audio");
    let settled = false;
    const done = (value) => {
      if (settled) return;
      settled = true;
      URL.revokeObjectURL(url);
      resolve(value);
    };
    const timer = window.setTimeout(() => done(null), 3500);
    media.preload = "metadata";
    media.onloadedmetadata = () => {
      window.clearTimeout(timer);
      done(Number.isFinite(media.duration) && media.duration > 0 ? Math.ceil(media.duration) : null);
    };
    media.onerror = () => {
      window.clearTimeout(timer);
      done(null);
    };
    media.src = url;
  });

  const currentMeetingListUrl = () => {
    const fallback = `${window.location.pathname}${window.location.search}`;
    const form = document.querySelector(".cabinet-list-controls");
    if (!(form instanceof HTMLFormElement)) return fallback;
    try {
      const url = new URL(form.action || fallback, window.location.href);
      const current = new URL(fallback, window.location.href);
      const params = new URLSearchParams(current.search);
      new URLSearchParams(url.search).forEach((value, key) => params.set(key, value));
      new FormData(form).forEach((value, key) => {
        if (typeof value !== "string") return;
        params.delete(key);
        if (value) params.append(key, value);
      });
      url.search = params.toString();
      return `${url.pathname}${url.search}`;
    } catch {
      return fallback;
    }
  };

  const refreshMeetingList = async () => {
    const target = document.querySelector("#meeting-list-region");
    if (!target || !window.htmx?.ajax) return;
    const url = currentMeetingListUrl();
    try {
      await window.htmx.ajax("GET", url, {
        target: "#meeting-list-region",
        select: "#meeting-list-region",
        swap: "outerHTML"
      });
    } catch (_err) {
      // The accepted meeting link remains available if the list refresh cannot complete.
    }
  };

  const initManualUpload = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const dialog = document.querySelector("[data-manual-upload-dialog]");
    if (!dialog || dialog.dataset.manualUploadReady === "true") return;
    dialog.dataset.manualUploadReady = "true";

    const form = dialog.querySelector("[data-manual-upload-form]");
    const dropZone = dialog.querySelector("[data-manual-upload-dropzone]");
    const dropTitle = dialog.querySelector("[data-manual-upload-drop-title]");
    const dropHint = dialog.querySelector("[data-manual-upload-drop-hint]");
    const fileInput = dialog.querySelector("[data-manual-upload-file]");
    const fileCard = dialog.querySelector("[data-manual-upload-file-card]");
    const fileName = dialog.querySelector("[data-manual-upload-file-name]");
    const titleInput = dialog.querySelector("[data-manual-upload-title]");
    const archiveInput = dialog.querySelector("[data-manual-upload-archive]");
    const durationInput = dialog.querySelector("[data-manual-upload-duration]");
    const localIdInput = dialog.querySelector("[data-manual-upload-local-id]");
    const fileMeta = dialog.querySelector("[data-manual-upload-file-meta]");
    const fileDuration = dialog.querySelector("[data-manual-upload-file-duration]");
    const validation = dialog.querySelector("[data-manual-upload-validation]");
    const submit = dialog.querySelector("[data-manual-upload-submit]");
    let selectedFile = null;
    let lastTrigger = null;
    let uploadCounter = 0;
    const activeUploadActivities = new Set();

    const setValidation = (message = "", tone = "neutral") => {
      if (!validation) return;
      validation.textContent = message;
      validation.dataset.tone = tone;
      validation.hidden = !message;
    };

    const syncReady = () => {
      const duration = Number.parseInt(durationInput?.value || "0", 10);
      const ready = Boolean(
        dialog.dataset.uploadAvailable === "true"
          && selectedFile
          && Number.isFinite(duration)
          && duration > 0
          && csrfToken,
      );
      if (submit) submit.disabled = !ready;
    };

    const ensureLocalId = () => {
      if (!localIdInput || localIdInput.value) return;
      localIdInput.value = `manual-upload-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    };

    const resetFilePreview = () => {
      if (fileCard) fileCard.hidden = true;
      if (fileName) fileName.textContent = tr("upload.no_file_selected", "Файл не выбран");
      if (fileMeta) fileMeta.textContent = "";
      if (fileDuration) fileDuration.textContent = "";
      if (dropTitle) dropTitle.textContent = tr("upload.drop_file", "Перетащите файл");
      if (dropHint) dropHint.hidden = false;
      dropZone?.classList.remove("has-file");
    };

    const resetDraft = () => {
      selectedFile = null;
      if (fileInput) fileInput.value = "";
      if (titleInput) titleInput.value = "";
      const languageInput = form?.querySelector("[data-manual-upload-language]")
        || dialog.querySelector("[data-manual-upload-language]");
      if (languageInput) languageInput.value = "";
      if (archiveInput) archiveInput.checked = true;
      if (durationInput) durationInput.value = "";
      if (localIdInput) localIdInput.value = "";
      resetFilePreview();
      setValidation();
      syncReady();
    };

    const ensureUploadHost = () => {
      let host = document.querySelector("[data-upload-activity-list]");
      if (host) return host;
      host = document.createElement("div");
      host.className = "upload-activity-list";
      host.dataset.uploadActivityList = "";
      const listRegion = document.querySelector("#meeting-list-region");
      const toolbar = document.querySelector(".meeting-toolbar");
      if (listRegion?.parentNode) listRegion.parentNode.insertBefore(host, listRegion);
      else toolbar?.after(host);
      return host;
    };

    const announceUploadActivity = (activity, message) => {
      const announcer = document.querySelector("[data-upload-activity-announcer]");
      if (!announcer || !message) return;
      const title = activity.titleLabel?.textContent?.trim() || tr("upload.title_fallback", "Загрузка");
      announcer.textContent = `${title}: ${message}`;
    };

    const updateActivityControls = (activity) => {
      const state = activity.state;
      if (activity.cancelButton) activity.cancelButton.hidden = state !== "uploading";
      if (activity.retryButton) {
        activity.retryButton.hidden = state !== "failed" || activity.recoveryMode !== null;
      }
      if (activity.recoverButton) {
        activity.recoverButton.hidden = state !== "failed" || activity.recoveryMode === null;
        if (activity.recoveryMode === "auth") activity.recoverButton.textContent = tr("common.refresh_page", "Обновить страницу");
        if (activity.recoveryMode === "conflict") activity.recoverButton.textContent = tr("upload.choose_another_file", "Выбрать другой файл");
      }
      if (activity.resumeButton) activity.resumeButton.hidden = state !== "canceled";
      if (activity.detailLink) activity.detailLink.hidden = !activity.detailHref;
    };

    const setActivityProgress = (activity, value, determinate = true) => {
      const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
      const percent = Math.max(0, Math.min(99, Number.isFinite(value) ? value : 0));
      activity.progressDeterminate = determinate;
      activity.progress?.classList.toggle("is-indeterminate", !determinate);
      if (determinate) {
        if (activity.progress) activity.progress.hidden = false;
        activity.progress?.setAttribute("aria-valuenow", String(percent));
        if (activity.progressBar) activity.progressBar.style.width = `${percent}%`;
        if (activity.percentLabel) {
          activity.percentLabel.textContent = `${percent}%`;
          activity.percentLabel.hidden = false;
        }
        const bucket = Math.floor(percent / 10) * 10;
        if (bucket >= 10 && bucket !== activity.announcedProgressBucket) {
          activity.announcedProgressBucket = bucket;
          announceUploadActivity(activity, tr("upload.progress_bucket", "Загружаем {percent}%", { percent: bucket }));
        }
      } else {
        if (activity.progress) activity.progress.hidden = false;
        activity.progress?.removeAttribute("aria-valuenow");
        if (activity.progressBar) activity.progressBar.style.width = "0";
        if (activity.percentLabel) {
          activity.percentLabel.textContent = "";
          activity.percentLabel.hidden = true;
        }
      }
    };

    const setActivityState = (activity, state, message, tone = "neutral") => {
      const previousState = activity.state;
      activity.state = state;
      if (!activity.row) return;
      activity.row.dataset.uploadActivityState = state;
      if (activity.status) {
        activity.status.textContent = message;
        activity.status.dataset.tone = tone;
      }
      const progressActive = state === "uploading";
      if (activity.progress) {
        activity.progress.hidden = !progressActive;
        if (!progressActive) {
          activity.progress.classList.remove("is-indeterminate");
          activity.progress.removeAttribute("aria-valuenow");
        }
      }
      if (activity.progressBar && !progressActive) activity.progressBar.style.width = "0";
      if (activity.percentLabel && !progressActive) {
        activity.percentLabel.textContent = "";
        activity.percentLabel.hidden = true;
      }
      if (state !== previousState) announceUploadActivity(activity, message);
      updateActivityControls(activity);
    };

    const clearUploadActivityPayload = (activity) => {
      activity.file = null;
      activity.title = "";
      activity.duration = 0;
      activity.localId = "";
      activity.language = "";
    };

    const scrubUploadActivities = () => {
      activeUploadActivities.forEach((activity) => {
        const xhr = activity.xhr;
        activity.xhr = null;
        if (xhr && !activity.accepted) {
          xhr.onload = null;
          xhr.onerror = null;
          xhr.onabort = null;
          xhr.upload.onprogress = null;
          xhr.abort();
        }
        clearUploadActivityPayload(activity);
        activity.row?.replaceChildren();
        activity.row = null;
      });
      activeUploadActivities.clear();
    };

    const revokedUploadMeetingIds = new Set();
    revokeManualUploadMeeting = (meetingId) => {
      revokedUploadMeetingIds.add(meetingId);
      for (const activity of activeUploadActivities) {
        if (activity.meetingId !== meetingId) continue;
        clearUploadActivityPayload(activity);
        activity.detailHref = "";
        activity.detailLink?.removeAttribute("href");
        activity.row?.remove();
        activity.row = null;
        activeUploadActivities.delete(activity);
        document.querySelector("[data-upload-activity-announcer]")?.replaceChildren();
      }
    };

    const createUploadActivity = ({ file, title, duration, localId, archiveAudio, language = "" }) => {
      const host = ensureUploadHost();
      uploadCounter += 1;
      const row = document.createElement("article");
      row.className = "upload-activity-row";
      row.dataset.uploadActivityRow = "";
      row.dataset.uploadActivityState = "queued";
      row.innerHTML = `
        <span class="upload-activity-icon" aria-hidden="true"></span>
        <div class="upload-activity-copy">
          <strong data-upload-activity-title></strong>
          <span data-upload-activity-meta></span>
          <span class="upload-activity-state">
            <span data-upload-activity-status></span>
            <span class="upload-activity-percent" data-upload-activity-percent hidden></span>
          </span>
          <span class="upload-activity-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" hidden>
            <span data-upload-activity-progress-bar></span>
          </span>
        </div>
        <div class="upload-activity-actions">
          <button class="button quiet upload-activity-action" type="button" data-upload-activity-cancel></button>
          <button class="button quiet upload-activity-action" type="button" data-upload-activity-retry hidden></button>
          <button class="button quiet upload-activity-action" type="button" data-upload-activity-recover hidden></button>
          <button class="button quiet upload-activity-action" type="button" data-upload-activity-resume hidden></button>
          <a class="button quiet upload-activity-action" href="#" data-upload-activity-detail hidden></a>
        </div>
      `;
      row.querySelector(".upload-activity-progress")?.setAttribute("aria-label", tr("upload.progress_aria", "Прогресс загрузки"));
      row.querySelector(".upload-activity-actions")?.setAttribute("aria-label", tr("upload.controls_aria", "Управление загрузкой"));
      const cancelBtn = row.querySelector("[data-upload-activity-cancel]");
      const retryBtn = row.querySelector("[data-upload-activity-retry]");
      const recoverBtn = row.querySelector("[data-upload-activity-recover]");
      const resumeBtn = row.querySelector("[data-upload-activity-resume]");
      const detailAnchor = row.querySelector("[data-upload-activity-detail]");
      if (cancelBtn) cancelBtn.textContent = tr("upload.cancel", "Отменить");
      if (retryBtn) retryBtn.textContent = tr("common.retry", "Повторить");
      if (recoverBtn) recoverBtn.textContent = tr("upload.recover", "Восстановить");
      if (resumeBtn) resumeBtn.textContent = tr("common.continue", "Продолжить");
      if (detailAnchor) detailAnchor.textContent = tr("common.open", "Открыть");
      host.prepend(row);

      const displayTitle = title || file.name || tr("upload.numbered", "Загрузка {count}", { count: uploadCounter });
      const activity = {
        row,
        file,
        title,
        duration,
        localId,
        archiveAudio,
        language,
        state: "queued",
        xhr: null,
        accepted: false,
        recoveryMode: null,
        detailHref: "",
        progressDeterminate: true,
        announcedProgressBucket: null,
        titleLabel: row.querySelector("[data-upload-activity-title]"),
        meta: row.querySelector("[data-upload-activity-meta]"),
        status: row.querySelector("[data-upload-activity-status]"),
        progress: row.querySelector(".upload-activity-progress"),
        progressBar: row.querySelector("[data-upload-activity-progress-bar]"),
        percentLabel: row.querySelector("[data-upload-activity-percent]"),
        cancelButton: cancelBtn,
        retryButton: retryBtn,
        recoverButton: recoverBtn,
        resumeButton: resumeBtn,
        detailLink: detailAnchor
      };
      if (activity.titleLabel) activity.titleLabel.textContent = displayTitle;
      if (activity.meta) {
        activity.meta.textContent = `${file.name || tr("common.file", "Файл")} · ${formatBytes(file.size)} · ${formatUploadDuration(duration)}`;
      }
      activeUploadActivities.add(activity);
      row.addEventListener("click", (event) => {
        if (!(event.target instanceof Element)) return;
        if (event.target.closest("[data-upload-activity-cancel]")) {
          if (activity.xhr && !activity.accepted) activity.xhr.abort();
          return;
        }
        if (event.target.closest("[data-upload-activity-retry]")) {
          startActivityUpload(activity, { continued: false });
          return;
        }
        if (event.target.closest("[data-upload-activity-recover]")) {
          if (activity.recoveryMode === "auth") {
            window.location.reload();
          } else if (activity.recoveryMode === "conflict") {
            resetDraft();
            openDialog(lastTrigger);
          }
          return;
        }
        if (event.target.closest("[data-upload-activity-resume]")) {
          startActivityUpload(activity, { continued: true });
        }
      });
      return activity;
    };

    const startActivityUpload = (activity, { continued = false } = {}) => {
      if (!activity.file || activity.xhr || activity.accepted) return;
      const data = new FormData();
      data.append("file", activity.file);
      data.append("duration_seconds", String(activity.duration));
      data.append("local_recording_id", activity.localId);
      data.append("archive_audio", activity.archiveAudio ? "true" : "false");
      if (activity.title) data.append("title", activity.title);
      if (activity.language) data.append("language", activity.language);

      const xhr = new XMLHttpRequest();
      activity.xhr = xhr;
      activity.accepted = false;
      activity.recoveryMode = null;
      activity.announcedProgressBucket = null;
      setActivityState(
        activity,
        "uploading",
        continued ? tr("upload.status_resumed", "Загрузка продолжена") : tr("upload.status_uploading", "Загрузка"),
      );
      setActivityProgress(activity, 0, true);

      xhr.upload.onprogress = (event) => {
        if (!event.lengthComputable) {
          setActivityProgress(activity, 0, false);
          return;
        }
        const percent = Math.max(0, Math.min(99, Math.round((event.loaded / event.total) * 100)));
        setActivityProgress(activity, percent, true);
        setActivityState(activity, "uploading", tr("upload.status_uploading", "Загрузка"));
      };
      xhr.onload = async () => {
        activity.xhr = null;
        let payload = {};
        try {
          payload = JSON.parse(xhr.responseText || "{}");
        } catch (_err) {
          payload = {};
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          activity.accepted = true;
          const meetingId = payload.meeting?.meeting_id;
          if (meetingId) {
            activity.meetingId = meetingId;
            // The server may commit before its upload response reaches this page.
            if (revokedUploadMeetingIds.has(meetingId)) {
              revokeManualUploadMeeting(meetingId);
              return;
            }
            activity.row.dataset.uploadActivityMeetingId = meetingId;
            activity.row.dataset.meetingId = meetingId;
            activity.detailHref = `${dialog.dataset.uploadDetailBase || "/meetings"}/${meetingId}`;
            if (activity.detailLink) activity.detailLink.href = activity.detailHref;
          }
          const workflowStarted = payload.workflow_started === true;
          setActivityState(
            activity,
            "accepted",
            workflowStarted
              ? tr("upload.status_processing", "Загружено · Обрабатываем")
              : tr("upload.status_queued", "Загружено · В очереди на обработку"),
            workflowStarted ? "success" : "warning"
          );
          clearUploadActivityPayload(activity);
          applyNativeDeletionOperations(nativeDeletionOperations);
          await refreshMeetingList();
          return;
        }
        const failureCode = typeof payload.code === "string" ? payload.code : "";
        const recoveryKind = authorizationRecoveryKind(
          xhr.status,
          xhr.getResponseHeader("X-GRAF-Cabinet-Recovery") || "",
          failureCode,
        );
        if (recoveryKind) {
          renderMeetingListRecovery(recoveryKind);
          return;
        }
        activity.recoveryMode = authUploadFailure(failureCode)
          ? "auth"
          : conflictUploadFailure(failureCode) ? "conflict" : null;
        setActivityState(activity, "failed", uploadFailureMessage(failureCode), "error");
      };
      xhr.onerror = () => {
        activity.xhr = null;
        setActivityState(activity, "failed", tr("upload.err_offline", "Нет связи с сервером. Проверьте интернет и повторите"), "error");
      };
      xhr.onabort = () => {
        activity.xhr = null;
        if (!activity.accepted) {
          setActivityState(activity, "canceled", tr("upload.status_canceled", "Загрузка остановлена"), "warning");
        }
      };
      xhr.open("POST", dialog.dataset.uploadEndpoint || "/api/v1/cabinet/media-uploads");
      xhr.setRequestHeader("X-CSRF-Token", csrfToken);
      xhr.send(data);
    };

    const manualUploadFormatAccepted = (file, accept) => {
      const tokens = accept.split(",").map((token) => token.trim().toLowerCase()).filter(Boolean);
      if (!tokens.length) return true;
      const name = (file.name || "").toLowerCase();
      const type = (file.type || "").toLowerCase();
      return tokens.some((token) => token.startsWith(".") ? name.endsWith(token) : token === type);
    };

    const setSelectedFile = async (file) => {
      selectedFile = file || null;
      if (localIdInput) localIdInput.value = "";
      if (durationInput) durationInput.value = "";
      if (!selectedFile) {
        resetFilePreview();
        setValidation();
        syncReady();
        return;
      }

      ensureLocalId();
      if (fileCard) fileCard.hidden = false;
      if (fileName) fileName.textContent = selectedFile.name || tr("upload.unnamed_file", "Файл без названия");
      if (fileMeta) fileMeta.textContent = formatBytes(selectedFile.size);
      if (fileDuration) fileDuration.textContent = tr("upload.checking", "Проверяем…");
      if (dropTitle) dropTitle.textContent = tr("upload.file_selected", "Файл выбран");
      if (dropHint) dropHint.hidden = true;
      dropZone?.classList.add("has-file");
      setValidation();

      const limits = manualUploadLimits();
      const rejectFile = (message) => {
        if (fileDuration) fileDuration.textContent = "";
        setValidation(message, "error");
        syncReady();
      };
      if (!selectedFile.size) {
        rejectFile(tr("upload.err_empty_detail", "Файл пустой. Выберите другой аудио- или видеофайл."));
        return;
      }
      if (!manualUploadFormatAccepted(selectedFile, fileInput?.accept || "")) {
        const extension = (selectedFile.name || "").includes(".")
          ? (selectedFile.name || "").split(".").pop().toUpperCase()
          : "";
        rejectFile(
          extension
            ? tr("upload.err_format_ext", "Формат {ext} не поддерживается. Выберите WAV, MP3, M4A, MP4 или другой аудио- или видеофайл.", { ext: extension })
            : tr("upload.err_format_generic", "Этот формат не поддерживается. Выберите WAV, MP3, M4A, MP4 или другой аудио- или видеофайл.")
        );
        return;
      }
      if (limits.bytes && selectedFile.size > limits.bytes) {
        rejectFile(
          tr("upload.err_size_exceeded", "Файл больше допустимого: {size}, максимум {limit}. Сожмите запись или разделите на части.", {
            size: formatBytes(selectedFile.size),
            limit: limits.bytesLabel,
          })
        );
        return;
      }

      const activeFile = selectedFile;
      const duration = await readMediaDuration(selectedFile);
      if (activeFile !== selectedFile) return;
      if (duration && limits.duration && duration > limits.duration) {
        rejectFile(
          tr("upload.err_duration_exceeded", "Запись длиннее допустимого: {duration}, максимум {limit}.", {
            duration: formatUploadDuration(duration),
            limit: limits.durationLabel,
          })
        );
        return;
      }
      if (duration && durationInput) {
        durationInput.value = String(duration);
        if (fileDuration) fileDuration.textContent = formatUploadDuration(duration);
        setValidation();
      } else {
        if (fileDuration) fileDuration.textContent = tr("upload.duration_unreadable_short", "Длительность не прочитана");
        setValidation(
          tr("upload.err_duration_unreadable", "Браузер не смог прочитать длительность этой записи. Попробуйте тот же звук в формате MP3, M4A или WAV."),
          "error"
        );
      }
      syncReady();
    };

    const focusDialogElement = (element) => element?.focus({ preventScroll: true });

    const openDialog = (trigger) => {
      lastTrigger = trigger;
      if (dialog.dataset.uploadAvailable !== "true" || !csrfToken) {
        setValidation(tr("upload.err_sign_in", "Войдите снова, чтобы загрузить файл."), "error");
      }
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      dialog.scrollTop = 0;
      const focusTarget = fileInput || dialog.querySelector("a,button,input");
      focusDialogElement(focusTarget);
    };

    const closeDialog = ({ restoreFocus = true } = {}) => {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      if (restoreFocus) focusDialogElement(lastTrigger);
    };

    scrubManualUploadPrivateState = ({ authorizationLost = false } = {}) => {
      const wasOpen = dialog.open || dialog.hasAttribute("open");
      if (authorizationLost) dialog.dataset.uploadAvailable = "false";
      scrubUploadActivities();
      resetDraft();
      if (wasOpen) closeDialog({ restoreFocus: false });
      if (authorizationLost) {
        document.querySelectorAll("[data-manual-upload-open]").forEach((trigger) => {
          if (trigger instanceof HTMLButtonElement) trigger.disabled = true;
          trigger.setAttribute(
            "aria-label",
            tr("upload.unavailable_aria", "Загрузить запись — недоступно. Войдите снова."),
          );
        });
      }
      lastTrigger = null;
      return wasOpen;
    };

    dialog.addEventListener("keydown", (event) => trapModalFocus(dialog, event, { cycleAll: true }));
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeDialog();
    });
    dialog.addEventListener("focusin", (event) => {
      const target = event.target === fileInput ? dropZone : event.target;
      if (target instanceof HTMLElement) target.scrollIntoView({ block: "nearest" });
    });

    document.body.addEventListener("click", (event) => {
      if (!(event.target instanceof Element)) return;
      const button = event.target.closest("[data-manual-upload-open]");
      if (!button) return;
      event.preventDefault();
      openDialog(button);
    });

    dialog.querySelectorAll("[data-manual-upload-close]").forEach((button) => {
      button.addEventListener("click", closeDialog);
    });
    form?.addEventListener("submit", (event) => event.preventDefault());

    fileInput?.addEventListener("change", async () => {
      await setSelectedFile(fileInput.files?.[0] || null);
    });

    if (dropZone) {
      const hasDraggedFiles = (event) => Array.from(event.dataTransfer?.types || []).includes("Files");
      const stopDropEvent = (event) => {
        event.preventDefault();
        event.stopPropagation();
      };
      ["dragenter", "dragover"].forEach((type) => {
        dropZone.addEventListener(type, (event) => {
          if (!hasDraggedFiles(event)) return;
          stopDropEvent(event);
          dropZone.classList.add("is-dragover");
          if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
        });
      });
      dropZone.addEventListener("dragleave", (event) => {
        const nextTarget = event.relatedTarget;
        if (!(nextTarget instanceof Node) || !dropZone.contains(nextTarget)) {
          dropZone.classList.remove("is-dragover");
        }
      });
      dropZone.addEventListener("drop", async (event) => {
        stopDropEvent(event);
        dropZone.classList.remove("is-dragover");
        const files = Array.from(event.dataTransfer?.files || []);
        if (files.length > 1) {
          selectedFile = null;
          if (fileInput) fileInput.value = "";
          if (durationInput) durationInput.value = "";
          if (localIdInput) localIdInput.value = "";
          resetFilePreview();
          setValidation(tr("upload.err_single_file_only", "Можно загрузить только один файл."), "error");
          syncReady();
          return;
        }
        await setSelectedFile(files[0] || null);
      });
    }

    submit?.addEventListener("click", () => {
      if (!selectedFile || !durationInput || !localIdInput || !csrfToken) {
        if (!selectedFile) setValidation(tr("upload.err_choose_one", "Выберите один файл."), "error");
        else if (!csrfToken) setValidation(tr("upload.err_sign_in", "Войдите снова, чтобы загрузить файл."), "error");
        syncReady();
        return;
      }
      const duration = Number.parseInt(durationInput.value || "0", 10);
      if (!Number.isFinite(duration) || duration <= 0) {
        setValidation(
          tr("upload.err_duration_unreadable", "Браузер не смог прочитать длительность этой записи. Попробуйте тот же звук в формате MP3, M4A или WAV."),
          "error"
        );
        syncReady();
        return;
      }
      ensureLocalId();
      const title = titleInput?.value?.trim();
      const languageInput = form?.querySelector("[data-manual-upload-language]")
        || dialog.querySelector("[data-manual-upload-language]");
      const language = languageInput?.value?.trim() || "";
      const activity = createUploadActivity({
        file: selectedFile,
        title,
        duration,
        localId: localIdInput.value,
        archiveAudio: archiveInput?.checked !== false,
        language,
      });
      startActivityUpload(activity);
      closeDialog();
      resetDraft();
    });

    closeOnBackdropClick(dialog, () => closeDialog());

    if (window.location.hash === "#manual-upload") {
      const trigger = document.querySelector("[data-manual-upload-open]");
      if (trigger) {
        const params = new URLSearchParams(window.location.search);
        if (params.get("archive_audio") === "false" && archiveInput) archiveInput.checked = false;
        openDialog(trigger);
      }
    }
  };

  const setRailPinned = (shell, toggle, pinned) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    shell.classList.toggle("is-rail-pinned", pinned);
    toggle.setAttribute("aria-expanded", pinned ? "true" : "false");
    const label = shell.dataset.activeNav === "settings"
      ? (pinned ? tr("chrome.hide_settings_nav", "Скрыть разделы настроек") : tr("chrome.show_settings_nav", "Показать разделы настроек"))
      : (pinned ? tr("chrome.hide_sidebar", "Скрыть боковую панель") : tr("chrome.show_sidebar", "Показать боковую панель"));
    toggle.setAttribute("aria-label", label);
    toggle.removeAttribute?.("title");
    shell.setAttribute("data-rail-tooltip", label);
    shell.querySelectorAll?.(".cabinet-sidebar-nav__item, .sidebar-download, .sidebar-app-update")?.forEach((el) => {
      if (pinned) {
        if (el.hasAttribute?.("title")) {
          el.dataset.collapsedTitle = el.getAttribute("title") || "";
          el.removeAttribute?.("title");
        }
      } else if (!el.hasAttribute?.("title") && el.dataset?.collapsedTitle) {
        el.setAttribute("title", el.dataset.collapsedTitle);
      }
    });
  };

  const initCabinetRail = () => {
    document.querySelectorAll("[data-cabinet-shell]").forEach((shell) => {
      const sidebar = shell.querySelector("[data-cabinet-navigation]");
      const toggle = shell.querySelector("[data-cabinet-rail-toggle]");
      if (!sidebar || !toggle || shell.dataset.railReady === "true") return;
      shell.dataset.railReady = "true";
      const settingsRail = shell.dataset.activeNav === "settings";
      const expandedMedia = window.matchMedia(
        settingsRail ? "(min-width: 768px)" : shell.classList.contains("desktop-embedded") ? "(min-width: 900px)" : "(min-width: 981px)"
      );
      const narrowMedia = window.matchMedia("(max-width: 640px)");
      const railKey = shell.dataset.activeNav === "settings" ? "graf-settings-rail" : "graf-cabinet-rail";
      let storedRailState = null;
      try { storedRailState = sessionStorage.getItem(railKey); } catch (_) { /* Use the responsive default without storage. */ }
      let manuallySet = ["expanded", "collapsed"].includes(storedRailState);
      let preferredPinned = manuallySet
        ? storedRailState === "expanded"
        : shell.classList.contains("is-rail-pinned") || expandedMedia.matches;
      const syncViewport = () => {
        if (settingsRail && expandedMedia.matches) {
          setRailPinned(shell, toggle, true);
          return;
        }
        if (!manuallySet) preferredPinned = expandedMedia.matches;
        setRailPinned(shell, toggle, preferredPinned && !(narrowMedia.matches && shell.querySelector("main")?.contains(document.activeElement)));
      };
      const setManualRailState = (pinned) => {
        manuallySet = true;
        preferredPinned = pinned;
        try { sessionStorage.setItem(railKey, pinned ? "expanded" : "collapsed"); } catch (_) { /* The rail remains usable without storage. */ }
        setRailPinned(shell, toggle, pinned);
      };
      setRailPinned(shell, toggle, (settingsRail && expandedMedia.matches || preferredPinned) && !(narrowMedia.matches && shell.querySelector("main")?.contains(document.activeElement)));
      expandedMedia.addEventListener("change", syncViewport);
      narrowMedia.addEventListener("change", syncViewport);
      shell.addEventListener("focusin", (event) => {
        if (narrowMedia.matches && shell.querySelector("main")?.contains(event.target)) setRailPinned(shell, toggle, false);
      });
      toggle.addEventListener("click", () => {
        setManualRailState(!shell.classList.contains("is-rail-pinned"));
        toggle.focus({ preventScroll: true });
      });
      document.addEventListener("keydown", (event) => {
        // Escape belongs to whatever was open first: dialogs, menus, panels,
        // disclosures and text editing must be able to close without folding the rail.
        const escapeBelongsToAnotherControl = event.defaultPrevented
          || event.isComposing
          || Boolean(document.querySelector([
            "dialog[open]",
            "[data-profile-menu]:not([hidden])",
            "[data-notification-panel]:not([hidden])",
            "[data-filter-disclosure][open]",
            "[data-sort-disclosure][open]",
            "details.summary-format-info[open]",
            "[role='menu']:not([hidden])",
          ].join(", ")))
          || (typeof Element !== "undefined" && event.target instanceof Element
            && Boolean(event.target.closest("input, textarea, select, [contenteditable='true'], [contenteditable='']")));
        if (event.key === "Escape" && !escapeBelongsToAnotherControl && !(settingsRail && expandedMedia.matches)) {
          const focusWasInSidebar = settingsRail && sidebar.contains(document.activeElement);
          setManualRailState(false);
          if (focusWasInSidebar) toggle.focus({ preventScroll: true });
        }
      });
    });
  };

  let cabinetTooltipsReady = false;
  const positionCabinetTooltip = (body) => {
    const trigger = body.closest(".cabinet-tooltip")?.querySelector(".cabinet-tooltip__trigger");
    if (!trigger) return;
    const anchor = trigger.getBoundingClientRect();
    const scale = body.offsetWidth ? body.getBoundingClientRect().width / body.offsetWidth : 1;
    body.style.setProperty("--tooltip-viewport-width", `${window.innerWidth / scale}px`);
    body.style.setProperty("--tooltip-viewport-height", `${window.innerHeight / scale}px`);
    const rect = body.getBoundingClientRect();
    const left = Math.max(8, Math.min(anchor.left, window.innerWidth - rect.width - 8));
    const below = anchor.bottom + 8;
    const top = Math.max(8, Math.min(
      below + rect.height <= window.innerHeight - 8 ? below : anchor.top - rect.height - 8,
      window.innerHeight - rect.height - 8,
    ));
    body.style.setProperty("--tooltip-left", `${left / scale}px`);
    body.style.setProperty("--tooltip-top", `${top / scale}px`);
    body.style.setProperty("--tooltip-bottom", "auto");
  };

  const initCabinetTooltips = () => {
    if (cabinetTooltipsReady) return;
    cabinetTooltipsReady = true;
    const show = (root) => {
      const body = root.querySelector(".cabinet-tooltip__body");
      if (!body || typeof body.showPopover !== "function") return;
      if (!body.matches(":popover-open")) body.showPopover();
      positionCabinetTooltip(body);
    };
    // Delegation also covers HTMX replacements without retaining old controls.
    ["pointerover", "focusin"].forEach((name) => document.addEventListener(name, (event) => {
      const root = event.target.closest?.(".cabinet-tooltip");
      if (root && !root.contains(event.relatedTarget)) show(root);
    }));
    ["pointerout", "focusout"].forEach((name) => document.addEventListener(name, (event) => {
      const root = event.target.closest?.(".cabinet-tooltip");
      if (!root || root.contains(event.relatedTarget)) return;
      // Allow the pointer to cross the small gap into the tooltip itself.
      window.setTimeout(() => {
        if (root.matches(":hover") || root.contains(document.activeElement)) return;
        root.querySelector(".cabinet-tooltip__body:popover-open")?.hidePopover();
      }, 150);
    }));
    document.addEventListener("click", (event) => {
      const trigger = event.target.closest?.(".cabinet-tooltip__trigger");
      if (!trigger || typeof trigger.popoverTargetElement?.showPopover !== "function") return;
      event.preventDefault();
      show(trigger.closest(".cabinet-tooltip"));
    });
    const reposition = () => document.querySelectorAll(".cabinet-tooltip__body:popover-open").forEach(positionCabinetTooltip);
    window.addEventListener("resize", reposition);
    document.addEventListener("scroll", reposition, true);
  };

  const initCabinetProfileMenus = () => {
    document.querySelectorAll("[data-profile-menu-root]").forEach((root) => {
      const trigger = root.querySelector("[data-profile-menu-trigger]");
      const menu = root.querySelector("[data-profile-menu]");
      if (!trigger || !menu || root.getAttribute("data-profile-menu-ready") === "true") return;
      root.setAttribute("data-profile-menu-ready", "true");
      const originalParent = root.parentElement;
      const mobileNav = root.closest("[data-cabinet-shell]")?.querySelector(".cabinet-mobile-nav");
      const mobileMedia = window.matchMedia("(max-width: 980px)");
      const syncProfileLocation = () => {
        if (!mobileNav) return;
        const target = mobileMedia.matches ? mobileNav : originalParent;
        if (root.parentElement !== target) target.append(root);
      };
      syncProfileLocation();
      if (mobileNav) mobileMedia.addEventListener("change", syncProfileLocation);
      const supportsPopover = typeof menu.showPopover === "function";
      const popoverOpen = () => supportsPopover && menu.matches(":popover-open");
      const positionMenu = () => {
        const rect = trigger.getBoundingClientRect();
        const scale = trigger.offsetWidth ? rect.width / trigger.offsetWidth : 1;
        menu.style.setProperty("--profile-menu-bottom", `${Math.max(8, window.innerHeight - rect.top + 8) / scale}px`);
        menu.style.setProperty("--profile-menu-viewport-width", `${window.innerWidth / scale}px`);
        menu.style.setProperty("--profile-menu-viewport-height", `${window.innerHeight / scale}px`);
      };
      const disclosures = Array.from(menu.querySelectorAll(".sidebar-profile-menu__disclosure"));
      const disclosurePanelOpen = panel => typeof panel?.showPopover === "function" && panel.matches(":popover-open");
      const syncDisclosurePosition = (details) => {
        const submenu = details.querySelector("[data-profile-menu-submenu]");
        if (!(submenu instanceof HTMLElement)) return;
        const hidePanel = () => {
          if (disclosurePanelOpen(submenu)) submenu.hidePopover();
          submenu.removeAttribute("popover");
        };
        if (!details.open || menu.hidden) {
          hidePanel();
          details.classList.remove("is-inline");
          return;
        }
        window.requestAnimationFrame(() => {
          if (!details.open || !details.isConnected || menu.hidden) return;
          const inline = () => { hidePanel(); details.classList.toggle("is-inline", true); };
          if (mobileNav?.contains(root) || typeof submenu.showPopover !== "function") {
            inline();
            return;
          }
          details.classList.remove("is-inline");
          // A nested top-layer panel escapes the scrollable parent's clipping.
          submenu.popover = "manual";
          if (!disclosurePanelOpen(submenu)) submenu.showPopover();
          const anchor = details.querySelector("summary").getBoundingClientRect();
          const rect = submenu.getBoundingClientRect();
          const bounds = menu.getBoundingClientRect();
          const viewportWidth = document.documentElement.clientWidth || window.innerWidth;
          const opensLeft = bounds.right + 8 + rect.width > viewportWidth - 8;
          const left = opensLeft ? bounds.left - rect.width - 8 : bounds.right + 8;
          if (left < 8) { inline(); return; }
          if (anchor.bottom <= bounds.top || anchor.top >= bounds.bottom) {
            details.open = false;
            hidePanel();
            return;
          }
          const scale = submenu.offsetWidth ? rect.width / submenu.offsetWidth : 1;
          const top = Math.max(8, Math.min(anchor.top - 4, window.innerHeight - rect.height - 8));
          submenu.style.setProperty("--profile-submenu-left", `${left / scale}px`);
          submenu.style.setProperty("--profile-submenu-top", `${top / scale}px`);
          // A fixed hit area crosses the gap without being clipped by either scroll container.
          submenu.style.setProperty("--profile-submenu-bridge-left", `${(opensLeft ? bounds.left - 9 : bounds.right - 1) / scale}px`);
          submenu.style.setProperty("--profile-submenu-bridge-width", `${10 / scale}px`);
          submenu.style.setProperty("--profile-submenu-bridge-height", `${rect.height / scale}px`);
        });
      };
      menu.addEventListener("scroll", () => disclosures.forEach((details) => {
        if (disclosurePanelOpen(details.querySelector("[data-profile-menu-submenu]"))) syncDisclosurePosition(details);
      }));
      let hoveredDisclosure = null;
      let disclosureCloseTimer;
      const closeDisclosures = (except = null) => {
        disclosures.forEach((details) => { if (details !== except) details.open = false; });
      };
      menu.addEventListener("pointerover", (event) => {
        if (event.pointerType !== "mouse" || !(event.target instanceof Element)) return;
        window.clearTimeout(disclosureCloseTimer);
        if (event.target === menu) return; // Padding connects the row to its submenu.
        hoveredDisclosure = event.target.closest(".sidebar-profile-menu__disclosure");
        closeDisclosures(hoveredDisclosure);
        if (hoveredDisclosure) hoveredDisclosure.open = true;
      });
      menu.addEventListener("pointerleave", (event) => {
        if (event.pointerType !== "mouse") return;
        if (event.relatedTarget instanceof Node && menu.contains(event.relatedTarget)) {
          window.clearTimeout(disclosureCloseTimer);
          return;
        }
        hoveredDisclosure = null;
        // Let the pointer cross the gap into the child panel without closing it.
        disclosureCloseTimer = window.setTimeout(() => {
          if (menu.matches(":hover") || menu.querySelector(":focus-visible")) return;
          closeDisclosures();
        }, 150);
      });
      menu.addEventListener("focusin", (event) => {
        closeDisclosures(event.target.closest(".sidebar-profile-menu__disclosure"));
      });
      disclosures.forEach((details) => {
        details.querySelector("summary")?.addEventListener("click", (event) => {
          // Hover already opened it. Keep native click activation for keyboard/touch.
          if (event.detail > 0 && hoveredDisclosure === details) event.preventDefault();
        });
        details.addEventListener("toggle", () => {
          if (details.open) closeDisclosures(details);
          syncDisclosurePosition(details);
        });
        const submenu = details.querySelector("[data-profile-menu-submenu]");
        if (submenu && typeof ResizeObserver === "function") {
          new ResizeObserver(() => {
            if (details.open && disclosurePanelOpen(submenu)) syncDisclosurePosition(details);
          }).observe(submenu);
        }
      });
      const setOpen = (open, restoreFocus = false) => {
        if (open) {
          positionMenu();
          menu.hidden = false;
          if (supportsPopover && !popoverOpen()) menu.showPopover();
        } else {
          if (popoverOpen()) menu.hidePopover();
          menu.hidden = true;
        }
        trigger.setAttribute("aria-expanded", open ? "true" : "false");
        if (!open) {
          window.clearTimeout(disclosureCloseTimer);
          hoveredDisclosure = null;
          disclosures.forEach((details) => { details.open = false; syncDisclosurePosition(details); });
        }
        if (!open && restoreFocus) trigger.focus({ preventScroll: true });
      };
      trigger.addEventListener("click", () => setOpen(menu.hidden || (supportsPopover && !popoverOpen())));
      window.addEventListener("resize", () => {
        if (!menu.hidden) {
          positionMenu();
          disclosures.forEach(syncDisclosurePosition);
        }
      });
      document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || event.defaultPrevented || menu.hidden) return;
        if (document.querySelector("dialog[open]")) return;
        const openSubmenu = Array.from(disclosures).find((details) => details.open);
        if (openSubmenu && event.target instanceof Element && openSubmenu.contains(event.target)) {
          event.preventDefault();
          event.stopPropagation();
          openSubmenu.open = false;
          syncDisclosurePosition(openSubmenu);
          openSubmenu.querySelector("summary")?.focus({ preventScroll: true });
          return;
        }
        event.preventDefault();
        event.stopPropagation();
        setOpen(false, true);
      });
      document.addEventListener("click", (event) => {
        if (!menu.hidden && event.target instanceof Node && !root.contains(event.target)) setOpen(false);
      });
    });
  };

  const stopPlaybackRecoveryPolling = () => {
    playbackRecoveryAbort?.abort();
    playbackRecoveryAbort = null;
    if (!playbackRecoveryTimer) return;
    window.clearInterval(playbackRecoveryTimer);
    playbackRecoveryTimer = null;
  };

  const renderMeetingDetailRecovery = (detail, kind) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    stopPlaybackRecoveryPolling();
    const playback = detail.closest("[data-cabinet-shell]")?.querySelector(".playback-bar");
    const player = playback?.querySelector("[data-playback-player]");
    player?.pause?.();
    player?.removeAttribute?.("src");
    player?.load?.();
    playback?.remove();
    const listPath = location.pathname.startsWith("/desktop/") || document.body?.dataset?.surfaceMode === "desktop_embedded"
      ? "/desktop/meetings"
      : "/meetings";
    const backToList = tr("detail.recovery.back_to_list", "К списку встреч");
    const unavailableCopy = [
      tr("detail.recovery.unavailable_title", "Встреча больше недоступна"),
      tr("detail.recovery.unavailable_desc", "Запись удалена или доступ закрыт."),
      backToList,
    ];
    const copy = {
      session: [
        tr("list.recovery.session_title", "Нужно войти снова"),
        tr("list.recovery.session_desc", "Сессия завершилась."),
        tr("common.sign_in", "Войти"),
      ],
      workspace: [
        tr("list.recovery.workspace_title", "Нужно выбрать пространство"),
        tr("list.recovery.workspace_desc", "Доступ к выбранному пространству больше не подтвержден."),
        tr("list.recovery.workspace_action", "Войти и выбрать пространство"),
      ],
      deleting: [
        tr("local.deletion_pending_confirm", "Удаление ожидает подтверждения"),
        tr("detail.recovery.deleting_desc", "Запрос сохранен в приложении. Состояние доступно в разделе «Удаления»."),
        backToList,
      ],
      deleted: [
        tr("detail.recovery.deleted_title", "Запись удалена из списка"),
        tr("list.delete_cleanup_hint", "Состояние очистки доступно в разделе «Удаления»."),
        backToList,
      ],
      unavailable: unavailableCopy,
    }[kind] || unavailableCopy;
    const recoveryTemplate = document.querySelector("[data-meeting-detail-recovery-template]");
    const recovery = recoveryTemplate?.content?.firstElementChild?.cloneNode(true);
    const state = recovery?.querySelector("[data-cabinet-state]");
    const title = recovery?.querySelector("h1");
    const body = recovery?.querySelector(".cabinet-state__description");
    const action = recovery?.querySelector(".cabinet-state__action a");
    if (
      !(recovery instanceof HTMLElement)
      || !(state instanceof HTMLElement)
      || !(title instanceof HTMLElement)
      || !(body instanceof HTMLElement)
      || !(action instanceof HTMLElement)
    ) {
      detail.textContent = "";
      document.title = "GRAF";
      clearMeetingHistoryCache();
      location.replace(listPath);
      return;
    }
    title.textContent = copy[0];
    body.textContent = copy[1];
    action.textContent = copy[2];
    const requiresSignIn = kind === "session" || kind === "workspace";
    action.href = requiresSignIn
      ? `/login?next=${encodeURIComponent(listPath)}`
      : listPath;
    state.setAttribute("aria-labelledby", title.id);
    detail.replaceWith(recovery);
    document.title = `${copy[0]} - GRAF`;
    clearMeetingHistoryCache();
    try {
      sessionStorage.removeItem("htmx-current-path-for-history");
    } catch {
      // The neutral URL still replaces the private detail path when storage is unavailable.
    }
    neutralizePrivateLocation(listPath);
    recovery.focus({ preventScroll: true });
  };

  const renderShareRequestError = (detail) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const host = detail.querySelector("#meeting-share-host");
    if (!host) return;
    const status = document.createElement("p");
    status.className = "truth-copy meeting-share-action-error";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    status.textContent = tr("detail.share_open_failed", "Не удалось открыть настройки доступа. Проверьте разрешения и попробуйте еще раз.");
    host.replaceChildren(status);
  };

  const meetingDetailRecoveryKindFromXhr = (xhr, { preserveDetail = false } = {}) => {
    const status = Number(xhr?.status || 0);
    const problemCode = [403, 404, 410].includes(status) ? xhrProblemCode(xhr) : "";
    if (detailActionProblemCodes.has(problemCode)) return "";
    if (preserveDetail && (sharingActionProblemCodes.has(problemCode) || [404, 410].includes(status))) return "";
    if ([404, 410].includes(status)) return "unavailable";
    if (status === 401 || status === 403) {
      return authorizationRecoveryKind(
        status,
        xhr?.getResponseHeader?.("X-GRAF-Cabinet-Recovery") || "",
        problemCode,
        true,
      );
    }
    try {
      if (xhr?.responseURL && new URL(xhr.responseURL, window.location.href).pathname === "/login") {
        return "session";
      }
    } catch {
      // An invalid response URL cannot authorize retaining private detail content.
    }
    return "";
  };

  const recoverMeetingDetailFromResponse = async (response, { actionProblemCodes = new Set() } = {}) => {
    const detail = document.querySelector("[data-playback-poll-url]");
    if (!detail) return false;
    const meetingId = detail.dataset.meetingId;
    let recoveryKind = "";
    if (response.redirected) {
      try {
        if (new URL(response.url, window.location.href).pathname === "/login") {
          recoveryKind = "session";
        }
      } catch {
        recoveryKind = "session";
      }
    }
    const problemCode = [403, 404, 410].includes(response.status)
      ? await responseProblemCode(response)
      : "";
    // Decoding may finish after navigation; consume stale responses so callers
    // cannot apply their results or neutralize the new meeting's private URL.
    if (!detail.isConnected || document.querySelector("[data-playback-poll-url]") !== detail
      || detail.dataset.meetingId !== meetingId) return true;
    if (!recoveryKind && (detailActionProblemCodes.has(problemCode) || actionProblemCodes.has(problemCode))) return false;
    if (!recoveryKind && [404, 410].includes(response.status)) recoveryKind = "unavailable";
    else if (!recoveryKind && (response.status === 401 || response.status === 403)) {
      recoveryKind = authorizationRecoveryKind(
        response.status,
        response.headers.get("X-GRAF-Cabinet-Recovery") || "",
        problemCode,
        true,
      );
    }
    if (!recoveryKind) return false;
    renderMeetingDetailRecovery(detail, recoveryKind);
    return true;
  };

  const initMeetingDetailAuthorizationRecovery = () => {
    const detail = document.querySelector("[data-playback-poll-url]");
    if (!detail || document.body.dataset.meetingDetailRecoveryReady === "true") return;
    document.body.dataset.meetingDetailRecoveryReady = "true";
    const recoverFromHtmx = (event) => {
      const currentDetail = document.querySelector("[data-playback-poll-url]");
      if (!currentDetail) return;
      const source = event.detail?.elt || event.target;
      const target = event.detail?.target;
      const belongsToDetail = target === currentDetail
        || (target instanceof Element && currentDetail.contains(target))
        || (source instanceof Element && currentDetail.contains(source));
      if (!belongsToDetail) return;
      const shareRequest = isShareRequest(source, target);
      const recoveryKind = meetingDetailRecoveryKindFromXhr(
        event.detail?.xhr,
        { preserveDetail: shareRequest },
      );
      if (!recoveryKind) {
        if (shareRequest && Number(event.detail?.xhr?.status || 0) >= 400) {
          event.preventDefault();
          if (event.detail) event.detail.shouldSwap = false;
          renderShareRequestError(currentDetail);
        }
        return;
      }
      event.preventDefault();
      if (event.detail) event.detail.shouldSwap = false;
      renderMeetingDetailRecovery(currentDetail, recoveryKind);
    };
    document.body.addEventListener("htmx:beforeSwap", recoverFromHtmx);
    document.body.addEventListener("htmx:responseError", recoverFromHtmx);
  };

  const playbackRecoveryCopy = (() => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    return tr("detail.playback_recovery_copy", "Не удалось обновить статус. GRAF попробует снова автоматически.");
  })();

  const detailPlayback = (detail) => {
    const playback = detail?.nextElementSibling;
    return playback?.matches?.(".detail-playback") ? playback : null;
  };

  const showPlaybackRecoveryNotice = (detail) => {
    const playback = detailPlayback(detail);
    const liveStatus = detail.querySelector("[data-playback-live-status]");
    if (playback && !playback.querySelector("[data-playback-recovery-copy]")) {
      const notice = document.createElement("p");
      notice.className = "truth-copy playback-recovery-copy";
      notice.dataset.playbackRecoveryCopy = "";
      notice.textContent = playbackRecoveryCopy;
      playback.append(notice);
    }
    if (liveStatus && liveStatus.textContent !== playbackRecoveryCopy) {
      liveStatus.textContent = playbackRecoveryCopy;
    }
  };

  const clearPlaybackRecoveryNotice = (detail) => {
    detailPlayback(detail)?.querySelector("[data-playback-recovery-copy]")?.remove();
  };

  let playbackRecoveryAbort = null;
  const refreshPlaybackRecovery = async () => {
    const detail = document.querySelector("[data-playback-poll-url]");
    if (!detail || detail.dataset.playbackPollActive !== "true" || playbackRecoveryRequest) return;
    const pollUrl = detail.dataset.playbackPollUrl;
    if (!pollUrl) return;
    const meetingId = detail.dataset.meetingId;
    const isCurrentDetail = () => detail.isConnected
      && document.querySelector('main[data-meeting-id]') === detail
      && detail.dataset.meetingId === meetingId;
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    playbackRecoveryAbort = controller;
    let timedOut = false;
    const timeout = controller ? window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, 12000) : null;
    const request = (playbackRecoveryRequest = fetch(pollUrl, {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
      ...(controller ? { signal: controller.signal } : {}),
      headers: {
        "HX-Request": "true",
        ...(detail.dataset.cabinetEmbedded === "true" ? { "X-GRAF-Client": "desktop" } : {}),
      }
    }));
    const abortedAfterStart = () => {
      if (!isCurrentDetail()) return true;
      if (!controller?.signal?.aborted) return false;
      if (timedOut) showPlaybackRecoveryNotice(detail);
      return true;
    };
    try {
      const response = await request;
      if (abortedAfterStart()) return;
      if (await recoverMeetingDetailFromResponse(response)) return;
      if (abortedAfterStart()) return;
      if (!response.ok) {
        showPlaybackRecoveryNotice(detail);
        return;
      }
      const responseText = await response.text();
      if (abortedAfterStart()) return;
      const documentFragment = new DOMParser().parseFromString(responseText, "text/html");
      const nextDetail = documentFragment.querySelector("[data-playback-poll-url]");
      const currentPlayback = detailPlayback(detail);
      const nextPlayback = detailPlayback(nextDetail);
      const currentTranscript = detail.querySelector("[data-playback-transcript]");
      const nextTranscript = nextDetail?.querySelector("[data-playback-transcript]");
      const currentLiveStatus = detail.querySelector("[data-playback-live-status]");
      const nextLiveStatus = nextDetail?.querySelector("[data-playback-live-status]");
      if (!nextDetail || nextDetail.dataset.meetingId !== detail.dataset.meetingId
        || !currentPlayback || !nextPlayback || !currentTranscript || !nextTranscript) {
        showPlaybackRecoveryNotice(detail);
        return;
      }
      const recoverySignature = (node) => [
        node.dataset.playbackState || "",
        node.dataset.sourceMode || "",
        ...["meetingId", "workspaceId", "mediaRevisionId", "processingResultId", "commentsAvailable", "commentsCanComment"].map(key => node.dataset[key] || ""),
        (node.textContent || "").trim(),
      ].join("\u001f");
      const playbackUnchanged = recoverySignature(currentPlayback) === recoverySignature(nextPlayback);
      const playbackChanged = !playbackUnchanged;
      // Открытое у реплики окно имени спикера не считаем изменением расшифровки.
      const transcriptMarkup = (node) => {
        const copy = node.cloneNode(true);
        copy.querySelectorAll("[data-speaker-inline-form]").forEach((inlineForm) => inlineForm.remove());
        copy.querySelectorAll("[data-speaker-rename-open]").forEach((opener) => {
          opener.removeAttribute("aria-controls");
          opener.removeAttribute("data-speaker-rename-ready");
          opener.setAttribute("aria-expanded", "false");
        });
        return copy.innerHTML;
      };
      const transcriptChanged = transcriptMarkup(currentTranscript) !== transcriptMarkup(nextTranscript);
      const playbackWillReplace = playbackChanged && (
        !currentPlayback.querySelector("[data-playback-player]")
        || !nextPlayback.querySelector("[data-playback-player]")
        || !currentPlayback.dataset.meetingId
        || !currentPlayback.dataset.mediaRevisionId
        || ["meetingId", "workspaceId", "mediaRevisionId", "sourceMode"].some(
          (key) => currentPlayback.dataset[key] !== nextPlayback.dataset[key]
        )
      );
      const blockingDialogSelector = playbackWillReplace
        ? "dialog[open]"
        : "dialog[open]:not([data-timeline-interval-dialog])";
      const blockingForm = (playbackWillReplace || transcriptChanged) && Boolean(
        detail.querySelector?.("dialog[open], [data-speaker-inline-form], [data-speaker-name-form]:not([hidden])")
        || (playbackWillReplace && currentPlayback.querySelector?.("dialog[open], [data-speaker-inline-form], [data-speaker-name-form]:not([hidden]), .playback-comment-editor"))
        || (typeof document !== "undefined" && document.querySelector?.(blockingDialogSelector))
      );
      if (blockingForm) return;
      clearPlaybackRecoveryNotice(detail);
      detail.dataset.playbackPollActive = nextDetail.dataset.playbackPollActive || "false";
      currentPlayback.dataset.playbackReason = nextPlayback.dataset.playbackReason || "";
      if (currentLiveStatus && nextLiveStatus && currentLiveStatus.textContent !== nextLiveStatus.textContent) {
        currentLiveStatus.textContent = nextLiveStatus.textContent || "";
      }
      if (!playbackChanged && !transcriptChanged) {
        if (detail.dataset.shareMediaVersion !== nextDetail.dataset.shareMediaVersion) updateSharedLinkPosition(detail, nextDetail);
        initPlaybackRecoveryPolling();
        return;
      }
      if (playbackChanged && !refreshPlaybackContent(currentPlayback, nextPlayback)) {
        currentPlayback.querySelector("audio")?.pause();
        currentPlayback.replaceWith(nextPlayback);
      }
      if (transcriptChanged) currentTranscript.replaceWith(nextTranscript);
      updateSharedLinkPosition(detail, nextDetail);
      initPlayback();
      initSpeakerTimelineResize();
      initSpeakerNameForms();
      initPlaybackRecoveryPolling();
    } catch (error) {
      if ((!timedOut && (controller?.signal?.aborted || error?.name === "AbortError")) || !isCurrentDetail()) return;
      showPlaybackRecoveryNotice(detail);
      return;
    } finally {
      if (timeout !== null) window.clearTimeout(timeout);
      if (playbackRecoveryAbort === controller) playbackRecoveryAbort = null;
      if (playbackRecoveryRequest === request) playbackRecoveryRequest = null;
    }
  };

  let recordingLifecycleTimer = null;
  let recordingLifecycleRequest = null;
  const refreshRecordingLifecycle = async () => {
    publishVisibleRecordings();
    if (document.hidden || recordingLifecycleRequest) return;
    const detail = document.querySelector("main[data-meeting-id][data-playback-poll-url]");
    const rows = allRows().filter(row => /^[0-9a-f-]{36}$/i.test(row.dataset.meetingId || ""));
    const uploadRows = [...document.querySelectorAll("[data-upload-activity-meeting-id]")];
    const targets = detail ? [detail] : [...uploadRows, ...rows];
    const ids = [...new Set(targets.map(node => node.dataset.meetingId))];
    const csrf = document.querySelector('meta[name="csrf-token"]')?.content;
    if (!ids.length || !csrf) return;
    const controller = new AbortController();
    recordingLifecycleRequest = controller;
    const timeout = setTimeout(() => controller.abort(), 10000);
    let changed = false;
    try {
      if (detail && /^\/shared-meetings\/[^/]+$/.test(location.pathname)) {
        // The personal lifecycle lookup cannot decide access in the sender's workspace.
        const readerLocation = location.pathname + location.search;
        const url = new URL(detail.dataset.playbackPollUrl, location.origin);
        if (url.origin !== location.origin || url.pathname + url.search !== readerLocation) return;
        const isCurrent = () => detail.isConnected
          && document.querySelector("main[data-meeting-id][data-playback-poll-url]") === detail
          && location.pathname + location.search === readerLocation;
        const response = await fetch(url, {
          credentials: "same-origin", cache: "no-store", signal: controller.signal,
          headers: {
            "HX-Request": "true",
            ...(detail.dataset.cabinetEmbedded === "true" ? { "X-GRAF-Client": "desktop" } : {}),
          },
        });
        if (!isCurrent() || await recoverMeetingDetailFromResponse(response) || !response.ok) return;
        const html = await response.text();
        if (!isCurrent()) return;
        const authorized = new DOMParser().parseFromString(html, "text/html")
          .querySelector("main[data-meeting-id][data-playback-poll-url]");
        if (authorized?.dataset.meetingId !== detail.dataset.meetingId) {
          renderMeetingDetailRecovery(detail, "unavailable");
        }
        return;
      }
      // Every visible alias participates; only the HTTP payload is capped.
      for (let offset = 0; offset < ids.length; offset += 100) {
        const batch = ids.slice(offset, offset + 100);
        const response = await fetch("/api/v1/desktop/recordings/lifecycle", {
          method: "POST", credentials: "same-origin", cache: "no-store", signal: controller.signal,
          headers: {"Content-Type":"application/json", "X-CSRF-Token":csrf, "Accept":"application/json"},
          body: JSON.stringify({meeting_ids:batch}),
        });
        if (csrf !== document.querySelector('meta[name="csrf-token"]')?.content) return;
        if (!response.ok) {
          if (response.status === 401 && detail?.isConnected) renderMeetingDetailRecovery(detail, "session");
          return;
        }
        const entries = await response.json();
        if (!Array.isArray(entries)) return;
        for (const entry of entries) {
          if (entry.target_type !== "meeting" || !batch.includes(entry.target_id) || entry.state === "allowed") continue;
          if (!["deletion_accepted", "unavailable"].includes(entry.state)) continue;
          revokeManualUploadMeeting(entry.target_id);
          for (const node of targets.filter(node => node.isConnected && node.dataset.meetingId === entry.target_id)) {
            if (node === detail) { renderMeetingDetailRecovery(node, "unavailable"); return; }
            selectedMeetingIds.delete(recordingRowIdentity(node));
            node.remove();
            changed = true;
          }
        }
      }
    } catch (_error) {
      // Lack of a response is not deletion authority. Existing media requests still enforce access.
    } finally {
      clearTimeout(timeout);
      recordingLifecycleRequest = null;
      if (changed) { updateMixedResultCount(); updateSelection(); requestMeetingListRefresh({restoreFocus:true}); }
    }
  };
  const initRecordingLifecyclePolling = () => {
    if (recordingLifecycleTimer) return;
    recordingLifecycleTimer = setInterval(refreshRecordingLifecycle, 30000);
    window.addEventListener("online", refreshRecordingLifecycle);
    window.addEventListener("focus", refreshRecordingLifecycle);
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) recordingLifecycleRequest?.abort();
      else refreshRecordingLifecycle();
    });
    refreshRecordingLifecycle();
  };

  const initPlaybackRecoveryPolling = () => {
    const detail = document.querySelector("[data-playback-poll-url]");
    const active = detail?.dataset.playbackPollActive === "true";
    if (!active && playbackRecoveryTimer) {
      stopPlaybackRecoveryPolling();
      return;
    }
    if (active && !playbackRecoveryTimer) {
      playbackRecoveryTimer = window.setInterval(() => {
        if (!document.hidden) refreshPlaybackRecovery();
      }, 3000);
    }
    if (document.body.dataset.playbackRecoveryListeners !== "true") {
      document.body.dataset.playbackRecoveryListeners = "true";
      window.addEventListener("online", () => {
        if (!document.hidden) void refreshPlaybackRecovery();
      });
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) {
          playbackRecoveryAbort?.abort();
          playbackRecoveryAbort = null;
          playbackRecoveryRequest = null;
        } else {
          refreshPlaybackRecovery();
        }
      });
    }
  };

  const initSpeakerNameForms = () => {
    document.querySelectorAll("[data-speaker-manager]").forEach((manager) => {
      if (manager.dataset.speakerManagerReady === "true") return;
      manager.dataset.speakerManagerReady = "true";
      const toggle = manager.querySelector("[data-speaker-manager-toggle]");
      const popover = document.getElementById(toggle?.getAttribute("aria-controls") || "");
      if (!toggle || !popover) return;
      const close = () => {
        popover.hidden = true;
        toggle.setAttribute("aria-expanded", "false");
      };
      toggle.addEventListener("click", () => {
        const opening = popover.hidden;
        popover.hidden = !opening;
        toggle.setAttribute("aria-expanded", String(opening));
      });
      manager.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || popover.hidden) return;
        event.preventDefault();
        close();
        toggle.focus({ preventScroll: true });
      });
      document.addEventListener("click", (event) => {
        if (!popover.hidden && !manager.contains(event.target)) close();
      });
    });
    document.querySelectorAll("[data-speaker-name-open]").forEach((button) => {
      if (button.dataset.speakerNameOpenReady === "true") return;
      button.dataset.speakerNameOpenReady = "true";
      button.addEventListener("click", () => {
        const form = document.getElementById(button.getAttribute("aria-controls") || "");
        if (!form) return;
        form.hidden = false;
        button.setAttribute("aria-expanded", "true");
        form.querySelector("input[name='display_name']")?.focus({ preventScroll: true });
      });
    });
    document.querySelectorAll("[data-speaker-rename-open]").forEach((button) => {
      if (button.dataset.speakerRenameReady === "true") return;
      button.dataset.speakerRenameReady = "true";
      button.addEventListener("click", () => openInlineSpeakerRename(button));
    });
    document.querySelectorAll("[data-speaker-name-cancel]").forEach((button) => {
      if (button.dataset.speakerNameCancelReady === "true") return;
      button.dataset.speakerNameCancelReady = "true";
      button.addEventListener("click", () => {
        const form = button.closest("[data-speaker-name-form]");
        if (!form) return;
        form.hidden = true;
        const opener = document.querySelector(`[aria-controls="${form.id}"]`);
        opener?.setAttribute("aria-expanded", "false");
        opener?.focus({ preventScroll: true });
        closeInlineSpeakerForm(form, opener);
      });
    });
    document.querySelectorAll("[data-speaker-name-form]").forEach((form) => {
      if (form.dataset.speakerNameReady === "true") return;
      form.dataset.speakerNameReady = "true";
      form.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        form.querySelector("[data-speaker-name-cancel]")?.click();
      });
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const error = form.querySelector("[data-speaker-name-error]");
        const submit = form.querySelector("button[type='submit']");
        const input = form.querySelector("input[name='display_name']");
        if (error) error.hidden = true;
        input?.removeAttribute("aria-invalid");
        if (submit) submit.disabled = true;
        let failureStatus = 0;
        try {
          const response = await fetch(form.action, {
            method: "POST",
            body: new FormData(form),
            credentials: "same-origin",
            headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {}
          });
          if (await recoverMeetingDetailFromResponse(response)) return;
          if (!response.ok) {
            failureStatus = response.status;
            throw new Error("speaker_name_save_failed");
          }
          let responseText = "";
          if (typeof response.text === "function") {
            try {
              responseText = await response.text();
            } catch {
              responseText = "";
            }
          }
          const confirmedValue = input?.value.trim() || "";
          const speakerKey = form.dataset.speakerKey || "";
          const fallbackLabel = confirmedValue || speakerKey.replace(/^speaker_/i, "SPEAKER_");
          const confirmedLabel = speakerLabelFromResponse(responseText, speakerKey, fallbackLabel);
          replaceSpeakerNameInPlace(form, confirmedLabel, confirmedValue);
          if (submit) submit.disabled = false;
          const opener = Array.from(document.querySelectorAll("[aria-controls]"))
            .find((control) => control.getAttribute("aria-controls") === form.id);
          if (opener) {
            form.hidden = true;
            opener.setAttribute("aria-expanded", "false");
            opener.focus({ preventScroll: true });
            closeInlineSpeakerForm(form, opener);
          } else {
            submit?.focus({ preventScroll: true });
          }
        } catch {
          if (error) {
            error.textContent = speakerNameErrorText(failureStatus);
            error.hidden = false;
            if (error.id) input?.setAttribute("aria-describedby", error.id);
          }
          input?.setAttribute("aria-invalid", "true");
          if (submit) submit.disabled = false;
          input?.focus({ preventScroll: true });
        }
      });
    });
  };

  const speakerNameErrorText = (status) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (status === 422) return tr("speaker.err_invalid", "Имя не подошло: не больше 80 знаков, без символов < и >. Исправьте имя и попробуйте еще раз.");
    if (status === 409) return tr("speaker.err_deleting", "Встреча удаляется, поэтому имя сохранить нельзя.");
    return tr("speaker.err_save_failed", "Не удалось сохранить имя. Проверьте имя и попробуйте еще раз.");
  };

  let inlineSpeakerFormCounter = 0;

  // Окно имени прямо у реплики. Отправка идет тем же маршрутом, что и у формы
  // в списке спикеров: адрес и CSRF-защита те же, права проверяет сервер.
  const openInlineSpeakerRename = (button) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const turn = button.closest("[data-transcript-turn]");
    const action = button.dataset.speakerRenameAction || "";
    if (!turn || !action) return;
    const existing = turn.querySelector("[data-speaker-inline-form]");
    if (existing) {
      existing.querySelector("input[name='display_name']")?.focus({ preventScroll: true });
      return;
    }
    document.querySelectorAll("[data-speaker-inline-form]").forEach((other) => {
      other.querySelector("[data-speaker-name-cancel]")?.click();
    });
    inlineSpeakerFormCounter += 1;
    const formId = `speaker-inline-form-${inlineSpeakerFormCounter}`;
    const labelText = button.querySelector(".speaker-label")?.textContent?.trim() || "";
    const form = document.createElement("form");
    form.id = formId;
    form.className = "speaker-name-form speaker-inline-form";
    form.method = "post";
    form.action = action;
    form.setAttribute("data-speaker-name-form", "");
    form.setAttribute("data-speaker-inline-form", "");
    form.dataset.speakerKey = turn.dataset.speakerKey || "";
    if (csrfToken) {
      const token = document.createElement("input");
      token.type = "hidden";
      token.name = "csrf_token";
      token.value = csrfToken;
      form.append(token);
    }
    const label = document.createElement("label");
    label.className = "sr-only";
    label.htmlFor = `${formId}-name`;
    label.textContent = tr("speaker.name_for", "Имя для {label}", { label: labelText });
    const input = document.createElement("input");
    input.id = `${formId}-name`;
    input.name = "display_name";
    input.value = button.dataset.speakerNameValue || "";
    input.placeholder = tr("speaker.name_placeholder", "Имя спикера");
    input.maxLength = 80;
    input.autocomplete = "off";
    const save = document.createElement("button");
    save.type = "submit";
    save.className = "quiet";
    save.textContent = tr("common.save", "Сохранить");
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "quiet";
    cancel.setAttribute("data-speaker-name-cancel", "");
    cancel.textContent = tr("common.cancel", "Отмена");
    const error = document.createElement("span");
    error.className = "speaker-name-error";
    error.id = `${formId}-error`;
    error.setAttribute("data-speaker-name-error", "");
    error.setAttribute("role", "status");
    error.setAttribute("aria-live", "polite");
    error.hidden = true;
    form.append(label, input, save, cancel, error);
    turn.append(form);
    button.setAttribute("aria-controls", formId);
    button.setAttribute("aria-expanded", "true");
    initSpeakerNameForms();
    input.focus({ preventScroll: true });
    input.select();
  };

  // Окно у реплики после закрытия убираем: разметка расшифровки остается прежней.
  const closeInlineSpeakerForm = (form, opener) => {
    if (!form.hasAttribute("data-speaker-inline-form")) return;
    opener?.removeAttribute("aria-controls");
    form.remove();
  };

  const speakerLabelFromResponse = (responseText, speakerKey, fallback) => {
    if (!responseText || !speakerKey || typeof DOMParser === "undefined") return fallback;
    try {
      const parsed = new DOMParser().parseFromString(responseText, "text/html");
      const label = Array.from(parsed.querySelectorAll("[data-speaker-key]"))
        .filter((node) => node.dataset.speakerKey === speakerKey)
        .map((node) => node.querySelector(".timeline-label, .speaker-manager-name, .speaker-label, strong")?.textContent?.trim() || "")
        .find(Boolean);
      return label || fallback;
    } catch {
      return fallback;
    }
  };

  const replaceSpeakerNameInPlace = (form, displayLabel, confirmedValue) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const speakerKey = form.dataset.speakerKey || "";
    if (!speakerKey) return;
    const nodes = Array.from(document.querySelectorAll("[data-speaker-key]"))
      .filter((node) => node.dataset.speakerKey === speakerKey);
    nodes.forEach((node) => {
      const timelineLabel = node.querySelector?.(".timeline-label");
      if (timelineLabel) timelineLabel.textContent = displayLabel;
      const managerName = node.querySelector?.(".speaker-manager-name");
      if (managerName) {
        managerName.textContent = displayLabel;
        managerName.title = displayLabel;
      }
      const transcriptLabel = node.querySelector?.(".speaker-label");
      if (transcriptLabel) transcriptLabel.textContent = displayLabel;
      const simpleLabel = node.querySelector?.("strong");
      if (simpleLabel) simpleLabel.textContent = displayLabel;
      const timelineSpeaker = node.querySelector?.(".timeline-speaker");
      if (timelineSpeaker) timelineSpeaker.title = displayLabel;
      node.querySelectorAll?.("[data-speaker-initials]").forEach((initials) => { initials.textContent = displayLabel.slice(0, 1).toUpperCase(); });
      if (node.hasAttribute?.("data-playback-avatar")) {
        node.title = displayLabel;
        node.setAttribute("aria-label", tr("speaker.next_turn_aria", "Следующая реплика: {label}", { label: displayLabel }));
      }
      const listen = node.querySelector?.("[data-listen-speaker]");
      listen?.setAttribute("aria-label", tr("speaker.listen_aria", "Слушать: {label}", { label: displayLabel }));
      const track = node.querySelector?.("[data-timeline-track]");
      node.querySelector?.("[data-timeline-intervals]")?.setAttribute("aria-label", tr("speaker.intervals_aria", "Интервалы речи: {label}", { label: displayLabel }));
      if (track) track.setAttribute(
        "aria-label",
        tr("speaker.track_aria", "Дорожка {label}: стрелки перемещают позицию", { label: displayLabel }),
      );
      node.querySelectorAll?.("[data-lane-segment]").forEach((segment) => {
        const label = `${displayLabel} ${formatTime(Number(segment.dataset.startSeconds))}-${formatTime(Number(segment.dataset.endSeconds))}`;
        segment.title = label;
        segment.setAttribute("aria-label", label);
      });
      node.querySelectorAll?.("[data-speaker-rename-open]").forEach((opener) => { opener.dataset.speakerNameValue = confirmedValue; });
      const nameInput = node.querySelector?.("input[name='display_name']");
      if (nameInput) nameInput.value = confirmedValue;
      const label = node.querySelector?.("label[for]");
      if (label) label.textContent = tr("speaker.name_for", "Имя для {label}", { label: displayLabel });
    });
  };

  const initContentExport = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const dialog = document.querySelector("[data-content-export-dialog]");
    const form = dialog?.querySelector("[data-content-export-form]");
    if (!dialog || !form || dialog.dataset.contentExportReady === "true") return;
    dialog.dataset.contentExportReady = "true";
    const main = form.closest(".detail-page-main");
    const directCopy = main?.querySelector("[data-detail-copy]");
    const directStatus = main?.querySelector("[data-detail-copy-status]");
    const scope = form.querySelector("[data-export-scope]");
    const format = form.querySelector("[data-export-format]");
    const title = dialog.querySelector("[data-export-dialog-title]");
    const status = form.querySelector("[data-export-status]");
    const submit = form.querySelector("[data-export-submit]");
    const copy = form.querySelector("[data-export-copy]");
    const speakers = form.querySelector("input[name='include_speaker_labels']");
    const timestamps = form.querySelector("input[name='include_timestamps']");
    const scopePills = form.querySelector?.("[data-export-scope-pills]") || null;
    const formatPills = form.querySelector?.("[data-export-format-pills]") || null;
    const optionsRow = form.querySelector?.("[data-export-options-row]") || null;
    if (scopePills?.querySelectorAll) {
      scope?.setAttribute?.("tabindex", "-1");
      format?.setAttribute?.("tabindex", "-1");
    }
    const pillFormatMeta = [
      ["txt", tr("export.format.text_short", "Текст"), ".txt"],
      ["md", "Markdown", ".md"],
      ["srt", tr("export.format.subtitles_short", "Субтитры"), ".srt"],
      ["vtt", "WebVTT", ".vtt"],
      ["json", "JSON", ".json"],
      ["csv", "CSV", ".csv"],
      ["xlsx", "Excel", ".xlsx"]
    ];
    const formatGroups = [
      [tr("export.group.text", "Текст"), [["txt", tr("export.format.txt", "Текст (.txt)")], ["md", "Markdown (.md)"]]],
      [tr("export.group.tables", "Таблицы"), [["csv", tr("export.format.csv", "Таблица CSV (.csv)")], ["xlsx", "Excel (.xlsx)"]]],
      [tr("export.group.data", "Данные"), [["json", "JSON (.json)"]]],
      [tr("export.group.subtitles", "Субтитры"), [["srt", tr("export.format.srt", "Субтитры (.srt)")], ["vtt", "WebVTT (.vtt)"]]]
    ];
    let returnFocus = null;
    let submitting = false;

    const setStatus = (message, state = "", target = status) => {
      if (!target?.isConnected) return;
      target.textContent = message;
      target.dataset.state = state;
    };
    const detailScope = () => main?.querySelector('[data-detail-tab][aria-selected="true"]')?.dataset.detailTab === "outcomes" ? "summary" : "transcript";
    const available = (selectedScope, requestedFormat) => {
      const option = Array.from(scope?.options || []).find((item) => item.value === selectedScope);
      const key = "exportFormats" + selectedScope.charAt(0).toUpperCase() + selectedScope.slice(1);
      return form.isConnected
        && main?.dataset.processingReplacementActive !== "true"
        && !!option && !option.disabled
        && (form.dataset[key] || "").split(",").includes(requestedFormat);
    };
    const directCopyLabel = directCopy?.querySelector("[data-detail-copy-label]") || null;
    const directCopyIcon = directCopy?.querySelector("[data-detail-copy-icon]") || null;
    const directCopyCheck = directCopy?.querySelector("[data-detail-copy-check]") || null;
    let copyResetTimer = null;
    const clearCopiedFeedback = () => {
      if (copyResetTimer) {
        clearTimeout(copyResetTimer);
        copyResetTimer = null;
      }
      if (directCopy?.dataset) delete directCopy.dataset.copyState;
      if (directCopyIcon) directCopyIcon.hidden = false;
      if (directCopyCheck) directCopyCheck.hidden = true;
    };
    const syncScopePills = () => {
      if (!scopePills?.querySelectorAll || !scope) return;
      scopePills.querySelectorAll("[data-export-scope-pill]").forEach((pill) => {
        const value = pill.dataset.exportScopePill || "";
        const opt = Array.from(scope.options || []).find((item) => item.value === value);
        const active = scope.value === value;
        pill.disabled = submitting || !opt || opt.disabled || main?.dataset.processingReplacementActive === "true";
        pill.classList.toggle("is-active", active);
        pill.setAttribute("aria-pressed", active ? "true" : "false");
      });
    };
    const syncFormatPills = () => {
      if (!formatPills?.querySelectorAll || !format) return;
      formatPills.querySelectorAll("[data-export-format-pill]").forEach((pill) => {
        const active = format.value === pill.dataset.exportFormatPill;
        pill.disabled = submitting;
        pill.classList.toggle("is-active", active);
        pill.setAttribute("aria-pressed", active ? "true" : "false");
      });
    };
    const syncAvailability = () => {
      if (submit) submit.disabled = submitting || !available(scope?.value || "", format?.value);
      if (copy) copy.disabled = submitting || !available(scope?.value || "", "txt");
      syncScopePills();
      syncFormatPills();
      if (directCopy) {
        const allowed = available(detailScope(), "txt");
        directCopy.hidden = false;
        directCopy.disabled = submitting || !allowed;
        directCopy.setAttribute("aria-busy", submitting ? "true" : "false");
        const copyLabel = detailScope() === "summary"
          ? tr("export.copy_summary", "Копировать итоги")
          : tr("export.copy_transcript", "Копировать расшифровку");
        directCopy.title = copyLabel;
        directCopy.setAttribute("aria-label", copyLabel);
        if (directCopyLabel) {
          const isCopied = directCopy.dataset?.copyState === "copied" && allowed && !submitting;
          directCopyLabel.textContent = isCopied ? tr("common.copied", "Скопировано") : tr("common.copy", "Копировать");
          if (directCopyIcon) directCopyIcon.hidden = isCopied;
          if (directCopyCheck) directCopyCheck.hidden = !isCopied;
        } else {
          directCopy.textContent = copyLabel;
        }
        if (!allowed && !submitting) {
          clearCopiedFeedback();
          setStatus(tr("export.tab_copy_unavailable", "Содержимое этой вкладки пока недоступно для копирования."), "unavailable", directStatus);
        } else if (directStatus?.dataset.state === "unavailable") setStatus("", "", directStatus);
      }
    };
    main?.addEventListener("detail-tab-change", () => {
      clearCopiedFeedback();
      syncAvailability();
    });
    form.addEventListener("export-availability-change", syncAvailability);
    const updateOptions = () => {
      if (!scope || !format) return;
      const machineFormat = ["csv", "xlsx", "json"].includes(format.value);
      const fixedTiming = machineFormat || format.value === "srt" || format.value === "vtt";
      if (speakers) {
        if (machineFormat) speakers.checked = true;
        speakers.disabled = machineFormat;
      }
      if (timestamps) {
        if (fixedTiming) timestamps.checked = true;
        timestamps.disabled = fixedTiming;
      }
      if (optionsRow && "hidden" in optionsRow) {
        optionsRow.hidden = scope.value === "summary" || fixedTiming;
      }
      syncAvailability();
    };
    const renderFormatPills = (values) => {
      if (!formatPills?.replaceChildren || !format || typeof document === "undefined") return;
      const buttons = pillFormatMeta
        .filter(([value]) => values.includes(value))
        .map(([value, shortLabel, extLabel]) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "content-export-format-pill" + (format.value === value ? " is-active" : "");
          btn.dataset.exportFormatPill = value;
          btn.setAttribute("aria-pressed", format.value === value ? "true" : "false");
          const strong = document.createElement("strong");
          strong.textContent = shortLabel;
          const ext = document.createElement("span");
          ext.textContent = extLabel;
          btn.append(strong, ext);
          btn.addEventListener("click", () => {
            if (submitting || format.value === value) return;
            format.value = value;
            setStatus("");
            updateOptions();
          });
          return btn;
        });
      formatPills.replaceChildren(...buttons);
    };
    const updateFormats = () => {
      if (!scope || !format) return;
      const key = "exportFormats" + scope.value.charAt(0).toUpperCase() + scope.value.slice(1);
      const values = (form.dataset[key] || "").split(",").filter(Boolean);
      const previous = format.value;
      const groups = formatGroups.map(([label, groupValues]) => {
        const available = groupValues.filter(([value]) => values.includes(value));
        if (!available.length) return null;
        const group = document.createElement("optgroup");
        group.label = label;
        group.append(...available.map(([value, text]) => {
          const option = document.createElement("option");
          option.value = value;
          option.textContent = text;
          return option;
        }));
        return group;
      }).filter(Boolean);
      format.replaceChildren(...groups);
      if (values.includes(previous)) format.value = previous;
      renderFormatPills(values);
      setStatus("");
      updateOptions();
    };
    scopePills?.querySelectorAll?.("[data-export-scope-pill]").forEach((pill) => {
      pill.addEventListener("click", () => {
        const nextScope = pill.dataset.exportScopePill || "";
        if (submitting || !scope || !nextScope || scope.value === nextScope) return;
        const opt = Array.from(scope.options || []).find((item) => item.value === nextScope);
        if (!opt || opt.disabled) return;
        scope.value = nextScope;
        updateFormats();
      });
    });
    const close = () => {
      if (submitting) return;
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      restoreMeetingActionFocus(returnFocus);
      returnFocus = null;
    };
    const open = (trigger) => {
      returnFocus = trigger;
      const preferredScope = detailScope();
      const preferredOption = Array.from(scope?.options || []).find((item) => item.value === preferredScope);
      if (scope && preferredOption && !preferredOption.disabled && scope.value !== preferredScope) {
        scope.value = preferredScope;
        updateFormats();
      }
      setStatus("");
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      title?.focus({ preventScroll: true });
    };
    document.querySelectorAll("[data-export-dialog-open]").forEach((button) => {
      button.addEventListener("click", () => {
        // Opened from the sharing dialog: focus returns to the control the person came from.
        const origin = button.exportReturnFocus;
        button.exportReturnFocus = null;
        open(origin instanceof HTMLElement ? origin : button);
      });
    });
    dialog.querySelectorAll("[data-export-dialog-close], [data-export-dialog-cancel]").forEach(
      (button) => button.addEventListener("click", (event) => {
        event.preventDefault();
        close();
      })
    );
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      close();
    });
    closeOnBackdropClick(dialog, () => close());
    dialog.addEventListener("keydown", (event) => trapModalFocus(dialog, event));
    scope?.addEventListener("change", updateFormats);
    format?.addEventListener("change", updateOptions);
    updateFormats();

    const include = (name) => form.querySelector("input[name='" + name + "']")?.checked === true;
    const buildPayload = (requestedFormat = format?.value, selectedScope = scope?.value || "transcript") => {
      return {
        content_scope: selectedScope,
        format: requestedFormat,
        processing_result_id: form.dataset.processingResultId,
        outcome_set_id: selectedScope === "transcript" ? null : (form.dataset.outcomeSetId || null),
        include_speaker_labels: include("include_speaker_labels"),
        include_timestamps: include("include_timestamps"),
        include_evidence: false
      };
    };
    const requestExport = async (requestedFormat = format?.value, selectedScope = scope?.value || "transcript") => {
      if (!available(selectedScope, requestedFormat)) throw new Error("export_unavailable");
      const token = form.dataset.csrfToken || csrfToken;
      const response = await fetch(form.dataset.endpoint, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { "X-CSRF-Token": token } : {})
        },
        body: JSON.stringify(buildPayload(requestedFormat, selectedScope))
      });
      if (await recoverMeetingDetailFromResponse(response)) return null;
      if (!response.ok) {
        const problem = await response.json().catch(() => ({}));
        throw new Error(problem.code || "export_failed");
      }
      return response;
    };
    const setBusy = (busy) => {
      submitting = busy;
      syncAvailability();
      if (busy) dialog.setAttribute("aria-busy", "true");
      else dialog.removeAttribute("aria-busy");
    };
    const errorMessage = (code) => ({
      export_revision_stale: tr("export.err.revision_stale", "Данные изменились. Закройте окно, обновите встречу и повторите."),
      meeting_deletion_active: tr("export.err.meeting_deleting", "Экспорт недоступен: встреча удаляется."),
      meeting_not_found: tr("export.err.access_changed", "Доступ к встрече изменился. Обновите страницу."),
      export_policy_denied: tr("export.err.policy_denied", "Права на эту часть встречи изменились. Обновите страницу."),
      export_unavailable: tr("export.err.unavailable", "Эта часть встречи сейчас недоступна: она еще не готова или закрыта правами доступа."),
      subtitle_timing_unavailable: tr("export.err.subtitle_timing", "Не удалось подготовить субтитры: у одного из фрагментов нет корректного времени. Выберите другой формат, чтобы сохранить весь текст."),
      export_generation_failed: tr("export.err.generation_failed", "Не удалось собрать файл. Повторите экспорт."),
      audit_unavailable: tr("export.err.audit_unavailable", "Экспорт остановлен: не удалось записать его в журнал действий. Повторите позже."),
      unsupported_export_combination: tr("export.err.unsupported_combo", "Выберите совместимый формат."),
      clipboard_unavailable: tr("export.err.clipboard_unavailable", "Не удалось скопировать текст. Используйте скачивание TXT.")
    }[code] || tr("export.err.generic", "Не удалось подготовить файл. Попробуйте еще раз."));

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submitting || !scope || !format || !submit) return;
      const selectedScope = scope.value;
      const selectedFormat = format.value;
      if (!available(selectedScope, selectedFormat)) return;
      setBusy(true);
      setStatus(tr("export.preparing_file", "Готовим файл…"), "progress");
      try {
        const response = await requestExport(selectedFormat, selectedScope);
        if (!response) return;
        const blob = await response.blob();
        if (!submit.isConnected || !available(selectedScope, selectedFormat)) throw new Error("export_unavailable");
        const disposition = response.headers.get("Content-Disposition") || "";
        const utf8Match = disposition.match(/filename\*\s*=\s*UTF-8''([^;\s"]+)/i);
        let decodedFilename = "";
        if (utf8Match?.[1]) {
          try { decodedFilename = decodeURIComponent(utf8Match[1]); } catch {}
        }
        const filename = decodedFilename || disposition.match(/filename="([^"]+)"/)?.[1] || "graf-export." + selectedFormat;
        const href = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = href;
        link.download = filename;
        link.hidden = true;
        document.body.append(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(href), 60000);
        setStatus(
          form.dataset.exportDelivery === "save"
            ? tr("export.file_ready_to_save", "Файл готов к сохранению.")
            : tr("export.download_started", "Скачивание началось."),
          "success"
        );
        setBusy(false);
        if (form.closest("dialog") === dialog) close();
        else if (form.closest("dialog[open]")) submit.focus({ preventScroll: true });
      } catch (error) {
        const code = error instanceof Error ? error.message : "export_failed";
        setStatus(errorMessage(code), "error");
        setBusy(false);
        if (submit.isConnected && !submit.disabled && form.closest("dialog[open]")) submit.focus({ preventScroll: true });
      } finally {
        setBusy(false);
      }
    });
    const copyText = async (trigger, selectedScope) => {
      if (submitting || !trigger.isConnected || !available(selectedScope, "txt")) return;
      const feedback = trigger === directCopy ? directStatus : status;
      setBusy(true);
      setStatus(tr("export.preparing_copy", "Готовим текст для копирования…"), "progress", feedback);
      try {
        const response = await requestExport("txt", selectedScope);
        if (!response) return;
        let text = await response.text();
        if (selectedScope === "summary" && main?.dataset?.viralCopyFooter !== "false") {
          let footerUrl = main?.dataset?.viralReferralUrl?.trim() || "";
          if (!footerUrl.includes("/r/")) {
            try {
              const csrfMeta = document.querySelector('meta[name="csrf-token"]')?.content || "";
              const refResp = await fetch("/api/v1/cabinet/summary-sharing/referral-url", {
                method: "POST",
                credentials: "same-origin",
                headers: csrfMeta ? { "X-CSRF-Token": csrfMeta } : {},
              });
              if (refResp.ok) {
                const refJson = await refResp.json();
                if (refJson?.referral_url) {
                  footerUrl = String(refJson.referral_url).trim();
                  if (main?.dataset) main.dataset.viralReferralUrl = footerUrl;
                }
              }
            } catch (_) {}
          }
          const rawOrigin = window?.location?.origin || "";
          const origin = rawOrigin && rawOrigin !== "null" ? rawOrigin : "";
          if (!footerUrl && origin) footerUrl = `${origin}/`;
          if (footerUrl) {
            text = `${text.trimEnd()}\n\n${tr("export.viral_footer", "— Итоги подготовлены в GRAF: {url}", { url: footerUrl })}`;
          }
        }
        if (!trigger.isConnected || !available(selectedScope, "txt")) throw new Error("export_unavailable");
        await (typeof writeClipboardText === "function"
          ? writeClipboardText(text)
          : (async () => {
              if (!navigator.clipboard?.writeText) throw new Error("clipboard_unavailable");
              await navigator.clipboard.writeText(text);
            })());
        setStatus(tr("export.text_copied", "Текст скопирован."), "success", feedback);
        if (trigger === directCopy && directCopyLabel) {
          if (copyResetTimer) clearTimeout(copyResetTimer);
          directCopy.dataset.copyState = "copied";
          copyResetTimer = setTimeout(() => {
            copyResetTimer = null;
            if (!directCopy.isConnected) return;
            delete directCopy.dataset.copyState;
            syncAvailability();
          }, 2000);
          copyResetTimer?.unref?.();
        }
      } catch (error) {
        const code = error instanceof Error ? error.message : "export_failed";
        setStatus(errorMessage(code), "error", feedback);
      } finally {
        setBusy(false);
      }
    };
    copy?.addEventListener("click", () => copyText(copy, scope?.value || "transcript"));
    directCopy?.addEventListener("click", () => copyText(directCopy, detailScope()));
    syncAvailability();
  };

  const initMeetingDeleteDialog = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const dialog = document.querySelector("[data-meeting-delete-dialog]");
    const opener = document.querySelector("[data-meeting-delete-dialog-open]");
    if (!dialog || !opener || dialog.dataset.ready === "true") return;
    dialog.dataset.ready = "true";
    dialog.querySelector("form")?.addEventListener("submit", async event => {
      if (!supportsRecordingDeletionBridge() || !window.webkit?.messageHandlers?.grafLocalRecording) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const detail = document.querySelector("main[data-meeting-id]");
      if (!detail) return;
      const submit = dialog.querySelector('[type="submit"]');
      if (submit?.disabled) return;
      if (submit) submit.disabled = true;
      const result = await requestNativeDeletion([detail]);
      if (result.saved && (result.accepted || result.pending)) {
        detail.querySelectorAll("audio, video").forEach(player => { player.pause(); player.removeAttribute("src"); player.load(); });
        location.assign("/desktop/meetings");
      } else {
        if (submit) submit.disabled = false;
        let error = dialog.querySelector('[data-native-delete-error]');
        if (!error) { error = document.createElement("p"); error.dataset.nativeDeleteError = ""; error.setAttribute("role","alert"); dialog.append(error); }
        error.textContent = result.rejected
          ? tr("detail.delete_no_permission", "Нет права удалить запись.")
          : result.unknown
          ? tr("detail.delete_app_timeout", "Ответ приложения пока не получен. Проверьте раздел «Удаления».")
          : tr("list.delete_save_failed", "Не удалось сохранить запрос удаления. Повторите попытку.");
      }
    }, true);
    let returnFocus = null;
    const close = () => {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      restoreMeetingActionFocus(returnFocus);
      returnFocus = null;
    };
    opener.addEventListener("click", () => {
      returnFocus = opener;
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      dialog.querySelector("[data-meeting-delete-dialog-title]")?.focus({ preventScroll: true });
    });
    dialog.querySelector("[data-meeting-delete-dialog-cancel]")?.addEventListener("click", close);
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      close();
    });
    closeOnBackdropClick(dialog, () => close());
    dialog.addEventListener("keydown", (event) => trapModalFocus(dialog, event, { cycleAll: true }));
  };

  const initMeetingDetailQuickTools = () => {
    document.querySelectorAll("[data-detail-quick-link]").forEach((button) => {
      if (button.dataset.quickLinkReady === "true") return;
      button.dataset.quickLinkReady = "true";
      let resetTimer = null;
      button.addEventListener("click", async () => {
        if (button.disabled) return;
        const path = button.dataset.quickLinkPath || window.location.pathname;
        const href = new URL(path, window.location.origin).href;
        const status = button.closest(".action-row")?.querySelector("[data-detail-quick-link-status]");
        const linkIcon = button.querySelector("[data-quick-link-icon]");
        const checkIcon = button.querySelector("[data-quick-link-check]");
        try {
          await writeClipboardText(href);
          if (resetTimer) clearTimeout(resetTimer);
          button.dataset.copyState = "copied";
          if (linkIcon) linkIcon.hidden = true;
          if (checkIcon) checkIcon.hidden = false;
          if (status) status.textContent = tr("detail.link_copied", "Ссылка на встречу скопирована.");
          resetTimer = setTimeout(() => {
            resetTimer = null;
            if (!button.isConnected) return;
            delete button.dataset.copyState;
            if (linkIcon) linkIcon.hidden = false;
            if (checkIcon) checkIcon.hidden = true;
          }, 2000);
          resetTimer?.unref?.();
        } catch {
          if (status) status.textContent = tr("detail.link_copy_failed", "Не удалось скопировать ссылку.");
        }
      });
    });

    const openTranscriptFind = () => {
      const main = document.querySelector(".detail-page-main");
      const transcript = main?.querySelector("[data-playback-transcript]");
      const input = main?.querySelector("[data-transcript-search-input]");
      if (!main || !input || !transcript || transcript.hidden) return false;
      const recordingTab = main.querySelector('[data-detail-tab="recording"]');
      if (recordingTab && recordingTab.getAttribute("aria-selected") !== "true") {
        activateDetailTab("recording", { focusPanel: false });
      }
      const form = input.closest("[data-transcript-search]");
      if (form) form.hidden = false;
      input.focus({ preventScroll: true });
      input.select?.();
      return true;
    };

    document.querySelectorAll("[data-detail-find-open]").forEach((button) => {
      if (button.dataset.findOpenReady === "true") return;
      button.dataset.findOpenReady = "true";
      const main = document.querySelector(".detail-page-main");
      const transcript = main?.querySelector("[data-playback-transcript]");
      if (!transcript || transcript.hidden) button.hidden = true;
      button.addEventListener("click", () => {
        openTranscriptFind();
      });
    });

    if (document.body.dataset.detailFindShortcutReady !== "true") {
      document.body.dataset.detailFindShortcutReady = "true";
      document.addEventListener("keydown", (event) => {
        if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === "f") {
          if (document.querySelector("dialog[open]")) return;
          if (openTranscriptFind()) event.preventDefault();
        }
      });
    }
  };

  const writeClipboardText = async (value) => {
    if (!value) throw new Error("clipboard_empty");
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(value);
        return;
      } catch {
        // Fall through to the native textarea fallback when permissions deny
        // clipboard access (common in embedded or non-secure contexts).
      }
    }
    if (!document?.body || typeof document.execCommand !== "function") throw new Error("clipboard_unavailable");
    const fallback = document.createElement("textarea");
    fallback.value = value;
    fallback.setAttribute("readonly", "true");
    fallback.style.position = "fixed";
    fallback.style.top = "0";
    fallback.style.left = "0";
    fallback.style.opacity = "0";
    const focused = document.activeElement;
    let lastModalDialog = null;
    try {
      const modalDialogs = typeof document.querySelectorAll === "function"
        ? document.querySelectorAll("dialog[open]:modal")
        : null;
      if (modalDialogs?.length) lastModalDialog = modalDialogs[modalDialogs.length - 1];
    } catch (_) { /* Selector fallback for lightweight DOM mocks */ }
    const focusedDialog = focused && typeof focused.closest === "function" ? focused.closest("dialog[open]") : null;
    let focusedModal = null;
    try {
      focusedModal = focused && typeof focused.closest === "function" ? focused.closest("dialog[open]:modal") : null;
    } catch (_) {
      focusedModal = focusedDialog;
    }
    const container = focusedModal || lastModalDialog || focusedDialog || document.body;
    container.append(fallback);
    fallback.select();
    try {
      if (!document.execCommand("copy")) throw new Error("clipboard_unavailable");
    } finally {
      fallback.remove();
      if (focused?.isConnected) {
        focused.focus({ preventScroll: true });
      }
    }
  };

  const initBillingCopyControls = () => {
    document.querySelectorAll("[data-copy-value], [data-copy-target]").forEach((button) => {
      if (button.dataset.copyReady === "true") return;
      button.dataset.copyReady = "true";
      const originalLabel = button.textContent;
      let resetTimer = null;
      button.addEventListener("click", async () => {
        const targetId = button.dataset.copyTarget;
        const target = targetId ? document.getElementById(targetId) : null;
        const value = targetId ? target?.value || target?.textContent?.trim() : button.dataset.copyValue;
        let status = button.parentElement?.querySelector("[data-copy-status]");
        if (!status) {
          status = document.createElement("span");
          status.dataset.copyStatus = "true";
          status.setAttribute("role", "status");
          status.setAttribute("aria-live", "polite");
          if (button.closest(".agent-cmd-bar")) status.className = "sr-only";
          button.parentElement?.append(status);
        }
        try {
          await writeClipboardText(value);
          status.textContent = tr("billing.copied", "Скопировано.");
          if (button.closest(".agent-cmd-bar")) {
            status.className = "sr-only";
            if (resetTimer) window.clearTimeout(resetTimer);
            button.textContent = `✓ ${tr("billing.copied_short", "Скопировано")}`;
            button.dataset.copied = "true";
            resetTimer = window.setTimeout(() => {
              button.textContent = originalLabel;
              delete button.dataset.copied;
            }, 2000);
          }
        } catch {
          status.textContent = tr("billing.copy_failed", "Не удалось скопировать. Выделите текст вручную.");
          if (button.closest(".agent-cmd-bar")) {
            status.className = "agent-copy-error";
          }
        }
      });
      button.hidden = false;
    });
  };

  let meetingTitleEditor = null;
  let meetingTitleHeaderObserver = null;
  const titleEditorActive = () => meetingTitleEditor?.active() || false;

  const initMeetingTitleEditor = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const form = document.querySelector("[data-meeting-title-form]");
    if (form?.dataset.ready === "true") return;
    meetingTitleHeaderObserver?.disconnect();
    const header = document.querySelector("[data-meeting-detail-header]");
    if (!header) return;
    const detail = header.closest("[data-meeting-id]");
    const headerObserver = new ResizeObserver(() => {
      if (!header.isConnected) { headerObserver.disconnect(); return; }
      header.classList.toggle("meeting-title-header-scrolls", header.offsetHeight > detail.clientHeight / 2);
    });
    headerObserver.observe(header);
    headerObserver.observe(detail);
    meetingTitleHeaderObserver = headerObserver;
    if (!form) return;
    form.dataset.ready = "true";
    const input = form.querySelector("[data-meeting-title-input]");
    const display = form.querySelector("[data-meeting-title-open]");
    const version = form.elements.expected_version;
    const error = form.querySelector("#meeting-title-error");
    const status = form.querySelector("[data-meeting-title-status]");
    let confirmed = form.dataset.confirmedTitle;
    let editing = !error.hidden;
    let pending = null;
    let uncertain = false;
    let terminal = false;
    let needsExplicitRetry = editing;
    const current = () => form.isConnected && detail === document.querySelector("#cabinet-main");
    const dirty = () => input.value.trim() !== confirmed;
    const showError = (message) => {
      error.textContent = message;
      error.hidden = !message;
      input.setAttribute("aria-invalid", String(Boolean(message)));
    };
    const showEditor = (open, focus = false) => {
      editing = open;
      input.hidden = !open;
      display.hidden = open;
      if (focus) (open ? input : display).focus({ preventScroll: true });
      if (open && focus) input.select();
    };
    const accept = (title, token) => {
      confirmed = title;
      form.dataset.confirmedTitle = title;
      version.value = token;
      input.value = title;
      display.textContent = title;
      display.setAttribute("aria-label", tr("title.rename_aria", "Переименовать встречу: {title}", { title }));
      document.title = `${title} - GRAF`;
      uncertain = false;
      needsExplicitRetry = false;
      showError("");
      clearMeetingHistoryCache();
    };
    const recover = async (response, code = "") => {
      if (!current()) return true;
      if (code === "meeting_deletion_active") {
        terminal = true;
        renderMeetingDetailRecovery(detail, "unavailable");
        return true;
      }
      if (await recoverMeetingDetailFromResponse(response)) {
        terminal = true;
        return true;
      }
      if ([401, 403, 404, 410].includes(response.status)) {
        terminal = true;
        input.readOnly = true;
        showError(tr("title.session_expired", "Сессия страницы устарела. Обновите страницу."));
        return true;
      }
      return false;
    };
    const finish = () => {
      if (!current()) return;
      input.readOnly = terminal;
      form.removeAttribute("aria-busy");
      pending = null;
    };
    const save = (explicit = false) => {
      if (terminal || !current()) return Promise.resolve(true);
      if (pending) return pending;
      if (needsExplicitRetry && !explicit) return Promise.resolve(false);
      if (!dirty() && !uncertain) {
        showError("");
        showEditor(false, document.activeElement === input);
        return Promise.resolve(true);
      }
      if (!input.value.trim() || Array.from(input.value.trim()).length > 500) {
        showError(!input.value.trim()
          ? tr("title.empty_error", "Введите название встречи")
          : tr("title.too_long_error", "Название должно содержать не больше 500 символов"));
        needsExplicitRetry = true;
        return Promise.resolve(false);
      }
      input.readOnly = true;
      form.setAttribute("aria-busy", "true");
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 15000);
      pending = (async () => {
        try {
          const response = await fetch(form.action, {
            method: "POST", body: new FormData(form), credentials: "same-origin",
            headers: { Accept: "application/json", "X-CSRF-Token": csrfToken }, signal: controller.signal,
          });
          if (!current()) return false;
          const data = await response.clone().json().catch(() => ({}));
          if (await recover(response, data.code)) return terminal;
          if (!current()) return false;
          if (!response.ok) {
            needsExplicitRetry = true;
            if (data.code === "meeting_title_conflict" && typeof data.title_version === "string") {
              confirmed = data.title;
              version.value = data.title_version;
              uncertain = false;
              showError(tr("title.conflict_current", "{message}. Текущее название: {title}", { message: data.message, title: data.title }));
            } else {
              uncertain = response.status >= 500;
              showError(data.message || tr("title.save_uncertain", "Не удалось подтвердить сохранение. Нажмите Enter, чтобы повторить, или Esc, чтобы проверить название."));
            }
            return false;
          }
          if (data.meeting_id !== detail.dataset.meetingId || typeof data.title !== "string" || !data.title_version) throw new Error("Unexpected title response");
          const focus = document.activeElement === input;
          accept(data.title, data.title_version);
          showEditor(false, focus);
          status.textContent = tr("title.saved", "Название сохранено");
          return true;
        } catch {
          if (current()) {
            uncertain = true;
            needsExplicitRetry = true;
            showError(tr("title.save_uncertain", "Не удалось подтвердить сохранение. Нажмите Enter, чтобы повторить, или Esc, чтобы проверить название."));
          }
          return false;
        } finally {
          window.clearTimeout(timer);
          finish();
        }
      })();
      return pending;
    };
    const cancel = async () => {
      if (pending || terminal) return;
      if (!uncertain) {
        accept(confirmed, version.value);
        showEditor(false, true);
        return;
      }
      // After an ambiguous response only the server can confirm the current name.
      input.readOnly = true;
      form.setAttribute("aria-busy", "true");
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 15000);
      pending = (async () => {
        try {
          const response = await fetch(form.action.replace(/\/title$/, ""), {
            credentials: "same-origin", cache: "no-store", signal: controller.signal,
            headers: { "HX-Request": "true" },
          });
          if (await recover(response)) return;
          if (!response.ok) throw new Error("Title refresh failed");
          const page = new DOMParser().parseFromString(await response.text(), "text/html");
          const fresh = page.querySelector("[data-meeting-title-form]");
          if (!fresh || fresh.closest("[data-meeting-id]")?.dataset.meetingId !== detail.dataset.meetingId) throw new Error("Missing title");
          if (!current()) return;
          accept(fresh.dataset.confirmedTitle, fresh.elements.expected_version.value);
          showEditor(false, true);
        } catch {
          if (current()) showError(tr("title.check_failed", "Не удалось проверить название. Проверьте соединение и нажмите Esc еще раз."));
        } finally {
          window.clearTimeout(timer);
          finish();
        }
      })();
      await pending;
    };
    display.addEventListener("click", () => showEditor(true, true));
    form.addEventListener("submit", (event) => { event.preventDefault(); void save(true); });
    input.addEventListener("keydown", (event) => {
      if (event.isComposing || event.keyCode === 229) return;
      if (event.key === "Escape") { event.preventDefault(); void cancel(); }
      if (event.key === "Enter") { event.preventDefault(); void save(true); }
    });
    input.addEventListener("blur", () => { if (editing) void save(); });
    input.addEventListener("paste", (event) => {
      if (/[\x00-\x1f\x7f-\x9f\u2028\u2029]/.test(event.clipboardData?.getData("text") || "")) {
        event.preventDefault();
        showError(tr("title.single_line_error", "Название должно быть одной строкой"));
      }
    });
    showEditor(editing);
    meetingTitleEditor = {
      refreshDetail: (nextDetail) => {
        const nextForm = nextDetail.querySelector("[data-meeting-title-form]");
        if (!current() || !nextForm || nextDetail.dataset.meetingId !== detail.dataset.meetingId
          || nextForm.getAttribute("action") !== form.getAttribute("action")) return false;
        const ancestors = [];
        let node = form, nextNode = nextForm;
        while (node !== detail && nextNode !== nextDetail) {
          if (node.parentElement.tagName !== nextNode.parentElement.tagName) return false;
          ancestors.push([node, nextNode]);
          node = node.parentElement; nextNode = nextNode.parentElement;
        }
        if (node !== detail || nextNode !== nextDetail) return false;
        // Keep the editor and its captured main/header connected: detaching would blur/save.
        for (const [kept, incoming] of ancestors) {
          const parent = kept.parentElement, nextParent = incoming.parentElement;
          while (kept.previousSibling) kept.previousSibling.remove();
          while (kept.nextSibling) kept.nextSibling.remove();
          const siblings = Array.from(nextParent.childNodes), index = siblings.indexOf(incoming);
          kept.before(...siblings.slice(0, index));
          kept.after(...siblings.slice(index + 1));
          for (const attribute of Array.from(parent.attributes)) parent.removeAttribute(attribute.name);
          for (const attribute of nextParent.attributes) parent.setAttribute(attribute.name, attribute.value);
        }
        return true;
      },
      active: () => current() && !terminal && (editing || Boolean(pending)),
      blocksNavigation: () => current() && !terminal && (dirty() || uncertain || Boolean(pending)),
      save,
      focus: () => input.focus({ preventScroll: true }),
    };
  };

  document.addEventListener("click", (event) => {
    const editor = meetingTitleEditor;
    const link = event.target.closest?.("a[href]");
    if (!editor?.blocksNavigation() || !link || event.defaultPrevented || event.button !== 0
      || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey
      || link.hasAttribute("download") || (link.target && link.target !== "_self")) return;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin || (url.pathname === location.pathname && url.search === location.search && url.hash)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    void editor.save().then((saved) => {
      if (saved) location.assign(url.href);
      else editor.focus();
    });
  }, true);
  document.addEventListener("htmx:confirm", (event) => {
    const editor = meetingTitleEditor;
    const target = event.detail?.target;
    const form = document.querySelector("[data-meeting-title-form]");
    if (!editor?.blocksNavigation() || !form || !target?.contains?.(form)) return;
    event.preventDefault();
    void editor.save().then((saved) => {
      if (saved) event.detail.issueRequest(true);
      else editor.focus();
    });
  });
  document.addEventListener("htmx:beforeRequest", (event) => {
    const form = document.querySelector("[data-meeting-title-form]");
    if (form && event.detail?.target?.contains?.(form)) {
      event.detail.xhr.grafTitleVersion = form.elements.expected_version.value;
    }
  });
  document.addEventListener("htmx:beforeSwap", (event) => {
    const form = document.querySelector("[data-meeting-title-form]");
    if (!form || !event.detail?.target?.contains?.(form)) return;
    const requestedVersion = event.detail.xhr?.grafTitleVersion;
    if (titleEditorActive() || (requestedVersion && requestedVersion !== form.elements.expected_version.value)) {
      event.detail.shouldSwap = false;
    }
  });
  window.addEventListener("beforeunload", (event) => {
    if (!meetingTitleEditor?.blocksNavigation()) return;
    event.preventDefault();
    event.returnValue = "";
  });

  const onboardingBridgeState = {
    nonce: "",
    platform: window.GRAFDesktopPlatform === "windows" ? "windows" : "macos",
    permissionsReady: false,
    microphoneReady: false,
    systemAudioReady: false,
    autoStartEnabled: false,
    appDisplayName: "GRAF",
  };
  let desktopBrowserAuthNonce = "";
  let lastDesktopOAuthTrigger = null;

  const sendOnboardingBridge = (action, extra = {}) => {
    const handler = window.webkit?.messageHandlers?.grafOnboarding;
    if (!handler || typeof handler.postMessage !== "function" || !onboardingBridgeState.nonce) {
      return false;
    }
    handler.postMessage({
      version: 1,
      nonce: onboardingBridgeState.nonce,
      action,
      ...extra,
    });
    return true;
  };

  const applyOnboardingBridgeToQuickstart = () => {
    const card = document.querySelector("[data-onboarding-quickstart]");
    if (!card || card.dataset.onboardingEmbedded !== "true") return;
    const soundBtn = card.querySelector("[data-onboarding-open-permissions]");
    const ready = Boolean(onboardingBridgeState.permissionsReady);
    if (soundBtn) {
      soundBtn.textContent = ready
        ? tr("onboarding.check_audio", "Проверить звук")
        : tr("onboarding.setup_audio", "Настроить звук");
    }
  };

  window.GRAFOnboarding = {
    connect(nonce) {
      onboardingBridgeState.nonce = typeof nonce === "string" ? nonce : "";
      applyOnboardingBridgeToQuickstart();
    },
    update(state) {
      if (!state || typeof state !== "object") return;
      if (typeof state.platform === "string") onboardingBridgeState.platform = state.platform;
      if (typeof state.permissionsReady === "boolean") {
        onboardingBridgeState.permissionsReady = state.permissionsReady;
      }
      if (typeof state.microphoneReady === "boolean") {
        onboardingBridgeState.microphoneReady = state.microphoneReady;
      }
      if (typeof state.systemAudioReady === "boolean") {
        onboardingBridgeState.systemAudioReady = state.systemAudioReady;
      }
      if (typeof state.autoStartEnabled === "boolean") {
        onboardingBridgeState.autoStartEnabled = state.autoStartEnabled;
      }
      if (typeof state.appDisplayName === "string" && state.appDisplayName) {
        onboardingBridgeState.appDisplayName = state.appDisplayName;
      }
      applyOnboardingBridgeToQuickstart();
    },
    disconnect() {
      onboardingBridgeState.nonce = "";
    },
  };

  window.GRAFDesktopAuth = {
    connect(nonce) {
      desktopBrowserAuthNonce = typeof nonce === "string" ? nonce : "";
    },
    showWaiting(providerLabel) {
      const panel = document.querySelector("[data-desktop-browser-auth-panel]");
      const authPanel = panel?.closest(".auth-panel");
      const status = document.querySelector("[data-desktop-browser-auth-status]");
      if (!panel) return;
      delete panel.dataset.state;
      if (status) {
        delete status.dataset.state;
        status.textContent = providerLabel
          ? tr("onboarding.auth_opened_provider", "Мы открыли вход через {provider} в вашем браузере. После подтверждения GRAF откроется сам.", { provider: providerLabel })
          : tr("onboarding.auth_opened", "Мы открыли страницу входа в вашем браузере. После подтверждения GRAF откроется сам.");
      }
      panel.hidden = false;
      if (authPanel) authPanel.classList.add("is-desktop-oauth-waiting");
      panel.setAttribute("tabindex", "-1");
      panel.focus();
    },
    showError(message) {
      const panel = document.querySelector("[data-desktop-browser-auth-panel]");
      const authPanel = panel?.closest(".auth-panel");
      const status = document.querySelector("[data-desktop-browser-auth-status]");
      if (!panel || !status) return;
      panel.hidden = false;
      panel.dataset.state = "error";
      if (authPanel) authPanel.classList.add("is-desktop-oauth-waiting");
      status.dataset.state = "error";
      status.textContent = message || tr("onboarding.auth_code_failed", "Не удалось подтвердить код. Попробуйте еще раз.");
      panel.setAttribute("tabindex", "-1");
      panel.focus();
    },
    hideWaiting() {
      const panel = document.querySelector("[data-desktop-browser-auth-panel]");
      const authPanel = panel?.closest(".auth-panel");
      const status = document.querySelector("[data-desktop-browser-auth-status]");
      if (panel) {
        delete panel.dataset.state;
        const disclosure = panel.querySelector(".desktop-browser-auth-manual-disclosure");
        if (disclosure) disclosure.open = false;
        const codeInput = panel.querySelector("[data-desktop-browser-auth-code-input]");
        if (codeInput) codeInput.value = "";
        panel.hidden = true;
      }
      if (status) delete status.dataset.state;
      if (authPanel) authPanel.classList.remove("is-desktop-oauth-waiting");
      const trigger = lastDesktopOAuthTrigger;
      lastDesktopOAuthTrigger = null;
      if (trigger && typeof trigger.focus === "function") trigger.focus();
    },
  };

  const initDesktopBrowserAuthLogin = () => {
    const providerLinks = document.querySelectorAll("[data-desktop-oauth-provider]");
    providerLinks.forEach((link) => {
      if (link.dataset.desktopOauthBound === "true") return;
      link.dataset.desktopOauthBound = "true";
      link.addEventListener("click", (event) => {
        const handler = window.webkit?.messageHandlers?.grafDesktopAuth;
        if (!handler || typeof handler.postMessage !== "function" || !desktopBrowserAuthNonce) {
          return;
        }
        event.preventDefault();
        lastDesktopOAuthTrigger = link;
        const provider = link.dataset.desktopOauthProvider || "";
        const authProvider = link.dataset.desktopOauthAuthProvider || "";
        const label = (link.querySelector(".auth-provider__label")?.textContent || link.textContent || "").trim();
        window.GRAFDesktopAuth.showWaiting(label);
        handler.postMessage({
          version: 1,
          nonce: desktopBrowserAuthNonce,
          action: "startBrowserOAuth",
          provider,
          authProvider,
        });
      });
    });

    const manualForm = document.querySelector("[data-desktop-browser-auth-manual-form]");
    if (manualForm && manualForm.dataset.bound !== "true") {
      manualForm.dataset.bound = "true";
      manualForm.addEventListener("submit", (event) => {
        event.preventDefault();
        const handler = window.webkit?.messageHandlers?.grafDesktopAuth;
        const input = manualForm.querySelector("[data-desktop-browser-auth-code-input]");
        const code = (input?.value || "").replace(/[\s-]+/g, "");
        if (!code || code.length !== 6) {
          window.GRAFDesktopAuth.showError(tr("onboarding.auth_code_six_digits", "Введите 6 цифр кода из браузера."));
          return;
        }
        if (handler && typeof handler.postMessage === "function" && desktopBrowserAuthNonce) {
          handler.postMessage({
            version: 1,
            nonce: desktopBrowserAuthNonce,
            action: "submitManualCode",
            manualCode: code,
          });
        }
      });
    }

    const cancelBtn = document.querySelector("[data-desktop-browser-auth-cancel]");
    if (cancelBtn && cancelBtn.dataset.bound !== "true") {
      cancelBtn.dataset.bound = "true";
      cancelBtn.addEventListener("click", () => {
        window.GRAFDesktopAuth.hideWaiting();
        const handler = window.webkit?.messageHandlers?.grafDesktopAuth;
        if (handler && typeof handler.postMessage === "function" && desktopBrowserAuthNonce) {
          handler.postMessage({
            version: 1,
            nonce: desktopBrowserAuthNonce,
            action: "cancelBrowserOAuth",
          });
        }
      });
    }
  };

  const initDemoMeetingPage = () => {
    const root = document.querySelector("[data-demo-meeting]");
    if (!root || root.dataset.demoBound === "true") return;
    root.dataset.demoBound = "true";

    const audio = root.querySelector("[data-demo-audio]");
    const playBtn = root.querySelector("[data-demo-play-toggle]");
    const range = root.querySelector("[data-demo-player-range]");
    const timeLabel = root.querySelector("[data-demo-player-time]");
    const turns = Array.from(root.querySelectorAll("[data-demo-turn]"));

    const fmtTime = (sec) => {
      const s = Math.max(0, Math.floor(Number(sec) || 0));
      const m = Math.floor(s / 60);
      const rem = s % 60;
      return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
    };

    const highlightTurnAt = (seconds) => {
      let active = null;
      turns.forEach((turn) => {
        const start = Number(turn.dataset.demoTurnStart || "0");
        if (seconds >= start) active = turn;
        turn.classList.remove("is-current");
      });
      if (active) active.classList.add("is-current");
    };

    const seekTo = (seconds) => {
      const target = Math.max(0, Number(seconds) || 0);
      if (audio) {
        try {
          audio.currentTime = target;
        } catch (_) { /* ignore before metadata load */ }
      }
      if (range) range.value = String(Math.floor(target));
      if (timeLabel) timeLabel.textContent = `${fmtTime(target)} / 00:36`;
      highlightTurnAt(target);
      const matched = turns.find((t) => Number(t.dataset.demoTurnStart || "0") === Math.floor(target));
      if (matched) matched.scrollIntoView({ behavior: "smooth", block: "nearest" });
    };

    const setActiveTab = (tabName) => {
      root.querySelectorAll("[data-demo-tab]").forEach((btn) => {
        const active = btn.dataset.demoTab === tabName;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
      });
      root.querySelectorAll("[data-demo-panel]").forEach((panel) => {
        const active = panel.dataset.demoPanel === tabName;
        panel.hidden = !active;
        panel.classList.toggle("active", active);
      });
      const formatControls = root.querySelector("[data-demo-format-controls]");
      if (formatControls) formatControls.hidden = tabName !== "notes";
    };

    root.querySelectorAll("[data-demo-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setActiveTab(btn.dataset.demoTab || "notes");
      });
    });

    root.querySelectorAll("[data-demo-format-btn]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const formatId = btn.dataset.demoFormatBtn;
        root.querySelectorAll("[data-demo-format-btn]").forEach((other) => {
          const active = other.dataset.demoFormatBtn === formatId;
          other.classList.toggle("is-active", active);
          other.setAttribute("aria-selected", active ? "true" : "false");
        });
        root.querySelectorAll("[data-demo-format-panel]").forEach((panel) => {
          panel.hidden = panel.dataset.demoFormatPanel !== formatId;
        });
      });
    });

    root.querySelectorAll("[data-demo-seek]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setActiveTab("transcript");
        seekTo(btn.dataset.demoSeek);
        if (audio && audio.paused) {
          audio.play().catch(() => {});
        }
      });
    });

    const closeAllRenameForms = () => {
      root.querySelectorAll("[data-demo-rename-form]").forEach((form) => {
        form.hidden = true;
      });
    };

    root.querySelectorAll("[data-demo-speaker-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const speakerId = btn.dataset.demoSpeakerEdit;
        if (!speakerId) return;
        setActiveTab("transcript");
        closeAllRenameForms();
        const turnEl = btn.closest("[data-demo-turn]");
        const form = turnEl?.querySelector("[data-demo-rename-form]")
          || root.querySelector(`[data-demo-rename-form="${speakerId}"]`);
        const firstLabel = root.querySelector(`[data-demo-speaker-label="${speakerId}"]`);
        const current = (firstLabel?.textContent || "").trim();
        if (!form) return;
        const input = form.querySelector("[data-demo-rename-input]");
        if (input) input.value = current;
        form.hidden = false;
        if (input) {
          input.focus();
          input.select();
        }
      });
    });

    root.querySelectorAll("[data-demo-rename-form]").forEach((form) => {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        const speakerId = form.dataset.demoRenameForm;
        const input = form.querySelector("[data-demo-rename-input]");
        const clean = (input?.value || "").trim().slice(0, 60);
        if (speakerId && clean) {
          root.querySelectorAll(`[data-demo-speaker-label="${speakerId}"]`).forEach((el) => {
            el.textContent = clean;
          });
          root.querySelectorAll(`[data-demo-speaker-initial="${speakerId}"]`).forEach((el) => {
            el.textContent = clean.charAt(0).toUpperCase();
          });
        }
        form.hidden = true;
      });
      const cancelBtn = form.querySelector("[data-demo-rename-cancel]");
      if (cancelBtn) {
        cancelBtn.addEventListener("click", () => {
          form.hidden = true;
        });
      }
    });

    const copyBtn = root.querySelector("[data-demo-copy]");
    const copyLabel = root.querySelector("[data-demo-copy-label]");
    let copyResetTimer = null;
    if (copyBtn) {
      copyBtn.addEventListener("click", () => {
        const activePanel = root.querySelector("[data-demo-panel]:not([hidden])");
        const text = (activePanel?.innerText || "").trim();
        if (text && navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).catch(() => {});
        }
        if (copyLabel) {
          copyLabel.textContent = tr("common.copied", "Скопировано");
          if (copyResetTimer) window.clearTimeout(copyResetTimer);
          copyResetTimer = window.setTimeout(() => {
            copyLabel.textContent = tr("common.copy", "Копировать");
            copyResetTimer = null;
          }, 1800);
        }
      });
    }

    if (playBtn && audio) {
      playBtn.addEventListener("click", () => {
        if (audio.paused) {
          audio.play().catch(() => {});
        } else {
          audio.pause();
        }
      });
      audio.addEventListener("play", () => { playBtn.textContent = tr("player.pause", "Пауза"); });
      audio.addEventListener("pause", () => { playBtn.textContent = tr("player.play", "Воспроизвести"); });
      audio.addEventListener("timeupdate", () => {
        if (range) range.value = String(Math.floor(audio.currentTime));
        if (timeLabel) timeLabel.textContent = `${fmtTime(audio.currentTime)} / 00:36`;
        highlightTurnAt(audio.currentTime);
      });
    }
    if (range) {
      range.addEventListener("input", () => seekTo(range.value));
    }

    const shareDialog = root.querySelector("[data-demo-share-dialog]");
    const shareOpen = root.querySelector("[data-demo-share-open]");
    if (shareDialog && shareOpen) {
      shareOpen.addEventListener("click", () => {
        if (typeof shareDialog.showModal === "function") shareDialog.showModal();
        else shareDialog.setAttribute("open", "");
      });
      root.querySelectorAll("[data-demo-share-close]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (typeof shareDialog.close === "function") shareDialog.close();
          else shareDialog.removeAttribute("open");
        });
      });
      closeOnBackdropClick(shareDialog, () => {
        if (typeof shareDialog.close === "function") shareDialog.close();
      });
    }
  };

  const initFirstResultHint = () => {
    const main = document.querySelector("#cabinet-main[data-meeting-id]");
    const hint = document.querySelector("[data-first-result-hint]");
    if (!main || !hint) return;
    const isReady = main.dataset.summaryRenderedState === "ready" || main.dataset.storedOutcomesAvailable === "true";
    if (!isReady || hint.dataset.firstResultHintDismissed === "true") return;
    hint.hidden = false;
    const dismiss = hint.querySelector("[data-first-result-hint-dismiss]");
    if (dismiss && dismiss.dataset.bound !== "true") {
      dismiss.dataset.bound = "true";
      dismiss.addEventListener("click", () => {
        hint.hidden = true;
        hint.dataset.firstResultHintDismissed = "true";
        const embedded = main.dataset.cabinetEmbedded === "true";
        const endpoint = embedded ? "/desktop/onboarding/state" : "/onboarding/state";
        const csrf = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
        const body = new URLSearchParams({ action: "dismiss_first_result_hint" });
        if (csrf) body.set("csrf_token", csrf);
        fetch(endpoint, {
          method: "POST",
          body,
          credentials: "same-origin",
          headers: { Accept: "application/json" },
        }).catch(() => {});
      });
    }
  };

  const initOnboarding = () => {
    applyOnboardingBridgeToQuickstart();
    initDesktopBrowserAuthLogin();
    initDemoMeetingPage();
    initFirstResultHint();

    document.querySelectorAll("[data-onboarding-open-permissions]").forEach((btn) => {
      if (btn.dataset.onboardingBound === "true") return;
      btn.dataset.onboardingBound = "true";
      btn.addEventListener("click", () => {
        const action = onboardingBridgeState.permissionsReady ? "openAudioTest" : "openPermissionSetup";
        sendOnboardingBridge(action);
      });
    });

    document.querySelectorAll("[data-onboarding-start-recording]").forEach((btn) => {
      if (btn.dataset.onboardingBound === "true") return;
      btn.dataset.onboardingBound = "true";
      btn.addEventListener("click", () => {
        sendOnboardingBridge("startManualRecording");
      });
    });

    document.querySelectorAll("[data-onboarding-open-wizard]").forEach((btn) => {
      if (btn.dataset.onboardingBound === "true") return;
      btn.dataset.onboardingBound = "true";
      btn.addEventListener("click", () => {
        sendOnboardingBridge("openWizard");
      });
    });
  };
  let agentConnectorsNonce = null;
  const initAgentConsentForm = () => {
    const form = document.querySelector("[data-agent-consent-form]");
    if (!form || form.dataset.ready === "true") return;
    form.dataset.ready = "true";
    form.addEventListener("submit", (event) => {
      if (form.dataset.submitted === "true") {
        event.preventDefault();
        return;
      }
      form.dataset.submitted = "true";
      const submitter = event.submitter;
      if (submitter instanceof HTMLButtonElement && submitter.name) {
        const hidden = document.createElement("input");
        hidden.type = "hidden";
        hidden.name = submitter.name;
        hidden.value = submitter.value;
        form.append(hidden);
      }
      form.querySelectorAll("[data-agent-consent-submit]").forEach((btn) => {
        btn.disabled = true;
      });
    });
  };

  const initAgentConnectors = () => {
    const root = document.querySelector("[data-agent-connectors-root]");
    if (!root || root.dataset.ready === "true") return;
    root.dataset.ready = "true";
    const statusUrl = root.dataset.statusUrl || "";
    const embedded = root.dataset.embedded === "true";
    const serverUrl = root.dataset.serverUrl || "";
    const liveBanner = root.querySelector("[data-agent-live-banner]");
    const tryPrompt = root.querySelector("[data-agent-try-prompt]");
    const tryTitle = root.querySelector("[data-agent-try-title]");
    const tryClose = root.querySelector("[data-agent-try-close]");
    const connectionsSection = root.querySelector("[data-agent-connections-section]");
    const connectionsList = root.querySelector("[data-agent-connections-list]");
    const pendingLocalList = root.querySelector("[data-agent-pending-local-list]");
    const discoverTitle = root.querySelector("[data-agent-discover-title]");
    const moreToggle = root.querySelector("[data-agent-more-toggle]");
    const SVG_NS = "http://www.w3.org/2000/svg";

    const createSvgEl = (tag, attrs) => {
      const el = document.createElementNS(SVG_NS, tag);
      for (const [key, val] of Object.entries(attrs)) el.setAttribute(key, String(val));
      return el;
    };

    const createProviderIconTile = (providerId) => {
      const tile = document.createElement("span");
      tile.className = "agent-icon-tile";
      tile.setAttribute("aria-hidden", "true");
      const svg = createSvgEl("svg", {
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": "1.8",
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      });
      const id = providerId || "default";
      if (id === "claude_web") {
        svg.append(createSvgEl("path", { d: "M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9" }));
      } else if (id === "chatgpt_web") {
        svg.append(
          createSvgEl("circle", { cx: "12", cy: "8.5", r: "3.6" }),
          createSvgEl("circle", { cx: "8.8", cy: "14", r: "3.6" }),
          createSvgEl("circle", { cx: "15.2", cy: "14", r: "3.6" })
        );
      } else if (id === "claude_code") {
        svg.append(
          createSvgEl("rect", { x: "3", y: "4", width: "18", height: "16", rx: "3" }),
          createSvgEl("path", { d: "m8 9.5 3 2.5-3 2.5M13 14.5h3" })
        );
      } else if (id === "codex") {
        svg.append(createSvgEl("path", { d: "m8 8-4 4 4 4M16 8l4 4-4 4M13.5 6l-3 12" }));
      } else if (id === "cursor") {
        svg.append(createSvgEl("path", { d: "M5.5 4.5 19 10.6l-6.2 2.2-2.2 6.2z" }));
      } else if (id === "vscode") {
        svg.append(
          createSvgEl("path", { d: "m16.5 4 4 2v12l-4 2-12-9.5 12-6.5z" }),
          createSvgEl("path", { d: "M16.5 4v16" }),
          createSvgEl("path", { d: "M4.5 14.5 16.5 20" })
        );
      } else if (id === "gemini_cli") {
        svg.append(
          createSvgEl("path", {
            d: "M12 3c1.2 4.8 4.2 7.8 9 9-4.8 1.2-7.8 4.2-9 9-1.2-4.8-4.2-7.8-9-9 4.8-1.2 7.8-4.2 9-9z",
          })
        );
      } else if (id === "antigravity") {
        svg.append(
          createSvgEl("path", { d: "M5 18.5 12 4.5l7 14" }),
          createSvgEl("path", { d: "M8.5 14.5c2.2-1.4 4.8-1.4 7 0" })
        );
      } else if (id === "raycast") {
        svg.append(
          createSvgEl("path", { d: "M12 4 20 12l-8 8-8-8z" }),
          createSvgEl("path", { d: "m9.5 14.5 5-5" })
        );
      } else if (id === "windsurf") {
        svg.append(
          createSvgEl("path", { d: "M3 9.5c2.5-2 5-2 7.5 0s5 2 7.5 0c1-.8 2-1.2 3-1.2" }),
          createSvgEl("path", { d: "M3 15c2.5-2 5-2 7.5 0s5 2 7.5 0c1-.8 2-1.2 3-1.2" })
        );
      } else {
        svg.append(
          createSvgEl("path", { d: "M10 13a5 5 0 0 0 7.54.54l2.5-2.5a5 5 0 0 0-7.07-7.07l-1.5 1.5" }),
          createSvgEl("path", { d: "M14 11a5 5 0 0 0-7.54-.54l-2.5 2.5a5 5 0 0 0 7.07 7.07l1.5-1.5" })
        );
      }
      tile.append(svg);
      return tile;
    };

    const createVerifiedIcon = () => {
      const svg = createSvgEl("svg", {
        class: "agent-trust__icon",
        viewBox: "0 0 16 16",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": "1.8",
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
        "aria-hidden": "true",
      });
      svg.append(
        createSvgEl("circle", { cx: "8", cy: "8", r: "6.25" }),
        createSvgEl("path", { d: "m5.3 8.1 1.8 1.8 3.6-3.7" })
      );
      return svg;
    };

    const copyToClipboard = async (value) => {
      if (!value) return false;
      if (navigator.clipboard && window.isSecureContext) {
        try {
          await navigator.clipboard.writeText(value);
          return true;
        } catch {
          // Переходим к запасному способу через textarea.
        }
      }
      const helper = document.createElement("textarea");
      helper.value = value;
      helper.setAttribute("readonly", "");
      helper.style.position = "fixed";
      helper.style.opacity = "0";
      document.body.append(helper);
      helper.select();
      let ok = false;
      try {
        ok = document.execCommand("copy");
      } catch {
        ok = false;
      }
      helper.remove();
      return ok;
    };

    let knownIds = new Set(
      [...root.querySelectorAll("[data-agent-connection-id]")].map((el) => el.dataset.agentConnectionId)
    );
    let connectedProviders = new Set(
      [...root.querySelectorAll("[data-agent-connection-provider]")]
        .map((el) => el.dataset.agentConnectionProvider)
        .filter(Boolean)
    );
    let lastCapabilities = new Map();
    let showMoreTools = false;
    let busyProvider = null;
    let refreshing = false;

    if (window.__grafAgentsAbortController) {
      window.__grafAgentsAbortController.abort();
    }
    const lifecycleController = new AbortController();
    window.__grafAgentsAbortController = lifecycleController;

    const showBanner = (text) => {
      if (!liveBanner) return;
      liveBanner.textContent = text;
      liveBanner.hidden = !text;
    };

    const showTryPrompt = (namesText) => {
      if (!tryPrompt) return;
      if (tryTitle) {
        tryTitle.textContent = tr("agents.try_prompt_connected", "Подключено: {names}", {
          names: namesText,
        });
      }
      tryPrompt.hidden = false;
      showBanner("");
    };

    const closeAllDialogs = () => {
      root.querySelectorAll("dialog[data-agent-dialog]").forEach((dialog) => {
        if (typeof dialog.close === "function" && dialog.open) {
          dialog.close();
        }
      });
    };

    const openDialogElement = (dialog) => {
      if (!dialog) return;
      if (typeof dialog.showModal === "function") {
        if (!dialog.open) dialog.showModal();
      } else {
        dialog.setAttribute("open", "");
      }
    };

    const openProviderDialog = (providerId, { finishMode = false } = {}) => {
      const dialog = root.querySelector(`dialog[data-agent-dialog="${providerId}"]`);
      if (!dialog) return;
      const heading = dialog.querySelector("[data-agent-dialog-heading]");
      if (heading) {
        heading.textContent = finishMode
          ? heading.dataset.headingFinish || heading.textContent
          : heading.dataset.headingSetup || heading.textContent;
      }
      const finishPane = dialog.querySelector("[data-agent-dialog-finish]");
      const manualPane = dialog.querySelector("[data-agent-dialog-manual]");
      if (finishPane && manualPane) {
        finishPane.hidden = !finishMode;
        manualPane.hidden = finishMode;
      }
      const openAppBtn = dialog.querySelector("[data-agent-open-app]");
      if (openAppBtn) {
        openAppBtn.hidden = !(embedded && finishMode && providerId === "antigravity");
      }
      openDialogElement(dialog);
    };

    const postNative = async (action, extra = {}) => {
      const handler = window.webkit?.messageHandlers?.grafAgentConnectors;
      if (!handler || !agentConnectorsNonce) throw new Error("bridge_unavailable");
      return await handler.postMessage({
        version: 1,
        nonce: agentConnectorsNonce,
        action,
        ...extra,
      });
    };

    const setCardMessage = (card, message, isError = false) => {
      const el = card?.querySelector("[data-agent-provider-status]");
      if (!el) return;
      el.textContent = message || "";
      el.hidden = !message;
      el.classList.toggle("is-error", Boolean(isError));
    };

    const providerNameById = (providerId) => {
      const card = root.querySelector(`[data-agent-provider="${providerId}"]`);
      return card?.dataset.agentName || providerId;
    };

    const syncPendingLocalRows = () => {
      if (!pendingLocalList) return 0;
      pendingLocalList.replaceChildren();
      if (!embedded) {
        pendingLocalList.hidden = true;
        return 0;
      }
      const pending = [];
      for (const [pid, cap] of lastCapabilities.entries()) {
        if (cap?.configured && !connectedProviders.has(pid)) {
          pending.push({ pid, cap });
        }
      }
      for (const { pid } of pending) {
        const li = document.createElement("li");
        li.className = "settings-list-item agent-connection-row agent-connection-row--pending";
        li.dataset.agentPendingProvider = pid;

        const main = document.createElement("div");
        main.className = "agent-provider-row__main";
        main.append(createProviderIconTile(pid));

        const content = document.createElement("div");
        content.className = "settings-list-item__content agent-provider-row__body";

        const head = document.createElement("div");
        head.className = "agent-provider-row__head";
        const title = document.createElement("span");
        title.className = "settings-list-item__title";
        title.textContent = providerNameById(pid);
        const marker = document.createElement("span");
        marker.className = "agent-state agent-state--pending";
        marker.textContent = tr("agents.one_step_left", "Остался 1 шаг");
        head.append(title, marker);

        const desc = document.createElement("span");
        desc.className = "settings-list-item__desc";
        desc.textContent = tr(
          "agents.pending_local_desc",
          "Добавлено на этом компьютере — осталось подтвердить вход в программе."
        );
        content.append(head, desc);
        main.append(content);

        const actions = document.createElement("div");
        actions.className = "agent-provider-row__actions";
        const finishBtn = document.createElement("button");
        finishBtn.type = "button";
        finishBtn.className = "button primary agent-finish-btn";
        finishBtn.dataset.agentFinishLocal = pid;
        finishBtn.textContent = tr("agents.finish_signin", "Завершить вход");

        const removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.className = "button quiet agent-disconnect-btn";
        removeBtn.dataset.agentDisconnectLocal = pid;
        removeBtn.textContent = tr("agents.remove_local", "Убрать");

        actions.append(finishBtn, removeBtn);
        li.append(main, actions);
        pendingLocalList.append(li);
      }
      pendingLocalList.hidden = pending.length === 0;
      return pending.length;
    };

    const syncVisibility = () => {
      const pendingCount = syncPendingLocalRows();
      const activeCount = connectionsList
        ? connectionsList.querySelectorAll("[data-agent-connection-id]").length
        : 0;
      const totalConnected = activeCount + pendingCount;
      if (connectionsList) connectionsList.hidden = activeCount === 0;
      if (connectionsSection) connectionsSection.hidden = totalConnected === 0;
      if (discoverTitle) {
        discoverTitle.textContent =
          totalConnected > 0
            ? discoverTitle.dataset.titleMore || discoverTitle.textContent
            : discoverTitle.dataset.titleEmpty || discoverTitle.textContent;
      }

      const cards = [...root.querySelectorAll(".agent-discover-card[data-agent-provider]")];
      let hiddenCount = 0;
      for (const card of cards) {
        const pid = card.dataset.agentProvider;
        const cap = lastCapabilities.get(pid);
        const isConnected = connectedProviders.has(pid);
        const isPendingLocal = embedded && Boolean(cap?.configured && !isConnected);
        card.dataset.agentConnected = isConnected ? "true" : "false";

        // Главное правило: подключенные или настроенные локально программы не дублируются внизу.
        if (isConnected || isPendingLocal) {
          card.hidden = true;
          continue;
        }

        let inBase = false;
        if (embedded) {
          const alwaysDesktop = card.dataset.agentAlwaysDesktop === "true";
          const installed = Boolean(cap?.installed);
          inBase = alwaysDesktop || installed;
          const badge = card.querySelector("[data-agent-installed-badge]");
          if (badge) badge.hidden = !(installed && !alwaysDesktop);
          const connectBtn = card.querySelector("[data-agent-connect-btn]");
          if (connectBtn && !connectBtn.dataset.agentOpenDialog) {
            if (cap?.busy || busyProvider === pid) {
              connectBtn.disabled = true;
              connectBtn.textContent = tr("agents.waiting_signin", "Ожидаем вход…");
            } else {
              connectBtn.disabled = Boolean(busyProvider && busyProvider !== pid);
              connectBtn.textContent =
                connectBtn.dataset.defaultLabel || tr("agents.connect", "Подключить");
            }
          }
          const cancelBtn = card.querySelector("[data-agent-cancel-btn]");
          if (cancelBtn) {
            cancelBtn.hidden = !(cap?.busy || (busyProvider === pid && card.dataset.agentKind === "local_cli"));
          }
        } else {
          inBase = card.dataset.agentCoreWeb === "true";
        }

        if (inBase || showMoreTools) {
          card.hidden = false;
        } else {
          card.hidden = true;
          hiddenCount += 1;
        }
      }

      if (moreToggle) {
        if (hiddenCount > 0 || showMoreTools) {
          moreToggle.hidden = false;
          if (showMoreTools) {
            moreToggle.textContent = embedded
              ? tr("agents.dev_tools_hide", "Скрыть инструменты разработчика")
              : tr("agents.web_tools_hide", "Скрыть редакторы и терминал");
          } else {
            moreToggle.textContent = embedded
              ? tr("agents.dev_tools_more", "Инструменты разработчика (+{count})", {
                  count: hiddenCount,
                })
              : tr("agents.web_tools_more", "Редакторы и терминал (+{count})", {
                  count: hiddenCount,
                });
          }
        } else {
          moreToggle.hidden = true;
        }
      }
    };

    const renderConnections = (items, { announceNew = false } = {}) => {
      if (!connectionsList) return;
      const prevIds = new Set(knownIds);
      const nextIds = new Set(items.map((item) => item.id));
      const added = items.filter((item) => !prevIds.has(item.id));
      knownIds = nextIds;
      connectedProviders = new Set(items.map((item) => item.provider_id).filter(Boolean));

      const changed = prevIds.size !== nextIds.size || [...nextIds].some((id) => !prevIds.has(id));
      if (changed) {
        connectionsList.replaceChildren();
        for (const item of items) {
          const li = document.createElement("li");
          li.className = "settings-list-item agent-connection-row";
          li.dataset.agentConnectionId = item.id;
          if (item.provider_id) li.dataset.agentConnectionProvider = item.provider_id;

          const main = document.createElement("div");
          main.className = "agent-provider-row__main";
          main.append(createProviderIconTile(item.provider_id));

          const content = document.createElement("div");
          content.className = "settings-list-item__content agent-provider-row__body";

          const head = document.createElement("div");
          head.className = "agent-provider-row__head";
          const title = document.createElement("span");
          title.className = "settings-list-item__title";
          title.textContent = item.name;
          head.append(title);

          if (item.verified_host && item.verified_label) {
            const trust = document.createElement("span");
            trust.className = "agent-trust agent-trust--verified";
            trust.title = item.verified_host;
            const label = document.createElement("span");
            label.textContent = tr("agents.verified_badge", "Проверен · {label}", {
              label: item.verified_label,
            });
            trust.append(createVerifiedIcon(), label);
            head.append(trust);
          } else if (item.verified_host) {
            const trust = document.createElement("span");
            trust.className = "agent-trust agent-trust--domain";
            trust.title = item.verified_host;
            trust.textContent = item.verified_host;
            head.append(trust);
          }

          const desc = document.createElement("span");
          desc.className = "settings-list-item__desc";
          const parts = [item.workspace];
          if (item.device_count && item.device_count > 1) {
            parts.push(tr("agents.devices_count", "{count} устр.", { count: item.device_count }));
          }
          parts.push(
            item.last_used
              ? tr("agents.connection_desc_used", "последний запрос {when}", {
                  when: item.last_used,
                })
              : tr("agents.connection_desc_created", "подключено {created}", {
                  created: item.created,
                })
          );
          desc.textContent = parts.join(" · ");

          content.append(head, desc);
          main.append(content);

          const actions = document.createElement("div");
          actions.className = "agent-provider-row__actions";
          const form = document.createElement("form");
          form.action = item.revoke_action;
          form.method = "post";
          form.dataset.agentRevokeForm = "";
          if (item.provider_id) form.dataset.agentRevokeProvider = item.provider_id;
          if (csrfToken) {
            const csrf = document.createElement("input");
            csrf.type = "hidden";
            csrf.name = "csrf_token";
            csrf.value = csrfToken;
            form.append(csrf);
          }
          const btn = document.createElement("button");
          btn.type = "submit";
          btn.className = "button quiet agent-disconnect-btn";
          btn.setAttribute(
            "aria-label",
            tr("agents.disconnect_aria", "Отключить {name}", { name: item.name })
          );
          btn.dataset.confirm = tr(
            "agents.disconnect_confirm",
            "Отключить этой программе доступ к встречам?"
          );
          btn.dataset.confirmLabel = tr("agents.disconnect", "Отключить");
          btn.dataset.confirmTone = "danger";
          btn.textContent = tr("agents.disconnect", "Отключить");
          form.append(btn);
          actions.append(form);
          li.append(main, actions);
          connectionsList.append(li);
        }
        initSettingsConfirmations();
      }
      syncVisibility();
      if (announceNew && added.length > 0) {
        const names = added.map((item) => item.name).join(", ");
        closeAllDialogs();
        showTryPrompt(names);
      }
    };

    const refreshConnections = async (announceNew = true) => {
      if (!statusUrl || refreshing) return;
      refreshing = true;
      try {
        const response = await fetch(statusUrl, {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
        });
        if (!response.ok) return;
        const data = await response.json();
        if (Array.isArray(data?.connections)) {
          renderConnections(data.connections, { announceNew });
        }
      } catch {
        // Игнорируем кратковременный сетевой сбой при фоновом обновлении.
      } finally {
        refreshing = false;
      }
    };

    const applyDetection = (snapshot) => {
      if (!snapshot || snapshot.version !== 1 || !Array.isArray(snapshot.providers)) return;
      lastCapabilities = new Map(snapshot.providers.map((item) => [item.id, item]));
      syncVisibility();
    };

    const detectNative = async () => {
      if (!embedded) return;
      try {
        const snapshot = await postNative("detect");
        applyDetection(snapshot);
      } catch {
        syncVisibility();
      }
    };

    if (tryClose) {
      tryClose.addEventListener("click", () => {
        if (tryPrompt) tryPrompt.hidden = true;
      });
    }

    if (moreToggle) {
      moreToggle.addEventListener("click", () => {
        showMoreTools = !showMoreTools;
        syncVisibility();
      });
    }

    root.addEventListener("click", async (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target) return;

      // Закрытие модального окна по кнопке или клику на фон.
      const closeBtn = target.closest("[data-agent-dialog-close]");
      if (closeBtn) {
        closeBtn.closest("dialog")?.close?.();
        return;
      }
      if (target.matches("dialog[data-agent-dialog]")) {
        target.close?.();
        return;
      }

      // Открытие окна завершения входа для настроенного локально агента.
      const finishBtn = target.closest("[data-agent-finish-local]");
      if (finishBtn) {
        openProviderDialog(finishBtn.dataset.agentFinishLocal, { finishMode: true });
        return;
      }

      // Кнопка «Скопировать адрес и открыть ChatGPT».
      const chatgptLaunch = target.closest("[data-agent-chatgpt-launch]");
      if (chatgptLaunch) {
        const urlToCopy = chatgptLaunch.dataset.agentChatgptLaunch || serverUrl;
        await copyToClipboard(urlToCopy);
        if (embedded) {
          try {
            await postNative("connect", { provider: "chatgpt_web" });
          } catch {
            // Если мост недоступен, оставляем скопированный адрес в буфере.
          }
        } else {
          window.open("https://chatgpt.com", "_blank", "noopener,noreferrer");
        }
        chatgptLaunch.closest("dialog")?.close?.();
        showBanner(
          tr(
            "agents.chatgpt_copied_banner",
            "Адрес сервера скопирован. Вставьте его в ChatGPT → Settings → Connectors → Create."
          )
        );
        return;
      }

      // Кнопка «Открыть Antigravity» внутри окна после автонастройки.
      const openAppBtn = target.closest("[data-agent-open-app]");
      if (openAppBtn) {
        const pid = openAppBtn.dataset.agentOpenApp;
        try {
          const result = await postNative("open_app", { provider: pid });
          if (result?.status === "error") {
            showBanner(result.message || tr("agents.open_app_failed", "Не удалось открыть программу."));
          }
        } catch {
          showBanner(tr("agents.open_app_failed", "Не удалось открыть программу."));
        }
        openAppBtn.closest("dialog")?.close?.();
        return;
      }

      // Открытие сфокусированного модального окна инструкции.
      const dialogTrigger = target.closest("[data-agent-open-dialog]");
      if (dialogTrigger) {
        const dialogId = dialogTrigger.dataset.agentOpenDialog;
        const dialog = dialogId ? document.getElementById(dialogId) : null;
        if (dialog) {
          const pid = dialog.dataset.agentDialog;
          if (pid && pid !== "custom_mcp") {
            openProviderDialog(pid, { finishMode: false });
          } else {
            openDialogElement(dialog);
          }
        }
        return;
      }

      // Нативное подключение в 1 клик в приложении GRAF на компьютере.
      const connectBtn = target.closest("[data-agent-connect-btn]");
      if (connectBtn) {
        const pid = connectBtn.dataset.agentConnectBtn;
        const card = connectBtn.closest(".agent-discover-card");
        const cap = lastCapabilities.get(pid);
        if (!pid || busyProvider) return;

        // Если это неустановленный локальный инструмент (пользователь сам раскрыл список) — показываем инструкцию.
        const isLocal =
          card?.dataset.agentKind === "local_cli" ||
          card?.dataset.agentKind === "local_config" ||
          card?.dataset.agentKind === "ide_deeplink";
        if (embedded && isLocal && (!cap || !cap.installed)) {
          openProviderDialog(pid, { finishMode: false });
          return;
        }

        busyProvider = pid;
        setCardMessage(card, tr("agents.starting_connection", "Запускаем подключение…"));
        syncVisibility();
        try {
          const result = await postNative("connect", { provider: pid });
          if (result?.status === "connected") {
            setCardMessage(card, "");
            await refreshConnections(true);
            showTryPrompt(providerNameById(pid));
          } else if (result?.status === "configured") {
            setCardMessage(card, "");
            await detectNative();
            openProviderDialog(pid, { finishMode: true });
          } else if (result?.status === "opened") {
            setCardMessage(card, result.message || tr("agents.status_opened", "Открыто в программе."));
          } else if (result?.status === "cancelled") {
            setCardMessage(card, tr("agents.status_cancelled", "Подключение отменено."));
          } else {
            setCardMessage(
              card,
              result?.message || tr("agents.status_failed", "Не удалось подключить автоматически."),
              true
            );
            openProviderDialog(pid, { finishMode: false });
          }
        } catch {
          setCardMessage(
            card,
            tr(
              "agents.status_bridge_failed",
              "Не удалось связаться с приложением. Откройте инструкцию вручную."
            ),
            true
          );
          openProviderDialog(pid, { finishMode: false });
        } finally {
          busyProvider = null;
          await detectNative();
        }
        return;
      }

      const cancelBtn = target.closest("[data-agent-cancel-btn]");
      if (cancelBtn) {
        try {
          await postNative("cancel");
        } catch {
          // Процесс уже мог завершиться.
        }
        return;
      }

      const disconnectBtn = target.closest("[data-agent-disconnect-local]");
      if (disconnectBtn) {
        const pid = disconnectBtn.dataset.agentDisconnectLocal;
        if (!pid) return;
        disconnectBtn.disabled = true;
        try {
          const result = await postNative("disconnect_local", { provider: pid });
          showBanner(
            result?.message || tr("agents.local_removed", "Запись удалена из локальной программы.")
          );
          await detectNative();
        } catch {
          showBanner(
            tr("agents.local_remove_failed", "Не удалось удалить запись из локальной программы.")
          );
        } finally {
          disconnectBtn.disabled = false;
        }
      }
    });

    // Единая кнопка «Отключить» в приложении GRAF: сначала убираем локальную запись, затем отзываем OAuth на сервере.
    root.addEventListener("submit", async (event) => {
      const form = event.target instanceof HTMLFormElement ? event.target : null;
      if (!form || !form.matches("[data-agent-revoke-form]")) return;
      if (!embedded || form.dataset.localCleaned === "true") return;
      const pid = form.dataset.agentRevokeProvider;
      const cap = pid ? lastCapabilities.get(pid) : null;
      if (!pid || !cap || !cap.canDisconnectLocal || !cap.configured) return;
      event.preventDefault();
      form.dataset.localCleaned = "true";
      try {
        await postNative("disconnect_local", { provider: pid });
      } catch {
        // Даже если локальный файл уже удален или недоступен, серверный отзыв обязан выполниться.
      }
      form.requestSubmit();
    });

    window.addEventListener(
      "focus",
      () => {
        if (!document.contains(root)) {
          lifecycleController.abort();
          return;
        }
        refreshConnections(true);
      },
      { signal: lifecycleController.signal }
    );
    document.addEventListener(
      "visibilitychange",
      () => {
        if (!document.contains(root)) {
          lifecycleController.abort();
          return;
        }
        if (document.visibilityState === "visible") refreshConnections(true);
      },
      { signal: lifecycleController.signal }
    );
    root.addEventListener("graf:agent-connectors-refresh", () => {
      detectNative();
      refreshConnections(true);
    });

    syncVisibility();
    if (embedded && agentConnectorsNonce) detectNative();
  };

  window.GRAFAgentConnectors = {
    connect(nonce) {
      agentConnectorsNonce = nonce;
      initAgentConnectors();
      this.refresh();
    },
    refresh() {
      document
        .querySelector("[data-agent-connectors-root]")
        ?.dispatchEvent(new Event("graf:agent-connectors-refresh"));
    },
  };
  // The list keeps its search, filters and sort in the URL; remember it so the
  // "back" arrow on a meeting returns to the same view instead of the bare list.
  const MEETING_LIST_RETURN_KEY = "graf-meeting-list-return";
  const initMeetingListReturn = () => {
    try {
      const path = window.location.pathname.replace(/\/+$/, "");
      if (path === "/meetings" || path === "/desktop/meetings") {
        sessionStorage.setItem(MEETING_LIST_RETURN_KEY, `${path}${window.location.search}`);
        return;
      }
      const back = document.querySelector(".meeting-detail-back");
      const saved = sessionStorage.getItem(MEETING_LIST_RETURN_KEY);
      if (!back || !saved) return;
      const base = new URL(back.getAttribute("href") || "", window.location.href).pathname.replace(/\/+$/, "");
      if (saved.split("?")[0] === base) back.setAttribute("href", saved);
    } catch (_) { /* Without storage the arrow opens the plain list. */ }
  };

  const initCabinet = ({ deferBillingStatus = false } = {}) => {
    initMeetingListReturn();
    initMeetingTitleEditor();
    initAuthTransition();
    initCabinetRail();
    initCabinetProfileMenus();
    initCabinetTooltips();
    initListDisclosures();
    initCodeForms();
    initOutcomeFocus();
    initBillingRenewalChoice();
    initBillingStatusRefresh({ deferScheduling: deferBillingStatus });
    initBillingFocus();
    initMeetingList();
    initMeetingListAutoLoad();
    announceUploadProgress();
    initManualUpload();
    initSharedLinkPosition();
    initDetailTabs();
    initProcessingRecovery();
    initProcessingListProjection();
    initRecordingLifecyclePolling();
    initSummaryFormats();
    initSummaryTemplateSettings();
    initMeetingContextPanels();
    initProcessingReprocess();
    initSourceNavigation();
    initPlayback();
    initSpeakerTimelineResize();
    initMeetingDetailAuthorizationRecovery();
    initPlaybackRecoveryPolling();
    initSpeakerNameForms();
    initContentExport();
    initMeetingDeleteDialog();
    initMeetingDetailQuickTools();
    initCalendarSettings();
    initCalendarUpcomingRefresh();
    initSettingsFormState();
    initRecordingSettings();
    initLocalNotificationSettings();
    initAccountPreferences();
    initSettingsComboboxes();
    initSettingsConfirmations();
    initBillingCopyControls();
    initOnboarding();
    initAgentConnectors();
    initAgentConsentForm();
  };

  // Keep meeting-list fencing listeners ahead of feature-specific HTMX listeners.
  // Several request paths share the same event names; the list handler must see
  // every request first so stale swaps and detached authorization responses are
  // fenced before secondary UI handlers inspect them.
  initCabinet();

  const shareRequestSource = (event) => {
    const source = event.detail?.elt || event.target;
    if (source instanceof Element && source.matches("[data-share-dialog-open]")) return source;
    return document.querySelector("[data-share-dialog-open][data-share-request-pending='true']");
  };
  const shareRequestErrorMessage = (status) => {
    if (status === 401 || status === 403) return tr("detail.share_session_expired", "Сессия страницы устарела. Обновите страницу и войдите снова.");
    if (status === 404) return tr("detail.share_unavailable", "Встреча или доступ к ней больше недоступны.");
    if (status === 429) return tr("detail.share_rate_limited", "Слишком много запросов. Попробуйте открыть окно позже.");
    return tr("detail.share_dialog_failed", "Не удалось открыть окно «Поделиться». Проверьте соединение и попробуйте еще раз.");
  };
  const resetShareRequestSource = (source) => {
    source.removeAttribute("aria-busy");
    source.disabled = false;
    delete source.dataset.shareRequestPending;
  };
  const showShareRequestError = (source, status = 0) => {
    if (source.dataset.shareRequestPending !== "true") return;
    resetShareRequestSource(source);
    const host = document.querySelector("#meeting-share-host");
    if (!host) return;
    host.replaceChildren();
    const shell = document.createElement("div");
    shell.className = "share-load-error";
    shell.setAttribute("role", "alert");
    const message = document.createElement("p");
    message.textContent = shareRequestErrorMessage(status);
    const retry = document.createElement("button");
    retry.type = "button";
    retry.textContent = tr("common.retry", "Повторить");
    retry.addEventListener("click", () => source.click());
    shell.append(message, retry);
    host.append(shell);
  };
  document.body.addEventListener("htmx:beforeRequest", (event) => {
    const source = shareRequestSource(event);
    if (!source) return;
    source.setAttribute("aria-busy", "true");
    source.disabled = true;
    source.dataset.shareRequestPending = "true";
  });
  document.body.addEventListener("htmx:afterRequest", (event) => {
    const source = shareRequestSource(event);
    if (!source || event.detail?.successful) return;
    showShareRequestError(source, event.detail?.xhr?.status || 0);
  });
  ["htmx:sendError", "htmx:timeout", "htmx:swapError"].forEach((eventName) => {
    document.body.addEventListener(eventName, (event) => {
      const source = shareRequestSource(event);
      if (source) showShareRequestError(source);
    });
  });

  document.body.addEventListener("htmx:afterSwap", (event) => {
    const target = event.detail?.target;
    const copyRoot = event.detail?.elt || target;
    if (copyRoot instanceof Element) applyPlatformCopy(copyRoot);
    const source = shareRequestSource(event);
    if (source && target instanceof Element && target.id === "meeting-share-host") {
      resetShareRequestSource(source);
      source.setAttribute("aria-expanded", "true");
    }
    if (target instanceof Element && (target.id === "meeting-list-region" || target.matches("[data-meeting-list]"))) {
      renderLocalRecordingRows({ authoritativeResponse: true });
      // A refresh may replace aliases or change filters, but cannot enlarge or
      // discard the set the user is confirming. Detached rows retain that intent.
      const currentRows = allRows();
      const currentRowsByIdentity = new Map(currentRows.map(row => [recordingRowIdentity(row), row]));
      const currentRowsByMeetingId = new Map(currentRows
        .filter(row => row.dataset.meetingId)
        .map(row => [row.dataset.meetingId, row]));
      const localMeetingId = (localId) => localRecordingRows.find(item => item.id === localId)?.meetingId || "";
      const remapIdentity = (identity) => {
        if (!identity?.startsWith("local:")) return identity;
        const meetingId = localMeetingId(identity.slice("local:".length));
        return meetingId && currentRowsByMeetingId.has(meetingId) ? meetingId : identity;
      };
      pendingDeleteSelection = pendingDeleteSelection.map(entry => {
        if (entry.kind === "local") {
          const sameLocal = currentRowsByIdentity.get(`local:${entry.localId}`);
          if (entry.confirmedLocalOnly) {
            return sameLocal ? { ...entry, row: sameLocal } : entry;
          }
          const linkedMeetingId = localMeetingId(entry.localId);
          if (!sameLocal && linkedMeetingId && currentRowsByMeetingId.has(linkedMeetingId)) {
            return {
              ...entry,
              row: currentRowsByMeetingId.get(linkedMeetingId),
              kind: "server",
              localId: "",
              meetingId: linkedMeetingId,
            };
          }
          return sameLocal ? { ...entry, row: sameLocal } : entry;
        }
        const sameServer = currentRowsByIdentity.get(entry.meetingId)
          || currentRowsByMeetingId.get(entry.meetingId)
          || entry.row;
        return { ...entry, row: sameServer };
      });
      pendingDeleteRows = pendingDeleteRows.map(row => {
        const localId = row.dataset.grafLocalRecordingId;
        if (localId && pendingDeleteSelection.some(entry => entry.kind === "local" && entry.localId === localId && entry.confirmedLocalOnly)) {
          return currentRowsByIdentity.get(recordingRowIdentity(row)) || row;
        }
        const linkedMeetingId = localMeetingId(localId);
        return currentRowsByIdentity.get(recordingRowIdentity(row))
          || (linkedMeetingId ? currentRowsByMeetingId.get(linkedMeetingId) : null)
          || row;
      });
      deleteReturnMeetingId = remapIdentity(deleteReturnMeetingId);
      deleteFocusFallbackIds = deleteFocusFallbackIds.map(remapIdentity);
      reconcileMeetingSelection();
      announceMeetingResultCount();
      restoreMeetingListRequestFocus(event);
      restoreListRefreshFocus();
    }
    initCabinet({ deferBillingStatus: true });
  });

  window.addEventListener("pageshow", (event) => {
    initBillingRenewalChoice();
    updateSelection();
    if (event.persisted) refreshMeetingList();
  });

  document.body.addEventListener("htmx:configRequest", (event) => {
    const detail = event.detail || {};
    detail.headers = detail.headers || {};
    if (document.body?.dataset?.surfaceMode === "desktop_embedded") detail.headers["X-GRAF-Client"] = "desktop";
    const verb = String(detail.verb || "get").toUpperCase();
    if (!csrfToken || !["POST", "PUT", "PATCH", "DELETE"].includes(verb)) return;
    detail.headers["X-CSRF-Token"] = csrfToken;
  });
})();
