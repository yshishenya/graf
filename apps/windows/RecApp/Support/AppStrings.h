#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <initializer_list>
#include <optional>
#include <string>
#include <string_view>

namespace graf::windows {

enum class AppLocale {
    Ru,
    En,
};

enum class AppLocaleMode {
    Auto,
    Manual,
};

enum class PluralForm {
    One,
    Few,
    Many,
};

struct AppLocalePreference {
    AppLocale locale = AppLocale::Ru;
    AppLocaleMode mode = AppLocaleMode::Auto;

    [[nodiscard]] bool operator==(const AppLocalePreference& other) const noexcept {
        return locale == other.locale && mode == other.mode;
    }
    [[nodiscard]] bool operator!=(const AppLocalePreference& other) const noexcept {
        return !(*this == other);
    }
};

class AppLocaleStore final {
public:
    explicit AppLocaleStore(std::filesystem::path storagePath = defaultStoragePath());

    [[nodiscard]] static std::filesystem::path defaultStoragePath();
    [[nodiscard]] AppLocalePreference preference() const noexcept { return preference_; }
    [[nodiscard]] bool hasSavedPreference() const noexcept { return loaded_; }

    void set(AppLocalePreference preference);

private:
    std::filesystem::path storagePath_;
    AppLocalePreference preference_;
    bool loaded_ = false;

    [[nodiscard]] static std::optional<AppLocalePreference> load(const std::filesystem::path& path);
    void persist() const;
};

enum class StringId : std::size_t {
    // Common / Shared Actions & Labels
    CommonCancel,
    CommonClose,
    CommonConfirm,
    CommonRetry,
    CommonBack,
    CommonSettings,
    CommonMeetings,
    CommonRecordings,
    CommonRecording,
    CommonRecordingPrefix,
    CommonAutoRecord,
    CommonMicrophone,
    CommonSystemAudio,
    CommonStartRecording,
    CommonStop,
    CommonStopRecording,
    CommonMuteMicrophone,
    CommonUnmuteMicrophone,
    CommonWaitEllipsis,
    CommonQuitGraf,
    CommonOpenGraf,
    CommonOpen,
    CommonOpenRecording,
    CommonLater,
    CommonPlay,
    CommonPause,
    CommonDeleteBoundary,

    // Recording Indicator
    IndicatorIdle,
    IndicatorCheckingReadiness,
    IndicatorReady,
    IndicatorStarting,
    IndicatorRecording,
    IndicatorPaused,
    IndicatorDegraded,
    IndicatorStopping,
    IndicatorFinalizing,
    IndicatorSavedLocal,
    IndicatorQueued,
    IndicatorUploaded,
    IndicatorBlocked,
    IndicatorFailed,
    IndicatorUnknown,
    IndicatorAccessibleStop,
    IndicatorAccessibleInactive,

    // Recording Failure Outcomes
    OutcomeMicPermissionDenied,
    OutcomeMicEndpointUnavailable,
    OutcomeRenderEndpointUnavailable,
    OutcomeFormatNormalizationUnavailable,
    OutcomeAecUnavailableRetained,
    OutcomeAecUnavailableNotRetained,
    OutcomeAacEncoderUnavailable,
    OutcomeStorageUnavailable,
    OutcomeQueueOverflow,
    OutcomeEndpointInvalidated,
    OutcomeClockDiscontinuity,
    OutcomeActiveSessionExists,
    OutcomeInterruptedRetained,
    OutcomeSaveFailed,

    // Automatic Recording Prompt & Policy
    AutoPrefAlways,
    AutoPrefAsk,
    AutoPrefNever,
    AutoPromptTitle,
    AutoPromptBody,
    AutoPromptPrimary,
    AutoPromptSecondary,
    AutoPromptRemember,

    // Windows Tray
    TrayRetryRecording,
    TrayUpcomingMeetings,
    TrayCheckForUpdates,
    TrayFocusNotification,
    TrayNoNotifications,
    TrayNotificationHistory,
    TrayTooltipMuted,
    TrayStatusUnavailable,

