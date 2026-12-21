#include "MeetingDetectionTelemetrySync.h"

#include <algorithm>
#include <cctype>
#include <sstream>

#ifdef _WIN32
#include "../Upload/DesktopHttpTransport.h"
#include <windows.h>
#include <winhttp.h>
#include <memory>
#endif

namespace graf::windows {
namespace {

std::string toLowerAscii(std::string_view s) {
    std::string out;
    out.reserve(s.size());
    for (unsigned char c : s) out.push_back(static_cast<char>(c >= 'A' && c <= 'Z' ? c - 'A' + 'a' : c));
    return out;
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

bool isIpv4(std::string_view s) noexcept {
    int dots = 0;
    for (unsigned char c : s) {
        if (c == '.') ++dots;
        else if (c < '0' || c > '9') return false;
    }
    return dots == 3;
}

bool containsForbiddenToken(std::string_view s) noexcept {
    const auto lower = toLowerAscii(s);
    for (const std::string_view token : {
            "http://", "https://", "pwd=", "passcode", "secret", "password",
            "token=", "bearer ", "x-amz-", "signed_url", "authorization:",
            "raw_audio", "transcript_text", "meeting content", "@"
        }) {
        if (lower.find(token) != std::string::npos) return true;
    }
    return false;
}

bool isIntranetTld(std::string_view lower) noexcept {
    for (const std::string_view suffix : {".local", ".internal", ".lan", ".home.arpa", ".invalid", ".localhost"}) {
        if (lower.size() >= suffix.size() &&
            lower.compare(lower.size() - suffix.size(), suffix.size(), suffix) == 0) {
            return true;
        }
    }
    return false;
}

std::uint64_t fnv1a64(std::string_view data) noexcept {
    std::uint64_t hash = 14695981039346656037ULL;
    for (unsigned char c : data) {
        hash ^= c;
        hash *= 1099511628211ULL;
    }
    return hash;
}

} // namespace

bool MeetingDetectionTelemetrySync::isSafeBareDomain(std::string_view value) noexcept {
    if (value.size() < 3 || value.size() > 200) return false;
    if (value.find("..") != std::string_view::npos ||
        value.find_first_of("/?#@: ") != std::string_view::npos ||
        value.find('.') == std::string_view::npos ||
        value.front() == '.' || value.back() == '.' ||
        value.front() == '-' || value.back() == '-' ||
        isIpv4(value) || isIntranetTld(toLowerAscii(value)) || containsForbiddenToken(value)) {
        return false;
    }
    std::size_t pos = 0;
    while (pos < value.size()) {
        const std::size_t dot = value.find('.', pos);
        const std::size_t end = dot == std::string_view::npos ? value.size() : dot;
        const std::string_view label = value.substr(pos, end - pos);
        if (label.empty() || label.front() == '-' || label.back() == '-') {
            return false;
        }
        for (unsigned char c : label) {
            const bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                (c >= '0' && c <= '9') || c == '-';
            if (!ok) return false;
        }
        if (dot == std::string_view::npos) break;
        pos = dot + 1;
    }
    return true;
}

bool MeetingDetectionTelemetrySync::isSafeExecutableName(std::string_view value) noexcept {
    if (value.size() < 5 || value.size() > 120) return false;
    const auto lower = toLowerAscii(value);
    if (lower.compare(lower.size() - 4, 4, ".exe") != 0) return false;
    if (value.find_first_of("\\/:*?\"<>|@") != std::string_view::npos) return false;
    return std::all_of(value.begin(), value.end(), [](unsigned char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
            (c >= '0' && c <= '9') || c == '_' || c == '.' || c == '-' || c == ' ';
    });
}

bool MeetingDetectionTelemetrySync::isSafeSha256Hex(std::string_view value) noexcept {
    return value.size() == 64 && std::all_of(value.begin(), value.end(), [](unsigned char c) {
        return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
    });
}

void MeetingDetectionTelemetrySync::recordWindowsPublisher(UnknownWindowsPublisherSignal signal, bool uploadAllowed) {
    if (!uploadAllowed) return;
    signal.publisherCertSha256 = toLowerAscii(signal.publisherCertSha256);
    if (signal.executableName.size() >= 4) {
        auto tail = toLowerAscii(signal.executableName.substr(signal.executableName.size() - 4));
        if (tail == ".exe") {
            signal.executableName.replace(signal.executableName.size() - 4, 4, ".exe");
        }
    }
    if (!isSafeExecutableName(signal.executableName) ||
        !isSafeSha256Hex(signal.publisherCertSha256) ||
        signal.publisherSubject.size() < 2 || signal.publisherSubject.size() > 160 ||
        containsForbiddenToken(signal.publisherSubject) ||
        signal.displayName.empty() || signal.displayName.size() > 80 ||
        containsForbiddenToken(signal.displayName) ||
        signal.candidateScore < 4) {
        return;
    }
    const auto clampSignal = [](UnknownWindowsPublisherSignal& s) noexcept {
        s.stableObservationCount = std::clamp(s.stableObservationCount, 0, 500);
        s.manualRecordNearbyCount = std::clamp(s.manualRecordNearbyCount, 0, 50);
        s.calendarOrJoinHintCount = std::clamp(s.calendarOrJoinHintCount, 0, 50);
        s.userRememberedCount = std::clamp(s.userRememberedCount, 0, 1);
    };
    clampSignal(signal);
    const auto exeLower = toLowerAscii(signal.executableName);
    for (auto& existing : publisherSignals_) {
        if (toLowerAscii(existing.executableName) == exeLower &&
            existing.publisherCertSha256 == signal.publisherCertSha256) {
            existing.candidateScore = std::max(existing.candidateScore, signal.candidateScore);
            existing.stableObservationCount = std::min(500, existing.stableObservationCount + signal.stableObservationCount);
            existing.manualRecordNearbyCount = std::min(50, existing.manualRecordNearbyCount + signal.manualRecordNearbyCount);
            existing.calendarOrJoinHintCount = std::min(50, existing.calendarOrJoinHintCount + signal.calendarOrJoinHintCount);
            existing.userRememberedCount = std::min(1, existing.userRememberedCount + signal.userRememberedCount);
            return;
        }
    }
    if (publisherSignals_.size() < 50) {
        publisherSignals_.push_back(std::move(signal));
    }
}

void MeetingDetectionTelemetrySync::recordBrowserDomain(UnknownBrowserDomainSignal signal, bool uploadAllowed) {
    if (!uploadAllowed) return;
    signal.domain = toLowerAscii(signal.domain);
    if (!isSafeBareDomain(signal.domain) || signal.candidateScore < 4) return;
    signal.stableObservationCount = std::clamp(signal.stableObservationCount, 0, 500);
    signal.manualRecordNearbyCount = std::clamp(signal.manualRecordNearbyCount, 0, 50);
    signal.calendarOrJoinHintCount = std::clamp(signal.calendarOrJoinHintCount, 0, 50);
    signal.userRememberedCount = std::clamp(signal.userRememberedCount, 0, 1);
    for (auto& existing : browserSignals_) {
        if (existing.domain == signal.domain) {
            existing.candidateScore = std::max(existing.candidateScore, signal.candidateScore);
            existing.stableObservationCount = std::min(500, existing.stableObservationCount + signal.stableObservationCount);
            existing.manualRecordNearbyCount = std::min(50, existing.manualRecordNearbyCount + signal.manualRecordNearbyCount);
            existing.calendarOrJoinHintCount = std::min(50, existing.calendarOrJoinHintCount + signal.calendarOrJoinHintCount);
            existing.userRememberedCount = std::min(1, existing.userRememberedCount + signal.userRememberedCount);
            return;
        }
    }
    if (browserSignals_.size() < 50) {
        browserSignals_.push_back(std::move(signal));
    }
}

bool MeetingDetectionTelemetrySync::shouldUpload(std::chrono::steady_clock::time_point now,
                                                 bool uploadAllowed) const noexcept {
    if (!uploadAllowed || !hasPendingSignals() || inFlight_ || authRejected_) return false;
    if (now < nextAttemptAt_) return false;
    return !uploadedOnce_ || (now - lastUploadAt_ >= uploadInterval);
}

void MeetingDetectionTelemetrySync::markResult(std::uint32_t httpStatus,
                                               std::chrono::steady_clock::time_point now) noexcept {
    inFlight_ = false;
    if (httpStatus == 200 || httpStatus == 201) {
        clearPendingAfterUpload(now);
        return;
    }
    if (httpStatus == 401 || httpStatus == 403) {
        authRejected_ = true;
        return;
    }
    if (httpStatus == 400 || httpStatus == 422) {
        // Drop invalid/rejected payload instead of retrying endlessly.
        publisherSignals_.clear();
        browserSignals_.clear();
        nextAttemptAt_ = now + std::chrono::hours(1);
        return;
    }
    if (httpStatus == 429) {
        // Keep signals and defer until the next daily window.
        nextAttemptAt_ = now + uploadInterval;
        return;
    }
    ++failureCount_;
    auto delay = std::chrono::seconds(60);
    for (std::uint32_t i = 1; i < std::min<std::uint32_t>(failureCount_, 8); ++i) {
        delay = std::min(delay * 2, std::chrono::seconds(3600));
    }
    nextAttemptAt_ = now + delay;
}

MeetingDetectionTelemetryPreferenceStore MeetingDetectionTelemetryPreferenceStore::native() {
#ifdef _WIN32
    constexpr auto key = L"Software\\GRAF\\Windows\\MeetingDetection";
    constexpr auto name = L"MeetingTelemetryUploadAllowed";
    return {
        [key, name]() -> bool {
            DWORD value = 1;
            DWORD bytes = sizeof(value);
            if (RegGetValueW(HKEY_CURRENT_USER, key, name, RRF_RT_REG_DWORD, nullptr, &value, &bytes) != ERROR_SUCCESS) {
                return true;
            }
            return value != 0;
        },
        [key, name](bool enabled) -> bool {
            HKEY handle = nullptr;
            if (RegCreateKeyExW(HKEY_CURRENT_USER, key, 0, nullptr, 0, KEY_SET_VALUE, nullptr, &handle, nullptr) != ERROR_SUCCESS) {
                return false;
            }
            DWORD value = enabled ? 1U : 0U;
            const auto result = RegSetValueExW(
                handle, name, 0, REG_DWORD, reinterpret_cast<const BYTE*>(&value), sizeof(value));
            RegCloseKey(handle);
            return result == ERROR_SUCCESS;
        }
    };
#else
    return {[] { return true; }, [](bool) { return false; }};
#endif
}

void MeetingDetectionTelemetrySync::clearPendingSignals() noexcept {
    publisherSignals_.clear();
    browserSignals_.clear();
}

void MeetingDetectionTelemetrySync::resetForAuthChange() noexcept {
    inFlight_ = false;
    authRejected_ = false;
    failureCount_ = 0;
    nextAttemptAt_ = {};
}

std::string MeetingDetectionTelemetrySync::buildPayloadJson(std::string_view clientVersion,
                                                            std::string_view osVersionMajor,
                                                            std::string_view registryVersion,
                                                            std::string_view windowStartIso,
                                                            std::string_view windowEndIso) const {
    std::ostringstream out;
    out << "{\"schemaVersion\":1"
        << ",\"clientVersion\":\"" << jsonEscape(clientVersion) << "\""
        << ",\"platform\":\"windows\""
        << ",\"osVersionMajor\":\"" << jsonEscape(osVersionMajor) << "\""
        << ",\"registryVersion\":\"" << jsonEscape(registryVersion) << "\""
        << ",\"candidateFilterVersion\":\"1.0\""
        << ",\"createdAt\":\"" << jsonEscape(windowEndIso) << "\""
        << ",\"rollupWindow\":{\"bucket\":\"day\",\"startedAt\":\"" << jsonEscape(windowStartIso)
        << "\",\"endedAt\":\"" << jsonEscape(windowEndIso) << "\"}"
        << ",\"policy\":{\"detectionMode\":\"detect_and_ask\",\"uploadMode\":\"automatic_candidate_upload\",\"unknownIdentityUploadAllowed\":true}"
        << ",\"targetRollups\":[]"
        << ",\"unknownNativeAppRollups\":[]"
        << ",\"unknownBrowserDomainRollups\":[";
    for (std::size_t i = 0; i < browserSignals_.size(); ++i) {
        const auto& s = browserSignals_[i];
        if (i > 0) out << ",";
        out << "{\"identityMode\":\"raw_candidate_allowed\""
            << ",\"uploadEligibility\":\"server_candidate_upload\""
            << ",\"candidateScore\":" << std::min(20, std::max(4, s.candidateScore))
            << ",\"candidateReasons\":[\"stable_mic_duration\"]"
            << ",\"stableObservationCount\":" << std::max(0, s.stableObservationCount)
            << ",\"manualRecordNearbyCount\":" << std::max(0, s.manualRecordNearbyCount)
            << ",\"calendarOrJoinHintCount\":" << std::max(0, s.calendarOrJoinHintCount)
            << ",\"userRememberedCount\":" << std::max(0, s.userRememberedCount)
            << ",\"domain\":\"" << jsonEscape(s.domain) << "\"}";
    }
    out << "],\"unknownWindowsPublisherRollups\":[";
    for (std::size_t i = 0; i < publisherSignals_.size(); ++i) {
        const auto& s = publisherSignals_[i];
        if (i > 0) out << ",";
        out << "{\"identityMode\":\"raw_candidate_allowed\""
            << ",\"uploadEligibility\":\"server_candidate_upload\""
            << ",\"candidateScore\":" << std::min(20, std::max(4, s.candidateScore))
            << ",\"candidateReasons\":[\"stable_mic_duration\"]"
            << ",\"stableObservationCount\":" << std::max(0, s.stableObservationCount)
            << ",\"manualRecordNearbyCount\":" << std::max(0, s.manualRecordNearbyCount)
            << ",\"calendarOrJoinHintCount\":" << std::max(0, s.calendarOrJoinHintCount)
            << ",\"userRememberedCount\":" << std::max(0, s.userRememberedCount)
            << ",\"executableName\":\"" << jsonEscape(s.executableName) << "\""
            << ",\"publisherSubject\":\"" << jsonEscape(s.publisherSubject) << "\""
            << ",\"publisherCertSha256\":\"" << jsonEscape(s.publisherCertSha256) << "\""
            << ",\"displayName\":\"" << jsonEscape(s.displayName) << "\"}";
    }
    out << "],\"resourceRollup\":{\"parserRestartCount\":0,\"droppedEventCount\":0"
        << ",\"diskBytesWritten\":0,\"uploadAttemptCount\":1}}";
    return out.str();
}

std::string MeetingDetectionTelemetrySync::buildIdempotencyKey(std::string_view dayKey,
                                                               std::string_view payloadJson) {
    const auto h1 = fnv1a64(payloadJson);
    const auto h2 = fnv1a64(dayKey);
    std::ostringstream out;
    out << "win-md-" << dayKey << "-" << std::hex << h1 << "-" << h2;
    return out.str();
}

void MeetingDetectionTelemetrySync::clearPendingAfterUpload(std::chrono::steady_clock::time_point now) noexcept {
    publisherSignals_.clear();
    browserSignals_.clear();
    uploadedOnce_ = true;
    inFlight_ = false;
    failureCount_ = 0;
    nextAttemptAt_ = now + uploadInterval;
    lastUploadAt_ = now;
}

TelemetryUploadResponse MeetingDetectionTelemetrySync::postTelemetry(const DesktopHttpConfig& config,
                                                                     std::string_view idempotencyKey,
                                                                     std::string_view jsonBody) {
    TelemetryUploadResponse result;
#ifdef _WIN32
    if (jsonBody.empty() || jsonBody.size() > 256 * 1024 ||
        config.baseOrigin.size() > 2048 ||
        config.baseOrigin.find_first_of("\r\n\t @?#") != std::string::npos ||
        idempotencyKey.empty() || idempotencyKey.find_first_of("\r\n") != std::string_view::npos) {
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
    const std::wstring path(telemetryPath.begin(), telemetryPath.end());
    Handle request(WinHttpOpenRequest(connection.get(), L"POST", path.c_str(), nullptr,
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
    const std::string headers = "Content-Type: application/json\r\nAccept: application/json\r\n"
        "X-Auth-Session: " + config.sessionToken +
        "\r\nX-Workspace-Id: " + config.workspaceId +
        "\r\nIdempotency-Key: " + std::string(idempotencyKey) + "\r\n";
    const std::wstring wide(headers.begin(), headers.end());
    const auto bodySize = static_cast<DWORD>(jsonBody.size());
    if (!WinHttpSendRequest(request.get(), wide.c_str(), static_cast<DWORD>(wide.size()),
                            const_cast<char*>(jsonBody.data()), bodySize, bodySize, 0) ||
        !WinHttpReceiveResponse(request.get(), nullptr)) {
        result.transportFailed = true;
        result.nativeError = GetLastError();
        return result;
    }
    DWORD status = 0, bytes = sizeof(status);
    if (WinHttpQueryHeaders(request.get(), WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                            WINHTTP_HEADER_NAME_BY_INDEX, &status, &bytes, WINHTTP_NO_HEADER_INDEX)) {
        result.status = status;
        result.accepted = (status == 200 || status == 201);
    } else {
        result.transportFailed = true;
    }
#else
    (void)config;
    (void)idempotencyKey;
    (void)jsonBody;
    result.transportFailed = true;
#endif
    return result;
}

} // namespace graf::windows
