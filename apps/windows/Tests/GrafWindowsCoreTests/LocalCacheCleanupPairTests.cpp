#include "Storage/LocalCacheCleanupPair.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <limits>

using namespace graf::windows;

namespace {
constexpr std::array<std::uint8_t, 32> digest(std::uint8_t seed) {
    std::array<std::uint8_t, 32> value{};
    for (std::size_t i = 0; i < value.size(); ++i) value[i] = static_cast<std::uint8_t>(seed + i);
    return value;
}
constexpr std::array<std::uint8_t, 16> operation(std::uint8_t seed) {
    std::array<std::uint8_t, 16> value{};
    for (std::size_t i = 0; i < value.size(); ++i) value[i] = static_cast<std::uint8_t>(seed + i);
    return value;
}

CleanupSlot full(std::uint64_t generation, std::uint8_t seed) {
    CleanupSlot slot;
    slot.schema = 2;
    slot.generation = generation;
    slot.payloadSha256 = digest(seed);
    slot.refsSha256 = digest(static_cast<std::uint8_t>(seed + 1));
    return slot;
}

CleanupSlot pending(std::uint64_t generation, std::uint64_t baseGeneration, std::uint8_t seed) {
    CleanupSlot slot;
    slot.schema = 3;
    slot.hasReceipt = true;
    slot.generation = generation;
    slot.baseGeneration = baseGeneration;
    slot.operationId = operation(seed);
    slot.baseSha256 = digest(static_cast<std::uint8_t>(seed + 3));
    slot.refsSha256 = digest(static_cast<std::uint8_t>(seed + 1));
    slot.intentSha256 = digest(static_cast<std::uint8_t>(seed + 2));
    slot.payloadSha256 = digest(static_cast<std::uint8_t>(seed + 4));
    return slot;
}

CleanupSlot pendingOverFull(const CleanupSlot& base) {
    CleanupSlot slot = pending(base.generation + 1, base.generation, 10);
    slot.baseSha256 = base.payloadSha256;
    slot.refsSha256 = base.refsSha256;
    return slot;
}

CleanupSlot completedSlot(const CleanupSlot& fromPending) {
    CleanupSlot slot = fromPending;
    slot.completed = true;
    slot.generation = fromPending.generation + 1;
    return slot;
}

CleanupMediaInventory intactMedia() {
    CleanupMediaInventory media;
    media.contentPresent = true;
    media.idBinPresent = true;
    media.mediaDirectoryPresent = true;
    return media;
}

void expect(const CleanupPairDecision& decision, CleanupPairState state, CleanupPairAction action) {
    assert(decision.state == state);
    assert(decision.action == action);
}
} // namespace

