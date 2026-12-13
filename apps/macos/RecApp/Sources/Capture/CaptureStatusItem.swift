import SwiftUI
import TwoBrainRecShared

public struct CaptureStatusItem: View {
    @Environment(\.desktopNotificationCard) private var notificationCard
    private let session: CaptureSession?
    private let stopDisabled: Bool
    private let pauseDisabled: Bool
    private let onStop: () -> Void
    private let onPause: () -> Void
    private let onResume: () -> Void

    public init(
        session: CaptureSession?,
        stopDisabled: Bool = false,
        pauseDisabled: Bool = false,
        onStop: @escaping () -> Void,
        onPause: @escaping () -> Void = {},
        onResume: @escaping () -> Void = {}
    ) {
        self.session = session
        self.stopDisabled = stopDisabled
        self.pauseDisabled = pauseDisabled
        self.onStop = onStop
        self.onPause = onPause
        self.onResume = onResume
    }

    public var body: some View {
        if let session {
            statusSurface(for: session)
        } else {
            EmptyView()
        }
    }

    @MainActor
    @ViewBuilder
    private func statusSurface(for session: CaptureSession) -> some View {
        let canStop = Self.shouldEnableStopButton(for: session, stopDisabled: stopDisabled)
        let showsStopAction = Self.showsStopAction(for: session)

        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: iconName(for: session))
                    .foregroundStyle(Self.indicatorColor(for: session))
                Text(Self.statusLabel(for: session))
                    .font(.caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel(Self.accessibilityLabel(for: session))
            .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.statusSurface)
            .accessibilityRemoveTraits(.isSelected)

