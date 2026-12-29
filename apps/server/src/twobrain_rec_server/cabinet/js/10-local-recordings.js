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

