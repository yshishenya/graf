#include "Storage/LocalCacheCleanupCommand.h"
#include "Recording/LocalRecordingPackage.h"
#include "Storage/Sha256.h"
#include "Web/NativeSettingsBridge.h"

#include <cassert>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

using namespace graf::windows;

namespace {

CustodyId makeId(std::uint8_t seed) {
    CustodyId id{};
    for (std::size_t i = 0; i < id.size(); ++i) {
        id[i] = static_cast<std::uint8_t>(seed + i);
    }
    return id;
}

template <std::size_t N>
void fillText(std::array<char, N>& dest, std::string_view src) {
    dest.fill('\0');
    const auto n = std::min(N - 1, src.size());
    for (std::size_t i = 0; i < n; ++i) {
        dest[i] = src[i];
    }
}

CustodyContext makePackageContext() {
    CustodyContext ctx;
    ctx.storeId = makeId(0x11);
    ctx.objectId = makeId(0x21);
    ctx.role = CustodyRole::packageState;
    return ctx;
}

CustodyPackageValue makeBaseV2Package(const CustodyContext& ctx, std::uint64_t generation = 4) {
    CustodyPackageValue v;
    v.schema = 2;
    v.context = ctx;
    v.generation = generation;
    fillText(v.directory, "rec-f296-001");
    v.phase = CustodyPackagePhase::sealedNormal;
    v.reason = ReasonCode::none;
    v.refCount = 3;

    v.refs[0].role = CustodyRole::manifest;
    v.refs[0].objectId = makeId(0x31);
    v.refs[0].sealed = true;
    v.refs[0].generation = 1;
    v.refs[0].length = 256;
    v.refs[0].sha256 = sha256Digest("manifest");

    v.refs[1].role = CustodyRole::media;
    v.refs[1].objectId = makeId(0x41);
    v.refs[1].sealed = true;
    v.refs[1].packed = true;
    v.refs[1].generation = 2;
    v.refs[1].length = 4096;
    v.refs[1].sha256 = sha256Digest("media");
    v.refs[1].containerId = makeId(0x45);
    v.refs[1].committedExtent = ProtectedPackedCustodyFormat::appendOffset + 128;
    v.refs[1].rootRef = ProtectedPackedCustodyFormat::encodeReference(
        {PackedRecordKind::nodeL2, 128, ProtectedPackedCustodyFormat::appendOffset, 2, 0, {}});

    v.refs[2].role = CustodyRole::playback;
    v.refs[2].objectId = makeId(0x51);
    v.refs[2].sealed = true;
    v.refs[2].generation = 1;
    v.refs[2].length = 1024;
    v.refs[2].sha256 = sha256Digest("playback");

    return v;
}

CustodyLocalCacheCleanup makeReceiptTemplate(std::uint64_t nowMs) {
    CustodyLocalCacheCleanup c;
    c.operationId = makeId(0x71);
    c.action = CustodyLocalCacheAction::manualCleanup;
    c.state = CustodyLocalCacheState::pending;
    fillText(c.binding.ownerUserId, "cccccccc-cccc-4ccc-8ccc-cccccccccccc");
    fillText(c.binding.ownerWorkspaceId, "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa");
    fillText(c.binding.deviceId, "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb");
    c.binding.originSha256 = sha256Digest("https://graf.example.com");
    c.binding.queueSha256 = sha256Digest("queue");
    c.binding.queueObjectId = makeId(0x81);
    c.binding.queueGeneration = 10;

    fillText(c.proof.meetingId, "11111111-1111-4111-8111-111111111111");
    fillText(c.proof.mediaRevisionId, "22222222-2222-4222-8222-222222222222");
    fillText(c.proof.finalizedUploadSessionId, "33333333-3333-4333-8333-333333333333");
    c.proof.fetchedAtMs = nowMs - 1000;
    c.proof.verifiedAtMs = nowMs - 1000;
    c.proof.finalizedAtMs = nowMs - (8ULL * 24 * 3600 * 1000);
    c.proof.deleteAfterMs = nowMs + (60ULL * 24 * 3600 * 1000);
    c.proof.admittedAtMs = nowMs;

    c.physical.volumeSerial = {1, 2, 3, 4, 5, 6, 7, 8};
    c.physical.packageFileId = makeId(0x91);
    c.physical.mediaDirectoryFileId = makeId(0xa1);
    c.physical.idFileId = makeId(0xb1);
    c.physical.contentFileId = makeId(0xc1);
    c.physical.contentLength = ProtectedPackedCustodyFormat::appendOffset + 128;
    c.physical.contentSha256 = sha256Digest("content-v2");
    return c;
}

ProtectedDesktopHttpConfig makeHttpConfig() {
    ProtectedDesktopHttpConfig cfg;
    cfg.baseOrigin = "https://graf.example.com";
    cfg.workspaceId = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
    cfg.deviceId = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
    cfg.sessionToken = "tok";
    cfg.confirmedIdentity = BasicDesktopAccountIdentity<CustodyString>{
        CustodyString("cccccccc-cccc-4ccc-8ccc-cccccccccccc"),
        CustodyString("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"),
        CustodyString("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")};
    cfg.cancellation = std::make_shared<std::atomic_bool>(false);
    return cfg;
}

LocalCacheProofQuery makeProofQuery() {
    return LocalCacheProofQuery{
        "https://graf.example.com",
        "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        "44444444-4444-4444-8444-444444444444",
        "44444444-4444-4444-8444-444444444444--initial",
        "11111111-1111-4111-8111-111111111111",
    };
}

LocalCacheServerProof makeEligibleProof(
    const ProtectedDesktopHttpConfig& cfg,
    const LocalCacheProofQuery& q,
    std::uint64_t nowMs) {
    const std::string body =
        "{\"local_recording_id\":\"44444444-4444-4444-8444-444444444444\","
        "\"local_media_revision_id\":\"44444444-4444-4444-8444-444444444444--initial\","
        "\"meeting\":{\"meeting_id\":\"11111111-1111-4111-8111-111111111111\","
        "\"access_state\":\"owner\",\"deletion_state\":\"none\","
        "\"retention\":{\"policy_state\":\"active\",\"delete_after\":\"2027-03-01T00:00:00Z\"}},"
        "\"conflict\":{\"state\":\"none\"},"
        "\"playback\":{\"state\":\"available\",\"can_play\":true,\"reason_code\":\"canonical_ready\","
        "\"object_verified\":true,\"media_revision_id\":\"22222222-2222-4222-8222-222222222222\","
        "\"local_media_revision_id\":\"44444444-4444-4444-8444-444444444444--initial\",\"verified_at\":\"2026-12-20T08:00:00Z\"},"
        "\"finalized_upload\":{\"status\":\"finalized\",\"archive_audio\":true,"
        "\"session_id\":\"33333333-3333-4333-8333-333333333333\","
        "\"media_revision_id\":\"22222222-2222-4222-8222-222222222222\","
        "\"local_media_revision_id\":\"44444444-4444-4444-8444-444444444444--initial\","
        "\"finalized_at\":\"2026-12-01T00:00:00Z\"}}";

    DesktopHttpTransport::ProtectedCalendarReceiptGet get =
        [&](const ProtectedDesktopHttpConfig&, const DesktopHttpTransport::ProtectedUploadRequest&,
            std::chrono::steady_clock::time_point) {
            DesktopHttpTransport::ProtectedUploadResponse resp;
            resp.status = 200;
            resp.cacheControl = "no-store";
            resp.body = CustodyString(body);
            return resp;
        };
    return DesktopHttpTransport::localCacheProof(
        cfg, q, std::chrono::steady_clock::now() + std::chrono::seconds(5), get,
        [nowMs]() { return nowMs; });
}

class FakeCleanupStore final : public LocalCacheCleanupStore {
public:
    LocalCacheDualSlotState state;
    bool failNextWrite = false;
    bool failDeleteContent = false;
    bool failDeleteIdBin = false;
    bool failDeleteDir = false;
    int writeCount = 0;
    int deleteContentCount = 0;
    int deleteIdBinCount = 0;
    int deleteDirCount = 0;

