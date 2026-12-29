  const initSpeakerNameForms = () => {
    document.querySelectorAll("[data-speaker-manager]").forEach((manager) => {
      if (manager.dataset.speakerManagerReady === "true") return;
      manager.dataset.speakerManagerReady = "true";
      const toggle = manager.querySelector("[data-speaker-manager-toggle]");
      const popover = document.getElementById(toggle?.getAttribute("aria-controls") || "");
      if (!toggle || !popover) return;
      const close = () => {
        popover.hidden = true;
        toggle.setAttribute("aria-expanded", "false");
      };
      toggle.addEventListener("click", () => {
        const opening = popover.hidden;
        popover.hidden = !opening;
        toggle.setAttribute("aria-expanded", String(opening));
      });
      manager.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || popover.hidden) return;
        event.preventDefault();
        close();
        toggle.focus({ preventScroll: true });
      });
      document.addEventListener("click", (event) => {
        if (!popover.hidden && !manager.contains(event.target)) close();
      });
    });
    document.querySelectorAll("[data-speaker-name-open]").forEach((button) => {
      if (button.dataset.speakerNameOpenReady === "true") return;
      button.dataset.speakerNameOpenReady = "true";
      button.addEventListener("click", () => {
        const form = document.getElementById(button.getAttribute("aria-controls") || "");
        if (!form) return;
        form.hidden = false;
        button.setAttribute("aria-expanded", "true");
        form.querySelector("input[name='display_name']")?.focus({ preventScroll: true });
      });
    });
    document.querySelectorAll("[data-speaker-rename-open]").forEach((button) => {
      if (button.dataset.speakerRenameReady === "true") return;
      button.dataset.speakerRenameReady = "true";
      button.addEventListener("click", () => openInlineSpeakerRename(button));
    });
    document.querySelectorAll("[data-speaker-name-cancel]").forEach((button) => {
      if (button.dataset.speakerNameCancelReady === "true") return;
      button.dataset.speakerNameCancelReady = "true";
      button.addEventListener("click", () => {
        const form = button.closest("[data-speaker-name-form]");
        if (!form) return;
        form.hidden = true;
        const opener = document.querySelector(`[aria-controls="${form.id}"]`);
        opener?.setAttribute("aria-expanded", "false");
        opener?.focus({ preventScroll: true });
        closeInlineSpeakerForm(form, opener);
      });
    });
    document.querySelectorAll("[data-speaker-name-form]").forEach((form) => {
      if (form.dataset.speakerNameReady === "true") return;
      form.dataset.speakerNameReady = "true";
      form.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        form.querySelector("[data-speaker-name-cancel]")?.click();
      });
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const error = form.querySelector("[data-speaker-name-error]");
        const submit = form.querySelector("button[type='submit']");
        const input = form.querySelector("input[name='display_name']");
        if (error) error.hidden = true;
        input?.removeAttribute("aria-invalid");
        if (submit) submit.disabled = true;
        let failureStatus = 0;
        try {
          const response = await fetch(form.action, {
            method: "POST",
            body: new FormData(form),
            credentials: "same-origin",
            headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {}
          });
          if (await recoverMeetingDetailFromResponse(response)) return;
          if (!response.ok) {
            failureStatus = response.status;
            throw new Error("speaker_name_save_failed");
          }
          let responseText = "";
          if (typeof response.text === "function") {
            try {
              responseText = await response.text();
            } catch {
              responseText = "";
            }
          }
          const confirmedValue = input?.value.trim() || "";
          const speakerKey = form.dataset.speakerKey || "";
          const fallbackLabel = confirmedValue || speakerKey.replace(/^speaker_/i, "SPEAKER_");
          const confirmedLabel = speakerLabelFromResponse(responseText, speakerKey, fallbackLabel);
          replaceSpeakerNameInPlace(form, confirmedLabel, confirmedValue);
          if (submit) submit.disabled = false;
          const opener = Array.from(document.querySelectorAll("[aria-controls]"))
            .find((control) => control.getAttribute("aria-controls") === form.id);
          if (opener) {
            form.hidden = true;
            opener.setAttribute("aria-expanded", "false");
            opener.focus({ preventScroll: true });
            closeInlineSpeakerForm(form, opener);
          } else {
            submit?.focus({ preventScroll: true });
          }
        } catch {
          if (error) {
            error.textContent = speakerNameErrorText(failureStatus);
            error.hidden = false;
            if (error.id) input?.setAttribute("aria-describedby", error.id);
          }
          input?.setAttribute("aria-invalid", "true");
          if (submit) submit.disabled = false;
          input?.focus({ preventScroll: true });
        }
      });
    });
  };

  const speakerNameErrorText = (status) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (status === 422) return tr("speaker.err_invalid", "Имя не подошло: не больше 80 знаков, без символов < и >. Исправьте имя и попробуйте еще раз.");
    if (status === 409) return tr("speaker.err_deleting", "Встреча удаляется, поэтому имя сохранить нельзя.");
    return tr("speaker.err_save_failed", "Не удалось сохранить имя. Проверьте имя и попробуйте еще раз.");
  };

  let inlineSpeakerFormCounter = 0;

  // Окно имени прямо у реплики. Отправка идет тем же маршрутом, что и у формы
  // в списке спикеров: адрес и CSRF-защита те же, права проверяет сервер.
  const openInlineSpeakerRename = (button) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const turn = button.closest("[data-transcript-turn]");
    const action = button.dataset.speakerRenameAction || "";
    if (!turn || !action) return;
    const existing = turn.querySelector("[data-speaker-inline-form]");
    if (existing) {
      existing.querySelector("input[name='display_name']")?.focus({ preventScroll: true });
      return;
    }
    document.querySelectorAll("[data-speaker-inline-form]").forEach((other) => {
      other.querySelector("[data-speaker-name-cancel]")?.click();
    });
    inlineSpeakerFormCounter += 1;
    const formId = `speaker-inline-form-${inlineSpeakerFormCounter}`;
    const labelText = button.querySelector(".speaker-label")?.textContent?.trim() || "";
    const form = document.createElement("form");
    form.id = formId;
    form.className = "speaker-name-form speaker-inline-form";
    form.method = "post";
    form.action = action;
    form.setAttribute("data-speaker-name-form", "");
    form.setAttribute("data-speaker-inline-form", "");
    form.dataset.speakerKey = turn.dataset.speakerKey || "";
    if (csrfToken) {
      const token = document.createElement("input");
      token.type = "hidden";
      token.name = "csrf_token";
      token.value = csrfToken;
      form.append(token);
    }
    const label = document.createElement("label");
    label.className = "sr-only";
    label.htmlFor = `${formId}-name`;
    label.textContent = tr("speaker.name_for", "Имя для {label}", { label: labelText });
    const input = document.createElement("input");
    input.id = `${formId}-name`;
    input.name = "display_name";
    input.value = button.dataset.speakerNameValue || "";
    input.placeholder = tr("speaker.name_placeholder", "Имя спикера");
    input.maxLength = 80;
    input.autocomplete = "off";
    const save = document.createElement("button");
    save.type = "submit";
    save.className = "quiet";
    save.textContent = tr("common.save", "Сохранить");
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "quiet";
    cancel.setAttribute("data-speaker-name-cancel", "");
    cancel.textContent = tr("common.cancel", "Отмена");
    const error = document.createElement("span");
    error.className = "speaker-name-error";
    error.id = `${formId}-error`;
    error.setAttribute("data-speaker-name-error", "");
    error.setAttribute("role", "status");
    error.setAttribute("aria-live", "polite");
    error.hidden = true;
    form.append(label, input, save, cancel, error);
    turn.append(form);
    button.setAttribute("aria-controls", formId);
    button.setAttribute("aria-expanded", "true");
    initSpeakerNameForms();
    input.focus({ preventScroll: true });
    input.select();
  };

  // Окно у реплики после закрытия убираем: разметка расшифровки остается прежней.
  const closeInlineSpeakerForm = (form, opener) => {
    if (!form.hasAttribute("data-speaker-inline-form")) return;
    opener?.removeAttribute("aria-controls");
    form.remove();
  };

  const speakerLabelFromResponse = (responseText, speakerKey, fallback) => {
    if (!responseText || !speakerKey || typeof DOMParser === "undefined") return fallback;
    try {
      const parsed = new DOMParser().parseFromString(responseText, "text/html");
      const label = Array.from(parsed.querySelectorAll("[data-speaker-key]"))
        .filter((node) => node.dataset.speakerKey === speakerKey)
        .map((node) => node.querySelector(".timeline-label, .speaker-manager-name, .speaker-label, strong")?.textContent?.trim() || "")
        .find(Boolean);
      return label || fallback;
    } catch {
      return fallback;
    }
  };

  const replaceSpeakerNameInPlace = (form, displayLabel, confirmedValue) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const speakerKey = form.dataset.speakerKey || "";
    if (!speakerKey) return;
    const nodes = Array.from(document.querySelectorAll("[data-speaker-key]"))
      .filter((node) => node.dataset.speakerKey === speakerKey);
    nodes.forEach((node) => {
      const timelineLabel = node.querySelector?.(".timeline-label");
      if (timelineLabel) timelineLabel.textContent = displayLabel;
      const managerName = node.querySelector?.(".speaker-manager-name");
      if (managerName) {
        managerName.textContent = displayLabel;
        managerName.title = displayLabel;
      }
      const transcriptLabel = node.querySelector?.(".speaker-label");
      if (transcriptLabel) transcriptLabel.textContent = displayLabel;
      const simpleLabel = node.querySelector?.("strong");
      if (simpleLabel) simpleLabel.textContent = displayLabel;
      const timelineSpeaker = node.querySelector?.(".timeline-speaker");
      if (timelineSpeaker) timelineSpeaker.title = displayLabel;
      node.querySelectorAll?.("[data-speaker-initials]").forEach((initials) => { initials.textContent = displayLabel.slice(0, 1).toUpperCase(); });
      if (node.hasAttribute?.("data-playback-avatar")) {
        node.title = displayLabel;
        node.setAttribute("aria-label", tr("speaker.next_turn_aria", "Следующая реплика: {label}", { label: displayLabel }));
      }
      const listen = node.querySelector?.("[data-listen-speaker]");
      listen?.setAttribute("aria-label", tr("speaker.listen_aria", "Слушать: {label}", { label: displayLabel }));
      const track = node.querySelector?.("[data-timeline-track]");
      node.querySelector?.("[data-timeline-intervals]")?.setAttribute("aria-label", tr("speaker.intervals_aria", "Интервалы речи: {label}", { label: displayLabel }));
      if (track) track.setAttribute(
        "aria-label",
        tr("speaker.track_aria", "Дорожка {label}: стрелки перемещают позицию", { label: displayLabel }),
      );
      node.querySelectorAll?.("[data-lane-segment]").forEach((segment) => {
        const label = `${displayLabel} ${formatTime(Number(segment.dataset.startSeconds))}-${formatTime(Number(segment.dataset.endSeconds))}`;
        segment.title = label;
        segment.setAttribute("aria-label", label);
      });
      node.querySelectorAll?.("[data-speaker-rename-open]").forEach((opener) => { opener.dataset.speakerNameValue = confirmedValue; });
      const nameInput = node.querySelector?.("input[name='display_name']");
      if (nameInput) nameInput.value = confirmedValue;
      const label = node.querySelector?.("label[for]");
      if (label) label.textContent = tr("speaker.name_for", "Имя для {label}", { label: displayLabel });
    });
  };

  const initContentExport = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const dialog = document.querySelector("[data-content-export-dialog]");
    const form = dialog?.querySelector("[data-content-export-form]");
    if (!dialog || !form || dialog.dataset.contentExportReady === "true") return;
    dialog.dataset.contentExportReady = "true";
    const main = form.closest(".detail-page-main");
    const directCopy = main?.querySelector("[data-detail-copy]");
    const directStatus = main?.querySelector("[data-detail-copy-status]");
    const scope = form.querySelector("[data-export-scope]");
    const format = form.querySelector("[data-export-format]");
    const title = dialog.querySelector("[data-export-dialog-title]");
    const status = form.querySelector("[data-export-status]");
    const submit = form.querySelector("[data-export-submit]");
    const copy = form.querySelector("[data-export-copy]");
    const speakers = form.querySelector("input[name='include_speaker_labels']");
    const timestamps = form.querySelector("input[name='include_timestamps']");
    const scopePills = form.querySelector?.("[data-export-scope-pills]") || null;
    const formatPills = form.querySelector?.("[data-export-format-pills]") || null;
    const optionsRow = form.querySelector?.("[data-export-options-row]") || null;
    if (scopePills?.querySelectorAll) {
      scope?.setAttribute?.("tabindex", "-1");
      format?.setAttribute?.("tabindex", "-1");
    }
    const pillFormatMeta = [
      ["txt", tr("export.format.text_short", "Текст"), ".txt"],
      ["md", "Markdown", ".md"],
      ["srt", tr("export.format.subtitles_short", "Субтитры"), ".srt"],
      ["vtt", "WebVTT", ".vtt"],
      ["json", "JSON", ".json"],
      ["csv", "CSV", ".csv"],
      ["xlsx", "Excel", ".xlsx"]
    ];
    const formatGroups = [
      [tr("export.group.text", "Текст"), [["txt", tr("export.format.txt", "Текст (.txt)")], ["md", "Markdown (.md)"]]],
      [tr("export.group.tables", "Таблицы"), [["csv", tr("export.format.csv", "Таблица CSV (.csv)")], ["xlsx", "Excel (.xlsx)"]]],
      [tr("export.group.data", "Данные"), [["json", "JSON (.json)"]]],
      [tr("export.group.subtitles", "Субтитры"), [["srt", tr("export.format.srt", "Субтитры (.srt)")], ["vtt", "WebVTT (.vtt)"]]]
    ];
    let returnFocus = null;
    let submitting = false;

    const setStatus = (message, state = "", target = status) => {
      if (!target?.isConnected) return;
      target.textContent = message;
      target.dataset.state = state;
    };
    const detailScope = () => main?.querySelector('[data-detail-tab][aria-selected="true"]')?.dataset.detailTab === "outcomes" ? "summary" : "transcript";
    const available = (selectedScope, requestedFormat) => {
      const option = Array.from(scope?.options || []).find((item) => item.value === selectedScope);
      const key = "exportFormats" + selectedScope.charAt(0).toUpperCase() + selectedScope.slice(1);
      return form.isConnected
        && main?.dataset.processingReplacementActive !== "true"
        && !!option && !option.disabled
        && (form.dataset[key] || "").split(",").includes(requestedFormat);
    };
    const directCopyLabel = directCopy?.querySelector("[data-detail-copy-label]") || null;
    const directCopyIcon = directCopy?.querySelector("[data-detail-copy-icon]") || null;
    const directCopyCheck = directCopy?.querySelector("[data-detail-copy-check]") || null;
    let copyResetTimer = null;
    const clearCopiedFeedback = () => {
      if (copyResetTimer) {
        clearTimeout(copyResetTimer);
        copyResetTimer = null;
      }
      if (directCopy?.dataset) delete directCopy.dataset.copyState;
      if (directCopyIcon) directCopyIcon.hidden = false;
      if (directCopyCheck) directCopyCheck.hidden = true;
    };
    const syncScopePills = () => {
      if (!scopePills?.querySelectorAll || !scope) return;
      scopePills.querySelectorAll("[data-export-scope-pill]").forEach((pill) => {
        const value = pill.dataset.exportScopePill || "";
        const opt = Array.from(scope.options || []).find((item) => item.value === value);
        const active = scope.value === value;
        pill.disabled = submitting || !opt || opt.disabled || main?.dataset.processingReplacementActive === "true";
        pill.classList.toggle("is-active", active);
        pill.setAttribute("aria-pressed", active ? "true" : "false");
      });
    };
    const syncFormatPills = () => {
      if (!formatPills?.querySelectorAll || !format) return;
      formatPills.querySelectorAll("[data-export-format-pill]").forEach((pill) => {
        const active = format.value === pill.dataset.exportFormatPill;
        pill.disabled = submitting;
        pill.classList.toggle("is-active", active);
        pill.setAttribute("aria-pressed", active ? "true" : "false");
      });
    };
    const syncAvailability = () => {
      if (submit) submit.disabled = submitting || !available(scope?.value || "", format?.value);
      if (copy) copy.disabled = submitting || !available(scope?.value || "", "txt");
      syncScopePills();
      syncFormatPills();
      if (directCopy) {
        const allowed = available(detailScope(), "txt");
        directCopy.hidden = false;
        directCopy.disabled = submitting || !allowed;
        directCopy.setAttribute("aria-busy", submitting ? "true" : "false");
        const copyLabel = detailScope() === "summary"
          ? tr("export.copy_summary", "Копировать итоги")
          : tr("export.copy_transcript", "Копировать расшифровку");
        directCopy.title = copyLabel;
        directCopy.setAttribute("aria-label", copyLabel);
        if (directCopyLabel) {
          const isCopied = directCopy.dataset?.copyState === "copied" && allowed && !submitting;
          directCopyLabel.textContent = isCopied ? tr("common.copied", "Скопировано") : tr("common.copy", "Копировать");
          if (directCopyIcon) directCopyIcon.hidden = isCopied;
          if (directCopyCheck) directCopyCheck.hidden = !isCopied;
        } else {
          directCopy.textContent = copyLabel;
        }
        if (!allowed && !submitting) {
          clearCopiedFeedback();
          setStatus(tr("export.tab_copy_unavailable", "Содержимое этой вкладки пока недоступно для копирования."), "unavailable", directStatus);
        } else if (directStatus?.dataset.state === "unavailable") setStatus("", "", directStatus);
      }
    };
    main?.addEventListener("detail-tab-change", () => {
      clearCopiedFeedback();
      syncAvailability();
    });
    form.addEventListener("export-availability-change", syncAvailability);
    const updateOptions = () => {
      if (!scope || !format) return;
      const machineFormat = ["csv", "xlsx", "json"].includes(format.value);
      const fixedTiming = machineFormat || format.value === "srt" || format.value === "vtt";
      if (speakers) {
        if (machineFormat) speakers.checked = true;
        speakers.disabled = machineFormat;
      }
      if (timestamps) {
        if (fixedTiming) timestamps.checked = true;
        timestamps.disabled = fixedTiming;
      }
      if (optionsRow && "hidden" in optionsRow) {
        optionsRow.hidden = scope.value === "summary" || fixedTiming;
      }
      syncAvailability();
    };
    const renderFormatPills = (values) => {
      if (!formatPills?.replaceChildren || !format || typeof document === "undefined") return;
      const buttons = pillFormatMeta
        .filter(([value]) => values.includes(value))
        .map(([value, shortLabel, extLabel]) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "content-export-format-pill" + (format.value === value ? " is-active" : "");
          btn.dataset.exportFormatPill = value;
          btn.setAttribute("aria-pressed", format.value === value ? "true" : "false");
          const strong = document.createElement("strong");
          strong.textContent = shortLabel;
          const ext = document.createElement("span");
          ext.textContent = extLabel;
          btn.append(strong, ext);
          btn.addEventListener("click", () => {
            if (submitting || format.value === value) return;
            format.value = value;
            setStatus("");
            updateOptions();
          });
          return btn;
        });
      formatPills.replaceChildren(...buttons);
    };
    const updateFormats = () => {
      if (!scope || !format) return;
      const key = "exportFormats" + scope.value.charAt(0).toUpperCase() + scope.value.slice(1);
      const values = (form.dataset[key] || "").split(",").filter(Boolean);
      const previous = format.value;
      const groups = formatGroups.map(([label, groupValues]) => {
        const available = groupValues.filter(([value]) => values.includes(value));
        if (!available.length) return null;
        const group = document.createElement("optgroup");
        group.label = label;
        group.append(...available.map(([value, text]) => {
          const option = document.createElement("option");
          option.value = value;
          option.textContent = text;
          return option;
        }));
        return group;
      }).filter(Boolean);
      format.replaceChildren(...groups);
      if (values.includes(previous)) format.value = previous;
      renderFormatPills(values);
      setStatus("");
      updateOptions();
    };
    scopePills?.querySelectorAll?.("[data-export-scope-pill]").forEach((pill) => {
      pill.addEventListener("click", () => {
        const nextScope = pill.dataset.exportScopePill || "";
        if (submitting || !scope || !nextScope || scope.value === nextScope) return;
        const opt = Array.from(scope.options || []).find((item) => item.value === nextScope);
        if (!opt || opt.disabled) return;
        scope.value = nextScope;
        updateFormats();
      });
    });
    const close = () => {
      if (submitting) return;
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      restoreMeetingActionFocus(returnFocus);
      returnFocus = null;
    };
    const open = (trigger) => {
      returnFocus = trigger;
      const preferredScope = detailScope();
      const preferredOption = Array.from(scope?.options || []).find((item) => item.value === preferredScope);
      if (scope && preferredOption && !preferredOption.disabled && scope.value !== preferredScope) {
        scope.value = preferredScope;
        updateFormats();
      }
      setStatus("");
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      title?.focus({ preventScroll: true });
    };
    document.querySelectorAll("[data-export-dialog-open]").forEach((button) => {
      button.addEventListener("click", () => {
        // Opened from the sharing dialog: focus returns to the control the person came from.
        const origin = button.exportReturnFocus;
        button.exportReturnFocus = null;
        open(origin instanceof HTMLElement ? origin : button);
      });
    });
    dialog.querySelectorAll("[data-export-dialog-close], [data-export-dialog-cancel]").forEach(
      (button) => button.addEventListener("click", (event) => {
        event.preventDefault();
        close();
      })
    );
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      close();
    });
    closeOnBackdropClick(dialog, () => close());
    dialog.addEventListener("keydown", (event) => trapModalFocus(dialog, event));
    scope?.addEventListener("change", updateFormats);
    format?.addEventListener("change", updateOptions);
    updateFormats();

    const include = (name) => form.querySelector("input[name='" + name + "']")?.checked === true;
    const buildPayload = (requestedFormat = format?.value, selectedScope = scope?.value || "transcript") => {
      return {
        content_scope: selectedScope,
        format: requestedFormat,
        processing_result_id: form.dataset.processingResultId,
        outcome_set_id: selectedScope === "transcript" ? null : (form.dataset.outcomeSetId || null),
        include_speaker_labels: include("include_speaker_labels"),
        include_timestamps: include("include_timestamps"),
        include_evidence: false
      };
    };
    const requestExport = async (requestedFormat = format?.value, selectedScope = scope?.value || "transcript") => {
      if (!available(selectedScope, requestedFormat)) throw new Error("export_unavailable");
      const token = form.dataset.csrfToken || csrfToken;
      const response = await fetch(form.dataset.endpoint, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { "X-CSRF-Token": token } : {})
        },
        body: JSON.stringify(buildPayload(requestedFormat, selectedScope))
      });
      if (await recoverMeetingDetailFromResponse(response)) return null;
      if (!response.ok) {
        const problem = await response.json().catch(() => ({}));
        throw new Error(problem.code || "export_failed");
      }
      return response;
    };
    const setBusy = (busy) => {
      submitting = busy;
      syncAvailability();
      if (busy) dialog.setAttribute("aria-busy", "true");
      else dialog.removeAttribute("aria-busy");
    };
    const errorMessage = (code) => ({
      export_revision_stale: tr("export.err.revision_stale", "Данные изменились. Закройте окно, обновите встречу и повторите."),
      meeting_deletion_active: tr("export.err.meeting_deleting", "Экспорт недоступен: встреча удаляется."),
      meeting_not_found: tr("export.err.access_changed", "Доступ к встрече изменился. Обновите страницу."),
      export_policy_denied: tr("export.err.policy_denied", "Права на эту часть встречи изменились. Обновите страницу."),
      export_unavailable: tr("export.err.unavailable", "Эта часть встречи сейчас недоступна: она еще не готова или закрыта правами доступа."),
      subtitle_timing_unavailable: tr("export.err.subtitle_timing", "Не удалось подготовить субтитры: у одного из фрагментов нет корректного времени. Выберите другой формат, чтобы сохранить весь текст."),
      export_generation_failed: tr("export.err.generation_failed", "Не удалось собрать файл. Повторите экспорт."),
      audit_unavailable: tr("export.err.audit_unavailable", "Экспорт остановлен: не удалось записать его в журнал действий. Повторите позже."),
      unsupported_export_combination: tr("export.err.unsupported_combo", "Выберите совместимый формат."),
      clipboard_unavailable: tr("export.err.clipboard_unavailable", "Не удалось скопировать текст. Используйте скачивание TXT.")
    }[code] || tr("export.err.generic", "Не удалось подготовить файл. Попробуйте еще раз."));

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submitting || !scope || !format || !submit) return;
      const selectedScope = scope.value;
      const selectedFormat = format.value;
      if (!available(selectedScope, selectedFormat)) return;
      setBusy(true);
      setStatus(tr("export.preparing_file", "Готовим файл…"), "progress");
      try {
        const response = await requestExport(selectedFormat, selectedScope);
        if (!response) return;
        const blob = await response.blob();
        if (!submit.isConnected || !available(selectedScope, selectedFormat)) throw new Error("export_unavailable");
        const disposition = response.headers.get("Content-Disposition") || "";
        const utf8Match = disposition.match(/filename\*\s*=\s*UTF-8''([^;\s"]+)/i);
        let decodedFilename = "";
        if (utf8Match?.[1]) {
          try { decodedFilename = decodeURIComponent(utf8Match[1]); } catch {}
        }
        const filename = decodedFilename || disposition.match(/filename="([^"]+)"/)?.[1] || "graf-export." + selectedFormat;
        const href = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = href;
        link.download = filename;
        link.hidden = true;
        document.body.append(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(href), 60000);
        setStatus(
          form.dataset.exportDelivery === "save"
            ? tr("export.file_ready_to_save", "Файл готов к сохранению.")
            : tr("export.download_started", "Скачивание началось."),
          "success"
        );
        setBusy(false);
        if (form.closest("dialog") === dialog) close();
        else if (form.closest("dialog[open]")) submit.focus({ preventScroll: true });
      } catch (error) {
        const code = error instanceof Error ? error.message : "export_failed";
        setStatus(errorMessage(code), "error");
        setBusy(false);
        if (submit.isConnected && !submit.disabled && form.closest("dialog[open]")) submit.focus({ preventScroll: true });
      } finally {
        setBusy(false);
      }
    });
    const copyText = async (trigger, selectedScope) => {
      if (submitting || !trigger.isConnected || !available(selectedScope, "txt")) return;
      const feedback = trigger === directCopy ? directStatus : status;
      setBusy(true);
      setStatus(tr("export.preparing_copy", "Готовим текст для копирования…"), "progress", feedback);
      try {
        const response = await requestExport("txt", selectedScope);
        if (!response) return;
        let text = await response.text();
        if (selectedScope === "summary" && main?.dataset?.viralCopyFooter !== "false") {
          let footerUrl = main?.dataset?.viralReferralUrl?.trim() || "";
          if (!footerUrl.includes("/r/")) {
            try {
              const csrfMeta = document.querySelector('meta[name="csrf-token"]')?.content || "";
              const refResp = await fetch("/api/v1/cabinet/summary-sharing/referral-url", {
                method: "POST",
                credentials: "same-origin",
                headers: csrfMeta ? { "X-CSRF-Token": csrfMeta } : {},
              });
              if (refResp.ok) {
                const refJson = await refResp.json();
                if (refJson?.referral_url) {
                  footerUrl = String(refJson.referral_url).trim();
                  if (main?.dataset) main.dataset.viralReferralUrl = footerUrl;
                }
              }
            } catch (_) {}
          }
          const rawOrigin = window?.location?.origin || "";
          const origin = rawOrigin && rawOrigin !== "null" ? rawOrigin : "";
          if (!footerUrl && origin) footerUrl = `${origin}/`;
          if (footerUrl) {
            text = `${text.trimEnd()}\n\n${tr("export.viral_footer", "— Итоги подготовлены в GRAF: {url}", { url: footerUrl })}`;
          }
        }
        if (!trigger.isConnected || !available(selectedScope, "txt")) throw new Error("export_unavailable");
        await (typeof writeClipboardText === "function"
          ? writeClipboardText(text)
          : (async () => {
              if (!navigator.clipboard?.writeText) throw new Error("clipboard_unavailable");
              await navigator.clipboard.writeText(text);
            })());
        setStatus(tr("export.text_copied", "Текст скопирован."), "success", feedback);
        if (trigger === directCopy && directCopyLabel) {
          if (copyResetTimer) clearTimeout(copyResetTimer);
          directCopy.dataset.copyState = "copied";
          copyResetTimer = setTimeout(() => {
            copyResetTimer = null;
            if (!directCopy.isConnected) return;
            delete directCopy.dataset.copyState;
            syncAvailability();
          }, 2000);
          copyResetTimer?.unref?.();
        }
      } catch (error) {
        const code = error instanceof Error ? error.message : "export_failed";
        setStatus(errorMessage(code), "error", feedback);
      } finally {
        setBusy(false);
      }
    };
    copy?.addEventListener("click", () => copyText(copy, scope?.value || "transcript"));
    directCopy?.addEventListener("click", () => copyText(directCopy, detailScope()));
    syncAvailability();
  };

  const initMeetingDeleteDialog = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const dialog = document.querySelector("[data-meeting-delete-dialog]");
    const opener = document.querySelector("[data-meeting-delete-dialog-open]");
    if (!dialog || !opener || dialog.dataset.ready === "true") return;
    dialog.dataset.ready = "true";
    dialog.querySelector("form")?.addEventListener("submit", async event => {
      if (!supportsRecordingDeletionBridge() || !window.webkit?.messageHandlers?.grafLocalRecording) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const detail = document.querySelector("main[data-meeting-id]");
      if (!detail) return;
      const submit = dialog.querySelector('[type="submit"]');
      if (submit?.disabled) return;
      if (submit) submit.disabled = true;
      const result = await requestNativeDeletion([detail]);
      if (result.saved && (result.accepted || result.pending)) {
        detail.querySelectorAll("audio, video").forEach(player => { player.pause(); player.removeAttribute("src"); player.load(); });
        location.assign("/desktop/meetings");
      } else {
        if (submit) submit.disabled = false;
        let error = dialog.querySelector('[data-native-delete-error]');
        if (!error) { error = document.createElement("p"); error.dataset.nativeDeleteError = ""; error.setAttribute("role","alert"); dialog.append(error); }
        error.textContent = result.rejected
          ? tr("detail.delete_no_permission", "Нет права удалить запись.")
          : result.unknown
          ? tr("detail.delete_app_timeout", "Ответ приложения пока не получен. Проверьте раздел «Удаления».")
          : tr("list.delete_save_failed", "Не удалось сохранить запрос удаления. Повторите попытку.");
      }
    }, true);
    let returnFocus = null;
    const close = () => {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      restoreMeetingActionFocus(returnFocus);
      returnFocus = null;
    };
    opener.addEventListener("click", () => {
      returnFocus = opener;
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      dialog.querySelector("[data-meeting-delete-dialog-title]")?.focus({ preventScroll: true });
    });
    dialog.querySelector("[data-meeting-delete-dialog-cancel]")?.addEventListener("click", close);
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      close();
    });
    closeOnBackdropClick(dialog, () => close());
    dialog.addEventListener("keydown", (event) => trapModalFocus(dialog, event, { cycleAll: true }));
  };

  const initMeetingDetailQuickTools = () => {
    document.querySelectorAll("[data-detail-quick-link]").forEach((button) => {
      if (button.dataset.quickLinkReady === "true") return;
      button.dataset.quickLinkReady = "true";
      let resetTimer = null;
      button.addEventListener("click", async () => {
        if (button.disabled) return;
        const path = button.dataset.quickLinkPath || window.location.pathname;
        const href = new URL(path, window.location.origin).href;
        const status = button.closest(".action-row")?.querySelector("[data-detail-quick-link-status]");
        const linkIcon = button.querySelector("[data-quick-link-icon]");
        const checkIcon = button.querySelector("[data-quick-link-check]");
        try {
          await writeClipboardText(href);
          if (resetTimer) clearTimeout(resetTimer);
          button.dataset.copyState = "copied";
          if (linkIcon) linkIcon.hidden = true;
          if (checkIcon) checkIcon.hidden = false;
          if (status) status.textContent = tr("detail.link_copied", "Ссылка на встречу скопирована.");
          resetTimer = setTimeout(() => {
            resetTimer = null;
            if (!button.isConnected) return;
            delete button.dataset.copyState;
            if (linkIcon) linkIcon.hidden = false;
            if (checkIcon) checkIcon.hidden = true;
          }, 2000);
          resetTimer?.unref?.();
        } catch {
          if (status) status.textContent = tr("detail.link_copy_failed", "Не удалось скопировать ссылку.");
        }
      });
    });

    const openTranscriptFind = () => {
      const main = document.querySelector(".detail-page-main");
      const transcript = main?.querySelector("[data-playback-transcript]");
      const input = main?.querySelector("[data-transcript-search-input]");
      if (!main || !input || !transcript || transcript.hidden) return false;
      const recordingTab = main.querySelector('[data-detail-tab="recording"]');
      if (recordingTab && recordingTab.getAttribute("aria-selected") !== "true") {
        activateDetailTab("recording", { focusPanel: false });
      }
      const form = input.closest("[data-transcript-search]");
      if (form) form.hidden = false;
      input.focus({ preventScroll: true });
      input.select?.();
      return true;
    };

    document.querySelectorAll("[data-detail-find-open]").forEach((button) => {
      if (button.dataset.findOpenReady === "true") return;
      button.dataset.findOpenReady = "true";
      const main = document.querySelector(".detail-page-main");
      const transcript = main?.querySelector("[data-playback-transcript]");
      if (!transcript || transcript.hidden) button.hidden = true;
      button.addEventListener("click", () => {
        openTranscriptFind();
      });
    });

    if (document.body.dataset.detailFindShortcutReady !== "true") {
      document.body.dataset.detailFindShortcutReady = "true";
      document.addEventListener("keydown", (event) => {
        if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === "f") {
          if (document.querySelector("dialog[open]")) return;
          if (openTranscriptFind()) event.preventDefault();
        }
      });
    }
  };

  const writeClipboardText = async (value) => {
    if (!value) throw new Error("clipboard_empty");
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(value);
        return;
      } catch {
        // Fall through to the native textarea fallback when permissions deny
        // clipboard access (common in embedded or non-secure contexts).
      }
    }
    if (!document?.body || typeof document.execCommand !== "function") throw new Error("clipboard_unavailable");
    const fallback = document.createElement("textarea");
    fallback.value = value;
    fallback.setAttribute("readonly", "true");
    fallback.style.position = "fixed";
    fallback.style.top = "0";
    fallback.style.left = "0";
    fallback.style.opacity = "0";
    const focused = document.activeElement;
    let lastModalDialog = null;
    try {
      const modalDialogs = typeof document.querySelectorAll === "function"
        ? document.querySelectorAll("dialog[open]:modal")
        : null;
      if (modalDialogs?.length) lastModalDialog = modalDialogs[modalDialogs.length - 1];
    } catch (_) { /* Selector fallback for lightweight DOM mocks */ }
    const focusedDialog = focused && typeof focused.closest === "function" ? focused.closest("dialog[open]") : null;
    let focusedModal = null;
    try {
      focusedModal = focused && typeof focused.closest === "function" ? focused.closest("dialog[open]:modal") : null;
    } catch (_) {
      focusedModal = focusedDialog;
    }
    const container = focusedModal || lastModalDialog || focusedDialog || document.body;
    container.append(fallback);
    fallback.select();
    try {
      if (!document.execCommand("copy")) throw new Error("clipboard_unavailable");
    } finally {
      fallback.remove();
      if (focused?.isConnected) {
        focused.focus({ preventScroll: true });
      }
    }
  };

  const initBillingCopyControls = () => {
    document.querySelectorAll("[data-copy-value], [data-copy-target]").forEach((button) => {
      if (button.dataset.copyReady === "true") return;
      button.dataset.copyReady = "true";
      const originalLabel = button.textContent;
      let resetTimer = null;
      button.addEventListener("click", async () => {
        const targetId = button.dataset.copyTarget;
        const target = targetId ? document.getElementById(targetId) : null;
        const value = targetId ? target?.value || target?.textContent?.trim() : button.dataset.copyValue;
        let status = button.parentElement?.querySelector("[data-copy-status]");
        if (!status) {
          status = document.createElement("span");
          status.dataset.copyStatus = "true";
          status.setAttribute("role", "status");
          status.setAttribute("aria-live", "polite");
          if (button.closest(".agent-cmd-bar")) status.className = "sr-only";
          button.parentElement?.append(status);
        }
        try {
          await writeClipboardText(value);
          status.textContent = tr("billing.copied", "Скопировано.");
          if (button.closest(".agent-cmd-bar")) {
            status.className = "sr-only";
            if (resetTimer) window.clearTimeout(resetTimer);
            button.textContent = `✓ ${tr("billing.copied_short", "Скопировано")}`;
            button.dataset.copied = "true";
            resetTimer = window.setTimeout(() => {
              button.textContent = originalLabel;
              delete button.dataset.copied;
            }, 2000);
          }
        } catch {
          status.textContent = tr("billing.copy_failed", "Не удалось скопировать. Выделите текст вручную.");
          if (button.closest(".agent-cmd-bar")) {
            status.className = "agent-copy-error";
          }
        }
      });
      button.hidden = false;
    });
  };

  let meetingTitleEditor = null;
  let meetingTitleHeaderObserver = null;
  const titleEditorActive = () => meetingTitleEditor?.active() || false;

  const initMeetingTitleEditor = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const form = document.querySelector("[data-meeting-title-form]");
    if (form?.dataset.ready === "true") return;
    meetingTitleHeaderObserver?.disconnect();
    const header = document.querySelector("[data-meeting-detail-header]");
    if (!header) return;
    const detail = header.closest("[data-meeting-id]");
    const headerObserver = new ResizeObserver(() => {
      if (!header.isConnected) { headerObserver.disconnect(); return; }
      header.classList.toggle("meeting-title-header-scrolls", header.offsetHeight > detail.clientHeight / 2);
    });
    headerObserver.observe(header);
    headerObserver.observe(detail);
    meetingTitleHeaderObserver = headerObserver;
    if (!form) return;
    form.dataset.ready = "true";
    const input = form.querySelector("[data-meeting-title-input]");
    const display = form.querySelector("[data-meeting-title-open]");
    const version = form.elements.expected_version;
    const error = form.querySelector("#meeting-title-error");
    const status = form.querySelector("[data-meeting-title-status]");
    let confirmed = form.dataset.confirmedTitle;
    let editing = !error.hidden;
    let pending = null;
    let uncertain = false;
    let terminal = false;
    let needsExplicitRetry = editing;
    const current = () => form.isConnected && detail === document.querySelector("#cabinet-main");
    const dirty = () => input.value.trim() !== confirmed;
    const showError = (message) => {
      error.textContent = message;
      error.hidden = !message;
      input.setAttribute("aria-invalid", String(Boolean(message)));
    };
    const showEditor = (open, focus = false) => {
      editing = open;
      input.hidden = !open;
      display.hidden = open;
      if (focus) (open ? input : display).focus({ preventScroll: true });
      if (open && focus) input.select();
    };
    const accept = (title, token) => {
      confirmed = title;
      form.dataset.confirmedTitle = title;
      version.value = token;
      input.value = title;
      display.textContent = title;
      display.setAttribute("aria-label", tr("title.rename_aria", "Переименовать встречу: {title}", { title }));
      document.title = `${title} - GRAF`;
      uncertain = false;
      needsExplicitRetry = false;
      showError("");
      clearMeetingHistoryCache();
    };
    const recover = async (response, code = "") => {
      if (!current()) return true;
      if (code === "meeting_deletion_active") {
        terminal = true;
        renderMeetingDetailRecovery(detail, "unavailable");
        return true;
      }
      if (await recoverMeetingDetailFromResponse(response)) {
        terminal = true;
        return true;
      }
      if ([401, 403, 404, 410].includes(response.status)) {
        terminal = true;
        input.readOnly = true;
        showError(tr("title.session_expired", "Сессия страницы устарела. Обновите страницу."));
        return true;
      }
      return false;
    };
    const finish = () => {
      if (!current()) return;
      input.readOnly = terminal;
      form.removeAttribute("aria-busy");
      pending = null;
    };
    const save = (explicit = false) => {
      if (terminal || !current()) return Promise.resolve(true);
      if (pending) return pending;
      if (needsExplicitRetry && !explicit) return Promise.resolve(false);
      if (!dirty() && !uncertain) {
        showError("");
        showEditor(false, document.activeElement === input);
        return Promise.resolve(true);
      }
      if (!input.value.trim() || Array.from(input.value.trim()).length > 500) {
        showError(!input.value.trim()
          ? tr("title.empty_error", "Введите название встречи")
          : tr("title.too_long_error", "Название должно содержать не больше 500 символов"));
        needsExplicitRetry = true;
        return Promise.resolve(false);
      }
      input.readOnly = true;
      form.setAttribute("aria-busy", "true");
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 15000);
      pending = (async () => {
        try {
          const response = await fetch(form.action, {
            method: "POST", body: new FormData(form), credentials: "same-origin",
            headers: { Accept: "application/json", "X-CSRF-Token": csrfToken }, signal: controller.signal,
          });
          if (!current()) return false;
          const data = await response.clone().json().catch(() => ({}));
          if (await recover(response, data.code)) return terminal;
          if (!current()) return false;
          if (!response.ok) {
            needsExplicitRetry = true;
            if (data.code === "meeting_title_conflict" && typeof data.title_version === "string") {
              confirmed = data.title;
              version.value = data.title_version;
              uncertain = false;
              showError(tr("title.conflict_current", "{message}. Текущее название: {title}", { message: data.message, title: data.title }));
            } else {
              uncertain = response.status >= 500;
              showError(data.message || tr("title.save_uncertain", "Не удалось подтвердить сохранение. Нажмите Enter, чтобы повторить, или Esc, чтобы проверить название."));
            }
            return false;
          }
          if (data.meeting_id !== detail.dataset.meetingId || typeof data.title !== "string" || !data.title_version) throw new Error("Unexpected title response");
          const focus = document.activeElement === input;
          accept(data.title, data.title_version);
          showEditor(false, focus);
          status.textContent = tr("title.saved", "Название сохранено");
          return true;
        } catch {
          if (current()) {
            uncertain = true;
            needsExplicitRetry = true;
            showError(tr("title.save_uncertain", "Не удалось подтвердить сохранение. Нажмите Enter, чтобы повторить, или Esc, чтобы проверить название."));
          }
          return false;
        } finally {
          window.clearTimeout(timer);
          finish();
        }
      })();
      return pending;
    };
    const cancel = async () => {
      if (pending || terminal) return;
      if (!uncertain) {
        accept(confirmed, version.value);
        showEditor(false, true);
        return;
      }
      // After an ambiguous response only the server can confirm the current name.
      input.readOnly = true;
      form.setAttribute("aria-busy", "true");
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 15000);
      pending = (async () => {
        try {
          const response = await fetch(form.action.replace(/\/title$/, ""), {
            credentials: "same-origin", cache: "no-store", signal: controller.signal,
            headers: { "HX-Request": "true" },
          });
          if (await recover(response)) return;
          if (!response.ok) throw new Error("Title refresh failed");
          const page = new DOMParser().parseFromString(await response.text(), "text/html");
          const fresh = page.querySelector("[data-meeting-title-form]");
          if (!fresh || fresh.closest("[data-meeting-id]")?.dataset.meetingId !== detail.dataset.meetingId) throw new Error("Missing title");
          if (!current()) return;
          accept(fresh.dataset.confirmedTitle, fresh.elements.expected_version.value);
          showEditor(false, true);
        } catch {
          if (current()) showError(tr("title.check_failed", "Не удалось проверить название. Проверьте соединение и нажмите Esc еще раз."));
        } finally {
          window.clearTimeout(timer);
          finish();
        }
      })();
      await pending;
    };
    display.addEventListener("click", () => showEditor(true, true));
    form.addEventListener("submit", (event) => { event.preventDefault(); void save(true); });
    input.addEventListener("keydown", (event) => {
      if (event.isComposing || event.keyCode === 229) return;
      if (event.key === "Escape") { event.preventDefault(); void cancel(); }
      if (event.key === "Enter") { event.preventDefault(); void save(true); }
    });
    input.addEventListener("blur", () => { if (editing) void save(); });
    input.addEventListener("paste", (event) => {
      if (/[\x00-\x1f\x7f-\x9f\u2028\u2029]/.test(event.clipboardData?.getData("text") || "")) {
        event.preventDefault();
        showError(tr("title.single_line_error", "Название должно быть одной строкой"));
      }
    });
    showEditor(editing);
    meetingTitleEditor = {
      refreshDetail: (nextDetail) => {
        const nextForm = nextDetail.querySelector("[data-meeting-title-form]");
        if (!current() || !nextForm || nextDetail.dataset.meetingId !== detail.dataset.meetingId
          || nextForm.getAttribute("action") !== form.getAttribute("action")) return false;
        const ancestors = [];
        let node = form, nextNode = nextForm;
        while (node !== detail && nextNode !== nextDetail) {
          if (node.parentElement.tagName !== nextNode.parentElement.tagName) return false;
          ancestors.push([node, nextNode]);
          node = node.parentElement; nextNode = nextNode.parentElement;
        }
        if (node !== detail || nextNode !== nextDetail) return false;
        // Keep the editor and its captured main/header connected: detaching would blur/save.
        for (const [kept, incoming] of ancestors) {
          const parent = kept.parentElement, nextParent = incoming.parentElement;
          while (kept.previousSibling) kept.previousSibling.remove();
          while (kept.nextSibling) kept.nextSibling.remove();
          const siblings = Array.from(nextParent.childNodes), index = siblings.indexOf(incoming);
          kept.before(...siblings.slice(0, index));
          kept.after(...siblings.slice(index + 1));
          for (const attribute of Array.from(parent.attributes)) parent.removeAttribute(attribute.name);
          for (const attribute of nextParent.attributes) parent.setAttribute(attribute.name, attribute.value);
        }
        return true;
      },
      active: () => current() && !terminal && (editing || Boolean(pending)),
      blocksNavigation: () => current() && !terminal && (dirty() || uncertain || Boolean(pending)),
      save,
      focus: () => input.focus({ preventScroll: true }),
    };
  };

  document.addEventListener("click", (event) => {
    const editor = meetingTitleEditor;
    const link = event.target.closest?.("a[href]");
    if (!editor?.blocksNavigation() || !link || event.defaultPrevented || event.button !== 0
      || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey
      || link.hasAttribute("download") || (link.target && link.target !== "_self")) return;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin || (url.pathname === location.pathname && url.search === location.search && url.hash)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    void editor.save().then((saved) => {
      if (saved) location.assign(url.href);
      else editor.focus();
    });
  }, true);
  document.addEventListener("htmx:confirm", (event) => {
    const editor = meetingTitleEditor;
    const target = event.detail?.target;
    const form = document.querySelector("[data-meeting-title-form]");
    if (!editor?.blocksNavigation() || !form || !target?.contains?.(form)) return;
    event.preventDefault();
    void editor.save().then((saved) => {
      if (saved) event.detail.issueRequest(true);
      else editor.focus();
    });
  });
  document.addEventListener("htmx:beforeRequest", (event) => {
    const form = document.querySelector("[data-meeting-title-form]");
    if (form && event.detail?.target?.contains?.(form)) {
      event.detail.xhr.grafTitleVersion = form.elements.expected_version.value;
    }
  });
  document.addEventListener("htmx:beforeSwap", (event) => {
    const form = document.querySelector("[data-meeting-title-form]");
    if (!form || !event.detail?.target?.contains?.(form)) return;
    const requestedVersion = event.detail.xhr?.grafTitleVersion;
    if (titleEditorActive() || (requestedVersion && requestedVersion !== form.elements.expected_version.value)) {
      event.detail.shouldSwap = false;
    }
  });
  window.addEventListener("beforeunload", (event) => {
    if (!meetingTitleEditor?.blocksNavigation()) return;
    event.preventDefault();
    event.returnValue = "";
  });

