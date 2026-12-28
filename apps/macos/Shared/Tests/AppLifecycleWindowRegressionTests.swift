import AppKit
import Foundation
import XCTest
@testable import TwoBrainRecAppCore

final class AppLifecycleWindowRegressionTests: XCTestCase {
    @MainActor
    func testPromptGeometryUsesSharedCardLayout() throws {
        try F277CardTestSupport.requireScreen()
        let fixture = F277CardFixture()
        let presenter = fixture.presenter()
        defer { presenter.dismiss() }
        var closed = 0
        var actions = 0
        XCTAssertTrue(presenter.present(F277CardTestSupport.prompt(),
            onAction: { _ in actions += 1 }, onClose: { closed += 1 }))
        let (view, card) = try F277CardTestSupport.fitted(presenter)
        XCTAssertEqual(card.bounds.width, 380, accuracy: 0.5)
        let close = try F277CardTestSupport.close(view)
        close.performClick(nil)
        close.performClick(nil)
        XCTAssertEqual(closed, 1)
        XCTAssertEqual(actions, 0)
        XCTAssertFalse(presenter.isVisible)
    }

    func testMainWindowReadinessMarkerFollowsVisibilityAttempt() throws {
        let root = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let source = try String(contentsOf: root.appendingPathComponent("RecApp/Sources/AppShell/AppLifecycleDelegate.swift"), encoding: .utf8)
        let methodStart = try XCTUnwrap(source.range(of: "    private func presentMainWindow(reason: String)"))
        let methodEnd = try XCTUnwrap(source.range(of: "    private func configureMainWindowCollectionBehavior", range: methodStart.upperBound..<source.endIndex))
        let method = String(source[methodStart.lowerBound..<methodEnd.lowerBound])
        let newWindowBranch = try XCTUnwrap(method.range(of: "        let window = NSWindow("))
        let branch = String(method[newWindowBranch.lowerBound..<method.endIndex])
        let show = try XCTUnwrap(branch.range(of: "window.makeKeyAndOrderFront(nil)"))
        let order = try XCTUnwrap(branch.range(of: "window.orderFrontRegardless()"))
        let activate = try XCTUnwrap(branch.range(of: "NSApp.activate(ignoringOtherApps: true)"))
        let readinessCall = try XCTUnwrap(branch.range(of: "logMainWindowPresented(reason: reason, window: window, reused: false)"))
        XCTAssertLessThan(show.lowerBound, readinessCall.lowerBound)
        XCTAssertLessThan(order.lowerBound, readinessCall.lowerBound)
        XCTAssertLessThan(activate.lowerBound, readinessCall.lowerBound)
        let reusedBranch = String(method[..<newWindowBranch.lowerBound])
        let reusedReadinessCall = try XCTUnwrap(reusedBranch.range(of: "logMainWindowPresented(reason: reason, window: mainWindow, reused: true)"))
        let reusedActivate = try XCTUnwrap(reusedBranch.range(of: "NSApp.activate(ignoringOtherApps: true)"))
        XCTAssertLessThan(reusedActivate.lowerBound, reusedReadinessCall.lowerBound)
        let helperStart = try XCTUnwrap(method.range(of: "    private func logMainWindowPresented"))
        let helper = String(method[helperStart.lowerBound..<method.endIndex])
        let visibilityGuard = try XCTUnwrap(helper.range(of: "guard window.isVisible else"))
        let helperMarker = try XCTUnwrap(helper.range(of: "event: \"app_main_window_presented\""))
        XCTAssertLessThan(visibilityGuard.lowerBound, helperMarker.lowerBound)
        XCTAssertTrue(helper.contains("event: \"app_main_window_presentation_failed\""))
    }

