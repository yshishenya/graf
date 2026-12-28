import AppKit
import SwiftUI
import TwoBrainRecShared
import XCTest
@testable import TwoBrainRecAppCore

@MainActor
final class DesktopNotificationProtectedConsumerTests: XCTestCase {
    func testUnifiedTitlebarCapsuleRegistersActualVisibleStopAndIndicatorFrame() async throws {
        try F277CardTestSupport.requireScreen()
        let screen = try XCTUnwrap(NSScreen.main)
        let visibleFrame = NSRect(origin: screen.visibleFrame.origin,
            size: NSSize(width: min(1024, screen.visibleFrame.width),
                         height: min(743, screen.visibleFrame.height)))
        let fixture = F277CardFixture()
        fixture.screens = [.init(id: 1, frame: screen.frame, visibleFrame: visibleFrame, isMain: true)]
        fixture.pointer = NSPoint(x: visibleFrame.midX, y: visibleFrame.midY)
        let card = fixture.presenter()
        var stopActions = 0
        let session = CaptureSession(
            id: "f277-protected-consumer",
            mode: .audioRecording,
            state: .active,
            sourceAppEligibility: .eligible,
            policySnapshotRef: "synthetic-policy",
            triggerEvidence: [:],
            visibleIndicatorState: .active,
            stopActionAvailable: true,
            bufferSummaryId: nil,
            startedAt: Date(),
            stoppedAt: nil
        )
        let shell = DesktopMeetingShellView(
            session: session,
            uploadQueueItems: [],
            cabinetConfigured: true,
            cabinetState: .ready,
            onStopRecording: { stopActions += 1 },
            meetingsWorkspace: { Color.clear }
        )
        let host = NSHostingView(rootView: AnyView(shell.environment(\.desktopNotificationCard, card)
            .environment(\.accessibilityEnabled, true)))
        let window = NSWindow(
            contentRect: NSRect(x: visibleFrame.minX,
                                y: visibleFrame.minY + 20,
                                width: min(960, visibleFrame.width - DesktopNotificationCardPresenter.cardWidth
                                    - 2 * DesktopNotificationCardPresenter.horizontalMargin - 16),
                                height: min(600, visibleFrame.height - 100)),
            styleMask: [.titled, .closable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isReleasedWhenClosed = false
        defer {
            card.dismiss()
            host.rootView = AnyView(EmptyView())
            host.layoutSubtreeIfNeeded()
            window.contentView = nil
            window.orderOut(nil)
            window.close()
        }
        window.contentView = host
        window.orderFrontRegardless()
        _ = try await F277CardTestSupport.awaitAppKitState({ false }, timeout: 0.15)

        func currentControlNodes() -> [NSObject] {
            accessibilityNodes([host])
        }

        var matches: [NSObject] = []
        var controlNodes: [NSObject] = []
        for _ in 0..<30 {
            host.layoutSubtreeIfNeeded()
            window.displayIfNeeded()
            controlNodes = currentControlNodes()
            matches = controlNodes.filter {
                role($0) == NSAccessibility.Role.button.rawValue
                    && label($0) == SystemAudioStatusLabels.stopButtonAccessibilityLabel
            }
            if matches.count == 1, let frame = frame(matches[0]), !frame.isEmpty { break }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertTrue(window.isVisible, "Fixture window must actually be visible")
        XCTAssertTrue(window.isOnActiveSpace, "Fixture must be on the active Space")
        XCTAssertEqual(matches.count, 1, "Expected one actual SwiftUI Stop AX element in unified titlebar")
        var stop = try XCTUnwrap(matches.first, "Missing Stop is a fixture/AX failure, not protection RED")
        var stopFrame = try XCTUnwrap(frame(stop), "Actual Stop must expose its screen frame")
        XCTAssertFalse(stopFrame.isEmpty)
        XCTAssertTrue([stopFrame.minX, stopFrame.minY, stopFrame.width, stopFrame.height].allSatisfy { $0.isFinite })
        XCTAssertTrue(window.frame.contains(stopFrame), "Stop must be inside the visible fixture window")

        var resized = window.frame
        resized.size.width -= 80
        window.setFrame(resized, display: true)
        let oldStopFrame = stopFrame
        let followedWindow = try await F277CardTestSupport.awaitAppKitState {
            host.layoutSubtreeIfNeeded()
            controlNodes = currentControlNodes()
            matches = controlNodes.filter {
                self.role($0) == NSAccessibility.Role.button.rawValue
                    && self.label($0) == SystemAudioStatusLabels.stopButtonAccessibilityLabel
            }
            guard matches.count == 1, let currentFrame = self.frame(matches[0]),
                  !currentFrame.isEmpty else { return false }
            return currentFrame != oldStopFrame
        }
        XCTAssertTrue(followedWindow, "Unified titlebar Stop control must track window resize")
        stop = try XCTUnwrap(matches.first)
        stopFrame = try XCTUnwrap(frame(stop))
        XCTAssertTrue(window.frame.contains(stopFrame))

        await Task.yield()
        for _ in 0..<100 where card.protectedFrames.isEmpty {
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        let settledProtectedFrames = card.protectedFrames
        XCTAssertEqual(settledProtectedFrames.count, 1, "Single unified active recording capsule protects status + Stop")
        let statusButtons = controlNodes.filter {
            role($0) == NSAccessibility.Role.button.rawValue
                && identifier($0) == "desktop-meeting-shell-recording-status"
        }
        XCTAssertEqual(statusButtons.count, 1, "Measure the live recording status button independently")
        let statusFrame = try XCTUnwrap(frame(try XCTUnwrap(statusButtons.first)))
        XCTAssertFalse(statusFrame.isEmpty)
        XCTAssertTrue(settledProtectedFrames.contains { $0.insetBy(dx: -1, dy: -1).contains(statusFrame) },
                      "Actual status indicator \(statusFrame) must be protected")
        XCTAssertTrue(settledProtectedFrames.contains { $0.insetBy(dx: -1, dy: -1).contains(stopFrame) },
                      "Actual Stop \(stopFrame) must be protected: \(settledProtectedFrames)")
        let region = try XCTUnwrap(settledProtectedFrames.first)
        XCTAssertLessThan(region.width, window.frame.width)
        XCTAssertLessThan(region.height, 60, "Only the compact recording capsule should be protected")

        let notice = DesktopNotificationCardContent.problem(title: "Проверка размещения",
            message: Array(repeating: "Синтетическая строка проверки", count: 40).joined(separator: "\n"),
            actionTitle: "Открыть", sessionID: "synthetic")
        XCTAssertTrue(card.present(notice, dismissAfter: fixture.now.addingTimeInterval(20), onAction: { _ in }))
        let panel = try XCTUnwrap(card.window)
        let originalPanelFrame = panel.frame
        XCTAssertEqual(originalPanelFrame.maxY, visibleFrame.maxY - 8, accuracy: 1,
                       "Fixture must start at an unobstructed top-right anchor: regions=\(card.protectedFrames)")
        let deadline = card.deadline
        window.setFrameOrigin(NSPoint(x: window.frame.minX + originalPanelFrame.midX - stopFrame.midX,
            y: window.frame.minY))
        host.layoutSubtreeIfNeeded()
        let avoided = try await F277CardTestSupport.awaitAppKitState {
            !card.protectedFrames.isEmpty && card.protectedFrames.allSatisfy { !panel.frame.intersects($0) }
                && panel.frame != originalPanelFrame
        }
        XCTAssertTrue(avoided, "Moving a real Stop into the notification must trigger relocation")
        let movedStop = try XCTUnwrap(frame(stop))
        XCTAssertTrue(originalPanelFrame.intersects(movedStop))
        XCTAssertTrue(visibleFrame.contains(movedStop))
        XCTAssertFalse(panel.frame.intersects(movedStop))
        for protected in card.protectedFrames where panel.frame.maxX > protected.minX && panel.frame.minX < protected.maxX {
            XCTAssertLessThanOrEqual(panel.frame.maxY, protected.minY - 8)
        }
        XCTAssertTrue(card.window === panel)
        XCTAssertEqual(card.deadline, deadline)
        XCTAssertEqual((stop as AnyObject).accessibilityPerformPress?(), true)
        XCTAssertEqual(stopActions, 1, "Actual Stop callback remains reachable and runs once")

        let idleShell = DesktopMeetingShellView(session: nil, uploadQueueItems: [],
            cabinetConfigured: true, cabinetState: .ready,
            meetingsWorkspace: { Color.clear })
        host.rootView = AnyView(idleShell.environment(\.desktopNotificationCard, card)
            .environment(\.accessibilityEnabled, true))
        host.layoutSubtreeIfNeeded()
        let cleared = try await F277CardTestSupport.awaitAppKitState {
            card.protectedFrames.isEmpty && panel.frame == originalPanelFrame
        }
        XCTAssertTrue(cleared, "Ending capture removes its protected region and restores placement")
        XCTAssertTrue(card.window === panel)
        XCTAssertEqual(card.deadline, deadline)
    }

    private func accessibilityNodes(_ roots: [NSObject]) -> [NSObject] {
        var pending = roots
        var seen = Set<ObjectIdentifier>()
        var result: [NSObject] = []
        while let node = pending.popLast() {
            guard seen.insert(ObjectIdentifier(node)).inserted else { continue }
            guard seen.count <= 4096 else {
                XCTFail("Unexpectedly large accessibility tree")
                break
            }
            result.append(node)
            let ax: AnyObject = node
            let children = ax.accessibilityChildren?() ?? []
            pending.append(contentsOf: children.compactMap { $0 as? NSObject })
            pending.append(contentsOf: (ax.accessibilityChildrenInNavigationOrder?() ?? [])
                .compactMap { $0 as? NSObject })
            if let view = node as? NSView { pending.append(contentsOf: view.subviews) }
        }
        return result
    }

    private func identifier(_ node: NSObject) -> String? {
        (node as AnyObject).accessibilityIdentifier?()
    }

    private func label(_ node: NSObject) -> String? {
        (node as AnyObject).accessibilityLabel?()
    }

    private func role(_ node: NSObject) -> String? {
        (node as AnyObject).accessibilityRole?()?.rawValue
    }

    private func frame(_ node: NSObject) -> NSRect? {
        (node as AnyObject).accessibilityFrame?()
    }
}
