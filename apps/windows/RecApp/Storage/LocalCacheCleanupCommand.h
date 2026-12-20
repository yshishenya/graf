#pragma once

#include "LocalCacheCleanupPair.h"
#include "ProtectedCustodyMetadata.h"
#include "../Upload/DesktopHttpTransport.h"

#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace graf::windows {

// T129: derive a LocalCacheCleanupPair slot descriptor from a decoded package
// value and its canonical serialized payload bytes.
[[nodiscard]] CleanupSlot cleanupSlotFromPackageValue(
    const CustodyPackageValue& value,
    const CustodyBytes& payloadBytes) noexcept;

// T129: classify two metadata slots and the media directory inventory.
[[nodiscard]] CleanupPairDecision classifyPackageCleanupState(
    const CustodyPackageValue& selected,
    const CustodyBytes& selectedBytes,
    const CustodyPackageValue& peer,
    const CustodyBytes& peerBytes,
    const CleanupMediaInventory& media) noexcept;

[[nodiscard]] inline bool isPartialWavCleared(const CleanupPairDecision& decision) noexcept {
    return decision.state == CleanupPairState::completedAfterPending ||
        decision.state == CleanupPairState::completedIdempotent;
}

// T129: build the next v3 CustodyPackageValue for pending (g+1, g+2) or completed (g+3).
[[nodiscard]] std::optional<CustodyPackageValue> buildCleanupTransitionPackage(
    const CustodyPackageValue& current,
    const CustodyBytes& currentBytes,
    const CustodyLocalCacheCleanup& receiptTemplate,
    CustodyLocalCacheState nextState) noexcept;

enum class LocalCacheCleanupStatus {
    completed,
    alreadyCompleted,
    kept,
    refused,
    failed,
};

// Content-safe outcome for T130/FR-013: contains only fingerprint, reason code,
// and freed byte count — never local paths or meeting titles.
struct LocalCacheCleanupOutcome {
    LocalCacheCleanupStatus status = LocalCacheCleanupStatus::kept;
    std::string reasonCode;
    std::uint64_t freedBytes = 0;
    CustodyId operationId{};
};

struct LocalCacheSlotSnapshot {
    CustodyPackageValue value;
    CustodyBytes payloadBytes;
};

struct LocalCacheDualSlotState {
    LocalCacheSlotSnapshot selected;
    LocalCacheSlotSnapshot peer;
    CleanupMediaInventory media;
    std::uint64_t mediaContentBytes = 0;
};

class LocalCacheCleanupStore {
public:
    virtual ~LocalCacheCleanupStore() = default;
    [[nodiscard]] virtual std::optional<LocalCacheDualSlotState> readState() = 0;
    [[nodiscard]] virtual bool writeNextSlot(
        const CustodyPackageValue& nextValue,
        CustodyBytes& outWrittenBytes) = 0;
    [[nodiscard]] virtual bool deleteMediaContent() = 0;
    [[nodiscard]] virtual bool deleteMediaIdBin() = 0;
    [[nodiscard]] virtual bool deleteEmptyMediaDirectory() = 0;
};

// T130: execute the single WAV-only cleanup command using fresh server proof and
// the T129 two-slot state machine. Never touches playback M4A or manifest.
[[nodiscard]] LocalCacheCleanupOutcome executeLocalCacheWavCleanup(
    LocalCacheCleanupStore& store,
    const ProtectedDesktopHttpConfig& httpConfig,
    const LocalCacheProofQuery& proofQuery,
    const LocalCacheServerProof& proof,
    const CustodyLocalCacheCleanup& receiptTemplate,
    std::uint64_t nowMs);

// T132: bounded automatic eviction configuration and candidate selection.
struct LocalCacheEvictionConfig {
    bool enabled = true;
    std::uint64_t cacheLimitBytes = 5ULL * 1024 * 1024 * 1024;
    std::uint32_t warningPercent = 80;
    std::uint32_t criticalPercent = 95;
    std::uint64_t minAgeMs = 7ULL * 24 * 3600 * 1000;
    std::uint64_t diskReserveCapBytes = 10ULL * 1024 * 1024 * 1024;
    std::uint32_t diskReservePercent = 10;
};

struct LocalCacheEvictionCandidate {
    std::string localRecordingId;
    std::uint64_t finalizedAtMs = 0;
    std::uint64_t wavBytes = 0;
    bool isActiveRecording = false;
    bool isUploadedFinalized = false;
    bool hasEligibleProof = false;
};

[[nodiscard]] std::uint64_t computeDiskReserveBytes(
    std::uint64_t totalDiskBytes,
    const LocalCacheEvictionConfig& config) noexcept;

[[nodiscard]] std::vector<std::string> selectAutoEvictionCandidates(
    const std::vector<LocalCacheEvictionCandidate>& candidates,
    std::uint64_t currentCacheBytes,
    std::uint64_t freeDiskBytes,
    std::uint64_t totalDiskBytes,
    std::uint64_t nowMs,
    const LocalCacheEvictionConfig& config);

struct LocalCacheAutoEvictionResult {
    std::size_t attemptedCount = 0;
    std::size_t completedCount = 0;
    std::uint64_t freedBytes = 0;
};

[[nodiscard]] LocalCacheAutoEvictionResult runAutoEviction(
    const std::vector<LocalCacheEvictionCandidate>& candidates,
    std::uint64_t currentCacheBytes,
    std::uint64_t freeDiskBytes,
    std::uint64_t totalDiskBytes,
    std::uint64_t nowMs,
    const LocalCacheEvictionConfig& config,
    const std::function<LocalCacheCleanupOutcome(std::string_view localRecordingId)>& runCleanup);

} // namespace graf::windows