    // Recording Notice Cards
    NoticeWindowTitle,
    NoticeCloseButtonA11y,
    NoticeShortTitle,
    NoticeShortBody,
    NoticeShortHistory,
    NoticeShortDontShow,
    NoticeSummaryReadyHistory,
    NoticeProblemHistory,
    NoticeOpeningSuffix,

    // Meeting Reminders & Summary Notifications
    ReminderInProgress,
    ReminderInProgressWithTime,
    ReminderStartingSoon,
    ReminderStartsAt,
    ReminderAllDay,
    ReminderDefaultMeeting,
    ReminderUntitled,
    ReminderCalendarMeeting,
    ReminderOpenAndRecord,
    ReminderSettingsSignInRequired,
    ReminderSettingsSaveFailed,
    ReminderSettingsSavedLocal,
    ReminderTestTitle,
    ReminderTestBody,
    ReminderTestShown,
    ReminderTestOccupied,
    ReminderTestFailed,
    ReminderJoinBusy,
    ReminderJoinFailed,
    SummaryReadyTitle,
    SummaryDefaultMeetingTitle,
    SummaryFailedTitle,
    SummaryFailedBody,

    // App Updates
    UpdateWindowTitle,
    UpdateCheckAgainButton,
    UpdateCheckAgainA11y,
    UpdateCheckAgainHelp,
    UpdateInstallButton,
    UpdateInstallA11y,
    UpdateInstallHelp,
    UpdateOpenStoreButton,
    UpdateOpenStoreA11y,
    UpdateOpenStoreHelp,
    UpdateCancelButton,
    UpdateCancelA11y,
    UpdateCancelHelp,
    UpdateDetailFinishingPrevious,
    UpdateDetailWaitingWindows,
    UpdateDetailNoPackage,
    UpdateDetailNoAssociation,
    UpdateDetailInvalidSource,
    UpdateDetailUnsupported,
    UpdateDetailTimeout,
    UpdateDetailNoApprovedRelease,
    UpdateDetailCaptureActive,
    UpdateDetailCustodyUnhealthy,
    UpdateDetailNotReady,
    UpdateDetailRestartFailed,
    UpdateDetailStoreManaged,
    UpdateDetailIdle,
    UpdateDetailChecking,
    UpdateDetailCurrent,
    UpdateDetailAvailable,
    UpdateDetailRequired,
    UpdateDetailUnknown,
    UpdateDetailUnavailable,
    UpdateDetailError,
    UpdateDetailPreparing,
    UpdateDetailInstalling,
    UpdateDetailInstalled,
    UpdateDetailCancelled,
    UpdateDetailFallback,

    // Permission Onboarding Dialog
    PermDialogTitle,
    PermDialogBody,
    PermDialogOpenSettings,
    PermDialogCheckAgain,

    // NativeCapture Readiness, Custody, Storage & Devices
    CaptureDefaultDeviceName,
    CapturePrivacySaving,
    CapturePrivacyFailed,
    CustodyStorageUnavailable,
    CustodyCheckingState,
    CustodyDamaged,
    CustodyBlocked,
    CustodyNeedsAuth,
    CustodyWaitingSignIn,
    CustodyAccountUnconfirmed,
    CustodyQueuedChecking,
    CustodyQueuedSaved,
    CustodyAllUploaded,
    CustodyQueueEmpty,
    StorageCheckingSpace,
    StorageInsufficientSpace,
    StorageCheckFailed,
    StorageLowSpace,
    ReadinessReady,
    ReadinessSystemAudioOnly,
    ReadinessMicPermission,
    ReadinessMicUnavailable,
    ReadinessRenderUnavailable,
    ReadinessFormatUnsupported,
    ReadinessAecUnavailable,
    ReadinessStorageUnavailable,
    ReadinessAacUnavailable,
    ReadinessChecking,
    SourceSystemAudioOnlyMode,
    SourceMicUnavailable,
    SourceMicLabel,
    SourceOutputUnavailableSuffix,
    SourceSystemAudioSuffix,

