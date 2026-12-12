import AppKit
import XCTest
@testable import TwoBrainRecAppCore

@MainActor
final class DesktopNotificationPromptLifecycleTests: XCTestCase {
    func testPromptGetsFullEightVisibleSecondsEvenWhenRequestBudgetWasAlreadySpent() throws {
        try F277CardTestSupport.requireScreen()
        let fixture = F277CardFixture()
        let requestedDeadline = fixture.now.addingTimeInterval(8)
        fixture.now.addTimeInterval(0.4)
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var expired = 0
        XCTAssertTrue(presenter.present(F277CardTestSupport.prompt(), dismissAfter: requestedDeadline,
            onAction: { _ in }, onExpire: { expired += 1 }))
        let visibleAt = fixture.now
        XCTAssertEqual(presenter.deadline, visibleAt.addingTimeInterval(8))
        for second in 1...7 { fixture.now = visibleAt.addingTimeInterval(Double(second)); presenter.refresh() }
        fixture.now = visibleAt.addingTimeInterval(7.999); presenter.refresh()
        XCTAssertEqual(expired, 0)
        XCTAssertTrue(presenter.isVisible)
        fixture.now = visibleAt.addingTimeInterval(8); presenter.refresh(); presenter.refresh()
        XCTAssertEqual(expired, 1)
    }

    func testInformationalHoverHoldPreservesRemainingTimeForAllThreeFamilies() throws {
        try F277CardTestSupport.requireScreen()
        let cases: [(DesktopNotificationCardContent, TimeInterval)] = [
            (.preview(title: "Проверка", message: "Сообщение"), 6),
            (.shortRecording, 20),
            (.problem(title: "Проверка", message: "Сообщение", actionTitle: "Открыть", sessionID: "synthetic"), 20)
        ]
        for (content, duration) in cases {
            let fixture = F277CardFixture()
            let presenter = fixture.presenter()
            defer { presenter.dismiss() }
            var expired = 0
            let initialDeadline = fixture.now.addingTimeInterval(duration)
            XCTAssertTrue(presenter.present(content, dismissAfter: initialDeadline,
                onAction: { _ in XCTFail("Hold не выполняет действие") }, onExpire: { expired += 1 }))
            presenter.setHovered(false)
            fixture.now.addTimeInterval(2)
            presenter.setHovered(true)
            fixture.now.addTimeInterval(30)
            presenter.refresh()
            XCTAssertEqual(expired, 0)
            XCTAssertTrue(presenter.isVisible)
            presenter.setHovered(false)
            XCTAssertEqual(presenter.deadline, initialDeadline.addingTimeInterval(30))
            fixture.now.addTimeInterval(duration - 3)
            presenter.refresh()
            XCTAssertEqual(expired, 0, "После hold остаётся исходный остаток, не новый полный срок")
            fixture.now.addTimeInterval(1)
            presenter.refresh()
            presenter.refresh()
            XCTAssertEqual(expired, 1)
            XCTAssertFalse(presenter.isVisible)
        }
    }

    func testKeyFocusHoldAndHoverOverlapResumeOnlyAfterBothEnd() async throws {
        try F277CardTestSupport.requireScreen()
        try await F277CardTestSupport.requireFocusHost()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var expired = 0
        let initialDeadline = fixture.now.addingTimeInterval(20)
        XCTAssertTrue(presenter.present(.shortRecording, dismissAfter: initialDeadline,
            onAction: { _ in }, onExpire: { expired += 1 }))
        presenter.setHovered(false)
        fixture.now.addTimeInterval(5)
        try await F277CardTestSupport.requestFocus(presenter)
        let window = try XCTUnwrap(presenter.window)
        fixture.now.addTimeInterval(30)
        presenter.refresh()
        XCTAssertEqual(expired, 0)
        presenter.setHovered(true)
        window.resignKey()
        fixture.now.addTimeInterval(10)
        presenter.refresh()
        XCTAssertEqual(expired, 0)
        presenter.setHovered(false)
        XCTAssertEqual(presenter.deadline, initialDeadline.addingTimeInterval(40))
        fixture.now.addTimeInterval(14)
        presenter.refresh()
        XCTAssertEqual(expired, 0)
        fixture.now.addTimeInterval(1)
        presenter.refresh()
        XCTAssertEqual(expired, 1)
    }

