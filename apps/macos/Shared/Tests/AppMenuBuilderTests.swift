import AppKit
import TwoBrainRecShared
import XCTest
@testable import TwoBrainRecAppCore

@MainActor
final class AppMenuBuilderTests: XCTestCase {
    func testMenuIsRussianAndHasUniqueShortcuts() throws {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        let titles = allTitles(in: menu)
        for forbidden in ["About", "Hide", "Quit", "Edit", "View", "Window", "Minimize", "Zoom In", "Zoom Out", "Actual Size"] {
            XCTAssertFalse(titles.contains(forbidden), "unexpected English menu title: \(forbidden)")
        }
        XCTAssertTrue(titles.contains("Остановить запись"))
        XCTAssertTrue(titles.contains("Настройки…"))
        XCTAssertTrue(titles.contains("Увеличить масштаб кабинета"))

        var seen: [String: String] = [:]
        for item in allItems(in: menu) where !item.keyEquivalent.isEmpty {
            let key = "\(item.keyEquivalentModifierMask.rawValue):\(item.keyEquivalent)"
            if let previous = seen[key] {
                XCTFail("duplicate shortcut \(key): \(previous) and \(item.title)")
            }
            seen[key] = item.title
        }
    }

    func testStopIsAvailableFromRecordingMenuWithShiftCommandS() throws {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        let item = try XCTUnwrap(allItems(in: menu).first { $0.title == "Остановить запись" })
        XCTAssertEqual(item.keyEquivalent, "s")
        XCTAssertEqual(item.keyEquivalentModifierMask, [.command, .shift])
        XCTAssertEqual(item.action, #selector(AppLifecycleDelegate.stopRecordingFromMenu(_:)))
    }

    func testRecordingMenuListsStartStopMicrophoneWithVisibleShortcuts() throws {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        let recording = try XCTUnwrap(menu.items.first { $0.submenu?.title == "Запись" }?.submenu)
        let items = recording.items.filter { !$0.isSeparatorItem }
        XCTAssertEqual(items.map(\.title), ["Начать запись", "Остановить запись", "Выключить микрофон"])

        let start = items[0]
        XCTAssertEqual(start.keyEquivalent, "r")
        XCTAssertEqual(start.keyEquivalentModifierMask, [.command, .shift])
        XCTAssertEqual(start.action, #selector(AppLifecycleDelegate.startRecordingFromMenu(_:)))

        // Сочетание микрофона задаётся только глобально (⌃⌥M или пользовательское)
        // и подставляется в заголовок меню в validateMenuItem, чтобы не дублироваться с локальным ⌘⇧M.
        let microphone = items[2]
        XCTAssertTrue(microphone.keyEquivalent.isEmpty, "У микрофона не должно быть локального дубля горячей клавиши")
        XCTAssertEqual(microphone.action, #selector(AppLifecycleDelegate.toggleMicrophoneFromMenu(_:)))
    }

    func testRecordingMenuSitsBetweenApplicationAndEditMenus() {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        let titles = menu.items.compactMap { $0.submenu?.title }
        XCTAssertEqual(titles.dropFirst().prefix(4), ["Запись", "Правка", "Вид", "Окно"])
    }

    func testWindowMenuHasCloseWithCommandWThatOnlyClosesTheWindow() throws {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        let window = try XCTUnwrap(menu.items.first { $0.submenu?.title == "Окно" }?.submenu)
        let close = try XCTUnwrap(window.items.first { $0.title == "Закрыть" })
        XCTAssertEqual(close.keyEquivalent, "w")
        XCTAssertEqual(close.keyEquivalentModifierMask, [.command])
        // Закрытие окна идёт через стандартный performClose: приложение и запись продолжают работать.
        XCTAssertEqual(close.action, #selector(NSWindow.performClose(_:)))
        XCTAssertNotEqual(close.action, #selector(NSApplication.terminate(_:)))
    }

    func testQuitIsNamedLikeTheMenuBarItemAndConfirmationIsDecidedByTheDelegate() throws {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        let quit = try XCTUnwrap(allItems(in: menu).first { $0.action == #selector(NSApplication.terminate(_:)) })
        XCTAssertTrue(quit.title.hasPrefix("Закрыть "), quit.title)
        XCTAssertFalse(allTitles(in: menu).contains { $0.hasPrefix("Завершить ") || $0.hasPrefix("Выйти из ") })
        XCTAssertEqual(quit.keyEquivalent, "q")
    }

    func testHelpMenuIsLastAndLeadsToExistingHelpPages() throws {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        XCTAssertEqual(menu.items.last?.submenu?.title, "Справка")
        let help = try XCTUnwrap(menu.items.last?.submenu)
        XCTAssertEqual(help.items.map(\.title), ["Справка GRAF", "Если слышна только одна сторона"])
        XCTAssertEqual(help.items[0].action, #selector(AppLifecycleDelegate.openHelp(_:)))
        XCTAssertEqual(help.items[1].action, #selector(AppLifecycleDelegate.openOneSidedAudioHelp(_:)))
    }

    func testHelpLinksUseOnlyPublicPagesWithoutQueryOrUserData() throws {
        let base = try XCTUnwrap(URL(string: "https://rec.2brain.pro"))
        XCTAssertEqual(HelpLinks.url(for: .help, baseURL: base)?.absoluteString, "https://rec.2brain.pro/help")
        XCTAssertEqual(
            HelpLinks.url(for: .oneSidedAudio, baseURL: base)?.absoluteString,
            "https://rec.2brain.pro/help/na-mac-slyshno-tolko-odnu-storonu"
        )
        // Лишние части адреса (путь, параметры, логин) в ссылку справки не попадают.
        let noisy = try XCTUnwrap(URL(string: "https://user:pw@example.test:8443/cabinet?token=secret#x"))
        let url = try XCTUnwrap(HelpLinks.url(for: .help, baseURL: noisy))
        XCTAssertEqual(url.absoluteString, "https://example.test:8443/help")
        XCTAssertNil(HelpLinks.url(for: .help, baseURL: try XCTUnwrap(URL(string: "file:///tmp/x"))))
        XCTAssertNil(HelpLinks.url(for: .help, baseURL: try XCTUnwrap(URL(string: "javascript:alert(1)"))))
    }

    func testDockMenuMirrorsRecordingMenuStateAndNeverEnablesStopWithoutRecording() throws {
        let idle = AppMenuBuilder.makeDockMenu(
            target: NSObject(),
            state: RecordingMenuState.resolve(DesktopControlSnapshot())
        )
        XCTAssertEqual(idle.items.map(\.title), ["Начать запись", "Остановить запись", "Выключить микрофон"])
        XCTAssertEqual(idle.items.map(\.isEnabled), [true, false, false])

        var snapshot = DesktopControlSnapshot()
        snapshot.session = Self.session(.paused)
        let paused = AppMenuBuilder.makeDockMenu(target: NSObject(), state: RecordingMenuState.resolve(snapshot))
        XCTAssertEqual(paused.items.map(\.title), ["Начать запись", "Остановить запись", "Включить микрофон"])
        XCTAssertEqual(paused.items.map(\.isEnabled), [false, true, true])
        XCTAssertEqual(paused.items[1].action, #selector(AppLifecycleDelegate.stopRecordingFromMenu(_:)))
    }

    func testDockBadgeShowsOnlyWhileRecordingIsRunning() {
        XCTAssertEqual(DockRecordingIndicator.badgeLabel(for: .recording), "Запись")
        XCTAssertEqual(DockRecordingIndicator.badgeLabel(for: .paused), "Запись")
        XCTAssertEqual(DockRecordingIndicator.badgeLabel(for: .degraded), "Запись")
        for state in [GrafTrayRecordingState.idle, .starting, .failed, .stopping] {
            XCTAssertNil(DockRecordingIndicator.badgeLabel(for: state), "\(state)")
        }
    }

    // MARK: - Состояние пунктов меню «Запись» (матрица F294)

    func testRecordingMenuStateFollowsCanonicalMatrix() {
        @MainActor func state(_ session: CaptureSessionState?, transitioning: Bool = false, stopping: Bool = false) -> RecordingMenuState {
            var snapshot = DesktopControlSnapshot()
            snapshot.session = session.map { Self.session($0) }
            snapshot.transitioning = transitioning
            snapshot.stopping = stopping
            return RecordingMenuState.resolve(snapshot)
        }

        let idle = state(nil)
        XCTAssertEqual([idle.canStart, idle.canStop, idle.canToggleMicrophone], [true, false, false])
        XCTAssertEqual(idle.microphoneTitle, "Выключить микрофон")

        let detecting = state(.detecting)
        XCTAssertEqual([detecting.canStart, detecting.canStop], [true, false])

        let starting = state(.starting, transitioning: true)
        XCTAssertEqual([starting.canStart, starting.canStop, starting.canToggleMicrophone], [false, true, false])

        let active = state(.active)
        XCTAssertEqual([active.canStart, active.canStop, active.canToggleMicrophone], [false, true, true])
        XCTAssertEqual(active.microphoneTitle, "Выключить микрофон")
        XCTAssertEqual(active.microphoneAction, .pause)

        let paused = state(.paused)
        XCTAssertEqual([paused.canStart, paused.canStop, paused.canToggleMicrophone], [false, true, true])
        XCTAssertEqual(paused.microphoneTitle, "Включить микрофон")
        XCTAssertEqual(paused.microphoneAction, .resume)

        let degraded = state(.degraded)
        XCTAssertEqual([degraded.canStart, degraded.canStop, degraded.canToggleMicrophone], [false, true, false])

        let stopping = state(.stopping, transitioning: true, stopping: true)
        XCTAssertEqual([stopping.canStart, stopping.canStop, stopping.canToggleMicrophone], [false, false, false])

        for finished in [CaptureSessionState.stopped, .finalized, .failed] {
            let result = state(finished)
            XCTAssertEqual([result.canStart, result.canStop, result.canToggleMicrophone], [true, false, false], "\(finished)")
        }
    }

    func testRecordingMenuStateDoesNotToggleMicrophoneWhileTransitioning() {
        var snapshot = DesktopControlSnapshot()
        snapshot.session = Self.session(.active)
        snapshot.transitioning = true
        XCTAssertFalse(RecordingMenuState.resolve(snapshot).canToggleMicrophone)
    }

    private static func session(_ state: CaptureSessionState) -> CaptureSession {
        CaptureSession(
            id: "menu-\(state.rawValue)",
            mode: .audioRecording,
            state: state,
            sourceAppEligibility: .eligible,
            policySnapshotRef: "policy",
            triggerEvidence: [:],
            visibleIndicatorState: .active,
            stopActionAvailable: true,
            bufferSummaryId: nil,
            startedAt: Date(timeIntervalSince1970: 1_000),
            stoppedAt: nil
        )
    }

    func testZoomMenuHasOneVisibleIncreaseAndZeroConflict() throws {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        let viewItems = try XCTUnwrap(menu.items.first { $0.submenu?.title == "Вид" }?.submenu?.items)
        XCTAssertEqual(viewItems.filter { $0.title == "Увеличить масштаб кабинета" }.count, 1)
        XCTAssertEqual(viewItems.filter { $0.keyEquivalent == "0" }.map(\.title), ["Сбросить масштаб кабинета"])
        XCTAssertFalse(viewItems.contains { $0.keyEquivalent == "0" && $0.title != "Сбросить масштаб кабинета" })
    }

    private func allItems(in menu: NSMenu) -> [NSMenuItem] {
        menu.items + menu.items.flatMap { item in item.submenu.map(allItems(in:)) ?? [] }
    }

    private func allTitles(in menu: NSMenu) -> Set<String> {
        Set(allItems(in: menu).map(\.title))
    }
}
