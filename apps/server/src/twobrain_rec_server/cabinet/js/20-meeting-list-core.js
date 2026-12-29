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

