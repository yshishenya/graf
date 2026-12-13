import XCTest
@testable import TwoBrainRecAppCore

final class QuitConfirmationPolicyTests: XCTestCase {
    private let allStates: [GrafTrayRecordingState] = [.idle, .starting, .recording, .paused, .degraded, .failed, .stopping]

    func testUserQuitDuringRecordingOrMicrophonePauseAsksFirst() {
        for state in [GrafTrayRecordingState.recording, .paused, .degraded] {
            XCTAssertEqual(
                QuitConfirmationPolicy.decision(recordingState: state, origin: .user, relaunchRequested: false),
                .askToFinishRecording,
                "\(state)"
            )
        }
    }

    func testUserQuitWithoutRecordingExitsAsBefore() {
        for state in [GrafTrayRecordingState.idle, .starting, .failed, .stopping] {
            XCTAssertEqual(
                QuitConfirmationPolicy.decision(recordingState: state, origin: .user, relaunchRequested: false),
                .terminate,
                "\(state)"
            )
        }
    }

    func testSystemQuitNeverWaitsForAnAnswer() {
        for state in allStates {
            XCTAssertEqual(
                QuitConfirmationPolicy.decision(recordingState: state, origin: .system, relaunchRequested: false),
                .terminate,
                "Выход из учётной записи, перезагрузка и выключение не должны ждать ответа: \(state)"
            )
        }
    }

    func testPlannedRelaunchDoesNotAsk() {
        for state in allStates {
            XCTAssertEqual(
                QuitConfirmationPolicy.decision(recordingState: state, origin: .user, relaunchRequested: true),
                .terminate
            )
        }
    }

    func testQuitReasonCodesFromAppleEventMapToOrigin() {
        let code = ApplicationQuitOrigin.fourCharCode
        XCTAssertEqual(ApplicationQuitOrigin.quitReasonKeyword, 0x7768793F)
        XCTAssertEqual(code("shut"), 0x73687574)
        XCTAssertEqual(ApplicationQuitOrigin.resolve(quitReasonCode: nil), .user)
        XCTAssertEqual(ApplicationQuitOrigin.resolve(quitReasonCode: code("quit")), .user)
        XCTAssertEqual(ApplicationQuitOrigin.resolve(quitReasonCode: 0), .user)
        for reason in ["shut", "rest", "rlgo", "logo"] {
            XCTAssertEqual(ApplicationQuitOrigin.resolve(quitReasonCode: code(reason)), .system, reason)
        }
    }

    func testDialogTextAndSafeDefaultButton() {
        XCTAssertEqual(QuitConfirmationPolicy.title, "Идёт запись. Завершить и сохранить?")
        XCTAssertEqual(QuitConfirmationPolicy.buttons.map(\.title), ["Продолжить запись", "Завершить и выйти"])
        // Первая кнопка окна срабатывает по Return: это безопасный вариант.
        XCTAssertEqual(QuitConfirmationPolicy.buttons.first?.choice, .keepRecording)
    }

    func testOnlyExplicitFinishChoiceTerminates() {
        XCTAssertTrue(QuitConfirmationPolicy.shouldTerminate(after: .finishAndQuit))
        XCTAssertFalse(QuitConfirmationPolicy.shouldTerminate(after: .keepRecording))
        XCTAssertEqual(QuitConfirmationPolicy.choice(forAlertResponseIndex: 0), .keepRecording)
        XCTAssertEqual(QuitConfirmationPolicy.choice(forAlertResponseIndex: 1), .finishAndQuit)
        XCTAssertEqual(QuitConfirmationPolicy.choice(forAlertResponseIndex: -1), .keepRecording)
        XCTAssertEqual(QuitConfirmationPolicy.choice(forAlertResponseIndex: 7), .keepRecording)
    }

    func testDelegateAsksBeforeTerminationAndReadsQuitReason() throws {
        var root = URL(fileURLWithPath: #filePath)
        while root.path != "/",
              !FileManager.default.fileExists(atPath: root.appendingPathComponent("apps/macos/RecApp/Sources/AppShell/ContentView.swift").path) {
            root.deleteLastPathComponent()
        }
        let delegate = try String(
            contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/AppShell/AppLifecycleDelegate.swift"),
            encoding: .utf8
        )
        let start = try XCTUnwrap(delegate.range(of: "func applicationShouldTerminate("))
        let body = String(delegate[start.lowerBound...])
        let askAt = try XCTUnwrap(body.range(of: "confirmQuitDuringRecording()"))
        let cleanupAt = try XCTUnwrap(body.range(of: "dismissAllCards()"))
        XCTAssertLessThan(askAt.lowerBound, cleanupAt.lowerBound, "Вопрос идёт раньше любой очистки при выходе")
        XCTAssertTrue(body.contains("terminateCancel"))
        XCTAssertTrue(delegate.contains("currentAppleEvent"))
        XCTAssertTrue(delegate.contains("QuitConfirmationPolicy.decision("))
    }
}
