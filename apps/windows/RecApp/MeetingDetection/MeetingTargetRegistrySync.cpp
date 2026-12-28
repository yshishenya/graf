#include "MeetingTargetRegistrySync.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>
#include <vector>

#ifdef _WIN32
#include "../Upload/DesktopHttpTransport.h"
#include <windows.h>
#include <winhttp.h>
#include <memory>
#endif

namespace graf::windows {
namespace {

constexpr std::size_t kMaxJsonDepth = 16;

struct JsonCursor {
    std::string_view src;
    std::size_t pos = 0;

    void skipWs() noexcept {
        while (pos < src.size() && (src[pos] == ' ' || src[pos] == '\t' || src[pos] == '\r' || src[pos] == '\n')) {
            ++pos;
        }
    }

    bool consume(char ch) noexcept {
        skipWs();
        if (pos < src.size() && src[pos] == ch) { ++pos; return true; }
        return false;
    }

    std::optional<std::string> readString() {
        skipWs();
        if (pos >= src.size() || src[pos] != '"') return std::nullopt;
        ++pos;
        std::string out;
        while (pos < src.size()) {
            const char c = src[pos++];
            if (c == '"') return out;
            if (c == '\\') {
                if (pos >= src.size()) return std::nullopt;
                const char esc = src[pos++];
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
                    if (pos + 4 > src.size()) return std::nullopt;
                    std::uint32_t code = 0;
                    for (int i = 0; i < 4; ++i) {
                        const char h = src[pos++];
                        code <<= 4;
                        if (h >= '0' && h <= '9') code |= static_cast<std::uint32_t>(h - '0');
                        else if (h >= 'a' && h <= 'f') code |= static_cast<std::uint32_t>(h - 'a' + 10);
                        else if (h >= 'A' && h <= 'F') code |= static_cast<std::uint32_t>(h - 'A' + 10);
                        else return std::nullopt;
                    }
                    if (code < 0x80) out.push_back(static_cast<char>(code));
                    else if (code < 0x800) {
                        out.push_back(static_cast<char>(0xC0 | (code >> 6)));
                        out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
                    } else {
                        out.push_back(static_cast<char>(0xE0 | (code >> 12)));
                        out.push_back(static_cast<char>(0x80 | ((code >> 6) & 0x3F)));
                        out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
                    }
                    break;
                }
                default: return std::nullopt;
                }
            } else {
                out.push_back(c);
            }
        }
        return std::nullopt;
    }

    std::optional<std::string_view> readRawValue(std::size_t depth = 0) {
        if (depth > kMaxJsonDepth) return std::nullopt;
        skipWs();
        if (pos >= src.size()) return std::nullopt;
        const std::size_t start = pos;
        const char ch = src[pos];
        if (ch == '"') {
            if (!readString()) return std::nullopt;
            return src.substr(start, pos - start);
        }
        if (ch == '{' || ch == '[') {
            const char closeCh = ch == '{' ? '}' : ']';
            ++pos;
            skipWs();
            if (pos < src.size() && src[pos] == closeCh) {
                ++pos;
                return src.substr(start, pos - start);
            }
            for (;;) {
                if (ch == '{') {
                    if (!readString() || !consume(':')) return std::nullopt;
                }
                if (!readRawValue(depth + 1)) return std::nullopt;
                skipWs();
                if (consume(',')) continue;
                if (consume(closeCh)) return src.substr(start, pos - start);
                return std::nullopt;
            }
        }
        while (pos < src.size() && src[pos] != ',' && src[pos] != '}' && src[pos] != ']' &&
               src[pos] != ' ' && src[pos] != '\t' && src[pos] != '\r' && src[pos] != '\n') {
            ++pos;
        }
        if (pos == start) return std::nullopt;
        return src.substr(start, pos - start);
    }
};

std::optional<std::map<std::string, std::string_view>> parseObject(std::string_view json) {
    JsonCursor c{json};
    if (!c.consume('{')) return std::nullopt;
    std::map<std::string, std::string_view> result;
    c.skipWs();
    if (c.consume('}')) {
        c.skipWs();
        return c.pos == json.size() ? std::optional(result) : std::nullopt;
    }
    for (;;) {
        auto key = c.readString();
        if (!key || !c.consume(':')) return std::nullopt;
        auto val = c.readRawValue(1);
        if (!val) return std::nullopt;
        if (!result.emplace(std::move(*key), *val).second) return std::nullopt; // reject duplicate keys
        if (c.consume(',')) continue;
        if (c.consume('}')) break;
        return std::nullopt;
    }
    c.skipWs();
    return c.pos == json.size() ? std::optional(result) : std::nullopt;
}

