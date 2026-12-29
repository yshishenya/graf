import AppKit
import SwiftUI
import TwoBrainRecShared

public struct DesktopPermissionOnboardingStatus: Equatable, Sendable {
    public var microphone: CapturePermissionState
    public var systemAudio: CapturePermissionState

    public init(microphone: CapturePermissionState, systemAudio: CapturePermissionState) {
        self.microphone = microphone
        self.systemAudio = systemAudio
    }

    public static let unknown = Self(microphone: .unknown, systemAudio: .unknown)
    public var isReady: Bool { microphone == .granted && systemAudio == .granted }
    public var completedCount: Int { (microphone == .granted ? 1 : 0) + (systemAudio == .granted ? 1 : 0) }
    public var nextPermission: DesktopPermissionStep? {
        if microphone != .granted { return .microphone }
        return systemAudio == .granted ? nil : .systemAudio
    }

    public static func needsSettings(
        for step: DesktopPermissionStep,
        state: CapturePermissionState,
        attempted: Bool
    ) -> Bool {
        switch step {
        case .microphone:
            // AVFoundation различает .notDetermined (.unknown) и .denied.
            // Пока статус .unknown, приложения еще нет в «Системные настройки → Микрофон»,
            // и добавить его туда может только системный запрос AVCaptureDevice.requestAccess.
            return state == .denied
        case .systemAudio:
            // CoreGraphics возвращает только Bool (granted vs unknown),
            // поэтому после первой попытки переходим к подсказке для Системных настроек.
            return state == .denied || (state == .unknown && attempted)
        }
    }

    public static func needsSettings(state: CapturePermissionState, attempted: Bool) -> Bool {
        needsSettings(for: .systemAudio, state: state, attempted: attempted)
    }
}

public enum DesktopPermissionStep: Sendable {
    case microphone, systemAudio
}

public enum DesktopPermissionOnboardingSettings {
    public static let microphoneURL = URL(
        string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
    )!
    public static let screenAndSystemAudioURL = URL(
        string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
    )!
}

public enum DesktopPermissionOnboardingAccessibilityIdentifier {
    public static let page = "desktop.permissionOnboarding.page"
    public static let microphoneButton = "desktop.permissionOnboarding.microphone"
    public static let systemAudioButton = "desktop.permissionOnboarding.systemAudio"
    public static let restartButton = "desktop.permissionOnboarding.restart"
    public static let finishButton = "desktop.permissionOnboarding.finish"
    public static let laterButton = "desktop.permissionOnboarding.later"
}

public struct DesktopPermissionOnboardingView: View {
    public static var title: String { GrafL10n.tr("onboarding.title") }
    public static var subtitle: String { GrafL10n.tr("onboarding.subtitle") }
    public static var systemAudioStepDetail: String { GrafL10n.tr("onboarding.systemAudioDetail") }
    public static var startStepTitle: String { GrafL10n.tr("onboarding.startStepTitle") }
    public static var startStepDetail: String { GrafL10n.tr("onboarding.startStepDetail") }
    public static var openSettingsTitle: String { GrafL10n.tr("onboarding.openSettings") }
    public static var retryTitle: String { GrafL10n.tr("onboarding.retry") }
    public static var restartTitle: String { GrafL10n.format("onboarding.restart", ["app": GrafAppChannel.current.displayName]) }
    public static var restartDetail: String { GrafL10n.tr("onboarding.restartDetail") }
    public static var microphoneDeniedDetail: String { GrafL10n.tr("onboarding.micDeniedDetail") }
    public static var microphoneRestrictedDetail: String { GrafL10n.tr("onboarding.micRestrictedDetail") }
    public static var recordingBoundaryDetail: String { GrafL10n.tr("onboarding.recordingBoundary") }

    public static func systemAudioStepDetail(for applicationName: String) -> String {
        GrafL10n.format("onboarding.selectAppInSettings", ["app": applicationName])
    }

