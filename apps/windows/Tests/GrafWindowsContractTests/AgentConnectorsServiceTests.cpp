#include "../../RecApp/Web/AgentConnectorsService.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

namespace {

std::string readFile(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    assert(in.good());
    std::ostringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

void testDeeplinksMatchOfficialFormats() {
    using graf::windows::AgentConnectorsService;
    const std::string endpoint = "https://rec.2brain.pro/mcp";
    const auto cursor = AgentConnectorsService::buildCursorDeeplink(endpoint);
    // Base64 of {"url":"https://rec.2brain.pro/mcp"} (no mcpServers wrapper).
    assert(cursor ==
           "cursor://anysphere.cursor-deeplink/mcp/install?name=graf&config="
           "eyJ1cmwiOiJodHRwczovL3JlYy4yYnJhaW4ucHJvL21jcCJ9");

    const auto vscode = AgentConnectorsService::buildVsCodeDeeplink(endpoint);
    assert(vscode.rfind("vscode:mcp/install?", 0) == 0);
    assert(vscode.find("%22name%22%3A%22graf%22") != std::string::npos);
    assert(vscode.find("%22type%22%3A%22http%22") != std::string::npos);
    assert(vscode.find("rec.2brain.pro%2Fmcp") != std::string::npos);
}

void testSafeCliArgumentAndCmdPathAllowlistsBlockInjection() {
    using graf::windows::AgentConnectorsService;
    assert(AgentConnectorsService::isSafeCliArgument("mcp"));
    assert(AgentConnectorsService::isSafeCliArgument("--transport"));
    assert(AgentConnectorsService::isSafeCliArgument("https://rec.2brain.pro/mcp"));
    for (const auto bad : {"", "a b", "a&calc", "a|calc", "a>out", "a^b", "%COMSPEC%",
                           "\"quoted\"", "line\nbreak", "semi;colon", "$(cmd)", "`cmd`"}) {
        assert(!AgentConnectorsService::isSafeCliArgument(bad));
    }

    assert(AgentConnectorsService::isSafeWindowsCmdPath(L"C:\\Users\\alice\\AppData\\Roaming\\npm\\codex.cmd"));
    for (const auto badPath : {L"", L"C:\\Users\\%COMSPEC%\\codex.cmd", L"C:\\a&calc\\codex.cmd",
                               L"C:\\a\"b\\codex.cmd", L"C:\\a|b\\codex.cmd", L"C:\\a^b\\codex.cmd",
                               L"C:\\a!b\\codex.cmd", L"C:\\a\nb\\codex.cmd"}) {
        assert(!AgentConnectorsService::isSafeWindowsCmdPath(badPath));
    }
}

void testCatalogAndIdeConnectReturnOpenedStatusMatchingCabinetJs() {
    using namespace graf::windows;
    std::vector<std::string> openedUrls;
    AgentConnectorsService::Hooks hooks;
    hooks.isCursorInstalled = [] { return true; };
    hooks.openUrl = [&](std::string_view url) {
        openedUrls.emplace_back(url);
        return true;
    };

    AgentConnectorsService service(
        "https://rec.2brain.pro/mcp",
        "https://claude.ai/directory",
        "https://chatgpt.com/plugins",
        hooks);

    const auto webReply = service.handle({NativeSettingsBridge::AgentConnectorAction::connect, "claude_web"});
    assert(webReply.find("\"status\":\"opened\"") != std::string::npos);
    const auto ideReply = service.handle({NativeSettingsBridge::AgentConnectorAction::connect, "cursor"});
    assert(ideReply.find("\"status\":\"opened\"") != std::string::npos);
    assert(openedUrls.size() == 2);
    assert(openedUrls[0] == "https://claude.ai/directory");
    assert(openedUrls[1].rfind("cursor://anysphere.cursor-deeplink/mcp/install?", 0) == 0);
}

void testClaudeCodeAndCodexConnectDisconnectAndCancelMidFlow() {
    using namespace graf::windows;
    struct Invocation {
        std::filesystem::path exe;
        std::vector<std::string> args;
        std::uint32_t timeout;
        std::optional<std::uint64_t> cancelGen;
    };
    std::vector<Invocation> runs;
    int focusCount = 0;
    AgentConnectorsService* servicePtr = nullptr;
    bool cancelDuringAdd = false;

    AgentConnectorsService::Hooks hooks;
    hooks.findCliBinary = [](std::string_view name) -> std::optional<std::filesystem::path> {
        if (name == "claude") return std::filesystem::path("/fake/bin/claude.exe");
        if (name == "codex") return std::filesystem::path("/fake/bin/codex.exe");
        return std::nullopt;
    };
    hooks.runProcess = [&](const std::filesystem::path& exe,
                           const std::vector<std::string>& args,
                           std::uint32_t timeout,
                           std::optional<std::uint64_t> cancelGen) {
        runs.push_back({exe, args, timeout, cancelGen});
        if (cancelDuringAdd && servicePtr) {
            servicePtr->cancelActive();
        }
        return AgentConnectorProcessResult{0, false, false};
    };
    hooks.bringAppToFront = [&] { ++focusCount; };

    AgentConnectorsService service(
        "https://rec.2brain.pro/mcp",
        "https://claude.ai/directory",
        "https://chatgpt.com/plugins",
        hooks);
    servicePtr = &service;

    // Detect must return the exact array schema cabinet.js parses, with real configured state from files.
    const auto detectJson = service.handle({NativeSettingsBridge::AgentConnectorAction::detect, ""});
    assert(detectJson.find("\"providers\":[") != std::string::npos);
    assert(detectJson.find("{\"id\":\"claude_code\",\"supported\":true,\"installed\":true,\"configured\":false,\"busy\":false,\"canConnect\":true,\"canAutoLogin\":true,\"canDisconnectLocal\":false}") != std::string::npos);
    assert(detectJson.find("{\"id\":\"codex\",\"supported\":true,\"installed\":true,\"configured\":false,\"busy\":false,\"canConnect\":true,\"canAutoLogin\":true,\"canDisconnectLocal\":false}") != std::string::npos);
    assert(detectJson.find("{\"id\":\"gemini_cli\",\"supported\":true,\"installed\":false") != std::string::npos);

    const auto claudeReply = service.handle({NativeSettingsBridge::AgentConnectorAction::connect, "claude_code"});
    assert(claudeReply.find("\"status\":\"connected\"") != std::string::npos);
    assert(runs.size() == 2);
    assert(runs[0].args == std::vector<std::string>({"mcp", "add", "--transport", "http", "--scope", "user", "graf", "https://rec.2brain.pro/mcp"}));
    assert(runs[0].timeout == 15 && runs[0].cancelGen.has_value());
    assert(runs[1].args == std::vector<std::string>({"mcp", "login", "graf"}));
    assert(runs[1].timeout == 180 && runs[1].cancelGen == runs[0].cancelGen);
    assert(focusCount == 1);

    // Local disconnect runs logout then remove (matching macOS).
    runs.clear();
    const auto discReply = service.handle({NativeSettingsBridge::AgentConnectorAction::disconnectLocal, "claude_code"});
    assert(discReply.find("\"status\":\"disconnected\"") != std::string::npos);
    assert(runs.size() == 2);
    assert(runs[0].args == std::vector<std::string>({"mcp", "logout", "graf"}));
    assert(runs[1].args == std::vector<std::string>({"mcp", "remove", "--scope", "user", "graf"}));

    // Codex uses single-step built-in OAuth login (180s timeout, never runs second `codex mcp login`).
    runs.clear();
    const auto codexReply = service.handle({NativeSettingsBridge::AgentConnectorAction::connect, "codex"});
    assert(codexReply.find("\"status\":\"connected\"") != std::string::npos);
    assert(runs.size() == 1);
    assert(runs[0].args == std::vector<std::string>({"mcp", "add", "graf", "--url", "https://rec.2brain.pro/mcp"}));
    assert(runs[0].timeout == 180 && runs[0].cancelGen.has_value());
    assert(focusCount == 2);

    // Cancellation during `add` must abort before focusing window.
    runs.clear();
    cancelDuringAdd = true;
    const auto cancelledReply = service.handle({NativeSettingsBridge::AgentConnectorAction::connect, "codex"});
    cancelDuringAdd = false;
    assert(cancelledReply.find("\"status\":\"cancelled\"") != std::string::npos);
    assert(runs.size() == 1);
    assert(focusCount == 2);
}

void testGeminiCliAddOnlyDoesNotInvokeMissingLoginCommand() {
    using namespace graf::windows;
    std::vector<std::vector<std::string>> calls;
    AgentConnectorsService::Hooks hooks;
    hooks.findCliBinary = [](std::string_view name) -> std::optional<std::filesystem::path> {
        if (name == "gemini") return std::filesystem::path("/fake/bin/gemini.cmd");
        return std::nullopt;
    };
    hooks.runProcess = [&](const std::filesystem::path&,
                           const std::vector<std::string>& args,
                           std::uint32_t,
                           std::optional<std::uint64_t>) {
        calls.push_back(args);
        return AgentConnectorProcessResult{0, false, false};
    };

    AgentConnectorsService service("https://rec.2brain.pro/mcp", "https://claude.ai/directory", "https://chatgpt.com/plugins", hooks);
    const auto reply = service.handle({NativeSettingsBridge::AgentConnectorAction::connect, "gemini_cli"});
    assert(calls.size() == 1);
    assert(calls[0] == std::vector<std::string>({"mcp", "add", "--scope", "user", "--transport", "http", "graf", "https://rec.2brain.pro/mcp"}));
    assert(reply.find("\"status\":\"configured\"") != std::string::npos);
    assert(reply.find("/mcp auth graf") != std::string::npos);
}

void testAntigravityAtomicJsonMergeCreatesBackupPreservesSiblingsAndRemovesCleanly() {
    using namespace graf::windows;
    const auto tempDir = std::filesystem::temp_directory_path() / "graf_win_antigravity_test";
    std::error_code ec;
    std::filesystem::remove_all(tempDir, ec);
    std::filesystem::create_directories(tempDir, ec);
    assert(!ec);

    const auto configPath = tempDir / "mcp_config.json";
    const std::string original = R"({
  "theme": "dark",
  "mcpServers": {
    "github": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"]}
  }
})";
    {
        std::ofstream out(configPath, std::ios::binary);
        out << original;
    }

