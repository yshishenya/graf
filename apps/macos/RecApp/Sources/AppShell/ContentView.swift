import AppKit
import AVFoundation
import Combine
import Network
import SwiftUI
import TwoBrainRecShared
import UniformTypeIdentifiers

@MainActor
struct ContentView: View {
    private let meetingDetectionRegistryRefreshIntervalNanoseconds: UInt64 = 3_600_000_000_000
    // Вопрос о записи показывается той же карточкой, что и остальные полезные
    // уведомления; отдельного плавающего окна для него нет.

    @ObservedObject private var appUpdateController: AppUpdateController
    @State private var captureController = CaptureSessionController()
    @State private var localRecordingWriter = LocalRecordingWriter()
    @State private var systemAudioCaptureService = SystemAudioCaptureService(
        runtimeStartFailureLogger: { detail in
            AppLog.writeRaw(event: "system_audio.runtime_start_failed", detail: detail)
        },
        diagnosticLogger: AppLog.writeCaptureTiming
    )
    @State private var microphoneCaptureService = MicrophoneCaptureService()
    @State private var systemAudioPermissionAuthorizer = CoreGraphicsSystemAudioPermissionAuthorizer()
    @State private var systemAudioPermissionGate = SystemAudioPermissionGate()
    @State private var captureScopeApprovalService = CaptureScopeApprovalService()
    @State private var meetingMuteTruthService = MeetingMuteTruthService()
    @State private var captureSession: CaptureSession?
    @State private var recordingBlocker: RecordingBlockerPresentation?
    @State private var localFootprintProvider: LocalRecordingFootprintProvider?
    @State private var localFootprintRisk: LocalBufferRiskState = .mustDegradeOrStop
    @State private var localFootprintMeasuredAt: Date?
    @State private var storageWarning: String?
    @State private var recordingEvidenceEvents: [RecordingEvidenceEvent] = []
    @State private var localRecordingManifest: LocalRecordingManifest?
    @State private var selectedRecordingMicrophoneDeviceId: String?
    @State private var recordingMicrophoneInputs: [PhysicalAudioDevice] = []
    @State private var microphoneInputsGeneration = 0
    private let interfacePreferences = InterfacePreferencesStore()
    @State private var recordingMicrophoneSelection: RecordingMicrophoneSelection?
    @State private var activeMicrophoneSampleSource: AppOwnedMicrophoneSampleSource?
    @State private var desktopUploadQueueService = DesktopUploadQueueService()
    @State private var deletionSyncInProgress = false
    @State private var recordingDeletionOperations: [RecordingDeletionOperation] = []
    @State private var uploadQueueItems: [DesktopUploadQueueItem] = []
    @ObservedObject private var userTimeContext = DesktopUserTimeContext.shared
    @State private var localRecordingRows: [EmbeddedCabinetLocalRecordingRow] = []
    @State private var localCacheEvictionScheduler: LocalCacheEvictionScheduler?
    @State private var desktopCalendarReminderService = DesktopCalendarReminderService()
    @State private var desktopCalendarPrompt: DesktopCalendarPrompt?
    @State private var desktopCalendarJoinInProgress = false
    @State private var desktopCalendarPendingPromptID: String?
    @State private var desktopCalendarPendingGeneration: UInt64?
    @State private var desktopCalendarPendingSince: Date?
    @State private var desktopCalendarJoinFailedID: String?
    @State private var desktopCalendarJoinFailedAt: Date?
    @State private var desktopCalendarJoinFailedGeneration: UInt64?
    @State private var desktopCalendarRefreshInProgress = false
    @State private var activeCalendarContextEventId: String?
    @State private var activeCalendarMatchAttemptId: String?
    @State private var activeCalendarMatchLocalRecordingId: String?
    @State private var meetingDetectionSettingsStore = MeetingDetectionSettingsStore()
    @State private var meetingDetectionSettings = MeetingDetectionSettings()
    @State private var openingSettings: String?
    @State private var meetingDetectionRegistryStore: MeetingTargetRegistryStore?
    @State private var meetingDetectionRegistry: MeetingTargetRegistryDocument?
    @State private var meetingDetectionRegistryRequiresRemoteRefresh = false
    @State private var meetingDetectionRegistryAuthRejected = false
    @State private var meetingDetectionRegistryRefreshRevision = 0
    @State private var meetingDetectionRegistryRefreshInProgress = false
    @State private var meetingDetectionRegistryRefreshFollowUpRequested = false
    @State private var meetingDetectionDetector = MacOSMeetingActivityDetector()
    @State private var meetingDetectionSignalFusion = MacOSMeetingSignalFusion()
    @State private var meetingDetectionExtensionBridge = MacOSBrowserExtensionBridge()
    @State private var activeMeetingDetectionProviderFamily: String?
    @State private var activeMeetingDetectionTitle: ExtractedMeetingTitle?
    @State private var activeMeetingDetectionFusedBundles: Set<String> = []
    @State private var dismissedFusedCandidateKeys: Set<String> = []
    @State private var reportedHeuristicCandidateKeys: Set<String> = []
    @State private var fusionEvaluationInProgress = false
    @State private var activeRecordingDirectoryID: String?
    @State private var meetingDetectionRollupStore = MeetingDetectionTelemetryRollupStore()
    @State private var meetingDetectionTelemetryUploader: MeetingDetectionTelemetryUploader?
    @State private var meetingDetectionLogStream: MacOSAudioOwnershipLogStream?
    @State private var meetingDetectionTask: Task<Void, Never>?
    @State private var meetingDetectionAdvanceTask: Task<Void, Never>?
    @State private var meetingDetectionStatus = MeetingDetectionStatus.notStarted
    @State private var meetingDetectionPrompt: MeetingDetectionPrompt?
    @State private var meetingDetectionPromptToken: UUID?
    @State private var meetingDetectionPromptRememberChoice = false
    @State private var recordingMetersModel = RecordingMetersModel()
    private var liveRecordingLevels: LiveRecordingLevels {
        get { recordingMetersModel.levels }
        nonmutating set { recordingMetersModel.levels = newValue }
    }
    @State private var localRecordingActive = false
    @State private var levelsPollInProgress = false
    @State private var microphonePrivacyTransitionInProgress = false
    @State private var microphoneMuteScope: MicrophoneMuteScope = .none
    @State private var pendingExternalMuteRequest: (shouldMute: Bool, origin: MicrophoneMuteOrigin)?
    @State private var floatingPillNotice: FloatingPillNotice?
    @State private var floatingPillNoticeSequence: UInt64 = 0
    @State private var uploadQueueRefreshInProgress = false
    @State private var uploadQueueRefreshRequested = false
    @State private var uploadQueueFollowUpScheduled = false
    @State private var uploadQueueNetworkMonitor: NWPathMonitor?
    @State private var uploadQueueNetworkWasSatisfied = false
    @State private var terminationCleanupInProgress = false
    @State private var appIsActive = true
    @State private var recordingStartInProgress = false
    @State private var recordingStopInProgress = false
    @State private var meetingDetectionTriggerInProgress = false
    @State private var activeMeetingDetectionBundleID: String?
    @State private var pendingMeetingDetectionStopBundleID: String?
    @State private var manuallyStoppedMeetingDetectionBundleID: String?
    @State private var lastMeetingDetectionEvidenceAt: Date?
    @State private var desktopCabinetConfiguration = DesktopCabinetConfiguration.configuredFromEnvironment()
    @State private var desktopCabinetState: DesktopCabinetState = DesktopCabinetConfiguration.configuredFromEnvironment() == nil ? .notConfigured : .loading
    @State private var selectedCabinetRoute: URL?
    @State private var cabinetReloadToken = UUID()
    @State private var activationReporter = ProductActivationAnalyticsReporter.configured()
    @State private var attributionHandoffs = ProductAttributionHandoffStore()
    @State private var permissionOnboardingStatus = DesktopPermissionOnboardingStatus.unknown
    @AppStorage("permissionOnboarding.active") private var permissionOnboardingPresented = false
    @AppStorage("onboarding.firstRunCompleted.v1") private var firstRunOnboardingCompleted = false
    @AppStorage("onboarding.firstRunDeferred.v1") private var firstRunOnboardingDeferred = false
    @AppStorage("onboarding.firstRunStep.v1") private var firstRunOnboardingStepRaw = 0
    @AppStorage("onboarding.soundTestPendingAfterRestart.v1") private var soundTestPendingAfterRestart = false
    @AppStorage("onboarding.firstRecordingHintSeen.v1") private var firstRecordingHintSeen = false
    @State private var firstRunWizardPresented = false
    @State private var firstRunWizardPreviewMode = false
    @State private var firstRunWizardPreviewStep: DesktopOnboardingWizardStep = .sound
    @StateObject private var launchAtLoginController = LaunchAtLoginController()
    @StateObject private var onboardingSoundTest = OnboardingSoundTestService()
    @State private var permissionLivePollTask: Task<Void, Never>?
    @State private var permissionOnboardingRequestInProgress = false
    @State private var permissionRecoverySuggested = false
    @AppStorage("permissionOnboarding.microphoneAttempted") private var microphonePermissionAttempted = false
    @AppStorage("permissionOnboarding.systemAudioAttempted") private var systemAudioPermissionAttempted = false
    @State private var permissionSettingsError: String?
    @State private var permissionFunctionalProbeInProgress = false
    @State private var localFootprintRefreshCount = 0
    @State private var localRecordingRowsGeneration: UInt64 = 0

    let workspaceZoom: WorkspaceZoomPreference

    init(
        appUpdateController: AppUpdateController,
        workspaceZoom: WorkspaceZoomPreference
    ) {
        _appUpdateController = ObservedObject(wrappedValue: appUpdateController)
        self.workspaceZoom = workspaceZoom
    }

    private var cabinetSettingsVisible: Bool {
        guard let configuration = desktopCabinetConfiguration, let url = selectedCabinetRoute else { return false }
        let route = DesktopCabinetRoutePolicy(baseURL: configuration.baseURL).decision(for: url)
        return route.decision == .allow && [.settings, .calendarSettings, .meetingDetectionSettings, .billing].contains(route.route.kind)
    }

    private var isCabinetAuthRoute: Bool {
        guard let configuration = desktopCabinetConfiguration, let url = selectedCabinetRoute else { return false }
        let route = DesktopCabinetRoutePolicy(baseURL: configuration.baseURL).decision(for: url)
        return route.decision == .allow && [.authLogin, .authSignup, .authProvider, .authCallback].contains(route.route.kind)
    }

    private var shouldHideInspectorForAuth: Bool {
        isCabinetAuthRoute && captureSession == nil && uploadQueueItems.isEmpty
    }

    private var isOnboardingOverlayVisible: Bool {
        permissionOnboardingPresented || firstRunWizardPresented
    }

    private var meetingsShell: some View {
        DesktopMeetingShellView(
            session: captureSession,
            uploadQueueItems: uploadQueueItems,
            cabinetConfigured: desktopCabinetConfiguration != nil,
            cabinetState: desktopCabinetState,
            isSettingsSurface: cabinetSettingsVisible,
            hideInspectorForAuth: shouldHideInspectorForAuth,
            startRecordingAvailable: CaptureControlView.shouldShowDirectRecordButton(
                for: captureSession,
                calendarPrompt: desktopCalendarPrompt
            ) && !recordingStartInProgress && !recordingStopInProgress,
            recordingTransitionInProgress: recordingStartInProgress || recordingStopInProgress,
            hasActionableCaptureProblem: CaptureControlView.hasActionableProblem(
                blockedReason: recordingBlocker
            ) || !effectivePermissionOnboardingStatus.isReady || desktopCalendarPrompt?.kind == .record,
            showsAppUpdateBadge: appUpdateController.presentation.showsSidebarBadge,
            onStartRecording: {
                Task { await startManualRecording() }
            },
            onStopRecording: {
                Task { await stopManualRecording() }
            },
            onPauseRecording: {
                Task { await pauseManualRecording() }
            },
            onResumeRecording: {
                Task { await resumeManualRecording() }
            },
            onOpenSettings: {
                (NSApp.delegate as? AppLifecycleDelegate)?.openSettings(nil)
            },
            onCheckForUpdates: {
                (NSApp.delegate as? AppLifecycleDelegate)?.checkForUpdates(nil)
            },
            onRefreshLocalCacheStatus: {
                await localCacheStatus()
            },
            onSetAutoEvictionEnabled: { enabled in
                setLocalCacheAutoEvictionEnabled(enabled)
            },
            onFreeLocalSpace: { itemID in
                await cleanupLocalTranscription(itemID: itemID)
            },
            onProbeLocalCacheCleanupAvailability: { items in
                await probeLocalCacheCleanupAvailability(items: items)
            },
            initialInspectorExpanded: interfacePreferences.inspectorExpanded,
            onInspectorExpandedChange: { value in
                interfacePreferences.saveInspectorExpanded(value)
            }
        ) {
            CaptureControlView(
                session: captureSession,
                blockedReason: recordingBlocker,
                localRecordingStatus: localRecordingPresentation,
                muteTruthWarning: meetingMuteTruthWarningText,
                storageWarning: storageWarning,
                recordingMicrophoneSelection: recordingMicrophoneSelection,
                recordingMicrophoneInputs: recordingMicrophoneInputs,
                selectedRecordingMicrophoneDeviceId: selectedRecordingMicrophoneDeviceId,
                calendarPrompt: desktopCalendarPrompt,
                meetingDetectionStatus: meetingDetectionStatus,
                readinessStatus: effectivePermissionOnboardingStatus,
                metersModel: recordingMetersModel,
                recordDisabled: recordingStartInProgress || recordingStopInProgress || (permissionOperationInProgress && effectivePermissionOnboardingStatus.isReady),
                stopDisabled: recordingStartInProgress || recordingStopInProgress,
                pauseDisabled: recordingStartInProgress || recordingStopInProgress,
                onRecord: {
                    Task { await startManualRecording() }
                },
                onStop: {
                    Task { await stopManualRecording() }
                },
                onPause: {
                    Task { await pauseManualRecording() }
                },
                onResume: {
                    Task { await resumeManualRecording() }
                },
                onSelectRecordingMicrophone: { inputDeviceId in
                    selectedRecordingMicrophoneDeviceId = inputDeviceId
                    interfacePreferences.saveSelectedMicrophoneDeviceID(inputDeviceId)
                    let selection = microphoneCaptureService.resolveRecordingMicrophoneSelection(
                        selectedInputDeviceId: inputDeviceId
                    )
                    recordingMicrophoneSelection = selection
                    if !selection.isAccepted, selection.rejectionReason == .deviceUnavailable {
                        interfacePreferences.saveSelectedMicrophoneDeviceID(nil)
                    }
                },
                onCalendarPromptPrimary: { prompt in
                    handleCalendarPromptPrimary(prompt)
                },
                onCalendarPromptDismiss: { prompt in
                    dismissCalendarPrompt(prompt)
                },
                onMeetingDetectionSettings: {
                    (NSApp.delegate as? AppLifecycleDelegate)?.openLocalRecordingSettings()
                },
                onPermissionRecovery: {
                    presentPermissionSetup()
                }
            )
            .accessibilitySortPriority(2)
            .accessibilityIdentifier(DesktopCabinetAccessibilityIdentifier.captureRegion)
        } meetingsWorkspace: {
            DesktopCabinetWorkspaceView(
                configuration: desktopCabinetConfiguration,
                initialRoute: selectedCabinetRoute,
                currentRoute: $selectedCabinetRoute,
                cabinetState: $desktopCabinetState,
                reloadToken: cabinetReloadToken,
                workspaceZoom: workspaceZoom,
                navigationEventLogger: { event, detail in
                    AppLog.writeRaw(event: event, detail: detail)
                },
                showsAppUpdateBadge: appUpdateController.presentation.showsSidebarBadge,
                onCheckForUpdates: {
                    (NSApp.delegate as? AppLifecycleDelegate)?.checkForUpdates(nil)
                },
                onOpenMeetingDetectionSettings: {
                    (NSApp.delegate as? AppLifecycleDelegate)?.openLocalRecordingSettings()
                },
                localRecordingRows: localRecordingRows,
                deletionOperations: recordingDeletionOperations,
                recoveryRequired: uploadQueueItems.contains { !$0.lifecycleAccessAvailable },
                onLocalRecordingAction: { action, itemId in
                    handleLocalRecordingAction(action, itemId: itemId)
                },
                onVisibleRecordings: { ids in desktopUploadQueueService.setVisibleRecordingItemIDs(ids) },
                onDeleteRecordings: { selection in await deleteRecordingSelection(selection) }
            )
        }
    }

