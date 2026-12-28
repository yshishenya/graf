import Foundation
import TwoBrainRecShared

/// Единый источник постоянных ID и ссылок на магазины для расширения GRAF Meeting Bridge.
public struct BrowserExtensionDistributionConfig: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let nativeHostName: String
    public let firefoxExtensionId: String
    public let chromeWebStoreExtensionId: String
    public let edgeAddonsExtensionId: String
    public let chromeWebStoreUrl: String
    public let edgeAddonsUrl: String
    public let firefoxAmoUrl: String
    public let privacyPolicyUrl: String

    public static let defaultConfig = BrowserExtensionDistributionConfig(
        schemaVersion: 1,
        nativeHostName: MacOSBrowserExtensionBridge.nativeMessagingHostName,
        firefoxExtensionId: "bridge@graf.2brain.pro",
        chromeWebStoreExtensionId: "",
        edgeAddonsExtensionId: "",
        chromeWebStoreUrl: "",
        edgeAddonsUrl: "",
        firefoxAmoUrl: "",
        privacyPolicyUrl: "https://rec.2brain.pro/privacy/extension"
    )

    public static func loadBundled(
        resourceURL: URL? = Bundle.main.resourceURL,
        fileManager: FileManager = .default
    ) -> BrowserExtensionDistributionConfig {
        var candidates: [URL] = []
        if let resourceURL {
            let coreBundle = resourceURL.appendingPathComponent("TwoBrainRecMacOS_TwoBrainRecAppCore.bundle", isDirectory: true)
            candidates.append(coreBundle.appendingPathComponent("Resources/browser-extension-distribution.json"))
            candidates.append(coreBundle.appendingPathComponent("Contents/Resources/browser-extension-distribution.json"))
            candidates.append(resourceURL.appendingPathComponent("browser-extension-distribution.json"))
        }
        // Защита от fatalError в Bundle.module внутри собранного .app (как в MeetingDetectionAppModule).
        if Bundle.main.bundleURL.pathExtension.lowercased() != "app",
           let moduleURL = Bundle.module.url(
               forResource: "browser-extension-distribution",
               withExtension: "json",
               subdirectory: "Resources"
           ) {
            candidates.append(moduleURL)
        }
        for url in candidates where fileManager.fileExists(atPath: url.path) {
            if let data = try? Data(contentsOf: url),
               let decoded = try? JSONDecoder().decode(BrowserExtensionDistributionConfig.self, from: data) {
                return decoded
            }
        }
        return defaultConfig
    }

    public var hasPublishedStoreIDs: Bool {
        !validChromiumExtensionIDs.isEmpty || !firefoxAmoUrl.isEmpty
    }

    public var validChromiumExtensionIDs: [String] {
        [chromeWebStoreExtensionId, edgeAddonsExtensionId]
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
            .filter(Self.isValidChromiumExtensionID)
            .reduce(into: [String]()) { result, item in
                if !result.contains(item) { result.append(item) }
            }
    }

    public static func isValidChromiumExtensionID(_ id: String) -> Bool {
        id.count == 32 && id.unicodeScalars.allSatisfy { $0.value >= 97 && $0.value <= 122 }
    }

    public static func isValidFirefoxExtensionID(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 128 && id.contains("@") && !id.contains(" ")
    }
}

public enum BrowserKind: String, CaseIterable, Equatable, Sendable {
    case chrome
    case yandex
    case edge
    case brave
    case vivaldi
    case opera
    case arc
    case firefox

    public var displayName: String {
        switch self {
        case .chrome: "Google Chrome"
        case .yandex: GrafL10n.tr("browser.yandex")
        case .edge: "Microsoft Edge"
        case .brave: "Brave"
        case .vivaldi: "Vivaldi"
        case .opera: "Opera"
        case .arc: "Arc"
        case .firefox: "Firefox"
        }
    }

    public var isFirefox: Bool { self == .firefox }
}

