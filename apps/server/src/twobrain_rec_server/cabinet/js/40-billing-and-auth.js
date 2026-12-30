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

