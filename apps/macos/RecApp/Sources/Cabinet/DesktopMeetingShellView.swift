import AppKit
import SwiftUI
import TwoBrainRecShared

public enum DesktopMeetingShellChrome {
    public static let spacingSmall: CGFloat = 8
    public static let spacingMedium: CGFloat = 16
    public static let spacingLarge: CGFloat = 16
    public static let spacingXLarge: CGFloat = 24
    public static let controlHeight: CGFloat = 32
    public static let titlebarHeight: CGFloat = 40
    public static let titlebarControlHeight: CGFloat = 30
    public static let titlebarTrafficLightsInset: CGFloat = 76
    public static let problemBannerHeight: CGFloat = 36
    public static let webButtonHeight: CGFloat = 32
    public static let webButtonCornerRadius = DesktopDesignTokens.Radius.sm
    public static let webButtonHorizontalPadding: CGFloat = 12
    public static let webButtonDisabledOpacity: CGFloat = 0.68
    public static let webButtonPrimaryColor = DesktopDesignTokens.accentSolid
    public static let webButtonSecondaryDarkColor = DesktopDesignTokens.surface2
    public static let webButtonBorderDarkColor = DesktopDesignTokens.line
    public static let webButtonTextDarkColor = DesktopDesignTokens.text
    public static let webButtonDestructiveColor = DesktopDesignTokens.red
    public static let minimumInteractiveTarget: CGFloat = 40
    public static let shellBackgroundColor = DesktopDesignTokens.background
    public static let shellTitlebarColor = DesktopDesignTokens.panel
    public static let shellSurfaceColor = DesktopDesignTokens.surface
    public static let shellStrokeColor = DesktopDesignTokens.lineSoft
    public static let shellHighContrastStrokeColor = DesktopDesignTokens.line
    public static let shellAccentColor = DesktopDesignTokens.accentSolid
    public static var titlebarStartLabel: String { SystemAudioStatusLabels.compactRecordButtonTitle }
    public static var titlebarStopLabel: String { SystemAudioStatusLabels.compactStopButtonTitle }
    public static var appUpdateLabel: String { GrafL10n.tr("shell.appUpdate.label") }
    public static var appUpdateAccessibilityLabel: String { GrafL10n.tr("shell.appUpdate.a11y") }
    public static let appUpdateHitSize: CGFloat = 40
    public static let webEmbeddedBackgroundNSColor = NSColor(DesktopDesignTokens.background)
}

public enum DesktopWebButtonVariant: Equatable, Sendable {
    case secondary
    case primary
    case destructive
}

public struct DesktopWebButtonStyle: ButtonStyle {
    private let variant: DesktopWebButtonVariant
    private let fullWidth: Bool

    public init(_ variant: DesktopWebButtonVariant = .secondary, fullWidth: Bool = false) {
        self.variant = variant
        self.fullWidth = fullWidth
    }

    public func makeBody(configuration: Configuration) -> some View {
        DesktopWebButtonBody(
            configuration: configuration,
            variant: variant,
            fullWidth: fullWidth
        )
    }
}

private struct DesktopWebButtonBody: View {
    let configuration: ButtonStyleConfiguration
    let variant: DesktopWebButtonVariant
    let fullWidth: Bool

    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.controlSize) private var controlSize
    @State private var isHovered = false

    private var isCompact: Bool {
        controlSize == .small || controlSize == .mini
    }

    var body: some View {
        let shape = RoundedRectangle(
            cornerRadius: isCompact ? DesktopDesignTokens.Radius.xs : DesktopMeetingShellChrome.webButtonCornerRadius,
            style: .continuous
        )

        configuration.label
            .font(.system(
                size: isCompact ? DesktopDesignTokens.FontSize.helper : DesktopDesignTokens.FontSize.label,
                weight: variant == .primary ? .semibold : .medium
            ))
            .foregroundStyle(foregroundColor)
            .padding(.horizontal, isCompact ? 10 : DesktopMeetingShellChrome.webButtonHorizontalPadding)
            .frame(maxWidth: fullWidth ? .infinity : nil, minHeight: isCompact ? 26 : DesktopMeetingShellChrome.webButtonHeight)
            .background(effectiveBackgroundColor, in: shape)
            .overlay(shape.stroke(effectiveBorderColor, lineWidth: 1))
            .contentShape(shape)
            .opacity(isEnabled ? 1 : DesktopMeetingShellChrome.webButtonDisabledOpacity)
            .onHover { hovering in
                isHovered = hovering
            }
    }

    private var effectiveBackgroundColor: Color {
        switch variant {
        case .primary:
            if configuration.isPressed { return DesktopMeetingShellChrome.webButtonPrimaryColor.opacity(0.82) }
            if isHovered && isEnabled { return DesktopMeetingShellChrome.webButtonPrimaryColor.opacity(0.90) }
            return DesktopMeetingShellChrome.webButtonPrimaryColor
        case .secondary:
            if configuration.isPressed { return DesktopDesignTokens.surface3 }
            if isHovered && isEnabled { return DesktopDesignTokens.surface3.opacity(0.85) }
            return DesktopMeetingShellChrome.webButtonSecondaryDarkColor
        case .destructive:
            if configuration.isPressed { return DesktopDesignTokens.red.opacity(0.18) }
            if isHovered && isEnabled { return DesktopDesignTokens.red.opacity(0.11) }
            return DesktopMeetingShellChrome.webButtonSecondaryDarkColor
        }
    }

    private var effectiveBorderColor: Color {
        switch variant {
        case .primary:
            return isHovered && isEnabled
                ? DesktopMeetingShellChrome.webButtonPrimaryColor.opacity(0.90)
                : DesktopMeetingShellChrome.webButtonPrimaryColor
        case .secondary:
            return isHovered && isEnabled ? DesktopDesignTokens.line : DesktopDesignTokens.lineSoft
        case .destructive:
            return isHovered && isEnabled ? DesktopDesignTokens.red.opacity(0.65) : DesktopDesignTokens.lineSoft
        }
    }

    private var foregroundColor: Color {
        switch variant {
        case .primary:
            return DesktopDesignTokens.accentForeground
        case .secondary:
            return DesktopMeetingShellChrome.webButtonTextDarkColor
        case .destructive:
            return DesktopMeetingShellChrome.webButtonDestructiveColor
        }
    }
}

private struct TitlebarInteractiveHalfButtonStyle: ButtonStyle {
    let tintOverlay: Color

    func makeBody(configuration: Configuration) -> some View {
        TitlebarInteractiveHalfButtonBody(
            configuration: configuration,
            tintOverlay: tintOverlay
        )
    }
}

private struct TitlebarInteractiveHalfButtonBody: View {
    let configuration: ButtonStyle.Configuration
    let tintOverlay: Color
    @Environment(\.isEnabled) private var isEnabled
    @State private var isHovered = false

    var body: some View {
        configuration.label
            .overlay(
                tintOverlay.opacity(
                    !isEnabled ? 0 : (configuration.isPressed ? 0.18 : (isHovered ? 0.10 : 0))
                )
            )
            .opacity(isEnabled ? 1 : DesktopMeetingShellChrome.webButtonDisabledOpacity)
            .onHover { isHovered = $0 }
    }
}

private struct TitlebarCapsuleButtonStyle: ButtonStyle {
    let cornerRadius: CGFloat
    let baseFill: Color
    let hoverFill: Color
    let pressedFill: Color

    func makeBody(configuration: Configuration) -> some View {
        TitlebarCapsuleButtonBody(
            configuration: configuration,
            cornerRadius: cornerRadius,
            baseFill: baseFill,
            hoverFill: hoverFill,
            pressedFill: pressedFill
        )
    }
}

private struct TitlebarCapsuleButtonBody: View {
    let configuration: ButtonStyle.Configuration
    let cornerRadius: CGFloat
    let baseFill: Color
    let hoverFill: Color
    let pressedFill: Color
    @Environment(\.isEnabled) private var isEnabled
    @State private var isHovered = false

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        let fill: Color = !isEnabled
            ? baseFill
            : (configuration.isPressed ? pressedFill : (isHovered ? hoverFill : baseFill))
        configuration.label
            .background(shape.fill(fill))
            .contentShape(shape)
            .opacity(isEnabled ? 1 : 0.48)
            .onHover { isHovered = $0 }
    }
}

public enum DesktopMeetingShellLocalQueuePolicy {
    public static func allRowsForLocalMode(
        _ items: [DesktopUploadQueueItem],
        limit: Int = 12
    ) -> [DesktopUploadQueueItem] {
        Array(items.sortedForNativeLocalDisplay().prefix(limit))
    }

    public static func measuredProgress(for item: DesktopUploadQueueItem) -> Double? {
        guard item.state == .uploading else { return nil }
        let roles = item.serverTruth.uploadProgressRoles
        guard item.artifactProfile.totalUploadBytes(limitedToRoles: roles) > 0 else { return nil }
        let fraction = item.progressFraction
        guard fraction.isFinite else { return nil }
        return min(max(fraction, 0), 1)
    }

    public static func progressPercent(for item: DesktopUploadQueueItem) -> Int? {
        guard let fraction = measuredProgress(for: item) else { return nil }
        return min(100, max(0, Int(fraction * 100)))
    }

