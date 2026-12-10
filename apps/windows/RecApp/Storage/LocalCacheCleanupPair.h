#pragma once

#include <array>
#include <cstdint>

namespace graf::windows {

// One metadata slot as the T130 cleanup command reads it. The caller fills this
// from the actual payload; the classifier performs no I/O and no mutation.
struct CleanupSlot {
    std::uint32_t schema = 2;
    std::uint64_t generation = 0;
    bool hasReceipt = false;
    bool completed = false;
    bool sealedNormal = true;
    std::array<std::uint8_t, 16> operationId{};
    std::uint64_t baseGeneration = 0;
    // Canonical SHA-256 of this slot's payload bytes as the codec writes them.
    std::array<std::uint8_t, 32> payloadSha256{};
    // Receipt fields; zero for a slot without a receipt.
    std::array<std::uint8_t, 32> baseSha256{};
    std::array<std::uint8_t, 32> refsSha256{};
    // Canonical hash of every immutable receipt field except state and
    // generation: action, base, binding, proof and physical inventory. A pair
    // with different timestamps or object IDs must not look like one intent.
    std::array<std::uint8_t, 32> intentSha256{};
};

// Fixed media inventory of the recording directory. `extraEntriesPresent` covers
// anything the contract forbids: extra files, subdirectories, ADS, links.
struct CleanupMediaInventory {
    bool contentPresent = false;
    bool idBinPresent = false;
    bool mediaDirectoryPresent = false;
    bool extraEntriesPresent = false;
};

enum class CleanupPairState {
    fullPackage,             // full g / previous peer: ordinary package
    firstAckPending,         // pending g+1 / full g: delete forbidden
    secondAckPending,        // pending g+2 / pending g+1: delete may start
    completedAfterPending,   // completed g+3 / pending g+2: UI success
    completedIdempotent,     // completed / completed: noop
    refuse,                  // inconsistent or unsafe pair
};

enum class CleanupPairAction {
    none,                    // full package; no cleanup
    awaitSecondAck,          // first ACK only; media must stay
    deleteContent,           // content.packed-v2 first
    deleteIdBin,             // content already absent; delete id.bin next
    deleteEmptyDirectory,    // both files absent; remove the empty media dir
    completeMetadataOnly,    // media directory already absent
    noop,                    // already completed
};

struct CleanupPairDecision {
    CleanupPairState state = CleanupPairState::refuse;
    CleanupPairAction action = CleanupPairAction::none;
    [[nodiscard]] bool permitsDelete() const noexcept {
        return action == CleanupPairAction::deleteContent || action == CleanupPairAction::deleteIdBin ||
            action == CleanupPairAction::deleteEmptyDirectory;
    }
};

// Contract §4: classify the selected slot against its peer and the media
// inventory. Returns `refuse` for every pair the contract does not list, for bad
// generations and for an inventory that contradicts the receipt. The caller
// still owns proof freshness, queue/scope/epoch fences and physical identity.
[[nodiscard]] CleanupPairDecision classifyCleanupPair(
    const CleanupSlot& selected, const CleanupSlot& peer, const CleanupMediaInventory& media) noexcept;

} // namespace graf::windows