std::optional<std::vector<std::string_view>> parseArray(std::string_view json) {
    JsonCursor c{json};
    if (!c.consume('[')) return std::nullopt;
    std::vector<std::string_view> result;
    c.skipWs();
    if (c.consume(']')) {
        c.skipWs();
        return c.pos == json.size() ? std::optional(result) : std::nullopt;
    }
    for (;;) {
        auto val = c.readRawValue(1);
        if (!val) return std::nullopt;
        result.push_back(*val);
        if (c.consume(',')) continue;
        if (c.consume(']')) break;
        return std::nullopt;
    }
    c.skipWs();
    return c.pos == json.size() ? std::optional(result) : std::nullopt;
}

std::optional<std::string> unquoteString(std::string_view raw) {
    JsonCursor c{raw};
    auto s = c.readString();
    c.skipWs();
    return (s && c.pos == raw.size()) ? s : std::nullopt;
}

std::vector<std::string> parseStringList(const std::map<std::string, std::string_view>& obj,
                                         const std::string& key) {
    std::vector<std::string> out;
    const auto it = obj.find(key);
    if (it == obj.end()) return out;
    const auto items = parseArray(it->second);
    if (!items) return out;
    for (const auto item : *items) {
        if (auto s = unquoteString(item)) out.push_back(std::move(*s));
    }
    return out;
}

std::string stripQuotes(std::string_view raw) {
    while (!raw.empty() && (raw.front() == ' ' || raw.front() == '\t')) raw.remove_prefix(1);
    if (raw.size() >= 2 && (raw[0] == 'W' || raw[0] == 'w') && raw[1] == '/') {
        raw.remove_prefix(2);
    }
    while (!raw.empty() && (raw.front() == '"' || raw.front() == ' ' || raw.front() == '\t')) raw.remove_prefix(1);
    while (!raw.empty() && (raw.back() == '"' || raw.back() == ' ' || raw.back() == '\t' || raw.back() == '\r' || raw.back() == '\n')) raw.remove_suffix(1);
    return std::string(raw);
}

std::string jsonEscape(std::string_view s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (unsigned char c : s) {
        switch (c) {
        case '"': out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (c >= 0x20) out.push_back(static_cast<char>(c));
            break;
        }
    }
    return out;
}

} // namespace

bool RegistrySyncScheduler::shouldFetch(std::chrono::steady_clock::time_point now, bool force) const noexcept {
    if (inFlight_ || authRejected_) return false;
    if (!hasAttempted_) return true;
    if (force && failureCount_ == 0) return true;
    return now >= nextAllowedAt_;
}

void RegistrySyncScheduler::markInFlight(std::chrono::steady_clock::time_point now) noexcept {
    hasAttempted_ = true;
    inFlight_ = true;
    nextAllowedAt_ = now + refreshInterval;
}

void RegistrySyncScheduler::markSuccess(std::chrono::steady_clock::time_point now) noexcept {
    inFlight_ = false;
    authRejected_ = false;
    failureCount_ = 0;
    nextAllowedAt_ = now + refreshInterval;
}

void RegistrySyncScheduler::markFailure(std::chrono::steady_clock::time_point now, std::uint32_t httpStatus) noexcept {
    inFlight_ = false;
    if (httpStatus == 401 || httpStatus == 403) {
        authRejected_ = true;
        return;
    }
    ++failureCount_;
    auto delay = initialBackoff;
    for (std::uint32_t i = 1; i < std::min<std::uint32_t>(failureCount_, 8); ++i) {
        delay = std::min(delay * 2, maxBackoff);
    }
    nextAllowedAt_ = now + delay;
}

void RegistrySyncScheduler::resetForAuthChange() noexcept {
    hasAttempted_ = false;
    inFlight_ = false;
    authRejected_ = false;
    failureCount_ = 0;
    nextAllowedAt_ = {};
}

