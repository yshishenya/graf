import AppKit
import SwiftUI
import TwoBrainRecShared

/// Три шага единого мастера первого запуска GRAF:
/// 1. Звук (недостающие разрешения + живая проверка звука с автостартом);
/// 2. Автозапись и автозапуск с Mac;
/// 3. Календарь и переход к работе или примеру встречи.
public enum DesktopOnboardingWizardStep: Int, CaseIterable, Sendable {
    case sound = 0
    case workflow = 1
    case calendar = 2

    public var stepNumber: Int { rawValue + 1 }
    public static let totalCount = 3
}

public enum DesktopOnboardingAutoRecordPreset: String, CaseIterable, Sendable {
    case ask
    case always
    case never

    public var title: String {
        switch self {
        case .ask: return GrafL10n.tr("onboarding.wizard.preset.ask.title")
        case .always: return GrafL10n.tr("onboarding.wizard.preset.always.title")
        case .never: return GrafL10n.tr("onboarding.wizard.preset.never.title")
        }
    }

    public var badge: String? {
        self == .ask ? GrafL10n.tr("onboarding.wizard.preset.ask.badge") : nil
    }

    public var detail: String {
        switch self {
        case .ask:
            return GrafL10n.tr("onboarding.wizard.preset.ask.detail")
        case .always:
            return GrafL10n.tr("onboarding.wizard.preset.always.detail")
        case .never:
            return GrafL10n.tr("onboarding.wizard.preset.never.detail")
        }
    }

    public var rule: AutomaticRecordingRule {
        switch self {
        case .ask: return .ask
        case .always: return .always
        case .never: return .never
        }
    }
}

/// Единый компактный 3-шаговый мастер первого запуска macOS в стиле GRAF / Krisp:
/// ширина 460 pt, без прокрутки и двойных рамок, монохромная палитра + фиолетовый акцент.
@MainActor
public struct DesktopFirstRunOnboardingView: View {
    @Binding var step: DesktopOnboardingWizardStep
    let permissionStatus: DesktopPermissionOnboardingStatus
    let applicationName: String
    let isRequestingPermission: Bool
    let isCheckingPermission: Bool
    let recoverySuggested: Bool
    let restartAvailable: Bool
    let microphoneAttempted: Bool
    let systemAudioAttempted: Bool
    let settingsError: String?
    let hasConnectedCalendar: Bool
    let microphoneInputs: [PhysicalAudioDevice]
    let selectedMicrophoneDeviceId: String?
    let systemAudioAuthorizer: SystemAudioPermissionAuthorizing
    let previewAllSteps: Bool

    @ObservedObject var launchAtLogin: LaunchAtLoginController
    @ObservedObject var soundTest: OnboardingSoundTestService

    let onSelectMicrophone: (String?) -> Void
    let onRequestMicrophone: () -> Void
    let onRequestSystemAudio: () -> Void
    let onOpenMicrophoneSettings: () -> Void
    let onOpenSystemAudioSettings: () -> Void
    let onRefreshPermissions: () -> Void
    let onRestart: () -> Void
    let onApplyAutoRecordPreset: (DesktopOnboardingAutoRecordPreset) -> Void
    let onOpenCalendarSettings: () -> Void
    let onOpenDemoMeeting: () -> Void
    let onFinish: () -> Void
    let onDefer: () -> Void

    @State private var selectedPreset: DesktopOnboardingAutoRecordPreset = .ask
    @State private var autoStartDesired: Bool = true
    @State private var previewStatus = DesktopPermissionOnboardingStatus(microphone: .unknown, systemAudio: .unknown)
    @State private var previewMicAttempted = false
    @State private var previewSystemAudioAttempted = false
    @State private var previewVoiceSimulated = false
    @State private var previewSystemSoundSimulated = false
    @State private var previewSelectedMicId: String?
    @State private var showExtraPermissionHelp = false
    @State private var hoveredPreset: DesktopOnboardingAutoRecordPreset?
    @State private var closeHovered = false
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared

    private static let modalWidth: CGFloat = 460