    func testMeetingDeadlineIgnoresHoverAndKeyFocus() async throws {
        try F277CardTestSupport.requireScreen()
        try await F277CardTestSupport.requireFocusHost()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var expired = 0
        let deadline = fixture.now.addingTimeInterval(120)
        XCTAssertTrue(presenter.present(.meeting(title: "Встреча", startText: "10:00", hasJoinLink: true),
            dismissAfter: deadline, onAction: { _ in }, onExpire: { expired += 1 },
            onInvalidated: { XCTFail("Обычные тики допустимы") }))
        presenter.setHovered(true)
        try await F277CardTestSupport.requestFocus(presenter)
        for _ in 1..<120 {
            fixture.now.addTimeInterval(1)
            presenter.refresh()
            XCTAssertEqual(expired, 0)
            XCTAssertEqual(presenter.deadline, deadline)
        }
        fixture.now.addTimeInterval(1)
        presenter.refresh()
        XCTAssertEqual(expired, 1)
        XCTAssertFalse(presenter.isVisible)
    }

    func testPromptCountdownStandsStillWhileHoveredAndResumesWithSameRemainder() throws {
        try F277CardTestSupport.requireScreen()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var expired = 0
        XCTAssertTrue(presenter.present(F277CardTestSupport.prompt(), dismissAfter: nil,
            onAction: { _ in XCTFail("Пауза не выполняет действие") }, onExpire: { expired += 1 }))
        let visibleAt = fixture.now
        XCTAssertEqual(presenter.deadline, visibleAt.addingTimeInterval(8), "Срок остаётся 8 секунд")
        // Три секунды идёт отсчёт, потом курсор заходит на карточку.
        for second in 1...3 { fixture.now = visibleAt.addingTimeInterval(Double(second)); presenter.refresh() }
        presenter.setHovered(true)
        // Минута на карточке: запись не стартует, карточка на месте.
        for _ in 1...60 { fixture.now.addTimeInterval(1); presenter.refresh() }
        XCTAssertEqual(expired, 0)
        XCTAssertTrue(presenter.isVisible)
        XCTAssertEqual(presenter.effectiveDeadline, fixture.now.addingTimeInterval(5), "Осталось те же 5 секунд")
        presenter.setHovered(false)
        XCTAssertEqual(presenter.deadline, fixture.now.addingTimeInterval(5))
        // После ухода отсчёт идёт дальше и по умолчанию тишина = запись.
        for _ in 1...4 { fixture.now.addTimeInterval(1); presenter.refresh() }
        XCTAssertEqual(expired, 0)
        fixture.now.addTimeInterval(1)
        presenter.refresh()
        XCTAssertEqual(expired, 1)
        XCTAssertFalse(presenter.isVisible)
    }

    func testPromptCountdownStandsStillWhileKeyboardFocusIsOnCard() async throws {
        try F277CardTestSupport.requireScreen()
        try await F277CardTestSupport.requireFocusHost()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var expired = 0
        XCTAssertTrue(presenter.present(F277CardTestSupport.prompt(), dismissAfter: nil,
            onAction: { _ in }, onExpire: { expired += 1 }))
        let visibleAt = fixture.now
        presenter.setHovered(false)
        fixture.now = visibleAt.addingTimeInterval(2)
        presenter.refresh()
        try await F277CardTestSupport.requestFocus(presenter)
        for _ in 1...30 { fixture.now.addTimeInterval(1); presenter.refresh() }
        XCTAssertEqual(expired, 0, "Пока фокус на карточке (клавиатура, VoiceOver), запись не стартует")
        XCTAssertTrue(presenter.isVisible)
        try XCTUnwrap(presenter.window).resignKey()
        let resumedDeadline = fixture.now.addingTimeInterval(6)
        XCTAssertEqual(presenter.deadline, resumedDeadline, "Осталось те же 6 секунд")
        // Тики идут раз в секунду: пропуск дольше 2,5 с считается сном и отменяет вопрос.
        for _ in 1...5 { fixture.now.addTimeInterval(1); presenter.refresh() }
        XCTAssertEqual(expired, 0)
        fixture.now = resumedDeadline
        presenter.refresh()
        XCTAssertEqual(expired, 1)
    }

