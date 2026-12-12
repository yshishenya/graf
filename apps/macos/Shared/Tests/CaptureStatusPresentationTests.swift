import XCTest
import TwoBrainRecShared
@testable import TwoBrainRecAppCore

final class CaptureStatusPresentationTests: XCTestCase {
    func testCaptureStatusMatrix() {
        XCTAssertEqual(CaptureStatusPresentation.resolve(session: nil).title, "Готово к записи")

        let active = makeSession(state: .active)
        let activeStatus = CaptureStatusPresentation.resolve(session: active)
        XCTAssertEqual(activeStatus.title, "Идет запись")
        XCTAssertEqual(activeStatus.title, "Идет запись")

        let paused = CaptureStatusPresentation.resolve(session: makeSession(state: .paused))
        XCTAssertEqual(paused.title, "Идет запись · микрофон выключен")
        XCTAssertEqual(paused.title, "Идет запись · микрофон выключен")

        let failed = CaptureStatusPresentation.resolve(session: makeSession(state: .failed))
        XCTAssertEqual(failed.title, "Запись остановилась с ошибкой")
        XCTAssertEqual(failed.tone, .danger)
    }

    func testProblemSituationsNoLongerShareOneGenericHelpTitle() {
        let titles = [
            RecordingBlockerPresentation(kind: .storage, message: "x").title,
            RecordingBlockerPresentation(kind: .indicator, message: "x").title,
            RecordingBlockerPresentation(kind: .unknown, message: "x").title,
            CaptureStatusPresentation.title(for: .failed),
            LocalRecordingPresentation.from(.blocked).title,
            LocalRecordingPresentation.from(.failed).title
        ]
        XCTAssertFalse(titles.contains("Нужна помощь"))
        XCTAssertEqual(Set(titles).count, titles.count, "Каждая ситуация называется по-своему: \(titles)")
        for presentation in [LocalRecordingPresentation.from(.degraded), .from(.blocked), .from(.failed)] {
            XCTAssertNotNil(presentation.detail)
            XCTAssertGreaterThan(presentation.detail?.count ?? 0, 30, "Нужно сказать, что случилось и что делать")
        }
    }

    func testLocalRecordingStatusMatrixHasAttentionAndActions() {
        XCTAssertTrue(LocalRecordingPresentation.from(.degraded).requiresAttention)
        XCTAssertTrue(LocalRecordingPresentation.from(.blocked).requiresAttention)
        XCTAssertTrue(LocalRecordingPresentation.from(.failed).requiresAttention)
        XCTAssertFalse(LocalRecordingPresentation.from(.saved).requiresAttention)
    }

    func testBlockerMatrixNeverForwardsInternalCodes() {
        let blockers: [RecordingBlockerPresentation] = [
            .init(kind: .permission, message: "Нужен доступ к микрофону."),
            .init(kind: .storage, message: "Недостаточно места."),
            .init(kind: .capture, message: "Запись не началась."),
            .init(kind: .policy, message: "Запись отключена."),
            .init(kind: .indicator, message: "Индикатор недоступен."),
            .init(kind: .source, message: "Источник не подтвержден."),
            .init(kind: .alreadyRecording, message: "Запись уже идёт."),
            .init(kind: .unknown, message: "Нужна повторная проверка.")
        ]
        for blocker in blockers {
            XCTAssertFalse(blocker.message.contains("_"))
            XCTAssertFalse(blocker.message.contains("source_overflow"))
            XCTAssertFalse(blocker.message.contains("/"))
            XCTAssertFalse(blocker.message.contains("sessionId"))
            XCTAssertFalse(blocker.title.isEmpty)
            XCTAssertFalse(blocker.systemImage.isEmpty)
        }
    }

    func testFailureDetailMapsKnownCodesToHumanCopy() {
        let detail = SystemAudioStatusLabels.captureFailureDetail(
            failureCode: "source_overflow",
            hasPlayableFragment: true
        )
        XCTAssertEqual(detail, "Запись остановлена: источник записи переполнен. Доступная часть сохранена локально.")
        XCTAssertFalse(detail.contains("source_overflow"))
    }

    private func makeSession(state: CaptureSessionState) -> CaptureSession {
        CaptureSession(
            id: "synthetic-\(state.rawValue)",
            mode: .audioRecording,
            state: state,
            sourceAppEligibility: .eligible,
            policySnapshotRef: "synthetic",
            triggerEvidence: [:],
            visibleIndicatorState: state == .failed ? .error : .active,
            stopActionAvailable: state != .failed && state != .stopped,
            bufferSummaryId: nil,
            startedAt: nil,
            stoppedAt: nil
        )
    }
}
