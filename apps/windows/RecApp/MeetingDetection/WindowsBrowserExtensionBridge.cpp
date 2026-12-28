#include "WindowsBrowserExtensionBridge.h"

#include "../Support/AppStrings.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <sstream>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <sddl.h>
#endif

namespace graf::windows {
namespace {

constexpr size_t kMaxActiveTabs = 64;
constexpr size_t kMaxFrameBytes = 16U * 1024U;
constexpr size_t kMaxTitleCodepoints = 160;

std::string jsonEscape(const std::string& input) {
    std::string out;
    out.reserve(input.size() + 8);
    for (unsigned char ch : input) {
        switch (ch) {
            case '\\': out += "\\\\"; break;
            case '"': out += "\\\""; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (ch < 0x20) {
                    char buf[7]{};
                    std::snprintf(buf, sizeof(buf), "\\u%04x", ch);
                    out += buf;
                } else {
                    out.push_back(static_cast<char>(ch));
                }
        }
    }
    return out;
}

std::string toLowerAscii(std::string s) {
    std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) {
        return static_cast<char>(std::tolower(c));
    });
    return s;
}

void appendUtf8Codepoint(std::string& out, uint32_t cp) {
    if (cp <= 0x7FU) {
        out.push_back(static_cast<char>(cp));
    } else if (cp <= 0x7FFU) {
        out.push_back(static_cast<char>(0xC0U | (cp >> 6)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else if (cp <= 0xFFFFU) {
        out.push_back(static_cast<char>(0xE0U | (cp >> 12)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else if (cp <= 0x10FFFFU) {
        out.push_back(static_cast<char>(0xF0U | (cp >> 18)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 12) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    }
}

std::string truncateUtf8Codepoints(const std::string& input, size_t maxCodepoints) {
    size_t count = 0;
    size_t i = 0;
    while (i < input.size() && count < maxCodepoints) {
        unsigned char b = static_cast<unsigned char>(input[i]);
        size_t step = 1;
        if ((b & 0x80U) == 0) step = 1;
        else if ((b & 0xE0U) == 0xC0U) step = 2;
        else if ((b & 0xF0U) == 0xE0U) step = 3;
        else if ((b & 0xF8U) == 0xF0U) step = 4;
        if (i + step > input.size()) break;
        i += step;
        ++count;
    }
    return input.substr(0, i);
}

// Минимальный безопасный парсер верхнеуровневого JSON-объекта (ключи только на глубине 1).
struct TopLevelJsonValue {
    enum class Kind { String, Bool, Number, Null, Other };
    Kind kind = Kind::Other;
    std::string stringValue;
    bool boolValue = false;
};

bool parseJsonString(const std::string& s, size_t& pos, std::string& out) {
    if (pos >= s.size() || s[pos] != '"') return false;
    ++pos;
    out.clear();
    auto parseHex4 = [&](uint32_t& cp) -> bool {
        if (pos + 4 > s.size()) return false;
        cp = 0;
        for (int k = 0; k < 4; ++k) {
            char c = s[pos++];
            cp <<= 4;
            if (c >= '0' && c <= '9') cp |= static_cast<uint32_t>(c - '0');
            else if (c >= 'a' && c <= 'f') cp |= static_cast<uint32_t>(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') cp |= static_cast<uint32_t>(c - 'A' + 10);
            else return false;
        }
        return true;
    };
    while (pos < s.size()) {
        char ch = s[pos++];
        if (ch == '"') return true;
        if (static_cast<unsigned char>(ch) < 0x20U) return false;
        if (ch == '\\') {
            if (pos >= s.size()) return false;
            char esc = s[pos++];
            switch (esc) {
                case '"': out.push_back('"'); break;
                case '\\': out.push_back('\\'); break;
                case '/': out.push_back('/'); break;
                case 'b': out.push_back('\b'); break;
                case 'f': out.push_back('\f'); break;
                case 'n': out.push_back('\n'); break;
                case 'r': out.push_back('\r'); break;
                case 't': out.push_back('\t'); break;
                case 'u': {
                    uint32_t cp = 0;
                    if (!parseHex4(cp)) return false;
                    if (cp >= 0xD800U && cp <= 0xDBFFU) {
                        if (pos + 2 <= s.size() && s[pos] == '\\' && s[pos + 1] == 'u') {
                            pos += 2;
                            uint32_t low = 0;
                            if (!parseHex4(low) || low < 0xDC00U || low > 0xDFFFU) return false;
                            cp = 0x10000U + (((cp - 0xD800U) << 10) | (low - 0xDC00U));
                        } else {
                            return false;
                        }
                    } else if (cp >= 0xDC00U && cp <= 0xDFFFU) {
                        return false;
                    }
                    appendUtf8Codepoint(out, cp);
                    break;
                }
                default: return false;
            }
        } else {
            out.push_back(ch);
        }
    }
    return false;
}

void skipWs(const std::string& s, size_t& pos) {
    while (pos < s.size() && std::isspace(static_cast<unsigned char>(s[pos]))) ++pos;
}

bool skipNested(const std::string& s, size_t& pos) {
    if (pos >= s.size()) return false;
    char open = s[pos++];
    char close = (open == '{') ? '}' : ']';
    int depth = 1;
    std::string dummy;
    while (pos < s.size() && depth > 0) {
        char c = s[pos];
        if (c == '"') {
            if (!parseJsonString(s, pos, dummy)) return false;
            continue;
        }
        if (c == open) ++depth;
        else if (c == close) --depth;
        ++pos;
    }
    return depth == 0;
}

std::optional<std::map<std::string, TopLevelJsonValue>> parseTopLevelJsonObject(const std::string& s) {
    size_t pos = 0;
    skipWs(s, pos);
    if (pos >= s.size() || s[pos] != '{') return std::nullopt;
    ++pos;
    std::map<std::string, TopLevelJsonValue> fields;
    skipWs(s, pos);
    if (pos < s.size() && s[pos] == '}') return fields;
    while (pos < s.size()) {
        skipWs(s, pos);
        std::string key;
        if (!parseJsonString(s, pos, key)) return std::nullopt;
        skipWs(s, pos);
        if (pos >= s.size() || s[pos] != ':') return std::nullopt;
        ++pos;
        skipWs(s, pos);
        if (pos >= s.size()) return std::nullopt;

        TopLevelJsonValue val;
        if (s[pos] == '"') {
            val.kind = TopLevelJsonValue::Kind::String;
            if (!parseJsonString(s, pos, val.stringValue)) return std::nullopt;
        } else if (s.compare(pos, 4, "true") == 0) {
            val.kind = TopLevelJsonValue::Kind::Bool;
            val.boolValue = true;
            pos += 4;
        } else if (s.compare(pos, 5, "false") == 0) {
            val.kind = TopLevelJsonValue::Kind::Bool;
            val.boolValue = false;
            pos += 5;
        } else if (s.compare(pos, 4, "null") == 0) {
            val.kind = TopLevelJsonValue::Kind::Null;
            pos += 4;
        } else if (s[pos] == '{' || s[pos] == '[') {
            if (!skipNested(s, pos)) return std::nullopt;
        } else {
            val.kind = TopLevelJsonValue::Kind::Number;
            while (pos < s.size() && s[pos] != ',' && s[pos] != '}' && !std::isspace(static_cast<unsigned char>(s[pos]))) ++pos;
        }
        fields[key] = std::move(val);
        skipWs(s, pos);
        if (pos >= s.size()) return std::nullopt;
        if (s[pos] == '}') {
            ++pos;
            skipWs(s, pos);
            return (pos == s.size()) ? std::optional(std::move(fields)) : std::nullopt;
        }
        if (s[pos] != ',') return std::nullopt;
        ++pos;
    }
    return std::nullopt;
}

bool isValidIdentifier(const std::string& s, size_t maxLen, bool allowColon) {
    if (s.empty() || s.size() > maxLen) return false;
    return std::all_of(s.begin(), s.end(), [allowColon](unsigned char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
               c == '_' || c == '-' || c == '.' || (allowColon && c == ':');
    });
}

bool isAllowedPathClass(const std::string& s) {
    return s == "meeting_room" || s == "landing" || s == "settings" || s == "page" || s == "join_intent";
}

bool isAllowedPageState(const std::string& s) {
    return s == "joined_meeting" || s == "waiting_room" || s == "join_page" || s == "landing_page" || s == "unknown";
}

bool isAllowedMicMuteState(const std::string& s) {
    return s == "muted" || s == "unmuted" || s == "unknown";
}

bool hasControlChars(const std::string& s) {
    return std::any_of(s.begin(), s.end(), [](unsigned char c) { return c < 0x20U || c == 0x7FU; });
}

bool isSafeOrigin(const std::string& origin) {
    if (origin.size() > 256 || origin.rfind("https://", 0) != 0) return false;
    const std::string rest = origin.substr(8);
    if (rest.empty()) return false;
    for (unsigned char c : rest) {
        if (c <= 0x20U || c == 0x7FU || c == '/' || c == '?' || c == '#' || c == '@' || c == '\\') {
            return false;
        }
    }
    return rest.find('.') != std::string::npos || rest == "localhost" || rest.rfind("localhost:", 0) == 0;
}

bool readFileBytes(const std::string& path, std::string& out) {
    std::ifstream in(std::filesystem::u8path(path), std::ios::binary);
    if (!in) return false;
    std::ostringstream ss;
    ss << in.rdbuf();
    out = ss.str();
    return true;
}

bool writeFileAtomicIfChanged(const std::filesystem::path& target, const std::string& contents) {
    std::string existing;
    if (readFileBytes(target.u8string(), existing) && existing == contents) {
        return true;
    }
    std::error_code ec;
    std::filesystem::create_directories(target.parent_path(), ec);
    if (ec) return false;
    const auto tmp = target.parent_path() / (target.filename().u8string() + ".tmp");
    {
        std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
        if (!out) return false;
        out.write(contents.data(), static_cast<std::streamsize>(contents.size()));
        out.flush();
        if (!out) return false;
    }
    std::filesystem::rename(tmp, target, ec);
    if (ec) {
        // На Windows работающий exe нельзя удалить, но можно переименовать в сторону.
        const auto stale = target.parent_path() / (target.filename().u8string() + ".old");
        std::error_code staleEc;
        std::filesystem::remove(stale, staleEc);
        staleEc.clear();
        std::filesystem::rename(target, stale, staleEc);
        ec.clear();
        std::filesystem::rename(tmp, target, ec);
        if (ec) {
            if (!staleEc) std::filesystem::rename(stale, target, staleEc);
            std::filesystem::remove(tmp, staleEc);
            return false;
        }
        std::filesystem::remove(stale, staleEc);
    }
    return true;
}

bool copyFileIfChanged(const std::filesystem::path& src, const std::filesystem::path& dst) {
    std::string srcBytes;
    if (!readFileBytes(src.u8string(), srcBytes)) return false;
    return writeFileAtomicIfChanged(dst, srcBytes);
}

#ifdef _WIN32
std::wstring utf8ToWide(const std::string& s) {
    if (s.empty()) return {};
    int needed = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    if (needed <= 0) return {};
    std::wstring out(needed, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), needed);
    return out;
}

std::string wideToUtf8(const std::wstring& s) {
    if (s.empty()) return {};
    int utf8Len = WideCharToMultiByte(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0, nullptr, nullptr);
    if (utf8Len <= 0) return {};
    std::string out(utf8Len, '\0');
    WideCharToMultiByte(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), utf8Len, nullptr, nullptr);
    return out;
}

std::string getEnvUtf8(const wchar_t* name) {
    DWORD needed = GetEnvironmentVariableW(name, nullptr, 0);
    if (needed == 0) return {};
    std::wstring buf(needed, L'\0');
    DWORD written = GetEnvironmentVariableW(name, buf.data(), needed);
    if (written == 0) return {};
    buf.resize(written);
    return wideToUtf8(buf);
}

bool readHkcuString(const std::string& subKey, const std::string& valueName, std::string& out) {
    HKEY key = nullptr;
    const auto wideSub = utf8ToWide(subKey);
    if (RegOpenKeyExW(HKEY_CURRENT_USER, wideSub.c_str(), 0, KEY_READ, &key) != ERROR_SUCCESS) {
        return false;
    }
    const auto wideName = utf8ToWide(valueName);
    DWORD type = 0;
    DWORD bytes = 0;
    LSTATUS st = RegQueryValueExW(key, valueName.empty() ? nullptr : wideName.c_str(), nullptr, &type, nullptr, &bytes);
    if (st != ERROR_SUCCESS || type != REG_SZ || bytes == 0) {
        RegCloseKey(key);
        return false;
    }
    std::wstring buf(bytes / sizeof(wchar_t), L'\0');
    st = RegQueryValueExW(key, valueName.empty() ? nullptr : wideName.c_str(), nullptr, &type, reinterpret_cast<BYTE*>(buf.data()), &bytes);
    RegCloseKey(key);
    if (st != ERROR_SUCCESS) return false;
    while (!buf.empty() && buf.back() == L'\0') buf.pop_back();
    out = wideToUtf8(buf);
    return true;
}

bool writeHkcuString(const std::string& subKey, const std::string& valueName, const std::string& value) {
    HKEY key = nullptr;
    const auto wideSub = utf8ToWide(subKey);
    if (RegCreateKeyExW(HKEY_CURRENT_USER, wideSub.c_str(), 0, nullptr, 0, KEY_SET_VALUE, nullptr, &key, nullptr) != ERROR_SUCCESS) {
        return false;
    }
    const auto wideName = utf8ToWide(valueName);
    const auto wideVal = utf8ToWide(value);
    const DWORD byteLen = static_cast<DWORD>((wideVal.size() + 1) * sizeof(wchar_t));
    const LSTATUS st = RegSetValueExW(
        key,
        valueName.empty() ? nullptr : wideName.c_str(),
        0,
        REG_SZ,
        reinterpret_cast<const BYTE*>(wideVal.c_str()),
        byteLen
    );
    RegCloseKey(key);
    return st == ERROR_SUCCESS;
}

bool deleteHkcuKey(const std::string& subKey) {
    const auto wideSub = utf8ToWide(subKey);
    const LSTATUS st = RegDeleteTreeW(HKEY_CURRENT_USER, wideSub.c_str());
    return st == ERROR_SUCCESS || st == ERROR_FILE_NOT_FOUND;
}

bool registryKeyExists(HKEY root, const std::string& subKey) {
    HKEY key = nullptr;
    const auto wideSub = utf8ToWide(subKey);
    if (RegOpenKeyExW(root, wideSub.c_str(), 0, KEY_READ, &key) == ERROR_SUCCESS) {
        RegCloseKey(key);
        return true;
    }
    return false;
}

std::string currentUserSidString() {
    HANDLE token = nullptr;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token)) return {};
    DWORD needed = 0;
    GetTokenInformation(token, TokenUser, nullptr, 0, &needed);
    std::vector<uint8_t> buf(needed);
    std::string sidStr;
    if (needed > 0 && GetTokenInformation(token, TokenUser, buf.data(), needed, &needed)) {
        auto* user = reinterpret_cast<TOKEN_USER*>(buf.data());
        LPSTR raw = nullptr;
        if (ConvertSidToStringSidA(user->User.Sid, &raw) && raw != nullptr) {
            sidStr = raw;
            LocalFree(raw);
        }
    }
    CloseHandle(token);
    return sidStr;
}
#endif

}  // namespace

bool BrowserExtensionDistributionConfig::isValidChromiumExtensionId(const std::string& id) {
    if (id.size() != 32) return false;
    return std::all_of(id.begin(), id.end(), [](unsigned char c) { return c >= 'a' && c <= 'z'; });
}

bool BrowserExtensionDistributionConfig::isValidFirefoxExtensionId(const std::string& id) {
    return !id.empty() && id.size() <= 128 && id.find('@') != std::string::npos && id.find(' ') == std::string::npos;
}

std::vector<std::string> BrowserExtensionDistributionConfig::validChromiumExtensionIds() const {
    std::vector<std::string> out;
    for (const auto& raw : {chromeWebStoreExtensionId, edgeAddonsExtensionId}) {
        const auto lowered = toLowerAscii(raw);
        if (isValidChromiumExtensionId(lowered) && std::find(out.begin(), out.end(), lowered) == out.end()) {
            out.push_back(lowered);
        }
    }
    return out;
}

std::string windowsBrowserDisplayName(WindowsBrowserKind kind) {
    switch (kind) {
        case WindowsBrowserKind::Chrome: return "Google Chrome";
        case WindowsBrowserKind::Edge: return "Microsoft Edge";
        case WindowsBrowserKind::Yandex: return "Яндекс Браузер";
        case WindowsBrowserKind::Brave: return "Brave";
        case WindowsBrowserKind::Vivaldi: return "Vivaldi";
        case WindowsBrowserKind::Opera: return "Opera";
        case WindowsBrowserKind::Firefox: return "Firefox";
    }
    return "Browser";
}

std::string windowsBrowserKey(WindowsBrowserKind kind) {
    switch (kind) {
        case WindowsBrowserKind::Chrome: return "chrome";
        case WindowsBrowserKind::Edge: return "edge";
        case WindowsBrowserKind::Yandex: return "yandex";
        case WindowsBrowserKind::Brave: return "brave";
        case WindowsBrowserKind::Vivaldi: return "vivaldi";
        case WindowsBrowserKind::Opera: return "opera";
        case WindowsBrowserKind::Firefox: return "firefox";
    }
    return "browser";
}

bool windowsBrowserIsFirefox(WindowsBrowserKind kind) {
    return kind == WindowsBrowserKind::Firefox;
}

const std::vector<WindowsBrowserDescriptor>& WindowsBrowserDescriptor::defaultBrowsers() {
    static const std::vector<WindowsBrowserDescriptor> kBrowsers = {
        {
            WindowsBrowserKind::Chrome,
            "Software\\Google\\Chrome\\NativeMessagingHosts",
            "Software\\Google\\Chrome\\Extensions",
            false,
            {"Google\\Chrome\\User Data"},
            {},
            {"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe", "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe"}
        },
        {
            WindowsBrowserKind::Edge,
            "Software\\Microsoft\\Edge\\NativeMessagingHosts",
            "Software\\Microsoft\\Edge\\Extensions",
            true,
            {"Microsoft\\Edge\\User Data"},
            {},
            {"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe", "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe"}
        },
        {
            WindowsBrowserKind::Yandex,
            "Software\\Yandex\\YandexBrowser\\NativeMessagingHosts",
            "Software\\Yandex\\YandexBrowser\\Extensions",
            false,
            {"Yandex\\YandexBrowser\\User Data"},
            {},
            {}
        },
        {
            WindowsBrowserKind::Brave,
            "Software\\BraveSoftware\\Brave-Browser\\NativeMessagingHosts",
            "Software\\BraveSoftware\\Brave-Browser\\Extensions",
            false,
            {"BraveSoftware\\Brave-Browser\\User Data"},
            {},
            {"C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe"}
        },
        {
            WindowsBrowserKind::Vivaldi,
            "Software\\Vivaldi\\NativeMessagingHosts",
            "Software\\Vivaldi\\Extensions",
            false,
            {"Vivaldi\\User Data"},
            {},
            {}
        },
        {
            WindowsBrowserKind::Opera,
            "Software\\Opera Software\\Opera Stable\\NativeMessagingHosts",
            "",
            false,
            {},
            {"Opera Software\\Opera Stable"},
            {}
        },
        {
            WindowsBrowserKind::Firefox,
            "Software\\Mozilla\\NativeMessagingHosts",
            "",
            false,
            {},
            {"Mozilla\\Firefox"},
            {"C:\\Program Files\\Mozilla Firefox\\firefox.exe", "C:\\Program Files (x86)\\Mozilla Firefox\\firefox.exe"}
        }
    };
    return kBrowsers;
}

std::string WindowsBrowserBridgeStatus::summaryUtf8() const {
    if (!error.empty()) return error;
    if (detectedBrowsers.empty()) return std::string(AppStrings::TextUtf8(StringId::BrowserBridgeNoBrowsers));
    if (registeredBrowsers.empty() && waitingForStoreIds) {
        const auto count = std::to_string(detectedBrowsers.size());
        return AppStrings::FormatUtf8(StringId::BrowserBridgeWaitingStoreIds, {count});
    }
    const auto registered = std::to_string(registeredBrowsers.size());
    const auto detected = std::to_string(detectedBrowsers.size());
    return AppStrings::FormatUtf8(StringId::BrowserBridgeConfiguredCount, {registered, detected});
}

std::string buildChromiumNativeHostManifestJson(
    const std::string& hostName,
    const std::string& executablePath,
    const std::vector<std::string>& chromiumExtensionIds
) {
    std::ostringstream ss;
    ss << "{\n"
       << "  \"name\": \"" << jsonEscape(hostName) << "\",\n"
       << "  \"description\": \"" << WindowsBrowserExtensionBridgeInstaller::kOwnershipMarker << "\",\n"
       << "  \"path\": \"" << jsonEscape(executablePath) << "\",\n"
       << "  \"type\": \"stdio\",\n"
       << "  \"allowed_origins\": [";
    for (size_t i = 0; i < chromiumExtensionIds.size(); ++i) {
        if (i > 0) ss << ", ";
        ss << "\"chrome-extension://" << jsonEscape(toLowerAscii(chromiumExtensionIds[i])) << "/\"";
    }
    ss << "]\n}\n";
    return ss.str();
}

std::string buildFirefoxNativeHostManifestJson(
    const std::string& hostName,
    const std::string& executablePath,
    const std::string& firefoxExtensionId
) {
    std::ostringstream ss;
    ss << "{\n"
       << "  \"name\": \"" << jsonEscape(hostName) << "\",\n"
       << "  \"description\": \"" << WindowsBrowserExtensionBridgeInstaller::kOwnershipMarker << "\",\n"
       << "  \"path\": \"" << jsonEscape(executablePath) << "\",\n"
       << "  \"type\": \"stdio\",\n"
       << "  \"allowed_extensions\": [\"" << jsonEscape(firefoxExtensionId) << "\"]\n"
       << "}\n";
    return ss.str();
}

bool isOwnedBrowserBridgeManifestJson(const std::string& json, const std::string& hostName) {
    const auto fields = parseTopLevelJsonObject(json);
    if (!fields) return false;
    const auto nameIt = fields->find("name");
    const auto descIt = fields->find("description");
    return nameIt != fields->end() && nameIt->second.kind == TopLevelJsonValue::Kind::String &&
           nameIt->second.stringValue == hostName &&
           descIt != fields->end() && descIt->second.kind == TopLevelJsonValue::Kind::String &&
           descIt->second.stringValue == WindowsBrowserExtensionBridgeInstaller::kOwnershipMarker;
}

std::optional<SanitizedBrowserBridgeEvent> parseBrowserBridgeEventJson(
    const std::string& json,
    std::chrono::system_clock::time_point now
) {
    if (json.empty() || json.size() > kMaxFrameBytes) return std::nullopt;
    const auto fields = parseTopLevelJsonObject(json);
    if (!fields) return std::nullopt;

    auto getStr = [&](const std::string& k) -> std::optional<std::string> {
        auto it = fields->find(k);
        if (it == fields->end() || it->second.kind != TopLevelJsonValue::Kind::String) return std::nullopt;
        return it->second.stringValue;
    };
    auto getBool = [&](const std::string& k) -> std::optional<bool> {
        auto it = fields->find(k);
        if (it == fields->end() || it->second.kind != TopLevelJsonValue::Kind::Bool) return std::nullopt;
        return it->second.boolValue;
    };

    const auto browser = getStr("browser");
    const auto tabId = getStr("tabId");
    const auto origin = getStr("origin");
    if (!browser || !tabId || !origin) return std::nullopt;
    if (!isValidIdentifier(*browser, 64, false) || !isValidIdentifier(*tabId, 80, true)) return std::nullopt;

    const std::string lowerOrigin = toLowerAscii(*origin);
    if (!isSafeOrigin(lowerOrigin)) return std::nullopt;

    const std::string pathClass = getStr("pathClass").value_or("page");
    const std::string pageState = getStr("pageState").value_or("unknown");
    const std::string micMuteState = getStr("micMuteState").value_or("unknown");
    if (!isAllowedPathClass(pathClass) || !isAllowedPageState(pageState) || !isAllowedMicMuteState(micMuteState)) {
        return std::nullopt;
    }

    std::string title = getStr("sanitizedTitle").value_or("");
    if (hasControlChars(title)) return std::nullopt;
    title = truncateUtf8Codepoints(title, kMaxTitleCodepoints);

    SanitizedBrowserBridgeEvent evt;
    evt.browser = toLowerAscii(*browser);
    evt.tabId = *tabId;
    evt.origin = lowerOrigin;
    evt.pathClass = pathClass;
    evt.pageState = pageState;
    evt.sanitizedTitle = std::move(title);
    evt.micActive = getBool("micActive").value_or(false);
    evt.micMuteState = micMuteState;
    evt.audible = getBool("audible").value_or(false);
    evt.observedAt = now;
    return evt;
}

WindowsBrowserExtensionBridgeInstaller::WindowsBrowserExtensionBridgeInstaller(
    BrowserExtensionDistributionConfig config,
    std::string channelFolderName
) : config_(std::move(config)), channelFolderName_(std::move(channelFolderName)) {
#ifdef _WIN32
    registryReader_ = readHkcuString;
    registryWriter_ = writeHkcuString;
    registryDeleter_ = deleteHkcuKey;
#endif
}

std::string WindowsBrowserExtensionBridgeInstaller::defaultPipeName(const std::string& channelFolderName) {
    if (channelFolderName == "GRAF Dev") return R"(\\.\pipe\GRAF.Dev.MeetingDetection.Bridge)";
    return R"(\\.\pipe\GRAF.MeetingDetection.Bridge)";
}

std::string WindowsBrowserExtensionBridgeInstaller::defaultInstallDirectory(const std::string& channelFolderName) {
#ifdef _WIN32
    const auto localAppData = getEnvUtf8(L"LOCALAPPDATA");
    if (!localAppData.empty()) {
        return (std::filesystem::u8path(localAppData) / channelFolderName / "BrowserBridge").u8string();
    }
#endif
    return (std::filesystem::temp_directory_path() / channelFolderName / "BrowserBridge").u8string();
}

std::vector<std::string> WindowsBrowserExtensionBridgeInstaller::extraChromiumIdsFromEnvironment() {
    std::vector<std::string> out;
#ifdef _WIN32
    const auto raw = getEnvUtf8(L"GRAF_BROWSER_EXTENSION_IDS");
#else
    const char* rawPtr = std::getenv("GRAF_BROWSER_EXTENSION_IDS");
    const std::string raw = rawPtr ? rawPtr : "";
#endif
    std::stringstream ss(raw);
    std::string item;
    while (std::getline(ss, item, ',')) {
        item.erase(std::remove_if(item.begin(), item.end(), [](unsigned char c) { return std::isspace(c); }), item.end());
        item = toLowerAscii(item);
        if (BrowserExtensionDistributionConfig::isValidChromiumExtensionId(item) &&
            std::find(out.begin(), out.end(), item) == out.end()) {
            out.push_back(item);
        }
    }
    return out;
}

void WindowsBrowserExtensionBridgeInstaller::setDetectedBrowsersOverride(std::vector<WindowsBrowserKind> overrideBrowsers) {
    detectedOverride_ = std::move(overrideBrowsers);
}

void WindowsBrowserExtensionBridgeInstaller::setInstallDirectoryOverride(std::string dir) {
    installDirOverride_ = std::move(dir);
}

void WindowsBrowserExtensionBridgeInstaller::setRegistryHooks(
    RegistryWriterFn writer,
    RegistryDeleterFn deleter,
    RegistryReaderFn reader
) {
    registryWriter_ = std::move(writer);
    registryDeleter_ = std::move(deleter);
    registryReader_ = std::move(reader);
}

std::optional<std::string> WindowsBrowserExtensionBridgeInstaller::storeUrlForFirstBrowser(
    const std::vector<WindowsBrowserKind>& detected
) const {
    for (auto kind : detected) {
        std::string url;
        if (kind == WindowsBrowserKind::Firefox) url = config_.firefoxAmoUrl;
        else if (kind == WindowsBrowserKind::Edge) url = config_.edgeAddonsUrl.empty() ? config_.chromeWebStoreUrl : config_.edgeAddonsUrl;
        else url = config_.chromeWebStoreUrl;
        if (url.rfind("https://", 0) == 0) return url;
    }
    return std::nullopt;
}

WindowsBrowserBridgeStatus WindowsBrowserExtensionBridgeInstaller::provisionIfNeeded(
    const std::string& bundledHelperPath,
    const std::string& appVersion,
    bool force,
    const std::vector<std::string>& extraChromiumIds
) {
    WindowsBrowserBridgeStatus status;
    status.appVersion = appVersion;

    std::vector<std::string> chromiumIds = config_.validChromiumExtensionIds();
    for (const auto& extra : extraChromiumIds) {
        const auto lowered = toLowerAscii(extra);
        if (BrowserExtensionDistributionConfig::isValidChromiumExtensionId(lowered) &&
            std::find(chromiumIds.begin(), chromiumIds.end(), lowered) == chromiumIds.end()) {
            chromiumIds.push_back(lowered);
        }
    }
    status.waitingForStoreIds = chromiumIds.empty();

    std::vector<WindowsBrowserDescriptor> detected;
    if (detectedOverride_) {
        for (const auto& desc : WindowsBrowserDescriptor::defaultBrowsers()) {
            if (std::find(detectedOverride_->begin(), detectedOverride_->end(), desc.kind) != detectedOverride_->end()) {
                detected.push_back(desc);
            }
        }
    } else {
#ifdef _WIN32
        const auto localAppData = getEnvUtf8(L"LOCALAPPDATA");
        const auto roamingAppData = getEnvUtf8(L"APPDATA");
        for (const auto& desc : WindowsBrowserDescriptor::defaultBrowsers()) {
            bool found = false;
            for (const auto& exe : desc.executableCandidates) {
                if (std::filesystem::exists(std::filesystem::u8path(exe))) { found = true; break; }
            }
            if (!found && !localAppData.empty()) {
                for (const auto& rel : desc.localAppDataProfiles) {
                    if (std::filesystem::exists(std::filesystem::u8path(localAppData) / rel)) { found = true; break; }
                }
            }
            if (!found && !roamingAppData.empty()) {
                for (const auto& rel : desc.roamingAppDataProfiles) {
                    if (std::filesystem::exists(std::filesystem::u8path(roamingAppData) / rel)) { found = true; break; }
                }
            }
            if (!found && registryKeyExists(HKEY_CURRENT_USER, desc.hkcuNativeMessagingPath)) {
                found = true;
            }
            if (found) detected.push_back(desc);
        }
#endif
    }
    for (const auto& d : detected) status.detectedBrowsers.push_back(d.kind);

    const std::filesystem::path installDir = std::filesystem::u8path(
        installDirOverride_.value_or(defaultInstallDirectory(channelFolderName_))
    );
    const auto stableHelper = installDir / "graf-browser-bridge-host.exe";
    const auto chromiumManifest = installDir / (config_.nativeHostName + ".chromium.json");
    const auto firefoxManifest = installDir / (config_.nativeHostName + ".firefox.json");
    const auto stateFile = installDir / "browser-bridge-install-state.txt";

    if (bundledHelperPath.empty() || !std::filesystem::exists(std::filesystem::u8path(bundledHelperPath))) {
        status.error = std::string(AppStrings::TextUtf8(StringId::BrowserBridgeHelperMissing));
        std::lock_guard<std::mutex> lock(mutex_);
        lastStatus_ = status;
        return status;
    }

    std::ostringstream fp;
    fp << appVersion << "|" << bundledHelperPath << "|" << config_.firefoxExtensionId << "|";
    for (const auto& id : chromiumIds) fp << id << ",";
    fp << "|";
    for (const auto& d : detected) fp << windowsBrowserKey(d.kind) << ",";
    const std::string desiredFp = fp.str();
    std::string existingFp;
    const bool filesPresent = std::filesystem::exists(stableHelper) &&
        (chromiumIds.empty() || std::filesystem::exists(chromiumManifest)) &&
        (!BrowserExtensionDistributionConfig::isValidFirefoxExtensionId(config_.firefoxExtensionId) || std::filesystem::exists(firefoxManifest));
    if (!force && filesPresent && readFileBytes(stateFile.u8string(), existingFp) && existingFp == desiredFp) {
        status.helperPath = stableHelper.u8string();
        for (const auto& desc : detected) {
            if (windowsBrowserIsFirefox(desc.kind)) {
                if (BrowserExtensionDistributionConfig::isValidFirefoxExtensionId(config_.firefoxExtensionId)) {
                    status.registeredBrowsers.push_back(desc.kind);
                }
            } else if (!chromiumIds.empty()) {
                status.registeredBrowsers.push_back(desc.kind);
            }
        }
        std::lock_guard<std::mutex> lock(mutex_);
        lastStatus_ = status;
        return status;
    }

    if (!copyFileIfChanged(std::filesystem::u8path(bundledHelperPath), stableHelper)) {
        status.error = std::string(AppStrings::TextUtf8(StringId::BrowserBridgeHelperCopyFailed));
        std::lock_guard<std::mutex> lock(mutex_);
        lastStatus_ = status;
        return status;
    }
    status.helperPath = stableHelper.u8string();

    if (!chromiumIds.empty()) {
        const auto json = buildChromiumNativeHostManifestJson(config_.nativeHostName, stableHelper.u8string(), chromiumIds);
        if (!writeFileAtomicIfChanged(chromiumManifest, json)) {
            status.error = std::string(AppStrings::TextUtf8(StringId::BrowserBridgeChromiumManifestFailed));
        }
    }
    if (BrowserExtensionDistributionConfig::isValidFirefoxExtensionId(config_.firefoxExtensionId)) {
        const auto json = buildFirefoxNativeHostManifestJson(config_.nativeHostName, stableHelper.u8string(), config_.firefoxExtensionId);
        if (!writeFileAtomicIfChanged(firefoxManifest, json)) {
            status.error = std::string(AppStrings::TextUtf8(StringId::BrowserBridgeFirefoxManifestFailed));
        }
    }

    if (status.error.empty() && registryWriter_) {
        for (const auto& desc : detected) {
            const std::string regKey = desc.hkcuNativeMessagingPath + "\\" + config_.nativeHostName;
            if (windowsBrowserIsFirefox(desc.kind)) {
                if (BrowserExtensionDistributionConfig::isValidFirefoxExtensionId(config_.firefoxExtensionId)) {
                    if (registryWriter_(regKey, "", firefoxManifest.u8string())) {
                        status.registeredBrowsers.push_back(desc.kind);
                    }
                }
            } else if (!chromiumIds.empty()) {
                if (registryWriter_(regKey, "", chromiumManifest.u8string())) {
                    status.registeredBrowsers.push_back(desc.kind);
                }
            }

            if (!desc.hkcuExternalExtensionsPath.empty()) {
                std::string extId;
                std::string updateUrl;
                const auto edgeId = toLowerAscii(config_.edgeAddonsExtensionId);
                const auto chromeId = toLowerAscii(config_.chromeWebStoreExtensionId);
                if (desc.prefersEdgeUpdateUrl && BrowserExtensionDistributionConfig::isValidChromiumExtensionId(edgeId)) {
                    extId = edgeId;
                    updateUrl = kEdgeUpdateUrl;
                } else if (BrowserExtensionDistributionConfig::isValidChromiumExtensionId(chromeId)) {
                    extId = chromeId;
                    updateUrl = kChromeUpdateUrl;
                }
                if (!extId.empty()) {
                    if (registryWriter_(desc.hkcuExternalExtensionsPath + "\\" + extId, "update_url", updateUrl)) {
                        status.externalPromptBrowsers.push_back(desc.kind);
                    }
                }
            }
        }
    }

    if (status.error.empty()) {
        (void)writeFileAtomicIfChanged(stateFile, desiredFp);
    }

    std::lock_guard<std::mutex> lock(mutex_);
    lastStatus_ = status;
    return status;
}

void WindowsBrowserExtensionBridgeInstaller::uninstall() {
    const std::filesystem::path installDir = std::filesystem::u8path(
        installDirOverride_.value_or(defaultInstallDirectory(channelFolderName_))
    );
    const auto chromiumManifest = installDir / (config_.nativeHostName + ".chromium.json");
    const auto firefoxManifest = installDir / (config_.nativeHostName + ".firefox.json");
    const auto stableHelper = installDir / "graf-browser-bridge-host.exe";
    const auto stateFile = installDir / "browser-bridge-install-state.txt";

    if (registryDeleter_) {
        const auto validIds = config_.validChromiumExtensionIds();
        for (const auto& desc : WindowsBrowserDescriptor::defaultBrowsers()) {
            const std::string hostKey = desc.hkcuNativeMessagingPath + "\\" + config_.nativeHostName;
            bool shouldDeleteHost = false;
            if (registryReader_) {
                std::string manifestPath;
                std::string manifestContent;
                if (registryReader_(hostKey, "", manifestPath) && readFileBytes(manifestPath, manifestContent)) {
                    shouldDeleteHost = isOwnedBrowserBridgeManifestJson(manifestContent, config_.nativeHostName);
                }
            }
            if (shouldDeleteHost) {
                (void)registryDeleter_(hostKey);
            }
            if (!desc.hkcuExternalExtensionsPath.empty()) {
                for (const auto& extId : validIds) {
                    const std::string extKey = desc.hkcuExternalExtensionsPath + "\\" + extId;
                    if (registryReader_) {
                        std::string updateUrl;
                        if (registryReader_(extKey, "update_url", updateUrl) &&
                            (updateUrl == kChromeUpdateUrl || updateUrl == kEdgeUpdateUrl)) {
                            (void)registryDeleter_(extKey);
                        }
                    }
                }
            }
        }
    }

    std::error_code ec;
    for (const auto& p : {chromiumManifest, firefoxManifest, stableHelper, stateFile}) {
        if (std::filesystem::exists(p, ec)) {
            std::filesystem::remove(p, ec);
        }
    }
}

WindowsBrowserExtensionBridgeServer::WindowsBrowserExtensionBridgeServer(std::string pipeName)
    : pipeName_(std::move(pipeName)) {}

WindowsBrowserExtensionBridgeServer::~WindowsBrowserExtensionBridgeServer() {
    stop();
}

void WindowsBrowserExtensionBridgeServer::ingestJsonForTest(
    const std::string& json,
    std::chrono::system_clock::time_point now
) {
    ingest(json, now);
}

void WindowsBrowserExtensionBridgeServer::pruneLocked(
    std::chrono::system_clock::time_point now,
    std::chrono::seconds staleAfter
) {
    for (auto it = activeTabs_.begin(); it != activeTabs_.end();) {
        const auto age = std::chrono::duration_cast<std::chrono::seconds>(now - it->second.observedAt);
        if (age < std::chrono::seconds(-60) || age > staleAfter) {
            it = activeTabs_.erase(it);
        } else {
            ++it;
        }
    }
    while (activeTabs_.size() > kMaxActiveTabs) {
        auto oldest = activeTabs_.begin();
        for (auto it = std::next(activeTabs_.begin()); it != activeTabs_.end(); ++it) {
            if (it->second.observedAt < oldest->second.observedAt) oldest = it;
        }
        activeTabs_.erase(oldest);
    }
}

void WindowsBrowserExtensionBridgeServer::ingest(
    const std::string& json,
    std::chrono::system_clock::time_point now
) {
    auto evt = parseBrowserBridgeEventJson(json, now);
    if (!evt) return;
    std::lock_guard<std::mutex> lock(mutex_);
    pruneLocked(now, std::chrono::seconds(45));
    const std::string key = evt->browser + ":" + evt->tabId;
    if (evt->origin == "https://closed.invalid") {
        activeTabs_.erase(key);
    } else {
        activeTabs_[key] = std::move(*evt);
        pruneLocked(now, std::chrono::seconds(45));
    }
}

std::vector<SanitizedBrowserBridgeEvent> WindowsBrowserExtensionBridgeServer::currentEvents(
    std::chrono::system_clock::time_point now,
    std::chrono::seconds staleAfter
) {
    std::lock_guard<std::mutex> lock(mutex_);
    pruneLocked(now, staleAfter);
    std::vector<SanitizedBrowserBridgeEvent> out;
    out.reserve(activeTabs_.size());
    for (const auto& [_, evt] : activeTabs_) out.push_back(evt);
    return out;
}

#ifdef _WIN32
namespace {
struct PipeServerCtx {
    std::string pipeName;
    HANDLE stopEvent = nullptr;
    std::function<void(const std::string&)> onMessage;
};

bool readOverlappedExact(HANDLE pipe, HANDLE stopEvent, void* buf, DWORD count) {
    auto* dest = static_cast<uint8_t*>(buf);
    DWORD offset = 0;
    while (offset < count) {
        OVERLAPPED ov{};
        ov.hEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (!ov.hEvent) return false;
        DWORD got = 0;
        BOOL ok = ReadFile(pipe, dest + offset, count - offset, &got, &ov);
        if (!ok) {
            DWORD err = GetLastError();
            if (err == ERROR_IO_PENDING) {
                HANDLE waits[2] = {stopEvent, ov.hEvent};
                DWORD wr = WaitForMultipleObjects(2, waits, FALSE, 1500);
                if (wr != WAIT_OBJECT_0 + 1) {
                    CancelIoEx(pipe, &ov);
                    DWORD ignored = 0;
                    GetOverlappedResult(pipe, &ov, &ignored, TRUE);
                    CloseHandle(ov.hEvent);
                    return false;
                }
                if (!GetOverlappedResult(pipe, &ov, &got, FALSE)) {
                    CloseHandle(ov.hEvent);
                    return false;
                }
            } else {
                CloseHandle(ov.hEvent);
                return false;
            }
        }
        CloseHandle(ov.hEvent);
        if (got == 0) return false;
        offset += got;
    }
    return true;
}

DWORD WINAPI pipeServerThreadProc(LPVOID param) {
    std::unique_ptr<PipeServerCtx> ctx(static_cast<PipeServerCtx*>(param));
    const std::wstring widePipe = utf8ToWide(ctx->pipeName);
    const std::string sid = currentUserSidString();
    // Обязательная защита: отказываемся открывать пайп без DACL, ограниченного текущим пользователем.
    if (sid.empty()) return 0;

    const std::string sddl = "D:P(A;;GA;;;" + sid + ")(A;;GA;;;SY)";
    PSECURITY_DESCRIPTOR sd = nullptr;
    if (!ConvertStringSecurityDescriptorToSecurityDescriptorA(sddl.c_str(), SDDL_REVISION_1, &sd, nullptr) || !sd) {
        return 0;
    }
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.lpSecurityDescriptor = sd;

    bool firstInstance = true;
    while (WaitForSingleObject(ctx->stopEvent, 0) == WAIT_TIMEOUT) {
        DWORD openMode = PIPE_ACCESS_INBOUND | FILE_FLAG_OVERLAPPED;
        if (firstInstance) openMode |= FILE_FLAG_FIRST_PIPE_INSTANCE;
        HANDLE pipe = CreateNamedPipeW(
            widePipe.c_str(),
            openMode,
            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
            4,
            0,
            static_cast<DWORD>(kMaxFrameBytes + 4U),
            250,
            &sa
        );
        if (pipe == INVALID_HANDLE_VALUE) {
            // Если имя пайпа уже занято чужим процессом на первом создании — выходим.
            if (firstInstance && GetLastError() == ERROR_ACCESS_DENIED) {
                break;
            }
            WaitForSingleObject(ctx->stopEvent, 200);
            continue;
        }
        firstInstance = false;

        OVERLAPPED ov{};
        ov.hEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (!ov.hEvent) {
            CloseHandle(pipe);
            break;
        }
        BOOL connected = ConnectNamedPipe(pipe, &ov);
        if (!connected) {
            DWORD err = GetLastError();
            if (err == ERROR_IO_PENDING) {
                HANDLE waits[2] = {ctx->stopEvent, ov.hEvent};
                DWORD waitRes = WaitForMultipleObjects(2, waits, FALSE, INFINITE);
                if (waitRes != WAIT_OBJECT_0 + 1) {
                    CancelIoEx(pipe, &ov);
                    DWORD ignored = 0;
                    GetOverlappedResult(pipe, &ov, &ignored, TRUE);
                    CloseHandle(ov.hEvent);
                    CloseHandle(pipe);
                    break;
                }
            } else if (err != ERROR_PIPE_CONNECTED) {
                CloseHandle(ov.hEvent);
                CloseHandle(pipe);
                continue;
            }
        }
        CloseHandle(ov.hEvent);

        uint32_t length = 0;
        if (readOverlappedExact(pipe, ctx->stopEvent, &length, sizeof(length)) &&
            length > 0 && length <= kMaxFrameBytes) {
            std::string body(length, '\0');
            if (readOverlappedExact(pipe, ctx->stopEvent, body.data(), length) && ctx->onMessage) {
                ctx->onMessage(body);
            }
        }
        DisconnectNamedPipe(pipe);
        CloseHandle(pipe);
    }

    LocalFree(sd);
    return 0;
}
}  // namespace

bool WindowsBrowserExtensionBridgeServer::start() {
    std::lock_guard<std::mutex> lock(mutex_);
    if (running_) return true;
    HANDLE stopEvt = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (!stopEvt) return false;
    auto* ctx = new PipeServerCtx{
        pipeName_,
        stopEvt,
        [this](const std::string& msg) { ingest(msg, std::chrono::system_clock::now()); }
    };
    HANDLE thread = CreateThread(nullptr, 0, pipeServerThreadProc, ctx, 0, nullptr);
    if (!thread) {
        delete ctx;
        CloseHandle(stopEvt);
        return false;
    }
    stopEvent_ = stopEvt;
    workerThread_ = thread;
    running_ = true;
    return true;
}

void WindowsBrowserExtensionBridgeServer::stop() {
    HANDLE stopEvt = nullptr;
    HANDLE thread = nullptr;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!running_) return;
        running_ = false;
        stopEvt = static_cast<HANDLE>(stopEvent_);
        thread = static_cast<HANDLE>(workerThread_);
        stopEvent_ = nullptr;
        workerThread_ = nullptr;
    }
    if (stopEvt) SetEvent(stopEvt);
    if (thread) {
        // Все I/O-ожидания слушают stopEvt с коротким таймаутом — ждём завершения без use-after-free.
        WaitForSingleObject(thread, INFINITE);
        CloseHandle(thread);
    }
    if (stopEvt) CloseHandle(stopEvt);
}
#else
bool WindowsBrowserExtensionBridgeServer::start() {
    std::lock_guard<std::mutex> lock(mutex_);
    running_ = true;
    return true;
}

void WindowsBrowserExtensionBridgeServer::stop() {
    std::lock_guard<std::mutex> lock(mutex_);
    running_ = false;
}
#endif

}  // namespace graf::windows