    func testPromptWithoutHoverStillAutoStartsAfterEightSeconds() throws {
        try F277CardTestSupport.requireScreen()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var expired = 0
        XCTAssertTrue(presenter.present(F277CardTestSupport.prompt(), dismissAfter: nil,
            onAction: { _ in }, onExpire: { expired += 1 }))
        let visibleAt = fixture.now
        for second in 1...7 { fixture.now = visibleAt.addingTimeInterval(Double(second)); presenter.refresh() }
        XCTAssertEqual(expired, 0)
        fixture.now = visibleAt.addingTimeInterval(8)
        presenter.refresh()
        XCTAssertEqual(expired, 1, "Решение владельца: тишина по умолчанию = запись через 8 секунд")
    }

    func testPromptTextTellsThatCountdownStandsWhileOnCard() {
        XCTAssertEqual(
            F277CardTestSupport.prompt(seconds: 5).accessibilitySummary,
            "Встреча в Zoom. Запись начнётся через 5 секунд. Отсчёт стоит, пока вы на карточке."
        )
    }

    func testDelayedOrBackwardsPromptTickInvalidatesBeforeExpiryForEitherCheckboxValue() throws {
        try F277CardTestSupport.requireScreen()
        for remember in [false, true] {
            for gap in [TimeInterval(3), 9, -1] {
                let fixture = F277CardFixture()
                let presenter = fixture.presenter()
                defer { presenter.dismiss() }
                var invalidated = 0
                XCTAssertTrue(presenter.present(F277CardTestSupport.prompt(remember: remember),
                    dismissAfter: fixture.now.addingTimeInterval(8),
                    onAction: { _ in XCTFail("Задержанный вопрос не выполняет действие") },
                    onExpire: { XCTFail("Задержанный tick не может запустить запись") },
                    onClose: { XCTFail("Invalidation не является close") },
                    onInvalidated: {
                        invalidated += 1
                        XCTAssertFalse(presenter.isVisible)
                        XCTAssertNil(presenter.presentedContent)
                        XCTAssertNil(presenter.deadline)
                    }))
                fixture.now.addTimeInterval(gap)
                presenter.refresh()
                fixture.now.addTimeInterval(30)
                presenter.refresh()
                presenter.invalidate()
                XCTAssertEqual(invalidated, 1)
            }
        }
    }

    func testHiddenPanelInvalidatesBeforeDueTickAndCannotFireHeldButton() throws {
        try F277CardTestSupport.requireScreen()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var invalidated = 0
        XCTAssertTrue(presenter.present(F277CardTestSupport.prompt(),
            dismissAfter: fixture.now.addingTimeInterval(8),
            onAction: { _ in XCTFail("Скрытый вопрос не выполняет действие") },
            onExpire: { XCTFail("Невидимая панель не запускает запись") },
            onInvalidated: { invalidated += 1 }))
        let (view, _) = try F277CardTestSupport.fitted(presenter)
        let button = try XCTUnwrap(F277CardTestSupport.actions(view).last)
        for _ in 1...7 { fixture.now.addTimeInterval(1); presenter.refresh() }
        try XCTUnwrap(presenter.window).orderOut(nil)
        fixture.now.addTimeInterval(1)
        presenter.refresh()
        button.performClick(nil)
        presenter.refresh()
        XCTAssertEqual(invalidated, 1)
        XCTAssertNil(presenter.window)
        XCTAssertNil(presenter.deadline)
        XCTAssertNil(presenter.presentedContent)
    }

    func testInvalidationClearsBeforeCallbackAndDoesNotInvalidateReplacement() throws {
        try F277CardTestSupport.requireScreen()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        let next = DesktopNotificationCardContent.preview(title: "Следующее", message: "Сообщение")
        var invalidated = 0
        XCTAssertTrue(presenter.present(F277CardTestSupport.prompt(),
            dismissAfter: fixture.now.addingTimeInterval(8), onAction: { _ in },
            onInvalidated: {
                invalidated += 1
                XCTAssertNil(presenter.window)
                XCTAssertNil(presenter.presentedContent)
                XCTAssertTrue(presenter.present(next, onAction: { _ in }))
            }))
        fixture.now.addTimeInterval(9)
        presenter.refresh()
        presenter.refresh()
        XCTAssertEqual(invalidated, 1)
        XCTAssertEqual(presenter.presentedContent, next)
        XCTAssertTrue(presenter.isVisible)
    }

