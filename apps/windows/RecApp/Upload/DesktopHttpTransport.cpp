#include "DesktopHttpTransport.h"

#include "DesktopApiClient.h"
#include "../Recording/LocalRecordingPackage.h"
#include "../Storage/Sha256.h"
#include "../Storage/CalendarMatchEnvelope.h"
#include "../Contracts/JsonReader.h"
#include "../Support/AppStrings.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <charconv>
#include <chrono>
#include <fstream>
#include <limits>
#include <optional>
#include <set>
#include <sstream>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#include <winhttp.h>
#endif

namespace graf::windows {
namespace {

constexpr std::size_t kMaxPartBytes = 16 * 1024 * 1024;
using HttpResponse = DesktopHttpTransport::UploadResponse;
template<class String> using UploadJsonReader = std::conditional_t<std::is_same_v<String, CustodyString>,
    json_detail::JsonReader<CustodyAllocator, CustodyString>, json_detail::JsonReader<>>;

template<class String> String fieldMarker(std::string_view key, std::string_view suffix) {
    String marker("\"");
    marker.append(key.data(), key.size());
    marker.append(suffix.data(), suffix.size());
    return marker;
}

template<class Config> bool cancelled(const Config& config) {
    return config.cancellation && config.cancellation->load();
}

bool calendarAttemptUnexpired(std::uint64_t expiresAtMs) noexcept {
#ifdef _WIN32
    FILETIME time{};
    GetSystemTimePreciseAsFileTime(&time);
    constexpr std::uint64_t unixEpochTicks = 116444736000000000ULL;
    const auto ticks = (static_cast<std::uint64_t>(time.dwHighDateTime) << 32) | time.dwLowDateTime;
    return ticks >= unixEpochTicks && (ticks - unixEpochTicks) / 10'000 < expiresAtMs;
#else
    const auto utcMs = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
    return utcMs >= 0 && static_cast<std::uint64_t>(utcMs) < expiresAtMs;
#endif
}

template<class Fields>
std::optional<std::string_view> accountField(const Fields& fields, std::string_view key) {
    const auto field = fields.find(key);
    if (field == fields.end()) return std::nullopt;
    auto value = field->second;
    if (value.size() != 38 || value.front() != '"' || value.back() != '"') return std::nullopt;
    value.remove_prefix(1); value.remove_suffix(1);
    if (!DesktopApiClient::accountId(value)) return std::nullopt;
    return value;
}

bool protectedCalendarScopeMatches(const ProtectedDesktopHttpConfig& config, std::string_view origin,
    std::string_view user, std::string_view workspace, std::string_view device) {
    const auto safeHeader = [](std::string_view value, std::size_t limit) {
        return !value.empty() && value.size() <= limit &&
            std::all_of(value.begin(), value.end(), [](unsigned char c) { return c >= 0x21 && c <= 0x7e; });
    };
    const auto uuid = DesktopApiClient::accountId;
    return origin.substr(0, 8) == "https://" && DesktopUploadQueueService::validServerOrigin(origin) &&
        config.baseOrigin == origin && config.confirmedIdentity &&
        config.confirmedIdentity->userId == user && config.confirmedIdentity->workspaceId == workspace &&
        config.confirmedIdentity->sessionDeviceId && *config.confirmedIdentity->sessionDeviceId == device &&
        config.workspaceId == workspace && config.deviceId == device &&
        uuid(user) && uuid(workspace) && uuid(device) &&
        safeHeader(config.sessionToken, 4096) && safeHeader(config.clientVersion, 120);
}

constexpr std::size_t kMaxJsonResponseBytes = 2 * 1024 * 1024;
constexpr std::size_t kCalendarUploadSessionProofBytes = 8192;

template<class String = std::string>
std::optional<String> jsonStringField(std::string_view json, std::string_view key) {
    const auto marker = fieldMarker<String>(key, "\":\"");
    const auto start = json.find(marker);
    if (start == std::string_view::npos) return std::nullopt;
    const auto valueStart = start + marker.size();
    String value;
    bool escaped = false;
    for (std::size_t index = valueStart; index < json.size(); ++index) {
        const auto character = json[index];
        if (escaped) {
            value += character;
            escaped = false;
        } else if (character == '\\') {
            escaped = true;
        } else if (character == '"') {
            return value;
        } else {
            value += character;
        }
    }
    return std::nullopt;
}

template<class String = std::string>
std::optional<std::uint64_t> jsonNumberField(std::string_view json, std::string_view key) {
    const auto marker = fieldMarker<String>(key, "\":");
    const auto start = json.find(marker);
    if (start == std::string_view::npos) return std::nullopt;
    const auto valueStart = start + marker.size();
    const auto valueEnd = json.find_first_not_of("0123456789", valueStart);
    if (valueEnd == valueStart) return std::nullopt;
    const auto end = valueEnd == std::string_view::npos ? json.size() : valueEnd;
    auto delimiter = end;
    while (delimiter < json.size() && std::isspace(static_cast<unsigned char>(json[delimiter]))) ++delimiter;
    if (delimiter < json.size() && json[delimiter] != ',' && json[delimiter] != '}') return std::nullopt;
    std::uint64_t value = 0;
    const auto parsed = std::from_chars(json.data() + valueStart, json.data() + end, value);
    if (parsed.ec != std::errc{} || parsed.ptr != json.data() + end) return std::nullopt;
    return value;
}

std::optional<std::uint64_t> jsonTrackNumber(std::string_view json, std::string_view track,
                                              std::string_view field) {
    const auto marker = std::string("\"") + std::string(track) + "\":{";
    const auto start = json.find(marker);
    if (start == std::string_view::npos) return std::nullopt;
    const auto end = json.find('}', start + marker.size());
    if (end == std::string_view::npos) return std::nullopt;
    return jsonNumberField(json.substr(start + marker.size(), end - start - marker.size()), field);
}

bool isSha256(std::string_view value) noexcept {
    if (value.size() != 64) return false;
    for (const auto character : value) {
        if (!std::isdigit(static_cast<unsigned char>(character)) &&
            (character < 'a' || character > 'f')) return false;
    }
    return true;
}

bool isSafeIdentifier(std::string_view value) noexcept {
    if (value.empty() || value.size() > 300) return false;
    for (const auto character : value) {
        if (!std::isalnum(static_cast<unsigned char>(character)) && character != '-' && character != '_') {
            return false;
        }
    }
    return true;
}

std::string readBoundedText(const std::filesystem::path& path, std::size_t maxBytes) {
    std::ifstream input(path, std::ios::binary);
    if (!input) return {};
    input.seekg(0, std::ios::end);
    const auto size = input.tellg();
    if (size < 0 || static_cast<std::uintmax_t>(size) > maxBytes) return {};
    input.seekg(0, std::ios::beg);
    std::string result(static_cast<std::size_t>(size), '\0');
    input.read(result.data(), static_cast<std::streamsize>(result.size()));
    return input.good() || input.eof() ? result : std::string{};
}

template<class String> struct BasicLocalTrack {
    String role;
    std::conditional_t<std::is_same_v<String, CustodyString>, std::nullptr_t, std::filesystem::path> path;
    String codec;
    std::uint32_t sampleRate = 1;
    std::uint32_t channels = 1;
    std::uint32_t durationSeconds = 1;
    std::uint64_t bytes = 0;
    String sha256;
#ifdef _WIN32
    IStream* stream = nullptr; // Borrowed from the proof held through uploadPrepared.
#endif
};
using LocalTrack = BasicLocalTrack<std::string>;
template<class String, class Value> using UploadVector = std::conditional_t<
    std::is_same_v<String, CustodyString>, CustodyVector<Value>, std::vector<Value>>;

template<class String, class Integer> void appendNumber(String& target, Integer value) {
    char digits[24];
    const auto end = std::to_chars(std::begin(digits), std::end(digits), value);
    target.append(digits, static_cast<std::size_t>(end.ptr - digits));
}

template<class String> String digestHex(const std::array<std::uint8_t, 32>& digest) {
    String hex(64, '\0');
    for (std::size_t i = 0; i < digest.size(); ++i) {
        hex[i * 2] = "0123456789abcdef"[digest[i] >> 4];
        hex[i * 2 + 1] = "0123456789abcdef"[digest[i] & 15];
    }
    return hex;
}

std::optional<std::vector<LocalTrack>> packageTracks(const UploadCustodyItem& item, std::uint32_t* durationSeconds,
                                                     std::uint64_t* startedAtMs = nullptr,
                                                     std::uint64_t* stoppedAtMs = nullptr,
                                                     int* displayOffsetMinutes = nullptr,
                                                     std::string* fileStem = nullptr) {
    const auto snapshot = LocalRecordingPackage::inspect(item.packageDirectory);
    if (snapshot.integrity != PackageIntegrity::valid) return std::nullopt;
    // The snapshot already validated the wall-clock bounds, including rejecting
    // an impossible pair, so they are taken from it rather than re-read here.
    if (startedAtMs != nullptr) *startedAtMs = snapshot.startedAtMs;
    if (stoppedAtMs != nullptr) *stoppedAtMs = snapshot.stoppedAtMs;
    if (displayOffsetMinutes != nullptr) *displayOffsetMinutes = snapshot.displayTimezoneOffsetMinutes;
    if (fileStem != nullptr) *fileStem = snapshot.fileStem;
    const auto manifestPath = item.packageDirectory / "manifest.json";
    const auto manifest = readBoundedText(manifestPath, 256 * 1024);
    if (manifest.empty()) return std::nullopt;
    const auto durationMs = jsonNumberField(manifest, "duration_ms");
    const auto mediaBytes = jsonTrackNumber(manifest, "media", "bytes");
    const auto playbackBytes = jsonTrackNumber(manifest, "playback", "bytes");
    const auto mediaDigest = jsonStringField(manifest, "sha256");
    if (!durationMs || !mediaBytes || !playbackBytes || !mediaDigest || !isSha256(*mediaDigest)) return std::nullopt;
    const auto playbackDigestMarker = manifest.find("\"playback\"");
    if (playbackDigestMarker == std::string_view::npos) return std::nullopt;
    const auto playbackDigest = jsonStringField(manifest.substr(playbackDigestMarker), "sha256");
    if (!playbackDigest || !isSha256(*playbackDigest)) return std::nullopt;
    const auto manifestSize = std::filesystem::file_size(manifestPath);
    const auto resolveTrackPath = [&](std::string_view ext, const char* legacyName) {
        if (!snapshot.fileStem.empty()) {
            const auto name = snapshot.fileStem + std::string(ext);
            const auto candidate = item.packageDirectory / std::filesystem::u8path(name.begin(), name.end());
            std::error_code existsError;
            if (std::filesystem::exists(candidate, existsError) && !existsError) return candidate;
        }
        return item.packageDirectory / legacyName;
    };
    const auto mediaPath = resolveTrackPath(".wav", "meeting-transcription.wav");
    const auto playbackPath = resolveTrackPath(".m4a", "meeting-review.m4a");
    std::error_code error;
    if (std::filesystem::file_size(mediaPath, error) != *mediaBytes || error) return std::nullopt;
    error.clear();
    if (std::filesystem::file_size(playbackPath, error) != *playbackBytes || error) return std::nullopt;
    if (durationMs.value() == 0 || durationMs.value() > 24ULL * 60 * 60 * 1000) return std::nullopt;
    *durationSeconds = static_cast<std::uint32_t>((durationMs.value() + 999) / 1000);
    const auto manifestDigest = sha256File(manifestPath);
    if (!isSha256(manifestDigest)) return std::nullopt;
    return std::vector<LocalTrack>{
        {"manifest", manifestPath, "json", 1, 1, 1, manifestSize, manifestDigest},
        {"media", mediaPath, "wav-pcm-s16le", 16'000, 1, *durationSeconds, *mediaBytes, *mediaDigest},
        {"playback", playbackPath, "m4a-aac-lc", 48'000, 1, *durationSeconds, *playbackBytes, *playbackDigest},
    };
}

#ifdef _WIN32
CustodyWideString utf8ToWide(std::string_view value) {
    if (value.empty() || value.size() > static_cast<std::size_t>(std::numeric_limits<int>::max())) return {};
    const auto length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(),
        static_cast<int>(value.size()), nullptr, 0);
    if (length <= 0) return {};
    CustodyWideString result(static_cast<std::size_t>(length), L'\0');
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(), static_cast<int>(value.size()),
                            result.data(), length) != length) return {};
    return result;
}

// A response header that must be ASCII digits and nothing else. macOS reads the
// same header with the same rule, so a decorated or localized value is not a
// deadline on either platform.
#endif

std::optional<std::int64_t> parseEpochSeconds(std::string_view raw) {
    if (raw.empty() || raw.size() > 19) return std::nullopt;
    std::int64_t value = 0;
    for (const char character : raw) {
        if (character < '0' || character > '9') return std::nullopt;
        const auto digit = character - '0';
        if (value > (std::numeric_limits<std::int64_t>::max() - digit) / 10) return std::nullopt;
        value = value * 10 + digit;
    }
    return value;
}

struct ByteRange {
    std::uint64_t start = 0;
    std::uint64_t end = 0;
};

template<class String = std::string>
std::optional<std::string_view> jsonObjectField(std::string_view json, std::string_view key) {
    const auto marker = fieldMarker<String>(key, "\":");
    const auto markerStart = json.find(marker);
    if (markerStart == std::string_view::npos) return std::nullopt;
    const auto start = markerStart + marker.size();
    if (start >= json.size() || json[start] != '{') return std::nullopt;
    std::size_t depth = 0;
    bool quoted = false;
    bool escaped = false;
    for (std::size_t index = start; index < json.size(); ++index) {
        const auto character = json[index];
        if (escaped) { escaped = false; continue; }
        if (quoted && character == '\\') { escaped = true; continue; }
        if (character == '\"') { quoted = !quoted; continue; }
        if (quoted) continue;
        if (character == '{') ++depth;
        if (character == '}' && depth > 0 && --depth == 0) {
            return json.substr(start, index - start + 1);
        }
    }
    return std::nullopt;
}

#ifdef _WIN32
template<class Response = HttpResponse, class Config = DesktopHttpConfig>
Response request(const Config& config, const CustodyWideString& method, const CustodyWideString& path,
                     std::string_view body, bool jsonBody, std::string_view idempotencyKey = {},
                     std::optional<std::uint64_t> byteOffset = std::nullopt,
                     std::string_view contentSha256 = {},
                     std::optional<std::chrono::steady_clock::time_point> operationDeadline = {},
                     std::chrono::steady_clock::time_point (*now)() = std::chrono::steady_clock::now,
                     std::size_t deadlineResponseLimit = 65536,
                     std::optional<std::uint64_t> sendBeforeUtcMs = {}, bool readCacheControl = false,
                     int defaultTransferTimeoutMs = 10'000) {
    Response result;
    if (body.size() > std::numeric_limits<DWORD>::max()) { result.transportFailed = true; return result; }
    const auto defaultWindowSeconds = std::max(30, (defaultTransferTimeoutMs + 999) / 1000 + 20);
    const auto deadline = operationDeadline.value_or(now() + std::chrono::seconds(defaultWindowSeconds));
    const auto active = [&] { return !cancelled(config) && (!operationDeadline || now() < deadline); };
    // Synchronous handles belong to this worker. Cancellation never closes a
    // handle from another thread; a late OS completion is discarded instead.
    const auto phase = [&](auto call, HINTERNET timeoutHandle = nullptr, bool network = false) {
        if (result.transportFailed || !active()) { result.transportFailed = true; return false; }
        if (operationDeadline && timeoutHandle) {
            const auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - now()).count();
            const auto budget = static_cast<int>(std::clamp<std::int64_t>(remaining, 1, 15'000));
            if (!WinHttpSetTimeouts(timeoutHandle, std::min(budget, 5'000), std::min(budget, 5'000),
                std::min(budget, 10'000), std::min(budget, 10'000)) || !active()) {
                result.transportFailed = true; return false;
            }
        }
        const bool success = call();
        const auto error = success ? ERROR_SUCCESS : GetLastError();
        if (!success && network) result.nativeError = error;
        if (!active()) {
            result.transportFailed = true;
            if (cancelled(config)) result.nativeError = ERROR_OPERATION_ABORTED;
            return false;
        }
        return success;
    };
    if (!active()) { result.transportFailed = true; return result; }
    auto url = utf8ToWide(config.baseOrigin);
    if (url.empty()) { result.transportFailed = true; return result; }
    URL_COMPONENTS components{};
    components.dwStructSize = sizeof(components);
    components.dwSchemeLength = static_cast<DWORD>(-1);
    components.dwHostNameLength = static_cast<DWORD>(-1);
    components.dwUrlPathLength = static_cast<DWORD>(-1);
    const bool allowLoopbackHttp = DesktopUploadQueueService::validServerOrigin(config.baseOrigin);
    if (!phase([&] { return WinHttpCrackUrl(url.data(), 0, 0, &components) != FALSE; }) ||
        components.lpszHostName == nullptr ||
        (components.nScheme != INTERNET_SCHEME_HTTPS &&
         !(allowLoopbackHttp && components.nScheme == INTERNET_SCHEME_HTTP))) {
        result.transportFailed = true;
        return result;
    }
    HINTERNET session = nullptr;
    using HandleOwner = std::unique_ptr<void, decltype(&WinHttpCloseHandle)>;
    HandleOwner sessionOwner(nullptr, WinHttpCloseHandle), connectionOwner(nullptr, WinHttpCloseHandle),
        requestOwner(nullptr, WinHttpCloseHandle);
    const bool opened = phase([&] {
        sessionOwner.reset(WinHttpOpen(L"GRAF/Feature200", WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,
                                      WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0));
        session = sessionOwner.get();
        return session != nullptr;
    });
    if (!opened) {
        result.transportFailed = true; return result;
    }
    if (!phase([&] { return operationDeadline ? true :
            WinHttpSetTimeouts(session, 5'000, 5'000, defaultTransferTimeoutMs, defaultTransferTimeoutMs) != FALSE; }, session)) {
        result.transportFailed = true;
        return result;
    }
    const CustodyWideString host(components.lpszHostName, components.dwHostNameLength);
    const DWORD requestFlags = components.nScheme == INTERNET_SCHEME_HTTPS ? WINHTTP_FLAG_SECURE : 0;
    HINTERNET connection = nullptr, handle = nullptr;
    const bool connected = phase([&] {
        connectionOwner.reset(WinHttpConnect(session, host.c_str(), components.nPort, 0));
        connection = connectionOwner.get();
        return connection != nullptr;
    }, session);
    const bool requested = connected && phase([&] {
        requestOwner.reset(WinHttpOpenRequest(connection, method.c_str(), path.c_str(), nullptr,
                                            WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES, requestFlags));
        handle = requestOwner.get();
        return handle != nullptr;
    }, session);
    if (!requested) {
        result.transportFailed = true;
        return result;
    }
    // Native session-header transport does not inherit browser cookies or
    // follow redirects carrying authentication to another endpoint/origin.
    DWORD disabled = WINHTTP_DISABLE_REDIRECTS | WINHTTP_DISABLE_COOKIES;
    if (sendBeforeUtcMs) disabled |= WINHTTP_DISABLE_AUTHENTICATION;
    if (!phase([&] { return WinHttpSetOption(handle, WINHTTP_OPTION_DISABLE_FEATURE,
                                           &disabled, sizeof(disabled)) != FALSE; }, handle)) {
        result.transportFailed = true;
        return result;
    }
    CustodyWideString headers = L"Accept: application/json\r\n";
    if (operationDeadline && method == L"GET") headers += L"Cache-Control: no-cache, no-store\r\n";
    const auto appendHeader = [&](std::wstring_view name, std::string_view value) {
        headers.append(name.data(), name.size()); headers.append(L": ");
        const auto wide = utf8ToWide(value);
        headers.append(wide.data(), wide.size()); headers.append(L"\r\n");
    };
    appendHeader(L"X-Client-Version", config.clientVersion);
    const auto effectiveLocale = AppStrings::EffectiveLocaleTagUtf8();
    appendHeader(L"Accept-Language", effectiveLocale);
    appendHeader(L"X-GRAF-Locale", effectiveLocale);
    if (!config.workspaceId.empty()) {
        appendHeader(L"X-Workspace-Id", config.workspaceId);
    }
    if (!config.workspaceId.empty() && !config.deviceId.empty()) {
        appendHeader(L"X-Device-Id", config.deviceId);
    }
    if (!idempotencyKey.empty()) appendHeader(L"Idempotency-Key", idempotencyKey);
    if (byteOffset) {
        char digits[20];
        const auto formatted = std::to_chars(std::begin(digits), std::end(digits), *byteOffset);
        appendHeader(L"X-Byte-Offset", std::string_view(digits, static_cast<std::size_t>(formatted.ptr - digits)));
    }
    if (!contentSha256.empty()) appendHeader(L"X-Content-SHA256", contentSha256);
    if (!config.sessionToken.empty()) appendHeader(L"X-Auth-Session", config.sessionToken);
    // A scoped mutation declares which account it is for. Both identifiers are
    // validated before they are serialized, so a malformed scope cannot travel
    // as a header the server would read as permission for another actor.
    if (config.scopedAccount) {
        const auto scoped = DesktopApiClient::scopedAccountHeaders(*config.scopedAccount);
        if (scoped) {
            for (const auto& header : *scoped) {
                const auto name = utf8ToWide(header.first);
                appendHeader(std::wstring_view(name.data(), name.size()), header.second);
            }
        }
    }
    headers += jsonBody ? L"Content-Type: application/json\r\n" : L"Content-Type: application/octet-stream\r\n";
    const auto sent = phase([&] {
        if (sendBeforeUtcMs && (!active() || !calendarAttemptUnexpired(*sendBeforeUtcMs))) {
            SetLastError(ERROR_OPERATION_ABORTED);
            return false;
        }
        return WinHttpSendRequest(handle, headers.c_str(), static_cast<DWORD>(headers.size()),
            body.empty() ? WINHTTP_NO_REQUEST_DATA : const_cast<char*>(body.data()), static_cast<DWORD>(body.size()),
            static_cast<DWORD>(body.size()), 0) != FALSE;
    }, handle, true);
    if (!sent || !phase([&] { return WinHttpReceiveResponse(handle, nullptr) != FALSE; }, handle, true)) {
        result.transportFailed = true;
    } else {
        DWORD statusSize = sizeof(result.status);
        if (!phase([&] { return WinHttpQueryHeaders(handle, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                WINHTTP_HEADER_NAME_BY_INDEX, &result.status, &statusSize, WINHTTP_NO_HEADER_INDEX) != FALSE; }, handle))
            result.transportFailed = true;
        // The header is read only so the scheduler can wait as long as the server
        // asked; it never changes what the response means.
        DWORD retrySize = 0;
        phase([&] { return WinHttpQueryHeaders(handle, WINHTTP_QUERY_CUSTOM, L"Retry-After",
            WINHTTP_NO_OUTPUT_BUFFER, &retrySize, WINHTTP_NO_HEADER_INDEX) != FALSE; }, handle);
        if (retrySize > sizeof(wchar_t) && retrySize <= 256) {
            CustodyWideString raw(retrySize / sizeof(wchar_t), L'\0');
            if (phase([&] { return WinHttpQueryHeaders(handle, WINHTTP_QUERY_CUSTOM, L"Retry-After", raw.data(), &retrySize,
                                    WINHTTP_NO_HEADER_INDEX) != FALSE; }, handle)) {
                raw.resize(CustodyWideString::traits_type::length(raw.c_str()));
                // Only ASCII digits are usable; anything else is left empty so the
                // client falls back to the macOS default instead of guessing.
                bool usable = !raw.empty();
                for (const auto character : raw) {
                    if (character < 0x20 || character > 0x7e) { usable = false; break; }
                }
                if (usable) {
                    result.retryAfter.reserve(raw.size());
                    for (const auto character : raw) result.retryAfter.push_back(static_cast<char>(character));
                }
            }
        }
        // The server renewed its session while answering, and the deadline it
        // names is what the cabinet's own cookie has to learn. The header is read
        // the same way macOS reads it: digits only, or nothing at all.
        DWORD expirySize = 0;
        phase([&] { return WinHttpQueryHeaders(handle, WINHTTP_QUERY_CUSTOM, L"X-GRAF-Auth-Expires-At",
            WINHTTP_NO_OUTPUT_BUFFER, &expirySize, WINHTTP_NO_HEADER_INDEX) != FALSE; }, handle);
        if (expirySize > sizeof(wchar_t) && expirySize <= 64) {
            CustodyWideString raw(expirySize / sizeof(wchar_t), L'\0');
            if (phase([&] { return WinHttpQueryHeaders(handle, WINHTTP_QUERY_CUSTOM, L"X-GRAF-Auth-Expires-At", raw.data(), &expirySize,
                                    WINHTTP_NO_HEADER_INDEX) != FALSE; }, handle)) {
                raw.resize(CustodyWideString::traits_type::length(raw.c_str()));
                bool digestible = !raw.empty();
                for (const auto character : raw) {
                    if (character < L'0' || character > L'9') { digestible = false; break; }
                }
                if (digestible) {
                    result.authExpiresAt.reserve(raw.size());
                    for (const auto character : raw) result.authExpiresAt.push_back(static_cast<char>(character));
                }
            }
        }
        if (readCacheControl) {
            DWORD cacheSize = 0;
            phase([&] { return WinHttpQueryHeaders(handle, WINHTTP_QUERY_CUSTOM, L"Cache-Control",
                WINHTTP_NO_OUTPUT_BUFFER, &cacheSize, WINHTTP_NO_HEADER_INDEX) != FALSE; }, handle);
            if (cacheSize > sizeof(wchar_t) && cacheSize <= 514) {
                CustodyWideString raw(cacheSize / sizeof(wchar_t), L'\0');
                if (phase([&] { return WinHttpQueryHeaders(handle, WINHTTP_QUERY_CUSTOM, L"Cache-Control", raw.data(),
                        &cacheSize, WINHTTP_NO_HEADER_INDEX) != FALSE; }, handle)) {
                    raw.resize(CustodyWideString::traits_type::length(raw.c_str()));
                    for (const auto c : raw) {
                        if (c < 0x20 || c > 0x7e) { result.cacheControl.clear(); break; }
                        result.cacheControl.push_back(static_cast<char>(c));
                    }
                }
            }
        }
        const auto maximum = operationDeadline ? deadlineResponseLimit : kMaxJsonResponseBytes;
        while (!result.transportFailed && (operationDeadline || result.body.size() < maximum)) {
            if (cancelled(config) || now() >= deadline) {
                result.transportFailed = true;
                result.nativeError = cancelled(config) ? ERROR_OPERATION_ABORTED : ERROR_WINHTTP_TIMEOUT;
                break;
            }
            DWORD available = 0;
            if (!phase([&] { return WinHttpQueryDataAvailable(handle, &available) != FALSE; }, handle, true)) {
                result.transportFailed = true; break;
            }
            if (available == 0 && !operationDeadline) break;
            const auto remaining = maximum - result.body.size();
            if (operationDeadline && available > remaining) { result.transportFailed = true; break; }
            // At the inclusive calendar cap, still prove EOF with a bounded read.
            // A valid JSON prefix is never permission to ignore a trailing byte.
            if (operationDeadline && available == 0) {
                char tail = 0;
                DWORD read = 0;
                if (!phase([&] { return WinHttpReadData(handle, &tail, 1, &read) != FALSE; }, handle, true) || read > 1) {
                    result.transportFailed = true; break;
                }
                if (read == 0) break;
                if (remaining == 0) { result.transportFailed = true; break; }
                result.body.push_back(tail);
                continue;
            }
            const auto count = std::min<std::size_t>(available, remaining);
            const auto start = result.body.size();
            result.body.resize(start + count);
            DWORD read = 0;
            if (!phase([&] { return WinHttpReadData(handle, result.body.data() + start,
                    static_cast<DWORD>(count), &read) != FALSE; }, handle, true) || read > count) {
                result.transportFailed = true;
                break;
            }
            result.body.resize(start + read);
            if (read == 0) {
                // Data was advertised; a zero read here cannot prove a complete bounded response.
                if (operationDeadline) result.transportFailed = true;
                break;
            }
        }
        if (!operationDeadline && result.body.size() == maximum) result.transportFailed = true;
    }
    if (!active()) result.transportFailed = true;
    if (cancelled(config)) result.nativeError = ERROR_OPERATION_ABORTED;
    requestOwner.reset();
    connectionOwner.reset();
    sessionOwner.reset();
    if (!active()) result.transportFailed = true;
    if (cancelled(config)) result.nativeError = ERROR_OPERATION_ABORTED;
    return result;
}

template<class Response = HttpResponse, class Config = DesktopHttpConfig,
    class Request = DesktopHttpTransport::UploadRequest>
Response sendUploadRequest(const Config& config, const Request& call) {
    // Own bytes until request() has received the response or closed all native
    // handles, including stack unwinding. Cancellation never releases this early.
    const auto held = call.protectedBody;
    const auto body = call.bodyView();
    if (!body) return {0, {}, true};
    const bool longTransfer = !call.jsonBody ||
        std::string_view(call.path).find("/finalize") != std::string_view::npos;
    return request<Response>(config, utf8ToWide(call.method), utf8ToWide(call.path), *body, call.jsonBody,
                   call.idempotencyKey, call.byteOffset, call.contentSha256, {}, std::chrono::steady_clock::now,
                   65536, {}, false, longTransfer ? 120'000 : 10'000);
}

#endif

template<class Response> DesktopTransportStatus mapResponse(const Response& response) {
    if (response.transportFailed || response.status == 408 || response.status == 429 || response.status >= 500) {
        return DesktopTransportStatus::retryableFailure;
    }
    if (response.status == 401 || response.status == 403) return DesktopTransportStatus::authRequired;
    if (response.status < 200 || response.status >= 300) return DesktopTransportStatus::serverRejected;
    return DesktopTransportStatus::uploaded;
}

template<class Result> void resetUploadStatus(Result& result, DesktopTransportStatus status) noexcept {
    result.status = status;
    result.safeReason.clear();
    result.retryClass.clear();
    result.retryAfterSeconds = 0;
    result.authExpiresAt.reset();
}

template<class Response, class Result> void uploadResponse(const Response& response, Result& result) {
    resetUploadStatus(result, mapResponse(response));
    result.retryAfterSeconds = DesktopHttpTransport::rateLimitPauseSeconds(response.status, response.retryAfter);
    result.authExpiresAt = parseEpochSeconds(response.authExpiresAt);
    // Only these two root codes on a fully received HTTP 400 are permanent.
    // Validate the whole bounded document; never retain title/detail or match a
    // substring/nested/duplicate key as authority.
    if (!response.transportFailed && response.status == 400) {
        const auto fields = UploadJsonReader<typename Result::StringType>(response.body).read();
        if (fields) {
            const auto code = fields->find("code");
            if (code != fields->end() &&
                (code->second == "\"unsupported_recording_source_kind\"" ||
                 code->second == "\"invalid_recording_source_mode\"" ||
                 code->second == "\"recording_duration_exceeded\"")) {
                result.safeReason = code->second.substr(1, code->second.size() - 2);
                result.retryClass = "not_retryable";
            }
        }
    }
}

std::size_t trackIndex(std::string_view role) {
    if (role == "manifest") return 0;
    if (role == "media") return 1;
    return 2;
}

template<class String = std::string>
std::optional<std::array<std::uint64_t, 3>> acceptedBytes(std::string_view json) {
    const auto object = jsonObjectField<String>(json, "accepted_bytes_by_track");
    if (!object) return std::nullopt;
    std::array<std::uint64_t, 3> result{};
    for (const auto role : {std::string_view("manifest"), std::string_view("media"), std::string_view("playback")}) {
        const auto value = jsonNumberField<String>(*object, role);
        result[trackIndex(role)] = value.value_or(0);
    }
    return result;
}

template<class String = std::string>
std::optional<std::array<UploadVector<String, ByteRange>, 3>> missingRanges(std::string_view json) {
    const auto object = jsonObjectField<String>(json, "missing_ranges_by_track");
    if (!object) return std::nullopt;
    std::array<UploadVector<String, ByteRange>, 3> result;
    for (const auto role : {std::string_view("manifest"), std::string_view("media"), std::string_view("playback")}) {
        const auto marker = fieldMarker<String>(role, "\":[");
        const auto markerStart = object->find(marker);
        if (markerStart == std::string_view::npos) continue;
        auto cursor = markerStart + marker.size();
        while (cursor < object->size() && (*object)[cursor] != ']') {
            while (cursor < object->size() && std::isspace(static_cast<unsigned char>((*object)[cursor]))) ++cursor;
            if (cursor < object->size() && (*object)[cursor] == ',') ++cursor;
            while (cursor < object->size() && std::isspace(static_cast<unsigned char>((*object)[cursor]))) ++cursor;
            if (cursor >= object->size() || (*object)[cursor] != '{') return std::nullopt;
            const auto end = object->find('}', cursor + 1);
            if (end == std::string_view::npos) return std::nullopt;
            const auto rangeObject = object->substr(cursor, end - cursor + 1);
            const auto start = jsonNumberField<String>(rangeObject, "start");
            const auto finish = jsonNumberField<String>(rangeObject, "end");
            if (!start || !finish || *finish <= *start) return std::nullopt;
            result[trackIndex(role)].push_back({*start, *finish});
            cursor = end + 1;
        }
        if (cursor >= object->size() || (*object)[cursor] != ']') return std::nullopt;
    }
    return result;
}

template<class String = std::string>
std::optional<String> nestedStringField(std::string_view json, std::string_view objectKey,
                                             std::string_view field) {
    const auto object = jsonObjectField<String>(json, objectKey);
    if (!object) return std::nullopt;
    return jsonStringField<String>(*object, field);
}

// Server statuses are compared the way the macOS client compares them: case and
// surrounding whitespace must not decide whether accepted media is re-uploaded.
template<class String> String normalizedStatus(String value) {
    const auto notSpace = [](unsigned char character) { return std::isspace(character) == 0; };
    const auto first = std::find_if(value.begin(), value.end(), notSpace);
    const auto last = std::find_if(value.rbegin(), value.rend(), notSpace).base();
    if (first >= last) return String{};
    String result(std::string_view(value.data() + (first - value.begin()), static_cast<std::size_t>(last - first)));
    std::transform(result.begin(), result.end(), result.begin(),
                   [](unsigned char character) { return static_cast<char>(std::tolower(character)); });
    return result;
}

template<class String>
std::optional<BasicDesktopRemoteUploadState<String>> decodeSyncStateUsing(
    std::string_view json, std::string_view localRecordingId, const std::atomic<bool>* cancellation = nullptr) {
    // Retain both readers: strict decoded-key views belong to their reader.
    UploadJsonReader<String> rootReader(json, 32, true, cancellation);
    const auto root = rootReader.read();
    if (!root) return std::nullopt;
    const auto object = root->find("meeting");
    if (object == root->end()) return std::nullopt;
    UploadJsonReader<String> meetingReader(object->second, 32, true, cancellation);
    const auto meeting = meetingReader.read();
    if (!meeting) return std::nullopt;
    const auto meetingString = [&](std::string_view key) -> std::optional<String> {
        const auto field = meeting->find(key);
        if (field == meeting->end()) return std::nullopt;
        String value;
        if (!json_detail::decodeString(field->second, kMaxJsonResponseBytes, false, [&](char byte) {
            if ((value.size() & 4095) == 0) json_detail::checkCancellation(cancellation);
            value += byte;
        })) return std::nullopt;
        return value;
    };
    const auto meetingId = meetingString("meeting_id");
    if (!meetingId || !isSafeIdentifier(*meetingId)) return std::nullopt;
    BasicDesktopRemoteUploadState<String> result;
    result.meetingId = *meetingId;
    result.truth.localRecordingId.assign(localRecordingId.data(), localRecordingId.size());
    result.truth.meetingExists = true;
    result.truth.meetingId = *meetingId;
    const auto accessField = meeting->find("access_state");
    if (accessField != meeting->end() && accessField->second != "null") {
        String access;
        bool bounded = true;
        // Each of 64 safe ASCII bytes may be represented by a six-byte JSON escape.
        if (!json_detail::decodeString(accessField->second, 64 * 6 + 2, false, [&](char byte) {
            json_detail::checkCancellation(cancellation);
            if (access.size() < 64) access += byte;
            else bounded = false;
        }) || !bounded || !DesktopUploadQueueService::validAccessState(access)) return std::nullopt;
        result.truth.accessState = std::move(access);
    }
    if (const auto session = jsonObjectField<String>(json, "upload_session")) {
        if (const auto id = jsonStringField<String>(*session, "session_id")) {
            if (!isSafeIdentifier(*id)) return std::nullopt;
            result.sessionId = *id;
            result.truth.uploadSessionExists = true;
        }
        if (const auto status = jsonStringField<String>(*session, "status")) result.sessionStatus = *status;
        if (const auto accepted = acceptedBytes<String>(*session)) result.truth.acceptedBytes = *accepted;
    }
    // The server's own fingerprint: which revision it accepted, which session
    // carries it and how far the meeting and its processing have come. macOS
    // keeps the same values in its queue row.
    if (const auto revision = jsonObjectField<String>(json, "media_revision")) {
        if (const auto id = jsonStringField<String>(*revision, "media_revision_id"))
            result.truth.mediaRevisionId = *id;
        // The revision status is a lifecycle state of its own; it is kept as the
        // server names it and never guessed from the upload session.
        if (const auto status = jsonStringField<String>(*revision, "status"))
            result.truth.mediaRevisionStatus = normalizedStatus(*status);
    }
    if (result.truth.uploadSessionExists) result.truth.uploadSessionId = result.sessionId;
    const auto meetingStatus = meetingString("status");
    if (meetingStatus) result.truth.serverStatus = normalizedStatus(*meetingStatus);
    if (const auto processing = jsonObjectField<String>(json, "processing")) {
        if (const auto status = jsonStringField<String>(*processing, "status"))
            result.truth.processingStatus = normalizedStatus(*status);
    }
    const auto boundedState = [&](std::string_view raw) -> std::optional<String> {
        if (raw == "null") return std::nullopt;
        String value;
        bool bounded = true;
        if (!json_detail::decodeString(raw, 64 * 6 + 2, false, [&](char byte) {
            json_detail::checkCancellation(cancellation);
            if (value.size() < 64) value += byte;
            else bounded = false;
        }) || !bounded) return std::nullopt;
        auto normalized = normalizedStatus(value);
        if (normalized.empty()) return std::nullopt;
        return normalized;
    };
    const auto reviewField = root->find("review");
    if (reviewField != root->end() && reviewField->second != "null") {
        UploadJsonReader<String> reviewReader(reviewField->second, 32, true, cancellation);
        if (const auto review = reviewReader.read()) {
            const auto summaryField = review->find("summary_status");
            if (summaryField != review->end()) result.truth.summaryStatus = boundedState(summaryField->second);
        }
    }
    const auto deletionField = meeting->find("deletion_state");
    if (deletionField != meeting->end()) result.truth.deletionState = boundedState(deletionField->second);
    const auto conflictState = nestedStringField<String>(json, "conflict", "state");
    if (!conflictState) return std::nullopt;
    // The server owns the retry classification. The Windows port records it and
    // lets the scheduler act on it instead of retrying every conflict blindly.
    if (const auto custody = jsonObjectField<String>(json, "custody")) {
        if (const auto retryClass = jsonStringField<String>(*custody, "retry_class"))
            result.retryClass = normalizedStatus(*retryClass);
    }
    // The server drops terminal upload sessions from its active selection, so a
    // finalize whose response was lost comes back as no session at all. The
    // meeting status is then the only server-owned evidence that this revision
    // was already accepted. Without it the client creates a second session for
    // an immutable revision, gets media_revision_immutable and burns its retry
    // budget instead of moving the item to uploaded. The accepted statuses are
    // the same ones the macOS client treats as finalized.
    const bool meetingFinalized = meetingStatus.has_value() &&
        (normalizedStatus(*meetingStatus) == "ingested_pending_processing" ||
         normalizedStatus(*meetingStatus) == "degraded");
    const bool finalized = meetingFinalized ||
        (result.truth.uploadSessionExists &&
         (normalizedStatus(result.sessionStatus) == "finalized" ||
          normalizedStatus(result.sessionStatus) == "degraded"));
    // Processing is a separate lifecycle: a lost finalize response must not
    // turn already accepted media back into an upload retry.
    const bool processingOnly = *conflictState == "processing_failed" || *conflictState == "processing_blocked";
    const bool uploadConflict = *conflictState == "none" || *conflictState == "upload_session_expired";
    result.needsNewUploadSession = uploadConflict && !finalized &&
        (*conflictState == "upload_session_expired" || result.sessionStatus == "expired");
    result.blockedByConflict = *conflictState != "none" &&
        !result.needsNewUploadSession && !(processingOnly && finalized);
    result.truth.finalized = finalized && !result.blockedByConflict;
    return result;
}

CalendarMatchReceipt decodeCalendarMatchReceiptEvidence(
    const DesktopHttpTransport::ProtectedUploadResponse& response, std::string_view recordingId, std::string_view revisionId,
    std::string_view attemptId, CalendarMatchIntent intent, std::string_view knownMeetingId,
    const std::atomic<bool>* cancellation, std::optional<CustodyString>* serverRevision) {
    using State = CalendarMatchReceiptState;
    using Reader = UploadJsonReader<CustodyString>;
    const std::string_view expectedOutcome = intent == CalendarMatchIntent::userSelected ? "matched_user" :
        intent == CalendarMatchIntent::userDeclined ? "declined_by_user" : "";
    if (response.transportFailed || response.nativeError || (response.status != 200 && response.status != 404) ||
        !DesktopApiClient::accountId(recordingId) || !isSafeIdentifier(revisionId) ||
        !DesktopApiClient::accountId(attemptId) || expectedOutcome.empty() ||
        (!knownMeetingId.empty() && !DesktopApiClient::accountId(knownMeetingId))) return {};

    const auto raw = [](const Reader::Fields& fields, std::string_view key) -> std::string_view {
        const auto it = fields.find(key);
        return it != fields.end() ? it->second : std::string_view{};
    };
    const auto value = [&](const Reader::Fields& fields, std::string_view key) {
        CustodyString result;
        if (!json_detail::decodeString(raw(fields, key), 300 * 6 + 2, false,
                [&](char byte) { result += byte; }) || result.size() > 300) return CustodyString{};
        return result;
    };
    try {
        json_detail::checkCancellation(cancellation);
        Reader rootReader(response.body, 32, true, cancellation);
        const auto root = rootReader.read();
        if (!root) return {};
        if (response.status == 404) {
            if (value(*root, "code") != "recording_not_found") return {};
            json_detail::checkCancellation(cancellation);
            return {State::recordingNotFound, {}};
        }
        if (std::string_view(value(*root, "local_recording_id")) != recordingId ||
            std::string_view(value(*root, "local_media_revision_id")) != revisionId) return {};

        Reader meetingReader(raw(*root, "meeting"), 32, true, cancellation);
        Reader revisionReader(raw(*root, "media_revision"), 32, true, cancellation);
        Reader conflictReader(raw(*root, "conflict"), 32, true, cancellation);
        Reader receiptReader(raw(*root, "calendar_match_receipt"), 32, true, cancellation);
        const auto meeting = meetingReader.read(), revision = revisionReader.read(),
            conflict = conflictReader.read(), receipt = receiptReader.read();
        if (!meeting || !revision || !conflict || !receipt || value(*meeting, "access_state") != "owner" ||
            value(*meeting, "deletion_state") != "none" ||
            std::string_view(value(*revision, "local_media_revision_id")) != revisionId ||
            std::string_view(value(*receipt, "attempt_id")) != attemptId ||
            std::string_view(value(*receipt, "state")) != expectedOutcome) return {};

        const auto revisionStatus = value(*revision, "status");
        if (revisionStatus != "pending_upload" && revisionStatus != "uploading" && revisionStatus != "accepted" &&
            revisionStatus != "blocked" && revisionStatus != "superseded") return {};
        const auto conflictState = value(*conflict, "state");
        if (conflictState == "dependency_unavailable") {
            const auto reason = value(*conflict, "reason");
            if (reason != "sync_state_dependency_unavailable" && reason != "upload_session_unavailable") return {};
        } else if (conflictState != "none" && conflictState != "upload_session_expired" &&
            conflictState != "processing_failed" && conflictState != "processing_blocked") return {};

        auto meetingId = value(*meeting, "meeting_id");
        if (!DesktopApiClient::accountId(meetingId) ||
            (!knownMeetingId.empty() && std::string_view(meetingId) != knownMeetingId)) return {};
        if (serverRevision) {
            auto candidate = value(*revision, "media_revision_id");
            if (DesktopApiClient::accountId(candidate)) serverRevision->emplace(std::move(candidate));
        }
        json_detail::checkCancellation(cancellation);
        return {State::proved, std::move(meetingId)};
    } catch (const json_detail::ParseCancelled&) {
        return {};
    } catch (const std::bad_alloc&) {
        return {};
    }
}

// UTC-only server instants. Keep submillisecond precision at inclusive gates;
// no locale/time-zone/OS calendar conversion or floating-point rounding.
std::optional<std::array<std::uint64_t, 2>> localCacheInstant(std::string_view text) {
    if (text.size() < 20 || text.size() > 35 || text[4] != '-' || text[7] != '-' || text[10] != 'T' ||
        text[13] != ':' || text[16] != ':') return std::nullopt;
    const auto number = [&](std::size_t at, std::size_t count) -> unsigned {
        unsigned result = 0;
        for (std::size_t i = at; i < at + count; ++i) {
            if (text[i] < '0' || text[i] > '9') return 10000;
            result = result * 10 + static_cast<unsigned>(text[i] - '0');
        }
        return result;
    };
    const auto year = number(0, 4), month = number(5, 2), day = number(8, 2);
    const auto hour = number(11, 2), minute = number(14, 2), second = number(17, 2);
    constexpr std::array<unsigned, 12> days{31,28,31,30,31,30,31,31,30,31,30,31};
    const auto leap = [](unsigned y) { return y % 4 == 0 && (y % 100 != 0 || y % 400 == 0); };
    if (year < 1970 || year > 9999 || month < 1 || month > 12 || !day ||
        day > days[month-1] + (month == 2 && leap(year) ? 1U : 0U) || hour > 23 || minute > 59 || second > 59) return std::nullopt;
    std::size_t at = 19; std::uint64_t nanos = 0;
    if (text[at] == '.') {
        const auto start = ++at;
        while (at < text.size() && text[at] >= '0' && text[at] <= '9') {
            if (at - start == 9) return std::nullopt;
            nanos = nanos * 10 + static_cast<unsigned>(text[at++] - '0');
        }
        if (at == start) return std::nullopt;
        for (auto count = at - start; count < 9; ++count) nanos *= 10;
    }
    if (text.substr(at) != "Z" && text.substr(at) != "+00:00") return std::nullopt;
    const auto beforeYear = [](std::uint64_t y) { --y; return 365*y + y/4 - y/100 + y/400; };
    auto elapsedDays = beforeYear(year) - beforeYear(1970) + day - 1;
    for (unsigned m = 1; m < month; ++m) elapsedDays += days[m-1] + (m == 2 && leap(year) ? 1U : 0U);
    return std::array<std::uint64_t, 2>{elapsedDays*86400 + hour*3600 + minute*60 + second, nanos};
}

bool localCacheNoStore(std::string_view header) {
    if (header.empty() || header.size() > 256) return false;
    if (std::any_of(header.begin(), header.end(), [](unsigned char c) { return c < 0x20 || c > 0x7e; })) return false;
    while (!header.empty()) {
        const auto end = header.find(',');
        auto part = header.substr(0, end);
        while (!part.empty() && part.front() == ' ') part.remove_prefix(1);
        while (!part.empty() && part.back() == ' ') part.remove_suffix(1);
        if (part.size() == 8 && std::equal(part.begin(), part.end(), "no-store",
            [](unsigned char a, unsigned char b) { return std::tolower(a) == b; })) return true;
        if (end == std::string_view::npos) break;
        header.remove_prefix(end + 1);
    }
    return false;
}

} // namespace

LocalCacheServerProof DesktopHttpTransport::localCacheProof(const ProtectedDesktopHttpConfig& config,
    const LocalCacheProofQuery& query, std::chrono::steady_clock::time_point deadline,
    const ProtectedCalendarReceiptGet& get, const std::function<std::uint64_t()>& utcNowMs) {
    using Clock = std::chrono::steady_clock;
    using Reader = UploadJsonReader<CustodyString>;
    deadline = std::min(deadline, Clock::now() + std::chrono::seconds(5));
    const auto active = [&] { return config.cancellation && !cancelled(config) && Clock::now() < deadline; };
    if (!active() || !protectedCalendarScopeMatches(config, query.origin, query.userId, query.workspaceId, query.deviceId) ||
        !isSafeIdentifier(query.recordingId) || !isSafeIdentifier(query.revisionId) || !DesktopApiClient::accountId(query.meetingId) ||
        query.revisionId.size() != query.recordingId.size() + 9 ||
        query.revisionId.substr(0, query.recordingId.size()) != query.recordingId ||
        query.revisionId.substr(query.recordingId.size()) != "--initial") return {};
    try {
        auto scoped = config;
        scoped.scopedAccount = BasicDeletionScope<CustodyString>{CustodyString(query.userId), CustodyString(query.workspaceId)};
        LocalCacheServerProof result;
        result.evidence_.emplace(LocalCacheServerProof::Evidence{{CustodyString(query.origin), CustodyString(query.userId),
            CustodyString(query.workspaceId), CustodyString(query.deviceId), CustodyString(query.recordingId),
            CustodyString(query.revisionId), CustodyString(query.meetingId)}, {}, {}, sha256Digest(scoped.sessionToken),
            scoped.cancellation, 0, {}, {}});
        auto& evidence = *result.evidence_;
        ProtectedUploadRequest call{"GET", "/api/v1/desktop/recordings/", ""};
        call.path += query.recordingId; call.path += "/sync-state?local_media_revision_id="; call.path += query.revisionId;
        const auto response = [&]() -> ProtectedUploadResponse {
            if (get) return get(scoped, call, deadline);
#ifdef _WIN32
            return request<ProtectedUploadResponse>(scoped, L"GET", utf8ToWide(call.path), {}, true,
                {}, {}, {}, deadline, Clock::now, 65536, {}, true);
#else
            return {0, {}, true};
#endif
        }();
        if (!active() || response.transportFailed || response.nativeError || response.status != 200 ||
            response.body.size() > 65536 || !localCacheNoStore(response.cacheControl)) return {};
        const auto fetchedAt = Clock::now();
        const auto fetchedMs = utcNowMs ? utcNowMs() : static_cast<std::uint64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count());
        const auto token = scoped.cancellation.get();
        const auto raw = [](const Reader::Fields& fields, std::string_view key) -> std::string_view {
            const auto it = fields.find(key); return it == fields.end() ? std::string_view{} : it->second;
        };
        const auto value = [&](const Reader::Fields& fields, std::string_view key) {
            CustodyString result;
            if (!json_detail::decodeString(raw(fields, key), 300*6+2, false,
                [&](char c) { result += c; }) || result.size() > 300) return CustodyString{};
            return result;
        };
        Reader rootReader(response.body, 32, true, token); const auto root = rootReader.read(); if (!root) return {};
        if (value(*root, "local_recording_id") != evidence.scope[4] || value(*root, "local_media_revision_id") != evidence.scope[5]) return {};
        Reader meetingReader(raw(*root, "meeting"), 32, true, token), conflictReader(raw(*root, "conflict"), 32, true, token),
            playbackReader(raw(*root, "playback"), 32, true, token), finalizedReader(raw(*root, "finalized_upload"), 32, true, token);
        const auto meeting = meetingReader.read(), conflict = conflictReader.read(), playback = playbackReader.read(), finalized = finalizedReader.read();
        if (!meeting || !conflict || !playback || !finalized) return {};
        Reader retentionReader(raw(*meeting, "retention"), 32, true, token); const auto retention = retentionReader.read();
        if (!retention || value(*meeting, "meeting_id") != evidence.scope[6] || value(*meeting, "access_state") != "owner" ||
            value(*meeting, "deletion_state") != "none" || value(*conflict, "state") != "none" ||
            value(*playback, "state") != "available" || raw(*playback, "can_play") != "true" ||
            value(*playback, "reason_code") != "canonical_ready" || raw(*playback, "object_verified") != "true" ||
            value(*playback, "local_media_revision_id") != evidence.scope[5] ||
            value(*finalized, "local_media_revision_id") != evidence.scope[5] || value(*finalized, "status") != "finalized" ||
            raw(*finalized, "archive_audio") != "true" || !DesktopApiClient::accountId(value(*finalized, "session_id")) ||
            value(*retention, "policy_state") != "active") return {};
        const auto revision = value(*playback, "media_revision_id");
        if (!DesktopApiClient::accountId(revision) || revision != value(*finalized, "media_revision_id")) return {};
        const std::array<CustodyString, 3> textTimes{value(*playback, "verified_at"), value(*finalized, "finalized_at"), value(*retention, "delete_after")};
        std::array<std::array<std::uint64_t, 2>, 3> times{};
        for (std::size_t i = 0; i < times.size(); ++i) {
            const auto parsed = localCacheInstant(textTimes[i]); if (!parsed) return {}; times[i] = *parsed;
        }
        evidence.serverRevision = revision; evidence.finalizedSession = value(*finalized, "session_id");
        evidence.fetchedAtMs = fetchedMs; evidence.fetchedAt = fetchedAt; evidence.times = times;
        if (!active()) return {};
        return result;
    } catch (...) { return {}; }
}

