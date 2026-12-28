  const initSummaryFormats = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    document.querySelectorAll("[data-summary-format-controls]").forEach((controls) => {
      if (controls.dataset.summaryFormatReady === "true") return;
      const button = controls.querySelector("[data-summary-format-button]");
      const info = controls.querySelector(".summary-format-info");
      const refreshButton = controls.querySelector("[data-summary-refresh-button]");
      const listbox = controls.querySelector("[data-summary-format-listbox]");
      const pendingLabel = controls.querySelector("[data-summary-pending-format-label]");
      const status = document.querySelector("[data-summary-candidate-status]");
      const statusLive = status?.querySelector("[data-summary-candidate-live]");
      const statusActions = status?.querySelector("[data-summary-candidate-actions]");
      const popover = controls.querySelector("[data-summary-format-popover]");
      const allFormats = controls.querySelector("[data-summary-format-all]");
      const back = controls.querySelector("[data-summary-format-back]");
      const settings = controls.querySelector("[data-summary-format-settings]");
      const description = controls.querySelector("[data-summary-format-description]");
      const personalHost = controls.querySelector("[data-summary-personal-options]");
      const loadStatus = controls.querySelector("[data-summary-format-load-status]");
      let personalLoading = false;
      let personalLoaded = false;
      const meetingId = controls.dataset.meetingId || "";
      const candidateStorageKey = `graf-summary-candidate-${meetingId}`;
      let currentOutcomeSetId = controls.dataset.currentOutcomeSetId || null;
      let refreshBaselineOutcomeSetId = currentOutcomeSetId;
      let activeTemplate = null;
      let pollingTimer = null;
      let pollAttempts = 0;
      let pollDeadline = 0;
      let pollDelay = 1500;
      let activeRequestIntent = "manual_format";
      let activeRequestIntentId = null;
      let candidateRequestGeneration = 0;
      let candidateRequestInFlightGeneration = null;
      const acceptedFocusKey = `graf-summary-focus-${meetingId}`;
      if (!button || !listbox || !popover) return;
      controls.dataset.summaryFormatReady = "true";
      const options = () => Array.from(listbox.querySelectorAll('[role="option"]'));
      const visibleOptions = () => options().filter((option) => !option.disabled && !option.closest("[hidden]"));
      const close = ({ restoreFocus = true } = {}) => {
        if (popover.matches(":popover-open")) popover.hidePopover();
        popover.hidden = true;
        button.setAttribute("aria-expanded", "false");
        if (restoreFocus && button.isConnected) button.focus({ preventScroll: true });
      };
      const focusOption = (option) => {
        options().forEach((item) => { item.tabIndex = item === option ? 0 : -1; });
        option?.focus({ preventScroll: true });
        if (!option) return;
        const row = option.getBoundingClientRect();
        const list = listbox.getBoundingClientRect();
        const scale = list.height / listbox.offsetHeight || 1;
        // WebKit can truncate fractional scroll offsets at increased zoom.
        if (row.top < list.top) listbox.scrollTop -= Math.ceil((list.top - row.top) / scale);
        else if (row.bottom > list.bottom) listbox.scrollTop += Math.ceil((row.bottom - list.bottom) / scale);
      };
      const focusCurrentFormat = () => {
        const items = visibleOptions();
        focusOption(items.find((item) => item.getAttribute("aria-selected") === "true") || items[0]);
      };
      const sizePopover = () => {
        if (popover.hidden) return;
        const anchor = button.getBoundingClientRect();
        const scale = anchor.width / button.offsetWidth || 1;
        popover.style.maxHeight = `${Math.max(0, Math.min(440, (window.innerHeight - 24) / scale))}px`;
        const bounds = popover.getBoundingClientRect();
        popover.style.left = `${Math.max(12, Math.min(anchor.left, window.innerWidth - bounds.width - 12)) / scale}px`;
        popover.style.top = `${Math.max(12, Math.min(anchor.bottom + 7, window.innerHeight - bounds.height - 12)) / scale}px`;
      };
      const open = (full = false) => {
        if (info) info.open = false;
        popover.hidden = false;
        if (!popover.matches(":popover-open")) popover.showPopover();
        button.setAttribute("aria-expanded", "true");
        listbox.querySelectorAll("[data-summary-format-extra]").forEach((option) => { option.hidden = !full; });
        if (personalHost) personalHost.hidden = !full || !personalHost.children.length;
        if (allFormats) allFormats.hidden = full;
        if (back) back.hidden = !full;
        if (settings) settings.hidden = !full;
        if (loadStatus) loadStatus.hidden = !full || !loadStatus.textContent;
        sizePopover();
        focusCurrentFormat();
      };
      const setBusy = (busy) => {
        if (busy) close({ restoreFocus: false });
        button.disabled = busy;
        controls.querySelectorAll("[data-summary-refresh-button], [data-summary-output-language]").forEach((control) => {
          control.disabled = busy;
        });
        controls.setAttribute("aria-busy", busy ? "true" : "false");
      };
      const selectedOutputLanguage = (trigger = null) => {
        const buttonLang = trigger?.dataset?.outputLanguage?.trim?.() || "";
        if (buttonLang) return buttonLang;
        const select = controls.querySelector("[data-summary-output-language]")
          || document.querySelector("[data-summary-output-language]");
        return select?.value?.trim?.() || "";
      };
      const reloadAfterSummaryChange = (template = activeTemplate) => {
        const templateKey = typeof template === "string" ? template : template?.key;
        const detail = controls.closest("[data-processing-status-url]");
        if (!detail?.isConnected) return;
        void refreshProcessingDetailContentOnce(detail, {
          meeting_id: detail.dataset.meetingId,
          media_revision_id: detail.dataset.mediaRevisionId,
          summary_status: "available",
        }, { forceSummary: true, summaryTemplate: templateKey });
      };
      const showStatus = (message, state = "generating", actions = []) => {
        if (!status || !statusLive || !statusActions) return;
        status.hidden = false;
        status.dataset.state = state;
        statusLive.textContent = message;
        statusActions.replaceChildren();
        const validActions = actions.filter((item) => (
          item
          && typeof item.text === "string"
          && typeof item.action === "function"
        ));
        if (!validActions.length) return;
        validActions.forEach(({ text, action, primary = false }) => {
          const actionButton = document.createElement("button");
          actionButton.type = "button";
          actionButton.textContent = text;
          if (primary) actionButton.className = "button";
          actionButton.addEventListener("click", action);
          statusActions.append(actionButton);
        });
      };
      const candidateErrorCopy = (code) => ({
        summary_transcript_too_large: tr("summary.err.transcript_too_large", "Расшифровка слишком большая для этого действия."),
        summary_transcript_unavailable: tr("summary.err.transcript_unavailable", "Расшифровка пока недоступна. Обновите страницу и попробуйте снова."),
        summary_source_unavailable: tr("summary.err.source_unavailable", "Источник итогов пока недоступен. Обновите страницу и попробуйте снова."),
        transcript_unavailable: tr("summary.err.transcript_unavailable", "Расшифровка пока недоступна. Обновите страницу и попробуйте снова."),
        source_unavailable: tr("summary.err.source_unavailable", "Источник итогов пока недоступен. Обновите страницу и попробуйте снова."),
        summary_transcript_snapshot_invalid: tr("summary.err.transcript_snapshot_invalid", "Расшифровка изменилась. Обновите страницу и попробуйте снова."),
        summary_transcript_changed: tr("summary.err.transcript_changed", "Расшифровка изменилась. Обновите страницу и запросите новый вариант."),
        outcome_transcript_changed: tr("summary.err.transcript_changed", "Расшифровка изменилась. Обновите страницу и запросите новый вариант."),
        summary_dependency_unavailable: tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."),
        summary_generation_unavailable: tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."),
        summary_generation_deferred: tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."),
        summary_generation_retries_exhausted: tr("summary.err.retries_exhausted", "Не удалось завершить подготовку с нескольких попыток. Текущие итоги сохранены."),
        summary_generation_ambiguous: tr("summary.err.ambiguous", "Не удалось подтвердить ответ модели. Обновите статус и повторите позже."),
        summary_generation_blocked: tr("summary.err.blocked", "Это действие сейчас недоступно для выбранных итогов. Обновите страницу."),
        summary_prompt_resolution_conflict: tr("summary.err.prompt_conflict", "Настройки формата изменились. Обновите страницу и попробуйте снова."),
        summary_prompt_invalid: tr("summary.err.prompt_invalid", "Настройки выбранного формата недоступны. Выберите другой формат."),
        summary_prompt_revoked: tr("summary.err.prompt_revoked", "Настройки выбранного формата обновились или недоступны. Выберите формат еще раз."),
        summary_prompt_snapshot_corrupt: tr("summary.err.prompt_invalid", "Настройки выбранного формата недоступны. Выберите другой формат."),
        summary_prompt_not_selected: tr("summary.err.prompt_not_selected", "Не удалось определить настройки формата. Выберите формат еще раз."),
        prompt_invalid: tr("summary.err.prompt_invalid", "Настройки выбранного формата недоступны. Выберите другой формат."),
        summary_generation_in_progress: tr("summary.err.in_progress", "Другой вариант уже готовится. Обновите статус через несколько секунд."),
        generation_in_progress: tr("summary.err.in_progress", "Другой вариант уже готовится. Обновите статус через несколько секунд."),
        generation_call_not_completed: tr("summary.err.call_incomplete", "Ответ модели не был сохранен полностью. Обновите статус."),
        generation_call_content_incomplete: tr("summary.err.call_incomplete", "Ответ модели не был сохранен полностью. Обновите статус."),
        generation_call_content_hash_mismatch: tr("summary.err.hash_mismatch", "Не удалось проверить сохраненный ответ. Обновите статус."),
        content_unavailable: tr("summary.err.call_incomplete", "Ответ модели не был сохранен полностью. Обновите статус."),
        input_too_large: tr("summary.err.input_too_large", "Расшифровка слишком большая для генерации итогов. Расшифровка и текущие итоги сохранены."),
        summary_revision_conflict: tr("summary.err.revision_conflict", "Итоги уже изменились. Обновите страницу."),
        revision_changed: tr("summary.err.revision_conflict", "Итоги уже изменились. Обновите страницу."),
        summary_result_invalid: tr("summary.err.result_invalid", "Модель вернула неподтвержденный результат. Можно попробовать другой вариант."),
        result_invalid: tr("summary.err.result_invalid", "Модель вернула неподтвержденный результат. Можно попробовать другой вариант."),
        source_changed: tr("summary.err.transcript_changed", "Расшифровка изменилась. Обновите страницу и запросите новый вариант."),
        template_unavailable: tr("summary.err.template_unavailable", "Этот формат больше недоступен. Выберите другой формат."),
        summary_type_not_found: tr("summary.err.type_not_found", "Выбранный формат не найден. Выберите другой активный формат."),
        summary_type_unavailable: tr("summary.err.type_unavailable", "Выбранный формат больше недоступен. Выберите другой активный формат."),
        summary_type_retired: tr("summary.err.type_retired", "Этот формат больше не поддерживается. Выберите другой активный формат."),
        provider_outcome_unknown: tr("summary.err.provider_unknown", "Не удалось подтвердить ответ модели. Проверьте статус и повторите позже."),
        temporary_unavailable: tr("summary.err.temporary_unavailable", "Сервис временно недоступен. Текущие итоги сохранены."),
        prompt_unavailable: tr("summary.err.prompt_unavailable", "Настройки формата временно недоступны. Текущие итоги сохранены."),
        provider_unavailable: tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."),
        summary_request_unavailable: tr("summary.err.request_unavailable", "Не удалось связаться с сервисом итогов. Текущие итоги сохранены."),
        summary_poll_unavailable: tr("summary.err.poll_unavailable", "Не удалось обновить статус нового варианта. Текущие итоги сохранены."),
        summary_candidate_not_found: tr("summary.err.candidate_not_found", "Новый вариант больше недоступен. Обновите страницу."),
        summary_generation_forbidden: tr("summary.err.forbidden", "У вас больше нет доступа к созданию итогов."),
        generation_failed: tr("summary.err.generation_failed", "Не удалось проверить новый вариант. Обновите страницу."),
        meeting_deleting: tr("summary.err.meeting_deleting", "Встреча удаляется. Новый вариант создать нельзя."),
        meeting_deleted: tr("summary.err.meeting_deleted", "Встреча удалена."),
        cancelled: tr("summary.err.cancelled", "Подготовка нового варианта отменена."),
        dismissed: tr("summary.err.dismissed", "Вариант закрыт. Текущие итоги сохранены."),
        meeting_deletion_active: tr("summary.err.meeting_deletion_active", "Встреча удаляется. Новый вариант больше недоступен."),
        summary_candidate_expired: tr("summary.err.candidate_expired", "Вариант устарел. Текущие итоги сохранены."),
        summary_same_format_noop: tr("summary.err.same_format_noop", "Этот формат уже выбран. Нажмите «Обновить итоги», чтобы создать новый вариант."),
        summary_template_unavailable: tr("summary.err.type_unavailable", "Выбранный формат больше недоступен. Выберите другой активный формат."),
        summary_refresh_intent_missing: tr("summary.err.refresh_intent_missing", "Не удалось подтвердить обновление. Выберите «Обновить итоги» еще раз."),
        summary_source_revision_stale: tr("summary.err.source_revision_stale", "Расшифровка изменилась. Текущие итоги сохранены.")
      }[code] || tr("summary.err.generic", "Не удалось подготовить новый вариант. Текущие итоги сохранены."));
      const retryCandidateAction = (candidate = {}) => {
        if (typeof candidate === "string") {
          if ([
            "meeting_deleting", "meeting_deletion_active", "meeting_deleted",
            "summary_candidate_expired", "summary_candidate_not_found",
            "summary_candidate_state_invalid", "summary_candidate_unavailable",
            "summary_resolution_forbidden", "summary_revision_conflict",
            "summary_same_format_noop", "summary_source_revision_stale",
            "summary_generation_in_progress"
          ].includes(candidate)) {
            return { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true };
          }
          if (candidate === "summary_template_unavailable") {
            return { text: tr("summary.action.choose_format", "Выбрать формат"), action: openFormatPicker, primary: true };
          }
          return { text: tr("summary.action.refresh_notes", "Обновить итоги"), action: () => requestCurrentRefresh(), primary: true };
        }
        if (candidate.next_action === "new_candidate") {
          const template = templateFromCandidate(candidate) || activeTemplate;
          return {
            text: tr("summary.action.create_new_variant", "Создать новый вариант"),
            action: () => template && requestCandidate(template, {
              requestIntent: "manual_refresh",
              requestIntentId: newRequestIntentId()
            }),
            primary: true
          };
        }
        if (candidate.retryable) {
          const template = templateFromCandidate(candidate) || activeTemplate;
          return {
            text: tr("summary.action.try_again", "Попробовать еще раз"),
            action: () => template && requestCandidate(template, {
              requestIntent: "manual_refresh",
              requestIntentId: newRequestIntentId()
            }),
            primary: true
          };
        }
        if (candidate.next_action === "refresh" || candidate.next_action === "refresh_status") {
          return { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true };
        }
        return null;
      };
      const candidateErrorAction = (code, template, error = null) => {
        const transientTransportFailure = !code
          || error?.name === "TypeError"
          || error?.status >= 500
          || [408, 425, 429].includes(error?.status);
        if (transientTransportFailure) {
          return {
            text: tr("summary.action.try_again", "Попробовать еще раз"),
            action: () => template && requestCandidate(template, {
              requestIntent: "manual_refresh",
              requestIntentId: newRequestIntentId()
            }),
            primary: true
          };
        }
        if ([
          "summary_revision_conflict",
          "summary_transcript_changed",
          "outcome_transcript_changed",
          "summary_prompt_resolution_conflict",
          "summary_prompt_revoked",
          "summary_template_unavailable",
          "summary_type_not_found",
          "summary_type_unavailable",
          "summary_type_retired",
          "summary_transcript_unavailable",
          "summary_source_unavailable",
          "summary_prompt_invalid",
          "summary_prompt_snapshot_corrupt",
          "summary_prompt_not_selected",
          "summary_generation_in_progress",
          "summary_generation_blocked",
          "summary_generation_ambiguous",
          "generation_call_not_completed",
          "generation_call_content_incomplete",
          "generation_call_content_hash_mismatch",
          "summary_candidate_not_found",
          "summary_generation_forbidden"
        ].includes(code)) {
          return { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true };
        }
        if ([
          "summary_dependency_unavailable",
          "summary_generation_unavailable",
          "summary_generation_deferred",
          "summary_generation_retries_exhausted",
          "summary_result_invalid",
          "summary_dispatch_unavailable",
          "summary_dispatch_retries_exhausted",
          "summary_request_unavailable",
          "summary_poll_unavailable",
          "langfuse_prompt_unavailable",
          "langfuse_credential_unavailable",
          "prompt_snapshot_export_unavailable",
          "litellm_endpoint_unavailable",
          "litellm_unavailable",
          "litellm_retryable_response"
        ].includes(code)) {
          return {
            text: tr("summary.action.try_again", "Попробовать еще раз"),
            action: () => template && requestCandidate(template, {
              requestIntent: "manual_refresh",
              requestIntentId: newRequestIntentId()
            }),
            primary: true
          };
        }
        return null;
      };
      const openFormatPicker = () => {
        open(true);
        void loadPersonalFormats();
      };
      const retryTerminalCandidateAction = (code = "") => retryCandidateAction(code);
      const templateFromCandidate = (candidate) => {
        if (!candidate) return null;
        const safeCandidate = candidate || {};
        const provenance = safeCandidate.provenance || {};
        const candidateKey = provenance.template_key || safeCandidate.template_key || "";
        const candidateId = provenance.template_id || safeCandidate.template_id || null;
        const candidateVersion = Number(provenance.template_version || candidate.template_version || "1");
        if (!candidateKey || !Number.isInteger(candidateVersion)) return null;
        const option = options().find((item) => (
          item.dataset.templateKey === candidateKey
          && Number(item.dataset.templateVersion || "1") === candidateVersion
          && (item.dataset.templateId || null) === candidateId
        ));
        if (option) return templateFrom(option);
        return {
          id: candidateId,
          key: candidateKey,
          version: candidateVersion,
          name: candidate?.format_name || candidate?.template_name || candidateKey
        };
      };
      const resumeCandidatePolling = (candidate, generation = candidateRequestGeneration) => {
        if (generation !== candidateRequestGeneration) return;
        pollAttempts = 0;
        pollDeadline = Date.now() + 5 * 60 * 1000;
        pollDelay = 1500;
        setBusy(true);
        showStatus(tr("summary.status.checking_version", "Проверяем новую версию. Текущие итоги остаются доступны."));
        schedulePoll(candidate, generation);
      };
      const mutate = async (url, method, body) => {
        const response = await fetch(url, {
          method,
          credentials: "same-origin",
          cache: "no-store",
          headers: {
            "Content-Type": "application/json",
            ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {})
          },
          body: body === undefined ? undefined : JSON.stringify(body)
        });
        if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: summaryActionProblemCodes })) {
          throw meetingDetailRecoveredError();
        }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
          const error = new Error(payload.code || (response.status >= 500 ? "summary_request_unavailable" : "summary_request_failed"));
          error.status = response.status;
          throw error;
        }
        return payload;
      };
      const renderCandidate = (candidate, generation = candidateRequestGeneration) => {
        if (generation !== candidateRequestGeneration) return false;
        if (Object.prototype.hasOwnProperty.call(candidate, "current_outcome_set_id")) {
          currentOutcomeSetId = candidate.current_outcome_set_id || null;
        }
        if (candidate.state === "generating") {
          if (candidate.reason_code === "temporary_unavailable") {
            window.clearTimeout(pollingTimer);
            pollingTimer = null;
            setBusy(false);
            if (pendingLabel) pendingLabel.hidden = true;
            const retry = retryCandidateAction(candidate);
            showStatus(candidateErrorCopy(candidate.reason_code), "failed", retry ? [retry] : []);
            return;
          }
          window.sessionStorage.setItem(candidateStorageKey, JSON.stringify({
            poll_url: candidate.poll_url,
            template: activeTemplate,
            requestIntent: activeRequestIntent,
            requestIntentId: activeRequestIntentId,
            pollAttempts,
            pollDeadline,
            pollDelay
          }));
          if (pendingLabel) {
            pendingLabel.hidden = false;
            pendingLabel.textContent = activeTemplate?.name
              ? tr("summary.pending_named", "Готовим вариант: {name}", { name: activeTemplate.name })
              : tr("summary.pending_generic", "Готовим новый вариант");
          }
          showStatus(tr("summary.status.preparing_format", "Готовим формат «{name}». Текущие итоги остаются доступны.", {
            name: candidate.format_name || activeTemplate?.name || tr("summary.notes_genitive", "итогов"),
          }));
          return;
        }
        window.clearTimeout(pollingTimer);
        window.sessionStorage.removeItem(candidateStorageKey);
        pollingTimer = null;
        setBusy(false);
        if (pendingLabel) pendingLabel.hidden = true;
        if (candidate.state === "ready") {
          showStatus(
            tr("summary.status.ready_reload", "Новая версия «{name}» проверена. Обновите экран, чтобы увидеть результат.", {
              name: candidate.format_name || activeTemplate?.name || tr("summary.notes_genitive", "итогов"),
            }),
            "ready",
            [{ text: tr("summary.action.refresh_view", "Обновить экран"), action: reloadAfterSummaryChange, primary: true }],
          );
          return;
        }
        if (candidate.state === "accepted") {
          showStatus(tr("summary.status.accepted", "Итоги обновлены. Обновляем экран."), "ready");
          window.setTimeout(reloadAfterSummaryChange, 0);
          return;
        }
        if (candidate.state === "expired") {
          const retry = retryCandidateAction(candidate) || {
            text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
          };
          showStatus(tr("summary.status.expired", "Новая версия устарела. Текущие итоги сохранены — запустите обновление еще раз."), "failed", [
            retry
          ]);
          return;
        }
        if (candidate.state === "stale") {
          const retry = retryCandidateAction(candidate) || {
            text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
          };
          showStatus(tr("summary.status.stale", "Расшифровка изменилась, поэтому новая версия закрыта. Текущие итоги сохранены."), "failed", [
            retry
          ]);
          return;
        }
        if (candidate.state === "blocked") {
          const retry = retryCandidateAction(candidate) || {
            text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
          };
          showStatus(tr("summary.err.service_unavailable", "Сервис генерации временно недоступен. Текущие итоги сохранены."), "failed", [
            retry
          ]);
          return;
        }
        if (candidate.state === "closed") {
          const retry = retryCandidateAction(candidate) || {
            text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
          };
          showStatus(tr("summary.status.closed", "Вариант закрыт, текущие итоги сохранены."), "failed", [
            retry
          ]);
          return;
        }
        const retry = retryCandidateAction(candidate) || {
          text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true
        };
        showStatus(tr("summary.err.generic", "Не удалось подготовить новый вариант. Текущие итоги сохранены."), "failed", [retry]);
        return true;
      };
      const schedulePoll = (candidate, generation = candidateRequestGeneration) => {
        const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
        if (generation !== candidateRequestGeneration || !controls.isConnected) return;
        window.clearTimeout(pollingTimer);
        pollingTimer = null;
        if (document.hidden) {
          setBusy(false);
          showStatus(tr("summary.status.paused_background", "Проверка приостановлена в фоне. Она продолжится при возвращении."), "generating", [
            { text: tr("common.continue", "Продолжить"), action: () => resumeCandidatePolling(candidate, generation), primary: true }
          ]);
          return;
        }
        if (pollAttempts >= 40 || (pollDeadline && Date.now() >= pollDeadline)) {
          pollDelay = 15000;
          showStatus(tr("summary.status.slow", "Подготовка занимает больше обычного. Продолжим проверять автоматически."), "slow");
        }
        pollingTimer = window.setTimeout(() => {
          pollingTimer = null;
          pollCandidate(candidate, generation);
        }, pollDelay);
      };
      const pollCandidate = async (candidate, generation = candidateRequestGeneration) => {
        if (generation !== candidateRequestGeneration || !controls.isConnected) return;
        if (document.hidden) {
          pollingTimer = null;
          setBusy(false);
          showStatus(tr("summary.status.paused_background", "Проверка приостановлена в фоне. Она продолжится при возвращении."), "generating", [
            { text: tr("common.continue", "Продолжить"), action: () => resumeCandidatePolling(candidate, generation), primary: true }
          ]);
          return;
        }
        pollAttempts += 1;
        try {
          const response = await fetch(candidate.poll_url, { credentials: "same-origin", cache: "no-store" });
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: summaryActionProblemCodes })) {
            throw meetingDetailRecoveredError();
          }
          if (!response.ok) {
            const payload = await response.json().catch(() => ({}));
            const error = new Error(payload.code || (response.status === 404
              ? "summary_candidate_not_found"
              : "summary_poll_failed"));
            error.status = response.status;
            throw error;
          }
          const next = await response.json();
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          renderCandidate(next, generation);
          if (next.state === "generating") {
            pollDelay = Math.min(10000, Math.round(pollDelay * 1.5));
            schedulePoll(next, generation);
          }
        } catch (error) {
          if (isMeetingDetailRecoveredError(error)) return;
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          pollingTimer = null;
          setBusy(false);
          const code = error instanceof Error ? error.message : "";
          const transientPollFailure = !code
            || error instanceof TypeError
            || code === "summary_poll_failed"
            || code === "summary_poll_unavailable"
            || code === "summary_request_unavailable"
            || error?.status >= 500
            || [408, 425, 429].includes(error?.status);
          const retry = transientPollFailure
            ? {
                text: tr("summary.action.check_again", "Проверить снова"),
                action: () => resumeCandidatePolling(candidate, generation),
                primary: true
              }
            : retryTerminalCandidateAction(code);
          showStatus(
            transientPollFailure
              ? tr("summary.status.poll_failed", "Не удалось обновить новый вариант. Текущие итоги сохранены.")
              : candidateErrorCopy(code),
            "failed",
            retry ? [retry] : []
          );
          if (transientPollFailure) {
            pollDelay = 15000;
            schedulePoll(candidate, generation);
          }
        }
      };
      const requestCandidate = async (template, {
        requestIntent = "manual_format",
        requestIntentId = null,
        outputLanguage = null
      } = {}) => {
        if (!template || !meetingId) return;
        const generation = ++candidateRequestGeneration;
        candidateRequestInFlightGeneration = generation;
        activeTemplate = template;
        activeRequestIntent = requestIntent;
        activeRequestIntentId = requestIntentId;
        const currentTemplateKey = controls.dataset.currentTemplateKey || "";
        const currentTemplateVersion = Number(controls.dataset.currentTemplateVersion || "1");
        const resolvedOutputLanguage = outputLanguage || selectedOutputLanguage();
        if (
          requestIntent === "manual_format"
          && (!resolvedOutputLanguage || resolvedOutputLanguage === "auto")
          && template.key === currentTemplateKey
          && template.version === currentTemplateVersion
        ) {
          candidateRequestInFlightGeneration = null;
          setBusy(false);
          showStatus(
            tr("summary.err.same_format_noop", "Этот формат уже выбран. Нажмите «Обновить итоги», чтобы создать новый вариант."),
            "ready",
            [{
              text: tr("summary.action.refresh_notes", "Обновить итоги"),
              action: () => requestCurrentRefresh(),
              primary: true
            }]
          );
          return;
        }
        setBusy(true);
        if (pendingLabel) {
          pendingLabel.hidden = false;
          pendingLabel.textContent = tr("summary.pending_named", "Готовим вариант: {name}", { name: template.name });
        }
        showStatus(tr("summary.status.preparing_format", "Готовим формат «{name}». Текущие итоги остаются доступны.", { name: template.name }));
        try {
          const expectedCurrentOutcomeSetId = await currentOutcomeSetIdForTemplate(template);
          const body = {
            template_key: template.key,
            template_id: template.id || null,
            template_version: template.version,
            expected_current_outcome_set_id: expectedCurrentOutcomeSetId,
            request_intent: requestIntent
          };
          if (requestIntentId) body.request_intent_id = requestIntentId;
          if (resolvedOutputLanguage) body.output_language = resolvedOutputLanguage;
          const candidate = await mutate(
            `/api/v1/cabinet/meetings/${meetingId}/summary-candidates`,
            "POST",
            body
          );
          if (candidate.state === "generating") {
            pollAttempts = 0;
            pollDeadline = Date.now() + 5 * 60 * 1000;
            pollDelay = 1500;
          }
          if (generation !== candidateRequestGeneration) return;
          renderCandidate(candidate, generation);
          if (candidate.state === "generating") schedulePoll(candidate, generation);
        } catch (error) {
          if (isMeetingDetailRecoveredError(error)) return;
          if (generation !== candidateRequestGeneration) return;
          setBusy(false);
          if (pendingLabel) pendingLabel.hidden = true;
          const code = error instanceof Error ? error.message : "";
          const retry = code === "summary_template_unavailable"
            ? retryCandidateAction(code)
            : candidateErrorAction(code, activeTemplate, error)
              || { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true };
          showStatus(candidateErrorCopy(code), "failed", [retry]);
        } finally {
          if (generation === candidateRequestGeneration) candidateRequestInFlightGeneration = null;
        }
      };
      const currentTemplate = async () => {
        const key = controls.dataset.currentTemplateKey || "";
        const version = Number(controls.dataset.currentTemplateVersion || "1");
        const name = controls.dataset.currentTemplateName || tr("summary.notes_genitive", "итогов");
        const local = options().find((option) => option.dataset.templateKey === key);
        if (local) return templateFrom(local);
        try {
          const response = await fetch("/api/v1/cabinet/summary-templates", {
            credentials: "same-origin",
            cache: "no-store"
          });
          if (response.ok) {
            const payload = await response.json();
            const template = [...(payload.recommended || []), ...(payload.personal || [])]
              .find((candidate) => candidate.template_key === key);
            if (template) {
              return {
                id: template.template_id || null,
                key: template.template_key,
                version: Number(template.version),
                name: template.name
              };
            }
          }
        } catch (_error) {
          // The picker still provides active alternatives when refresh lookup fails.
        }
        return { id: controls.dataset.currentTemplateId || null, key, version, name };
      };
      const currentOutcomeSetIdForTemplate = async (template) => {
        if (!template?.key) return null;
        const currentKey = controls.dataset.currentTemplateKey || "";
        const currentVersion = Number(controls.dataset.currentTemplateVersion || "1");
        if (template.key === currentKey && template.version === currentVersion) {
          return currentOutcomeSetId;
        }
        const response = await fetch(
          `/api/v1/cabinet/meetings/${meetingId}/summaries/${encodeURIComponent(template.key)}`,
          { credentials: "same-origin", cache: "no-store" }
        );
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
          const error = new Error(payload.code || "summary_poll_unavailable");
          error.status = response.status;
          throw error;
        }
        return payload.current_outcome_set_id || null;
      };
       const pollSummaryRefresh = async (template, generation) => {
        const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
        if (generation !== candidateRequestGeneration || !controls.isConnected) return;
        if (document.hidden) {
          pollingTimer = window.setTimeout(() => pollSummaryRefresh(template, generation), 15000);
          return;
        }
        try {
          const response = await fetch(
            `/api/v1/cabinet/meetings/${meetingId}/summaries/${encodeURIComponent(template.key)}`,
            { credentials: "same-origin", cache: "no-store" }
          );
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: summaryActionProblemCodes })) {
            throw meetingDetailRecoveredError();
          }
          const payload = await response.json().catch(() => ({}));
          if (!response.ok) {
            const error = new Error(payload.code || "summary_poll_unavailable");
            error.status = response.status;
            throw error;
          }
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          currentOutcomeSetId = payload.current_outcome_set_id || currentOutcomeSetId;
          const state = payload.catalog_entry?.generation_state;
          const retryWaiting = ["blocked", "deferred"].includes(state)
            && Boolean(payload.attempt?.poll_after_ms);
          if (["preparing", "updating"].includes(state) || retryWaiting) {
            showStatus(tr("summary.status.refreshing", "Обновляем итоги. Текущие итоги остаются доступны."));
            pollingTimer = window.setTimeout(() => pollSummaryRefresh(template, generation), Date.now() > pollDeadline ? 15000 : 3000);
            return;
          }
          pollingTimer = null;
          candidateRequestInFlightGeneration = null;
          setBusy(false);
          if (payload.current_outcome_set_id && payload.current_outcome_set_id !== refreshBaselineOutcomeSetId && state === "idle") {
            showStatus(tr("summary.status.accepted", "Итоги обновлены. Обновляем экран."), "ready");
            window.setTimeout(() => reloadAfterSummaryChange(template), 0);
          } else {
            showStatus(tr("summary.status.refresh_incomplete", "Обновление не завершено. Текущие итоги сохранены."), "failed", [
              { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true }
            ]);
          }
        } catch (error) {
          if (isMeetingDetailRecoveredError(error) || generation !== candidateRequestGeneration || !controls.isConnected) return;
          if (error instanceof TypeError || !error.status || error.status >= 500 || [408, 425, 429].includes(error.status)) {
            showStatus(tr("summary.status.offline_retry", "Связь временно недоступна. Продолжим проверять автоматически."), "slow");
            pollingTimer = window.setTimeout(() => pollSummaryRefresh(template, generation), 15000);
            return;
          }
          pollingTimer = null;
          candidateRequestInFlightGeneration = null;
          setBusy(false);
          const code = error instanceof Error ? error.message : "summary_poll_unavailable";
          showStatus(candidateErrorCopy(code), "failed", [
            { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true }
          ]);
        }
      };
      const requestSummaryRefresh = async (template, requestIntentId, generation, outputLanguage = "") => {
        if (!template?.key || generation !== candidateRequestGeneration) return;
        activeTemplate = template;
        activeRequestIntent = "manual_refresh";
        activeRequestIntentId = requestIntentId;
        setBusy(true);
        showStatus(tr("summary.status.refreshing", "Обновляем итоги. Текущие итоги остаются доступны."));
        try {
          refreshBaselineOutcomeSetId = await currentOutcomeSetIdForTemplate(template);
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
          const resolvedOutputLanguage = outputLanguage || selectedOutputLanguage();
          const refreshBody = {
            schema_version: 1,
            idempotency_key: requestIntentId,
            expected_current_outcome_set_id: refreshBaselineOutcomeSetId,
            template_id: template.id || null,
            template_version: template.version,
            generation_options: resolvedOutputLanguage ? { output_language: resolvedOutputLanguage } : {}
          };
          if (resolvedOutputLanguage) refreshBody.output_language = resolvedOutputLanguage;
          const payload = await mutate(
            `/api/v1/cabinet/meetings/${meetingId}/summaries/${encodeURIComponent(template.key)}/refresh`,
            "POST",
            refreshBody
          );
          if (generation !== candidateRequestGeneration) return;
          currentOutcomeSetId = payload.current_outcome_set_id || currentOutcomeSetId;
          pollAttempts = 0;
          pollDeadline = Date.now() + 5 * 60 * 1000;
          pollDelay = 1200;
          showStatus(tr("summary.status.refreshing", "Обновляем итоги. Текущие итоги остаются доступны."));
          pollingTimer = window.setTimeout(() => pollSummaryRefresh(template, generation), pollDelay);
        } catch (error) {
          if (isMeetingDetailRecoveredError(error) || generation !== candidateRequestGeneration) return;
          setBusy(false);
          candidateRequestInFlightGeneration = null;
          const code = error instanceof Error ? error.message : "summary_request_unavailable";
          showStatus(candidateErrorCopy(code), "failed", [
            { text: tr("common.refresh_page", "Обновить страницу"), action: () => window.location.reload(), primary: true }
          ]);
        }
       };
      const requestCurrentRefresh = async (trigger = null) => {
        // Invalidate an in-flight history load before resolving the current template.
        const refreshGeneration = ++candidateRequestGeneration;
        candidateRequestInFlightGeneration = refreshGeneration;
        const outputLanguage = selectedOutputLanguage(trigger instanceof Element ? trigger : null);
        const template = await currentTemplate();
        if (refreshGeneration !== candidateRequestGeneration) return;
        if (!template.key) {
          candidateRequestInFlightGeneration = null;
          openFormatPicker();
          return;
        }
        await requestSummaryRefresh(template, newRequestIntentId(), refreshGeneration, outputLanguage);
      };
      const newRequestIntentId = () => typeof window.crypto?.randomUUID === "function"
          ? window.crypto.randomUUID()
          : (() => {
              const bytes = new Uint8Array(16);
              if (typeof window.crypto?.getRandomValues === "function") {
                window.crypto.getRandomValues(bytes);
              } else {
                for (let index = 0; index < bytes.length; index += 1) {
                  bytes[index] = Math.floor(Math.random() * 256);
                }
              }
              bytes[6] = (bytes[6] & 0x0f) | 0x40;
              bytes[8] = (bytes[8] & 0x3f) | 0x80;
              const hex = [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
              return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
            })();
      const requestTemplateVariant = async (template, outputLanguage = "") => {
        if (!template?.key || !meetingId) return;
        const generation = ++candidateRequestGeneration;
        candidateRequestInFlightGeneration = generation;
        setBusy(true);
        const resolvedOutputLanguage = outputLanguage || selectedOutputLanguage();
        try {
          if (!resolvedOutputLanguage || resolvedOutputLanguage === "auto") {
            const response = await fetch(
              `/api/v1/cabinet/meetings/${meetingId}/summaries/${encodeURIComponent(template.key)}`,
              { credentials: "same-origin", cache: "no-store" }
            );
            if (generation !== candidateRequestGeneration || !controls.isConnected) return;
            if (response.ok) {
              const payload = await response.json().catch(() => ({}));
              if (generation !== candidateRequestGeneration || !controls.isConnected) return;
              if (
                payload?.current_outcome_set_id
                && (!payload?.catalog_entry || payload.catalog_entry.result_state === "ready")
              ) {
                activeTemplate = template;
                if (candidateRequestInFlightGeneration === generation) candidateRequestInFlightGeneration = null;
                setBusy(false);
                reloadAfterSummaryChange(template);
                return;
              }
            }
          }
        } catch (_error) {
          if (generation !== candidateRequestGeneration || !controls.isConnected) return;
        }
        await requestCandidate(template, { requestIntent: "manual_format", outputLanguage: resolvedOutputLanguage });
      };
      const refreshButtons = controls.querySelectorAll("[data-summary-refresh-button]");
      refreshButtons.forEach((btn) => {
        btn.addEventListener("click", () => requestCurrentRefresh(btn));
      });
      if (!refreshButtons.length && refreshButton) {
        refreshButton.addEventListener("click", () => requestCurrentRefresh(refreshButton));
      }
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && pollingTimer === null && candidateRequestInFlightGeneration === null) {
          const stored = window.sessionStorage.getItem(candidateStorageKey);
          if (!stored) return;
          try {
            const resumed = JSON.parse(stored);
            if (resumed?.poll_url) {
              activeTemplate = resumed.template?.key && Number.isInteger(resumed.template?.version)
                ? resumed.template
                : null;
              activeRequestIntent = resumed.requestIntent || "manual_format";
              activeRequestIntentId = resumed.requestIntentId || null;
              pollAttempts = Number(resumed.pollAttempts || 0);
              pollDeadline = Number(resumed.pollDeadline || (Date.now() + 5 * 60 * 1000));
              pollDelay = Number(resumed.pollDelay || 1500);
              setBusy(true);
              schedulePoll({ poll_url: resumed.poll_url }, candidateRequestGeneration);
            }
          } catch (_error) {
            // The normal request path will recreate the durable candidate state.
          }
        }
      });
      const isCurrentFormat = (template) => {
        if (!template || !currentOutcomeSetId) return false;
        const currentKey = controls.dataset.currentSummaryFormatKey || "";
        if (currentKey !== template.key) return false;
        const currentTemplateId = controls.dataset.currentSummaryFormatTemplateId || "";
        const currentVersion = Number(controls.dataset.currentSummaryFormatVersion || "0");
        if (template.id) {
          return Boolean(currentTemplateId)
            && currentTemplateId === template.id
            && currentVersion === template.version;
        }
        return currentVersion === template.version;
      };
      const showCurrentFormatAction = (template) => {
        activeTemplate = template;
        showStatus(
          tr("summary.status.already_selected", "Этот формат уже выбран. Если хотите обновить итоги, создайте новый вариант."),
          "ready",
          [{
            text: tr("summary.action.create_new_variant", "Создать новый вариант"),
            action: () => requestCurrentRefresh(),
            primary: true
          }]
        );
      };
      const templateFrom = (option) => ({
        id: option.dataset.templateId || null,
        key: option.dataset.templateKey,
        version: Number(option.dataset.templateVersion || "1"),
        name: option.dataset.templateName || option.textContent.trim()
      });
      const personalFormatOption = (template) => {
        const option = document.createElement("button");
        const safeName = typeof template.name === "string" && template.name.trim()
          ? template.name.trim()
          : tr("summary.personal_format", "Личный формат");
        option.type = "button";
        option.tabIndex = -1;
        option.setAttribute("role", "option");
        option.setAttribute("aria-describedby", "summary-format-description");
        option.dataset.summaryFormatOption = "";
        option.dataset.templateId = template.template_id || "";
        option.dataset.templateKey = template.template_key || "";
        option.dataset.templateVersion = String(Number(template.version) || 1);
        option.dataset.templateName = safeName;
        option.dataset.templatePurpose = typeof template.purpose === "string" && template.purpose.trim()
          ? template.purpose.trim() : tr("summary.personal_format_purpose", "Личный формат итогов");
        const icon = document.createElement("span");
        icon.className = "summary-format-icon";
        icon.setAttribute("aria-hidden", "true");
        // Same neutral document icon the server renders for formats without their own icon.
        const svgNamespace = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(svgNamespace, "svg");
        svg.setAttribute("class", "ui-icon");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("fill", "none");
        svg.setAttribute("stroke", "currentColor");
        svg.setAttribute("stroke-width", "2");
        svg.setAttribute("stroke-linecap", "round");
        svg.setAttribute("stroke-linejoin", "round");
        for (const pathData of ["M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8l6 6v12a2 2 0 0 1-2 2z", "M14 2v6h6"]) {
          const path = document.createElementNS(svgNamespace, "path");
          path.setAttribute("d", pathData);
          svg.appendChild(path);
        }
        icon.appendChild(svg);
        const name = document.createElement("span");
        name.className = "summary-format-name";
        name.textContent = safeName;
        const marker = document.createElement("span");
        marker.className = "summary-format-check";
        marker.setAttribute("aria-hidden", "true");
        marker.textContent = "✓";
        option.append(icon, name, marker);
        option.setAttribute("aria-selected", isCurrentFormat(templateFrom(option)) ? "true" : "false");
        return option;
      };
      const loadPersonalFormats = async () => {
        if (!personalHost || personalLoading || personalLoaded) return;
        personalLoading = true;
        if (loadStatus) {
          loadStatus.textContent = tr("summary.loading_personal", "Загружаем личные форматы…");
          loadStatus.hidden = false;
        }
        try {
          const response = await fetch("/api/v1/cabinet/summary-templates", { credentials: "same-origin", cache: "no-store" });
          if (!response.ok) throw new Error("personal_formats_unavailable");
          const templates = await response.json();
          if (!controls.isConnected) return;
          const personal = Array.isArray(templates.personal) ? templates.personal : [];
          personalHost.replaceChildren(...personal.filter((template) => template && typeof template === "object").map(personalFormatOption));
          personalHost.hidden = !back || back.hidden || !personalHost.children.length;
          personalLoaded = true;
          if (loadStatus) { loadStatus.textContent = ""; loadStatus.hidden = true; }
        } catch (_error) {
          if (!controls.isConnected || !loadStatus) return;
          loadStatus.textContent = tr("summary.personal_load_failed_picker", "Личные форматы не загрузились. Откройте «Все форматы» еще раз или перейдите в настройки.");
          loadStatus.hidden = !back || back.hidden;
        } finally {
          personalLoading = false;
          if (controls.isConnected) sizePopover();
        }
      };
      const applyServerCandidate = (candidate) => {
        currentOutcomeSetId = candidate.current_outcome_set_id || currentOutcomeSetId;
        activeTemplate = templateFromCandidate(candidate);
        renderCandidate(candidate);
        if (candidate.state === "generating") {
          pollingTimer = window.setTimeout(() => pollCandidate(candidate), 1200);
        }
      };
      button.addEventListener("click", () => popover.hidden ? open() : close());
      info?.addEventListener("toggle", () => {
        if (info.open) close({ restoreFocus: false });
      });
      controls.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        if (info?.open) {
          event.preventDefault();
          event.stopPropagation();
          info.open = false;
          info.querySelector("summary")?.focus({ preventScroll: true });
        } else if (!popover.hidden) {
          event.preventDefault();
          event.stopPropagation();
          close();
        }
      });
      button.addEventListener("keydown", (event) => {
        if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        open();
        const items = visibleOptions();
        const target = event.key === "ArrowUp" || event.key === "End"
          ? items[items.length - 1]
          : items[0];
        focusOption(target);
      });
      listbox.addEventListener("keydown", (event) => {
        const option = event.target.closest?.('[role="option"]');
        if (!option) return;
        if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const items = visibleOptions();
        const current = items.indexOf(option);
        const next = event.key === "Home" ? 0
          : event.key === "End" ? items.length - 1
          : (current + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        focusOption(items[next]);
      });
      listbox.addEventListener("click", (event) => {
        const option = event.target.closest?.("[data-summary-format-option]");
        if (!option || option.disabled || button.disabled || option.closest("[hidden]")) return;
        close();
        const template = templateFrom(option);
        const optionLang = selectedOutputLanguage(option);
        if (isCurrentFormat(template) && (!optionLang || optionLang === "auto")) {
          showCurrentFormatAction(template);
          return;
        }
        requestTemplateVariant(template, optionLang);
      });
      popover.addEventListener("pointerdown", (event) => {
        const target = event.target.closest?.("button, a");
        if (!target || target.disabled || event.button !== 0) return;
        // WebKit does not focus buttons on click; keep the menu focus inside until selection.
        event.preventDefault();
        target.focus({ preventScroll: true });
      });
      allFormats?.addEventListener("click", openFormatPicker);
      back?.addEventListener("click", () => open());
      const describeOption = (event) => {
        const option = event.target.closest?.("[data-summary-format-option]");
        if (!option || !description) return;
        description.textContent = option.dataset.templatePurpose || tr("summary.personal_format_purpose", "Личный формат итогов");
        if (event.type === "focusin") {
          options().forEach((item) => { item.tabIndex = item === option ? 0 : -1; });
        }
      };
      listbox.addEventListener("focusin", describeOption);
      listbox.addEventListener("mouseover", describeOption);
      controls.addEventListener("focusout", () => {
        window.setTimeout(() => {
          if (!popover.hidden && !popover.contains(document.activeElement) && document.activeElement !== button) close({ restoreFocus: false });
        }, 0);
      });
      window.addEventListener("resize", sizePopover);
      document.addEventListener("scroll", sizePopover, true);
      document.addEventListener("click", (event) => {
        if (!popover.hidden && event.target instanceof Node && !controls.contains(event.target)) {
          close({ restoreFocus: false });
        }
        if (info?.open && event.target instanceof Node && !info.contains(event.target)) info.open = false;
      });
      const resumeCandidate = window.sessionStorage.getItem(candidateStorageKey);
      const resumeCachedCandidate = () => {
        if (!resumeCandidate) return false;
        let resumed = { poll_url: resumeCandidate, template: null };
        try {
          const stored = JSON.parse(resumeCandidate);
          if (stored && typeof stored.poll_url === "string") resumed = stored;
        } catch (_error) {
          // A pre-121 URL-only value can still be polled; server state remains authoritative.
        }
        activeTemplate = resumed.template || null;
        activeRequestIntent = resumed.requestIntent || "manual_format";
        activeRequestIntentId = resumed.requestIntentId || null;
        pollAttempts = Number(resumed.pollAttempts || 0);
        pollDeadline = Number(resumed.pollDeadline || (Date.now() + 5 * 60 * 1000));
        pollDelay = Number(resumed.pollDelay || 1500);
        setBusy(true);
        showStatus(tr("summary.status.checking_version", "Проверяем новую версию. Текущие итоги остаются доступны."));
        pollCandidate({ poll_url: resumed.poll_url });
        return true;
      };
      const initialCandidateLoadGeneration = candidateRequestGeneration;
      const showCandidateHistoryFailure = () => showStatus(
        tr("summary.status.history_failed", "Не удалось проверить сохраненные варианты. Текущие итоги доступны."),
        "attention",
        [{ text: tr("common.retry", "Повторить"), action: () => window.location.reload(), primary: true }]
      );
      fetch(`/api/v1/cabinet/meetings/${meetingId}/summary-candidates`, {
        credentials: "same-origin",
        cache: "no-store"
      }).then((response) => response.ok ? response.json() : null).then((payload) => {
        if (initialCandidateLoadGeneration !== candidateRequestGeneration || !controls.isConnected) return;
        const candidates = Array.isArray(payload) ? payload : (Array.isArray(payload?.candidates) ? payload.candidates : []);
        const acceptedIndex = candidates.findIndex((candidate) => (
          candidate.state === "accepted"
          && candidate.outcome_set_id
          && candidate.outcome_set_id === candidate.current_outcome_set_id
        ));
        const current = candidates.find((candidate, index) => [
          "generating", "ready", "blocked"
        ].includes(candidate.state) || (
          ["failed", "stale", "expired"].includes(candidate.state)
          && (acceptedIndex < 0 || index < acceptedIndex)
        ));
        if (current) {
          window.clearTimeout(pollingTimer);
          applyServerCandidate(current);
          return;
        }
        const latestFailure = candidates.find((candidate) => candidate.state === "failed");
        if (latestFailure && acceptedIndex < 0 && !currentOutcomeSetId) {
          applyServerCandidate(latestFailure);
          return;
        }
        if (!resumeCachedCandidate() && payload === null) {
          showCandidateHistoryFailure();
        }
      }).catch(() => {
        if (!resumeCachedCandidate()) {
          showCandidateHistoryFailure();
        }
      });
      if (window.sessionStorage.getItem(acceptedFocusKey) === "current") {
        window.sessionStorage.removeItem(acceptedFocusKey);
        window.requestAnimationFrame(() => {
          activateDetailTab("outcomes");
          document.querySelector("[data-summary-current-result]")?.focus({ preventScroll: false });
        });
      }
    });
  };

  const initSummaryTemplateSettings = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    document.querySelectorAll("[data-summary-template-settings]").forEach((settings) => {
      if (settings.dataset.summaryTemplateReady === "true") return;
      settings.dataset.summaryTemplateReady = "true";
      const endpoint = settings.dataset.templateEndpoint;
      const defaultEndpoint = settings.dataset.summaryDefaultEndpoint;
      const defaultSelect = settings.querySelector("[data-summary-default-template]");
      const defaultHelp = settings.querySelector("[data-summary-default-help]");
      const list = settings.querySelector("[data-summary-personal-template-list]");
      const status = settings.querySelector("[data-summary-template-settings-status]");
      const dialog = settings.querySelector("[data-summary-template-dialog]");
      const form = dialog?.querySelector("[data-summary-template-form]");
      const error = dialog?.querySelector("[data-summary-template-form-error]");
      const title = dialog?.querySelector("[data-summary-template-dialog-title]");
      let editingTemplate = null, editorQueue = null, defaultQueue = null;
      const templateValues = (t) => Object.fromEntries(["name","purpose","sections","output_language","detail_level"].map(k=>[k,t[k]]));
      const acknowledged = (payload, values) => ({saved:true, actor:payload.actor, workspace:payload.workspace, values, version:payload.version});
      const verifiedList = async () => {
        const payload=await request(endpoint);
        const scope=window.GRAFSettings.headers();
        if(payload.actor!==scope["X-Graf-Expected-Actor"]||payload.workspace!==scope["X-Graf-Expected-Workspace"]||!Array.isArray(payload.personal))throw new Error("scope");
        return payload;
      };
      const showSaveStatus = (element, queue, state, message) => {
        if(!element)return; element.hidden=!message;element.textContent=message;
        if(["error","conflict"].includes(state)){const retry=document.createElement("button");retry.type="button";retry.className="button quiet";retry.textContent=state==="conflict"?tr("autosave.apply_mine","Применить мой выбор"):tr("common.retry","Повторить");retry.onclick=()=>queue.retry(state==="conflict");element.append(" ",retry);window.GRAFSettings.offerRemote(element,queue,state);}
      };
      let returnFocus = null;
      let returnFocusTemplateId = null;
      let closingDialog = false;
      let canManageDefault = false;
      const setStatus = (message) => { if (status) status.textContent = message; };
      const setError = (message = "") => {
        if (!error) return;
        error.textContent = message;
        error.hidden = !message;
        if (message) error.focus({ preventScroll: true });
      };
      const request = async (url, method = "GET", body) => {
        const response = await window.GRAFSettings.request(url, {
          method, headers: {...window.GRAFSettings.headers(), ...(body === undefined ? {} : {"Content-Type":"application/json"})},
          body: body === undefined ? undefined : JSON.stringify(body)
        });
        const payload = response.status === 204 ? null : await response.json();
        return payload;
      };
      const focusTrigger = (returnFocus) => {
        if (returnFocus?.isConnected) returnFocus.focus({ preventScroll: true });
      };
      const closeDialog = async () => {
        if (closingDialog) return;
        closingDialog = true;
        try {
          if (editingTemplate && !await window.GRAFSettings.prepareToLeave()) return;
          if (!(dialog instanceof HTMLDialogElement)) return;
          editorQueue?.dispose?.();
          editorQueue = null;
          const restoreId = returnFocusTemplateId;
          const restoreFallback = returnFocus;
          const shouldReload = Boolean(editingTemplate);
          editingTemplate = null;
          returnFocusTemplateId = null;
          returnFocus = null;
          dialog.close();
          if (shouldReload) await loadTemplates();
          if (dialog.open) return;
          const active = document.activeElement;
          if (active && active !== document.body && active !== document.documentElement) return;
          const restoredTrigger = restoreId && list
            ? [...list.querySelectorAll("[data-template-actions-id]")].find(
                (node) => node.dataset.templateActionsId === restoreId
              )
            : null;
          focusTrigger(restoredTrigger instanceof HTMLElement ? restoredTrigger : restoreFallback);
        } finally {
          closingDialog = false;
        }
      };
      const setSections = (sections) => {
        form?.querySelectorAll('input[name="sections"]').forEach((input) => {
          input.checked = sections.includes(input.value);
        });
      };
      const openEditor = (trigger, template = null) => {
        if (!(dialog instanceof HTMLDialogElement) || !form) return;
        returnFocus = trigger;
        editingTemplate = template?.template_id ? template : null;
        returnFocusTemplateId = editingTemplate ? String(editingTemplate.template_id) : null;
        form.reset();
        setError();
        const name = form.elements.namedItem("name");
        const purpose = form.elements.namedItem("purpose");
        const language = form.elements.namedItem("output_language");
        const detail = form.elements.namedItem("detail_level");
        if (title) title.textContent = editingTemplate
          ? tr("summary.template.edit_title", "Изменить формат")
          : tr("summary.template.new_title", "Новый формат");
        if (template) {
          if (name) name.value = editingTemplate
            ? template.name
            : tr("summary.template.copy_suffix", "{name} — копия", { name: template.name }).slice(0, 80);
          if (purpose) purpose.value = template.purpose;
          if (language) language.value = template.output_language || "ru";
          if (detail) detail.value = template.detail_level || "standard";
          initSettingsComboboxes();
          setSections(template.sections || ["summary", "action_items"]);
        }
        const submit=form.querySelector('[data-summary-template-submit]');
        submit.hidden=!!editingTemplate;
        form.querySelector('[data-summary-template-dialog-cancel]').textContent=editingTemplate
          ? tr("common.done", "Готово")
          : tr("common.cancel", "Отмена");
        editorQueue?.dispose?.();
        editorQueue=null;
        if(editingTemplate) {
          const templateKey=editingTemplate.template_key;
          editorQueue=window.GRAFSettings.create(`${endpoint}:${templateKey}`, {
            initial:templateValues(editingTemplate), version:editingTemplate.version,
            valid:()=>form.checkValidity() && form.querySelectorAll('input[name="sections"]:checked').length>0,
            render(state,message,values){
              if(editingTemplate?.template_key!==templateKey)return;
              showSaveStatus(error,editorQueue,state,message);
              window.GRAFSettings.write(form,values);
              initSettingsComboboxes();
            },
            async save(fields,values,previous,version){
              const updated=await request(`${endpoint}/${editingTemplate.template_id}`,'PATCH',{...values,expected_version:Number(version)});
              if(!updated.template_id||updated.template_key!==templateKey||updated.version<=Number(version))throw new Error('unavailable');
              editingTemplate=updated;
              return acknowledged(updated,templateValues(updated));
            },
            async load(){
              const payload=await verifiedList();
              const current=payload.personal.find(t=>t.template_key===templateKey);if(!current)throw new Error('unavailable');
              editingTemplate=current;return {values:templateValues(current),version:current.version};
            }
          });
        }
        dialog.showModal();
        name?.focus({ preventScroll: true });
      };
      const templateErrorCopy = (code) => ({
        summary_template_conflict: tr("summary.template.err_conflict", "Формат уже изменился. Обновите список и повторите."),
        summary_template_limit: tr("summary.template.err_limit", "Достигнут лимит личных форматов."),
        summary_template_not_found: tr("summary.template.err_not_found", "Формат больше недоступен.")
      }[code] || tr("summary.template.err_generic", "Не удалось сохранить формат. Проверьте поля и попробуйте снова."));
      const mutateTemplate = async (template, action) => {
        try {
          const summaries = list ? Array.from(list.querySelectorAll("summary[data-template-actions-id]")) : [];
          const currentIdx = template?.template_id
            ? summaries.findIndex((node) => node.dataset.templateActionsId === String(template.template_id))
            : -1;
          const neighborId = currentIdx >= 0
            ? (summaries[currentIdx + 1]?.dataset.templateActionsId || summaries[currentIdx - 1]?.dataset.templateActionsId || "")
            : "";
          setStatus(tr("common.saving", "Сохраняем…"));
          if (action === "duplicate") {
            await request(`${endpoint}/${template.template_id}/duplicate`, "POST");
          } else if (action === "archive") {
            await request(`${endpoint}/${template.template_id}/archive`, "POST");
          } else if (action === "delete") {
            const confirmed = await askToConfirm({
              title: tr("summary.template.delete_title", "Удалить формат?"),
              message: tr("summary.template.delete_message", "Формат «{name}» будет удален. Старые итоги встреч сохранятся.", { name: template.name }),
              confirmLabel: tr("common.delete", "Удалить"),
              tone: "danger"
            });
            if (!confirmed) { setStatus(""); return; }
            await request(`${endpoint}/${template.template_id}`, "DELETE");
          }
          await loadTemplates();
          if (!document.activeElement || document.activeElement === document.body || !document.activeElement.isConnected) {
            const nextSummaries = list ? Array.from(list.querySelectorAll("summary[data-template-actions-id]")) : [];
            const targetId = action === "duplicate" && template?.template_id ? String(template.template_id) : neighborId;
            const restoreNode = (targetId && nextSummaries.find((node) => node.dataset.templateActionsId === targetId))
              || nextSummaries[0]
              || createButton;
            restoreNode?.focus({ preventScroll: true });
          }
          setStatus(
            action === "duplicate"
              ? tr("summary.template.duplicated", "Копия создана.")
              : action === "archive"
              ? tr("summary.template.archived", "Формат скрыт.")
              : tr("summary.template.deleted", "Формат удален.")
          );
        } catch (requestError) {
          setStatus(templateErrorCopy(requestError instanceof Error ? requestError.message : ""));
        }
      };
      const menuIconSvg = (kind) => {
        const paths = {
          edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
          copy: '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
          default: '<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/>',
          hide: '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><path d="m1 1 22 22"/>',
          delete: '<path d="M10 11v6"/><path d="M14 11v6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
          lock: '<rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
          doc: '<path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8l6 6v12a2 2 0 0 1-2 2z"/><path d="M14 2v6h6"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>'
        };
        const span = document.createElement("span");
        span.innerHTML = `<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[kind] || ""}</svg>`;
        return span.firstElementChild;
      };
      const syncDefaultBadges = (activeKey) => {
        settings.querySelectorAll(".summary-template-row[data-template-key]").forEach((card) => {
          const isDefault = Boolean(activeKey) && card.dataset.templateKey === activeKey;
          const badge = card.querySelector("[data-summary-default-badge]");
          if (badge) badge.hidden = !isDefault;
          const setDefaultBtn = card.querySelector("[data-summary-template-set-default]");
          if (setDefaultBtn) setDefaultBtn.hidden = !canManageDefault || isDefault;
        });
      };
      const setTemplateAsDefault = (templateKey) => {
        if (!defaultSelect || !canManageDefault || !templateKey) return;
        defaultSelect.value = templateKey;
        settingsCombos.get(defaultSelect)?.sync();
        syncDefaultBadges(templateKey);
        defaultQueue?.edit({ template_key: templateKey });
      };
      const renderTemplates = (templates) => {
        if (!list) return;
        if (!templates.length) {
          list.replaceChildren();
          return;
        }
        list.replaceChildren(...templates.map((template) => {
          const row = document.createElement("article");
          row.className = "summary-template-row";
          if (template.template_key) row.dataset.templateKey = String(template.template_key);
          const copy = document.createElement("div");
          copy.className = "summary-template-row__body settings-list-item__content";
          const head = document.createElement("span");
          head.className = "summary-template-row__head";
          const iconWrap = document.createElement("span");
          iconWrap.className = "summary-template-row__icon";
          iconWrap.dataset.formatTone = "personal";
          iconWrap.setAttribute("aria-hidden", "true");
          iconWrap.append(menuIconSvg("doc"));
          const name = document.createElement("strong");
          name.className = "settings-list-item__title";
          const purpose = document.createElement("span");
          purpose.className = "settings-list-item__desc";
          name.textContent = template.name;
          purpose.textContent = template.purpose;
          head.append(iconWrap, name);
          copy.append(head, purpose);

          const footer = document.createElement("div");
          footer.className = "summary-template-row__footer";
          const scope = document.createElement("span");
          scope.className = "summary-template-row__scope";
          const scopeText = document.createElement("span");
          scopeText.textContent = tr("summary.template.scope_personal", "Личный");
          scope.append(menuIconSvg("lock"), scopeText);

          const end = document.createElement("span");
          end.className = "summary-template-row__end";
          const defaultBadge = document.createElement("span");
          defaultBadge.className = "summary-template-default-badge";
          defaultBadge.dataset.summaryDefaultBadge = "";
          defaultBadge.hidden = !defaultSelect || defaultSelect.value !== template.template_key;
          const badgeLabel = document.createElement("span");
          badgeLabel.textContent = tr("summary.template.badge_default", "По умолчанию");
          defaultBadge.append(menuIconSvg("default"), badgeLabel);

          const actions = document.createElement("details");
          actions.className = "summary-template-actions";
          const summary = document.createElement("summary");
          if (template.template_id) {
            summary.dataset.templateActionsId = String(template.template_id);
          }
          summary.textContent = "⋯";
          summary.setAttribute("aria-label", tr("summary.template.actions_aria", "Действия с форматом «{name}»", { name: template.name }));
          const menu = document.createElement("div");
          menu.className = "summary-template-actions__menu";
          actions.append(summary, menu);
          [
            [tr("common.edit", "Изменить"), "edit", () => openEditor(summary, template), false, false],
            [tr("common.duplicate", "Копировать"), "copy", () => mutateTemplate(template, "duplicate"), false, false],
            [tr("summary.template.set_default", "Сделать по умолчанию"), "default", () => setTemplateAsDefault(template.template_key), false, true],
            [tr("common.hide", "Скрыть"), "hide", () => mutateTemplate(template, "archive"), false, false],
            [tr("common.delete", "Удалить"), "delete", () => mutateTemplate(template, "delete"), true, false]
          ].forEach(([text, iconKind, handler, isDanger, isSetDefault]) => {
            if (isDanger) {
              const sep = document.createElement("div");
              sep.className = "summary-template-actions__sep";
              sep.setAttribute("role", "separator");
              menu.append(sep);
            }
            const button = document.createElement("button");
            button.type = "button";
            button.className = isDanger ? "button quiet summary-template-actions__delete" : "button quiet";
            if (isSetDefault) {
              button.dataset.summaryTemplateSetDefault = "";
              button.hidden = !canManageDefault || Boolean(defaultSelect && defaultSelect.value === template.template_key);
            }
            const labelSpan = document.createElement("span");
            labelSpan.textContent = text;
            button.append(menuIconSvg(iconKind), labelSpan);
            button.addEventListener("click", () => {
              const hadFocus = actions.contains(document.activeElement);
              actions.open = false;
              if (hadFocus) summary.focus({ preventScroll: true });
              handler();
            });
            menu.append(button);
          });
          actions.addEventListener("toggle", () => {
            if (!actions.open) return;
            settings.querySelectorAll(".summary-template-actions[open]").forEach((peer) => {
              if (peer !== actions) peer.open = false;
            });
          });
          copy.addEventListener("click", () => openEditor(summary, template));
          end.append(defaultBadge, actions);
          footer.append(scope, end);
          row.append(copy, footer);
          return row;
        }));
      };
      if (document.body.dataset.summaryTemplateActionsReady !== "true") {
        document.body.dataset.summaryTemplateActionsReady = "true";
        document.body.addEventListener("click", (event) => {
          if (!(event.target instanceof Element)) return;
          if (event.target.closest(".summary-template-actions")) return;
          document.querySelectorAll(".summary-template-actions[open]").forEach((details) => {
            details.open = false;
          });
        });
        document.body.addEventListener("keydown", (event) => {
          if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog[open]")) return;
          const openMenu = (event.target instanceof Element ? event.target.closest(".summary-template-actions[open]") : null)
            || document.querySelector(".summary-template-actions[open]");
          if (!openMenu) return;
          event.preventDefault();
          event.stopPropagation();
          const hadFocus = openMenu.contains(document.activeElement);
          openMenu.open = false;
          if (hadFocus) openMenu.querySelector("summary")?.focus({ preventScroll: true });
        });
      }
      const loadTemplates = async () => {
        try {
          const payload = await verifiedList();
          const personal = payload.personal || [];
          renderTemplates(personal);
          if (defaultSelect) {
            canManageDefault = payload.can_manage_default === true;
            defaultSelect.querySelectorAll("option[data-personal-template]").forEach((option) => option.remove());
            personal.forEach((template) => {
              const option = document.createElement("option");
              option.value = template.template_key;
              option.textContent = tr("summary.template.personal_option", "{name} — личный", { name: template.name });
              option.dataset.personalTemplate = "";
              option.dataset.templateId = template.template_id;
              option.dataset.templateVersion = String(template.version);
              defaultSelect.append(option);
            });
            if(!defaultQueue) {
              defaultQueue=window.GRAFSettings.create(defaultEndpoint, {
                initial:{template_key:payload.default_template_key},
                render(state,message,values){defaultSelect.value=values.template_key;settingsCombos.get(defaultSelect)?.sync();syncDefaultBadges(values.template_key);showSaveStatus(status,defaultQueue,state,message);},
                async save(fields,values){
                  const option=Array.from(defaultSelect.options).find(o=>o.value===values.template_key);
                  const result=await request(defaultEndpoint,'PUT',{template_key:values.template_key,template_id:option?.dataset.templateId||null,template_version:Number(option?.dataset.templateVersion||1)});
                  if(result.template_key!==values.template_key)throw new Error('unavailable');
                  return acknowledged(result,{template_key:result.template_key});
                },
                async load(){const latest=await verifiedList();return {values:{template_key:latest.default_template_key}};}
              });
            }
            defaultSelect.value = defaultQueue.attach({template_key:payload.default_template_key}).template_key;
            defaultSelect.disabled = !canManageDefault;
            settingsCombos.get(defaultSelect)?.sync();
            syncDefaultBadges(defaultSelect.value);
          }
          if (defaultHelp) {
            defaultHelp.textContent = payload.can_manage_default
              ? ""
              : tr("summary.template.owner_only", "Изменить может владелец пространства.");
          }
        } catch (_error) {
          setStatus(tr("summary.template.load_failed_retry", "Личные форматы не загрузились. Повторите попытку."));
          if (list) {
            list.replaceChildren();
            const message = document.createElement("p");
            message.className = "muted";
            message.textContent = tr("summary.template.load_failed", "Не удалось загрузить личные форматы.");
            const retry = document.createElement("button");
            retry.type = "button";
            retry.className = "button quiet";
            retry.textContent = tr("common.retry", "Повторить");
            retry.addEventListener("click", () => {
              setStatus(tr("summary.loading_personal", "Загружаем личные форматы…"));
              loadTemplates();
            });
            list.append(message, retry);
          }
        }
      };
      defaultSelect?.addEventListener("change", () => {
        syncDefaultBadges(defaultSelect.value);
        defaultQueue?.edit({template_key:defaultSelect.value});
      });
      let composing=false;
      const updateEditor=event=>{
        if(!editorQueue||composing||event.isComposing)return;
        const data=new FormData(form);
        editorQueue.edit({name:String(data.get('name')||''),purpose:String(data.get('purpose')||''),sections:data.getAll('sections'),output_language:data.get('output_language'),detail_level:data.get('detail_level')},event.type==='input'?500:0);
      };
      form?.addEventListener('input',updateEditor);form?.addEventListener('change',updateEditor);
      form?.addEventListener('compositionstart',()=>composing=true);
      form?.addEventListener('compositionend',event=>{composing=false;updateEditor(event);});
      settings.querySelector("[data-summary-template-create]")?.addEventListener("click", (event) => {
        openEditor(event.currentTarget);
      });
      const openBuiltInCopy = (row, opener) => {
        if (!row) return;
        openEditor(opener || row, {
          name: row.dataset.templateName,
          purpose: row.dataset.templatePurpose,
          sections: (row.dataset.templateSections || "").split(",").filter(Boolean),
          output_language: "ru",
          detail_level: "standard"
        });
      };
      settings.querySelectorAll("[data-summary-template-built-in]").forEach((row) => {
        const actions = row.querySelector(".summary-template-actions");
        const summary = actions?.querySelector("summary");
        actions?.addEventListener("toggle", () => {
          if (!actions.open) return;
          settings.querySelectorAll(".summary-template-actions[open]").forEach((peer) => {
            if (peer !== actions) peer.open = false;
          });
        });
        row.querySelector(".summary-template-row__body")?.addEventListener("click", () => {
          openBuiltInCopy(row, summary || row);
        });
      });
      settings.querySelectorAll("[data-summary-template-copy]").forEach((button) => {
        button.addEventListener("click", () => {
          const row = button.closest("[data-summary-template-built-in]");
          const actions = button.closest(".summary-template-actions");
          const opener = actions?.querySelector("summary") || button;
          if (actions) actions.open = false;
          openBuiltInCopy(row, opener);
        });
      });
      settings.querySelectorAll("[data-summary-template-set-default]").forEach((button) => {
        button.addEventListener("click", () => {
          const actions = button.closest(".summary-template-actions");
          const summary = actions?.querySelector("summary");
          const hadFocus = Boolean(actions && actions.contains(document.activeElement));
          if (actions) actions.open = false;
          if (hadFocus) summary?.focus({ preventScroll: true });
          setTemplateAsDefault(button.dataset.templateKey || "");
        });
      });
      dialog?.querySelectorAll("[data-summary-template-dialog-close], [data-summary-template-dialog-cancel]").forEach((button) => {
        button.addEventListener("click", closeDialog);
      });
      dialog?.addEventListener("cancel", (event) => {
        event.preventDefault();
        closeDialog();
      });
      if (dialog) closeOnBackdropClick(dialog, () => closeDialog());
      dialog?.addEventListener("keydown", (event) => trapModalFocus(dialog, event));
      form?.addEventListener("keydown", event => {
        if(event.key==='Enter' && event.target instanceof HTMLInputElement && !event.isComposing){
          event.preventDefault();editorQueue?.flush();
        }
      });
      form?.addEventListener("submit", async (event) => {
        event.preventDefault();
        if(editorQueue){await editorQueue.flush();return;}
        const data = new FormData(form);
        const sections = data.getAll("sections");
        if (!sections.length) {
          setError(tr("summary.template.sections_required", "Выберите хотя бы один раздел."));
          return;
        }
        const payload = {
          name: String(data.get("name") || "").trim(),
          purpose: String(data.get("purpose") || "").trim(),
          sections,
          output_language: String(data.get("output_language") || "ru"),
          detail_level: String(data.get("detail_level") || "standard"),
          ...(editingTemplate ? { expected_version: editingTemplate.version } : {})
        };
        const submit = form.querySelector("[data-summary-template-submit]");
        if (submit) submit.disabled = true;
        try {
          await request(
            editingTemplate ? `${endpoint}/${editingTemplate.template_id}` : endpoint,
            editingTemplate ? "PATCH" : "POST",
            payload
          );
          await closeDialog();
          await loadTemplates();
          setStatus(editingTemplate
            ? tr("summary.template.updated", "Формат обновлен.")
            : tr("summary.template.created", "Формат создан."));
        } catch (requestError) {
          setError(templateErrorCopy(requestError instanceof Error ? requestError.message : ""));
        } finally {
          if (submit) submit.disabled = false;
        }
      });
      loadTemplates();
    });
  };

