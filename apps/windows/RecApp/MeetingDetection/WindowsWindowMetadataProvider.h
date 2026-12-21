#pragma once

#include "VerifiedTargetRegistry.h"

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace graf::windows {

struct WindowMetadata {
    std::uint32_t processId = 0;
    std::string executableName;
    std::string windowTitle;
    std::string browserUrl;
};

struct CleanedMeetingTitle {
    std::string title;
    std::string source; // "browser_tab" | "window_title"
    std::string serviceFamily;
    std::string serviceName;
};

struct BrowserClassification {
    std::string targetKey;
    std::string serviceFamily;
    std::string displayName;
    std::string sanitizedHost;
    bool isMeetingRoom = false;
    bool isExcluded = false;
    bool isUnknownHost = false;
};

class WindowsWindowMetadataProvider final {
public:
    // Collect visible top-level window titles (and Chromium/Firefox URL bar via UI Automation
    // when available). Safe off-UI-thread; never logs raw URLs or window titles.
    [[nodiscard]] static std::vector<WindowMetadata> collectWindows(
        const std::vector<std::uint32_t>& targetProcessIds = {});

    [[nodiscard]] static bool isBrowserExecutable(std::string_view exeName) noexcept;
    [[nodiscard]] static bool isNonTargetExecutable(std::string_view exeName) noexcept;
    [[nodiscard]] static bool isNonTargetWindowTitle(std::string_view rawTitle) noexcept;
    [[nodiscard]] static std::optional<BrowserClassification> classifyBrowserUrl(
        std::string_view rawUrl,
        const std::vector<DynamicBrowserRule>& dynamicRules = {});
    [[nodiscard]] static std::optional<BrowserClassification> classifyWindowTitle(std::string_view rawTitle);
    [[nodiscard]] static std::optional<CleanedMeetingTitle> extractMeetingTitle(
        std::string_view rawTitle,
        bool isBrowser,
        std::string_view serviceFamily = {},
        std::string_view serviceName = {});
    [[nodiscard]] static bool isSafeTitle(std::string_view value) noexcept;
    [[nodiscard]] static bool isGenericOrRoomCode(std::string_view value) noexcept;
};

} // namespace graf::windows
