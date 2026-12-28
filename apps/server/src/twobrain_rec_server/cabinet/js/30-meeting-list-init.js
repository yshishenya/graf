  const initMeetingList = () => {
    if (!currentList() || document.body.dataset.cabinetMeetingListReady === "true") {
      updateSelection();
      return;
    }
    document.body.dataset.cabinetMeetingListReady = "true";
    const deleteDialog = document.querySelector("[data-delete-dialog]");
    deleteDialog?.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeDeleteDialog();
    });
    document.body.addEventListener("htmx:beforeRequest", (event) => {
      const isProgressPoll = requestIsMeetingListProgressPoll(event);
      if (isProgressPoll) {
        if (activeMeetingListRequests > 0 || listInteractionIsActive()) {
          event.preventDefault();
          return;
        }
        observeDetachedMeetingListRequest(event);
        rememberProgressPollGeneration(event);
        rememberMeetingListRequestFocus(event);
        return;
      }
      if (requestTargetsMeetingList(event)) {
        beginAuthoritativeMeetingListRequest(event);
        observeDetachedMeetingListRequest(event);
        rememberMeetingListRequestFocus(event);
        const triggeringEvent = event.detail?.requestConfig?.triggeringEvent;
        const triggeringTarget = triggeringEvent?.target;
        const refinementSelector = "#meeting-search, #meeting-status, #meeting-access, [data-filter-reset]";
        const requestShouldAnnounce = (
          triggeringTarget instanceof Element
          && Boolean(triggeringTarget.closest(refinementSelector))
        ) || (
          triggeringEvent?.type === "submit"
          && document.activeElement instanceof Element
          && Boolean(document.activeElement.closest(refinementSelector))
        );
        if (requestShouldAnnounce) {
          meetingResultCountShouldAnnounce = true;
          meetingResultCountHadRefinement ||= Boolean(
            document.querySelector("[data-meeting-result-count]"),
          );
        }
        showMeetingListLoading();
      }
    });
    document.body.addEventListener("htmx:beforeSwap", (event) => {
      if (!requestTargetsMeetingList(event)) return;
      if (meetingListAuthorizationRecoveryKind(event)) return;
      const staleProgressPoll = requestIsMeetingListProgressPoll(event)
        && (progressPollIsStale(event) || listInteractionIsActive());
      const staleAuthoritativeRequest = !requestIsMeetingListProgressPoll(event)
        && authoritativeMeetingListRequestIsStale(event);
      if (staleProgressPoll || staleAuthoritativeRequest) {
        event.preventDefault();
        if (event.detail) event.detail.shouldSwap = false;
        return;
      }
      meetingListRequestGeneration += 1;
      resetProcessingListProjectionState({
        preserveSnapshots: requestIsMeetingListProgressPoll(event),
      });
      rememberMeetingListRequestFocus(event);
    });
    document.body.addEventListener("htmx:afterRequest", finishAuthoritativeMeetingListRequest);
    document.body.addEventListener("htmx:sendError", handleMeetingListRequestError);
    document.body.addEventListener("htmx:timeout", handleMeetingListRequestError);
    document.body.addEventListener("htmx:responseError", handleMeetingListRequestError);
    document.body.addEventListener("change", (event) => {
      if (event.target.closest("[data-meeting-select]")) updateSelection();
    });
    document.body.addEventListener("click", async (event) => {
      const reset = event.target.closest("[data-filter-reset]");
      if (reset) {
        event.preventDefault();
        const form = reset.closest("form") || document.querySelector(".cabinet-list-controls");
        if (!(form instanceof HTMLFormElement)) return;
        const search = form.querySelector("#meeting-search");
        const status = form.querySelector("#meeting-status");
        const access = form.querySelector("#meeting-access");
        if (search) search.value = "";
        if (status) status.value = "";
        if (access) access.value = "";
        syncMeetingListRefinementState(form);
        requestMeetingListRefresh({ restoreFocus: true });
        return;
      }
      if (event.target.closest("[data-list-retry]")) {
        const form = document.querySelector(".cabinet-list-controls");
        if (form instanceof HTMLFormElement) {
          form.requestSubmit();
        }
        return;
      }
      const deleteButton = event.target.closest("[data-row-delete]");
      if (deleteButton) {
        openDeleteDialog([deleteButton.closest("[data-meeting-row]")]);
        return;
      }
      if (event.target.closest("[data-selection-delete]")) {
        openDeleteDialog(selectedRows());
        return;
      }
      if (event.target.closest("[data-clear-selection]")) {
        const returnRow = selectedRows()[0];
        allRows().forEach((row) => {
          const checkbox = row.querySelector("[data-meeting-select]");
          if (checkbox) checkbox.checked = false;
        });
        updateSelection();
        ((returnRow?.isConnected ? rowPrimaryFocusTarget(returnRow) : null)
          || document.querySelector("[data-list-title]"))?.focus({ preventScroll: true });
        return;
      }
      if (event.target.closest("[data-delete-cancel]")) {
        closeDeleteDialog();
        return;
      }
      const selectionToggle = event.target.closest("[data-selection-toggle]");
      if (selectionToggle) {
        const rows = selectableRows();
        const shouldSelectAll = selectedRows().length !== rows.length;
        rows.forEach((row) => {
          const checkbox = row.querySelector("[data-meeting-select]");
          if (checkbox) checkbox.checked = shouldSelectAll;
        });
        updateSelection();
        if (!shouldSelectAll) {
          (rowPrimaryFocusTarget(rows[0]) || document.querySelector("[data-list-title]"))
            ?.focus({ preventScroll: true });
        }
        return;
      }
      const confirm = event.target.closest("[data-delete-confirm]");
      if (confirm) {
        if (!pendingDeleteRows.length) return;
        const dialog = document.querySelector("[data-delete-dialog]");
        const error = dialog?.querySelector("[data-delete-error]");
        if (error) error.hidden = true;
        document.querySelector("#delete-feedback-region")?.replaceChildren();
        confirm.disabled = true;
        confirm.textContent = tr("common.deleting", "Удаляем…");
        const selection = [...pendingDeleteSelection];
        const localOnlyScopeChanged = selection.some((entry) => {
          if (entry.kind !== "local" || !entry.confirmedLocalOnly) return false;
          const current = localRecordingRows.find(item => item.id === entry.localId);
          return !current || current.deletionIsLocalOnly !== true || Boolean(current.meetingId);
        });
        if (localOnlyScopeChanged) {
          confirm.disabled = false;
          confirm.textContent = tr("common.delete", "Удалить");
          const scopeMessage = tr("list.delete_scope_changed", "Одна из локальных записей начала отправляться на сервер, поэтому область удаления изменилась. Удаление не выполнено — проверьте список и выберите записи заново.");
          closeDeleteDialog();
          announceDeletionResult(scopeMessage);
          publishDeletionFeedback(scopeMessage, "warning");
          requestMeetingListRefresh({ restoreFocus: true });
          updateSelection();
          return;
        }
        const bridgeVersion = window.GRAFRecordingDeletionBridgeVersion;
        const hasBridge = supportsRecordingDeletionBridge()
          && Boolean(window.webkit?.messageHandlers?.grafLocalRecording);
        if (selection.some(entry => entry.kind === "local") && !hasBridge) {
          confirm.disabled = false;
          confirm.textContent = tr("common.delete", "Удалить");
          if (error) { error.textContent = tr("list.delete_update_app", "Для удаления локальных записей обновите приложение GRAF."); error.hidden = false; }
          return;
        }
        if (selection.some(entry => entry.confirmedLocalOnly) && bridgeVersion !== 2) {
          confirm.disabled = false;
          confirm.textContent = tr("common.delete", "Удалить");
          if (error) { error.textContent = tr("list.delete_update_app_scope", "Для удаления локальных записей с проверкой области обновите приложение GRAF."); error.hidden = false; }
          return;
        }
        if (hasBridge) {
          if (selection.length > 100) {
            confirm.disabled = false;
            confirm.textContent = tr("common.delete", "Удалить");
            if (error) { error.textContent = tr("list.delete_max_100", "Выберите не более 100 записей."); error.hidden = false; }
            return;
          }
          const result = await requestNativeDeletion(selection);
          confirm.disabled = false;
          confirm.textContent = tr("common.delete", "Удалить");
          closeDeleteDialog();
          if (result.saved) {
            const message = tr("list.delete_native_summary", "Удалено из списка: {accepted}. Ожидают подтверждения: {pending}. Отклонено: {rejected}.", {
              accepted: result.accepted,
              pending: result.pending,
              rejected: result.rejected,
            });
            announceDeletionResult(message);
            if (result.pending || result.rejected) publishDeletionFeedback(message + " " + tr("list.delete_cleanup_hint", "Состояние очистки доступно в разделе «Удаления»."), "warning");
            if (result.accepted === selection.length) {
              selection.forEach(entry => { selectedMeetingIds.delete(recordingRowIdentity(entry.row)); entry.row.remove(); });
            }
            updateMixedResultCount();
            if (!document.activeElement || document.activeElement === document.body) {
              (rowPrimaryFocusTarget(allRows()[0]) || document.querySelector("[data-list-title]"))?.focus({preventScroll: true});
            }
            requestMeetingListRefresh({ restoreFocus: true });
          } else if (result.scopeChanged) {
            const scopeMessage = tr("list.delete_scope_changed", "Одна из локальных записей начала отправляться на сервер, поэтому область удаления изменилась. Удаление не выполнено — проверьте список и выберите записи заново.");
            announceDeletionResult(scopeMessage);
            publishDeletionFeedback(scopeMessage, "warning");
            requestMeetingListRefresh({ restoreFocus: true });
          } else {
            publishDeletionFeedback(result.unknown
              ? tr("list.delete_app_timeout", "Ответ приложения пока не получен. Проверьте раздел «Удаления» перед повторной попыткой.")
              : tr("list.delete_save_failed", "Не удалось сохранить запрос удаления. Повторите попытку."), "error");
          }
          updateSelection();
          return;
        }
        const failedRows = [];
        let deletedCount = 0;
        let missingCount = 0;
        for (const row of pendingDeleteRows) {
          const form = row.querySelector("[data-row-delete-form]");
          if (!form) {
            failedRows.push(row);
            continue;
          }
          try {
            const deletionResult = await submitDeletionForm(form);
            if (deletionResult === "missing") {
              selectedMeetingIds.delete(row.dataset.meetingId);
              revokeManualUploadMeeting(row.dataset.meetingId);
              row.replaceChildren();
              row.removeAttribute("data-meeting-id");
              row.remove();
              missingCount += 1;
              continue;
            }
            if (deletionResult) {
              closeDeleteDialog({ restoreFocus: false });
              renderMeetingListRecovery(deletionResult);
              return;
            }
            const checkbox = row.querySelector("[data-meeting-select]");
            if (checkbox) checkbox.checked = false;
            revokeManualUploadMeeting(row.dataset.meetingId);
            row.remove();
            deletedCount += 1;
          } catch (_err) {
            failedRows.push(row);
          }
        }
        confirm.disabled = false;
        confirm.textContent = tr("common.delete", "Удалить");
        updateSelection();
        if (failedRows.length && error) {
          const failures = failedRows.length;
          const failureMessage = tr("list.delete_partial_failed", "Не удалось удалить {count} {unit}. Попробуйте еще раз.", {
            count: failures,
            unit: trPlural(failures, ["запись", "записи", "записей"], ["recording", "recordings"]),
          });
          error.textContent = failureMessage;
          error.hidden = false;
          pendingDeleteRows = failedRows;
          pendingDeleteSelection = pendingDeleteSelection.filter(entry => failedRows.includes(entry.row));
          confirm.textContent = tr("common.retry", "Повторить");
          publishDeletionFeedback(failureMessage, "error");
          if (deletedCount + missingCount > 0) requestMeetingListRefresh();
          return;
        }
        if (deletedCount > 0) {
          const message = deletedCount === 1
            ? tr("list.delete_one_done", "Запись удалена из списка.")
            : tr("list.delete_many_done", "{deleted_verb} {count} {unit} из списка.", {
                deleted_verb: trPlural(deletedCount, ["Удалена", "Удалено", "Удалено"], ["Removed", "Removed"]),
                count: deletedCount,
                unit: trPlural(deletedCount, ["запись", "записи", "записей"], ["recording", "recordings"]),
              });
          announceDeletionResult(message);
        } else if (missingCount > 0) {
          announceDeletionResult(tr("list.delete_missing_done", "Встреча больше недоступна. Список обновлен."));
        }
        const refreshFocusMeetingIds = [...deleteFocusFallbackIds];
        closeDeleteDialog({ restoreFocus: false });
        if (deletedCount + missingCount > 0 && requestMeetingListRefresh({
          focusMeetingIds: refreshFocusMeetingIds,
          restoreFocus: true,
        })) return;
        document.querySelector("[data-list-title]")?.focus({ preventScroll: true });
        return;
      }
      const row = event.target.closest("[data-meeting-row]");
      if (!row || event.target.closest("a,button,input,.row-select-hit")) return;
      const primaryLink = row.querySelector("[data-meeting-open]");
      primaryLink?.click();
    });
    reconcileMeetingSelection();
  };

  const initListDisclosures = () => {
    const form = document.querySelector(".cabinet-list-controls");
    if (form && form.dataset.refinementReady !== "true") {
      form.dataset.refinementReady = "true";
      const syncRefinementState = () => syncMeetingListRefinementState(form);
      form.addEventListener("input", syncRefinementState);
      form.addEventListener("change", syncRefinementState);
      syncRefinementState();
    }
    document.querySelectorAll("[data-filter-disclosure], [data-sort-disclosure]").forEach((details) => {
      if (details.dataset.disclosureReady === "true") return;
      details.dataset.disclosureReady = "true";
      let keyboardBrowsing = false;
      details.addEventListener("toggle", () => {
        if (!details.open) {
          keyboardBrowsing = false;
          return;
        }
        document.querySelectorAll("[data-filter-disclosure], [data-sort-disclosure]").forEach((peer) => {
          if (peer !== details) peer.open = false;
        });
      });
      if (details.hasAttribute("data-sort-disclosure")) {
        details.addEventListener("pointerdown", () => {
          keyboardBrowsing = false;
        });
        details.addEventListener("focusout", () => {
          keyboardBrowsing = false;
        });
        details.addEventListener("keydown", (event) => {
          if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].includes(event.key)
            || (event.key.length === 1 && event.key !== " " && !event.metaKey && !event.ctrlKey && !event.altKey)) {
            keyboardBrowsing = true;
          } else if (event.key === "Enter" || event.key === " ") {
            if (event.key === "Enter" && keyboardBrowsing && details.open && event.target instanceof HTMLSelectElement) {
              const hadFocus = details.contains(document.activeElement);
              details.open = false;
              if (hadFocus) details.querySelector("summary")?.focus({ preventScroll: true });
            }
            keyboardBrowsing = false;
          }
        });
        details.addEventListener("keyup", (event) => {
          if (event.key === "Enter" || event.key === "Tab") {
            keyboardBrowsing = false;
          }
        });
        details.addEventListener("change", (event) => {
          if (keyboardBrowsing && event.target instanceof HTMLSelectElement) return;
          keyboardBrowsing = false;
          const hadFocus = details.contains(document.activeElement);
          details.open = false;
          if (hadFocus) details.querySelector("summary")?.focus({ preventScroll: true });
        });
      }
    });
    if (document.body.dataset.listDisclosureDismissReady !== "true") {
      document.body.dataset.listDisclosureDismissReady = "true";
      document.body.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog[open]")) return;
        const details = event.target instanceof Element
          ? event.target.closest("[data-filter-disclosure], [data-sort-disclosure]")
          : null;
        const openDisclosure = details?.open
          ? details
          : document.querySelector("[data-filter-disclosure][open], [data-sort-disclosure][open]");
        if (!openDisclosure) return;
        // Mark the key as handled so the sidebar does not fold on the same press.
        event.preventDefault();
        event.stopPropagation();
        const hadFocus = openDisclosure.contains(document.activeElement);
        openDisclosure.open = false;
        if (hadFocus) openDisclosure.querySelector("summary")?.focus({ preventScroll: true });
      });
      document.body.addEventListener("click", (event) => {
        if (!(event.target instanceof Element)) return;
        const filterChoice = event.target.closest("[data-filter-choice]");
        if (filterChoice instanceof HTMLButtonElement) {
          const selectId = filterChoice.dataset.targetSelect;
          const select = selectId ? document.getElementById(selectId) : null;
          if (select instanceof HTMLSelectElement) {
            select.value = filterChoice.dataset.value || "";
            filterChoice.closest(".krisp-menu-group")?.querySelectorAll("[data-filter-choice]").forEach((btn) => {
              btn.classList.toggle("is-selected", btn === filterChoice);
            });
            select.dispatchEvent(new Event("change", { bubbles: true }));
          }
          const details = filterChoice.closest("details");
          if (details) details.open = false;
          return;
        }
        const sortChoice = event.target.closest("[data-sort-choice]");
        if (sortChoice instanceof HTMLButtonElement) {
          const select = document.getElementById("meeting-sort");
          if (select instanceof HTMLSelectElement) {
            select.value = sortChoice.dataset.value || "started_desc";
            sortChoice.closest("[data-sort-disclosure]")?.querySelectorAll("[data-sort-choice]").forEach((btn) => {
              btn.classList.toggle("is-selected", btn === sortChoice);
            });
            select.dispatchEvent(new Event("change", { bubbles: true }));
          }
          const details = sortChoice.closest("details");
          if (details) details.open = false;
          return;
        }
        if (event.target.closest("[data-filter-disclosure], [data-sort-disclosure]")) return;
        document.querySelectorAll("[data-filter-disclosure][open], [data-sort-disclosure][open]").forEach((details) => {
          details.open = false;
        });
      });
    }
  };


  // Автоподгрузка списка: когда конец виден, сама запрашивает следующую порцию.
  // Без скрипта или после ошибки остается обычная ссылка «Показать еще».
  const initMeetingListAutoLoad = () => {
    if (document.body.dataset.meetingListAutoLoadReady !== "true") {
      document.body.dataset.meetingListAutoLoadReady = "true";
      document.body.addEventListener("htmx:afterSettle", () => initMeetingListAutoLoad());
    }
    const link = document.querySelector("[data-meeting-list-more-link]");
    const more = link?.closest("[data-meeting-list-more]");
    if (!link || !more || more.hasAttribute("data-meeting-list-more-armed")) return;
    if (!("IntersectionObserver" in window) || typeof window.htmx?.ajax !== "function") return;
    more.setAttribute("data-meeting-list-more-armed", "");
    const url = new URL(link.href, window.location.href);
    url.hash = "";
    const observer = new IntersectionObserver((entries) => {
      if (!entries.some(entry => entry.isIntersecting) || more.dataset.loading === "true") return;
      more.dataset.loading = "true";
      observer.disconnect();
      const scroller = document.querySelector(".cabinet-main");
      const prevScrollTop = scroller ? scroller.scrollTop : window.scrollY;
      window.htmx.ajax("GET", url.pathname + url.search, {
        target: "#meeting-list-region",
        select: "#meeting-list-region",
        swap: "outerHTML show:none",
      }).then(() => {
        if (scroller) scroller.scrollTop = prevScrollTop;
        else window.scrollTo(window.scrollX, prevScrollTop);
      }).catch(() => {
        more.removeAttribute("data-meeting-list-more-armed");
        more.dataset.loading = "false";
      });
    }, { rootMargin: "0px 0px 400px 0px" });
    observer.observe(more);
  };