bool MeetingTargetRegistrySync::decodeAndApply(std::string_view json,
                                               std::string_view etagHeader,
                                               VerifiedTargetRegistry& registry) {
    if (json.empty() || json.size() > maxResponseBytes) return false;
    const auto root = parseObject(json);
    if (!root) return false;

    const auto schemaIt = root->find("schemaVersion");
    if (schemaIt == root->end() || schemaIt->second != "1") return false;
    const auto versionIt = root->find("registryVersion");
    const auto targetsIt = root->find("targets");
    if (versionIt == root->end() || targetsIt == root->end()) return false;
    const auto version = unquoteString(versionIt->second);
    const auto targets = parseArray(targetsIt->second);
    if (!version || version->empty() || version->size() > 80 || !targets) return false;

    std::string etag = stripQuotes(etagHeader);
    if (etag.empty()) {
        if (const auto etagIt = root->find("etag"); etagIt != root->end()) {
            if (auto parsedEtag = unquoteString(etagIt->second)) etag = std::move(*parsedEtag);
        }
    }

    std::vector<TrustedPublisherRule> remotePublishers;
    std::vector<DynamicBrowserRule> remoteBrowserRules;
    std::vector<DynamicNonTargetRule> remoteNonTargets;

    for (const auto rawTarget : *targets) {
        const auto obj = parseObject(rawTarget);
        if (!obj) return false;
        const auto idIt = obj->find("id");
        const auto nameIt = obj->find("displayName");
        const auto platformIt = obj->find("platform");
        const auto familyIt = obj->find("targetFamily");
        const auto modeIt = obj->find("mode");
        if (idIt == obj->end() || nameIt == obj->end() || platformIt == obj->end() ||
            familyIt == obj->end() || modeIt == obj->end()) {
            return false;
        }
        const auto id = unquoteString(idIt->second);
        const auto name = unquoteString(nameIt->second);
        const auto platform = unquoteString(platformIt->second);
        const auto family = unquoteString(familyIt->second);
        const auto mode = unquoteString(modeIt->second);
        if (!id || !name || !platform || !family || !mode) return false;
        if (!VerifiedTargetRegistry::validTargetKey(*id)) continue;

        if (*family == "browser_meeting" && *mode != "disabled") {
            const auto hosts = parseStringList(*obj, "hostDomains");
            const auto roomPaths = parseStringList(*obj, "roomPathPatterns");
            const auto excludePaths = parseStringList(*obj, "excludePathPatterns");
            std::string serviceFamily = *id;
            if (const auto patIt = obj->find("browserServicePatterns"); patIt != obj->end()) {
                if (const auto patterns = parseArray(patIt->second); patterns && !patterns->empty()) {
                    if (const auto pObj = parseObject(patterns->front())) {
                        if (const auto sfIt = pObj->find("serviceFamily"); sfIt != pObj->end()) {
                            if (auto sf = unquoteString(sfIt->second)) serviceFamily = std::move(*sf);
                        }
                    }
                }
            }
            for (const auto& domain : hosts) {
                if (!VerifiedTargetRegistry::validHostDomain(domain)) continue;
                remoteBrowserRules.push_back(DynamicBrowserRule{
                    *id, serviceFamily, *name, domain, roomPaths, excludePaths
                });
            }
        } else if (*family == "native_app" &&
                   (*platform == "windows" || *platform == "cross_platform" || *platform == "macos") &&
                   *mode == "prompt_enabled") {
            const auto exes = parseStringList(*obj, "windowsProcessNames");
            const auto pubs = parseStringList(*obj, "windowsPublishers");
            // Avoid weakening Authenticode trust via arbitrary exe x publisher Cartesian pairing.
            if (exes.size() == 1 || pubs.size() == 1) {
                for (const auto& exe : exes) {
                    for (const auto& pub : pubs) {
                        if (VerifiedTargetRegistry::validPublisherSubstring(pub)) {
                            remotePublishers.push_back(TrustedPublisherRule{*id, *name, pub, exe, 1});
                        }
                    }
                }
            }
        }
    }

    if (const auto rulesIt = root->find("nonTargetRules"); rulesIt != root->end()) {
        const auto rules = parseArray(rulesIt->second);
        if (!rules) return false;
        for (const auto rawRule : *rules) {
            const auto rObj = parseObject(rawRule);
            if (!rObj) continue;
            const auto pIt = rObj->find("platform");
            const auto kIt = rObj->find("ruleKind");
            const auto vIt = rObj->find("ruleValue");
            const auto rcIt = rObj->find("reasonCode");
            if (pIt == rObj->end() || kIt == rObj->end() || vIt == rObj->end() || rcIt == rObj->end()) continue;
            auto p = unquoteString(pIt->second);
            auto k = unquoteString(kIt->second);
            auto v = unquoteString(vIt->second);
            auto rc = unquoteString(rcIt->second);
            if (p && k && v && rc) {
                remoteNonTargets.push_back(DynamicNonTargetRule{std::move(*p), std::move(*k), std::move(*v), std::move(*rc)});
            }
        }
    }

    registry.applyRemoteCatalog(
        std::move(*version),
        std::move(etag),
        std::move(remotePublishers),
        std::move(remoteBrowserRules),
        std::move(remoteNonTargets));
    return true;
}

