#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace graf::windows {

enum class WindowsOnboardingStep {
    sound = 0,
    workflow = 1,
    calendar = 2,
    finish = 3,
};

enum class WindowsAutoRecordPreset {
    ask = 0,
    always = 1,
    never = 2,
};

struct WindowsOnboardingFlags {
    bool completed = false;
    bool deferred = false;
    bool firstRecordingHintSeen = false;
    bool firstCloseHintSeen = false;
    bool allowSystemAudioOnly = false;
    WindowsOnboardingStep resumeStep = WindowsOnboardingStep::sound;
};

struct WindowsWebViewFailureGuidance {
    bool isMissingWebViewRuntime = false;
    std::string title;
    std::string detail;
    std::string actionLabel;
    std::string downloadUrl;
};

struct WindowsBrowserAuthStart {
    std::string codeVerifier;
    std::string codeChallenge;
    std::string browserUrl;
};

class WindowsOnboardingState final {
public:
    static constexpr std::string_view kMicrosoftStoreProductUri = "ms-windows-store://pdp/?productid=9PLTQD4KRC8L";
    static constexpr std::string_view kWebView2DownloadUrl = "https://go.microsoft.com/fwlink/p/?LinkId=2124703";

    [[nodiscard]] static std::string serializeFlags(const WindowsOnboardingFlags& flags);
    [[nodiscard]] static WindowsOnboardingFlags parseFlags(std::string_view serialized) noexcept;

    [[nodiscard]] static std::string computePkceS256Challenge(std::string_view verifier);
    [[nodiscard]] static WindowsBrowserAuthStart prepareBrowserAuth(
        std::string_view origin,
        std::string_view provider,
        std::string_view authProvider,
        std::string_view scheme = "grafrec",
        std::string_view verifierOverride = {});

    [[nodiscard]] static std::optional<std::string> parseAuthCallbackCode(std::string_view uri);
    [[nodiscard]] static std::optional<std::string> normalizeManualCode(std::string_view raw);

    [[nodiscard]] static WindowsWebViewFailureGuidance classifyWebViewFailure(std::string_view failureDetail);
    [[nodiscard]] static std::string formatMicrophoneGuide(std::string_view appDisplayName);
    [[nodiscard]] static std::string readinessBridgeJson(
        bool permissionsReady,
        bool microphoneReady,
        bool autoStartEnabled,
        std::string_view appDisplayName);
};

} // namespace graf::windows
