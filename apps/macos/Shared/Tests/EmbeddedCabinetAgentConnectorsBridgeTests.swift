import Foundation
import XCTest
@testable import TwoBrainRecAppCore

private actor FakeProcessRunner: AgentConnectorProcessRunning {
    struct Call: Equatable {
        let executablePath: String
        let arguments: [String]
        let timeoutSeconds: TimeInterval
    }

    var calls: [Call] = []
    var results: [AgentConnectorProcessResult]
    var cancelCount = 0

    init(results: [AgentConnectorProcessResult] = [AgentConnectorProcessResult(exitCode: 0)]) {
        self.results = results
    }

    func run(
        executablePath: String,
        arguments: [String],
        environment: [String: String],
        timeoutSeconds: TimeInterval,
        trackCancellation: Bool
    ) async -> AgentConnectorProcessResult {
        calls.append(Call(executablePath: executablePath, arguments: arguments, timeoutSeconds: timeoutSeconds))
        if !results.isEmpty {
            return results.removeFirst()
        }
        return AgentConnectorProcessResult(exitCode: 0)
    }

    func cancelActive() async {
        cancelCount += 1
    }

    func recordedCalls() -> [Call] { calls }
    func recordedCancelCount() -> Int { cancelCount }
}

private final class Box<T>: @unchecked Sendable {
    var value: T
    init(_ value: T) { self.value = value }
}

@MainActor
final class EmbeddedCabinetAgentConnectorsBridgeTests: XCTestCase {
    private let baseURL = URL(string: "https://rec.2brain.pro")!

    func testRoutePolicyAllowsDesktopAgentsRoutesAndExternalHelp() {
        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)

        for path in [
            "/desktop/settings/agents",
            "/desktop/settings/agents/12345678-1234-1234-1234-1234567890ab/revoke",
        ] {
            let decision = policy.decision(for: baseURL.appendingPathComponent(path))
            XCTAssertEqual(decision.decision, .allow, "Expected allow for \(path)")
            XCTAssertEqual(decision.route.kind, .settings)
        }
        // JSON status endpoint is fetched by XHR/fetch, never loaded as a main-frame document.
        let statusDecision = policy.decision(for: baseURL.appendingPathComponent("/desktop/settings/agents/status"))
        XCTAssertEqual(statusDecision.decision, .blockWithMessage)

        let helpDecision = policy.decision(for: baseURL.appendingPathComponent("/help/mcp"))
        XCTAssertEqual(helpDecision.decision, .openExternally)