    func testReopenAndActivationPreserveSelectedWindow() throws {
        let root = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let delegate = try String(contentsOf: root.appendingPathComponent("RecApp/Sources/AppShell/AppLifecycleDelegate.swift"), encoding: .utf8)
        let content = try String(contentsOf: root.appendingPathComponent("RecApp/Sources/AppShell/ContentView.swift"), encoding: .utf8)
        let source = delegate + "\n" + content
        // Compile the actual private executable methods with inert window dependencies.
        // Installed AX acceptance separately verifies AppKit flags and window ordering.
        func method(_ name: String, required: Bool = true) throws -> String {
            let pattern = "(?m)^    (?:private )?func " + name + "\\([\\s\\S]*?^    \\}"
            let expression = try NSRegularExpression(pattern: pattern)
            guard let match = expression.firstMatch(in: source, range: NSRange(source.startIndex..., in: source)),
                  let range = Range(match.range, in: source) else {
                if required { throw NSError(domain: "Missing lifecycle method: " + name, code: 1) }
                return ""
            }
            return String(source[range]).replacingOccurrences(of: "private func", with: "func")
        }
        let activation = try method("applicationDidBecomeActive", required: false)
        let shellStart = try XCTUnwrap(source.range(of: "DesktopMeetingShellView("))
        let callbackExpression = try NSRegularExpression(pattern: "onOpenMeetingDetectionSettings: (\\{[\\s\\S]*?\\n            \\})")
        let callbackMatch = try XCTUnwrap(callbackExpression.firstMatch(in: source,
            range: NSRange(shellStart.upperBound..<source.endIndex, in: source)))
        let callbackRange = try XCTUnwrap(Range(callbackMatch.range(at: 1), in: source))
        let settingsCallback = String(source[callbackRange])
        let script = """
        import Foundation
        final class Window {
            var isVisible = false
            var isKeyWindow = false
            var isMiniaturized = false
            var isOnActiveSpace = true
            var occlusionState: UInt = 0
        }
        extension UInt { var rawValue: UInt { self } }
        final class NSApplication { var windows: [Window] = []; var isActive = true; var delegate: AnyObject? }
        let NSApp = NSApplication()
        enum AppLog { static func writeRaw(event: String, detail: String) {} }
        final class Delegate {
            var mainWindow: Window? = Window()
            var presentations: [String] = []
            var settingsRoutes: [String] = []
            func presentMainWindow(reason: String) { presentations.append(reason) }
            func openSettings(_: Any?) { settingsRoutes.append("generalSettings") }
            func openLocalRecordingSettings() { settingsRoutes.append("localRecordingSettings") }
        \(try method("applicationShouldHandleReopen"))
        \(try method("logWindowVisibility"))
        \(activation)
            func activate() { \(activation.isEmpty ? "" : "applicationDidBecomeActive(Notification(name: Notification.Name(\"active\")))") }
        }
        typealias AppLifecycleDelegate = Delegate
        func check(_ condition: Bool, _ message: String) {
            if !condition { fatalError(message) }
        }
        let delegate = Delegate()
        check(delegate.applicationShouldHandleReopen(NSApp, hasVisibleWindows: false), "Keep normal reopen handling")
        check(delegate.presentations == ["reopen"], "Hidden windows require explicit Dock reopen")
        delegate.presentations = []
        delegate.mainWindow!.isMiniaturized = true
        _ = delegate.applicationShouldHandleReopen(NSApp, hasVisibleWindows: false)
        check(delegate.presentations == ["reopen"], "Minimized main window reaches existing deminiaturize path")
        delegate.presentations = []
        let settings = Window()
        settings.isVisible = true
        settings.isKeyWindow = true
        NSApp.windows = [delegate.mainWindow!, settings]
        _ = delegate.applicationShouldHandleReopen(NSApp, hasVisibleWindows: true)
        check(delegate.presentations.isEmpty, "Notification-selected settings must survive reopen")
        delegate.logWindowVisibility()
        check(delegate.presentations.isEmpty, "Delayed launch check must preserve key settings")
        NSApp.isActive = false
        delegate.logWindowVisibility()
        check(delegate.presentations.isEmpty, "Delayed launch check must not steal focus from another app")
        settings.isVisible = false
        delegate.activate()
        check(delegate.presentations.isEmpty, "Activation alone must not reveal hidden cabinet")
        delegate.logWindowVisibility()
        check(delegate.presentations == ["visibility_recovery"], "Keep startup recovery with no visible windows")
        NSApp.delegate = delegate
        let openMeetingDetectionSettings = \(settingsCallback)
        openMeetingDetectionSettings()
        check(delegate.settingsRoutes == ["localRecordingSettings"], "Capture inspector settings must open native automatic recording, not general cabinet settings")
        """
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let file = directory.appendingPathComponent("lifecycle.swift")
        try script.write(to: file, atomically: true, encoding: .utf8)
        let output = Pipe()
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/xcrun")
        process.arguments = ["swift", "-swift-version", "5", file.path]
        process.standardOutput = output
        process.standardError = output
        try process.run()
        let result = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        XCTAssertEqual(process.terminationStatus, 0, String(decoding: result, as: UTF8.self))
    }
}
