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
    const liveBanner = root.querySelector("[data-agent-live-banner]");
    const primaryList = root.querySelector("[data-agent-providers-primary]");
    const secondaryList = root.querySelector("[data-agent-providers-secondary]");
    const uninstalledGroup = root.querySelector("[data-agent-uninstalled-group]");
    const connectionsList = root.querySelector("[data-agent-connections-list]");
    const connectionsEmpty = root.querySelector("[data-agent-connections-empty]");
    let knownIds = new Set(
      [...root.querySelectorAll("[data-agent-connection-id]")].map((el) => el.dataset.agentConnectionId)
    );
    let lastCapabilities = new Map();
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

    const setRowMessage = (row, message, isError = false) => {
      const el = row?.querySelector("[data-agent-provider-status]");
      if (!el) return;
      el.textContent = message || "";
      el.hidden = !message;
      el.classList.toggle("is-error", Boolean(isError));
    };

    const renderConnections = (items, { announceNew = false } = {}) => {
      if (!connectionsList || !connectionsEmpty) return;
      const prevIds = new Set(knownIds);
      const nextIds = new Set(items.map((item) => item.id));
      const added = items.filter((item) => !prevIds.has(item.id));
      knownIds = nextIds;

      const connectedProviders = new Set(items.map((item) => item.provider_id).filter(Boolean));
      root.querySelectorAll("[data-agent-provider]").forEach((row) => {
        const pid = row.dataset.agentProvider;
        const isConn = connectedProviders.has(pid);
        row.dataset.agentConnected = isConn ? "true" : "false";
        const badge = row.querySelector("[data-agent-connected-badge]");
        if (badge) badge.hidden = !isConn;
      });

      const changed = prevIds.size !== nextIds.size || [...nextIds].some((id) => !prevIds.has(id));
      if (changed) {
        connectionsList.replaceChildren();
        for (const item of items) {
          const li = document.createElement("li");
          li.className = "settings-list-item";
          li.dataset.agentConnectionId = item.id;
          if (item.provider_id) li.dataset.agentConnectionProvider = item.provider_id;
          const content = document.createElement("div");
          content.className = "settings-list-item__content";
          const head = document.createElement("div");
          head.className = "agent-provider-row__head";
          const title = document.createElement("span");
          title.className = "settings-list-item__title";
          title.textContent = item.name;
          head.append(title);
          const badge = document.createElement("span");
          if (item.verified_host && item.verified_label) {
            badge.className = "agent-badge agent-badge--verified";
            badge.textContent = tr("agents.verified_badge", "Проверен · {label}", { label: item.verified_label });
          } else if (item.verified_host) {
            badge.className = "agent-badge agent-badge--unverified";
            badge.textContent = tr("agents.domain_badge", "Домен · {host}", { host: item.verified_host });
          } else {
            badge.className = "agent-badge agent-badge--unverified";
            badge.textContent = tr("agents.unverified_name", "Название не проверено");
          }
          head.append(badge);
          const desc = document.createElement("span");
          desc.className = "settings-list-item__desc";
          const usedPart = item.last_used
            ? tr("agents.last_used", "последний запрос {when}", { when: item.last_used })
            : tr("agents.no_requests", "запросов не было");
          desc.textContent = tr("agents.connection_desc", "{workspace} · подключено {created} · {used}", {
            workspace: item.workspace,
            created: item.created,
            used: usedPart,
          });
          content.append(head, desc);

          const actions = document.createElement("div");
          actions.className = "agent-provider-row__actions";
          if (embedded && item.provider_id && window.webkit?.messageHandlers?.grafAgentConnectors && agentConnectorsNonce) {
            const cap = lastCapabilities.get(item.provider_id);
            const localBtn = document.createElement("button");
            localBtn.type = "button";
            localBtn.className = "button quiet";
            localBtn.dataset.agentDisconnectLocal = item.provider_id;
            localBtn.hidden = !(cap && cap.canDisconnectLocal && cap.configured);
            localBtn.textContent = tr("agents.remove_from_app", "Убрать из программы");
            actions.append(localBtn);
          }
          const form = document.createElement("form");
          form.action = item.revoke_action;
          form.method = "post";
          if (csrfToken) {
            const csrf = document.createElement("input");
            csrf.type = "hidden";
            csrf.name = "csrf_token";
            csrf.value = csrfToken;
            form.append(csrf);
          }
          const btn = document.createElement("button");
          btn.type = "submit";
          btn.className = "button quiet";
          btn.setAttribute("aria-label", tr("agents.disconnect_aria", "Отключить {name}", { name: item.name }));
          btn.dataset.confirm = tr("agents.disconnect_confirm", "Отключить этой программе доступ к встречам?");
          btn.dataset.confirmLabel = tr("agents.disconnect", "Отключить");
          btn.dataset.confirmTone = "danger";
          btn.textContent = tr("agents.disconnect", "Отключить");
          form.append(btn);
          actions.append(form);
          li.append(content, actions);
          connectionsList.append(li);
        }
        connectionsList.hidden = items.length === 0;
        connectionsEmpty.hidden = items.length > 0;
        initSettingsConfirmations();
      }
      if (announceNew && added.length > 0) {
        const names = added.map((item) => item.name).join(", ");
        showBanner(tr("agents.connected_banner", "Подключено: {names}.", { names }));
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
      const byId = new Map(snapshot.providers.map((item) => [item.id, item]));
      lastCapabilities = byId;
      const allRows = [...root.querySelectorAll("[data-agent-provider]")];
      const primaryRows = [];
      const secondaryRows = [];
      for (const row of allRows) {
        const pid = row.dataset.agentProvider;
        const kind = row.dataset.agentKind;
        const cap = byId.get(pid);
        const connectBtn = row.querySelector("[data-agent-connect-btn]");
        const cancelBtn = row.querySelector("[data-agent-cancel-btn]");
        const installedBadge = row.querySelector("[data-agent-installed-badge]");
        const fallback = row.querySelector("[data-agent-fallback]");
        if (!cap || !cap.supported) {
          if (connectBtn) connectBtn.hidden = true;
          if (fallback) fallback.hidden = false;
          primaryRows.push(row);
          continue;
        }
        const isLocal = kind === "local_cli" || kind === "local_config" || kind === "ide_deeplink";
        if (installedBadge) installedBadge.hidden = !(isLocal && cap.installed);
        if (connectBtn) {
          connectBtn.hidden = isLocal && !cap.installed;
          connectBtn.disabled = Boolean(busyProvider && busyProvider !== pid);
          if (cap.busy) {
            connectBtn.disabled = true;
            connectBtn.textContent = tr("agents.waiting_signin", "Ожидаем вход…");
          } else {
            connectBtn.textContent = connectBtn.dataset.defaultLabel || tr("agents.connect", "Подключить");
          }
        }
        if (cancelBtn) cancelBtn.hidden = !cap.busy;
        if (fallback) fallback.hidden = !(isLocal && !cap.installed);
        if (isLocal && !cap.installed && row.dataset.agentConnected !== "true") {
          secondaryRows.push(row);
        } else {
          primaryRows.push(row);
        }
      }
      if (primaryList) {
        primaryRows.sort((a, b) => {
          const aInst = a.querySelector("[data-agent-installed-badge]")?.hidden === false ? 0 : 1;
          const bInst = b.querySelector("[data-agent-installed-badge]")?.hidden === false ? 0 : 1;
          return aInst - bInst;
        });
        primaryRows.forEach((row) => primaryList.append(row));
      }
      if (secondaryList && uninstalledGroup) {
        secondaryRows.forEach((row) => secondaryList.append(row));
        uninstalledGroup.hidden = secondaryRows.length === 0;
      }
      root.querySelectorAll("[data-agent-disconnect-local]").forEach((btn) => {
        const cap = byId.get(btn.dataset.agentDisconnectLocal);
        btn.hidden = !(cap && cap.canDisconnectLocal && cap.configured);
      });
    };

    const detectNative = async () => {
      if (!embedded) return;
      try {
        const snapshot = await postNative("detect");
        applyDetection(snapshot);
      } catch {
        root.querySelectorAll("[data-agent-connect-btn]").forEach((btn) => {
          btn.hidden = true;
        });
        root.querySelectorAll("[data-agent-fallback]").forEach((el) => {
          el.hidden = false;
        });
      }
    };

    root.addEventListener("click", async (event) => {
      const target = event.target instanceof Element ? event.target : null;
      const connectBtn = target?.closest("[data-agent-connect-btn]");
      if (connectBtn) {
        const pid = connectBtn.dataset.agentConnectBtn;
        const row = connectBtn.closest("[data-agent-provider]");
        const cancelBtn = row?.querySelector("[data-agent-cancel-btn]");
        const followup = row?.querySelector("[data-agent-followup]");
        if (!pid || busyProvider) return;
        busyProvider = pid;
        connectBtn.disabled = true;
        connectBtn.textContent = tr("agents.connecting", "Подключаем…");
        if (cancelBtn && row?.dataset.agentKind === "local_cli") cancelBtn.hidden = false;
        setRowMessage(row, tr("agents.starting_connection", "Запускаем подключение…"));
        try {
          const result = await postNative("connect", { provider: pid });
          if (result?.status === "connected") {
            setRowMessage(row, result.message || tr("agents.status_connected", "Подключено."));
            if (followup) followup.hidden = true;
            await refreshConnections(true);
          } else if (result?.status === "configured") {
            setRowMessage(row, result.message || tr("agents.status_configured", "Добавлено в настройки программы."));
            if (followup) followup.hidden = false;
          } else if (result?.status === "opened") {
            setRowMessage(row, result.message || tr("agents.status_opened", "Открыто в программе."));
          } else if (result?.status === "cancelled") {
            setRowMessage(row, tr("agents.status_cancelled", "Подключение отменено."));
          } else {
            setRowMessage(row, result?.message || tr("agents.status_failed", "Не удалось подключить автоматически."), true);
            const fallback = row?.querySelector("[data-agent-fallback]");
            if (fallback) fallback.hidden = false;
          }
        } catch {
          setRowMessage(row, tr("agents.status_bridge_failed", "Не удалось связаться с приложением. Используйте команду ниже."), true);
          const fallback = row?.querySelector("[data-agent-fallback]");
          if (fallback) fallback.hidden = false;
        } finally {
          busyProvider = null;
          connectBtn.disabled = false;
          connectBtn.textContent = connectBtn.dataset.defaultLabel || tr("agents.connect", "Подключить");
          if (cancelBtn) cancelBtn.hidden = true;
          await detectNative();
        }
        return;
      }

      const cancelBtn = target?.closest("[data-agent-cancel-btn]");
      if (cancelBtn) {
        try {
          await postNative("cancel");
        } catch {
          // Игнорируем ошибку отмены, если процесс уже завершился.
        }
        return;
      }

      const disconnectBtn = target?.closest("[data-agent-disconnect-local]");
      if (disconnectBtn) {
        const pid = disconnectBtn.dataset.agentDisconnectLocal;
        if (!pid) return;
        disconnectBtn.disabled = true;
        try {
          const result = await postNative("disconnect_local", { provider: pid });
          showBanner(result?.message || tr("agents.local_removed", "Запись удалена из локальной программы."));
          await detectNative();
        } catch {
          showBanner(tr("agents.local_remove_failed", "Не удалось удалить запись из локальной программы."));
        } finally {
          disconnectBtn.disabled = false;
        }
      }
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