public struct BrowserBridgeDescriptor: Equatable, Sendable {
    public let kind: BrowserKind
    public let appPaths: [String]
    public let appSupportRelativeDir: String
    public let nativeMessagingRelativeDir: String
    public let externalExtensionsRelativeDir: String?
    public let externalUpdateURLKind: ExternalUpdateURLKind?

    public enum ExternalUpdateURLKind: Equatable, Sendable {
        case chromeWebStore
        case edgeAddons
    }

    public static let macOSBrowsers: [BrowserBridgeDescriptor] = [
        BrowserBridgeDescriptor(
            kind: .chrome,
            appPaths: ["/Applications/Google Chrome.app"],
            appSupportRelativeDir: "Google/Chrome",
            nativeMessagingRelativeDir: "Google/Chrome/NativeMessagingHosts",
            externalExtensionsRelativeDir: "Google/Chrome/External Extensions",
            externalUpdateURLKind: .chromeWebStore
        ),
        BrowserBridgeDescriptor(
            kind: .yandex,
            appPaths: ["/Applications/Yandex.app"],
            appSupportRelativeDir: "Yandex/YandexBrowser",
            nativeMessagingRelativeDir: "Yandex/YandexBrowser/NativeMessagingHosts",
            externalExtensionsRelativeDir: "Yandex/YandexBrowser/External Extensions",
            externalUpdateURLKind: .chromeWebStore
        ),
        BrowserBridgeDescriptor(
            kind: .edge,
            appPaths: ["/Applications/Microsoft Edge.app"],
            appSupportRelativeDir: "Microsoft Edge",
            nativeMessagingRelativeDir: "Microsoft Edge/NativeMessagingHosts",
            externalExtensionsRelativeDir: "Microsoft Edge/External Extensions",
            externalUpdateURLKind: .edgeAddons
        ),
        BrowserBridgeDescriptor(
            kind: .brave,
            appPaths: ["/Applications/Brave Browser.app"],
            appSupportRelativeDir: "BraveSoftware/Brave-Browser",
            nativeMessagingRelativeDir: "BraveSoftware/Brave-Browser/NativeMessagingHosts",
            externalExtensionsRelativeDir: "BraveSoftware/Brave-Browser/External Extensions",
            externalUpdateURLKind: .chromeWebStore
        ),
        BrowserBridgeDescriptor(
            kind: .vivaldi,
            appPaths: ["/Applications/Vivaldi.app"],
            appSupportRelativeDir: "Vivaldi",
            nativeMessagingRelativeDir: "Vivaldi/NativeMessagingHosts",
            externalExtensionsRelativeDir: "Vivaldi/External Extensions",
            externalUpdateURLKind: .chromeWebStore
        ),
        BrowserBridgeDescriptor(
            kind: .opera,
            appPaths: ["/Applications/Opera.app"],
            appSupportRelativeDir: "com.operasoftware.Opera",
            nativeMessagingRelativeDir: "com.operasoftware.Opera/NativeMessagingHosts",
            externalExtensionsRelativeDir: nil,
            externalUpdateURLKind: nil
        ),
        BrowserBridgeDescriptor(
            kind: .arc,
            appPaths: ["/Applications/Arc.app"],
            appSupportRelativeDir: "Arc/User Data",
            nativeMessagingRelativeDir: "Arc/User Data/NativeMessagingHosts",
            externalExtensionsRelativeDir: "Arc/User Data/External Extensions",
            externalUpdateURLKind: .chromeWebStore
        ),
        BrowserBridgeDescriptor(
            kind: .firefox,
            appPaths: ["/Applications/Firefox.app"],
            appSupportRelativeDir: "Mozilla",
            nativeMessagingRelativeDir: "Mozilla/NativeMessagingHosts",
            externalExtensionsRelativeDir: nil,
            externalUpdateURLKind: nil
        )
    ]
}

