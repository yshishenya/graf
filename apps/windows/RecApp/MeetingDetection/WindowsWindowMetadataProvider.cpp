#include "WindowsWindowMetadataProvider.h"

#include <algorithm>
#include <array>
#include <cctype>

#ifdef _WIN32
#include <windows.h>
#include <objbase.h>
#include <oleauto.h>
#include <uiautomation.h>
#include <wrl/client.h>
#endif

namespace graf::windows {
namespace {

std::string toLowerText(std::string_view text) {
    std::string out;
    out.reserve(text.size());
    for (std::size_t i = 0; i < text.size(); ++i) {
        const auto c = static_cast<unsigned char>(text[i]);
        if (c < 0x80) {
            out.push_back(static_cast<char>(std::tolower(c)));
        } else if (c == 0xD0 && i + 1 < text.size()) {
            const auto next = static_cast<unsigned char>(text[i + 1]);
            if (next >= 0x90 && next <= 0x9F) { // А-П -> а-п
                out.push_back(static_cast<char>(0xD0));
                out.push_back(static_cast<char>(next + 0x20));
                ++i;
            } else if (next >= 0xA0 && next <= 0xAF) { // Р-Я -> р-я
                out.push_back(static_cast<char>(0xD1));
                out.push_back(static_cast<char>(next - 0x20));
                ++i;
            } else if (next == 0x81) { // Ё -> ё
                out.push_back(static_cast<char>(0xD1));
                out.push_back(static_cast<char>(0x91));
                ++i;
            } else {
                out.push_back(static_cast<char>(c));
            }
        } else {
            out.push_back(static_cast<char>(c));
        }
    }
    return out;
}

std::string toLowerAscii(std::string_view text) {
    return toLowerText(text);
}

bool hasOpenAISecretToken(std::string_view value) noexcept {
    for (std::size_t i = 0; i + 11 <= value.size(); ++i) {
        const bool boundary = (i == 0) || !(std::isalnum(static_cast<unsigned char>(value[i - 1])));
        if (!boundary) continue;
        const bool prefix = (value[i] == 's' || value[i] == 'S') &&
            (value[i + 1] == 'k' || value[i + 1] == 'K') && value[i + 2] == '-';
        if (!prefix) continue;
        std::size_t run = 0;
        while (i + 3 + run < value.size()) {
            const auto ch = static_cast<unsigned char>(value[i + 3 + run]);
            if (std::isalnum(ch) || ch == '_' || ch == '-') ++run;
            else break;
        }
        if (run >= 8) return true;
    }
    return false;
}

bool hasDomainWithPath(std::string_view value) noexcept {
    for (std::size_t i = 0; i < value.size(); ++i) {
        if (value[i] != '/') continue;
        if (i == 0 || i + 1 >= value.size() || std::isspace(static_cast<unsigned char>(value[i + 1]))) continue;
        if (i > 0 && value[i - 1] == ':') continue;
        std::size_t j = i;
        bool hasDot = false;
        while (j > 0) {
            const auto ch = static_cast<unsigned char>(value[j - 1]);
            if (std::isalnum(ch) || ch == '-') --j;
            else if (ch == '.' && j < i && j > 1) { hasDot = true; --j; }
            else break;
        }
        if (hasDot && (i - j) >= 4) return true;
    }
    return false;
}

bool hasDrivePath(std::string_view value) noexcept {
    for (std::size_t i = 0; i + 2 < value.size(); ++i) {
        const bool boundary = (i == 0) || !std::isalnum(static_cast<unsigned char>(value[i - 1]));
        if (boundary && std::isalpha(static_cast<unsigned char>(value[i])) && value[i + 1] == ':' && value[i + 2] == '\\') {
            return true;
        }
    }
    return false;
}

std::string trim(std::string_view text) {
    while (!text.empty() && std::isspace(static_cast<unsigned char>(text.front()))) text.remove_prefix(1);
    while (!text.empty() && std::isspace(static_cast<unsigned char>(text.back()))) text.remove_suffix(1);
    return std::string(text);
}

bool containsAny(std::string_view haystack, std::initializer_list<std::string_view> needles) {
    for (auto n : needles) {
        if (haystack.find(n) != std::string_view::npos) return true;
    }
    return false;
}

void stripSuffix(std::string& value, std::string_view suffix) {
    if (value.size() >= suffix.size() &&
        value.compare(value.size() - suffix.size(), suffix.size(), suffix) == 0) {
        value.resize(value.size() - suffix.size());
        value = trim(value);
    }
}

void stripPrefix(std::string& value, std::string_view prefix) {
    if (value.size() >= prefix.size() && value.compare(0, prefix.size(), prefix) == 0) {
        value.erase(0, prefix.size());
        value = trim(value);
    }
}

std::string truncateUtf8(const std::string& s, std::size_t maxBytes) {
    if (s.size() <= maxBytes) return s;
    std::size_t end = maxBytes;
    while (end > 0 && (static_cast<unsigned char>(s[end]) & 0xC0) == 0x80) --end;
    return s.substr(0, end);
}

#ifdef _WIN32
using Microsoft::WRL::ComPtr;

std::string utf8FromWide(const wchar_t* wide, int len = -1) {
    if (!wide || len == 0) return {};
    const int needed = WideCharToMultiByte(CP_UTF8, 0, wide, len, nullptr, 0, nullptr, nullptr);
    if (needed <= 0) return {};
    std::string out(static_cast<std::size_t>(needed), '\0');
    WideCharToMultiByte(CP_UTF8, 0, wide, len, out.data(), needed, nullptr, nullptr);
    if (len < 0 && !out.empty() && out.back() == '\0') out.pop_back();
    return out;
}

std::string findAddressBarRecursive(IUIAutomationTreeWalker* walker, IUIAutomationElement* node, int depth) {
    if (!walker || !node || depth > 6) return {};
    CONTROLTYPEID typeId = 0;
    if (FAILED(node->get_CurrentControlType(&typeId))) return {};
    // P1 #6: Never descend into web page Document elements (eliminates reading form inputs & cuts UIA cost).
    if (typeId == UIA_DocumentControlTypeId) return {};
    if (typeId == UIA_EditControlTypeId) {
        BSTR nameBstr = nullptr;
        std::string name;
        if (SUCCEEDED(node->get_CurrentName(&nameBstr)) && nameBstr) {
            name = toLowerAscii(utf8FromWide(nameBstr));
            SysFreeString(nameBstr);
        }
        const bool looksLikeBar = containsAny(name, {"address", "search bar", "url", "location", "адрес"});
        if (looksLikeBar) {
            ComPtr<IUIAutomationValuePattern> pattern;
            if (SUCCEEDED(node->GetCurrentPatternAs(UIA_ValuePatternId, IID_PPV_ARGS(&pattern))) && pattern) {
                BSTR raw = nullptr;
                if (SUCCEEDED(pattern->get_CurrentValue(&raw)) && raw) {
                    std::string value = utf8FromWide(raw);
                    SysFreeString(raw);
                    if (!value.empty() && value.size() <= 4096 && value.find(' ') == std::string::npos &&
                        value.find('.') != std::string::npos && value.find('@') == std::string::npos) {
                        return value.rfind("http", 0) == 0 ? value : "https://" + value;
                    }
                }
            }
        }
    }
    ComPtr<IUIAutomationElement> child;
    if (FAILED(walker->GetFirstChildElement(node, &child)) || !child) return {};
    int siblings = 0;
    while (child && siblings < 32) {
        auto found = findAddressBarRecursive(walker, child.Get(), depth + 1);
        if (!found.empty()) return found;
        ComPtr<IUIAutomationElement> next;
        if (FAILED(walker->GetNextSiblingElement(child.Get(), &next))) break;
        child = std::move(next);
        ++siblings;
    }
    return {};
}

std::string readAddressBarUrl(IUIAutomation* uia, HWND hwnd) {
    if (!uia || !hwnd) return {};
    ComPtr<IUIAutomationElement> root;
    if (FAILED(uia->ElementFromHandle(hwnd, &root)) || !root) return {};
    ComPtr<IUIAutomationTreeWalker> walker;
    if (FAILED(uia->get_ControlViewWalker(&walker)) || !walker) return {};
    return findAddressBarRecursive(walker.Get(), root.Get(), 0);
}
#endif

struct HostRule {
    std::string_view domain;
    std::string_view targetKey;
    std::string_view family;
    std::string_view displayName;
};

constexpr std::array<HostRule, 26> kHostRules = {{
    {"meet.google.com", "google_meet_web", "google_meet", "Google Meet"},
    {"telemost.yandex.ru", "yandex_telemost_web", "yandex_telemost", "Yandex Telemost"},
    {"telemost.yandex.com", "yandex_telemost_web", "yandex_telemost", "Yandex Telemost"},
    {"zoom.us", "zoom_web", "zoom", "Zoom"},
    {"zoom.com", "zoom_web", "zoom", "Zoom"},
    {"teams.microsoft.com", "microsoft_teams_web", "microsoft_teams", "Microsoft Teams"},
    {"teams.live.com", "microsoft_teams_web", "microsoft_teams", "Microsoft Teams"},
    {"webex.com", "webex_web", "webex", "Webex"},
    {"talk.kontur.ru", "kontur_talk_web", "kontur_talk", "Kontur Talk"},
    {"ktalk.ru", "kontur_talk_web", "kontur_talk", "Kontur Talk"},
    {"mts-link.ru", "mts_link_web", "mts_link", "MTS Link"},
    {"webinar.ru", "mts_link_web", "mts_link", "MTS Link"},
    {"trueconf.ru", "trueconf_web", "trueconf", "TrueConf"},
    {"trueconf.com", "trueconf_web", "trueconf", "TrueConf"},
    {"jazz.sber.ru", "salutejazz_web", "salutejazz", "SaluteJazz"},
    {"salutejazz.ru", "salutejazz_web", "salutejazz", "SaluteJazz"},
    {"calls.vk.com", "vk_calls_web", "vk_calls", "VK Calls"},
    {"sferum.ru", "sferum_web", "sferum", "Sferum"},
    {"dion.vc", "dion_web", "dion", "DION"},
    {"iva.ru", "iva_connect_web", "iva_connect", "IVA Connect"},
    {"vkurse.ru", "vkurse_web", "vkurse", "VKurse"},
    {"pruffme.com", "pruffme", "pruffme", "Pruffme"},
    {"meet.jit.si", "jitsi_web", "jitsi_meet", "Jitsi Meet"},
    {"whereby.com", "whereby_web", "whereby", "Whereby"},
    {"daily.co", "daily_web", "daily", "Daily"},
    {"meet.livekit.io", "livekit_web", "livekit", "LiveKit Meet"},
}};

} // namespace

bool WindowsWindowMetadataProvider::isBrowserExecutable(std::string_view exeName) noexcept {
    const auto lower = toLowerAscii(exeName);
    static constexpr std::array<std::string_view, 14> kBrowsers = {
        "chrome.exe", "msedge.exe", "browser.exe", "firefox.exe", "brave.exe",
        "opera.exe", "vivaldi.exe", "arc.exe", "zen.exe", "waterfox.exe",
        "librewolf.exe", "floorp.exe", "chromium.exe", "thorium.exe"
    };
    return std::find(kBrowsers.begin(), kBrowsers.end(), lower) != kBrowsers.end();
}

bool WindowsWindowMetadataProvider::isNonTargetExecutable(std::string_view exeName) noexcept {
    const auto lower = toLowerAscii(exeName);
    static constexpr std::array<std::string_view, 6> kNonTargets = {
        "krisp.exe", "obs64.exe", "audacity.exe", "spotify.exe", "vlc.exe", "voicerecorder.exe"
    };
    return std::find(kNonTargets.begin(), kNonTargets.end(), lower) != kNonTargets.end();
}

bool WindowsWindowMetadataProvider::isNonTargetWindowTitle(std::string_view rawTitle) noexcept {
    const auto lower = toLowerAscii(rawTitle);
    return containsAny(lower, {
        "youtube", "spotify", "netflix", "kinopoisk", "twitch", "soundcloud", "chatgpt", "tiktok"
    });
}

std::optional<BrowserClassification> WindowsWindowMetadataProvider::classifyBrowserUrl(
    std::string_view rawUrl,
    const std::vector<DynamicBrowserRule>& dynamicRules) {
    if (rawUrl.empty() || rawUrl.size() > 4096) return std::nullopt;
    const auto lower = toLowerAscii(rawUrl);
    std::string_view rest = lower;
    if (rest.rfind("https://", 0) == 0) rest.remove_prefix(8);
    else if (rest.rfind("http://", 0) == 0) rest.remove_prefix(7);
    else return std::nullopt;

    const auto delimPos = rest.find_first_of("/?#");
    std::string host = std::string(delimPos == std::string_view::npos ? rest : rest.substr(0, delimPos));
    std::string path = (delimPos == std::string_view::npos || rest[delimPos] != '/')
        ? "/"
        : std::string(rest.substr(delimPos));
    // Preserve fragment routes (e.g. /#/room/...) for local room matching while dropping query strings.
    std::string fragment;
    if (const auto hashPos = path.find('#'); hashPos != std::string::npos) {
        fragment = path.substr(hashPos);
        path.resize(hashPos);
    }
    if (const auto q = path.find('?'); q != std::string::npos) path.resize(q);
    if (const auto fq = fragment.find('?'); fq != std::string::npos) fragment.resize(fq);
    const std::string matchPath = path + fragment;
    if (const auto port = host.find(':'); port != std::string::npos) host.resize(port);
    if (host.empty() || host.find('@') != std::string::npos || host.find('.') == std::string::npos) {
        return std::nullopt;
    }

    const bool excluded = containsAny(path, {
        "/pricing", "/tariffs", "/about", "/download", "/downloads", "/login", "/signin",
        "/signup", "/register", "/settings", "/preferences", "/blog", "/docs", "/support",
        "/landing", "/home"
    });
    const bool hasRoomPath = containsAny(matchPath, {
        "/meet/", "/meeting/", "/room/", "/rooms/", "/call/", "/calls/", "/j/", "/join/",
        "/conf/", "/conference/", "/webinar/", "/huddle/", "/html5client/", "/wc/",
        "/l/meetup-join/", "/video/", "/event/", "/wbxmjs/"
    });
    for (const auto& dyn : dynamicRules) {
        const auto dom = toLowerAscii(dyn.domain);
        const bool match = host == dom ||
            (host.size() > dom.size() &&
             host.compare(host.size() - dom.size(), dom.size(), dom) == 0 &&
             host[host.size() - dom.size() - 1] == '.');
        if (!match) continue;
        bool dynExcluded = excluded;
        for (const auto& ex : dyn.excludePathPatterns) {
            if (path.find(toLowerAscii(ex)) != std::string::npos) { dynExcluded = true; break; }
        }
        bool dynRoom = false;
        if (!dynExcluded) {
            if (dyn.roomPathPatterns.empty()) {
                dynRoom = hasRoomPath;
            } else {
                for (const auto& rp : dyn.roomPathPatterns) {
                    if (rp != "/" && matchPath.find(toLowerAscii(rp)) != std::string::npos) { dynRoom = true; break; }
                }
            }
            if (!dynRoom && host == "meet.google.com" && path.size() == 13 && path[0] == '/' &&
                path[4] == '-' && path[9] == '-') {
                const auto isLetters = [](std::string_view s) {
                    return std::all_of(s.begin(), s.end(), [](unsigned char c) { return c >= 'a' && c <= 'z'; });
                };
                if (isLetters(path.substr(1, 3)) && isLetters(path.substr(5, 4)) && isLetters(path.substr(10, 3))) {
                    dynRoom = true;
                }
            }
            if (!dynRoom && host == "meet.jit.si" && path.size() > 1 && path[0] == '/' &&
                path.find('/', 1) == std::string::npos &&
                !containsAny(path, {"/static", "/api", "/downloads", "/pricing", "/docs", "/blog", "/about"})) {
                dynRoom = true;
            }
        }
        return BrowserClassification{
            dyn.targetKey, dyn.serviceFamily, dyn.displayName,
            host, dynRoom, dynExcluded, false
        };
    }
    for (const auto& rule : kHostRules) {
        const bool match = host == rule.domain ||
            (host.size() > rule.domain.size() &&
             host.compare(host.size() - rule.domain.size(), rule.domain.size(), rule.domain) == 0 &&
             host[host.size() - rule.domain.size() - 1] == '.');
        if (match) {
            bool isRoom = !excluded && hasRoomPath;
            if (!excluded && host == "meet.google.com" && path.size() == 13 && path[0] == '/' &&
                path[4] == '-' && path[9] == '-') {
                const auto isLetters = [](std::string_view s) {
                    return std::all_of(s.begin(), s.end(), [](unsigned char c) { return c >= 'a' && c <= 'z'; });
                };
                if (isLetters(path.substr(1, 3)) && isLetters(path.substr(5, 4)) && isLetters(path.substr(10, 3))) {
                    isRoom = true;
                }
            }
            if (!excluded && !isRoom && host == "meet.jit.si" && path.size() > 1 && path[0] == '/' &&
                path.find('/', 1) == std::string::npos &&
                !containsAny(path, {"/static", "/api", "/downloads", "/pricing", "/docs", "/blog", "/about"})) {
                isRoom = true;
            }
            return BrowserClassification{
                std::string(rule.targetKey), std::string(rule.family), std::string(rule.displayName),
                host, isRoom, excluded, false
            };
        }
    }
    if (!excluded && hasRoomPath) {
        std::string key = "web_" + host;
        std::replace(key.begin(), key.end(), '.', '_');
        if (key.size() > 64) key.resize(64);
        return BrowserClassification{key, "unknown_web", host, host, true, false, true};
    }
    return std::nullopt;
}

std::optional<BrowserClassification> WindowsWindowMetadataProvider::classifyWindowTitle(std::string_view rawTitle) {
    if (rawTitle.empty() || isNonTargetWindowTitle(rawTitle)) return std::nullopt;
    const auto lower = toLowerText(rawTitle);
    if (containsAny(lower, {"google meet", "meet - ", "meet — "})) {
        return BrowserClassification{"google_meet_web", "google_meet", "Google Meet", "", true, false, true};
    }
    if (containsAny(lower, {"yandex telemost", "яндекс телемост", " — телемост", " - телемост"})) {
        return BrowserClassification{"yandex_telemost_web", "yandex_telemost", "Yandex Telemost", "", true, false, true};
    }
    if (containsAny(lower, {"zoom meeting", "zoom workplace", " - zoom", " | zoom"})) {
        return BrowserClassification{"zoom_web", "zoom", "Zoom", "", true, false, true};
    }
    if (containsAny(lower, {"microsoft teams"})) {
        return BrowserClassification{"microsoft_teams_web", "microsoft_teams", "Microsoft Teams", "", true, false, true};
    }
    if (containsAny(lower, {"kontur.talk", "контур.толк"})) {
        return BrowserClassification{"kontur_talk_web", "kontur_talk", "Kontur Talk", "", true, false, true};
    }
    if (containsAny(lower, {"mts link", "мтс линк", "webinar.ru"})) {
        return BrowserClassification{"mts_link_web", "mts_link", "MTS Link", "", true, false, true};
    }
    if (containsAny(lower, {" — trueconf", " - trueconf", " | trueconf", "trueconf online"})) {
        return BrowserClassification{"trueconf_web", "trueconf", "TrueConf", "", true, false, true};
    }
    if (containsAny(lower, {"salutejazz", "салютджаз"})) {
        return BrowserClassification{"salutejazz_web", "salutejazz", "SaluteJazz", "", true, false, true};
    }
    if (containsAny(lower, {"vk calls", "vk звонки"})) {
        return BrowserClassification{"vk_calls_web", "vk_calls", "VK Calls", "", true, false, true};
    }
    if (containsAny(lower, {" — dion", " - dion", " | dion"})) {
        return BrowserClassification{"dion_web", "dion", "DION", "", true, false, true};
    }
    if (containsAny(lower, {"jitsi meet"})) {
        return BrowserClassification{"jitsi_web", "jitsi_meet", "Jitsi Meet", "", true, false, true};
    }
    if (containsAny(lower, {" — pruffme", " - pruffme", " | pruffme"})) {
        return BrowserClassification{"pruffme", "pruffme", "Pruffme", "", true, false, true};
    }
    return std::nullopt;
}

bool WindowsWindowMetadataProvider::isSafeTitle(std::string_view value) noexcept {
    const auto lower = toLowerText(value);
    for (unsigned char c : value) {
        if (c < 0x20 || c == 0x7F) return false;
    }
    if (value.find("\xE2\x80\xA8") != std::string_view::npos ||
        value.find("\xE2\x80\xA9") != std::string_view::npos) {
        return false;
    }
    if (containsAny(lower, {
            "http://", "https://", "file://", "ftp://", "mailto:", "ws://", "wss://",
            "www.", "token=", "api_key=", "x-amz-",
            "pwd=", "passcode", "password", "bearer ", "secret", "@", "/users/", "/home/"
        }) || hasDrivePath(value) || hasOpenAISecretToken(value) || hasDomainWithPath(value)) {
        return false;
    }
    return true;
}

bool WindowsWindowMetadataProvider::isGenericOrRoomCode(std::string_view value) noexcept {
    const auto lower = toLowerAscii(trim(value));
    if (lower.size() < 2) return true;
    const bool isPlaceholder = lower == "new tab" || lower == "zoom" || lower == "zoom meeting" ||
        lower == "google meet" || lower == "microsoft teams" || lower == "yandex telemost" ||
        lower == "connecting..." || lower == "waiting room" || lower == "in a meeting" ||
        lower == "current display/system audio";
    if (isPlaceholder) return true;
    // Google Meet room code abc-defg-hij.
    if (lower.size() == 12 && lower[3] == '-' && lower[8] == '-') {
        const auto isLetters = [](std::string_view s) {
            return std::all_of(s.begin(), s.end(), [](unsigned char c) { return c >= 'a' && c <= 'z'; });
        };
        if (isLetters(lower.substr(0, 3)) && isLetters(lower.substr(4, 4)) && isLetters(lower.substr(9, 3))) {
            return true;
        }
    }
    return false;
}

std::optional<CleanedMeetingTitle> WindowsWindowMetadataProvider::extractMeetingTitle(
    std::string_view rawTitle,
    bool isBrowser,
    std::string_view serviceFamily,
    std::string_view serviceName) {
    std::string cleaned = trim(rawTitle);
    if (cleaned.empty()) return std::nullopt;
    for (std::string_view suffix : {
             " - Google Chrome", " — Google Chrome", " - Microsoft Edge",
             " - Mozilla Firefox", " — Яндекс Браузер", " - Yandex Browser",
             " - Brave", " - Opera", " - Vivaldi", " - Arc", " - Zen Browser",
             " - Google Meet", " | Microsoft Teams", " - Microsoft Teams",
             " - Zoom", " | Zoom", " - Zoom Workplace", " - Webex",
             " — Яндекс Телемост", " - Kontur.Talk", " — Контур.Толк",
             " — МТС Линк", " - MTS Link", " - TrueConf", " - SaluteJazz",
             " | Jitsi Meet", " - Pruffme"
         }) {
        stripSuffix(cleaned, suffix);
    }
    for (std::string_view prefix : {"Meet - ", "Meet — ", "Google Meet - ", "Телемост — "}) {
        stripPrefix(cleaned, prefix);
    }
    if (isGenericOrRoomCode(cleaned) || !isSafeTitle(cleaned)) return std::nullopt;
    cleaned = truncateUtf8(cleaned, 200);
    return CleanedMeetingTitle{
        cleaned,
        isBrowser ? "browser_tab" : "window_title",
        std::string(serviceFamily),
        std::string(serviceName)
    };
}

std::vector<WindowMetadata> WindowsWindowMetadataProvider::collectWindows(
    const std::vector<std::uint32_t>& targetProcessIds) {
    std::vector<WindowMetadata> results;
#ifdef _WIN32
    struct Context {
        const std::vector<std::uint32_t>* filter;
        std::vector<WindowMetadata>* out;
        IUIAutomation* uia = nullptr;
    } ctx{&targetProcessIds, &results, nullptr};

    ComPtr<IUIAutomation> uia;
    if (SUCCEEDED(CoCreateInstance(CLSID_CUIAutomation, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&uia)))) {
        ctx.uia = uia.Get();
    }