    private let status: DesktopPermissionOnboardingStatus
    private let applicationName: String
    private let isRequesting: Bool
    private let isChecking: Bool
    private let recoverySuggested: Bool
    private let restartAvailable: Bool
    private let microphoneAttempted: Bool
    private let systemAudioAttempted: Bool
    private let settingsError: String?
    private let onRequestMicrophone: () -> Void
    private let onRequestSystemAudio: () -> Void
    private let onOpenMicrophoneSettings: () -> Void
    private let onOpenSystemAudioSettings: () -> Void
    private let onRefresh: () -> Void
    private let onDismiss: () -> Void
    private let onFinish: () -> Void
    private let onRestart: () -> Void
    @State private var settingsHelp: DesktopPermissionStep?
    @State private var helpExpanded = false
    @ScaledMetric(relativeTo: .body) private var pageWidth: CGFloat = 520
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared

    public init(
        status: DesktopPermissionOnboardingStatus,
        applicationName: String = "GRAF",
        isRequesting: Bool,
        isChecking: Bool = false,
        recoverySuggested: Bool,
        restartAvailable: Bool = true,
        microphoneAttempted: Bool = false,
        systemAudioAttempted: Bool = false,
        settingsError: String? = nil,
        onRequestMicrophone: @escaping () -> Void,
        onRequestSystemAudio: @escaping () -> Void,
        onOpenMicrophoneSettings: @escaping () -> Void,
        onOpenSystemAudioSettings: @escaping () -> Void,
        onRefresh: @escaping () -> Void,
        onDismiss: @escaping () -> Void,
        onFinish: @escaping () -> Void,
        onRestart: @escaping () -> Void
    ) {
        self.status = status
        self.applicationName = applicationName
        self.isRequesting = isRequesting
        self.isChecking = isChecking
        self.recoverySuggested = recoverySuggested
        self.restartAvailable = restartAvailable
        self.microphoneAttempted = microphoneAttempted
        self.systemAudioAttempted = systemAudioAttempted
        self.settingsError = settingsError
        self.onRequestMicrophone = onRequestMicrophone
        self.onRequestSystemAudio = onRequestSystemAudio
        self.onOpenMicrophoneSettings = onOpenMicrophoneSettings
        self.onOpenSystemAudioSettings = onOpenSystemAudioSettings
        self.onRefresh = onRefresh
        self.onDismiss = onDismiss
        self.onFinish = onFinish
        self.onRestart = onRestart
    }

