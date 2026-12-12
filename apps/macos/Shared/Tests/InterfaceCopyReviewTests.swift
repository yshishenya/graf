import Foundation
import XCTest
import TwoBrainRecShared
@testable import TwoBrainRecAppCore

/// Тексты, исправленные по ревью интерфейса 2026-12-12: единые слова, склонения, отсутствие английских значений.
@MainActor
final class InterfaceCopyReviewTests: XCTestCase {
    func testRussianPluralFormsFollowTheNumber() {
        let expected: [(Int, String)] = [
            (1, "1 запись"), (2, "2 записи"), (4, "4 записи"), (5, "5 записей"),
            (11, "11 записей"), (12, "12 записей"), (21, "21 запись"), (22, "22 записи"),
            (25, "25 записей"), (101, "101 запись"), (111, "111 записей"), (0, "0 записей")
        ]
        for (count, text) in expected {
            XCTAssertEqual(RussianPlural.recordings(count), text)
        }
    }

    func testCustodyCountUsesCorrectPluralAndNoControlJargon() {
        for count in [2, 3, 5, 12, 21] {
            let text = DesktopUploadCustodyCopy.detail(copyKey: "custody.uploading", count: count, deadline: nil)
            XCTAssertTrue(text.contains(RussianPlural.recordings(count)), text)
            XCTAssertFalse(text.contains("под контролем"), text)
        }
    }

    func testUploadStatesUseOneWordForSendingToTheServer() {
        let names = [
            UploadItemState.queued, .uploading, .retrying, .uploaded, .degraded, .failed, .terminalDeleted
        ].map(\.displayName)
        for name in names {
            XCTAssertFalse(name.localizedCaseInsensitiveContains("загруз"), name)
        }
        XCTAssertEqual(UploadItemState.queued.displayName, "Ожидает отправки")
        XCTAssertEqual(UploadItemState.uploaded.displayName, "Отправлено")
        XCTAssertEqual(UploadItemState.terminalDeleted.displayName, "Удалено")
    }

    func testLocalCopiesAreNotCalledCacheAndConfirmationNamesTheAction() {
        let texts = [
            LocalCacheCleanupCopy.cacheTitle,
            LocalCacheCleanupCopy.cacheExplanation,
            LocalCacheCleanupCopy.cacheWarning,
            LocalCacheCleanupCopy.accessibilityStatus(used: "1 ГБ", budget: "5 ГБ")
        ]
        for text in texts {
            XCTAssertFalse(text.localizedCaseInsensitiveContains("кэш"), text)
        }
        // Кнопка подтверждения называет то, что будет удалено, а не только выгоду.
        XCTAssertTrue(LocalCacheCleanupCopy.confirmButtonTitle(size: "1 ГБ").hasPrefix("Удалить"))
        XCTAssertTrue(LocalCacheCleanupCopy.confirmationBody.contains("останутся на Mac"))
    }

    func testDefaultMicrophoneNameIsRussianAndLegacyNameIsShownInRussian() {
        XCTAssertEqual(SystemAudioStatusLabels.defaultMicrophoneName, "Микрофон по умолчанию")
        let legacy = RecordingMicrophoneSelection(
            selectionId: "legacy",
            mode: .macOSDefaultFallback,
            inputDisplayName: "Default Microphone",
            selectionResult: .accepted,
            resolvedAt: Date(timeIntervalSince1970: 1_000)
        )
        let text = CaptureControlView.recordingMicrophoneStatus(for: legacy) ?? ""
        XCTAssertFalse(text.contains("Default Microphone"), text)
        XCTAssertTrue(text.contains("Микрофон по умолчанию"), text)
    }

    func testRecordingBlockerFallbackIsNotEnglish() throws {
        // Запасная подсказка при блокировке записи должна быть русской: она может попасть на экран.
        let source = try String(
            contentsOf: Self.repositoryRoot().appendingPathComponent("apps/macos/RecApp/Sources/AppShell/ContentView.swift"),
            encoding: .utf8
        )
        XCTAssertFalse(source.contains("\"Resolve recording blocker\""))
        XCTAssertFalse(source.contains("?? \"Default Microphone\""))
    }

    func testReadinessLineIsShownOnlyWhenSomethingNeedsFixing() {
        let ready = DesktopPermissionOnboardingStatus(microphone: .granted, systemAudio: .granted)
        XCTAssertNil(CaptureControlView.visibleReadinessSummary(for: ready, session: nil))
        let missing = DesktopPermissionOnboardingStatus(microphone: .granted, systemAudio: .denied)
        XCTAssertEqual(
            CaptureControlView.visibleReadinessSummary(for: missing, session: nil),
            "Нужен доступ к системному звуку"
        )
    }

    func testMicrophoneAdviceIsNotRepeatedWhenTheErrorBannerAlreadyHasIt() {
        let advice = "Выбранный микрофон недоступен. Подключите его снова или выберите другой вход."
        XCTAssertTrue(CaptureControlView.shouldShowMicrophoneRecoveryNote(blockedReason: nil, recoveryCopy: advice))
        let banner = RecordingBlockerPresentation(kind: .source, message: "Запись не началась: \(advice)")
        XCTAssertFalse(CaptureControlView.shouldShowMicrophoneRecoveryNote(blockedReason: banner, recoveryCopy: advice))
        let other = RecordingBlockerPresentation(kind: .capture, message: "Запись не началась.")
        XCTAssertTrue(CaptureControlView.shouldShowMicrophoneRecoveryNote(blockedReason: other, recoveryCopy: advice))
        XCTAssertFalse(CaptureControlView.shouldShowMicrophoneRecoveryNote(blockedReason: nil, recoveryCopy: nil))
    }

    private static func repositoryRoot() throws -> URL {
        var candidate = URL(fileURLWithPath: #filePath)
        while candidate.path != "/" {
            if FileManager.default.fileExists(atPath: candidate.appendingPathComponent("apps/macos/Package.swift").path) {
                return candidate
            }
            candidate.deleteLastPathComponent()
        }
        throw NSError(domain: "InterfaceCopyReviewTests", code: 1)
    }
}
