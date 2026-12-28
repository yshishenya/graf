import Foundation
import TwoBrainRecShared

public struct DesktopCalendarResolveCommand: Equatable, Sendable {
    public let localRecordingId: String
    public let recordingStartedAt: Date
    public let decisionIntent: DesktopCalendarMatchDecisionIntent
    public let eventId: String?
}

public enum DesktopCalendarResolvePolicy {
    public static func commandAfterCaptureStarted(
        localRecordingActive: Bool,
        localRecordingId: String,
        recordingStartedAt: Date,
        decisionIntent: DesktopCalendarMatchDecisionIntent,
        eventId: String?
    ) -> DesktopCalendarResolveCommand? {
        guard localRecordingActive, !localRecordingId.isEmpty else { return nil }
        return DesktopCalendarResolveCommand(
            localRecordingId: localRecordingId,
            recordingStartedAt: recordingStartedAt,
            decisionIntent: decisionIntent,
            eventId: eventId
        )
    }

    public static func shouldProcessQueuedRecording(queueHasRecording: Bool) -> Bool {
        queueHasRecording
    }
}