    EnumWindows([](HWND hwnd, LPARAM lParam) -> BOOL {
        auto* c = reinterpret_cast<Context*>(lParam);
        if (!IsWindowVisible(hwnd)) return TRUE;
        DWORD pid = 0;
        GetWindowThreadProcessId(hwnd, &pid);
        if (pid == 0) return TRUE;
        if (!c->filter->empty() &&
            std::find(c->filter->begin(), c->filter->end(), static_cast<std::uint32_t>(pid)) == c->filter->end()) {
            return TRUE;
        }
        wchar_t titleBuf[512]{};
        if (GetWindowTextW(hwnd, titleBuf, 512) <= 0) return TRUE;
        std::string title = utf8FromWide(titleBuf);
        if (title.empty()) return TRUE;

        std::string exeName;
        if (HANDLE proc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid)) {
            std::array<wchar_t, 1024> path{};
            DWORD len = static_cast<DWORD>(path.size());
            if (QueryFullProcessImageNameW(proc, 0, path.data(), &len) && len > 0) {
                std::string full = utf8FromWide(path.data(), static_cast<int>(len));
                if (const auto pos = full.find_last_of("\\/"); pos != std::string::npos) exeName = full.substr(pos + 1);
                else exeName = std::move(full);
            }
            CloseHandle(proc);
        }
        std::string url;
        if (c->uia && WindowsWindowMetadataProvider::isBrowserExecutable(exeName)) {
            url = readAddressBarUrl(c->uia, hwnd);
        }
        c->out->push_back({static_cast<std::uint32_t>(pid), std::move(exeName), std::move(title), std::move(url)});
        return c->out->size() < 64 ? TRUE : FALSE;
    }, reinterpret_cast<LPARAM>(&ctx));
#else
    (void)targetProcessIds;
#endif
    return results;
}

} // namespace graf::windows
