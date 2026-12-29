import Foundation
import Combine
import TwoBrainRecShared

/// Время записи: «м:сс» до часа, «ч:мм:сс» после. Одно правило для панели и меню-бара.
public enum RecordingElapsedFormat {
    public static func text(seconds: Int) -> String {
        let total = max(0, seconds)
        let hours = total / 3600
        let minutes = (total % 3600) / 60
        let rest = total % 60
        if hours > 0 {
            return String(format: "%d:%02d:%02d", hours, minutes, rest)
        }
        return String(format: "%d:%02d", minutes, rest)
    }
}

public enum DesktopControlAction: Equatable { case start, pause, resume, stop; case localRecording(String) }

public struct DesktopControlSnapshot: Equatable {
    public var session: CaptureSession?
    public var transitioning = false
    public var stopping = false
    public var blocker: String?
    public var storageWarning: String?
    public var uploadItems: [DesktopUploadQueueItem] = []
    public var microphoneMuteScope: MicrophoneMuteScope = .none
    public var globalHotkeyLabel: String?
    public var pillNotice: FloatingPillNotice?
    public init() {}
    public var active: Bool { stopping || session.map { CaptureStatusItem.showsStopButton(for: $0) } == true }
}

@MainActor
public final class DesktopControlModel: ObservableObject {
    public static let shared = DesktopControlModel()
    @Published public private(set) var snapshot = DesktopControlSnapshot()
    @Published public private(set) var selectedRecordingSessionID: String?
    @Published public private(set) var recordingNavigationRequest = 0
    public func showRecording(_ sessionID: String?) {
        selectedRecordingSessionID = sessionID
        recordingNavigationRequest += 1
    }
    public func clearSelectedRecording() {
        if selectedRecordingSessionID != nil {
            selectedRecordingSessionID = nil
        }
    }
    public var onAction: ((DesktopControlAction) -> Void)?
    public init() {}
    public func update(_ value: DesktopControlSnapshot) { snapshot = value }
    public func elapsed(now: Date = Date()) -> String {
        guard let start = snapshot.session?.startedAt else { return RecordingElapsedFormat.text(seconds: 0) }
        let end = snapshot.session?.stoppedAt ?? now
        return RecordingElapsedFormat.text(seconds: Int(end.timeIntervalSince(start)))
    }
    @discardableResult
    public func send(_ action: DesktopControlAction) -> Bool {
        guard let onAction else { return false }
        onAction(action)
        return true
    }
}
