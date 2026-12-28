import Foundation
import TwoBrainRecShared

public enum StatusTone: String, Equatable, Sendable {
    case neutral
    case success
    case warning
    case danger
    case muted
    /// Запись идет. Единое правило цвета индикатора записи: красный — идет
    /// запись или сбой, желтый — запись с ограничением или без микрофона,
    /// зеленый — только «готово» и «сохранено», серый — записи нет.
    case recording
}

public enum CaptureStatusKind: String, Equatable, Sendable {
    case idle
    case detecting
    case starting
    case active
    case paused
    case degraded
    case stopping
    case stopped
    case failed
}

public struct CaptureStatusPresentation: Equatable, Sendable {
    public let kind: CaptureStatusKind
    public let title: String
    public let detail: String?
    public let systemImage: String
    public let tone: StatusTone

    public init(
        kind: CaptureStatusKind,
        title: String,
        detail: String? = nil,
        systemImage: String,
        tone: StatusTone
    ) {
        self.kind = kind
        self.title = title
        self.detail = detail
        self.systemImage = systemImage
        self.tone = tone
    }

    public static func title(for kind: CaptureStatusKind) -> String {
        switch kind {
        case .idle:
            return GrafL10n.tr("captureStatus.idle")
        case .detecting:
            return GrafL10n.tr("captureStatus.detecting")
        case .starting:
            return GrafL10n.tr("captureStatus.starting")
        case .active:
            return GrafL10n.tr("captureStatus.active")
        case .paused:
            return GrafL10n.tr("captureStatus.paused")
        case .degraded:
            return GrafL10n.tr("captureStatus.degraded")
        case .stopping:
            return GrafL10n.tr("captureStatus.stopping")
        case .stopped:
            return SystemAudioStatusLabels.recordingStopped
        case .failed:
            return GrafL10n.tr("captureStatus.failed")
        }
    }

    public static func resolve(session: CaptureSession?) -> CaptureStatusPresentation {
        guard let session else {
            return .init(
                kind: .idle,
                title: title(for: .idle),
                systemImage: "record.circle",
                tone: .muted
            )
        }
        switch session.state {
        case .idle, .ready:
            return .init(kind: .idle, title: title(for: .idle), systemImage: "record.circle", tone: .muted)
        case .detecting:
            return .init(kind: .detecting, title: title(for: .detecting), systemImage: "clock", tone: .muted)
        case .starting:
            return .init(
                kind: .starting,
                title: title(for: .starting),
                systemImage: "clock",
                tone: .neutral
            )
        case .active:
            return .init(
                kind: .active,
                title: title(for: .active),
                systemImage: "dot.radiowaves.left.and.right",
                tone: .recording
            )
        case .paused:
            return .init(
                kind: .paused,
                title: title(for: .paused),
                systemImage: "mic.slash",
                tone: .warning
            )
        case .degraded:
            return .init(
                kind: .degraded,
                title: title(for: .degraded),
                systemImage: "exclamationmark.triangle.fill",
                tone: .warning
            )
        case .stopping:
            return .init(
                kind: .stopping,
                title: title(for: .stopping),
                systemImage: "stop.circle",
                tone: .warning
            )
        case .stopped, .finalized:
            return .init(
                kind: .stopped,
                title: title(for: .stopped),
                systemImage: "stop.circle",
                tone: .muted
            )
        case .failed:
            return .init(
                kind: .failed,
                title: title(for: .failed),
                systemImage: "xmark.octagon.fill",
                tone: .danger
            )
        }
    }

    /// Значок состояния записи для плашки, рейки и заголовка окна. Берется из
    /// описания состояния. Единственное намеренное отличие: если индикатор
    /// скрыт у еще не остановленной записи, во всех трех местах показан
    /// перечеркнутый глаз (цвет в этом случае тоже серый).
    public static func indicatorSystemImage(for session: CaptureSession?) -> String {
        if let session,
           session.state != .stopped, session.state != .finalized,
           session.visibleIndicatorState == .hidden {
            return "eye.slash"
        }
        return resolve(session: session).systemImage
    }

    public static func showsStopButton(for session: CaptureSession) -> Bool {
        switch session.state {
        case .starting, .active, .paused, .degraded, .stopping:
            return true
        case .idle, .detecting, .ready, .stopped, .failed, .finalized:
            return false
        }
    }
}
