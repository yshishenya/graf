import AppKit
import Darwin
import Foundation
import TwoBrainRecShared
import WebKit

/// Результат запуска локальной CLI-команды без shell.
public struct AgentConnectorProcessResult: Equatable, Sendable {
    public let exitCode: Int32
    public let timedOut: Bool
    public let cancelled: Bool

    public init(exitCode: Int32, timedOut: Bool = false, cancelled: Bool = false) {
        self.exitCode = exitCode
        self.timedOut = timedOut
        self.cancelled = cancelled
    }
}

/// Абстракция запуска локальных процессов для тестирования и отмены активного входа.
public protocol AgentConnectorProcessRunning: Sendable {
    func run(
        executablePath: String,
        arguments: [String],
        environment: [String: String],
        timeoutSeconds: TimeInterval,
        trackCancellation: Bool
    ) async -> AgentConnectorProcessResult

    func cancelActive() async
}

/// Потокобезопасный исполнитель дочерних CLI-процессов без shell (`/bin/sh` никогда не вызывается).
public actor DefaultAgentConnectorProcessRunner: AgentConnectorProcessRunning {
    private var activeProcess: Process?
    private var activeCancelled = false

    public init() {}

    public func cancelActive() async {
        activeCancelled = true
        guard let process = activeProcess, process.isRunning else { return }
        let pid = process.processIdentifier
        process.terminate()
        DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 1.5) {
            if process.isRunning && pid > 0 {
                _ = Darwin.kill(pid, SIGKILL)
            }
        }
    }

    public func run(
        executablePath: String,
        arguments: [String],
        environment: [String: String],
        timeoutSeconds: TimeInterval,
        trackCancellation: Bool
    ) async -> AgentConnectorProcessResult {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: executablePath)
        process.arguments = arguments
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice

        if trackCancellation {
            activeProcess = process
            activeCancelled = false
        }

        let timedOutFlag = LockedFlag()
        let timerBox = SendableTimer(
            DispatchSource.makeTimerSource(queue: DispatchQueue.global(qos: .utility))
        )
        timerBox.timer.schedule(deadline: .now() + timeoutSeconds)
        timerBox.timer.setEventHandler {
            timedOutFlag.set()
            if process.isRunning {
                let pid = process.processIdentifier
                process.terminate()
                DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 1.5) {
                    if process.isRunning && pid > 0 {
                        _ = Darwin.kill(pid, SIGKILL)
                    }
                }
            }
        }

        let launchFailed = LockedFlag()
        let exitCode: Int32 = await withCheckedContinuation { continuation in
            let resumed = LockedFlag()
            process.terminationHandler = { finished in
                timerBox.cancel()
                if resumed.trySet() {
                    continuation.resume(returning: finished.terminationStatus)
                }
            }
            do {
                try process.run()
                timerBox.resume()
            } catch {
                launchFailed.set()
                process.terminationHandler = nil
                timerBox.cancel()
                timerBox.resume()
                if resumed.trySet() {
                    continuation.resume(returning: -1)
                }
            }
        }

        if launchFailed.isSet {
            if trackCancellation {
                activeProcess = nil
                activeCancelled = false
            }
            return AgentConnectorProcessResult(exitCode: -1)
        }

        let wasCancelled = trackCancellation ? activeCancelled : false
        if trackCancellation {
            activeProcess = nil
            activeCancelled = false
        }
        return AgentConnectorProcessResult(
            exitCode: exitCode,
            timedOut: timedOutFlag.isSet,
            cancelled: wasCancelled
        )
    }
}

private final class SendableTimer: @unchecked Sendable {
    let timer: DispatchSourceTimer

    init(_ timer: DispatchSourceTimer) {
        self.timer = timer
    }

    func resume() {
        timer.resume()
    }

    func cancel() {
        timer.cancel()
    }
}

private final class LockedFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false

    func set() {
        lock.lock()
        value = true
        lock.unlock()
    }

    func trySet() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if value { return false }
        value = true
        return true
    }

    var isSet: Bool {
        lock.lock()
        defer { lock.unlock() }
        return value
    }
}

/// Среда ОС, вынесенная в структуру зависимостей ради изолированных unit-тестов.
public struct AgentConnectorEnvironment: Sendable {
    public let homeDirectory: URL
    public let isExecutable: @Sendable (String) -> Bool
    public let fileExists: @Sendable (String) -> Bool
    public let directoryEntries: @Sendable (String) -> [String]
    public let isAppInstalled: @Sendable ([String], [String]) -> Bool
    public let openURL: @Sendable (URL) -> Bool
    public let openApplication: @Sendable ([String], [String]) -> Bool
    public let activateApp: @MainActor @Sendable () -> Void
    public let processRunner: any AgentConnectorProcessRunning