    // WebView2 Local Statuses, Export Save Panel, Native Settings Bridge
    LocalStatusUnowned,
    LocalStatusCalendarDecision,
    LocalStatusCalendarReplay,
    LocalStatusPending,
    LocalStatusUploading,
    LocalStatusRetryStopped,
    LocalStatusRetryWaiting,
    LocalStatusNeedsAuth,
    LocalStatusUploaded,
    LocalStatusQuarantined,
    LocalStatusServerRejected,
    LocalStatusNeedsAdmin,
    LocalStatusBlockedLocal,
    LocalStatusNeedsReview,
    WebPaymentPopupA11y,
    NativeSettingsSaveRefused,
    NativeSettingsActionFailed,
    ExportSaveDialogTitle,
    ExportSaveMessageTitle,
    ExportSaveInvalidPath,
    ExportSaveFileExists,
    ExportSaveConflictRetry,
    ExportSaveFolderUnavailable,

    // AppMain Startup, Title Bar, Strip & Indicator
    AppStartupShellError,
    AppTrayUnavailableInitial,
    AppTrayUnavailableRefresh,
    AppCabinetUnavailableSettingsHint,
    AppStartupFailedTitle,
    AppLaunchErrorTitle,
    AppLaunchErrorUnknown,
    TitleBarBack,
    TitleBarBackTooltip,
    TitleBarForward,
    TitleBarForwardTooltip,
    TitleBarReload,
    TitleBarReloadTooltip,
    TitleBarHomeA11y,
    TitleBarHomeTooltip,
    TitleBarZoomOut,
    TitleBarZoomOutTooltip,
    TitleBarZoomReset,
    TitleBarZoomResetTooltip,
    TitleBarZoomIn,
    TitleBarZoomInTooltip,
    TitleBarRecordButton,
    TitleBarRecordTooltip,
    TitleBarRecordingOptionsA11y,
    TitleBarRecordingOptionsTooltip,
    TitleBarAttentionA11y,
    TitleBarShowWarningTooltip,
    TitleBarHideWarningA11y,
    TitleBarCapsuleDetailsA11y,
    TitleBarCapsuleDetailsHelp,
    TitleBarCapsuleStarting,
    TitleBarCapsuleSaving,
    TitleBarCapsuleSystemOnly,
    TitleBarCapsuleMicMuted,
    TitleBarCapsuleRecording,
    StripIndicatorHelp,
    StripSuffixMicLost,
    StripSuffixSystemOnly,
    StripSuffixSystemAndMic,
    IndicatorWindowTitle,
    IndicatorStartingEllipsis,
    IndicatorStopA11y,
    IndicatorOpenFailed,

    // AppMain Cabinet Fallback & Runtime Status
    FallbackSubtitle,
    FallbackLoadingMeetingsTitle,
    FallbackLoadingMeetingsDetail,
    FallbackRetryLoad,
    FallbackRetryLoadA11y,
    FallbackRetryLoadHelp,
    FallbackLocalSettings,
    FallbackInstallWebView2,
    FallbackInstallWebView2A11y,
    FallbackOpenFailedTitle,
    FallbackOpenFailedDetail,
    FallbackOpenFailedDetailWithCode,
    RuntimeUnavailable,
    RuntimeLoading,
    FallbackLoadingCabinetDetail,
    RuntimeConnecting,
    AuthReselectTitle,
    AuthSignInTitle,
    AuthReselectAction,
    AuthSignInAction,
    AuthReselectDetail,
    AuthSignInDetail,
    AuthActionHelp,
    RuntimeSigningIn,
    RuntimeUnprivileged,
    RuntimeReady,