public struct BrowserExtensionBridgeStatus: Equatable, Sendable {
    public let detectedBrowsers: [BrowserKind]
    public let registeredBrowsers: [BrowserKind]
    public let externalExtensionPromptBrowsers: [BrowserKind]
    public let waitingForStoreIDs: Bool
    public let helperPath: String?
    public let appVersion: String
    public let error: String?

    public var summaryText: String {
        if let error, !error.isEmpty {
            return error
        }
        if detectedBrowsers.isEmpty {
            return GrafL10n.tr("browserBridge.noBrowsers")
        }
        if registeredBrowsers.isEmpty && waitingForStoreIDs {
            return GrafL10n.format("browserBridge.waitingStoreIDs", ["count": "\(detectedBrowsers.count)"])
        }
        return GrafL10n.format(
            "browserBridge.configuredCount",
            ["registered": "\(registeredBrowsers.count)", "detected": "\(detectedBrowsers.count)"]
        )
    }
}

/// Устанавливает и обновляет локальный Native Messaging манифест GRAF во всех
/// установленных браузерах macOS (работает и при .pkg, и при Sparkle-обновлении ZIP).
public final class BrowserExtensionBridgeInstaller: @unchecked Sendable {
    public static let chromeUpdateURL = "https://clients2.google.com/service/update2/crx"
    public static let edgeUpdateURL = "https://edge.microsoft.com/extensionwebstorebase/v1/crx"
    private static let ownershipMarker = "GRAF Desktop meeting metadata bridge"

    private let fileManager: FileManager
    private let userApplicationSupportURL: URL
    private let browsers: [BrowserBridgeDescriptor]
    private let config: BrowserExtensionDistributionConfig
    private let channel: GrafAppChannel
    private let helperExecutableURLProvider: () -> URL?
    private let appVersionProvider: () -> String
    private let extraChromiumIDsProvider: () -> [String]
    private let stateURL: URL
    private let lock = NSLock()
    private var lastStatus: BrowserExtensionBridgeStatus?

    public init(
        fileManager: FileManager = .default,
        userApplicationSupportURL: URL? = nil,
        browsers: [BrowserBridgeDescriptor] = BrowserBridgeDescriptor.macOSBrowsers,
        config: BrowserExtensionDistributionConfig = .loadBundled(),
        channel: GrafAppChannel = .current,
        helperExecutableURLProvider: @escaping () -> URL? = BrowserExtensionBridgeInstaller.defaultHelperExecutableURL,
        appVersionProvider: @escaping () -> String = BrowserExtensionBridgeInstaller.defaultAppVersion,
        extraChromiumIDsProvider: @escaping () -> [String] = BrowserExtensionBridgeInstaller.defaultExtraChromiumIDs,
        stateURL: URL? = nil
    ) {
        self.fileManager = fileManager
        self.userApplicationSupportURL = userApplicationSupportURL
            ?? fileManager.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support", isDirectory: true)
        self.browsers = browsers
        self.config = config
        self.channel = channel
        self.helperExecutableURLProvider = helperExecutableURLProvider
        self.appVersionProvider = appVersionProvider
        self.extraChromiumIDsProvider = extraChromiumIDsProvider
        self.stateURL = stateURL
            ?? MeetingDetectionAppModule.applicationSupportDirectory(fileManager: fileManager, channel: channel)
                .appendingPathComponent("browser-bridge-install-state.json")
    }

    public static func defaultHelperExecutableURL() -> URL? {
        let bundled = Bundle.main.bundleURL
            .appendingPathComponent("Contents/Helpers/graf-browser-bridge-host")
        if FileManager.default.isExecutableFile(atPath: bundled.path) {
            return bundled
        }
        return nil
    }

