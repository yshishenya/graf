#pragma once

#include "VerifiedTargetRegistry.h"
#include "../Upload/DesktopApiClient.h"

#include <chrono>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace graf::windows {

struct RegistryFetchResponse {
    std::uint32_t status = 0;
    bool notModified = false;
    std::string etag;
    std::string body;
    bool transportFailed = false;
    std::uint32_t nativeError = 0;
    std::optional<std::int64_t> authExpiresAt = std::nullopt;
};

struct CachedRegistryEnvelope {
    std::string etag;
    std::string body;
};

// Pure testable schedule controller matching macOS cadence:
// startup, window activation/wake, and every 1 hour, with backoff on transient errors.
class RegistrySyncScheduler final {
public:
    static constexpr std::chrono::seconds refreshInterval{3600};
    static constexpr std::chrono::seconds initialBackoff{60};
    static constexpr std::chrono::seconds maxBackoff{3600};

    [[nodiscard]] bool shouldFetch(std::chrono::steady_clock::time_point now,
                                   bool force = false) const noexcept;
    void markInFlight(std::chrono::steady_clock::time_point now) noexcept;
    void markSuccess(std::chrono::steady_clock::time_point now) noexcept;
    void markFailure(std::chrono::steady_clock::time_point now, std::uint32_t httpStatus) noexcept;
    void resetForAuthChange() noexcept;
    [[nodiscard]] bool authRejected() const noexcept { return authRejected_; }
    [[nodiscard]] bool inFlight() const noexcept { return inFlight_; }

private:
    bool hasAttempted_ = false;
    bool inFlight_ = false;
    bool authRejected_ = false;
    std::uint32_t failureCount_ = 0;
    std::chrono::steady_clock::time_point nextAllowedAt_{};
};

class MeetingTargetRegistrySync final {
public:
    static constexpr std::string_view targetRegistryPath = "/api/v1/desktop/meeting-detection/target-registry";
    static constexpr std::size_t maxResponseBytes = 2 * 1024 * 1024;

    // Pure JSON decoder & validator: updates remote publisher rules, browser hosts,
    // and non-target rules while preserving immutable Tier-1 SHA-256 pins.
    [[nodiscard]] static bool decodeAndApply(std::string_view json,
                                             std::string_view etagHeader,
                                             VerifiedTargetRegistry& registry);

    // Atomic disk cache helpers (temp file + replace).
    [[nodiscard]] static std::optional<CachedRegistryEnvelope> loadCache(const std::string& path);
    [[nodiscard]] static bool saveCache(const std::string& path,
                                        std::string_view etag,
                                        std::string_view body);
    [[nodiscard]] static std::string defaultCachePath();

    // HTTPS WinHTTP GET with If-None-Match (no redirects, no cookies, 5s timeouts).
    [[nodiscard]] static RegistryFetchResponse fetchRemote(const DesktopHttpConfig& config,
                                                           std::string_view ifNoneMatch);
};

} // namespace graf::windows