    public init(
        homeDirectory: URL = FileManager.default.homeDirectoryForCurrentUser,
        isExecutable: @escaping @Sendable (String) -> Bool = { FileManager.default.isExecutableFile(atPath: $0) },
        fileExists: @escaping @Sendable (String) -> Bool = { FileManager.default.fileExists(atPath: $0) },
        directoryEntries: @escaping @Sendable (String) -> [String] = {
            (try? FileManager.default.contentsOfDirectory(atPath: $0)) ?? []
        },
        isAppInstalled: @escaping @Sendable ([String], [String]) -> Bool = { bundleIds, appNames in
            for bundleId in bundleIds {
                if NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleId) != nil {
                    return true
                }
            }
            let fm = FileManager.default
            for appName in appNames {
                if fm.fileExists(atPath: "/Applications/\(appName).app")
                    || fm.fileExists(atPath: fm.homeDirectoryForCurrentUser.appendingPathComponent("Applications/\(appName).app").path) {
                    return true
                }
            }
            return false
        },
        openURL: @escaping @Sendable (URL) -> Bool = { NSWorkspace.shared.open($0) },
        openApplication: @escaping @Sendable ([String], [String]) -> Bool = { bundleIds, appNames in
            var appURL: URL?
            for bundleId in bundleIds {
                if let found = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleId) {
                    appURL = found
                    break
                }
            }
            if appURL == nil {
                let fm = FileManager.default
                for appName in appNames {
                    let systemPath = "/Applications/\(appName).app"
                    let userPath = fm.homeDirectoryForCurrentUser.appendingPathComponent("Applications/\(appName).app").path
                    if fm.fileExists(atPath: systemPath) {
                        appURL = URL(fileURLWithPath: systemPath)
                        break
                    }
                    if fm.fileExists(atPath: userPath) {
                        appURL = URL(fileURLWithPath: userPath)
                        break
                    }
                }
            }
            guard let targetURL = appURL else { return false }
            let config = NSWorkspace.OpenConfiguration()
            config.activates = true
            NSWorkspace.shared.openApplication(at: targetURL, configuration: config, completionHandler: nil)
            return true
        },
        activateApp: @escaping @MainActor @Sendable () -> Void = {
            NSApp.activate(ignoringOtherApps: true)
        },
        processRunner: any AgentConnectorProcessRunning = DefaultAgentConnectorProcessRunner()
    ) {
        self.homeDirectory = homeDirectory
        self.isExecutable = isExecutable
        self.fileExists = fileExists
        self.directoryEntries = directoryEntries
        self.isAppInstalled = isAppInstalled
        self.openURL = openURL
        self.openApplication = openApplication
        self.activateApp = activateApp
        self.processRunner = processRunner
    }
}

/// Декларативный дескриптор адаптера ИИ-клиента.
/// Расширение пула агентов сводится к добавлению одного дескриптора в `defaultDescriptors`.
public struct AgentConnectorDescriptor: Sendable {
    public enum ConfigCheck: Sendable {
        case none
        case jsonMcpServer(relativePath: String, serverKey: String)
        case tomlSection(relativePath: String, sectionName: String)
    }

    public enum Kind: Sendable {
        case catalogLink(url: URL)
        case ideDeeplink(
            bundleIds: [String],
            appNames: [String],
            buildURL: @Sendable (String) -> URL?
        )
        case localCli(
            binaryName: String,
            addArgs: @Sendable (String) -> [String],
            loginArgs: [String]?,
            logoutArgs: [String]?,
            removeArgs: [String],
            followupMessage: String?,
            addPerformsOAuthLogin: Bool = false,
            configCheck: ConfigCheck = .none,
            fallbackConfigRelativePath: String? = nil,
            fallbackServerKey: String? = nil,
            fallbackServerEntry: (@Sendable (String) -> [String: String])? = nil
        )
        case jsonConfigMerge(
            relativePath: String,
            appBundleIds: [String],
            appNames: [String],
            serverKey: String,
            followupMessage: String
        )
    }

    public let id: String
    public let displayName: String
    public let kind: Kind

    public init(id: String, displayName: String, kind: Kind) {
        self.id = id
        self.displayName = displayName
        self.kind = kind
    }

    public static func cursorDeeplink(serverURL: String) -> URL? {
        guard let jsonData = try? JSONSerialization.data(withJSONObject: ["url": serverURL], options: []),
              let base64 = String(data: jsonData.base64EncodedData(), encoding: .ascii),
              let encoded = base64.addingPercentEncoding(withAllowedCharacters: .alphanumerics) else {
            return nil
        }
        return URL(string: "cursor://anysphere.cursor-deeplink/mcp/install?name=graf&config=\(encoded)")
    }

