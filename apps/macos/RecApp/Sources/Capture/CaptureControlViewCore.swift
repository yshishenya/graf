import Combine
import SwiftUI
import TwoBrainRecShared

@MainActor
public final class RecordingMetersModel: ObservableObject {
    @Published public var levels: LiveRecordingLevels = .inactive

    public init() {}
}

public struct CaptureControlView: View {
    private let session: CaptureSession?
    private let blockedReason: RecordingBlockerPresentation?
    private let localRecordingStatus: LocalRecordingPresentation?
    private let muteTruthWarning: String?
    private let storageWarning: String?
    private let recordingMicrophoneSelection: RecordingMicrophoneSelection?
    private let recordingMicrophoneInputs: [PhysicalAudioDevice]
    private let selectedRecordingMicrophoneDeviceId: String?
    private let calendarPrompt: DesktopCalendarPrompt?
    private let meetingDetectionStatus: MeetingDetectionStatus?
    private let readinessStatus: DesktopPermissionOnboardingStatus
    private let recordingLevels: LiveRecordingLevels
    private let metersModel: RecordingMetersModel?
    private let recordDisabled: Bool
    private let stopDisabled: Bool
    private let pauseDisabled: Bool
    private let onRecord: () -> Void
    private let onStop: () -> Void
    private let onPause: () -> Void
    private let onResume: () -> Void
    private let onSelectRecordingMicrophone: (String?) -> Void
    private let onCalendarPromptPrimary: (DesktopCalendarPrompt) -> Void
    private let onCalendarPromptDismiss: (DesktopCalendarPrompt) -> Void
    private let onMeetingDetectionSettings: () -> Void
    private let onPermissionRecovery: () -> Void
    @Environment(\.colorSchemeContrast) private var colorSchemeContrast
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared

    public init(
        session: CaptureSession?,
        blockedReason: RecordingBlockerPresentation? = nil,
        localRecordingStatus: LocalRecordingPresentation? = nil,
        muteTruthWarning: String? = nil,
        storageWarning: String? = nil,
        recordingMicrophoneSelection: RecordingMicrophoneSelection? = nil,
        recordingMicrophoneInputs: [PhysicalAudioDevice] = [],
        selectedRecordingMicrophoneDeviceId: String? = nil,
        calendarPrompt: DesktopCalendarPrompt? = nil,
        meetingDetectionStatus: MeetingDetectionStatus? = nil,
        readinessStatus: DesktopPermissionOnboardingStatus = .unknown,
        recordingLevels: LiveRecordingLevels = .inactive,
        metersModel: RecordingMetersModel? = nil,
        recordDisabled: Bool = false,
        stopDisabled: Bool = false,
        pauseDisabled: Bool = false,
        onRecord: @escaping () -> Void,
        onStop: @escaping () -> Void,
        onPause: @escaping () -> Void = {},
        onResume: @escaping () -> Void = {},
        onSelectRecordingMicrophone: @escaping (String?) -> Void = { _ in },
        onCalendarPromptPrimary: @escaping (DesktopCalendarPrompt) -> Void = { _ in },
        onCalendarPromptDismiss: @escaping (DesktopCalendarPrompt) -> Void = { _ in },
        onMeetingDetectionSettings: @escaping () -> Void = {},
        onPermissionRecovery: @escaping () -> Void = {}
    ) {
        self.session = session
        self.blockedReason = blockedReason
        self.localRecordingStatus = localRecordingStatus
        self.muteTruthWarning = muteTruthWarning
        self.storageWarning = storageWarning
        self.recordingMicrophoneSelection = recordingMicrophoneSelection
        self.recordingMicrophoneInputs = recordingMicrophoneInputs
        self.selectedRecordingMicrophoneDeviceId = selectedRecordingMicrophoneDeviceId
        self.calendarPrompt = calendarPrompt
        self.meetingDetectionStatus = meetingDetectionStatus
        self.readinessStatus = readinessStatus
        self.recordingLevels = recordingLevels
        self.metersModel = metersModel
        self.recordDisabled = recordDisabled
        self.stopDisabled = stopDisabled
        self.pauseDisabled = pauseDisabled
        self.onRecord = onRecord
        self.onStop = onStop
        self.onPause = onPause
        self.onResume = onResume
        self.onSelectRecordingMicrophone = onSelectRecordingMicrophone
        self.onCalendarPromptPrimary = onCalendarPromptPrimary
        self.onCalendarPromptDismiss = onCalendarPromptDismiss
        self.onMeetingDetectionSettings = onMeetingDetectionSettings
        self.onPermissionRecovery = onPermissionRecovery
    }