    assert(!AgentConnectorsService::hasAntigravityServer(original));
    assert(AgentConnectorsService::upsertAntigravityConfigFile(configPath, "https://rec.2brain.pro/mcp"));
    const auto backupPath = tempDir / "mcp_config.json.bak";
    assert(std::filesystem::exists(backupPath));
    assert(readFile(backupPath) == original);

    const auto merged = readFile(configPath);
    assert(AgentConnectorsService::hasAntigravityServer(merged));
    assert(merged.find("\"theme\": \"dark\"") != std::string::npos);
    assert(merged.find("\"github\"") != std::string::npos);
    assert(merged.find("\"graf\": {\"disabled\":false,\"serverUrl\":\"https://rec.2brain.pro/mcp\"}") != std::string::npos);

    // Reject corrupt JSON cleanly without clobbering.
    assert(!AgentConnectorsService::mergeAntigravityMcpConfig("{not valid json", "https://rec.2brain.pro/mcp"));
    assert(!AgentConnectorsService::mergeAntigravityMcpConfig("{\"mcpServers\": []}", "https://rec.2brain.pro/mcp"));

    // Remove only graf while preserving github and theme.
    assert(AgentConnectorsService::removeAntigravityConfigFile(configPath));
    const auto afterRemove = readFile(configPath);
    assert(!AgentConnectorsService::hasAntigravityServer(afterRemove));
    assert(afterRemove.find("\"github\"") != std::string::npos);
    assert(afterRemove.find("\"theme\": \"dark\"") != std::string::npos);
    assert(afterRemove.find("\"graf\"") == std::string::npos);