    private var contentBase: some View {
        meetingsShell
        .opacity(isOnboardingOverlayVisible ? 0 : 1)
        .disabled(isOnboardingOverlayVisible)
        .allowsHitTesting(!isOnboardingOverlayVisible)
        .accessibilityHidden(isOnboardingOverlayVisible)
        .overlay {
            if firstRunWizardPresented {
                DesktopFirstRunOnboardingView(
                    step: Binding(
                        get: {
                            firstRunWizardPreviewMode
                                ? firstRunWizardPreviewStep
                                : (DesktopOnboardingWizardStep(rawValue: firstRunOnboardingStepRaw) ?? .sound)
                        },
                        set: { newStep in
                            if firstRunWizardPreviewMode {
                                firstRunWizardPreviewStep = newStep
                            } else {
                                firstRunOnboardingStepRaw = newStep.rawValue
                            }
                        }
                    ),
                    permissionStatus: effectivePermissionOnboardingStatus,
                    applicationName: currentApplicationDisplayName,
                    isRequestingPermission: permissionOperationInProgress,
                    isCheckingPermission: permissionFunctionalProbeInProgress,
                    recoverySuggested: permissionRecoverySuggested,
                    restartAvailable: !protectedUpdateWork.isProtected,
                    microphoneAttempted: microphonePermissionAttempted,
                    systemAudioAttempted: systemAudioPermissionAttempted,
                    settingsError: permissionSettingsError,
                    hasConnectedCalendar: desktopCalendarPrompt != nil,
                    microphoneInputs: recordingMicrophoneInputs,
                    selectedMicrophoneDeviceId: selectedRecordingMicrophoneDeviceId,
                    systemAudioAuthorizer: systemAudioPermissionAuthorizer,
                    previewAllSteps: firstRunWizardPreviewMode,
                    launchAtLogin: launchAtLoginController,
                    soundTest: onboardingSoundTest,
                    onSelectMicrophone: { inputDeviceId in
                        selectedRecordingMicrophoneDeviceId = inputDeviceId
                        interfacePreferences.saveSelectedMicrophoneDeviceID(inputDeviceId)
                        recordingMicrophoneSelection = microphoneCaptureService.resolveRecordingMicrophoneSelection(
                            selectedInputDeviceId: inputDeviceId
                        )
                    },
                    onRequestMicrophone: {
                        Task { await requestStartupMicrophonePermission() }
                    },
                    onRequestSystemAudio: {
                        Task { await requestStartupSystemAudioPermission() }
                    },
                    onOpenMicrophoneSettings: {
                        openPermissionSettings(DesktopPermissionOnboardingSettings.microphoneURL, step: .microphone)
                    },
                    onOpenSystemAudioSettings: {
                        openPermissionSettings(DesktopPermissionOnboardingSettings.screenAndSystemAudioURL, step: .systemAudio)
                    },
                    onRefreshPermissions: {
                        refreshPermissionOnboarding(reason: "wizard_permission_recheck")
                        Task { await refreshPermissionOnboardingWithFunctionalProbe(reason: "wizard_permission_recheck") }
                    },
                    onRestart: {
                        firstRunOnboardingStepRaw = DesktopOnboardingWizardStep.sound.rawValue
                        soundTestPendingAfterRestart = true
                        stopPermissionLivePolling()
                        DesktopPermissionCompanionController.shared.dismiss()
                        restartGRAFAfterPermissionChange()
                    },
                    onApplyAutoRecordPreset: { preset in
                        applyOnboardingAutoRecordPreset(preset)
                    },
                    onOpenCalendarSettings: {
                        stopPermissionLivePolling()
                        DesktopPermissionCompanionController.shared.dismiss()
                        soundTestPendingAfterRestart = false
                        if let baseURL = desktopCabinetConfiguration?.baseURL {
                            selectedCabinetRoute = baseURL.appendingPathComponent("desktop/settings/integrations/calendar")
                            firstRunWizardPresented = false
                            firstRunWizardPreviewMode = false
                            firstRunOnboardingCompleted = true
                        }
                    },
                    onOpenDemoMeeting: {
                        stopPermissionLivePolling()
                        DesktopPermissionCompanionController.shared.dismiss()
                        soundTestPendingAfterRestart = false
                        firstRunOnboardingCompleted = true
                        firstRunWizardPresented = false
                        firstRunWizardPreviewMode = false
                        if let baseURL = desktopCabinetConfiguration?.baseURL {
                            selectedCabinetRoute = baseURL.appendingPathComponent("desktop/meetings/demo")
                        }
                    },
                    onFinish: {
                        stopPermissionLivePolling()
                        DesktopPermissionCompanionController.shared.dismiss()
                        soundTestPendingAfterRestart = false
                        firstRunOnboardingCompleted = true
                        firstRunWizardPresented = false
                        firstRunWizardPreviewMode = false
                    },
                    onDefer: {
                        stopPermissionLivePolling()
                        DesktopPermissionCompanionController.shared.dismiss()
                        if !firstRunWizardPreviewMode {
                            soundTestPendingAfterRestart = false
                            firstRunOnboardingDeferred = true
                        }
                        firstRunWizardPresented = false
                        firstRunWizardPreviewMode = false
                    }
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(DesktopDesignTokens.background)
            } else if permissionOnboardingPresented {
                DesktopPermissionOnboardingView(
                    status: effectivePermissionOnboardingStatus,
                    applicationName: currentApplicationDisplayName,
                    isRequesting: permissionOperationInProgress,
                    isChecking: permissionFunctionalProbeInProgress,
                    recoverySuggested: permissionRecoverySuggested,
                    restartAvailable: !protectedUpdateWork.isProtected,
                    microphoneAttempted: microphonePermissionAttempted,
                    systemAudioAttempted: systemAudioPermissionAttempted,
                    settingsError: permissionSettingsError,
                    onRequestMicrophone: {
                        Task { await requestStartupMicrophonePermission() }
                    },
                    onRequestSystemAudio: {
                        Task { await requestStartupSystemAudioPermission() }
                    },
                    onOpenMicrophoneSettings: {
                        openPermissionSettings(DesktopPermissionOnboardingSettings.microphoneURL, step: .microphone)
                    },
                    onOpenSystemAudioSettings: {
                        openPermissionSettings(DesktopPermissionOnboardingSettings.screenAndSystemAudioURL, step: .systemAudio)
                    },
                    onRefresh: {
                        refreshPermissionOnboarding(reason: "permission_settings_recheck")
                        Task { await refreshPermissionOnboardingWithFunctionalProbe(reason: "permission_settings_recheck") }
                    },
                    onDismiss: {
                        permissionOnboardingPresented = false
                        stopPermissionLivePolling()
                        DesktopPermissionCompanionController.shared.dismiss()
                    },
                    onFinish: {
                        guard effectivePermissionOnboardingStatus.isReady else { return }
                        permissionOnboardingPresented = false
                        stopPermissionLivePolling()
                        DesktopPermissionCompanionController.shared.dismiss()
                    },
                    onRestart: {
                        restartGRAFAfterPermissionChange()
                    }
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(nsColor: .windowBackgroundColor))
                .onAppear {
                    NSApp.keyWindow?.makeFirstResponder(nil)
                    AppLog.writeRaw(
                        event: "desktop.permission_setup_presented",
                        detail: "mode=page modal=\(NSApp.modalWindow != nil) sheets=\(NSApp.windows.filter { $0.isSheet }.count)"
                    )
                }
            }
        }
        .safeAreaInset(edge: .top, spacing: 0) {
            AppUpdateNotice(presentation: appUpdateController.presentation,
                            isActionEnabled: appUpdateController.isManualCheckActionEnabled) {
                (NSApp.delegate as? AppLifecycleDelegate)?.checkForUpdates(nil)
            }
        }
    }

    var body: some View {
        activationLifecycleView
    }

    private var activationLifecycleView: some View {
        backgroundLifecycleView
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didResignActiveNotification)) { _ in
            appIsActive = false
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            appIsActive = true
            if !permissionOnboardingRequestInProgress {
                DesktopPermissionCompanionController.shared.dismiss()
                stopPermissionLivePolling()
            }
            microphoneCaptureService.invalidateAvailableRecordingMicrophoneInputs()
            Task { await refreshRecordingMicrophoneInputs() }
            Task { await refreshLocalFootprintRisk(force: true) }
            refreshPermissionOnboarding(reason: "app_became_active")
            Task { await refreshPermissionOnboardingWithFunctionalProbe(reason: "app_became_active") }
            Task { await synchronizeRecordingDeletions() }
            refreshUploadQueueAndProcess(reason: "app_became_active")
            Task { await refreshCalendarReminder(reason: "app_became_active") }
            Task { await refreshMeetingDetectionRegistry(reason: "app_became_active") }
        }
        .onReceive(NotificationCenter.default.publisher(for: AVCaptureDevice.wasConnectedNotification)) { _ in
            microphoneCaptureService.invalidateAvailableRecordingMicrophoneInputs()
            Task { await refreshRecordingMicrophoneInputs() }
        }
        .onReceive(NotificationCenter.default.publisher(for: AVCaptureDevice.wasDisconnectedNotification)) { notification in
            microphoneCaptureService.invalidateAvailableRecordingMicrophoneInputs()
            Task { await refreshRecordingMicrophoneInputs() }
            handleRecordingMicrophoneDisconnect(notification.object as? AVCaptureDevice)
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.didWakeNotification)) { _ in
            Task { await synchronizeRecordingDeletions() }
            refreshUploadQueueAndProcess(reason: "system_wake")
            Task { await refreshCalendarReminder(reason: "system_wake") }
            Task { await refreshMeetingDetectionRegistry(reason: "system_wake") }
            Task { await uploadMeetingDetectionTelemetry(reason: "system_wake") }
            restartMeetingDetectionObservation(reason: "system_wake")
        }
        // Closing/hiding the cabinet must not end capture. The application
        // termination notification above owns the awaited resource cleanup.
    }

    private var backgroundLifecycleView: some View {
        appearanceLifecycleView
        .task { await synchronizeRecordingDeletionsLoop() }
        .task { await refreshCalendarReminderLoop() }
        .task { await refreshMeetingDetectionRegistryLoop() }
        .task { await runLocalCacheEviction(trigger: .launch) }
        .task(id: meetingDetectionRegistryRequiresRemoteRefresh) {
            await retryMeetingDetectionRegistryLoop()
        }
        .task(id: localRecordingActive) { await pollRecordingLevelsLoop() }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecApplicationShouldTerminate)) { _ in
            beginApplicationTerminationCleanup()
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecDesktopCabinetDidShowMeetingDetail)) { event in
            reportFirstResultViewed(meetingId: event.userInfo?["meetingId"] as? String)
        }
        .onReceive(NotificationCenter.default.publisher(for: .grafSharedMeetingHandoffDidArrive)) { _ in
            openPendingSharedMeeting()
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecDesktopAttributionHandoffDidArrive)) { _ in
            openCabinetSignInWithAttributionHandoff(reason: "attribution_handoff")
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecDesktopAuthSessionDidChange)) { _ in
            // Аккаунт подключён: саму веху отправляет серверная авторизация,
            // приложение запоминает связь и передаёт метки кампании во вход.
            activationReporter.noteAccountConnected()
            invalidateMeetingDetectionRegistryForAuthChange()
            applyAccountSwitchReset()
            desktopUploadQueueService.setDeletionScope(nil)
            uploadQueueItems = (try? desktopUploadQueueService.loadItems()) ?? []
            recordingDeletionOperations = []
            Task { await synchronizeRecordingDeletions() }
            refreshUploadQueueAndProcess(reason: "desktop_auth_session_changed")
            Task { await refreshCalendarReminder(reason: "desktop_auth_session_changed") }
            Task { await refreshMeetingDetectionRegistry(reason: "desktop_auth_session_changed") }
        }
        .onChange(of: desktopCabinetState) { _, state in
            if state == .ready {
                maybePresentFirstRunWizard(for: selectedCabinetRoute)
            }
            guard let section = openingSettings, state != .loading else { return }
            openingSettings = nil
            if state == .ready {
                (NSApp.delegate as? AppLifecycleDelegate)?.closeSettingsFallback()
            } else {
                (NSApp.delegate as? AppLifecycleDelegate)?.presentSettingsFallback(section: section)
            }
        }
        .onReceive(DesktopNotificationPresenter.shared.$preferences.dropFirst()) { prefs in
            if !prefs.reminders || prefs.quiet {
                desktopCalendarPrompt = nil
            } else if desktopCalendarPrompt != nil {
                Task { await refreshCalendarReminder(reason: "notification_preferences_changed") }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecOpenSettings)) { event in
            handleOpenSettings(event)
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecOpenMeetingsFromTray)) { _ in
            openMeetingsFromTray()
        }
        .onReceive(NotificationCenter.default.publisher(for: .grafDesktopBrowserAuthDidComplete)) { event in
            if let nextPath = event.userInfo?["nextPath"] as? String,
               let baseURL = desktopCabinetConfiguration?.baseURL,
               let target = URL(string: nextPath, relativeTo: baseURL)?.absoluteURL {
                selectedCabinetRoute = target
                cabinetReloadToken = UUID()
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecOpenOnboardingWizard)) { event in
            let preview = (event.userInfo?["preview"] as? Bool) ?? false
            refreshPermissionOnboarding(reason: "menu_onboarding_wizard")
            firstRunWizardPreviewMode = preview
            if preview {
                firstRunWizardPreviewStep = .sound
            } else {
                firstRunOnboardingStepRaw = DesktopOnboardingWizardStep.sound.rawValue
            }
            firstRunWizardPresented = true
        }
        .onReceive(NotificationCenter.default.publisher(for: .grafOnboardingBridgeAction)) { event in
            guard let action = event.userInfo?["action"] as? String else { return }
            switch action {
            case "openPermissionSetup":
                presentPermissionSetup()
            case "openAudioTest":
                firstRunWizardPreviewMode = false
                firstRunOnboardingStepRaw = DesktopOnboardingWizardStep.sound.rawValue
                firstRunWizardPresented = true
            case "openWizard":
                firstRunWizardPreviewMode = false
                firstRunOnboardingStepRaw = DesktopOnboardingWizardStep.sound.rawValue
                firstRunWizardPresented = true
            case "startManualRecording":
                Task { await startManualRecording() }
            default:
                break
            }
        }
        .onChange(of: selectedCabinetRoute) { _, newRoute in
            maybePresentFirstRunWizard(for: newRoute)
        }
        .onChange(of: captureSession?.id) { _, newSessionId in
            if newSessionId != nil, !firstRecordingHintSeen {
                firstRecordingHintSeen = true
                DesktopNotificationPresenter.shared.card.present(
                    .preview(
                        title: GrafL10n.tr("content.firstRecordingHint.title"),
                        message: GrafL10n.tr("content.firstRecordingHint.message")
                    ),
                    onAction: { _ in
                        DesktopNotificationPresenter.shared.card.dismiss()
                    }
                )
            }
        }
    }

    private var appearanceLifecycleView: some View {
        contentBase
        .onAppear {
            openPendingSharedMeeting()
            Task {
                await refreshRecordingMicrophoneInputs()
                restoreSavedMicrophoneSelectionIfNeeded()
            }
            AppLog.writeRaw(
                event: "app_opened",
                detail: currentApplicationIdentityDetail + " capture=app_owned_system_audio microphone=app_owned"
            )
            refreshPermissionOnboarding(reason: "app_appeared")
            Task { await refreshPermissionOnboardingWithFunctionalProbe(reason: "app_appeared") }
            configureLocalFootprintProviderIfNeeded()
            Task { await refreshLocalFootprintRisk(force: true) }
            refreshUploadQueueAndProcess(reason: "app_appeared")
            startUploadQueueNetworkMonitorIfNeeded()
            startMeetingDetectionIfNeeded()
            appUpdateController.updateProtectedWork(protectedUpdateWork)
            syncControlPanel()
            // Первый запуск приложения: веха отправляется из настоящего пути,
            // когда пользователь уже принял раскрытие о телеметрии (FR-021).
            Task {
                await activationReporter.noteFirstLaunch(
                    appVersion: currentApplicationVersion,
                    installChannel: currentInstallChannel
                )
            }
        }
        .onChange(of: trayRecordingState, initial: true) { _, state in
            (NSApp.delegate as? AppLifecycleDelegate)?.updateTrayRecordingState(state)
        }
        .onChange(of: uploadQueueItems) { _, items in
            refreshLocalRecordingRows(for: items)
            Task { await refreshLocalFootprintRisk(force: false) }
        }
        .onChange(of: userTimeContext.timeZone) { _, _ in
            refreshLocalRecordingRows(for: uploadQueueItems)
        }
        .onReceive(NotificationCenter.default.publisher(for: Notification.Name.NSSystemTimeZoneDidChange)) { _ in
            refreshLocalRecordingRows(for: uploadQueueItems)
        }
        .onReceive(NotificationCenter.default.publisher(for: GrafL10n.didChangeNotification)) { _ in
            storageWarning = CaptureControlView.storageWarningText(for: localFootprintRisk)
            refreshLocalRecordingRows(for: uploadQueueItems)
            syncControlPanel()
        }
        .onChange(of: controlPanelSnapshot) { _, _ in syncControlPanel() }
        .onChange(of: protectedUpdateWork) { _, work in
            appUpdateController.updateProtectedWork(work)
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecMeetingDetectionSettingsDidChange)) { _ in
            reloadMeetingDetectionSettings()
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecDismissMeetingDetectionPrompt)) { _ in
            dismissMeetingDetectionPrompt()
        }
    }

    @MainActor
    private func handleOpenSettings(_ event: Notification) {
        let section = event.userInfo?["section"] as? String ?? "account"
        guard let configuration = desktopCabinetConfiguration else {
            (NSApp.delegate as? AppLifecycleDelegate)?.presentSettingsFallback(section: section)
            return
        }
        let retry = event.userInfo?["retry"] as? Bool == true
        if desktopCabinetState != .ready && desktopCabinetState != .loading && !retry {
            (NSApp.delegate as? AppLifecycleDelegate)?.presentSettingsFallback(section: section)
            return
        }
        let route = configuration.baseURL.appending(path: "desktop/settings/\(section)")
        if desktopCabinetState == .ready && selectedCabinetRoute == route {
            (NSApp.delegate as? AppLifecycleDelegate)?.closeSettingsFallback()
        } else {
            openingSettings = section
            selectedCabinetRoute = route
            if retry { desktopCabinetState = .loading }
        }
    }

    @MainActor
    private func openMeetingsFromTray() {
        guard let configuration = desktopCabinetConfiguration else { return }
        selectedCabinetRoute = configuration.meetingsURL()
    }

    @MainActor
    private func restoreSavedMicrophoneSelectionIfNeeded() {
        guard selectedRecordingMicrophoneDeviceId == nil,
              let savedDeviceID = interfacePreferences.selectedMicrophoneDeviceID else {
            return
        }
        let savedSelection = microphoneCaptureService.resolveRecordingMicrophoneSelection(
            selectedInputDeviceId: savedDeviceID
        )
        if savedSelection.isAccepted {
            selectedRecordingMicrophoneDeviceId = savedDeviceID
            recordingMicrophoneSelection = savedSelection
            return
        }
        guard savedSelection.rejectionReason == .deviceUnavailable else {
            selectedRecordingMicrophoneDeviceId = savedDeviceID
            recordingMicrophoneSelection = savedSelection
            return
        }
        interfacePreferences.saveSelectedMicrophoneDeviceID(nil)
        selectedRecordingMicrophoneDeviceId = nil
        recordingMicrophoneSelection = microphoneCaptureService.resolveRecordingMicrophoneSelection(
            selectedInputDeviceId: nil
        )
    }

    @MainActor
    private func refreshRecordingMicrophoneInputs() async {
        microphoneInputsGeneration += 1
        let generation = microphoneInputsGeneration
        let service = microphoneCaptureService
        let inputs = await Task.detached(priority: .userInitiated) {
            service.availableRecordingMicrophoneInputs()
        }.value
        guard generation == microphoneInputsGeneration else { return }
        recordingMicrophoneInputs = inputs
    }

    @MainActor
    private func handleRecordingMicrophoneDisconnect(_ device: AVCaptureDevice?) {
        // При отключении беспроводных или USB-наушников `AppOwnedMicrophoneSampleSource`
        // сам переключает захват на системный/встроенный микрофон без остановки записи.
        // Здесь только логируем событие — переход в degraded произойдёт, если
        // ни одного доступного микрофона не останется после повторных попыток.
        guard let disconnectedID = device?.uniqueID,
              localRecordingActive,
              !recordingStopInProgress else {
            return
        }
        AppLog.writeRaw(
            event: "recording.microphone_disconnected_rebind",
            detail: "deviceIdPresent=\(!disconnectedID.isEmpty) followsDefault=\(selectedRecordingMicrophoneDeviceId == nil)"
        )
    }

    @MainActor
    private func beginApplicationTerminationCleanup() {
        // Keep the explicit setup intent across a system-requested quit/reopen.
        permissionOnboardingRequestInProgress = false
        permissionRecoverySuggested = false
        dismissMeetingDetectionPrompt()
        guard !terminationCleanupInProgress else { return }
        terminationCleanupInProgress = true
        localRecordingWriter.preserveRecordingForInterruption()
        Task {
            await releaseCaptureResourcesForAppExit()
            await MainActor.run {
                NotificationCenter.default.post(name: .twoBrainRecApplicationTerminationCleanupFinished, object: nil)
            }
        }
    }

    private func synchronizeRecordingDeletionsLoop() async {
        // Revoking deleted audio must never depend on window focus: a background
        // client still has to reconcile deletions made in the web cabinet.
        while !Task.isCancelled {
            await synchronizeRecordingDeletions()
            try? await Task.sleep(for: .seconds(30))
        }
    }

    private func refreshCalendarReminderLoop() async {
        while !Task.isCancelled {
            if appIsActive { await refreshCalendarReminder(reason: "calendar_poll") }
            try? await Task.sleep(for: .seconds(30))
        }
    }

    private func refreshMeetingDetectionRegistryLoop() async {
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(3600))
            if appIsActive { await refreshMeetingDetectionRegistry(reason: "periodic_registry_refresh") }
        }
    }

    private func retryMeetingDetectionRegistryLoop() async {
        guard meetingDetectionRegistryRequiresRemoteRefresh else { return }
        var delayNanoseconds: UInt64 = 2_000_000_000
        while !Task.isCancelled, meetingDetectionRegistryRequiresRemoteRefresh {
            do {
                try await Task.sleep(nanoseconds: delayNanoseconds)
            } catch {
                return
            }
            guard meetingDetectionRegistryRequiresRemoteRefresh else { return }
            await refreshMeetingDetectionRegistry(reason: "auth_session_refresh_retry")
            delayNanoseconds = min(delayNanoseconds * 2, 60_000_000_000)
        }
    }

    private func pollRecordingLevelsLoop() async {
        guard localRecordingActive else { return }
        while !Task.isCancelled {
            pollRecordingLevelsIfNeeded()
            try? await Task.sleep(for: .milliseconds(200))
        }
    }

    @MainActor
    private func applyAccountSwitchReset() {
        selectedCabinetRoute = desktopCabinetConfiguration?.meetingsURL()
        desktopCabinetState = desktopCabinetConfiguration == nil ? .notConfigured : .loading
        desktopCalendarPrompt = nil
        desktopCalendarReminderService = DesktopCalendarReminderService()
        desktopCalendarJoinInProgress = false
        desktopCalendarPendingPromptID = nil
        desktopCalendarPendingGeneration = nil
        desktopCalendarPendingSince = nil
        desktopCalendarJoinFailedID = nil
        desktopCalendarJoinFailedAt = nil
        desktopCalendarJoinFailedGeneration = nil
        activeCalendarContextEventId = nil
        activeCalendarMatchAttemptId = nil
        activeCalendarMatchLocalRecordingId = nil
        DesktopControlModel.shared.showRecording(nil)
        cabinetReloadToken = UUID()
    }

    @MainActor
    private func refreshLocalRecordingRows(for items: [DesktopUploadQueueItem]) {
        let root = desktopUploadQueueService.recordingsRootURL
        let timeZone = userTimeContext.timeZone
        localRecordingRowsGeneration &+= 1
        let generation = localRecordingRowsGeneration
        Task {
            let offerableCleanupIDs = await probeLocalCacheCleanupAvailability(items: items)
            let rows = await Task.detached(priority: .utility) {
                EmbeddedCabinetLocalRecordingRow.rows(
                    for: items,
                    recordingsRootURL: root,
                    timeZone: timeZone,
                    offerableCleanupItemIDs: offerableCleanupIDs
                )
            }.value
            guard generation == localRecordingRowsGeneration, uploadQueueItems == items else { return }
            localRecordingRows = rows
        }
    }

    private var controlPanelSnapshot: DesktopControlSnapshot {
        var value = DesktopControlSnapshot()
        value.session = captureSession
        value.transitioning = recordingStartInProgress || recordingStopInProgress || microphonePrivacyTransitionInProgress
        value.stopping = recordingStopInProgress
        let permissionBlocker = recordingBlocker == nil && !effectivePermissionOnboardingStatus.isReady
        value.blocker = recordingBlocker?.message ?? (permissionBlocker ? GrafL10n.tr("content.permissionBlocker") : nil)
        value.storageWarning = storageWarning
        value.uploadItems = uploadQueueItems
        value.microphoneMuteScope = microphoneMuteScope
        value.pillNotice = floatingPillNotice
        return value
    }

    private func syncControlPanel() {
        SystemMicrophoneMuteController.shared.onExternalMuteRequested = { origin in
            Task { await pauseManualRecording(origin: origin) }
        }
        SystemMicrophoneMuteController.shared.onExternalUnmuteRequested = { origin in
            Task { await resumeManualRecording(origin: origin) }
        }
        SystemMicrophoneMuteController.shared.onExternalUnmuteConflict = {
            microphoneMuteScope = .externalUnmuteConflict
            emitPillNotice(
                title: GrafL10n.tr("pill.notice.externalUnmuteConflict.title"),
                subtitle: GrafL10n.tr("pill.notice.externalUnmuteConflict.subtitle"),
                tone: .warning
            )
            syncControlPanel()
        }
        SystemMicrophoneMuteController.shared.onDefaultInputChangedWhileMuted = { _ in
            microphoneMuteScope = .recordingOnly
            emitPillNotice(
                title: GrafL10n.tr("pill.notice.micSwitched.title"),
                subtitle: GrafL10n.tr("pill.notice.micSwitchedPaused.subtitle"),
                tone: .warning
            )
            syncControlPanel()
        }
        DesktopControlModel.shared.onAction = { action in
            AppLog.writeRaw(event: "capture_control.action_received", detail: "action=\(action)")
            switch action {
            case .start:
                Task {
                    let outcome = await startManualRecording()
                    if outcome != .accepted && !controlPanelSnapshot.active && !controlPanelSnapshot.transitioning {
                        (NSApp.delegate as? AppLifecycleDelegate)?.openMeetingsFromTray()
                    }
                }
            case .pause: Task { await pauseManualRecording() }
            case .resume: Task { await resumeManualRecording() }
            case .stop: Task { await stopManualRecording() }
            case .localRecording(let sessionID):
                guard captureSession?.id == sessionID || uploadQueueItems.contains(where: { $0.sessionId == sessionID }) else { return }
                DesktopControlModel.shared.showRecording(sessionID)
                (NSApp.delegate as? AppLifecycleDelegate)?.openMeetingsFromTray()
            }
        }
        DesktopControlModel.shared.update(controlPanelSnapshot)
    }

    private var trayRecordingState: GrafTrayRecordingState {
        GrafTrayRecordingState.resolve(sessionState: captureSession?.state,
                                       writerActive: localRecordingActive,
                                       stopping: recordingStopInProgress,
                                       starting: recordingStartInProgress)
    }

    private var protectedUpdateWork: ProtectedUpdateWork {
        ProtectedUpdateWork(
            captureActive: captureSession.map { CaptureStatusItem.showsStopButton(for: $0) } == true || localRecordingActive,
            captureTransitioning: recordingStartInProgress || recordingStopInProgress,
            recordingFinalizing: recordingStopInProgress,
            terminationCleanupPending: terminationCleanupInProgress
        )
    }

    private var currentApplicationDisplayName: String {
        (Bundle.main.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String)
            ?? (Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String)
            ?? "GRAF"
    }

    private var currentApplicationIdentityDetail: String {
        "appName=\(currentApplicationDisplayName) bundleID=\(Bundle.main.bundleIdentifier ?? "unknown")"
    }

    private var currentApplicationVersion: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown"
    }

    /// Канал установки: сборка из установщика или локальная сборка разработчика.
    private var currentInstallChannel: String {
        Bundle.main.bundleURL.path.hasPrefix("/Applications/") ? "developer_id" : "local_build"
    }

    /// Первый просмотр результата и первая ценность (FR-021).
    ///
    /// Событие отправляется тогда, когда пользователь действительно открыл
    /// результат во встроенном кабинете, а не тогда, когда он нажал кнопку.
    private func reportFirstResultViewed(meetingId: String?) {
        guard let meetingId, !meetingId.isEmpty,
              let item = uploadQueueItems.first(where: {
                  $0.serverTruth.meetingId == meetingId || $0.meetingId == meetingId
              })
        else {
            return
        }
        let projection = DesktopUploadCustodyProjection(item: item)
        let transcriptAvailable = item.serverTruth.transcriptAvailable == true
        Task {
            await activationReporter.noteFirstResultViewed(
                resultState: projection.reviewAvailable ? "ready" : "processing",
                surface: "embedded_cabinet_meeting_detail",
                usefulOutputPresent: transcriptAvailable
            )
            guard projection.reviewAvailable, transcriptAvailable else { return }
            await activationReporter.noteFirstValueSessionCompleted(usefulResultType: "transcript")
        }
    }

    private func openPendingSharedMeeting() {
        guard let configuration = desktopCabinetConfiguration,
              let route = SharedMeetingHandoffInbox.shared.take(
                  configuration: configuration,
                  state: &desktopCabinetState
              ) else { return }
        selectedCabinetRoute = route
    }

    private func openCabinetSignInWithAttributionHandoff(reason: String) {
        guard let configuration = desktopCabinetConfiguration else { return }
        let handoff = attributionHandoffs.current()
        if let handoff {
            AppLog.writeRaw(
                event: "attribution.handoff_applied",
                detail: "reason=\(reason) campaignKnown=\(handoff.campaignKnown) bridgePresent=\(handoff.bridgeID != nil)"
            )
        }
        selectedCabinetRoute = DesktopCabinetWorkspace.signInRoute(
            configuration: configuration,
            handoff: handoff
        )
    }

    /// Грубая длительность записи: точное значение в веху не попадает.
    static func durationBucket(seconds: TimeInterval) -> String {
        switch seconds {
        case ..<60: return "under_1m"
        case ..<600: return "1m_to_10m"
        case ..<1_800: return "10m_to_30m"
        case ..<3_600: return "30m_to_60m"
        default: return "over_60m"
        }
    }

    private var effectivePermissionOnboardingStatus: DesktopPermissionOnboardingStatus {
        return DesktopPermissionOnboardingStatus(
            microphone: permissionOnboardingStatus.microphone,
            systemAudio: effectiveSystemAudioPermissionState(
                permissionOnboardingStatus.systemAudio
            )
        )
    }

    private func effectiveSystemAudioPermissionState(
        _ observedState: CapturePermissionState
    ) -> CapturePermissionState {
        guard permissionRecoverySuggested,
              observedState == .granted || observedState == .unknown else {
            return observedState
        }
        return .stale
    }

    private var permissionOperationInProgress: Bool {
        permissionOnboardingRequestInProgress || permissionFunctionalProbeInProgress
    }

    private var permissionSetupBlocksRecording: Bool {
        permissionOnboardingPresented || permissionOperationInProgress
    }

    @MainActor
    private func presentPermissionSetup() {
        guard !protectedUpdateWork.isProtected else { return }
        if let prompt = meetingDetectionPrompt {
            dismissMeetingDetectionPrompt()
            recordMeetingDetectionConsumerOutcome(
                bundleID: prompt.bundleID,
                outcome: .retryable(reason: "permission_setup_in_progress")
            )
        }
        refreshPermissionOnboarding(reason: "permission_setup_opened")
        permissionSettingsError = nil
        permissionOnboardingPresented = true
        Task { await refreshPermissionOnboardingWithFunctionalProbe(reason: "permission_setup_opened") }
    }

    @MainActor
    private func refreshPermissionOnboarding(
        reason: String,
        systemAudioPermissionOverride: CapturePermissionState? = nil
    ) {
        permissionOnboardingStatus = DesktopPermissionOnboardingStatus(
            microphone: microphoneCaptureService.preflight(
                sessionId: "startup-permission-onboarding"
            ).permissionState,
            systemAudio: systemAudioPermissionOverride ?? systemAudioPermissionAuthorizer.currentPermissionState()
        )
        if microphonePermissionAttempted,
           effectivePermissionOnboardingStatus.microphone == .granted
            || effectivePermissionOnboardingStatus.microphone == .unknown
        {
            microphonePermissionAttempted = false
        }
        if systemAudioPermissionAttempted,
           effectivePermissionOnboardingStatus.systemAudio == .granted
        {
            systemAudioPermissionAttempted = false
        }
        AppLog.writeRaw(
            event: "desktop.permission_onboarding_checked",
            detail: "\(currentApplicationIdentityDetail) reason=\(reason) microphone=\(effectivePermissionOnboardingStatus.microphone.rawValue) systemAudio=\(effectivePermissionOnboardingStatus.systemAudio.rawValue) ready=\(effectivePermissionOnboardingStatus.isReady)"
        )
        NotificationCenter.default.post(
            name: .grafOnboardingReadinessDidChange,
            object: nil,
            userInfo: [
                "permissionsReady": effectivePermissionOnboardingStatus.isReady,
                "microphoneReady": effectivePermissionOnboardingStatus.microphone == .granted,
                "systemAudioReady": effectivePermissionOnboardingStatus.systemAudio == .granted,
                "autoStartEnabled": launchAtLoginController.isEnabled,
                "appDisplayName": currentApplicationDisplayName,
            ]
        )
    }

    @MainActor
    private func refreshPermissionOnboardingWithFunctionalProbe(reason: String) async {
        guard !permissionOperationInProgress, !protectedUpdateWork.isProtected else { return }
        permissionFunctionalProbeInProgress = true
        defer { permissionFunctionalProbeInProgress = false }
        let verifiedState = await systemAudioPermissionAuthorizer.verifyCurrentPermission()
        permissionRecoverySuggested = verifiedState == .stale
        refreshPermissionOnboarding(reason: reason, systemAudioPermissionOverride: verifiedState)
    }

    @MainActor
    private func requestStartupMicrophonePermission() async {
        guard !permissionOperationInProgress, !protectedUpdateWork.isProtected else { return }
        permissionOnboardingRequestInProgress = true
        defer { permissionOnboardingRequestInProgress = false }

        microphonePermissionAttempted = true
        let selection = microphoneCaptureService.resolveRecordingMicrophoneSelection(
            selectedInputDeviceId: selectedRecordingMicrophoneDeviceId
        )
        recordingMicrophoneSelection = selection
        _ = await microphoneCaptureService.requestPermissionAndPreflight(
            sessionId: "startup-permission-onboarding",
            inputDeviceId: selection.inputDeviceId,
            inputDisplayName: selection.inputDisplayName ?? SystemAudioStatusLabels.defaultMicrophoneName
        )
        microphoneCaptureService.invalidateAvailableRecordingMicrophoneInputs()
        await refreshRecordingMicrophoneInputs()
        refreshPermissionOnboarding(reason: "microphone_permission_requested")
        if DesktopPermissionCompanionController.shared.isVisible,
           DesktopPermissionCompanionController.shared.snapshot?.step == .microphone
        {
            let observedState = effectivePermissionOnboardingStatus.microphone
            if observedState == .granted {
                stopPermissionLivePolling()
                DesktopPermissionCompanionController.shared.dismiss()
                NSApp.activate(ignoringOtherApps: true)
                bringMainWindowForward()
            } else {
                DesktopPermissionCompanionController.shared.update(
                    PermissionCompanionSnapshot(
                        step: .microphone,
                        state: observedState,
                        applicationName: currentApplicationDisplayName,
                        restartAvailable: !protectedUpdateWork.isProtected
                    )
                )
            }
        }
    }

    @MainActor
    private func requestStartupSystemAudioPermission() async {
        guard !permissionOperationInProgress, !protectedUpdateWork.isProtected else { return }
        permissionOnboardingRequestInProgress = true
        defer { permissionOnboardingRequestInProgress = false }

        systemAudioPermissionAttempted = true
        let permissionState = await systemAudioPermissionAuthorizer.requestPermission()
        permissionRecoverySuggested = permissionState == .stale
        refreshPermissionOnboarding(
            reason: "system_audio_permission_requested",
            systemAudioPermissionOverride: permissionState
        )
    }

    @MainActor
    private func openPermissionSettings(_ url: URL, step: DesktopPermissionStep? = nil) {
        guard !permissionOperationInProgress else { return }
        permissionSettingsError = NSWorkspace.shared.open(url) ? nil :
            GrafL10n.tr("content.openSettingsFailed")
        guard permissionSettingsError == nil, let step else { return }
        presentPermissionCompanion(for: step)
        startPermissionLivePolling(for: step)
    }

    @MainActor
    private func presentPermissionCompanion(for step: DesktopPermissionStep) {
        let state = step == .microphone
            ? effectivePermissionOnboardingStatus.microphone
            : effectivePermissionOnboardingStatus.systemAudio
        DesktopPermissionCompanionController.shared.present(
            snapshot: PermissionCompanionSnapshot(
                step: step,
                state: state,
                applicationName: currentApplicationDisplayName,
                restartAvailable: !protectedUpdateWork.isProtected
            ),
            anchorScreen: NSApp.mainWindow?.screen,
            onOpenSettings: {
                let url = step == .microphone
                    ? DesktopPermissionOnboardingSettings.microphoneURL
                    : DesktopPermissionOnboardingSettings.screenAndSystemAudioURL
                _ = NSWorkspace.shared.open(url)
            },
            onRetryRequest: {
                if step == .microphone {
                    Task { await requestStartupMicrophonePermission() }
                } else {
                    Task { await requestStartupSystemAudioPermission() }
                }
            },
            onRestart: {
                restartGRAFAfterPermissionChange()
            },
            onReturnToApp: {
                stopPermissionLivePolling()
                DesktopPermissionCompanionController.shared.dismiss()
                NSApp.activate(ignoringOtherApps: true)
                bringMainWindowForward()
            },
            onClose: {
                stopPermissionLivePolling()
            }
        )
    }

    @MainActor
    private func bringMainWindowForward() {
        let target = NSApp.mainWindow
            ?? NSApp.windows.first(where: { $0.canBecomeMain && !($0 is NSPanel) })
        target?.makeKeyAndOrderFront(nil)
    }

    @MainActor
    private func startPermissionLivePolling(for step: DesktopPermissionStep) {
        stopPermissionLivePolling()
        permissionLivePollTask = Task { @MainActor in
            for _ in 0..<180 {
                try? await Task.sleep(for: .seconds(1))
                guard !Task.isCancelled, DesktopPermissionCompanionController.shared.isVisible else { return }
                let previousSystemAudio = permissionOnboardingStatus.systemAudio
                refreshPermissionOnboarding(reason: "companion_live_poll")
                var observedState = step == .microphone
                    ? effectivePermissionOnboardingStatus.microphone
                    : effectivePermissionOnboardingStatus.systemAudio
                if step == .systemAudio && previousSystemAudio != .granted && observedState == .granted {
                    await refreshPermissionOnboardingWithFunctionalProbe(reason: "companion_live_poll_verify")
                    observedState = effectivePermissionOnboardingStatus.systemAudio
                }
                guard !Task.isCancelled, DesktopPermissionCompanionController.shared.isVisible else { return }
                DesktopPermissionCompanionController.shared.update(
                    PermissionCompanionSnapshot(
                        step: step,
                        state: observedState,
                        applicationName: currentApplicationDisplayName,
                        restartAvailable: !protectedUpdateWork.isProtected
                    )
                )
                if observedState == .granted {
                    try? await Task.sleep(for: .milliseconds(600))
                    guard !Task.isCancelled else { return }
                    DesktopPermissionCompanionController.shared.dismiss()
                    NSApp.activate(ignoringOtherApps: true)
                    bringMainWindowForward()
                    return
                }
                if observedState == .stale {
                    return
                }
            }
        }
    }

    @MainActor
    private func stopPermissionLivePolling() {
        permissionLivePollTask?.cancel()
        permissionLivePollTask = nil
    }

    @MainActor
    private func maybePresentFirstRunWizard(for route: URL?) {
        guard !firstRunOnboardingCompleted,
              !firstRunOnboardingDeferred,
              !permissionOnboardingPresented,
              !firstRunWizardPresented,
              desktopCabinetState == .ready,
              let configuration = desktopCabinetConfiguration,
              let route else {
            return
        }
        let decision = DesktopCabinetRoutePolicy(baseURL: configuration.baseURL).decision(for: route)
        guard decision.decision == .allow, decision.route.kind == .meetingList else { return }
        refreshPermissionOnboarding(reason: "first_run_wizard_check")
        firstRunWizardPreviewMode = false
        firstRunOnboardingStepRaw = DesktopOnboardingWizardStep.sound.rawValue
        firstRunWizardPresented = true
    }

    @MainActor
    private func applyOnboardingAutoRecordPreset(_ preset: DesktopOnboardingAutoRecordPreset) {
        let targets = meetingDetectionRegistry?.targets ?? []
        var updated = meetingDetectionSettings
        for target in targets where target.mode == .promptEnabled {
            updated.setRecordingRule(preset.rule, for: target.id)
        }
        meetingDetectionSettings = updated
        try? meetingDetectionSettingsStore.save(updated)
        NotificationCenter.default.post(name: .twoBrainRecMeetingDetectionSettingsDidChange, object: nil)
    }

    @MainActor
    private func restartGRAFAfterPermissionChange() {
        guard !protectedUpdateWork.isProtected, !permissionOperationInProgress else { return }
        guard let appDelegate = NSApp.delegate as? AppLifecycleDelegate else {
            permissionSettingsError = GrafL10n.tr("content.restartFailed")
            return
        }
        AppLog.writeRaw(
            event: "desktop.permission_onboarding_restart_requested",
            detail: "reason=system_audio_permission_recovery"
        )
        appDelegate.requestRelaunch()
    }

    @MainActor
    private func refreshCalendarReminder(reason: String) async {
        guard !desktopCalendarRefreshInProgress else { return }
        guard let client = DesktopUploadClient.configuredFromEnvironment() else {
            desktopCalendarPrompt = nil
            return
        }

        desktopCalendarRefreshInProgress = true
        let generation = DesktopCabinetSessionBridge.generation
        defer { desktopCalendarRefreshInProgress = false }

        do {
            let response = try await client.listDesktopCalendarUpcoming()
            guard DesktopCabinetSessionBridge.isCurrentSession(generation) else { return }
            let notificationPreferences = DesktopNotificationPresenter.shared.preferences
            guard notificationPreferences.reminders && !notificationPreferences.quiet else {
                desktopCalendarPrompt = nil
                return
            }
            desktopCalendarPrompt = desktopCalendarReminderService.activePrompt(
                from: response.events,
                now: Date(),
                isRecordingActive: calendarPromptRecordingIsActive,
                showTitles: notificationPreferences.showTitles
            )
            if let prompt = desktopCalendarPrompt, prompt.id == desktopCalendarPendingPromptID,
               desktopCalendarPendingGeneration == generation {
                desktopCalendarPrompt = DesktopCalendarReminderService.pendingJoinPrompt(prompt)
            } else if let prompt = desktopCalendarPrompt, prompt.id == desktopCalendarJoinFailedID,
               desktopCalendarJoinFailedGeneration == generation {
                showCalendarJoinFailure(prompt, renewRetryWindow: false)
            }
        } catch {
            let keepRetry = DesktopCalendarReminderService.shouldRetainFailedJoin(
                prompt: desktopCalendarPrompt, failedPromptID: desktopCalendarJoinFailedID,
                failedAt: desktopCalendarJoinFailedAt,
                isCurrentSession: DesktopCabinetSessionBridge.isCurrentSession(generation)
                    && desktopCalendarJoinFailedGeneration == generation,
                error: error)
            let keepPending = DesktopCalendarReminderService.shouldRetainFailedJoin(
                prompt: desktopCalendarPrompt, failedPromptID: desktopCalendarPendingPromptID,
                failedAt: desktopCalendarPendingSince,
                isCurrentSession: DesktopCabinetSessionBridge.isCurrentSession(generation)
                    && desktopCalendarPendingGeneration == generation, error: error)
            if !keepRetry && !keepPending { desktopCalendarPrompt = nil }
            AppLog.writeRaw(
                event: "calendar.prompt_unavailable",
                detail: "reason=\(reason) error=calendar_unavailable"
            )
        }
    }

    @MainActor
    private func handleCalendarPromptPrimary(_ prompt: DesktopCalendarPrompt) {
        guard !desktopCalendarJoinInProgress else { return }
        desktopCalendarJoinInProgress = true
        let generation = DesktopCabinetSessionBridge.generation
        let displayedPrompt = desktopCalendarPrompt
        if prompt.kind == .join, let displayedPrompt {
            desktopCalendarPendingPromptID = prompt.id
            desktopCalendarPendingGeneration = generation
            desktopCalendarPendingSince = Date()
            desktopCalendarPrompt = DesktopCalendarReminderService.pendingJoinPrompt(displayedPrompt)
        }
        let isCurrent = {
            DesktopCabinetSessionBridge.isCurrentSession(generation)
                && desktopCalendarPrompt?.id == displayedPrompt?.id
                && desktopCalendarPrompt?.eventId == displayedPrompt?.eventId
                && desktopCalendarPrompt != nil
        }
        let actions = DesktopCalendarPromptActions(
            openURL: { _ in
                guard isCurrent(), let eventID = prompt.eventId else { return false }
                return await CalendarMeetingOpener.openEvent(eventID, isCurrent: isCurrent)
            },
            startRecording: { decisionIntent, eventId in
                Task {
                    await startManualRecording(
                        calendarContextEventId: eventId,
                        calendarMatchDecisionIntent: decisionIntent
                    )
                }
            },
            dismiss: { dismissed in
                guard isCurrent() else { return }
                dismissCalendarPrompt(dismissed)
            }
        )
        Task {
            defer {
                if !isCurrent(), desktopCalendarPrompt?.id == displayedPrompt?.id,
                   desktopCalendarPrompt?.isJoinPending == true {
                    desktopCalendarPrompt = nil
                }
                desktopCalendarJoinInProgress = false
                desktopCalendarPendingPromptID = nil
                desktopCalendarPendingGeneration = nil
                desktopCalendarPendingSince = nil
            }
            if !(await actions.performPrimaryAction(for: prompt)), isCurrent() {
                showCalendarJoinFailure(prompt)
            }
        }
    }

    @MainActor
    private func showCalendarJoinFailure(_ prompt: DesktopCalendarPrompt, renewRetryWindow: Bool = true) {
        guard desktopCalendarPrompt?.id == prompt.id else { return }
        if renewRetryWindow {
            desktopCalendarJoinFailedAt = Date()
        }
        desktopCalendarJoinFailedID = prompt.id
        desktopCalendarJoinFailedGeneration = DesktopCabinetSessionBridge.generation
        desktopCalendarPrompt?.isJoinPending = false
        desktopCalendarPrompt?.message = GrafL10n.tr("calendar.openFailed.promptMessage")
        desktopCalendarPrompt?.primaryActionTitle = GrafL10n.tr("calendar.openFailed.retry")
        desktopCalendarPrompt?.accessibilityLabel = GrafL10n.tr("calendar.openFailed.promptA11y")
    }

    @MainActor
    private func dismissCalendarPrompt(_ prompt: DesktopCalendarPrompt) {
        desktopCalendarJoinFailedID = nil
        desktopCalendarJoinFailedAt = nil
        desktopCalendarJoinFailedGeneration = nil
        desktopCalendarReminderService.dismiss(prompt)
        if desktopCalendarPrompt?.id == prompt.id {
            desktopCalendarPrompt = nil
        }
    }

    private var calendarPromptRecordingIsActive: Bool {
        localRecordingActive ||
            recordingStartInProgress ||
            recordingStopInProgress ||
            captureSession.map { CaptureStatusItem.showsStopButton(for: $0) } == true
    }

    @MainActor
    private func reloadMeetingDetectionSettings() {
        do {
            meetingDetectionSettings = try meetingDetectionSettingsStore.load()
            startMeetingDetectionIfNeeded()
            meetingDetectionStatus = meetingDetectionStatusText()
        } catch {
            AppLog.writeRaw(event: "meeting_detection.settings_reload_failed", detail: "error=settings_unavailable")
        }
    }

    @MainActor
    private func startMeetingDetectionIfNeeded() {
        guard meetingDetectionTask == nil else { return }
        do {
            meetingDetectionSettings = try meetingDetectionSettingsStore.load()
        } catch {
            meetingDetectionStatus = .unavailable
            AppLog.writeRaw(event: "meeting_detection.start_failed", detail: "error=settings_unavailable")
            return
        }
        meetingDetectionRegistryStore = buildMeetingDetectionRegistryStore()
        if (try? resolveMeetingDetectionRegistry(remoteData: nil, remoteETag: nil)) == nil {
            meetingDetectionRegistry = nil
            AppLog.writeRaw(
                event: "meeting_detection.registry_cache_unavailable",
                detail: "awaitingRemote=true"
            )
        }
        configureMeetingDetectionUploaderIfNeeded()
        meetingDetectionStatus = meetingDetectionStatusText()

        let logStream = MacOSAudioOwnershipLogStream()
        meetingDetectionLogStream = logStream
        _ = meetingDetectionExtensionBridge.startListening()
        let bridgeInstaller = BrowserExtensionBridgeInstaller()
        Task.detached(priority: .utility) {
            let status = bridgeInstaller.provisionIfNeeded()
            AppLog.writeRaw(
                event: "meeting_detection.browser_bridge_provisioned",
                detail: "detected=\(status.detectedBrowsers.count) registered=\(status.registeredBrowsers.count) waitingForStoreIDs=\(status.waitingForStoreIDs) error=\(status.error ?? "none")"
            )
        }
        meetingDetectionTask = Task { @MainActor in
            for await observation in logStream.observations() {
                switch observation {
                case .reconcile(let generation):
                    AppLog.writeRaw(
                        event: "meeting_detection.observer_reconcile",
                        detail: "generation=\(generation)"
                    )
                case .snapshot(let events, let isComplete, let generation):
                    let activeBundleIDs = Set(events.filter { $0.state == .active }.map(\.bundleID))
                    for event in events {
                        AppLog.writeRaw(
                            event: "meeting_detection.source_transition",
                            detail: "source=\(event.source.rawValue) bundleID=\(event.bundleID) state=\(event.state.rawValue) snapshot=true"
                        )
                    }
                    let observedAt = events.first?.observedAt ?? Date()
                    meetingDetectionDetector.reconcileSnapshot(activeBundleIDs: activeBundleIDs, observedAt: observedAt, isComplete: isComplete)
                    reconcileMeetingDetectionRecording(
                        activeBundleIDs: activeBundleIDs,
                        observedAt: observedAt
                    )
                    AppLog.writeRaw(
                        event: "meeting_detection.snapshot_reconciled",
                        detail: "generation=\(generation) activeCount=\(events.count) complete=\(isComplete)"
                    )
                    await advanceMeetingDetection(reason: "snapshot_reconciled")
                    await evaluateFusedBrowserAndHeuristicCandidates(observedAt: observedAt)
                case .lifecycle(let phase, let generation):
                    AppLog.writeRaw(
                        event: "meeting_detection.observer_lifecycle",
                        detail: "generation=\(generation) phase=\(phase.rawValue)"
                    )
                case .ownership(let event):
                    await handleMeetingDetectionAudioOwnershipEvent(event)
                }
            }
            if !Task.isCancelled {
                meetingDetectionTask = nil
            }
        }
        meetingDetectionAdvanceTask = Task {
            while !Task.isCancelled {
                if meetingDetectionDetector.hasTrackedActivity || activeMeetingDetectionBundleID != nil {
                    await advanceMeetingDetection(reason: "timer")
                }
                try? await Task.sleep(for: .seconds(1))
            }
        }
        Task {
            await refreshMeetingDetectionRegistry(reason: "startup")
            await uploadMeetingDetectionTelemetry(reason: "startup")
        }
        AppLog.writeRaw(event: "meeting_detection.started", detail: "mode=local_three_state")
    }

    @MainActor
    private func stopMeetingDetection() {
        meetingDetectionAdvanceTask?.cancel()
        meetingDetectionAdvanceTask = nil
        meetingDetectionTask?.cancel()
        meetingDetectionTask = nil
        meetingDetectionLogStream?.stop()
        meetingDetectionLogStream = nil
        meetingDetectionExtensionBridge.stopListening()
        meetingDetectionDetector.reset()
        activeMeetingDetectionFusedBundles.removeAll()
        activeMeetingDetectionProviderFamily = nil
        activeMeetingDetectionTitle = nil
        AppLog.writeRaw(event: "meeting_detection.stopped", detail: "reason=deliberate_stop")
    }

    @MainActor
    private func restartMeetingDetectionObservation(reason: String) {
        guard let meetingDetectionLogStream else {
            startMeetingDetectionIfNeeded()
            return
        }
        // Restart only the activity observer. The detector preserves accepted
        // offers, so the current prompt, token and original deadline must survive.
        meetingDetectionLogStream.restart()
        AppLog.writeRaw(
            event: "meeting_detection.observer_restart_requested",
            detail: "reason=\(reason)"
        )
    }

    private func buildMeetingDetectionRegistryStore() -> MeetingTargetRegistryStore {
        MeetingTargetRegistryStore(
            cacheURL: MeetingDetectionAppModule.targetRegistryCacheURL(),
            bundledRegistryURL: MeetingDetectionAppModule.bundledTargetRegistryURL
        )
    }

    @MainActor
    private func resolveMeetingDetectionRegistry(
        remoteData: Data?,
        remoteETag: String?,
        requireRemote: Bool = false
    ) throws {
        let registryWasUnavailable = meetingDetectionRegistry == nil
        let store: MeetingTargetRegistryStore
        if let existing = meetingDetectionRegistryStore {
            store = existing
        } else {
            store = buildMeetingDetectionRegistryStore()
            meetingDetectionRegistryStore = store
        }
        let resolution = try store.resolve(remoteData: remoteData, remoteETag: remoteETag)
        guard !requireRemote || resolution.source == .remote else {
            throw MeetingTargetRegistryError.noUsableRegistry
        }
        meetingDetectionRegistry = resolution.document
        let defaultTargetIDs = Set(
            resolution.document.targets
                .filter(\.isVerifiedNativePromptTarget)
                .map(\.id)
        )
        if let updatedSettings = try meetingDetectionSettingsStore.applyFirstInstallDefaults(
            targetIDs: defaultTargetIDs
        ) {
            meetingDetectionSettings = updatedSettings
            NotificationCenter.default.post(
                name: .twoBrainRecMeetingDetectionSettingsDidChange,
                object: nil
            )
            AppLog.writeRaw(
                event: "meeting_detection.first_install_defaults_applied",
                detail: "targetCount=\(defaultTargetIDs.count)"
            )
        }
        AppLog.writeRaw(
            event: "meeting_detection.registry_resolved",
            detail: "version=\(resolution.document.registryVersion) source=\(resolution.source.rawValue)"
        )
        NotificationCenter.default.post(name: .twoBrainRecMeetingTargetRegistryDidChange, object: nil)
        if registryWasUnavailable, meetingDetectionLogStream != nil {
            restartMeetingDetectionObservation(reason: "registry_recovered")
        }
    }

    @MainActor
    private func invalidateMeetingDetectionRegistryForAuthChange() {
        meetingDetectionRegistryRefreshRevision &+= 1
        meetingDetectionRegistryRequiresRemoteRefresh = true
        meetingDetectionRegistryAuthRejected = false
        meetingDetectionRegistry = nil
        dismissMeetingDetectionPrompt(retryableReason: "registry_unavailable")
        meetingDetectionStatus = meetingDetectionStatusText()
        AppLog.writeRaw(
            event: "meeting_detection.registry_auth_invalidated",
            detail: "reason=native_auth_session_changed"
        )
    }

    @MainActor
    private func configureMeetingDetectionUploaderIfNeeded() {
        guard meetingDetectionTelemetryUploader == nil,
              let client = DesktopUploadClient.configuredFromEnvironment()
        else {
            return
        }
        meetingDetectionTelemetryUploader = MeetingDetectionTelemetryUploader(
            rollupStore: meetingDetectionRollupStore,
            settingsStore: meetingDetectionSettingsStore,
            transport: client,
            stateURL: MeetingDetectionAppModule.telemetryUploaderStateURL()
        )
    }

    @MainActor
    private func refreshMeetingDetectionRegistry(reason: String) async {
        guard !meetingDetectionRegistryRefreshInProgress else {
            meetingDetectionRegistryRefreshFollowUpRequested = true
            return
        }
        meetingDetectionRegistryRefreshInProgress = true
        defer {
            meetingDetectionRegistryRefreshInProgress = false
            if meetingDetectionRegistryRefreshFollowUpRequested {
                meetingDetectionRegistryRefreshFollowUpRequested = false
                Task { await refreshMeetingDetectionRegistry(reason: "coalesced_follow_up") }
            }
        }
        meetingDetectionRegistryRefreshRevision &+= 1
        let refreshRevision = meetingDetectionRegistryRefreshRevision
        guard let client = DesktopUploadClient.configuredFromEnvironment() else {
            meetingDetectionStatus = meetingDetectionStatusText()
            return
        }
        do {
            let etag = meetingDetectionRegistry?.etag
            let fetched = try await client.fetchMeetingDetectionTargetRegistry(ifNoneMatch: etag)
            guard refreshRevision == meetingDetectionRegistryRefreshRevision else {
                AppLog.writeRaw(
                    event: "meeting_detection.registry_refresh_ignored",
                    detail: "reason=stale_request"
                )
                return
            }
            if let registry = fetched.registry {
                let data = try MeetingDetectionCoding.encoder().encode(registry)
                try resolveMeetingDetectionRegistry(
                    remoteData: data,
                    remoteETag: fetched.etag,
                    requireRemote: meetingDetectionRegistryRequiresRemoteRefresh
                )
            }
            meetingDetectionRegistryRequiresRemoteRefresh = false
            meetingDetectionRegistryAuthRejected = false
            meetingDetectionStatus = meetingDetectionStatusText()
        } catch let refreshError {
            guard refreshRevision == meetingDetectionRegistryRefreshRevision else {
                AppLog.writeRaw(
                    event: "meeting_detection.registry_refresh_ignored",
                    detail: "reason=stale_request"
                )
                return
            }
            var fallbackErrorCode: String?
            let authFailure = meetingDetectionRegistryRefreshIsAuthFailure(refreshError)
            if meetingDetectionRegistryRequiresRemoteRefresh ||
                meetingDetectionRegistryAuthRejected ||
                authFailure {
                meetingDetectionRegistryRequiresRemoteRefresh = !authFailure &&
                    !meetingDetectionRegistryAuthRejected
                meetingDetectionRegistryAuthRejected = meetingDetectionRegistryAuthRejected || authFailure
                meetingDetectionRegistry = nil
                dismissMeetingDetectionPrompt(retryableReason: "registry_unavailable")
            } else {
                do {
                    try resolveMeetingDetectionRegistry(remoteData: nil, remoteETag: nil)
                } catch let fallbackError {
                    fallbackErrorCode = safeMeetingDetectionRegistryRefreshErrorCode(fallbackError)
                    meetingDetectionRegistry = nil
                }
            }
            meetingDetectionStatus = meetingDetectionStatusText()
            let fallbackDetail = fallbackErrorCode.map { " fallback=\($0)" } ?? ""
            AppLog.writeRaw(
                event: "meeting_detection.registry_refresh_failed",
                detail: "reason=\(reason) error=\(safeMeetingDetectionRegistryRefreshErrorCode(refreshError))\(fallbackDetail)"
            )
        }
    }

    private func meetingDetectionRegistryRefreshIsAuthFailure(_ error: Error) -> Bool {
        guard case DesktopUploadClientError.httpStatus(let status, _) = error else { return false }
        return status == 401 || status == 403
    }

    private func safeMeetingDetectionRegistryRefreshErrorCode(_ error: Error) -> String {
        if case DesktopUploadClientError.httpStatus(let status, let code) = error {
            return "http_status_\(status):\(code)"
        }
        if let registryError = error as? MeetingTargetRegistryError {
            return "registry_\(registryError.description)"
        }
        if let decodingError = error as? DecodingError {
            return safeRegistryDecodingErrorCode(decodingError)
        }
        return "registry_unavailable"
    }

    private func safeRegistryDecodingErrorCode(_ error: DecodingError) -> String {
        func path(_ context: DecodingError.Context) -> String {
            let value = context.codingPath.map(\.stringValue).joined(separator: ".")
            return value.isEmpty ? "root" : value
        }
        func detail(_ context: DecodingError.Context) -> String {
            context.debugDescription
                .replacingOccurrences(of: " ", with: "_")
                .replacingOccurrences(of: "\n", with: "_")
                .prefix(160)
                .description
        }
        switch error {
        case .dataCorrupted(let context):
            return "registry_decode_data_corrupted:\(path(context)):\(detail(context))"
        case .keyNotFound(let key, let context):
            let parent = path(context)
            return "registry_decode_key_not_found:\(parent).\(key.stringValue):\(detail(context))"
        case .typeMismatch(_, let context):
            return "registry_decode_type_mismatch:\(path(context)):\(detail(context))"
        case .valueNotFound(_, let context):
            return "registry_decode_value_not_found:\(path(context)):\(detail(context))"
        @unknown default:
            return "registry_decode_failed"
        }
    }

    @MainActor
    private func handleMeetingDetectionAudioOwnershipEvent(_ event: MacOSAudioOwnershipEvent) async {
        AppLog.writeRaw(
            event: "meeting_detection.source_transition",
            detail: "source=\(event.source.rawValue) bundleID=\(event.bundleID) state=\(event.state.rawValue)"
        )
        if event.state == .active, event.bundleID == activeMeetingDetectionBundleID {
            lastMeetingDetectionEvidenceAt = event.observedAt
        }
        if let registry = meetingDetectionRegistry {
            let outputs = meetingDetectionDetector.handle(
                event: event,
                registry: registry,
                settings: meetingDetectionSettings,
                prerequisites: meetingDetectionPrerequisites()
            )
            processMeetingDetectionOutputs(outputs, registry: registry)
        } else {
            meetingDetectionDetector.reconcile(event: event)
        }
        await advanceMeetingDetection(reason: "mic_event")
    }

    @MainActor
    private func advanceMeetingDetection(reason _: String) async {
        let registry = meetingDetectionRegistry
        let outputs = meetingDetectionDetector.advance(
            registry: registry,
            settings: meetingDetectionSettings,
            prerequisites: meetingDetectionPrerequisites()
        )
        processMeetingDetectionOutputs(outputs, registry: registry)
        stopStaleMeetingDetectionRecordingIfNeeded(now: Date())
    }

    @MainActor
    private func processMeetingDetectionOutputs(
        _ outputs: [MacOSMeetingActivityDetectorOutput],
        registry: MeetingTargetRegistryDocument?
    ) {
        var didHandleRecordingTrigger = false
        for output in outputs {
            switch output {
            case .promptEligible(let targetID, let bundleID):
                guard let registry else { continue }
                AppLog.writeRaw(
                    event: "meeting_detection.detector_offer",
                    detail: "kind=prompt targetId=\(targetID) bundleID=\(bundleID)"
                )
                guard manuallyStoppedMeetingDetectionBundleID != bundleID else {
                    recordMeetingDetectionConsumerOutcome(
                        bundleID: bundleID,
                        outcome: .terminal(reason: "manually_stopped_current_meeting")
                    )
                    continue
                }
                guard DesktopNotificationPresenter.shared.isPresentationAvailable,
                      !permissionSetupBlocksRecording,
                      !didHandleRecordingTrigger,
                      meetingDetectionPrompt == nil,
                      !meetingDetectionTriggerInProgress,
                      !calendarPromptRecordingIsActive
                else {
                    recordMeetingDetectionConsumerOutcome(
                        bundleID: bundleID,
                        outcome: .retryable(reason: "consumer_busy")
                    )
                    continue
                }
                didHandleRecordingTrigger = true
                let displayName = registry.targets.first { $0.id == targetID }?.displayName ?? bundleID
                let prompt = MeetingDetectionPrompt(
                    targetID: targetID,
                    bundleID: bundleID,
                    displayName: displayName
                )
                meetingDetectionPrompt = prompt
                presentMeetingDetectionPrompt(prompt)
                guard meetingDetectionPromptToken != nil else { continue }
                recordMeetingDetectionConsumerOutcome(bundleID: bundleID, outcome: .accepted)
                meetingDetectionStatus = .meetingFound(displayName)
            case .autoRecordEligible(let targetID, let bundleID):
                guard let registry else { continue }
                AppLog.writeRaw(
                    event: "meeting_detection.detector_offer",
                    detail: "kind=auto_record targetId=\(targetID) bundleID=\(bundleID)"
                )
                guard manuallyStoppedMeetingDetectionBundleID != bundleID else {
                    recordMeetingDetectionConsumerOutcome(
                        bundleID: bundleID,
                        outcome: .terminal(reason: "manually_stopped_current_meeting")
                    )
                    continue
                }
                guard !permissionSetupBlocksRecording,
                      !didHandleRecordingTrigger,
                      meetingDetectionPrompt == nil,
                      !meetingDetectionTriggerInProgress,
                      !calendarPromptRecordingIsActive
                else {
                    recordMeetingDetectionConsumerOutcome(
                        bundleID: bundleID,
                        outcome: .retryable(reason: "consumer_busy")
                    )
                    continue
                }
                didHandleRecordingTrigger = true
                meetingDetectionTriggerInProgress = true
                let displayName = registry.targets.first { $0.id == targetID }?.displayName ?? bundleID
                Task { @MainActor in
                    defer { meetingDetectionTriggerInProgress = false }
                    guard let decision = currentMeetingDetectionStartDecision(
                        targetID: targetID,
                        bundleID: bundleID,
                        displayName: displayName,
                        reason: .savedTargetPolicy
                    ) else {
                        meetingDetectionStatus = .blocked
                        recordMeetingDetectionConsumerOutcome(
                            bundleID: bundleID,
                            outcome: .retryable(reason: "current_start_decision_blocked")
                        )
                        return
                    }
                    let outcome = await startManualRecording(
                        meetingDetectionTarget: decision
                    )
                    recordMeetingDetectionConsumerOutcome(bundleID: bundleID, outcome: outcome)
                    if outcome == .accepted {
                        meetingDetectionStatus = .configuredForApp(displayName)
                    }
                }
                meetingDetectionStatus = .detecting(displayName)
            case .candidateObserved(
                bundleID: let bundleID,
                score: let score,
                observation: let observation,
                decision: let decision
            ):
                guard let registry else { continue }
                AppLog.writeRaw(
                    event: "meeting_detection.detector_offer",
                    detail: "kind=candidate bundleID=\(bundleID) score=\(score)"
                )
                do {
                    _ = try meetingDetectionRollupStore.recordObservation(
                        observation,
                        decision: decision,
                        registryVersion: registry.registryVersion,
                        settings: meetingDetectionSettings
                    )
                    recordMeetingDetectionConsumerOutcome(bundleID: observation.bundleID, outcome: .accepted)
                    Task { await uploadMeetingDetectionTelemetry(reason: "candidate_observed") }
                    meetingDetectionStatus = .candidate
                } catch {
                    recordMeetingDetectionConsumerOutcome(
                        bundleID: observation.bundleID,
                        outcome: .retryable(reason: "local_rollup_unavailable")
                    )
                    AppLog.writeRaw(event: "meeting_detection.rollup_failed", detail: "error=local_rollup_unavailable")
                }
            case .suppressed(let bundleID, let reason):
                AppLog.writeRaw(
                    event: "meeting_detection.detector_offer",
                    detail: "kind=suppressed bundleID=\(bundleID) reason=\(reason)"
                )
                let retryableReasons: Set<String> = [
                    RecordingStartBlocker.alreadyRecording.rawValue,
                    RecordingStartBlocker.captureUnavailable.rawValue,
                    RecordingStartBlocker.indicatorUnavailable.rawValue,
                    RecordingStartBlocker.permissionDenied.rawValue,
                    RecordingStartBlocker.policyDisabled.rawValue,
                    RecordingStartBlocker.storageUnsafe.rawValue,
                    "one_action_stop_unavailable",
                    "capture_prerequisite_blocked",
                ]
                recordMeetingDetectionConsumerOutcome(
                    bundleID: bundleID,
                    outcome: retryableReasons.contains(reason)
                        ? .retryable(reason: reason)
                        : .terminal(reason: reason)
                )
                meetingDetectionStatus = meetingDetectionStatusText()
            case .ended(let bundleID):
                AppLog.writeRaw(
                    event: "meeting_detection.candidate_ended",
                    detail: "bundleID=\(bundleID) result=all_sources_inactive"
                )
                if meetingDetectionPrompt?.bundleID == bundleID {
                    dismissMeetingDetectionPrompt()
                }
                if manuallyStoppedMeetingDetectionBundleID == bundleID {
                    manuallyStoppedMeetingDetectionBundleID = nil
                }
                stopMeetingDetectionRecordingIfNeeded(bundleID: bundleID)
                meetingDetectionStatus = meetingDetectionStatusText()
            }
        }
    }

    @MainActor
    private func recordMeetingDetectionConsumerOutcome(
        bundleID: String,
        outcome: MacOSMeetingActivityDetectorConsumerOutcome
    ) {
        meetingDetectionDetector.recordConsumerOutcome(bundleID: bundleID, outcome: outcome)
        let detail: String
        switch outcome {
        case .accepted:
            detail = "bundleID=\(bundleID) result=accepted retryable=false"
        case .retryable(let reason):
            detail = "bundleID=\(bundleID) result=rejected reason=\(reason) retryable=true"
        case .terminal(let reason):
            detail = "bundleID=\(bundleID) result=rejected reason=\(reason) retryable=false"
        }
        AppLog.writeRaw(event: "meeting_detection.consumer_outcome", detail: detail)
    }

    @MainActor
    private func stopMeetingDetectionRecordingIfNeeded(bundleID: String) {
        guard activeMeetingDetectionBundleID == bundleID else { return }
        if recordingStartInProgress {
            pendingMeetingDetectionStopBundleID = bundleID
            AppLog.writeRaw(
                event: "meeting_detection.recording_stop_deferred",
                detail: "bundleID=\(bundleID) reason=start_in_progress"
            )
            return
        }
        guard let session = captureSession,
              session.triggerEvidence["meetingDetectionBundleId"] == bundleID,
              CaptureStatusItem.showsStopButton(for: session)
        else {
            return
        }
        guard pendingMeetingDetectionStopBundleID != bundleID else { return }
        pendingMeetingDetectionStopBundleID = bundleID
        AppLog.writeRaw(
            event: "meeting_detection.recording_stop_requested",
            detail: "sessionId=\(session.id) bundleID=\(bundleID) reason=meeting_ended"
        )
        Task {
            await stopManualRecording(
                reason: .meetingEnded,
                evidenceInitiator: .systemFailClosed,
                enqueueReason: "meeting_detection_target_ended"
            )
        }
    }

    @MainActor
    private func reconcileMeetingDetectionRecording(
        activeBundleIDs: Set<String>,
        observedAt: Date
    ) {
        if let activeMeetingDetectionBundleID, activeBundleIDs.contains(activeMeetingDetectionBundleID) {
            lastMeetingDetectionEvidenceAt = observedAt
        }
        // Absence and manual suppression end together through the detector's 15-second grace.
    }

    @MainActor
    private func stopStaleMeetingDetectionRecordingIfNeeded(now: Date) {
        guard let bundleID = activeMeetingDetectionBundleID,
              let lastMeetingDetectionEvidenceAt,
              MacOSMeetingActivityDetector.recordingEvidenceExpired(lastObservedAt: lastMeetingDetectionEvidenceAt, now: now)
        else { return }
        AppLog.writeRaw(
            event: "meeting_detection.recording_stop_requested",
            detail: "bundleID=\(bundleID) reason=evidence_timeout"
        )
        stopMeetingDetectionRecordingIfNeeded(bundleID: bundleID)
    }

    @MainActor
    private func uploadMeetingDetectionTelemetry(reason: String) async {
        configureMeetingDetectionUploaderIfNeeded()
        guard let uploader = meetingDetectionTelemetryUploader else { return }
        do {
            let outcome = try await uploader.uploadPending()
            AppLog.writeRaw(
                event: "meeting_detection.telemetry_upload_completed",
                detail: "reason=\(reason) uploadedCount=\(outcome.uploadedCount) skipped=\(outcome.skippedReason != nil)"
            )
        } catch {
            AppLog.writeRaw(event: "meeting_detection.telemetry_upload_failed", detail: "reason=\(reason) error=upload_unavailable")
        }
    }

    @MainActor
    private func meetingDetectionPrerequisites() -> MeetingDetectionCapturePrerequisites {
        let currentMicrophone = microphoneCaptureService.preflight(sessionId: "meeting-detection-preflight")
        let currentSystemAudio = effectiveSystemAudioPermissionState(
            systemAudioPermissionAuthorizer.currentPermissionState()
        )
        let permissionGate = systemAudioPermissionGate.evaluate(
            microphone: currentMicrophone.permissionState,
            systemAudio: currentSystemAudio
        )
        let prerequisite = evaluatedMeetingDetectionRecordingPrerequisite(
            permissions: permissionGate.snapshot
        )
        return MeetingDetectionCapturePrerequisites(
            recordingAlreadyActive: calendarPromptRecordingIsActive,
            visibleRecordingStateAvailable: prerequisite.indicatorAvailable,
            oneActionStopAvailable: meetingDetectionOneActionStopAvailable,
            captureRouteReady: DesktopNotificationPresenter.shared.isPresentationAvailable && !permissionSetupBlocksRecording && !recordingStartInProgress && !recordingStopInProgress,
            recordingPrerequisite: prerequisite
        )
    }

    @MainActor
    private var meetingDetectionOneActionStopAvailable: Bool {
        !recordingStartInProgress && !recordingStopInProgress
    }

    @MainActor
    private var meetingDetectionVisibleIndicatorAvailable: Bool {
        guard let captureSession else { return true }
        return captureSession.visibleIndicatorState != .hidden ||
            CaptureControlView.shouldShowRecordButton(for: captureSession)
    }

    private func evaluatedMeetingDetectionRecordingPrerequisite(
        permissions: SystemAudioPermissionSnapshot,
        sourceAppIsCurrent: Bool = true,
        storageRisk: LocalBufferRiskState? = nil
    ) -> RecordingPrerequisiteSnapshot {
        return RecordingPrerequisiteGate().evaluate(
            RecordingPrerequisiteSnapshot(
                policyAllowsRecording: true,
                microphonePermissionGranted: permissions.microphone == .granted,
                systemAudioPermissionGranted: permissions.systemAudio == .granted,
                storageRisk: storageRisk ?? meetingDetectionStorageRisk(),
                indicatorAvailable: meetingDetectionVisibleIndicatorAvailable,
                sourceAppEligibility: sourceAppIsCurrent ? .eligible : .ineligible,
                evaluatedAt: Date()
            )
        )
    }

    @MainActor
    private func configureLocalFootprintProviderIfNeeded() {
        guard localFootprintProvider == nil else { return }
        localFootprintProvider = LocalRecordingFootprintProvider(
            rootURL: desktopUploadQueueService.recordingsRootURL
        )
    }

    @MainActor
    @discardableResult
    private func refreshLocalFootprintRisk(force: Bool = true) async -> LocalBufferRiskState {
        configureLocalFootprintProviderIfNeeded()
        guard let localFootprintProvider else {
            localFootprintRisk = .mustDegradeOrStop
            storageWarning = nil
            return .mustDegradeOrStop
        }
        localFootprintRefreshCount += 1
        defer { localFootprintRefreshCount -= 1 }
        let risk = force
            ? await localFootprintProvider.refresh()
            : await localFootprintProvider.risk()
        localFootprintRisk = risk
        localFootprintMeasuredAt = Date()
        storageWarning = CaptureControlView.storageWarningText(for: risk)
        if force, risk != .healthy {
            Task { await runLocalCacheEviction(trigger: .footprintRefresh) }
        }
        return risk
    }

    @MainActor
    private func localCacheScheduler() -> LocalCacheEvictionScheduler {
        if let localCacheEvictionScheduler { return localCacheEvictionScheduler }
        let queueService = desktopUploadQueueService
        let client = DesktopUploadClient.configuredFromEnvironment()
        let cleanup = makeLocalCacheCleanupService()
        let loader = LocalCacheEvictionCandidateLoader(
            queueURL: queueService.queueFileURL,
            recordingsRootURL: queueService.recordingsRootURL,
            client: client,
            scopeProvider: { queueService.deletionScopeFence().scope }
        )
        let scheduler = LocalCacheEvictionScheduler(
            footprintProvider: LocalCacheEvictionRuntime.footprintProvider(
                rootURL: queueService.recordingsRootURL
            ),
            settingsProvider: { LocalCacheEvictionSettings.snapshot() },
            candidateProvider: { await loader.load() },
            evictor: { candidate in
                await cleanup.cleanup(itemID: candidate.itemID, action: .automaticEviction)
            }
        )
        localCacheEvictionScheduler = scheduler
        return scheduler
    }

    @MainActor
    private func makeLocalCacheCleanupService() -> LocalCacheCleanupService {
        let queueService = desktopUploadQueueService
        return LocalCacheCleanupService(
            queueURL: queueService.queueFileURL,
            recordingsRootURL: queueService.recordingsRootURL,
            client: DesktopUploadClient.configuredFromEnvironment(),
            fenceProvider: {
                let current = queueService.deletionScopeFence()
                return LocalCacheCleanupScopeFence(
                    scope: current.scope,
                    generation: current.generation
                ) {
                    queueService.isDeletionScopeCurrent(
                        scope: current.scope,
                        generation: current.generation
                    )
                }
            }
        )
    }

    @MainActor
    private func presentLocalCacheCleanupConfirmation(itemID: String, bytes: Int64) {
        let size = LocalCacheByteFormat.string(from: bytes)
        let alert = NSAlert()
        alert.messageText = LocalCacheCleanupCopy.confirmationTitle
        alert.informativeText = LocalCacheCleanupCopy.confirmationBody +
            "\n\n" + LocalCacheCleanupCopy.spaceLine(size: size)
        alert.addButton(withTitle: LocalCacheCleanupCopy.confirmButtonTitle(size: size))
        alert.addButton(withTitle: LocalCacheCleanupCopy.cancelTitle)
        alert.alertStyle = .warning
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        Task { _ = await cleanupLocalTranscription(itemID: itemID) }
    }

    @MainActor
    private func cleanupLocalTranscription(itemID: String) async -> LocalCacheCleanupOutcome {
        let outcome = await makeLocalCacheCleanupService().cleanup(
            itemID: itemID,
            action: .manualCleanup
        )
        switch outcome {
        case .completed, .noop:
            uploadQueueItems = (try? desktopUploadQueueService.loadItems()) ?? uploadQueueItems
            refreshLocalRecordingRows(for: uploadQueueItems)
        default:
            break
        }
        AppLog.writeRaw(event: "local_cache.cleanup", detail: cleanupLogDetail(outcome))
        return outcome
    }

    private func cleanupLogDetail(_ outcome: LocalCacheCleanupOutcome) -> String {
        switch outcome {
        case .completed(let bytes):
            return "action=manual_cleanup outcome=completed bytes=\(bytes)"
        case .noop:
            return "action=manual_cleanup outcome=noop"
        case .unexpectedMissing:
            return "action=manual_cleanup outcome=unexpected_missing"
        case .scopeChanged:
            return "action=manual_cleanup outcome=scope_changed"
        case .localFileChanged:
            return "action=manual_cleanup outcome=local_file_changed"
        case .notEligible(let primaryReason, _):
            return "action=manual_cleanup outcome=not_eligible reason=\(primaryReason.rawValue)"
        case .failed(let code):
            return "action=manual_cleanup outcome=failed code=\(code)"
        }
    }

    @MainActor
    private func localCacheStatus() async -> LocalCacheStatusPresentation? {
        await localCacheScheduler().status()
    }

    @MainActor
    private func probeLocalCacheCleanupAvailability(
        items: [DesktopUploadQueueItem]
    ) async -> Set<String> {
        let queueService = desktopUploadQueueService
        let probe = LocalCacheCleanupAvailabilityProbe(
            queueURL: queueService.queueFileURL,
            recordingsRootURL: queueService.recordingsRootURL
        )
        return await probe.offerableItemIDs(among: items)
    }

    @MainActor
    private func setLocalCacheAutoEvictionEnabled(_ enabled: Bool) {
        UserDefaults.standard.set(enabled, forKey: LocalCacheEvictionSettings.userDefaultsKey)
        AppLog.writeRaw(event: "local_cache.setting", detail: "auto_eviction_enabled=\(enabled)")
        localCacheScheduler().notify(.footprintRefresh)
    }

    @MainActor
    private func runLocalCacheEviction(trigger: LocalCacheEvictionTrigger) async {
        let result = await localCacheScheduler().run(trigger)
        guard case .completed(_, let deleted, let freedBytes) = result, deleted > 0 else {
            return
        }
        uploadQueueItems = (try? desktopUploadQueueService.loadItems()) ?? uploadQueueItems
        refreshLocalRecordingRows(for: uploadQueueItems)
        if let localFootprintProvider {
            await localFootprintProvider.invalidate()
        }
        AppLog.writeRaw(
            event: "local_cache.eviction",
            detail: "trigger=\(trigger.rawValue) deleted=\(deleted) freed_bytes=\(freedBytes)"
        )
    }

    @MainActor
    private func meetingDetectionStorageRisk() -> LocalBufferRiskState {
        if let risk = MeetingDetectionFootprintFreshness.freshRisk(
            measuredAt: localFootprintMeasuredAt,
            risk: localFootprintRisk
        ) {
            return risk
        }
        // The detection loop only reads this value. Schedule a fresh measurement
        // so a long background stay cannot leave auto-record suppressed until an
        // unrelated queue event happens.
        Task { await refreshLocalFootprintRisk(force: true) }
        return .mustDegradeOrStop
    }

    @MainActor
    private func meetingDetectionStatusText() -> MeetingDetectionStatus {
        guard meetingDetectionRegistry != nil else {
            return .unavailable
        }
        return .configured
    }

    @MainActor
    private func presentMeetingDetectionPrompt(_ prompt: MeetingDetectionPrompt) {
        let token = UUID()
        let authEpoch = DesktopNotificationPresenter.shared.authEpoch
        meetingDetectionPromptToken = token
        meetingDetectionPromptRememberChoice = false
        let shown = DesktopNotificationPresenter.shared.presentRecordingPrompt(
            displayName: prompt.displayName,
            rememberChoice: false,
            onStart: { [self] in
                guard isCurrentMeetingDetectionPrompt(prompt, token: token) else { return }
                self.acceptMeetingDetectionPrompt(
                    prompt,
                    autoRecordOptIn: self.meetingDetectionPromptRememberChoice,
                    reason: .promptButton
                )
            },
            onDismiss: { [self] in
                guard isCurrentMeetingDetectionPrompt(prompt, token: token) else { return }
                self.dismissMeetingDetectionPrompt(prompt, rememberChoice: false, reason: .userSkipped)
            },
            onRememberChoiceChanged: { [self] value in
                guard isCurrentMeetingDetectionPrompt(prompt, token: token) else { return }
                self.meetingDetectionPromptRememberChoice = value
            },
            isStillCurrent: { [self] in
                isCurrentMeetingDetectionPrompt(prompt, token: token)
            },
            onExpire: { [self] in
                guard isCurrentMeetingDetectionPrompt(prompt, token: token) else { return }
                if prompt.allowTimeoutAutoStart {
                    self.acceptMeetingDetectionPrompt(
                        prompt,
                        autoRecordOptIn: false,
                        reason: .promptTimeout
                    )
                } else {
                    self.dismissMeetingDetectionPrompt(prompt, rememberChoice: false, reason: .userSkipped)
                }
            },
            onSkip: { [self] rememberChoice in
                guard isCurrentMeetingDetectionPrompt(prompt, token: token) else { return }
                self.dismissMeetingDetectionPrompt(prompt, rememberChoice: rememberChoice, reason: .userSkipped)
            },
            onInvalidated: { [self] in
                guard isCurrentMeetingDetectionPrompt(prompt, token: token) else { return }
                if DesktopNotificationPresenter.shared.authEpoch != authEpoch {
                    self.dismissMeetingDetectionPrompt(retryableReason: "registry_unavailable")
                } else {
                    self.dismissMeetingDetectionPrompt(prompt, reason: .invalidated)
                }
            }
        )
        guard shown else {
            if isCurrentMeetingDetectionPrompt(prompt, token: token) {
                dismissMeetingDetectionPrompt(prompt, reason: .presentationUnavailable)
            }
            return
        }
        AppLog.writeRaw(
            event: "meeting_detection.prompt_presented",
            detail: "targetId=\(prompt.targetID) bundleID=\(prompt.bundleID)"
        )
    }

    @MainActor
    private func isCurrentMeetingDetectionPrompt(_ prompt: MeetingDetectionPrompt, token: UUID) -> Bool {
        meetingDetectionPromptToken == token && meetingDetectionPrompt?.id == prompt.id
    }

    @MainActor
    private func dismissMeetingDetectionPrompt(retryableReason: String? = nil) {
        if let meetingDetectionPrompt {
            if let retryableReason {
                recordMeetingDetectionConsumerOutcome(
                    bundleID: meetingDetectionPrompt.bundleID,
                    outcome: .retryable(reason: retryableReason)
                )
            }
            AppLog.writeRaw(
                event: "meeting_detection.prompt_dismissed",
                detail: "targetId=\(meetingDetectionPrompt.targetID) bundleID=\(meetingDetectionPrompt.bundleID)"
            )
        }
        meetingDetectionPromptToken = nil
        meetingDetectionPrompt = nil
        meetingDetectionPromptRememberChoice = false
        DesktopNotificationPresenter.shared.dismissRecordingPrompt()
    }

    @MainActor
    private func dismissMeetingDetectionPrompt(
        _ prompt: MeetingDetectionPrompt,
        rememberChoice: Bool = false,
        reason: MeetingDetectionPromptDismissReason = .userSkipped
    ) {
        let shouldPersistChoice = rememberChoice && reason == .userSkipped
        let decision = MeetingDetectionPromptDecision(action: .skip, rememberChoice: shouldPersistChoice)
        if let rule = decision.persistedRule {
            let saved: Bool
            if prompt.isHeuristic {
                saved = saveCustomMeetingDetectionRule(rule, targetID: prompt.targetID, displayName: prompt.displayName)
            } else {
                saved = saveMeetingDetectionRule(rule, targetID: prompt.targetID)
            }
            if !saved {
                meetingDetectionStatus = .notSaved
            }
        }
        recordMeetingDetectionConsumerOutcome(
            bundleID: prompt.bundleID,
            outcome: .terminal(reason: reason.rawValue)
        )
        dismissedFusedCandidateKeys.insert("\(prompt.targetID):\(prompt.bundleID)")
        dismissMeetingDetectionPrompt()
    }

    @MainActor
    private func acceptMeetingDetectionPrompt(
        _ prompt: MeetingDetectionPrompt,
        autoRecordOptIn: Bool,
        reason: MeetingDetectionStartReason
    ) {
        AppLog.writeRaw(
            event: "meeting_detection.prompt_accepted",
            detail: "targetId=\(prompt.targetID) bundleID=\(prompt.bundleID) autoRecordOptIn=\(autoRecordOptIn) reason=\(reason.rawValue)"
        )
        let decision = MeetingDetectionPromptDecision(
            action: reason == .promptButton ? .start : .timeout,
            rememberChoice: autoRecordOptIn
        )
        if let rule = decision.persistedRule {
            let saved: Bool
            if prompt.isHeuristic {
                saved = saveCustomMeetingDetectionRule(rule, targetID: prompt.targetID, displayName: prompt.displayName)
            } else {
                saved = saveMeetingDetectionRule(rule, targetID: prompt.targetID)
            }
            if !saved {
                meetingDetectionStatus = .notSaved
            }
        }
        if decision.persistedRule == .always {
            // Пользователь включил авто-запись: веха отправляется из этого пути.
            Task {
                await activationReporter.noteAutorecordEnabled(
                    policyState: "enabled",
                    previousState: "disabled",
                    source: "prompt_button",
                    surface: "meeting_detection_prompt"
                )
            }
        }
        let notificationEpoch = DesktopNotificationPresenter.shared.presentationEpoch
        let authEpoch = DesktopNotificationPresenter.shared.authEpoch
        dismissMeetingDetectionPrompt()
        Task {
            guard notificationEpoch == DesktopNotificationPresenter.shared.presentationEpoch,
                  authEpoch == DesktopNotificationPresenter.shared.authEpoch,
                  DesktopNotificationPresenter.shared.isPresentationAvailable else { return }
            guard let decision = currentMeetingDetectionStartDecision(
                targetID: prompt.targetID,
                bundleID: prompt.bundleID,
                displayName: prompt.displayName,
                reason: reason
            ) else {
                meetingDetectionStatus = .failed
                recordMeetingDetectionConsumerOutcome(
                    bundleID: prompt.bundleID,
                    outcome: .retryable(reason: "current_prompt_decision_blocked")
                )
                DesktopNotificationPresenter.shared.reconcileCard()
                return
            }
            let outcome = await startManualRecording(
                meetingDetectionTarget: decision
            )
            recordMeetingDetectionConsumerOutcome(bundleID: prompt.bundleID, outcome: outcome)
            if outcome != .accepted {
                DesktopNotificationPresenter.shared.reconcileCard()
            }
        }
    }

    @MainActor
    private func currentMeetingDetectionStartDecision(
        targetID: String,
        bundleID: String,
        displayName: String,
        reason: MeetingDetectionStartReason
    ) -> MeetingDetectionRecordingTarget? {
        guard DesktopNotificationPresenter.shared.isPresentationAvailable,
              !permissionSetupBlocksRecording,
              meetingDetectionSettings.allowsDetectorAssistedStart(reason: reason, targetID: targetID),
              meetingDetectionDetector.isActive(bundleID: bundleID) || activeMeetingDetectionFusedBundles.contains(bundleID),
              let registry = meetingDetectionRegistry
        else {
            return nil
        }
        let isVerifiedNative: Bool = {
            guard let target = registry.target(forBundleID: bundleID) else { return false }
            return target.id == targetID && target.mode == .promptEnabled
        }()
        let isKnownBrowser: Bool = (MeetingServiceCatalog.isBrowserBundleID(bundleID) || MeetingServiceCatalog.isPWABundleID(bundleID)) &&
            registry.targets.contains { $0.id == targetID && $0.isBrowserPromptTarget }
        let isRememberedOrHeuristic = meetingDetectionSettings.customTargetRules[targetID] != nil ||
            targetID.hasPrefix("heuristic_") ||
            targetID.hasPrefix("web_") ||
            targetID.hasPrefix("calendar_assisted_")
        guard isVerifiedNative || isKnownBrowser || isRememberedOrHeuristic else {
            return nil
        }
        return MeetingDetectionRecordingTarget(
            targetID: targetID,
            bundleID: bundleID,
            displayName: displayName,
            reason: reason,
            authEpoch: DesktopNotificationPresenter.shared.authEpoch,
            presentationEpoch: DesktopNotificationPresenter.shared.presentationEpoch
        )
    }

    @MainActor
    private func isCurrentMeetingDetectionDecision(_ decision: MeetingDetectionRecordingTarget) -> Bool {
        let current = currentMeetingDetectionStartDecision(
            targetID: decision.targetID,
            bundleID: decision.bundleID,
            displayName: decision.displayName,
            reason: decision.reason
        )
        return MeetingDetectionAppModule.allowsPendingStart(
            decisionIsCurrent: current == decision,
            bundleID: decision.bundleID,
            pendingStopBundleID: pendingMeetingDetectionStopBundleID
        )
    }

    @MainActor
    @discardableResult
    private func saveMeetingDetectionRule(_ rule: AutomaticRecordingRule, targetID: String) -> Bool {
        do {
            meetingDetectionSettings = try meetingDetectionSettingsStore.update {
                $0.setRecordingRule(rule, for: targetID)
            }
            NotificationCenter.default.post(name: .twoBrainRecMeetingDetectionSettingsDidChange, object: nil)
            return true
        } catch {
            AppLog.writeRaw(event: "meeting_detection.settings_save_failed", detail: "error=settings_unavailable")
            return false
        }
    }

    @MainActor
    @discardableResult
    private func startManualRecording(
        calendarContextEventId: String? = nil,
        calendarMatchDecisionIntent: DesktopCalendarMatchDecisionIntent = .automatic,
        meetingDetectionTarget: MeetingDetectionRecordingTarget? = nil
    ) async -> MacOSMeetingActivityDetectorConsumerOutcome {
        if let meetingDetectionTarget, !isCurrentMeetingDetectionDecision(meetingDetectionTarget) {
            recordingBlocker = .init(kind: .capture, message: GrafL10n.tr("content.startBlocked.staleDecision"))
            AppLog.writeRaw(
                event: AuditEventName.recordingStartBlocked.rawValue,
                detail: "reason=meeting_detection_decision_stale startReason=\(meetingDetectionTarget.reason.rawValue)"
            )
            return .retryable(reason: "meeting_detection_decision_stale")
        }
        guard !recordingStartInProgress, !recordingStopInProgress else {
            return .retryable(reason: "recording_transition_in_progress")
        }
        if let captureSession, CaptureStatusItem.showsStopButton(for: captureSession) {
            return .retryable(reason: RecordingStartBlocker.alreadyRecording.rawValue)
        }
        guard !permissionSetupBlocksRecording else {
            return .retryable(reason: "permission_setup_in_progress")
        }
        DesktopNotificationPresenter.shared.dismissShortRecording()
        refreshPermissionOnboarding(reason: "recording_start_preflight")
        guard effectivePermissionOnboardingStatus.isReady else {
            if meetingDetectionTarget == nil { presentPermissionSetup() }
            return .retryable(reason: RecordingStartBlocker.permissionDenied.rawValue)
        }
        activeCalendarContextEventId = calendarContextEventId
        activeCalendarMatchAttemptId = nil
        activeCalendarMatchLocalRecordingId = nil
        if meetingDetectionTarget == nil {
            activeMeetingDetectionTitle = nil
            activeMeetingDetectionProviderFamily = nil
        }
        let detectorBundleID = meetingDetectionTarget?.bundleID
        if let detectorBundleID {
            activeMeetingDetectionBundleID = detectorBundleID
            pendingMeetingDetectionStopBundleID = nil
            lastMeetingDetectionEvidenceAt = Date()
        }
        var detectorRecordingStarted = false
        recordingStartInProgress = true
        defer {
            recordingStartInProgress = false
            if let detectorBundleID {
                finishMeetingDetectionStart(
                    bundleID: detectorBundleID,
                    succeeded: detectorRecordingStarted
                )
            }
        }

        localRecordingManifest = nil
        recordingBlocker = nil
        let measuredStorageRisk = await refreshLocalFootprintRisk()
        let scopeApproval: CaptureScopeApproval
        do {
            if let meetingDetectionTarget {
                scopeApproval = try captureScopeApprovalService.approveDetectorAssistedMeetingTarget(
                    sourceDisplayName: meetingDetectionTarget.displayName,
                    startReason: meetingDetectionTarget.reason
                )
            } else {
                scopeApproval = try captureScopeApprovalService.approve(
                    scopeKind: .display,
                    sourceDisplayName: "Current display/system audio",
                    approvalMode: .userConfirmedSuggestedScope,
                    eligibleReason: .manualMeetingScope
                )
            }
        } catch {
            recordingBlocker = .init(kind: .capture, message: GrafL10n.tr("content.startBlocked.scopeFailed"))
            return .terminal(reason: "scope_approval_failed")
        }
        do {
            let preparing = if let meetingDetectionTarget {
                try captureController.beginDetectorAssistedPreparing(
                    targetID: meetingDetectionTarget.targetID,
                    bundleID: meetingDetectionTarget.bundleID,
                    displayName: meetingDetectionTarget.displayName,
                    startReason: meetingDetectionTarget.reason,
                    policySnapshotRef: meetingDetectionTarget.reason == .promptButton
                        ? "prompt_button_user_confirmation"
                        : "local_automatic_recording_rule_v1",
                    authorizationEvidence: meetingDetectionTarget.authorizationEvidence
                )
            } else {
                try captureController.beginPreparing(
                    mode: .audioRecording,
                    sourceAppEligibility: .eligible
                )
            }
            captureSession = preparing
        } catch {
            recordingBlocker = .init(kind: .capture, message: GrafL10n.format("content.startBlocked.withReason", ["reason": recordingStartFailureMessage(for: error)]))
            return .terminal(reason: "capture_preparing_failed")
        }
        let resolvedMicrophoneSelection = microphoneCaptureService.resolveRecordingMicrophoneSelection(
            selectedInputDeviceId: selectedRecordingMicrophoneDeviceId
        )
        recordingMicrophoneSelection = resolvedMicrophoneSelection
        guard resolvedMicrophoneSelection.isAccepted else {
            let recoveryCopy = CaptureControlView.recordingMicrophoneRecoveryCopy(
                for: resolvedMicrophoneSelection
            ) ?? GrafL10n.tr("content.startBlocked.chooseOtherMic")
            if let blocked = try? captureController.blockStart(
                reason: .captureFailed,
                recoveryAction: recoveryCopy
            ) {
                captureSession = blocked
            }
            recordingBlocker = .init(kind: .source, message: GrafL10n.format("content.startBlocked.withReason", ["reason": recoveryCopy]))
            return resolvedMicrophoneSelection.rejectionReason == .deviceUnavailable
                ? .retryable(reason: RecordingStartBlocker.captureFailed.rawValue)
                : .terminal(reason: RecordingStartBlocker.captureFailed.rawValue)
        }
        let microphoneSession = microphoneCaptureService.preflight(
            sessionId: "pending",
            inputDeviceId: resolvedMicrophoneSelection.inputDeviceId,
            inputDisplayName: resolvedMicrophoneSelection.inputDisplayName ?? SystemAudioStatusLabels.defaultMicrophoneName
        )
        let observedSystemAudioPermissionState = systemAudioPermissionAuthorizer.currentPermissionState()
        let systemAudioPermissionState = effectiveSystemAudioPermissionState(
            observedSystemAudioPermissionState
        )
        let permissionGate = systemAudioPermissionGate.evaluate(
            microphone: microphoneSession.permissionState,
            systemAudio: systemAudioPermissionState
        )
        let prerequisite = evaluatedMeetingDetectionRecordingPrerequisite(
            permissions: permissionGate.snapshot,
            sourceAppIsCurrent: meetingDetectionTarget.map { isCurrentMeetingDetectionDecision($0) } ?? true,
            storageRisk: measuredStorageRisk
        )

        do {
            guard prerequisite.allowsRecording && permissionGate.allowsAcceptedRecording else {
                let blocked = try captureController.blockStart(
                    reason: permissionGate.allowsAcceptedRecording ? prerequisite.blockedReason : .permissionDenied,
                    recoveryAction: permissionGate.presentation?.message ??
                        prerequisite.recoveryAction ??
                        GrafL10n.tr("content.startBlocked.checkSettings")
                )
                captureSession = blocked
                recordingEvidenceEvents.append(
                    RecordingEvidenceService().startBlocked(
                        session: blocked,
                        prerequisite: prerequisite,
                        initiator: meetingDetectionTarget?.evidenceInitiator ?? .user
                    )
                )
                if let presentation = permissionGate.presentation {
                    recordingBlocker = .init(
                        kind: .permission,
                        message: "\(presentation.title). \(presentation.message)"
                    )
                } else {
                    recordingBlocker = recordingBlockerPresentation(for: prerequisite)
                }
                AppLog.writeRaw(
                    event: AuditEventName.recordingStartBlocked.rawValue,
                    detail: "reason=\(permissionGate.allowsAcceptedRecording ? prerequisite.blockedReason.rawValue : RecordingStartBlocker.permissionDenied.rawValue) microphonePermission=\(permissionGate.snapshot.microphone.rawValue) systemAudioPermission=\(permissionGate.snapshot.systemAudio.rawValue) action=\(permissionGate.presentation?.recoveryAction.rawValue ?? prerequisite.recoveryAction ?? "none")"
                )
                let blocker = permissionGate.allowsAcceptedRecording
                    ? prerequisite.blockedReason
                    : RecordingStartBlocker.permissionDenied
                switch blocker {
                case .alreadyRecording, .captureUnavailable, .indicatorUnavailable, .policyDisabled, .storageUnsafe:
                    return .retryable(reason: blocker.rawValue)
                case .none, .permissionDenied, .sourceAppIneligible, .captureFailed, .unknown:
                    return .terminal(reason: blocker.rawValue)
                }
            }

            _ = try captureController.markReady(triggerEvidence: [
                "captureSource": "system_audio",
                "scopeApprovalId": scopeApproval.scopeApprovalId,
                "scopeKind": scopeApproval.scopeKind.rawValue,
                "sourceDisplayName": scopeApproval.sourceDisplayName,
                "microphonePermissionState": permissionGate.snapshot.microphone.rawValue,
                "systemAudioPermissionState": permissionGate.snapshot.systemAudio.rawValue,
                "recordingMicrophoneMode": resolvedMicrophoneSelection.mode.rawValue,
                "recordingMicrophoneSelectionResult": resolvedMicrophoneSelection.selectionResult.rawValue,
                "recordingMicrophoneInputDeviceId": resolvedMicrophoneSelection.inputDeviceId ?? "none",
                "recordingMicrophoneInputDisplayName": resolvedMicrophoneSelection.inputDisplayName ?? "unknown",
                "captureArchitecture": "app_owned_system_audio_and_microphone",
                "recordingStartKind": meetingDetectionTarget == nil ? "manual" : "meeting_detection",
                "meetingDetectionTargetId": meetingDetectionTarget?.targetID ?? "none",
                "meetingDetectionBundleId": meetingDetectionTarget?.bundleID ?? "none",
                "externalEgressStarted": "false",
                "transcriptionStarted": "false"
            ])
            let starting = try captureController.start()
            captureSession = starting
            let targetMuteCapability = meetingMuteTruthService.capability(for: scopeApproval.sourceDisplayName)
            let targetMuteEvidence = meetingMuteTruthService.evidence(
                sessionId: starting.id,
                capability: targetMuteCapability,
                limitationCopyShown: true,
                recordedAt: Date()
            )
            let limitationCopyShownAt = Date()
            let recordingStartedAt = Date()
            _ = try await systemAudioCaptureService.start(
                sessionId: starting.id,
                permissionState: permissionGate.snapshot.systemAudio,
                scopeApproval: scopeApproval,
                startedAt: recordingStartedAt
            )
            if let meetingDetectionTarget, !isCurrentMeetingDetectionDecision(meetingDetectionTarget) {
                throw MeetingDetectionStartCancellation.staleDecision
            }
            let incomingSource = systemAudioCaptureService.incomingSampleSource
            let microphoneSource = try microphoneCaptureService.makeAppOwnedMicrophoneSampleSource(
                for: resolvedMicrophoneSelection
            )
            microphoneSource.onMicrophoneRouteChanged = { [weak microphoneSource] deviceName in
                Task { @MainActor in
                    guard let microphoneSource, localRecordingActive, !recordingStopInProgress else { return }
                    let label = (deviceName?.trimmingCharacters(in: .whitespacesAndNewlines)).flatMap { $0.isEmpty ? nil : $0 }
                        ?? GrafL10n.tr("content.builtInMicrophone")
                    let muteController = SystemMicrophoneMuteController.shared
                    let followDefault = microphoneSource.effectiveDeviceUIDForMute == nil
                    if muteController.ownedSnapshot != nil {
                        // Если пользователь был замьючен на старой (в том числе явно выбранной)
                        // гарнитуре, честно переводим статус в recordingOnly и начинаем следить
                        // за новым системным микрофоном, не считая его заглушённым в ОС.
                        muteController.handleActiveInputRebound(
                            to: microphoneSource.activeInputDeviceUID,
                            followDefault: followDefault
                        )
                        microphoneMuteScope = muteController.activeScope
                    } else {
                        muteController.beginMonitoring(selectedDeviceUID: microphoneSource.effectiveDeviceUIDForMute)
                    }
                    AppLog.writeRaw(
                        event: "recording.microphone_rebound",
                        detail: "fallback=system_default"
                    )
                    emitPillNotice(
                        title: GrafL10n.tr("pill.notice.micRebound.title"),
                        subtitle: GrafL10n.format("pill.notice.micRebound.subtitle", ["device": label]),
                        tone: .warning
                    )
                    syncControlPanel()
                }
            }
            microphoneSource.onMicrophoneUnavailable = {
                Task { @MainActor in
                    guard localRecordingActive, !recordingStopInProgress else { return }
                    let recoveryMessage = GrafL10n.tr("content.micUnavailableStopped")
                    if let degraded = try? captureController.markDegraded(
                        source: "microphone",
                        recoveryAction: recoveryMessage
                    ) {
                        captureSession = degraded
                    }
                    AppLog.writeRaw(
                        event: AuditEventName.localRecordingDegraded.rawValue,
                        detail: "reason=microphone_unavailable_after_rebind"
                    )
                    emitPillNotice(
                        title: GrafL10n.tr("pill.notice.micUnavailable.title"),
                        subtitle: GrafL10n.tr("pill.notice.micUnavailable.subtitle"),
                        tone: .warning
                    )
                    let stopped = await stopManualRecording(
                        reason: .failed,
                        evidenceInitiator: .systemFailClosed,
                        enqueueReason: "microphone_disconnected"
                    )
                    if stopped {
                        recordingBlocker = .init(kind: .capture, message: recoveryMessage)
                    }
                    syncControlPanel()
                }
            }
            try microphoneSource.start()
            activeMicrophoneSampleSource = microphoneSource
            localRecordingWriter = LocalRecordingWriter(
                microphoneSampleSourceFactory: { microphoneSource },
                incomingSampleSourceFactory: { incomingSource },
                recordMicrophone: true,
                diagnosticLogger: AppLog.writeCaptureTiming
            )
            let directory = try await localRecordingWriter.startAsync(
                sessionId: starting.id,
                startedAt: recordingStartedAt,
                scopeApproval: scopeApproval,
                permissions: permissionGate.snapshot,
                microphoneSelection: resolvedMicrophoneSelection,
                targetMuteCapability: targetMuteCapability,
                meetingMuteTruthEvidence: [targetMuteEvidence],
                limitationCopyShownAt: limitationCopyShownAt,
                requiresStartAcceptance: meetingDetectionTarget != nil
            )
            if let meetingDetectionTarget, !isCurrentMeetingDetectionDecision(meetingDetectionTarget) {
                throw MeetingDetectionStartCancellation.staleDecision
            }
            let active = try captureController.markCapturing()
            if meetingDetectionTarget != nil {
                try localRecordingWriter.acceptStart(sessionId: starting.id)
            }
            localRecordingActive = true
            captureSession = active
            microphoneMuteScope = .none
            floatingPillNotice = nil
            SystemMicrophoneMuteController.shared.beginMonitoring(
                selectedDeviceUID: activeMicrophoneSampleSource?.effectiveDeviceUIDForMute
            )
            detectorRecordingStarted = meetingDetectionTarget != nil
            if let command = DesktopCalendarResolvePolicy.commandAfterCaptureStarted(
                localRecordingActive: localRecordingActive,
                localRecordingId: directory.directoryId,
                recordingStartedAt: recordingStartedAt,
                decisionIntent: calendarMatchDecisionIntent,
                eventId: calendarContextEventId
            ) {
                activeCalendarMatchLocalRecordingId = command.localRecordingId
                Task {
                    await resolveCalendarContextAfterCaptureStarted(
                        localRecordingId: command.localRecordingId,
                        recordingStartedAt: command.recordingStartedAt,
                        decisionIntent: command.decisionIntent,
                        eventId: command.eventId
                    )
                }
            }
            if let probeBundleID = meetingDetectionTarget?.bundleID {
                activeRecordingDirectoryID = directory.directoryId
                scheduleDelayedTitleReprobe(
                    directoryID: directory.directoryId,
                    bundleID: probeBundleID,
                    serviceName: meetingDetectionTarget?.displayName
                )
            } else {
                activeRecordingDirectoryID = directory.directoryId
            }
            recordingEvidenceEvents.append(
                RecordingEvidenceService().event(
                    for: active,
                    type: .started,
                    initiator: meetingDetectionTarget?.evidenceInitiator ?? .user
                )
            )
            recordingBlocker = nil
            AppLog.writeRaw(
                event: AuditEventName.recordingStarted.rawValue,
                detail: "sessionId=\(active.id) captureSource=system_audio microphoneSource=app_owned scopeApprovalId=\(scopeApproval.scopeApprovalId) indicator=\(active.visibleIndicatorState.rawValue) localRecordingDirectory=\(directory.directoryId)"
            )
            return .accepted
        } catch {
            localRecordingActive = false
            liveRecordingLevels = .inactive
            SystemMicrophoneMuteController.shared.endMonitoringAndRestore(reason: "start_failed")
            microphoneMuteScope = .none
            activeMicrophoneSampleSource?.stop()
            activeMicrophoneSampleSource = nil
            let releasedSystemAudioSession = try? await systemAudioCaptureService.stop()
            var cancellationCleanupFailed = false
            if error is MeetingDetectionStartCancellation {
                // The pending checkpoint already prohibits upload. Finalizing
                // with permissionDenied is best-effort cleanup, not the only
                // durable barrier. Never enqueue under the next account.
                if await localRecordingWriter.isRecordingAsync() {
                    do {
                        _ = try await localRecordingWriter.stopAsync(failureReason: .permissionDenied)
                    } catch {
                        cancellationCleanupFailed = true
                        AppLog.writeRaw(event: "meeting_detection.cancelled_start_cleanup_failed",
                                        detail: "result=local_only_no_upload")
                    }
                }
                localRecordingManifest = nil
            } else {
                await finalizeLocalRecordingForFailure(
                    reason: "start_failure_cleanup",
                    failureReason: releasedSystemAudioSession?.failureReason ?? .none
                )
            }
            clearActiveCalendarMatchState()
            let failureCategory = recordingStartFailureCategory(for: error)
            if let failed = try? captureController.fail(stopReason: .failed, failureCategory: failureCategory) {
                captureSession = failed
            }
            Task { await refreshPermissionOnboardingWithFunctionalProbe(reason: "recording_start_failed") }
            let message: String = error is MeetingDetectionStartCancellation
                ? (cancellationCleanupFailed
                    ? GrafL10n.tr("content.startCancelled.cleanupFailed")
                    : GrafL10n.tr("content.startCancelled.stateChanged"))
                : GrafL10n.format("content.startBlocked.withReason", ["reason": recordingStartFailureMessage(for: error)])
            recordingBlocker = .init(kind: error is MeetingDetectionStartCancellation ? .capture : .capture, message: message)
            AppLog.writeRaw(
                event: AuditEventName.recordingFailed.rawValue,
                detail: "category=\(failureCategory.rawValue) error=\(error)"
            )
            return recordingStartFailureIsRetryable(error)
                ? .retryable(reason: failureCategory.rawValue)
                : .terminal(reason: failureCategory.rawValue)
        }
    }

    @MainActor
    private func finishMeetingDetectionStart(bundleID: String, succeeded: Bool) {
        guard activeMeetingDetectionBundleID == bundleID else { return }
        guard succeeded else {
            activeMeetingDetectionBundleID = nil
            pendingMeetingDetectionStopBundleID = nil
            lastMeetingDetectionEvidenceAt = nil
            return
        }
        guard pendingMeetingDetectionStopBundleID == bundleID else { return }
        Task {
            await stopManualRecording(
                reason: .meetingEnded,
                evidenceInitiator: .systemFailClosed,
                enqueueReason: "meeting_detection_target_ended_during_start"
            )
        }
    }

    @MainActor
    @discardableResult
    private func saveCustomMeetingDetectionRule(_ rule: AutomaticRecordingRule, targetID: String, displayName: String) -> Bool {
        do {
            meetingDetectionSettings = try meetingDetectionSettingsStore.update {
                $0.rememberCustomTarget(id: targetID, displayName: displayName, rule: rule)
            }
            NotificationCenter.default.post(name: .twoBrainRecMeetingDetectionSettingsDidChange, object: nil)
            if rule == .always,
               let registry = meetingDetectionRegistry,
               meetingDetectionSettings.uploadMode == .automaticCandidateUpload,
               meetingDetectionSettings.unknownIdentityUploadAllowed,
               !registry.targets.contains(where: { $0.id == targetID }) {
                if targetID.hasPrefix("web_") {
                    let excluded = registry.nonTargetRules.contains {
                        $0.platform == .browser &&
                            $0.ruleKind == .displayNameToken &&
                            (displayName.lowercased() == $0.ruleValue.lowercased() ||
                             displayName.lowercased().hasSuffix("." + $0.ruleValue.lowercased()))
                    }
                    if !excluded {
                        _ = try? meetingDetectionRollupStore.recordBrowserDomainObservation(
                            rawDomain: displayName,
                            candidateScore: 8,
                            reasons: [.stableMicDuration, .manualRecordNearby],
                            manualRecordNearbyCount: 1,
                            userRememberedCount: 1,
                            registryVersion: registry.registryVersion,
                            settings: meetingDetectionSettings
                        )
                    }
                } else if let prompt = meetingDetectionPrompt, prompt.targetID == targetID {
                    let obs = MeetingDetectionAppObservation(
                        bundleID: prompt.bundleID,
                        displayName: displayName,
                        signingTeamID: nil,
                        version: nil,
                        stableObservationCount: 2,
                        activeDurationSeconds: 60,
                        manualRecordNearbyCount: 1,
                        calendarOrJoinHintCount: 0
                    )
                    let decision = MeetingDetectionCandidateFilter().evaluate(
                        observation: obs,
                        registry: registry,
                        uploadMode: meetingDetectionSettings.uploadMode
                    )
                    if decision.shouldUploadCandidateIdentity {
                        _ = try? meetingDetectionRollupStore.recordObservation(
                            obs,
                            decision: decision,
                            registryVersion: registry.registryVersion,
                            settings: meetingDetectionSettings,
                            userRememberedCount: 1
                        )
                    }
                }
            }
            return true
        } catch {
            AppLog.writeRaw(event: "meeting_detection.settings_save_failed", detail: "error=settings_unavailable")
            return false
        }
    }

    @MainActor
    private func evaluateFusedBrowserAndHeuristicCandidates(observedAt: Date) async {
        guard !fusionEvaluationInProgress, let registry = meetingDetectionRegistry else {
            return
        }
        fusionEvaluationInProgress = true
        defer { fusionEvaluationInProgress = false }

        let axEnabled = meetingDetectionSettings.browserAccessibilityEnabled
        let scriptEnabled = meetingDetectionSettings.browserScriptingEnabled
        let extEvents = meetingDetectionExtensionBridge.currentEvents(now: observedAt)

        // P1 #2: Run ALL synchronous CoreAudio, CGWindowList, SecStaticCode, AX and AppleScript IPC off @MainActor.
        let snapshot = await Task.detached(priority: .utility) { () -> (
            activity: MacOSAudioInputActivitySnapshot.ActivitySnapshot?,
            windows: [MacOSWindowSnapshot],
            tabs: [MacOSBrowserTabObservation]
        ) in
            guard let activity = MacOSAudioInputActivitySnapshot.activeAudioProcesses() else {
                return (nil, [], [])
            }
            let windows = MacOSWindowMetadataProvider.visibleWindows()
            var tabs: [MacOSBrowserTabObservation] = []
            if axEnabled && MacOSBrowserAccessibilityProvider.isTrusted() {
                for proc in activity.processes where MeetingServiceCatalog.isBrowserBundleID(proc.bundleID) {
                    if let pid = proc.pid {
                        tabs.append(contentsOf: MacOSBrowserAccessibilityProvider.observeTabs(
                            pid: pid,
                            bundleID: proc.bundleID,
                            enabled: true
                        ))
                    }
                }
            }
            if scriptEnabled {
                for proc in activity.processes where MeetingServiceCatalog.isBrowserBundleID(proc.bundleID) {
                    if proc.hasInput || proc.hasOutput {
                        tabs.append(contentsOf: MacOSBrowserScriptingProvider.observeAllTabs(
                            bundleID: proc.bundleID,
                            enabled: true
                        ))
                    }
                }
            }
            return (activity, windows, tabs)
        }.value

        guard let activity = snapshot.activity else {
            activeMeetingDetectionFusedBundles.removeAll()
            dismissedFusedCandidateKeys.removeAll()
            return
        }
        let candidates = meetingDetectionSignalFusion.evaluate(
            processes: activity.processes,
            windowSnapshots: snapshot.windows,
            tabObservations: snapshot.tabs,
            extensionEvents: extEvents,
            registry: registry,
            settings: meetingDetectionSettings,
            prerequisites: meetingDetectionPrerequisites(),
            now: observedAt
        )
        activeMeetingDetectionFusedBundles = Set(candidates.map(\.bundleID))
        let activeCandidateKeys = Set(candidates.map { "\($0.targetID):\($0.bundleID)" })
        dismissedFusedCandidateKeys.formIntersection(activeCandidateKeys)
        for candidate in candidates {
            if let existingTarget = registry.target(forBundleID: candidate.bundleID),
               existingTarget.isVerifiedNativePromptTarget {
                // Only update active title/family when no conflicting prompt/start is in flight
                // or when this candidate matches the currently active recording/prompt bundle.
                let ownsActiveContext = activeMeetingDetectionBundleID == candidate.bundleID ||
                    meetingDetectionPrompt?.bundleID == candidate.bundleID ||
                    (!localRecordingActive && meetingDetectionPrompt == nil && !meetingDetectionTriggerInProgress)
                if ownsActiveContext {
                    if let extracted = candidate.extractedTitle {
                        activeMeetingDetectionTitle = extracted
                    }
                    if let family = candidate.serviceFamily {
                        activeMeetingDetectionProviderFamily = family
                    }
                }
                continue
            }
            if candidate.coalescedFromBundleID != nil && calendarPromptRecordingIsActive {
                continue
            }
            if candidate.isHeuristic,
               meetingDetectionSettings.uploadMode == .automaticCandidateUpload,
               meetingDetectionSettings.unknownIdentityUploadAllowed,
               !registry.targets.contains(where: { $0.id == candidate.targetID }) {
                let dayKey = ISO8601DateFormatter.string(from: observedAt, timeZone: TimeZone(secondsFromGMT: 0) ?? .gmt, formatOptions: [.withFullDate])
                let reportKey = "\(dayKey):\(candidate.targetID):\(candidate.bundleID)"
                if reportedHeuristicCandidateKeys.insert(reportKey).inserted {
                    if candidate.targetID.hasPrefix("web_") {
                        _ = try? meetingDetectionRollupStore.recordBrowserDomainObservation(
                            rawDomain: candidate.displayName,
                            candidateScore: 4,
                            reasons: [.stableMicDuration],
                            calendarOrJoinHintCount: candidate.serviceFamily != nil ? 1 : 0,
                            registryVersion: registry.registryVersion,
                            settings: meetingDetectionSettings,
                            now: observedAt
                        )
                    } else if !MeetingServiceCatalog.isBrowserBundleID(candidate.bundleID) {
                        let obs = MeetingDetectionAppObservation(
                            bundleID: candidate.bundleID,
                            displayName: candidate.displayName,
                            signingTeamID: nil,
                            version: nil,
                            stableObservationCount: 1,
                            activeDurationSeconds: 10,
                            manualRecordNearbyCount: 0,
                            calendarOrJoinHintCount: candidate.targetID.hasPrefix("calendar_assisted_") ? 1 : 0
                        )
                        let decision = MeetingDetectionCandidateFilter().evaluate(
                            observation: obs,
                            registry: registry,
                            uploadMode: meetingDetectionSettings.uploadMode
                        )
                        if decision.shouldUploadCandidateIdentity {
                            _ = try? meetingDetectionRollupStore.recordObservation(
                                obs,
                                decision: decision,
                                registryVersion: registry.registryVersion,
                                settings: meetingDetectionSettings,
                                now: observedAt
                            )
                        }
                    }
                }
            }
            let candidateKey = "\(candidate.targetID):\(candidate.bundleID)"
            guard !dismissedFusedCandidateKeys.contains(candidateKey),
                  manuallyStoppedMeetingDetectionBundleID != candidate.bundleID,
                  !permissionSetupBlocksRecording,
                  meetingDetectionPrompt == nil,
                  !meetingDetectionTriggerInProgress,
                  !calendarPromptRecordingIsActive else {
                continue
            }
            let rule = meetingDetectionSettings.customTargetRules[candidate.targetID]
                ?? meetingDetectionSettings.automaticRecordingRules[candidate.targetID]
                ?? (candidate.isHeuristic ? meetingDetectionSettings.unknownTargetRule : .ask)
            guard rule != .never else { continue }
            if rule == .always && (!candidate.isHeuristic || meetingDetectionSettings.customTargetRules[candidate.targetID] == .always) {
                activeMeetingDetectionTitle = candidate.extractedTitle
                activeMeetingDetectionProviderFamily = candidate.serviceFamily
                meetingDetectionTriggerInProgress = true
                Task { @MainActor in
                    defer { meetingDetectionTriggerInProgress = false }
                    guard let decision = currentMeetingDetectionStartDecision(
                        targetID: candidate.targetID,
                        bundleID: candidate.bundleID,
                        displayName: candidate.displayName,
                        reason: .savedTargetPolicy
                    ) else { return }
                    _ = await startManualRecording(meetingDetectionTarget: decision)
                }
            } else if DesktopNotificationPresenter.shared.isPresentationAvailable {
                activeMeetingDetectionTitle = candidate.extractedTitle
                activeMeetingDetectionProviderFamily = candidate.serviceFamily
                let prompt = MeetingDetectionPrompt(
                    targetID: candidate.targetID,
                    bundleID: candidate.bundleID,
                    displayName: candidate.displayName,
                    isHeuristic: candidate.isHeuristic,
                    allowTimeoutAutoStart: candidate.allowTimeoutAutoStart
                )
                meetingDetectionPrompt = prompt
                presentMeetingDetectionPrompt(prompt)
            }
        }
    }

    @MainActor
    private func scheduleDelayedTitleReprobe(
        directoryID: String,
        bundleID: String,
        serviceName: String?
    ) {
        for delaySeconds in [5, 10] {
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(delaySeconds))
                guard localRecordingActive, activeRecordingDirectoryID == directoryID else { return }
                let extEvents = meetingDetectionExtensionBridge.currentEvents()
                let windows = await Task.detached(priority: .utility) {
                    MacOSWindowMetadataProvider.visibleWindows()
                }.value
                guard localRecordingActive, activeRecordingDirectoryID == directoryID else { return }
                let isBrowser = MeetingServiceCatalog.isBrowserBundleID(bundleID) || MeetingServiceCatalog.isPWABundleID(bundleID)
                let source: RecordingTitleSource = isBrowser ? .browserTab : .windowTitle
                guard let extracted = meetingDetectionSignalFusion.probeTitle(
                    forBundleID: bundleID,
                    serviceName: serviceName,
                    source: source,
                    windows: windows,
                    extensionEvents: extEvents
                ) else { return }
                // Update in-memory state only; enqueueLocalRecordingForUpload persists cleanly without racing writer.
                activeMeetingDetectionTitle = extracted
            }
        }
    }

    @MainActor
    private func resolveCalendarContextAfterCaptureStarted(
        localRecordingId: String,
        recordingStartedAt: Date,
        decisionIntent: DesktopCalendarMatchDecisionIntent,
        eventId: String?
    ) async {
        defer {
            let queueHasRecording = (try? desktopUploadQueueService.loadItems().contains {
                $0.directoryId == localRecordingId
            }) == true
            if DesktopCalendarResolvePolicy.shouldProcessQueuedRecording(
                queueHasRecording: queueHasRecording
            ) {
                refreshUploadQueueAndProcess(reason: "calendar_context_resolve_completed")
            }
        }

        guard let client = DesktopUploadClient.configuredFromEnvironment() else {
            AppLog.writeRaw(
                event: "calendar.context_resolve_unavailable",
                detail: "localRecordingId=\(localRecordingId) reason=client_not_configured"
            )
            return
        }

        do {
            let response = try await client.resolveCalendarContext(
                localRecordingId: localRecordingId,
                request: DesktopCalendarContextResolveRequest(
                    recordingStartedAt: recordingStartedAt,
                    decisionIntent: decisionIntent,
                    eventId: eventId,
                    detectedProviderFamily: activeMeetingDetectionProviderFamily
                )
            )
            let attemptId = response.attemptId.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !attemptId.isEmpty else { return }

            if activeCalendarMatchLocalRecordingId == localRecordingId {
                activeCalendarMatchAttemptId = attemptId
            }
            _ = try desktopUploadQueueService.persistCalendarMatchAttempt(
                localRecordingId: localRecordingId,
                attemptId: attemptId
            )
            AppLog.writeRaw(
                event: "calendar.context_resolved",
                detail: "localRecordingId=\(localRecordingId) state=\(response.contextState.rawValue)"
            )
        } catch {
            AppLog.writeRaw(
                event: "calendar.context_resolve_unavailable",
                detail: "localRecordingId=\(localRecordingId) reason=calendar_unavailable"
            )
        }
    }

    @MainActor
    private func clearActiveCalendarMatchState() {
        activeCalendarContextEventId = nil
        activeCalendarMatchAttemptId = nil
        activeCalendarMatchLocalRecordingId = nil
    }

    @MainActor
    private func finalizeLocalRecordingForFailure(
        reason: String,
        failureReason: LocalRecordingFailureReason = .none
    ) async {
        guard await localRecordingWriter.isRecordingAsync() else {
            SystemMicrophoneMuteController.shared.endMonitoringAndRestore(reason: reason)
            microphoneMuteScope = .none
            return
        }
        SystemMicrophoneMuteController.shared.endMonitoringAndRestore(reason: reason)
        microphoneMuteScope = .none
        activeMicrophoneSampleSource?.stop()
        activeMicrophoneSampleSource = nil
        let recordingDirectory = await localRecordingWriter.currentDirectoryURLAsync()
        enqueueLocalRecordingAsSaving(directoryURL: recordingDirectory)
        do {
            let manifest = try await localRecordingWriter.stopAsync(failureReason: failureReason)
            localRecordingManifest = manifest
            enqueueLocalRecordingForUpload(
                manifest: manifest,
                directoryURL: recordingDirectory,
                reason: reason,
                calendarContextEventId: activeCalendarContextEventId,
                calendarMatchAttemptId: activeCalendarMatchAttemptId
            )
            clearActiveCalendarMatchState()
            AppLog.writeRaw(
                event: AuditEventName.localRecordingDegraded.rawValue,
                detail: "sessionId=\(manifest.sessionId) status=\(manifest.status.rawValue) reason=\(reason) failureReason=\(manifest.failureReason.rawValue)"
            )
        } catch {
            AppLog.writeRaw(
                event: AuditEventName.recordingFailed.rawValue,
                detail: "\(reason)_failed error=\(error)"
            )
        }
    }

    private func recordingStartFailureCategory(for error: Error) -> RecordingStartBlocker {
        if let writerError = error as? LocalRecordingWriterError {
            switch writerError {
            case .alreadyRecording:
                return .alreadyRecording
            case .directoryUnavailable:
                return .storageUnsafe
            case .echoProcessorUnavailable:
                return .captureFailed
            case .notRecording:
                return .unknown
            }
        }
        if let captureError = error as? SystemAudioCaptureServiceError {
            switch captureError {
            case .permissionDenied:
                return .permissionDenied
            case .alreadyRunning:
                return .alreadyRecording
            case .runtimeStartFailed, .scopeNotApproved, .screenCaptureKitUnavailable, .noShareableDisplay:
                return .captureFailed
            case .notRunning:
                return .unknown
            }
        }
        if let microphoneError = error as? RecordingMicrophoneSampleSourceError {
            switch microphoneError {
            case .selectionNotAccepted:
                return .captureFailed
            case .runtimeUnavailable, .runtimeStartFailed:
                return .captureFailed
            }
        }
        return .unknown
    }

    private func recordingStartFailureIsRetryable(_ error: Error) -> Bool {
        if let writerError = error as? LocalRecordingWriterError {
            switch writerError {
            case .alreadyRecording, .directoryUnavailable:
                return true
            case .echoProcessorUnavailable, .notRecording:
                return false
            }
        }
        if let captureError = error as? SystemAudioCaptureServiceError {
            return captureError == .alreadyRunning ||
                captureError == .runtimeStartFailed ||
                captureError == .noShareableDisplay
        }
        if let microphoneError = error as? RecordingMicrophoneSampleSourceError {
            switch microphoneError {
            case .runtimeUnavailable, .runtimeStartFailed:
                return true
            case .selectionNotAccepted:
                return false
            }
        }
        return false
    }

    private func recordingStartFailureMessage(for error: Error) -> String {
        if let writerError = error as? LocalRecordingWriterError {
            switch writerError {
            case .alreadyRecording:
                return GrafL10n.tr("content.startError.alreadyRecording")
            case .directoryUnavailable:
                return GrafL10n.tr("content.startError.storageUnavailable")
            case .echoProcessorUnavailable:
                return GrafL10n.tr("content.startError.echoUnavailable")
            case .notRecording:
                return GrafL10n.tr("content.startError.notRecording")
            }
        }
        if let captureError = error as? SystemAudioCaptureServiceError {
            switch captureError {
            case .permissionDenied:
                return GrafL10n.tr("content.startError.systemAudioPermission")
            case .alreadyRunning:
                return GrafL10n.tr("content.startError.systemAudioRunning")
            case .scopeNotApproved:
                return GrafL10n.tr("content.startError.scopeNotApproved")
            case .runtimeStartFailed:
                return GrafL10n.tr("content.startError.systemAudioStartFailed")
            case .screenCaptureKitUnavailable:
                return GrafL10n.tr("content.startError.screenCaptureKitUnavailable")
            case .noShareableDisplay:
                return GrafL10n.tr("content.startError.noShareableDisplay")
            case .notRunning:
                return GrafL10n.tr("content.startError.systemAudioNotRunning")
            }
        }
        if let microphoneError = error as? RecordingMicrophoneSampleSourceError {
            switch microphoneError {
            case .selectionNotAccepted:
                return GrafL10n.tr("content.startError.micNotAccepted")
            case .runtimeUnavailable:
                return GrafL10n.tr("content.startError.micUnavailable")
            case .runtimeStartFailed:
                return GrafL10n.tr("content.startError.micStartFailed")
            }
        }
        return GrafL10n.tr("content.startError.retryNeeded")
    }

    private func emitPillNotice(title: String, subtitle: String, tone: FloatingPillNotice.Tone) {
        floatingPillNoticeSequence &+= 1
        floatingPillNotice = FloatingPillNotice(
            title: title,
            subtitle: subtitle,
            tone: tone,
            sequence: floatingPillNoticeSequence
        )
    }

    @MainActor
    private func pauseManualRecording(origin: MicrophoneMuteOrigin = .userControl) async {
        guard !recordingStartInProgress, !recordingStopInProgress else { return }
        if microphonePrivacyTransitionInProgress {
            if origin != .userControl {
                pendingExternalMuteRequest = (shouldMute: true, origin: origin)
            }
            return
        }
        guard captureSession?.state == .active else { return }
        microphonePrivacyTransitionInProgress = true
        defer {
            microphonePrivacyTransitionInProgress = false
            drainPendingExternalMuteRequest()
        }

        let targetDeviceUID = activeMicrophoneSampleSource != nil
            ? activeMicrophoneSampleSource?.effectiveDeviceUIDForMute
            : selectedRecordingMicrophoneDeviceId
        let muteResult = SystemMicrophoneMuteController.shared.applyMute(
            selectedDeviceUID: targetDeviceUID,
            origin: origin
        )
        do {
            let pausedAt = Date()
            try await localRecordingWriter.pausePrivacyAsync(startedAt: pausedAt)
            guard !recordingStopInProgress, captureSession?.state == .active else {
                SystemMicrophoneMuteController.shared.rollbackAfterFailedPause()
                return
            }
            let paused = try captureController.pause()
            captureSession = paused
            recordingBlocker = nil
            let liveScope = SystemMicrophoneMuteController.shared.activeScope
            if liveScope == .externalUnmuteConflict {
                microphoneMuteScope = .externalUnmuteConflict
            } else {
                switch muteResult {
                case .mutedSystemAndRecording:
                    if liveScope == .systemAndRecording {
                        microphoneMuteScope = .systemAndRecording
                        emitPillNotice(
                            title: origin == .airPodsGesture
                                ? GrafL10n.tr("pill.notice.mutedHeadset.title")
                                : GrafL10n.tr("pill.notice.mutedEverywhere.title"),
                            subtitle: GrafL10n.tr("pill.notice.mutedEverywhere.subtitle"),
                            tone: .mutedSystem
                        )
                    } else {
                        microphoneMuteScope = liveScope == .none ? .recordingOnly : liveScope
                    }
                case .alreadyMutedExternally:
                    microphoneMuteScope = .externalSystem
                    emitPillNotice(
                        title: origin == .externalSystemMute
                            ? GrafL10n.tr("pill.notice.mutedOnDevice.title")
                            : GrafL10n.tr("pill.notice.alreadyMuted.title"),
                        subtitle: GrafL10n.tr("pill.notice.alreadyMuted.subtitle"),
                        tone: .mutedSystem
                    )
                case .recordingOnly:
                    microphoneMuteScope = .recordingOnly
                    emitPillNotice(
                        title: GrafL10n.tr("pill.notice.mutedRecordingOnly.title"),
                        subtitle: GrafL10n.tr("pill.notice.mutedRecordingOnly.subtitle"),
                        tone: .mutedRecordingOnly
                    )
                }
            }
            AppLog.writeRaw(
                event: "recording.pause_requested",
                detail: "sessionId=\(paused.id) localMicTreatment=silenced scope=\(microphoneMuteScope.rawValue) origin=\(origin.rawValue) stopAvailable=\(paused.stopActionAvailable)"
            )
        } catch {
            guard !recordingStopInProgress else { return }
            SystemMicrophoneMuteController.shared.rollbackAfterFailedPause()
            microphoneMuteScope = .none
            recordingBlocker = .init(kind: .capture, message: GrafL10n.tr("content.pauseFailed"))
            AppLog.writeRaw(
                event: AuditEventName.recordingFailed.rawValue,
                detail: "pause_failed error=\(error)"
            )
        }
    }

    @MainActor
    private func resumeManualRecording(origin: MicrophoneMuteOrigin = .userControl) async {
        guard !recordingStartInProgress, !recordingStopInProgress else { return }
        if microphonePrivacyTransitionInProgress {
            if origin != .userControl {
                pendingExternalMuteRequest = (shouldMute: false, origin: origin)
            }
            return
        }
        guard captureSession?.state == .paused else { return }
        microphonePrivacyTransitionInProgress = true
        defer {
            microphonePrivacyTransitionInProgress = false
            drainPendingExternalMuteRequest()
        }

        let targetDeviceUID = activeMicrophoneSampleSource != nil
            ? activeMicrophoneSampleSource?.effectiveDeviceUIDForMute
            : selectedRecordingMicrophoneDeviceId
        do {
            let resumedAt = Date()
            try await localRecordingWriter.resumePrivacyAsync(endedAt: resumedAt)
            guard !recordingStopInProgress, captureSession?.state == .paused else {
                return
            }
            let active = try captureController.resume()
            let externalMuteArrived = pendingExternalMuteRequest?.shouldMute == true
            let osUnmuted = externalMuteArrived ? true : SystemMicrophoneMuteController.shared.restoreForResume(
                selectedDeviceUID: targetDeviceUID,
                origin: origin
            )
            captureSession = active
            microphoneMuteScope = externalMuteArrived ? .externalSystem : .none
            recordingBlocker = nil
            if !externalMuteArrived {
                if osUnmuted {
                    emitPillNotice(
                        title: GrafL10n.tr("pill.notice.unmuted.title"),
                        subtitle: GrafL10n.tr("pill.notice.unmuted.subtitle"),
                        tone: .unmuted
                    )
                } else {
                    emitPillNotice(
                        title: GrafL10n.tr("pill.notice.unmutedPartial.title"),
                        subtitle: GrafL10n.tr("pill.notice.unmutedPartial.subtitle"),
                        tone: .warning
                    )
                }
            }
            AppLog.writeRaw(
                event: "recording.resume_requested",
                detail: "sessionId=\(active.id) localMicTreatment=capturing origin=\(origin.rawValue) osUnmuted=\(osUnmuted) stopAvailable=\(active.stopActionAvailable)"
            )
        } catch {
            recordingBlocker = .init(kind: .capture, message: GrafL10n.tr("content.resumeFailed"))
            AppLog.writeRaw(
                event: AuditEventName.recordingFailed.rawValue,
                detail: "resume_failed error=\(error)"
            )
        }
    }

    @MainActor
    private func drainPendingExternalMuteRequest() {
        guard !recordingStartInProgress, !recordingStopInProgress, !microphonePrivacyTransitionInProgress else { return }
        guard let request = pendingExternalMuteRequest else { return }
        pendingExternalMuteRequest = nil
        if request.shouldMute, captureSession?.state == .active {
            Task { await pauseManualRecording(origin: request.origin) }
        } else if !request.shouldMute, captureSession?.state == .paused {
            Task { await resumeManualRecording(origin: request.origin) }
        }
    }

    @MainActor
    @discardableResult
    private func stopManualRecording(
        reason: RecordingStopReason = .userRequested,
        evidenceInitiator: RecordingEvidenceInitiator = .user,
        enqueueReason: String = "manual_stop_finalized"
    ) async -> Bool {
        guard !recordingStartInProgress, !recordingStopInProgress else { return false }
        let detectorBundleID = activeMeetingDetectionBundleID
        if reason == .userRequested, let detectorBundleID {
            manuallyStoppedMeetingDetectionBundleID = detectorBundleID
        }
        recordingStopInProgress = true
        localRecordingActive = false
        liveRecordingLevels = .inactive
        let recordingDirectory = await localRecordingWriter.currentDirectoryURLAsync()
        defer {
            recordingStopInProgress = false
            if activeMeetingDetectionBundleID == detectorBundleID {
                activeMeetingDetectionBundleID = nil
                pendingMeetingDetectionStopBundleID = nil
                lastMeetingDetectionEvidenceAt = nil
            }
        }

        do {
            captureSession = try captureController.requestStop(reason: reason)
            enqueueLocalRecordingAsSaving(directoryURL: recordingDirectory)
            SystemMicrophoneMuteController.shared.endMonitoringAndRestore(reason: "recording_stopped")
            microphoneMuteScope = .none
            floatingPillNotice = nil
            let systemAudioSession = try await systemAudioCaptureService.stop()
            activeMicrophoneSampleSource?.stop()
            activeMicrophoneSampleSource = nil
            let manifest = try await localRecordingWriter.stopAsync(
                failureReason: systemAudioSession.failureReason,
                stopReason: terminationCleanupInProgress ? nil : reason
            )
            let stopped = try captureController.completeStop()
            captureSession = stopped
            localRecordingManifest = manifest
            recordingEvidenceEvents.append(
                RecordingEvidenceService().event(
                    for: stopped,
                    type: .stopped,
                    initiator: evidenceInitiator
                )
            )
            recordingBlocker = nil
            if manifest.shortRecordingDiscarded == true {
                localRecordingManifest = nil
                uploadQueueItems.removeAll { $0.sessionId == manifest.sessionId && $0.directoryId == manifest.directoryId }
                clearActiveCalendarMatchState()
                DesktopNotificationPresenter.shared.presentShortRecording()
                AppLog.writeRaw(event: "recording.short_discarded", detail: "reason=short_recording_threshold")
                refreshUploadQueueAndProcess(reason: "short_recording_discarded")
                return true
            }
            let localEvent: AuditEventName = switch manifest.status {
            case .saved:
                .localRecordingSaved
            case .degraded:
                .localRecordingDegraded
            case .blocked, .failed, .active:
                .localRecordingFailed
            }
            AppLog.writeRaw(
                event: localEvent.rawValue,
                detail: "sessionId=\(stopped.id) status=\(manifest.status.rawValue) directoryId=\(manifest.directoryId)"
            )
            enqueueLocalRecordingForUpload(
                manifest: manifest,
                directoryURL: recordingDirectory,
                reason: enqueueReason,
                calendarContextEventId: activeCalendarContextEventId,
                calendarMatchAttemptId: activeCalendarMatchAttemptId
            )
            clearActiveCalendarMatchState()
            Task { await runLocalCacheEviction(trigger: .recordingStopped) }
            AppLog.writeRaw(
                event: AuditEventName.recordingStopped.rawValue,
                detail: "sessionId=\(stopped.id) reason=\(stopped.stopReason?.rawValue ?? "none") localRecordingStatus=\(manifest.status.rawValue)"
            )
            // Первая завершённая запись: веха отправляется из этого пути.
            let recordingSeconds: TimeInterval = {
                guard let startedAt = stopped.startedAt, let stoppedAt = stopped.stoppedAt else { return 0 }
                return stoppedAt.timeIntervalSince(startedAt)
            }()
            let manifestStatus = manifest.status.rawValue
            Task {
                await activationReporter.noteFirstRecordingCompleted(
                    durationBucket: Self.durationBucket(seconds: recordingSeconds),
                    captureMode: "system_audio_and_microphone",
                    completionState: manifestStatus,
                    resultPendingState: manifest.status == .saved ? "upload_pending" : "degraded"
                )
            }
            return true
        } catch {
            let failureCategory = recordingStopFailureCategory(for: error)
            if let failed = try? captureController.fail(stopReason: .failed, failureCategory: failureCategory) {
                captureSession = failed
            }
            SystemMicrophoneMuteController.shared.endMonitoringAndRestore(reason: "stop_failed")
            microphoneMuteScope = .none
            floatingPillNotice = nil
            let releasedSystemAudioSession = await systemAudioCaptureService.releaseForTermination()
            activeMicrophoneSampleSource?.stop()
            activeMicrophoneSampleSource = nil
            let finalizedManifest = recordingDirectory.flatMap { directoryURL in
                try? LocalRecordingManifestService().read(
                    from: directoryURL.appendingPathComponent("manifest.json")
                )
            }
            if let finalizedManifest,
               finalizedManifest.status != .active {
                localRecordingManifest = finalizedManifest
                enqueueLocalRecordingForUpload(
                    manifest: finalizedManifest,
                    directoryURL: recordingDirectory,
                    reason: "stop_failure_cleanup",
                    calendarContextEventId: activeCalendarContextEventId,
                    calendarMatchAttemptId: activeCalendarMatchAttemptId
                )
            } else {
                await finalizeLocalRecordingForFailure(
                    reason: "stop_failure_cleanup",
                    failureReason: releasedSystemAudioSession?.failureReason ?? .none
                )
            }
            clearActiveCalendarMatchState()
            localRecordingActive = false
            liveRecordingLevels = .inactive
            recordingBlocker = .init(kind: .storage, message: GrafL10n.tr("content.stopFailed"))
            AppLog.writeRaw(
                event: AuditEventName.recordingFailed.rawValue,
                detail: "category=\(failureCategory.rawValue) error=\(error)"
            )
            return false
        }
    }

    private func recordingStopFailureCategory(for error: Error) -> RecordingStartBlocker {
        if error is LocalRecordingWriterError {
            return .storageUnsafe
        }
        if error is SystemAudioCaptureServiceError || error is CaptureSessionControllerError {
            return .captureFailed
        }
        return .unknown
    }

    @MainActor
    private func releaseCaptureResourcesForAppExit() async {
        stopMeetingDetection()
        let releasedSystemAudioSession = await systemAudioCaptureService.releaseForTermination()
        await finalizeLocalRecordingForAppExit(
            failureReason: releasedSystemAudioSession?.failureReason ?? .none
        )
    }

    @MainActor
    private func finalizeLocalRecordingForAppExit(
        failureReason: LocalRecordingFailureReason = .none
    ) async {
        guard await localRecordingWriter.isRecordingAsync() else {
            SystemMicrophoneMuteController.shared.endMonitoringAndRestore(reason: "app_exit")
            microphoneMuteScope = .none
            return
        }
        let recordingDirectory = await localRecordingWriter.currentDirectoryURLAsync()
        enqueueLocalRecordingAsSaving(directoryURL: recordingDirectory)
        localRecordingActive = false
        liveRecordingLevels = .inactive
        SystemMicrophoneMuteController.shared.endMonitoringAndRestore(reason: "app_exit")
        microphoneMuteScope = .none
        activeMicrophoneSampleSource?.stop()
        activeMicrophoneSampleSource = nil
        do {
            let manifest = try await localRecordingWriter.stopAsync(failureReason: failureReason)
            localRecordingManifest = manifest
            enqueueLocalRecordingForUpload(
                manifest: manifest,
                directoryURL: recordingDirectory,
                reason: "app_exit_resource_release",
                calendarContextEventId: activeCalendarContextEventId,
                calendarMatchAttemptId: activeCalendarMatchAttemptId
            )
            clearActiveCalendarMatchState()
            AppLog.writeRaw(
                event: AuditEventName.localRecordingDegraded.rawValue,
                detail: "sessionId=\(manifest.sessionId) status=\(manifest.status.rawValue) reason=app_exit_resource_release failureReason=\(manifest.failureReason.rawValue)"
            )
        } catch {
            AppLog.writeRaw(
                event: AuditEventName.recordingFailed.rawValue,
                detail: "app_exit_resource_release_failed error=\(error)"
            )
        }
    }

    @MainActor
    private func refreshUploadQueueAndProcess(reason: String) {
        guard !uploadQueueRefreshInProgress else {
            uploadQueueRefreshRequested = true
            return
        }
        uploadQueueRefreshInProgress = true
        let service = desktopUploadQueueService
        let uploadedBefore = Set(uploadQueueItems.filter { $0.state == .uploaded }.map(\.id))
        Task {
            do {
                if !(await localRecordingWriter.isRecordingAsync()) {
                    let recoveryRoot = LocalRecordingStore().rootURL
                    _ = await Task.detached(priority: .utility) {
                        let service = CaptureRecoveryService()
                        let recovered = service.recoverIncompleteRecordings(in: recoveryRoot)
                        let salvaged = service.salvageRecoverableRecordings(in: recoveryRoot)
                        return recovered + salvaged
                    }.value
                }
                try? await service.refreshDeletionScope()
                Task { await runLocalCacheEviction(trigger: .footprintRefresh) }
                try? await Task.detached(priority: .utility) { try service.finishLocalOnlyDeletions() }.value
                _ = try await Task.detached(priority: .utility) { try service.scanAndEnqueueCompletedRecordings() }.value
                _ = try await Task.detached(priority: .utility) { try service.applyRetentionExpiry() }.value
                var items = try await service.processDueItems { progressItems in
                    await MainActor.run {
                        uploadQueueItems = progressItems
                    }
                }
                var shouldRetryLocalPurgeAcknowledgement = false
                do {
                    _ = try await service.acknowledgePendingLocalPurgeTasks()
                    items = try await Task.detached(priority: .utility) { try service.loadItems() }.value
                } catch {
                    shouldRetryLocalPurgeAcknowledgement = true
                    items = (try? await Task.detached(priority: .utility) { try service.loadItems() }.value) ?? items
                    AppLog.writeRaw(
                        event: AuditEventName.localPurgeAcknowledged.rawValue,
                        detail: "reason=\(reason) failed=true error=\(error)"
                    )
                }
                let deletionOperations = (try? await Task.detached(priority: .utility) {
                    try service.currentDeletionOperations()
                }.value) ?? []
                await MainActor.run {
                    uploadQueueItems = items
                    recordingDeletionOperations = deletionOperations
                    uploadQueueRefreshInProgress = false
                    let refreshAgain = uploadQueueRefreshRequested
                    uploadQueueRefreshRequested = false
                    scheduleUploadQueueFollowUpIfNeeded(
                        items: items,
                        reason: reason,
                        shouldRetryLocalPurgeAcknowledgement: shouldRetryLocalPurgeAcknowledgement
                    )
                    AppLog.writeRaw(
                        event: "upload.queue_refreshed",
                        detail: "reason=\(reason) total=\(items.count) pending=\(items.filter { !$0.state.isTerminal }.count)"
                    )
                    if refreshAgain {
                        refreshUploadQueueAndProcess(reason: "coalesced_\(reason)")
                    }
                    if items.contains(where: { $0.state == .uploaded && !uploadedBefore.contains($0.id) }) {
                        Task { await runLocalCacheEviction(trigger: .uploadFinalized) }
                    }
                }
            } catch {
                await MainActor.run {
                    uploadQueueRefreshInProgress = false
                    let refreshAgain = uploadQueueRefreshRequested
                    uploadQueueRefreshRequested = false
                    AppLog.writeRaw(
                        event: AuditEventName.uploadFailed.rawValue,
                        detail: "reason=\(reason) error=\(error)"
                    )
                    if refreshAgain {
                        refreshUploadQueueAndProcess(reason: "coalesced_\(reason)")
                    }
                }
            }
        }
    }

    @MainActor
    private func scheduleUploadQueueFollowUpIfNeeded(
        items: [DesktopUploadQueueItem],
        reason: String,
        shouldRetryLocalPurgeAcknowledgement: Bool = false
    ) {
        guard !uploadQueueFollowUpScheduled else { return }
        let now = Date()
        let needsProcessingFollowUp = items.contains(where: { DesktopUploadQueueService.needsProcessingFollowUp($0, now: now) })
        let nextRetryDate = DesktopUploadQueueService.nextScheduledRetryDate(for: items, now: now)
        guard needsProcessingFollowUp || nextRetryDate != nil || shouldRetryLocalPurgeAcknowledgement else { return }
        uploadQueueFollowUpScheduled = true
        let followUpReason: String
        let delay: TimeInterval
        if shouldRetryLocalPurgeAcknowledgement {
            followUpReason = DesktopUploadFollowUpReason.localPurgeAcknowledgementRetry
            delay = 60
        } else if needsProcessingFollowUp {
            followUpReason = DesktopUploadFollowUpReason.processing(after: reason)
            delay = 10
        } else {
            followUpReason = DesktopUploadFollowUpReason.scheduledRetry
            delay = max(1, min(nextRetryDate?.timeIntervalSince(now) ?? 10, 60 * 60))
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + delay) {
            uploadQueueFollowUpScheduled = false
            refreshUploadQueueAndProcess(reason: followUpReason)
        }
    }

    @MainActor
    private func startUploadQueueNetworkMonitorIfNeeded() {
        guard uploadQueueNetworkMonitor == nil else { return }
        let monitor = NWPathMonitor()
        let queue = DispatchQueue(label: "pro.2brain.graf.upload-network-monitor", qos: .utility)
        monitor.pathUpdateHandler = { path in
            Task { @MainActor in
                let isSatisfied = path.status == .satisfied
                defer { uploadQueueNetworkWasSatisfied = isSatisfied }
                guard isSatisfied, !uploadQueueNetworkWasSatisfied else { return }
                await synchronizeRecordingDeletions()
                refreshUploadQueueAndProcess(reason: "network_recovered")
            }
        }
        uploadQueueNetworkMonitor = monitor
        monitor.start(queue: queue)
    }

    @MainActor
    private func enqueueLocalRecordingForUpload(
        manifest: LocalRecordingManifest,
        directoryURL: URL?,
        reason: String,
        calendarContextEventId: String? = nil,
        calendarMatchAttemptId: String? = nil
    ) {
        guard let directoryURL else { return }
        var enrichedManifest = manifest
        if enrichedManifest.directoryId == activeRecordingDirectoryID {
            if let extracted = activeMeetingDetectionTitle {
                if let existing = enrichedManifest.recordingMetadata,
                   existing.titleSource == .appContext || existing.titleSource == .generic {
                    enrichedManifest.recordingMetadata = RecordingMetadataResolver().resolve(
                        startedAt: enrichedManifest.startedAt,
                        stoppedAt: enrichedManifest.stoppedAt,
                        directoryId: enrichedManifest.directoryId,
                        sessionId: enrichedManifest.sessionId,
                        approvedAppName: enrichedManifest.scopeApproval?.sourceDisplayName,
                        detectedMeetingTitle: extracted.title,
                        detectedTitleSource: extracted.source
                    )
                } else if enrichedManifest.recordingMetadata == nil {
                    enrichedManifest.recordingMetadata = RecordingMetadataResolver().resolve(
                        startedAt: enrichedManifest.startedAt,
                        stoppedAt: enrichedManifest.stoppedAt,
                        directoryId: enrichedManifest.directoryId,
                        sessionId: enrichedManifest.sessionId,
                        approvedAppName: enrichedManifest.scopeApproval?.sourceDisplayName,
                        detectedMeetingTitle: extracted.title,
                        detectedTitleSource: extracted.source
                    )
                }
            }
            activeMeetingDetectionTitle = nil
            activeMeetingDetectionProviderFamily = nil
            activeRecordingDirectoryID = nil
        }
        do {
            let item = try desktopUploadQueueService.enqueue(
                manifest: enrichedManifest,
                directoryURL: directoryURL,
                reason: reason,
                calendarContextEventId: calendarContextEventId,
                calendarMatchAttemptId: calendarMatchAttemptId
            )
            uploadQueueItems = try desktopUploadQueueService.loadItems()
            let event: AuditEventName = switch item.state {
            case .saving, .queued, .uploading:
                .uploadQueued
            case .retrying:
                .uploadRetrying
            case .uploaded:
                .uploadUploaded
            case .degraded, .blocked:
                .uploadBlocked
            case .failed, .terminalDeleted:
                .uploadFailed
            }
            AppLog.writeRaw(
                event: event.rawValue,
                detail: "queueId=\(item.id) directoryId=\(item.directoryId) state=\(item.state.rawValue) retryMode=\(item.retryMode.rawValue) failureCategory=\(item.failureCategory.rawValue)"
            )
            refreshUploadQueueAndProcess(reason: "enqueue_\(reason)")
        } catch {
            AppLog.writeRaw(
                event: AuditEventName.uploadFailed.rawValue,
                detail: "reason=enqueue_\(reason) sessionId=\(manifest.sessionId) directoryId=\(manifest.directoryId) error=\(error)"
            )
        }
    }

    @MainActor
    private func enqueueLocalRecordingAsSaving(directoryURL: URL?) {
        guard let directoryURL,
              let manifest = try? LocalRecordingManifestService().read(
                from: directoryURL.appendingPathComponent("manifest.json")
              )
        else {
            return
        }
        do {
            _ = try desktopUploadQueueService.enqueueSaving(
                manifest: manifest,
                directoryURL: directoryURL,
                calendarContextEventId: activeCalendarContextEventId,
                calendarMatchAttemptId: activeCalendarMatchAttemptId
            )
            uploadQueueItems = try desktopUploadQueueService.loadItems()
        } catch {
            AppLog.writeRaw(
                event: AuditEventName.uploadFailed.rawValue,
                detail: "reason=enqueue_saving sessionId=\(manifest.sessionId) directoryId=\(manifest.directoryId) error=\(error)"
            )
        }
    }

    @MainActor
    private func synchronizeRecordingDeletions() async {
        guard !deletionSyncInProgress else { return }
        deletionSyncInProgress = true
        defer { deletionSyncInProgress = false }
        let service = desktopUploadQueueService
        try? await service.synchronizeRecordingLifecycle()
        uploadQueueItems = (try? service.loadItems()) ?? uploadQueueItems
        recordingDeletionOperations = (try? service.currentDeletionOperations()) ?? recordingDeletionOperations
        try? await Task.detached(priority: .utility) { try service.finishLocalOnlyDeletions() }.value
        try? await executeRecordingDeletionRequests()
        _ = try? await service.acknowledgePendingLocalPurgeTasks()
        uploadQueueItems = (try? service.loadItems()) ?? uploadQueueItems
        recordingDeletionOperations = (try? service.currentDeletionOperations()) ?? recordingDeletionOperations
    }

    @MainActor
    private func executeRecordingDeletionRequests() async throws {
        let service = desktopUploadQueueService
        try await service.processDeletionRequests { items in
            await MainActor.run {
                uploadQueueItems = items
                recordingDeletionOperations = (try? service.currentDeletionOperations()) ?? []
            }
        }
    }

    @MainActor
    private func deleteRecordingSelection(_ selection: EmbeddedCabinetDeletionSelection) async -> EmbeddedCabinetDeletionResult {
        let service = desktopUploadQueueService
        let requested: [RecordingDeletionOperation]
        do {
            requested = try await Task.detached(priority: .utility) {
                try service.requestDeletion(
                    itemIDs: selection.localIDs,
                    meetingIDs: selection.meetingIDs,
                    localOnlyItemIDs: selection.localOnlyIDs
                )
            }.value
        } catch RecordingDeletionError.scopeChanged {
            uploadQueueItems = (try? service.loadItems()) ?? uploadQueueItems
            recordingDeletionOperations = (try? service.currentDeletionOperations()) ?? recordingDeletionOperations
            return .scopeChangedFailure
        } catch { return .failed }
        uploadQueueItems = (try? service.loadItems()) ?? uploadQueueItems
        recordingDeletionOperations = (try? service.currentDeletionOperations()) ?? recordingDeletionOperations
        // The batch is already durable. Failure of one executor must not suppress the other.
        try? await Task.detached(priority: .utility) { try service.finishLocalOnlyDeletions() }.value
        try? await executeRecordingDeletionRequests()
        uploadQueueItems = (try? service.loadItems()) ?? uploadQueueItems
        recordingDeletionOperations = (try? service.currentDeletionOperations()) ?? recordingDeletionOperations
        refreshUploadQueueAndProcess(reason: "recording_deletion")
        var result = EmbeddedCabinetDeletionResult()
        let current = requested.first.flatMap { try? service.loadDeletionOperations(scope: $0.scope) }
        for operation in Dictionary(requested.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first }).values {
            let phase = current?.first(where: { $0.id == operation.id })?.phase ?? operation.phase
            if phase.isAccepted { result.accepted += 1 }
            else if phase == .rejected { result.rejected += 1 }
            else { result.pending += 1 }
        }
        for id in selection.localIDs {
            guard let item = uploadQueueItems.first(where: { $0.id == id }),
                  item.state == .terminalDeleted, item.serverCreationAttempted == false,
                  item.retentionDecision.reason == "local_copy_deleted_by_user" else { continue }
            if item.retentionDecision.localArtifactsRetained { result.pending += 1 }
            else { result.accepted += 1 }
        }
        return result
    }

    @MainActor
    private func handleLocalRecordingAction(_ action: String, itemId: String) {
        do {
            switch action {
            case EmbeddedCabinetLocalRecordingBridge.saveAction:
                Task { @MainActor in
                    await saveLocalRecordingAudio(itemId: itemId)
                }
            case EmbeddedCabinetLocalRecordingBridge.sendAction:
                _ = try desktopUploadQueueService.retry(itemId: itemId)
                uploadQueueItems = try desktopUploadQueueService.loadItems()
                refreshUploadQueueAndProcess(reason: "manual_send")
            case EmbeddedCabinetLocalRecordingBridge.deleteAction:
                do {
                    _ = try desktopUploadQueueService.requestDeletion(itemIDs: [itemId], localOnlyItemIDs: [itemId])
                    uploadQueueItems = try desktopUploadQueueService.loadItems()
                    Task { await synchronizeRecordingDeletions() }
                } catch RecordingDeletionError.scopeChanged {
                    uploadQueueItems = (try? desktopUploadQueueService.loadItems()) ?? uploadQueueItems
                    recordingDeletionOperations = (try? desktopUploadQueueService.currentDeletionOperations()) ?? recordingDeletionOperations
                    let alert = NSAlert()
                    alert.messageText = GrafL10n.tr("content.deletionScopeChanged.title")
                    alert.informativeText = GrafL10n.tr("content.deletionScopeChanged.body")
                    alert.addButton(withTitle: GrafL10n.tr("common.understood"))
                    alert.runModal()
                }
            case EmbeddedCabinetLocalRecordingBridge.freeSpaceAction:
                guard let item = try desktopUploadQueueService.loadItems().first(where: { $0.id == itemId }),
                      let bytes = LocalCacheCleanupCandidatePolicy.cleanupBytes(for: item) else {
                    return
                }
                Task { @MainActor in
                    let offerable = await probeLocalCacheCleanupAvailability(items: [item])
                    guard offerable.contains(item.id) else { return }
                    presentLocalCacheCleanupConfirmation(itemID: itemId, bytes: bytes)
                }
            default:
                return
            }
        } catch {
            let nsError = error as NSError
            AppLog.writeRaw(
                event: AuditEventName.uploadFailed.rawValue,
                detail: "reason=local_recording_action action=\(action) itemId=\(itemId) domain=\(nsError.domain) code=\(nsError.code)"
            )
        }
    }

    @MainActor
    private func saveLocalRecordingAudio(itemId: String) async {
        let service = desktopUploadQueueService
        do {
            guard let item = try service.loadItems().first(where: { $0.id == itemId }),
                  !item.lifecycleBlocksContent else {
                return
            }
            var lifecycleBlockedDeletion = false
            if item.serverCreationAttempted == true || item.meetingId != nil {
                do {
                    try await service.synchronizeRecordingLifecycle(priorityItemIDs: [itemId])
                } catch {
                    // Offline or transient network failure must not block saving an
                    // already verified local audio file unless deletion was confirmed.
                    if let refreshed = try? service.loadItems().first(where: { $0.id == itemId }),
                       refreshed.lifecycleBlocksContent {
                        lifecycleBlockedDeletion = true
                    }
                }
            }
            if lifecycleBlockedDeletion {
                return
            }
            _ = try await Task.detached(priority: .utility) {
                try service.localReviewAudioURL(itemId: itemId)
            }.value
            guard let current = try service.loadItems().first(where: { $0.id == itemId }),
                  !current.lifecycleBlocksContent else {
                return
            }
            let panel = NSSavePanel()
            panel.allowedContentTypes = [.mpeg4Audio]
            panel.allowsOtherFileTypes = false
            panel.canCreateDirectories = true
            panel.isExtensionHidden = false
            panel.title = GrafL10n.tr("content.exportAudio.title")
            panel.message = GrafL10n.tr("webview.savePanel.message")
            panel.prompt = GrafL10n.tr("webview.savePanel.prompt")
            panel.nameFieldStringValue = EmbeddedCabinetWebView.safeDownloadFilename(
                current.exportAudioFileName
            )
            let finish: @Sendable (NSApplication.ModalResponse) -> Void = { response in
                Task { @MainActor in
                    guard let destinationURL = EmbeddedCabinetWebView.nativeSaveDestination(
                        response: response,
                        selectedURL: panel.url
                    ) else {
                        return
                    }
                    Task.detached(priority: .userInitiated) {
                        do {
                            try service.exportLocalReviewAudio(itemId: itemId, to: destinationURL)
                        } catch {
                            await MainActor.run {
                                self.uploadQueueItems = (try? service.loadItems()) ?? self.uploadQueueItems
                                self.recordingBlocker = .init(
                                    kind: .capture,
                                    message: GrafL10n.tr("content.exportAudio.failed")
                                )
                                let nsError = error as NSError
                                AppLog.writeRaw(
                                    event: "local_recording.export_failed",
                                    detail: "itemId=\(itemId) domain=\(nsError.domain) code=\(nsError.code)"
                                )
                            }
                        }
                    }
                }
            }
            if let window = NSApp.keyWindow ?? NSApp.mainWindow {
                panel.beginSheetModal(for: window, completionHandler: finish)
            } else {
                panel.begin(completionHandler: finish)
            }
        } catch {
            uploadQueueItems = (try? service.loadItems()) ?? uploadQueueItems
        }
    }

    private func localCaptureFailureCopy(failureCode: String, sessionID: String?) -> String {
        guard let sessionID,
              let items = try? desktopUploadQueueService.loadItems(),
              let item = items.first(where: { $0.sessionId == sessionID }),
              (try? desktopUploadQueueService.localReviewAudioURL(itemId: item.id)) != nil
        else {
            return SystemAudioStatusLabels.captureFailureDetail(failureCode: failureCode, hasPlayableFragment: false)
        }
        return SystemAudioStatusLabels.captureFailureDetail(failureCode: failureCode, hasPlayableFragment: true)
    }

    private func recordingBlockerPresentation(
        for snapshot: RecordingPrerequisiteSnapshot
    ) -> RecordingBlockerPresentation? {
        let action = snapshot.recoveryAction.map { recoveryActionText($0) } ?? GrafL10n.tr("content.prereq.defaultAction")
        switch snapshot.blockedReason {
        case .none:
            return nil
        case .captureUnavailable:
            return .init(kind: .capture, message: GrafL10n.format("content.prereq.captureUnavailable", ["action": action]))
        case .policyDisabled:
            return .init(kind: .policy, message: GrafL10n.format("content.prereq.policyDisabled", ["action": action]))
        case .permissionDenied:
            return .init(kind: .permission, message: GrafL10n.format("content.prereq.permissionDenied", ["action": action]))
        case .storageUnsafe:
            return .init(kind: .storage, message: GrafL10n.format("content.prereq.storageUnsafe", ["action": action]))
        case .indicatorUnavailable:
            return .init(kind: .indicator, message: GrafL10n.format("content.prereq.indicatorUnavailable", ["action": action]))
        case .sourceAppIneligible:
            return .init(kind: .source, message: GrafL10n.format("content.prereq.sourceIneligible", ["action": action]))
        case .alreadyRecording:
            return .init(kind: .alreadyRecording, message: GrafL10n.tr("content.prereq.alreadyRecording"))
        case .captureFailed:
            return .init(kind: .capture, message: GrafL10n.format("content.prereq.captureFailed", ["action": action]))
        case .unknown:
            return .init(kind: .unknown, message: GrafL10n.format("content.prereq.unknown", ["action": action]))
        }
    }

    private func recoveryActionText(_ action: String) -> String {
        switch action {
        case "refresh_local_audio_status":
            return GrafL10n.tr("content.recovery.refreshAudio")
        case "select_physical_microphone":
            return GrafL10n.tr("content.recovery.selectMic")
        case "select_physical_speaker":
            return GrafL10n.tr("content.recovery.selectSpeaker")
        case "grant_microphone":
            return GrafL10n.tr("content.recovery.grantMic")
        case "grant_system_audio":
            return GrafL10n.tr("content.recovery.grantSystemAudio")
        case "Review workspace recording policy":
            return GrafL10n.tr("content.recovery.reviewPolicy")
        case "Use an approved meeting target":
            return GrafL10n.tr("content.recovery.openMeetingApp")
        case "Enable recording policy before starting":
            return GrafL10n.tr("content.recovery.enablePolicy")
        case "Grant microphone permission in System Settings":
            return GrafL10n.tr("content.recovery.grantMicSettings")
        case "Grant Screen & System Audio permission in System Settings":
            return GrafL10n.tr("content.recovery.grantScreenSettings")
        case "Free local storage or reduce retention before recording":
            return GrafL10n.tr("content.recovery.freeSpace")
        case "Restore visible capture indicator before recording":
            return GrafL10n.tr("content.recovery.restartGraf")
        default:
            return GrafL10n.tr("content.startBlocked.checkSettings")
        }
    }

    private var localRecordingPresentation: LocalRecordingPresentation? {
        guard let manifest = localRecordingManifest else {
            guard localRecordingActive else { return nil }
            return .active(paused: captureSession?.state == .paused)
        }
        return .from(
            manifest.status,
            partialContinuity: manifest.partialContinuity == true
        )
    }

    private var meetingMuteTruthWarningText: String? {
        guard localRecordingActive || recordingStopInProgress else {
            return nil
        }
        return SystemAudioStatusLabels.meetingMuteTruthLimitationCopy
    }

    @MainActor
    private func pollRecordingLevelsIfNeeded() {
        guard localRecordingActive, !recordingStartInProgress, !recordingStopInProgress else {
            if liveRecordingLevels != .inactive {
                liveRecordingLevels = .inactive
            }
            return
        }
        guard !levelsPollInProgress else { return }

        levelsPollInProgress = true
        let writer = localRecordingWriter
        Task {
            let recordingLevels = await writer.currentLevelsAsync()
            await MainActor.run {
                levelsPollInProgress = false
                guard writer === localRecordingWriter,
                      localRecordingActive,
                      !recordingStartInProgress,
                      !recordingStopInProgress else {
                    if liveRecordingLevels != .inactive {
                        liveRecordingLevels = .inactive
                    }
                    return
                }
                if recordingLevels != liveRecordingLevels {
                    liveRecordingLevels = recordingLevels
                }
                if recordingLevels.reachedMaximumDuration,
                   [.active, .paused, .degraded].contains(captureSession?.state),
                   !recordingStopInProgress {
                    Task { @MainActor in
                        let stopped = await stopManualRecording(
                            reason: .userRequested,
                            evidenceInitiator: .systemFailClosed,
                            enqueueReason: "maximum_duration_reached"
                        )
                        if stopped {
                            recordingBlocker = .init(
                                kind: .capture,
                                message: GrafL10n.tr("content.maxDurationReached")
                            )
                        }
                    }
                    return
                }
                if let failureCode = recordingLevels.integrityFailureCode,
                   [.active, .paused, .degraded].contains(captureSession?.state),
                   !recordingStopInProgress {
                    if captureSession?.state != .degraded,
                       let degraded = try? captureController.markDegraded(
                           source: failureCode == "source_stopped" ? "microphone" : "capture_integrity",
                           recoveryAction: GrafL10n.tr("content.integrityDegradedRecovery")
                       ) {
                        captureSession = degraded
                    }
                    let sessionID = captureSession?.id
                    Task { @MainActor in
                        let stopped = await stopManualRecording(
                            reason: .failed,
                            evidenceInitiator: .systemFailClosed,
                            enqueueReason: "capture_integrity_failure"
                        )
                        if stopped {
                            recordingBlocker = .init(
                                kind: .capture,
                                message: localCaptureFailureCopy(
                                    failureCode: failureCode,
                                    sessionID: sessionID
                                )
                            )
                        }
                    }
                    return
                }
                if localFootprintRefreshCount == 0,
                   localFootprintMeasuredAt.map({ Date().timeIntervalSince($0) >= 15 }) ?? true {
                    Task { @MainActor in
                        let risk = await refreshLocalFootprintRisk(force: true)
                        guard risk == .mustDegradeOrStop,
                              localRecordingActive,
                              !recordingStopInProgress else {
                            return
                        }
                        let stopped = await stopManualRecording(
                            reason: .storageUnsafe,
                            evidenceInitiator: .systemFailClosed,
                            enqueueReason: "storage_reserve_reached"
                        )
                        if stopped {
                            recordingBlocker = .init(
                                kind: .storage,
                                message: GrafL10n.tr("content.lowDiskSpaceStopped")
                            )
                        }
                    }
                }
            }
        }
    }
}

