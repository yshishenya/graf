(() => {
  document.documentElement.dataset.cabinetJs = "ready";

  const tr = (key, fallback, vars) => (globalThis.window?.grafT
    ? globalThis.window.grafT(key, vars || null, fallback)
    : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
  const isEnglishLocale = () => Boolean(globalThis.window?.GRAF_I18N?.isEnglish?.());
  const trPlural = (count, ruForms, enForms) => (globalThis.window?.GRAF_I18N?.plural
    ? globalThis.window.GRAF_I18N.plural(count, ruForms, enForms)
    : plural(Math.abs(Math.trunc(Number(count) || 0)), ruForms[0], ruForms[1], ruForms[2]));

  // The native bootstrap supplies a presentation hint, never bridge authority.
  // No marker preserves the existing Mac copy, including older desktop clients.
  const platformText = (mac, windows) => window.GRAFDesktopPlatform === "windows" ? windows : mac;
  const applyPlatformCopy = (root = document) => {
    if (window.GRAFDesktopPlatform !== "windows") return;
    const apply = element => { element.textContent = element.dataset.platformCopy; };
    if (root instanceof Element && root.matches("[data-platform-copy]")) apply(root);
    root.querySelectorAll("[data-platform-copy]").forEach(apply);
  };
  window.GRAFPlatform = {refresh: () => applyPlatformCopy()};
  applyPlatformCopy();

  // A backdrop click closes a dialog only when the press also started on the
  // backdrop: releasing the mouse after selecting text must not discard the form.
  const closeOnBackdropClick = (dialog, close) => {
    let pressedOnBackdrop = null;
    dialog.addEventListener("mousedown", (event) => { pressedOnBackdrop = event.target === dialog; });
    dialog.addEventListener("click", (event) => {
      const startedOnBackdrop = pressedOnBackdrop !== false;
      pressedOnBackdrop = null;
      if (event.target === dialog && startedOnBackdrop) close();
    });
  };

  // One confirmation dialog for every risky action (static/cabinet/confirm-dialog.js).
  // Without that script the native prompt keeps the action behind an explicit answer.
  const askToConfirm = (options) => window.GRAFConfirm
    ? window.GRAFConfirm.ask(options)
    : Promise.resolve(window.confirm([options.title, options.message].filter(Boolean).join(" ")));

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";
  let pendingDeleteRows = [];
  let pendingDeleteSelection = [];
  let deleteReturnFocus = null;
  let deleteReturnMeetingId = "";
  let deleteFocusFallbackIds = [];
  let listRefreshFocusMeetingIds = [];
  let listRefreshShouldRestoreFocus = false;
  let listRefreshFocusOrigin = null;
  let listRefreshFocusSelector = "";
  let playbackRecoveryTimer = null;
  let playbackRecoveryRequest = null;
  let calendarUpcomingRefreshTimer = null;
  let processingRecoveryCountdownTimer = null;
  let processingRecoveryPollTimer = null;
  let processingRecoveryRequest = null;
  let processingRecoveryStatusController = null;
  let processingRecoveryActionRequest = null;
  let processingRecoveryGeneration = 0;
  let processingReprocessReturnFocus = null;
  const processingListProjectionRequests = new Map();
  const processingListProjectionLastFetchedAt = new Map();
  const processingListProjectionStates = new Map();
  let processingListProjectionPollTimer = null;
  const resetProcessingListProjectionState = ({ preserveSnapshots = false } = {}) => {
    if (processingListProjectionPollTimer) window.clearTimeout(processingListProjectionPollTimer);
    processingListProjectionPollTimer = null;
    processingListProjectionRequests.forEach((entry, meetingId) => {
      entry.controller?.abort();
      if (preserveSnapshots) processingListProjectionLastFetchedAt.delete(meetingId);
    });
    processingListProjectionRequests.clear();
    if (!preserveSnapshots) {
      processingListProjectionLastFetchedAt.clear();
      processingListProjectionStates.clear();
    }
  };
  const selectedMeetingIds = new Set();
  const announcedUploadProgressBuckets = new Map();
  const announcedUploadProgressMetadata = new Map();
  const uploadProgressTrackingTtlMs = 5 * 60 * 1000;
  let uploadProgressTrackingPruneTimer = null;
  let meetingResultCountShouldAnnounce = false;
  let meetingResultCountHadRefinement = false;
  let meetingResultCountAnnouncementVersion = 0;
  let meetingListRequestGeneration = 0;
  let activeMeetingListRequests = 0;
  const authoritativeMeetingListRequests = new WeakSet();
  const authoritativeMeetingListRequestGenerations = new WeakMap();
  const progressPollRequestGenerations = new WeakMap();
  const meetingListRequestFocusRecoveries = new WeakMap();
  const handledMeetingListAuthorizationRequests = new WeakSet();
  const observedDetachedMeetingListRequests = new WeakSet();
  let scrubManualUploadPrivateState = () => false;
  let revokeManualUploadMeeting = () => {};
  const speakerTimelineResizeHandlers = new WeakMap();
  const accessLossProblemCodes = new Set([
    "auth_session_rejected",
    "device_quarantined",
    "device_revoked",
    "device_untrusted",
    "workspace_scope_denied",
  ]);
  const detailActionProblemCodes = new Set([
    "csrf_token_invalid",
    "csrf_token_missing",
    "export_forbidden",
    "export_policy_denied",
    "speaker_not_found",
  ]);
  const summaryActionProblemCodes = new Set([
    "summary_candidate_not_found",
    "summary_candidate_state_invalid",
    "summary_candidate_unavailable",
    "summary_current_revision_missing",
    "summary_default_missing",
    "summary_dependency_unavailable",
    "summary_dispatch_state_invalid",
    "summary_generation_ambiguous",
    "summary_generation_blocked",
    "summary_generation_deferred",
    "summary_generation_forbidden",
    "summary_generation_in_progress",
    "summary_generation_unavailable",
    "summary_prompt_revoked",
    "summary_resolution_forbidden",
    "summary_result_invalid",
    "summary_revision_conflict",
    "summary_transcript_snapshot_invalid",
    "summary_transcript_too_large",
    "summary_type_not_found",
    "summary_type_retired",
    "summary_type_unavailable",
    "meeting_deleting",
    "meeting_deletion_active",
    "meeting_deleted",
    "summary_candidate_expired",
    "summary_source_revision_stale",
  ]);
  const sharingActionProblemCodes = new Set([
    "comment_permission_forbidden",
    "invalid_comment_permission",
    "grantee_not_found",
    "invalid_share_audience",
    "invitation_delivery_unavailable",
    "meeting_not_found",
    "public_share_scope_invalid",
    "share_expiry_required",
    "share_forbidden",
    "share_grant_not_found",
    "share_invitations_disabled",
    "share_not_found",
    "share_policy_blocked",
    "share_team_audience_unavailable",
  ]);

  const meetingDetailRecoveredError = () => {
    const error = new Error("meeting_detail_recovered");
    error.meetingDetailRecovered = true;
    return error;
  };

  const isMeetingDetailRecoveredError = (error) => error?.meetingDetailRecovered === true;

  const clearMeetingHistoryCache = () => {
    try {
      sessionStorage.removeItem("htmx-history-cache");
    } catch {
      // The page still blocks new history snapshots when storage is unavailable.
    }
  };

  const neutralizePrivateLocation = (neutralPath) => {
    try {
      history.replaceState(null, "", neutralPath);
    } catch {
      window.location.replace(neutralPath);
    }
  };
  clearMeetingHistoryCache();

  const plural = (value, one, few, many) => {
    const mod10 = value % 10;
    const mod100 = value % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
    return many;
  };