std::string_view DesktopHttpTransport::localCacheProofEligibility(const ProtectedDesktopHttpConfig& config,
    const LocalCacheProofQuery& query, const LocalCacheServerProof& proof, std::uint64_t nowMs) {
    if (!proof.evidence_) return "proof_missing";
    const auto& e = *proof.evidence_;
    if (!config.cancellation || cancelled(config) || config.cancellation != e.cancellation ||
        !protectedCalendarScopeMatches(config, query.origin, query.userId, query.workspaceId, query.deviceId)) return "account_scope_mismatch";
    const std::array<std::string_view, 7> scope{query.origin, query.userId, query.workspaceId, query.deviceId, query.recordingId, query.revisionId, query.meetingId};
    for (std::size_t i = 0; i < scope.size(); ++i) if (std::string_view(e.scope[i]) != scope[i]) return "account_scope_mismatch";
    try { if (e.sessionDigest != sha256Digest(config.sessionToken)) return "account_scope_mismatch"; }
    catch (...) { return "dependency_unavailable"; }
    if (nowMs < 604'800'000 || nowMs / 1000 > 253'402'300'799ULL - 2'592'000 ||
        std::chrono::steady_clock::now() - e.fetchedAt > std::chrono::seconds(120)) return "proof_stale";
    const std::array<std::uint64_t, 2> now{nowMs / 1000, (nowMs % 1000) * 1'000'000};
    const auto shifted = [&](std::int64_t seconds) { return std::array<std::uint64_t, 2>{
        static_cast<std::uint64_t>(static_cast<std::int64_t>(now[0]) + seconds), now[1]}; };
    const std::array<std::uint64_t, 2> fetched{e.fetchedAtMs / 1000, (e.fetchedAtMs % 1000) * 1'000'000};
    if (fetched < shifted(-120) || fetched > shifted(60)) return "proof_stale";
    if (e.times[0] < shifted(-120) || e.times[0] > shifted(60)) return "verification_stale";
    if (e.times[1] > shifted(-604800)) return "grace_not_elapsed";
    if (e.times[2] < shifted(2592000)) return "retention_too_close";
    return "potentially_eligible";
}

