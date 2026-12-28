import Foundation
import TwoBrainRecShared

public struct LocalRecordingPresentation: Equatable, Sendable {
    public enum Status: String, Equatable, Sendable {
        case active
        case saved
        case degraded
        case blocked
        case failed
    }

    public let status: Status
    public let title: String
    public let detail: String?
    public let systemImage: String
    public let tone: StatusTone
    public let requiresAttention: Bool

    public init(
        status: Status,
        title: String,
        detail: String? = nil,
        systemImage: String,
        tone: StatusTone,
        requiresAttention: Bool
    ) {
        self.status = status
        self.title = title
        self.detail = detail
        self.systemImage = systemImage
        self.tone = tone
        self.requiresAttention = requiresAttention
    }

    public static func from(
        _ status: LocalRecordingSessionStatus,
        partialContinuity: Bool = false
    ) -> LocalRecordingPresentation {
        switch status {
        case .active:
            return .init(
                status: .active,
                title: GrafL10n.tr("captureStatus.active"),
                systemImage: "waveform.path.badge.plus",
                tone: .muted,
                requiresAttention: false
            )
        case .saved:
            return .init(
                status: .saved,
                title: GrafL10n.tr("localRecording.savedTitle"),
                systemImage: "checkmark.circle",
                tone: .success,
                requiresAttention: false
            )
        case .degraded:
            return .init(
                status: .degraded,
                title: GrafL10n.tr("localRecording.degradedTitle"),
                detail: partialContinuity
                    ? GrafL10n.tr("localRecording.degradedPartial")
                    : GrafL10n.tr("localRecording.degradedChecks"),
                systemImage: "exclamationmark.triangle.fill",
                tone: .warning,
                requiresAttention: true
            )
        case .blocked:
            return .init(
                status: .blocked,
                title: GrafL10n.tr("localRecording.blockedTitle"),
                detail: GrafL10n.tr("localRecording.blockedDetail"),
                systemImage: "lock.trianglebadge.exclamationmark",
                tone: .warning,
                requiresAttention: true
            )
        case .failed:
            return .init(
                status: .failed,
                title: GrafL10n.tr("localRecording.failedTitle"),
                detail: GrafL10n.tr("localRecording.failedDetail"),
                systemImage: "exclamationmark.triangle.fill",
                tone: .danger,
                requiresAttention: true
            )
        }
    }

    public static func active(paused: Bool) -> LocalRecordingPresentation {
        paused
            ? .init(
                status: .active,
                title: GrafL10n.tr("captureStatus.paused"),
                detail: SystemAudioStatusLabels.localRecordingPausedStatus,
                systemImage: "mic.slash",
                tone: .warning,
                requiresAttention: false
            )
            : .init(
                status: .active,
                title: GrafL10n.tr("captureStatus.active"),
                systemImage: "waveform.path.badge.plus",
                tone: .muted,
                requiresAttention: false
            )
    }
}
