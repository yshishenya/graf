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
