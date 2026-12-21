#pragma once

#include "../Upload/DesktopApiClient.h"

#include <chrono>
#include <cstdint>
#include <functional>
#include <string>
#include <string_view>
#include <vector>

namespace graf::windows {

struct MeetingDetectionTelemetryPreferenceStore {
    // Returns true (enabled) when unset or unreadable on fresh installs.
    std::function<bool()> read;
    std::function<bool(bool)> write;
    [[nodiscard]] static MeetingDetectionTelemetryPreferenceStore native();
};

struct UnknownWindowsPublisherSignal {
    std::string executableName;
    std::string publisherSubject;
    std::string publisherCertSha256;
    std::string displayName;
    int candidateScore = 4;
    int stableObservationCount = 1;
    int manualRecordNearbyCount = 0;
    int calendarOrJoinHintCount = 0;
    int userRememberedCount = 0;
};

struct UnknownBrowserDomainSignal {
    std::string domain;
    int candidateScore = 4;
    int stableObservationCount = 1;
    int manualRecordNearbyCount = 0;
    int calendarOrJoinHintCount = 0;
    int userRememberedCount = 0;
};

struct TelemetryUploadResponse {
    std::uint32_t status = 0;
    bool accepted = false;
    bool transportFailed = false;
    std::uint32_t nativeError = 0;
};

// Privacy-strict daily rollup collector and WinHTTP uploader for Windows.
// Sends only signed exe+publisher+certSha256 and bare browser hostnames
// (zero window titles, zero URLs, zero paths, zero query strings).
class MeetingDetectionTelemetrySync final {
public:
    static constexpr std::string_view telemetryPath = "/api/v1/desktop/meeting-detection/telemetry";
    static constexpr std::chrono::seconds uploadInterval{24 * 3600};

    [[nodiscard]] static bool isSafeBareDomain(std::string_view value) noexcept;
    [[nodiscard]] static bool isSafeExecutableName(std::string_view value) noexcept;
    [[nodiscard]] static bool isSafeSha256Hex(std::string_view value) noexcept;

    void recordWindowsPublisher(UnknownWindowsPublisherSignal signal, bool uploadAllowed);
    void recordBrowserDomain(UnknownBrowserDomainSignal signal, bool uploadAllowed);

    [[nodiscard]] bool hasPendingSignals() const noexcept {
        return !publisherSignals_.empty() || !browserSignals_.empty();
    }
    [[nodiscard]] bool shouldUpload(std::chrono::steady_clock::time_point now,
                                    bool uploadAllowed) const noexcept;
    void markInFlight() noexcept { inFlight_ = true; }
    void markResult(std::uint32_t httpStatus, std::chrono::steady_clock::time_point now) noexcept;
    void clearPendingSignals() noexcept;
    void resetForAuthChange() noexcept;
    [[nodiscard]] bool authRejected() const noexcept { return authRejected_; }

    // Builds server-compatible JSON payload for POST /api/v1/desktop/meeting-detection/telemetry.
    [[nodiscard]] std::string buildPayloadJson(std::string_view clientVersion,
                                               std::string_view osVersionMajor,
                                               std::string_view registryVersion,
                                               std::string_view windowStartIso,
                                               std::string_view windowEndIso) const;
    [[nodiscard]] static std::string buildIdempotencyKey(std::string_view dayKey,
                                                         std::string_view payloadJson);
    void clearPendingAfterUpload(std::chrono::steady_clock::time_point now) noexcept;

    [[nodiscard]] static TelemetryUploadResponse postTelemetry(const DesktopHttpConfig& config,
                                                               std::string_view idempotencyKey,
                                                               std::string_view jsonBody);

private:
    std::vector<UnknownWindowsPublisherSignal> publisherSignals_;
    std::vector<UnknownBrowserDomainSignal> browserSignals_;
    bool uploadedOnce_ = false;
    bool inFlight_ = false;
    bool authRejected_ = false;
    std::uint32_t failureCount_ = 0;
    std::chrono::steady_clock::time_point nextAttemptAt_{};
    std::chrono::steady_clock::time_point lastUploadAt_{};
};

} // namespace graf::windows
