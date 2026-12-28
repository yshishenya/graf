  const initCalendarSettings = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    document.querySelectorAll("[data-calendar-local-datetime], [data-calendar-local-time]").forEach((element) => {
      element.textContent = window.GRAFTime.format(element.getAttribute("datetime"));
    });
    const mutationCopy = {
      connect: tr("calendar.checking_access", "Проверяем доступ…"),
      selection: tr("calendar.saving_selection", "Сохраняем выбор…"),
      sync: tr("calendar.syncing", "Синхронизируем календарь…"),
      disconnect: tr("calendar.disconnecting", "Отключаем календарь…"),
    };
    const initCalendarMutation = (form) => {
      if (!(form instanceof HTMLFormElement) || form.dataset.calendarMutationReady === "true") return;
      form.dataset.calendarMutationReady = "true";
      const kind = form.dataset.calendarMutation || "mutation";
      const submit = form.querySelector("[data-calendar-mutation-submit], button[type='submit']");
      const status = form.querySelector("[data-calendar-mutation-status]");
      const selectionLimit = Number.parseInt(form.dataset.calendarSelectionLimit || "", 10);
      const selectedCalendarCount = () => form.querySelectorAll(
        "input[name='selected_provider_calendar_ids']:checked"
      ).length;
      const showSelectionLimit = () => {
        if (!status) return;
        status.dataset.preserveMessage = "true";
        status.textContent = tr("calendar.selection_limit", "Можно выбрать до {limit} календарей.", { limit: selectionLimit });
        status.hidden = false;
      };
      form.addEventListener("submit", async (event) => {
        if (form.hasAttribute("data-settings-autosave")) return;
        if (Number.isFinite(selectionLimit) && selectedCalendarCount() > selectionLimit) {
          event.preventDefault();
          showSelectionLimit();
          status?.focus?.({ preventScroll: true });
          return;
        }
        if (kind === "sync") event.preventDefault();
        form.dataset.state = "submitting";
        form.setAttribute("aria-busy", "true");
        if (submit) {
          submit.disabled = true;
          submit.dataset.originalLabel = submit.textContent || "";
          submit.textContent = mutationCopy[kind] || tr("calendar.submitting", "Выполняем…");
        }
        if (status) {
          status.textContent = mutationCopy[kind] || tr("calendar.submitting", "Выполняем…");
          status.hidden = false;
        }
        if (kind === "sync") {
          const controller = new AbortController();
          const timeout = window.setTimeout(() => controller.abort(), 10000);
          try {
            const formData = new FormData(form);
            const csrfToken = String(
              formData.get("csrf_token")
              || document.querySelector("meta[name='csrf-token']")?.getAttribute("content")
              || ""
            );
            const headers = { "Accept": "text/html" };
            if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
            const response = await fetch(form.action, {
              method: "POST",
              body: new URLSearchParams(formData),
              credentials: "same-origin",
              signal: controller.signal,
              headers,
            });
            if (!response.ok || (response.redirected && !new URL(response.url).pathname.endsWith("/settings/integrations/calendar"))) throw new Error("calendar_sync_failed");
            const result = new DOMParser().parseFromString(await response.text(), "text/html");
            if (status) status.textContent = result.querySelector(".calendar-notice")?.textContent?.trim()
              || tr("calendar.sync_requested", "Синхронизация запрошена. Состояние обновится автоматически.");
            form.dataset.syncPending = "true";
          } catch (_) {
            if (status) status.textContent = tr("calendar.sync_failed", "Не удалось запросить синхронизацию. Повторите попытку.");
          } finally {
            window.clearTimeout(timeout);
            form.dataset.state = "idle";
            form.removeAttribute("aria-busy");
            if (submit) {
              submit.disabled = false;
              submit.textContent = submit.dataset.originalLabel || tr("calendar.sync_button", "Синхронизировать");
            }
            void refreshCalendarDisplay();
          }
        }
      });
      form.addEventListener("invalid", () => {
        if (!status) return;
        status.textContent = tr("calendar.check_required", "Проверьте обязательные поля.");
        status.hidden = false;
      }, true);
      form.addEventListener("input", () => {
        if (!status || form.hasAttribute("data-settings-autosave") || form.dataset.state === "submitting") return;
        delete status.dataset.preserveMessage;
        status.textContent = "";
        status.hidden = true;
      });
      if (Number.isFinite(selectionLimit)) {
        form.addEventListener("change", (event) => {
          const target = event.target;
          if (!(target instanceof HTMLInputElement)
            || target.name !== "selected_provider_calendar_ids"
            || !target.checked
            || selectedCalendarCount() <= selectionLimit) return;
          target.checked = false;
          showSelectionLimit();
        });
        form.addEventListener("keyup", (event) => {
          const target = event.target;
          if (!(target instanceof HTMLInputElement)
            || target.name !== "selected_provider_calendar_ids"
            || (event.key !== " " && event.key !== "Spacebar")
            || target.checked
            || selectedCalendarCount() !== selectionLimit) return;
          showSelectionLimit();
        });
      }
    };
    document.querySelectorAll("[data-calendar-mutation]").forEach(initCalendarMutation);
    const resultRegion = document.querySelector("[data-calendar-has-result='true'] .calendar-notice");
    if (resultRegion && window.location.search && !resultRegion.dataset.focused) {
      resultRegion.dataset.focused = "true";
      window.setTimeout(() => resultRegion.focus({ preventScroll: true }), 0);
    }
    const dialogOpeners = new WeakMap();
    const restoreDialogFocus = (dialog) => {
      const opener = dialogOpeners.get(dialog);
      dialogOpeners.delete(dialog);
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
    const openCalendarDialog = (dialog, opener) => {
      if (!dialog) return;
      if (opener) dialogOpeners.set(dialog, opener);
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      const firstField = dialog.querySelector("input:not([type='hidden']), button[type='submit'], button:not([data-calendar-provider-close])");
      firstField?.focus({ preventScroll: true });
    };
    const closeCalendarDialog = (dialog) => {
      if (!dialog) return;
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      dialog.querySelector("form")?.reset();
      restoreDialogFocus(dialog);
    };
    document.querySelectorAll("[data-calendar-provider-open]").forEach((button) => {
      if (button.dataset.calendarProviderOpenReady === "true") return;
      button.dataset.calendarProviderOpenReady = "true";
      button.addEventListener("click", () => {
        const dialogId = button.dataset.calendarProviderOpen || "";
        openCalendarDialog(document.getElementById(dialogId), button);
      });
    });
    document.querySelectorAll("[data-calendar-provider-close]").forEach((button) => {
      if (button.dataset.calendarProviderCloseReady === "true") return;
      button.dataset.calendarProviderCloseReady = "true";
      button.addEventListener("click", () => {
        closeCalendarDialog(button.closest("[data-calendar-provider-dialog]"));
      });
    });
    document.querySelectorAll("[data-calendar-provider-dialog]").forEach((dialog) => {
      if (dialog.dataset.calendarProviderDialogReady === "true") return;
      dialog.dataset.calendarProviderDialogReady = "true";
      dialog.addEventListener("close", () => {
        dialog.querySelector("form")?.reset();
        restoreDialogFocus(dialog);
      });
      dialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        closeCalendarDialog(dialog);
      });
      dialog.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        closeCalendarDialog(dialog);
      });
      closeOnBackdropClick(dialog, () => closeCalendarDialog(dialog));
    });
    document.querySelectorAll("[data-calendar-disconnect-cancel]").forEach((button) => {
      if (button.dataset.calendarCancelReady === "true") return;
      button.dataset.calendarCancelReady = "true";
      button.addEventListener("click", () => {
        const details = button.closest("details");
        if (details) details.open = false;
      });
    });
  };

  let calendarRefreshInFlight = false;
  let calendarRefreshListenersReady = false;
  let lastCalendarRefreshAt = 0;

  // Only server-rendered display regions are replaced. Forms and dialogs retain
  // their DOM identity, entered values and focus while a provider is syncing.
  const refreshCalendarDisplay = async () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (calendarRefreshInFlight || document.hidden || !navigator.onLine) return;
    if (!document.querySelector("[data-calendar-live]")) return;
    calendarRefreshInFlight = true;
    const pageURL = window.location.href;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    let domChanged = false;
    try {
      const response = await fetch(pageURL, {
        credentials: "same-origin", cache: "no-store", signal: controller.signal,
        headers: { "Accept": "text/html" },
      });
      if (window.location.href !== pageURL) return;
      if (!response.ok || response.redirected) throw new Error("calendar_refresh_failed");
      const next = new DOMParser().parseFromString(await response.text(), "text/html");
      document.querySelectorAll("[data-calendar-live]").forEach((region) => {
        const replacement = [...next.querySelectorAll("[data-calendar-live]")]
          .find((item) => item.dataset.calendarLive === region.dataset.calendarLive);
        if (!replacement) return;
        const showTitleNext = replacement.dataset.calendarShowTitle || '';
        const showTimeNext = replacement.dataset.calendarShowTime || '';
        const refreshAtNext = replacement.dataset.calendarUpcomingRefreshAt || '';
        const unchanged = (region.dataset.calendarShowTitle || '') === showTitleNext
          && (region.dataset.calendarShowTime || '') === showTimeNext
          && (region.dataset.calendarUpcomingRefreshAt || '') === refreshAtNext
          && region.innerHTML === replacement.innerHTML;
        if (unchanged) return;
        domChanged = true;
        const active = document.activeElement;
        const samePrivacy = region.dataset.calendarShowTitle === replacement.dataset.calendarShowTitle
          && region.dataset.calendarShowTime === replacement.dataset.calendarShowTime;
        const preservedSeries = samePrivacy ? [...region.querySelectorAll('[data-calendar-series]')]
          .filter(panel => panel.open || panel.contains(active)) : [];
        const seriesFocus = preservedSeries.some(panel => panel.contains(active)) ? active : null;
        const focusedLink = region.contains(active) && active instanceof HTMLAnchorElement
          ? active.getAttribute("href") : null;
        // Preserve the details element itself (and its open state).
        if (active === region.querySelector(":scope > summary")) {
          active.innerHTML = replacement.querySelector(":scope > summary")?.innerHTML || active.innerHTML;
          [...region.children].filter((child) => child.tagName !== "SUMMARY").forEach((child) => child.remove());
          [...replacement.children].filter((child) => child.tagName !== "SUMMARY").forEach((child) => region.append(child.cloneNode(true)));
        } else {
          region.innerHTML = replacement.innerHTML;
        }
        preservedSeries.forEach(panel => {
          const nextPanel = [...region.querySelectorAll('[data-calendar-series]')]
            .find(item => item.dataset.calendarSeries === panel.dataset.calendarSeries);
          if (nextPanel) {
            nextPanel.replaceWith(panel);
            if (seriesFocus && panel.contains(seriesFocus)) seriesFocus.focus({preventScroll:true});
            panel.dispatchEvent(new CustomEvent('graf:calendar-series-refresh',{bubbles:true}));
          }
        });
        region.dataset.calendarShowTitle = showTitleNext;
        region.dataset.calendarShowTime = showTimeNext;
        if (refreshAtNext) region.dataset.calendarUpcomingRefreshAt = refreshAtNext;
        else delete region.dataset.calendarUpcomingRefreshAt;
        if (focusedLink && !seriesFocus?.isConnected) {
          const link = [...region.querySelectorAll("a[href]")]
            .find((item) => item.getAttribute("href") === focusedLink);
          (link || region.querySelector("summary"))?.focus({ preventScroll: true });
        }
      });
      document.querySelectorAll("[data-calendar-source]").forEach((source) => {
        const replacement = [...next.querySelectorAll("[data-calendar-source]")]
          .find((item) => item.dataset.calendarSource === source.dataset.calendarSource);
        if (!replacement) return;
        if (source.dataset.state !== replacement.dataset.state) {
          source.dataset.state = replacement.dataset.state;
          domChanged = true;
        }
        const sync = source.querySelector("[data-calendar-mutation='sync'] button[type='submit']");
        const nextSync = replacement.querySelector("[data-calendar-mutation='sync'] button[type='submit']");
        if (sync && nextSync && sync.form?.dataset.state !== "submitting") {
          if (sync.disabled !== nextSync.disabled || sync.textContent !== nextSync.textContent) domChanged = true;
          sync.disabled = nextSync.disabled;
          sync.setAttribute("aria-disabled", String(nextSync.disabled));
          sync.textContent = nextSync.textContent;
          if (sync.form?.dataset.syncPending === "true" && !["queued", "syncing"].includes(replacement.dataset.syncState)) {
            const status = sync.form.querySelector("[data-calendar-mutation-status]");
            if (status) status.textContent = replacement.dataset.syncState === "synced"
              ? tr("calendar.updated", "Календарь обновлен.")
              : replacement.querySelector(".calendar-source-card__states")?.textContent?.trim() || tr("calendar.check_connection", "Проверьте состояние подключения.");
            delete sync.form.dataset.syncPending;
            domChanged = true;
          }
        }
        const form = source.querySelector(".calendar-selection-form");
        const nextForm = replacement.querySelector(".calendar-selection-form");
        if ((!form || (form.dataset.state === "pristine" && !form.contains(document.activeElement))) && Boolean(form) !== Boolean(nextForm)) {
          const pickerRegion = source.querySelector("[data-calendar-picker-region]");
          const nextPickerRegion = replacement.querySelector("[data-calendar-picker-region]");
          if (pickerRegion && nextPickerRegion && pickerRegion.innerHTML !== nextPickerRegion.innerHTML) {
            pickerRegion.innerHTML = nextPickerRegion.innerHTML;
            domChanged = true;
          }
        }
        if (form && nextForm && form.dataset.state === "pristine" && !form.contains(document.activeElement)) {
          const picker = form.querySelector(".calendar-picker");
          const nextPicker = nextForm.querySelector(".calendar-picker");
          if (picker && nextPicker && picker.innerHTML !== nextPicker.innerHTML) {
            picker.innerHTML = nextPicker.innerHTML;
            // Reset baseline after a provider catalog update, without replacing the form.
            form.dispatchEvent(new CustomEvent("calendar:baseline"));
            domChanged = true;
          }
        }
      });
      lastCalendarRefreshAt = Date.now();
      if (domChanged) {
        initCalendarSettings();
        initSettingsFormState();
      }
      document.querySelectorAll("[data-calendar-refresh-status]").forEach((status) => { status.hidden = true; });
    } catch (_) {
      document.querySelectorAll("[data-calendar-refresh-status]").forEach((status) => {
        status.textContent = tr("calendar.refresh_failed", "Не удалось обновить календарь. Проверьте соединение или вход в GRAF. Повторим автоматически.");
        status.hidden = false;
      });
    } finally {
      window.clearTimeout(timeout);
      calendarRefreshInFlight = false;
    }
  };

  const initCalendarUpcomingRefresh = () => {
    if (calendarUpcomingRefreshTimer !== null) window.clearTimeout(calendarUpcomingRefreshTimer);
    calendarUpcomingRefreshTimer = null;
    if (!document.querySelector("[data-calendar-live]")) return;
    if (!calendarRefreshListenersReady) {
      calendarRefreshListenersReady = true;
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && Date.now() - lastCalendarRefreshAt >= 5000) void refreshCalendarDisplay();
      });
      window.addEventListener("online", () => { void refreshCalendarDisplay(); });
    }
    calendarUpcomingRefreshTimer = window.setTimeout(async () => {
      calendarUpcomingRefreshTimer = null;
      await refreshCalendarDisplay();
      initCalendarUpcomingRefresh();
    }, 30000);
  };

