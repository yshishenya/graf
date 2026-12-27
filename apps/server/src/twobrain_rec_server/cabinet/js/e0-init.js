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