    public var body: some View {
        let _ = localeObserver.locale
        VStack(alignment: .leading, spacing: DesktopMeetingShellChrome.spacingMedium) {
            VStack(alignment: .leading, spacing: DesktopMeetingShellChrome.spacingMedium) {
                if let session, Self.shouldShowSessionStatus(for: session, blockedReason: blockedReason) {
                    CaptureStatusItem(
                        session: session,
                        stopDisabled: stopDisabled,
                        pauseDisabled: pauseDisabled,
                        onStop: onStop,
                        onPause: onPause,
                        onResume: onResume
                    )
                } else if session == nil && !readinessStatus.isReady && blockedReason == nil && localRecordingStatus == nil && calendarPrompt == nil {
                    Label(GrafL10n.tr("captureControl.needsAudioSetup"), systemImage: "slider.horizontal.3")
                        .font(.caption)
                        .foregroundStyle(DesktopDesignTokens.amber)
                        .lineLimit(1)
                        .minimumScaleFactor(0.85)
                } else if session == nil && Self.shouldShowIdleStatus(
                    blockedReason: blockedReason,
                    localRecordingStatus: localRecordingStatus,
                    calendarPrompt: calendarPrompt
                ) {
                    let status = Self.idleStatus(
                        blockedReason: blockedReason,
                        localRecordingStatus: localRecordingStatus
                    )
                    Label(status.title, systemImage: status.systemImage)
                        .font(.caption)
                        .foregroundStyle(Self.color(for: status.tone, secondary: secondaryTextColor))
                        .lineLimit(1)
                        .minimumScaleFactor(0.85)
                }

                if Self.shouldShowDirectRecordButton(for: session, calendarPrompt: calendarPrompt) {
                    Button(action: readinessStatus.isReady ? onRecord : onPermissionRecovery) {
                        Label(readinessStatus.isReady ? SystemAudioStatusLabels.recordButtonTitle : GrafL10n.tr("captureControl.prepareRecording"), systemImage: readinessStatus.isReady ? "record.circle" : "slider.horizontal.3")
                            .lineLimit(1)
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(DesktopWebButtonStyle(.primary))
                    .frame(maxWidth: .infinity, minHeight: DesktopMeetingShellChrome.controlHeight)
                    .disabled(!Self.shouldEnableRecordButton(for: session, recordDisabled: recordDisabled))
                    .keyboardShortcut("r", modifiers: [.command, .shift])
                    .accessibilityLabel(readinessStatus.isReady ? SystemAudioStatusLabels.recordButtonAccessibilityLabel : GrafL10n.tr("captureControl.prepareRecordingA11y"))
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.recordButton)
                    .help(readinessStatus.isReady ? SystemAudioStatusLabels.recordButtonAccessibilityLabel : GrafL10n.tr("captureControl.prepareRecordingHelp"))
                }

                if let readinessSummary = Self.visibleReadinessSummary(for: readinessStatus, session: session) {
                    HStack(spacing: 8) {
                        Label(
                            readinessSummary,
                            systemImage: readinessStatus.isReady ? "checkmark.circle" : "lock.trianglebadge.exclamationmark"
                        )
                        .font(.caption)
                        .foregroundStyle(readinessStatus.isReady ? secondaryTextColor : DesktopDesignTokens.amber)
                        .accessibilityLabel(readinessSummary)

                        if !readinessStatus.isReady && !Self.shouldShowDirectRecordButton(for: session, calendarPrompt: calendarPrompt) {
                            Spacer(minLength: 4)
                            Button(GrafL10n.tr("captureControl.configureAccess"), action: onPermissionRecovery)
                                .buttonStyle(DesktopWebButtonStyle(.secondary))
                                .accessibilityLabel(GrafL10n.tr("captureControl.configureAccessA11y"))
                        }
                    }
                }
            }

            if let blockedReason {
                StatusNoteView(
                    icon: blockedReason.systemImage,
                    title: blockedReason.title,
                    detail: blockedReason.message,
                    iconColor: Self.color(for: blockedReason.tone, secondary: secondaryTextColor)
                )
                    .accessibilityLabel("\(blockedReason.title). \(blockedReason.message)")
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.blockerBanner)
            } else if let storageWarning, !storageWarning.isEmpty {
                StatusNoteView(
                    icon: "internaldrive",
                    title: GrafL10n.tr("captureControl.lowSpaceTitle"),
                    detail: storageWarning,
                    iconColor: DesktopDesignTokens.amber
                )
                    .accessibilityLabel(GrafL10n.format("tray.lowSpaceA11y", ["warning": storageWarning]))
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.storageWarning)
            }

