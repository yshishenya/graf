#pragma once

#include <chrono>
#include <cstdint>
#include <functional>
#include <map>
#include <mutex>
#include <optional>
#include <string>
#include <vector>

namespace graf::windows {

struct BrowserExtensionDistributionConfig {
    std::string nativeHostName = "pro.2brain.graf.bridge";
    std::string firefoxExtensionId = "bridge@graf.2brain.pro";
    std::string chromeWebStoreExtensionId;
    std::string edgeAddonsExtensionId;
    std::string chromeWebStoreUrl;
    std::string edgeAddonsUrl;
    std::string firefoxAmoUrl;
    std::string privacyPolicyUrl = "https://rec.2brain.pro/privacy/extension";

    static bool isValidChromiumExtensionId(const std::string& id);
    static bool isValidFirefoxExtensionId(const std::string& id);
    std::vector<std::string> validChromiumExtensionIds() const;
};

enum class WindowsBrowserKind {
    Chrome,
    Edge,
    Yandex,
    Brave,
    Vivaldi,
    Opera,
    Firefox
};

std::string windowsBrowserDisplayName(WindowsBrowserKind kind);
std::string windowsBrowserKey(WindowsBrowserKind kind);
bool windowsBrowserIsFirefox(WindowsBrowserKind kind);

struct WindowsBrowserDescriptor {
    WindowsBrowserKind kind;
    // Registry key under HKCU where NativeMessagingHosts\<hostName> is registered.
    std::string hkcuNativeMessagingPath;
    // Optional Registry key under HKCU where External Extensions\<extId> is registered.
    std::string hkcuExternalExtensionsPath;
    bool prefersEdgeUpdateUrl = false;
    // Paths relative to %LOCALAPPDATA% / %APPDATA% used to detect installed profiles.
    std::vector<std::string> localAppDataProfiles;
    std::vector<std::string> roamingAppDataProfiles;
    std::vector<std::string> executableCandidates;

    static const std::vector<WindowsBrowserDescriptor>& defaultBrowsers();
};

struct WindowsBrowserBridgeStatus {
    std::vector<WindowsBrowserKind> detectedBrowsers;
    std::vector<WindowsBrowserKind> registeredBrowsers;
    std::vector<WindowsBrowserKind> externalPromptBrowsers;
    bool waitingForStoreIds = true;
    std::string helperPath;
    std::string appVersion;
    std::string error;

    std::string summaryUtf8() const;
};

struct SanitizedBrowserBridgeEvent {
    std::string browser;
    std::string tabId;
    std::string origin;
    std::string pathClass;
    std::string pageState;
    std::string sanitizedTitle;
    bool micActive = false;
    std::string micMuteState = "unknown";
    bool audible = false;
    std::chrono::system_clock::time_point observedAt;
};

/// Чистая генерация и проверка JSON-манифестов (общая для тестов на macOS и Windows).
std::string buildChromiumNativeHostManifestJson(
    const std::string& hostName,
    const std::string& executablePath,
    const std::vector<std::string>& chromiumExtensionIds
);

std::string buildFirefoxNativeHostManifestJson(
    const std::string& hostName,
    const std::string& executablePath,
    const std::string& firefoxExtensionId
);

std::optional<SanitizedBrowserBridgeEvent> parseBrowserBridgeEventJson(
    const std::string& json,
    std::chrono::system_clock::time_point now = std::chrono::system_clock::now()
);

bool isOwnedBrowserBridgeManifestJson(
    const std::string& json,
    const std::string& hostName
);

class WindowsBrowserExtensionBridgeInstaller {
public:
    static constexpr const char* kOwnershipMarker = "GRAF Desktop meeting metadata bridge";
    static constexpr const char* kChromeUpdateUrl = "https://clients2.google.com/service/update2/crx";
    static constexpr const char* kEdgeUpdateUrl = "https://edge.microsoft.com/extensionwebstorebase/v1/crx";

    using RegistryReaderFn = std::function<bool(const std::string& subKey, const std::string& valueName, std::string& outValue)>;
    using RegistryWriterFn = std::function<bool(const std::string& subKey, const std::string& valueName, const std::string& value)>;
    using RegistryDeleterFn = std::function<bool(const std::string& subKey)>;

    explicit WindowsBrowserExtensionBridgeInstaller(
        BrowserExtensionDistributionConfig config = {},
        std::string channelFolderName = "GRAF"
    );

    WindowsBrowserBridgeStatus provisionIfNeeded(
        const std::string& bundledHelperPath,
        const std::string& appVersion,
        bool force = false,
        const std::vector<std::string>& extraChromiumIds = {}
    );

    void uninstall();

    static std::string defaultPipeName(const std::string& channelFolderName);
    static std::string defaultInstallDirectory(const std::string& channelFolderName);
    static std::vector<std::string> extraChromiumIdsFromEnvironment();
    std::optional<std::string> storeUrlForFirstBrowser(const std::vector<WindowsBrowserKind>& detected) const;
    const BrowserExtensionDistributionConfig& config() const { return config_; }

    // Тестовые швы (не используются в продакшене).
    void setDetectedBrowsersOverride(std::vector<WindowsBrowserKind> overrideBrowsers);
    void setInstallDirectoryOverride(std::string dir);
    void setRegistryHooks(RegistryWriterFn writer, RegistryDeleterFn deleter, RegistryReaderFn reader = {});

private:
    BrowserExtensionDistributionConfig config_;
    std::string channelFolderName_;
    std::optional<std::vector<WindowsBrowserKind>> detectedOverride_;
    std::optional<std::string> installDirOverride_;
    RegistryReaderFn registryReader_;
    RegistryWriterFn registryWriter_;
    RegistryDeleterFn registryDeleter_;
    std::mutex mutex_;
    WindowsBrowserBridgeStatus lastStatus_;
};

/// Простая потокобезопасная шина приёма сообщений от Native Messaging на Windows через Named Pipe.
class WindowsBrowserExtensionBridgeServer {
public:
    explicit WindowsBrowserExtensionBridgeServer(std::string pipeName);
    ~WindowsBrowserExtensionBridgeServer();

    WindowsBrowserExtensionBridgeServer(const WindowsBrowserExtensionBridgeServer&) = delete;
    WindowsBrowserExtensionBridgeServer& operator=(const WindowsBrowserExtensionBridgeServer&) = delete;

    bool start();
    void stop();
    std::vector<SanitizedBrowserBridgeEvent> currentEvents(
        std::chrono::system_clock::time_point now = std::chrono::system_clock::now(),
        std::chrono::seconds staleAfter = std::chrono::seconds(45)
    );
    void ingestJsonForTest(
        const std::string& json,
        std::chrono::system_clock::time_point now = std::chrono::system_clock::now()
    );

private:
    void ingest(const std::string& json, std::chrono::system_clock::time_point now);
    void pruneLocked(std::chrono::system_clock::time_point now, std::chrono::seconds staleAfter);
    std::string pipeName_;
    std::mutex mutex_;
    std::map<std::string, SanitizedBrowserBridgeEvent> activeTabs_;
    bool running_ = false;
#ifdef _WIN32
    void* stopEvent_ = nullptr;
    void* workerThread_ = nullptr;
#endif
};

}  // namespace graf::windows
