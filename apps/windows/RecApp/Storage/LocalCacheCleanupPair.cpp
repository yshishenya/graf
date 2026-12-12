#include "LocalCacheCleanupPair.h"

#include <limits>

namespace graf::windows {
namespace {
constexpr std::array<std::uint8_t, 16> kNoOperation{};
constexpr std::array<std::uint8_t, 32> kNoDigest{};

bool hasIntent(const CleanupSlot& slot) noexcept {
    return slot.operationId != kNoOperation && slot.baseSha256 != kNoDigest &&
        slot.refsSha256 != kNoDigest && slot.intentSha256 != kNoDigest;
}

bool successor(const CleanupSlot& newer, const CleanupSlot& older) noexcept {
    return older.generation != (std::numeric_limits<std::uint64_t>::max)() &&
        newer.generation == older.generation + 1;
}

bool cleanupPending(const CleanupSlot& slot) noexcept {
    return slot.schema == 3 && slot.hasReceipt && !slot.completed && slot.sealedNormal &&
        slot.generation != 0 && slot.baseGeneration != 0 && slot.baseGeneration < slot.generation;
}

bool cleanupCompleted(const CleanupSlot& slot) noexcept {
    return slot.schema == 3 && slot.hasReceipt && slot.completed && slot.sealedNormal &&
        slot.generation != 0 && slot.baseGeneration != 0 && slot.baseGeneration < slot.generation;
}

// Both pendings must describe one immutable intent. The intent digest covers
// action, base, binding, proof and physical fields; operation and generation are
// checked separately because they are the only values a repeat may extend.
bool sameIntent(const CleanupSlot& selected, const CleanupSlot& peer) noexcept {
    return hasIntent(selected) && hasIntent(peer) && selected.operationId == peer.operationId &&
        selected.baseGeneration == peer.baseGeneration && selected.baseSha256 == peer.baseSha256 &&
        selected.refsSha256 == peer.refsSha256 && selected.intentSha256 == peer.intentSha256;
}

// The first ACK is checked against the full payload it was built from. The full
// slot carries no receipt, so only the base hash and refs can be compared.
bool sameFullBase(const CleanupSlot& pending, const CleanupSlot& full) noexcept {
    return pending.operationId != kNoOperation && pending.intentSha256 != kNoDigest &&
        full.schema == 2 && !full.hasReceipt && pending.baseGeneration == full.generation &&
        pending.baseSha256 == full.payloadSha256 && pending.refsSha256 == full.refsSha256;
}

CleanupPairDecision refuse() noexcept { return {}; }

CleanupPairDecision decide(CleanupPairState state, CleanupPairAction action) noexcept {
    CleanupPairDecision decision;
    decision.state = state;
    decision.action = action;
    return decision;
}

CleanupPairDecision secondAck(const CleanupMediaInventory& media) noexcept {
    if (media.extraEntriesPresent) return refuse();
    if (!media.mediaDirectoryPresent) {
        if (media.contentPresent || media.idBinPresent) return refuse();
        return decide(CleanupPairState::secondAckPending, CleanupPairAction::completeMetadataOnly);
    }
    if (media.contentPresent) {
        // id.bin must still describe the content object that is being removed.
        if (!media.idBinPresent) return refuse();
        return decide(CleanupPairState::secondAckPending, CleanupPairAction::deleteContent);
    }
    if (media.idBinPresent) {
        return decide(CleanupPairState::secondAckPending, CleanupPairAction::deleteIdBin);
    }
    return decide(CleanupPairState::secondAckPending, CleanupPairAction::deleteEmptyDirectory);
}
} // namespace

CleanupPairDecision classifyCleanupPair(
    const CleanupSlot& selected, const CleanupSlot& peer, const CleanupMediaInventory& media) noexcept {
    if (selected.generation == 0 || peer.generation == 0 ||
        selected.generation == (std::numeric_limits<std::uint64_t>::max)()) return refuse();

    // Ordinary package: full writers stay on schema 2 and carry no receipt.
    if (!selected.hasReceipt && !peer.hasReceipt) {
        if (selected.schema != 2 || peer.schema != 2) return refuse();
        return decide(CleanupPairState::fullPackage, CleanupPairAction::none);
    }

    // First ACK: pending g+1 over the exact full g. Media must still be intact.
    if (cleanupPending(selected) && !peer.hasReceipt && successor(selected, peer) &&
        sameFullBase(selected, peer)) {
        if (!media.mediaDirectoryPresent || !media.contentPresent || !media.idBinPresent ||
            media.extraEntriesPresent) return refuse();
        return decide(CleanupPairState::firstAckPending, CleanupPairAction::awaitSecondAck);
    }

    // Second ACK: pending g+2 over pending g+1 with the same intent.
    if (cleanupPending(selected) && cleanupPending(peer) && successor(selected, peer) &&
        sameIntent(selected, peer)) {
        return secondAck(media);
    }

    // Completed g+3 over pending g+2: the receipt differs only by state and the
    // media is actually gone.
    if (cleanupCompleted(selected) && cleanupPending(peer) && successor(selected, peer) &&
        sameIntent(selected, peer)) {
        // Completion is claimed only for actual absence: content, id.bin and the
        // media directory itself are gone.
        if (media.contentPresent || media.idBinPresent || media.mediaDirectoryPresent ||
            media.extraEntriesPresent) return refuse();
        return decide(CleanupPairState::completedAfterPending, CleanupPairAction::noop);
    }

    // Completed over completed: idempotent noop for successive generations.
    if (cleanupCompleted(selected) && cleanupCompleted(peer) && successor(selected, peer) &&
        sameIntent(selected, peer)) {
        if (media.contentPresent || media.idBinPresent || media.mediaDirectoryPresent ||
            media.extraEntriesPresent) return refuse();
        return decide(CleanupPairState::completedIdempotent, CleanupPairAction::noop);
    }

    return refuse();
}

} // namespace graf::windows