            if showsStopAction {
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    if ShortRecordingHint.isShown(for: session, now: context.date) {
                        Text(ShortRecordingHint.text)
                            .font(.caption)
                            .foregroundStyle(DesktopDesignTokens.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.shortRecordingHint)
                    }
                }
            }

            if showsStopAction {
                VStack(spacing: 8) {
                    if Self.showsPauseButton(for: session) {
                        Button(action: onPause) {
                            Label(SystemAudioStatusLabels.pauseButtonTitle, systemImage: "mic.slash")
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(DesktopWebButtonStyle(.secondary))
                        .frame(maxWidth: .infinity, minHeight: DesktopMeetingShellChrome.controlHeight)
                        .disabled(!Self.shouldEnablePauseButton(for: session, pauseDisabled: pauseDisabled))
                        .accessibilityLabel(SystemAudioStatusLabels.pauseButtonAccessibilityLabel)
                        .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.pauseButton)
                        .help(SystemAudioStatusLabels.pauseButtonAccessibilityLabel)
                    }

                    if Self.showsResumeButton(for: session) {
                        Button(action: onResume) {
                            Label(SystemAudioStatusLabels.resumeButtonTitle, systemImage: "mic")
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(DesktopWebButtonStyle(.secondary))
                        .frame(maxWidth: .infinity, minHeight: DesktopMeetingShellChrome.controlHeight)
                        .disabled(!Self.shouldEnableResumeButton(for: session, pauseDisabled: pauseDisabled))
                        .accessibilityLabel(SystemAudioStatusLabels.resumeButtonAccessibilityLabel)
                        .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.resumeButton)
                        .help(SystemAudioStatusLabels.resumeButtonAccessibilityLabel)
                    }

                    Button(action: onStop) {
                        Label(SystemAudioStatusLabels.stopButtonTitle, systemImage: "stop.fill")
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(DesktopWebButtonStyle(.destructive))
                    .frame(maxWidth: .infinity, minHeight: DesktopMeetingShellChrome.controlHeight)
                    .disabled(!canStop || stopDisabled)
                    .accessibilityLabel(SystemAudioStatusLabels.stopButtonAccessibilityLabel)
                    .accessibilityIdentifier(SystemAudioAccessibilityIdentifier.stopButton)
                    .help(SystemAudioStatusLabels.stopButtonAccessibilityLabel)
                }
                .frame(maxWidth: .infinity)
            }
        }
        .padding(8)
        .accessibilityElement(children: .contain)
        .background(
            RoundedRectangle(cornerRadius: 8)
                .fill(.thickMaterial)
        )
        .opacity(statusOpacity(for: session))
        .background {
            if Self.showsStopButton(for: session) {
                DesktopNotificationProtectedRegion(card: notificationCard).allowsHitTesting(false)
            }
        }
    }

    private func iconName(for session: CaptureSession) -> String {
        if session.state == .stopped || session.state == .finalized {
            return "stop.circle"
        }
        return iconName(for: session.visibleIndicatorState)
    }

    private func iconName(for state: VisibleIndicatorState) -> String {
        switch state {
        case .ready:
            return "record.circle"
        case .active:
            return "dot.radiowaves.left.and.right"
        case .paused:
            return "mic.slash"
        case .degraded:
            return "exclamationmark.triangle.fill"
        case .error:
            return "xmark.octagon.fill"
        case .hidden:
            return "eye.slash"
        }
    }

    /// Единый цвет индикатора записи для плашки, рейки и заголовка окна:
    /// красный — идет запись или сбой, желтый — ограничение или микрофон
    /// выключен, серый — записи нет. Цвет берется из тона состояния.
    public static func indicatorColor(for session: CaptureSession) -> Color {
        if session.state == .stopped || session.state == .finalized || session.visibleIndicatorState == .hidden {
            return DesktopDesignTokens.muted
        }
        let tone = CaptureStatusPresentation.resolve(session: session).tone
        if tone == .neutral { return DesktopMeetingShellChrome.shellAccentColor }
        return CaptureControlView.color(for: tone)
    }

    private func statusOpacity(for session: CaptureSession) -> Double {
        if session.state == .stopped || session.state == .finalized {
            return 1
        }
        return session.visibleIndicatorState == .hidden ? 0.6 : 1
    }

    public static func statusLabel(for session: CaptureSession) -> String {
        CaptureStatusPresentation.resolve(session: session).title
    }

    // ponytail: attribution stays bounded to approved session evidence; per-process audio attribution needs a separate capture contract.
    public static func sourceDisplayName(for session: CaptureSession) -> String? {
        guard showsSource(for: session) else { return nil }
        guard let rawSource = session.triggerEvidence["sourceDisplayName"]?
            .trimmingCharacters(in: .whitespacesAndNewlines),
              !rawSource.isEmpty
        else {
            return SystemAudioStatusLabels.recordingSourceUnknown
        }

        if rawSource.compare(
            "Current display/system audio",
            options: [.caseInsensitive, .diacriticInsensitive]
        ) == .orderedSame {
            return SystemAudioStatusLabels.recordingSourceSystemAudio
        }
        return rawSource
    }

    public static func sourceIndicatorLabel(for session: CaptureSession) -> String? {
        guard let source = sourceDisplayName(for: session) else { return nil }
        if source == SystemAudioStatusLabels.recordingSourceSystemAudio ||
            source == SystemAudioStatusLabels.recordingSourceUnknown {
            return source
        }
        return "\(SystemAudioStatusLabels.recordingSourceTitle) · \(source)"
    }

    public static func sourceAccessibilityLabel(for session: CaptureSession) -> String? {
        guard let source = sourceDisplayName(for: session) else { return nil }
        return SystemAudioStatusLabels.recordingSourceAccessibilityLabel(source)
    }

    public static func showsSource(for session: CaptureSession) -> Bool {
        switch session.state {
        case .detecting, .ready, .starting, .active, .paused, .degraded, .stopping:
            return true
        case .idle, .stopped, .failed, .finalized:
            return false
        }
    }

    public nonisolated static func showsStopButton(for session: CaptureSession) -> Bool {
        CaptureStatusPresentation.showsStopButton(for: session)
    }

    public static func showsStopAction(for session: CaptureSession) -> Bool {
        showsStopButton(for: session) && session.state != .stopping
    }

    public static func shouldEnableStopButton(
        for session: CaptureSession,
        stopDisabled: Bool
    ) -> Bool {
        showsStopAction(for: session) && session.stopActionAvailable && !stopDisabled
    }

    public static func showsPauseButton(for session: CaptureSession) -> Bool {
        session.state == .active
    }

    public static func showsResumeButton(for session: CaptureSession) -> Bool {
        session.state == .paused
    }

    public static func shouldEnablePauseButton(
        for session: CaptureSession,
        pauseDisabled: Bool
    ) -> Bool {
        showsPauseButton(for: session) && session.stopActionAvailable && !pauseDisabled
    }

    public static func shouldEnableResumeButton(
        for session: CaptureSession,
        pauseDisabled: Bool
    ) -> Bool {
        showsResumeButton(for: session) && session.stopActionAvailable && !pauseDisabled
    }

    public static func accessibilityLabel(for session: CaptureSession) -> String {
        let prefix = statusLabel(for: session)
        if showsStopAction(for: session), session.stopActionAvailable {
            return "\(prefix). Кнопка остановки доступна."
        }
        if session.state == .stopping {
            return "\(prefix) Запись завершается."
        }
        if session.state == .idle || session.state == .detecting || session.state == .ready {
            return "\(prefix). Активной записи нет."
        }
        return prefix
    }
}
