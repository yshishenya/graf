#pragma once

#include "VerifiedTargetRegistry.h"
#include "MeetingDetectionTelemetrySync.h"

#include <chrono>
#include <optional>
#include <vector>

namespace graf::windows {

using DetectionClock = std::chrono::steady_clock;

struct TargetObservation {
    VerifiedTargetIdentity identity;
    std::uint32_t processId = 0;
    std::uint64_t processCreatedAt = 0;
    bool hasRenderStream = false;
    bool hasCaptureStream = false;
    bool signatureVerified = false;
    std::string publisherSubject;
    std::string executableName;
    std::string detectedMeetingTitle;
    std::string detectedTitleSource;
    std::string detectedServiceFamily;
    bool isPublisherVerified = false;
    bool isBrowserTarget = false;
    bool isHeuristic = false;
};

enum class TargetDetectionStatus { ready, noVerifiedTargets, platformUnavailable, enumerationFailed };

struct TargetDetectionSnapshot {
    TargetDetectionStatus status = TargetDetectionStatus::platformUnavailable;
    DetectionClock::time_point observedAt{};
    std::vector<TargetObservation> observations;
    // Privacy-safe unknown candidate signals (never included in observations/prompts).
    std::vector<UnknownWindowsPublisherSignal> unknownPublisherSignals;
    std::vector<UnknownBrowserDomainSignal> unknownBrowserDomainSignals;
};

class WindowsTargetDetector final {
public:
    // Call off the UI thread. Initializes a scoped MTA; no audio is captured and
    // no processes are enrolled. Empty/unavailable evidence always fails closed.
    [[nodiscard]] static TargetDetectionSnapshot snapshot(const VerifiedTargetRegistry& registry);
    // Read-only proof for a known installed process, NOT approval/enrollment.
    // No displayName: a process name never establishes trust.
    [[nodiscard]] static std::optional<TargetObservation> inspectProcess(std::uint32_t processId);
    [[nodiscard]] static bool isPromptCandidate(const TargetObservation& observation,
                                               const VerifiedTargetRegistry& registry) noexcept;
};

} // namespace graf::windows
