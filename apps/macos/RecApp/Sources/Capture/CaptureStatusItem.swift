import SwiftUI
import TwoBrainRecShared

public enum CaptureStatusItem {
    /// Единый значок индикатора записи для заголовка окна и панели меню.
    /// Берется из `CaptureStatusPresentation`, как подпись и цвет.
    public static func indicatorSystemImage(for session: CaptureSession?) -> String {
        CaptureStatusPresentation.indicatorSystemImage(for: session)
    }

    /// Единый цвет индикатора записи: красный — идет запись или сбой,
    /// желтый — ограничение или микрофон выключен, серый — записи нет.
    @MainActor
    public static func indicatorColor(for session: CaptureSession) -> Color {
        if session.state == .stopped || session.state == .finalized || session.visibleIndicatorState == .hidden {
            return DesktopDesignTokens.muted
        }
        let tone = CaptureStatusPresentation.resolve(session: session).tone
        if tone == .neutral { return DesktopMeetingShellChrome.shellAccentColor }
        return CaptureControlView.color(for: tone)
    }

    public static func statusLabel(for session: CaptureSession) -> String {
        CaptureStatusPresentation.resolve(session: session).title
    }

    // Attribution stays bounded to approved session evidence; per-process audio attribution needs a separate capture contract.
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
            return GrafL10n.format("captureStatus.a11y.stopAvailable", ["prefix": prefix])
        }
        if session.state == .stopping {
            return GrafL10n.format("captureStatus.a11y.stopping", ["prefix": prefix])
        }
        if session.state == .idle || session.state == .detecting || session.state == .ready {
            return GrafL10n.format("captureStatus.a11y.noActive", ["prefix": prefix])
        }
        return prefix
    }
}
