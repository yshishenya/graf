import SwiftUI
import XCTest
import TwoBrainRecShared
@testable import TwoBrainRecAppCore

/// Д1 и У1 из ревью интерфейса 2026-12-12: один цвет и один набор подписей
/// состояния записи для плашки, рейки, заголовка окна и меню.
@MainActor
final class RecordingIndicatorColorTests: XCTestCase {
    func testRecordingIsRedLimitedAndMicrophoneOffAreAmberErrorIsRed() {
        XCTAssertEqual(CaptureStatusItem.indicatorColor(for: Self.session(.active)), DesktopDesignTokens.red)
        XCTAssertEqual(CaptureStatusItem.indicatorColor(for: Self.session(.degraded)), DesktopDesignTokens.amber)
        XCTAssertEqual(CaptureStatusItem.indicatorColor(for: Self.session(.paused)), DesktopDesignTokens.amber)
        XCTAssertEqual(CaptureStatusItem.indicatorColor(for: Self.session(.failed)), DesktopDesignTokens.red)
    }

    func testStoppedAndHiddenIndicatorAreNeutralAndGreenIsNeverUsedForRecording() {
        XCTAssertEqual(CaptureStatusItem.indicatorColor(for: Self.session(.stopped)), DesktopDesignTokens.muted)
        XCTAssertEqual(CaptureStatusItem.indicatorColor(for: Self.session(.finalized)), DesktopDesignTokens.muted)
        XCTAssertEqual(
            CaptureStatusItem.indicatorColor(for: Self.session(.active, indicator: .hidden)),
            DesktopDesignTokens.muted
        )
        for state in [CaptureSessionState.starting, .active, .paused, .degraded, .stopping, .failed] {
            XCTAssertNotEqual(CaptureStatusItem.indicatorColor(for: Self.session(state)), DesktopDesignTokens.green, "\(state)")
        }
    }

    func testStartingKeepsTheNeutralAccentUntilAudioFlows() {
        XCTAssertEqual(
            CaptureStatusItem.indicatorColor(for: Self.session(.starting)),
            DesktopMeetingShellChrome.shellAccentColor
        )
    }

    func testRecordingToneMapsToRedAndSuccessStaysGreen() {
        XCTAssertEqual(CaptureStatusPresentation.resolve(session: Self.session(.active)).tone, .recording)
        XCTAssertEqual(CaptureControlView.color(for: .recording), DesktopDesignTokens.red)
        XCTAssertEqual(CaptureControlView.color(for: .success), DesktopDesignTokens.green)
        XCTAssertEqual(CaptureStatusPresentation.resolve(session: Self.session(.degraded)).tone, .warning)
    }

    func testEveryStateUsesTheSameTitleAndIconInPlaqueRailAndMenuBar() {
        let states: [(CaptureSessionState, GrafTrayRecordingState)] = [
            (.active, .recording), (.paused, .paused), (.degraded, .degraded),
        ]
        for (sessionState, trayState) in states {
            let presentation = CaptureStatusPresentation.resolve(session: Self.session(sessionState))
            XCTAssertEqual(CaptureStatusItem.statusLabel(for: Self.session(sessionState)), presentation.title)
            XCTAssertEqual(trayState.label, presentation.title)
        }
    }

    private static func session(
        _ state: CaptureSessionState,
        indicator: VisibleIndicatorState = .active
    ) -> CaptureSession {
        CaptureSession(
            id: "indicator-\(state.rawValue)",
            mode: .audioRecording,
            state: state,
            sourceAppEligibility: .eligible,
            policySnapshotRef: "policy",
            triggerEvidence: [:],
            visibleIndicatorState: indicator,
            stopActionAvailable: true,
            bufferSummaryId: nil,
            startedAt: nil,
            stoppedAt: nil
        )
    }
}