    public static func defaultAppVersion() -> String {
        (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "dev"
    }

    public static func defaultExtraChromiumIDs() -> [String] {
        guard let raw = ProcessInfo.processInfo.environment["GRAF_BROWSER_EXTENSION_IDS"], !raw.isEmpty else {
            return []
        }
        return raw
            .split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
            .filter(BrowserExtensionDistributionConfig.isValidChromiumExtensionID)
    }

    public var currentConfig: BrowserExtensionDistributionConfig { config }

    public func currentStatus() -> BrowserExtensionBridgeStatus {
        lock.lock()
        let cached = lastStatus
        lock.unlock()
        if let cached { return cached }
        return inspectCurrentStatus(
            detected: detectInstalledBrowsers(),
            helperPath: helperExecutableURLProvider()?.path,
            appVersion: appVersionProvider(),
            chromiumIDs: effectiveChromiumExtensionIDs()
        )
    }

    public func detectInstalledBrowsers() -> [BrowserBridgeDescriptor] {
        browsers.filter { browser in
            let appExists = browser.appPaths.contains { fileManager.fileExists(atPath: $0) }
            let profileURL = userApplicationSupportURL.appendingPathComponent(browser.appSupportRelativeDir, isDirectory: true)
            let profileExists = fileManager.fileExists(atPath: profileURL.path)
            return appExists || profileExists
        }
    }

    public func effectiveChromiumExtensionIDs() -> [String] {
        var ids = config.validChromiumExtensionIDs
        for extra in extraChromiumIDsProvider() where !ids.contains(extra) {
            ids.append(extra)
        }
        return ids
    }

    /// Идемпотентно обновляет манифесты Native Messaging и (когда есть ID из магазинов)
    /// файлы External Extensions для всех установленных браузеров.
    @discardableResult
    public func provisionIfNeeded(force: Bool = false) -> BrowserExtensionBridgeStatus {
        let appVersion = appVersionProvider()
        let helperURL = helperExecutableURLProvider()
        let detected = detectInstalledBrowsers()
        let chromiumIDs = effectiveChromiumExtensionIDs()
        let chromiumOrigins = chromiumIDs.map { "chrome-extension://\($0)/" }

        guard let helperURL else {
            let status = BrowserExtensionBridgeStatus(
                detectedBrowsers: detected.map(\.kind),
                registeredBrowsers: [],
                externalExtensionPromptBrowsers: [],
                waitingForStoreIDs: chromiumIDs.isEmpty,
                helperPath: nil,
                appVersion: appVersion,
                error: GrafL10n.tr("browserBridge.missingHelper")
            )
            storeStatus(status)
            return status
        }

        let desiredFingerprint = "\(appVersion)|\(helperURL.path)|\(chromiumIDs.joined(separator: ","))|\(config.firefoxExtensionId)|\(detected.map(\.kind.rawValue).joined(separator: ","))"
        // Всегда сверяем реальные файлы на диске, чтобы восстановить удалённый или повреждённый манифест.
        _ = readStateFingerprint()

        var registered: [BrowserKind] = []
        var promptBrowsers: [BrowserKind] = []
        var firstError: String?

        for browser in detected {
            let hostDir = userApplicationSupportURL.appendingPathComponent(browser.nativeMessagingRelativeDir, isDirectory: true)
            let manifestURL = hostDir.appendingPathComponent("\(config.nativeHostName).json")

            do {
                let skipDueToProdOwnership = !force && isOwnedByProductionWhileDev(at: manifestURL)
                if skipDueToProdOwnership {
                    registered.append(browser.kind)
                } else if browser.kind.isFirefox {
                    if BrowserExtensionDistributionConfig.isValidFirefoxExtensionID(config.firefoxExtensionId) {
                        let manifest: [String: Any] = [
                            "name": config.nativeHostName,
                            "description": Self.ownershipMarker,
                            "path": helperURL.path,
                            "type": "stdio",
                            "allowed_extensions": [config.firefoxExtensionId]
                        ]
                        try writeJSONIfChanged(manifest, to: manifestURL)
                        registered.append(browser.kind)
                    }
                } else if !chromiumOrigins.isEmpty {
                    let manifest: [String: Any] = [
                        "name": config.nativeHostName,
                        "description": Self.ownershipMarker,
                        "path": helperURL.path,
                        "type": "stdio",
                        "allowed_origins": chromiumOrigins
                    ]
                    try writeJSONIfChanged(manifest, to: manifestURL)
                    registered.append(browser.kind)
                }

                if let extRelDir = browser.externalExtensionsRelativeDir,
                   let updateKind = browser.externalUpdateURLKind {
                    let extEntry = externalExtensionEntry(for: updateKind)
                    if let (extID, updateURL) = extEntry {
                        let extDir = userApplicationSupportURL.appendingPathComponent(extRelDir, isDirectory: true)
                        let extURL = extDir.appendingPathComponent("\(extID).json")
                        let payload: [String: Any] = [
                            "external_update_url": updateURL
                        ]
                        try writeJSONIfChanged(payload, to: extURL)
                        promptBrowsers.append(browser.kind)
                    }
                }
            } catch {
                if firstError == nil {
                    firstError = GrafL10n.format(
                        "browserBridge.updateFailed",
                        ["browser": browser.kind.displayName, "error": error.localizedDescription]
                    )
                }
            }
        }

        if firstError == nil {
            writeStateFingerprint(desiredFingerprint)
        }

        let status = BrowserExtensionBridgeStatus(
            detectedBrowsers: detected.map(\.kind),
            registeredBrowsers: registered,
            externalExtensionPromptBrowsers: promptBrowsers,
            waitingForStoreIDs: chromiumIDs.isEmpty,
            helperPath: helperURL.path,
            appVersion: appVersion,
            error: firstError
        )
        storeStatus(status)
        return status
    }

    /// Удаляет только файлы моста и External Extensions, принадлежащие этому каналу GRAF.
    public func uninstall() {
        let ownedIDs = Set(effectiveChromiumExtensionIDs())
        let ownHelperPath = helperExecutableURLProvider()?.path
        for browser in browsers {
            let manifestURL = userApplicationSupportURL
                .appendingPathComponent(browser.nativeMessagingRelativeDir, isDirectory: true)
                .appendingPathComponent("\(config.nativeHostName).json")
            if isOwnedManifest(at: manifestURL, matchingHelperPath: ownHelperPath) {
                try? fileManager.removeItem(at: manifestURL)
            }
            if let extRelDir = browser.externalExtensionsRelativeDir {
                for extID in ownedIDs {
                    let extURL = userApplicationSupportURL
                        .appendingPathComponent(extRelDir, isDirectory: true)
                        .appendingPathComponent("\(extID).json")
                    if isOwnedExternalExtensionJSON(at: extURL) {
                        try? fileManager.removeItem(at: extURL)
                    }
                }
            }
        }
        try? fileManager.removeItem(at: stateURL)
        lock.lock()
        lastStatus = nil
        lock.unlock()
    }

    public func storeURL(for browser: BrowserKind) -> URL? {
        let raw: String
        switch browser {
        case .firefox:
            raw = config.firefoxAmoUrl
        case .edge:
            raw = config.edgeAddonsUrl.isEmpty ? config.chromeWebStoreUrl : config.edgeAddonsUrl
        default:
            raw = config.chromeWebStoreUrl
        }
        guard !raw.isEmpty, let url = URL(string: raw), url.scheme == "https" else { return nil }
        return url
    }

    private func externalExtensionEntry(for kind: BrowserBridgeDescriptor.ExternalUpdateURLKind) -> (String, String)? {
        switch kind {
        case .edgeAddons:
            let edgeID = config.edgeAddonsExtensionId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if BrowserExtensionDistributionConfig.isValidChromiumExtensionID(edgeID) {
                return (edgeID, Self.edgeUpdateURL)
            }
            let chromeID = config.chromeWebStoreExtensionId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if BrowserExtensionDistributionConfig.isValidChromiumExtensionID(chromeID) {
                return (chromeID, Self.chromeUpdateURL)
            }
            return nil
        case .chromeWebStore:
            let chromeID = config.chromeWebStoreExtensionId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if BrowserExtensionDistributionConfig.isValidChromiumExtensionID(chromeID) {
                return (chromeID, Self.chromeUpdateURL)
            }
            return nil
        }
    }

    private func inspectCurrentStatus(
        detected: [BrowserBridgeDescriptor],
        helperPath: String?,
        appVersion: String,
        chromiumIDs: [String]
    ) -> BrowserExtensionBridgeStatus {
        var registered: [BrowserKind] = []
        var promptBrowsers: [BrowserKind] = []
        for browser in detected {
            let manifestURL = userApplicationSupportURL
                .appendingPathComponent(browser.nativeMessagingRelativeDir, isDirectory: true)
                .appendingPathComponent("\(config.nativeHostName).json")
            if isOwnedManifest(at: manifestURL) {
                registered.append(browser.kind)
            }
            if let extRelDir = browser.externalExtensionsRelativeDir,
               let updateKind = browser.externalUpdateURLKind,
               let (extID, _) = externalExtensionEntry(for: updateKind) {
                let extURL = userApplicationSupportURL
                    .appendingPathComponent(extRelDir, isDirectory: true)
                    .appendingPathComponent("\(extID).json")
                if fileManager.fileExists(atPath: extURL.path) {
                    promptBrowsers.append(browser.kind)
                }
            }
        }
        return BrowserExtensionBridgeStatus(
            detectedBrowsers: detected.map(\.kind),
            registeredBrowsers: registered,
            externalExtensionPromptBrowsers: promptBrowsers,
            waitingForStoreIDs: chromiumIDs.isEmpty,
            helperPath: helperPath,
            appVersion: appVersion,
            error: nil
        )
    }

    private func isOwnedByProductionWhileDev(at url: URL) -> Bool {
        guard channel != .production,
              let data = try? Data(contentsOf: url),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              (object["name"] as? String) == config.nativeHostName,
              (object["description"] as? String) == Self.ownershipMarker,
              let path = object["path"] as? String
        else { return false }
        let components = URL(fileURLWithPath: path).pathComponents
        return components.contains("GRAF.app") && fileManager.isExecutableFile(atPath: path)
    }

    private func isOwnedManifest(at url: URL, matchingHelperPath: String? = nil) -> Bool {
        guard let data = try? Data(contentsOf: url),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              (object["name"] as? String) == config.nativeHostName,
              (object["description"] as? String) == Self.ownershipMarker
        else { return false }
        if let matchingHelperPath, let existingPath = object["path"] as? String {
            return existingPath == matchingHelperPath
        }
        return true
    }

    private func isOwnedExternalExtensionJSON(at url: URL) -> Bool {
        guard let data = try? Data(contentsOf: url),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let updateURL = object["external_update_url"] as? String
        else { return false }
        return updateURL == Self.chromeUpdateURL || updateURL == Self.edgeUpdateURL
    }

    private func writeJSONIfChanged(_ object: [String: Any], to url: URL) throws {
        let data = try JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys])
        if let existing = try? Data(contentsOf: url), existing == data {
            return
        }
        let dir = url.deletingLastPathComponent()
        try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)
        try data.write(to: url, options: .atomic)
        try? fileManager.setAttributes([.posixPermissions: 0o644], ofItemAtPath: url.path)
    }

    private func readStateFingerprint() -> String? {
        guard let data = try? Data(contentsOf: stateURL),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: String]
        else { return nil }
        return object["fingerprint"]
    }

    private func writeStateFingerprint(_ fingerprint: String) {
        let dir = stateURL.deletingLastPathComponent()
        try? fileManager.createDirectory(at: dir, withIntermediateDirectories: true)
        let payload = ["fingerprint": fingerprint]
        if let data = try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys]) {
            try? data.write(to: stateURL, options: .atomic)
        }
    }

    private func storeStatus(_ status: BrowserExtensionBridgeStatus) {
        lock.lock()
        lastStatus = status
        lock.unlock()
    }
}