std::optional<CachedRegistryEnvelope> MeetingTargetRegistrySync::loadCache(const std::string& path) {
    if (path.empty()) return std::nullopt;
    std::ifstream in(std::filesystem::u8path(path), std::ios::binary);
    if (!in) return std::nullopt;
    std::ostringstream ss;
    ss << in.rdbuf();
    const std::string raw = ss.str();
    if (raw.empty() || raw.size() > maxResponseBytes + 1024) return std::nullopt;
    const auto obj = parseObject(raw);
    if (!obj) return std::nullopt;
    const auto bodyIt = obj->find("body");
    if (bodyIt == obj->end()) return std::nullopt;
    std::string etag;
    if (const auto etagIt = obj->find("etag"); etagIt != obj->end()) {
        if (auto parsed = unquoteString(etagIt->second)) etag = std::move(*parsed);
    }
    return CachedRegistryEnvelope{std::move(etag), std::string(bodyIt->second)};
}

bool MeetingTargetRegistrySync::saveCache(const std::string& path,
                                          std::string_view etag,
                                          std::string_view body) {
    if (path.empty() || body.empty() || body.size() > maxResponseBytes) return false;
    if (!parseObject(body)) return false;
    const std::string tmpPath = path + ".tmp";
    const auto fsTmp = std::filesystem::u8path(tmpPath);
    const auto fsDest = std::filesystem::u8path(path);
    {
        std::ofstream out(fsTmp, std::ios::binary | std::ios::trunc);
        if (!out) return false;
        out << "{\"etag\":\"" << jsonEscape(etag) << "\",\"body\":" << body << "}";
        out.flush();
        if (!out) return false;
    }
#ifdef _WIN32
    return MoveFileExW(fsTmp.c_str(), fsDest.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) != FALSE;
#else
    return std::rename(tmpPath.c_str(), path.c_str()) == 0;
#endif
}

std::string MeetingTargetRegistrySync::defaultCachePath() {
#ifdef _WIN32
    DWORD needed = GetEnvironmentVariableW(L"LOCALAPPDATA", nullptr, 0);
    if (needed == 0 || needed > 32768) return {};
    std::wstring buf(needed, L'\0');
    const DWORD len = GetEnvironmentVariableW(L"LOCALAPPDATA", buf.data(), needed);
    if (len == 0 || len >= needed) return {};
    buf.resize(len);
    std::error_code ec;
    const auto dir = std::filesystem::path(buf) / L"GRAF";
    std::filesystem::create_directories(dir, ec);
    return (dir / L"target-registry-cache.json").u8string();
#else
    return {};
#endif
}

