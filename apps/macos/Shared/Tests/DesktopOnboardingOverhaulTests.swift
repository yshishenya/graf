import Foundation
import XCTest
@testable import TwoBrainRecAppCore
@testable import TwoBrainRecShared

final class DesktopOnboardingOverhaulTests: XCTestCase {
    @MainActor
    func testBrowserAuthPkceS256MatchesRfc7636() {
        let verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        let expected = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        XCTAssertEqual(DesktopBrowserAuthController.pkceS256Challenge(for: verifier), expected)

        let generated = DesktopBrowserAuthController.generateCodeVerifier()
        XCTAssertGreaterThanOrEqual(generated.count, 43)
        XCTAssertFalse(generated.contains("+"))
        XCTAssertFalse(generated.contains("/"))
        XCTAssertFalse(generated.contains("="))
    }

    @MainActor
    func testBrowserAuthSchemeAndCallbackParsing() {
        let prodURL = URL(string: "https://rec.2brain.pro")!
        let localURL = URL(string: "http://127.0.0.1:8000")!
        let localhostURL = URL(string: "http://localhost:8000")!

        XCTAssertEqual(DesktopBrowserAuthController.desktopScheme(for: prodURL), "grafrec")
        XCTAssertEqual(DesktopBrowserAuthController.desktopScheme(for: localURL), "grafrec-dev")
        XCTAssertEqual(DesktopBrowserAuthController.desktopScheme(for: localhostURL), "grafrec-dev")

        let validProd = URL(string: "grafrec://auth?code=abc123_XYZ-4567890")!
        let validDev = URL(string: "grafrec-dev://auth?code=dev_code_987654321")!
        let wrongHost = URL(string: "grafrec://meeting?code=abc123_XYZ-4567890")!
        let wrongScheme = URL(string: "https://rec.2brain.pro/auth?code=abc123")!
        let emptyCode = URL(string: "grafrec://auth?code=")!

        XCTAssertEqual(DesktopBrowserAuthController.parseAuthCallbackCode(from: validProd), "abc123_XYZ-4567890")
        XCTAssertEqual(DesktopBrowserAuthController.parseAuthCallbackCode(from: validDev), "dev_code_987654321")
        XCTAssertNil(DesktopBrowserAuthController.parseAuthCallbackCode(from: wrongHost))
        XCTAssertNil(DesktopBrowserAuthController.parseAuthCallbackCode(from: wrongScheme))
        XCTAssertNil(DesktopBrowserAuthController.parseAuthCallbackCode(from: emptyCode))
    }

    func testInstallLocationCheckDistinguishesApplicationsFromTempVolumes() {
        XCTAssertTrue(
            DesktopAppInstallLocation.isInApplicationsFolder(URL(fileURLWithPath: "/Applications/GRAF.app"))
        )
        XCTAssertTrue(
            DesktopAppInstallLocation.isInApplicationsFolder(
                URL(fileURLWithPath: NSHomeDirectory() + "/Applications/GRAF.app")
            )
        )
        XCTAssertFalse(
            DesktopAppInstallLocation.isInApplicationsFolder(URL(fileURLWithPath: "/Volumes/GRAF/GRAF.app"))
        )
        XCTAssertFalse(
            DesktopAppInstallLocation.isInApplicationsFolder(
                URL(fileURLWithPath: NSHomeDirectory() + "/Downloads/GRAF.app")
            )
        )
    }

    func testCabinetRoutePolicyAllowsDemoAndOnboardingEndpoints() {
        let baseURL = URL(string: "https://rec.2brain.pro")!
        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)

