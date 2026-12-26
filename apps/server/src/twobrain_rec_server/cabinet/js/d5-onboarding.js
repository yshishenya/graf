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
    const soundStep = card.querySelector('[data-onboarding-step="sound"]');
    const soundCheck = card.querySelector('[data-onboarding-step-check="sound"]');
    const soundStatus = card.querySelector("[data-onboarding-sound-status]");
    const soundBtn = card.querySelector("[data-onboarding-open-permissions]");
    const ready = Boolean(onboardingBridgeState.permissionsReady);
    if (soundStep) soundStep.classList.toggle("is-done", ready);
    if (soundCheck) soundCheck.textContent = ready ? "✓" : "1";
    if (soundStatus) {
      soundStatus.textContent = ready
        ? "Микрофон и звук собеседников настроены."
        : "Микрофон, звук собеседников и 10-секундная проверка.";
    }
    if (soundBtn) soundBtn.textContent = ready ? "Проверить звук" : "Настроить";
    const baseCompleted = Number(card.dataset.onboardingBaseCompleted || "0");
    const total = Number(card.dataset.onboardingTotal || "5");
    const completed = Math.min(total, baseCompleted + (ready ? 1 : 0));
    const counter = card.querySelector("[data-onboarding-counter]");
    const bar = card.querySelector("[data-onboarding-progress-bar]");
    if (counter) counter.textContent = `${completed} из ${total}`;
    if (bar) bar.style.width = `${Math.round((completed * 100) / Math.max(1, total))}%`;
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
      const status = document.querySelector("[data-desktop-browser-auth-status]");
      if (!panel) return;
      if (status) {
        status.textContent = providerLabel
          ? `Мы открыли вход через ${providerLabel} в вашем браузере. После подтверждения GRAF откроется сам.`
          : "Мы открыли страницу входа в вашем браузере. После подтверждения GRAF откроется сам.";
      }
      panel.hidden = false;
    },
    showError(message) {
      const panel = document.querySelector("[data-desktop-browser-auth-panel]");
      const status = document.querySelector("[data-desktop-browser-auth-status]");
      if (!panel || !status) return;
      panel.hidden = false;
      status.textContent = message || "Не удалось подтвердить код. Попробуйте еще раз.";
    },
    hideWaiting() {
      const panel = document.querySelector("[data-desktop-browser-auth-panel]");
      if (panel) panel.hidden = true;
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
        const provider = link.dataset.desktopOauthProvider || "";
        const authProvider = link.dataset.desktopOauthAuthProvider || "";
        const label = (link.textContent || "").trim();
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
          window.GRAFDesktopAuth.showError("Введите 6 цифр кода из браузера.");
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
        seekTo(btn.dataset.demoSeek);
        if (audio && audio.paused) {
          audio.play().catch(() => {});
        }
      });
    });

    root.querySelectorAll("[data-demo-speaker-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const speakerId = btn.dataset.demoSpeakerEdit;
        if (!speakerId) return;
        const firstLabel = root.querySelector(`[data-demo-speaker-label="${speakerId}"]`);
        const current = (firstLabel?.textContent || "").trim();
        const nextName = window.prompt("Новое имя спикера (только для этого примера):", current);
        if (!nextName || !nextName.trim()) return;
        const clean = nextName.trim().slice(0, 60);
        root.querySelectorAll(`[data-demo-speaker-label="${speakerId}"]`).forEach((el) => {
          el.textContent = clean;
        });
      });
    });

    if (playBtn && audio) {
      playBtn.addEventListener("click", () => {
        if (audio.paused) {
          audio.play().catch(() => {});
        } else {
          audio.pause();
        }
      });
      audio.addEventListener("play", () => { playBtn.textContent = "Пауза"; });
      audio.addEventListener("pause", () => { playBtn.textContent = "Воспроизвести"; });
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
    const key = "graf.onboarding.firstResultHintSeen.v1";
    let seen = false;
    try { seen = localStorage.getItem(key) === "1"; } catch (_) { seen = false; }
    if (!isReady || seen) return;
    hint.hidden = false;
    const dismiss = hint.querySelector("[data-first-result-hint-dismiss]");
    if (dismiss && dismiss.dataset.bound !== "true") {
      dismiss.dataset.bound = "true";
      dismiss.addEventListener("click", () => {
        hint.hidden = true;
        try { localStorage.setItem(key, "1"); } catch (_) { /* ignore */ }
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