CalendarMatchReceipt DesktopHttpTransport::decodeCalendarMatchReceipt(
    const ProtectedUploadResponse& response, std::string_view recordingId, std::string_view revisionId,
    std::string_view attemptId, CalendarMatchIntent intent, std::string_view knownMeetingId,
    const std::atomic<bool>* cancellation) {
    return decodeCalendarMatchReceiptEvidence(response, recordingId, revisionId, attemptId,
        intent, knownMeetingId, cancellation, nullptr);
}

CalendarMatchReceipt DesktopHttpTransport::calendarMatchReceipt(
    const ProtectedDesktopHttpConfig& config, const CalendarMatchReceiptQuery& query,
    std::chrono::steady_clock::time_point deadline, const ProtectedCalendarReceiptGet& get) {
    using Clock = std::chrono::steady_clock;
    deadline = std::min(deadline, Clock::now() + std::chrono::seconds(15));
    const auto active = [&] { return config.cancellation && !cancelled(config) && Clock::now() < deadline; };
    const auto uuid = DesktopApiClient::accountId;
    if (!active() || !protectedCalendarScopeMatches(config, query.origin, query.userId, query.workspaceId, query.deviceId) ||
        !uuid(query.recordingId) || !uuid(query.attemptId) ||
        (!query.knownMeetingId.empty() && !uuid(query.knownMeetingId)) ||
        (query.intent != CalendarMatchIntent::userSelected && query.intent != CalendarMatchIntent::userDeclined) ||
        query.revisionId.empty() || query.revisionId.size() > 300 ||
        query.revisionId.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_") != std::string_view::npos) return {};

    try {
        auto scoped = config;
        scoped.scopedAccount = BasicDeletionScope<CustodyString>{
            CustodyString(query.userId), CustodyString(query.workspaceId)};
        ProtectedUploadRequest call{"GET", "/api/v1/desktop/recordings/", ""};
        call.path += query.recordingId;
        call.path += "/sync-state?local_media_revision_id=";
        call.path += query.revisionId;
        call.path += "&include_calendar_match_receipt=true";
        if (!active()) return {};
        const auto response = [&]() -> ProtectedUploadResponse {
            if (get) return get(scoped, call, deadline);
#ifdef _WIN32
            return request<ProtectedUploadResponse>(scoped, L"GET", utf8ToWide(call.path), {}, true,
                {}, {}, {}, deadline, Clock::now, kMaxJsonResponseBytes);
#else
            return {0, {}, true};
#endif
        }();
        if (!active()) return {};
        std::optional<CustodyString> serverRevision;
        auto receipt = decodeCalendarMatchReceiptEvidence(response, query.recordingId, query.revisionId,
            query.attemptId, query.intent, query.knownMeetingId, scoped.cancellation.get(), &serverRevision);
        if (receipt.state == CalendarMatchReceiptState::proved && receipt.meetingId) {
            receipt.proof_.emplace(CalendarMatchReceipt::Proof{CustodyString(query.origin), CustodyString(query.userId),
                CustodyString(query.workspaceId), CustodyString(query.deviceId), CustodyString(query.recordingId),
                CustodyString(query.revisionId), CustodyString(query.attemptId), *receipt.meetingId, query.intent,
                sha256Digest(scoped.sessionToken), std::move(serverRevision)});
        }
        if (!active()) return {};
        return receipt;
    } catch (...) {
        return {};
    }
}

bool DesktopHttpTransport::calendarUploadScopeMatches(
    const ProtectedDesktopHttpConfig& config, const CalendarMatchReceiptQuery& expected, const CalendarMatchReceipt& receipt) {
    if (receipt.provedServerMediaRevisionId().empty()) return false;
    const auto& proof = *receipt.proof_;
    if (expected.origin != proof.origin || expected.userId != proof.userId ||
        expected.workspaceId != proof.workspaceId || expected.deviceId != proof.deviceId ||
        expected.recordingId != proof.recordingId || expected.revisionId != proof.revisionId ||
        expected.attemptId != proof.attemptId || expected.intent != proof.intent ||
        expected.knownMeetingId != proof.meetingId) return false;
    const std::string_view localRevision = proof.revisionId;
    return localRevision.substr(0, proof.recordingId.size()) == proof.recordingId &&
        localRevision.substr(proof.recordingId.size()) == "--initial" &&
        protectedCalendarScopeMatches(config, proof.origin, proof.userId, proof.workspaceId, proof.deviceId) &&
        sha256Digest(config.sessionToken) == proof.sessionDigest;
}

bool DesktopHttpTransport::verifyCalendarUploadSession(
    const ProtectedDesktopHttpConfig& config, const CalendarMatchReceiptQuery& expected,
    const CalendarMatchReceipt& receipt, std::string_view sessionId,
    const std::array<std::uint64_t, 3>& expectedTrackSizes, std::chrono::steady_clock::time_point deadline,
    const ProtectedCalendarReceiptGet& get) {
    using Clock = std::chrono::steady_clock;
    using Reader = UploadJsonReader<CustodyString>;
    deadline = std::min(deadline, Clock::now() + std::chrono::seconds(15));
    const auto active = [&] { return config.cancellation && !cancelled(config) && Clock::now() < deadline; };
    try {
        if (!active() || !DesktopApiClient::accountId(sessionId) ||
            std::any_of(expectedTrackSizes.begin(), expectedTrackSizes.end(), [](auto bytes) { return bytes == 0; }) ||
            !calendarUploadScopeMatches(config, expected, receipt)) return false;
        const auto& proof = *receipt.proof_;
        const auto revisionId = receipt.provedServerMediaRevisionId();
        auto scoped = config;
        scoped.scopedAccount = BasicDeletionScope<CustodyString>{proof.userId, proof.workspaceId};
        ProtectedUploadRequest call{"GET", "/api/v1/desktop/meetings/", ""};
        call.path += proof.meetingId;
        call.path += "/upload-sessions/";
        call.path += sessionId;
        call.path += "?expected_media_revision_id=";
        call.path += revisionId;
        if (!active()) return false;
        const auto response = [&]() -> ProtectedUploadResponse {
            if (get) return get(scoped, call, deadline);
#ifdef _WIN32
            return request<ProtectedUploadResponse>(scoped, L"GET", utf8ToWide(call.path), {}, true,
                {}, {}, {}, deadline, Clock::now, kCalendarUploadSessionProofBytes);
#else
            return {0, {}, true};
#endif
        }();
        if (!active() || response.transportFailed || response.nativeError || response.status != 200 ||
            response.body.size() > kCalendarUploadSessionProofBytes) return false;
        const auto cancellation = scoped.cancellation.get();
        Reader rootReader(response.body, 32, true, cancellation);
        const auto root = rootReader.read();
        if (!root || root->size() != 7 ||
            accountField(*root, "session_id") != sessionId ||
            accountField(*root, "meeting_id") != std::string_view(proof.meetingId) ||
            accountField(*root, "media_revision_id") != revisionId) return false;
        const auto status = root->find("status");
        const auto tracks = root->find("expected_tracks");
        const auto sizes = root->find("expected_track_sizes");
        const auto expires = root->find("expires_at");
        if (status == root->end() || (status->second != "\"pending\"" && status->second != "\"uploading\"") ||
            tracks == root->end() || sizes == root->end() || expires == root->end()) return false;
        // The server checks expiry in its proof query. Validate the wire field,
        // without using this machine's wall clock as a second authority.
        const auto expiryField = expires->second;
        if (expiryField.size() < 2 || expiryField.front() != '"' || expiryField.back() != '"' ||
            !DesktopApiClient::validCalendarServerInstant(expiryField.substr(1, expiryField.size() - 2))) return false;
        const auto roles = Reader(tracks->second, 32, true, cancellation).readArray();
        Reader sizeReader(sizes->second, 32, true, cancellation);
        const auto byteSizes = sizeReader.read();
        if (!roles || roles->size() != kV5WireRoles.size() || !byteSizes || byteSizes->size() != kV5WireRoles.size()) return false;
        for (std::size_t i = 0; i < kV5WireRoles.size(); ++i) {
            const auto role = kV5WireRoles[i];
            if (std::count_if(roles->begin(), roles->end(), [&](auto token) {
                    return token.size() == role.size() + 2 && token.front() == '"' &&
                        token.back() == '"' && token.substr(1, role.size()) == role;
                }) != 1) return false;
            const auto size = byteSizes->find(role);
            if (size == byteSizes->end()) return false;
            const auto* end = size->second.data() + size->second.size();
            std::uint64_t bytes = 0;
            const auto parsed = std::from_chars(size->second.data(), end, bytes);
            if (parsed.ec != std::errc{} || parsed.ptr != end || bytes != expectedTrackSizes[i]) return false;
        }
        return active();
    } catch (...) {
        return false;
    }
}

std::optional<CustodyString> DesktopHttpTransport::admitCalendarUploadSession(
    const ProtectedDesktopHttpConfig& config, const CalendarMatchReceiptQuery& expected,
    const CalendarMatchReceipt& receipt, const std::array<std::uint64_t, 3>& expectedTrackSizes,
    std::chrono::steady_clock::time_point deadline, const ProtectedCalendarReceiptGet& wire) {
    using Clock = std::chrono::steady_clock;
    deadline = std::min(deadline, Clock::now() + std::chrono::seconds(15));
    const auto active = [&] { return config.cancellation && !cancelled(config) && Clock::now() < deadline; };
    try {
        if (!active() || std::any_of(expectedTrackSizes.begin(), expectedTrackSizes.end(), [](auto bytes) { return bytes == 0; }) ||
            !calendarUploadScopeMatches(config, expected, receipt)) return {};
        const auto& proof = *receipt.proof_;
        const auto revisionId = receipt.provedServerMediaRevisionId();
        auto scoped = config;
        scoped.scopedAccount = BasicDeletionScope<CustodyString>{proof.userId, proof.workspaceId};
        ProtectedUploadRequest call{"POST", "/api/v1/desktop/meetings/", R"({"expected_media_revision_id":")"};
        call.path += proof.meetingId;
        call.path += "/upload-sessions";
        call.idempotencyKey = DesktopApiClient::idempotencyKey<CustodyString>("calendar-upload-session",
            proof.recordingId, proof.attemptId);
        if (call.idempotencyKey.empty()) return {};
        call.body += revisionId;
        call.body += R"(","calendar_match_attempt_id":")";
        call.body += proof.attemptId;
        call.body += R"(","expected_tracks":["manifest","media","playback"],"expected_track_sizes":{)";
        for (std::size_t i = 0; i < kV5WireRoles.size(); ++i) {
            if (i) call.body += ',';
            call.body += '"'; call.body += kV5WireRoles[i]; call.body += "\":";
            appendNumber(call.body, expectedTrackSizes[i]);
        }
        call.body += "}}";
        if (!active()) return {};
        const auto response = [&]() -> ProtectedUploadResponse {
            if (wire) return wire(scoped, call, deadline);
#ifdef _WIN32
            return request<ProtectedUploadResponse>(scoped, L"POST", utf8ToWide(call.path), call.body, true,
                call.idempotencyKey, {}, {}, deadline, Clock::now, kCalendarUploadSessionProofBytes);
#else
            return {0, {}, true};
#endif
        }();
        if (!active() || response.transportFailed || response.nativeError || response.status != 200 ||
            response.body.size() > kCalendarUploadSessionProofBytes) return {};
        UploadJsonReader<CustodyString> reader(response.body, 32, true, scoped.cancellation.get());
        const auto root = reader.read();
        if (!root || accountField(*root, "meeting_id") != expected.knownMeetingId ||
            accountField(*root, "media_revision_id") != revisionId) return {};
        const auto candidate = accountField(*root, "session_id");
        if (!candidate || !verifyCalendarUploadSession(scoped, expected, receipt, *candidate, expectedTrackSizes, deadline, wire)) return {};
        return CustodyString(*candidate);
    } catch (...) {
        return {};
    }
}

CalendarMatchReceipt DesktopHttpTransport::replayCalendarMeeting(
    const ProtectedDesktopHttpConfig& config, const CalendarMatchReceiptQuery& query,
    const CalendarMatchReplay& replay, std::chrono::steady_clock::time_point deadline,
    const ProtectedCalendarReceiptGet& wire) {
    using Clock = std::chrono::steady_clock;
    using State = CalendarMatchReceiptState;
    deadline = std::min(deadline, Clock::now() + std::chrono::seconds(15));
    const auto active = [&] { return config.cancellation && !cancelled(config) && Clock::now() < deadline; };
    if (!active() || query.revisionId.substr(0, query.recordingId.size()) != query.recordingId ||
        query.revisionId.substr(query.recordingId.size()) != "--initial" || replay.attemptId != query.attemptId ||
        !replay.expiresAtMs || replay.body.empty() || replay.body.size() > calendarMatchReplayBodyLimit) return {};
    try {
        UploadJsonReader<CustodyString> reader(replay.body, 32, true, config.cancellation.get());
        const auto body = reader.read();
        if (!body || accountField(*body, "local_recording_id") != query.recordingId ||
            accountField(*body, "calendar_match_attempt_id") != query.attemptId) return {};
        const auto revision = body->find("local_media_revision_id");
        if (revision == body->end() || revision->second.size() != query.revisionId.size() + 2 ||
            revision->second.front() != '"' || revision->second.back() != '"' ||
            revision->second.substr(1, query.revisionId.size()) != query.revisionId) return {};
        if (replay.idempotencyKey != DesktopApiClient::idempotencyKey<CustodyString>(
                "calendar-meeting", query.recordingId, query.attemptId)) return {};
        auto receipt = calendarMatchReceipt(config, query, deadline, wire);
        if (receipt.state == State::proved) return active() ? std::move(receipt) : CalendarMatchReceipt{};
        if (receipt.state != State::recordingNotFound || !query.knownMeetingId.empty() || !active() ||
            !calendarAttemptUnexpired(replay.expiresAtMs)) return {};

        auto scoped = config; // The exact absence above validated the same account, origin and session device.
        scoped.scopedAccount = BasicDeletionScope<CustodyString>{
            CustodyString(query.userId), CustodyString(query.workspaceId)};
        const ProtectedUploadRequest call{"POST", "/api/v1/desktop/meetings/with-calendar-context",
            replay.body, true, replay.idempotencyKey};
        if (!active() || !calendarAttemptUnexpired(replay.expiresAtMs)) return {};
        try {
            if (wire) (void)wire(scoped, call, deadline);
#ifdef _WIN32
            else (void)request<ProtectedUploadResponse>(scoped, L"POST", utf8ToWide(call.path), call.body, true,
                call.idempotencyKey, {}, {}, deadline, Clock::now, kMaxJsonResponseBytes, replay.expiresAtMs);
#endif
        } catch (...) {} // The server may have accepted it before the response was lost.
        receipt = calendarMatchReceipt(config, query, deadline, wire);
        return receipt.state == State::proved && active() ? std::move(receipt) : CalendarMatchReceipt{};
    } catch (...) {
        return {};
    }
}

std::optional<DesktopRemoteUploadState> DesktopHttpTransport::decodeSyncState(
    std::string_view json, std::string_view localRecordingId) {
    return decodeSyncStateUsing<std::string>(json, localRecordingId);
}

namespace {

template<class Response> bool isUnknownRecording(const Response& response) {
    if (response.status != 404) return false;
    const auto code = jsonStringField<typename Response::StringType>(response.body, "code");
    return code && *code == "recording_not_found";
}

template<class Config, class Send, class String, class Result>
DesktopTransportStatus uploadFile(const Config& config, const Send& send,
                                  const BasicLocalTrack<String>& track, std::string_view sessionId,
                                  const UploadVector<String, ByteRange>& ranges,
                                  std::array<std::uint64_t, 3>* accepted, Result& result) {
    const auto finish = [&result](DesktopTransportStatus status) noexcept {
        resetUploadStatus(result, status);
        return status;
    };
    try {
        std::optional<std::ifstream> input;
#ifdef _WIN32
        if (!track.stream)
#endif
        {
            if constexpr (std::is_same_v<String, CustodyString>) {
                return finish(DesktopTransportStatus::invalidPackage);
            } else {
                input.emplace(track.path, std::ios::binary);
                if (!*input || !isSha256(track.sha256) || sha256File(track.path) != track.sha256)
                    return finish(DesktopTransportStatus::invalidPackage);
            }
        }
        const auto partSize = std::clamp(config.partSizeBytes, std::size_t(64 * 1024), kMaxPartBytes);
        for (const auto range : ranges) {
            if (range.end <= range.start || range.end > track.bytes)
                return finish(DesktopTransportStatus::serverRejected);
            for (std::uint64_t offset = range.start; offset < range.end;) {
                if (cancelled(config)) return finish(DesktopTransportStatus::retryableFailure);
                const auto partNumber = offset / partSize;
                const auto nextBoundary = (partNumber + 1) * partSize;
                const auto chunkEnd = std::min<std::uint64_t>(range.end, nextBoundary);
                const auto length = static_cast<std::size_t>(chunkEnd - offset);
                String path("/api/v1/upload-sessions/");
                path.append(sessionId.data(), sessionId.size()); path += "/tracks/";
                path += track.role; path += "/parts/"; appendNumber(path, partNumber);
                typename DesktopHttpTransport::BasicUploadRequest<String> call{"PUT", path, "", false, {}, offset};
#ifdef _WIN32
                if (track.stream) {
                    auto bytes = std::allocate_shared<CustodyBytes>(CustodyAllocator<CustodyBytes>{}, length);
                    LARGE_INTEGER at{}; at.QuadPart = static_cast<LONGLONG>(offset);
                    if (cancelled(config) || FAILED(track.stream->Seek(at, STREAM_SEEK_SET, nullptr)))
                        return finish(DesktopTransportStatus::retryableFailure);
                    for (std::size_t filled = 0; filled < length;) {
                        const auto count = static_cast<ULONG>(std::min<std::size_t>(256 * 1024, length - filled));
                        ULONG got = 0;
                        if (cancelled(config)) return finish(DesktopTransportStatus::retryableFailure);
                        const auto hr = track.stream->Read(bytes->data() + filled, count, &got);
                        if (cancelled(config) || FAILED(hr)) return finish(DesktopTransportStatus::retryableFailure);
                        if (hr != S_OK || got != count) return finish(DesktopTransportStatus::invalidPackage);
                        filled += got;
                    }
                    call.protectedBody = std::move(bytes); // No mutable alias survives dispatch.
                } else
#endif
                {
                    call.body.resize(length);
                    input->clear(); input->seekg(static_cast<std::streamoff>(offset), std::ios::beg);
                    input->read(call.body.data(), static_cast<std::streamsize>(length));
                    if (input->gcount() != static_cast<std::streamsize>(length))
                        return finish(DesktopTransportStatus::invalidPackage);
                }
                if (cancelled(config)) return finish(DesktopTransportStatus::retryableFailure);
                call.contentSha256 = digestHex<String>(sha256Digest(*call.bodyView()));
                const auto response = send(config, call);
                uploadResponse(response, result);
                if (result.status != DesktopTransportStatus::uploaded) return result.status;
                const auto acceptedOffset = jsonNumberField<typename Result::StringType>(response.body, "byte_offset");
                const auto acceptedLength = jsonNumberField<typename Result::StringType>(response.body, "byte_length");
                if (!acceptedOffset || !acceptedLength || *acceptedOffset != offset || *acceptedLength != length) {
                    return finish(DesktopTransportStatus::serverRejected);
                }
                if (accepted != nullptr) (*accepted)[trackIndex(track.role)] += *acceptedLength;
                offset += length;
            }
        }
        return finish(DesktopTransportStatus::uploaded);
    } catch (const std::bad_alloc&) {
        return finish(DesktopTransportStatus::retryableFailure);
    }
}

} // namespace

std::optional<std::int64_t> DesktopHttpTransport::epochSecondsFromHeader(std::string_view raw) {
    return parseEpochSeconds(raw);
}

std::uint32_t DesktopHttpTransport::rateLimitPauseSeconds(std::uint32_t status, std::string_view retryAfter) {
    // Only a rate limit is a request to wait. An unavailable endpoint keeps the
    // client's own schedule, which is what macOS does as well.
    if (status != 429) return 0;
    // macOS reads the same header and falls back to 60 s, so a value this client
    // cannot read must never turn into "retry immediately".
    constexpr std::uint32_t fallback = 60;
    constexpr std::uint32_t maximum = 24 * 60 * 60;
    if (retryAfter.empty()) return fallback;
    std::uint64_t seconds = 0;
    for (const auto character : retryAfter) {
        if (character < '0' || character > '9') return fallback;
        seconds = seconds * 10 + static_cast<std::uint64_t>(character - '0');
        if (seconds >= maximum) return maximum;
    }
    // "Retry-After: 0" is not a pause, and the server may not mean "now".
    if (seconds == 0) return fallback;
    return static_cast<std::uint32_t>(seconds);
}

DesktopHttpTransport::DesktopHttpTransport(DesktopHttpConfig config)
    : config_(std::move(config)) {
    config_.partSizeBytes = std::clamp(config_.partSizeBytes, std::size_t(64 * 1024), kMaxPartBytes);
}

namespace {
template<class Reader, class String = std::string>
std::optional<BasicDesktopAccountIdentity<String>> decodeAccountIdentityUsing(std::string_view json) {
    const auto fields = Reader(json).read();
    if (!fields) return std::nullopt;
    const auto user = accountField(*fields, "user_id"), workspace = accountField(*fields, "workspace_id"),
               session = accountField(*fields, "active_session_id");
    if (!user || !workspace || !session) return std::nullopt;
    BasicDesktopAccountIdentity<String> identity{String(*user), String(*workspace)};
    if (const auto device = accountField(*fields, "active_session_device_id")) identity.sessionDeviceId.emplace(*device);
    return identity;
}

template<class Reader, class String = std::string>
std::optional<String> decodeActiveWorkspaceUsing(std::string_view json) {
    const auto fields = Reader(json).read();
    if (!fields) return std::nullopt;
    const auto spaces = fields->find("spaces");
    if (spaces == fields->end()) return std::nullopt;
    const auto rows = Reader(spaces->second).readArray();
    if (!rows) return std::nullopt;
    using Keys = typename Reader::RawKeys;
    Keys ids(std::less<std::string_view>{}, typename Keys::allocator_type{});
    std::optional<String> workspace;
    for (const auto row : *rows) {
        const auto entry = Reader(row).read();
        if (!entry) return std::nullopt;
        const auto id = accountField(*entry, "id");
        const auto active = entry->find("active");
        if (!id || !ids.insert(*id).second || active == entry->end() ||
            (active->second != "true" && active->second != "false")) return std::nullopt;
        if (active->second == "true") {
            if (workspace) return std::nullopt;
            workspace = String(*id);
        }
    }
    return workspace;
}

template<class Reader, class String = std::string, class Config, class Get>
DesktopHttpTransport::BasicIdentityResult<String> resolveAccountIdentityUsing(
    const Config& confirmed, const Get& get) {
    if (cancelled(confirmed)) return {std::nullopt, DesktopTransportStatus::retryableFailure};
    // The shell confirms the account once for the session it holds. Asking again
    // for every attempt adds a request the server has already answered and gives
    // a rate limiter one more reason to answer 429. The snapshot is not authority
    // on its own: it must still describe a real account and agree with the
    // workspace it travels with, and it is cleared on any session change.
    if (confirmed.confirmedIdentity) {
        const auto& identity = *confirmed.confirmedIdentity;
        if (!DesktopApiClient::accountId(identity.userId) || !DesktopApiClient::accountId(identity.workspaceId))
            return {};
        if (!confirmed.workspaceId.empty() && confirmed.workspaceId != identity.workspaceId) return {};
        BasicDesktopAccountIdentity<String> snapshot{String(std::string_view(identity.userId)),
            String(std::string_view(identity.workspaceId))};
        if (identity.sessionDeviceId && DesktopApiClient::accountId(*identity.sessionDeviceId))
            snapshot.sessionDeviceId.emplace(std::string_view(*identity.sessionDeviceId));
        return {std::move(snapshot), DesktopTransportStatus::uploaded};
    }
    // The public legacy getter is nullable; the internal direct-send lambda is
    // always present. Check after the snapshot branch, preserving zero GETs.
    if constexpr (std::is_same_v<Get, DesktopHttpTransport::IdentityGet>) {
        if (!get) return {};
    }
    if (confirmed.sessionToken.empty() ||
        (!confirmed.workspaceId.empty() && !DesktopApiClient::accountId(confirmed.workspaceId))) return {};
    auto config = confirmed;
    config.deviceId.clear();
    DesktopHttpTransport::BasicIdentityResult<String> result;
    const auto read = [&](std::string_view path, auto decode) -> decltype(decode(std::string_view{})) {
        if (cancelled(config)) {
            result.status = DesktopTransportStatus::retryableFailure;
            return std::nullopt;
        }
        const auto response = get(config, path);
        if (cancelled(config) || response.transportFailed || response.status == 0 ||
            response.status == 408 || response.status == 429 || response.status >= 500) {
            result.status = DesktopTransportStatus::retryableFailure;
            return std::nullopt;
        }
        if (response.status != 200) return std::nullopt;
        // The response owns these bytes until decoding has finished. Only the
        // existing owning account DTO leaves this scope, never a borrowed view.
        return decode(std::string_view(response.body.data(), response.body.size()));
    };
    if (config.workspaceId.empty()) {
        const auto workspace = read("/desktop/settings/spaces", decodeActiveWorkspaceUsing<Reader, String>);
        if (!workspace) return result;
        config.workspaceId.assign(workspace->data(), workspace->size());
    }
    const auto identity = read("/api/v1/auth/me", decodeAccountIdentityUsing<Reader, String>);
    if (!identity) return result;
    if (std::string_view(identity->workspaceId) != std::string_view(config.workspaceId)) return {};
    return {identity, DesktopTransportStatus::uploaded};
}
} // namespace

std::optional<DesktopAccountIdentity> DesktopHttpTransport::decodeAccountIdentity(std::string_view json) {
    return decodeAccountIdentityUsing<json_detail::JsonReader<>>(json);
}

std::optional<std::string> DesktopHttpTransport::decodeActiveWorkspace(std::string_view json) {
    return decodeActiveWorkspaceUsing<json_detail::JsonReader<>>(json);
}

namespace {
DesktopHttpTransport::IdentityResponse requestIdentity(const DesktopHttpConfig&, std::string_view);
}
DesktopHttpTransport::IdentityResult DesktopHttpTransport::accountIdentity(const IdentityGet& get) const {
    return resolveAccountIdentity(config_, get ? get : IdentityGet{requestIdentity});
}

DesktopHttpTransport::IdentityResult DesktopHttpTransport::resolveAccountIdentity(
    const DesktopHttpConfig& confirmed, const IdentityGet& get) {
    return resolveAccountIdentityUsing<json_detail::JsonReader<>>(confirmed, get);
}

namespace {
DesktopHttpTransport::IdentityResponse requestIdentity(const DesktopHttpConfig& config, std::string_view path) {
#ifdef _WIN32
    auto response = request(config, L"GET", utf8ToWide(path), "", true);
    return {response.status, std::move(response.body), response.transportFailed};
#else
    (void)config; (void)path;
    return {0, {}, true};
#endif
}

// One deletion-protocol call. Nothing is sent without a scope that names a real
// account: the server would read a request without the expected-account headers
// as an unscoped one, which is exactly the ambiguity the gate exists to remove.
template<class String, class Send>
BasicDesktopDeletionResponse<String> deletionCallValue(const BasicDesktopHttpConfig<String>& base,
    const BasicDeletionScope<String>& scope, std::string_view method, std::string_view path,
    std::string_view body, const Send& send) {
    BasicDesktopDeletionResponse<String> result;
    // The local refusals come first and read the same on every platform: a scope
    // that does not name a real account, or a session there is nothing to delete
    // with, is never sent.
    if (!DesktopApiClient::scopedAccountHeaders(scope)) {
        result.safeReason = "invalid_scope";
        return result;
    }
    if (base.sessionToken.empty()) {
        result.safeReason = "auth_required";
        return result;
    }
    auto config = base;
    config.scopedAccount = scope;
    typename DesktopHttpTransport::BasicUploadResponse<String> response;
    if (send) {
        typename DesktopHttpTransport::BasicUploadRequest<String> call;
        call.method = method; call.path = path; call.body = body;
        response = send(config, call);
    } else {
#ifdef _WIN32
        response = request<typename DesktopHttpTransport::BasicUploadResponse<String>>(
            config, utf8ToWide(method), utf8ToWide(path), body, true);
#else
        result.transportFailed = true; return result;
#endif
    }
    if (response.body.size() > kMaxJsonResponseBytes) { result.transportFailed = true; return result; }
    result.status = response.status;
    result.body = std::move(response.body);
    result.transportFailed = response.transportFailed;
    result.nativeError = response.nativeError;
    result.retryAfterSeconds = DesktopHttpTransport::rateLimitPauseSeconds(response.status, response.retryAfter);
    result.authExpiresAt = parseEpochSeconds(response.authExpiresAt);
    return result;
}
DesktopDeletionResponse deletionCall(const DesktopHttpConfig& base, const DeletionScope& scope,
    std::string_view method, std::string_view path, const std::string& body) {
    return deletionCallValue(base, scope, method, path, body, DesktopHttpTransport::UploadSend{});
}
// Only the named operations below can prepare a request. This helper does not
// expose arbitrary authenticated paths to a caller or trust an ack_url.
template<class Prepare>
std::shared_ptr<const ProtectedDeletionResponse> protectedDeletionCall(
    const ProtectedDesktopHttpConfig& config, bool readProtocolGate,
    const DesktopHttpTransport::ProtectedUploadSend& send, const Prepare& prepare) {
    std::shared_ptr<ProtectedDeletionResponse> result;
    try {
        result = std::allocate_shared<ProtectedDeletionResponse>(CustodyAllocator<ProtectedDeletionResponse>{});
        if (!config.cancellation || cancelled(config)) { result->safeReason = "connection"; return result; }
        if (!config.scopedAccount || !config.confirmedIdentity ||
            config.scopedAccount->userId != config.confirmedIdentity->userId ||
            config.scopedAccount->workspaceId != config.confirmedIdentity->workspaceId ||
            config.workspaceId != config.confirmedIdentity->workspaceId ||
            !DesktopApiClient::scopedAccountHeaders(*config.scopedAccount) ||
            !DesktopUploadQueueService::validServerOrigin(config.baseOrigin)) {
            result->safeReason = "invalid_scope"; return result;
        }
        DesktopHttpTransport::ProtectedUploadRequest call;
        const auto refusal = prepare(call);
        if (!refusal.empty()) { result->safeReason = refusal; return result; }
        std::optional<std::int64_t> expiry;
        if (readProtocolGate) {
            auto context = deletionCallValue(config, *config.scopedAccount, "GET", DesktopApiClient::notificationContextPath, {}, send);
            expiry = context.authExpiresAt;
            BasicDeletionWireResult<CustodyString> wire;
            wire.status = context.status; wire.body = std::move(context.body);
            wire.transportFailed = context.transportFailed; wire.waitReason = std::move(context.safeReason);
            const auto reason = DesktopUploadQueueService::deletionGateReason(wire, *config.confirmedIdentity, config.cancellation.get());
            if (!reason.empty()) {
                result->status = context.status; result->transportFailed = context.transportFailed;
                result->retryAfterSeconds = context.retryAfterSeconds; result->authExpiresAt = expiry;
                result->safeReason = reason; return result;
            }
        }
        if (cancelled(config)) { result->safeReason = "connection"; return result; }
        *result = deletionCallValue(config, *config.scopedAccount, call.method, call.path, call.body, send);
        if (!result->authExpiresAt) result->authExpiresAt = expiry;
    } catch (...) {
        if (result) { result->status = 0; result->body.clear(); result->transportFailed = true; }
    }
    return result;
}
} // namespace

std::shared_ptr<const ProtectedDeletionResponse> DesktopHttpTransport::recordingLifecycleProtected(
    const ProtectedDesktopHttpConfig& config, const CustodyVector<CustodyString>& origins,
    bool readProtocolGate, const ProtectedUploadSend& send) {
    return protectedDeletionCall(config, readProtocolGate, send, [&](auto& call) -> std::string_view {
        if (origins.empty() || origins.size() > kLifecycleSelectionLimit) return "invalid_selection";
        call.method = "POST"; call.path = DesktopApiClient::lifecyclePath;
        call.body = "{\"origins\":[";
        for (std::size_t n = 0; n != origins.size(); ++n) {
            json_detail::checkCancellation(config.cancellation.get());
            if (!DesktopUploadQueueService::validIdentity(origins[n])) return "invalid_selection";
            for (std::size_t previous = 0; previous != n; ++previous)
                if (origins[previous] == origins[n]) return "invalid_selection";
            if (n) call.body += ',';
            // validIdentity permits only ASCII letters, digits, '_' and '-'.
            call.body += '"'; call.body += origins[n]; call.body += '"';
        }
        call.body += "],\"meeting_ids\":[]}";
        return {};
    });
}

std::shared_ptr<const ProtectedDeletionResponse> DesktopHttpTransport::deletionProtected(
    const ProtectedDesktopHttpConfig& config, const BasicDeletionRequestPlan<CustodyString>& entry,
    bool readProtocolGate, const ProtectedUploadSend& send) {
    auto original = protectedDeletionCall(config, readProtocolGate, send, [&](auto& call) -> std::string_view {
        call.method = "POST";
        call.path = entry.target == DeletionTarget::meeting ?
            DesktopApiClient::meetingDeletionPath<CustodyString>(entry.targetId) :
            entry.target == DeletionTarget::ownOrigin ? DesktopApiClient::ownOriginDeletionPath<CustodyString>(entry.targetId) : CustodyString{};
        call.body = entry.target == DeletionTarget::meeting ? DesktopApiClient::meetingDeletionBody<CustodyString>() :
            DesktopApiClient::originCancellationBody<CustodyString>(entry.operationId);
        if (!DesktopApiClient::accountId(entry.operationId) || call.path.empty() || call.body.empty() ||
            entry.path != call.path || entry.body != call.body) return "invalid_target";
        return {};
    });
    if (!original || !original->answered() || original->status != 404 ||
        entry.target != DeletionTarget::meeting || cancelled(config)) return original;
    try {
        const auto problem = UploadJsonReader<CustodyString>(original->body, 32, false, config.cancellation.get()).read();
        if (!problem) return original;
        const auto code = problem->find("code");
        if (code == problem->end() || code->second != "\"meeting_not_found\"") return original;
        // A missing meeting is not permission to purge. Ask for its scoped
        // lifecycle, then return a real receipt through durable acceptance.
        const auto lookup = protectedDeletionCall(config, false, send, [&](auto& call) -> std::string_view {
            call.method = "POST"; call.path = DesktopApiClient::lifecyclePath;
            call.body = "{\"meeting_ids\":[\""; call.body += entry.targetId; call.body += "\"]}";
            return {};
        });
        if (!lookup || cancelled(config)) return original;
        auto result = std::allocate_shared<ProtectedDeletionResponse>(CustodyAllocator<ProtectedDeletionResponse>{}, *lookup);
        if (!result->authExpiresAt) result->authExpiresAt = original->authExpiresAt;
        if (!result->accepted()) return result;
        result->status = 0; result->safeReason = "unreadable_receipt";
        const auto values = UploadJsonReader<CustodyString>(result->body, 32, false, config.cancellation.get()).readArray();
        if (!values || values->size() != 1) return result;
        const auto fields = UploadJsonReader<CustodyString>(values->front(), 32, false, config.cancellation.get()).read();
        if (!fields) return result;
        const auto type = fields->find("target_type"), state = fields->find("state");
        const auto target = accountField(*fields, "target_id");
        if (type == fields->end() || type->second != "\"meeting\"" ||
            !target || *target != entry.targetId || state == fields->end()) return result;
        if (state->second == "\"unavailable\"") {
            result->status = 403; result->safeReason.clear(); result->body = "{\"code\":\"deletion_forbidden\"}";
            return result;
        }
        const auto rawReceipt = fields->find("receipt");
        if (state->second != "\"deletion_accepted\"" || rawReceipt == fields->end()) return result;
        const auto receipt = DesktopApiClient::decodeDeletionReceipt<CustodyString>(rawReceipt->second, config.cancellation.get());
        if (!receipt || receipt->receiptType != "meeting_deletion" || receipt->meetingId != entry.targetId) return result;
        CustodyString body(rawReceipt->second);
        json_detail::checkCancellation(config.cancellation.get());
        result->body = std::move(body); result->status = lookup->status; result->safeReason.clear();
        return result;
    } catch (...) {
        // Quota, parsing and cancellation failures retain the unresolved answer.
        return original;
    }
}

std::shared_ptr<const ProtectedDeletionResponse> DesktopHttpTransport::localPurgeTasksProtected(
    const ProtectedDesktopHttpConfig& config, bool readProtocolGate, const ProtectedUploadSend& send) {
    return protectedDeletionCall(config, readProtocolGate, send, [](auto& call) -> std::string_view {
        call.method = "GET"; call.path = DesktopApiClient::purgeTasksPath; return {};
    });
}

std::shared_ptr<const ProtectedDeletionResponse> DesktopHttpTransport::ensureLocalPurgeTaskProtected(
    const ProtectedDesktopHttpConfig& config, std::string_view meetingId, bool readProtocolGate,
    const ProtectedUploadSend& send) {
    return protectedDeletionCall(config, readProtocolGate, send, [&](auto& call) -> std::string_view {
        call.method = "POST"; call.path = DesktopApiClient::localPurgeTaskPath<CustodyString>(meetingId);
        return call.path.empty() ? "invalid_target" : std::string_view{};
    });
}

std::shared_ptr<const ProtectedDeletionResponse> DesktopHttpTransport::acknowledgeLocalPurgeTaskProtected(
    const ProtectedDesktopHttpConfig& config, std::string_view taskId, LocalPurgeAckState state,
    std::string_view reasonCode, std::string_view completedAtIso, bool readProtocolGate,
    const ProtectedUploadSend& send) {
    return protectedDeletionCall(config, readProtocolGate, send, [&](auto& call) -> std::string_view {
        call.method = "POST"; call.path = DesktopApiClient::localPurgeAckPath<CustodyString>(taskId);
        if (call.path.empty()) return "invalid_target";
        call.body = DesktopApiClient::localPurgeAckBody<CustodyString>(state, reasonCode, config.clientVersion, completedAtIso);
        return call.body.empty() ? "invalid_body" : std::string_view{};
    });
}

DesktopDeletionResponse DesktopHttpTransport::notificationContext(const DeletionScope& scope) const {
    return deletionCall(config_, scope, "GET", DesktopApiClient::notificationContextPath, {});
}

std::optional<DesktopAccountIdentity> DesktopHttpTransport::accountIdentity() const {
    return accountIdentity(requestIdentity).identity;
}

CalendarJoinResolution DesktopHttpTransport::calendarJoinTarget(std::string_view eventId,
    std::chrono::steady_clock::time_point deadline, const CalendarJoinGet& get) const {
    using State = CalendarJoinResolutionState;
    deadline = std::min(deadline, std::chrono::steady_clock::now() + std::chrono::seconds(15));
    const auto stopped = [&]() -> std::optional<CalendarJoinResolution> {
        if (cancelled(config_)) return CalendarJoinResolution{State::cancelled};
        if (std::chrono::steady_clock::now() >= deadline) return CalendarJoinResolution{};
        return std::nullopt;
    };
    if (const auto result = stopped()) return *result;
    const auto path = DesktopApiClient::calendarJoinTargetPath(eventId);
    if (path.empty()) return {State::invalidTarget};
    const auto safeHeader = [](std::string_view value, std::size_t maximum) {
        return !value.empty() && value.size() <= maximum &&
            std::all_of(value.begin(), value.end(), [](unsigned char c) { return c >= 0x21 && c <= 0x7e; });
    };
    const auto& identity = config_.confirmedIdentity;
    if (!identity || !DesktopApiClient::accountId(identity->userId) ||
        !DesktopApiClient::accountId(identity->workspaceId) || config_.workspaceId != identity->workspaceId ||
        !safeHeader(config_.sessionToken, 4096)) return {State::authRequired};
    if (config_.baseOrigin.compare(0, 8, "https://") != 0 ||
        !DesktopUploadQueueService::validServerOrigin(config_.baseOrigin) ||
        !safeHeader(config_.clientVersion, 120)) return {State::invalidTarget};
    if (!get) return {};
    auto config = config_;
    config.deviceId.clear();
    config.scopedAccount = DeletionScope{identity->userId, identity->workspaceId};
    UploadResponse response;
    try {
        if (const auto result = stopped()) return *result;
        response = get(config, path, deadline);
    } catch (...) {
        if (const auto result = stopped()) return *result;
        return {};
    }
    if (const auto result = stopped()) return *result;
    if (response.transportFailed || response.status == 0 || response.status == 408 ||
        response.status == 429 || response.status >= 500) return {};
    if (response.status == 401) return {State::authRequired};
    if (response.status == 403 || response.status == 404 || response.status == 410) return {State::eventUnavailable};
    if (response.status != 200) return {State::invalidTarget};
    auto target = DesktopApiClient::decodeCalendarJoinTarget(response.body, eventId);
    const auto expiry = parseEpochSeconds(response.authExpiresAt);
    if (const auto result = stopped()) return *result;
    if (!target) return {State::invalidTarget};
    return {State::resolved, std::move(target), expiry};
}

CalendarJoinResolution DesktopHttpTransport::calendarJoinTarget(std::string_view eventId,
    std::chrono::steady_clock::time_point deadline) const {
#ifdef _WIN32
    return calendarJoinTarget(eventId, deadline, [](const DesktopHttpConfig& config,
        std::string_view path, std::chrono::steady_clock::time_point limit) {
        return request(config, L"GET", utf8ToWide(path), {}, true, {}, {}, {}, limit);
    });
#else
    return calendarJoinTarget(eventId, deadline, {});
#endif
}

namespace {
template<class Item, class Identity> std::string_view ownerBlockReasonUsing(
    const Item& item, const std::optional<Identity>& identity) {
    if (!DesktopApiClient::accountId(item.ownerUserId) || !DesktopApiClient::accountId(item.ownerWorkspaceId))
        return "local_owner_unclaimed";
    if (!identity || !DesktopApiClient::accountId(identity->userId) || !DesktopApiClient::accountId(identity->workspaceId))
        return "account_identity_unavailable";
    if (std::string_view(item.ownerUserId) != std::string_view(identity->userId) ||
        std::string_view(item.ownerWorkspaceId) != std::string_view(identity->workspaceId))
        return "account_mismatch";
    return {};
}
} // namespace

std::string_view DesktopHttpTransport::ownerBlockReason(
    const UploadCustodyItem& item, const std::optional<DesktopAccountIdentity>& identity) {
    return ownerBlockReasonUsing(item, identity);
}

namespace {
template<class String, class Item> String replacementSessionKey(const Item& item, std::string_view expiredSessionId) {
    if (!isSafeIdentifier(expiredSessionId)) return {};
    // Bind replacement to server truth, never the resettable retry counter.
    // Retrying a lost response reuses this key; another expiry gets a new key.
    String scope("upload-session-after-"); scope.append(expiredSessionId.data(), expiredSessionId.size());
    return DesktopApiClient::idempotencyKey<String>(scope, item.directoryId, item.sessionId);
}
}
std::string DesktopHttpTransport::replacementUploadSessionKey(
    const UploadCustodyItem& item, std::string_view expiredSessionId) {
    return replacementSessionKey<std::string>(item, expiredSessionId);
}

DesktopTransportResult DesktopHttpTransport::upload(const UploadCustodyItem& item) const {
#ifdef _WIN32
    return upload(item, sendUploadRequest<>);
#else
    return upload(item, {});
#endif
}

namespace {
template<class Config, class Item, class Send, class LoadTracks, class Result>
void uploadPrepared(const Config& config_, const Item& item,
    const Send& send, LoadTracks loadTracks, Result& result) {
    using String = typename Result::StringType;
    using Request = DesktopHttpTransport::BasicUploadRequest<String>;
    using Response = std::invoke_result_t<const Send&, const Config&, const Request&>;
    const auto publish = [&result]() noexcept {
        if (result.serverTruth && !result.serverTruth->meetingExists) result.serverTruth.reset();
    };
    const auto withTruth = [&result, &publish](DesktopTransportStatus status, const Response* response = nullptr) {
        if (response) uploadResponse(*response, result);
        else resetUploadStatus(result, status);
        publish();
    };
    try {
        // Both callers construct this truth together with the result, before config,
        // package validation or account lookup. No result is constructed after ACK.
        auto& truth = *result.serverTruth;
        if (cancelled(config_)) return withTruth(DesktopTransportStatus::retryableFailure);
        if (requiresCalendarMatch(item)) return withTruth(DesktopTransportStatus::serverRejected);
        if (DesktopUploadQueueService::isPermanentUploadReason(item.safeReason)) {
            withTruth(DesktopTransportStatus::serverRejected);
            result.safeReason = item.safeReason;
            result.retryClass = "not_retryable";
            return;
        }
        if (ownerBlockReasonUsing(item, std::optional<BasicDesktopAccountIdentity<String>>{}) == "local_owner_unclaimed") {
            withTruth(DesktopTransportStatus::authRequired);
            result.safeReason = "local_owner_unclaimed";
            return;
        }
        if (uploadAccessBlocks(item)) return withTruth(DesktopTransportStatus::serverRejected);
        if (config_.sessionToken.empty()) return withTruth(DesktopTransportStatus::authRequired);
        if (!send) return withTruth(DesktopTransportStatus::unsupportedPlatform);
        std::uint32_t durationSeconds = 0;
        std::uint64_t startedAtMs = 0;
        std::uint64_t stoppedAtMs = 0;
        int displayOffsetMinutes = 0;
        String fileStem;
        auto sourceFailure = DesktopTransportStatus::invalidPackage;
        const auto tracks = loadTracks(&durationSeconds, &startedAtMs, &stoppedAtMs, &displayOffsetMinutes, &fileStem, &sourceFailure);
        if (!tracks || !isSafeIdentifier(item.directoryId) || !isSafeIdentifier(item.localRecordingId) ||
            !isSafeIdentifier(item.sessionId)) {
            return withTruth(sourceFailure);
        }
        // Resolve with the same copied session used by every following request, and
        // prefer the snapshot the shell confirmed for it. This precedes sync-state
        // too: recording_not_found is not claim authority.
        const auto account = resolveAccountIdentityUsing<UploadJsonReader<String>, String>(config_, [&](const Config& config, std::string_view path) {
            return send(config, {"GET", String(path), "", true});
        });
        const auto block = ownerBlockReasonUsing(item, account.identity);
        if (!block.empty()) {
            withTruth(account.identity ? DesktopTransportStatus::authRequired : account.status);
            result.safeReason = block;
            return;
        }
        truth.localRecordingId.assign(item.localRecordingId.data(), item.localRecordingId.size());
        String localRevision(std::string_view(item.directoryId)); localRevision += "--initial";
        // A 429 is the server asking the client to wait, so the pause travels with
        // the result and the scheduler holds the attempt until it elapses instead of
        // spending the retry budget on a request the server just refused.
        std::optional<BasicDesktopRemoteUploadState<String>> remote;
        String syncPath("/api/v1/desktop/recordings/"); syncPath += item.directoryId;
        syncPath += "/sync-state?local_media_revision_id="; syncPath += localRevision;
        auto response = send(config_, {"GET", syncPath, "", true});
        if (isUnknownRecording(response)) {
            remote = std::nullopt;
        } else {
            const auto syncStatus = mapResponse(response);
            if (syncStatus != DesktopTransportStatus::uploaded) return withTruth(syncStatus, &response);
            remote = decodeSyncStateUsing<String>(response.body, item.localRecordingId, config_.cancellation.get());
            if (!remote) return withTruth(DesktopTransportStatus::serverRejected);
            truth = remote->truth;
            if (remote->blockedByConflict) {
                // A conflict the server classified as paused or not retryable must
                // not become another automatic attempt. The class travels with the
                // result so the queue can stop and show the real reason.
                withTruth(DesktopTransportStatus::serverRejected);
                result.retryClass = remote->retryClass;
                return;
            }
            // Keep the strictly decoded raw truth for queue adoption, but do
            // not ask for ranges/create a session/send parts after a refusal.
            if (uploadAccessBlocks(truth)) return withTruth(DesktopTransportStatus::serverRejected);
            if (truth.finalized) {
                return withTruth(DesktopTransportStatus::uploaded);
            }
        }

        String meetingId;
        if (remote) meetingId = remote->meetingId;
        if (meetingId.empty()) {
            const auto meetingRequest = DesktopApiClient::createMeetingRequest<String>(
                item.directoryId, localRevision, durationSeconds, startedAtMs, stoppedAtMs, displayOffsetMinutes, {}, fileStem);
            if (!meetingRequest) return withTruth(DesktopTransportStatus::invalidPackage);
            const auto createBody = DesktopApiClient::createMeetingBody(*meetingRequest);
            const auto meetingKey = DesktopApiClient::idempotencyKey<String>("meeting", item.directoryId, item.sessionId);
            if (meetingKey.empty()) return withTruth(DesktopTransportStatus::invalidPackage);
            response = send(config_, {"POST", "/api/v1/meetings", createBody, true, meetingKey});
            const auto status = mapResponse(response);
            if (status != DesktopTransportStatus::uploaded) return withTruth(status, &response);
            const auto createdMeetingId = jsonStringField<String>(response.body, "meeting_id");
            if (!createdMeetingId || !isSafeIdentifier(*createdMeetingId)) return withTruth(DesktopTransportStatus::serverRejected);
            meetingId.assign(createdMeetingId->data(), createdMeetingId->size());
            truth.meetingExists = true;
            truth.meetingId = *createdMeetingId;
        }

        String serverSessionId;
        if (remote && !remote->needsNewUploadSession) serverSessionId = remote->sessionId;
        if (serverSessionId.empty()) {
            const std::array<std::uint64_t, 3> sizes{
                (*tracks)[0].bytes, (*tracks)[1].bytes, (*tracks)[2].bytes};
            const auto sessionRequest = DesktopApiClient::uploadSessionRequest<String>(sizes, (*tracks)[0].sha256);
            if (!sessionRequest) return withTruth(DesktopTransportStatus::invalidPackage);
            String expectedTracks("[");
            String expectedSizes("{");
            for (std::size_t index = 0; index < sessionRequest->expectedTracks.size(); ++index) {
                if (index != 0) {
                    expectedTracks += ',';
                    expectedSizes += ',';
                }
                const auto name = sessionRequest->expectedTracks[index];
                expectedTracks += '"'; expectedTracks.append(name.data(), name.size()); expectedTracks += '"';
                expectedSizes += '"'; expectedSizes.append(name.data(), name.size()); expectedSizes += "\":";
                appendNumber(expectedSizes, sessionRequest->expectedTrackSizes[index]);
            }
            expectedTracks += ']';
            expectedSizes += '}';
            const auto sessionKey = remote && remote->needsNewUploadSession
                ? replacementSessionKey<String>(item, remote->sessionId)
                : DesktopApiClient::idempotencyKey<String>("upload-session", item.directoryId, item.sessionId);
            if (sessionKey.empty()) return withTruth(DesktopTransportStatus::invalidPackage);
            String sessionBody("{\"expected_tracks\":"); sessionBody += expectedTracks;
            sessionBody += ",\"expected_track_sizes\":"; sessionBody += expectedSizes;
            sessionBody += ",\"manifest_sha256\":\""; sessionBody += sessionRequest->manifestSha256; sessionBody += "\"}";
            String sessionPath("/api/v1/meetings/"); sessionPath += meetingId; sessionPath += "/upload-sessions";
            response = send(config_, {"POST", sessionPath,
                                    sessionBody, true, sessionKey});
            const auto status = mapResponse(response);
            if (status != DesktopTransportStatus::uploaded) return withTruth(status, &response);
            auto createdSessionId = jsonStringField<String>(response.body, "session_id");
            if (!createdSessionId || !isSafeIdentifier(*createdSessionId)) return withTruth(DesktopTransportStatus::serverRejected);
            truth.uploadSessionId = std::move(*createdSessionId);
            truth.uploadSessionExists = true;
            truth.acceptedBytes = {}; // A replacement cannot inherit the expired session's ranges.
            serverSessionId.assign(truth.uploadSessionId.data(), truth.uploadSessionId.size());
            const auto accepted = acceptedBytes<String>(response.body);
            if (!accepted) return withTruth(DesktopTransportStatus::serverRejected);
            truth.acceptedBytes = *accepted;
        } else {
            truth.uploadSessionExists = true;
        }

        String sessionPath("/api/v1/upload-sessions/"); sessionPath += serverSessionId;
        String rangesPath(sessionPath); rangesPath += "/missing-ranges";
        response = send(config_, {"GET", rangesPath, "", true});
        auto status = mapResponse(response);
        if (status != DesktopTransportStatus::uploaded) return withTruth(status, &response);
        const auto ranges = missingRanges<String>(response.body);
        if (!ranges) return withTruth(DesktopTransportStatus::serverRejected);
        for (const auto& track : *tracks) {
            if (uploadFile(config_, send, track, serverSessionId, (*ranges)[trackIndex(track.role)],
                &truth.acceptedBytes, result) != DesktopTransportStatus::uploaded) {
                publish();
                return;
            }
        }

        response = send(config_, {"GET", rangesPath, "", true});
        status = mapResponse(response);
        if (status != DesktopTransportStatus::uploaded) return withTruth(status, &response);
        const auto remaining = missingRanges<String>(response.body);
        if (!remaining) return withTruth(DesktopTransportStatus::serverRejected);
        for (const auto& rangesForTrack : *remaining) {
            if (!rangesForTrack.empty()) return withTruth(DesktopTransportStatus::retryableFailure);
        }

        String trackJson;
        for (std::size_t index = 0; index < tracks->size(); ++index) {
            if (index != 0) trackJson += ',';
            const auto& track = (*tracks)[index];
            trackJson += "{\"track_role\":\""; trackJson += track.role;
            trackJson += "\",\"codec\":\""; trackJson += track.codec;
            trackJson += "\",\"sample_rate_hz\":"; appendNumber(trackJson, track.sampleRate);
            trackJson += ",\"channel_count\":"; appendNumber(trackJson, track.channels);
            trackJson += ",\"duration_seconds\":"; appendNumber(trackJson, track.durationSeconds);
            trackJson += ",\"byte_length\":"; appendNumber(trackJson, track.bytes);
            trackJson += ",\"sha256\":\""; trackJson += track.sha256; trackJson += "\"}";
        }
        String finalizeBody("{\"manifest_sha256\":\""); finalizeBody += (*tracks)[0].sha256;
        finalizeBody += "\",\"tracks\":["; finalizeBody += trackJson; finalizeBody += "]}";
        sessionPath += "/finalize";
        response = send(config_, {"POST", sessionPath, finalizeBody, true});
        status = mapResponse(response);
        if (status == DesktopTransportStatus::uploaded) truth.finalized = true;
        return withTruth(status, &response);
    } catch (const std::bad_alloc&) {
        // The terminal and its truth already exist. Clear incomplete response
        // fields without allocating; publish the SAME owner and known ACKs.
        withTruth(DesktopTransportStatus::retryableFailure);
    }
}
} // namespace

DesktopTransportResult DesktopHttpTransport::upload(const UploadCustodyItem& item, const UploadSend& send) const {
    DesktopTransportResult result;
    result.serverTruth.emplace();
    uploadPrepared(config_, item, send, [&item](auto* duration, auto* started, auto* stopped, auto* offset, auto* fileStem, auto*) {
        return packageTracks(item, duration, started, stopped, offset, fileStem);
    }, result);
    return result; // Ordinary compatibility API; protected callers retain an owner.
}

#ifdef _WIN32
std::shared_ptr<const ProtectedDesktopTransportResult> DesktopHttpTransport::uploadProtected(
    const ProtectedDesktopHttpConfig& config, const ProtectedUploadQueueValue::Item& item,
    std::shared_ptr<const LocalRecordingPackage::ProtectedInspection> proof, const ProtectedUploadSend& send) {
    std::shared_ptr<ProtectedDesktopTransportResult> result;
    try {
        result = std::allocate_shared<ProtectedDesktopTransportResult>(CustodyAllocator<ProtectedDesktopTransportResult>{});
        result->serverTruth.emplace();
        if (!config.cancellation) return {};
        auto loadTracks = [proof = std::move(proof), &item, &config](std::uint32_t* duration, std::uint64_t* started,
                std::uint64_t* stopped, int* offset, CustodyString* fileStem, DesktopTransportStatus* failure) -> std::optional<CustodyVector<BasicLocalTrack<CustodyString>>> {
                if (!proof || !proof->pair_) return std::nullopt;
                const auto phase = proof->pair_->current().phase;
                const bool normalReady = phase == CustodyPackagePhase::sealedNormal &&
                    proof->evidence_.integrity == PackageIntegrity::valid;
                const bool playableDegradedReady = phase == CustodyPackagePhase::sealedDegraded &&
                    proof->evidence_.integrity == PackageIntegrity::degraded &&
                    proof->evidence_.hasMedia && proof->evidence_.playback.decodedFrames != 0;
                if ((!normalReady && !playableDegradedReady) ||
                    std::string_view(proof->pair_->current().directory.data()) != std::string_view(item.directoryId) ||
                    std::string_view(reinterpret_cast<const char*>(proof->session_.data()), proof->session_.size()) != std::string_view(item.sessionId))
                    return std::nullopt;
                const auto& evidence = proof->evidence_;
                if (!evidence.durationMs || evidence.durationMs > 24ULL * 60 * 60 * 1000) return std::nullopt;
                *duration = static_cast<std::uint32_t>((evidence.durationMs + 999) / 1000);
                *started = evidence.startedAtMs; *stopped = evidence.stoppedAtMs; *offset = evidence.displayTimezoneOffsetMinutes;
                if (fileStem && evidence.fileStemLength) {
                    fileStem->assign(evidence.fileStem.data(), evidence.fileStemLength);
                }
                const auto& package = proof->pair_->current();
                constexpr std::array<CustodyRole, 3> roles{CustodyRole::manifest, CustodyRole::media, CustodyRole::playback};
                constexpr std::array<const char*, 3> names{"manifest", "media", "playback"};
                constexpr std::array<const char*, 3> codecs{"json", "wav-pcm-s16le", "m4a-aac-lc"};
                constexpr std::array<std::uint32_t, 3> rates{1, 16'000, 48'000};
                CustodyVector<BasicLocalTrack<CustodyString>> tracks; tracks.reserve(3);
                for (std::size_t role = 0; role < roles.size(); ++role) {
                    std::size_t index = 0;
                    while (index < package.refCount && package.refs[index].role != roles[role]) ++index;
                    if (index == package.refCount) return std::nullopt;
                    const auto& ref = package.refs[index];
                    if (!ref.sealed || !ref.length || !*ref.length || !ref.sha256) return std::nullopt;
                    auto* stream = proof->readers_[proof->pair_->selectedSlot()][index].stream.Get();
                    LARGE_INTEGER zero{};
                    if (cancelled(config) || !stream || FAILED(stream->Seek(zero, STREAM_SEEK_SET, nullptr))) {
                        *failure = DesktopTransportStatus::retryableFailure; return std::nullopt;
                    }
                    const auto digest = sha256ProtectedStream(stream, *ref.length, config.cancellation);
                    if (!digest.ok()) { *failure = DesktopTransportStatus::retryableFailure; return std::nullopt; }
                    if (*digest.value != *ref.sha256) return std::nullopt;
                    BasicLocalTrack<CustodyString> track{names[role], {}, codecs[role], rates[role], 1, role == 0 ? 1 : *duration, *ref.length, {}, stream};
                    track.sha256 = digestHex<CustodyString>(*digest.value);
                    tracks.push_back(std::move(track));
                }
                return tracks;
            };
        if (send) uploadPrepared(config, item, send, std::move(loadTracks), *result);
        else uploadPrepared(config, item, &sendUploadRequest<ProtectedUploadResponse, ProtectedDesktopHttpConfig, ProtectedUploadRequest>, std::move(loadTracks), *result);
    } catch (const std::bad_alloc&) {
        if (result) {
            resetUploadStatus(*result, DesktopTransportStatus::retryableFailure);
            if (result->serverTruth && !result->serverTruth->meetingExists) result->serverTruth.reset();
        }
    }
    return result;
}
#endif

bool DesktopHttpTransport::SummarySyncTracker::prune(const std::vector<SummarySyncTarget>& currentUploaded) {
    std::set<std::string_view> present;
    for (const auto& item : currentUploaded) {
        if (!item.sessionId.empty()) present.insert(item.sessionId);
    }
    bool removed = false;
    for (auto it = states_.begin(); it != states_.end();) {
        if (present.find(it->first) == present.end()) {
            it = states_.erase(it);
            removed = true;
        } else {
            ++it;
        }
    }
    for (auto it = knownSessions_.begin(); it != knownSessions_.end();) {
        if (present.find(it->first) == present.end()) {
            it = knownSessions_.erase(it);
            removed = true;
        } else {
            ++it;
        }
    }
    return removed;
}

bool DesktopHttpTransport::SummarySyncTracker::noteSnapshot(const std::vector<SummarySyncTarget>& currentUploaded) {
    bool addedAfterInit = false;
    std::map<std::string, bool> nextKnown;
    for (const auto& item : currentUploaded) {
        if (item.sessionId.empty()) continue;
        if (initialized_ && knownSessions_.find(item.sessionId) == knownSessions_.end()) {
            addedAfterInit = true;
        }
        nextKnown[item.sessionId] = true;
    }
    knownSessions_ = std::move(nextKnown);
    initialized_ = true;
    return addedAfterInit;
}

std::vector<DesktopHttpTransport::SummarySyncTarget> DesktopHttpTransport::SummarySyncTracker::selectTargets(
    const std::vector<SummarySyncTarget>& currentUploaded,
    std::uint64_t nowMs,
    std::size_t maxBatch) {
    (void)prune(currentUploaded);
    const std::size_t cap = std::min(maxBatch, kMaxSummarySyncTargets);
    std::vector<SummarySyncTarget> eligible;
    eligible.reserve(currentUploaded.size());
    for (const auto& item : currentUploaded) {
        if (item.sessionId.empty() || item.directoryId.empty() || item.localRecordingId.empty()) continue;
        const auto it = states_.find(item.sessionId);
        if (it != states_.end()) {
            if (it->second.stopPolling) continue;
            if (it->second.terminalObservedAtMs &&
                nowMs >= *it->second.terminalObservedAtMs &&
                nowMs - *it->second.terminalObservedAtMs >= kSummarySyncTailMs) {
                it->second.stopPolling = true;
                continue;
            }
            if (it->second.idleObservedAtMs &&
                nowMs >= *it->second.idleObservedAtMs &&
                nowMs - *it->second.idleObservedAtMs >= kSummarySyncIdleMaxAgeMs) {
                it->second.stopPolling = true;
                continue;
            }
        }
        eligible.push_back(item);
    }
    // Fair rotation: never-polled rows first, then oldest-polled, newest updatedAtMs as tie-break.
    std::sort(eligible.begin(), eligible.end(), [&](const SummarySyncTarget& a, const SummarySyncTarget& b) {
        const auto itA = states_.find(a.sessionId);
        const auto itB = states_.find(b.sessionId);
        const std::uint64_t lastA = itA == states_.end() ? 0 : itA->second.lastPollAttemptMs;
        const std::uint64_t lastB = itB == states_.end() ? 0 : itB->second.lastPollAttemptMs;
        if ((lastA == 0) != (lastB == 0)) return lastA == 0;
        if (lastA != lastB) return lastA < lastB;
        if (a.updatedAtMs != b.updatedAtMs) return a.updatedAtMs > b.updatedAtMs;
        return a.sessionId < b.sessionId;
    });
    if (eligible.size() > cap) eligible.resize(cap);
    for (const auto& item : eligible) states_[item.sessionId].lastPollAttemptMs = nowMs;
    return eligible;
}

void DesktopHttpTransport::SummarySyncTracker::applyBatch(const SummarySyncBatchResponse& batch, std::uint64_t nowMs) {
    for (const auto& result : batch.results) {
        if (result.sessionId.empty()) continue;
        if (!result.ok) {
            // Stop hammering deleted/missing server records (404), keep retrying transient failures.
            if (result.status == 404) states_[result.sessionId].stopPolling = true;
            continue;
        }
        auto& entry = states_[result.sessionId];
        if (!result.meetingId.empty()) entry.meetingId = result.meetingId;
        entry.summaryStatus = result.summaryStatus;
        entry.deletionState = result.deletionState;
        if (result.deletionState && *result.deletionState != "none") {
            entry.stopPolling = true;
            entry.terminalObservedAtMs.reset();
            entry.idleObservedAtMs.reset();
            continue;
        }
        entry.stopPolling = false;
        const bool isTerminal = result.summaryStatus &&
            (*result.summaryStatus == "available" || *result.summaryStatus == "failed");
        const bool isActivePending = result.summaryStatus &&
            (*result.summaryStatus == "queued" || *result.summaryStatus == "generating" ||
             *result.summaryStatus == "blocked_dependency");
        if (isTerminal) {
            if (!entry.terminalObservedAtMs) entry.terminalObservedAtMs = nowMs;
            entry.idleObservedAtMs.reset();
        } else if (isActivePending) {
            entry.terminalObservedAtMs.reset();
            entry.idleObservedAtMs.reset();
        } else {
            // not_requested / partial / candidate / unavailable / nullopt stop after 24h idle.
            entry.terminalObservedAtMs.reset();
            if (!entry.idleObservedAtMs) entry.idleObservedAtMs = nowMs;
        }
    }
}

std::vector<DesktopHttpTransport::SummaryOutcomeValue> DesktopHttpTransport::SummarySyncTracker::buildObservations(
    const std::vector<SummarySyncTarget>& currentUploaded) const {
    std::vector<SummaryOutcomeValue> out;
    out.reserve(currentUploaded.size());
    for (const auto& item : currentUploaded) {
        if (item.sessionId.empty()) continue;
        SummaryOutcomeValue obs{item.sessionId, item.meetingId, std::nullopt, std::nullopt};
        const auto it = states_.find(item.sessionId);
        if (it != states_.end()) {
            if (!it->second.meetingId.empty()) obs.meetingId = it->second.meetingId;
            obs.summaryStatus = it->second.summaryStatus;
            obs.deletionState = it->second.deletionState;
        }
        out.push_back(std::move(obs));
    }
    return out;
}

void DesktopHttpTransport::SummarySyncTracker::reset() {
    states_.clear();
    knownSessions_.clear();
    initialized_ = false;
}

DesktopHttpTransport::SummarySyncBatchResponse DesktopHttpTransport::fetchSummarySyncBatch(
    const DesktopHttpConfig& config,
    const std::vector<SummarySyncTarget>& targets,
    std::chrono::steady_clock::time_point deadline,
    const UploadSend& send) {
    using Clock = std::chrono::steady_clock;
    SummarySyncBatchResponse batch;
    deadline = std::min(deadline, Clock::now() + std::chrono::seconds(20));
    if (!config.cancellation || cancelled(config) || Clock::now() >= deadline || config.sessionToken.empty() ||
        !config.scopedAccount || !config.confirmedIdentity ||
        config.confirmedIdentity->userId != config.scopedAccount->userId ||
        config.confirmedIdentity->workspaceId != config.scopedAccount->workspaceId ||
        !DesktopApiClient::scopedAccountHeaders(*config.scopedAccount) ||
        !DesktopUploadQueueService::validServerOrigin(config.baseOrigin)) {
        return batch;
    }
    const std::size_t count = std::min(targets.size(), kMaxSummarySyncTargets);
    for (std::size_t i = 0; i < count; ++i) {
        if (cancelled(config) || Clock::now() >= deadline) break;
        const auto& target = targets[i];
        if (target.sessionId.empty() || !isSafeIdentifier(target.directoryId) ||
            !isSafeIdentifier(target.localRecordingId)) {
            continue;
        }
        std::string path("/api/v1/desktop/recordings/");
        path += target.directoryId;
        path += "/sync-state?local_media_revision_id=";
        path += target.directoryId;
        path += "--initial";
        UploadResponse response;
        if (send) {
            response = send(config, {"GET", path, "", true});
        } else {
#ifdef _WIN32
            response = request<UploadResponse>(config, L"GET", utf8ToWide(path), "", true, {}, std::nullopt, {}, deadline);
#else
            response.transportFailed = true;
#endif
        }
        if (response.status != 401 && response.status != 403) {
            if (const auto expiry = parseEpochSeconds(response.authExpiresAt); expiry && *expiry > 0) {
                if (!batch.authExpiresAt || *expiry > *batch.authExpiresAt) batch.authExpiresAt = *expiry;
            }
        }
        if (response.status == 401 || response.status == 403) {
            batch.authErrorStatus = response.status;
            break;
        }
        if (response.status == 429) {
            const auto pause = rateLimitPauseSeconds(response.status, response.retryAfter);
            batch.retryAfterSeconds = std::max(batch.retryAfterSeconds, pause);
            break;
        }
        SummarySyncResult item;
        item.sessionId = target.sessionId;
        item.meetingId = target.meetingId;
        item.status = response.status;
        if (response.transportFailed || response.nativeError || response.status != 200 ||
            response.body.size() > kMaxJsonResponseBytes) {
            item.transportFailed = response.transportFailed || response.nativeError;
            batch.results.push_back(std::move(item));
            continue;
        }
        const auto remote = decodeSyncStateUsing<std::string>(
            response.body, target.localRecordingId, config.cancellation.get());
        if (!remote) {
            batch.results.push_back(std::move(item));
            continue;
        }
        item.ok = true;
        if (!remote->meetingId.empty()) item.meetingId = remote->meetingId;
        item.summaryStatus = remote->truth.summaryStatus;
        item.deletionState = remote->truth.deletionState;
        batch.results.push_back(std::move(item));
    }
    return batch;
}

DesktopHttpTransport::DesktopAuthExchangeResult DesktopHttpTransport::exchangeDesktopAuthCode(
    std::string_view origin,
    std::string_view code,
    std::string_view codeVerifier,
    std::string_view manualCode,
    const UploadSend& send) {
    DesktopAuthExchangeResult out;
    if (!DesktopUploadQueueService::validServerOrigin(origin) || codeVerifier.size() < 43 ||
        codeVerifier.size() > 128 || (code.empty() && manualCode.empty())) {
        out.error = std::string(AppStrings::TextUtf8(StringId::DesktopAuthInvalidParams));
        return out;
    }
    const auto safeToken = [](std::string_view value) {
        return std::all_of(value.begin(), value.end(), [](unsigned char c) {
            return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~' || c == '=';
        });
    };
    if (!safeToken(codeVerifier) || (!code.empty() && (code.size() > 256 || !safeToken(code))) ||
        (!manualCode.empty() && (manualCode.size() != 6 || !safeToken(manualCode)))) {
        out.error = std::string(AppStrings::TextUtf8(StringId::DesktopAuthInvalidCodeFormat));
        return out;
    }
    std::string body = "{\"code_verifier\":\"";
    body += codeVerifier;
    body += "\"";
    if (!code.empty()) {
        body += ",\"code\":\"";
        body += code;
        body += "\"";
    } else {
        body += ",\"manual_code\":\"";
        body += manualCode;
        body += "\"";
    }
    body += "}";

    DesktopHttpConfig config;
    config.baseOrigin = std::string(origin);
    UploadResponse response;
    if (send) {
        response = send(config, {"POST", "/desktop/auth/exchange", body, true});
    } else {
#ifdef _WIN32
        response = request<UploadResponse>(
            config, L"POST", L"/desktop/auth/exchange", body, true, {}, std::nullopt, {},
            std::chrono::steady_clock::now() + std::chrono::seconds(15));
#else
        response.transportFailed = true;
#endif
    }
    out.status = response.status;
    if (response.transportFailed || response.nativeError) {
        out.error = std::string(AppStrings::TextUtf8(StringId::DesktopAuthServerUnreachable));
        return out;
    }
    if (response.status != 200 || response.body.empty() || response.body.size() > 16384) {
        out.error = std::string(AppStrings::TextUtf8(response.status == 429
            ? StringId::DesktopAuthTooManyAttempts
            : StringId::DesktopAuthCodeExpired));
        return out;
    }
    const auto token = jsonStringField<std::string>(response.body, "session_token");
    if (!token || token->empty() || token->size() > 4096) {
        out.error = std::string(AppStrings::TextUtf8(StringId::DesktopAuthNoSessionConfirmation));
        return out;
    }
    out.sessionToken = *token;
    if (const auto cookie = jsonStringField<std::string>(response.body, "cookie_name"); cookie && !cookie->empty()) {
        out.cookieName = *cookie;
    }
    if (const auto expires = jsonNumberField<std::string>(response.body, "expires_at"); expires && *expires > 0) {
        out.expiresAtUnix = static_cast<std::int64_t>(*expires);
    }
    out.ok = true;
    return out;
}

DesktopHttpTransport::WindowsTargetCatalogResult DesktopHttpTransport::fetchWindowsTargetCatalog(
    std::string_view origin,
    const UploadSend& send) {
    WindowsTargetCatalogResult out;
    if (!DesktopUploadQueueService::validServerOrigin(origin)) return out;
    DesktopHttpConfig config;
    config.baseOrigin = std::string(origin);
    UploadResponse response;
    if (send) {
        response = send(config, {"GET", "/desktop/meeting-detection/windows-targets", "", false});
    } else {
#ifdef _WIN32
        response = request<UploadResponse>(
            config, L"GET", L"/desktop/meeting-detection/windows-targets", "", false, {}, std::nullopt, {},
            std::chrono::steady_clock::now() + std::chrono::seconds(10));
#else
        response.transportFailed = true;
#endif
    }
    out.status = response.status;
    if (!response.transportFailed && !response.nativeError && response.status == 200 &&
        !response.body.empty() && response.body.size() <= 131072) {
        out.ok = true;
        out.bodyJson = std::move(response.body);
    }
    return out;
}

} // namespace graf::windows