    public static func vscodeDeeplink(serverURL: String) -> URL? {
        let payload: [String: String] = ["name": "graf", "type": "http", "url": serverURL]
        guard let jsonData = try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys]),
              let jsonText = String(data: jsonData, encoding: .utf8),
              let encoded = jsonText.addingPercentEncoding(withAllowedCharacters: .alphanumerics) else {
            return nil
        }
        return URL(string: "vscode:mcp/install?\(encoded)")
    }

    public static func defaultDescriptors(
        claudeDirectoryURL: URL = URL(string: "https://claude.ai/directory/graf")!,
        chatgptDirectoryURL: URL = URL(string: "https://chatgpt.com")!
    ) -> [AgentConnectorDescriptor] {
        [
            AgentConnectorDescriptor(
                id: "claude_web",
                displayName: "Claude",
                kind: .catalogLink(url: claudeDirectoryURL)
            ),
            AgentConnectorDescriptor(
                id: "chatgpt_web",
                displayName: "ChatGPT",
                kind: .catalogLink(url: chatgptDirectoryURL)
            ),
            AgentConnectorDescriptor(
                id: "claude_code",
                displayName: "Claude Code",
                kind: .localCli(
                    binaryName: "claude",
                    addArgs: { url in ["mcp", "add", "--transport", "http", "--scope", "user", "graf", url] },
                    loginArgs: ["mcp", "login", "graf"],
                    logoutArgs: ["mcp", "logout", "graf"],
                    removeArgs: ["mcp", "remove", "--scope", "user", "graf"],
                    followupMessage: nil,
                    configCheck: .jsonMcpServer(relativePath: ".claude.json", serverKey: "graf")
                )
            ),
            AgentConnectorDescriptor(
                id: "codex",
                displayName: "Codex",
                kind: .localCli(
                    binaryName: "codex",
                    addArgs: { url in ["mcp", "add", "graf", "--url", url] },
                    // `codex mcp add --url` сам сразу запускает вход OAuth в браузере (иначе открываются две вкладки).
                    loginArgs: nil,
                    logoutArgs: ["mcp", "logout", "graf"],
                    removeArgs: ["mcp", "remove", "graf"],
                    followupMessage: nil,
                    addPerformsOAuthLogin: true,
                    configCheck: .tomlSection(relativePath: ".codex/config.toml", sectionName: "mcp_servers.graf")
                )
            ),
            AgentConnectorDescriptor(
                id: "cursor",
                displayName: "Cursor",
                kind: .ideDeeplink(
                    bundleIds: ["com.todesktop.230313mzl4w4u92"],
                    appNames: ["Cursor"],
                    buildURL: cursorDeeplink(serverURL:)
                )
            ),
            AgentConnectorDescriptor(
                id: "vscode",
                displayName: "VS Code",
                kind: .ideDeeplink(
                    bundleIds: ["com.microsoft.VSCode", "com.microsoft.VSCodeInsiders"],
                    appNames: ["Visual Studio Code", "Visual Studio Code - Insiders"],
                    buildURL: vscodeDeeplink(serverURL:)
                )
            ),
            AgentConnectorDescriptor(
                id: "gemini_cli",
                displayName: "Gemini CLI",
                kind: .localCli(
                    binaryName: "gemini",
                    addArgs: { url in ["mcp", "add", "--scope", "user", "--transport", "http", "graf", url] },
                    loginArgs: nil,
                    logoutArgs: nil,
                    removeArgs: ["mcp", "remove", "--scope", "user", "graf"],
                    followupMessage: "agentBridge.followup.geminiCli",
                    configCheck: .jsonMcpServer(relativePath: ".gemini/settings.json", serverKey: "graf"),
                    fallbackConfigRelativePath: ".gemini/settings.json",
                    fallbackServerKey: "graf",
                    fallbackServerEntry: { url in ["type": "http", "url": url] }
                )
            ),
            AgentConnectorDescriptor(
                id: "antigravity",
                displayName: "Antigravity",
                kind: .jsonConfigMerge(
                    relativePath: ".gemini/config/mcp_config.json",
                    appBundleIds: ["com.google.antigravity"],
                    appNames: ["Antigravity"],
                    serverKey: "graf",
                    followupMessage: "agentBridge.followup.antigravity"
                )
            ),
        ]
    }
}

/// Локальный мост страницы `/desktop/settings/agents` для 1-клик подключения ИИ-агентов.
/// Не принимает произвольные URL, пути и команды из JS — только фиксированный `provider` из реестра,
/// проверяет одноразовый `nonce`, `isMainFrame`, `!isLoading` и точный маршрут `/desktop/settings/agents`.
@MainActor
public final class EmbeddedCabinetAgentConnectorsBridge: NSObject, @preconcurrency WKScriptMessageHandlerWithReply {
    public static let handlerName = "grafAgentConnectors"

    public struct Request: Decodable, Equatable {
        public let version: Int
        public let nonce: String
        public let action: String
        public let provider: String?
    }

