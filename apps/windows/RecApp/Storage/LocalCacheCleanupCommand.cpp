#include "LocalCacheCleanupCommand.h"

#include "Sha256.h"

#include <algorithm>
#include <cstring>

namespace graf::windows {
namespace {

std::string_view bytesAsStringView(const CustodyBytes& bytes) noexcept {
    return std::string_view(reinterpret_cast<const char*>(bytes.data()), bytes.size());
}

template <typename T>
void appendPod(std::string& out, const T& value) {
    out.append(reinterpret_cast<const char*>(&value), sizeof(value));
}

std::array<std::uint8_t, 32> computeRefsSha256(const CustodyPackageValue& value) {
    std::string material;
    material.reserve(256);
    material.append("refs-v1");
    appendPod(material, value.refCount);
    for (std::size_t i = 0; i < value.refCount && i < value.refs.size(); ++i) {
        const auto& r = value.refs[i];
        appendPod(material, r.role);
        material.append(reinterpret_cast<const char*>(r.objectId.data()), r.objectId.size());
        appendPod(material, r.sealed);
        appendPod(material, r.packed);
        const std::uint64_t gen = r.generation.value_or(0);
        const std::uint64_t len = r.length.value_or(0);
        appendPod(material, gen);
        appendPod(material, len);
        if (r.sha256) {
            material.append(reinterpret_cast<const char*>(r.sha256->data()), r.sha256->size());
        }
    }
    return sha256Digest(material);
}

std::array<std::uint8_t, 32> computeIntentSha256(const CustodyLocalCacheCleanup& c) {
    std::string material;
    material.reserve(512);
    material.append("intent-v1");
    material.append(reinterpret_cast<const char*>(c.operationId.data()), c.operationId.size());
    appendPod(material, c.action);
    appendPod(material, c.baseGeneration);
    material.append(reinterpret_cast<const char*>(c.baseSha256.data()), c.baseSha256.size());
    material.append(c.binding.ownerUserId.data(), c.binding.ownerUserId.size());
    material.append(c.binding.ownerWorkspaceId.data(), c.binding.ownerWorkspaceId.size());
    material.append(c.binding.deviceId.data(), c.binding.deviceId.size());
    material.append(reinterpret_cast<const char*>(c.binding.originSha256.data()), c.binding.originSha256.size());
    material.append(reinterpret_cast<const char*>(c.binding.queueSha256.data()), c.binding.queueSha256.size());
    material.append(reinterpret_cast<const char*>(c.binding.queueObjectId.data()), c.binding.queueObjectId.size());
    appendPod(material, c.binding.queueGeneration);
    material.append(c.proof.meetingId.data(), c.proof.meetingId.size());
    material.append(c.proof.mediaRevisionId.data(), c.proof.mediaRevisionId.size());
    material.append(c.proof.finalizedUploadSessionId.data(), c.proof.finalizedUploadSessionId.size());
    appendPod(material, c.proof.fetchedAtMs);
    appendPod(material, c.proof.verifiedAtMs);
    appendPod(material, c.proof.finalizedAtMs);
    appendPod(material, c.proof.deleteAfterMs);
    appendPod(material, c.proof.admittedAtMs);
    material.append(reinterpret_cast<const char*>(c.physical.volumeSerial.data()), c.physical.volumeSerial.size());
    material.append(reinterpret_cast<const char*>(c.physical.packageFileId.data()), c.physical.packageFileId.size());
    material.append(reinterpret_cast<const char*>(c.physical.mediaDirectoryFileId.data()), c.physical.mediaDirectoryFileId.size());
    material.append(reinterpret_cast<const char*>(c.physical.idFileId.data()), c.physical.idFileId.size());
    material.append(reinterpret_cast<const char*>(c.physical.contentFileId.data()), c.physical.contentFileId.size());
    appendPod(material, c.physical.contentLength);
    material.append(reinterpret_cast<const char*>(c.physical.contentSha256.data()), c.physical.contentSha256.size());
    return sha256Digest(material);
}

} // namespace

CleanupSlot cleanupSlotFromPackageValue(
    const CustodyPackageValue& value,
    const CustodyBytes& payloadBytes) noexcept {
    CleanupSlot slot;
    slot.schema = value.schema;
    slot.generation = value.generation;
    slot.sealedNormal = (value.phase == CustodyPackagePhase::sealedNormal);
    slot.payloadSha256 = sha256Digest(bytesAsStringView(payloadBytes));
    slot.refsSha256 = computeRefsSha256(value);
    if (value.localCacheCleanup) {
        const auto& c = *value.localCacheCleanup;
        slot.hasReceipt = true;
        slot.completed = (c.state == CustodyLocalCacheState::completed);
        slot.operationId = c.operationId;
        slot.baseGeneration = c.baseGeneration;
        slot.baseSha256 = c.baseSha256;
        slot.intentSha256 = computeIntentSha256(c);
    }
    return slot;
}

CleanupPairDecision classifyPackageCleanupState(
    const CustodyPackageValue& selected,
    const CustodyBytes& selectedBytes,
    const CustodyPackageValue& peer,
    const CustodyBytes& peerBytes,
    const CleanupMediaInventory& media) noexcept {
    const auto selectedSlot = cleanupSlotFromPackageValue(selected, selectedBytes);
    const auto peerSlot = cleanupSlotFromPackageValue(peer, peerBytes);
    return classifyCleanupPair(selectedSlot, peerSlot, media);
}

std::optional<CustodyPackageValue> buildCleanupTransitionPackage(
    const CustodyPackageValue& current,
    const CustodyBytes& currentBytes,
    const CustodyLocalCacheCleanup& receiptTemplate,
    CustodyLocalCacheState nextState) noexcept {
    if (current.phase != CustodyPackagePhase::sealedNormal ||
        current.reason != ReasonCode::none ||
        current.shortRecordingDiscarded ||
        current.generation == 0) {
        return std::nullopt;
    }

    CustodyPackageValue next = current;
    next.schema = 3;
    next.generation = current.generation + 1;
    CustodyLocalCacheCleanup cleanup = receiptTemplate;
    cleanup.state = nextState;

    if (current.schema == 3 && current.localCacheCleanup) {
        cleanup.baseGeneration = current.localCacheCleanup->baseGeneration;
        cleanup.baseSha256 = current.localCacheCleanup->baseSha256;
        cleanup.operationId = current.localCacheCleanup->operationId;
    } else {
        cleanup.baseGeneration = current.generation;
        cleanup.baseSha256 = sha256Digest(bytesAsStringView(currentBytes));
    }

    if (nextState == CustodyLocalCacheState::pending) {
        if (next.generation != cleanup.baseGeneration + 1 &&
            next.generation != cleanup.baseGeneration + 2) {
            return std::nullopt;
        }
    } else if (next.generation < cleanup.baseGeneration + 3) {
        return std::nullopt;
    }

    next.localCacheCleanup = cleanup;
    return next;
}

LocalCacheCleanupOutcome executeLocalCacheWavCleanup(
    LocalCacheCleanupStore& store,
    const ProtectedDesktopHttpConfig& httpConfig,
    const LocalCacheProofQuery& proofQuery,
    const LocalCacheServerProof& proof,
    const CustodyLocalCacheCleanup& receiptTemplate,
    std::uint64_t nowMs) {
    LocalCacheCleanupOutcome outcome;
    outcome.operationId = receiptTemplate.operationId;

    const auto eligibility = DesktopHttpTransport::localCacheProofEligibility(
        httpConfig, proofQuery, proof, nowMs);
    if (eligibility != "potentially_eligible") {
        outcome.status = LocalCacheCleanupStatus::kept;
        outcome.reasonCode = std::string(eligibility);
        return outcome;
    }

    auto stateOpt = store.readState();
    if (!stateOpt) {
        outcome.status = LocalCacheCleanupStatus::failed;
        outcome.reasonCode = "custody_read_failed";
        return outcome;
    }

    auto state = std::move(*stateOpt);
    if (state.media.extraEntriesPresent) {
        outcome.status = LocalCacheCleanupStatus::refused;
        outcome.reasonCode = "unsafe_media_inventory";
        return outcome;
    }
    auto decision = classifyPackageCleanupState(
        state.selected.value,
        state.selected.payloadBytes,
        state.peer.value,
        state.peer.payloadBytes,
        state.media);

    if (decision.state == CleanupPairState::refuse) {
        outcome.status = LocalCacheCleanupStatus::refused;
        outcome.reasonCode = "unsafe_cleanup_pair";
        return outcome;
    }
    if (decision.state == CleanupPairState::completedIdempotent) {
        outcome.status = LocalCacheCleanupStatus::alreadyCompleted;
        outcome.reasonCode = "already_completed";
        return outcome;
    }

    const std::uint64_t expectedFreedBytes = state.mediaContentBytes;

    // Step 1: fullPackage -> pending g+1 (first ACK; delete forbidden).
    if (decision.state == CleanupPairState::fullPackage) {
        auto pending1 = buildCleanupTransitionPackage(
            state.selected.value,
            state.selected.payloadBytes,
            receiptTemplate,
            CustodyLocalCacheState::pending);
        if (!pending1) {
            outcome.status = LocalCacheCleanupStatus::refused;
            outcome.reasonCode = "invalid_transition_pending1";
            return outcome;
        }
        CustodyBytes written1;
        if (!store.writeNextSlot(*pending1, written1)) {
            outcome.status = LocalCacheCleanupStatus::failed;
            outcome.reasonCode = "write_pending1_failed";
            return outcome;
        }
        state.peer = std::move(state.selected);
        state.selected = {std::move(*pending1), std::move(written1)};
        decision = classifyPackageCleanupState(
            state.selected.value,
            state.selected.payloadBytes,
            state.peer.value,
            state.peer.payloadBytes,
            state.media);
    }

    // Step 2: firstAckPending -> pending g+2 (second ACK; delete may start).
    if (decision.state == CleanupPairState::firstAckPending) {
        auto pending2 = buildCleanupTransitionPackage(
            state.selected.value,
            state.selected.payloadBytes,
            receiptTemplate,
            CustodyLocalCacheState::pending);
        if (!pending2) {
            outcome.status = LocalCacheCleanupStatus::refused;
            outcome.reasonCode = "invalid_transition_pending2";
            return outcome;
        }
        CustodyBytes written2;
        if (!store.writeNextSlot(*pending2, written2)) {
            outcome.status = LocalCacheCleanupStatus::failed;
            outcome.reasonCode = "write_pending2_failed";
            return outcome;
        }
        state.peer = std::move(state.selected);
        state.selected = {std::move(*pending2), std::move(written2)};
        decision = classifyPackageCleanupState(
            state.selected.value,
            state.selected.payloadBytes,
            state.peer.value,
            state.peer.payloadBytes,
            state.media);
    }

    // Step 3: ordered physical deletion of media role only (content -> id.bin -> media dir).
    if (decision.action == CleanupPairAction::deleteContent) {
        if (!store.deleteMediaContent()) {
            outcome.status = LocalCacheCleanupStatus::failed;
            outcome.reasonCode = "delete_content_failed";
            return outcome;
        }
        state.media.contentPresent = false;
        decision = classifyPackageCleanupState(
            state.selected.value,
            state.selected.payloadBytes,
            state.peer.value,
            state.peer.payloadBytes,
            state.media);
    }
    if (decision.action == CleanupPairAction::deleteIdBin) {
        if (!store.deleteMediaIdBin()) {
            outcome.status = LocalCacheCleanupStatus::failed;
            outcome.reasonCode = "delete_id_bin_failed";
            return outcome;
        }
        state.media.idBinPresent = false;
        decision = classifyPackageCleanupState(
            state.selected.value,
            state.selected.payloadBytes,
            state.peer.value,
            state.peer.payloadBytes,
            state.media);
    }
    if (decision.action == CleanupPairAction::deleteEmptyDirectory) {
        if (!store.deleteEmptyMediaDirectory()) {
            outcome.status = LocalCacheCleanupStatus::failed;
            outcome.reasonCode = "delete_media_dir_failed";
            return outcome;
        }
        state.media.mediaDirectoryPresent = false;
        decision = classifyPackageCleanupState(
            state.selected.value,
            state.selected.payloadBytes,
            state.peer.value,
            state.peer.payloadBytes,
            state.media);
    }

    // Step 4: media directory absent -> completed g+3.
    if (decision.action == CleanupPairAction::completeMetadataOnly) {
        auto completed = buildCleanupTransitionPackage(
            state.selected.value,
            state.selected.payloadBytes,
            receiptTemplate,
            CustodyLocalCacheState::completed);
        if (!completed) {
            outcome.status = LocalCacheCleanupStatus::refused;
            outcome.reasonCode = "invalid_transition_completed";
            return outcome;
        }
        CustodyBytes writtenCompleted;
        if (!store.writeNextSlot(*completed, writtenCompleted)) {
            outcome.status = LocalCacheCleanupStatus::failed;
            outcome.reasonCode = "write_completed_failed";
            return outcome;
        }
        outcome.status = LocalCacheCleanupStatus::completed;
        outcome.reasonCode = "local_wav_cleared";
        outcome.freedBytes = expectedFreedBytes;
        return outcome;
    }

    if (decision.state == CleanupPairState::completedAfterPending ||
        decision.state == CleanupPairState::completedIdempotent) {
        outcome.status = LocalCacheCleanupStatus::completed;
        outcome.reasonCode = "local_wav_cleared";
        outcome.freedBytes = expectedFreedBytes;
        return outcome;
    }

    outcome.status = LocalCacheCleanupStatus::refused;
    outcome.reasonCode = "unexpected_cleanup_state";
    return outcome;
}

std::uint64_t computeDiskReserveBytes(
    std::uint64_t totalDiskBytes,
    const LocalCacheEvictionConfig& config) noexcept {
    const std::uint64_t pctReserve = (totalDiskBytes / 100ULL) * config.diskReservePercent +
        ((totalDiskBytes % 100ULL) * config.diskReservePercent) / 100ULL;
    return std::min(config.diskReserveCapBytes, pctReserve);
}

std::vector<std::string> selectAutoEvictionCandidates(
    const std::vector<LocalCacheEvictionCandidate>& candidates,
    std::uint64_t currentCacheBytes,
    std::uint64_t freeDiskBytes,
    std::uint64_t totalDiskBytes,
    std::uint64_t nowMs,
    const LocalCacheEvictionConfig& config) {
    if (!config.enabled) {
        return {};
    }
    const std::uint64_t warningThreshold = (config.cacheLimitBytes / 100ULL) * config.warningPercent +
        ((config.cacheLimitBytes % 100ULL) * config.warningPercent) / 100ULL;
    const std::uint64_t diskReserve = computeDiskReserveBytes(totalDiskBytes, config);
    const bool overCacheBudget = currentCacheBytes > warningThreshold;
    const bool lowDiskSpace = freeDiskBytes < diskReserve;
    if (!overCacheBudget && !lowDiskSpace) {
        return {};
    }

    std::vector<LocalCacheEvictionCandidate> eligible;
    eligible.reserve(candidates.size());
    for (const auto& c : candidates) {
        if (c.isActiveRecording || !c.isUploadedFinalized || !c.hasEligibleProof || c.wavBytes == 0) {
            continue;
        }
        if (c.finalizedAtMs == 0 || nowMs < c.finalizedAtMs ||
            (nowMs - c.finalizedAtMs) < config.minAgeMs) {
            continue;
        }
        eligible.push_back(c);
    }

    std::sort(eligible.begin(), eligible.end(),
        [](const LocalCacheEvictionCandidate& a, const LocalCacheEvictionCandidate& b) {
            if (a.finalizedAtMs != b.finalizedAtMs) return a.finalizedAtMs < b.finalizedAtMs;
            return a.localRecordingId < b.localRecordingId;
        });

    std::vector<std::string> selected;
    std::uint64_t projectedCache = currentCacheBytes;
    std::uint64_t projectedFree = freeDiskBytes;
    for (const auto& c : eligible) {
        if (projectedCache <= warningThreshold && projectedFree >= diskReserve) {
            break;
        }
        selected.push_back(c.localRecordingId);
        projectedCache = (projectedCache > c.wavBytes) ? (projectedCache - c.wavBytes) : 0;
        projectedFree += c.wavBytes;
    }
    return selected;
}

LocalCacheAutoEvictionResult runAutoEviction(
    const std::vector<LocalCacheEvictionCandidate>& candidates,
    std::uint64_t currentCacheBytes,
    std::uint64_t freeDiskBytes,
    std::uint64_t totalDiskBytes,
    std::uint64_t nowMs,
    const LocalCacheEvictionConfig& config,
    const std::function<LocalCacheCleanupOutcome(std::string_view localRecordingId)>& runCleanup) {
    LocalCacheAutoEvictionResult result;
    const auto selected = selectAutoEvictionCandidates(
        candidates, currentCacheBytes, freeDiskBytes, totalDiskBytes, nowMs, config);
    for (const auto& id : selected) {
        ++result.attemptedCount;
        const auto outcome = runCleanup(id);
        if (outcome.status == LocalCacheCleanupStatus::completed) {
            ++result.completedCount;
            result.freedBytes += outcome.freedBytes;
        }
    }
    return result;
}

} // namespace graf::windows
