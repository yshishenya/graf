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

    /// У1: значок состояния один и тот же в плашке, рейке и заголовке окна.
    /// Все три места берут его из `CaptureStatusItem.indicatorSystemImage`,
    /// а он — из `CaptureStatusPresentation`.
    func testEveryStateShowsTheSameIconInPlaqueRailAndWindowTitle() {
        let expected: [(CaptureSessionState, VisibleIndicatorState, String)] = [
            (.idle, .ready, "record.circle"),
            (.ready, .ready, "record.circle"),
            (.detecting, .ready, "clock"),
            (.starting, .ready, "clock"),
            (.active, .active, "dot.radiowaves.left.and.right"),
            (.paused, .paused, "mic.slash"),
            (.degraded, .degraded, "exclamationmark.triangle.fill"),
            (.stopping, .degraded, "stop.circle"),
            (.stopped, .hidden, "stop.circle"),
            (.finalized, .hidden, "stop.circle"),
            (.failed, .error, "xmark.octagon.fill"),
        ]
        for (state, indicator, icon) in expected {
            let session = Self.session(state, indicator: indicator)
            XCTAssertEqual(CaptureStatusPresentation.resolve(session: session).systemImage, icon, "\(state)")
            // Плашка, рейка и заголовок окна вызывают один и тот же метод.
            XCTAssertEqual(CaptureStatusItem.indicatorSystemImage(for: session), icon, "\(state)")
        }
    }

    func testIconDoesNotDependOnTheIndicatorFieldExceptWhenItIsHidden() {
        let visible: [VisibleIndicatorState] = [.ready, .active, .paused, .degraded, .error]
        for state in [CaptureSessionState.idle, .detecting, .ready, .starting, .active, .paused, .degraded, .stopping, .failed] {
            let fromState = CaptureStatusPresentation.resolve(session: Self.session(state)).systemImage
            for indicator in visible {
                XCTAssertEqual(
                    CaptureStatusItem.indicatorSystemImage(for: Self.session(state, indicator: indicator)),
                    fromState,
                    "\(state) / \(indicator)"
                )
            }
            // Намеренное отличие: скрытый индикатор у идущей записи.
            XCTAssertEqual(
                CaptureStatusItem.indicatorSystemImage(for: Self.session(state, indicator: .hidden)),
                "eye.slash",
                "\(state)"
            )
        }
        XCTAssertEqual(CaptureStatusItem.indicatorSystemImage(for: nil), "record.circle")
    }

    func testStartingNoLongerDiffersBetweenPlaqueAndRail() {
        let starting = Self.session(.starting, indicator: .ready)
        XCTAssertEqual(CaptureStatusItem.indicatorSystemImage(for: starting), "clock")
        XCTAssertEqual(
            CaptureStatusItem.indicatorSystemImage(for: starting),
            CaptureStatusPresentation.resolve(session: starting).systemImage
        )
    }

    func testPlaqueRailAndWindowTitleSourcesAllUseTheSharedIcon() throws {
        let sources = try Self.recAppSourcesRoot()
        let plaque = try String(contentsOf: sources.appendingPathComponent("Capture/CaptureStatusItem.swift"))
        let shell = try String(contentsOf: sources.appendingPathComponent("Cabinet/DesktopMeetingShellView.swift"))
        XCTAssertTrue(plaque.contains("Image(systemName: Self.indicatorSystemImage(for: session))"))
        XCTAssertFalse(plaque.contains("iconName("), "плашка не должна иметь собственной таблицы значков")
        XCTAssertEqual(shell.components(separatedBy: "CaptureStatusItem.indicatorSystemImage(for: session)").count - 1, 2)
        XCTAssertFalse(shell.contains("Image(systemName: \"waveform\")"), "заголовок окна не должен рисовать фиксированный значок")
    }

    private static func recAppSourcesRoot() throws -> URL {
        var candidate = URL(fileURLWithPath: #filePath)
        while candidate.path != "/" {
            let sources = candidate.appendingPathComponent("RecApp/Sources")
            if FileManager.default.fileExists(atPath: sources.appendingPathComponent("Capture/CaptureStatusItem.swift").path) {
                return sources
            }
            candidate.deleteLastPathComponent()
        }
        throw NSError(domain: "RecordingIndicatorColorTests", code: 1)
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