    public static func progressDetail(for item: DesktopUploadQueueItem) -> String? {
        guard let percent = progressPercent(for: item) else { return nil }
        return percent == 100
            ? GrafL10n.tr("shell.progress.verifying")
            : GrafL10n.tr("shell.progress.uploading")
    }

    public static func progressAccessibilityLabel(for item: DesktopUploadQueueItem) -> String? {
        guard let percent = progressPercent(for: item) else { return nil }
        return GrafL10n.format("shell.progress.a11y", ["percent": "\(percent)"])
    }
}

private extension Array where Element == DesktopUploadQueueItem {
    func sortedForNativeLocalDisplay() -> [DesktopUploadQueueItem] {
        sorted {
            if $0.displayStartedAt != $1.displayStartedAt {
                return $0.displayStartedAt > $1.displayStartedAt
            }
            return $0.id < $1.id
        }
    }
}

/// Контекстный баннер под верхней панелью. В норме равен `nil` и занимает 0pt.
public enum DesktopMeetingShellProblemBanner: Equatable, Sendable {
    case degradedSource(message: String)
    case blocker(title: String, message: String, isPermission: Bool)
    case permissionsMissing(message: String)
    case storageWarning(message: String)

    @MainActor
    public static func resolve(
        session: CaptureSession?,
        blockedReason: RecordingBlockerPresentation?,
        readinessStatus: DesktopPermissionOnboardingStatus,
        storageWarning: String?
    ) -> DesktopMeetingShellProblemBanner? {
        if let session, let recovery = CaptureControlView.degradedSourceRecovery(for: session) {
            return .degradedSource(message: recovery)
        }
        if let blockedReason, blockedReason.isActionable {
            return .blocker(
                title: blockedReason.title,
                message: blockedReason.message,
                isPermission: blockedReason.kind == .permission
            )
        }
        if let readinessSummary = CaptureControlView.visibleReadinessSummary(for: readinessStatus, session: session) {
            return .permissionsMissing(message: readinessSummary)
        }
        if let storageWarning, !storageWarning.isEmpty {
            return .storageWarning(message: storageWarning)
        }
        return nil
    }
}

@MainActor
public struct DesktopMeetingShellView<MeetingsWorkspace: View>: View {
    private let session: CaptureSession?
    private let uploadQueueItems: [DesktopUploadQueueItem]
    private let cabinetConfigured: Bool
    private let cabinetState: DesktopCabinetState
    private let navigationController: EmbeddedCabinetNavigationController?
    private let blockedReason: RecordingBlockerPresentation?
    private let localRecordingStatus: LocalRecordingPresentation?
    private let muteTruthWarning: String?
    private let storageWarning: String?
    private let recordingMicrophoneSelection: RecordingMicrophoneSelection?
    private let recordingMicrophoneInputs: [PhysicalAudioDevice]
    private let selectedRecordingMicrophoneDeviceId: String?
    private let meetingDetectionStatus: MeetingDetectionStatus?
    private let readinessStatus: DesktopPermissionOnboardingStatus
    private let metersModel: RecordingMetersModel
    private let startRecordingAvailable: Bool
    private let recordingTransitionInProgress: Bool
    private let showsAppUpdateBadge: Bool
    private let appUpdatePresentation: AppUpdatePresentation?
    private let appUpdateActionEnabled: Bool
    private let onStartRecording: () -> Void
    private let onStopRecording: () -> Void
    private let onPauseRecording: () -> Void
    private let onResumeRecording: () -> Void
    private let onSelectRecordingMicrophone: (String?) -> Void
    private let onOpenMeetingDetectionSettings: () -> Void
    private let onPermissionRecovery: () -> Void
    private let onCheckForUpdates: () -> Void
    private let onDismissBlocker: (() -> Void)?
    private let onRefreshLocalCacheStatus: (() async -> LocalCacheStatusPresentation?)?
    private let onSetAutoEvictionEnabled: ((Bool) -> Void)?
    private let onFreeLocalSpace: ((String) async -> LocalCacheCleanupOutcome)?
    private let onProbeLocalCacheCleanupAvailability:
        (([DesktopUploadQueueItem]) async -> Set<String>)?
    private let meetingsWorkspace: MeetingsWorkspace

    @State private var localCacheStatusPresentation: LocalCacheStatusPresentation?
    @State private var cleanupPrompt: LocalCacheCleanupPrompt?
    @State private var cleanupInProgress = false
    @State private var cleanupResultMessage: String?
    @State private var showsLocalCachePanel = false
    @State private var showsRecordingPopover = false
    @State private var isWindowFullScreen = false
    @State private var cleanupOfferableItemIDs: Set<String>?
    @ObservedObject private var controlModel = DesktopControlModel.shared
    @AccessibilityFocusState private var focusedRecordingSessionID: String?
    @ObservedObject private var userTimeContext = DesktopUserTimeContext.shared
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared
    @Environment(\.colorSchemeContrast) private var colorSchemeContrast
    @Environment(\.desktopNotificationCard) private var notificationCard

    public init(
        session: CaptureSession?,
        uploadQueueItems: [DesktopUploadQueueItem],
        cabinetConfigured: Bool,
        cabinetState: DesktopCabinetState,
        navigationController: EmbeddedCabinetNavigationController? = nil,
        blockedReason: RecordingBlockerPresentation? = nil,
        localRecordingStatus: LocalRecordingPresentation? = nil,
        muteTruthWarning: String? = nil,
        storageWarning: String? = nil,
        recordingMicrophoneSelection: RecordingMicrophoneSelection? = nil,
        recordingMicrophoneInputs: [PhysicalAudioDevice] = [],
        selectedRecordingMicrophoneDeviceId: String? = nil,
        meetingDetectionStatus: MeetingDetectionStatus? = nil,
        readinessStatus: DesktopPermissionOnboardingStatus = .init(microphone: .granted, systemAudio: .granted),
        metersModel: RecordingMetersModel = RecordingMetersModel(),
        startRecordingAvailable: Bool = false,
        recordingTransitionInProgress: Bool = false,
        showsAppUpdateBadge: Bool = false,
        appUpdatePresentation: AppUpdatePresentation? = nil,
        appUpdateActionEnabled: Bool = false,
        onStartRecording: @escaping () -> Void = {},
        onStopRecording: @escaping () -> Void = {},
        onPauseRecording: @escaping () -> Void = {},
        onResumeRecording: @escaping () -> Void = {},
        onSelectRecordingMicrophone: @escaping (String?) -> Void = { _ in },
        onOpenMeetingDetectionSettings: @escaping () -> Void = {},
        onPermissionRecovery: @escaping () -> Void = {},
        onCheckForUpdates: @escaping () -> Void = {},
        onDismissBlocker: (() -> Void)? = nil,
        onRefreshLocalCacheStatus: (() async -> LocalCacheStatusPresentation?)? = nil,
        onSetAutoEvictionEnabled: ((Bool) -> Void)? = nil,
        onFreeLocalSpace: ((String) async -> LocalCacheCleanupOutcome)? = nil,
        onProbeLocalCacheCleanupAvailability:
            (([DesktopUploadQueueItem]) async -> Set<String>)? = nil,
        @ViewBuilder meetingsWorkspace: () -> MeetingsWorkspace
    ) {
        self.session = session
        self.uploadQueueItems = uploadQueueItems
        self.cabinetConfigured = cabinetConfigured
        self.cabinetState = cabinetState
        self.navigationController = navigationController
        self.blockedReason = blockedReason
        self.localRecordingStatus = localRecordingStatus
        self.muteTruthWarning = muteTruthWarning
        self.storageWarning = storageWarning
        self.recordingMicrophoneSelection = recordingMicrophoneSelection
        self.recordingMicrophoneInputs = recordingMicrophoneInputs
        self.selectedRecordingMicrophoneDeviceId = selectedRecordingMicrophoneDeviceId
        self.meetingDetectionStatus = meetingDetectionStatus
        self.readinessStatus = readinessStatus
        self.metersModel = metersModel
        self.startRecordingAvailable = startRecordingAvailable
        self.recordingTransitionInProgress = recordingTransitionInProgress
        self.showsAppUpdateBadge = showsAppUpdateBadge
        self.appUpdatePresentation = appUpdatePresentation
        self.appUpdateActionEnabled = appUpdateActionEnabled
        self.onStartRecording = onStartRecording
        self.onStopRecording = onStopRecording
        self.onPauseRecording = onPauseRecording
        self.onResumeRecording = onResumeRecording
        self.onSelectRecordingMicrophone = onSelectRecordingMicrophone
        self.onOpenMeetingDetectionSettings = onOpenMeetingDetectionSettings
        self.onPermissionRecovery = onPermissionRecovery
        self.onCheckForUpdates = onCheckForUpdates
        self.onDismissBlocker = onDismissBlocker
        self.onRefreshLocalCacheStatus = onRefreshLocalCacheStatus
        self.onSetAutoEvictionEnabled = onSetAutoEvictionEnabled
        self.onFreeLocalSpace = onFreeLocalSpace
        self.onProbeLocalCacheCleanupAvailability = onProbeLocalCacheCleanupAvailability
        self.meetingsWorkspace = meetingsWorkspace()
    }