    public var body: some View {
        let _ = localeObserver.locale
        VStack(spacing: 0) {
            ViewThatFits(in: .vertical) {
                content
                ScrollView { content }
            }
            footer
        }
        .frame(width: min(pageWidth, 560))
        .frame(maxHeight: min(680, max(320, (NSApp.keyWindow?.screen?.visibleFrame.height ?? 860) - 160)))
        .background(DesktopDesignTokens.panel, in: RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.panel, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.panel, style: .continuous)
                .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
        )
        .shadow(color: .black.opacity(0.22), radius: 24, y: 10)
        .tint(DesktopMeetingShellChrome.shellAccentColor)
        .accessibilityIdentifier(DesktopPermissionOnboardingAccessibilityIdentifier.page)
        .onExitCommand(perform: onDismiss)
        .onChange(of: status.nextPermission) { _, _ in
            helpExpanded = false
            settingsHelp = nil
        }
        .onChange(of: currentState) { _, newState in
            if newState == .unknown && status.nextPermission == .microphone {
                settingsHelp = nil
            }
        }
    }

    private var supportingTextColor: Color { DesktopDesignTokens.muted }

    private var currentState: CapturePermissionState {
        status.nextPermission == .microphone ? status.microphone : status.systemAudio
    }

    @MainActor
    private var content: some View {
        VStack(alignment: .leading, spacing: 24) {
            HStack(spacing: 12) {
                progressStep(.microphone, title: GrafL10n.tr("onboarding.stepVoice"), number: "1", state: status.microphone)
                Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary).accessibilityHidden(true)
                progressStep(.systemAudio, title: GrafL10n.tr("onboarding.stepParticipants"), number: "2", state: status.systemAudio)
            }
            VStack(alignment: .leading, spacing: 12) {
                Image(systemName: status.isReady ? "checkmark" : (status.nextPermission == .microphone ? "mic" : "speaker.wave.2"))
                    .font(.system(size: 28, weight: .medium))
                    .foregroundStyle(DesktopMeetingShellChrome.shellAccentColor)
                    .frame(width: 60, height: 60)
                    .background(DesktopMeetingShellChrome.shellAccentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 18))
                    .accessibilityHidden(true)
                Text(status.isReady ? Self.startStepTitle : (status.nextPermission == .microphone ? Self.title : GrafL10n.tr("onboarding.systemAudioTitle")))
                    .font(.system(size: DesktopDesignTokens.FontSize.headingLarge, weight: .semibold))
                    .accessibilityAddTraits(.isHeader)
                Text(status.isReady ? Self.startStepDetail : (status.nextPermission == .microphone ? Self.subtitle : Self.systemAudioStepDetail))
                    .font(.system(size: DesktopDesignTokens.FontSize.label)).foregroundStyle(supportingTextColor)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if isRequesting {
                HStack(alignment: .top, spacing: 12) {
                    ProgressView().controlSize(.small)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(isChecking ? GrafL10n.tr("onboarding.checkingTitle") : GrafL10n.tr("onboarding.respondPromptTitle"))
                            .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .medium))
                        Text(isChecking ? GrafL10n.tr("onboarding.checkingDetail") : GrafL10n.tr("onboarding.respondPromptDetail"))
                            .font(.system(size: DesktopDesignTokens.FontSize.helper)).foregroundStyle(supportingTextColor)
                    }
                }
                .accessibilityElement(children: .combine)
            } else if currentState == .restricted {
                Text(Self.microphoneRestrictedDetail).font(.system(size: DesktopDesignTokens.FontSize.label)).foregroundStyle(supportingTextColor)
            } else if let step = visibleSettingsHelp {
                settingsGuide(step)
            } else if currentState == .stale && status.nextPermission == .systemAudio {
                VStack(alignment: .leading, spacing: 10) {
                    Text(GrafL10n.format("onboarding.staleGrantedTitle", ["app": applicationName]))
                        .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .semibold))
                    Text(GrafL10n.tr("onboarding.staleGrantedDetail"))
                        .font(.system(size: DesktopDesignTokens.FontSize.label)).foregroundStyle(supportingTextColor)
                        .fixedSize(horizontal: false, vertical: true)
                    if !restartAvailable {
                        Text(GrafL10n.tr("onboarding.waitForRecordingFinish"))
                            .font(.system(size: DesktopDesignTokens.FontSize.helper))
                            .foregroundStyle(DesktopDesignTokens.amber)
                    }
                }
            } else if currentState == .stale {
                Text(GrafL10n.tr("onboarding.staleDetail"))
                    .font(.system(size: DesktopDesignTokens.FontSize.label)).foregroundStyle(supportingTextColor)
            } else if !status.isReady {
                Label(GrafL10n.format("onboarding.continuePromptHint", ["app": applicationName]), systemImage: "macwindow")
                    .font(.system(size: DesktopDesignTokens.FontSize.helper)).foregroundStyle(supportingTextColor)
            }
            if let settingsError {
                Label(settingsError, systemImage: "exclamationmark.triangle")
                    .font(.system(size: DesktopDesignTokens.FontSize.helper)).foregroundStyle(DesktopDesignTokens.dangerText)
            }
            if let step = status.nextPermission {
                DisclosureGroup(GrafL10n.tr("onboarding.troubleDisclosure"), isExpanded: $helpExpanded) {
                    help(step).padding(.top, 10)
                }
                .font(.system(size: DesktopDesignTokens.FontSize.label))
            }
        }
        .padding(.horizontal, 26)
        .padding(.top, 26)
        .padding(.bottom, 8)
        .fixedSize(horizontal: false, vertical: true)
    }

    private var footer: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                if !status.isReady && currentState != .restricted {
                    Button(action: onDismiss) {
                        Text(GrafL10n.tr("onboarding.laterButton")).frame(minHeight: 44).contentShape(Rectangle())
                    }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier(DesktopPermissionOnboardingAccessibilityIdentifier.laterButton)
                }
                Spacer()
                Button(action: performPrimaryAction) {
                    Text(primaryActionTitle).frame(minHeight: 44)
                }
                    .buttonStyle(DesktopWebButtonStyle(.primary))
                    .keyboardShortcut(.defaultAction)
                    .disabled(isRequesting || (currentState == .stale && status.nextPermission == .systemAudio && !restartAvailable))
                    .accessibilityIdentifier(status.isReady ? DesktopPermissionOnboardingAccessibilityIdentifier.finishButton : (status.nextPermission == .microphone ? DesktopPermissionOnboardingAccessibilityIdentifier.microphoneButton : DesktopPermissionOnboardingAccessibilityIdentifier.systemAudioButton))
            }
            if !status.isReady {
                Text(Self.recordingBoundaryDetail)
                    .font(.system(size: DesktopDesignTokens.FontSize.caption)).foregroundStyle(supportingTextColor)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(26)
        .fixedSize(horizontal: false, vertical: true)
    }

    private var primaryActionTitle: String {
        if isRequesting { return isChecking ? GrafL10n.tr("onboarding.checkingAction") : GrafL10n.tr("onboarding.waitingAction") }
        if status.isReady { return GrafL10n.tr("common.done") }
        if currentState == .restricted { return GrafL10n.tr("onboarding.returnToGraf") }
        if currentState == .stale && status.nextPermission == .systemAudio {
            return GrafL10n.format("onboarding.restart", ["app": applicationName])
        }
        if needsSettings { return Self.openSettingsTitle }
        return currentState == .unknown ? GrafL10n.tr("common.continue") : Self.retryTitle
    }

    private func performPrimaryAction() {
        if status.isReady { onFinish() }
        else if currentState == .restricted { onDismiss() }
        else if currentState == .stale && status.nextPermission == .systemAudio { onRestart() }
        else if needsSettings, let step = status.nextPermission { openSettings(step) }
        else if currentState == .unknown {
            if status.nextPermission == .microphone { onRequestMicrophone() } else { onRequestSystemAudio() }
        } else { onRefresh() }
    }

    private func progressStep(_ step: DesktopPermissionStep, title: String, number: String, state: CapturePermissionState) -> some View {
        let active = status.nextPermission == step
        return HStack(spacing: 8) {
            if state == .granted {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(DesktopDesignTokens.accent)
            } else {
                Text(number).font(.system(size: DesktopDesignTokens.FontSize.caption, weight: .semibold))
                    .frame(width: 22, height: 22)
                    .background(DesktopDesignTokens.surface2, in: Circle())
            }
            Text(title).font(.system(size: DesktopDesignTokens.FontSize.helper, weight: active ? .semibold : .regular))
        }
        .foregroundStyle(active ? DesktopDesignTokens.text : supportingTextColor)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(active ? DesktopMeetingShellChrome.shellAccentColor.opacity(0.08) : .clear, in: RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.compact))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(title): \(state == .granted ? GrafL10n.tr("onboarding.stepStatus.done") : (active ? GrafL10n.tr("onboarding.stepStatus.current") : GrafL10n.tr("onboarding.stepStatus.next")))")
    }

    private var needsSettings: Bool {
        guard let step = status.nextPermission else { return false }
        let attempted = step == .microphone ? microphoneAttempted : systemAudioAttempted
        return DesktopPermissionOnboardingStatus.needsSettings(
            for: step,
            state: currentState,
            attempted: attempted
        )
    }

    private var visibleSettingsHelp: DesktopPermissionStep? {
        guard let step = status.nextPermission else { return nil }
        if step == .microphone && currentState == .unknown {
            return nil
        }
        return settingsHelp == step || needsSettings ? step : nil
    }

    private func openSettings(_ step: DesktopPermissionStep) {
        settingsHelp = step
        if step == .microphone { onOpenMicrophoneSettings() } else { onOpenSystemAudioSettings() }
    }

    @MainActor
    private func settingsGuide(_ step: DesktopPermissionStep) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(GrafL10n.format("onboarding.enableAppHeading", ["app": applicationName]))
                .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .medium))
            Text(step == .microphone ? GrafL10n.tr("onboarding.privacyPathMic") : GrafL10n.tr("onboarding.privacyPathScreen"))
                .font(.system(size: DesktopDesignTokens.FontSize.helper)).foregroundStyle(supportingTextColor)
            DesktopPermissionVisualGuideView(
                step: step,
                applicationName: applicationName,
                sourceLabel: GrafL10n.tr("onboarding.visualGuide.fromHint")
            )
            Text(GrafL10n.tr("onboarding.returnToCheckAutomatically"))
                .font(.system(size: DesktopDesignTokens.FontSize.helper)).foregroundStyle(supportingTextColor)
            if step == .systemAudio {
                Text(GrafL10n.tr("onboarding.quitAndReopenHint"))
                    .font(.system(size: DesktopDesignTokens.FontSize.helper)).foregroundStyle(supportingTextColor)
            }
        }
    }

    private func help(_ step: DesktopPermissionStep) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(GrafL10n.tr("onboarding.alreadyEnabledPrompt"))
                .foregroundStyle(supportingTextColor)
            Button(Self.retryTitle, action: onRefresh)
                .buttonStyle(DesktopWebButtonStyle(.secondary))
                .frame(minHeight: 40)
                .disabled(isRequesting)
            if !needsSettings && currentState != .restricted && (step == .systemAudio || currentState != .unknown) {
                Button(Self.openSettingsTitle) { openSettings(step) }
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                    .frame(minHeight: 40)
                    .disabled(isRequesting)
            }
            let attempted = step == .microphone ? microphoneAttempted : systemAudioAttempted
            if currentState == .unknown && attempted {
                Text(GrafL10n.format("onboarding.appNotListedHint", ["app": applicationName]))
                    .foregroundStyle(supportingTextColor)
                Button(GrafL10n.tr("onboarding.retryRequest"), action: step == .microphone ? onRequestMicrophone : onRequestSystemAudio)
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                    .frame(minHeight: 40)
                    .disabled(isRequesting)
            }
            if step == .systemAudio && (recoverySuggested || visibleSettingsHelp != nil) {
                Text(Self.restartDetail).foregroundStyle(supportingTextColor)
                Button(GrafL10n.format("onboarding.restart", ["app": applicationName]), action: onRestart)
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                    .frame(minHeight: 40)
                    .disabled(isRequesting || !restartAvailable)
                    .accessibilityIdentifier(DesktopPermissionOnboardingAccessibilityIdentifier.restartButton)
                if !restartAvailable {
                    Text(GrafL10n.tr("onboarding.waitForRecordingFinish")).foregroundStyle(supportingTextColor)
                }
            }
            if step == .systemAudio {
                Text(Self.systemAudioStepDetail(for: applicationName)).foregroundStyle(supportingTextColor)
            }
            Text(GrafL10n.tr("onboarding.macOSNamingDisclaimer")).foregroundStyle(supportingTextColor)
        }
    }
}