    public init(
        step: Binding<DesktopOnboardingWizardStep>,
        permissionStatus: DesktopPermissionOnboardingStatus,
        applicationName: String,
        isRequestingPermission: Bool,
        isCheckingPermission: Bool,
        recoverySuggested: Bool,
        restartAvailable: Bool,
        microphoneAttempted: Bool,
        systemAudioAttempted: Bool,
        settingsError: String?,
        hasConnectedCalendar: Bool,
        microphoneInputs: [PhysicalAudioDevice],
        selectedMicrophoneDeviceId: String?,
        systemAudioAuthorizer: SystemAudioPermissionAuthorizing,
        previewAllSteps: Bool = false,
        launchAtLogin: LaunchAtLoginController,
        soundTest: OnboardingSoundTestService,
        onSelectMicrophone: @escaping (String?) -> Void,
        onRequestMicrophone: @escaping () -> Void,
        onRequestSystemAudio: @escaping () -> Void,
        onOpenMicrophoneSettings: @escaping () -> Void,
        onOpenSystemAudioSettings: @escaping () -> Void,
        onRefreshPermissions: @escaping () -> Void,
        onRestart: @escaping () -> Void,
        onApplyAutoRecordPreset: @escaping (DesktopOnboardingAutoRecordPreset) -> Void,
        onOpenCalendarSettings: @escaping () -> Void,
        onOpenDemoMeeting: @escaping () -> Void,
        onFinish: @escaping () -> Void,
        onDefer: @escaping () -> Void
    ) {
        self._step = step
        self.permissionStatus = permissionStatus
        self.applicationName = applicationName
        self.isRequestingPermission = isRequestingPermission
        self.isCheckingPermission = isCheckingPermission
        self.recoverySuggested = recoverySuggested
        self.restartAvailable = restartAvailable
        self.microphoneAttempted = microphoneAttempted
        self.systemAudioAttempted = systemAudioAttempted
        self.settingsError = settingsError
        self.hasConnectedCalendar = hasConnectedCalendar
        self.microphoneInputs = microphoneInputs
        self.selectedMicrophoneDeviceId = selectedMicrophoneDeviceId
        self.systemAudioAuthorizer = systemAudioAuthorizer
        self.previewAllSteps = previewAllSteps
        self.launchAtLogin = launchAtLogin
        self.soundTest = soundTest
        self.onSelectMicrophone = onSelectMicrophone
        self.onRequestMicrophone = onRequestMicrophone
        self.onRequestSystemAudio = onRequestSystemAudio
        self.onOpenMicrophoneSettings = onOpenMicrophoneSettings
        self.onOpenSystemAudioSettings = onOpenSystemAudioSettings
        self.onRefreshPermissions = onRefreshPermissions
        self.onRestart = onRestart
        self.onApplyAutoRecordPreset = onApplyAutoRecordPreset
        self.onOpenCalendarSettings = onOpenCalendarSettings
        self.onOpenDemoMeeting = onOpenDemoMeeting
        self.onFinish = onFinish
        self.onDefer = onDefer
    }

    private var activePermissionStatus: DesktopPermissionOnboardingStatus {
        previewAllSteps ? previewStatus : permissionStatus
    }

    private var activeMicAttempted: Bool {
        previewAllSteps ? previewMicAttempted : microphoneAttempted
    }

    private var activeSystemAudioAttempted: Bool {
        previewAllSteps ? previewSystemAudioAttempted : systemAudioAttempted
    }