    public var body: some View {
        let _ = localeObserver.locale
        VStack(spacing: 0) {
            titlebar
            if let appUpdatePresentation {
                AppUpdateNotice(
                    presentation: appUpdatePresentation,
                    isActionEnabled: appUpdateActionEnabled,
                    onUpdate: onCheckForUpdates
                )
            }
            if let banner = activeProblemBanner {
                problemBannerView(banner)
            }
            meetingsSurface
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(DesktopMeetingShellChrome.shellBackgroundColor)
        .tint(DesktopMeetingShellChrome.shellAccentColor)
        .ignoresSafeArea(.container, edges: .top)
        .onChange(of: controlModel.recordingNavigationRequest, initial: true) { _, _ in
            if let id = controlModel.selectedRecordingSessionID,
               attentionCustodySummaries.contains(where: { $0.primaryItem.sessionId == id }) {
                showsRecordingPopover = true
            }
        }
        .onChange(of: showsRecordingPopover) { _, isPresented in
            if !isPresented {
                controlModel.clearSelectedRecording()
            }
        }
        .task {
            await refreshLocalCacheStatus()
            await refreshCleanupAvailability()
        }
        .onChange(of: uploadQueueItems) { _, _ in
            Task { await refreshCleanupAvailability() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .twoBrainRecOpenLocalCacheFromTray)) { _ in
            openLocalCachePanel()
        }
        .sheet(item: $cleanupPrompt) { prompt in
            LocalCacheCleanupConfirmationView(
                bytes: prompt.bytes,
                isRunning: cleanupInProgress,
                onConfirm: {
                    Task { await runLocalCacheCleanup(prompt) }
                },
                onCancel: {
                    if !cleanupInProgress { cleanupPrompt = nil }
                }
            )
            .interactiveDismissDisabled(cleanupInProgress)
        }
        .sheet(isPresented: $showsLocalCachePanel) {
            LocalCachePanelView(
                initialStatus: localCacheStatusPresentation,
                candidates: localCachePanelCandidates,
                totalCandidateCount: locallyOfferableItems.count,
                timeZone: userTimeContext.timeZone,
                onRefreshStatus: {
                    let status = await onRefreshLocalCacheStatus?()
                    localCacheStatusPresentation = status
                    return status
                },
                onSetAutoEvictionEnabled: { enabled in
                    onSetAutoEvictionEnabled?(enabled)
                    Task { await refreshLocalCacheStatus() }
                },
                onConfirmCleanup: { prompt in
                    await runLocalCacheCleanup(prompt, publishBanner: false)
                },
                onClose: { showsLocalCachePanel = false }
            )
            .interactiveDismissDisabled(cleanupInProgress)
        }
        .accessibilityIdentifier("desktop-meeting-shell")
    }

    // MARK: - Unified Native Titlebar

    private var titlebar: some View {
        ZStack {
            WindowTitlebarDragArea(isFullScreen: $isWindowFullScreen)
                .frame(maxWidth: .infinity, maxHeight: .infinity)

            HStack(spacing: 10) {
                if !isWindowFullScreen {
                    Color.clear
                        .frame(width: DesktopMeetingShellChrome.titlebarTrafficLightsInset, height: 1)
                        .allowsHitTesting(false)
                }

                if let navigationController, cabinetConfigured, cabinetState.shouldShowEmbeddedSurface {
                    TitlebarNavigationCluster(controller: navigationController)
                }

                Spacer(minLength: 16)

                recordingCenter
                    .accessibilitySortPriority(2)
                    .accessibilityIdentifier(DesktopCabinetAccessibilityIdentifier.captureRegion)
            }
            .padding(.leading, isWindowFullScreen ? 12 : 0)
            .padding(.trailing, 12)
        }
        .frame(height: DesktopMeetingShellChrome.titlebarHeight)
        .frame(maxWidth: .infinity)
        .background(DesktopMeetingShellChrome.shellTitlebarColor)
        .overlay(alignment: .bottom) {
            Rectangle()
                .fill(shellStrokeColor)
                .frame(height: 1)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("desktop-window-titlebar")
    }

    private var recordingCenter: some View {
        Group {
            if let activeSession = recordingStripSession {
                activeRecordingCapsule(for: activeSession)
            } else {
                idleRecordingSplitControl
            }
        }
        .popover(isPresented: $showsRecordingPopover, arrowEdge: .bottom) {
            recordingPopoverContent
        }
    }

    private var idleRecordingSplitControl: some View {
        let needsPermissions = !readinessStatus.isReady
        let primaryFill = needsPermissions ? DesktopDesignTokens.amber : DesktopMeetingShellChrome.webButtonPrimaryColor
        let primaryForeground = needsPermissions ? DesktopDesignTokens.speakerContrastText : DesktopDesignTokens.accentForeground
        let primaryLabel = recordingTransitionInProgress
            ? GrafL10n.tr("shell.titlebar.starting")
            : (needsPermissions ? GrafL10n.tr("shell.titlebar.setupAccess") : DesktopMeetingShellChrome.titlebarStartLabel)
        let primarySymbol = recordingTransitionInProgress
            ? "clock"
            : (needsPermissions ? "exclamationmark.triangle.fill" : "record.circle.fill")
        let primaryDisabled = needsPermissions
            ? recordingTransitionInProgress
            : (!startRecordingAvailable || recordingTransitionInProgress)

        return HStack(spacing: 0) {
            Button(action: needsPermissions ? onPermissionRecovery : onStartRecording) {
                HStack(spacing: 6) {
                    if recordingTransitionInProgress {
                        ProgressView()
                            .controlSize(.mini)
                    } else {
                        Image(systemName: primarySymbol)
                            .font(.system(size: 12, weight: .bold))
                    }
                    Text(primaryLabel)
                        .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .semibold))
                        .lineLimit(1)
                }
                .foregroundStyle(primaryForeground)
                .padding(.horizontal, 12)
                .frame(height: DesktopMeetingShellChrome.titlebarControlHeight)
                .contentShape(Rectangle())
            }
            .buttonStyle(TitlebarInteractiveHalfButtonStyle(tintOverlay: primaryForeground))
            .disabled(primaryDisabled)
            .keyboardShortcut("r", modifiers: [.command, .shift])
            .help(
                needsPermissions
                    ? GrafL10n.tr("shell.titlebar.setupAccessHelp")
                    : "\(SystemAudioStatusLabels.recordButtonTitle) (⇧⌘R)"
            )
            .accessibilityLabel(
                needsPermissions
                    ? GrafL10n.tr("captureControl.prepareRecordingA11y")
                    : SystemAudioStatusLabels.recordButtonAccessibilityLabel
            )
            .accessibilityIdentifier("desktop-meeting-shell-start-recording-button")

            Rectangle()
                .fill(primaryForeground.opacity(0.24))
                .frame(width: 1, height: 16)

            Button {
                showsRecordingPopover.toggle()
            } label: {
                ZStack(alignment: .topTrailing) {
                    Image(systemName: "chevron.down")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(primaryForeground)
                        .frame(width: 26, height: DesktopMeetingShellChrome.titlebarControlHeight)
                        .contentShape(Rectangle())

                    if hasPopoverAttention {
                        Circle()
                            .fill(needsPermissions ? primaryForeground : DesktopDesignTokens.amber)
                            .frame(width: 6, height: 6)
                            .overlay(Circle().stroke(primaryFill, lineWidth: 1))
                            .padding(.top, 5)
                            .padding(.trailing, 5)
                    }
                }
            }
            .buttonStyle(TitlebarInteractiveHalfButtonStyle(tintOverlay: primaryForeground))
            .help(GrafL10n.tr("shell.titlebar.optionsHelp"))
            .accessibilityLabel(GrafL10n.tr("shell.titlebar.optionsA11y"))
            .accessibilityIdentifier("desktop-meeting-shell-recording-options-button")
        }
        .background(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm, style: .continuous)
                .fill(primaryFill)
        )
        .clipShape(RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm, style: .continuous))
        .opacity(primaryDisabled && !needsPermissions ? DesktopMeetingShellChrome.webButtonDisabledOpacity : 1)
    }

    private func activeRecordingCapsule(for activeSession: CaptureSession) -> some View {
        let indicatorColor = CaptureStatusItem.indicatorColor(for: activeSession)
        let showsPause = CaptureStatusItem.showsPauseButton(for: activeSession)
        let showsResume = CaptureStatusItem.showsResumeButton(for: activeSession)
        let showsStopAction = CaptureStatusItem.showsStopAction(for: activeSession)
        let canStop = CaptureStatusItem.shouldEnableStopButton(
            for: activeSession,
            stopDisabled: recordingTransitionInProgress
        )

        return HStack(spacing: 8) {
            Button {
                showsRecordingPopover.toggle()
            } label: {
                HStack(spacing: 7) {
                    Image(systemName: activeSession.state == .paused ? "record.circle.fill" : CaptureStatusItem.indicatorSystemImage(for: activeSession))
                        .font(.system(size: DesktopDesignTokens.FontSize.helper, weight: .bold))
                        .foregroundStyle(activeSession.state == .paused ? DesktopDesignTokens.red : indicatorColor)

                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        HStack(spacing: 6) {
                            Text(recordingElapsedText(for: activeSession, at: context.date))
                                .font(.system(size: DesktopDesignTokens.FontSize.helper, weight: .semibold, design: .monospaced))
                                .foregroundStyle(DesktopDesignTokens.text)
                                .lineLimit(1)
                                .fixedSize(horizontal: true, vertical: false)

                            if ShortRecordingHint.isShown(for: activeSession, now: context.date) {
                                Text(GrafL10n.currentLocale == .en ? "< 30s" : "< 30 с")
                                    .font(.system(size: DesktopDesignTokens.FontSize.caption, weight: .medium))
                                    .foregroundStyle(DesktopDesignTokens.muted)
                                    .lineLimit(1)
                                    .fixedSize(horizontal: true, vertical: false)
                                    .help(ShortRecordingHint.text)
                                    .accessibilityLabel(ShortRecordingHint.text)
                                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.shortRecordingHint + ".titlebar")
                            }
                        }
                    }

                    CompactLiveMetersObservedView(
                        meters: metersModel,
                        microphoneMuted: activeSession.state == .paused
                    )

                    if let sourceLabel = CaptureStatusItem.sourceIndicatorLabel(for: activeSession) {
                        Text(sourceLabel)
                            .font(.system(size: DesktopDesignTokens.FontSize.caption, weight: .medium))
                            .foregroundStyle(DesktopDesignTokens.muted)
                            .lineLimit(1)
                            .truncationMode(.tail)
                            .frame(minWidth: 0, maxWidth: 130, alignment: .leading)
                            .accessibilityLabel(
                                CaptureStatusItem.sourceAccessibilityLabel(for: activeSession) ?? sourceLabel
                            )
                            .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.recordingSource)
                            .help(CaptureStatusItem.sourceAccessibilityLabel(for: activeSession) ?? sourceLabel)
                    }

                    Image(systemName: "chevron.down")
                        .font(.system(size: 9, weight: .bold))
                        .foregroundStyle(DesktopDesignTokens.muted)
                }
                .padding(.leading, 8)
                .padding(.trailing, 5)
                .frame(height: 24)
            }
            .buttonStyle(TitlebarCapsuleButtonStyle(
                cornerRadius: 6,
                baseFill: .clear,
                hoverFill: DesktopDesignTokens.text.opacity(0.07),
                pressedFill: DesktopDesignTokens.text.opacity(0.13)
            ))
            .padding(.leading, 3)
            .help(GrafL10n.format("shell.titlebar.statusDetailsHelp", ["status": CaptureStatusItem.statusLabel(for: activeSession)]))
            .accessibilityLabel(GrafL10n.format("shell.titlebar.statusDetailsA11y", ["status": CaptureStatusItem.statusLabel(for: activeSession)]))
            .accessibilityIdentifier("desktop-meeting-shell-recording-status")

            if showsPause || showsResume {
                Rectangle()
                    .fill(shellStrokeColor)
                    .frame(width: 1, height: 16)

                let isPartialOrConflictMute = !showsPause && (
                    controlModel.snapshot.microphoneMuteScope == .recordingOnly
                        || controlModel.snapshot.microphoneMuteScope == .externalUnmuteConflict
                )
                let mutedTint = isPartialOrConflictMute ? DesktopDesignTokens.amber : DesktopDesignTokens.red

                Button(action: showsPause ? onPauseRecording : onResumeRecording) {
                    Image(systemName: showsPause ? "mic.fill" : "mic.slash.fill")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(showsPause ? DesktopDesignTokens.text : mutedTint)
                        .frame(width: 28, height: 24)
                }
                .buttonStyle(TitlebarCapsuleButtonStyle(
                    cornerRadius: 6,
                    baseFill: showsPause ? .clear : mutedTint.opacity(0.16),
                    hoverFill: showsPause ? DesktopDesignTokens.text.opacity(0.08) : mutedTint.opacity(0.24),
                    pressedFill: showsPause ? DesktopDesignTokens.text.opacity(0.14) : mutedTint.opacity(0.30)
                ))
                .disabled(!activeSession.stopActionAvailable || recordingTransitionInProgress)
                .help(
                    showsPause
                        ? SystemAudioStatusLabels.pauseButtonAccessibilityLabel
                        : SystemAudioStatusLabels.resumeButtonAccessibilityLabel
                )
                .accessibilityLabel(
                    showsPause
                        ? SystemAudioStatusLabels.pauseButtonAccessibilityLabel
                        : SystemAudioStatusLabels.resumeButtonAccessibilityLabel
                )
                .accessibilityIdentifier(
                    showsPause
                        ? SystemAudioAccessibilityIdentifier.pauseButton
                        : SystemAudioAccessibilityIdentifier.resumeButton
                )
            }

            if showsStopAction {
                Button(role: .destructive, action: onStopRecording) {
                    HStack(spacing: 5) {
                        Image(systemName: "stop.fill")
                            .font(.system(size: 10, weight: .bold))
                        Text(DesktopMeetingShellChrome.titlebarStopLabel)
                            .font(.system(size: DesktopDesignTokens.FontSize.helper, weight: .semibold))
                            .lineLimit(1)
                    }
                    .foregroundStyle(DesktopDesignTokens.onRed)
                    .padding(.horizontal, 10)
                    .frame(height: 24)
                }
                .buttonStyle(TitlebarCapsuleButtonStyle(
                    cornerRadius: 6,
                    baseFill: DesktopDesignTokens.red,
                    hoverFill: DesktopDesignTokens.red.opacity(0.88),
                    pressedFill: DesktopDesignTokens.red.opacity(0.76)
                ))
                .disabled(!canStop)
                .help("\(SystemAudioStatusLabels.stopButtonAccessibilityLabel) (⇧⌘S)")
                .accessibilityLabel(SystemAudioStatusLabels.stopButtonAccessibilityLabel)
                .accessibilityIdentifier("desktop-meeting-shell-stop-recording-button")
            } else if activeSession.state == .stopping {
                HStack(spacing: 6) {
                    ProgressView()
                        .controlSize(.mini)
                    Text(GrafL10n.tr("shell.titlebar.saving"))
                        .font(.system(size: DesktopDesignTokens.FontSize.caption, weight: .medium))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        .lineLimit(1)
                }
                .padding(.trailing, 6)
            }
        }
        .padding(.trailing, 4)
        .frame(height: DesktopMeetingShellChrome.titlebarControlHeight)
        .background(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm, style: .continuous)
                .fill(DesktopMeetingShellChrome.shellSurfaceColor)
        )
        .overlay(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm, style: .continuous)
                .stroke(indicatorColor.opacity(0.5), lineWidth: 1)
        )
        .background(DesktopNotificationProtectedRegion(card: notificationCard).allowsHitTesting(false))
        .accessibilityElement(children: .contain)
        .accessibilityLabel(GrafL10n.format("shell.titlebarHUD.a11y", ["status": CaptureStatusItem.statusLabel(for: activeSession)]))
        .accessibilityIdentifier("systemAudio.titlebarRecordingHUD")
    }

    // MARK: - Recording Control Popover

    private var recordingPopoverContent: some View {
        ScrollViewReader { proxy in
            ViewThatFits(in: .vertical) {
                recordingPopoverBody
                    .frame(width: 316)

                ScrollView(.vertical, showsIndicators: true) {
                    recordingPopoverBody
                }
                .frame(width: 316, height: 460)
            }
            .frame(maxHeight: 460)
            .task(id: controlModel.recordingNavigationRequest) {
                guard let id = controlModel.selectedRecordingSessionID else { return }
                await Task.yield()
                if attentionCustodySummaries.contains(where: { $0.primaryItem.sessionId == id }) {
                    let target = "custody:" + id
                    proxy.scrollTo(target, anchor: .center)
                    focusedRecordingSessionID = target
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("desktop-recording-control-popover")
    }

    private var recordingPopoverBody: some View {
        VStack(alignment: .leading, spacing: 14) {
            if let activeSession = recordingStripSession {
                VStack(alignment: .leading, spacing: 10) {
                    HStack(spacing: 7) {
                        Image(systemName: CaptureStatusItem.indicatorSystemImage(for: activeSession))
                            .foregroundStyle(CaptureStatusItem.indicatorColor(for: activeSession))
                        Text(CaptureStatusItem.statusLabel(for: activeSession))
                            .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .semibold))
                        Spacer()
                    }

                    LiveRecordingMetersObservedView(
                        meters: metersModel,
                        microphoneMuted: activeSession.state == .paused
                    )

                    if let muteTruthWarning, !muteTruthWarning.isEmpty {
                        Text(muteTruthWarning)
                            .font(.caption2)
                            .foregroundStyle(DesktopDesignTokens.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityLabel(muteTruthWarning)
                            .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.muteTruthWarning)
                    }
                }

                Divider()
            } else if let localRecordingStatus, localRecordingStatus.requiresAttention {
                VStack(alignment: .leading, spacing: 4) {
                    Label(localRecordingStatus.title, systemImage: localRecordingStatus.systemImage)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(CaptureControlView.color(for: localRecordingStatus.tone))
                    if let detail = localRecordingStatus.detail {
                        Text(detail)
                            .font(.caption2)
                            .foregroundStyle(DesktopDesignTokens.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel(CaptureControlView.accessibilityLabel(for: localRecordingStatus))
                .accessibilityIdentifier("desktop-meeting-shell-local-recording-status")

                Divider()
            }

            popoverMicrophoneSection

            Divider()

            popoverAutoRecordRow

            Divider()

            popoverLocalCacheRow

            if attentionCustodyItemCount > 0 {
                Divider()
                popoverAttentionCustodySection
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var popoverMicrophoneSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Image(systemName: "mic")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(DesktopDesignTokens.muted)
                Text(GrafL10n.tr("capture.microphoneTitle"))
                    .font(.caption.weight(.semibold))
                Spacer()
            }

            Menu {
                Button {
                    onSelectRecordingMicrophone(nil)
                } label: {
                    if selectedRecordingMicrophoneDeviceId == nil {
                        Label(GrafL10n.tr("captureControl.macOSDefault"), systemImage: "checkmark")
                    } else {
                        Text(GrafL10n.tr("captureControl.macOSDefault"))
                    }
                }
                if !recordingMicrophoneInputs.isEmpty {
                    Divider()
                }
                ForEach(recordingMicrophoneInputs, id: \.id) { input in
                    Button {
                        onSelectRecordingMicrophone(input.id)
                    } label: {
                        if selectedRecordingMicrophoneDeviceId == input.id {
                            Label(input.displayName, systemImage: "checkmark")
                        } else {
                            Text(input.displayName)
                        }
                    }
                }
            } label: {
                HStack(spacing: 8) {
                    Text(recordingMicrophoneMenuTitle)
                        .font(.system(size: DesktopDesignTokens.FontSize.helper, weight: .medium))
                        .foregroundStyle(DesktopDesignTokens.text)
                        .lineLimit(1)
                        .truncationMode(.tail)
                    Spacer()
                    Image(systemName: "chevron.up.chevron.down")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(DesktopDesignTokens.muted)
                }
                .padding(.horizontal, 10)
                .frame(height: 30)
                .background(
                    RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm, style: .continuous)
                        .fill(DesktopMeetingShellChrome.shellSurfaceColor)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm, style: .continuous)
                        .stroke(shellStrokeColor, lineWidth: 1)
                )
            }
            .menuStyle(.borderlessButton)
            .accessibilityLabel(SystemAudioStatusLabels.recordingMicrophoneMenuAccessibilityLabel)
            .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.recordingMicrophoneMenu)

            if recordingStripSession != nil {
                Text(GrafL10n.tr("shell.popover.micAppliesNext"))
                    .font(.caption2)
                    .foregroundStyle(DesktopDesignTokens.muted)
            } else if let status = CaptureControlView.recordingMicrophoneStatus(for: recordingMicrophoneSelection) {
                Text(status)
                    .font(.caption2)
                    .foregroundStyle(DesktopDesignTokens.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.recordingMicrophoneStatus)
            }

            if let recoveryCopy = CaptureControlView.recordingMicrophoneRecoveryCopy(for: recordingMicrophoneSelection),
               CaptureControlView.shouldShowMicrophoneRecoveryNote(blockedReason: blockedReason, recoveryCopy: recoveryCopy) {
                Label(recoveryCopy, systemImage: "mic.badge.xmark")
                    .font(.caption2)
                    .foregroundStyle(DesktopDesignTokens.amber)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.recordingMicrophoneRecovery)
            }
        }
    }

    private var popoverAutoRecordRow: some View {
        HStack(alignment: .center, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(GrafL10n.tr("shell.popover.autoRecordTitle"))
                    .font(.caption.weight(.semibold))
                Text(CaptureControlView.meetingDetectionSummary(for: meetingDetectionStatus) ?? GrafL10n.tr("shell.popover.autoRecordRulesFallback"))
                    .font(.caption2)
                    .foregroundStyle(DesktopDesignTokens.muted)
                    .lineLimit(2)
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.meetingDetectionStatus)
            }
            Spacer(minLength: 8)
            Button(GrafL10n.tr("shell.popover.configureButton")) {
                showsRecordingPopover = false
                onOpenMeetingDetectionSettings()
            }
            .buttonStyle(DesktopWebButtonStyle(.secondary))
            .controlSize(.small)
            .accessibilityLabel(SystemAudioStatusLabels.meetingDetectionSettingsTitle)
            .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.meetingDetectionSettingsButton)
        }
    }

    private var popoverLocalCacheRow: some View {
        HStack(alignment: .center, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(LocalCacheCleanupCopy.cacheTitle)
                    .font(.caption.weight(.semibold))
                Text(localCacheCompactSummary)
                    .font(.caption2)
                    .foregroundStyle(storageWarning == nil ? DesktopDesignTokens.muted : DesktopDesignTokens.amber)
                    .lineLimit(2)
            }
            Spacer(minLength: 8)
            Button(GrafL10n.tr("common.open")) {
                showsRecordingPopover = false
                openLocalCachePanel()
            }
            .buttonStyle(DesktopWebButtonStyle(.secondary))
            .controlSize(.small)
            .accessibilityLabel(LocalCacheCleanupCopy.cacheTitle)
            .accessibilityIdentifier("local-cache-open")
        }
    }

    private var popoverAttentionCustodySection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(.caption)
                    .foregroundStyle(DesktopDesignTokens.amber)
                Text(GrafL10n.format("shell.popover.attentionCount", ["count": "\(attentionCustodyItemCount)"]))
                    .font(.caption.weight(.semibold))
            }
            ForEach(attentionCustodySummaries, id: \.stableIdentity) { summary in
                custodyDetailRow(summary)
                    .accessibilityIdentifier("desktop-meeting-shell-attention-item-\(summary.stableIdentity)")
            }
        }
    }

    // MARK: - Contextual 1-Line Problem Banner

    private var activeProblemBanner: DesktopMeetingShellProblemBanner? {
        DesktopMeetingShellProblemBanner.resolve(
            session: session,
            blockedReason: blockedReason,
            readinessStatus: readinessStatus,
            storageWarning: storageWarning
        )
    }

    @ViewBuilder
    private func problemBannerView(_ banner: DesktopMeetingShellProblemBanner) -> some View {
        switch banner {
        case .degradedSource(let message):
            contextualBannerChrome(
                icon: "exclamationmark.triangle.fill",
                tint: DesktopDesignTokens.amber,
                text: message,
                actionTitle: recordingStripSession != nil ? DesktopMeetingShellChrome.titlebarStopLabel : nil,
                actionDisabled: recordingStripSession.map {
                    !CaptureStatusItem.shouldEnableStopButton(
                        for: $0,
                        stopDisabled: recordingTransitionInProgress
                    )
                } ?? false,
                action: onStopRecording,
                identifier: "systemAudio.degraded.banner"
            )
        case .blocker(let title, let message, let isPermission):
            let trimmedTitle = title.trimmingCharacters(in: .whitespacesAndNewlines)
            let combinedText: String = {
                if trimmedTitle.isEmpty || message.lowercased().hasPrefix(trimmedTitle.lowercased()) {
                    return message
                }
                return "\(trimmedTitle): \(message)"
            }()
            contextualBannerChrome(
                icon: isPermission ? "exclamationmark.circle.fill" : (trimmedTitle.isEmpty ? "info.circle.fill" : "exclamationmark.circle.fill"),
                tint: isPermission ? DesktopDesignTokens.amber : (trimmedTitle.isEmpty ? DesktopDesignTokens.accent : DesktopDesignTokens.red),
                text: combinedText,
                actionTitle: isPermission ? GrafL10n.tr("shell.titlebar.setupAccess") : nil,
                action: onPermissionRecovery,
                onDismiss: isPermission ? nil : onDismissBlocker,
                identifier: SystemAudioAccessibilityIdentifier.blockerBanner
            )
        case .permissionsMissing(let message):
            contextualBannerChrome(
                icon: "lock.trianglebadge.exclamationmark",
                tint: DesktopDesignTokens.amber,
                text: message,
                actionTitle: GrafL10n.tr("shell.titlebar.setupAccess"),
                action: onPermissionRecovery,
                identifier: "systemAudio.permissions.banner"
            )
        case .storageWarning(let message):
            contextualBannerChrome(
                icon: "internaldrive",
                tint: DesktopDesignTokens.amber,
                text: GrafL10n.format("shell.banner.lowSpaceMac", ["warning": message]),
                actionTitle: LocalCacheCleanupCopy.cacheTitle,
                action: { openLocalCachePanel() },
                identifier: SystemAudioAccessibilityIdentifier.storageWarning
            )
        }
    }

    private func contextualBannerChrome(
        icon: String,
        tint: Color,
        text: String,
        actionTitle: String?,
        actionDisabled: Bool = false,
        action: @escaping () -> Void,
        onDismiss: (() -> Void)? = nil,
        identifier: String
    ) -> some View {
        HStack(spacing: 10) {
            Image(systemName: icon)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(tint)
            Text(text)
                .font(.system(size: DesktopDesignTokens.FontSize.helper, weight: .medium))
                .foregroundStyle(DesktopDesignTokens.text)
                .lineLimit(1)
                .truncationMode(.tail)
                .help(text)
            Spacer(minLength: 8)
            if let actionTitle {
                Button(actionTitle, action: action)
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                    .controlSize(.small)
                    .disabled(actionDisabled)
            }
            if let onDismiss {
                Button(action: onDismiss) {
                    Image(systemName: "xmark")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        .frame(width: 24, height: 24)
                }
                .buttonStyle(TitlebarCapsuleButtonStyle(
                    cornerRadius: 6,
                    baseFill: .clear,
                    hoverFill: DesktopDesignTokens.text.opacity(0.08),
                    pressedFill: DesktopDesignTokens.text.opacity(0.14)
                ))
                .help(GrafL10n.tr("common.close"))
                .accessibilityLabel(GrafL10n.tr("common.close"))
            }
        }
        .padding(.horizontal, 14)
        .frame(height: DesktopMeetingShellChrome.problemBannerHeight)
        .frame(maxWidth: .infinity)
        .background(tint.opacity(0.11))
        .overlay(alignment: .bottom) {
            Rectangle()
                .fill(tint.opacity(0.32))
                .frame(height: 1)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(text)
        .accessibilityIdentifier(identifier)
    }

    // MARK: - Main Meetings Workspace

    private var meetingsSurface: some View {
        VStack(alignment: .leading, spacing: 0) {
            if cabinetConfigured {
                meetingsWorkspace
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            } else {
                ScrollView(.vertical, showsIndicators: true) {
                    localMeetingsWorkspace
                        .padding(18)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var localMeetingsWorkspace: some View {
        VStack(alignment: .leading, spacing: DesktopMeetingShellChrome.spacingLarge) {
            if showsAppUpdateBadge {
                localAppUpdateBadge
            }
            localCabinetStatus

            if onRefreshLocalCacheStatus != nil {
                LocalCacheStatusCardView(
                    status: localCacheStatusPresentation,
                    onSetAutoEvictionEnabled: { enabled in
                        onSetAutoEvictionEnabled?(enabled)
                        Task { await refreshLocalCacheStatus() }
                    },
                    onRefresh: {
                        Task { await refreshLocalCacheStatus() }
                    }
                )
            }

            if let cleanupResultMessage {
                LocalCacheCleanupResultBanner(message: cleanupResultMessage) {
                    self.cleanupResultMessage = nil
                }
            }

            VStack(alignment: .leading, spacing: DesktopMeetingShellChrome.spacingMedium) {
                Text(GrafL10n.tr("shell.localRecordings.title"))
                    .font(.subheadline)
                    .fontWeight(.semibold)

                if localQueueRows.isEmpty {
                    localEmptyState
                } else {
                    VStack(spacing: 0) {
                        ForEach(localQueueRows) { item in
                            localRecordingRow(item)
                            if item.id != localQueueRows.last?.id {
                                Divider()
                                    .padding(.leading, 42)
                            }
                        }
                    }
                    .background(
                        RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                            .fill(DesktopMeetingShellChrome.shellSurfaceColor)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                            .stroke(shellStrokeColor, lineWidth: 1)
                    )
                }
            }
        }
    }

    private var localAppUpdateBadge: some View {
        Button(action: onCheckForUpdates) {
            HStack(spacing: DesktopMeetingShellChrome.spacingSmall) {
                Image(systemName: "arrow.down.circle.fill")
                    .font(.system(size: DesktopDesignTokens.FontSize.subtitle, weight: .semibold))
                Text(DesktopMeetingShellChrome.appUpdateLabel)
                    .font(.subheadline)
                    .fontWeight(.semibold)
                Spacer()
            }
            .padding(.horizontal, DesktopMeetingShellChrome.spacingMedium)
            .frame(
                maxWidth: .infinity,
                minHeight: DesktopMeetingShellChrome.appUpdateHitSize,
                alignment: .leading
            )
            .background(
                RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                    .fill(DesktopDesignTokens.accentSurface)
            )
            .overlay(
                RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                    .stroke(DesktopDesignTokens.accentBorder, lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
        .foregroundStyle(DesktopDesignTokens.accent)
        .contentShape(Rectangle())
        .help(DesktopMeetingShellChrome.appUpdateAccessibilityLabel)
        .accessibilityLabel(DesktopMeetingShellChrome.appUpdateAccessibilityLabel)
        .accessibilityIdentifier("desktop-meeting-shell-app-update")
    }

    private var localCabinetStatus: some View {
        HStack(spacing: DesktopMeetingShellChrome.spacingMedium) {
            Image(systemName: cabinetStatusPresentation.systemImage)
                .font(.system(size: DesktopDesignTokens.FontSize.subtitle, weight: .semibold))
                .foregroundStyle(cabinetStatusColor)
                .frame(width: 24)
            VStack(alignment: .leading, spacing: 3) {
                Text(cabinetStatusPresentation.tileTitle)
                    .font(.subheadline)
                    .fontWeight(.semibold)
                    .lineLimit(1)
                Text(cabinetStatusPresentation.tileDetail)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer()
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                .fill(DesktopMeetingShellChrome.shellSurfaceColor)
        )
        .overlay(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                .stroke(shellStrokeColor, lineWidth: 1)
        )
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(cabinetStatusPresentation.tileTitle). \(cabinetStatusPresentation.tileDetail)")
    }

    private var localEmptyState: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(GrafL10n.tr("shell.localRecordings.emptyTitle"), systemImage: "waveform")
                .font(.subheadline)
                .fontWeight(.semibold)
            Text(GrafL10n.tr("shell.localRecordings.emptyDetail"))
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(16)
        .frame(maxWidth: .infinity, minHeight: 180, alignment: .topLeading)
        .background(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                .fill(DesktopMeetingShellChrome.shellSurfaceColor)
        )
        .overlay(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                .stroke(shellStrokeColor, lineWidth: 1)
        )
    }

    private func localRecordingRow(_ item: DesktopUploadQueueItem) -> some View {
        HStack(spacing: 12) {
            Image(systemName: localRecordingIcon(for: item))
                .frame(width: 18)
                .foregroundStyle(localRecordingColor(for: item))
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Text(localRecordingTitle(for: item))
                        .font(.subheadline)
                        .fontWeight(.semibold)
                        .lineLimit(1)
                    Text(localRecordingDuration(for: item))
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
                Text(localRecordingDetail(for: item))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                if let progress = DesktopMeetingShellLocalQueuePolicy.measuredProgress(for: item),
                   let percent = DesktopMeetingShellLocalQueuePolicy.progressPercent(for: item) {
                    HStack(spacing: 8) {
                        ProgressView(value: progress)
                            .progressViewStyle(.linear)
                            .tint(localRecordingColor(for: item))
                        Text("\(percent)%")
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                    .accessibilityHidden(true)
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 3) {
                Text(UserTime.format(item.displayStartedAt, dateOnly: true, timeZone: userTimeContext.timeZone))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                Text(UserTime.format(item.displayStartedAt, timeOnly: true, timeZone: userTimeContext.timeZone))
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
            }
            if let cleanupBytes = localCleanupBytes(for: item) {
                Button(LocalCacheCleanupCopy.actionTitle) {
                    cleanupPrompt = LocalCacheCleanupPrompt(itemID: item.id, bytes: cleanupBytes)
                }
                .buttonStyle(DesktopWebButtonStyle(.secondary))
                .frame(minHeight: 40)
                .disabled(cleanupInProgress)
                .help(LocalCacheCleanupCopy.accessibilityAction)
                .accessibilityLabel(LocalCacheCleanupCopy.accessibilityAction)
                .accessibilityIdentifier("local-cache-cleanup-\(item.id)")
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
        .contentShape(Rectangle())
        .accessibilityElement(children: localCleanupBytes(for: item) == nil ? .combine : .contain)
        .accessibilityLabel(localRecordingAccessibilityLabel(for: item))
    }

    // MARK: - Custody & Local Cache Helpers

    private var localQueueRows: [DesktopUploadQueueItem] {
        DesktopMeetingShellLocalQueuePolicy.allRowsForLocalMode(uploadQueueItems)
    }

    private var custodyDetailSummaries: [DesktopUploadCustodySummary] {
        DesktopUploadCustodySummary.summaries(for: uploadQueueItems, focusedSessionID: controlModel.selectedRecordingSessionID)
    }

    private var attentionCustodySummaries: [DesktopUploadCustodySummary] {
        custodyDetailSummaries.filter { $0.primaryProjection.requiresUserAttention }
    }

    private var attentionCustodyItemCount: Int {
        DesktopUploadCustodySummary.attentionItemCount(for: uploadQueueItems)
    }

    private var hasPopoverAttention: Bool {
        attentionCustodyItemCount > 0
            || (storageWarning?.isEmpty == false)
            || (localRecordingStatus?.requiresAttention == true)
            || (CaptureControlView.recordingMicrophoneRecoveryCopy(for: recordingMicrophoneSelection) != nil)
    }

    private var recordingMicrophoneMenuTitle: String {
        if let selectedRecordingMicrophoneDeviceId,
           let input = recordingMicrophoneInputs.first(where: { $0.id == selectedRecordingMicrophoneDeviceId }) {
            return input.displayName
        }
        return GrafL10n.tr("captureControl.macOSDefault")
    }

    private var localCacheCompactSummary: String {
        if let storageWarning, !storageWarning.isEmpty {
            return storageWarning
        }
        if let status = localCacheStatusPresentation {
            return LocalCacheCleanupCopy.statusLine(
                used: LocalCacheByteFormat.string(from: status.usedBytes),
                budget: LocalCacheByteFormat.string(from: status.budgetBytes)
            )
        }
        return GrafL10n.tr("shell.popover.localCacheFallback")
    }

    private func openLocalCachePanel() {
        guard !cleanupInProgress, cleanupPrompt == nil else { return }
        Task { await refreshCleanupAvailability() }
        showsLocalCachePanel = true
    }

    private func localCleanupBytes(for item: DesktopUploadQueueItem) -> Int64? {
        guard onFreeLocalSpace != nil,
              cleanupOfferableItemIDs?.contains(item.id) ?? true,
              let bytes = LocalCacheCleanupCandidatePolicy.cleanupBytes(for: item) else {
            return nil
        }
        return bytes
    }

    private var locallyOfferableItems: [DesktopUploadQueueItem] {
        uploadQueueItems.filter { localCleanupBytes(for: $0) != nil }
    }

    private var localCachePanelCandidates: [LocalCacheCleanupCandidate] {
        LocalCacheCleanupCandidatePolicy.panelCandidates(for: locallyOfferableItems)
    }

    @MainActor
    private func refreshCleanupAvailability() async {
        guard let onProbeLocalCacheCleanupAvailability else { return }
        let candidates = uploadQueueItems.filter {
            LocalCacheCleanupCandidatePolicy.cleanupBytes(for: $0) != nil
        }
        cleanupOfferableItemIDs = await onProbeLocalCacheCleanupAvailability(candidates)
    }

    @MainActor
    private func refreshLocalCacheStatus() async {
        guard let onRefreshLocalCacheStatus else { return }
        localCacheStatusPresentation = await onRefreshLocalCacheStatus()
    }

    @MainActor
    @discardableResult
    private func runLocalCacheCleanup(
        _ prompt: LocalCacheCleanupPrompt,
        publishBanner: Bool = true
    ) async -> String? {
        guard let onFreeLocalSpace, !cleanupInProgress else { return nil }
        cleanupInProgress = true
        let outcome = await onFreeLocalSpace(prompt.itemID)
        cleanupInProgress = false
        cleanupPrompt = nil
        let message = LocalCacheCleanupCopy.outcomeMessage(outcome)
        if publishBanner {
            cleanupResultMessage = message
            await refreshLocalCacheStatus()
        }
        await refreshCleanupAvailability()
        return message
    }

    private func custodyDetailRow(_ summary: DesktopUploadCustodySummary) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(localRecordingTitle(for: summary.primaryItem))
                .font(.caption.weight(.medium))
                .fixedSize(horizontal: false, vertical: true)
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: custodyDetailIcon(for: summary.primaryProjection))
                    .font(.caption)
                    .foregroundStyle(custodyDetailColor(for: summary.primaryProjection))
                    .frame(width: 14)
                VStack(alignment: .leading, spacing: 2) {
                    Text(summary.title)
                        .font(.caption)
                        .fontWeight(.semibold)
                        .lineLimit(1)
                        .minimumScaleFactor(0.82)
                    Text(summary.detail(timeZone: userTimeContext.timeZone))
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 8)
                Text(summary.pendingCount > 1 ? "\(summary.pendingCount)" : summary.ownerLabel)
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .minimumScaleFactor(0.78)
            }
        }
        .padding(8)
        .background(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm, style: .continuous)
                .fill(DesktopMeetingShellChrome.shellSurfaceColor)
        )
        .id("custody:" + summary.primaryItem.sessionId)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(
            GrafL10n.format("shell.custody.rowA11y", [
                "recording": localRecordingTitle(for: summary.primaryItem),
                "title": summary.title,
                "detail": summary.detail(timeZone: userTimeContext.timeZone),
                "owner": summary.ownerLabel
            ])
        )
        .accessibilityFocused($focusedRecordingSessionID, equals: "custody:" + summary.primaryItem.sessionId)
    }

    private func custodyDetailIcon(for projection: DesktopUploadCustodyProjection) -> String {
        switch projection.custodyState {
        case .delivered, .finalized, .processing:
            return "checkmark.icloud"
        case .partialUploaded, .uploadSessionCreated:
            return "icloud.and.arrow.up"
        case .serverUnknownLocalSaved, .serverRegistered:
            return "internaldrive"
        case .retainedAwaitingCondition, .cannotSend:
            return "exclamationmark.triangle"
        case .terminalUndelivered:
            return "xmark.icloud"
        }
    }

    private func custodyDetailColor(for projection: DesktopUploadCustodyProjection) -> Color {
        switch projection.custodyState {
        case .delivered, .finalized:
            return DesktopDesignTokens.green
        case .processing:
            return projection.copyKey == "custody.unknown_blocked"
                ? DesktopDesignTokens.amber
                : DesktopDesignTokens.green
        case .partialUploaded, .uploadSessionCreated, .serverRegistered:
            return DesktopMeetingShellChrome.shellAccentColor
        case .serverUnknownLocalSaved:
            return DesktopDesignTokens.muted
        case .retainedAwaitingCondition:
            return DesktopDesignTokens.amber
        case .cannotSend, .terminalUndelivered:
            return DesktopDesignTokens.red
        }
    }

    private func localRecordingTitle(for item: DesktopUploadQueueItem) -> String {
        if let title = item.recordingMetadata?.displayTitle(timeZone: userTimeContext.timeZone), !title.isEmpty {
            return title
        }
        if item.meetingId != nil {
            return GrafL10n.tr("common.meeting")
        }
        return GrafL10n.format(
            "shell.localRecordings.rowTitleTime",
            ["time": UserTime.format(item.displayStartedAt, timeOnly: true, timeZone: userTimeContext.timeZone)]
        )
    }

    private func localRecordingDetail(for item: DesktopUploadQueueItem) -> String {
        if let progressDetail = DesktopMeetingShellLocalQueuePolicy.progressDetail(for: item) {
            return progressDetail
        }
        if item.state == .uploaded {
            return item.serverTruth.meetingId == nil
                ? GrafL10n.tr("shell.localRecordings.savedUnconfirmed")
                : GrafL10n.tr("shell.localRecordings.readyToView")
        }
        if item.state == .queued && item.serverTruth.meetingId == nil {
            return GrafL10n.tr("shell.localRecordings.savedWillSend")
        }
        if item.state == .retrying && item.serverTruth.meetingId == nil {
            return GrafL10n.tr("shell.localRecordings.savedWillRetry")
        }
        if item.state == .blocked {
            let projection = DesktopUploadCustodyProjection(item: item)
            return DesktopUploadCustodyCopy.detail(
                copyKey: projection.copyKey,
                count: 1,
                deadline: projection.retentionDeadline,
                timeZone: userTimeContext.timeZone
            )
        }
        return item.state.displayName
    }

    private func localRecordingAccessibilityLabel(for item: DesktopUploadQueueItem) -> String {
        let reviewState = item.serverTruth.mediaRevisionId == nil ? "" : GrafL10n.tr("shell.localRecordings.receivedByServerSuffix")
        let progressState = DesktopMeetingShellLocalQueuePolicy.progressAccessibilityLabel(for: item)
            .map { " \($0)" } ?? ""
        return "\(localRecordingTitle(for: item)), \(UserTime.format(item.displayStartedAt, showZone: true, timeZone: userTimeContext.timeZone)), \(localRecordingDetail(for: item)), \(localRecordingDuration(for: item))\(progressState)\(reviewState)"
    }

    private func localRecordingDuration(for item: DesktopUploadQueueItem) -> String {
        UserTime.formatDuration(item.artifactProfile.durationSeconds)
    }

    private func localRecordingIcon(for item: DesktopUploadQueueItem) -> String {
        switch item.state {
        case .uploaded:
            return "checkmark.circle"
        case .saving, .uploading, .queued, .retrying:
            return "speaker.wave.2"
        case .blocked, .degraded, .failed:
            return "exclamationmark.circle"
        case .terminalDeleted:
            return "xmark.circle"
        }
    }

    private func localRecordingColor(for item: DesktopUploadQueueItem) -> Color {
        switch item.state {
        case .uploaded:
            return DesktopDesignTokens.green
        case .saving, .uploading, .queued:
            return DesktopMeetingShellChrome.shellAccentColor
        case .retrying, .degraded:
            return DesktopDesignTokens.amber
        case .blocked:
            return DesktopDesignTokens.muted
        case .failed, .terminalDeleted:
            return DesktopDesignTokens.red
        }
    }

    private var recordingStripSession: CaptureSession? {
        guard let session, CaptureStatusItem.showsStopButton(for: session) else {
            return nil
        }
        return session
    }

    private func recordingElapsedText(for session: CaptureSession, at date: Date) -> String {
        guard let startedAt = session.startedAt else {
            return RecordingElapsedFormat.text(seconds: 0)
        }
        let end = session.stoppedAt ?? date
        return RecordingElapsedFormat.text(seconds: Int(max(0, end.timeIntervalSince(startedAt))))
    }

    private var shellStrokeColor: Color {
        colorSchemeContrast == .increased
            ? DesktopMeetingShellChrome.shellHighContrastStrokeColor
            : DesktopMeetingShellChrome.shellStrokeColor
    }

    private var cabinetStatusPresentation: DesktopMeetingShellCabinetStatusPresentation {
        DesktopMeetingShellCabinetStatusPresentation.resolved(
            cabinetConfigured: cabinetConfigured,
            cabinetState: cabinetState
        )
    }

    private var cabinetStatusColor: Color {
        switch cabinetStatusPresentation.tone {
        case .success:
            return DesktopDesignTokens.green
        case .warning:
            return DesktopDesignTokens.amber
        case .error:
            return DesktopDesignTokens.red
        case .neutral:
            return DesktopDesignTokens.muted
        }
    }
}

// MARK: - Titlebar Navigation & Drag Support

@MainActor
private struct TitlebarNavigationCluster: View {
    private static let buttonWidth: CGFloat = 28
    private static let buttonHeight: CGFloat = 26
    private static let symbolSize: CGFloat = 12.5

    @ObservedObject var controller: EmbeddedCabinetNavigationController
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared

    var body: some View {
        let _ = localeObserver.locale
        HStack(spacing: 0) {
            HStack(spacing: 2) {
                navButton(
                    title: GrafL10n.tr("cabinet.nav.back"),
                    hint: GrafL10n.tr("cabinet.nav.backHint"),
                    symbol: "chevron.left",
                    enabled: controller.canGoBack && !controller.isLoading,
                    shortcut: .back,
                    identifier: DesktopCabinetAccessibilityIdentifier.navigationBack,
                    action: controller.goBack
                )
                navButton(
                    title: GrafL10n.tr("cabinet.nav.forward"),
                    hint: GrafL10n.tr("cabinet.nav.forwardHint"),
                    symbol: "chevron.right",
                    enabled: controller.canGoForward && !controller.isLoading,
                    shortcut: .forward,
                    identifier: DesktopCabinetAccessibilityIdentifier.navigationForward,
                    action: controller.goForward
                )
            }

            Rectangle()
                .fill(DesktopDesignTokens.lineSoft)
                .frame(width: 1, height: 14)
                .padding(.horizontal, 6)
                .accessibilityHidden(true)

            HStack(spacing: 2) {
                navButton(
                    title: GrafL10n.tr("cabinet.nav.reload"),
                    hint: GrafL10n.tr("cabinet.nav.reloadHint"),
                    symbol: "arrow.clockwise",
                    enabled: controller.canReload && !controller.isLoading,
                    showsSpinner: controller.isLoading,
                    shortcut: .reload,
                    identifier: DesktopCabinetAccessibilityIdentifier.navigationReload,
                    action: controller.reload
                )
                navButton(
                    title: GrafL10n.tr("cabinet.nav.home"),
                    hint: GrafL10n.tr("cabinet.nav.homeHint"),
                    symbol: "house",
                    enabled: controller.canGoHome && !controller.isLoading,
                    shortcut: .home,
                    identifier: DesktopCabinetAccessibilityIdentifier.navigationHome,
                    action: controller.goHome
                )
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("desktop-cabinet-navigation-controls")
    }

    private func navButton(
        title: String,
        hint: String,
        symbol: String,
        enabled: Bool,
        showsSpinner: Bool = false,
        shortcut: DesktopCabinetNavigationShortcut,
        identifier: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Group {
                if showsSpinner {
                    ProgressView()
                        .controlSize(.mini)
                } else {
                    Image(systemName: symbol)
                        .font(.system(size: Self.symbolSize, weight: .medium))
                }
            }
            .frame(width: Self.buttonWidth, height: Self.buttonHeight)
            .contentShape(RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.xs, style: .continuous))
        }
        .buttonStyle(TitlebarNavigationButtonStyle(enabled: enabled))
        .disabled(!enabled)
        .keyboardShortcut(shortcut.key, modifiers: shortcut.modifiers)
        .help(controller.isLoading ? GrafL10n.tr("common.loadingEllipsis") : "\(title) (\(shortcut.hint))")
        .accessibilityLabel(title)
        .accessibilityHint(controller.isLoading ? GrafL10n.tr("cabinet.nav.loadingHint") : hint)
        .accessibilityValue(
            controller.isLoading
                ? GrafL10n.tr("common.loading")
                : enabled ? GrafL10n.tr("common.available") : GrafL10n.tr("common.unavailable")
        )
        .accessibilityIdentifier(identifier)
    }
}

private struct TitlebarNavigationButtonStyle: ButtonStyle {
    let enabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        TitlebarNavigationButtonContent(
            label: configuration.label,
            enabled: enabled,
            isPressed: configuration.isPressed
        )
    }
}

private struct TitlebarNavigationButtonContent: View {
    let label: ButtonStyleConfiguration.Label
    let enabled: Bool
    let isPressed: Bool
    @State private var isHovered = false

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.xs, style: .continuous)
        let fillOpacity: Double = !enabled ? 0 : (isPressed ? 0.14 : (isHovered ? 0.08 : 0))
        let foreground: Color = !enabled
            ? DesktopDesignTokens.muted.opacity(0.32)
            : (isHovered || isPressed ? DesktopDesignTokens.text : DesktopDesignTokens.muted)

        label
            .foregroundStyle(foreground)
            .background(shape.fill(DesktopDesignTokens.text.opacity(fillOpacity)))
            .onHover { hovering in
                isHovered = hovering
            }
    }
}

private struct WindowTitlebarDragArea: NSViewRepresentable {
    @Binding var isFullScreen: Bool

    func makeNSView(context: Context) -> TitlebarDragNSView {
        let view = TitlebarDragNSView()
        view.onFullScreenChange = { fullScreen in
            DispatchQueue.main.async {
                if isFullScreen != fullScreen {
                    isFullScreen = fullScreen
                }
            }
        }
        return view
    }

    func updateNSView(_ nsView: TitlebarDragNSView, context _: Context) {
        nsView.onFullScreenChange = { fullScreen in
            DispatchQueue.main.async {
                if isFullScreen != fullScreen {
                    isFullScreen = fullScreen
                }
            }
        }
    }
}

private final class TitlebarDragNSView: NSView {
    var onFullScreenChange: ((Bool) -> Void)?

    override var mouseDownCanMoveWindow: Bool { true }

    override func mouseDown(with event: NSEvent) {
        guard let window else {
            super.mouseDown(with: event)
            return
        }
        if event.clickCount == 2 {
            let action = UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") ?? "Maximize"
            switch action {
            case "Minimize":
                window.performMiniaturize(nil)
            case "None":
                break
            default:
                window.performZoom(nil)
            }
            return
        }
        window.performDrag(with: event)
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        NotificationCenter.default.removeObserver(self)
        guard let window else { return }
        onFullScreenChange?(window.styleMask.contains(.fullScreen))
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleDidEnterFullScreen),
            name: NSWindow.didEnterFullScreenNotification,
            object: window
        )
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleDidExitFullScreen),
            name: NSWindow.didExitFullScreenNotification,
            object: window
        )
    }

    @objc private func handleDidEnterFullScreen() {
        onFullScreenChange?(true)
    }

    @objc private func handleDidExitFullScreen() {
        onFullScreenChange?(false)
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
    }
}