    // AppMain Inspector Panel
    InspectorHide,
    InspectorShow,
    InspectorShowHelp,
    InspectorCaptureStatusA11y,
    InspectorCaptureStatusHelp,
    InspectorCaptureStatusPrefix,
    InspectorStartSystemAudioA11y,
    InspectorCopyDiagnostics,
    InspectorCopyDiagnosticsA11y,
    InspectorCopyDiagnosticsHelp,
    InspectorDiagnosticsCopied,
    InspectorDiagnosticsCopyFailed,
    InspectorMicPickerHeader,
    InspectorMicPickerA11y,
    InspectorMicPickerHelp,
    InspectorMicSaveFailed,
    InspectorMicDefaultWindows,
    InspectorMicSelectedUnavailable,
    InspectorPrivacyNotice,
    InspectorLevelsTitle,
    InspectorMicLevelA11y,
    InspectorSystemLevelA11y,
    InspectorAllowMicButton,
    InspectorAllowMicA11y,
    InspectorAllowMicHelp,
    InspectorAutoRecordCheckingUnavailable,
    InspectorConfigureAutoRecord,
    InspectorLocalCopiesTitle,
    InspectorLocalCopiesDetail,
    InspectorLocalQueueLoading,
    InspectorQuitAfterSaveA11y,
    InspectorAttentionA11y,
    InspectorDrainTimeout,
    InspectorSavedLocal,
    InspectorMicLostActive,
    InspectorMicMutedActive,
    InspectorActiveBoth,

    // AppMain Local Playback
    PlaybackWindowTitle,
    PlaybackChecking,
    PlaybackPlayA11y,
    PlaybackPauseA11y,
    PlaybackRetryA11y,
    PlaybackSeekA11y,
    PlaybackSeekHelp,
    PlaybackOpenBusy,
    PlaybackClosingPrevious,
    PlaybackUnavailableRetry,
    PlaybackUnavailableStopping,
    PlaybackFinished,
    PlaybackEnded,
    PlaybackPlaying,

    // AppMain Local Send, Claim & Deletion Notices / Dialogs
    LocalSendSignIn,
    LocalSendAccountUnconfirmed,
    LocalSendStateChanged,
    LocalSendSavingRequest,
    LocalSendRejected,
    LocalClaimDialogTitle,
    LocalClaimDialogBody,
    LocalClaimDialogPrimary,
    LocalDeleteBusy,
    LocalDeleteDialogTitle,
    LocalDeleteDialogBody,
    LocalDeleteDialogPrimary,
    LocalDeleteDeletingNotice,
    LocalDeleteStateChangedRefresh,
    LocalSendCommitted,
    LocalSendCommitFailed,
    LocalDeleteResultUnknown,
    LocalDeleteSaveFailed,
    LocalDeleteCompleted,
    LocalDeletePending,
    ConfirmActionClosing,
    ConfirmActionUpdating,
    ConfirmActionFailed,
    ConfirmActionCloseOtherDialog,

    // AppMain Native Settings & Auto-record Statuses
    SettingsWindowTitle,
    SettingsApplicationsHeading,
    SettingsAllAppsPicker,
    SettingsEmptyRegistry,
    SettingsAutoRecordRulesHint,
    SettingsNotificationsTitle,
    SettingsNotificationsDetail,
    SettingsToggleReminders,
    SettingsToggleShowTitles,
    SettingsToggleShowShort,
    SettingsToggleShowSummary,
    SettingsToggleSound,
    SettingsToggleQuiet,
    SettingsWhenToRemind,
    SettingsOffsetAtStart,
    SettingsOffsetOneMinute,
    SettingsOffsetFiveMinutes,
    SettingsTestNotification,
    SettingsWindowsPermissionsTitle,
    SettingsOpenMicPrivacy,
    SettingsOpenSoundSettings,
    SettingsOpenAccountInCabinet,
    SettingsOpenAccountA11y,
    SettingsCabinetNotReady,
    SettingsAudioFooterNote,
    SettingsNotChangedUpdating,
    SettingsAccountChanged,
    SettingsConfirmFailed,
    SettingsPickerMixedPlaceholder,
    SettingsAutoRecordPickerA11y,
    SettingsUnavailableUpdating,
    SettingsNotificationRequestUnsupported,
    SettingsUnknownPage,
    SettingsUnknownAction,
    SettingsUnknownAutoRule,
    SettingsAppNotInCatalog,
    SettingsAutoSaveFailed,
    SettingsMicUnavailable,
    SettingsMicLockedWhileRecording,
    SettingsMicDeviceMissing,
    SettingsMicUnavailableNote,
    SettingsMicSaveFailed,
    AutoRecordNoRegistry,
    AutoRecordMeetingDetected,
    AutoRecordActiveHint,
    AutoRecordWaiting,
    AutoRecordPausedReadiness,
    AutoRecordDetectionFailed,
    AutoRecordSaveErrorSuffix,
    AutoPromptShowFailed,