    std::optional<LocalCacheDualSlotState> readState() override { return state; }

    bool writeNextSlot(const CustodyPackageValue& nextValue, CustodyBytes& outWrittenBytes) override {
        if (failNextWrite) {
            failNextWrite = false;
            return false;
        }
        const auto encoded = writeCustodyPackage(
            nextValue, nextValue.context, nextValue.generation, "rec-f296-001");
        assert(encoded.ok());
        outWrittenBytes = *encoded.value;
        state.peer = state.selected;
        state.selected = {nextValue, outWrittenBytes};
        ++writeCount;
        return true;
    }

    bool deleteMediaContent() override {
        if (failDeleteContent) {
            failDeleteContent = false;
            return false;
        }
        state.media.contentPresent = false;
        ++deleteContentCount;
        return true;
    }

    bool deleteMediaIdBin() override {
        if (failDeleteIdBin) {
            failDeleteIdBin = false;
            return false;
        }
        state.media.idBinPresent = false;
        ++deleteIdBinCount;
        return true;
    }

    bool deleteEmptyMediaDirectory() override {
        if (failDeleteDir) {
            failDeleteDir = false;
            return false;
        }
        state.media.mediaDirectoryPresent = false;
        ++deleteDirCount;
        return true;
    }
};

void testT129AndT130FullCleanupAndCrashRecovery() {
    // 2026-12-20T08:00:30Z = 1797753630000 ms
    const std::uint64_t nowMs = 1797753630000ULL;
    const auto cfg = makeHttpConfig();
    const auto query = makeProofQuery();
    const auto proof = makeEligibleProof(cfg, query, nowMs);
    assert(DesktopHttpTransport::localCacheProofEligibility(cfg, query, proof, nowMs) == "potentially_eligible");

    const auto ctx = makePackageContext();
    const auto base4 = makeBaseV2Package(ctx, 4);
    const auto base3 = makeBaseV2Package(ctx, 3);
    const auto enc4 = writeCustodyPackage(base4, ctx, 4, "rec-f296-001");
    const auto enc3 = writeCustodyPackage(base3, ctx, 3, "rec-f296-001");
    assert(enc4.ok() && enc3.ok());

    FakeCleanupStore store;
    store.state.selected = {base4, *enc4.value};
    store.state.peer = {base3, *enc3.value};
    store.state.media = {true, true, true, false};
    store.state.mediaContentBytes = 500'000'000ULL;

    const auto receipt = makeReceiptTemplate(nowMs);

    // Inject failure during content delete: pending1 & pending2 are written, then retry finishes cleanly.
    store.failDeleteContent = true;
    const auto failed = executeLocalCacheWavCleanup(store, cfg, query, proof, receipt, nowMs);
    assert(failed.status == LocalCacheCleanupStatus::failed);
    assert(failed.reasonCode == "delete_content_failed");
    assert(store.writeCount == 2);
    assert(store.deleteContentCount == 0);

    // Retry from secondAckPending completes all 3 physical delete steps and writes completed (g+3).
    const auto completed = executeLocalCacheWavCleanup(store, cfg, query, proof, receipt, nowMs);
    assert(completed.status == LocalCacheCleanupStatus::completed);
    assert(completed.reasonCode == "local_wav_cleared");
    assert(completed.freedBytes == 500'000'000ULL);
    assert(store.writeCount == 3);
    assert(store.deleteContentCount == 1);
    assert(store.deleteIdBinCount == 1);
    assert(store.deleteDirCount == 1);
    assert(!store.state.media.contentPresent && !store.state.media.idBinPresent &&
           !store.state.media.mediaDirectoryPresent);

    const auto decisionAfter = classifyPackageCleanupState(
        store.state.selected.value, store.state.selected.payloadBytes,
        store.state.peer.value, store.state.peer.payloadBytes, store.state.media);
    assert(isPartialWavCleared(decisionAfter));

    // Re-running is idempotent and performs zero writes/deletes.
    const auto idem = executeLocalCacheWavCleanup(store, cfg, query, proof, receipt, nowMs);
    assert(idem.status == LocalCacheCleanupStatus::alreadyCompleted ||
           idem.status == LocalCacheCleanupStatus::completed);
    assert(store.writeCount == 3);
    assert(store.deleteContentCount == 1);
}

void testT130RefusesStaleProofAndExtraEntries() {
    const std::uint64_t nowMs = 1797753630000ULL;
    const auto cfg = makeHttpConfig();
    auto query = makeProofQuery();
    const auto proof = makeEligibleProof(cfg, query, nowMs);

    const auto ctx = makePackageContext();
    const auto base4 = makeBaseV2Package(ctx, 4);
    const auto base3 = makeBaseV2Package(ctx, 3);
    const auto enc4 = writeCustodyPackage(base4, ctx, 4, "rec-f296-001");
    const auto enc3 = writeCustodyPackage(base3, ctx, 3, "rec-f296-001");

    FakeCleanupStore store;
    store.state.selected = {base4, *enc4.value};
    store.state.peer = {base3, *enc3.value};
    store.state.media = {true, true, true, true}; // extraEntriesPresent!
    store.state.mediaContentBytes = 12345;
    const auto receipt = makeReceiptTemplate(nowMs);

    // Extra entries must refuse with zero mutations.
    const auto refused = executeLocalCacheWavCleanup(store, cfg, query, proof, receipt, nowMs);
    assert(refused.status == LocalCacheCleanupStatus::refused);
    assert(store.writeCount == 0 && store.deleteContentCount == 0);

    // Stale proof (> 120s) must keep files with zero mutations.
    store.state.media.extraEntriesPresent = false;
    const auto kept = executeLocalCacheWavCleanup(
        store, cfg, query, proof, receipt, nowMs + 180'000ULL);
    assert(kept.status == LocalCacheCleanupStatus::kept);
    assert(store.writeCount == 0 && store.deleteContentCount == 0);
}

void testT129PartialManifestInspection() {
    const auto root = std::filesystem::temp_directory_path() / "graf-f296-partial-pkg-test";
    std::error_code ec;
    std::filesystem::remove_all(root, ec);
    const auto pkgDir = root / "rec-partial-1";
    std::filesystem::create_directories(pkgDir, ec);
    assert(!ec);

    // Minimal valid manifest + playback; wav absent.
    const std::string playbackBytes = "m4a-stub";
    const auto playbackSha = sha256(playbackBytes);
    const std::string fakeWavSha(64, 'a');
    {
        std::ofstream pf(pkgDir / "meeting-review.m4a", std::ios::binary);
        pf.write(playbackBytes.data(), static_cast<std::streamsize>(playbackBytes.size()));
    }
    const std::string manifest =
        "{\"schema_version\":\"local-recording-manifest.v5\","
        "\"canonical_mix_profile\":\"canonical-mix.v1\","
        "\"source_kind\":\"initial_mixed_recording\","
        "\"media_scribe_source_mode\":\"single_wav_v1\","
        "\"duration_ms\":1000,"
        "\"artifacts\":{\"media\":{\"bytes\":44,\"sha256\":\"" + fakeWavSha + "\"},"
        "\"playback\":{\"bytes\":" + std::to_string(playbackBytes.size()) +
        ",\"sha256\":\"" + playbackSha + "\"}}}";
    {
        std::ofstream mf(pkgDir / "manifest.json", std::ios::binary);
        mf.write(manifest.data(), static_cast<std::streamsize>(manifest.size()));
    }

    // Without allowPartialWavCleared, missing WAV is malformed.
    const auto strictSnap = LocalRecordingPackage::inspect(pkgDir, root, false);
    assert(strictSnap.integrity == PackageIntegrity::malformed);
    assert(!strictSnap.mediaWavCleared);

    // With allowPartialWavCleared=true on Windows (where MF AAC decoder is available),
    // missing WAV + valid playback is valid partial; on portable host canonicalPlayback
    // intentionally returns false.
    const auto partialSnap = LocalRecordingPackage::inspect(pkgDir, root, true);
#ifdef _WIN32
    assert(partialSnap.integrity == PackageIntegrity::valid);
    assert(partialSnap.mediaWavCleared);
    assert(partialSnap.playbackAvailable);
    assert(partialSnap.trackBytes[1] == 0);
    assert(partialSnap.trackBytes[2] == playbackBytes.size());
#else
    assert(partialSnap.integrity == PackageIntegrity::malformed);
    assert(!partialSnap.mediaWavCleared);
#endif

    std::filesystem::remove_all(root, ec);
}

void testT131LocalCacheBridge() {
    NativeSettingsBridge::LocalCachePreferences prefs;
    assert(prefs.enabled);

    const std::string setDisabled =
        "{\"handler\":\"grafLocalCache\",\"requestId\":42,"
        "\"request\":{\"version\":1,\"nonce\":\"n1\",\"action\":\"setEnabled\",\"enabled\":false}}";
    const auto parsedSet = NativeSettingsBridge::parseLocalCachePayload(setDisabled, "n1");
    assert(parsedSet.has_value());
    assert(parsedSet->requestId == 42);
    assert(NativeSettingsBridge::applyLocalCacheSetting(prefs, parsedSet->request));
    assert(!prefs.enabled);

    const std::string badNonce =
        "{\"handler\":\"grafLocalCache\",\"requestId\":43,"
        "\"request\":{\"version\":1,\"nonce\":\"wrong\",\"action\":\"freeSpace\"}}";
    assert(!NativeSettingsBridge::parseLocalCachePayload(badNonce, "n1").has_value());

    const std::string freeReq =
        "{\"handler\":\"grafLocalCache\",\"requestId\":44,"
        "\"request\":{\"version\":1,\"nonce\":\"n1\",\"action\":\"freeSpace\"}}";
    const auto parsedFree = NativeSettingsBridge::parseLocalCachePayload(freeReq, "n1");
    assert(parsedFree.has_value() && parsedFree->request.action == NativeSettingsBridge::LocalCacheAction::freeSpace);

    const auto reply = NativeSettingsBridge::localCacheReply(
        prefs, 1024, 5ULL * 1024 * 1024 * 1024, 512, "Очищено");
    assert(reply.find("\"enabled\":false") != std::string::npos);
    assert(reply.find("\"freedBytes\":512") != std::string::npos);
}

void testT132AutoEvictionPolicy() {
    LocalCacheEvictionConfig config;
    const std::uint64_t nowMs = 1797753630000ULL;
    const std::uint64_t dayMs = 24ULL * 3600 * 1000;
    const std::uint64_t gb = 1024ULL * 1024 * 1024;

    std::vector<LocalCacheEvictionCandidate> candidates{
        {"active-rec", nowMs - 20 * dayMs, 2 * gb, true, true, true},
        {"too-young", nowMs - 3 * dayMs, 2 * gb, false, true, true},
        {"no-proof", nowMs - 15 * dayMs, 2 * gb, false, true, false},
        {"oldest-ok", nowMs - 14 * dayMs, 1 * gb, false, true, true},
        {"newer-ok", nowMs - 10 * dayMs, 1 * gb, false, true, true},
    };

    // Warning threshold is 80% of 5 GB = 4 GB. Current = 5 GB -> must evict 1 GB (oldest-ok).
    const auto selected = selectAutoEvictionCandidates(
        candidates, 5 * gb, 50 * gb, 200 * gb, nowMs, config);
    assert(selected.size() == 1);
    assert(selected[0] == "oldest-ok");

    // When disabled, zero candidates are selected.
    config.enabled = false;
    assert(selectAutoEvictionCandidates(candidates, 5 * gb, 50 * gb, 200 * gb, nowMs, config).empty());
}

} // namespace

int main() {
    testT129AndT130FullCleanupAndCrashRecovery();
    testT130RefusesStaleProofAndExtraEntries();
    testT129PartialManifestInspection();
    testT131LocalCacheBridge();
    testT132AutoEvictionPolicy();
    std::puts("LocalCacheCleanupCommandTests: all 5 suites passed");
    return 0;
}