RegistryFetchResponse MeetingTargetRegistrySync::fetchRemote(const DesktopHttpConfig& config,
                                                             std::string_view ifNoneMatch) {
    RegistryFetchResponse result;
#ifdef _WIN32
    if (config.baseOrigin.size() > 2048 ||
        config.baseOrigin.find_first_of("\r\n\t @?#") != std::string::npos) {
        return result;
    }
    const auto scheme = config.baseOrigin.find("://");
    if (scheme == std::string::npos || config.baseOrigin.find('/', scheme + 3) != std::string::npos) {
        return result;
    }
    const std::wstring origin(config.baseOrigin.begin(), config.baseOrigin.end());
    URL_COMPONENTS components{};
    components.dwStructSize = sizeof(components);
    components.dwSchemeLength = static_cast<DWORD>(-1);
    components.dwHostNameLength = static_cast<DWORD>(-1);
    if (!WinHttpCrackUrl(origin.c_str(), 0, 0, &components) ||
        components.nScheme != INTERNET_SCHEME_HTTPS || !components.dwHostNameLength) {
        return result;
    }
    using Handle = std::unique_ptr<void, decltype(&WinHttpCloseHandle)>;
    Handle session(WinHttpOpen(L"GRAF/Windows", WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,
                               WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0), WinHttpCloseHandle);
    if (!session || !WinHttpSetTimeouts(session.get(), 5000, 5000, 5000, 5000)) return result;
    const std::wstring host(components.lpszHostName, components.dwHostNameLength);
    Handle connection(WinHttpConnect(session.get(), host.c_str(), components.nPort, 0), WinHttpCloseHandle);
    if (!connection) return result;
    const std::wstring path(targetRegistryPath.begin(), targetRegistryPath.end());
    Handle request(WinHttpOpenRequest(connection.get(), L"GET", path.c_str(), nullptr,
                                      WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES, WINHTTP_FLAG_SECURE),
                   WinHttpCloseHandle);
    if (!request) return result;
    DWORD disabled = WINHTTP_DISABLE_REDIRECTS | WINHTTP_DISABLE_COOKIES;
    if (!WinHttpSetOption(request.get(), WINHTTP_OPTION_DISABLE_FEATURE, &disabled, sizeof(disabled))) {
        return result;
    }
    if (config.sessionToken.find_first_of("\r\n") != std::string::npos ||
        config.workspaceId.find_first_of("\r\n") != std::string::npos) {
        return result;
    }
    std::string headers = "Accept: application/json\r\nX-Auth-Session: " + config.sessionToken +
        "\r\nX-Workspace-Id: " + config.workspaceId + "\r\n";
    if (!ifNoneMatch.empty() && ifNoneMatch.find_first_of("\r\n") == std::string_view::npos) {
        headers += "If-None-Match: \"" + stripQuotes(ifNoneMatch) + "\"\r\n";
    }
    const std::wstring wide(headers.begin(), headers.end());
    if (!WinHttpSendRequest(request.get(), wide.c_str(), static_cast<DWORD>(wide.size()),
                            WINHTTP_NO_REQUEST_DATA, 0, 0, 0) ||
        !WinHttpReceiveResponse(request.get(), nullptr)) {
        result.transportFailed = true;
        result.nativeError = GetLastError();
        return result;
    }
    DWORD status = 0, bytes = sizeof(status);
    if (!WinHttpQueryHeaders(request.get(), WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                             WINHTTP_HEADER_NAME_BY_INDEX, &status, &bytes, WINHTTP_NO_HEADER_INDEX)) {
        result.transportFailed = true;
        return result;
    }
    result.status = status;
    wchar_t etagBuf[200]{};
    DWORD etagBytes = sizeof(etagBuf);
    if (WinHttpQueryHeaders(request.get(), WINHTTP_QUERY_CUSTOM, L"ETag",
                            etagBuf, &etagBytes, WINHTTP_NO_HEADER_INDEX)) {
        std::string raw;
        for (const auto c : etagBuf) {
            if (!c) break;
            raw.push_back(static_cast<char>(c));
        }
        result.etag = stripQuotes(raw);
    }
    if (status == 304) {
        result.notModified = true;
        return result;
    }
    if (status != 200) return result;
    std::string body;
    for (;;) {
        char buf[8192];
        DWORD read = 0;
        if (!WinHttpReadData(request.get(), buf, sizeof(buf), &read)) {
            result.transportFailed = true;
            result.nativeError = GetLastError();
            return result;
        }
        if (read == 0) break;
        if (body.size() + read > maxResponseBytes) return result;
        body.append(buf, read);
    }
    result.body = std::move(body);
#else
    (void)config;
    (void)ifNoneMatch;
    result.transportFailed = true;
#endif
    return result;
}

} // namespace graf::windows