            if let session,
               let degradedRecovery = Self.degradedSourceRecovery(for: session) {
                StatusNoteView(
                    icon: "exclamationmark.triangle.fill",
                    title: GrafL10n.tr("captureControl.degradedSourceTitle"),
                    detail: degradedRecovery,
                    iconColor: DesktopDesignTokens.amber
                )
                .accessibilityLabel(degradedRecovery)
            }

            if let calendarPrompt {
                CalendarPromptView(
                    prompt: calendarPrompt,
                    onPrimary: onCalendarPromptPrimary,
                    onDismiss: onCalendarPromptDismiss
                )
            }

            if calendarPrompt == nil,
               readinessStatus.isReady,
               let meetingDetectionSummary = Self.meetingDetectionSummary(for: meetingDetectionStatus) {
                HStack(alignment: .center, spacing: 10) {
                    StatusNoteView(
                        icon: "dot.radiowaves.left.and.right",
                        title: meetingDetectionSummary,
                        detail: meetingDetectionStatus == .configured ? nil : GrafL10n.tr("captureControl.meetingDetectionDetail"),
                        iconColor: secondaryTextColor
                    )
                    .accessibilityLabel(meetingDetectionSummary)
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.meetingDetectionStatus)

                    Button(action: onMeetingDetectionSettings) {
                        Image(systemName: "gearshape")
                            .font(.system(size: 16))
                            .foregroundStyle(secondaryTextColor)
                            .frame(width: 40, height: 40)
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel(SystemAudioStatusLabels.meetingDetectionSettingsTitle)
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.meetingDetectionSettingsButton)
                    .help(SystemAudioStatusLabels.meetingDetectionSettingsTitle)
                }
            }

            if !recordingMicrophoneInputs.isEmpty || recordingMicrophoneSelection != nil {
                DisclosureGroup {
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Menu {
                            Button(GrafL10n.tr("captureControl.macOSDefault")) {
                                onSelectRecordingMicrophone(nil)
                            }
                            ForEach(recordingMicrophoneInputs, id: \.id) { input in
                                Button(input.displayName) {
                                    onSelectRecordingMicrophone(input.id)
                                }
                            }
                        } label: {
                            Label(recordingMicrophoneMenuTitle, systemImage: "mic")
                        }
                        .menuStyle(.borderlessButton)
                        .accessibilityLabel(SystemAudioStatusLabels.recordingMicrophoneMenuAccessibilityLabel)
                        .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.recordingMicrophoneMenu)

                        if let status = Self.recordingMicrophoneStatus(for: recordingMicrophoneSelection) {
                            Text(status)
                                .font(.caption2)
                                .foregroundStyle(secondaryTextColor)
                                .lineLimit(2)
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.recordingMicrophoneStatus)
                        }
                    }
                    .padding(.top, 8)
                } label: {
                    Label(GrafL10n.tr("capture.microphoneTitle"), systemImage: "mic")
                        .font(.caption.weight(.semibold))
                }
            }

            if let recoveryCopy = Self.recordingMicrophoneRecoveryCopy(for: recordingMicrophoneSelection),
               Self.shouldShowMicrophoneRecoveryNote(blockedReason: blockedReason, recoveryCopy: recoveryCopy) {
                Label(recoveryCopy, systemImage: "mic.badge.xmark")
                    .font(.caption)
                    .foregroundStyle(DesktopDesignTokens.amber)
                    .lineLimit(3)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.recordingMicrophoneRecovery)
            }

            if let localRecordingStatus,
               Self.shouldShowLocalRecordingStatus(localRecordingStatus, for: session) {
                StatusNoteView(
                    icon: localRecordingStatus.systemImage,
                    title: localRecordingStatus.title,
                    detail: localRecordingStatus.detail,
                    iconColor: Self.color(for: localRecordingStatus.tone, secondary: secondaryTextColor)
                )
                    .accessibilityLabel(Self.accessibilityLabel(for: localRecordingStatus))
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.localRecordingStatus)
            }

            if let muteTruthWarning, !muteTruthWarning.isEmpty {
                if session?.state == .paused {
                    StatusNoteView(
                        icon: "shield.lefthalf.filled.badge.checkmark",
                        title: GrafL10n.tr("captureControl.muteCheckFailedTitle"),
                        detail: muteTruthWarning,
                        iconColor: secondaryTextColor
                    )
                        .accessibilityLabel(muteTruthWarning)
                        .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.muteTruthWarning)
                } else {
                    Text(muteTruthWarning)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel(muteTruthWarning)
                        .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.muteTruthWarning)
                }
            }

            if let metersModel {
                LiveRecordingMetersObservedView(meters: metersModel)
            } else if Self.shouldShowMeters(for: recordingLevels) {
                Divider()

                LiveRecordingMetersView(
                    recordingLevels: recordingLevels
                )
            }
        }
        .padding(DesktopMeetingShellChrome.spacingLarge)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(SystemAudioStatusLabels.captureRegion)
        .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.captureControls)
    }

    public static func shouldShowRecordButton(for session: CaptureSession?) -> Bool {
        guard let session else { return true }
        return !CaptureStatusItem.showsStopButton(for: session)
    }

    public static func storageWarningText(for risk: LocalBufferRiskState?) -> String? {
        switch risk {
        case .warning:
            return GrafL10n.tr("captureControl.storageWarning.warning")
        case .critical:
            return GrafL10n.tr("captureControl.storageWarning.critical")
        case .mustDegradeOrStop:
            return GrafL10n.tr("captureControl.storageWarning.mustStop")
        case .healthy, .none:
            return nil
        }
    }

    public static func readinessSummary(for status: DesktopPermissionOnboardingStatus) -> String? {
        switch (status.microphone, status.systemAudio) {
        case (.granted, .granted):
            return GrafL10n.tr("captureControl.readiness.ready")
        case (.granted, _):
            return GrafL10n.tr("captureControl.readiness.needSystemAudio")
        case (_, .granted):
            return GrafL10n.tr("captureControl.readiness.needMic")
        default:
            return GrafL10n.tr("captureControl.readiness.needBoth")
        }
    }

    /// Строку о готовности показываем только когда есть что чинить.
    /// Постоянное «всё готово» только занимает место.
    public static func visibleReadinessSummary(
        for status: DesktopPermissionOnboardingStatus,
        session: CaptureSession?
    ) -> String? {
        guard !status.isReady else { return nil }
        if let session, CaptureStatusItem.showsStopButton(for: session) { return nil }
        return readinessSummary(for: status)
    }

    /// Совет про микрофон не повторяем отдельной строкой, если баннер ошибки уже содержит его текст.
    public static func shouldShowMicrophoneRecoveryNote(
        blockedReason: RecordingBlockerPresentation?,
        recoveryCopy: String?
    ) -> Bool {
        guard let recoveryCopy, !recoveryCopy.isEmpty else { return false }
        guard let blockedReason else { return true }
        return !blockedReason.message.contains(recoveryCopy)
    }

    public static func degradedSourceRecovery(for session: CaptureSession) -> String? {
        guard session.state == .degraded else {
            return nil
        }
        let sourceTitle = switch session.triggerEvidence["degradedSource"] {
        case "microphone":
            GrafL10n.tr("capture.microphoneTitle")
        case "system_audio":
            GrafL10n.tr("capture.sourceSystemAudio")
        case "echo_processing":
            GrafL10n.tr("captureControl.degradedSource.echo")
        default:
            GrafL10n.tr("captureControl.degradedSource.other")
        }
        let recovery = session.triggerEvidence["recoveryAction"] ?? GrafL10n.tr("captureControl.degradedSource.defaultRecovery")
        return GrafL10n.format("captureControl.degradedSource.message", ["source": sourceTitle, "recovery": recovery])
    }

    public static func shouldEnableRecordButton(
        for session: CaptureSession?,
        recordDisabled: Bool
    ) -> Bool {
        shouldShowRecordButton(for: session) && !recordDisabled
    }

    public static func shouldShowDirectRecordButton(
        for session: CaptureSession?,
        calendarPrompt: DesktopCalendarPrompt?
    ) -> Bool {
        shouldShowRecordButton(for: session) && calendarPrompt?.kind != .record
    }

    public static func hasActionableProblem(blockedReason: RecordingBlockerPresentation?) -> Bool {
        blockedReason?.isActionable == true
    }

    public static func shouldShowSessionStatus(
        for session: CaptureSession,
        blockedReason: RecordingBlockerPresentation?
    ) -> Bool {
        CaptureStatusItem.showsStopButton(for: session) ||
            !hasActionableProblem(blockedReason: blockedReason)
    }

    public static func shouldShowIdleStatus(
        blockedReason: RecordingBlockerPresentation?,
        localRecordingStatus: LocalRecordingPresentation?,
        calendarPrompt: DesktopCalendarPrompt?
    ) -> Bool {
        guard !hasActionableProblem(blockedReason: blockedReason) else { return false }
        guard calendarPrompt?.kind != .record else { return false }
        return localRecordingStatus == nil
    }

    public static func shouldShowLocalRecordingStatus(
        _ localRecordingStatus: LocalRecordingPresentation,
        for session: CaptureSession?
    ) -> Bool {
        if localRecordingStatus.requiresAttention { return true }
        guard let session else { return true }
        return localRecordingStatus.title != CaptureStatusPresentation.resolve(session: session).title
    }

    public static func idleStatus(
        blockedReason: RecordingBlockerPresentation?,
        localRecordingStatus: LocalRecordingPresentation?
    ) -> CaptureStatusPresentation {
        if let blockedReason, blockedReason.isActionable {
            return .init(
                kind: .failed,
                title: blockedReason.title,
                detail: blockedReason.message,
                systemImage: blockedReason.systemImage,
                tone: blockedReason.tone
            )
        }
        if let localRecordingStatus {
            return .init(
                kind: .idle,
                title: localRecordingStatus.title,
                detail: localRecordingStatus.detail,
                systemImage: localRecordingStatus.systemImage,
                tone: localRecordingStatus.tone
            )
        }
        return .resolve(session: nil)
    }

    public static func meetingDetectionSummary(for status: MeetingDetectionStatus?) -> String? {
        status?.summary
    }

    public static func shouldShowMeters(for recordingLevels: LiveRecordingLevels) -> Bool {
        recordingLevels.isRecording
    }

    public static func accessibilityLabel(for localRecordingStatus: LocalRecordingPresentation) -> String {
        [localRecordingStatus.title, localRecordingStatus.detail]
            .compactMap { $0 }
            .filter { !$0.isEmpty }
            .joined(separator: ". ")
    }

    public static func color(for tone: StatusTone, secondary: Color = DesktopDesignTokens.muted) -> Color {
        switch tone {
        case .success:
            return DesktopDesignTokens.green
        case .warning:
            return DesktopDesignTokens.amber
        case .danger, .recording:
            return DesktopDesignTokens.red
        case .muted, .neutral:
            return secondary
        }
    }

    public static func recordingMicrophoneStatus(
        for selection: RecordingMicrophoneSelection?
    ) -> String? {
        guard let selection else { return nil }
        var name = selection.inputDisplayName?.trimmingCharacters(in: .whitespacesAndNewlines)
        if name == SystemAudioStatusLabels.legacyEnglishDefaultMicrophoneName {
            name = SystemAudioStatusLabels.defaultMicrophoneName
        }
        let displayName = (name?.isEmpty == false ? name : nil) ?? GrafL10n.tr("captureControl.micStatus.currentFallback")

        switch selection.selectionResult {
        case .accepted:
            if selection.mode == .macOSDefaultFallback {
                return GrafL10n.format("captureControl.micStatus.acceptedDefault", ["name": displayName])
            }
            return GrafL10n.format("captureControl.micStatus.accepted", ["name": displayName])
        case .rejected:
            return GrafL10n.format("captureControl.micStatus.rejected", ["name": displayName])
        case .unavailable:
            return GrafL10n.format("captureControl.micStatus.unavailable", ["name": displayName])
        }
    }

    public static func recordingMicrophoneRecoveryCopy(
        for selection: RecordingMicrophoneSelection?
    ) -> String? {
        guard let selection else { return nil }
        switch selection.rejectionReason {
        case .unsupportedVirtualInput:
            return GrafL10n.tr("captureControl.micRecovery.virtual")
        case .deviceUnavailable:
            return GrafL10n.tr("captureControl.micRecovery.unavailable")
        case .inputIdentityUnproven:
            return GrafL10n.tr("captureControl.micRecovery.unproven")
        case .none:
            return nil
        }
    }

    private var recordingMicrophoneMenuTitle: String {
        if let selectedRecordingMicrophoneDeviceId,
           let input = recordingMicrophoneInputs.first(where: { $0.id == selectedRecordingMicrophoneDeviceId }) {
            return input.displayName
        }
        return GrafL10n.tr("captureControl.macOSDefault")
    }

    private var secondaryTextColor: Color {
        colorSchemeContrast == .increased ? DesktopDesignTokens.text : DesktopDesignTokens.muted
    }

}