    // AppMain Quit Confirmation, Problem Recording & Calendar Dialogs
    QuitRecordingTitle,
    QuitRecordingBody,
    QuitRecordingPrimary,
    QuitRecordingContinue,
    ProblemCardBody,
    SelectedRecordingDeleteStateChanged,
    SelectedRecordingLocalUnavailable,
    SelectedRecordingCheckingStatus,
    SelectedRecordingTitle,
    SelectedRecordingTitleWithDetail,
    SelectedRecordingDeleteLocalButton,
    SelectedRecordingDeleteLocalA11y,
    SelectedRecordingDeleteLocalTooltip,
    SelectedRecordingDeleteUpdateFailed,
    CalendarDialogRetryTitle,
    CalendarDialogAppFailedTitle,
    CalendarDialogRetryBody,
    CalendarDialogBrowserBody,
    CalendarDialogRetryPrimary,
    CalendarDialogOpenBrowserPrimary,
    ReminderActionMeetingChanged,
    ReminderActionVerifyFailed,

    // Plural Forms
    PluralSecondsOne,
    PluralSecondsFew,
    PluralSecondsMany,
    PluralRecordingsOne,
    PluralRecordingsFew,
    PluralRecordingsMany,
    PluralMinutesOne,
    PluralMinutesFew,
    PluralMinutesMany,

    // Local Audio Export Notices
    LocalExportSaved,
    LocalExportSavedNamed,
    LocalExportInvalidPackage,
    LocalExportNameConflict,
    LocalExportUnavailableLocation,
    LocalExportFailed,
    LocalExportChoosePathFailed,
    LocalExportStateChanged,
    LocalExportSaving,
    LocalExportUnavailableBusy,
    LocalExportDialogOpenFailed,

    // Floating Recording Pill & Mute Notices
    PillWindowTitle,
    PillMicUnavailable,
    PillTooltipPausedRecordingOnly,
    PillTooltipPausedExternalConflict,
    PillTooltipPausedSystemAudio,
    PillTooltipPausedEverywhere,
    PillTooltipDegraded,
    PillTooltipRecording,
    PillMenuMicMutedElapsed,
    PillMenuRecordingElapsed,
    PillMenuScopeRecordingOnly,
    PillMenuScopeExternalConflict,
    PillMenuScopeSystemAudio,
    PillMenuScopeEverywhere,
    PillMenuResetPosition,
    PillMenuHideForSession,
    PillNoticeExternalUnmuteTitle,
    PillNoticeExternalUnmuteBody,
    PillNoticeMicSwitchedTitle,
    PillNoticeMicSwitchedBody,
    PillNoticeUnmuteFailedTitle,
    PillNoticeUnmuteFailedBody,
    PillNoticeMuteFailedTitle,
    PillNoticeMuteFailedStateBody,
    PillNoticeMuteFailedPauseBody,
    PillNoticeMicUnmutedTitle,
    PillNoticeMicUnmutedBody,
    PillNoticeMicStillMutedSystemTitle,
    PillNoticeMicStillMutedSystemBody,
    PillNoticeMicMutedEverywhereTitle,
    PillNoticeMicMutedEverywhereBody,
    PillNoticeMicMutedSyncedTitle,
    PillNoticeMicMutedSyncedBody,
    PillNoticeMicMutedRecordingOnlyTitle,
    PillNoticeMicMutedRecordingOnlyBody,
    FirstRecordingMuteHint,
    FirstHideTrayTitle,
    FirstHideTrayBody,

