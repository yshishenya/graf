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

