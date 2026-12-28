import XCTest
@testable import TwoBrainRecAppCore

final class BrowserExtensionBridgeInstallerTests: XCTestCase {
    private var tempDir: URL!

    override func setUpWithError() throws {
        tempDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("graf-bridge-installer-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        if let tempDir {
            try? FileManager.default.removeItem(at: tempDir)
        }
    }

    private func makeHelper() throws -> URL {
        let helper = tempDir.appendingPathComponent("graf-browser-bridge-host")
        try Data("#!/bin/sh\nexit 0\n".utf8).write(to: helper)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: helper.path)
        return helper
    }

    private func syntheticBrowsers() -> [BrowserBridgeDescriptor] {
        BrowserBridgeDescriptor.macOSBrowsers.map { browser in
            BrowserBridgeDescriptor(
                kind: browser.kind,
                appPaths: [],
                appSupportRelativeDir: browser.appSupportRelativeDir,
                nativeMessagingRelativeDir: browser.nativeMessagingRelativeDir,
                externalExtensionsRelativeDir: browser.externalExtensionsRelativeDir,
                externalUpdateURLKind: browser.externalUpdateURLKind
            )
        }
    }

    func testProvisionsFirefoxAndChromiumWithStrictSeparateSchemas() throws {
        let appSupport = tempDir.appendingPathComponent("Application Support", isDirectory: true)
        let helper = try makeHelper()
        // Создаём профили Chrome, Edge, Yandex и Firefox.
        for rel in ["Google/Chrome", "Microsoft Edge", "Yandex/YandexBrowser", "Mozilla"] {
            try FileManager.default.createDirectory(
                at: appSupport.appendingPathComponent(rel, isDirectory: true),
                withIntermediateDirectories: true
            )
        }

        let chromeID = String(repeating: "a", count: 32)
        let edgeID = String(repeating: "b", count: 32)
        let config = BrowserExtensionDistributionConfig(
            schemaVersion: 1,
            nativeHostName: "pro.2brain.graf.bridge",
            firefoxExtensionId: "bridge@graf.2brain.pro",
            chromeWebStoreExtensionId: chromeID,
            edgeAddonsExtensionId: edgeID,
            chromeWebStoreUrl: "https://chromewebstore.google.com/detail/\(chromeID)",
            edgeAddonsUrl: "https://microsoftedge.microsoft.com/addons/detail/\(edgeID)",
            firefoxAmoUrl: "https://addons.mozilla.org/firefox/addon/graf-meeting-bridge/",
            privacyPolicyUrl: "https://rec.2brain.pro/privacy/extension"
        )

        var version = "2026.12.21.6"
        let installer = BrowserExtensionBridgeInstaller(
            userApplicationSupportURL: appSupport,
            browsers: syntheticBrowsers(),
            config: config,
            helperExecutableURLProvider: { helper },
            appVersionProvider: { version },
            extraChromiumIDsProvider: { [] },
            stateURL: tempDir.appendingPathComponent("state.json")
        )

        let status = installer.provisionIfNeeded()
        XCTAssertNil(status.error)
        XCTAssertEqual(Set(status.detectedBrowsers), [.chrome, .edge, .yandex, .firefox])
        XCTAssertEqual(Set(status.registeredBrowsers), [.chrome, .edge, .yandex, .firefox])
        XCTAssertEqual(Set(status.externalExtensionPromptBrowsers), [.chrome, .edge, .yandex])
        XCTAssertFalse(status.waitingForStoreIDs)

        // Chrome manifest must have allowed_origins ONLY.
        let chromeManifestURL = appSupport.appendingPathComponent("Google/Chrome/NativeMessagingHosts/pro.2brain.graf.bridge.json")
        let chromeObj = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: chromeManifestURL)) as? [String: Any]
        )
        XCTAssertEqual(chromeObj["allowed_origins"] as? [String], [
            "chrome-extension://\(chromeID)/",
            "chrome-extension://\(edgeID)/"
        ])
        XCTAssertNil(chromeObj["allowed_extensions"])

        // Firefox manifest must have allowed_extensions ONLY.
        let fxManifestURL = appSupport.appendingPathComponent("Mozilla/NativeMessagingHosts/pro.2brain.graf.bridge.json")
        let fxObj = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: fxManifestURL)) as? [String: Any]
        )
        XCTAssertEqual(fxObj["allowed_extensions"] as? [String], ["bridge@graf.2brain.pro"])
        XCTAssertNil(fxObj["allowed_origins"])

        // External Extensions JSON points to Chrome Web Store for Chrome/Yandex and Edge Add-ons for Edge.
        let chromeExtURL = appSupport.appendingPathComponent("Google/Chrome/External Extensions/\(chromeID).json")
        let chromeExtObj = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: chromeExtURL)) as? [String: Any]
        )
        XCTAssertEqual(chromeExtObj["external_update_url"] as? String, BrowserExtensionBridgeInstaller.chromeUpdateURL)

        let edgeExtURL = appSupport.appendingPathComponent("Microsoft Edge/External Extensions/\(edgeID).json")
        let edgeExtObj = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: edgeExtURL)) as? [String: Any]
        )
        XCTAssertEqual(edgeExtObj["external_update_url"] as? String, BrowserExtensionBridgeInstaller.edgeUpdateURL)

        // Version bump triggers clean re-check (idempotent).
        version = "2026.12.22.1"
        let updated = installer.provisionIfNeeded()
        XCTAssertEqual(updated.appVersion, "2026.12.22.1")
        XCTAssertEqual(Set(updated.registeredBrowsers), [.chrome, .edge, .yandex, .firefox])

        // Uninstall removes only GRAF-owned files and preserves foreign manifests.
        let foreignManifest = appSupport.appendingPathComponent("Vivaldi/NativeMessagingHosts/pro.2brain.graf.bridge.json")
        try FileManager.default.createDirectory(at: foreignManifest.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("{\"name\":\"pro.2brain.graf.bridge\",\"description\":\"Other app\"}".utf8).write(to: foreignManifest)

        installer.uninstall()
        XCTAssertFalse(FileManager.default.fileExists(atPath: chromeManifestURL.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: fxManifestURL.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: chromeExtURL.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: foreignManifest.path))
    }

    func testDevChannelDoesNotHijackProdManifestAndUninstallPreservesForeignExternalJson() throws {
        let appSupport = tempDir.appendingPathComponent("Application Support", isDirectory: true)
        let prodHelper = tempDir.appendingPathComponent("GRAF.app/Contents/Helpers/graf-browser-bridge-host")
        let devHelper = tempDir.appendingPathComponent("GRAF Dev.app/Contents/Helpers/graf-browser-bridge-host")
        for h in [prodHelper, devHelper] {
            try FileManager.default.createDirectory(at: h.deletingLastPathComponent(), withIntermediateDirectories: true)
            try Data("#!/bin/sh\nexit 0\n".utf8).write(to: h)
            try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: h.path)
        }
        try FileManager.default.createDirectory(at: appSupport.appendingPathComponent("Google/Chrome", isDirectory: true), withIntermediateDirectories: true)
        let extID = String(repeating: "d", count: 32)
        let cfg = BrowserExtensionDistributionConfig(
            schemaVersion: 1,
            nativeHostName: "pro.2brain.graf.bridge",
            firefoxExtensionId: "bridge@graf.2brain.pro",
            chromeWebStoreExtensionId: extID,
            edgeAddonsExtensionId: "",
            chromeWebStoreUrl: "",
            edgeAddonsUrl: "",
            firefoxAmoUrl: "",
            privacyPolicyUrl: "https://rec.2brain.pro/privacy/extension"
        )
        let prodInstaller = BrowserExtensionBridgeInstaller(
            userApplicationSupportURL: appSupport,
            browsers: syntheticBrowsers(),
            config: cfg,
            channel: .production,
            helperExecutableURLProvider: { prodHelper },
            appVersionProvider: { "2026.12.21.6" },
            extraChromiumIDsProvider: { [] },
            stateURL: tempDir.appendingPathComponent("prod-state.json")
        )
        _ = prodInstaller.provisionIfNeeded()
        let devInstaller = BrowserExtensionBridgeInstaller(
            userApplicationSupportURL: appSupport,
            browsers: syntheticBrowsers(),
            config: cfg,
            channel: .installedDev,
            helperExecutableURLProvider: { devHelper },
            appVersionProvider: { "2026.12.21.6" },
            extraChromiumIDsProvider: { [] },
            stateURL: tempDir.appendingPathComponent("dev-state.json")
        )
        _ = devInstaller.provisionIfNeeded()
        let manifestURL = appSupport.appendingPathComponent("Google/Chrome/NativeMessagingHosts/pro.2brain.graf.bridge.json")
        let obj = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: manifestURL)) as? [String: Any])
        XCTAssertEqual(obj["path"] as? String, prodHelper.path)

        // Foreign External Extensions JSON must not be deleted by uninstall.
        let extURL = appSupport.appendingPathComponent("Google/Chrome/External Extensions/\(extID).json")
        try Data("{\"external_update_url\":\"https://other.invalid/crx\"}".utf8).write(to: extURL)
        devInstaller.uninstall()
        XCTAssertTrue(FileManager.default.fileExists(atPath: manifestURL.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: extURL.path))
    }

    func testEmptyStoreIDsSkipsInvalidChromiumManifestButRegistersFirefoxAndDevOverride() throws {
        let appSupport = tempDir.appendingPathComponent("Application Support", isDirectory: true)
        let helper = try makeHelper()
        for rel in ["Google/Chrome", "Mozilla"] {
            try FileManager.default.createDirectory(
                at: appSupport.appendingPathComponent(rel, isDirectory: true),
                withIntermediateDirectories: true
            )
        }

        let installerNoIDs = BrowserExtensionBridgeInstaller(
            userApplicationSupportURL: appSupport,
            browsers: syntheticBrowsers(),
            config: .defaultConfig,
            helperExecutableURLProvider: { helper },
            appVersionProvider: { "2026.12.21.6" },
            extraChromiumIDsProvider: { [] },
            stateURL: tempDir.appendingPathComponent("state1.json")
        )
        let s1 = installerNoIDs.provisionIfNeeded()
        XCTAssertTrue(s1.waitingForStoreIDs)
        XCTAssertEqual(s1.registeredBrowsers, [.firefox])
        XCTAssertFalse(FileManager.default.fileExists(
            atPath: appSupport.appendingPathComponent("Google/Chrome/NativeMessagingHosts/pro.2brain.graf.bridge.json").path
        ))

        let devID = String(repeating: "c", count: 32)
        let installerWithDev = BrowserExtensionBridgeInstaller(
            userApplicationSupportURL: appSupport,
            browsers: syntheticBrowsers(),
            config: .defaultConfig,
            helperExecutableURLProvider: { helper },
            appVersionProvider: { "2026.12.21.6" },
            extraChromiumIDsProvider: { [devID] },
            stateURL: tempDir.appendingPathComponent("state2.json")
        )
        let s2 = installerWithDev.provisionIfNeeded()
        XCTAssertFalse(s2.waitingForStoreIDs)
        XCTAssertEqual(Set(s2.registeredBrowsers), [.chrome, .firefox])
    }

    func testBundledDistributionConfigLoads() {
        let loaded = BrowserExtensionDistributionConfig.loadBundled(resourceURL: nil)
        XCTAssertEqual(loaded.nativeHostName, "pro.2brain.graf.bridge")
        XCTAssertEqual(loaded.firefoxExtensionId, "bridge@graf.2brain.pro")
        XCTAssertEqual(loaded.privacyPolicyUrl, "https://rec.2brain.pro/privacy/extension")
    }
}