    // Windows Permission Companion
    CompanionWindowTitle,
    CompanionOpenSettingsButton,
    CompanionDismissButton,
    CompanionBadgeDone,
    CompanionBadgeHelper,
    CompanionTitleGranted,
    CompanionTitleEnableApp,
    CompanionBodyGranted,
    CompanionBodyWaiting,

    // Windows Onboarding & Browser Auth
    OnboardingWebView2MissingTitle,
    OnboardingWebView2MissingDetail,
    OnboardingWebView2DownloadAction,
    OnboardingCabinetLoadFailedDetail,
    OnboardingMicrophoneGuide,
    OnboardingStep1Of3,
    OnboardingStep2Of3,
    OnboardingStep3Of3,
    OnboardingTitleSoundCheck,
    OnboardingTitleMicAccess,
    OnboardingSubtitleSoundCheck,
    OnboardingSubtitleMicAccess,
    OnboardingMicReady,
    OnboardingMicEnableHint,
    OnboardingTestSoundButton,
    OnboardingSystemOnlyToggle,
    OnboardingSpeakFewWords,
    OnboardingSoundWorking,
    OnboardingSystemAudioWorksDefault,
    OnboardingRecordingModeHeader,
    OnboardingModeAskDefault,
    OnboardingModeAuto,
    OnboardingModeManual,
    OnboardingAutoStartToggle,
    OnboardingStartupDisabledUser,
    OnboardingStartupDisabledPolicy,
    OnboardingStartupEnableInTaskManager,
    OnboardingTitleWorkflow,
    OnboardingSubtitleWorkflow,
    OnboardingTitleCalendar,
    OnboardingSubtitleCalendar,
    OnboardingConnectCalendarButton,
    OnboardingTrialNote,
    OnboardingOpenDemoButton,
    OnboardingNextButton,
    OnboardingFinishButton,
    DesktopAuthPrepareFailed,
    DesktopAuthClickBrowserFirst,
    DesktopAuthEnterSixDigits,
    DesktopAuthSendCodeFailed,
    DesktopAuthConfirmFailed,
    DesktopAuthInvalidParams,
    DesktopAuthInvalidCodeFormat,
    DesktopAuthServerUnreachable,
    DesktopAuthTooManyAttempts,
    DesktopAuthCodeExpired,
    DesktopAuthNoSessionConfirmation,

    // Telemetry & Browser Extension Settings
    SettingsTelemetryTitle,
    SettingsTelemetryToggle,
    SettingsTelemetrySaveError,
    SettingsTelemetryDetail,
    SettingsBrowserBridgeTitle,
    SettingsBrowserBridgeDesc,
    SettingsBrowserBridgeRefresh,
    BrowserBridgeNoBrowsers,
    BrowserBridgeWaitingStoreIds,
    BrowserBridgeConfiguredCount,
    BrowserBridgeHelperMissing,
    BrowserBridgeHelperCopyFailed,
    BrowserBridgeChromiumManifestFailed,
    BrowserBridgeFirefoxManifestFailed,

    // MCP AI Agent Connectors
    AgentCatalogOpened,
    AgentBrowserOpenFailed,
    AgentIdeOpened,
    AgentIdeOpenFailed,
    AgentAppNotFoundComputer,
    AgentAnotherConnectionBusy,
    AgentConnectionCancelled,
    AgentCliAddFailed,
    AgentLoginTimedOut,
    AgentLoginFailed,
    AgentCliConnected,
    AgentCliConfiguredFollowup,
    AgentJsonUpdateFailed,
    AgentJsonUpdatedRestart,
    AgentUnknownApp,
    AgentAppNotFoundShort,
    AgentLocalConfigRemoved,
    AgentLocalConfigRemoveFailed,
    AgentJsonRemoved,
    AgentJsonRemoveFailed,
    AgentLocalCleanupNotNeeded,
    AgentConnectorsUnavailable,
    AgentDetectFailed,
    AgentAnotherConnectionWait,

