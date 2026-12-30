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