        for path in [
            "/desktop/meetings/demo",
            "/meetings/demo",
            "/desktop/onboarding/state",
            "/onboarding/state",
            "/onboarding/demo-audio.wav",
        ] {
            let candidate = baseURL.appendingPathComponent(String(path.dropFirst()))
            XCTAssertEqual(
                policy.decision(for: candidate).decision,
                .allow,
                "Expected route policy to allow \(path)"
            )
        }
    }

    @MainActor
    func testPermissionOnboardingPromotesRestartWhenSystemAudioIsStale() {
        let state = DesktopPermissionOnboardingStatus(
            microphone: .granted,
            systemAudio: .stale
        )
        XCTAssertEqual(state.nextPermission, .systemAudio)
        XCTAssertFalse(state.isReady)
        XCTAssertEqual(state.completedCount, 1)
    }

    func testLocalInstallerScriptIncludesAutoLaunchAndRussianVersionCheck() throws {
        let root = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent() // Tests
            .deletingLastPathComponent() // Shared
            .deletingLastPathComponent() // macos
        let scriptURL = root.appendingPathComponent("Installer/Scripts/build-local-installer.sh")
        let text = try String(contentsOf: scriptURL, encoding: .utf8)

        XCTAssertTrue(text.contains("COMMAND_LINE_INSTALL"))
        XCTAssertTrue(text.contains("launchctl asuser"))
        XCTAssertTrue(text.contains("InstallationCheck"))
        XCTAssertTrue(text.contains("14.5"))
    }

    @MainActor
    func testWizardV2HasThreeConciseStepsAndMenuEntries() {
        XCTAssertEqual(DesktopOnboardingWizardStep.allCases, [.sound, .workflow, .calendar])
        XCTAssertEqual(DesktopOnboardingWizardStep.totalCount, 3)
        XCTAssertEqual(DesktopOnboardingAutoRecordPreset.ask.badge, "По умолчанию")
        for preset in DesktopOnboardingAutoRecordPreset.allCases {
            XCTAssertFalse(preset.title.contains("ё") || preset.title.contains("Ё"))
            XCTAssertFalse(preset.detail.contains("ё") || preset.detail.contains("Ё"))
        }
        let target = NSObject()
        let menu = AppMenuBuilder.makeMenu(zoomTarget: target)
        let appSubmenu = menu.items.first?.submenu
        XCTAssertNotNil(appSubmenu?.items.first { $0.title == "Настройка и проверка звука…" })
        let previewItem = appSubmenu?.items.first { $0.title == "Предпросмотр всей настройки…" }
        XCTAssertNotNil(previewItem)
        XCTAssertEqual(previewItem?.isAlternate, true)
    }

    @MainActor
    func testPermissionVisualGuideFramesCoverDragDropAndReduceMotion() {
        let start = PermissionVisualGuideFrame.systemAudio(phase: 0.05, reduceMotion: false)
        XCTAssertEqual(start.iconOffset, .zero)
        XCTAssertEqual(start.droppedRowOpacity, 0.0, accuracy: 0.001)
        XCTAssertEqual(start.toggleProgress, 0.0, accuracy: 0.001)

        let midDrag = PermissionVisualGuideFrame.systemAudio(phase: 0.42, reduceMotion: false)
        XCTAssertGreaterThan(midDrag.iconOffset.width, 90)
        XCTAssertGreaterThan(midDrag.targetHighlight, 0.5)

        let toggledOn = PermissionVisualGuideFrame.systemAudio(phase: 0.85, reduceMotion: false)
        XCTAssertEqual(toggledOn.droppedRowOpacity, 1.0, accuracy: 0.001)
        XCTAssertEqual(toggledOn.toggleProgress, 1.0, accuracy: 0.001)
        // Курсор в момент клика попадает в центр тумблера (234.5, 74)
        XCTAssertEqual(37.0 + toggledOn.cursorOffset.width, 234.5, accuracy: 0.5)
        XCTAssertEqual(63.0 + toggledOn.cursorOffset.height, 74.0, accuracy: 0.5)

        let nanSafe = PermissionVisualGuideFrame.systemAudio(phase: .nan, reduceMotion: false)
        XCTAssertTrue(nanSafe.iconOffset.width.isFinite)
        XCTAssertTrue(nanSafe.toggleProgress.isFinite)
        let infSafe = PermissionVisualGuideFrame.microphone(phase: .infinity, reduceMotion: false)
        XCTAssertTrue(infSafe.toggleProgress.isFinite)

        let reduced = PermissionVisualGuideFrame.systemAudio(phase: 0.0, reduceMotion: true)
        XCTAssertEqual(reduced.droppedRowOpacity, 1.0, accuracy: 0.001)
        XCTAssertEqual(reduced.toggleProgress, 1.0, accuracy: 0.001)
        XCTAssertEqual(reduced.cursorOpacity, 0.0, accuracy: 0.001)

        let micOff = PermissionVisualGuideFrame.microphone(phase: 0.20, reduceMotion: false)
        XCTAssertEqual(micOff.toggleProgress, 0.0, accuracy: 0.001)
        let micOn = PermissionVisualGuideFrame.microphone(phase: 0.70, reduceMotion: false)
        XCTAssertEqual(micOn.toggleProgress, 1.0, accuracy: 0.001)
        let micReduced = PermissionVisualGuideFrame.microphone(phase: 0.0, reduceMotion: true)
        XCTAssertEqual(micReduced.toggleProgress, 1.0, accuracy: 0.001)
    }

    @MainActor
    func testDraggableAppBundleDoesNotMoveCompanionWindowAndUsesNSURL() {
        let url = URL(fileURLWithPath: "/Applications/GRAF.app")
        let view = DraggableAppBundleNSView(bundleURL: url, appName: "GRAF")
        XCTAssertFalse(view.mouseDownCanMoveWindow)
        XCTAssertTrue(view.acceptsFirstMouse(for: nil))
        XCTAssertTrue(view.isAccessibilityElement())
        XCTAssertEqual(view.accessibilityRole(), .button)
        XCTAssertNotNil(view.accessibilityLabel())

        let writer = DraggableAppBundleNSView.makeDraggingPasteboardWriter(for: url)
        let nsURL = writer as? NSURL
        XCTAssertNotNil(nsURL)
        XCTAssertEqual(nsURL?.path, "/Applications/GRAF.app")

        let sysAudioSnap = PermissionCompanionSnapshot(
            step: .systemAudio,
            state: .denied,
            applicationName: "GRAF",
            restartAvailable: true,
            inApplicationsFolder: true
        )
        let grantedSnap = PermissionCompanionSnapshot(
            step: .systemAudio,
            state: .granted,
            applicationName: "GRAF",
            restartAvailable: true,
            inApplicationsFolder: true
        )
        XCTAssertGreaterThan(
            DesktopPermissionCompanionController.panelHeight(for: sysAudioSnap),
            DesktopPermissionCompanionController.panelHeight(for: grantedSnap)
        )

        // При росте высоты вблизи нижнего края экрана карточка не уходит под Dock
        let visible = NSRect(x: 0, y: 40, width: 1440, height: 860)
        let nearBottom = NSRect(x: 1100, y: 60, width: 324, height: 158)
        let expanded = DesktopPermissionCompanionController.resizedFrame(
            from: nearBottom,
            width: 324,
            height: 360,
            visibleFrame: visible
        )
        XCTAssertGreaterThanOrEqual(expanded.minY, visible.minY + 16)
        XCTAssertLessThanOrEqual(expanded.maxY, visible.maxY - 16)
    }

    @MainActor
    func testMicrophoneCompanionCopyHasNoDragMentionAndSupportsUnknownFallback() {
        let micDenied = PermissionCompanionSnapshot(
            step: .microphone,
            state: .denied,
            applicationName: "GRAF",
            restartAvailable: true,
            inApplicationsFolder: true
        )
        let micUnknown = PermissionCompanionSnapshot(
            step: .microphone,
            state: .unknown,
            applicationName: "GRAF",
            restartAvailable: true,
            inApplicationsFolder: true
        )
        let sysAudio = PermissionCompanionSnapshot(
            step: .systemAudio,
            state: .denied,
            applicationName: "GRAF",
            restartAvailable: true,
            inApplicationsFolder: true
        )

        let deniedText = DesktopPermissionCompanionController.helperText(for: micDenied)
        let unknownText = DesktopPermissionCompanionController.helperText(for: micUnknown)
        let sysAudioText = DesktopPermissionCompanionController.helperText(for: sysAudio)

        XCTAssertFalse(deniedText.localizedCaseInsensitiveContains("тащить"))
        XCTAssertFalse(unknownText.localizedCaseInsensitiveContains("тащить"))
        XCTAssertTrue(deniedText.contains("переключатель"))
        XCTAssertTrue(unknownText.contains("Запросить доступ"))
        XCTAssertFalse(DesktopPermissionCompanionController.showsRetryRequestMenuItem(for: micDenied))
        XCTAssertTrue(DesktopPermissionCompanionController.showsRetryRequestMenuItem(for: micUnknown))
        XCTAssertTrue(DesktopPermissionCompanionController.showsRetryRequestMenuItem(for: sysAudio))
        for copy in [deniedText, unknownText, sysAudioText] {
            XCTAssertFalse(copy.contains("ё") || copy.contains("Ё"))
        }
        XCTAssertGreaterThan(
            DesktopPermissionCompanionController.panelHeight(for: micUnknown),
            DesktopPermissionCompanionController.panelHeight(for: micDenied)
        )

        // Реальная высота NSHostingView не должна выходить за пределы panelHeight (в т.ч. для "GRAF Dev")
        for appName in ["GRAF", "GRAF Dev"] {
            let snapshots: [PermissionCompanionSnapshot] = [
                PermissionCompanionSnapshot(step: .microphone, state: .denied, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                PermissionCompanionSnapshot(step: .microphone, state: .unknown, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                PermissionCompanionSnapshot(step: .microphone, state: .granted, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                PermissionCompanionSnapshot(step: .systemAudio, state: .denied, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                PermissionCompanionSnapshot(step: .systemAudio, state: .denied, applicationName: appName, restartAvailable: true, inApplicationsFolder: false),
                PermissionCompanionSnapshot(step: .systemAudio, state: .stale, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                PermissionCompanionSnapshot(step: .systemAudio, state: .granted, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
            ]
            for snap in snapshots {
                let measured = DesktopPermissionCompanionController.measuredCardHeight(for: snap)
                let allocated = DesktopPermissionCompanionController.panelHeight(for: snap)
                XCTAssertGreaterThanOrEqual(
                    allocated,
                    measured,
                    "panelHeight (\(allocated)) smaller than fittingSize.height (\(measured)) for \(appName) step=\(snap.step) state=\(snap.state)"
                )
            }
        }

        // update(_:) после dismiss() не должен воскрешать snapshot при скрытой панели
        let controller = DesktopPermissionCompanionController()
        controller.update(micDenied)
        XCTAssertNil(controller.snapshot)
        XCTAssertFalse(controller.isVisible)
    }
}