int main() {
    const auto fullBase = full(5, 20);

    // Full g / previous peer with no receipt: an ordinary package, no cleanup.
    expect(classifyCleanupPair(fullBase, full(4, 40), intactMedia()),
        CleanupPairState::fullPackage, CleanupPairAction::none);
    expect(classifyCleanupPair(fullBase, full(4, 40), {}),
        CleanupPairState::fullPackage, CleanupPairAction::none);

    // First ACK over the exact full base: delete is forbidden while media is intact.
    const auto first = pendingOverFull(fullBase);
    expect(classifyCleanupPair(first, fullBase, intactMedia()),
        CleanupPairState::firstAckPending, CleanupPairAction::awaitSecondAck);
    assert(!classifyCleanupPair(first, fullBase, intactMedia()).permitsDelete());

    // The first ACK cannot already show a partial absence.
    auto lostContent = intactMedia();
    lostContent.contentPresent = false;
    expect(classifyCleanupPair(first, fullBase, lostContent),
        CleanupPairState::refuse, CleanupPairAction::none);

    // A pending receipt built on a different full payload is not the same intent.
    auto foreignBase = first;
    foreignBase.baseSha256 = digest(99);
    expect(classifyCleanupPair(foreignBase, fullBase, intactMedia()),
        CleanupPairState::refuse, CleanupPairAction::none);

    // Second ACK with intact media: content is the first destructive step.
    auto second = first;
    second.generation = first.generation + 1;
    expect(classifyCleanupPair(second, first, intactMedia()),
        CleanupPairState::secondAckPending, CleanupPairAction::deleteContent);
    assert(classifyCleanupPair(second, first, intactMedia()).permitsDelete());

    // Progressively partial inventory: content gone, then id.bin, then the directory.
    auto contentGone = intactMedia();
    contentGone.contentPresent = false;
    expect(classifyCleanupPair(second, first, contentGone),
        CleanupPairState::secondAckPending, CleanupPairAction::deleteIdBin);

    auto filesGone = contentGone;
    filesGone.idBinPresent = false;
    expect(classifyCleanupPair(second, first, filesGone),
        CleanupPairState::secondAckPending, CleanupPairAction::deleteEmptyDirectory);

    auto directoryGone = filesGone;
    directoryGone.mediaDirectoryPresent = false;
    expect(classifyCleanupPair(second, first, directoryGone),
        CleanupPairState::secondAckPending, CleanupPairAction::completeMetadataOnly);

    // Inventory the contract forbids: extra entries, content without id.bin.
    auto withExtra = intactMedia();
    withExtra.extraEntriesPresent = true;
    expect(classifyCleanupPair(second, first, withExtra),
        CleanupPairState::refuse, CleanupPairAction::none);

    auto contentWithoutId = intactMedia();
    contentWithoutId.idBinPresent = false;
    expect(classifyCleanupPair(second, first, contentWithoutId),
        CleanupPairState::refuse, CleanupPairAction::none);

    // A different immutable receipt (other action, timestamps or physical IDs)
    // must not pass as the same intent.
    auto foreignIntent = second;
    foreignIntent.intentSha256 = digest(200);
    expect(classifyCleanupPair(foreignIntent, first, intactMedia()),
        CleanupPairState::refuse, CleanupPairAction::none);

    // A different operation or a generation gap is not the same cleanup.
    auto foreignOperation = second;
    foreignOperation.operationId = operation(77);
    expect(classifyCleanupPair(foreignOperation, first, intactMedia()),
        CleanupPairState::refuse, CleanupPairAction::none);

    auto gapped = second;
    gapped.generation = first.generation + 2;
    expect(classifyCleanupPair(gapped, first, intactMedia()),
        CleanupPairState::refuse, CleanupPairAction::none);

    // Completed g+3 over pending g+2: success only when the media is actually gone.
    const auto completed = completedSlot(second);
    expect(classifyCleanupPair(completed, second, directoryGone),
        CleanupPairState::completedAfterPending, CleanupPairAction::noop);
    expect(classifyCleanupPair(completed, second, intactMedia()),
        CleanupPairState::refuse, CleanupPairAction::none);

    // Completed over completed: idempotent noop, no second delete.
    const auto laterCompleted = completedSlot(completed);
    expect(classifyCleanupPair(laterCompleted, completed, directoryGone),
        CleanupPairState::completedIdempotent, CleanupPairAction::noop);
    expect(classifyCleanupPair(laterCompleted, completed, filesGone),
        CleanupPairState::refuse, CleanupPairAction::none);

    // A gap between two completed slots is not an idempotent repeat.
    auto completedGap = laterCompleted;
    completedGap.generation = completed.generation + 2;
    expect(classifyCleanupPair(completedGap, completed, directoryGone),
        CleanupPairState::refuse, CleanupPairAction::none);

    // Same generation on both slots is never a valid pair.
    expect(classifyCleanupPair(completed, completed, directoryGone),
        CleanupPairState::refuse, CleanupPairAction::none);

    // A schema 3 payload without a receipt is not an ordinary package.
    auto receiptless = full(6, 60);
    receiptless.schema = 3;
    expect(classifyCleanupPair(receiptless, fullBase, {}),
        CleanupPairState::refuse, CleanupPairAction::none);

    // Generation exhaustion and zero generations refuse.
    auto maxed = second;
    maxed.generation = (std::numeric_limits<std::uint64_t>::max)();
    expect(classifyCleanupPair(maxed, first, intactMedia()),
        CleanupPairState::refuse, CleanupPairAction::none);
    auto zero = first;
    zero.generation = 0;
    expect(classifyCleanupPair(zero, fullBase, intactMedia()),
        CleanupPairState::refuse, CleanupPairAction::none);

    // A non-sealed-normal pending receipt is not a cleanup intent.
    auto unsealed = first;
    unsealed.sealedNormal = false;
    expect(classifyCleanupPair(unsealed, fullBase, intactMedia()),
        CleanupPairState::refuse, CleanupPairAction::none);

    return 0;
}