private struct CalendarPromptView: View {
    let prompt: DesktopCalendarPrompt
    let onPrimary: (DesktopCalendarPrompt) -> Void
    let onDismiss: (DesktopCalendarPrompt) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            StatusNoteView(
                icon: prompt.kind == .join ? "video.fill" : "record.circle",
                title: prompt.title,
                detail: prompt.message,
                iconColor: prompt.kind == .join
                    ? DesktopMeetingShellChrome.shellAccentColor
                    : DesktopDesignTokens.amber
            )

            VStack(alignment: .leading, spacing: 8) {
                if prompt.choices.isEmpty {
                    Button {
                        onPrimary(prompt)
                    } label: {
                        Label(prompt.primaryActionTitle, systemImage: prompt.kind == .join ? "arrow.up.right.square" : "record.circle")
                    }
                    .font(.caption)
                    .buttonStyle(DesktopWebButtonStyle(.primary))
                    .accessibilityLabel(prompt.primaryActionTitle)
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.calendarPromptPrimaryButton)
                } else {
                    ForEach(prompt.choices) { choice in
                        Button {
                            var selectedPrompt = prompt
                            selectedPrompt.eventId = choice.eventId
                            selectedPrompt.openMeetingURL = choice.openMeetingURL
                            onPrimary(selectedPrompt)
                        } label: {
                            Label(
                                choice.title,
                                systemImage: prompt.kind == .join ? "arrow.up.right.square" : choice.eventId == nil ? "record.circle" : "calendar"
                            )
                        }
                        .font(.caption)
                        .buttonStyle(DesktopWebButtonStyle(.secondary))
                        .accessibilityLabel(choice.title)
                    }
                }