    public var body: some View {
        let _ = localeObserver.locale
        VStack(alignment: .leading, spacing: 0) {
            wizardTopBar
                .padding(.bottom, 18)

            stepContent
        }
        .padding(24)
        .frame(width: Self.modalWidth)
        .background(DesktopDesignTokens.panel, in: RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.panel, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.panel, style: .continuous)
                .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
        )
        .shadow(color: .black.opacity(colorScheme == .dark ? 0.45 : 0.14), radius: 28, y: 12)
        .tint(DesktopMeetingShellChrome.shellAccentColor)
        .accessibilityIdentifier(DesktopPermissionOnboardingAccessibilityIdentifier.page)
        .onExitCommand(perform: onDefer)
        .onAppear {
            autoStartDesired = launchAtLogin.isEnabled || launchAtLogin.state == .notRegistered
            syncMicrophoneAutoTest()
        }
        .onDisappear {
            soundTest.stopAll()
        }
        .onChange(of: step) { _, _ in
            syncMicrophoneAutoTest()
        }
        .onChange(of: activePermissionStatus.isReady) { _, _ in
            showExtraPermissionHelp = false
            syncMicrophoneAutoTest()
        }
    }

    // MARK: - Top Bar

    private var wizardTopBar: some View {
        HStack(spacing: 10) {
            HStack(spacing: 4) {
                ForEach(DesktopOnboardingWizardStep.allCases, id: \.self) { item in
                    Capsule(style: .continuous)
                        .fill(item.rawValue <= step.rawValue ? DesktopDesignTokens.accentSolid : DesktopDesignTokens.lineSoft)
                        .frame(width: 24, height: 3)
                }
            }
            .accessibilityHidden(true)

            Text(
                previewAllSteps
                    ? GrafL10n.format("onboarding.wizard.previewStepOf", ["step": "\(step.stepNumber)", "total": "\(DesktopOnboardingWizardStep.totalCount)"])
                    : GrafL10n.format("onboarding.wizard.stepOf", ["step": "\(step.stepNumber)", "total": "\(DesktopOnboardingWizardStep.totalCount)"])
            )
                .font(.system(size: DesktopDesignTokens.FontSize.helper))
                .foregroundStyle(DesktopDesignTokens.muted)

            Spacer()

            Button(action: onDefer) {
                Image(systemName: "xmark")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(closeHovered ? DesktopDesignTokens.text : DesktopDesignTokens.muted)
                    .frame(width: 26, height: 26)
                    .background(
                        RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.xs, style: .continuous)
                            .fill(closeHovered ? DesktopDesignTokens.text.opacity(0.08) : Color.clear)
                    )
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .onHover { closeHovered = $0 }
            .help(GrafL10n.tr("onboarding.laterButton"))
            .accessibilityLabel(GrafL10n.tr("onboarding.laterButton"))
            .accessibilityIdentifier(DesktopPermissionOnboardingAccessibilityIdentifier.laterButton)
        }
    }

    // MARK: - Step Router

    @ViewBuilder
    private var stepContent: some View {
        switch step {
        case .sound:
            soundStepView
        case .workflow:
            workflowStepView
        case .calendar:
            calendarStepView
        }
    }

    // MARK: - Step 1: Sound (Permissions + Live Check)

    @ViewBuilder
    private var soundStepView: some View {
        if let missingStep = activePermissionStatus.nextPermission {
            permissionSubstepView(missingStep)
        } else {
            soundCheckSubstepView
        }
    }

    private func permissionSubstepView(_ permStep: DesktopPermissionStep) -> some View {
        let state = permStep == .microphone ? activePermissionStatus.microphone : activePermissionStatus.systemAudio
        let attempted = permStep == .microphone ? activeMicAttempted : activeSystemAudioAttempted
        let needsSettings = DesktopPermissionOnboardingStatus.needsSettings(
            for: permStep,
            state: state,
            attempted: attempted
        )

        return VStack(alignment: .leading, spacing: 16) {
            if state == .stale && permStep == .systemAudio {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 10) {
                        Image(systemName: "checkmark")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(DesktopDesignTokens.accent)
                            .frame(width: 28, height: 28)
                            .background(DesktopDesignTokens.accentSurface, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                        Text(GrafL10n.tr("onboarding.wizard.accessGranted"))
                            .font(.system(size: DesktopDesignTokens.FontSize.headingSmall, weight: .semibold))
                    }
                    Text(GrafL10n.format("onboarding.wizard.restartToApply", ["app": applicationName]))
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    if !restartAvailable && !previewAllSteps {
                        Text(GrafL10n.tr("onboarding.waitForRecordingFinish"))
                            .font(.system(size: DesktopDesignTokens.FontSize.helper))
                            .foregroundStyle(DesktopDesignTokens.amber)
                    }
                }

                HStack(spacing: 10) {
                    if previewAllSteps {
                        Button(GrafL10n.tr("onboarding.wizard.back")) {
                            previewStatus.systemAudio = .denied
                        }
                        .buttonStyle(DesktopWebButtonStyle(.secondary))
                    }
                    Button(GrafL10n.format("onboarding.restart", ["app": applicationName])) {
                        if previewAllSteps {
                            previewStatus.systemAudio = .granted
                        } else {
                            onRestart()
                        }
                    }
                    .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                    .disabled(!previewAllSteps && !restartAvailable)
                    .keyboardShortcut(.defaultAction)
                    .accessibilityIdentifier(DesktopPermissionOnboardingAccessibilityIdentifier.restartButton)
                }
            } else {
                VStack(alignment: .leading, spacing: 4) {
                    Text(permStep == .microphone ? GrafL10n.tr("onboarding.wizard.micAccessTitle") : GrafL10n.tr("onboarding.wizard.systemAudioAccessTitle"))
                        .font(.system(size: DesktopDesignTokens.FontSize.headingSmall, weight: .semibold))
                    Text(permissionSubtitle(for: permStep, needsSettings: needsSettings))
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }

                if state == .restricted {
                    flatInfoRow(
                        icon: "lock",
                        title: DesktopPermissionOnboardingView.microphoneRestrictedDetail,
                        trailing: nil
                    )
                } else if isRequestingPermission && !previewAllSteps {
                    HStack(spacing: 10) {
                        ProgressView().controlSize(.small)
                        Text(isCheckingPermission ? GrafL10n.tr("onboarding.wizard.checkingAccess") : GrafL10n.tr("onboarding.wizard.clickAllowPrompt"))
                            .font(.system(size: DesktopDesignTokens.FontSize.helper))
                            .foregroundStyle(DesktopDesignTokens.muted)
                    }
                    .padding(12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                } else if needsSettings {
                    DesktopPermissionVisualGuideView(
                        step: permStep,
                        applicationName: applicationName,
                        sourceLabel: GrafL10n.tr("onboarding.visualGuide.fromHint")
                    )
                } else {
                    flatInfoRow(
                        icon: permStep == .microphone ? "mic" : "waveform",
                        title: permStep == .microphone
                            ? GrafL10n.tr("onboarding.wizard.micOnlyDuringRecording")
                            : GrafL10n.tr("onboarding.wizard.macOSScreenItemHint"),
                        trailing: permStep == .microphone ? GrafL10n.tr("onboarding.wizard.notRecordingNow") : nil
                    )
                }

                if let settingsError, !previewAllSteps {
                    Text(settingsError)
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.dangerText)
                }

                if needsSettings && permStep == .systemAudio && !previewAllSteps {
                    HStack(spacing: 12) {
                        Button(
                            showExtraPermissionHelp
                                ? GrafL10n.tr("onboarding.wizard.hideHint")
                                : GrafL10n.format("onboarding.wizard.appMissingFromList", ["app": applicationName])
                        ) {
                            showExtraPermissionHelp.toggle()
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        Spacer()
                        if recoverySuggested {
                            Button(GrafL10n.format("onboarding.restart", ["app": applicationName]), action: onRestart)
                                .buttonStyle(.plain)
                                .font(.system(size: DesktopDesignTokens.FontSize.helper, weight: .medium))
                                .foregroundStyle(DesktopDesignTokens.accent)
                                .disabled(!restartAvailable)
                        }
                    }

                    if showExtraPermissionHelp {
                        HStack(spacing: 8) {
                            Button(GrafL10n.tr("onboarding.retryRequest"), action: onRequestSystemAudio)
                                .buttonStyle(DesktopWebButtonStyle(.secondary))
                            Button(GrafL10n.tr("onboarding.wizard.revealInFinderShort")) {
                                NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
                            }
                            .buttonStyle(DesktopWebButtonStyle(.secondary))
                        }
                    }
                }

                permissionFooter(permStep: permStep, state: state, needsSettings: needsSettings)
            }
        }
    }

    @ViewBuilder
    private func permissionFooter(
        permStep: DesktopPermissionStep,
        state: CapturePermissionState,
        needsSettings: Bool
    ) -> some View {
        HStack(spacing: 10) {
            if state == .restricted {
                Button(GrafL10n.tr("common.understood"), action: onDefer)
                    .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
            } else if needsSettings {
                Button(GrafL10n.tr("onboarding.wizard.alreadyEnabled")) {
                    if previewAllSteps {
                        if permStep == .microphone {
                            previewStatus.microphone = .granted
                        } else {
                            previewStatus.systemAudio = .stale
                        }
                    } else {
                        onRefreshPermissions()
                    }
                }
                .buttonStyle(DesktopWebButtonStyle(.secondary))
                .disabled(!previewAllSteps && isRequestingPermission)

                Button(DesktopPermissionOnboardingView.openSettingsTitle) {
                    if previewAllSteps {
                        if permStep == .microphone {
                            previewStatus.microphone = .granted
                        } else {
                            previewStatus.systemAudio = .stale
                        }
                    } else if permStep == .microphone {
                        onOpenMicrophoneSettings()
                    } else {
                        onOpenSystemAudioSettings()
                    }
                }
                .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                .keyboardShortcut(.defaultAction)
                .disabled(!previewAllSteps && isRequestingPermission)
                .accessibilityIdentifier(
                    permStep == .microphone
                        ? DesktopPermissionOnboardingAccessibilityIdentifier.microphoneButton
                        : DesktopPermissionOnboardingAccessibilityIdentifier.systemAudioButton
                )
            } else {
                if previewAllSteps {
                    Button(GrafL10n.tr("onboarding.wizard.previewDeniedScenario")) {
                        if permStep == .microphone {
                            previewMicAttempted = true
                            previewStatus.microphone = .denied
                        } else {
                            previewSystemAudioAttempted = true
                            previewStatus.systemAudio = .denied
                        }
                    }
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                } else if permStep == .systemAudio {
                    Button(GrafL10n.tr("onboarding.wizard.laterShort"), action: onDefer)
                        .buttonStyle(DesktopWebButtonStyle(.secondary))
                }

                Button(permStep == .microphone ? GrafL10n.tr("onboarding.wizard.allowMicrophone") : GrafL10n.tr("onboarding.wizard.allowAccess")) {
                    if previewAllSteps {
                        if permStep == .microphone {
                            previewStatus.microphone = .granted
                        } else {
                            previewSystemAudioAttempted = true
                            previewStatus.systemAudio = .denied
                        }
                    } else if permStep == .microphone {
                        onRequestMicrophone()
                    } else {
                        onRequestSystemAudio()
                    }
                }
                .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                .keyboardShortcut(.defaultAction)
                .disabled(!previewAllSteps && isRequestingPermission)
                .accessibilityIdentifier(
                    permStep == .microphone
                        ? DesktopPermissionOnboardingAccessibilityIdentifier.microphoneButton
                        : DesktopPermissionOnboardingAccessibilityIdentifier.systemAudioButton
                )
            }
        }
    }

    private func flatInfoRow(icon: String, title: String, trailing: String?) -> some View {
        HStack(spacing: 10) {
            Image(systemName: icon)
                .font(.system(size: 14))
                .foregroundStyle(DesktopDesignTokens.muted)
            Text(title)
                .font(.system(size: DesktopDesignTokens.FontSize.helper))
                .foregroundStyle(DesktopDesignTokens.text)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            if let trailing {
                Text(trailing)
                    .font(.system(size: DesktopDesignTokens.FontSize.caption))
                    .foregroundStyle(DesktopDesignTokens.muted)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
        )
    }

    private func permissionSubtitle(for permStep: DesktopPermissionStep, needsSettings: Bool) -> String {
        if needsSettings {
            switch permStep {
            case .microphone:
                return GrafL10n.format("onboarding.wizard.micSettingsSubtitle", ["app": applicationName])
            case .systemAudio:
                return GrafL10n.format("onboarding.wizard.systemAudioSettingsSubtitle", ["app": applicationName])
            }
        }
        return permStep == .microphone
            ? GrafL10n.tr("onboarding.wizard.micPromptSubtitle")
            : GrafL10n.tr("onboarding.wizard.systemAudioPromptSubtitle")
    }

    // MARK: - Step 1C: Live Sound Check

    private var voiceHeard: Bool {
        previewAllSteps ? previewVoiceSimulated : soundTest.microphoneDetected
    }

    private var systemSoundReady: Bool {
        previewAllSteps ? previewSystemSoundSimulated : soundTest.systemAudioDetected
    }

    private var soundCheckSubstepView: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 4) {
                HStack(alignment: .firstTextBaseline) {
                    Text(GrafL10n.tr("onboarding.wizard.soundCheckTitle"))
                        .font(.system(size: DesktopDesignTokens.FontSize.headingSmall, weight: .semibold))
                    Spacer()
                    HStack(spacing: 4) {
                        if voiceHeard {
                            Image(systemName: "checkmark")
                                .font(.system(size: 11, weight: .semibold))
                        }
                        Text(voiceHeard ? GrafL10n.tr("onboarding.wizard.voiceHeard") : GrafL10n.tr("onboarding.wizard.sayAFewWords"))
                            .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    }
                    .foregroundStyle(voiceHeard ? DesktopDesignTokens.accent : DesktopDesignTokens.muted)
                }
                Text(GrafL10n.tr("onboarding.wizard.localCheckNoSave"))
                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    .foregroundStyle(DesktopDesignTokens.muted)
            }

            // Фирменная 7-полосная волна GRAF (фиолетовые полосы в спокойной рамке)
            HStack(spacing: 12) {
                Image(systemName: "mic")
                    .font(.system(size: 14))
                    .foregroundStyle(DesktopDesignTokens.muted)
                Text(
                    voiceHeard
                        ? GrafL10n.tr("onboarding.wizard.yourVoiceHeard")
                        : (previewAllSteps
                            ? GrafL10n.tr("onboarding.wizard.clickToTestWave")
                            : (soundTest.isMicrophoneListening
                                ? GrafL10n.tr("onboarding.wizard.sayTestingOneTwo")
                                : GrafL10n.tr("onboarding.wizard.tapToRetrySoundTest")))
                )
                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    .foregroundStyle(DesktopDesignTokens.text)
                Spacer()
                grafWaveformBars(level: previewAllSteps ? (previewVoiceSimulated ? 0.72 : 0.14) : soundTest.microphoneLevel, active: voiceHeard)
            }
            .padding(.horizontal, 14)
            .frame(height: 58)
            .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .stroke(voiceHeard ? DesktopDesignTokens.accentBorder : DesktopDesignTokens.lineSoft, lineWidth: 1)
            )
            .contentShape(Rectangle())
            .onTapGesture {
                if previewAllSteps {
                    previewVoiceSimulated.toggle()
                } else if !soundTest.isMicrophoneListening {
                    soundTest.startMicrophoneCheck()
                }
            }

            // Плоская группа контролов (1px рамка и разделитель)
            VStack(spacing: 0) {
                if microphoneInputs.count > 1 {
                    HStack {
                        Text(GrafL10n.tr("capture.microphoneTitle"))
                            .font(.system(size: DesktopDesignTokens.FontSize.helper))
                            .foregroundStyle(DesktopDesignTokens.muted)
                        Spacer()
                        Picker(GrafL10n.tr("capture.microphoneTitle"), selection: Binding(
                            get: { (previewAllSteps ? previewSelectedMicId : selectedMicrophoneDeviceId) ?? "__default__" },
                            set: { value in
                                let resolved = value == "__default__" ? nil : value
                                if previewAllSteps {
                                    previewSelectedMicId = resolved
                                } else {
                                    onSelectMicrophone(resolved)
                                }
                            }
                        )) {
                            Text(GrafL10n.tr("captureControl.macOSDefault")).tag("__default__")
                            ForEach(microphoneInputs, id: \.id) { device in
                                Text(device.displayName).tag(device.id)
                            }
                        }
                        .labelsHidden()
                        .frame(maxWidth: 230)
                    }
                    .padding(.horizontal, 14)
                    .frame(height: 44)

                    Rectangle()
                        .fill(DesktopDesignTokens.lineSoft)
                        .frame(height: 1)
                }

                HStack(spacing: 10) {
                    Image(systemName: "speaker.wave.2")
                        .font(.system(size: 13))
                        .foregroundStyle(DesktopDesignTokens.muted)
                    Text(GrafL10n.tr("onboarding.wizard.participantsAudio"))
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    Spacer()
                    if systemSoundReady {
                        Label(GrafL10n.tr("onboarding.wizard.working"), systemImage: "checkmark")
                            .font(.system(size: DesktopDesignTokens.FontSize.helper, weight: .medium))
                            .foregroundStyle(DesktopDesignTokens.accent)
                    } else {
                        Button(soundTest.isTestingSystemAudio ? GrafL10n.tr("onboarding.checkingAction") : GrafL10n.tr("onboarding.wizard.checkButton")) {
                            if previewAllSteps {
                                previewSystemSoundSimulated = true
                            } else {
                                Task { await soundTest.runSystemAudioCheck(authorizer: systemAudioAuthorizer) }
                            }
                        }
                        .buttonStyle(DesktopWebButtonStyle(.secondary))
                        .controlSize(.small)
                        .disabled(!previewAllSteps && soundTest.isTestingSystemAudio)
                    }
                }
                .padding(.horizontal, 14)
                .frame(height: 46)
            }
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
            )

            if let note = soundTest.statusNote, !systemSoundReady, !previewAllSteps {
                Text(note)
                    .font(.system(size: DesktopDesignTokens.FontSize.caption))
                    .foregroundStyle(DesktopDesignTokens.muted)
            }

            HStack(spacing: 10) {
                if previewAllSteps {
                    Button(GrafL10n.tr("onboarding.wizard.back")) {
                        previewStatus.systemAudio = .stale
                    }
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                }
                Button(GrafL10n.tr("onboarding.wizard.next")) {
                    soundTest.stopAll()
                    step = .workflow
                }
                .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                .keyboardShortcut(.defaultAction)
            }
            .padding(.top, 2)
        }
    }

    private func grafWaveformBars(level: Double, active: Bool) -> some View {
        let weights: [Double] = [0.38, 0.65, 0.92, 1.0, 0.80, 0.56, 0.35]
        let clamped = max(0.06, min(1.0, level))
        return HStack(spacing: 4) {
            ForEach(Array(weights.enumerated()), id: \.offset) { _, weight in
                let h = 6 + CGFloat(clamped * weight) * 26
                Capsule(style: .continuous)
                    .fill(DesktopDesignTokens.accent.opacity(active ? 1.0 : 0.45))
                    .frame(width: 4, height: h)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.10), value: clamped)
            }
        }
        .frame(height: 34)
        .accessibilityHidden(true)
    }

    // MARK: - Step 2: Auto-recording & Launch at Login

    private var workflowStepView: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text(GrafL10n.tr("onboarding.wizard.workflowTitle"))
                    .font(.system(size: DesktopDesignTokens.FontSize.headingSmall, weight: .semibold))
                Text(GrafL10n.tr("onboarding.wizard.workflowSubtitle"))
                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    .foregroundStyle(DesktopDesignTokens.muted)
            }

            VStack(spacing: 0) {
                ForEach(Array(DesktopOnboardingAutoRecordPreset.allCases.enumerated()), id: \.element) { index, preset in
                    let selected = preset == selectedPreset
                    Button {
                        selectedPreset = preset
                    } label: {
                        HStack(spacing: 12) {
                            VStack(alignment: .leading, spacing: 2) {
                                HStack(spacing: 8) {
                                    Text(preset.title)
                                        .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .medium))
                                        .foregroundStyle(DesktopDesignTokens.text)
                                    if let note = preset.badge {
                                        Text(note)
                                            .font(.system(size: DesktopDesignTokens.FontSize.caption))
                                            .foregroundStyle(DesktopDesignTokens.muted)
                                    }
                                }
                                Text(preset.detail)
                                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                                    .foregroundStyle(DesktopDesignTokens.muted)
                            }
                            Spacer()
                            if selected {
                                Image(systemName: "checkmark")
                                    .font(.system(size: 13, weight: .semibold))
                                    .foregroundStyle(DesktopDesignTokens.accent)
                            }
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 11)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            selected
                                ? DesktopDesignTokens.accentSurface
                                : (hoveredPreset == preset ? DesktopDesignTokens.surface2 : Color.clear)
                        )
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .onHover { isHovering in
                        if isHovering {
                            hoveredPreset = preset
                        } else if hoveredPreset == preset {
                            hoveredPreset = nil
                        }
                    }
                    .accessibilityAddTraits(selected ? .isSelected : [])

                    if index < DesktopOnboardingAutoRecordPreset.allCases.count - 1 {
                        Rectangle()
                            .fill(DesktopDesignTokens.lineSoft)
                            .frame(height: 1)
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
            )

            Toggle(isOn: $autoStartDesired) {
                Text(GrafL10n.tr("onboarding.wizard.launchAtLogin"))
                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    .foregroundStyle(DesktopDesignTokens.text)
            }
            .toggleStyle(.switch)
            .padding(.horizontal, 2)

            if let error = launchAtLogin.lastErrorMessage, !previewAllSteps {
                Text(error)
                    .font(.system(size: DesktopDesignTokens.FontSize.caption))
                    .foregroundStyle(DesktopDesignTokens.amber)
            }

            HStack(spacing: 10) {
                Button(GrafL10n.tr("onboarding.wizard.back")) {
                    step = .sound
                }
                .buttonStyle(DesktopWebButtonStyle(.secondary))

                Button(GrafL10n.tr("onboarding.wizard.next")) {
                    if !previewAllSteps {
                        onApplyAutoRecordPreset(selectedPreset)
                        if autoStartDesired != launchAtLogin.isEnabled {
                            launchAtLogin.setEnabled(autoStartDesired)
                        }
                    }
                    step = .calendar
                }
                .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                .keyboardShortcut(.defaultAction)
            }
        }
    }

    // MARK: - Step 3: Calendar & Finish

    private var calendarStepView: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text(hasConnectedCalendar && !previewAllSteps ? GrafL10n.tr("onboarding.wizard.allReady") : GrafL10n.tr("onboarding.wizard.connectCalendar"))
                    .font(.system(size: DesktopDesignTokens.FontSize.headingSmall, weight: .semibold))
                Text(
                    hasConnectedCalendar && !previewAllSteps
                        ? GrafL10n.tr("onboarding.wizard.calendarConnectedDetail")
                        : GrafL10n.tr("onboarding.wizard.calendarBenefitsDetail")
                )
                .font(.system(size: DesktopDesignTokens.FontSize.helper))
                .foregroundStyle(DesktopDesignTokens.muted)
            }

            if !hasConnectedCalendar || previewAllSteps {
                VStack(spacing: 0) {
                    calendarProviderRow(badge: GrafL10n.currentLocale == .en ? "Y" : "Я", name: GrafL10n.tr("onboarding.wizard.yandexCalendar"))
                    Rectangle()
                        .fill(DesktopDesignTokens.lineSoft)
                        .frame(height: 1)
                    calendarProviderRow(badge: "G", name: GrafL10n.tr("onboarding.wizard.googleCalendar"))
                }
                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
                )
            }

            Text(GrafL10n.tr("onboarding.wizard.trialActiveNote"))
                .font(.system(size: DesktopDesignTokens.FontSize.caption))
                .foregroundStyle(DesktopDesignTokens.muted)

            HStack(spacing: 10) {
                Button(GrafL10n.tr("onboarding.wizard.back")) {
                    step = .workflow
                }
                .buttonStyle(DesktopWebButtonStyle(.secondary))

                Button(GrafL10n.tr("onboarding.wizard.openDemo")) {
                    if previewAllSteps {
                        onDefer()
                    } else {
                        onOpenDemoMeeting()
                    }
                }
                .buttonStyle(DesktopWebButtonStyle(.secondary))

                Button(GrafL10n.tr("onboarding.wizard.startWorking")) {
                    if previewAllSteps {
                        onDefer()
                    } else {
                        onFinish()
                    }
                }
                .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                .keyboardShortcut(.defaultAction)
            }
        }
    }

    private func calendarProviderRow(badge: String, name: String) -> some View {
        HStack(spacing: 10) {
            Text(badge)
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(DesktopDesignTokens.text)
                .frame(width: 24, height: 24)
                .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            Text(name)
                .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .medium))
            Spacer()
            Button(GrafL10n.tr("onboarding.wizard.connectButton")) {
                if previewAllSteps {
                    onDefer()
                } else {
                    onOpenCalendarSettings()
                }
            }
            .buttonStyle(DesktopWebButtonStyle(.secondary))
            .controlSize(.small)
        }
        .padding(.horizontal, 14)
        .frame(height: 48)
    }

    private func syncMicrophoneAutoTest() {
        if step == .sound && activePermissionStatus.isReady && !previewAllSteps {
            if !soundTest.isMicrophoneListening {
                soundTest.startMicrophoneCheck()
            }
        } else {
            soundTest.stopMicrophoneCheck()
        }
    }
}
