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
      const recoverySignature = (node) => {
        // The native-only action is reconciled separately from the server fragment.
        const text = document.createTreeWalker(node, NodeFilter.SHOW_TEXT, {
          acceptNode: child => child.parentElement?.closest("[data-detail-local-playback]")
            ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
        });
        let serverText = "";
        while (text.nextNode()) serverText += text.currentNode.textContent;
        return [
          node.dataset.playbackState || "",
          node.dataset.sourceMode || "",
          ...["meetingId", "workspaceId", "mediaRevisionId", "processingResultId", "commentsAvailable", "commentsCanComment"].map(key => node.dataset[key] || ""),
          serverText.trim()
        ].join("\u001f");
      };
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
        renderDetailLocalPlayback();
        initPlaybackRecoveryPolling();
        return;
      }
      if (playbackChanged && !refreshPlaybackContent(currentPlayback, nextPlayback)) {
        currentPlayback.querySelector("audio")?.pause();
        currentPlayback.replaceWith(nextPlayback);
      }
      if (transcriptChanged) currentTranscript.replaceWith(nextTranscript);
      updateSharedLinkPosition(detail, nextDetail);
      renderDetailLocalPlayback();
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