    private let routePolicy: DesktopCabinetRoutePolicy
    private let descriptors: [AgentConnectorDescriptor]
    private let environment: AgentConnectorEnvironment
    private weak var webView: WKWebView?
    private var nonce: String?
    private var busyProviderId: String?
    private var operationGeneration: UInt64 = 0

    public init(
        routePolicy: DesktopCabinetRoutePolicy,
        descriptors: [AgentConnectorDescriptor] = AgentConnectorDescriptor.defaultDescriptors(),
        environment: AgentConnectorEnvironment = AgentConnectorEnvironment()
    ) {
        self.routePolicy = routePolicy
        self.descriptors = descriptors
        self.environment = environment
        super.init()
    }

    public static func isAgentsSettingsURL(_ url: URL?, policy: DesktopCabinetRoutePolicy) -> Bool {
        guard let url, policy.sharesSessionOrigin(with: url) else { return false }
        let normalizedPath = url.path.isEmpty ? "/" : url.path
        return normalizedPath == "/desktop/settings/agents"
    }

    public var trustedMCPServerURL: String {
        let base = routePolicy.cabinetBaseURL.absoluteString.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        return "\(base)/mcp"
    }

    public func activate(_ webView: WKWebView) {
        guard !webView.isLoading,
              Self.isAgentsSettingsURL(webView.url, policy: routePolicy) else {
            return
        }
        self.webView = webView
        let nextNonce = UUID().uuidString
        self.nonce = nextNonce
        webView.evaluateJavaScript("window.GRAFAgentConnectors?.connect('\(nextNonce)')", completionHandler: nil)
    }

    public func invalidate() {
        operationGeneration &+= 1
        nonce = nil
        webView = nil
        busyProviderId = nil
        let runner = environment.processRunner
        Task { await runner.cancelActive() }
    }

    public static func allowedRequest(
        _ body: Any,
        sourceURL: URL?,
        currentURL: URL?,
        isMainFrame: Bool,
        isLoading: Bool,
        nonce: String?,
        routePolicy: DesktopCabinetRoutePolicy,
        validProviderIds: Set<String>
    ) -> Request? {
        guard let nonce, isMainFrame, !isLoading,
              Self.isAgentsSettingsURL(sourceURL, policy: routePolicy),
              Self.isAgentsSettingsURL(currentURL, policy: routePolicy),
              let object = body as? [String: Any],
              let data = try? JSONSerialization.data(withJSONObject: object),
              let request = try? JSONDecoder().decode(Request.self, from: data),
              request.version == 1,
              request.nonce == nonce else {
            return nil
        }
        var expectedKeys: Set<String> = ["version", "nonce", "action"]
        switch request.action {
        case "detect", "cancel":
            break
        case "connect", "disconnect_local", "open_app":
            guard let provider = request.provider, validProviderIds.contains(provider) else {
                return nil
            }
            expectedKeys.insert("provider")
        default:
            return nil
        }
        return Set(object.keys) == expectedKeys ? request : nil
    }

    /// Поиск CLI по фиксированному списку стандартных каталогов macOS (GUI-приложения из Finder не наследуют PATH).
    public func resolveBinaryPath(named binaryName: String) -> String? {
        let home = environment.homeDirectory.path
        var searchDirs = [
            "\(home)/.local/bin",
            "/opt/homebrew/bin",
            "/usr/local/bin",
            "\(home)/.npm-global/bin",
            "\(home)/.volta/bin",
            "\(home)/.bun/bin",
            "/usr/bin",
        ]
        let nvmRoot = "\(home)/.nvm/versions/node"
        let nvmVersions = environment.directoryEntries(nvmRoot).sorted(by: >)
        for version in nvmVersions {
            searchDirs.append("\(nvmRoot)/\(version)/bin")
        }
        for dir in searchDirs {
            let candidate = "\(dir)/\(binaryName)"
            if environment.isExecutable(candidate) {
                return candidate
            }
        }
        return nil
    }