    Count,
};

namespace AppStrings {

// Maximum characters in Win32 NOTIFYICONDATAW::szTip excluding the NUL terminator.
inline constexpr std::size_t kTrayTooltipCapacity = 128;
inline constexpr std::size_t kTrayTooltipMaxChars = kTrayTooltipCapacity - 1;

void SetLocale(AppLocale locale) noexcept;
[[nodiscard]] AppLocale GetLocale() noexcept;

void SetLocaleMode(AppLocaleMode mode) noexcept;
[[nodiscard]] AppLocaleMode GetLocaleMode() noexcept;

void Initialize(const AppLocaleStore& store) noexcept;

[[nodiscard]] AppLocale ResolveSystemLocale(std::wstring_view tag) noexcept;
[[nodiscard]] AppLocale ResolveSystemLocale(std::string_view tag) noexcept;
[[nodiscard]] AppLocale DetectSystemLocale() noexcept;

[[nodiscard]] std::optional<AppLocale> ParseExplicitLocale(std::string_view tag) noexcept;
[[nodiscard]] std::optional<AppLocale> ParseExplicitLocale(std::wstring_view tag) noexcept;
[[nodiscard]] std::optional<AppLocaleMode> ParseLocaleMode(std::string_view token) noexcept;

[[nodiscard]] std::wstring_view LocaleTag(AppLocale locale) noexcept;
[[nodiscard]] std::string_view LocaleTagUtf8(AppLocale locale) noexcept;
[[nodiscard]] std::string_view LanguageCodeUtf8(AppLocale locale) noexcept;
[[nodiscard]] std::string_view LocaleModeToken(AppLocaleMode mode) noexcept;

[[nodiscard]] std::wstring_view EffectiveLocaleTag() noexcept;
[[nodiscard]] std::string_view EffectiveLocaleTagUtf8() noexcept;

[[nodiscard]] std::wstring_view Text(StringId id) noexcept;
[[nodiscard]] std::wstring_view Text(StringId id, AppLocale locale) noexcept;
[[nodiscard]] std::string_view TextUtf8(StringId id) noexcept;
[[nodiscard]] std::string_view TextUtf8(StringId id, AppLocale locale) noexcept;

[[nodiscard]] std::wstring Format(StringId id, std::initializer_list<std::wstring_view> args);
[[nodiscard]] std::wstring Format(StringId id, AppLocale locale, std::initializer_list<std::wstring_view> args);
[[nodiscard]] std::string FormatUtf8(StringId id, std::initializer_list<std::string_view> args);
[[nodiscard]] std::string FormatUtf8(StringId id, AppLocale locale, std::initializer_list<std::string_view> args);

[[nodiscard]] PluralForm PluralCategory(std::uint64_t count, AppLocale locale = GetLocale()) noexcept;
[[nodiscard]] std::wstring Plural(std::uint64_t count, StringId one, StringId few, StringId many);
[[nodiscard]] std::wstring Plural(std::uint64_t count, AppLocale locale, StringId one, StringId few, StringId many);
[[nodiscard]] std::string PluralUtf8(std::uint64_t count, StringId one, StringId few, StringId many);
[[nodiscard]] std::string PluralUtf8(std::uint64_t count, AppLocale locale, StringId one, StringId few, StringId many);

[[nodiscard]] std::wstring FormatTrayTooltip(std::wstring_view status, AppLocale locale = GetLocale());

struct ScopedLocale final {
    AppLocale previousLocale;
    AppLocaleMode previousMode;

    explicit ScopedLocale(AppLocale locale, AppLocaleMode mode = AppLocaleMode::Manual) noexcept
        : previousLocale(GetLocale()), previousMode(GetLocaleMode()) {
        SetLocale(locale);
        SetLocaleMode(mode);
    }

    ~ScopedLocale() {
        SetLocale(previousLocale);
        SetLocaleMode(previousMode);
    }

    ScopedLocale(const ScopedLocale&) = delete;
    ScopedLocale& operator=(const ScopedLocale&) = delete;
};

} // namespace AppStrings

} // namespace graf::windows