        // Прямые схемы в WebView по-прежнему не проходят в обход нативного моста.
        let rawCursor = policy.decision(for: URL(string: "cursor://anysphere.cursor-deeplink/mcp/install")!)
        XCTAssertEqual(rawCursor.decision, .blockWithMessage)
    }

    func testAllowedRequestEnforcesExactRouteNonceAndKnownProvider() {
        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)
        let agentsURL = baseURL.appendingPathComponent("/desktop/settings/agents")
        let otherURL = baseURL.appendingPathComponent("/desktop/settings/account")
        let validIds: Set<String> = ["claude_code", "cursor"]

        XCTAssertNotNil(
            EmbeddedCabinetAgentConnectorsBridge.allowedRequest(
                ["version": 1, "nonce": "n1", "action": "detect"],
                sourceURL: agentsURL,
                currentURL: agentsURL,
                isMainFrame: true,
                isLoading: false,
                nonce: "n1",
                routePolicy: policy,
                validProviderIds: validIds
            )
        )
        XCTAssertNotNil(
            EmbeddedCabinetAgentConnectorsBridge.allowedRequest(
                ["version": 1, "nonce": "n1", "action": "connect", "provider": "claude_code"],
                sourceURL: agentsURL,
                currentURL: agentsURL,
                isMainFrame: true,
                isLoading: false,
                nonce: "n1",
                routePolicy: policy,
                validProviderIds: validIds
            )
        )
        // Запрещаем неизвестного провайдера, лишние ключи, чужой маршрут, iframe и неверный nonce.
        XCTAssertNil(
            EmbeddedCabinetAgentConnectorsBridge.allowedRequest(
                ["version": 1, "nonce": "n1", "action": "connect", "provider": "shell_inject"],
                sourceURL: agentsURL,
                currentURL: agentsURL,
                isMainFrame: true,
                isLoading: false,
                nonce: "n1",
                routePolicy: policy,
                validProviderIds: validIds
            )
        )
        XCTAssertNil(
            EmbeddedCabinetAgentConnectorsBridge.allowedRequest(
                ["version": 1, "nonce": "n1", "action": "connect", "provider": "claude_code", "url": "https://evil.test"],
                sourceURL: agentsURL,
                currentURL: agentsURL,
                isMainFrame: true,
                isLoading: false,
                nonce: "n1",
                routePolicy: policy,
                validProviderIds: validIds
            )
        )
        XCTAssertNil(
            EmbeddedCabinetAgentConnectorsBridge.allowedRequest(
                ["version": 1, "nonce": "n1", "action": "detect"],
                sourceURL: otherURL,
                currentURL: otherURL,
                isMainFrame: true,
                isLoading: false,
                nonce: "n1",
                routePolicy: policy,
                validProviderIds: validIds
            )
        )
        XCTAssertNil(
            EmbeddedCabinetAgentConnectorsBridge.allowedRequest(
                ["version": 1, "nonce": "wrong", "action": "detect"],
                sourceURL: agentsURL,
                currentURL: agentsURL,
                isMainFrame: true,
                isLoading: false,
                nonce: "n1",
                routePolicy: policy,
                validProviderIds: validIds
            )
        )
        XCTAssertNil(
            EmbeddedCabinetAgentConnectorsBridge.allowedRequest(
                ["version": 1, "nonce": "n1", "action": "detect"],
                sourceURL: agentsURL,
                currentURL: agentsURL,
                isMainFrame: false,
                isLoading: false,
                nonce: "n1",
                routePolicy: policy,
                validProviderIds: validIds
            )
        )
    }

    func testDeeplinkBuildersMatchOfficialCursorAndVSCodeFormats() throws {
        let mcpURL = "https://rec.2brain.pro/mcp"
        let cursor = try XCTUnwrap(AgentConnectorDescriptor.cursorDeeplink(serverURL: mcpURL))
        XCTAssertEqual(cursor.scheme, "cursor")
        let cursorItems = URLComponents(url: cursor, resolvingAgainstBaseURL: false)?.queryItems ?? []
        XCTAssertEqual(cursorItems.first(where: { $0.name == "name" })?.value, "graf")
        let encodedConfig = try XCTUnwrap(cursorItems.first(where: { $0.name == "config" })?.value)
        let decodedData = try XCTUnwrap(Data(base64Encoded: encodedConfig))
        let decodedJSON = try XCTUnwrap(JSONSerialization.jsonObject(with: decodedData) as? [String: String])
        XCTAssertEqual(decodedJSON, ["url": mcpURL])

        let vscode = try XCTUnwrap(AgentConnectorDescriptor.vscodeDeeplink(serverURL: mcpURL))
        XCTAssertTrue(vscode.absoluteString.hasPrefix("vscode:mcp/install?"))
        let rawQuery = try XCTUnwrap(vscode.absoluteString.split(separator: "?", maxSplits: 1).last)
        let unescaped = try XCTUnwrap(String(rawQuery).removingPercentEncoding)
        let vscodeJSON = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(unescaped.utf8)) as? [String: String]
        )
        XCTAssertEqual(vscodeJSON, ["name": "graf", "type": "http", "url": mcpURL])
    }

    func testClaudeCodeConnectRunsAddThenLoginAndActivatesGrafOnSuccess() async {
        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)
        let fakeHome = URL(fileURLWithPath: "/Users/tester")
        let runner = FakeProcessRunner(results: [
            AgentConnectorProcessResult(exitCode: 0),
            AgentConnectorProcessResult(exitCode: 0),
        ])
        let activated = Box(false)
        let env = AgentConnectorEnvironment(
            homeDirectory: fakeHome,
            isExecutable: { $0 == "/Users/tester/.local/bin/claude" },
            fileExists: { _ in false },
            directoryEntries: { _ in [] },
            isAppInstalled: { _, _ in false },
            openURL: { _ in false },
            activateApp: { activated.value = true },
            processRunner: runner
        )
        let bridge = EmbeddedCabinetAgentConnectorsBridge(routePolicy: policy, environment: env)

        let reply = await bridge.handle(
            .init(version: 1, nonce: "n", action: "connect", provider: "claude_code")
        )
        XCTAssertEqual(reply["status"] as? String, "connected")
        XCTAssertTrue(activated.value)

        let calls = await runner.recordedCalls()
        XCTAssertEqual(calls.count, 2)
        XCTAssertEqual(calls[0].executablePath, "/Users/tester/.local/bin/claude")
        XCTAssertEqual(
            calls[0].arguments,
            ["mcp", "add", "--transport", "http", "--scope", "user", "graf", "https://rec.2brain.pro/mcp"]
        )
        XCTAssertEqual(calls[1].arguments, ["mcp", "login", "graf"])
    }

    func testGeminiCliReturnsConfiguredWithoutCallingMissingLoginCommand() async {
        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)
        let fakeHome = URL(fileURLWithPath: "/Users/tester")
        let runner = FakeProcessRunner(results: [AgentConnectorProcessResult(exitCode: 0)])
        let env = AgentConnectorEnvironment(
            homeDirectory: fakeHome,
            isExecutable: { $0 == "/opt/homebrew/bin/gemini" },
            fileExists: { _ in false },
            directoryEntries: { _ in [] },
            isAppInstalled: { _, _ in false },
            openURL: { _ in false },
            activateApp: {},
            processRunner: runner
        )
        let bridge = EmbeddedCabinetAgentConnectorsBridge(routePolicy: policy, environment: env)

        let reply = await bridge.handle(
            .init(version: 1, nonce: "n", action: "connect", provider: "gemini_cli")
        )
        XCTAssertEqual(reply["status"] as? String, "configured")
        XCTAssertTrue((reply["message"] as? String)?.contains("/mcp auth graf") == true)
        let calls = await runner.recordedCalls()
        XCTAssertEqual(calls.count, 1)
        XCTAssertEqual(
            calls[0].arguments,
            ["mcp", "add", "--scope", "user", "--transport", "http", "graf", "https://rec.2brain.pro/mcp"]
        )
    }

    func testAntigravityAtomicJsonMergePreservesExistingServersCreatesBackupAndRemovesCleanly() async throws {
        let tmpHome = FileManager.default.temporaryDirectory
            .appendingPathComponent("graf-mcp-test-\(UUID().uuidString)")
        let configDir = tmpHome.appendingPathComponent(".gemini/config")
        try FileManager.default.createDirectory(at: configDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmpHome) }

        let configFile = configDir.appendingPathComponent("mcp_config.json")
        let initial = #"{"mcpServers":{"existing":{"url":"https://other.example/mcp"}}}"#
        try Data(initial.utf8).write(to: configFile)

        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)
        let env = AgentConnectorEnvironment(
            homeDirectory: tmpHome,
            isExecutable: { _ in false },
            fileExists: { FileManager.default.fileExists(atPath: $0) },
            directoryEntries: { _ in [] },
            isAppInstalled: { _, _ in false },
            openURL: { _ in false },
            activateApp: {},
            processRunner: FakeProcessRunner()
        )
        let bridge = EmbeddedCabinetAgentConnectorsBridge(routePolicy: policy, environment: env)

        let reply = await bridge.handle(
            .init(version: 1, nonce: "n", action: "connect", provider: "antigravity")
        )
        XCTAssertEqual(reply["status"] as? String, "configured")
        XCTAssertTrue(FileManager.default.fileExists(atPath: configFile.path + ".bak"))

        let merged = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: configFile)) as? [String: Any]
        )
        let servers = try XCTUnwrap(merged["mcpServers"] as? [String: Any])
        XCTAssertEqual(servers["existing"] as? [String: String], ["url": "https://other.example/mcp"])
        let grafEntry = try XCTUnwrap(servers["graf"] as? [String: Any])
        XCTAssertEqual(grafEntry["serverUrl"] as? String, "https://rec.2brain.pro/mcp")
        XCTAssertEqual(grafEntry["disabled"] as? Bool, false)

        let removed = await bridge.handle(
            .init(version: 1, nonce: "n", action: "disconnect_local", provider: "antigravity")
        )
        XCTAssertEqual(removed["status"] as? String, "disconnected")
        let afterRemove = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: configFile)) as? [String: Any]
        )
        let afterServers = try XCTUnwrap(afterRemove["mcpServers"] as? [String: [String: String]])
        XCTAssertEqual(afterServers["existing"], ["url": "https://other.example/mcp"])
        XCTAssertNil(afterServers["graf"])
    }

    func testAntigravityHandlesEmptyZeroByteConfigAndRejectsCorruptOrNonObjectServers() async throws {
        let tmpHome = FileManager.default.temporaryDirectory
            .appendingPathComponent("graf-antigravity-empty-\(UUID().uuidString)")
        let configDir = tmpHome.appendingPathComponent(".gemini/config")
        try FileManager.default.createDirectory(at: configDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmpHome) }

        let configFile = configDir.appendingPathComponent("mcp_config.json")
        // Свежая установка Antigravity создаёт пустой 0-байтовый mcp_config.json.
        try Data().write(to: configFile)

        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)
        let env = AgentConnectorEnvironment(
            homeDirectory: tmpHome,
            isExecutable: { _ in false },
            fileExists: { FileManager.default.fileExists(atPath: $0) },
            directoryEntries: { _ in [] },
            isAppInstalled: { _, _ in false },
            openURL: { _ in false },
            activateApp: {},
            processRunner: FakeProcessRunner()
        )
        let bridge = EmbeddedCabinetAgentConnectorsBridge(routePolicy: policy, environment: env)

        let reply = await bridge.handle(
            .init(version: 1, nonce: "n", action: "connect", provider: "antigravity")
        )
        XCTAssertEqual(reply["status"] as? String, "configured")

        let merged = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: configFile)) as? [String: Any]
        )
        let servers = try XCTUnwrap(merged["mcpServers"] as? [String: Any])
        let grafEntry = try XCTUnwrap(servers["graf"] as? [String: Any])
        XCTAssertEqual(grafEntry["serverUrl"] as? String, "https://rec.2brain.pro/mcp")
        XCTAssertEqual(grafEntry["disabled"] as? Bool, false)

        // Повреждённый JSON или не-объект mcpServers не перезаписываются.
        let malformed = #"{"mcpServers":["bad"]}"#
        try Data(malformed.utf8).write(to: configFile)
        let badReply = await bridge.handle(
            .init(version: 1, nonce: "n", action: "connect", provider: "antigravity")
        )
        XCTAssertEqual(badReply["status"] as? String, "error")
        XCTAssertEqual(try String(contentsOf: configFile, encoding: .utf8), malformed)
    }

    func testGeminiCliFallsBackToSettingsJsonOnAuthExit41AndPreservesHooks() async throws {
        let tmpHome = FileManager.default.temporaryDirectory
            .appendingPathComponent("graf-gemini-fallback-\(UUID().uuidString)")
        let geminiDir = tmpHome.appendingPathComponent(".gemini")
        try FileManager.default.createDirectory(at: geminiDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmpHome) }

        let settingsFile = geminiDir.appendingPathComponent("settings.json")
        let initial = #"{"hooks":{"SessionStart":[{"command":"echo hi"}]}}"#
        try Data(initial.utf8).write(to: settingsFile)

        // Код 41 воспроизводит отказ Gemini CLI без настроенного LLM-входа до запуска `mcp add/remove`.
        let runner = FakeProcessRunner(results: [
            AgentConnectorProcessResult(exitCode: 41),
            AgentConnectorProcessResult(exitCode: 41),
        ])
        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)
        let env = AgentConnectorEnvironment(
            homeDirectory: tmpHome,
            isExecutable: { $0 == "/opt/homebrew/bin/gemini" },
            fileExists: { FileManager.default.fileExists(atPath: $0) },
            directoryEntries: { _ in [] },
            isAppInstalled: { _, _ in false },
            openURL: { _ in false },
            activateApp: {},
            processRunner: runner
        )
        let bridge = EmbeddedCabinetAgentConnectorsBridge(routePolicy: policy, environment: env)

        let reply = await bridge.handle(
            .init(version: 1, nonce: "n", action: "connect", provider: "gemini_cli")
        )
        XCTAssertEqual(reply["status"] as? String, "configured")
        XCTAssertTrue((reply["message"] as? String)?.contains("/mcp auth graf") == true)
        XCTAssertTrue(FileManager.default.fileExists(atPath: settingsFile.path + ".bak"))

        let merged = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: settingsFile)) as? [String: Any]
        )
        XCTAssertNotNil(merged["hooks"])
        let servers = try XCTUnwrap(merged["mcpServers"] as? [String: [String: String]])
        XCTAssertEqual(servers["graf"], ["type": "http", "url": "https://rec.2brain.pro/mcp"])

        // На коде 41 не делаем лишние повторы `remove` + `add`.
        let callsAfterConnect = await runner.recordedCalls()
        XCTAssertEqual(callsAfterConnect.count, 1)

        // Отключение при коде 41 тоже чисто убирает `graf` из settings.json, сохраняя `hooks`.
        let removed = await bridge.handle(
            .init(version: 1, nonce: "n", action: "disconnect_local", provider: "gemini_cli")
        )
        XCTAssertEqual(removed["status"] as? String, "disconnected")
        let afterRemove = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: settingsFile)) as? [String: Any]
        )
        XCTAssertNotNil(afterRemove["hooks"])
        let afterServers = try XCTUnwrap(afterRemove["mcpServers"] as? [String: Any])
        XCTAssertNil(afterServers["graf"])
    }

    func testCodexConnectRunsSingleAddWithBuiltInOAuthTimeoutAndRealConfigDetection() async throws {
        let tmpHome = FileManager.default.temporaryDirectory
            .appendingPathComponent("graf-codex-detect-\(UUID().uuidString)")
        let codexDir = tmpHome.appendingPathComponent(".codex")
        try FileManager.default.createDirectory(at: codexDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmpHome) }

        let runner = FakeProcessRunner(results: [
            AgentConnectorProcessResult(exitCode: 0),
        ])
        let activated = Box(false)
        let openedApp = Box<[String]>([])
        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)
        let env = AgentConnectorEnvironment(
            homeDirectory: tmpHome,
            isExecutable: { $0 == "\(tmpHome.path)/.local/bin/codex" },
            fileExists: { FileManager.default.fileExists(atPath: $0) },
            directoryEntries: { _ in [] },
            isAppInstalled: { bundleIds, _ in bundleIds.contains("com.google.antigravity") },
            openURL: { _ in false },
            openApplication: { ids, _ in
                openedApp.value = ids
                return true
            },
            activateApp: { activated.value = true },
            processRunner: runner
        )
        let bridge = EmbeddedCabinetAgentConnectorsBridge(routePolicy: policy, environment: env)

        // До записи в config.toml `codex.configured` должен быть false.
        let before = bridge.detectPayload()
        let beforeProviders = try XCTUnwrap(before["providers"] as? [[String: Any]])
        let codexBefore = try XCTUnwrap(beforeProviders.first(where: { ($0["id"] as? String) == "codex" }))
        XCTAssertEqual(codexBefore["installed"] as? Bool, true)
        XCTAssertEqual(codexBefore["configured"] as? Bool, false)

        // Одиночный `codex mcp add` (без второго `login`) с таймаутом 180 сек.
        let reply = await bridge.handle(.init(version: 1, nonce: "n", action: "connect", provider: "codex"))
        XCTAssertEqual(reply["status"] as? String, "connected")
        XCTAssertTrue(activated.value)
        let calls = await runner.recordedCalls()
        XCTAssertEqual(calls.count, 1)
        XCTAssertEqual(calls[0].arguments, ["mcp", "add", "graf", "--url", "https://rec.2brain.pro/mcp"])
        XCTAssertEqual(calls[0].timeoutSeconds, 180)

        // После появления секции в config.toml `configured` становится true.
        try Data("[mcp_servers.graf]\nurl = \"https://rec.2brain.pro/mcp\"\n".utf8)
            .write(to: codexDir.appendingPathComponent("config.toml"))
        let after = bridge.detectPayload()
        let afterProviders = try XCTUnwrap(after["providers"] as? [[String: Any]])
        let codexAfter = try XCTUnwrap(afterProviders.first(where: { ($0["id"] as? String) == "codex" }))
        XCTAssertEqual(codexAfter["configured"] as? Bool, true)

        // `open_app` для Antigravity запускает приложение через разрешённый список.
        let openReply = await bridge.handle(.init(version: 1, nonce: "n", action: "open_app", provider: "antigravity"))
        XCTAssertEqual(openReply["status"] as? String, "opened")
        XCTAssertEqual(openedApp.value, ["com.google.antigravity"])
    }
}