                Button {
                    onDismiss(prompt)
                } label: {
                    Label(prompt.dismissActionTitle, systemImage: "xmark")
                }
                .font(.caption)
                .buttonStyle(DesktopWebButtonStyle(.secondary))
                .accessibilityLabel(prompt.dismissActionTitle)
                .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.calendarPromptDismissButton)
            }
        }
        .padding(10)
        .background(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.card, style: .continuous)
                .fill(DesktopDesignTokens.panel.opacity(0.95))
                .shadow(color: Color.black.opacity(0.15), radius: 8, x: 0, y: 4)
        )
        .overlay(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.card, style: .continuous)
                .stroke(DesktopDesignTokens.accentBorder, lineWidth: 1)
        )
        .accessibilityElement(children: .contain)
        .accessibilityLabel(prompt.accessibilityLabel)
        .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.calendarPrompt)
    }
}

private struct StatusNoteView: View {
    let icon: String
    let title: String
    let detail: String?
    let iconColor: Color
    @Environment(\.colorSchemeContrast) private var colorSchemeContrast

    var body: some View {
        HStack(alignment: .top, spacing: 9) {
            Image(systemName: icon)
                .font(.caption)
                .foregroundStyle(iconColor)
                .frame(width: 16)
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.caption)
                    .fontWeight(.semibold)
                    .foregroundStyle(.primary)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                if let detail, !detail.isEmpty {
                    Text(detail)
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(
                            colorSchemeContrast == .increased ? DesktopDesignTokens.text : DesktopDesignTokens.muted
                        )
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .accessibilityElement(children: .combine)
    }
}

private struct LiveRecordingMetersObservedView: View {
    @ObservedObject var meters: RecordingMetersModel

