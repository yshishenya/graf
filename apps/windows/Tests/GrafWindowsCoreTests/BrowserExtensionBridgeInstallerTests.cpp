#include "../../RecApp/MeetingDetection/WindowsBrowserExtensionBridge.h"

#include <cassert>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <string>

int main() {
    using namespace graf::windows;
    const auto tempDir = std::filesystem::temp_directory_path() / "graf_win_bridge_installer_tests";
    std::error_code ec;
    std::filesystem::remove_all(tempDir, ec);
    std::filesystem::create_directories(tempDir, ec);

    const auto fakeBundledExe = tempDir / "bundled" / "graf-browser-bridge-host.exe";
    std::filesystem::create_directories(fakeBundledExe.parent_path(), ec);
    {
        std::ofstream out(fakeBundledExe, std::ios::binary);
        out << "MZ_TEST_HOST_V1";
    }

    BrowserExtensionDistributionConfig cfg;
    cfg.chromeWebStoreExtensionId = std::string(32, 'a');
    cfg.edgeAddonsExtensionId = std::string(32, 'b');
    cfg.chromeWebStoreUrl = "https://chromewebstore.google.com/detail/" + cfg.chromeWebStoreExtensionId;
    cfg.edgeAddonsUrl = "https://microsoftedge.microsoft.com/addons/detail/" + cfg.edgeAddonsExtensionId;
    cfg.firefoxAmoUrl = "https://addons.mozilla.org/firefox/addon/graf-meeting-bridge/";

    std::map<std::string, std::string> reg;
    WindowsBrowserExtensionBridgeInstaller installer(cfg, "GRAF");
    installer.setDetectedBrowsersOverride({
        WindowsBrowserKind::Chrome,
        WindowsBrowserKind::Edge,
        WindowsBrowserKind::Yandex,
        WindowsBrowserKind::Firefox
    });
    installer.setInstallDirectoryOverride((tempDir / "installed").u8string());
    installer.setRegistryHooks(
        [&](const std::string& key, const std::string& name, const std::string& val) {
            reg[key + "|" + name] = val;
            return true;
        },
        [&](const std::string& key) {
            for (auto it = reg.begin(); it != reg.end();) {
                if (it->first.rfind(key + "|", 0) == 0) it = reg.erase(it);
                else ++it;
            }
            return true;
        },
        [&](const std::string& key, const std::string& name, std::string& outVal) {
            auto it = reg.find(key + "|" + name);
            if (it == reg.end()) return false;
            outVal = it->second;
            return true;
        }
    );

    const auto status = installer.provisionIfNeeded(fakeBundledExe.u8string(), "2026.12.21.6");
    assert(status.error.empty());
    assert(!status.waitingForStoreIds);
    assert(status.registeredBrowsers.size() == 4);
    assert(status.externalPromptBrowsers.size() == 3);

    const auto chromeManifestPath = tempDir / "installed" / "pro.2brain.graf.bridge.chromium.json";
    const auto fxManifestPath = tempDir / "installed" / "pro.2brain.graf.bridge.firefox.json";
    std::ifstream chromeIn(chromeManifestPath);
    std::string chromeJson((std::istreambuf_iterator<char>(chromeIn)), {});
    std::ifstream fxIn(fxManifestPath);
    std::string fxJson((std::istreambuf_iterator<char>(fxIn)), {});
    assert(chromeJson.find("\"allowed_origins\"") != std::string::npos);
    assert(chromeJson.find("\"allowed_extensions\"") == std::string::npos);
    assert(fxJson.find("\"allowed_extensions\"") != std::string::npos);
    assert(fxJson.find("\"allowed_origins\"") == std::string::npos);
    assert(isOwnedBrowserBridgeManifestJson(chromeJson, "pro.2brain.graf.bridge"));

    assert(reg["Software\\Google\\Chrome\\Extensions\\" + cfg.chromeWebStoreExtensionId + "|update_url"] ==
           WindowsBrowserExtensionBridgeInstaller::kChromeUpdateUrl);
    assert(reg["Software\\Microsoft\\Edge\\Extensions\\" + cfg.edgeAddonsExtensionId + "|update_url"] ==
           WindowsBrowserExtensionBridgeInstaller::kEdgeUpdateUrl);

    // Event parser rejects paths/queries/@/backslash in origin, spoofed nested keys, and truncates UTF-8 cleanly.
    assert(!parseBrowserBridgeEventJson(R"({"browser":"chrome","tabId":"1","origin":"https://meet.google.com/abc-defg"})").has_value());
    assert(!parseBrowserBridgeEventJson(R"({"browser":"chrome","tabId":"1","origin":"https://evil@meet.google.com"})").has_value());
    assert(!parseBrowserBridgeEventJson(R"({"browser":"chrome","tabId":"1","origin":"https://meet.google.com\\foo"})").has_value());
    assert(!parseBrowserBridgeEventJson(R"({"browser":"chrome","tabId":"1","sanitizedTitle":"\"origin\":\"https://meet.google.com\""})").has_value());
    auto cyr = parseBrowserBridgeEventJson("{\"browser\":\"chrome\",\"tabId\":\"2\",\"origin\":\"https://telemost.yandex.ru\",\"sanitizedTitle\":\"" + std::string(180, 'a') + "\xd0\x9f\xd1\x80\xd0\xb8\xd0\xb2\xd0\xb5\xd1\x82\",\"micMuteState\":\"muted\"}");
    assert(cyr.has_value());
    assert(cyr->sanitizedTitle.size() == 160);
    auto cyr2 = parseBrowserBridgeEventJson("{\"browser\":\"chrome\",\"tabId\":\"3\",\"origin\":\"https://telemost.yandex.ru\",\"sanitizedTitle\":\"" + std::string(159, 'a') + "\xd0\xaf\xd0\xb0\",\"micMuteState\":\"muted\"}");
    assert(cyr2.has_value());
    assert(cyr2->sanitizedTitle.size() == 161); // 159 ASCII + 1 full 2-byte UTF-8 char = 161 bytes (no split byte!)
    assert(!parseBrowserBridgeEventJson(R"({"browser":"chrome","tabId":"1","origin":"https://meet.google.com","pathClass":"bad_class"})").has_value());
    auto evt = parseBrowserBridgeEventJson(R"({"browser":"chrome","tabId":"7","origin":"https://meet.google.com","pathClass":"meeting_room","pageState":"joined_meeting","sanitizedTitle":"\u041f\u043b\u0430\u043d","micActive":true,"micMuteState":"unmuted","audible":true})");
    assert(evt.has_value());
    assert(evt->origin == "https://meet.google.com");
    assert(evt->sanitizedTitle == "\xd0\x9f\xd0\xbb\xd0\xb0\xd0\xbd");
    assert(evt->micActive);

    WindowsBrowserExtensionBridgeServer server(R"(\\.\pipe\GRAF.Test)");
    const auto now = std::chrono::system_clock::now();
    for (int i = 0; i < 80; ++i) {
        server.ingestJsonForTest("{\"browser\":\"chrome\",\"tabId\":\"" + std::to_string(i) + "\",\"origin\":\"https://meet.google.com\",\"pageState\":\"joined_meeting\",\"audible\":true}", now);
    }
    assert(server.currentEvents(now).size() == 64);
    server.ingestJsonForTest(R"({"browser":"chrome","tabId":"79","origin":"https://closed.invalid","pageState":"unknown"})", now);
    assert(server.currentEvents(now).size() == 63);

    // Foreign manifest under another browser is preserved during uninstall.
    const auto foreignManifest = tempDir / "foreign.json";
    {
        std::ofstream out(foreignManifest);
        out << R"({"name":"pro.2brain.graf.bridge","description":"Other Vendor"})";
    }
    reg["Software\\Vivaldi\\NativeMessagingHosts\\pro.2brain.graf.bridge|"] = foreignManifest.u8string();

    installer.uninstall();
    assert(reg.size() == 1);
    assert(reg.count("Software\\Vivaldi\\NativeMessagingHosts\\pro.2brain.graf.bridge|") == 1);
    assert(!std::filesystem::exists(chromeManifestPath));
    assert(!std::filesystem::exists(fxManifestPath));

    std::filesystem::remove_all(tempDir, ec);
    std::cout << "BrowserExtensionBridgeInstallerTests PASSED\n";
    return 0;
}
