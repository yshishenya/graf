#pragma once

#include "NativeSettingsBridge.h"

#include <atomic>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace graf::windows {

enum class AgentConnectorKind {
    catalogLink,
    ideDeeplink,
    cliAddAndLogin,
    cliAddBuiltInLogin,
    cliAddOnly,
    jsonConfigFile,
};

struct AgentConnectorDescriptor {
    std::string id;
    std::string displayName;
    AgentConnectorKind kind = AgentConnectorKind::catalogLink;
    std::string targetUrl;
    std::string binaryName;
    std::vector<std::string> addArguments;
    std::vector<std::string> loginArguments;
    std::vector<std::string> logoutArguments;
    std::vector<std::string> removeArguments;
    std::string manualFollowupCommand;
};

struct AgentConnectorProcessResult {
    int exitCode = -1;
    bool timedOut = false;
    bool cancelled = false;
};

class AgentConnectorsService final {
public:
    struct ActiveHandles {
        std::uintptr_t process = 0;
        std::uintptr_t job = 0;
    };

    struct Hooks {
        std::function<std::optional<std::filesystem::path>(std::string_view binaryName)> findCliBinary;
        std::function<bool()> isCursorInstalled;
        std::function<bool()> isVsCodeInstalled;
        std::function<std::filesystem::path()> antigravityConfigPath;
        std::function<bool(const std::filesystem::path&)> antigravityDirExists;
        std::function<bool()> openAntigravityApp;
        std::function<std::filesystem::path()> claudeConfigPath;
        std::function<std::filesystem::path()> codexConfigPath;
        std::function<std::filesystem::path()> geminiSettingsPath;
        std::function<bool(std::string_view url)> openUrl;
        std::function<AgentConnectorProcessResult(
            const std::filesystem::path& executable,
            const std::vector<std::string>& arguments,
            std::uint32_t timeoutSeconds,
            std::optional<std::uint64_t> cancelGeneration)> runProcess;
        std::function<void()> cancelActiveProcess;
        std::function<void()> bringAppToFront;
    };

    explicit AgentConnectorsService(
        std::string mcpEndpointUrl,
        std::string claudeDirectoryUrl = "https://claude.ai/directory/graf",
        std::string chatgptDirectoryUrl = "https://chatgpt.com",
        Hooks hooks = {});

    static std::vector<AgentConnectorDescriptor> defaultDescriptors(
        std::string_view mcpEndpointUrl,
        std::string_view claudeDirectoryUrl = "https://claude.ai/directory/graf",
        std::string_view chatgptDirectoryUrl = "https://chatgpt.com");

    // Official Cursor deeplink: config is base64 of inner {"url":"..."} without mcpServers wrapper.
    [[nodiscard]] static std::string buildCursorDeeplink(std::string_view mcpEndpointUrl);
    // Official VS Code deeplink: vscode:mcp/install?<percent-encoded {"name":"graf","type":"http","url":"..."}>
    [[nodiscard]] static std::string buildVsCodeDeeplink(std::string_view mcpEndpointUrl);

    // Strict allowlist for static CLI arguments (no shell metacharacters, quotes, whitespace or newlines).
    [[nodiscard]] static bool isSafeCliArgument(std::string_view argument) noexcept;
    // Strict allowlist for .cmd/.bat shim executable paths passed to cmd.exe /d /c (no %, ", &, |, <, >, ^, !).
    [[nodiscard]] static bool isSafeWindowsCmdPath(std::wstring_view path) noexcept;
    [[nodiscard]] static std::string quoteWindowsArgument(std::string_view argument);

    // Pure JSON & TOML helpers preserving sibling MCP servers and top-level keys verbatim.
    [[nodiscard]] static bool hasAntigravityServer(std::string_view existingJson);
    [[nodiscard]] static bool hasCodexGrafSection(std::string_view existingToml);
    [[nodiscard]] static std::optional<std::string> mergeAntigravityMcpConfig(
        std::string_view existingJson, std::string_view mcpEndpointUrl);
    [[nodiscard]] static std::optional<std::string> removeAntigravityMcpConfig(
        std::string_view existingJson);

    // Atomic file write with .bak backup before replacing.
    [[nodiscard]] static bool upsertAntigravityConfigFile(
        const std::filesystem::path& configPath, std::string_view mcpEndpointUrl);
    [[nodiscard]] static bool removeAntigravityConfigFile(
        const std::filesystem::path& configPath);
    [[nodiscard]] static bool upsertGeminiSettingsFile(
        const std::filesystem::path& settingsPath, std::string_view mcpEndpointUrl);
    [[nodiscard]] static bool removeGeminiSettingsFile(
        const std::filesystem::path& settingsPath);

    [[nodiscard]] std::string handle(const NativeSettingsBridge::AgentConnectorRequest& request);
    void cancelActive() noexcept;

private:
    static Hooks nativeHooks(const std::shared_ptr<std::atomic<std::uint64_t>>& cancelGeneration,
                             const std::shared_ptr<std::mutex>& processMutex,
                             const std::shared_ptr<ActiveHandles>& activeHandles,
                             std::function<void()> bringAppToFront);

    [[nodiscard]] std::vector<NativeSettingsBridge::AgentProviderCapability> detectProviders() const;
    [[nodiscard]] std::string connectProvider(const AgentConnectorDescriptor& descriptor);
    [[nodiscard]] std::string disconnectLocalProvider(const AgentConnectorDescriptor& descriptor);

    std::string mcpEndpointUrl_;
    std::vector<AgentConnectorDescriptor> descriptors_;
    std::shared_ptr<std::atomic<std::uint64_t>> cancelGeneration_ =
        std::make_shared<std::atomic<std::uint64_t>>(0);
    std::shared_ptr<std::mutex> processMutex_ = std::make_shared<std::mutex>();
    std::shared_ptr<ActiveHandles> activeHandles_ = std::make_shared<ActiveHandles>();
    mutable std::mutex stateMutex_;
    std::string busyProviderId_;
    Hooks hooks_;
};

} // namespace graf::windows