    var body: some View {
        if CaptureControlView.shouldShowMeters(for: meters.levels) {
            Divider()
            LiveRecordingMetersView(recordingLevels: meters.levels)
        }
    }
}

private struct LiveRecordingMetersView: View {
    let recordingLevels: LiveRecordingLevels
    private var now: Date { Date() }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(SystemAudioStatusLabels.captureAudioTitle)
                        .font(.system(.headline, design: .rounded).weight(.semibold))
                        .lineLimit(1)
                        .minimumScaleFactor(0.85)
                    Text(liveSummary)
                        .font(.caption)
                        .foregroundStyle(summaryColor)
                        .lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
                Image(systemName: incomingIsLive ? "waveform.circle.fill" : "waveform.circle")
                    .font(.title3)
                    .foregroundStyle(summaryColor)
            }

            VStack(alignment: .leading, spacing: 12) {
                meterRow(
                    title: SystemAudioStatusLabels.microphoneTitle,
                    detail: microphoneDetail,
                    icon: "mic.fill",
                    level: microphoneLevel,
                    isLive: microphoneIsLive,
                    warning: shouldWarnMicrophone
                )
                .frame(maxWidth: .infinity, alignment: .leading)

                meterRow(
                    title: SystemAudioStatusLabels.incomingTitle,
                    detail: incomingDetail,
                    icon: "speaker.wave.2.fill",
                    level: incomingLevel,
                    isLive: incomingIsLive,
                    warning: shouldWarnIncoming
                )
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.meters)
    }

    private var liveSummary: String {
        SystemAudioStatusLabels.liveSummary(
            recordingIsActive: recordingLevels.isRecording,
            microphoneIsLive: microphoneIsLive,
            incomingIsLive: incomingIsLive
        )
    }

    private var summaryColor: Color {
        if incomingIsLive && microphoneIsLive {
            return DesktopDesignTokens.green
        }
        if shouldWarnIncoming {
            return DesktopDesignTokens.amber
        }
        return DesktopDesignTokens.muted
    }

    private var microphoneDetail: String {
        SystemAudioStatusLabels.microphoneDetail(
            recordingIsActive: recordingLevels.isRecording,
            microphoneIsLive: microphoneIsLive
        )
    }

    private var incomingDetail: String {
        SystemAudioStatusLabels.incomingDetail(
            recordingIsActive: recordingLevels.isRecording,
            incomingIsLive: incomingIsLive
        )
    }

    private var microphoneLevel: Double {
        recordingLevels.microphoneLevel
    }

    private var incomingLevel: Double {
        recordingLevels.incomingLevel
    }

    private var microphoneIsLive: Bool {
        recordingLevels.microphoneIsLive(
            now: now,
            staleAfter: SystemAudioStatusLabels.recordingMeterFreshnessWindowSeconds
        )
    }

    private var incomingIsLive: Bool {
        recordingLevels.incomingIsLive(
            now: now,
            staleAfter: SystemAudioStatusLabels.recordingMeterFreshnessWindowSeconds
        )
    }

    private var shouldWarnIncoming: Bool {
        recordingLevels.isRecording && !incomingIsLive
    }

    private var shouldWarnMicrophone: Bool {
        recordingLevels.isRecording && !microphoneIsLive
    }

    private func meterRow(
        title: String,
        detail: String,
        icon: String,
        level: Double,
        isLive: Bool,
        warning: Bool
    ) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .foregroundStyle(warning ? DesktopDesignTokens.amber : (isLive ? DesktopDesignTokens.green : DesktopDesignTokens.muted))
                .frame(width: 20)

            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .center, spacing: 8) {
                    Text(title)
                        .font(.subheadline)
                        .fontWeight(.medium)
                        .lineLimit(1)
                        .minimumScaleFactor(0.85)
                    Text(SystemAudioStatusLabels.meterState(isLive: isLive))
                        .font(.caption2)
                        .fontWeight(.semibold)
                        .foregroundStyle(warning ? DesktopDesignTokens.amber : (isLive ? DesktopDesignTokens.green : DesktopDesignTokens.muted))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    EqualizerBars(level: level, isLive: isLive, warning: warning)
                }
                Text(detail)
                    .font(.caption)
                    .foregroundStyle(warning ? DesktopDesignTokens.amber : DesktopDesignTokens.muted)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .layoutPriority(1)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(SystemAudioStatusLabels.meterAccessibilityLabel(title: title, detail: detail))
        .accessibilityIdentifier(
            title == SystemAudioStatusLabels.microphoneTitle
                ? SystemAudioAccessibilityIdentifier.microphoneMeter
                : SystemAudioAccessibilityIdentifier.incomingMeter
        )
    }
}