    func testCountdownRefreshKeepsWindowCheckboxButtonsAndFirstResponder() throws {
        try F277CardTestSupport.requireScreen()
        let presenter = DesktopNotificationCardPresenter()
        defer { presenter.dismiss() }
        presenter.present(F277CardTestSupport.prompt(), dismissAfter: Date().addingTimeInterval(8),
                          onAction: { _ in }, onTick: { F277CardTestSupport.prompt(seconds: 7) })
        let window = try XCTUnwrap(presenter.window)
        let (view, _) = try F277CardTestSupport.fitted(presenter)
        let checkbox = try F277CardTestSupport.checkbox(view)
        let buttons = F277CardTestSupport.actions(view)
        XCTAssertTrue(window.makeFirstResponder(checkbox))
        presenter.refresh()
        let (updatedView, _) = try F277CardTestSupport.fitted(presenter)
        XCTAssertTrue(presenter.window === window)
        XCTAssertTrue(updatedView === view)
        XCTAssertTrue(try F277CardTestSupport.checkbox(updatedView) === checkbox)
        XCTAssertEqual(F277CardTestSupport.actions(updatedView).map(ObjectIdentifier.init), buttons.map(ObjectIdentifier.init))
        XCTAssertTrue(presenter.window?.firstResponder === checkbox)
        XCTAssertEqual(presenter.presentedContent, F277CardTestSupport.prompt(seconds: 7))
    }

    func testCloseClearsOldStateBeforeReentrantPresentation() throws {
        try F277CardTestSupport.requireScreen()
        let presenter = DesktopNotificationCardPresenter()
        defer { presenter.dismiss() }
        let next = DesktopNotificationCardContent.preview(title: "Следующее", message: "Сообщение")
        var closed = 0
        presenter.present(F277CardTestSupport.prompt(), onAction: { _ in XCTFail("Close не является start/skip") },
                          onClose: {
                              closed += 1
                              XCTAssertFalse(presenter.isVisible)
                              XCTAssertNil(presenter.presentedContent)
                              presenter.present(next, onAction: { _ in })
                          })
        let (view, _) = try F277CardTestSupport.fitted(presenter)
        let oldClose = try F277CardTestSupport.close(view)
        oldClose.performClick(nil)
        XCTAssertEqual(closed, 1)
        XCTAssertTrue(presenter.isVisible)
        XCTAssertEqual(presenter.presentedContent, next)
        oldClose.performClick(nil)
        XCTAssertEqual(closed, 1, "Удержанная старая кнопка не завершает новое событие")
        XCTAssertEqual(presenter.presentedContent, next)
    }

    func testTerminalButtonsClearBeforeCallbackAndCannotActTwice() throws {
        try F277CardTestSupport.requireScreen()
        for remember in [false, true] {
            for expected in [DesktopNotificationCardAction.record, .skipRecordingPrompt] {
                let presenter = DesktopNotificationCardPresenter()
                defer { presenter.dismiss() }
                var received: [DesktopNotificationCardAction] = []
                let next = DesktopNotificationCardContent.preview(title: "Следующее", message: "Сообщение")
                presenter.present(F277CardTestSupport.prompt(remember: remember), onAction: { action in
                    received.append(action)
                    XCTAssertFalse(presenter.isVisible)
                    XCTAssertNil(presenter.presentedContent)
                    presenter.present(next, onAction: { _ in XCTFail("Старый control вызвал новый callback") })
                })
                let (view, _) = try F277CardTestSupport.fitted(presenter)
                let button = try XCTUnwrap(F277CardTestSupport.actions(view)
                    .first { $0.title == (expected == .record ? "Записать" : "Не записывать") })
                button.performClick(nil)
                button.performClick(nil)
                XCTAssertEqual(received, [expected])
                XCTAssertEqual(presenter.presentedContent, next)
            }
        }
    }

    func testCheckboxIsNonterminalAndUpdatesCurrentContentBeforeCallback() throws {
        try F277CardTestSupport.requireScreen()
        let presenter = DesktopNotificationCardPresenter()
        defer { presenter.dismiss() }
        var changes: [DesktopNotificationCardAction] = []
        presenter.present(F277CardTestSupport.prompt(), onAction: { action in
            changes.append(action)
            XCTAssertTrue(presenter.isVisible)
            XCTAssertEqual(presenter.presentedContent, F277CardTestSupport.prompt(remember: true))
        })
        let (view, _) = try F277CardTestSupport.fitted(presenter)
        let checkbox = try F277CardTestSupport.checkbox(view)
        checkbox.performClick(nil)
        XCTAssertEqual(changes, [.toggleRecordingPromptRemember(true)])
        XCTAssertEqual(checkbox.state, .on)
        XCTAssertTrue(presenter.window?.contentView === view)
    }

