  const authUploadFailure = (code) => [
    "csrf_token_missing",
    "csrf_token_invalid",
    "auth_session_required_for_manual_upload",
    "auth_session_invalid",
    "auth_session_expired"
  ].includes(code);
  const conflictUploadFailure = (code) => [
    "media_revision_fingerprint_conflict",
    "media_revision_not_accepting_uploads",
    "meeting_not_accepting_uploads",
    "idempotency_conflict"
  ].includes(code);
  const manualUploadLimits = () => {
    const dialog = document.querySelector("[data-manual-upload-dialog]");
    const number = (value) => {
      const parsed = Number.parseInt(value || "", 10);
      return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
    };
    return {
      bytes: number(dialog?.dataset.uploadMaxBytes),
      bytesLabel: dialog?.dataset.uploadMaxBytesLabel || "",
      duration: number(dialog?.dataset.uploadMaxDuration),
      durationLabel: dialog?.dataset.uploadMaxDurationLabel || ""
    };
  };
  const uploadFailureMessage = (code) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const limits = manualUploadLimits();
    return ({
      empty_media_upload: tr("upload.err_empty", "Файл пустой"),
      upload_part_bytes_exceeded: limits.bytesLabel
        ? tr("upload.err_too_large_limit", "Файл больше {limit}", { limit: limits.bytesLabel })
        : tr("upload.err_too_large", "Файл слишком большой"),
      recording_duration_exceeded: limits.durationLabel
        ? tr("upload.err_too_long_limit", "Запись длиннее {limit}", { limit: limits.durationLabel })
        : tr("upload.err_too_long", "Запись слишком длинная"),
      unsafe_meeting_title: tr("upload.err_unsafe_title", "Измените название")
    })[code] || tr("upload.err_generic", "Не удалось загрузить. Повторите попытку");
  };

  // Decimal units (base 1000) localized for RU / EN, matching the rest of the cabinet.
  const formatBytes = (value) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (!Number.isFinite(value) || value <= 0) return "";
    const en = Boolean(globalThis.window?.GRAF_I18N?.isEnglish?.());
    const decimal = (amount, digits) => {
      const text = amount.toFixed(digits);
      const trimmed = text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
      return en ? trimmed : trimmed.replace(".", ",");
    };
    if (value < 1000) return `${value} ${tr("upload.unit_bytes", "байт")}`;
    if (value < 1000 * 1000) return `${Math.round(value / 1000)} ${tr("upload.unit_kb", "КБ")}`;
    if (value < 1000 * 1000 * 1000) return `${decimal(value / 1e6, value < 1e7 ? 1 : 0)} ${tr("upload.unit_mb", "МБ")}`;
    return `${decimal(value / 1e9, 2)} ${tr("upload.unit_gb", "ГБ")}`;
  };
  const formatUploadDuration = (seconds) => window.GRAFTime?.formatDuration
    ? window.GRAFTime.formatDuration(seconds)
    : `${Math.floor(seconds / 60)} ${tr("time.minutes_short", "мин")}`;

  const readMediaDuration = (file) => new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const media = document.createElement(file.type?.startsWith("video/") ? "video" : "audio");
    let settled = false;
    const done = (value) => {
      if (settled) return;
      settled = true;
      URL.revokeObjectURL(url);
      resolve(value);
    };
    const timer = window.setTimeout(() => done(null), 3500);
    media.preload = "metadata";
    media.onloadedmetadata = () => {
      window.clearTimeout(timer);
      done(Number.isFinite(media.duration) && media.duration > 0 ? Math.ceil(media.duration) : null);
    };
    media.onerror = () => {
      window.clearTimeout(timer);
      done(null);
    };
    media.src = url;
  });

  const currentMeetingListUrl = () => {
    const fallback = `${window.location.pathname}${window.location.search}`;
    const form = document.querySelector(".cabinet-list-controls");
    if (!(form instanceof HTMLFormElement)) return fallback;
    try {
      const url = new URL(form.action || fallback, window.location.href);
      const current = new URL(fallback, window.location.href);
      const params = new URLSearchParams(current.search);
      new URLSearchParams(url.search).forEach((value, key) => params.set(key, value));
      new FormData(form).forEach((value, key) => {
        if (typeof value !== "string") return;
        params.delete(key);
        if (value) params.append(key, value);
      });
      url.search = params.toString();
      return `${url.pathname}${url.search}`;
    } catch {
      return fallback;
    }
  };

  const refreshMeetingList = async () => {
    const target = document.querySelector("#meeting-list-region");
    if (!target || !window.htmx?.ajax) return;
    const url = currentMeetingListUrl();
    try {
      await window.htmx.ajax("GET", url, {
        target: "#meeting-list-region",
        select: "#meeting-list-region",
        swap: "outerHTML"
      });
    } catch (_err) {
      // The accepted meeting link remains available if the list refresh cannot complete.
    }
  };

  const initManualUpload = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const dialog = document.querySelector("[data-manual-upload-dialog]");
    if (!dialog || dialog.dataset.manualUploadReady === "true") return;
    dialog.dataset.manualUploadReady = "true";

    const form = dialog.querySelector("[data-manual-upload-form]");
    const dropZone = dialog.querySelector("[data-manual-upload-dropzone]");
    const dropTitle = dialog.querySelector("[data-manual-upload-drop-title]");
    const dropHint = dialog.querySelector("[data-manual-upload-drop-hint]");
    const fileInput = dialog.querySelector("[data-manual-upload-file]");
    const fileCard = dialog.querySelector("[data-manual-upload-file-card]");
    const fileName = dialog.querySelector("[data-manual-upload-file-name]");
    const titleInput = dialog.querySelector("[data-manual-upload-title]");
    const archiveInput = dialog.querySelector("[data-manual-upload-archive]");
    const durationInput = dialog.querySelector("[data-manual-upload-duration]");
    const localIdInput = dialog.querySelector("[data-manual-upload-local-id]");
    const fileMeta = dialog.querySelector("[data-manual-upload-file-meta]");
    const fileDuration = dialog.querySelector("[data-manual-upload-file-duration]");
    const validation = dialog.querySelector("[data-manual-upload-validation]");
    const submit = dialog.querySelector("[data-manual-upload-submit]");
    let selectedFile = null;
    let lastTrigger = null;
    let uploadCounter = 0;
    const activeUploadActivities = new Set();

    const setValidation = (message = "", tone = "neutral") => {
      if (!validation) return;
      validation.textContent = message;
      validation.dataset.tone = tone;
      validation.hidden = !message;
    };

    const syncReady = () => {
      const duration = Number.parseInt(durationInput?.value || "0", 10);
      const ready = Boolean(
        dialog.dataset.uploadAvailable === "true"
          && selectedFile
          && Number.isFinite(duration)
          && duration > 0
          && csrfToken,
      );
      if (submit) submit.disabled = !ready;
    };

    const ensureLocalId = () => {
      if (!localIdInput || localIdInput.value) return;
      localIdInput.value = `manual-upload-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    };

    const resetFilePreview = () => {
      if (fileCard) fileCard.hidden = true;
      if (fileName) fileName.textContent = tr("upload.no_file_selected", "Файл не выбран");
      if (fileMeta) fileMeta.textContent = "";
      if (fileDuration) fileDuration.textContent = "";
      if (dropTitle) dropTitle.textContent = tr("upload.drop_file", "Перетащите файл");
      if (dropHint) dropHint.hidden = false;
      dropZone?.classList.remove("has-file");
    };

    const resetDraft = () => {
      selectedFile = null;
      if (fileInput) fileInput.value = "";
      if (titleInput) titleInput.value = "";
      const languageInput = form?.querySelector("[data-manual-upload-language]")
        || dialog.querySelector("[data-manual-upload-language]");
      if (languageInput) languageInput.value = "";
      if (archiveInput) archiveInput.checked = true;
      if (durationInput) durationInput.value = "";
      if (localIdInput) localIdInput.value = "";
      resetFilePreview();
      setValidation();
      syncReady();
    };

    const ensureUploadHost = () => {
      let host = document.querySelector("[data-upload-activity-list]");
      if (host) return host;
      host = document.createElement("div");
      host.className = "upload-activity-list";
      host.dataset.uploadActivityList = "";
      const listRegion = document.querySelector("#meeting-list-region");
      const toolbar = document.querySelector(".meeting-toolbar");
      if (listRegion?.parentNode) listRegion.parentNode.insertBefore(host, listRegion);
      else toolbar?.after(host);
      return host;
    };

    const announceUploadActivity = (activity, message) => {
      const announcer = document.querySelector("[data-upload-activity-announcer]");
      if (!announcer || !message) return;
      const title = activity.titleLabel?.textContent?.trim() || tr("upload.title_fallback", "Загрузка");
      announcer.textContent = `${title}: ${message}`;
    };

    const updateActivityControls = (activity) => {
      const state = activity.state;
      if (activity.cancelButton) activity.cancelButton.hidden = state !== "uploading";
      if (activity.retryButton) {
        activity.retryButton.hidden = state !== "failed" || activity.recoveryMode !== null;
      }
      if (activity.recoverButton) {
        activity.recoverButton.hidden = state !== "failed" || activity.recoveryMode === null;
        if (activity.recoveryMode === "auth") activity.recoverButton.textContent = tr("common.refresh_page", "Обновить страницу");
        if (activity.recoveryMode === "conflict") activity.recoverButton.textContent = tr("upload.choose_another_file", "Выбрать другой файл");
      }
      if (activity.resumeButton) activity.resumeButton.hidden = state !== "canceled";
      if (activity.detailLink) activity.detailLink.hidden = !activity.detailHref;
    };

    const setActivityProgress = (activity, value, determinate = true) => {
      const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
      const percent = Math.max(0, Math.min(99, Number.isFinite(value) ? value : 0));
      activity.progressDeterminate = determinate;
      activity.progress?.classList.toggle("is-indeterminate", !determinate);
      if (determinate) {
        if (activity.progress) activity.progress.hidden = false;
        activity.progress?.setAttribute("aria-valuenow", String(percent));
        if (activity.progressBar) activity.progressBar.style.width = `${percent}%`;
        if (activity.percentLabel) {
          activity.percentLabel.textContent = `${percent}%`;
          activity.percentLabel.hidden = false;
        }
        const bucket = Math.floor(percent / 10) * 10;
        if (bucket >= 10 && bucket !== activity.announcedProgressBucket) {
          activity.announcedProgressBucket = bucket;
          announceUploadActivity(activity, tr("upload.progress_bucket", "Загружаем {percent}%", { percent: bucket }));
        }
      } else {
        if (activity.progress) activity.progress.hidden = false;
        activity.progress?.removeAttribute("aria-valuenow");
        if (activity.progressBar) activity.progressBar.style.width = "0";
        if (activity.percentLabel) {
          activity.percentLabel.textContent = "";
          activity.percentLabel.hidden = true;
        }
      }
    };

    const setActivityState = (activity, state, message, tone = "neutral") => {
      const previousState = activity.state;
      activity.state = state;
      if (!activity.row) return;
      activity.row.dataset.uploadActivityState = state;
      if (activity.status) {
        activity.status.textContent = message;
        activity.status.dataset.tone = tone;
      }
      const progressActive = state === "uploading";
      if (activity.progress) {
        activity.progress.hidden = !progressActive;
        if (!progressActive) {
          activity.progress.classList.remove("is-indeterminate");
          activity.progress.removeAttribute("aria-valuenow");
        }
      }
      if (activity.progressBar && !progressActive) activity.progressBar.style.width = "0";
      if (activity.percentLabel && !progressActive) {
        activity.percentLabel.textContent = "";
        activity.percentLabel.hidden = true;
      }
      if (state !== previousState) announceUploadActivity(activity, message);
      updateActivityControls(activity);
    };

    const clearUploadActivityPayload = (activity) => {
      activity.file = null;
      activity.title = "";
      activity.duration = 0;
      activity.localId = "";
      activity.language = "";
    };

    const scrubUploadActivities = () => {
      activeUploadActivities.forEach((activity) => {
        const xhr = activity.xhr;
        activity.xhr = null;
        if (xhr && !activity.accepted) {
          xhr.onload = null;
          xhr.onerror = null;
          xhr.onabort = null;
          xhr.upload.onprogress = null;
          xhr.abort();
        }
        clearUploadActivityPayload(activity);
        activity.row?.replaceChildren();
        activity.row = null;
      });
      activeUploadActivities.clear();
    };

    const revokedUploadMeetingIds = new Set();
    revokeManualUploadMeeting = (meetingId) => {
      revokedUploadMeetingIds.add(meetingId);
      for (const activity of activeUploadActivities) {
        if (activity.meetingId !== meetingId) continue;
        clearUploadActivityPayload(activity);
        activity.detailHref = "";
        activity.detailLink?.removeAttribute("href");
        activity.row?.remove();
        activity.row = null;
        activeUploadActivities.delete(activity);
        document.querySelector("[data-upload-activity-announcer]")?.replaceChildren();
      }
    };

    const createUploadActivity = ({ file, title, duration, localId, archiveAudio, language = "" }) => {
      const host = ensureUploadHost();
      uploadCounter += 1;
      const row = document.createElement("article");
      row.className = "upload-activity-row";
      row.dataset.uploadActivityRow = "";
      row.dataset.uploadActivityState = "queued";
      row.innerHTML = `
        <span class="upload-activity-icon" aria-hidden="true"></span>
        <div class="upload-activity-copy">
          <strong data-upload-activity-title></strong>
          <span data-upload-activity-meta></span>
          <span class="upload-activity-state">
            <span data-upload-activity-status></span>
            <span class="upload-activity-percent" data-upload-activity-percent hidden></span>
          </span>
          <span class="upload-activity-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" hidden>
            <span data-upload-activity-progress-bar></span>
          </span>
        </div>
        <div class="upload-activity-actions">
          <button class="button quiet upload-activity-action" type="button" data-upload-activity-cancel></button>
          <button class="button quiet upload-activity-action" type="button" data-upload-activity-retry hidden></button>
          <button class="button quiet upload-activity-action" type="button" data-upload-activity-recover hidden></button>
          <button class="button quiet upload-activity-action" type="button" data-upload-activity-resume hidden></button>
          <a class="button quiet upload-activity-action" href="#" data-upload-activity-detail hidden></a>
        </div>
      `;
      row.querySelector(".upload-activity-progress")?.setAttribute("aria-label", tr("upload.progress_aria", "Прогресс загрузки"));
      row.querySelector(".upload-activity-actions")?.setAttribute("aria-label", tr("upload.controls_aria", "Управление загрузкой"));
      const cancelBtn = row.querySelector("[data-upload-activity-cancel]");
      const retryBtn = row.querySelector("[data-upload-activity-retry]");
      const recoverBtn = row.querySelector("[data-upload-activity-recover]");
      const resumeBtn = row.querySelector("[data-upload-activity-resume]");
      const detailAnchor = row.querySelector("[data-upload-activity-detail]");
      if (cancelBtn) cancelBtn.textContent = tr("upload.cancel", "Отменить");
      if (retryBtn) retryBtn.textContent = tr("common.retry", "Повторить");
      if (recoverBtn) recoverBtn.textContent = tr("upload.recover", "Восстановить");
      if (resumeBtn) resumeBtn.textContent = tr("common.continue", "Продолжить");
      if (detailAnchor) detailAnchor.textContent = tr("common.open", "Открыть");
      host.prepend(row);

      const displayTitle = title || file.name || tr("upload.numbered", "Загрузка {count}", { count: uploadCounter });
      const activity = {
        row,
        file,
        title,
        duration,
        localId,
        archiveAudio,
        language,
        state: "queued",
        xhr: null,
        accepted: false,
        recoveryMode: null,
        detailHref: "",
        progressDeterminate: true,
        announcedProgressBucket: null,
        titleLabel: row.querySelector("[data-upload-activity-title]"),
        meta: row.querySelector("[data-upload-activity-meta]"),
        status: row.querySelector("[data-upload-activity-status]"),
        progress: row.querySelector(".upload-activity-progress"),
        progressBar: row.querySelector("[data-upload-activity-progress-bar]"),
        percentLabel: row.querySelector("[data-upload-activity-percent]"),
        cancelButton: cancelBtn,
        retryButton: retryBtn,
        recoverButton: recoverBtn,
        resumeButton: resumeBtn,
        detailLink: detailAnchor
      };
      if (activity.titleLabel) activity.titleLabel.textContent = displayTitle;
      if (activity.meta) {
        activity.meta.textContent = `${file.name || tr("common.file", "Файл")} · ${formatBytes(file.size)} · ${formatUploadDuration(duration)}`;
      }
      activeUploadActivities.add(activity);
      row.addEventListener("click", (event) => {
        if (!(event.target instanceof Element)) return;
        if (event.target.closest("[data-upload-activity-cancel]")) {
          if (activity.xhr && !activity.accepted) activity.xhr.abort();
          return;
        }
        if (event.target.closest("[data-upload-activity-retry]")) {
          startActivityUpload(activity, { continued: false });
          return;
        }
        if (event.target.closest("[data-upload-activity-recover]")) {
          if (activity.recoveryMode === "auth") {
            window.location.reload();
          } else if (activity.recoveryMode === "conflict") {
            resetDraft();
            openDialog(lastTrigger);
          }
          return;
        }
        if (event.target.closest("[data-upload-activity-resume]")) {
          startActivityUpload(activity, { continued: true });
        }
      });
      return activity;
    };

    const startActivityUpload = (activity, { continued = false } = {}) => {
      if (!activity.file || activity.xhr || activity.accepted) return;
      const data = new FormData();
      data.append("file", activity.file);
      data.append("duration_seconds", String(activity.duration));
      data.append("local_recording_id", activity.localId);
      data.append("archive_audio", activity.archiveAudio ? "true" : "false");
      if (activity.title) data.append("title", activity.title);
      if (activity.language) data.append("language", activity.language);

      const xhr = new XMLHttpRequest();
      activity.xhr = xhr;
      activity.accepted = false;
      activity.recoveryMode = null;
      activity.announcedProgressBucket = null;
      setActivityState(
        activity,
        "uploading",
        continued ? tr("upload.status_resumed", "Загрузка продолжена") : tr("upload.status_uploading", "Загрузка"),
      );
      setActivityProgress(activity, 0, true);

      xhr.upload.onprogress = (event) => {
        if (!event.lengthComputable) {
          setActivityProgress(activity, 0, false);
          return;
        }
        const percent = Math.max(0, Math.min(99, Math.round((event.loaded / event.total) * 100)));
        setActivityProgress(activity, percent, true);
        setActivityState(activity, "uploading", tr("upload.status_uploading", "Загрузка"));
      };
      xhr.onload = async () => {
        activity.xhr = null;
        let payload = {};
        try {
          payload = JSON.parse(xhr.responseText || "{}");
        } catch (_err) {
          payload = {};
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          activity.accepted = true;
          const meetingId = payload.meeting?.meeting_id;
          if (meetingId) {
            activity.meetingId = meetingId;
            // The server may commit before its upload response reaches this page.
            if (revokedUploadMeetingIds.has(meetingId)) {
              revokeManualUploadMeeting(meetingId);
              return;
            }
            activity.row.dataset.uploadActivityMeetingId = meetingId;
            activity.row.dataset.meetingId = meetingId;
            activity.detailHref = `${dialog.dataset.uploadDetailBase || "/meetings"}/${meetingId}`;
            if (activity.detailLink) activity.detailLink.href = activity.detailHref;
          }
          const workflowStarted = payload.workflow_started === true;
          setActivityState(
            activity,
            "accepted",
            workflowStarted
              ? tr("upload.status_processing", "Загружено · Обрабатываем")
              : tr("upload.status_queued", "Загружено · В очереди на обработку"),
            workflowStarted ? "success" : "warning"
          );
          clearUploadActivityPayload(activity);
          applyNativeDeletionOperations(nativeDeletionOperations);
          await refreshMeetingList();
          return;
        }
        const failureCode = typeof payload.code === "string" ? payload.code : "";
        const recoveryKind = authorizationRecoveryKind(
          xhr.status,
          xhr.getResponseHeader("X-GRAF-Cabinet-Recovery") || "",
          failureCode,
        );
        if (recoveryKind) {
          renderMeetingListRecovery(recoveryKind);
          return;
        }
        activity.recoveryMode = authUploadFailure(failureCode)
          ? "auth"
          : conflictUploadFailure(failureCode) ? "conflict" : null;
        setActivityState(activity, "failed", uploadFailureMessage(failureCode), "error");
      };
      xhr.onerror = () => {
        activity.xhr = null;
        setActivityState(activity, "failed", tr("upload.err_offline", "Нет связи с сервером. Проверьте интернет и повторите"), "error");
      };
      xhr.onabort = () => {
        activity.xhr = null;
        if (!activity.accepted) {
          setActivityState(activity, "canceled", tr("upload.status_canceled", "Загрузка остановлена"), "warning");
        }
      };
      xhr.open("POST", dialog.dataset.uploadEndpoint || "/api/v1/cabinet/media-uploads");
      xhr.setRequestHeader("X-CSRF-Token", csrfToken);
      xhr.send(data);
    };

    const manualUploadFormatAccepted = (file, accept) => {
      const tokens = accept.split(",").map((token) => token.trim().toLowerCase()).filter(Boolean);
      if (!tokens.length) return true;
      const name = (file.name || "").toLowerCase();
      const type = (file.type || "").toLowerCase();
      return tokens.some((token) => token.startsWith(".") ? name.endsWith(token) : token === type);
    };

    const setSelectedFile = async (file) => {
      selectedFile = file || null;
      if (localIdInput) localIdInput.value = "";
      if (durationInput) durationInput.value = "";
      if (!selectedFile) {
        resetFilePreview();
        setValidation();
        syncReady();
        return;
      }

      ensureLocalId();
      if (fileCard) fileCard.hidden = false;
      if (fileName) fileName.textContent = selectedFile.name || tr("upload.unnamed_file", "Файл без названия");
      if (fileMeta) fileMeta.textContent = formatBytes(selectedFile.size);
      if (fileDuration) fileDuration.textContent = tr("upload.checking", "Проверяем…");
      if (dropTitle) dropTitle.textContent = tr("upload.file_selected", "Файл выбран");
      if (dropHint) dropHint.hidden = true;
      dropZone?.classList.add("has-file");
      setValidation();

      const limits = manualUploadLimits();
      const rejectFile = (message) => {
        if (fileDuration) fileDuration.textContent = "";
        setValidation(message, "error");
        syncReady();
      };
      if (!selectedFile.size) {
        rejectFile(tr("upload.err_empty_detail", "Файл пустой. Выберите другой аудио- или видеофайл."));
        return;
      }
      if (!manualUploadFormatAccepted(selectedFile, fileInput?.accept || "")) {
        const extension = (selectedFile.name || "").includes(".")
          ? (selectedFile.name || "").split(".").pop().toUpperCase()
          : "";
        rejectFile(
          extension
            ? tr("upload.err_format_ext", "Формат {ext} не поддерживается. Выберите WAV, MP3, M4A, MP4 или другой аудио- или видеофайл.", { ext: extension })
            : tr("upload.err_format_generic", "Этот формат не поддерживается. Выберите WAV, MP3, M4A, MP4 или другой аудио- или видеофайл.")
        );
        return;
      }
      if (limits.bytes && selectedFile.size > limits.bytes) {
        rejectFile(
          tr("upload.err_size_exceeded", "Файл больше допустимого: {size}, максимум {limit}. Сожмите запись или разделите на части.", {
            size: formatBytes(selectedFile.size),
            limit: limits.bytesLabel,
          })
        );
        return;
      }

      const activeFile = selectedFile;
      const duration = await readMediaDuration(selectedFile);
      if (activeFile !== selectedFile) return;
      if (duration && limits.duration && duration > limits.duration) {
        rejectFile(
          tr("upload.err_duration_exceeded", "Запись длиннее допустимого: {duration}, максимум {limit}.", {
            duration: formatUploadDuration(duration),
            limit: limits.durationLabel,
          })
        );
        return;
      }
      if (duration && durationInput) {
        durationInput.value = String(duration);
        if (fileDuration) fileDuration.textContent = formatUploadDuration(duration);
        setValidation();
      } else {
        if (fileDuration) fileDuration.textContent = tr("upload.duration_unreadable_short", "Длительность не прочитана");
        setValidation(
          tr("upload.err_duration_unreadable", "Браузер не смог прочитать длительность этой записи. Попробуйте тот же звук в формате MP3, M4A или WAV."),
          "error"
        );
      }
      syncReady();
    };

    const focusDialogElement = (element) => element?.focus({ preventScroll: true });

    const openDialog = (trigger) => {
      lastTrigger = trigger;
      if (dialog.dataset.uploadAvailable !== "true" || !csrfToken) {
        setValidation(tr("upload.err_sign_in", "Войдите снова, чтобы загрузить файл."), "error");
      }
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      dialog.scrollTop = 0;
      const focusTarget = fileInput || dialog.querySelector("a,button,input");
      focusDialogElement(focusTarget);
    };

    const closeDialog = ({ restoreFocus = true } = {}) => {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      if (restoreFocus) focusDialogElement(lastTrigger);
    };

    scrubManualUploadPrivateState = ({ authorizationLost = false } = {}) => {
      const wasOpen = dialog.open || dialog.hasAttribute("open");
      if (authorizationLost) dialog.dataset.uploadAvailable = "false";
      scrubUploadActivities();
      resetDraft();
      if (wasOpen) closeDialog({ restoreFocus: false });
      if (authorizationLost) {
        document.querySelectorAll("[data-manual-upload-open]").forEach((trigger) => {
          if (trigger instanceof HTMLButtonElement) trigger.disabled = true;
          trigger.setAttribute(
            "aria-label",
            tr("upload.unavailable_aria", "Загрузить запись — недоступно. Войдите снова."),
          );
        });
      }
      lastTrigger = null;
      return wasOpen;
    };

    dialog.addEventListener("keydown", (event) => trapModalFocus(dialog, event, { cycleAll: true }));
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeDialog();
    });
    dialog.addEventListener("focusin", (event) => {
      const target = event.target === fileInput ? dropZone : event.target;
      if (target instanceof HTMLElement) target.scrollIntoView({ block: "nearest" });
    });

    document.body.addEventListener("click", (event) => {
      if (!(event.target instanceof Element)) return;
      const button = event.target.closest("[data-manual-upload-open]");
      if (!button) return;
      event.preventDefault();
      openDialog(button);
    });

    dialog.querySelectorAll("[data-manual-upload-close]").forEach((button) => {
      button.addEventListener("click", closeDialog);
    });
    form?.addEventListener("submit", (event) => event.preventDefault());

    fileInput?.addEventListener("change", async () => {
      await setSelectedFile(fileInput.files?.[0] || null);
    });

    if (dropZone) {
      const hasDraggedFiles = (event) => Array.from(event.dataTransfer?.types || []).includes("Files");
      const stopDropEvent = (event) => {
        event.preventDefault();
        event.stopPropagation();
      };
      ["dragenter", "dragover"].forEach((type) => {
        dropZone.addEventListener(type, (event) => {
          if (!hasDraggedFiles(event)) return;
          stopDropEvent(event);
          dropZone.classList.add("is-dragover");
          if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
        });
      });
      dropZone.addEventListener("dragleave", (event) => {
        const nextTarget = event.relatedTarget;
        if (!(nextTarget instanceof Node) || !dropZone.contains(nextTarget)) {
          dropZone.classList.remove("is-dragover");
        }
      });
      dropZone.addEventListener("drop", async (event) => {
        stopDropEvent(event);
        dropZone.classList.remove("is-dragover");
        const files = Array.from(event.dataTransfer?.files || []);
        if (files.length > 1) {
          selectedFile = null;
          if (fileInput) fileInput.value = "";
          if (durationInput) durationInput.value = "";
          if (localIdInput) localIdInput.value = "";
          resetFilePreview();
          setValidation(tr("upload.err_single_file_only", "Можно загрузить только один файл."), "error");
          syncReady();
          return;
        }
        await setSelectedFile(files[0] || null);
      });
    }

    submit?.addEventListener("click", () => {
      if (!selectedFile || !durationInput || !localIdInput || !csrfToken) {
        if (!selectedFile) setValidation(tr("upload.err_choose_one", "Выберите один файл."), "error");
        else if (!csrfToken) setValidation(tr("upload.err_sign_in", "Войдите снова, чтобы загрузить файл."), "error");
        syncReady();
        return;
      }
      const duration = Number.parseInt(durationInput.value || "0", 10);
      if (!Number.isFinite(duration) || duration <= 0) {
        setValidation(
          tr("upload.err_duration_unreadable", "Браузер не смог прочитать длительность этой записи. Попробуйте тот же звук в формате MP3, M4A или WAV."),
          "error"
        );
        syncReady();
        return;
      }
      ensureLocalId();
      const title = titleInput?.value?.trim();
      const languageInput = form?.querySelector("[data-manual-upload-language]")
        || dialog.querySelector("[data-manual-upload-language]");
      const language = languageInput?.value?.trim() || "";
      const activity = createUploadActivity({
        file: selectedFile,
        title,
        duration,
        localId: localIdInput.value,
        archiveAudio: archiveInput?.checked !== false,
        language,
      });
      startActivityUpload(activity);
      closeDialog();
      resetDraft();
    });

    closeOnBackdropClick(dialog, () => closeDialog());

    if (window.location.hash === "#manual-upload") {
      const trigger = document.querySelector("[data-manual-upload-open]");
      if (trigger) {
        const params = new URLSearchParams(window.location.search);
        if (params.get("archive_audio") === "false" && archiveInput) archiveInput.checked = false;
        openDialog(trigger);
      }
    }
  };

