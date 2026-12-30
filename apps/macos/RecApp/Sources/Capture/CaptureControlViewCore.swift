import Combine
import SwiftUI
import TwoBrainRecShared

@MainActor
public final class RecordingMetersModel: ObservableObject {
    @Published public var levels: LiveRecordingLevels = .inactive

    public init() {}
}

@MainActor
public enum CaptureControlView {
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
    /// Постоянное «все готово» только занимает место.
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

}

/// Изолированный наблюдатель уровней для верхней капсулы записи:
/// обновление каждые 200 мс перерисовывает только 4 полоски, а не все окно и кабинет.
struct CompactLiveMetersObservedView: View {
    @ObservedObject var meters: RecordingMetersModel
    let microphoneMuted: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let levels = meters.levels
        if CaptureControlView.shouldShowMeters(for: levels) {
            let now = Date()
            let micLive = !microphoneMuted && levels.microphoneIsLive(
                now: now,
                staleAfter: SystemAudioStatusLabels.recordingMeterFreshnessWindowSeconds
            )
            let incomingLive = levels.incomingIsLive(
                now: now,
                staleAfter: SystemAudioStatusLabels.recordingMeterFreshnessWindowSeconds
            )
            let combinedLevel = max(microphoneMuted ? 0 : levels.microphoneLevel, levels.incomingLevel)
            let anyLive = micLive || incomingLive
            HStack(alignment: .center, spacing: 2) {
                ForEach(0..<4, id: \.self) { index in
                    RoundedRectangle(cornerRadius: 1, style: .continuous)
                        .fill(barColor(isLive: anyLive, warning: !incomingLive && !micLive))
                        .frame(width: 2.5, height: barHeight(index: index, level: combinedLevel, isLive: anyLive))
                }
            }
            .frame(width: 16, height: 14, alignment: .center)
            .animation(reduceMotion ? nil : .linear(duration: 0.08), value: combinedLevel)
            .accessibilityHidden(true)
        }
    }

    private func barHeight(index: Int, level: Double, isLive: Bool) -> CGFloat {
        guard isLive else { return 3 }
        let scaled = min(1, pow(max(level, 0) * 7, 0.72))
        let pattern: [CGFloat] = [0.55, 1.0, 0.8, 0.45]
        return max(3, min(13, 3 + CGFloat(scaled) * 10 * pattern[index % pattern.count]))
    }

    private func barColor(isLive: Bool, warning: Bool) -> Color {
        if isLive { return DesktopDesignTokens.green }
        return warning ? DesktopDesignTokens.muted.opacity(0.55) : DesktopDesignTokens.muted.opacity(0.35)
    }
}

struct LiveRecordingMetersObservedView: View {
    @ObservedObject var meters: RecordingMetersModel
    var microphoneMuted: Bool = false

    var body: some View {
        if CaptureControlView.shouldShowMeters(for: meters.levels) {
            LiveRecordingMetersView(recordingLevels: meters.levels, microphoneMuted: microphoneMuted)
        }
    }
}

struct LiveRecordingMetersView: View {
    let recordingLevels: LiveRecordingLevels
    var microphoneMuted: Bool = false
    private var now: Date { Date() }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(SystemAudioStatusLabels.captureAudioTitle)
                        .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .semibold))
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

            VStack(alignment: .leading, spacing: 10) {
                meterRow(
                    title: SystemAudioStatusLabels.microphoneTitle,
                    detail: microphoneDetail,
                    icon: microphoneMuted ? "mic.slash.fill" : "mic.fill",
                    level: microphoneMuted ? 0 : microphoneLevel,
                    isLive: !microphoneMuted && microphoneIsLive,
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
        if microphoneMuted {
            return GrafL10n.tr("captureStatus.paused")
        }
        return SystemAudioStatusLabels.microphoneDetail(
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
        !microphoneMuted && recordingLevels.isRecording && !microphoneIsLive
    }

    private func meterRow(
        title: String,
        detail: String,
        icon: String,
        level: Double,
        isLive: Bool,
        warning: Bool
    ) -> some View {
        HStack(spacing: 10) {
            Image(systemName: icon)
                .foregroundStyle(warning ? DesktopDesignTokens.amber : (isLive ? DesktopDesignTokens.green : DesktopDesignTokens.muted))
                .frame(width: 18)

            VStack(alignment: .leading, spacing: 4) {
                HStack(alignment: .center, spacing: 8) {
                    Text(title)
                        .font(.caption.weight(.medium))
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
                    .font(.caption2)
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
                    .frame(width: 5, height: height(for: index))
            }
        }
        .frame(width: 77, height: 18, alignment: .bottom)
        .animation(reduceMotion ? nil : .linear(duration: 0.05), value: level)
        .animation(reduceMotion ? nil : .linear(duration: 0.05), value: isLive)
        .accessibilityHidden(true)
    }

    private func height(for index: Int) -> CGFloat {
        let base = CGFloat(3 + (index % 3))
        guard isLive else { return base }
        let displayLevel = min(1, pow(max(level, 0) * 7, 0.72))
        let activeBars = max(1, Int((displayLevel * Double(bars)).rounded(.up)))
        guard index < activeBars else { return base }
        let shape = CGFloat([0.42, 0.7, 1.0, 0.56, 0.84][index % 5])
        return 5 + CGFloat(displayLevel) * 13 * shape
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