private struct EqualizerBars: View {
    let level: Double
    let isLive: Bool
    let warning: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    private let bars = 10

    var body: some View {
        HStack(alignment: .bottom, spacing: 3) {
            ForEach(0..<bars, id: \.self) { index in
                RoundedRectangle(cornerRadius: 2)
                    .fill(color(for: index))
                    .frame(width: 6, height: height(for: index))
            }
        }
        .frame(width: 87, height: 22, alignment: .bottom)
        .animation(reduceMotion ? nil : .linear(duration: 0.05), value: level)
        .animation(reduceMotion ? nil : .linear(duration: 0.05), value: isLive)
        .accessibilityHidden(true)
    }

    private func height(for index: Int) -> CGFloat {
        let base = CGFloat(4 + (index % 3))
        guard isLive else { return base }
        let displayLevel = min(1, pow(max(level, 0) * 7, 0.72))
        let activeBars = max(1, Int((displayLevel * Double(bars)).rounded(.up)))
        guard index < activeBars else { return base }
        let shape = CGFloat([0.42, 0.7, 1.0, 0.56, 0.84][index % 5])
        return 6 + CGFloat(displayLevel) * 17 * shape
    }

    private func color(for index: Int) -> Color {
        guard isLive else {
            return warning ? DesktopDesignTokens.amber.opacity(0.28) : DesktopDesignTokens.muted.opacity(0.22)
        }
        let displayLevel = min(1, pow(max(level, 0) * 7, 0.72))
        if index < max(1, Int((displayLevel * Double(bars)).rounded(.up))) {
            return warning ? DesktopDesignTokens.amber : DesktopDesignTokens.green
        }
        return DesktopDesignTokens.muted.opacity(0.18)
    }
}