    func testCloseWithEitherCheckboxValueNeverDispatchesARecordingAction() throws {
        try F277CardTestSupport.requireScreen()
        for remember in [false, true] {
            let presenter = DesktopNotificationCardPresenter()
            defer { presenter.dismiss() }
            var closes = 0
            presenter.present(F277CardTestSupport.prompt(remember: remember),
                              onAction: { _ in XCTFail("Close не сохраняет правило") },
                              onExpire: { XCTFail("Close не запускает запись") }, onClose: { closes += 1 })
            let (view, _) = try F277CardTestSupport.fitted(presenter)
            try F277CardTestSupport.close(view).performClick(nil)
            presenter.refresh()
            XCTAssertEqual(closes, 1)
            XCTAssertFalse(presenter.isVisible)
        }
    }

    func testDismissedViewCannotInvokeItsCapturedAction() throws {
        try F277CardTestSupport.requireScreen()
        let presenter = DesktopNotificationCardPresenter()
        defer { presenter.dismiss() }
        var actions = 0
        presenter.present(F277CardTestSupport.prompt(), onAction: { _ in actions += 1 })
        let (view, _) = try F277CardTestSupport.fitted(presenter)
        let oldButton = try XCTUnwrap(F277CardTestSupport.actions(view).first { $0.title == "Записать" })
        presenter.dismiss()
        oldButton.performClick(nil)
        presenter.refresh()
        XCTAssertEqual(actions, 0)
        XCTAssertNil(presenter.presentedContent)
    }

    func testExpiryClearsBeforeCallbackAndDoesNotDismissReplacement() throws {
        try F277CardTestSupport.requireScreen()
        for remember in [false, true] {
            let fixture = F277CardFixture()
            let presenter = fixture.presenter()
            defer { presenter.dismiss() }
            var expired = 0
            let next = DesktopNotificationCardContent.preview(title: "Следующее", message: "Сообщение")
            presenter.present(F277CardTestSupport.prompt(remember: remember),
                              dismissAfter: fixture.now.addingTimeInterval(8),
                              onAction: { _ in XCTFail("Expiry не является явным start/skip") },
                              onExpire: {
                                  expired += 1
                                  XCTAssertFalse(presenter.isVisible)
                                  XCTAssertNil(presenter.presentedContent)
                                  presenter.present(next, onAction: { _ in })
                              }, onClose: { XCTFail("Expiry не является close") })
            for _ in 1...8 { fixture.now.addTimeInterval(1); presenter.refresh() }
            presenter.refresh()
            presenter.refresh()
            XCTAssertEqual(expired, 1)
            XCTAssertEqual(presenter.presentedContent, next)
        }
    }

    func testTickAndCheckboxContentRefreshCannotExtendOriginalDeadline() throws {
        try F277CardTestSupport.requireScreen()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var expired = 0
        var remember = false
        let deadline = fixture.now.addingTimeInterval(8)
        presenter.present(F277CardTestSupport.prompt(), dismissAfter: deadline,
                          onAction: { _ in },
                          onTick: { F277CardTestSupport.prompt(seconds: 7, remember: remember) },
                          onExpire: { expired += 1 })
        remember = true
        presenter.refresh()
        XCTAssertEqual(presenter.deadline, deadline)
        for _ in 1...8 { fixture.now.addTimeInterval(1); presenter.refresh() }
        presenter.refresh()
        XCTAssertEqual(expired, 1)
        XCTAssertFalse(presenter.isVisible)
    }

    func testDismissBeforeDeadlinePreventsLateExpiry() throws {
        try F277CardTestSupport.requireScreen()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var expired = 0
        presenter.present(F277CardTestSupport.prompt(), dismissAfter: fixture.now.addingTimeInterval(8),
                          onAction: { _ in XCTFail("Отменённый вопрос не выполняет действие") },
                          onExpire: { expired += 1 })
        presenter.dismiss()
        fixture.now.addTimeInterval(9)
        presenter.refresh()
        XCTAssertEqual(expired, 0)
        XCTAssertFalse(presenter.isVisible)
    }
}