    private func cliProcessEnvironment(binaryPath: String) -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        let home = environment.homeDirectory.path
        let binaryDir = URL(fileURLWithPath: binaryPath).deletingLastPathComponent().path
        let standardDirs = [
            binaryDir,
            "\(home)/.local/bin",
            "/opt/homebrew/bin",
            "/usr/local/bin",
            "\(home)/.npm-global/bin",
            "\(home)/.volta/bin",
            "\(home)/.bun/bin",
            "/usr/bin",
            "/bin",
        ]
        var seen = Set<String>()
        let merged = standardDirs.filter { seen.insert($0).inserted }.joined(separator: ":")
        env["PATH"] = merged
        env["HOME"] = home
        return env
    }

    private func jsonConfigURL(relativePath: String) -> URL {
        environment.homeDirectory.appendingPathComponent(relativePath)
    }

    private func isJsonServerConfigured(relativePath: String, serverKey: String) -> Bool {
        let url = jsonConfigURL(relativePath: relativePath)
        guard let data = try? Data(contentsOf: url),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let servers = root["mcpServers"] as? [String: Any] else {
            return false
        }
        return servers[serverKey] != nil
    }

    private func isTomlSectionConfigured(relativePath: String, sectionName: String) -> Bool {
        let url = jsonConfigURL(relativePath: relativePath)
        guard let text = try? String(contentsOf: url, encoding: .utf8) else {
            return false
        }
        let exactHeader = "[\(sectionName)]"
        let quotedHeader = "[mcp_servers.\"graf\"]"
        return text.split(whereSeparator: \.isNewline).contains { rawLine in
            let trimmed = rawLine.trimmingCharacters(in: .whitespaces)
            return trimmed == exactHeader || (sectionName == "mcp_servers.graf" && trimmed == quotedHeader)
        }
    }

    private func isConfigCheckMatched(_ check: AgentConnectorDescriptor.ConfigCheck) -> Bool {
        switch check {
        case .none:
            return false
        case .jsonMcpServer(let relativePath, let serverKey):
            return isJsonServerConfigured(relativePath: relativePath, serverKey: serverKey)
        case .tomlSection(let relativePath, let sectionName):
            return isTomlSectionConfigured(relativePath: relativePath, sectionName: sectionName)
        }
    }

    private func writePrivateFile(_ data: Data, to fileURL: URL) throws {
        try data.write(to: fileURL, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: fileURL.path)
    }

    private func isBlankJsonData(_ data: Data) -> Bool {
        if data.isEmpty {
            return true
        }
        guard let text = String(data: data, encoding: .utf8) else {
            return false
        }
        return text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func upsertJsonServer(
        relativePath: String,
        serverKey: String,
        serverEntry: [String: Any]
    ) -> Bool {
        let fileURL = jsonConfigURL(relativePath: relativePath)
        let parentDir = fileURL.deletingLastPathComponent()
        do {
            if !environment.fileExists(parentDir.path) {
                try FileManager.default.createDirectory(at: parentDir, withIntermediateDirectories: true)
            }
        } catch {
            return false
        }
        var root: [String: Any] = [:]
        if environment.fileExists(fileURL.path) {
            guard let existingData = try? Data(contentsOf: fileURL) else {
                return false
            }
            if !isBlankJsonData(existingData) {
                guard let parsed = try? JSONSerialization.jsonObject(with: existingData) as? [String: Any] else {
                    return false
                }
                root = parsed
                let backupURL = URL(fileURLWithPath: fileURL.path + ".bak")
                do {
                    try writePrivateFile(existingData, to: backupURL)
                } catch {
                    return false
                }
            }
        }
        var servers: [String: Any] = [:]
        if let rawServers = root["mcpServers"] {
            guard let typedServers = rawServers as? [String: Any] else {
                return false
            }
            servers = typedServers
        }
        servers[serverKey] = serverEntry
        root["mcpServers"] = servers
        guard var outData = try? JSONSerialization.data(
            withJSONObject: root,
            options: [.prettyPrinted, .sortedKeys]
        ) else {
            return false
        }
        outData.append(0x0A)
        do {
            try writePrivateFile(outData, to: fileURL)
            return true
        } catch {
            return false
        }
    }

    private func removeJsonServer(relativePath: String, serverKey: String) -> Bool {
        let fileURL = jsonConfigURL(relativePath: relativePath)
        guard environment.fileExists(fileURL.path) else {
            return true
        }
        guard let existingData = try? Data(contentsOf: fileURL) else {
            return false
        }
        if isBlankJsonData(existingData) {
            return true
        }
        guard var root = try? JSONSerialization.jsonObject(with: existingData) as? [String: Any] else {
            return false
        }
        var servers: [String: Any] = [:]
        if let rawServers = root["mcpServers"] {
            guard let typedServers = rawServers as? [String: Any] else {
                return false
            }
            servers = typedServers
        }
        let backupURL = URL(fileURLWithPath: fileURL.path + ".bak")
        do {
            try writePrivateFile(existingData, to: backupURL)
        } catch {
            return false
        }
        servers.removeValue(forKey: serverKey)
        root["mcpServers"] = servers
        guard var outData = try? JSONSerialization.data(
            withJSONObject: root,
            options: [.prettyPrinted, .sortedKeys]
        ) else {
            return false
        }
        outData.append(0x0A)
        do {
            try writePrivateFile(outData, to: fileURL)
            return true
        } catch {
            return false
        }
    }

    public func detectPayload() -> [String: Any] {
        let items: [[String: Any]] = descriptors.map { descriptor in
            let installed: Bool
            let configured: Bool
            let canAutoLogin: Bool
            let canDisconnectLocal: Bool
            switch descriptor.kind {
            case .catalogLink:
                installed = true
                configured = false
                canAutoLogin = false
                canDisconnectLocal = false
            case .ideDeeplink(let bundleIds, let appNames, _):
                installed = environment.isAppInstalled(bundleIds, appNames)
                configured = false
                canAutoLogin = false
                canDisconnectLocal = false
            case .localCli(let binaryName, _, let loginArgs, _, _, _, let addPerformsOAuthLogin, let configCheck, _, _, _):
                installed = resolveBinaryPath(named: binaryName) != nil
                configured = isConfigCheckMatched(configCheck)
                canAutoLogin = loginArgs != nil || addPerformsOAuthLogin
                canDisconnectLocal = configured
            case .jsonConfigMerge(let relativePath, let bundleIds, let appNames, let serverKey, _):
                let parentPath = jsonConfigURL(relativePath: relativePath).deletingLastPathComponent().path
                installed = environment.fileExists(parentPath)
                    || environment.isAppInstalled(bundleIds, appNames)
                    || resolveBinaryPath(named: "agy") != nil
                configured = isJsonServerConfigured(relativePath: relativePath, serverKey: serverKey)
                canAutoLogin = false
                canDisconnectLocal = configured
            }
            return [
                "id": descriptor.id,
                "supported": true,
                "installed": installed,
                "configured": configured,
                "busy": busyProviderId == descriptor.id,
                "canConnect": installed,
                "canAutoLogin": canAutoLogin,
                "canDisconnectLocal": canDisconnectLocal,
            ]
        }
        return [
            "version": 1,
            "platform": "macos",
            "providers": items,
        ]
    }

    public func handle(_ request: Request) async -> [String: Any] {
        switch request.action {
        case "detect":
            return detectPayload()

        case "cancel":
            operationGeneration &+= 1
            await environment.processRunner.cancelActive()
            busyProviderId = nil
            return ["version": 1, "status": "cancelled", "message": GrafL10n.tr("agentBridge.cancelled")]

        case "connect":
            guard let providerId = request.provider,
                  let descriptor = descriptors.first(where: { $0.id == providerId }) else {
                return ["version": 1, "status": "error", "message": GrafL10n.tr("agentBridge.unknownApp")]
            }
            return await connect(descriptor)

        case "disconnect_local":
            guard let providerId = request.provider,
                  let descriptor = descriptors.first(where: { $0.id == providerId }) else {
                return ["version": 1, "status": "error", "message": GrafL10n.tr("agentBridge.unknownApp")]
            }
            return await disconnectLocal(descriptor)

        case "open_app":
            guard let providerId = request.provider,
                  let descriptor = descriptors.first(where: { $0.id == providerId }) else {
                return ["version": 1, "status": "error", "message": GrafL10n.tr("agentBridge.unknownApp")]
            }
            return openApp(descriptor)

        default:
            return ["version": 1, "status": "error", "message": GrafL10n.tr("agentBridge.unsupportedAction")]
        }
    }

    private func openApp(_ descriptor: AgentConnectorDescriptor) -> [String: Any] {
        let bundleIds: [String]
        let appNames: [String]
        switch descriptor.kind {
        case .jsonConfigMerge(_, let ids, let names, _, _):
            bundleIds = ids
            appNames = names
        case .ideDeeplink(let ids, let names, _):
            bundleIds = ids
            appNames = names
        case .catalogLink, .localCli:
            return ["version": 1, "status": "error", "message": GrafL10n.tr("agentBridge.unsupportedAction")]
        }
        let opened = environment.openApplication(bundleIds, appNames)
        return [
            "version": 1,
            "status": opened ? "opened" : "error",
            "message": opened
                ? GrafL10n.format("agentBridge.appOpened", ["app": descriptor.displayName])
                : GrafL10n.format("agentBridge.appOpenFailed", ["app": descriptor.displayName]),
        ]
    }

    private func connect(_ descriptor: AgentConnectorDescriptor) async -> [String: Any] {
        let serverURL = trustedMCPServerURL
        switch descriptor.kind {
        case .catalogLink(let url):
            let opened = environment.openURL(url)
            return [
                "version": 1,
                "status": opened ? "opened" : "error",
                "message": opened
                    ? GrafL10n.format("agentBridge.catalogOpened", ["app": descriptor.displayName])
                    : GrafL10n.format("agentBridge.catalogOpenFailed", ["app": descriptor.displayName]),
            ]

        case .ideDeeplink(_, _, let buildURL):
            guard let deeplink = buildURL(serverURL) else {
                return ["version": 1, "status": "error", "message": GrafL10n.tr("agentBridge.deeplinkBuildFailed")]
            }
            let opened = environment.openURL(deeplink)
            return [
                "version": 1,
                "status": opened ? "opened" : "error",
                "message": opened
                    ? GrafL10n.format("agentBridge.deeplinkOpened", ["app": descriptor.displayName])
                    : GrafL10n.format("agentBridge.deeplinkOpenFailed", ["app": descriptor.displayName]),
            ]

        case .localCli(
            let binaryName,
            let addArgs,
            let loginArgs,
            _,
            let removeArgs,
            let followupMessage,
            let addPerformsOAuthLogin,
            let configCheck,
            let fallbackConfigRelativePath,
            let fallbackServerKey,
            let fallbackServerEntry
        ):
            guard let binaryPath = resolveBinaryPath(named: binaryName) else {
                return [
                    "version": 1,
                    "status": "error",
                    "message": GrafL10n.format("agentBridge.notFoundOnComputer", ["app": descriptor.displayName]),
                ]
            }
            guard busyProviderId == nil else {
                return ["version": 1, "status": "error", "message": GrafL10n.tr("agentBridge.busy")]
            }
            operationGeneration &+= 1
            let generation = operationGeneration
            busyProviderId = descriptor.id
            defer {
                if operationGeneration == generation {
                    busyProviderId = nil
                }
            }

            let env = cliProcessEnvironment(binaryPath: binaryPath)
            let addTimeout: TimeInterval = addPerformsOAuthLogin ? 180 : 15
            if addPerformsOAuthLogin && isConfigCheckMatched(configCheck) {
                _ = await environment.processRunner.run(
                    executablePath: binaryPath,
                    arguments: removeArgs,
                    environment: env,
                    timeoutSeconds: 15,
                    trackCancellation: true
                )
                if operationGeneration != generation {
                    return ["version": 1, "status": "cancelled", "message": GrafL10n.tr("agentBridge.cancelled")]
                }
            }
            var addResult = await environment.processRunner.run(
                executablePath: binaryPath,
                arguments: addArgs(serverURL),
                environment: env,
                timeoutSeconds: addTimeout,
                trackCancellation: true
            )
            if addResult.cancelled || operationGeneration != generation {
                return ["version": 1, "status": "cancelled", "message": GrafL10n.tr("agentBridge.cancelled")]
            }
            // Код 41 у Gemini CLI означает отсутствие авторизации LLM в settings.json ещё до запуска `mcp add` —
            // повторять `remove` + `add` бессмысленно, переходим сразу к безопасному резервному обновлению JSON.
            if !addResult.timedOut && addResult.exitCode != 0 && !(fallbackConfigRelativePath != nil && addResult.exitCode == 41) {
                // Повторное подключение при уже добавленной записи `graf` (например, после отмены входа):
                // удаляем старую запись в том же scope и повторяем `add` один раз.
                _ = await environment.processRunner.run(
                    executablePath: binaryPath,
                    arguments: removeArgs,
                    environment: env,
                    timeoutSeconds: 15,
                    trackCancellation: true
                )
                if operationGeneration != generation {
                    return ["version": 1, "status": "cancelled", "message": GrafL10n.tr("agentBridge.cancelled")]
                }
                addResult = await environment.processRunner.run(
                    executablePath: binaryPath,
                    arguments: addArgs(serverURL),
                    environment: env,
                    timeoutSeconds: addTimeout,
                    trackCancellation: true
                )
                if addResult.cancelled || operationGeneration != generation {
                    return ["version": 1, "status": "cancelled", "message": GrafL10n.tr("agentBridge.cancelled")]
                }
            }
            if addPerformsOAuthLogin && addResult.timedOut {
                return [
                    "version": 1,
                    "status": "error",
                    "message": GrafL10n.tr("agentBridge.loginTimedOut"),
                ]
            }
            var addedViaFallback = false
            if addResult.timedOut || addResult.exitCode != 0 {
                if let fallbackPath = fallbackConfigRelativePath,
                   let fallbackKey = fallbackServerKey,
                   let buildEntry = fallbackServerEntry,
                   upsertJsonServer(
                       relativePath: fallbackPath,
                       serverKey: fallbackKey,
                       serverEntry: buildEntry(serverURL)
                   ) {
                    addedViaFallback = true
                }
            }
            if !addedViaFallback && (addResult.timedOut || addResult.exitCode != 0) {
                return [
                    "version": 1,
                    "status": "error",
                    "message": GrafL10n.format("agentBridge.addFailed", ["app": descriptor.displayName]),
                ]
            }

            if addPerformsOAuthLogin {
                if operationGeneration == generation {
                    environment.activateApp()
                }
                return [
                    "version": 1,
                    "status": "connected",
                    "message": GrafL10n.format("agentBridge.connected", ["app": descriptor.displayName]),
                ]
            }

            guard let loginArgs else {
                return [
                    "version": 1,
                    "status": "configured",
                    "message": followupMessage.map(resolveFollowupMessage)
                        ?? GrafL10n.format("agentBridge.added", ["app": descriptor.displayName]),
                ]
            }

            let loginResult = await environment.processRunner.run(
                executablePath: binaryPath,
                arguments: loginArgs,
                environment: env,
                timeoutSeconds: 180,
                trackCancellation: true
            )
            if loginResult.cancelled || operationGeneration != generation {
                return ["version": 1, "status": "cancelled", "message": GrafL10n.tr("agentBridge.cancelled")]
            }
            if loginResult.timedOut {
                return [
                    "version": 1,
                    "status": "error",
                    "message": GrafL10n.tr("agentBridge.loginTimedOut"),
                ]
            }
            if loginResult.exitCode == 0 {
                // Автоматически возвращаем окно GRAF вперёд, чтобы пользователь не оставался на чёрной вкладке CLI.
                if operationGeneration == generation {
                    environment.activateApp()
                }
                return [
                    "version": 1,
                    "status": "connected",
                    "message": GrafL10n.format("agentBridge.connected", ["app": descriptor.displayName]),
                ]
            }
            return [
                "version": 1,
                "status": "error",
                "message": GrafL10n.format("agentBridge.loginIncomplete", ["app": descriptor.displayName]),
            ]

        case .jsonConfigMerge(let relativePath, _, _, let serverKey, let followupMessage):
            let ok = upsertJsonServer(
                relativePath: relativePath,
                serverKey: serverKey,
                serverEntry: ["disabled": false, "serverUrl": serverURL]
            )
            return [
                "version": 1,
                "status": ok ? "configured" : "error",
                "message": ok
                    ? resolveFollowupMessage(followupMessage)
                    : GrafL10n.format("agentBridge.configUpdateFailed", ["app": descriptor.displayName]),
            ]
        }
    }

    private func resolveFollowupMessage(_ value: String) -> String {
        value.hasPrefix("agentBridge.") ? GrafL10n.tr(value) : value
    }

    private func disconnectLocal(_ descriptor: AgentConnectorDescriptor) async -> [String: Any] {
        switch descriptor.kind {
        case .localCli(let binaryName, _, _, let logoutArgs, let removeArgs, _, _, _, let fallbackConfigRelativePath, let fallbackServerKey, _):
            guard let binaryPath = resolveBinaryPath(named: binaryName) else {
                return ["version": 1, "status": "error", "message": GrafL10n.format("agentBridge.notFound", ["app": descriptor.displayName])]
            }
            let env = cliProcessEnvironment(binaryPath: binaryPath)
            if let logoutArgs {
                _ = await environment.processRunner.run(
                    executablePath: binaryPath,
                    arguments: logoutArgs,
                    environment: env,
                    timeoutSeconds: 15,
                    trackCancellation: false
                )
            }
            let removed = await environment.processRunner.run(
                executablePath: binaryPath,
                arguments: removeArgs,
                environment: env,
                timeoutSeconds: 15,
                trackCancellation: false
            )
            var ok = !removed.timedOut && removed.exitCode == 0
            if !ok,
               let fallbackPath = fallbackConfigRelativePath,
               let fallbackKey = fallbackServerKey {
                ok = removeJsonServer(relativePath: fallbackPath, serverKey: fallbackKey)
            }
            return [
                "version": 1,
                "status": ok ? "disconnected" : "error",
                "message": ok
                    ? GrafL10n.format("agentBridge.removed", ["app": descriptor.displayName])
                    : GrafL10n.format("agentBridge.removeFailed", ["app": descriptor.displayName]),
            ]

        case .jsonConfigMerge(let relativePath, _, _, let serverKey, _):
            let ok = removeJsonServer(relativePath: relativePath, serverKey: serverKey)
            return [
                "version": 1,
                "status": ok ? "disconnected" : "error",
                "message": ok
                    ? GrafL10n.format("agentBridge.removedFromConfig", ["app": descriptor.displayName])
                    : GrafL10n.format("agentBridge.removeFromConfigFailed", ["app": descriptor.displayName]),
            ]

        case .catalogLink, .ideDeeplink:
            return ["version": 1, "status": "error", "message": GrafL10n.tr("agentBridge.localCleanupNotNeeded")]
        }
    }

    public typealias AgentConnectorsReply = @MainActor @Sendable (Any?, String?) -> Void

    public func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage,
        replyHandler: @escaping AgentConnectorsReply
    ) {
        let validIds = Set(descriptors.map(\.id))
        guard let webView, message.webView === webView,
              message.name == Self.handlerName,
              let request = Self.allowedRequest(
                message.body,
                sourceURL: message.frameInfo.documentRequestURL,
                currentURL: webView.url,
                isMainFrame: message.frameInfo.isMainFrame,
                isLoading: webView.isLoading,
                nonce: nonce,
                routePolicy: routePolicy,
                validProviderIds: validIds
              ) else {
            replyHandler(nil, GrafL10n.tr("agentBridge.unavailableHere"))
            return
        }
        Task { @MainActor in
            let payload = await self.handle(request)
            replyHandler(payload, nil)
        }
    }
}
