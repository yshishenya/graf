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
}