private enum MeetingDetectionStartCancellation: Error { case staleDecision }

private struct MeetingDetectionRecordingTarget: Equatable, Sendable {
    let targetID: String
    let bundleID: String
    let displayName: String
    let reason: MeetingDetectionStartReason
    let authEpoch: Int
    let presentationEpoch: UInt64

    var evidenceInitiator: RecordingEvidenceInitiator {
        reason == .promptButton ? .user : .assistedAutomation
    }

    var authorizationEvidence: [String: String] {
        [
            "meetingDetectionPreferenceSource": "local_three_state",
            "meetingDetectionConfirmationState": reason == .promptButton
                ? "prompt_button_confirmed"
                : (reason == .promptTimeout ? "prompt_timeout" : "saved_target_rule"),
        ]
    }
}

private struct MeetingDetectionPrompt: Identifiable, Equatable {
    let id: String
    let targetID: String
    let bundleID: String
    let displayName: String
    let isHeuristic: Bool
    let allowTimeoutAutoStart: Bool
    init(
        targetID: String,
        bundleID: String,
        displayName: String,
        isHeuristic: Bool = false,
        allowTimeoutAutoStart: Bool = true
    ) {
        self.targetID = targetID
        self.bundleID = bundleID
        self.displayName = displayName
        self.isHeuristic = isHeuristic
        self.allowTimeoutAutoStart = allowTimeoutAutoStart
        id = "\(targetID):\(bundleID)"
    }
}

private enum MeetingDetectionPromptDismissReason: String, Sendable {
    case userSkipped = "user_skipped"
    case invalidated = "invalidated"
    case presentationUnavailable = "presentation_unavailable"
}
