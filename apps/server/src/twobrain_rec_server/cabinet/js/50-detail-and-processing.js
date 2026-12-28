  let sharedLinkUrl = "";
  let sharedLinkMetadata;
  let sharedLinkContext;
  const cancelSharedLinkSeek = () => {
    sharedLinkMetadata?.events.abort();
    sharedLinkMetadata = undefined;
  };

  const activateDetailTab = (name, { updateUrl = true } = {}) => {
    const tabs = Array.from(document.querySelectorAll("[data-detail-tab]"));
    const panels = Array.from(document.querySelectorAll("[data-detail-panel]"));
    tabs.forEach((tab) => {
      const selected = tab.dataset.detailTab === name;
      tab.classList.toggle("active", selected);
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.tabIndex = selected ? 0 : -1;
    });
    panels.forEach((panel) => {
      const selected = panel.dataset.detailPanel === name;
      panel.classList.toggle("active", selected);
      panel.hidden = !selected;
    });
    const controls = document.querySelector("[data-summary-format-controls]");
    if (controls) {
      controls.hidden = name !== "outcomes";
      if (controls.hidden) {
        const popover = controls.querySelector("[data-summary-format-popover]");
        if (popover) {
          if (popover.matches(":popover-open")) popover.hidePopover();
          popover.hidden = true;
        }
        controls.querySelector("[data-summary-format-button]")?.setAttribute("aria-expanded", "false");
        const info = controls.querySelector(".summary-format-info");
        if (info) info.open = false;
      }
    }
    document.querySelector(".detail-page-main")?.dispatchEvent(new Event("detail-tab-change"));
    if (updateUrl && ["outcomes", "recording"].includes(name)) {
      const hash = `#${name}`;
      cancelSharedLinkSeek();
      if (window.location.hash !== hash) {
        window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}${hash}`);
      }
      sharedLinkUrl = window.location.href;
    }
  };

  const initDetailTabs = () => {
    const tabs = Array.from(document.querySelectorAll("[data-detail-tab]"));
    const panels = Array.from(document.querySelectorAll("[data-detail-panel]"));
    if (!tabs.length || !panels.length) return;
    tabs.forEach((tab) => {
      if (tab.dataset.detailTabReady === "true") return;
      tab.dataset.detailTabReady = "true";
      tab.addEventListener("click", () => activateDetailTab(tab.dataset.detailTab || "recording"));
      tab.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const current = tabs.indexOf(tab);
        const next = event.key === "Home" ? 0
          : event.key === "End" ? tabs.length - 1
          : (current + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        activateDetailTab(tabs[next].dataset.detailTab || "recording");
        tabs[next].focus();
      });
    });
    if (window.location.hash === "#outcomes") activateDetailTab("outcomes", { updateUrl: false });
    if (/^#recording(?:\?position_ms=[0-9]{1,8})?$/.test(window.location.hash)) activateDetailTab("recording", { updateUrl: false });
  };

  const processingOwnsField = (object, field) => (
    object !== null
    && typeof object === "object"
    && Object.prototype.hasOwnProperty.call(object, field)
  );

  const processingNewAttemptAllowed = (projection) => (
    projection?.retry_class === "terminal"
    && projection?.manual_action === "new_attempt"
    && projection?.attempt_in_flight !== true
  );

  const processingClientCommandId = () => {
    const randomId = typeof window.crypto?.randomUUID === "function"
      ? window.crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
    return `processing-check-${randomId}`;
  };

  const processingArtifactVisible = (projection, name) => {
    const artifacts = projection?.artifacts;
    if (processingOwnsField(artifacts, name)) return artifacts[name]?.visible === true;
    return projection?.[`${name}_available`] === true;
  };

  const processingArtifactState = (projection, name, fallback = "processing") => {
    const artifacts = projection?.artifacts;
    if (processingOwnsField(artifacts, name)) return String(artifacts[name]?.state || fallback);
    if (name === "summary") return String(projection?.summary_status || fallback);
    return processingArtifactVisible(projection, name) ? "available" : fallback;
  };

  const processingTimestamp = (value) => {
    if (typeof value !== "string" && !(value instanceof Date)) return null;
    const timestamp = new Date(value).getTime();
    return Number.isFinite(timestamp) ? timestamp : null;
  };

  const processingServerSecondsRemaining = (projection, now = Date.now(), clientServerOffset = 0) => {
    const deadline = processingTimestamp(projection?.next_attempt_at);
    const serverTime = processingTimestamp(projection?.server_time);
    if (deadline === null || serverTime === null) return null;
    const offset = Number.isFinite(clientServerOffset) ? clientServerOffset : 0;
    return Math.max(0, Math.ceil((deadline - (now + offset)) / 1000));
  };

  const processingCountdownDuration = (seconds) => {
    const bounded = Math.max(0, Math.floor(seconds));
    const hours = Math.floor(bounded / 3600);
    const minutes = Math.floor((bounded % 3600) / 60);
    const rest = bounded % 60;
    return hours > 0
      ? `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`
      : `${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
  };

  const processingCountdownCopy = (seconds, source, nextAttemptAt = null, replacement = false) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (replacement && Number.isFinite(seconds) && processingTimestamp(nextAttemptAt) !== null) {
      const time = window.GRAFTime.format(nextAttemptAt, { showZone: true });
      return tr("processing.countdown_replacement", "GRAF повторит попытку автоматически в {time} (через {duration}).", { time, duration: processingCountdownDuration(seconds) });
    }
    const prefix = source === "server_fallback"
      ? tr("processing.countdown_approx", "Примерно через")
      : tr("processing.countdown_next", "Следующая проверка через");
    if (!Number.isFinite(seconds) || seconds <= 0) return tr("processing.countdown_now", "Следующая проверка доступна сейчас.");
    if (seconds >= 3600) {
      const hours = Math.floor(seconds / 3600);
      const minutes = Math.floor((seconds % 3600) / 60);
      return minutes
        ? tr("processing.countdown_hm", "{prefix} {hours} ч {minutes} мин.", { prefix, hours, minutes })
        : tr("processing.countdown_h", "{prefix} {hours} ч.", { prefix, hours });
    }
    if (seconds >= 60) return tr("processing.countdown_m", "{prefix} {minutes} мин.", { prefix, minutes: Math.floor(seconds / 60) });
    return tr("processing.countdown_s", "{prefix} {seconds} сек.", { prefix, seconds });
  };

  const processingSummaryState = (projection) => {
    const artifacts = projection?.artifacts;
    if (processingOwnsField(artifacts, "summary")) {
      return String(artifacts.summary?.state || projection?.summary_status || "");
    }
    return String(projection?.summary_status || "");
  };

  const processingSummaryPending = (state) => [
    "queued",
    "pending",
    "processing",
    "running",
    "generating",
    "submitted",
    "blocked_dependency",
  ].includes(String(state || "").toLowerCase());

  const processingTranscriptReady = (projection) => (
    processingArtifactVisible(projection, "transcript")
    && processingArtifactVisible(projection, "diarization")
  );

  const processingProjectionTerminal = (projection) => {
    const retryClass = String(projection?.retry_class || "none");
    const state = String(projection?.state || "").toLowerCase();
    return retryClass === "terminal"
      || ["failed_terminal", "canceled"].includes(state)
      || (state === "blocked" && retryClass !== "unknown_outcome");
  };
  const processingTerminalFailure = processingProjectionTerminal;

  const processingProjectionMatchesDetail = (detail, projection) => {
    const meetingId = String(detail.dataset.meetingId || "");
    const responseMeetingId = String(projection?.meeting_id || "");
    if (meetingId && responseMeetingId && meetingId !== responseMeetingId) return false;
    const mediaRevisionId = String(detail.dataset.mediaRevisionId || "");
    const responseRevisionId = String(projection?.media_revision_id || "");
    return !mediaRevisionId || !responseRevisionId || mediaRevisionId === responseRevisionId;
  };

  const processingProjectionIsStale = (detail, projection) => {
    const current = processingTimestamp(detail.dataset.processingProjectionUpdatedAt);
    const incoming = processingTimestamp(projection?.updated_at);
    return current !== null && incoming !== null && incoming < current;
  };

  const updateProcessingExportVisibility = (transcriptVisible) => {
    document.querySelectorAll("[data-content-export-form]").forEach((form) => {
      const scope = form.querySelector("[data-export-scope]");
      if (!scope) return;
      ["transcript", "combined"].forEach((scopeName) => {
        const option = scope.querySelector(`option[value="${scopeName}"]`);
        if (!option) return;
        if (!option.dataset.processingServerDisabled) {
          option.dataset.processingServerDisabled = option.disabled ? "true" : "false";
        }
        option.disabled = option.dataset.processingServerDisabled === "true" || !transcriptVisible;
      });
      if (scope.selectedOptions?.[0]?.disabled) {
        const available = Array.from(scope.options).find((option) => !option.disabled);
        if (available) {
          scope.value = available.value;
          scope.dispatchEvent(new Event("change"));
        }
      }
      form.dataset.processingTranscriptVisible = transcriptVisible ? "true" : "false";
      form.dispatchEvent(new Event("export-availability-change"));
    });
  };

  const stopProcessingRecoveryCountdown = () => {
    if (processingRecoveryCountdownTimer !== null) {
      globalThis.clearInterval(processingRecoveryCountdownTimer);
      processingRecoveryCountdownTimer = null;
    }
  };

  const resetProcessingRecoveryCountdown = (detail) => {
    stopProcessingRecoveryCountdown();
    const countdown = detail.querySelector("[data-processing-countdown]");
    if (!countdown) return;
    countdown.hidden = true;
    countdown.textContent = "";
    delete countdown.dataset.seconds;
  };

  const processingServerClockOffset = (detail) => {
    const offset = Number(detail.dataset.processingServerClockOffsetMs);
    return Number.isFinite(offset) ? offset : 0;
  };

  const stopProcessingRecoveryPolling = () => {
    if (processingRecoveryPollTimer !== null) {
      globalThis.clearTimeout(processingRecoveryPollTimer);
      processingRecoveryPollTimer = null;
    }
  };

  const scheduleProcessingStatusRetry = (
    generation = processingRecoveryGeneration,
    delay = 15000,
  ) => {
    stopProcessingRecoveryPolling();
    processingRecoveryPollTimer = window.setTimeout(() => {
      processingRecoveryPollTimer = null;
      if (
        !document.hidden
        && generation === processingRecoveryGeneration
        && processingRecoveryActionRequest === null
      ) {
        void refreshProcessingStatus({ force: true, generation });
      }
    }, delay);
  };

  const announceProcessingChange = (detail, message, signature = message) => {
    const live = detail.querySelector("[data-processing-live]");
    if (!live || !message || detail.dataset.processingAnnouncement === signature) return;
    detail.dataset.processingAnnouncement = signature;
    live.textContent = "";
    window.requestAnimationFrame(() => {
      if (live.isConnected && detail.dataset.processingAnnouncement === signature) {
        live.textContent = message;
      }
    });
  };

  const updateProcessingStage = (detail, name, state, label) => {
    const item = detail.querySelector(`[data-processing-stage-item="${name}"]`);
    if (!item) return;
    item.dataset.stageState = state;
    item.classList.toggle("is-ready", state === "ready");
    item.classList.toggle("is-active", state === "active");
    item.classList.toggle("is-unavailable", state === "unavailable");
    const status = item.querySelector("[data-processing-stage-status]");
    if (status) status.textContent = label;
  };

  const updateProcessingStepper = (recovery, { transcriptReady, summaryState, copyState }) => {
    if (!recovery) return;
    const setStep = (name, stepState) => {
      const step = recovery.querySelector(`[data-processing-step="${name}"]`);
      if (!step) return;
      step.classList.toggle("is-ready", stepState === "ready");
      step.classList.toggle("is-active", stepState === "active");
      step.classList.toggle("is-paused", stepState === "paused");
      step.classList.toggle("is-pending", stepState === "pending");
      step.classList.toggle("is-unavailable", stepState === "unavailable");
    };
    setStep("upload", "ready");
    const transcriptState = transcriptReady
      ? "ready"
      : copyState === "terminal"
      ? "unavailable"
      : copyState === "retryable" || copyState === "unknown"
      ? "paused"
      : "active";
    setStep("transcript", transcriptState);
    const summaryStepState = ["available", "partial"].includes(summaryState)
      ? "ready"
      : ["failed", "unavailable"].includes(summaryState)
      ? "unavailable"
      : transcriptReady && processingSummaryPending(summaryState)
      ? "active"
      : "pending";
    setStep("summary", summaryStepState);
    const skeleton = recovery.querySelector("[data-processing-skeleton]");
    if (skeleton) {
      skeleton.hidden = !(copyState === "active" && !transcriptReady);
    }
  };

  const processingSummaryCopy = (state, hasStoredOutput = false, transcriptReady = false) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const pendingCopy = tr("processing.summary_pending", "Итоги готовятся отдельно. Расшифровка может быть доступна раньше.");
    return {
      available: [tr("processing.summary_available", "Итоги готовы."), "success"],
      partial: [
        transcriptReady
          ? tr("processing.summary_partial_with_transcript", "Итоги доступны частично. Расшифровка остается доступной.")
          : tr("processing.summary_partial", "Итоги доступны частично."),
        "warning",
      ],
      queued: [pendingCopy, "pending"],
      pending: [pendingCopy, "pending"],
      processing: [pendingCopy, "pending"],
      running: [pendingCopy, "pending"],
      generating: [pendingCopy, "pending"],
      blocked_dependency: [tr("processing.summary_delayed", "Подготовка итогов задерживается. Продолжим автоматически."), "pending"],
      submitted: [pendingCopy, "pending"],
      failed: [
        transcriptReady
          ? tr("processing.summary_failed_with_transcript", "Не удалось подготовить итоги. Расшифровка сохранена.")
          : tr("processing.summary_failed", "Не удалось подготовить итоги."),
        "failed",
      ],
      unavailable: [
        transcriptReady
          ? tr("processing.summary_unavailable_with_transcript", "Итоги пока недоступны. Расшифровка сохранена.")
          : tr("processing.summary_unavailable", "Итоги пока недоступны."),
        "warning",
      ],
      not_requested: [
        hasStoredOutput
          ? tr("processing.summary_not_requested_stored", "Сохраненные итоги доступны. Новые итоги еще не запрошены.")
          : transcriptReady
          ? tr("processing.summary_not_requested_with_transcript", "Итоги еще не запрошены. Расшифровка остается доступной.")
          : tr("processing.summary_not_requested", "Итоги еще не запрошены."),
        "warning",
      ],
    }[String(state || "").toLowerCase()] || null;
  };

  const processingTerminalReasonCopy = (() => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    return {
      invalid_audio_payload: tr("processing.reason.invalid_audio_payload", "Файл записи не является декодируемым аудио или поврежден."),
      mediascribe_validation_failed: tr("processing.reason.mediascribe_validation_failed", "Сервис транскрипции отклонил файл: проверьте формат и повторите обработку."),
      mediascribe_payload_too_large: tr("processing.reason.mediascribe_payload_too_large", "Файл записи превышает допустимый размер."),
      mediascribe_auth_failed: tr("processing.reason.mediascribe_auth_failed", "Сервис транскрипции отклонил доступ; повторить можно после проверки настройки сервера."),
      mediascribe_malformed_response: tr("processing.reason.mediascribe_malformed_response", "Сервис транскрипции вернул некорректный ответ. Повторите обработку; если ошибка повторится, напишите в поддержку."),
    };
  })();

  const processingRecoveryCopy = (projection, transcriptReady, replacementPublished = false) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const retryClass = String(projection?.retry_class || "none");
    const reason = String(projection?.reason_code || "").toLowerCase();
    const reasonCopy = processingTerminalReasonCopy[reason] || "";
    const projectionState = String(projection?.state || "").toLowerCase();
    const inFlight = projection?.attempt_in_flight === true;
    const replacementAttemptOrdinal = Number(projection?.attempt_ordinal ?? 0);
    const replacement = Number.isSafeInteger(replacementAttemptOrdinal)
      && replacementAttemptOrdinal > 1
      && (projection?.content_available === true || transcriptReady);
    if (replacement && processingTerminalFailure(projection)) {
      return {
        state: "terminal",
        title: tr("processing.replacement_failed_title", "Не удалось подготовить новую версию"),
        copy: tr("processing.replacement_failed_copy", "Текущая версия не изменилась."),
        canCheck: false,
        canStartNewAttempt: false,
        canReprocess: true,
        reprocessLabel: tr("processing.try_again", "Попробовать снова"),
        showRefresh: false,
        showCountdown: false,
      };
    }
    if (replacement && (!replacementPublished || inFlight || projectionState !== "processed")) {
      return {
        state: "active",
        title: tr("processing.replacement_active_title", "Готовим новую версию"),
        copy: "",
        canCheck: false,
        showRefresh: false,
        showCountdown: false,
      };
    }
    if (projection?.manual_action === "retry_preparation") {
      return {
        state: "retryable",
        title: tr("processing.prep_paused_title", "Подготовка записи временно приостановлена"),
        copy: tr("processing.prep_paused_copy", "GRAF повторит подготовку автоматически. Можно запустить попытку раньше — параллельная обработка не создастся."),
        canCheck: !inFlight,
        checkLabel: tr("processing.retry_prep", "Повторить подготовку"),
        busyLabel: tr("processing.starting_prep", "Запускаем подготовку…"),
        showRefresh: false,
        showCountdown: true,
      };
    }
    if (projection?.manual_action === "upload_another") {
      const storageFull = reason === "storage_capacity_exceeded";
      return {
        state: "terminal",
        title: storageFull
          ? tr("processing.storage_full_title", "Недостаточно места для аудио")
          : tr("processing.prep_failed_title", "Не удалось подготовить запись"),
        copy: storageFull
          ? tr("processing.storage_full_copy", "Загрузите запись без сохранения аудио — расшифровка и итоги останутся доступны. Освободить или увеличить хранилище можно позже.")
          : reasonCopy
          ? `${reasonCopy} ${tr("processing.upload_another_hint", "Загрузите другую копию или файл в другом формате.")}`
          : tr("processing.upload_another_copy", "Этот файл не удалось обработать. Загрузите другую копию или файл в другом формате."),
        canCheck: false,
        canStartNewAttempt: false,
        canUploadAnother: true,
        uploadWithoutArchive: storageFull,
        showRefresh: false,
      };
    }
    if (projection?.manual_action === "contact_support") {
      const accessFailure = [
        "blocked_config",
        "blocked_unauthorized",
        "mediascribe_auth_failed",
      ].includes(reason);
      return {
        state: "terminal",
        title: accessFailure
          ? tr("processing.asr_unavailable_title", "Сервис расшифровки временно недоступен")
          : tr("processing.need_help_title", "Нужна помощь с обработкой"),
        copy: reasonCopy || (accessFailure
          ? tr("processing.asr_unavailable_copy", "GRAF не может продолжить из-за настройки доступа к сервису расшифровки. Запись сохранена; вернитесь позже или к списку встреч.")
          : tr("processing.need_help_copy", "Автоматическое продолжение недоступно. Запись сохранена; обновите статус позже или вернитесь к списку встреч.")),
        canCheck: false,
        canStartNewAttempt: false,
        showRefresh: true,
      };
    }
    if (
      reason === "blocked_free_processing_exhausted"
      && projection?.manual_action === "new_attempt"
    ) {
      return {
        state: "terminal",
        title: tr("processing.quota_exhausted_title", "Лимит расшифровки исчерпан"),
        copy: tr("processing.quota_exhausted_copy", "Для этой записи не хватило доступного времени расшифровки. После обновления лимита запустите обработку заново."),
        canCheck: false,
        canStartNewAttempt: processingNewAttemptAllowed(projection),
        showRefresh: false,
      };
    }
    if (projectionState === "canceled") {
      return {
        state: "terminal",
        title: tr("processing.canceled_title", "Обработка отменена"),
        copy: tr("processing.canceled_copy", "Обработка этой записи остановлена. Вернитесь к списку встреч, чтобы продолжить работу."),
        canCheck: false,
        canStartNewAttempt: false,
        showRefresh: false,
      };
    }
    if (projectionState === "blocked" || (projectionState === "failed_terminal" && retryClass !== "terminal")) {
      return {
        state: "terminal",
        title: tr("processing.stopped_title", "Обработка остановлена"),
        copy: reasonCopy || tr("processing.stopped_copy", "Автоматическое продолжение недоступно. Обновите страницу или вернитесь к списку встреч."),
        canCheck: false,
        canStartNewAttempt: false,
        showRefresh: true,
      };
    }
    if (retryClass === "unknown_outcome") {
      return {
        state: "unknown",
        title: tr("processing.unknown_title", "Проверяем исходную попытку"),
        copy: tr("processing.unknown_copy", "Не удалось подтвердить отправку, поэтому GRAF проверяет исходную попытку и не создает дубликат."),
        canCheck: projection?.manual_action === "check_now" && !inFlight,
        showRefresh: projection?.manual_action !== "check_now",
        showCountdown: projection?.next_attempt_at != null,
      };
    }
    if (retryClass === "terminal") {
      if (reason === "no_recognizable_speech") {
        return {
          state: "terminal",
          title: tr("processing.no_speech_title", "Речь не распознана"),
          copy: tr("processing.no_speech_retry_copy", "В записи не найдено распознаваемой речи. Доступные результаты сохранены; при необходимости можно начать обработку заново."),
          canCheck: false,
          canStartNewAttempt: processingNewAttemptAllowed(projection),
          showRefresh: true,
        };
      }
      const canStartNewAttempt = processingNewAttemptAllowed(projection);
      return {
        state: "terminal",
        title: tr("processing.no_result_title", "Обработка завершилась без результата"),
        copy: reasonCopy
          ? `${reasonCopy}${canStartNewAttempt ? ` ${tr("processing.start_over_button_hint", "Если нужно, начните обработку заново кнопкой ниже.")}` : ""}`
          : canStartNewAttempt
          ? tr("processing.no_result_retry_copy", "Доступные результаты сохранены. Если нужно, начните обработку заново кнопкой ниже.")
          : tr("processing.no_result_auto_unavailable", "Автоматический перезапуск недоступен. Обновите страницу позже или вернитесь к списку встреч."),
        canCheck: false,
        canStartNewAttempt,
        showRefresh: true,
      };
    }
    if (retryClass === "retryable") {
      if (inFlight) {
        return {
          state: "active",
          title: tr("processing.in_progress_title", "Обработка продолжается"),
          copy: tr("processing.in_progress_checking_copy", "GRAF уже проверяет запись. Дождитесь результата или обновите страницу позже."),
          canCheck: false,
          canStartNewAttempt: false,
          showRefresh: false,
          showCountdown: false,
        };
      }
      if (["processing_retry_deadline_exceeded", "mediascribe_poll_limit_exceeded"].includes(reason)) {
        return {
          state: "retryable",
          title: tr("processing.unconfirmed_title", "Результат еще не подтвержден"),
          copy: reasonCopy || tr("processing.unconfirmed_copy", "Сервис расшифровки не сообщил об ошибке. Автоматическое ожидание остановлено; проверьте обработку вручную."),
          canCheck: projection?.manual_action === "check_now" && !inFlight,
          canStartNewAttempt: false,
          showRefresh: true,
          showCountdown: false,
        };
      }
      const canCheck = projection?.manual_action === "check_now" && !inFlight;
      if (!canCheck) {
        return {
          state: "terminal",
          title: tr("processing.needs_attention_title", "Обработка требует внимания"),
          copy: tr("processing.needs_attention_copy", "GRAF не может безопасно повторить эту операцию автоматически. Обновите страницу позже или вернитесь к списку встреч."),
          canCheck: false,
          canStartNewAttempt: false,
          showRefresh: true,
          showCountdown: false,
        };
      }
      return {
        state: "retryable",
        title: tr("processing.paused_title", "Обработка временно приостановлена"),
        copy: tr("processing.paused_copy", "Запись сохранена. GRAF попробует проверить ее автоматически."),
        canCheck,
        canStartNewAttempt: false,
        showRefresh: projection?.manual_action !== "check_now",
        showCountdown: true,
      };
    }
    if (inFlight) {
      return {
        state: "active",
        title: tr("processing.in_progress_title", "Обработка продолжается"),
        copy: tr("processing.in_progress_speakers_copy", "GRAF проверяет запись. Спикеры и итог могут появиться по отдельности."),
        canCheck: false,
        showRefresh: false,
      };
    }
    if (transcriptReady) return null;
    if (reason === "no_recognizable_speech") {
      return {
        state: "terminal",
        title: tr("processing.no_speech_title", "Речь не распознана"),
        copy: tr("processing.no_speech_copy", "В записи не найдено распознаваемой речи. Доступные результаты сохранены."),
        canCheck: false,
        canStartNewAttempt: processingNewAttemptAllowed(projection),
        showRefresh: true,
      };
    }
    return {
      state: "active",
      title: tr("processing.active_title", "Обработка записи"),
      copy: tr("processing.active_speakers_copy", "Мы еще определяем, кто говорит. Расшифровка появится, когда это закончится."),
      canCheck: false,
      canStartNewAttempt: false,
      showRefresh: false,
    };
  };

  const renderProcessingCountdown = (detail, projection) => {
    stopProcessingRecoveryCountdown();
    const countdown = detail.querySelector("[data-processing-countdown]");
    if (!countdown || !["retryable", "unknown_outcome"].includes(projection?.retry_class)) {
      if (countdown) {
        countdown.hidden = true;
        countdown.textContent = "";
        delete countdown.dataset.seconds;
      }
      return null;
    }
    const update = () => {
      const seconds = processingServerSecondsRemaining(
        projection,
        Date.now(),
        processingServerClockOffset(detail),
      );
      if (seconds === null) {
        countdown.hidden = true;
        countdown.textContent = "";
        delete countdown.dataset.seconds;
        return null;
      }
      countdown.hidden = false;
      countdown.textContent = processingCountdownCopy(
        seconds,
        projection?.next_attempt_source,
        projection?.next_attempt_at,
        Number(projection?.attempt_ordinal ?? detail.dataset.processingAttemptOrdinal ?? 0) > 1
          && (
            projection?.content_available === true
            || detail.dataset.processingTranscriptContentReady === "true"
            || detail.dataset.processingTranscriptVisible === "true"
          ),
      );
      countdown.dataset.seconds = String(seconds);
      return seconds;
    };
    const seconds = update();
    if (seconds !== null && seconds > 0) {
      processingRecoveryCountdownTimer = window.setInterval(update, 1000);
    }
    return seconds;
  };

  const scheduleProcessingRecoveryPolling = (detail, projection) => {
    stopProcessingRecoveryPolling();
    if (processingRecoveryActionRequest !== null || processingTerminalFailure(projection)) return;
    const transcriptReady = typeof processingTranscriptReady === "function"
      ? processingTranscriptReady(projection)
      : false;
    const summaryState = processingSummaryState(projection);
    const terminalProjection = processingTerminalFailure(projection);
    const attemptOrdinal = Number(projection?.attempt_ordinal ?? 0);
    const replacementContentPending = Number.isSafeInteger(attemptOrdinal)
      && attemptOrdinal > 1
      && String(projection?.state || "").toLowerCase() === "processed"
      && detail.dataset.processingPublishedAttempt !== String(attemptOrdinal);
    const shouldPoll = !terminalProjection && (
      (typeof processingTranscriptReady === "function" && !transcriptReady)
      || processingSummaryPending(summaryState)
      || projection?.retry_class === "retryable" && projection?.next_attempt_at != null
      || projection?.retry_class === "unknown_outcome"
      || projection?.attempt_in_flight === true
      || replacementContentPending
    );
    if (!shouldPoll || !detail.dataset.processingStatusUrl) return;
    const remaining = processingServerSecondsRemaining(
      projection,
      Date.now(),
      processingServerClockOffset(detail),
    );
    const delay = document.hidden || remaining === null
      ? 15000
      : projection?.attempt_in_flight === true || processingSummaryPending(summaryState)
      ? 15000
      : remaining > 0
      ? Math.max(1000, remaining * 1000)
      : 1000;
    processingRecoveryPollTimer = window.setTimeout(() => {
      void refreshProcessingStatus();
    }, delay);
  };

  const refreshPlaybackContent = (current, next) => {
    if (!current.querySelector("[data-playback-player]") || !next.querySelector("[data-playback-player]")
      || !current.dataset.meetingId || !current.dataset.mediaRevisionId
      || ["meetingId", "workspaceId", "mediaRevisionId", "sourceMode"].some(key => current.dataset[key] !== next.dataset[key])) return false;
    // Keep the live audio, comments and draft attached; only transcript-owned controls change.
    for (const selector of [".playback-speaker-overview", "[data-playback-avatars]", "[data-playback-listen-menu]"]) {
      const target = current.querySelector(selector), replacement = next.querySelector(selector);
      if (target && replacement) target.replaceChildren(...replacement.childNodes);
    }
    const timeline = current.querySelector("[data-speaker-timeline]"), nextTimeline = next.querySelector("[data-speaker-timeline]");
    if (timeline && nextTimeline) {
      const intervalDialog = current.querySelector("[data-timeline-interval-dialog]");
      const active = document.activeElement;
      const focusedOpener = active?.matches("[data-timeline-intervals]") && timeline.contains(active);
      const restoreFocus = focusedOpener || intervalDialog?.contains(active);
      const speakerKey = focusedOpener ? active.closest("[data-speaker-lane]").dataset.speakerKey : intervalDialog?.dataset.speakerKey;
      if (intervalDialog?.open) intervalDialog.close();
      const wrapper = nextTimeline.closest("[data-speaker-timeline-shell]");
      if (wrapper && !timeline.closest("[data-speaker-timeline-shell]")) timeline.replaceWith(wrapper);
      else {
        timeline.replaceChildren(...nextTimeline.childNodes);
        Object.assign(timeline.dataset, nextTimeline.dataset);
      }
      if (restoreFocus) {
        const lane = Array.from(current.querySelectorAll("[data-speaker-lane]")).find(node => node.dataset.speakerKey === speakerKey);
        (lane?.querySelector("[data-timeline-intervals]") || current.querySelector("[data-playback-toggle]"))?.focus();
      }
    }
    const manager = current.querySelector("[data-speaker-manager]"), nextManager = next.querySelector("[data-speaker-manager]");
    if (nextManager) {
      if (!manager) current.querySelector(".playback-tools")?.append(nextManager);
      else if (current.dataset.processingResultId !== next.dataset.processingResultId) manager.replaceWith(nextManager);
    } else manager?.remove();
    for (const selector of ["[data-playback-timeline-toggle]", "[data-playback-next]"]) {
      const target = current.querySelector(selector), replacement = next.querySelector(selector);
      if (target && replacement) target.disabled = replacement.disabled;
    }
    for (const selector of [".speaker-timeline-resize-row", "[data-playback-carousel]", "[data-playback-comment]"]) {
      const target = current.querySelector(selector), replacement = next.querySelector(selector);
      if (target && replacement) target.hidden = replacement.hidden;
    }
    const listen = current.querySelector("[data-playback-listen-toggle]")?.parentElement;
    const nextListen = next.querySelector("[data-playback-listen-toggle]")?.parentElement;
    if (listen && nextListen) listen.hidden = nextListen.hidden;
    for (const key of ["processingResultId", "commentsAvailable", "commentsCanComment", "playbackReason"]) current.dataset[key] = next.dataset[key] || "";
    speakerTimelineResizeHandlers.get(current.querySelector("[data-speaker-timeline-shell]"))?.();
    current.dataset.playbackContextChanged = "true";
    return true;
  };

  const refreshProcessingDetailContentOnce = async (
    detail,
    projection,
    { resetRetryBudget = false, forceSummary = false, summaryTemplate = null } = {},
  ) => {
    if (detail.dataset.requestedSummaryTemplate && !forceSummary) return false;
    if (forceSummary && summaryTemplate) detail.dataset.requestedSummaryTemplate = summaryTemplate;
    if (resetRetryBudget) delete detail.dataset.processingContentRefreshRetryCount;
    const transcriptReady = processingTranscriptReady(projection);
    const summaryReady = ["available", "partial"].includes(processingSummaryState(projection).toLowerCase());
    const summaryDisplayState = summaryReady ? "available"
      : processingSummaryPending(processingSummaryState(projection)) ? "processing"
      : ["failed", "unavailable"].includes(processingSummaryState(projection)) ? "unavailable" : "deferred";
    const refreshSummaryState = transcriptReady && detail.dataset.summaryRenderedState
      && detail.dataset.summaryRenderedState !== summaryDisplayState;
    const attemptOrdinal = Number(projection?.attempt_ordinal ?? 0);
    const refreshReplacement = Number.isSafeInteger(attemptOrdinal)
      && attemptOrdinal > 1
      && String(projection?.state || "").toLowerCase() === "processed"
      && detail.dataset.processingPublishedAttempt !== String(attemptOrdinal);
    const refreshTranscript = transcriptReady
      && detail.dataset.processingTranscriptContentReady !== "true";
    const refreshSummary = forceSummary || (summaryReady
      && detail.dataset.processingSummaryContentReady !== "true");
    if (!refreshTranscript && !refreshSummary && !refreshReplacement && !refreshSummaryState) return false;
    let pollUrl = detail.dataset.playbackPollUrl;
    if (!pollUrl) return false;
    if (summaryTemplate) {
      const url = new URL(pollUrl, window.location.href);
      url.searchParams.set("summary_format", summaryTemplate);
      pollUrl = url.href;
    }
    const titleVersion = detail.querySelector("[name='expected_version']")?.value;
    const refreshGeneration = processingRecoveryGeneration;
    const refreshScheduleGeneration = detail.dataset.processingScheduleGeneration || "0";
    const refreshClaim = [
      refreshGeneration,
      refreshScheduleGeneration,
      projection?.updated_at || "",
      transcriptReady,
      summaryReady,
      refreshReplacement,
      summaryDisplayState,
      summaryTemplate,
    ].join("|");
    if (detail.dataset.processingContentRefreshClaim === refreshClaim) return false;
    detail.dataset.processingContentRefreshClaim = refreshClaim;
    const refreshIsCurrent = () => (
      detail.isConnected
      && refreshGeneration === processingRecoveryGeneration
      && (detail.dataset.processingScheduleGeneration || "0") === refreshScheduleGeneration
      && detail.dataset.processingContentRefreshClaim === refreshClaim
      && processingProjectionMatchesDetail(detail, projection)
      && (!summaryTemplate || detail.dataset.requestedSummaryTemplate === summaryTemplate)
    );
    const releaseRefreshClaim = () => {
      if (detail.dataset.processingContentRefreshClaim === refreshClaim) {
        delete detail.dataset.processingContentRefreshClaim;
      }
    };
    const discardStaleRefresh = () => {
      if (refreshIsCurrent()) return false;
      releaseRefreshClaim();
      return true;
    };
    const retryFragmentRefresh = () => {
      releaseRefreshClaim();
      const retryCount = Number(detail.dataset.processingContentRefreshRetryCount || "0") + 1;
      if (retryCount > 3) {
        delete detail.dataset.processingContentRefreshRetryCount;
        stopProcessingRecoveryPolling();
        processingRecoveryPollTimer = window.setTimeout(() => {
          processingRecoveryPollTimer = null;
          if (detail.isConnected && refreshGeneration === processingRecoveryGeneration
            && (!summaryTemplate || detail.dataset.requestedSummaryTemplate === summaryTemplate)) {
            if (forceSummary) void refreshProcessingDetailContentOnce(detail, projection, { forceSummary, summaryTemplate });
            else void refreshProcessingStatus({ force: true, generation: refreshGeneration });
          }
        }, 15000);
        return;
      }
      detail.dataset.processingContentRefreshRetryCount = String(retryCount);
      if (processingRecoveryPollTimer !== null) stopProcessingRecoveryPolling();
      window.setTimeout(() => {
        if (detail.isConnected && (!summaryTemplate || detail.dataset.requestedSummaryTemplate === summaryTemplate)) {
          void refreshProcessingDetailContentOnce(detail, projection, { forceSummary, summaryTemplate });
        }
      }, Math.min(2000 * retryCount, 8000));
    };
    try {
      const response = await fetch(pollUrl, {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          "HX-Request": "true",
          ...(detail.dataset.cabinetEmbedded === "true" ? { "X-GRAF-Client": "desktop" } : {}),
        },
      });
      if (discardStaleRefresh() || await recoverMeetingDetailFromResponse(response)) return false;
      if (!response.ok) {
        retryFragmentRefresh();
        return false;
      }
      const responseText = await response.text();
      if (discardStaleRefresh()) return false;
      const fragment = new DOMParser().parseFromString(responseText, "text/html");
      const nextDetail = fragment.querySelector("[data-playback-poll-url]");
      const currentPlayback = detail.nextElementSibling?.matches?.(".detail-playback")
        ? detail.nextElementSibling
        : null;
      const nextPlayback = fragment.querySelector(".detail-playback");
      const sharedVersionChanged = detail === sharedLinkContext?.detail
        && nextDetail?.dataset.shareMediaVersion !== detail.dataset.shareMediaVersion;
      if (!nextDetail || ((refreshReplacement || sharedVersionChanged) && (!currentPlayback || !nextPlayback))) {
        retryFragmentRefresh();
        return false;
      }
      if (forceSummary && (nextDetail.dataset.summaryRenderedState !== "available"
        || (summaryTemplate && nextDetail.querySelector("[data-summary-format-controls]")?.dataset.currentTemplateKey !== summaryTemplate))) {
        retryFragmentRefresh();
        return false;
      }
      nextDetail.dataset.processingTranscriptContentReady =
        refreshTranscript ? "true" : detail.dataset.processingTranscriptContentReady || "false";
      nextDetail.dataset.processingSummaryContentReady =
        refreshSummary ? "true" : detail.dataset.processingSummaryContentReady || "false";
      if (refreshReplacement) {
        nextDetail.dataset.processingPublishedAttempt = String(attemptOrdinal);
      }
      if (discardStaleRefresh()) return false;
      if (titleVersion !== detail.querySelector("[name='expected_version']")?.value) {
        retryFragmentRefresh();
        return false;
      }
      const refreshTouchesPlayback = Boolean(
        currentPlayback && nextPlayback && (refreshReplacement || refreshTranscript || sharedVersionChanged)
      );
      const playbackContentWillReplace = Boolean(
        refreshTouchesPlayback && (
          refreshReplacement
          || (typeof currentPlayback.querySelector === "function" && !currentPlayback.querySelector("[data-playback-player]"))
          || (typeof nextPlayback.querySelector === "function" && !nextPlayback.querySelector("[data-playback-player]"))
          || !currentPlayback.dataset?.meetingId
          || !currentPlayback.dataset?.mediaRevisionId
          || ["meetingId", "workspaceId", "mediaRevisionId", "sourceMode"].some(
            (key) => currentPlayback.dataset?.[key] !== nextPlayback.dataset?.[key]
          )
        )
      );
      const activeCommentDraft = playbackContentWillReplace
        && typeof currentPlayback.querySelector === "function"
        && Boolean(currentPlayback.querySelector(".playback-comment-editor, .playback-comments textarea"));
      const blockingDialogSelector = playbackContentWillReplace
        ? "dialog[open]"
        : "dialog[open]:not([data-timeline-interval-dialog])";
      const busyDialogOrForm = Boolean(
        (typeof detail.querySelector === "function"
          && detail.querySelector("dialog[open], [data-speaker-inline-form], [data-speaker-name-form]:not([hidden])"))
        || (refreshTouchesPlayback
          && typeof currentPlayback.querySelector === "function"
          && currentPlayback.querySelector("[data-speaker-inline-form], [data-speaker-name-form]:not([hidden])"))
        || activeCommentDraft
        || (typeof document !== "undefined"
          && typeof document.querySelector === "function"
          && document.querySelector(blockingDialogSelector))
      );
      if (busyDialogOrForm) {
        updateSharedLinkPosition(detail);
        retryFragmentRefresh();
        return false;
      }
      if (titleEditorActive() && !meetingTitleEditor.refreshDetail(nextDetail)) {
        updateSharedLinkPosition(detail);
        retryFragmentRefresh();
        return false;
      }
      releaseRefreshClaim();
      stopProcessingRecoveryCountdown();
      stopProcessingRecoveryPolling();
      const selectedTab = detail.querySelector('[data-detail-tab][aria-selected="true"]')?.dataset.detailTab;
      const focusedID = detail.contains?.(document.activeElement) ? document.activeElement?.id : null;
      if (refreshReplacement) {
        currentPlayback?.querySelector("audio")?.pause();
        if (currentPlayback && nextPlayback) currentPlayback.replaceWith(nextPlayback);
      } else if ((refreshTranscript || sharedVersionChanged) && currentPlayback && nextPlayback
          && !refreshPlaybackContent(currentPlayback, nextPlayback)) {
        currentPlayback.querySelector("audio")?.pause();
        currentPlayback.replaceWith(nextPlayback);
      }
      if (!titleEditorActive()) detail.replaceWith(nextDetail);
      updateSharedLinkPosition(detail, nextDetail);
      window.setTimeout(() => {
        initCabinet();
        if (selectedTab && typeof activateDetailTab === "function") activateDetailTab(selectedTab, { updateUrl: false });
        if (focusedID) document.getElementById(focusedID)?.focus({ preventScroll: true });
      }, 0);
      return true;
    } catch {
      retryFragmentRefresh();
      return false;
    }
  };

  const renderProcessingProjection = (detail, projection) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (!processingProjectionMatchesDetail(detail, projection) || processingProjectionIsStale(detail, projection)) return false;
    const updatedAt = processingTimestamp(projection?.updated_at);
    if (updatedAt !== null) detail.dataset.processingProjectionUpdatedAt = projection.updated_at;
    if (typeof projection?.workflow_id === "string" && projection.workflow_id) {
      detail.dataset.processingWorkflowId = projection.workflow_id;
    }
    const attemptOrdinal = Number(projection?.attempt_ordinal);
    if (Number.isSafeInteger(attemptOrdinal) && attemptOrdinal > 0) {
      detail.dataset.processingAttemptOrdinal = String(attemptOrdinal);
    }
    const scheduleGeneration = Number(projection?.schedule_generation);
    detail.dataset.processingScheduleGeneration = Number.isSafeInteger(scheduleGeneration) && scheduleGeneration >= 0
      ? String(scheduleGeneration)
      : "0";
    detail.dataset.processingReasonCode = String(projection?.reason_code || "").toLowerCase();
    detail.dataset.processingManualAction = String(projection?.manual_action || "none");
    detail.dataset.processingTerminal = processingTerminalFailure(projection) ? "true" : "false";
    const serverTime = processingTimestamp(projection?.server_time);
    if (serverTime !== null) {
      detail.dataset.processingServerClockOffsetMs = String(serverTime - Date.now());
    } else {
      delete detail.dataset.processingServerClockOffsetMs;
    }
    delete detail.dataset.processingRecoveryError;
    const transcriptReady = processingTranscriptReady(projection);
    const statusLabel = detail.querySelector("[data-meeting-status-label]");
    const projectionState = String(projection?.state || "").toLowerCase();
    const retryClass = String(projection?.retry_class || "none");
    const reason = String(projection?.reason_code || "").toLowerCase();
    if (statusLabel) {
      statusLabel.textContent = retryClass === "terminal"
        || ["failed_terminal", "blocked", "canceled"].includes(projectionState)
        ? tr("processing.badge_need_help", "Нужна помощь")
        : ["processing_retry_deadline_exceeded", "mediascribe_poll_limit_exceeded"].includes(reason)
        ? tr("processing.badge_need_check", "Нужна проверка")
        : transcriptReady && projectionState === "processed"
        ? tr("processing.badge_ready", "Готово")
        : tr("processing.badge_processing", "Обрабатывается");
    }
    const transcriptState = processingArtifactState(projection, "transcript");
    const transcriptVisible = transcriptReady;
    const terminalTranscript = ["failed", "unavailable"].includes(transcriptState);
    const transcript = detail.querySelector("[data-playback-transcript]");
    const pending = detail.querySelector("[data-transcript-pending]");
    if (transcript) {
      transcript.hidden = !transcriptVisible;
      transcript.setAttribute("aria-hidden", transcriptVisible ? "false" : "true");
    }
    const terminalProcessing = processingTerminalFailure(projection);
    if (pending) pending.hidden = transcriptVisible || terminalTranscript || terminalProcessing;
    detail.dataset.processingTranscriptVisible = transcriptVisible ? "true" : "false";
    const replacementAttempt = Number(
      projection?.attempt_ordinal ?? detail.dataset.processingAttemptOrdinal ?? 0,
    ) > 1 && (
      projection?.content_available === true
      || detail.dataset.processingTranscriptContentReady === "true"
      || detail.dataset.processingTranscriptVisible === "true"
    );
    const replacementPublished = detail.dataset.processingPublishedAttempt === String(attemptOrdinal);
    const replacementActive = replacementAttempt
      && !terminalProcessing
      && (projectionState !== "processed" || !replacementPublished);
    detail.dataset.processingReplacementActive = replacementActive ? "true" : "false";
    if (replacementActive) {
      const popover = detail.querySelector("[data-summary-format-popover]");
      if (popover) {
        if (popover.matches(":popover-open")) popover.hidePopover();
        popover.hidden = true;
      }
      detail.querySelector("[data-summary-format-button]")?.setAttribute("aria-expanded", "false");
    }
    updateProcessingExportVisibility(transcriptReady);
    detail.dataset.processingRetryClass = String(projection?.retry_class || "none");
    detail.dataset.processingSummaryStatus = processingSummaryState(projection);

    const sourceState = String(projection?.state || "").toLowerCase() === "not_submitted"
      ? "active"
      : "ready";
    updateProcessingStage(
      detail,
      "source",
      sourceState,
      sourceState === "ready" ? tr("common.saved", "Сохранено") : tr("processing.stage_awaiting_send", "Ожидаем отправку"),
    );
    updateProcessingStage(
      detail,
      "transcript",
      transcriptReady ? "ready" : ["failed", "unavailable"].includes(transcriptState) ? "unavailable" : "active",
      transcriptReady
        ? tr("processing.stage_ready", "Готово")
        : ["failed", "unavailable"].includes(transcriptState)
        ? tr("processing.stage_unavailable", "Недоступно")
        : tr("processing.stage_preparing_singular", "Готовится"),
    );
    const diarizationState = processingArtifactState(projection, "diarization");
    updateProcessingStage(
      detail,
      "diarization",
      processingArtifactVisible(projection, "diarization")
        ? "ready"
        : ["failed", "unavailable"].includes(diarizationState) ? "unavailable" : "active",
      processingArtifactVisible(projection, "diarization")
        ? tr("processing.stage_ready", "Готово")
        : ["failed", "unavailable"].includes(diarizationState)
        ? tr("processing.stage_unavailable", "Недоступно")
        : tr("processing.stage_diarizing", "Определяются"),
    );
    const summaryState = processingSummaryState(projection);
    const summaryCopy = processingSummaryCopy(
      summaryState,
      detail.dataset.storedOutcomesAvailable === "true",
      transcriptReady,
    );
    const summaryStatus = detail.querySelector("[data-processing-summary-status]");
    if (summaryStatus) {
      summaryStatus.hidden = !summaryCopy;
      summaryStatus.textContent = summaryCopy?.[0] || "";
      summaryStatus.dataset.state = summaryCopy?.[1] || "";
    }
    updateProcessingStage(
      detail,
      "summary",
      ["available", "partial"].includes(summaryState) ? "ready"
        : ["failed", "unavailable"].includes(summaryState) ? "unavailable"
        : "active",
      summaryState === "available" ? tr("processing.stage_ready", "Готово")
        : summaryState === "partial" ? tr("processing.stage_partial", "Доступно частично")
        : ["failed", "unavailable"].includes(summaryState) ? tr("processing.stage_unavailable", "Недоступно")
        : summaryState === "not_requested" ? tr("processing.stage_not_requested", "Не запрошены") : tr("processing.stage_preparing_plural", "Готовятся"),
    );

    const recovery = detail.querySelector("[data-processing-recovery]");
    if (!recovery) return true;
    const copy = processingRecoveryCopy(projection, transcriptReady, replacementPublished);
    recovery.dataset.processingReplacement = replacementAttempt ? "true" : "false";
    if (replacementActive) {
      detail.nextElementSibling?.querySelector?.("audio")?.pause();
    }
    const showSurface = copy !== null;
    recovery.hidden = !showSurface;
    recovery.dataset.state = copy?.state || "ready";
    updateProcessingStepper(recovery, {
      transcriptReady,
      summaryState,
      copyState: copy?.state || "ready",
    });
    const title = recovery.querySelector("[data-processing-recovery-title]");
    const message = recovery.querySelector("[data-processing-recovery-copy]");
    if (title) title.textContent = copy?.title || tr("processing.complete_title", "Обработка завершена");
    if (message) message.textContent = copy?.copy || "";
    const countdownSeconds = processingRecoveryActionRequest !== null || copy?.showCountdown !== true
      ? null
      : renderProcessingCountdown(detail, projection);
    if (countdownSeconds === null || copy?.showCountdown !== true) {
      resetProcessingRecoveryCountdown(detail);
    }
    const check = recovery.querySelector("[data-processing-check]");
    const newAttempt = recovery.querySelector("[data-processing-new-attempt]");
    const reprocess = recovery.querySelector("[data-processing-reprocess-open]");
    const uploadAnother = recovery.querySelector("[data-processing-upload-another]");
    const refresh = recovery.querySelector("[data-processing-refresh]");
    const busyAction = recovery.dataset.processingBusyAction || "";
    const busy = processingRecoveryRequest !== null
      || processingRecoveryActionRequest !== null
      || projection?.attempt_in_flight === true;
    recovery.setAttribute("aria-busy", busy ? "true" : "false");
    if (check) {
      check.hidden = !copy?.canCheck && !(busy && busyAction === "check");
      check.disabled = busy || !copy?.canCheck;
      check.setAttribute("aria-busy", busy && busyAction === "check" ? "true" : "false");
      check.textContent = busy && busyAction === "check"
        ? copy?.busyLabel || tr("processing.checking", "Проверяем…")
        : copy?.checkLabel || tr("processing.check_action", "Проверить обработку");
    }
    if (newAttempt) {
      newAttempt.hidden = !copy?.canStartNewAttempt && !(busy && busyAction === "new_attempt");
      newAttempt.disabled = busy || !copy?.canStartNewAttempt;
      newAttempt.setAttribute("aria-busy", busy && busyAction === "new_attempt" ? "true" : "false");
      newAttempt.textContent = busy && busyAction === "new_attempt"
        ? tr("processing.starting", "Запускаем…")
        : tr("processing.start_over", "Начать обработку заново");
    }
    if (reprocess) {
      const canReprocess = copy?.canReprocess === true
        && detail.dataset.processingReprocessAvailable === "true";
      reprocess.hidden = !canReprocess && !(busy && busyAction === "reprocess");
      reprocess.disabled = busy || !canReprocess;
      reprocess.setAttribute("aria-busy", busy && busyAction === "reprocess" ? "true" : "false");
      reprocess.textContent = copy?.reprocessLabel || tr("processing.reprocess_action", "Повторно обработать запись");
    }
    if (uploadAnother) {
      uploadAnother.hidden = !copy?.canUploadAnother;
      uploadAnother.href = copy?.uploadWithoutArchive
        ? uploadAnother.dataset.noArchiveHref
        : uploadAnother.dataset.defaultHref;
      uploadAnother.textContent = copy?.uploadWithoutArchive
        ? tr("processing.upload_without_audio", "Загрузить без сохранения аудио")
        : tr("processing.upload_another_file", "Загрузить другой файл");
    }
    if (refresh) refresh.hidden = !copy?.showRefresh;
    const summaryAnnouncement = summaryCopy?.[0] || "";
    const announcement = replacementActive
      ? tr("processing.announce_replacement_active", "Готовим новую версию.")
      : replacementAttempt && terminalProcessing
      ? tr("processing.announce_replacement_failed", "Не удалось подготовить новую версию. Текущая версия не изменилась.")
      : transcriptReady
      ? `${tr("processing.announce_transcript_ready", "Расшифровка и спикеры готовы.")}${summaryAnnouncement ? ` ${summaryAnnouncement}` : ""}`
      : `${copy?.title || tr("processing.active_title", "Обработка записи")}. ${copy?.copy || ""}`;
    const signature = replacementActive
      ? "replacement-active"
      : [
        projection?.state,
        projection?.retry_class,
        projection?.attempt_in_flight,
        transcriptReady,
        processingArtifactVisible(projection, "diarization"),
        summaryState,
      ].join("|");
    announceProcessingChange(detail, announcement, signature);
    scheduleProcessingRecoveryPolling(detail, projection);
    return true;
  };

  const focusProcessingRecovery = (detail) => {
    const focus = () => {
      if (!detail.isConnected) return;
      const check = detail.querySelector("[data-processing-check]");
      const newAttempt = detail.querySelector("[data-processing-new-attempt]");
      const reprocess = detail.querySelector("[data-processing-reprocess-open]");
      const title = detail.querySelector("[data-processing-recovery-title]");
      const titleVisible = title && !title.hidden && !title.closest("[hidden]");
      const target = check && !check.hidden && !check.disabled
        ? check
        : newAttempt && !newAttempt.hidden && !newAttempt.disabled
        ? newAttempt
        : reprocess && !reprocess.hidden && !reprocess.disabled
        ? reprocess
        : titleVisible
        ? title
        : detail;
      try {
        target.focus({ preventScroll: true });
      } catch {
        target.focus();
      }
    };
    if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(focus);
    else focus();
  };

  const setProcessingRecoveryBusy = (detail, busy, action = "check") => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const recovery = detail.querySelector("[data-processing-recovery]");
    if (!recovery) return;
    recovery.setAttribute("aria-busy", busy ? "true" : "false");
    if (busy) recovery.dataset.processingBusyAction = action;
    else delete recovery.dataset.processingBusyAction;
    const check = recovery.querySelector("[data-processing-check]");
    const newAttempt = recovery.querySelector("[data-processing-new-attempt]");
    const reprocess = recovery.querySelector("[data-processing-reprocess-open]");
    if (check) {
      if (busy && action === "check") check.hidden = false;
      check.disabled = busy;
      check.setAttribute("aria-busy", busy && action === "check" ? "true" : "false");
      const preparing = detail.dataset.processingManualAction === "retry_preparation";
      check.textContent = busy && action === "check"
        ? preparing ? tr("processing.starting_prep", "Запускаем подготовку…") : tr("processing.checking", "Проверяем…")
        : preparing ? tr("processing.retry_prep", "Повторить подготовку") : tr("processing.check_action", "Проверить обработку");
    }
    if (newAttempt) {
      if (busy && action === "new_attempt") newAttempt.hidden = false;
      newAttempt.disabled = busy;
      newAttempt.setAttribute("aria-busy", busy && action === "new_attempt" ? "true" : "false");
      newAttempt.textContent = busy && action === "new_attempt"
        ? tr("processing.starting", "Запускаем…")
        : tr("processing.start_over", "Начать обработку заново");
    }
    if (reprocess) {
      if (busy && action === "reprocess") reprocess.hidden = false;
      reprocess.disabled = busy;
      reprocess.setAttribute("aria-busy", busy && action === "reprocess" ? "true" : "false");
      reprocess.textContent = tr("processing.reprocess_action", "Повторно обработать запись");
    }
  };

  const processingRecoveryActionFailureCopy = (status, manualAction) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const preparation = manualAction === "retry_preparation";
    if (status === 401 || status === 403) {
      return [
        preparation
          ? tr("processing.prep_retry_failed_title", "Не удалось повторить подготовку")
          : tr("processing.check_failed_title", "Не удалось проверить обработку"),
        tr("processing.session_unconfirmed", "Сессия больше не подтверждена. Обновите страницу и войдите снова."),
      ];
    }
    if (status >= 500) {
      return [
        preparation
          ? tr("processing.prep_unavailable_title", "Подготовка временно недоступна")
          : tr("processing.service_unavailable_title", "Сервис обработки временно недоступен"),
        preparation
          ? tr("processing.prep_not_started_later", "Новая попытка подготовки не запущена. Попробуйте еще раз позже.")
          : tr("processing.check_not_started_later", "Проверка не запущена. Попробуйте еще раз позже или обновите страницу."),
      ];
    }
    return [
      preparation
        ? tr("processing.prep_retry_failed_title", "Не удалось повторить подготовку")
        : tr("processing.check_failed_title", "Не удалось проверить обработку"),
      preparation
        ? tr("processing.prep_retry_hint", "Новая попытка не запущена. Нажмите «Повторить подготовку» еще раз позже.")
        : tr("processing.check_retry_hint", "Проверка не завершилась. Нажмите «Проверить обработку» еще раз или обновите страницу."),
    ];
  };

  const renderProcessingRecoveryFailure = (
    detail,
    {
      title = null,
      message = null,
      signature = "status-fetch-failed",
      failedAction = "check",
    } = {},
  ) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const resolvedTitle = title ?? tr("processing.status_update_failed", "Не удалось обновить статус обработки");
    resetProcessingRecoveryCountdown(detail);
    stopProcessingRecoveryPolling();
    const recovery = detail.querySelector("[data-processing-recovery]");
    if (!recovery) return;
    delete recovery.dataset.processingBusyAction;
    const transcript = detail.querySelector("[data-playback-transcript]");
    const pending = detail.querySelector("[data-transcript-pending]");
    const transcriptWasVisible = detail.dataset.processingTranscriptVisible === "true";
    if (transcript) {
      transcript.hidden = !transcriptWasVisible;
      transcript.setAttribute("aria-hidden", transcriptWasVisible ? "false" : "true");
    }
    if (pending) pending.hidden = transcriptWasVisible;
    updateProcessingExportVisibility(transcriptWasVisible);
    detail.dataset.processingRecoveryError = "true";
    recovery.hidden = false;
    recovery.dataset.state = "unknown";
    recovery.setAttribute("aria-busy", "false");
    const titleNode = recovery.querySelector("[data-processing-recovery-title]");
    const messageNode = recovery.querySelector("[data-processing-recovery-copy]");
    if (titleNode) titleNode.textContent = resolvedTitle;
    const resolvedMessage = message || (
      transcriptWasVisible
        ? tr("processing.status_check_temp_unavailable", "Проверка временно недоступна. Расшифровка и спикеры остаются доступны; попробуйте проверить статус еще раз позже.")
        : tr("processing.status_check_refresh_hint", "Обновите страницу или нажмите «Проверить обработку» еще раз. Расшифровка появится после подтверждения готовности спикеров.")
    );
    if (messageNode) messageNode.textContent = resolvedMessage;
    const check = recovery.querySelector("[data-processing-check]");
    if (check) {
      check.hidden = failedAction !== "check";
      check.disabled = failedAction !== "check";
      check.setAttribute("aria-busy", "false");
      check.textContent = detail.dataset.processingManualAction === "retry_preparation"
        ? tr("processing.retry_prep", "Повторить подготовку")
        : tr("processing.check_action", "Проверить обработку");
    }
    const newAttempt = recovery.querySelector("[data-processing-new-attempt]");
    if (newAttempt) {
      const canStartNewAttempt = failedAction === "new_attempt"
        && processingNewAttemptAllowed({
          retry_class: detail.dataset.processingRetryClass,
          manual_action: detail.dataset.processingManualAction,
          reason_code: detail.dataset.processingReasonCode,
          attempt_in_flight: false,
        });
      newAttempt.hidden = !canStartNewAttempt;
      newAttempt.disabled = false;
      newAttempt.setAttribute("aria-busy", "false");
      newAttempt.textContent = tr("processing.start_over", "Начать обработку заново");
    }
    const uploadAnother = recovery.querySelector("[data-processing-upload-another]");
    if (uploadAnother) {
      uploadAnother.hidden = detail.dataset.processingManualAction !== "upload_another";
    }
    const refresh = recovery.querySelector("[data-processing-refresh]");
    if (refresh) refresh.hidden = false;
    announceProcessingChange(detail, `${resolvedTitle}. ${resolvedMessage}`, signature);
  };

  const abortProcessingRecoveryStatusRequest = () => {
    const request = processingRecoveryRequest;
    if (!request) return;
    processingRecoveryStatusController?.abort();
    if (processingRecoveryRequest === request) processingRecoveryRequest = null;
    processingRecoveryStatusController = null;
  };

  const refreshProcessingStatus = async ({ force = false, generation = processingRecoveryGeneration } = {}) => {
    const recovery = document.querySelector("[data-processing-recovery]");
    const detail = recovery?.closest("[data-processing-status-url]");
    const statusUrl = detail?.dataset.processingStatusUrl;
    if (!detail || !statusUrl || processingRecoveryActionRequest !== null) return false;
    if (!force && detail.dataset.processingTerminal === "true") return false;
    if (generation !== processingRecoveryGeneration) return false;
    if (processingRecoveryRequest) {
      if (!force) return false;
      abortProcessingRecoveryStatusRequest();
    }
    stopProcessingRecoveryPolling();
    const requestGeneration = generation;
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const requestOptions = {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" },
    };
    if (controller) requestOptions.signal = controller.signal;
    const request = fetch(statusUrl, requestOptions);
    processingRecoveryRequest = request;
    processingRecoveryStatusController = controller;
    try {
      const statusResponse = await request;
      if (requestGeneration !== processingRecoveryGeneration || processingRecoveryRequest !== request) return false;
      if (processingRecoveryRequest === request) processingRecoveryRequest = null;
      if (!detail.isConnected) return false;
      if (await recoverMeetingDetailFromResponse(statusResponse)) return false;
      if (
        requestGeneration !== processingRecoveryGeneration
        || (processingRecoveryRequest !== null && processingRecoveryRequest !== request)
      ) return false;
      if (!statusResponse.ok) throw new Error(`processing_status_${statusResponse.status}`);
      const projection = await statusResponse.json();
      if (!projection || typeof projection !== "object" || !processingProjectionMatchesDetail(detail, projection)) {
        throw new Error("processing_status_invalid");
      }
      const rendered = renderProcessingProjection(detail, projection);
      if (rendered && typeof refreshProcessingDetailContentOnce === "function") {
        await refreshProcessingDetailContentOnce(detail, projection, { resetRetryBudget: true });
      }
      if (!rendered && requestGeneration === processingRecoveryGeneration) {
        processingRecoveryPollTimer = window.setTimeout(() => {
          void refreshProcessingStatus({ force: true });
        }, 1000);
      }
      return rendered;
    } catch (error) {
      if (error?.name === "AbortError" || requestGeneration !== processingRecoveryGeneration) return false;
      if (processingRecoveryRequest !== null && processingRecoveryRequest !== request) return false;
      if (processingRecoveryRequest === request) processingRecoveryRequest = null;
      if (detail.isConnected && detail.dataset.processingTerminal !== "true") {
        if (detail.dataset.processingReplacementActive !== "true") {
          renderProcessingRecoveryFailure(detail);
        }
        processingRecoveryPollTimer = window.setTimeout(() => {
          processingRecoveryPollTimer = null;
          if (
            requestGeneration === processingRecoveryGeneration
            && processingRecoveryActionRequest === null
          ) {
            void refreshProcessingStatus({ force: true, generation: requestGeneration });
          }
        }, 15000);
      }
      return false;
    } finally {
      if (processingRecoveryRequest === request) processingRecoveryRequest = null;
      if (processingRecoveryStatusController === controller) processingRecoveryStatusController = null;
    }
  };

  const processingProjectionFromActionPayload = (detail, payload) => {
    const candidates = [payload?.projection, payload?.processing, payload];
    return candidates.find((candidate) => (
      candidate
      && typeof candidate === "object"
      && (processingOwnsField(candidate, "state")
        || processingOwnsField(candidate, "retry_class")
        || processingOwnsField(candidate, "artifacts"))
      && processingProjectionMatchesDetail(detail, candidate)
    )) || null;
  };

  const runProcessingManualCheck = async (detail, recovery) => {
    if (processingRecoveryActionRequest !== null) return;
    const generation = ++processingRecoveryGeneration;
    resetProcessingRecoveryCountdown(detail);
    stopProcessingRecoveryPolling();
    abortProcessingRecoveryStatusRequest();
    const countdown = recovery.querySelector("[data-processing-countdown]");
    if (countdown) countdown.hidden = true;
    setProcessingRecoveryBusy(detail, true);
    announceProcessingChange(detail, tr("processing.checking_status", "Проверяем статус обработки."), `manual-check-${generation}`);
    const checkUrl = detail.dataset.processingCheckUrl
      || `/api/v1/meetings/${encodeURIComponent(detail.dataset.meetingId || "")}/processing/check`;
    if (!csrfToken || !detail.dataset.meetingId || !checkUrl) {
      const [title] = processingRecoveryActionFailureCopy(
        403,
        detail.dataset.processingManualAction,
      );
      renderProcessingRecoveryFailure(detail, {
        title,
        message: tr("processing.session_not_confirmed", "Сессия не подтверждена. Обновите страницу и войдите снова."),
        signature: `manual-check-failed-${generation}`,
      });
      scheduleProcessingStatusRetry(generation, 1000);
      focusProcessingRecovery(detail);
      return;
    }
    const request = fetch(checkUrl, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify({
        command_id: processingClientCommandId(),
        schedule_generation: Number.parseInt(detail.dataset.processingScheduleGeneration || "0", 10) || 0,
        media_revision_id: detail.dataset.mediaRevisionId || null,
        attempt_ordinal: Number.parseInt(detail.dataset.processingAttemptOrdinal || "0", 10) || null,
      }),
    });
    processingRecoveryActionRequest = request;
    let recoveryHandled = false;
    try {
      const response = await request;
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: detailActionProblemCodes })) {
        recoveryHandled = true;
        return;
      }
      const payload = response.status === 204 ? null : await response.json().catch(() => null);
      if (!response.ok) {
        if (response.status === 409) {
          processingRecoveryActionRequest = null;
          await refreshProcessingStatus({ force: true, generation });
          return;
        }
        const error = new Error(`processing_check_${response.status}`);
        error.status = response.status;
        throw error;
      }
      const projection = processingProjectionFromActionPayload(detail, payload);
      if (projection) renderProcessingProjection(detail, projection);
      processingRecoveryActionRequest = null;
      await refreshProcessingStatus({ force: true, generation });
    } catch (error) {
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      processingRecoveryActionRequest = null;
      const [title, message] = processingRecoveryActionFailureCopy(
        Number(error?.status || 0),
        detail.dataset.processingManualAction,
      );
      renderProcessingRecoveryFailure(detail, {
        title,
        message,
        signature: `manual-check-failed-${generation}`,
      });
      scheduleProcessingStatusRetry(generation);
    } finally {
      if (processingRecoveryActionRequest === request) processingRecoveryActionRequest = null;
      if (generation === processingRecoveryGeneration && !recoveryHandled && detail.isConnected) {
        focusProcessingRecovery(detail);
      }
    }
  };

  const runProcessingNewAttempt = async (detail, recovery) => {
    if (processingRecoveryActionRequest !== null) return;
    const generation = ++processingRecoveryGeneration;
    resetProcessingRecoveryCountdown(detail);
    stopProcessingRecoveryPolling();
    abortProcessingRecoveryStatusRequest();
    setProcessingRecoveryBusy(detail, true, "new_attempt");
    announceProcessingChange(detail, tr("processing.starting_new_attempt", "Запускаем новую обработку записи."), `new-attempt-${generation}`);
    const attemptUrl = detail.dataset.processingAttemptUrl
      || `/api/v1/meetings/${encodeURIComponent(detail.dataset.meetingId || "")}/processing/attempt`;
    if (!csrfToken || !detail.dataset.meetingId || !attemptUrl) {
      renderProcessingRecoveryFailure(detail, {
        title: tr("processing.new_attempt_failed_title", "Не удалось начать обработку заново"),
        message: tr("processing.session_not_confirmed", "Сессия не подтверждена. Обновите страницу и войдите снова."),
        signature: `new-attempt-failed-${generation}`,
        failedAction: "new_attempt",
      });
      scheduleProcessingStatusRetry(generation, 1000);
      focusProcessingRecovery(detail);
      return;
    }
    const request = fetch(attemptUrl, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        "X-CSRF-Token": csrfToken,
      },
    });
    processingRecoveryActionRequest = request;
    let recoveryHandled = false;
    try {
      const response = await request;
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: detailActionProblemCodes })) {
        recoveryHandled = true;
        return;
      }
      const payload = response.status === 204 ? null : await response.json().catch(() => null);
      if (!response.ok) {
        if (response.status === 409) {
          if (payload?.code === "processing_quota_exceeded") {
            processingRecoveryActionRequest = null;
            renderProcessingRecoveryFailure(detail, {
              title: tr("processing.quota_not_refreshed_title", "Лимит расшифровки еще не обновился"),
              message: tr("processing.quota_not_refreshed_copy", "Новая попытка не запущена. Дождитесь обновления лимита и нажмите «Начать обработку заново» еще раз."),
              signature: `new-attempt-quota-${generation}`,
              failedAction: "new_attempt",
            });
            return;
          }
          processingRecoveryActionRequest = null;
          await refreshProcessingStatus({ force: true, generation });
          return;
        }
        const error = new Error(`processing_attempt_${response.status}`);
        error.status = response.status;
        throw error;
      }
      const projection = processingProjectionFromActionPayload(detail, payload);
      if (projection) renderProcessingProjection(detail, projection);
      processingRecoveryActionRequest = null;
      await refreshProcessingStatus({ force: true, generation });
    } catch (error) {
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      processingRecoveryActionRequest = null;
      renderProcessingRecoveryFailure(detail, {
        title: tr("processing.new_attempt_failed_title", "Не удалось начать обработку заново"),
        message: Number(error?.status || 0) === 409
          ? tr("processing.new_attempt_unavailable_copy", "Новая попытка сейчас недоступна. Обновите страницу, чтобы увидеть актуальный статус.")
          : tr("processing.new_attempt_retry_later_copy", "Новая попытка не запущена. Обновите страницу и попробуйте еще раз позже."),
        signature: `new-attempt-failed-${generation}`,
        failedAction: "new_attempt",
      });
      scheduleProcessingStatusRetry(generation);
    } finally {
      if (processingRecoveryActionRequest === request) processingRecoveryActionRequest = null;
      if (generation === processingRecoveryGeneration && !recoveryHandled && detail.isConnected) {
        focusProcessingRecovery(detail);
      }
    }
  };

  const restoreProcessingReprocessFocus = () => {
    if (!(processingReprocessReturnFocus instanceof HTMLElement)) return;
    const menu = processingReprocessReturnFocus.closest('[role="menu"]');
    if (menu?.hidden) {
      menu.hidden = false;
      document.querySelector('[data-meeting-panel-open="more"]')
        ?.setAttribute("aria-expanded", "true");
    }
    if (isUsableFocusTarget(processingReprocessReturnFocus)) {
      processingReprocessReturnFocus.focus({ preventScroll: true });
    } else {
      restoreMeetingActionFocus(processingReprocessReturnFocus);
    }
    processingReprocessReturnFocus = null;
  };

  const setProcessingReprocessDialogBusy = (dialog, busy) => {
    const form = dialog.querySelector("[data-processing-reprocess-form]");
    const submit = dialog.querySelector("[data-processing-reprocess-submit]");
    form?.setAttribute("aria-busy", busy ? "true" : "false");
    if (submit) {
      submit.disabled = busy;
      submit.textContent = busy
        ? tr("processing.reprocess_busy", "Готовим…")
        : tr("processing.reprocess_submit", "Подготовить");
    }
    dialog.querySelectorAll("[data-processing-reprocess-cancel]").forEach((button) => {
      button.disabled = busy;
    });
  };

  const setProcessingReprocessError = (dialog, message = "") => {
    const error = dialog.querySelector("[data-processing-reprocess-error]");
    if (!error) return;
    error.hidden = !message;
    error.textContent = message;
  };

  const runProcessingReprocess = async (detail, dialog) => {
    if (processingRecoveryActionRequest !== null) return;
    const submit = dialog.querySelector("[data-processing-reprocess-submit]");
    const reprocessUrl = detail.dataset.processingReprocessUrl;
    if (
      !csrfToken
      || !detail.dataset.meetingId
      || !detail.dataset.processingWorkflowId
      || !detail.dataset.mediaRevisionId
      || !reprocessUrl
    ) {
      setProcessingReprocessError(
        dialog,
        tr("processing.reprocess_version_unconfirmed", "Не удалось подтвердить актуальную версию встречи. Обновите страницу и попробуйте снова."),
      );
      return;
    }
    const generation = ++processingRecoveryGeneration;
    resetProcessingRecoveryCountdown(detail);
    stopProcessingRecoveryPolling();
    abortProcessingRecoveryStatusRequest();
    setProcessingRecoveryBusy(detail, true, "reprocess");
    setProcessingReprocessDialogBusy(dialog, true);
    setProcessingReprocessError(dialog);
    const languageSelect = dialog.querySelector("[data-reprocess-language]")
      || detail.querySelector("[data-reprocess-language]")
      || document.querySelector("[data-reprocess-language]");
    const reprocessLanguage = languageSelect?.value?.trim() || "";
    const requestBody = {
      expected_workflow_id: detail.dataset.processingWorkflowId,
      expected_media_revision_id: detail.dataset.mediaRevisionId,
    };
    if (reprocessLanguage) requestBody.language = reprocessLanguage;
    const request = fetch(reprocessUrl, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify(requestBody),
    });
    processingRecoveryActionRequest = request;
    let recoveryHandled = false;
    try {
      const response = await request;
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      if (await recoverMeetingDetailFromResponse(response, { actionProblemCodes: detailActionProblemCodes })) {
        recoveryHandled = true;
        return;
      }
      const payload = response.status === 204 ? null : await response.json().catch(() => null);
      if (!response.ok) {
        const failure = new Error(`processing_reprocess_${response.status}`);
        failure.status = response.status;
        throw failure;
      }
      processingRecoveryActionRequest = null;
      const projection = processingProjectionFromActionPayload(detail, payload);
      if (projection) renderProcessingProjection(detail, projection);
      setProcessingReprocessDialogBusy(dialog, false);
      dialog.close();
      processingReprocessReturnFocus = null;
      await refreshProcessingStatus({ force: true, generation });
      if (detail.isConnected) focusProcessingRecovery(detail);
    } catch (error) {
      if (generation !== processingRecoveryGeneration || processingRecoveryActionRequest !== request) return;
      processingRecoveryActionRequest = null;
      setProcessingRecoveryBusy(detail, false, "reprocess");
      setProcessingReprocessDialogBusy(dialog, false);
      setProcessingReprocessError(
        dialog,
        Number(error?.status || 0) === 409
          ? tr("processing.reprocess_stale", "Страница встречи устарела. Закройте окно, обновите статус и подтвердите запуск снова.")
          : Number(error?.status || 0) === 401 || Number(error?.status || 0) === 403
          ? tr("processing.session_unconfirmed", "Сессия больше не подтверждена. Обновите страницу и войдите снова.")
          : tr("processing.reprocess_failed", "Повторная обработка не запущена. Попробуйте еще раз позже."),
      );
      submit?.focus({ preventScroll: true });
      scheduleProcessingStatusRetry(generation);
    } finally {
      if (processingRecoveryActionRequest === request) processingRecoveryActionRequest = null;
      if (recoveryHandled) processingReprocessReturnFocus = null;
    }
  };

  const initProcessingReprocess = () => {
    const dialog = document.querySelector("[data-processing-reprocess-dialog]");
    const detail = document.querySelector("[data-processing-reprocess-url]");
    if (!dialog || !detail || typeof dialog.showModal !== "function") return;
    const closeDialog = (restoreFocus = true) => {
      if (processingRecoveryActionRequest !== null) return;
      if (dialog.open) dialog.close();
      setProcessingReprocessDialogBusy(dialog, false);
      setProcessingReprocessError(dialog);
      if (restoreFocus) restoreProcessingReprocessFocus();
      else processingReprocessReturnFocus = null;
    };
    document.querySelectorAll("[data-processing-reprocess-open]").forEach((opener) => {
      if (opener.dataset.processingReprocessReady === "true") return;
      opener.dataset.processingReprocessReady = "true";
      opener.addEventListener("click", () => {
        processingReprocessReturnFocus = opener;
        setProcessingReprocessDialogBusy(dialog, false);
        setProcessingReprocessError(dialog);
        dialog.showModal();
        dialog.querySelector("#processing-reprocess-dialog-title")?.focus({ preventScroll: true });
      });
    });
    if (dialog.dataset.processingReprocessReady === "true") return;
    dialog.dataset.processingReprocessReady = "true";
    dialog.querySelectorAll("[data-processing-reprocess-cancel]").forEach((button) => {
      button.addEventListener("click", () => closeDialog(true));
    });
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeDialog(true);
    });
    closeOnBackdropClick(dialog, () => closeDialog(true));
    const keepFocusInsideDialog = (event) => trapModalFocus(dialog, event);
    dialog.addEventListener("keydown", keepFocusInsideDialog);
    dialog.querySelector("[data-processing-reprocess-form]")?.addEventListener("submit", (event) => {
      event.preventDefault();
      void runProcessingReprocess(detail, dialog);
    });
  };

  const initProcessingRecovery = () => {
    const recovery = document.querySelector("[data-processing-recovery]");
    const detail = recovery?.closest("[data-processing-status-url]");
    if (!recovery || !detail?.dataset.processingStatusUrl) {
      stopProcessingRecoveryCountdown();
      stopProcessingRecoveryPolling();
      return;
    }
    if (recovery.dataset.processingRecoveryReady === "true") return;
    recovery.dataset.processingRecoveryReady = "true";
    const transcript = detail.querySelector("[data-playback-transcript]");
    if (detail.dataset.processingTranscriptContentReady == null) {
      detail.dataset.processingTranscriptContentReady = transcript && !transcript.hidden
        ? "true"
        : "false";
    }
    if (detail.dataset.processingSummaryContentReady == null) {
      detail.dataset.processingSummaryContentReady = detail.dataset.storedOutcomesAvailable === "true"
        ? "true"
        : "false";
    }
    if (detail.dataset.processingTranscriptVisible == null) {
      detail.dataset.processingTranscriptVisible = transcript && !transcript.hidden
        ? "true"
        : "false";
    }
    updateProcessingExportVisibility(detail.dataset.processingTranscriptVisible === "true");
    recovery.querySelector("[data-processing-recovery-copy]")?.setAttribute("id", "processing-recovery-copy");
    recovery.querySelector("[data-processing-check]")?.addEventListener("click", () => {
      void runProcessingManualCheck(detail, recovery);
    });
    recovery.querySelector("[data-processing-new-attempt]")?.addEventListener("click", () => {
      void runProcessingNewAttempt(detail, recovery);
    });
    recovery.querySelector("[data-processing-refresh]")?.addEventListener("click", () => window.location.reload());
    if (document.body.dataset.processingRecoveryListeners !== "true") {
      document.body.dataset.processingRecoveryListeners = "true";
      window.addEventListener("online", () => {
        if (processingRecoveryActionRequest === null) void refreshProcessingStatus();
      });
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && processingRecoveryActionRequest === null) void refreshProcessingStatus();
      });
    }
    void refreshProcessingStatus();
  };

  const renderProcessingListProjection = (row, projection, generation) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const rowMeetingId = String(row?.dataset.meetingId || "");
    if (
      !row?.isConnected
      || !currentList()?.contains(row)
      || !rowMeetingId
      || String(projection?.meeting_id || "") !== rowMeetingId
      || generation !== meetingListRequestGeneration
    ) return;
    const retryClass = String(projection?.retry_class || "none");
    const state = String(projection?.state || "").toLowerCase();
    const transcriptReady = processingTranscriptReady(projection);
    const summaryState = processingSummaryState(projection);
    if (
      retryClass === "terminal"
      || ["blocked", "failed_terminal", "canceled"].includes(state)
      || (state === "processed" && (
        !processingSummaryPending(summaryState)
        || (transcriptReady && row.dataset.processingTranscriptVisible !== "true")
      ))
    ) {
      const restoreFocus = row.contains(document.activeElement);
      if (requestMeetingListRefresh({ focusMeetingIds: [rowMeetingId], restoreFocus })) return;
    }
    const replacement = Number(projection?.attempt_ordinal ?? 0) > 1
      && projection?.content_available === true;
    const summaryListLabel = summaryState === "available"
      ? tr("processing.list_summary_ready", "итоги готовы")
      : summaryState === "partial"
      ? tr("processing.list_summary_partial", "итоги доступны частично")
      : processingSummaryPending(summaryState)
      ? tr("processing.list_summary_preparing", "итоги готовятся")
      : tr("processing.list_summary_unavailable", "итоги недоступны");
    const text = replacement && !processingTerminalFailure(projection)
      ? tr("processing.list_replacement_active", "Готовится новая версия")
      : retryClass === "retryable"
      ? tr("processing.paused_title", "Обработка временно приостановлена")
      : retryClass === "unknown_outcome"
      ? tr("processing.unknown_title", "Проверяем исходную попытку")
      : retryClass === "terminal"
      ? tr("processing.list_needs_attention", "Требует внимания")
      : transcriptReady
      ? tr("processing.list_transcript_ready", "Расшифровка готова · {summary}", { summary: summaryListLabel })
      : tr("processing.list_transcribing", "Расшифровка…");
    const liveState = replacement && !processingTerminalFailure(projection)
      ? "active"
      : retryClass === "retryable"
      ? "retryable"
      : retryClass === "unknown_outcome"
      ? "retryable"
      : retryClass === "terminal"
      ? "terminal"
      : !transcriptReady || processingSummaryPending(summaryState)
      ? "active"
      : "";
    const node = row.querySelector(".meeting-content-readiness");
    if (node) node.dataset.processingListStatus = "true";
    if (!node) return;
    const signature = `${row.dataset.meetingId || ""}|${text}|${retryClass}|${transcriptReady}|${summaryState}`;
    const previous = processingListProjectionStates.get(row.dataset.meetingId || "")?.signature;
    node.textContent = text;
    node.dataset.processingRetryClass = retryClass;
    node.dataset.processingLiveState = liveState;
    row.dataset.processingTranscriptVisible = transcriptReady ? "true" : "false";
    processingListProjectionStates.set(row.dataset.meetingId || "", { signature, projection });
    if (previous && previous !== signature) {
      const announcer = document.querySelector("[data-processing-list-announcer]");
      if (announcer) announcer.textContent = tr("processing.list_updated", "Статусы обработки встреч обновлены.");
    }
  };

  const requestProcessingListProjection = (row) => {
    const meetingId = String(row.dataset.meetingId || "");
    if (!meetingId) return;
    const generation = meetingListRequestGeneration;
    const now = Date.now();
    const existing = processingListProjectionRequests.get(meetingId);
    if (existing?.generation === generation) return;
    if (existing) {
      existing.controller?.abort();
      processingListProjectionRequests.delete(meetingId);
    }
    if (now - (processingListProjectionLastFetchedAt.get(meetingId) || 0) < 5000) return;
    processingListProjectionLastFetchedAt.set(meetingId, now);
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const request = fetch(`/api/v1/meetings/${encodeURIComponent(meetingId)}/processing`, {
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" },
      ...(controller ? { signal: controller.signal } : {}),
    });
    const entry = { controller, generation };
    processingListProjectionRequests.set(meetingId, entry);
    void request.then(async (response) => {
      if (!response.ok) return;
      const projection = await response.json();
      if (projection && typeof projection === "object") {
        renderProcessingListProjection(row, projection, generation);
      }
    }).catch(() => {}).finally(() => {
      if (processingListProjectionRequests.get(meetingId) === entry) {
        processingListProjectionRequests.delete(meetingId);
      }
    });
  };

  const initProcessingListProjection = () => {
    const list = currentList();
    if (!list) return;
    const rows = allRows().filter((row) => {
      const kind = row.querySelector(".meeting-status[data-status-kind]")?.dataset.statusKind || "";
      return kind === "processing" || row.dataset.summaryPending === "true";
    });
    if (!rows.length) {
      resetProcessingListProjectionState();
      return;
    }
    const activeMeetingIds = new Set(rows.map((row) => row.dataset.meetingId || ""));
    processingListProjectionStates.forEach((_state, meetingId) => {
      if (!activeMeetingIds.has(meetingId)) {
        processingListProjectionStates.delete(meetingId);
        processingListProjectionLastFetchedAt.delete(meetingId);
      }
    });
    rows.forEach((row) => {
      const snapshot = processingListProjectionStates.get(row.dataset.meetingId || "")?.projection;
      if (snapshot) renderProcessingListProjection(row, snapshot, meetingListRequestGeneration);
      requestProcessingListProjection(row);
    });
    if (!processingListProjectionPollTimer) {
      processingListProjectionPollTimer = window.setTimeout(() => {
        processingListProjectionPollTimer = null;
        initProcessingListProjection();
      }, 5000);
    }
  };

