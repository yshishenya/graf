import Foundation
import TwoBrainRecShared

public struct RecordingBlockerPresentation: Equatable, Sendable {
    public enum Kind: String, Equatable, Sendable {
        case permission
        case storage
        case capture
        case policy
        case indicator
        case source
        case alreadyRecording
        case notice
        case unknown
    }

    public let kind: Kind
    public let message: String

    public init(kind: Kind, message: String) {
        self.kind = kind
        self.message = message
    }

    public var title: String {
        switch kind {
        case .permission:
            return GrafL10n.tr("blocker.permission")
        case .storage:
            return GrafL10n.tr("blocker.storage")
        case .capture:
            return GrafL10n.tr("blocker.capture")
        case .policy:
            return GrafL10n.tr("blocker.policy")
        case .indicator:
            return GrafL10n.tr("blocker.indicator")
        case .source:
            return GrafL10n.tr("blocker.source")
        case .alreadyRecording:
            return GrafL10n.tr("blocker.alreadyRecording")
        case .notice:
            return ""
        case .unknown:
            return GrafL10n.tr("blocker.unknown")
        }
    }

    public var systemImage: String {
        switch kind {
        case .permission:
            return "lock.trianglebadge.exclamationmark"
        case .storage:
            return "externaldrive.badge.exclamationmark"
        case .capture:
            return "exclamationmark.triangle.fill"
        case .policy:
            return "hand.raised"
        case .indicator:
            return "eye.slash"
        case .source:
            return "mic.badge.xmark"
        case .alreadyRecording:
            return "record.circle"
        case .notice:
            return "info.circle.fill"
        case .unknown:
            return "exclamationmark.triangle.fill"
        }
    }

    public var tone: StatusTone {
        switch kind {
        case .alreadyRecording:
            return .muted
        case .permission, .storage, .capture, .policy, .indicator, .source, .notice, .unknown:
            return .warning
        }
    }

    public var isActionable: Bool {
        kind != .alreadyRecording
    }
}