    // Empty 0-byte mcp_config.json (fresh Antigravity install) must succeed cleanly.
    {
        std::ofstream emptyOut(configPath, std::ios::binary | std::ios::trunc);
    }
    assert(AgentConnectorsService::upsertAntigravityConfigFile(configPath, "https://rec.2brain.pro/mcp"));
    assert(AgentConnectorsService::hasAntigravityServer(readFile(configPath)));

    std::filesystem::remove_all(tempDir, ec);
}

void testGeminiCliFallsBackToSettingsJsonOnAuthExit41() {
    using namespace graf::windows;
    const auto tempDir = std::filesystem::temp_directory_path() / "graf_win_gemini_fallback_test";
    std::error_code ec;
    std::filesystem::remove_all(tempDir, ec);
    std::filesystem::create_directories(tempDir, ec);
    assert(!ec);

    const auto settingsPath = tempDir / "settings.json";
    {
        std::ofstream out(settingsPath, std::ios::binary);
        out << R"({"hooks":{"SessionStart":[]}})";
    }

    int runCount = 0;
    AgentConnectorsService::Hooks hooks;
    hooks.findCliBinary = [](std::string_view name) -> std::optional<std::filesystem::path> {
        if (name == "gemini") return std::filesystem::path("/fake/bin/gemini.cmd");
        return std::nullopt;
    };
    hooks.geminiSettingsPath = [&] { return settingsPath; };
    hooks.runProcess = [&](const std::filesystem::path&,
                           const std::vector<std::string>&,
                           std::uint32_t,
                           std::optional<std::uint64_t>) {
        ++runCount;
        return AgentConnectorProcessResult{41, false, false};
    };

    AgentConnectorsService service("https://rec.2brain.pro/mcp", "https://claude.ai/directory/graf", "https://chatgpt.com/plugins", hooks);
    const auto reply = service.handle({NativeSettingsBridge::AgentConnectorAction::connect, "gemini_cli"});
    assert(runCount == 1);
    assert(reply.find("\"status\":\"configured\"") != std::string::npos);
    const auto merged = readFile(settingsPath);
    assert(merged.find("\"hooks\"") != std::string::npos);
    assert(merged.find("\"graf\": {\"type\":\"http\",\"url\":\"https://rec.2brain.pro/mcp\"}") != std::string::npos);

    const auto removed = service.handle({NativeSettingsBridge::AgentConnectorAction::disconnectLocal, "gemini_cli"});
    assert(removed.find("\"status\":\"disconnected\"") != std::string::npos);
    const auto afterRemove = readFile(settingsPath);
    assert(afterRemove.find("\"hooks\"") != std::string::npos);
    assert(afterRemove.find("\"graf\"") == std::string::npos);

    std::filesystem::remove_all(tempDir, ec);
}

} // namespace

int main() {
    testDeeplinksMatchOfficialFormats();
    testSafeCliArgumentAndCmdPathAllowlistsBlockInjection();
    testCatalogAndIdeConnectReturnOpenedStatusMatchingCabinetJs();
    testClaudeCodeAndCodexConnectDisconnectAndCancelMidFlow();
    testGeminiCliAddOnlyDoesNotInvokeMissingLoginCommand();
    testAntigravityAtomicJsonMergeCreatesBackupPreservesSiblingsAndRemovesCleanly();
    testGeminiCliFallsBackToSettingsJsonOnAuthExit41();
    std::puts("AgentConnectorsServiceTests passed");
    return 0;
}
