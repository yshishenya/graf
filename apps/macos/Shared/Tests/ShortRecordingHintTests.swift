import XCTest
import TwoBrainRecShared
@testable import TwoBrainRecAppCore

/// Д4 из ревью интерфейса 2026-12-12: человек узнает о пороге 30 секунд до остановки.
final class ShortRecordingHintTests: XCTestCase {
    private let start = Date(timeIntervalSince1970: 10_000)

    func testThresholdIsTheSameValueTheStorageRuleUses() {
        XCTAssertEqual(ShortRecordingHint.thresholdSeconds, 30)
        XCTAssertEqual(LocalRecordingManifest.shortRecordingThresholdSeconds, 30)
        // Прежнее значение правила хранения: 30 секунд по 48 000 кадров.
        XCTAssertEqual(LocalRecordingManifest.shortRecordingThresholdFrames, 1_440_000)
        XCTAssertEqual(ShortRecordingHint.text, "Запись короче 30 секунд не сохраняется.")
    }

    func testHintIsShownOnlyWhileRecordingIsStillShort() {
        let session = Self.session(.active, startedAt: start)
        XCTAssertTrue(ShortRecordingHint.isShown(for: session, now: start))
        XCTAssertTrue(ShortRecordingHint.isShown(for: session, now: start.addingTimeInterval(29)))
        // Запас на задержку запуска: подсказка не пропадает ровно в 30-ю секунду.
        XCTAssertTrue(ShortRecordingHint.isShown(for: session, now: start.addingTimeInterval(31)))
        XCTAssertFalse(ShortRecordingHint.isShown(for: session, now: start.addingTimeInterval(33)))
        XCTAssertFalse(ShortRecordingHint.isShown(for: session, now: start.addingTimeInterval(600)))
    }

    func testHintFollowsRunningStatesOnly() {
        for state in [CaptureSessionState.active, .paused, .degraded] {
            XCTAssertTrue(ShortRecordingHint.isShown(for: Self.session(state, startedAt: start), now: start), "\(state)")
        }
        for state in [CaptureSessionState.idle, .detecting, .ready, .starting, .stopping, .stopped, .failed, .finalized] {
            XCTAssertFalse(ShortRecordingHint.isShown(for: Self.session(state, startedAt: start), now: start), "\(state)")
        }
    }

    func testHintIsShownWhenStartTimeIsNotKnownYet() {
        XCTAssertTrue(ShortRecordingHint.isShown(for: Self.session(.active, startedAt: nil), now: start))
    }

    private static func session(_ state: CaptureSessionState, startedAt: Date?) -> CaptureSession {
        CaptureSession(
            id: "hint-\(state.rawValue)",
            mode: .audioRecording,
            state: state,
            sourceAppEligibility: .eligible,
            policySnapshotRef: "policy",
            triggerEvidence: [:],
            visibleIndicatorState: .active,
            stopActionAvailable: true,
            bufferSummaryId: nil,
            startedAt: startedAt,
            stoppedAt: nil
        )
    }
}