public enum DesktopMeetingShellCabinetStatusTone: Equatable, Sendable {
    case success
    case neutral
    case warning
    case error
}

public struct DesktopMeetingShellCabinetStatusPresentation: Equatable, Sendable {
    public let tileTitle: String
    public let tileDetail: String
    public let systemImage: String
    public let tone: DesktopMeetingShellCabinetStatusTone

    public static func resolved(
        cabinetConfigured: Bool,
        cabinetState: DesktopCabinetState
    ) -> DesktopMeetingShellCabinetStatusPresentation {
        guard cabinetConfigured else {
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.localMode"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.staysOnMac"),
                systemImage: "wifi.slash",
                tone: .warning
            )
        }

        switch cabinetState {
        case .ready:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.serverAvailable"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.signedIn"),
                systemImage: "checkmark.circle",
                tone: .success
            )
        case .loading:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.checkingServer"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.connecting"),
                systemImage: "clock",
                tone: .neutral
            )
        case .offline, .timeout, .serverUnavailable:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.serverUnavailable"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.staysOnMac"),
                systemImage: "wifi.slash",
                tone: .error
            )
        case .expiredSession:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.signInNeeded"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.reopenCabinet"),
                systemImage: "person.crop.circle.badge.exclamationmark",
                tone: .warning
            )
        case .workspaceReselectionRequired:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("cabinet.title.workspaceReselect"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.reselectDetail"),
                systemImage: "person.crop.circle.badge.xmark",
                tone: .warning
            )
        case .accessDenied:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.noAccess"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.contactOwner"),
                systemImage: "lock.trianglebadge.exclamationmark",
                tone: .warning
            )
        case .notFound:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.meetingNotFound"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.openList"),
                systemImage: "questionmark.folder",
                tone: .warning
            )
        case .malformedResponse:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.loadFailed"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.tryLater"),
                systemImage: "exclamationmark.triangle",
                tone: .warning
            )
        case .blockedRoute:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.blockedTitle"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.openInBrowser"),
                systemImage: "hand.raised",
                tone: .warning
            )
        case .notConfigured:
            return DesktopMeetingShellCabinetStatusPresentation(
                tileTitle: GrafL10n.tr("shell.cabinetStatus.localMode"),
                tileDetail: GrafL10n.tr("shell.cabinetStatus.staysOnMac"),
                systemImage: "wifi.slash",
                tone: .warning
            )
        }
    }
}
