#include "../../RecApp/Upload/DesktopUploadRecoveryScheduler.h"
#include "../../RecApp/Upload/DesktopApiClient.h"
#include "../../RecApp/Recording/LocalRecordingPackage.h"
#include "../../RecApp/Storage/AtomicFileStore.h"
#include "../../RecApp/Storage/CalendarMatchEnvelope.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <atomic>
#include <cassert>
#include "../GeneratedRecordingFixtures.h"
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <thread>
#ifdef _MSC_VER
#include <crtdbg.h>
#endif

namespace {
const graf::windows::DesktopAccountIdentity owner{
    "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"};

void testLocalCacheProof() {
    using namespace graf::windows;
    using Clock = std::chrono::steady_clock;
    const auto baseline = CustodyOwnedMemory::usedBytes();
    {
        constexpr std::uint64_t now = 1'763'337'600'000ULL; // 2025-11-17T08:00:00Z, synthetic.
        auto cancel = std::make_shared<std::atomic<bool>>(false);
        ProtectedDesktopHttpConfig config;
        config.baseOrigin = "https://example.test";
        config.workspaceId = owner.workspaceId; config.deviceId = "33333333-3333-4333-8333-333333333333";
        config.sessionToken = "synthetic-local-cache-session"; config.cancellation = cancel;
        config.confirmedIdentity = BasicDesktopAccountIdentity<CustodyString>{CustodyString(owner.userId),
            CustodyString(owner.workspaceId), config.deviceId};
        LocalCacheProofQuery query{config.baseOrigin, owner.userId, owner.workspaceId, config.deviceId,
            "44444444-4444-4444-8444-444444444444", "44444444-4444-4444-8444-444444444444--initial",
            "55555555-5555-4555-8555-555555555555"};
        const auto instant = [](std::uint64_t ms) {
            auto text = DesktopApiClient::formatUtcInstant<std::string>(ms); text.pop_back();
            return text + "." + std::to_string(1000 + ms % 1000).substr(1) + "Z";
        };
        const auto bodyFor = [&](std::uint64_t verified, std::uint64_t finalized, std::uint64_t retained) {
            return std::string(R"({"local_recording_id":")") + std::string(query.recordingId) +
                R"(","local_media_revision_id":")" + std::string(query.revisionId) +
                R"(","meeting":{"meeting_id":")" + std::string(query.meetingId) +
                R"(","access_state":"owner","deletion_state":"none","retention":{"policy_state":"active","delete_after":")" + instant(retained) +
                R"("}},"conflict":{"state":"none"},"upload_session":{"status":"uploading","session_id":"active-is-not-finalized"},"media_revision":{"media_revision_id":"77777777-7777-4777-8777-777777777777"},"playback":{"state":"available","can_play":true,"reason_code":"canonical_ready","object_verified":true,"media_revision_id":"66666666-6666-4666-8666-666666666666","local_media_revision_id":")" + std::string(query.revisionId) +
                R"(","verified_at":")" + instant(verified) +
                R"("},"finalized_upload":{"session_id":"88888888-8888-4888-8888-888888888888","status":"finalized","archive_audio":true,"media_revision_id":"66666666-6666-4666-8666-666666666666","local_media_revision_id":")" + std::string(query.revisionId) +
                R"(","finalized_at":")" + instant(finalized) + R"("}})";
        };
        auto body = bodyFor(now, now - 604'800'000, now + 2'592'000'000);
        const auto good = body;
        std::uint32_t status = 200, nativeError = 0; bool transportFailed = false, cancelAfterGet = false;
        CustodyString cacheControl = "no-store";
        unsigned sends = 0;
        const auto deadline = Clock::now() + std::chrono::seconds(4);
        const auto get = [&](const auto& scoped, const auto& request, auto bound) {
            ++sends;
            assert(bound == deadline && request.method == "GET" && request.body.empty() && !request.protectedBody &&
                request.idempotencyKey.empty() && !request.byteOffset && request.contentSha256.empty());
            assert(request.path == "/api/v1/desktop/recordings/44444444-4444-4444-8444-444444444444/"
                "sync-state?local_media_revision_id=44444444-4444-4444-8444-444444444444--initial");
            assert(scoped.scopedAccount && std::string_view(scoped.scopedAccount->userId) == owner.userId &&
                std::string_view(scoped.scopedAccount->workspaceId) == owner.workspaceId && scoped.cancellation == cancel);
            if (cancelAfterGet) cancel->store(true);
            return DesktopHttpTransport::ProtectedUploadResponse{status, CustodyString(body), transportFailed, {}, {}, nativeError, cacheControl};
        };
        const auto fetch = [&] { return DesktopHttpTransport::localCacheProof(config, query, deadline, get, [now = now] { return now; }); };
        const auto verdict = [&](const LocalCacheServerProof& proof, std::uint64_t at) {
            return DesktopHttpTransport::localCacheProofEligibility(config, query, proof, at);
        };
        auto proof = fetch();
        assert(verdict(proof, now) == "potentially_eligible" && sends == 1); // Different active revision/session is intentional.
        assert(proof.serverMediaRevisionId() == "66666666-6666-4666-8666-666666666666" &&
            proof.finalizedUploadSessionId() == "88888888-8888-4888-8888-888888888888");
        for (const auto age : {-60'001LL, -60'000LL, 120'000LL, 120'001LL}) {
            const auto at = static_cast<std::uint64_t>(static_cast<std::int64_t>(now) + age);
            body = bodyFor(now, now - 604'800'000 - 120'001, now + 2'592'000'000 + 120'001);
            proof = fetch();
            assert((verdict(proof, at) == "potentially_eligible") == (age >= -60'000 && age <= 120'000));
        }
        for (const auto age : {-60'001LL, -60'000LL, 120'000LL, 120'001LL}) {
            body = bodyFor(static_cast<std::uint64_t>(static_cast<std::int64_t>(now) - age),
                now - 604'800'000, now + 2'592'000'000);
            assert((verdict(fetch(), now) == "potentially_eligible") == (age >= -60'000 && age <= 120'000));
        }
        for (const auto delta : {-1LL, 0LL, 1LL}) {
            body = bodyFor(now, static_cast<std::uint64_t>(static_cast<std::int64_t>(now - 604'800'000) + delta), now + 2'592'000'000);
            assert((verdict(fetch(), now) == "potentially_eligible") == (delta <= 0));
            body = bodyFor(now, now - 604'800'000, static_cast<std::uint64_t>(static_cast<std::int64_t>(now + 2'592'000'000) + delta));
            assert((verdict(fetch(), now) == "potentially_eligible") == (delta >= 0));
        }
        const auto replace = [&](std::string_view before, std::string_view after) {
            body = good; const auto at = body.find(before); assert(at != std::string::npos);
            body.replace(at, before.size(), after);
        };
        for (const auto& replacement : {std::string(""), std::string("null"), std::string("42"),
            std::string(R"("other--initial")")}) {
            body = good; const auto start = body.find("\"local_media_revision_id\":", body.find("\"finalized_upload\""));
            const auto end = body.find(",\"finalized_at\"", start); assert(start != std::string::npos && end != std::string::npos);
            body.replace(start, end - start + (replacement.empty() ? 1 : 0),
                replacement.empty() ? "" : "\"local_media_revision_id\":" + replacement);
            assert(verdict(fetch(), now) != "potentially_eligible");
        }
        for (const auto& change : std::vector<std::pair<std::string, std::string>>{
            {R"("archive_audio":true)", R"("archive_audio":false)"},
            {R"("object_verified":true)", R"("object_verified":false)"},
            {R"("can_play":true)", R"("can_play":"true")"},
            {R"("policy_state":"active")", R"("policy_state":"unknown")"},
            {R"("access_state":"owner")", R"("access_state":"revoked")"},
            {R"("deletion_state":"none")", R"("deletion_state":"deleting")"},
            {R"("conflict":{"state":"none"})", R"("conflict":{"state":"future"})"},
            {R"("object_verified":true)", R"("object_verified":true,"object_verified":true)"},
            {R"("object_verified":true)", R"("object_verified":true,"object_\u0076erified":true)"},
            {"\"verified_at\":\"" + instant(now) + "\"", R"("verified_at":"2025-02-29T08:00:00Z")"},
            {"\"verified_at\":\"" + instant(now) + "\"", R"("verified_at":18446744073709551616)"},
            {R"("finalized_upload":{)", R"("finalized_upload":null,"ignored":{)"}}) {
            replace(change.first, change.second); assert(verdict(fetch(), now) != "potentially_eligible");
        }
        replace("\"verified_at\":\"" + instant(now) + "\"", "\"verified_at\":\"" + instant(now).substr(0, 19) + ".000000001+00:00\"");
        assert(verdict(fetch(), now) == "potentially_eligible");
        replace("\"verified_at\":\"" + instant(now) + "\"", "\"verified_at\":\"" + instant(now + 60'000).substr(0, 19) + ".000000001Z\"");
        assert(verdict(fetch(), now) != "potentially_eligible");
        replace("\"finalized_at\":\"" + instant(now - 604'800'000) + "\"", "\"finalized_at\":\"" + instant(now - 604'800'000).substr(0, 19) + ".000000001Z\"");
        assert(verdict(fetch(), now) != "potentially_eligible");
        replace("\"delete_after\":\"" + instant(now + 2'592'000'000) + "\"", "\"delete_after\":\"" + instant(now + 2'592'000'000 - 1000).substr(0, 19) + ".999999999Z\"");
        assert(verdict(fetch(), now) != "potentially_eligible");
        for (const auto bad : {401U, 403U, 404U, 409U, 429U, 500U, 302U}) {
            body = good; status = bad; assert(verdict(fetch(), now) != "potentially_eligible");
        }
        status = 200; body = good; transportFailed = true; assert(verdict(fetch(), now) != "potentially_eligible"); transportFailed = false;
        nativeError = 5; assert(verdict(fetch(), now) != "potentially_eligible"); nativeError = 0;
        cancelAfterGet = true; assert(verdict(fetch(), now) != "potentially_eligible"); cancel->store(false); cancelAfterGet = false;
        cacheControl.clear(); assert(verdict(fetch(), now) != "potentially_eligible"); cacheControl = "private, no-store";
        proof = fetch(); assert(verdict(proof, now) == "potentially_eligible");
        config.sessionToken = "other-synthetic-session"; assert(verdict(proof, now) != "potentially_eligible");
        config.sessionToken = "synthetic-local-cache-session";
        const auto switched = DesktopHttpTransport::localCacheProof(config, query, deadline,
            [&](const auto& sent, const auto&, auto) {
                assert(sent.sessionToken == "synthetic-local-cache-session");
                config.sessionToken = "changed-during-get";
                return DesktopHttpTransport::ProtectedUploadResponse{200, CustodyString(good), false, {}, {}, 0, "no-store"};
            }, [now = now] { return now; });
        assert(verdict(switched, now) == "account_scope_mismatch");
        config.sessionToken = "synthetic-local-cache-session";
        for (unsigned badScope = 0; badScope < 6; ++badScope) {
            auto changed = config; auto expected = query;
            if (badScope == 0) changed.confirmedIdentity.reset();
            if (badScope == 1) changed.confirmedIdentity->sessionDeviceId.reset();
            if (badScope == 2) changed.baseOrigin = "http://localhost";
            if (badScope == 3) changed.cancellation.reset();
            if (badScope == 4) changed.sessionToken.clear();
            if (badScope == 5) expected.revisionId = "66666666-6666-4666-8666-666666666666";
            const auto before = sends;
            const auto refused = DesktopHttpTransport::localCacheProof(changed, expected, deadline, get, [now = now] { return now; });
            assert(DesktopHttpTransport::localCacheProofEligibility(changed, expected, refused, now) != "potentially_eligible" && sends == before);
        }
        auto wrong = query; wrong.meetingId = "99999999-9999-4999-8999-999999999999";
        assert(DesktopHttpTransport::localCacheProofEligibility(config, wrong, proof, now) != "potentially_eligible");
        for (const auto& header : {CustodyString("no-cache"), CustodyString("no-store\r\n"), CustodyString(257, 'x')}) {
            cacheControl = header; assert(verdict(fetch(), now) != "potentially_eligible");
        }
        cacheControl = "PRIVATE, NO-STORE";
        body = good + std::string(65536 - good.size(), ' '); assert(verdict(fetch(), now) == "potentially_eligible");
        body = good + std::string(65536, ' '); assert(verdict(fetch(), now) != "potentially_eligible"); body = good;
        const auto available = CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes();
        assert(CustodyOwnedMemory::tryReserve(available)); const auto sentBeforeOom = sends;
        const auto refused = fetch(); CustodyOwnedMemory::release(available);
        assert(verdict(refused, now) != "potentially_eligible" && sends == sentBeforeOom);
        cancel->store(true); const auto before = sends;
        assert(verdict(fetch(), now) != "potentially_eligible" && sends == before);
        cancel->store(false);
        auto expired = DesktopHttpTransport::localCacheProof(config, query, Clock::now() - std::chrono::seconds(1), get);
        assert(verdict(expired, now) != "potentially_eligible" && sends == before);
    }
    assert(CustodyOwnedMemory::usedBytes() == baseline);
}

std::string meResponse(std::string_view user, std::string_view workspace) {
    return "{\"user_id\":\"" + std::string(user) + "\",\"workspace_id\":\"" + std::string(workspace) +
        R"(","active_session_id":"33333333-3333-4333-8333-333333333333","policy":{"future":[true,false,null,1.2e-3]},"registered_devices":[]})";
}

void testAccountIdentity() {
    using namespace graf::windows;
    const auto json = meResponse(owner.userId, owner.workspaceId);
    const auto identity = DesktopHttpTransport::decodeAccountIdentity(json);
    assert(identity && identity->userId == owner.userId && identity->workspaceId == owner.workspaceId);
    assert(DesktopHttpTransport::decodeAccountIdentity(" \n" + json + "\t"));
    assert(DesktopHttpTransport::decodeAccountIdentity(
        "{ \"user_id\" : \"" + owner.userId + "\", \"workspace_id\" : \"" + owner.workspaceId +
        "\", \"active_session_id\" : \"33333333-3333-4333-8333-333333333333\" }"));
    const auto replace = [&](std::string_view before, std::string_view after) {
        auto changed = json;
        const auto at = changed.find(before);
        assert(at != std::string::npos);
        changed.replace(at, before.size(), after);
        return changed;
    };
    for (const auto& invalid : {
        std::string("{}"), std::string("[]"), json + " trailing", json.substr(0, json.size() - 1),
        "{\"policy\":" + json + "}", // Nested identity is not authority.
        replace("\"33333333-3333-4333-8333-333333333333\"", "null"),
        replace("\"33333333-3333-4333-8333-333333333333\"", "123"),
        replace("active_session_id", "other_session_id"),
        replace("user_id", "other_user_id"),
        replace("user_id", "user_\\u0069d"), // Escaped alias is not a second authority key.
        replace("\"user_id\":", "\"user_id\":null,\"user_id\":"),
        replace("\"workspace_id\":", "\"workspace_id\":false,\"workspace_id\":"),
        replace("1.2e-3", "1e"), replace("1.2e-3", "01"), replace("[true", "[,true"),
        replace("[]", "[\"bad\\q\"]"), replace("[]", "[true,]"),
        meResponse("bad-id", owner.workspaceId), meResponse(owner.userId, ""),
        meResponse("00000000-0000-0000-0000-000000000000", owner.workspaceId)}) {
        assert(!DesktopHttpTransport::decodeAccountIdentity(invalid));
    }
    auto tooDeep = json;
    tooDeep.replace(tooDeep.find("[]"), 2, std::string(40, '[') + "null" + std::string(40, ']'));
    assert(!DesktopHttpTransport::decodeAccountIdentity(tooDeep));
    assert(!DesktopHttpTransport::decodeAccountIdentity(std::string(2 * 1024 * 1024 + 1, ' ')));

    UploadCustodyItem item;
    assert(DesktopHttpTransport::ownerBlockReason(item, identity) == "local_owner_unclaimed");
    assert(DesktopHttpTransport{}.upload(item).safeReason == "local_owner_unclaimed");
    item.ownerUserId = owner.userId; item.ownerWorkspaceId = owner.workspaceId;
    assert(DesktopHttpTransport::ownerBlockReason(item, std::nullopt) == "account_identity_unavailable");
    assert(DesktopHttpTransport::ownerBlockReason(item, identity).empty());
    assert(DesktopHttpTransport::ownerBlockReason(item, DesktopAccountIdentity{owner.workspaceId, owner.workspaceId}) == "account_mismatch");
    assert(DesktopHttpTransport::ownerBlockReason(item, DesktopAccountIdentity{owner.userId, owner.userId}) == "account_mismatch");
    assert(DesktopHttpTransport::ownerBlockReason(item, DesktopAccountIdentity{}) == "account_identity_unavailable");
    assert(!DesktopHttpTransport{}.accountIdentity()); // No session, no network.
}

void testWorkspaceBootstrap() {
    using namespace graf::windows;
    const auto row = [](std::string_view id, bool active) {
        return "{\"id\":\"" + std::string(id) + "\",\"active\":" + (active ? "true" : "false") + "}";
    };
    const auto active = row(owner.workspaceId, true);
    const auto inactive = row(owner.userId, false);
    const auto spaces = "{\"spaces\":[" + inactive + "," + active + "]}";
    assert(DesktopHttpTransport::decodeActiveWorkspace(spaces) == owner.workspaceId);
    assert(DesktopHttpTransport::decodeActiveWorkspace(" \n" + spaces + "\t") == owner.workspaceId);
    assert(DesktopHttpTransport::decodeActiveWorkspace(
        "{\"spaces\":[ {\"name\":\"text with [,] and \\\"quotes\\\"\", \"active\" : true, \"id\" : \"" +
        owner.workspaceId + "\"} ]}") == owner.workspaceId);
    for (const auto& invalid : {
        std::string("{}"), std::string("[]"), std::string("{\"spaces\":null}"),
        std::string("{\"spaces\":[]}"), spaces + " trailing",
        "{\"spaces\":[],\"spaces\":[" + active + "]}",
        "{\"spaces\":[" + inactive + "]}",
        "{\"spaces\":[" + active + "," + row(owner.userId, true) + "]}",
        "{\"spaces\":[" + active + "," + row(owner.workspaceId, false) + "]}",
        "{\"spaces\":[" + active + ",null]}",
        "{\"spaces\":[" + active + ",[]]}",
        "{\"spaces\":[" + active + ",{\"active\":false}]}",
        "{\"spaces\":[" + active + ",{\"id\":false,\"active\":false}]}",
        "{\"spaces\":[" + active + ",{\"id\":\"bad\",\"active\":false}]}",
        "{\"spaces\":[{\"id\":\"" + owner.workspaceId + "\",\"active\":\"true\"}]}",
        "{\"spaces\":[{\"id\":\"" + owner.workspaceId + "\",\"active\":1}]}",
        "{\"spaces\":[{\"id\":\"" + owner.workspaceId + "\",\"active\":false,\"active\":true}]}",
        "{\"spaces\":[{\"id\":null,\"id\":\"" + owner.workspaceId + "\",\"active\":true}]}",
        "{\"spaces\":[{\"id\":\"" + owner.workspaceId + "\",\"\\u0061ctive\":true}]}",
        "{\"spaces\":[" + active + "],\"extra\":{\"duplicate\":1,\"duplicate\":2}}",
        "{\"spaces\":[" + active + ",]}",
        "{\"nested\":" + spaces + "}",
        std::string(2 * 1024 * 1024 + 1, ' ') + spaces}) {
        assert(!DesktopHttpTransport::decodeActiveWorkspace(invalid));
    }
    std::string large = "{\"spaces\":[";
    for (unsigned i = 1; i <= 1024; ++i) {
        const auto suffix = std::to_string(i);
        const auto id = "44444444-4444-4444-8444-" + std::string(12 - suffix.size(), '0') + suffix;
        if (i > 1) large += ',';
        large += row(id, i == 1);
    }
    assert(DesktopHttpTransport::decodeActiveWorkspace(large + "]}"));
    assert(!DesktopHttpTransport::decodeActiveWorkspace(large + "," + inactive + "]}"));

    DesktopHttpConfig config;
    config.sessionToken = "synthetic-session";
    config.deviceId = "not-an-installation-authority";
    auto cancellation = std::make_shared<std::atomic_bool>(false);
    config.cancellation = cancellation;
    unsigned calls = 0;
    using IdentityResponse = DesktopHttpTransport::IdentityResponse;
    const auto get = [&](const DesktopHttpConfig& request, std::string_view path) -> IdentityResponse {
        ++calls;
        assert(request.sessionToken == config.sessionToken);
        assert(request.baseOrigin == config.baseOrigin && request.deviceId.empty());
        if (calls == 1) {
            assert(path == "/desktop/settings/spaces" && request.workspaceId.empty());
            return {200, spaces};
        }
        assert(calls == 2 && path == "/api/v1/auth/me" && request.workspaceId == owner.workspaceId);
        return {200, meResponse(owner.userId, owner.workspaceId)};
    };
    auto identity = DesktopHttpTransport(config).accountIdentity(get).identity;
    assert(identity && identity->userId == owner.userId && identity->workspaceId == owner.workspaceId && calls == 2);
    // Current server response shapes, synthetic content only. Nested account
    // identifiers and display text must not replace the root authority.
    const auto fullSpaces = R"({"spaces":[{"id":"22222222-2222-4222-8222-222222222222",
        "name":"Моё тестовое пространство","kind":"personal","role":"owner","active":true}]})";
    const auto fullMe = R"({"user_id":"11111111-1111-4111-8111-111111111111",
        "workspace_id":"22222222-2222-4222-8222-222222222222",
        "active_session_id":"33333333-3333-4333-8333-333333333333",
        "linked_providers":[{"provider":"yandex","provider_subject":"synthetic",
            "is_primary":true,"confirmed_at":"2026-09-06T00:00:00Z"}],
        "policy":{"workspace_id":"44444444-4444-4444-8444-444444444444",
            "providers":[{"provider":"yandex","enabled":true,"label":"Яндекс","requires_email":true}],
            "residency":{"require_ru_local":true,"residency_region_tag":"ru-local"},
            "enrollment":{"allow_provider_self_enrollment":false},"consent_version":"test",
            "consent":{"language":"ru","version":"test","content_markdown":"Тест [ссылка]\n\"текст\""}},
        "registered_devices":[{"device_id":"55555555-5555-4555-8555-555555555555",
            "status":"active","registration_state":"registered","created_at":"2026-09-06T00:00:00Z"}],
        "billing":{"plan_code":"personal","state":"active","trial_ends_at":null,
            "paid_through":"2026-10-06T00:00:00Z","bonus_until":null,"renewal_resolution":null,
            "processing_unlimited":true,"storage_used_bytes":123,"storage_capacity_bytes":10737418240,
            "handoff_path":"/billing"}})";
    calls = 0;
    identity = DesktopHttpTransport(config).accountIdentity(
        [&](const DesktopHttpConfig& request, std::string_view path) -> IdentityResponse {
            (void)get(request, path); // Check the same headers and two-request order.
            return {200, calls == 1 ? fullSpaces : fullMe};
        }).identity;
    assert(identity && identity->userId == owner.userId && identity->workspaceId == owner.workspaceId && calls == 2);
    for (unsigned failAt : {1U, 2U}) {
        calls = 0;
        assert(!DesktopHttpTransport(config).accountIdentity(
            [&](const DesktopHttpConfig& request, std::string_view path) -> IdentityResponse {
                const auto body = get(request, path);
                return calls == failAt ? IdentityResponse{0, {}, true} : body;
            }).identity);
        assert(calls == failAt);
    }
    for (unsigned cancelAt : {0U, 1U, 2U}) {
        calls = 0;
        cancellation->store(cancelAt == 0);
        assert(!DesktopHttpTransport(config).accountIdentity(
            [&](const DesktopHttpConfig& request, std::string_view path) -> IdentityResponse {
                const auto body = get(request, path);
                if (calls == cancelAt) cancellation->store(true);
                return body;
            }).identity);
        assert(calls == cancelAt);
        cancellation->store(false);
    }
    for (const auto& invalidMe : {meResponse(owner.userId, owner.userId), std::string("{}"),
        "{\"user_id\":\"" + owner.userId + "\",\"workspace_id\":\"" + owner.workspaceId + "\",\"active_session_id\":null}"}) {
        calls = 0;
        assert(!DesktopHttpTransport(config).accountIdentity(
            [&](const DesktopHttpConfig& request, std::string_view path) -> IdentityResponse {
                const auto body = get(request, path);
                return calls == 2 ? IdentityResponse{200, invalidMe} : body;
            }).identity);
    }
    calls = 0;
    assert(!DesktopHttpTransport(config).accountIdentity(
        [&](const auto&, auto) -> IdentityResponse { ++calls; return {200, "{\"spaces\":[]}"}; }).identity);
    assert(calls == 1);
    config.workspaceId = owner.workspaceId;
    calls = 0;
    assert(DesktopHttpTransport(config).accountIdentity(
        [&](const DesktopHttpConfig& request, std::string_view path) -> IdentityResponse {
            ++calls;
            assert(path == "/api/v1/auth/me" && request.workspaceId == owner.workspaceId && request.deviceId.empty());
            return {200, meResponse(owner.userId, owner.workspaceId)};
        }).identity);
    assert(calls == 1);
    config.workspaceId = "invalid";
    calls = 0;
    assert(!DesktopHttpTransport(config).accountIdentity(get).identity && calls == 0);
    config.workspaceId.clear();
    // Empty callback now selects the ordinary native adapter. Keep this failure
    // test explicitly synthetic so Windows never contacts the real service.
    const auto unavailable = DesktopHttpTransport(config).accountIdentity(
        [](const auto&, auto) -> IdentityResponse { return {0, {}, true}; });
    assert(!unavailable.identity && unavailable.status == DesktopTransportStatus::retryableFailure);
    config.sessionToken.clear();
    calls = 0;
    assert(!DesktopHttpTransport(config).accountIdentity(get).identity && calls == 0);
}

void testIdentityFailures() {
    using namespace graf::windows;
    using Response = DesktopHttpTransport::IdentityResponse;
    DesktopHttpConfig config;
    config.sessionToken = "synthetic-session";
    const auto spaces = "{\"spaces\":[{\"id\":\"" + owner.workspaceId + "\",\"active\":true}]}";
    // Both bootstrap steps must retain the distinction between network/server
    // failure and a missing/revoked session. A valid body cannot override status.
    for (unsigned failAt : {1U, 2U}) {
        for (unsigned status : {0U, 200U, 408U, 429U, 500U, 503U, 504U, 401U, 403U, 302U, 404U}) {
            unsigned calls = 0;
            const bool transportFailed = status == 0 || status == 200;
            const auto result = DesktopHttpTransport(config).accountIdentity(
                [&](const DesktopHttpConfig& request, std::string_view) -> Response {
                    ++calls;
                    assert(request.sessionToken == config.sessionToken && request.deviceId.empty());
                    const auto body = calls == 1 ? spaces : meResponse(owner.userId, owner.workspaceId);
                    return {calls == failAt ? status : 200, body, calls == failAt && transportFailed};
                });
            assert(!result.identity && calls == failAt);
            const auto expected = transportFailed || status == 408 || status == 429 || status >= 500
                ? DesktopTransportStatus::retryableFailure : DesktopTransportStatus::authRequired;
            assert(result.status == expected);
        }
    }
    unsigned calls = 0;
    config.sessionToken.clear();
    const auto missing = DesktopHttpTransport(config).accountIdentity([&](const auto&, auto) -> Response {
        ++calls; return {200, meResponse(owner.userId, owner.workspaceId)};
    });
    assert(!missing.identity && missing.status == DesktopTransportStatus::authRequired && calls == 0);
}

std::string syncState(std::string_view status, std::string_view conflict,
                      std::string_view action = "contact_operator") {
    return std::string(R"({"meeting":{"meeting_id":"meeting-id"},"upload_session":{"session_id":"session-id","status":")") +
        std::string(status) + R"(","accepted_bytes_by_track":{"manifest":10,"media":20,"playback":30}},"conflict":{"state":")" +
        std::string(conflict) + R"(","next_action":")" + std::string(action) + R"("}})";
}

void testCalendarMatchReceipt() {
    using namespace graf::windows;
    using State = CalendarMatchReceiptState;
    const std::string_view recording = "33333333-3333-4333-8333-333333333333";
    const std::string_view attempt = "44444444-4444-4444-8444-444444444444";
    const std::string_view meeting = "55555555-5555-4555-8555-555555555555";
    const std::string_view revision = "initial-revision-1";
    const std::string body = R"({
        "local_recording_id":"33333333-3333-4333-8333-333333333333",
        "local_media_revision_id":"initial-revision-1",
        "meeting":{"meeting_id":"55555555-5555-4555-8555-555555555555","access_state":"owner","deletion_state":"none"},
        "media_revision":{"local_media_revision_id":"initial-revision-1","status":"pending_upload"},
        "conflict":{"state":"none","reason":null},
        "calendar_match_receipt":{"attempt_id":"44444444-4444-4444-8444-444444444444","state":"matched_user"}
    })";
    const auto replace = [&](std::string_view before, std::string_view after) {
        auto changed = body;
        const auto at = changed.find(before);
        assert(at != std::string::npos);
        changed.replace(at, before.size(), after);
        return changed;
    };
    const auto decode = [&](std::string_view json, unsigned status = 200, bool failed = false,
                            CalendarMatchIntent intent = CalendarMatchIntent::userSelected) {
        return DesktopHttpTransport::decodeCalendarMatchReceipt(
            {status, CustodyString(json), failed}, recording, revision, attempt, intent, meeting);
    };
    const auto rejected = [](const CalendarMatchReceipt& result) {
        assert(result.state == State::unproved && !result.meetingId);
    };
    const auto proof = decode(body);
    assert(proof.state == State::proved && proof.meetingId && std::string_view(*proof.meetingId) == meeting);
    assert(decode(replace("matched_user", "declined_by_user"), 200, false, CalendarMatchIntent::userDeclined).state ==
        State::proved);
    for (const auto conflict : {"upload_session_expired", "processing_failed", "processing_blocked"}) {
        assert(decode(replace(R"("state":"none")", std::string(R"("state":")") + conflict + '"')).state == State::proved);
    }
    for (const auto reason : {"sync_state_dependency_unavailable", "upload_session_unavailable", "meeting_unavailable", ""}) {
        const auto fields = std::string(R"("state":"dependency_unavailable","reason":")") + reason + '"';
        const auto result = decode(replace(R"("state":"none","reason":null)", fields));
        if (std::string_view(reason) == "meeting_unavailable" || *reason == '\0') rejected(result);
        else assert(result.state == State::proved);
    }
    for (const auto& bad : {
        replace(recording, "13333333-3333-4333-8333-333333333333"),
        replace(R"("local_media_revision_id":"initial-revision-1",
)", R"("local_media_revision_id":"another",
)"),
        replace(R"("media_revision":{"local_media_revision_id":"initial-revision-1")",
                R"("media_revision":{"local_media_revision_id":"another")"),
        replace(meeting, "15555555-5555-4555-8555-555555555555"),
        replace(attempt, "14444444-4444-4444-8444-444444444444"),
        replace("matched_user", "declined_by_user"),
        replace(R"("access_state":"owner")", R"("access_state":"access_revoked")"),
        replace(R"("deletion_state":"none")", R"("deletion_state":"deleting")"),
        replace("pending_upload", "deleted"),
        replace(R"("state":"none")", R"("state":"server_expected_metadata_mismatch")"),
        replace(R"("state":"none")", R"("state":"dependency_unavailable")"),
        replace(R"("state":"none")", R"("state":"future_unknown")"),
        replace(R"("state":"none",)", ""),
        replace(R"("state":"matched_user")", R"("state":"matched_user","st\u0061te":"declined_by_user")"),
        replace(R"("calendar_match_receipt":)", R"("calendar_match_receipt":null,"calendar_match_receip\u0074":)"),
        replace(R"("calendar_match_receipt":{"attempt_id":"44444444-4444-4444-8444-444444444444","state":"matched_user"})",
                R"("calendar_match_receipt":null)"),
        replace(R"(,"reason":null},
        "calendar_match_receipt":{"attempt_id":"44444444-4444-4444-8444-444444444444","state":"matched_user"})",
                R"(,"reason":null})"),
        replace(R"(,"reason":null},)", R"(,"reason":null},"extension":{"k":1,"\u006b":2},)"),
        body.substr(0, body.size() - 1), body + " trailing", body + std::string(2 * 1024 * 1024, ' ')}) {
        rejected(decode(bad));
    }
    const auto missing = decode(R"({"code":"recording_not_found"})", 404);
    assert(missing.state == State::recordingNotFound && !missing.meetingId);
    rejected(decode(R"({"detail":"Not Found"})", 404));
    rejected(decode(R"({"code":"recording_not_found","co\u0064e":"not_found"})", 404));
    rejected(decode(R"({"code":"recording_not_found"})", 404, true));
    rejected(decode(body, 302));
    rejected(decode(body, 200, true));
    rejected(decode(body, 200, false, CalendarMatchIntent::automatic));
    const std::atomic<bool> cancelled{true};
    rejected(DesktopHttpTransport::decodeCalendarMatchReceipt(
        {200, CustodyString(body)}, recording, revision, attempt, CalendarMatchIntent::userSelected, {}, &cancelled));
    assert(DesktopHttpTransport::decodeCalendarMatchReceipt(
        {200, CustodyString(body)}, recording, revision, attempt, CalendarMatchIntent::userSelected).state ==
        State::proved);
    const DesktopHttpTransport::ProtectedUploadResponse missingResponse{404, R"({"code":"recording_not_found"})"};
    rejected(DesktopHttpTransport::decodeCalendarMatchReceipt(
        missingResponse, recording, revision, attempt, CalendarMatchIntent::userSelected, {}, &cancelled));

    const DesktopHttpTransport::ProtectedUploadResponse response{200, CustodyString(body)};
    CustodyBytes pressure;
    pressure.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
    assert(CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit);
    rejected(DesktopHttpTransport::decodeCalendarMatchReceipt(
        response, recording, revision, attempt, CalendarMatchIntent::userSelected));
}

void testCalendarUploadSessionProof(const graf::windows::ProtectedDesktopHttpConfig& config,
    const graf::windows::CalendarMatchReceiptQuery& query, std::string_view legacyBody, std::atomic_bool& cancellation) {
    using namespace graf::windows;
    using Clock = std::chrono::steady_clock;
    using State = CalendarMatchReceiptState;
    using Response = DesktopHttpTransport::ProtectedUploadResponse;
    constexpr std::string_view meeting = "66666666-6666-4666-8666-666666666666";
    constexpr std::string_view revision = "77777777-7777-4777-8777-777777777777";
    constexpr std::string_view session = "88888888-8888-4888-8888-888888888888";
    const std::array<std::uint64_t, 3> packageSizes{100, 200, 300};
    auto expected = query;
    expected.knownMeetingId = meeting;
    const auto replace = [](std::string_view body, std::string_view from, std::string_view to) {
        CustodyString edited(body);
        const auto at = edited.find(from);
        assert(at != CustodyString::npos);
        edited.replace(at, from.size(), to);
        return edited;
    };
    const auto withRevision = replace(legacyBody, "\"status\":\"pending_upload\"",
        R"("status":"pending_upload","media_revision_id":"77777777-7777-4777-8777-777777777777")");
    const auto until = Clock::now() + std::chrono::seconds(10);
    const auto fetch = [&](std::string_view body) {
        return DesktopHttpTransport::calendarMatchReceipt(config, query, until,
            [&](const auto&, const auto&, auto) { return Response{200, CustodyString(body)}; });
    };
    const auto receipt = fetch(withRevision);
    const auto legacy = fetch(legacyBody);
    const auto invalid = fetch(replace(withRevision, revision, "00000000-0000-0000-0000-000000000000"));
    const auto bare = DesktopHttpTransport::decodeCalendarMatchReceipt({200, withRevision}, query.recordingId,
        query.revisionId, query.attemptId, query.intent);
    assert(receipt.state == State::proved && receipt.provedServerMediaRevisionId() == revision);
    for (const auto* other : {&legacy, &invalid, &bare})
        assert(other->state == State::proved && other->provedServerMediaRevisionId().empty());

    constexpr std::string_view wireBody = R"({
        "session_id":"88888888-8888-4888-8888-888888888888",
        "meeting_id":"66666666-6666-4666-8666-666666666666",
        "media_revision_id":"77777777-7777-4777-8777-777777777777",
        "status":"pending","expires_at":"2026-01-01T00:00:00Z",
        "expected_tracks":["media","playback","manifest"],
        "expected_track_sizes":{"manifest":100,"media":200,"playback":300}
    })";
    Response response{200, CustodyString(wireBody)};
    unsigned sends = 0;
    bool cancelOnReply = false;
    const DesktopHttpTransport::ProtectedCalendarReceiptGet get = [&](const auto& scoped, const auto& call, auto limit) {
        ++sends;
        assert(limit == until && call.method == "GET" && call.body.empty() && !call.protectedBody &&
            call.idempotencyKey.empty() && !call.byteOffset && call.contentSha256.empty());
        assert(call.path == "/api/v1/desktop/meetings/66666666-6666-4666-8666-666666666666/"
            "upload-sessions/88888888-8888-4888-8888-888888888888?"
            "expected_media_revision_id=77777777-7777-4777-8777-777777777777");
        assert(scoped.baseOrigin == config.baseOrigin && scoped.sessionToken == config.sessionToken &&
            scoped.workspaceId == config.workspaceId && scoped.deviceId == config.deviceId &&
            scoped.cancellation == config.cancellation && scoped.scopedAccount &&
            scoped.scopedAccount->userId == query.userId && scoped.scopedAccount->workspaceId == query.workspaceId);
        if (cancelOnReply) cancellation.store(true);
        return response;
    };
    const auto verify = [&](const auto& snapshot, const auto& proof) {
        return DesktopHttpTransport::verifyCalendarUploadSession(snapshot, expected, proof, session, packageSizes, until, get);
    };
    assert(verify(config, receipt) && sends == 1);
    response.body = replace(wireBody, "pending", "uploading");
    assert(verify(config, receipt) && sends == 2);

    constexpr std::string_view otherRecording = "99999999-9999-4999-8999-999999999999";
    const std::string otherLocalRevision = std::string(otherRecording) + "--initial";
    auto otherQuery = query;
    otherQuery.recordingId = otherRecording;
    otherQuery.revisionId = otherLocalRevision;
    otherQuery.knownMeetingId = session;
    otherQuery.attemptId = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
    auto otherBody = withRevision;
    for (int field = 0; field < 3; ++field) otherBody = replace(otherBody, query.recordingId, otherRecording);
    constexpr std::string_view otherRevision = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
    constexpr std::string_view otherSession = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
    otherBody = replace(replace(otherBody, meeting, session), revision, otherRevision);
    otherBody = replace(otherBody, query.attemptId, otherQuery.attemptId);
    const auto otherReceipt = DesktopHttpTransport::calendarMatchReceipt(config, otherQuery, until,
        [&](const auto&, const auto&, auto) { return Response{200, otherBody}; });
    assert(otherReceipt.state == State::proved && otherReceipt.provedServerMediaRevisionId() == otherRevision);
    const auto otherWire = replace(replace(replace(wireBody, session, otherSession), meeting, session),
        revision, otherRevision);
    unsigned otherSends = 0;
    assert(!DesktopHttpTransport::verifyCalendarUploadSession(config, expected, otherReceipt,
        otherSession, packageSizes, until, [&](const auto&, const auto&, auto) {
            ++otherSends;
            return Response{200, otherWire};
        }) && otherSends == 0);

    auto tampered = receipt;
    tampered.meetingId = CustodyString(session);
    for (const auto* other : std::array<const CalendarMatchReceipt*, 4>{&legacy, &invalid, &bare, &tampered})
        assert(!verify(config, *other));
    for (const auto member : {&ProtectedDesktopHttpConfig::baseOrigin, &ProtectedDesktopHttpConfig::sessionToken,
                             &ProtectedDesktopHttpConfig::deviceId, &ProtectedDesktopHttpConfig::workspaceId}) {
        auto wrong = config;
        wrong.*member = session;
        assert(!verify(wrong, receipt));
    }
    auto wrong = config;
    wrong.confirmedIdentity->sessionDeviceId.reset();
    assert(!verify(wrong, receipt));
    wrong = config;
    wrong.confirmedIdentity->userId = session;
    assert(!verify(wrong, receipt));
    assert(!DesktopHttpTransport::verifyCalendarUploadSession(config, expected, receipt, "not-a-uuid", packageSizes, until, get));
    assert(!DesktopHttpTransport::verifyCalendarUploadSession(config, expected, receipt, session, {100, 0, 300}, until, get));
    assert(!DesktopHttpTransport::verifyCalendarUploadSession(config, expected, receipt, session, packageSizes, Clock::now(), get));
    cancellation.store(true);
    assert(!verify(config, receipt) && sends == 2);
    cancellation.store(false);

    const auto reject = [&](Response bad) {
        response = std::move(bad);
        const auto before = sends;
        assert(!verify(config, receipt) && sends == before + 1);
    };
    for (const auto id : {session, meeting, revision}) reject({200, replace(wireBody, id, query.recordingId)});
    for (const auto status : {"finalized", "expired", "retrying", "PENDING"}) reject({200, replace(wireBody, "pending", status)});
    for (const auto code : {201U, 302U, 401U, 403U, 404U, 409U, 503U}) reject({code, CustodyString(wireBody)});
    reject({200, CustodyString(wireBody), true});
    reject({200, CustodyString(wireBody), false, {}, {}, 1});
    reject({200, replace(wireBody, R"("media","playback","manifest")", R"("media","media","manifest")")});
    reject({200, replace(wireBody, R"("media","playback","manifest")", R"("media","playback","unknown")")});
    reject({200, replace(wireBody, R"("media":200,)", "")});
    reject({200, replace(wireBody, R"("media":200)", R"("media":200,"\u006dedia":200)")});
    reject({200, replace(wireBody, R"("status":"pending")", R"("status":"pending","\u0073tatus":"pending")")});
    for (const auto value : {"0", "201", "200.0", "\"200\"", "18446744073709551616"}) {
        reject({200, replace(wireBody, "200", value)});
    }
    reject({200, replace(wireBody, R"("expires_at":"2026-01-01T00:00:00Z",)", "")});
    reject({200, replace(wireBody, "\"expires_at\"", "\"unknown\"")});
    for (const auto value : {"\"\"", "null", "\" \"", "12", "\"not-a-timestamp\"", "\"2026-02-30T00:00:00Z\""}) reject({200, replace(wireBody, "\"2026-01-01T00:00:00Z\"", value)});
    reject({200, replace(wireBody, "2026-01-01T00:00:00Z", std::string(65, 'x'))});
    CustodyString oversized(wireBody);
    oversized.append(8192, ' ');
    reject({200, std::move(oversized)});
    cancelOnReply = true;
    reject({200, CustodyString(wireBody)});
    cancellation.store(false);

    const CustodyString postPath = "/api/v1/desktop/meetings/66666666-6666-4666-8666-666666666666/upload-sessions";
    const auto sessionKey = DesktopApiClient::idempotencyKey<CustodyString>("calendar-upload-session",
        query.recordingId, query.attemptId);
    CustodyString firstBody;
    unsigned posts = 0;
    unsigned reads = 0;
    bool cancelOnPost = false;
    Response post{0, {}, true};
    response = {200, CustodyString(wireBody)};
    cancelOnReply = false;
    const DesktopHttpTransport::ProtectedCalendarReceiptGet wire = [&](const auto& scoped, const auto& call, auto limit) {
        if (call.method == "GET") {
            ++reads;
            return get(scoped, call, limit);
        }
        ++posts;
        assert(call.method == "POST" && call.path == postPath && limit == until && call.jsonBody &&
            !call.protectedBody && !call.byteOffset && call.contentSha256.empty() && call.idempotencyKey == sessionKey);
        assert(scoped.sessionToken == config.sessionToken && scoped.deviceId == config.deviceId &&
            scoped.scopedAccount && scoped.scopedAccount->userId == query.userId &&
            scoped.scopedAccount->workspaceId == query.workspaceId);
        if (posts == 1) {
            firstBody = call.body;
            assert(firstBody.find(revision) != CustodyString::npos && firstBody.find(query.attemptId) != CustodyString::npos &&
                firstBody.find(R"("expected_tracks":["manifest","media","playback"])") != CustodyString::npos &&
                firstBody.find(R"("expected_track_sizes":{"manifest":100,"media":200,"playback":300})") != CustodyString::npos);
        } else assert(call.body == firstBody);
        if (cancelOnPost) cancellation.store(true);
        return post;
    };
    const auto admit = [&](const auto& snapshot, const auto& proof) {
        return DesktopHttpTransport::admitCalendarUploadSession(snapshot, expected, proof, packageSizes, until, wire);
    };
    assert(!admit(config, bare) && !admit(config, otherReceipt) && posts == 0 && reads == 0);
    auto changedToken = config;
    changedToken.sessionToken += "-new";
    assert(!admit(changedToken, receipt) && posts == 0 && reads == 0);
    assert(!admit(config, receipt) && posts == 1 && reads == 0); // Accepted on the server, response lost.
    post = {404, CustodyString(wireBody)};
    assert(!admit(config, receipt) && posts == 2 && reads == 0);
    post = {200, replace(wireBody, R"("session_id":)", R"("session_id":"88888888-8888-4888-8888-888888888888","\u0073ession_id":)")};
    assert(!admit(config, receipt) && posts == 3 && reads == 0);
    post = {200, CustodyString(wireBody)};
    response.body = replace(wireBody, "200", "201");
    assert(!admit(config, receipt) && posts == 4 && reads == 1);
    response.body = wireBody;
    cancelOnPost = true;
    assert(!admit(config, receipt) && posts == 5 && reads == 1);
    cancellation.store(false);
    cancelOnPost = false;
    const auto admitted = admit(config, receipt);
    assert(admitted && *admitted == session && posts == 6 && reads == 2);
}

void testScopedCalendarMatchReceipt() {
    using namespace graf::windows;
    using Clock = std::chrono::steady_clock;
    using State = CalendarMatchReceiptState;
    const std::string device = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
    const auto oldMe = meResponse(owner.userId, owner.workspaceId);
    const auto withDevice = [&](std::string_view value) {
        return oldMe.substr(0, oldMe.size() - 1) + ",\"active_session_device_id\":" + std::string(value) + "}";
    };
    const auto provedIdentity = DesktopHttpTransport::decodeAccountIdentity(withDevice("\"" + device + "\""));
    assert(provedIdentity && provedIdentity->sessionDeviceId == device);
    for (const auto invalid : {"null", "1", "\"bad\"", "\"AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA\"",
                               "\"00000000-0000-0000-0000-000000000000\""}) {
        const auto identity = DesktopHttpTransport::decodeAccountIdentity(withDevice(invalid));
        assert(identity && !identity->sessionDeviceId);
    }
    auto listedMe = oldMe;
    listedMe.replace(listedMe.rfind("[]"), 2, "[{\"device_id\":\"" + device + "\"}]");
    const auto listed = DesktopHttpTransport::decodeAccountIdentity(listedMe);
    assert(listed && !listed->sessionDeviceId);
    DesktopHttpConfig identitySnapshot;
    identitySnapshot.workspaceId = owner.workspaceId;
    identitySnapshot.confirmedIdentity = provedIdentity;
    const auto resolved = DesktopHttpTransport::resolveAccountIdentity(identitySnapshot, {});
    assert(resolved.identity && resolved.identity->sessionDeviceId == device);
    auto cancellation = std::make_shared<std::atomic_bool>(false);
    ProtectedDesktopHttpConfig config;
    config.baseOrigin = "https://example.org";
    config.workspaceId = owner.workspaceId.c_str();
    config.deviceId = "33333333-3333-4333-8333-333333333333";
    config.sessionToken = "synthetic-session";
    config.confirmedIdentity = BasicDesktopAccountIdentity<CustodyString>{owner.userId.c_str(), owner.workspaceId.c_str()};
    config.confirmedIdentity->sessionDeviceId = config.deviceId;
    config.cancellation = cancellation;
    const CalendarMatchReceiptQuery query{
        "https://example.org", owner.userId, owner.workspaceId, "33333333-3333-4333-8333-333333333333",
        "44444444-4444-4444-8444-444444444444", "44444444-4444-4444-8444-444444444444--initial",
        "55555555-5555-4555-8555-555555555555", CalendarMatchIntent::userDeclined, {}};
    const auto until = Clock::now() + std::chrono::seconds(10);
    unsigned sends = 0;
    unsigned status = 404;
    bool cancelAfterSend = false, failTransport = false;
    std::string_view body = R"({"code":"recording_not_found"})";
    const DesktopHttpTransport::ProtectedCalendarReceiptGet get = [&](const auto& scoped, const auto& call, auto limit) {
        ++sends;
        assert(limit == until && call.method == "GET" && call.body.empty() && !call.protectedBody &&
            call.idempotencyKey.empty() && !call.byteOffset && call.contentSha256.empty());
        assert(call.path == "/api/v1/desktop/recordings/44444444-4444-4444-8444-444444444444/"
            "sync-state?local_media_revision_id=44444444-4444-4444-8444-444444444444--initial&include_calendar_match_receipt=true");
        assert(scoped.baseOrigin == config.baseOrigin && scoped.workspaceId == config.workspaceId &&
            scoped.deviceId == config.deviceId && scoped.sessionToken == config.sessionToken &&
            scoped.cancellation == cancellation && scoped.scopedAccount &&
            std::string_view(scoped.scopedAccount->userId) == query.userId &&
            std::string_view(scoped.scopedAccount->workspaceId) == query.workspaceId);
        if (cancelAfterSend) cancellation->store(true);
        return DesktopHttpTransport::ProtectedUploadResponse{status, CustodyString(body), failTransport};
    };
    const auto fetch = [&](const auto& snapshot, const auto& expected) {
        return DesktopHttpTransport::calendarMatchReceipt(snapshot, expected, until, get);
    };
    assert(fetch(config, query).state == State::recordingNotFound && sends == 1);
    body = R"({
        "local_recording_id":"44444444-4444-4444-8444-444444444444",
        "local_media_revision_id":"44444444-4444-4444-8444-444444444444--initial",
        "meeting":{"meeting_id":"66666666-6666-4666-8666-666666666666","access_state":"owner","deletion_state":"none"},
        "media_revision":{"local_media_revision_id":"44444444-4444-4444-8444-444444444444--initial","status":"pending_upload"},
        "conflict":{"state":"none"},
        "calendar_match_receipt":{"attempt_id":"55555555-5555-4555-8555-555555555555","state":"declined_by_user"}
    })";
    const CustodyString receiptBody(body);
    testCalendarUploadSessionProof(config, query, receiptBody, *cancellation);
    status = 200;
    assert(fetch(config, query).state == State::proved && sends == 2);
    const auto unchanged = sends;
    for (const auto mutation : {
        &CalendarMatchReceiptQuery::origin, &CalendarMatchReceiptQuery::userId,
        &CalendarMatchReceiptQuery::workspaceId, &CalendarMatchReceiptQuery::deviceId,
        &CalendarMatchReceiptQuery::recordingId, &CalendarMatchReceiptQuery::revisionId,
        &CalendarMatchReceiptQuery::attemptId, &CalendarMatchReceiptQuery::knownMeetingId}) {
        auto invalid = query;
        invalid.*mutation = "wrong&scope=true";
        assert(fetch(config, invalid).state == State::unproved);
    }
    auto different = query;
    different.origin = "https://other.example.org";
    assert(fetch(config, different).state == State::unproved);
    different = query;
    different.deviceId = query.recordingId;
    assert(fetch(config, different).state == State::unproved);
    different = query;
    different.intent = CalendarMatchIntent::automatic;
    assert(fetch(config, different).state == State::unproved);
    auto invalid = config;
    invalid.confirmedIdentity.reset();
    assert(fetch(invalid, query).state == State::unproved);
    invalid = config;
    invalid.deviceId.clear();
    assert(fetch(invalid, query).state == State::unproved);
    invalid = config;
    invalid.confirmedIdentity->sessionDeviceId.reset();
    assert(fetch(invalid, query).state == State::unproved);
    invalid.confirmedIdentity->sessionDeviceId.emplace(device.c_str());
    assert(fetch(invalid, query).state == State::unproved);
    invalid = config;
    invalid.sessionToken = "bad\r\nX-Forged: yes";
    assert(fetch(invalid, query).state == State::unproved);
    invalid = config;
    invalid.cancellation.reset();
    assert(fetch(invalid, query).state == State::unproved);
    cancellation->store(true);
    assert(fetch(config, query).state == State::unproved);
    cancellation->store(false);
    assert(DesktopHttpTransport::calendarMatchReceipt(config, query, Clock::now(), get).state == State::unproved);
    assert(sends == unchanged);
    cancelAfterSend = true;
    assert(fetch(config, query).state == State::unproved && sends == unchanged + 1);
    cancellation->store(false);
    cancelAfterSend = false;
    body = R"({"code":"recording_not_found"})";
    status = 404;
    // Give a loaded runner time to reach the wire; advance only after dispatch.
    const auto shortDeadline = Clock::now() + std::chrono::seconds(2);
    assert(DesktopHttpTransport::calendarMatchReceipt(config, query, shortDeadline,
        [&](const auto&, const auto&, auto limit) {
            ++sends;
            assert(limit == shortDeadline);
            std::this_thread::sleep_until(limit);
            return DesktopHttpTransport::ProtectedUploadResponse{404, CustodyString(body)};
        }).state == State::unproved && sends == unchanged + 2);
    failTransport = true;
    assert(fetch(config, query).state == State::unproved);
    failTransport = false;
    body = R"({"detail":"Not Found"})";
    assert(fetch(config, query).state == State::unproved);
    body = R"({"code":"recording_not_found"})";
    for (const auto code : {301U, 401U, 403U, 409U, 429U, 503U}) {
        status = code;
        assert(fetch(config, query).state == State::unproved);
    }
    const auto request = DesktopApiClient::createMeetingRequest<CustodyString>(query.recordingId, query.revisionId,
        60, 1'750'000'000'000, 1'750'000'060'000, 0, query.attemptId);
    assert(request);
    const CalendarMatchReplay frozen{CustodyString(query.attemptId),
        DesktopApiClient::idempotencyKey<CustodyString>("calendar-meeting", query.recordingId, query.attemptId),
        DesktopApiClient::createMeetingBody(*request), 253402300799999ULL};
    const auto checkReplay = [&](std::string_view methods, State result, const auto& snapshot, const auto& expected,
                                  const auto& replay, const auto& respond) {
        std::string seen;
        const auto deadline = Clock::now() + std::chrono::seconds(10);
        const auto actual = DesktopHttpTransport::replayCalendarMeeting(snapshot, expected, replay, deadline,
            [&](const auto& scoped, const auto& call, auto limit) {
                assert(limit == deadline && scoped.baseOrigin == config.baseOrigin &&
                    scoped.sessionToken == config.sessionToken && scoped.workspaceId == config.workspaceId &&
                    scoped.deviceId == config.deviceId && scoped.cancellation == cancellation &&
                    scoped.scopedAccount && scoped.scopedAccount->userId == owner.userId.c_str() &&
                    scoped.scopedAccount->workspaceId == owner.workspaceId.c_str());
                if (call.method == "POST") {
                    assert(call.path == "/api/v1/desktop/meetings/with-calendar-context" && call.jsonBody &&
                        call.body == frozen.body && call.idempotencyKey == frozen.idempotencyKey &&
                        !call.protectedBody && !call.byteOffset && call.contentSha256.empty());
                    seen += 'P';
                } else {
                    assert(call.method == "GET" && call.body.empty() && call.idempotencyKey.empty() &&
                        call.path == "/api/v1/desktop/recordings/44444444-4444-4444-8444-444444444444/"
                            "sync-state?local_media_revision_id=44444444-4444-4444-8444-444444444444--initial&include_calendar_match_receipt=true");
                    seen += 'G';
                }
                return respond(std::string_view(seen));
            });
        assert(seen == methods && actual.state == result);
        if (result == State::proved) assert(actual.meetingId && *actual.meetingId == "66666666-6666-4666-8666-666666666666");
        else assert(!actual.meetingId);
        cancellation->store(false);
    };
    using Response = DesktopHttpTransport::ProtectedUploadResponse;
    const Response absent{404, CustodyString(R"({"code":"recording_not_found"})")};
    const Response found{200, receiptBody};
    const auto none = [&](auto) { return absent; };
    checkReplay("GPG", State::proved, config, query, frozen, [&](auto seen) {
        if (seen == "GP") return Response{0, {}, true}; // Server accepted POST; client lost its response.
        return seen == "G" ? absent : found;
    });
    checkReplay("GPG", State::proved, config, query, frozen, [&](auto seen) {
        if (seen == "GP") throw std::runtime_error("lost synthetic response");
        return seen == "G" ? absent : found;
    });
    for (const auto postStatus : {200U, 404U, 302U, 409U}) {
        checkReplay("GPG", State::unproved, config, query, frozen, [&](auto seen) {
            return seen == "GP" ? Response{postStatus, receiptBody} : absent;
        });
    }
    auto expired = frozen;
    expired.expiresAtMs = 1;
    checkReplay("G", State::proved, config, query, expired, [&](auto) { return found; });
    checkReplay("G", State::unproved, config, query, expired, none);
    auto known = query;
    known.knownMeetingId = "66666666-6666-4666-8666-666666666666";
    checkReplay("G", State::unproved, config, known, frozen, none);
    checkReplay("G", State::unproved, config, query, frozen, [&](auto) {
        return Response{404, CustodyString(R"({"detail":"Not Found"})")};
    });
    auto wrongKey = frozen;
    wrongKey.idempotencyKey = "another";
    checkReplay("", State::unproved, config, query, wrongKey, none);
    auto wrongAttempt = frozen;
    wrongAttempt.attemptId = query.recordingId;
    checkReplay("", State::unproved, config, query, wrongAttempt, none);
    for (const auto field : {query.recordingId, query.revisionId, query.attemptId}) {
        auto wrongBody = frozen;
        const auto value = wrongBody.body.find(field);
        assert(value != CustodyString::npos);
        wrongBody.body[value] = '9';
        checkReplay("", State::unproved, config, query, wrongBody, none);
    }
    auto duplicate = frozen;
    duplicate.body.insert(1, R"("local_recording_id":"44444444-4444-4444-8444-444444444444",)");
    checkReplay("", State::unproved, config, query, duplicate, none);
    auto wrongDevice = config;
    wrongDevice.deviceId = query.recordingId;
    checkReplay("", State::unproved, wrongDevice, query, frozen, none);
    cancellation->store(true);
    checkReplay("", State::unproved, config, query, frozen, none);
    for (const std::string_view phase : {"G", "GP", "GPG"}) {
        checkReplay(phase, State::unproved, config, query, frozen, [&](auto seen) {
            if (seen == phase) cancellation->store(true);
            return seen == "G" ? absent : found;
        });
    }
    for (const std::string_view phase : {"G", "GP", "GPG"}) {
        std::string seen;
        const auto deadline = Clock::now() + std::chrono::seconds(2);
        const auto actual = DesktopHttpTransport::replayCalendarMeeting(config, query, frozen, deadline,
            [&](const auto&, const auto& call, auto limit) {
                assert(limit == deadline);
                seen += call.method == "GET" ? 'G' : 'P';
                if (seen == phase) std::this_thread::sleep_until(limit);
                return seen == "G" ? absent : found;
            });
        assert(seen == phase && actual.state == State::unproved && !actual.meetingId);
    }

}

void testSyncAccessDecoder() {
    using namespace graf::windows;
    const auto body = [](std::string_view value) {
        return std::string(R"({"meeting":{"meeting_id":"meeting-id","access_state":)") +
            std::string(value) + R"(},"upload_session":null,"conflict":{"state":"none"}})";
    };
    const auto allowed = DesktopHttpTransport::decodeSyncState(body(R"("owner")"), "local-id");
    assert(allowed && allowed->truth.accessState == "owner"); // Focused RED: existing decoder drops access.
    for (const auto value : {"unknown", "access_revoked", "stale_device_identity", "future-safe_code-7"}) {
        const auto decoded = DesktopHttpTransport::decodeSyncState(body("\"" + std::string(value) + "\""), "local-id");
        assert(decoded && decoded->truth.accessState == value);
        assert(uploadAccessBlocks(decoded->truth));
    }
    const auto escaped = DesktopHttpTransport::decodeSyncState(body(R"("\u006fwner")"), "local-id");
    assert(escaped && escaped->truth.accessState == "owner");
    const auto limit = DesktopHttpTransport::decodeSyncState(body("\"" + std::string(64, 'a') + "\""), "local-id");
    assert(limit && limit->truth.accessState == std::string(64, 'a'));
    std::string escapedLimit = "\"";
    for (unsigned n = 0; n != 64; ++n) escapedLimit += R"(\u0061)";
    escapedLimit += "\"";
    const auto decodedLimit = DesktopHttpTransport::decodeSyncState(body(escapedLimit), "local-id");
    assert(decodedLimit && decodedLimit->truth.accessState == std::string(64, 'a'));
    for (const auto& json : {
        body("null"),
        std::string(R"({"meeting":{"meeting_id":"meeting-id"},"conflict":{"state":"none"}})"),
        std::string(R"({"access_state":"owner","meeting":{"meeting_id":"meeting-id","metadata":{"access_state":"owner"}},"conflict":{"state":"none"}})")}) {
        const auto decoded = DesktopHttpTransport::decodeSyncState(json, "local-id");
        assert(decoded && !decoded->truth.accessState); // Root/nested fields cannot supply meeting access.
    }
    const auto canonical = body(R"("owner")");
    const auto replace = [&](std::string_view before, std::string_view after) {
        auto json = canonical; const auto at = json.find(before); assert(at != std::string::npos);
        json.replace(at, before.size(), after); return json;
    };
    for (const auto value : {"true", "false", "7", "[]", "{}", R"("")", R"("OWNER")", R"(" owner")",
                             R"("owner ")", R"("a.b")", R"("\u0000")", R"("\n")", R"("\u0430")",
                             R"("\uD800")", R"("bad\q")"}) {
        assert(!DesktopHttpTransport::decodeSyncState(body(value), "local-id"));
    }
    assert(!DesktopHttpTransport::decodeSyncState(body("\"" + std::string(65, 'a') + "\""), "local-id"));
    assert(!DesktopHttpTransport::decodeSyncState(body("\"" + std::string(1, static_cast<char>(0x80)) + "\""), "local-id"));
    for (const auto& invalid : {
        canonical + " trailing", canonical.substr(0, canonical.size() - 1),
        replace(R"("access_state":"owner")", R"("access_state":null,"access_state":"owner")"),
        replace(R"("access_state":"owner")", R"("access_state":"owner","access_\u0073tate":"access_revoked")"),
        replace(R"("meeting":)", R"("meeting":{},"mee\u0074ing":)"),
        replace(R"("meeting_id":"meeting-id")", R"("meeting_id":"meeting-id","meeting_id":"other")"),
        replace(R"("meeting_id":"meeting-id")", R"("metadata":{"meeting_id":"meeting-id"})"),
        replace(R"("meeting_id":"meeting-id",)", R"("meeting_id":"meeting-id",,)"),
        replace(R"("access_state":"owner"})", R"("access_state":"owner",})"),
        std::string(R"({"metadata":{"meeting":{"meeting_id":"meeting-id","access_state":"owner"}},"conflict":{"state":"none"}})"),
        std::string(R"({"meeting":null,"conflict":{"state":"none"}})"),
        std::string(R"({"meeting":[],"conflict":{"state":"none"}})"),
        std::string(R"({"meeting":"owner","conflict":{"state":"none"}})")}) {
        assert(!DesktopHttpTransport::decodeSyncState(invalid, "local-id"));
    }
    auto deep = canonical; deep.insert(1, "\"metadata\":" + std::string(40, '[') + "null" + std::string(40, ']') + ",");
    assert(!DesktopHttpTransport::decodeSyncState(deep, "local-id"));
    assert(!DesktopHttpTransport::decodeSyncState(std::string(2 * 1024 * 1024 + 1, ' ') + canonical, "local-id"));
}

void testSyncAccessNoErase(const std::filesystem::path& root) {
    using namespace graf::windows;
    std::filesystem::create_directories(root);
    const auto ledger = root / "queue.json";
    DesktopUploadQueueService queue(ledger, root); assert(queue.load());
    UploadCustodyItem row; row.localRecordingId = "local-id"; row.directoryId = "directory"; row.sessionId = "session";
    row.packageDirectory = root / "package"; row.ownerUserId = owner.userId; row.ownerWorkspaceId = owner.workspaceId;
    assert(queue.enqueue(row));
    for (const auto access : {"access_revoked", "stale_device_identity"}) {
        const auto refused = DesktopHttpTransport::decodeSyncState(
            std::string(R"({"meeting":{"meeting_id":"meeting-id","access_state":")") + access +
            R"("},"conflict":{"state":"none"}})", "local-id");
        assert(refused && queue.reconcile(refused->truth));
        for (const auto json : {
            R"({"meeting":{"meeting_id":"meeting-id"},"conflict":{"state":"none"}})",
            R"({"meeting":{"meeting_id":"meeting-id","access_state":null},"conflict":{"state":"none"}})"}) {
            const auto absent = DesktopHttpTransport::decodeSyncState(json, "local-id");
            assert(absent && !absent->truth.accessState && queue.reconcile(absent->truth));
            assert(queue.items()[0].accessState == access);
            DesktopUploadQueueService cold(ledger, root); assert(cold.load());
            assert(cold.items()[0].accessState == access && uploadAccessBlocks(cold.items()[0]));
        }
    }
    const auto allowed = DesktopHttpTransport::decodeSyncState(
        R"({"meeting":{"meeting_id":"meeting-id","access_state":"owner"},"conflict":{"state":"none"}})", "local-id");
    assert(allowed && queue.reconcile(allowed->truth));
    DesktopUploadQueueService cold(ledger, root); assert(cold.load());
    assert(cold.items()[0].accessState == "owner" && !uploadAccessBlocks(cold.items()[0]));
}

void testSyncDecoder() {
    using namespace graf::windows;
    for (const auto status : {"finalized", "degraded"}) {
        for (const auto conflict : {"none", "processing_failed", "processing_blocked"}) {
            const auto decoded = DesktopHttpTransport::decodeSyncState(syncState(status, conflict), "local-id");
            assert(decoded && decoded->truth.finalized && !decoded->blockedByConflict);
            assert(!decoded->needsNewUploadSession && decoded->truth.localRecordingId == "local-id");
            assert((decoded->truth.acceptedBytes == std::array<std::uint64_t, 3>{10, 20, 30}));
        }
        for (const auto conflict : {"server_meeting_deleted", "access_revoked", "stale_device_identity",
                                    "metadata_mismatch", "future_unknown_conflict", "upload_session_expired"}) {
            const auto decoded = DesktopHttpTransport::decodeSyncState(syncState(status, conflict, "create_upload_session"), "local-id");
            assert(decoded && decoded->blockedByConflict && !decoded->truth.finalized);
            assert(!decoded->needsNewUploadSession);
        }
    }
    for (const auto status : {"created", "uploading", "expired", "failed"}) {
        for (const auto conflict : {"processing_failed", "processing_blocked", "server_meeting_deleted"}) {
            const auto decoded = DesktopHttpTransport::decodeSyncState(syncState(status, conflict, "create_upload_session"), "local-id");
            assert(decoded && decoded->blockedByConflict && !decoded->truth.finalized);
            assert(!decoded->needsNewUploadSession);
        }
    }
    const auto expired = DesktopHttpTransport::decodeSyncState(syncState("expired", "upload_session_expired"), "local-id");
    assert(expired && expired->needsNewUploadSession && !expired->blockedByConflict && !expired->truth.finalized);
    assert(!DesktopHttpTransport::decodeSyncState("{}", "local-id"));
    const auto noSession = DesktopHttpTransport::decodeSyncState(
        R"({"meeting":{"meeting_id":"meeting-id"},"upload_session":null,"conflict":{"state":"processing_failed"}})", "local-id");
    assert(noSession && noSession->blockedByConflict && !noSession->truth.finalized);
    // A finalize whose response was lost: the server drops the terminal session
    // from its active selection, so the meeting status is the only evidence that
    // this revision was already accepted. Without it the client would create a
    // second session for an immutable revision and then exhaust its retries.
    for (const auto status : {"ingested_pending_processing", "degraded", "INGESTED_PENDING_PROCESSING", " degraded "}) {
        const auto dropped = DesktopHttpTransport::decodeSyncState(
            std::string(R"({"meeting":{"meeting_id":"meeting-id","status":")") + status +
            R"("},"upload_session":null,"conflict":{"state":"none"}})", "local-id");
        assert(dropped && dropped->truth.finalized && !dropped->blockedByConflict);
        assert(!dropped->needsNewUploadSession && dropped->truth.meetingExists);
        assert(!dropped->truth.uploadSessionExists && dropped->sessionId.empty());
        const auto withProcessing = DesktopHttpTransport::decodeSyncState(
            std::string(R"({"meeting":{"meeting_id":"meeting-id","status":")") + status +
            R"("},"upload_session":null,"conflict":{"state":"processing_failed","next_action":"contact_operator"}})", "local-id");
        assert(withProcessing && withProcessing->truth.finalized && !withProcessing->blockedByConflict);
    }
    // A meeting that is still being ingested is not finalized, and its absent
    // session is not an instruction to open a new one.
    for (const auto status : {"created", "uploading", "processing", "", "   "}) {
        const auto active = DesktopHttpTransport::decodeSyncState(
            std::string(R"({"meeting":{"meeting_id":"meeting-id","status":")") + status +
            R"("},"upload_session":null,"conflict":{"state":"none"}})", "local-id");
        assert(active && !active->truth.finalized && !active->needsNewUploadSession && !active->blockedByConflict);
    }
    // The server owns the retry classification; the port records it verbatim,
    // normalized, and keeps it empty when the server said nothing.
    const auto classified = DesktopHttpTransport::decodeSyncState(
        R"({"meeting":{"meeting_id":"meeting-id"},"upload_session":null,"conflict":{"state":"server_meeting_deleted"},"custody":{"retry_class":" PAUSED_UNTIL_ADMIN_ACTION "}})", "local-id");
    assert(classified && classified->blockedByConflict && classified->retryClass == "paused_until_admin_action");
    // The meeting id travels with the truth so the cabinet can bind the local
    // row to the server meeting it belongs to.
    assert(classified->truth.meetingId == "meeting-id" && classified->truth.meetingExists);
    const auto unclassified = DesktopHttpTransport::decodeSyncState(
        R"({"meeting":{"meeting_id":"meeting-id"},"upload_session":null,"conflict":{"state":"server_meeting_deleted"},"custody":{"retry_class":""}})", "local-id");
    assert(unclassified && unclassified->blockedByConflict && unclassified->retryClass.empty());
}

template <typename Predicate> void waitForAt(int callsite, Predicate predicate) {
    const auto start = std::chrono::steady_clock::now();
    const auto deadline = start + std::chrono::seconds(3);
    while (!predicate()) {
        const auto now = std::chrono::steady_clock::now();
        if (now >= deadline) {
            const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(now - start).count();
            std::fprintf(stderr, "RECOVERY_WAIT_TIMEOUT callsite=%d elapsed_ms=%lld\n",
                         callsite, static_cast<long long>(elapsed));
            std::fflush(stderr);
        }
        assert(now < deadline);
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
}
#define waitFor(...) waitForAt(__LINE__, __VA_ARGS__)

std::size_t runWorkerAt(int callsite, graf::windows::DesktopUploadRecoveryScheduler& scheduler,
                      graf::windows::RecoveryTrigger trigger,
                      graf::windows::DesktopUploadRecoveryScheduler::WorkerHandler worker) {
    assert(scheduler.startAsync(trigger, std::move(worker)));
    std::size_t handled = 0;
    waitForAt(callsite, [&] { handled += scheduler.drain(); return !scheduler.busy(); });
    return handled;
}
#define runWorker(...) runWorkerAt(__LINE__, __VA_ARGS__)

void testAtomicUploadResult(const std::filesystem::path& root) {
    using namespace graf::windows;
    for (const bool refuse : {false, true}) {
        const auto directory = root / (refuse ? "refused" : "accepted");
        const auto path = directory / "queue.json";
        const auto package = directory / "package";
        std::filesystem::create_directories(package);
        unsigned writes = 0, expiries = 0;
        bool reject = false, effectBeforeCommit = false;
        DesktopUploadQueueService queue(path, directory, [&](const auto& custodyRoot, const auto& ledger, auto json) {
            ++writes;
            return !reject && AtomicFileStore::writeWithinRoot(custodyRoot, ledger, json).ok();
        });
        assert(queue.load());
        assert(queue.enqueue({"atomic", "directory", "session", package, UploadQueueStatus::pending,
            {}, 2, "", owner.userId, owner.workspaceId}));
        const auto read = [&] {
            std::ifstream input(path, std::ios::binary);
            return std::string(std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>());
        };
        const auto before = read();
        writes = 0; reject = refuse;
        DesktopUploadRecoveryScheduler scheduler(queue);
        scheduler.setSessionExpiryHandler([&](auto seconds) {
            assert(seconds == 123456);
            ++expiries;
            effectBeforeCommit = read() == before;
        });
        assert(runWorker(scheduler, RecoveryTrigger::scheduled, [](const auto& item, auto) {
            UploadServerTruth truth{item.localRecordingId, true, true, {11, 22, 33}, false};
            truth.meetingId = "meeting-id";
            return DesktopTransportResult{DesktopTransportStatus::retryableFailure,
                truth, {}, {}, 60, 123456};
        }) == 1);
        std::fprintf(stderr, "UPLOAD_RESULT atomic_write_count=%u refused=%u\n", writes, refuse ? 1U : 0U);
        std::fflush(stderr);
        assert(writes == 1 && "upload_result_requires_one_durable_write");
        DesktopUploadQueueService restarted(path, directory);
        assert(restarted.load() && restarted.items().size() == 1);
        const auto& row = restarted.items()[0];
        if (refuse) {
            assert(queue.quarantined() && read() == before && row.status == UploadQueueStatus::pending);
            assert((row.acceptedBytes == std::array<std::uint64_t, 3>{}) && row.meetingId.empty());
            assert(expiries == 0 && scheduler.deferralRemainingMs() == 0 && "upload_result_effects_require_durable_ack");
        } else {
            assert(row.status == UploadQueueStatus::retry && row.safeReason == "rate_limited" && row.attempts == 2);
            assert((row.acceptedBytes == std::array<std::uint64_t, 3>{11, 22, 33}) && row.meetingId == "meeting-id");
            assert(expiries == 1 && !effectBeforeCommit && scheduler.deferralRemainingMs() > 0);
        }
    }
    std::fputs("UPLOAD_RESULT atomic_truth_status_and_effect_ack=pass\n", stderr);
}

void testPermanentRejectionDurability(const std::filesystem::path& root) {
    using namespace graf::windows;
    struct Interrupted {};
    enum class Fault { afterFirstCommit, secondWrite, beforeCommit };
    unsigned caseNumber = 0;
    for (const auto reason : {"unsupported_recording_source_kind", "invalid_recording_source_mode", "not_retryable"}) {
        for (const bool hasTruth : {true, false}) {
            for (const auto fault : {Fault::afterFirstCommit, Fault::secondWrite, Fault::beforeCommit}) {
                const auto directory = root / std::to_string(++caseNumber);
                const auto ledger = directory / "queue.json";
                const auto package = directory / "package";
                std::filesystem::create_directories(package);
                std::ofstream(package / "meeting-review.m4a") << "synthetic-playback";
                const std::array<std::uint64_t, 3> previousBytes{1, 2, 3};
                const std::array<std::uint64_t, 3> answeredBytes{11, 22, 33};
                DesktopUploadQueueService initial(ledger, directory);
                assert(initial.load());
                assert(initial.enqueue({"recording", "directory", "session", package,
                    UploadQueueStatus::retry, previousBytes, 2, "transport_unavailable", owner.userId, owner.workspaceId}));
                unsigned writes = 0;
                DesktopUploadQueueService queue(ledger, directory,
                    [&](const auto& custodyRoot, const auto& path, std::string_view json) {
                        ++writes;
                        if (fault == Fault::beforeCommit || (fault == Fault::secondWrite && writes == 2)) return false;
                        assert(AtomicFileStore::writeWithinRoot(custodyRoot, path, json, 4 * 1024 * 1024).ok());
                        if (fault == Fault::afterFirstCommit) throw Interrupted{};
                        return true;
                    });
                assert(queue.load() && writes == 0);
                UploadServerTruth truth{"recording", true, true, answeredBytes, false};
                truth.meetingId = "meeting-id";
                truth.mediaRevisionId = "revision-id";
                truth.uploadSessionId = "upload-id";
                truth.serverStatus = "uploading";
                auto foreignTruth = truth;
                foreignTruth.localRecordingId = "other-recording";
                assert(!queue.markBlocked("recording", reason, &foreignTruth));
                assert(writes == 0 && queue.items()[0].acceptedBytes == previousBytes);
                bool interrupted = false;
                {
                    DesktopUploadRecoveryScheduler scheduler(queue);
                    try {
                        assert(runWorker(scheduler, RecoveryTrigger::scheduled, [&](const auto&, auto) {
                            return DesktopTransportResult{DesktopTransportStatus::serverRejected,
                                hasTruth ? std::optional<UploadServerTruth>(truth) : std::nullopt, reason, "not_retryable"};
                        }) == 1);
                    } catch (const Interrupted&) { interrupted = true; }
                }
                assert(interrupted == (fault == Fault::afterFirstCommit));
                DesktopUploadQueueService restarted(ledger, directory);
                assert(restarted.load() && restarted.items().size() == 1);
                const auto& row = restarted.items()[0];
                if (fault == Fault::beforeCommit) {
                    // A failed atomic replacement preserves the entire old
                    // snapshot. It cannot invent durable knowledge of the answer.
                    assert(queue.quarantined() && !queue.requestRetry("recording"));
                    assert(queue.items()[0].status == UploadQueueStatus::blocked);
                    assert(queue.items()[0].safeReason == reason);
                    assert(queue.items()[0].acceptedBytes == (hasTruth ? answeredBytes : previousBytes));
                    assert(row.status == UploadQueueStatus::retry && row.safeReason == "transport_unavailable");
                    assert(row.acceptedBytes == previousBytes && row.meetingId.empty());
                } else {
                    // Restart immediately after the first commit, or fail any
                    // second write: neither may expose uploading without reason.
                    assert(row.status == UploadQueueStatus::blocked && row.safeReason == reason);
                    assert(row.acceptedBytes == (hasTruth ? answeredBytes : previousBytes));
                    assert(row.meetingId == (hasTruth ? "meeting-id" : ""));
                    assert(row.mediaRevisionId == (hasTruth ? "revision-id" : ""));
                    assert(row.uploadSessionId == (hasTruth ? "upload-id" : ""));
                    assert(row.serverStatus == (hasTruth ? "uploading" : ""));
                    assert(!DesktopUploadQueueService::canRetry(row) && !restarted.requestRetry("recording"));
                    assert(!restarted.nextPending());
                    DesktopUploadRecoveryScheduler resumed(restarted);
                    assert(!resumed.startAsync(RecoveryTrigger::launch, [](const auto&, auto) -> DesktopTransportResult {
                        assert(false && "a committed permanent rejection must never be sent again");
                        return {};
                    }));
                }
                assert(writes == 1 && row.attempts == 2);
                assert(std::filesystem::exists(package / "meeting-review.m4a"));
            }
        }
    }
}

void testManualRetry(const std::filesystem::path& root) {
    using namespace graf::windows;
    std::filesystem::create_directories(root / "package");
    DesktopUploadQueueService queue(root / "queue.json", root);
    assert(queue.load());
    assert(queue.enqueue({"exhausted", "directory", "session", root / "package",
        UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    DesktopUploadRecoveryScheduler scheduler(queue);
    for (unsigned attempt = 0; attempt < 8; ++attempt) {
        assert(runWorker(scheduler, RecoveryTrigger::scheduled, [](const auto& item, auto) {
            return DesktopTransportResult{DesktopTransportStatus::retryableFailure,
                UploadServerTruth{item.localRecordingId, true, true, {11, 22, 33}, false}};
        }) == 1);
    }
    // Manual retry must not revive another auth-blocked/exhausted item.
    assert(queue.enqueue({"auth-blocked", "auth-directory", "auth-session", root / "package",
        UploadQueueStatus::needsAuth, {}, 8, "account_mismatch", owner.userId, owner.workspaceId}));
    assert(queue.enqueue({"other-exhausted", "other-directory", "other-session", root / "package",
        UploadQueueStatus::retry, {}, 8, "transport_unavailable", owner.userId, owner.workspaceId}));
    assert(queue.requestRetry("exhausted"));
    assert(queue.items()[0].attempts == 0 && queue.items()[0].ownerUserId == owner.userId);
    assert(queue.items()[0].ownerWorkspaceId == owner.workspaceId);
    assert(runWorker(scheduler, RecoveryTrigger::scheduled, [](const auto& item, auto) {
        assert((item.acceptedBytes == std::array<std::uint64_t, 3>{11, 22, 33}));
        return DesktopTransportResult{DesktopTransportStatus::uploaded,
            UploadServerTruth{item.localRecordingId, true, true, {11, 22, 33}, true}};
    }) == 1);
    assert(queue.items()[0].status == UploadQueueStatus::uploaded);
    assert(queue.items()[1].status == UploadQueueStatus::needsAuth && queue.items()[1].attempts == 8);
    assert(queue.items()[2].status == UploadQueueStatus::retry && queue.items()[2].attempts >= 8);
    assert(!queue.requestRetry("exhausted") && !queue.requestRetry("unknown"));

    // The selected row can follow more than one bounded batch of exhausted rows.
    for (unsigned i = 0; i < 32; ++i) {
        const auto id = "budget-" + std::to_string(i);
        assert(queue.enqueue({id, id, id, root / "package", UploadQueueStatus::retry, {}, 8,
            "retry_budget_exhausted", owner.userId, owner.workspaceId}));
    }
    assert(queue.enqueue({"selected", "selected", "selected", root / "package", UploadQueueStatus::needsAuth,
        {}, 8, "auth_required", owner.userId, owner.workspaceId}));
    assert(queue.requestRetry("selected"));
    assert(runWorker(scheduler, RecoveryTrigger::scheduled, [](const auto& item, auto) {
        assert(item.localRecordingId == "selected" && item.attempts == 0);
        return DesktopTransportResult{DesktopTransportStatus::uploaded, std::nullopt};
    }) == 1);
}

// Exercise legacy-package compatibility and the production upload sequence
// with generated input and synthetic HTTP answers. Windows' AAC input comes
// from the genuine protected writer, exported only into this test root.
void testUploadProblemResponses(const std::filesystem::path& root) {
    using namespace graf::windows;
    using Response = DesktopHttpTransport::UploadResponse;
    const auto source = testing::makeGeneratedLegacyPackage(root / "playback-source", 100);
    std::ifstream playbackInput(source.playbackPath, std::ios::binary);
    assert(playbackInput.is_open());
    const std::string playbackBytes(std::istreambuf_iterator<char>(playbackInput), {});
    assert(!playbackInput.bad() && !playbackBytes.empty() && playbackBytes.size() == source.playbackBytes);
    assert(sha256(playbackBytes) == source.playbackSha256);
    unsigned caseNumber = 0;
    const auto run = [&](std::string_view failedStage, const Response& answer,
                         DesktopTransportStatus expected, std::string_view reason) {
        const auto directory = root / std::to_string(++caseNumber);
        const auto package = directory / "package";
        std::filesystem::create_directories(package);
        const auto written = testing::makeGeneratedLegacyPackage(package, 100,
            ReasonCode::none, RecordingStopReason::interruption, playbackBytes);
        assert(written.playbackBytes == source.playbackBytes && written.playbackSha256 == source.playbackSha256);
        assert(written.durationMs == 1000);
        const auto before = LocalRecordingPackage::inspect(package, directory);
#ifdef _WIN32
        assert(before.integrity == PackageIntegrity::valid);
#else
        assert(before.integrity == PackageIntegrity::malformed && before.durationMs == 1000);
#endif
        const std::array<std::uint64_t, 3> sizes{
            std::filesystem::file_size(package / "manifest.json"), written.wavBytes, written.playbackBytes};
        DesktopUploadQueueService queue(directory / "queue.json", directory);
        assert(queue.load());
        assert(queue.enqueue({"recording", "directory", "session", package,
            UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
        DesktopHttpConfig config;
        config.sessionToken = "synthetic-session";
        config.workspaceId = owner.workspaceId;
        config.confirmedIdentity = owner;
#ifndef _WIN32
        // Portable inspection cannot attest AAC. Exercise the real refusal,
        // while Windows executes the complete server-stage matrix below.
        unsigned refusedSends = 0;
        const auto refused = DesktopHttpTransport(config).upload(queue.items()[0], [&](const auto&, const auto&) {
            ++refusedSends;
            return Response{503, ""};
        });
        assert(refused.status == DesktopTransportStatus::invalidPackage && refusedSends == 0);
        assert(std::filesystem::file_size(written.wavPath) == written.wavBytes);
        assert(std::filesystem::file_size(written.playbackPath) == written.playbackBytes);
        assert(LocalRecordingPackage::inspect(package, directory).durationMs == before.durationMs);
        return;
#endif
        unsigned calls = 0, rangeReads = 0, parts = 0;
        bool failed = false;
        const DesktopHttpTransport::UploadSend send = [&](const DesktopHttpConfig& requestConfig,
                                                         const DesktopHttpTransport::UploadRequest& request) -> Response {
            assert(!failed); // No later request after a rejected stage.
            assert(requestConfig.sessionToken == config.sessionToken);
            ++calls;
            std::string stage;
            if (request.path.find("/sync-state?") != std::string::npos) stage = "sync";
            else if (request.path == "/api/v1/meetings") stage = "create";
            else if (request.path == "/api/v1/meetings/meeting-id/upload-sessions") stage = "session";
            else if (request.path.find("/missing-ranges") != std::string::npos) stage = "ranges";
            else if (request.path.find("/finalize") != std::string::npos) stage = "finalize";
            else if (request.path.find("/tracks/manifest/parts/") != std::string::npos) stage = "manifest";
            else if (request.path.find("/tracks/media/parts/") != std::string::npos) stage = "media";
            else if (request.path.find("/tracks/playback/parts/") != std::string::npos) stage = "playback";
            else assert(false && "unexpected upload endpoint");
            if (stage == failedStage) { failed = true; return answer; }
            if (stage == "sync") return {404, R"({"code":"recording_not_found"})"};
            if (stage == "create") {
                assert(request.method == "POST" && !request.idempotencyKey.empty());
                assert(request.body.find("single_wav_v1") != std::string::npos);
                return {201, R"({"meeting_id":"meeting-id"})"};
            }
            if (stage == "session") return {201, R"({"session_id":"upload-id","accepted_bytes_by_track":{}})"};
            if (stage == "ranges") {
                if (++rangeReads > 1) return {200, R"({"missing_ranges_by_track":{}})"};
                return {200, "{\"missing_ranges_by_track\":{\"manifest\":[{\"start\":0,\"end\":" +
                    std::to_string(sizes[0]) + "}],\"media\":[{\"start\":0,\"end\":" + std::to_string(sizes[1]) +
                    "}],\"playback\":[{\"start\":0,\"end\":" + std::to_string(sizes[2]) + "}]}}"};
            }
            if (stage == "finalize") { assert(parts == 3); return {200, "{}"}; }
            assert(request.method == "PUT" && !request.jsonBody && request.byteOffset == 0);
            assert(request.contentSha256.size() == 64);
            ++parts;
            return {200, "{\"byte_offset\":0,\"byte_length\":" + std::to_string(request.body.size()) + "}"};
        };
        DesktopUploadRecoveryScheduler scheduler(queue);
        DesktopTransportResult result;
        assert(runWorker(scheduler, RecoveryTrigger::scheduled, [&](const auto& item, auto cancellation) {
            auto workerConfig = config;
            workerConfig.cancellation = std::move(cancellation);
            result = DesktopHttpTransport(workerConfig).upload(item, send);
            return result;
        }) == 1);
        assert(calls > 0 && failed == !failedStage.empty());
        assert(result.status == expected && result.safeReason == reason);
        assert(result.retryClass == (reason.empty() ? "" : "not_retryable"));
        const auto& row = queue.items()[0];
        std::array<std::uint64_t, 3> accepted{};
        for (std::size_t index = 0; index < parts; ++index) accepted[index] = sizes[index];
        assert(row.acceptedBytes == accepted);
        assert(row.meetingId == (failedStage == "create" ? "" : "meeting-id"));
        const auto after = LocalRecordingPackage::inspect(package, directory);
        assert(after.integrity == before.integrity && after.playbackAvailable == before.playbackAvailable);
        assert(after.durationMs == before.durationMs);
        DesktopUploadQueueService restarted(directory / "queue.json", directory);
        assert(restarted.load());
        assert(restarted.items()[0].safeReason == row.safeReason);
        assert(restarted.items()[0].acceptedBytes == row.acceptedBytes);
        assert(restarted.items()[0].meetingId == row.meetingId);
        if (!reason.empty()) {
            assert(row.status == UploadQueueStatus::blocked && row.safeReason == reason && row.attempts == 0);
            assert(!DesktopUploadQueueService::canRetry(row));
            assert(!queue.requestRetry("recording") && !restarted.requestRetry("recording"));
            assert(restarted.requeueNeedsAuth());
            assert(!restarted.nextPending() && restarted.pendingItems(32).empty());
            DesktopUploadRecoveryScheduler resumed(restarted);
            for (const auto trigger : {RecoveryTrigger::launch, RecoveryTrigger::scheduled,
                RecoveryTrigger::authRecovered, RecoveryTrigger::networkRecovered, RecoveryTrigger::activation}) {
                assert(!resumed.startAsync(trigger, [](const auto&, auto) -> DesktopTransportResult {
                    assert(false && "permanent rejection must never reach the wire");
                    return {};
                }));
            }
            const auto beforeBlockedSend = calls;
            assert(DesktopHttpTransport(config).upload(restarted.items()[0], send).retryClass == "not_retryable");
            assert(calls == beforeBlockedSend);
            std::ifstream ledger(directory / "queue.json");
            const std::string stored((std::istreambuf_iterator<char>(ledger)), {});
            assert(stored.find("desktop-upload-queue.v4") != std::string::npos);
            assert(stored.find("private-problem-detail") == std::string::npos);
            ledger.close();
            assert(restarted.removeLocalCopy("recording", LocalPurgeProof::userConfirmedLocalCopy,
                [&](const auto& path) { std::filesystem::rename(path, directory / "recycled"); return true; }) ==
                LocalCopyRemovalResult::removed);
            assert(std::filesystem::exists(directory / "recycled" / "meeting-review.m4a"));
        } else if (expected == DesktopTransportStatus::uploaded) {
            assert(row.status == UploadQueueStatus::uploaded && row.acceptedBytes == sizes && parts == 3);
        } else if (expected == DesktopTransportStatus::authRequired) {
            assert(row.status == UploadQueueStatus::needsAuth && row.attempts == 0);
        } else {
            assert(row.status == UploadQueueStatus::retry);
            assert(row.attempts == (answer.status == 429 ? 0U : 1U));
            assert(DesktopUploadQueueService::canRetry(row) && restarted.requestRetry("recording"));
            if (answer.status == 429) {
                assert(result.retryAfterSeconds == 120 && scheduler.deferralRemainingMs() > 0);
            }
        }
        if (!answer.authExpiresAt.empty()) assert(result.authExpiresAt == 1800000000);
    };
    run("", {}, DesktopTransportStatus::uploaded, ""); // Current Windows v5 success path.
    for (const auto code : {"unsupported_recording_source_kind", "invalid_recording_source_mode", "recording_duration_exceeded"}) {
        const auto body = "{ \"code\" : \"" + std::string(code) +
            "\", \"title\":\"private-problem-detail\", \"detail\":\"private-problem-detail\" }";
        for (const auto stage : {"create", "session", "manifest", "media", "playback", "finalize"}) {
            run(stage, {400, body, false, "", "1800000000"}, DesktopTransportStatus::serverRejected, code);
            for (const auto status : {401U, 403U, 408U, 429U, 500U, 503U}) {
                run(stage, {status, body, false, "120", "1800000000"},
                    status == 401 || status == 403 ? DesktopTransportStatus::authRequired :
                    DesktopTransportStatus::retryableFailure, "");
            }
            run(stage, {400, body, true}, DesktopTransportStatus::retryableFailure, "");
            run(stage, {0, body, true}, DesktopTransportStatus::retryableFailure, "");
        }
    }
    for (const auto& body : {
        std::string(R"({"code":"unsupported_recording_source_kind_suffix"})"),
        std::string(R"({"code":"UNSUPPORTED_RECORDING_SOURCE_KIND"})"),
        std::string(R"({"code":"not_retryable"})"),
        std::string(R"({"code":"other","detail":"unsupported_recording_source_kind"})"),
        std::string(R"({"nested":{"code":"unsupported_recording_source_kind"}})"),
        std::string(R"({"code":null})"), std::string(R"({"code":400})"),
        std::string(R"({"code":"unsupported_recording_source_kind","code":"other"})"),
        std::string(R"({"code":"other","code":"unsupported_recording_source_kind"})"),
        std::string(R"({"code":"unsupported_recording_source_kind","\u0063ode":"other"})"),
        std::string(R"({"code":"unsupported_recording_source_kind"} trailing)"),
        std::string(R"({"code":"unsupported_recording_source_kind")"),
        std::string(R"({"code":"unsupported_recording_source_kind","extra":)") + std::string(40, '[') +
            "0" + std::string(40, ']') + "}",
        std::string(2 * 1024 * 1024 + 1, ' ') + R"({"code":"unsupported_recording_source_kind"})"}) {
        run("create", {400, body}, DesktopTransportStatus::serverRejected, "");
    }
    run("create", {409, R"({"code":"unsupported_recording_source_kind"})"}, DesktopTransportStatus::serverRejected, "");
    assert(DesktopUploadQueueService::isPermanentUploadReason("recording_duration_exceeded"));
    assert(caseNumber == 178);
    std::fprintf(stderr, "UPLOAD_RECOVERY problem_responses_cases=%u\n", caseNumber);
}

void testMultiPartMissingRangeAlignment(const std::filesystem::path& root) {
    using namespace graf::windows;
    const auto directory = root / "multipart";
    const auto package = directory / "package";
    std::filesystem::create_directories(package);
    // 600 frames => 192,044-byte media WAV (> 131,072-byte part size).
    const auto written = testing::makeGeneratedLegacyPackage(package, 600);
    assert(written.wavBytes == 192'044);
    DesktopUploadQueueService queue(directory / "queue.json", directory);
    assert(queue.load());
    assert(queue.enqueue({"multipart-rec", "directory", "session", package,
        UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    DesktopHttpConfig config;
    config.sessionToken = "synthetic-session";
    config.workspaceId = owner.workspaceId;
    config.confirmedIdentity = owner;
    config.partSizeBytes = 131'072;
#ifndef _WIN32
    assert(DesktopHttpTransport(config).upload(queue.items()[0], [](const auto&, const auto&) {
        return DesktopHttpTransport::UploadResponse{503, ""};
    }).status == DesktopTransportStatus::invalidPackage);
#else
    unsigned rangeReads = 0;
    std::vector<std::tuple<std::string, std::uint64_t, std::size_t>> mediaPuts;
    const auto result = DesktopHttpTransport(config).upload(queue.items()[0],
        [&](const DesktopHttpConfig&, const DesktopHttpTransport::UploadRequest& req) -> DesktopHttpTransport::UploadResponse {
            if (req.path.find("/sync-state?") != std::string::npos) return {404, R"({"code":"recording_not_found"})"};
            if (req.path == "/api/v1/meetings") return {201, R"({"meeting_id":"meeting-id"})"};
            if (req.path.find("/upload-sessions") != std::string::npos) {
                return {201, R"({"session_id":"upload-id","part_size_bytes":131072,"accepted_bytes_by_track":{}})"};
            }
            if (req.path.find("/missing-ranges") != std::string::npos) {
                if (++rangeReads > 1) return {200, R"({"missing_ranges_by_track":{}})"};
                return {200, "{\"missing_ranges_by_track\":{\"manifest\":[{\"start\":0,\"end\":" +
                    std::to_string(std::filesystem::file_size(package / "manifest.json")) +
                    "}],\"media\":[{\"start\":65536,\"end\":" + std::to_string(written.wavBytes) +
                    "}],\"playback\":[{\"start\":0,\"end\":" + std::to_string(written.playbackBytes) + "}]}}"};
            }
            if (req.path.find("/tracks/media/parts/") != std::string::npos) {
                mediaPuts.emplace_back(req.path, req.byteOffset.value_or(999999), req.body.size());
            }
            if (req.path.find("/finalize") != std::string::npos) return {200, "{}"};
            return {200, "{\"byte_offset\":" + std::to_string(req.byteOffset.value_or(0)) +
                ",\"byte_length\":" + std::to_string(req.body.size()) + "}"};
        });
    assert(result.status == DesktopTransportStatus::uploaded);
    assert(mediaPuts.size() == 2);
    assert(std::get<0>(mediaPuts[0]).find("/tracks/media/parts/0") != std::string::npos);
    assert(std::get<1>(mediaPuts[0]) == 65'536 && std::get<2>(mediaPuts[0]) == 65'536);
    assert(std::get<0>(mediaPuts[1]).find("/tracks/media/parts/1") != std::string::npos);
    assert(std::get<1>(mediaPuts[1]) == 131'072 && std::get<2>(mediaPuts[1]) == 60'972);
#endif
}


void testSyncNonownerStopsContinuation(const std::filesystem::path& root) {
    using namespace graf::windows;
    for (const auto access : {"unknown", "access_revoked", "stale_device_identity", "future-safe_code-7"}) {
        const auto directory = root / access;
        const auto package = directory / "package";
        std::filesystem::create_directories(package);
        testing::makeGeneratedLegacyPackage(package, 100);
        DesktopUploadQueueService queue(directory / "queue.json", directory); assert(queue.load());
        assert(queue.enqueue({"recording", "directory", "session", package,
            UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
        DesktopHttpConfig config; config.sessionToken = "synthetic-session";
        config.workspaceId = owner.workspaceId; config.confirmedIdentity = owner;
        unsigned calls = 0;
        const DesktopHttpTransport::UploadSend wire = [&](const auto&, const auto& request) {
            ++calls;
            if (request.method == "GET" && request.path.find("/sync-state?") != std::string::npos)
                return DesktopHttpTransport::UploadResponse{200,
                    std::string(R"({"meeting":{"meeting_id":"meeting-id","status":"uploading","access_state":")") + access +
                    R"("},"upload_session":{"session_id":"upload-id","status":"uploading","accepted_bytes_by_track":{"manifest":1,"media":2,"playback":3}},"conflict":{"state":"none"}})"};
            return DesktopHttpTransport::UploadResponse{503, "{}"};
        };
#ifndef _WIN32
        // Existing generated AAC validation is Windows-native. Portable coverage
        // proves the pre-network refusal; it does not qualify this Windows RED.
        assert(DesktopHttpTransport(config).upload(queue.items()[0], wire).status == DesktopTransportStatus::invalidPackage);
        assert(calls == 0);
#else
        DesktopTransportResult answer;
        DesktopUploadRecoveryScheduler scheduler(queue);
        assert(runWorker(scheduler, RecoveryTrigger::launch, [&](const auto& item, auto cancel) {
            auto scoped = config; scoped.cancellation = std::move(cancel);
            answer = DesktopHttpTransport(scoped).upload(item, wire); return answer;
        }) == 1);
        assert(calls == 1 && "nonowner_sync_must_stop_before_session_ranges_parts_and_finalize");
        assert(answer.status == DesktopTransportStatus::serverRejected && answer.serverTruth && answer.serverTruth->accessState == access);
        assert((answer.serverTruth->acceptedBytes == std::array<std::uint64_t, 3>{1,2,3}));
        DesktopUploadQueueService reopened(directory / "queue.json", directory); assert(reopened.load());
        assert(reopened.items().front().accessState == access && reopened.items().front().meetingId == "meeting-id");
        assert((reopened.items().front().acceptedBytes == std::array<std::uint64_t, 3>{1,2,3}));
        assert(reopened.pendingItems(32).empty());
        assert(DesktopHttpTransport(config).upload(reopened.items().front(), wire).status == DesktopTransportStatus::serverRejected);
        assert(calls == 1); // Cached refusal cannot start another GET or part.
#endif
    }
}

void testSyncNotRetryableRecovery(const std::filesystem::path& root) {
    using namespace graf::windows;
    const auto package = root / "package";
    const auto ledger = root / "queue.json";
    std::filesystem::create_directories(package);
    const auto written = testing::makeGeneratedLegacyPackage(package, 100);
    assert(written.durationMs == 1000);
    const auto before = LocalRecordingPackage::inspect(package, root);
#ifdef _WIN32
    assert(before.integrity == PackageIntegrity::valid);
#else
    assert(before.integrity == PackageIntegrity::malformed && before.durationMs == 1000);
#endif
    const auto read = [](const std::filesystem::path& path) {
        std::ifstream input(path, std::ios::binary);
        assert(input.good());
        return std::string(std::istreambuf_iterator<char>(input), {});
    };
    const auto manifest = read(package / "manifest.json");
    const auto media = read(package / "meeting-transcription.wav");
    const auto playback = read(package / "meeting-review.m4a");
    DesktopUploadQueueService queue(ledger, root);
    assert(queue.load());
    assert(queue.enqueue({"recording", "directory", "session", package,
        UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    DesktopHttpConfig config;
    config.sessionToken = "synthetic-session";
    config.workspaceId = owner.workspaceId;
    config.confirmedIdentity = owner;
    config.partSizeBytes = 131'072;
#ifndef _WIN32
    unsigned refusedSends = 0;
    const auto refused = DesktopHttpTransport(config).upload(queue.items()[0], [&](const auto&, const auto&) {
        ++refusedSends;
        return DesktopHttpTransport::UploadResponse{503, ""};
    });
    assert(refused.status == DesktopTransportStatus::invalidPackage && refusedSends == 0);
    assert(read(package / "manifest.json") == manifest);
    assert(read(package / "meeting-transcription.wav") == media);
    assert(read(package / "meeting-review.m4a") == playback);
    return;
#endif
    unsigned calls = 0;
    const DesktopHttpTransport::UploadSend send = [&](const auto& requestConfig, const auto& request) {
        // Only the wire is replaced. A conflict must stop create/parts/finalize.
        assert(++calls == 1);
        assert(requestConfig.sessionToken == config.sessionToken);
        assert(request.method == "GET" && request.path ==
            "/api/v1/desktop/recordings/directory/sync-state?local_media_revision_id=directory--initial");
        return DesktopHttpTransport::UploadResponse{200, R"({
            "meeting":{"meeting_id":"meeting-id","status":"uploading"},
            "upload_session":{"session_id":"upload-id","status":"uploading",
                "accepted_bytes_by_track":{"manifest":1,"media":2,"playback":3}},
            "media_revision":{"media_revision_id":"revision-id","status":"uploading"},
            "conflict":{"state":"metadata_mismatch"},
            "custody":{"retry_class":"not_retryable"}
        })"};
    };
    DesktopUploadRecoveryScheduler scheduler(queue);
    assert(runWorker(scheduler, RecoveryTrigger::launch, [&](const auto& item, auto cancellation) {
        auto workerConfig = config;
        workerConfig.cancellation = std::move(cancellation);
        return DesktopHttpTransport(workerConfig).upload(item, send);
    }) == 1);
    assert(calls == 1 && !scheduler.busy());

    DesktopUploadQueueService restarted(ledger, root);
    assert(restarted.load() && restarted.items().size() == 1);
    const auto& row = restarted.items()[0];
    assert(row.status == UploadQueueStatus::blocked && row.safeReason == "not_retryable");
    assert(row.attempts == 0 && row.meetingId == "meeting-id");
    assert(row.uploadSessionId == "upload-id" && row.mediaRevisionId == "revision-id");
    assert((row.acceptedBytes == std::array<std::uint64_t, 3>{1, 2, 3}));
    assert(!DesktopUploadQueueService::canRetry(row) && !restarted.requestRetry(row.localRecordingId));
    DesktopUploadRecoveryScheduler resumed(restarted);
    for (const auto trigger : {RecoveryTrigger::launch, RecoveryTrigger::scheduled, RecoveryTrigger::authRecovered}) {
        assert(!resumed.startAsync(trigger, [&](const auto& item, auto cancellation) {
            auto workerConfig = config;
            workerConfig.cancellation = std::move(cancellation);
            return DesktopHttpTransport(workerConfig).upload(item, send);
        }));
    }
    assert(DesktopHttpTransport(config).upload(row, send).retryClass == "not_retryable");
    assert(calls == 1 && restarted.pendingItems(32).empty());
    const auto after = LocalRecordingPackage::inspect(package, root);
    assert(after.integrity == before.integrity && after.durationMs == before.durationMs);
    // The native AAC remains locally playable despite the server rejection.
    assert(after.playbackAvailable == before.playbackAvailable);
    assert(read(package / "manifest.json") == manifest);
    assert(read(package / "meeting-transcription.wav") == media);
    assert(read(package / "meeting-review.m4a") == playback);
    unsigned recycles = 0;
    assert(restarted.removeLocalCopy("recording", LocalPurgeProof::userConfirmedLocalCopy,
        [&](const auto& path) {
            assert(path == package && ++recycles == 1);
            std::filesystem::rename(path, root / "recycled");
            return true;
        }) == LocalCopyRemovalResult::removed);
    assert(recycles == 1 && restarted.items().empty() && !std::filesystem::exists(package));
    assert(read(root / "recycled" / "meeting-review.m4a") == playback);
    DesktopUploadQueueService afterDelete(ledger, root);
    assert(afterDelete.load() && afterDelete.items().empty());
    assert(calls == 1);
}

void testRetryClassClassification(const std::filesystem::path& root) {
    using namespace graf::windows;
    std::filesystem::create_directories(root / "package");
    DesktopUploadQueueService queue(root / "queue.json", root);
    assert(queue.load());
    // One row per server-owned retry class, plus an unclassified rejection that
    // must keep the ordinary retry path.
    const std::array<std::string, 5> ids{"class-user", "class-admin", "class-not-retryable", "class-terminal", "class-unclassified"};
    const std::array<std::string, 5> classes{"paused_until_user_action", "paused_until_admin_action",
        "not_retryable", "terminal", ""};
    for (std::size_t index = 0; index < ids.size(); ++index) {
        assert(queue.enqueue({ids[index], ids[index], "session", root / "package",
            UploadQueueStatus::retry, {}, 0, "", owner.userId, owner.workspaceId}));
    }
    DesktopUploadRecoveryScheduler scheduler(queue);
    assert(runWorker(scheduler, RecoveryTrigger::scheduled, [&](const UploadCustodyItem& item, auto) {
        std::size_t index = 0;
        while (index < ids.size() && ids[index] != item.localRecordingId) ++index;
        assert(index < ids.size());
        return DesktopTransportResult{DesktopTransportStatus::serverRejected,
            UploadServerTruth{item.localRecordingId, true, true, {1, 2, 3}, false}, "conflict", classes[index]};
    }) == static_cast<std::size_t>(ids.size()));

    // A sign-in is a user action the account flow can recover from.
    assert(queue.items()[0].status == UploadQueueStatus::needsAuth && queue.items()[0].safeReason == "auth_required");
    // An admin pause can be rearmed; a permanent rejection cannot.
    assert(queue.items()[1].status == UploadQueueStatus::blocked && queue.items()[1].safeReason == "needs_admin");
    assert(queue.items()[2].status == UploadQueueStatus::blocked && queue.items()[2].safeReason == "not_retryable");
    // A terminal conflict cannot be sent at all.
    assert(queue.items()[3].status == UploadQueueStatus::quarantined && queue.items()[3].safeReason == "terminal_undelivered");
    // The server expressed no opinion, so the row keeps retrying.
    assert(queue.items()[4].status == UploadQueueStatus::retry && queue.items()[4].safeReason == "server_rejected");

    // None of the classified rows may be picked up by another automatic pass.
    std::size_t automatic = 0;
    assert(scheduler.startAsync(RecoveryTrigger::scheduled, [&](const UploadCustodyItem&, auto) {
        ++automatic;
        return DesktopTransportResult{DesktopTransportStatus::retryableFailure, std::nullopt};
    }));
    waitFor([&] { (void)scheduler.drain(); return !scheduler.busy(); });
    assert(automatic == 1);

    // An explicit request still rearms a blocked row, but never a terminally
    // quarantined one.
    assert(queue.requestRetry("class-admin"));
    assert(queue.items()[1].status == UploadQueueStatus::retry && queue.items()[1].attempts == 0);
    assert(!queue.requestRetry("class-terminal"));
    assert(!queue.requestRetry("class-not-retryable"));
    DesktopUploadQueueService restarted(root / "queue.json", root);
    assert(restarted.load());
    assert(!restarted.requestRetry("class-not-retryable"));
    assert(restarted.items()[2].safeReason == "not_retryable");
    assert(queue.items()[3].status == UploadQueueStatus::quarantined);
}

void testReplacementSessionKey() {
    using namespace graf::windows;
    UploadCustodyItem item{"local", "directory", "session", {}, UploadQueueStatus::retry, {}, 8, ""};
    const auto first = DesktopHttpTransport::replacementUploadSessionKey(item, "expired-first");
    assert(!first.empty() && first != DesktopApiClient::idempotencyKey("upload-session", item.directoryId, item.sessionId));
    item.attempts = 0; // Explicit retry cannot replay the key of an expired session.
    assert(DesktopHttpTransport::replacementUploadSessionKey(item, "expired-first") == first);
    const auto second = DesktopHttpTransport::replacementUploadSessionKey(item, "expired-second");
    assert(!second.empty() && second != first);
    item.attempts = 7;
    assert(DesktopHttpTransport::replacementUploadSessionKey(item, "expired-second") == second);
    assert(DesktopHttpTransport::replacementUploadSessionKey(item, "").empty());
    assert(DesktopHttpTransport::replacementUploadSessionKey(item, "../invalid").empty());
    assert(DesktopHttpTransport::replacementUploadSessionKey(item, std::string(301, 's')).empty());
    item.directoryId = "../invalid";
    assert(DesktopHttpTransport::replacementUploadSessionKey(item, "expired-first").empty());
}

void testTransientIdentityRecovery(const std::filesystem::path& root) {
    using namespace graf::windows;
    std::filesystem::create_directories(root / "package");
    DesktopUploadQueueService queue(root / "queue.json", root);
    assert(queue.load());
    assert(queue.enqueue({"identity-recovery", "directory", "session", root / "package", UploadQueueStatus::pending,
        {11, 22, 33}, 0, "", owner.userId, owner.workspaceId}));
    DesktopUploadRecoveryScheduler scheduler(queue);
    DesktopHttpConfig config;
    config.sessionToken = "synthetic-session";
    config.workspaceId = owner.workspaceId; // AppMain already resolved the account.
    unsigned httpStatus = 503, mediaCalls = 0, identityCalls = 0;
    auto currentUser = owner.userId;
    const auto worker = [&](const UploadCustodyItem& item, auto cancellation) {
        config.cancellation = cancellation;
        const auto result = DesktopHttpTransport(config).accountIdentity(
            [&](const DesktopHttpConfig&, std::string_view path) -> DesktopHttpTransport::IdentityResponse {
                ++identityCalls;
                assert(path == "/api/v1/auth/me");
                return {httpStatus, meResponse(currentUser, owner.workspaceId)};
            });
        const auto block = DesktopHttpTransport::ownerBlockReason(item, result.identity);
        if (!block.empty()) return DesktopTransportResult{
            result.identity ? DesktopTransportStatus::authRequired : result.status, std::nullopt, std::string(block)};
        ++mediaCalls;
        assert((item.acceptedBytes == std::array<std::uint64_t, 3>{11, 22, 33}));
        return DesktopTransportResult{DesktopTransportStatus::uploaded, std::nullopt};
    };
    assert(runWorker(scheduler, RecoveryTrigger::scheduled, worker) == 1);
    assert(queue.items()[0].status == UploadQueueStatus::retry && mediaCalls == 0);
    httpStatus = 200;
    assert(runWorker(scheduler, RecoveryTrigger::scheduled, worker) == 1);
    assert(queue.items()[0].status == UploadQueueStatus::uploaded && mediaCalls == 1);

    for (unsigned denied : {401U, 403U, 200U}) {
        const auto id = "denied-" + std::to_string(denied);
        assert(queue.enqueue({id, id, id, root / "package", UploadQueueStatus::pending,
            {}, 0, "", owner.userId, owner.workspaceId}));
        httpStatus = denied;
        if (denied == 200) currentUser = owner.workspaceId; // Valid but different account.
        assert(runWorker(scheduler, RecoveryTrigger::scheduled, worker) == 1);
        assert(queue.items().back().status == UploadQueueStatus::needsAuth && mediaCalls == 1);
        const auto before = identityCalls;
        assert(!scheduler.startAsync(RecoveryTrigger::scheduled, worker));
        assert(identityCalls == before && queue.items().back().attempts == 0);
    }
}

void testOwnerRecovery(const std::filesystem::path& root) {
    using namespace graf::windows;
    std::filesystem::create_directories(root / "package");
    DesktopUploadQueueService queue(root / "queue.json", root);
    assert(queue.load());
    assert(queue.enqueue({"unclaimed", "directory", "session", root / "package", UploadQueueStatus::pending, {}, 0, ""}));
    DesktopUploadRecoveryScheduler scheduler(queue);
    const auto forbidden = [](const auto&, auto) -> DesktopTransportResult {
        assert(false && "unclaimed recording must never invoke a transport worker");
        return {};
    };
    assert(runWorker(scheduler, RecoveryTrigger::launch, forbidden) == 1);
    assert(queue.items()[0].status == UploadQueueStatus::needsAuth);
    assert(queue.items()[0].safeReason == "local_owner_unclaimed" && queue.items()[0].attempts == 0);
    assert(runWorker(scheduler, RecoveryTrigger::authRecovered, forbidden) == 1);
    assert(queue.items()[0].ownerUserId.empty()); // Login is not an explicit claim.
    assert(queue.assignOwner("unclaimed", owner));

    const auto gated = [](std::optional<DesktopAccountIdentity> identity) {
        return [identity = std::move(identity)](const UploadCustodyItem& item, auto) -> DesktopTransportResult {
            const auto block = DesktopHttpTransport::ownerBlockReason(item, identity);
            if (!block.empty()) return {DesktopTransportStatus::authRequired, std::nullopt, std::string(block)};
            return {DesktopTransportStatus::uploaded, UploadServerTruth{item.localRecordingId, true, true, {1, 2, 3}, true}};
        };
    };
    assert(runWorker(scheduler, RecoveryTrigger::activation, gated(DesktopAccountIdentity{owner.workspaceId, owner.workspaceId})) == 1);
    assert(queue.items()[0].status == UploadQueueStatus::needsAuth && queue.items()[0].safeReason == "account_mismatch");
    assert(queue.items()[0].ownerUserId == owner.userId && queue.items()[0].acceptedBytes[0] == 0);
    assert(!queue.assignOwner("unclaimed", {owner.workspaceId, owner.workspaceId}));
    assert(runWorker(scheduler, RecoveryTrigger::authRecovered, gated(std::nullopt)) == 1);
    assert(queue.items()[0].safeReason == "account_identity_unavailable" && queue.items()[0].attempts == 0);
    assert(runWorker(scheduler, RecoveryTrigger::authRecovered, gated(owner)) == 1);
    assert(queue.items()[0].status == UploadQueueStatus::uploaded);
    DesktopUploadQueueService reloaded(root / "queue.json", root);
    assert(reloaded.load() && reloaded.items()[0].ownerUserId == owner.userId);
}

struct PausedWork {
    std::atomic_bool entered{false};
    std::atomic_bool release{false};
    std::atomic_bool sawCancellation{false};
    graf::windows::DesktopTransportResult operator()(
        const graf::windows::UploadCustodyItem& item,
        graf::windows::DesktopUploadRecoveryScheduler::Cancellation cancellation) {
        entered.store(true);
        // Simulate one in-flight OS request which cannot return until released.
        waitFor([&] { return release.load(); });
        sawCancellation.store(cancellation->load());
        const auto decoded = graf::windows::DesktopHttpTransport::decodeSyncState(
            syncState("finalized", "processing_blocked"), item.localRecordingId);
        assert(decoded && decoded->truth.finalized);
        return {graf::windows::DesktopTransportStatus::uploaded, decoded->truth};
    }
};

void testWorkerTeardown(const std::filesystem::path& root) {
    using namespace graf::windows;
    std::filesystem::create_directories(root / "package");
    DesktopUploadQueueService queue(root / "queue.json", root);
    assert(queue.load());
    assert(queue.enqueue({"teardown", "directory", "session", root / "package",
        UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    auto call = std::make_shared<PausedWork>();
    auto teardown = std::make_shared<PausedWork>();
    auto lease = std::shared_ptr<int>(new int{}, [teardown](int* value) {
        teardown->entered.store(true);
        waitFor([&] { return teardown->release.load(); });
        delete value;
    });
    DesktopUploadRecoveryScheduler scheduler(queue), replacement(queue);
    assert(scheduler.startAsync(RecoveryTrigger::launch,
        [lease, call](const auto&, auto) -> DesktopTransportResult {
            (void)lease;
            call->entered.store(true);
            waitFor([&] { return call->release.load(); });
            return {DesktopTransportStatus::uploaded, std::nullopt};
        }));
    waitFor([&] { return call->entered.load(); });
    lease.reset();
    call->release.store(true);
    waitFor([&] { return teardown->entered.load(); });
    assert(scheduler.busy() && scheduler.drain() == 0);
    assert(queue.items()[0].status == UploadQueueStatus::pending);
    assert(!replacement.startAsync(RecoveryTrigger::launch, [](const auto&, auto) { return DesktopTransportResult{}; }));
    teardown->release.store(true);
    std::size_t handled = 0;
    waitFor([&] { handled += scheduler.drain(); return !scheduler.busy(); });
    assert(handled == 1 && queue.items()[0].status == UploadQueueStatus::uploaded);
}

void testWorker(const std::filesystem::path& root) {
    using namespace graf::windows;
    std::filesystem::create_directories(root / "package");
    DesktopUploadQueueService queue(root / "queue.json", root);
    assert(queue.load());
    const auto add = [&](const std::string& id) {
        assert(queue.enqueue({id, id + "-directory", id + "-session", root / "package",
                              UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    };
    add("async");
    auto paused = std::make_shared<PausedWork>();
    const DesktopUploadRecoveryScheduler::WorkerHandler worker =
        [paused](const auto& item, auto cancellation) { return (*paused)(item, std::move(cancellation)); };
    DesktopUploadRecoveryScheduler scheduler(queue);
    assert(scheduler.startAsync(RecoveryTrigger::launch, worker));
    waitFor([&] { return paused->entered.load(); });
    assert(scheduler.busy() && scheduler.drain() == 0);
    assert(!scheduler.startAsync(RecoveryTrigger::wake, worker));
    DesktopUploadRecoveryScheduler sameLedger(queue);
    assert(!sameLedger.startAsync(RecoveryTrigger::launch, worker));
    assert(queue.items()[0].status == UploadQueueStatus::pending);
    DesktopUploadQueueService disk(root / "queue.json", root);
    assert(disk.load() && disk.items()[0].status == UploadQueueStatus::pending);
    add("added-on-ui"); // A copied batch cannot see a concurrent UI enqueue.
    paused->release.store(true);
    std::size_t drained = 0;
    waitFor([&] { drained += scheduler.drain(); return !scheduler.busy(); });
    assert(drained == 1 && queue.items()[0].status == UploadQueueStatus::uploaded);
    assert(queue.items()[1].status == UploadQueueStatus::pending);
    assert(disk.load() && disk.items()[0].status == UploadQueueStatus::uploaded);

    // Shutdown does not join a blocked request or leave a raw queue/owner ref.
    paused = std::make_shared<PausedWork>();
    auto oldOwner = std::make_unique<DesktopUploadRecoveryScheduler>(queue);
    assert(oldOwner->startAsync(RecoveryTrigger::launch,
        [paused](const auto& item, auto cancellation) { return (*paused)(item, std::move(cancellation)); }));
    waitFor([&] { return paused->entered.load(); });
    oldOwner->cancel();
    oldOwner.reset(); // Must return before PausedWork can be released.
    assert(!sameLedger.startAsync(RecoveryTrigger::launch, worker));
    paused->release.store(true);
    waitFor([&] { return paused->sawCancellation.load(); });
    assert(queue.items()[1].status == UploadQueueStatus::pending);
    waitFor([&] {
        return sameLedger.startAsync(RecoveryTrigger::launch, [](const UploadCustodyItem&, auto) -> DesktopTransportResult {
            throw std::runtime_error("synthetic transport failure");
        });
    });
    waitFor([&] { (void)sameLedger.drain(); return !sameLedger.busy(); });
    assert(queue.items()[1].status == UploadQueueStatus::retry && queue.items()[1].attempts == 1);
    assert(queue.items()[1].safeReason == "transport_unavailable");

    // Results completed with an old auth/capture state cannot override UI action.
    paused = std::make_shared<PausedWork>();
    assert(scheduler.startAsync(RecoveryTrigger::activation,
        [paused](const auto& item, auto cancellation) { return (*paused)(item, std::move(cancellation)); }));
    waitFor([&] { return paused->entered.load(); });
    assert(queue.markQuarantined("added-on-ui", "user_action"));
    paused->release.store(true);
    waitFor([&] { assert(scheduler.drain() == 0); return !scheduler.busy(); });
    assert(queue.items()[1].status == UploadQueueStatus::quarantined);

    add("auth-snapshot");
    DesktopHttpConfig config;
    config.sessionToken = "synthetic-session";
    // The synthetic package has no manifest: no platform makes a network call.
    assert(scheduler.startAsync(RecoveryTrigger::authRecovered, config));
    config.sessionToken.clear(); // Does not mutate the worker's value copy.
    assert(!scheduler.startAsync(RecoveryTrigger::activation, config));
    waitFor([&] { (void)scheduler.drain(); return !scheduler.busy(); });
    assert(DesktopHttpTransport(config).upload(queue.items()[2]).status == DesktopTransportStatus::authRequired);

    auto cancelled = std::make_shared<std::atomic_bool>(true);
    config.cancellation = cancelled;
    assert(DesktopHttpTransport(config).upload(queue.items()[2]).status == DesktopTransportStatus::retryableFailure);

    add("cancel-with-owner");
    paused = std::make_shared<PausedWork>();
    assert(scheduler.startAsync(RecoveryTrigger::activation,
        [paused](const auto& item, auto cancellation) { return (*paused)(item, std::move(cancellation)); }));
    waitFor([&] { return paused->entered.load(); });
    scheduler.cancel();
    paused->release.store(true);
    waitFor([&] { assert(scheduler.drain() == 0); return !scheduler.busy(); });
    assert(queue.items().back().status == UploadQueueStatus::pending);
}
} // namespace

void testSessionDeadlineHeader() {
    using namespace graf::windows;
    // The header is a deadline the server names for its own session. macOS reads
    // it with the same rule, so anything that is not a run of digits is not a
    // deadline: a decorated or negative value must not become a date in the past
    // or a date in the far future that the app would then write onto its cookie.
    assert(DesktopHttpTransport::epochSecondsFromHeader("1800000000") == 1800000000);
    assert(DesktopHttpTransport::epochSecondsFromHeader("0") == 0);
    for (const auto value : {"", " ", "abc", " 1800000000", "1800000000 ", "+1800000000",
                             "1800000000.5", "1.8e9", "-1800000000", "1800000000s"}) {
        assert(!DesktopHttpTransport::epochSecondsFromHeader(value).has_value());
    }
    // A value longer than any real instant is refused as a whole instead of
    // overflowing into a number the app would trust.
    assert(!DesktopHttpTransport::epochSecondsFromHeader("99999999999999999999").has_value());
    assert(!DesktopHttpTransport::epochSecondsFromHeader("9999999999999999999").has_value());
    assert(!DesktopHttpTransport::epochSecondsFromHeader("9223372036854775808").has_value());
    assert(DesktopHttpTransport::epochSecondsFromHeader("9223372036854775807") == std::numeric_limits<std::int64_t>::max());
}

void testRateLimitPause(const std::filesystem::path& root) {
    using namespace graf::windows;
    // Only a rate limit is a request to wait. macOS reads the same header with a
    // 60-second fallback, so a value this client cannot read must never turn into
    // "retry immediately", and an endpoint that is merely unavailable keeps the
    // client's own schedule.
    assert(DesktopHttpTransport::rateLimitPauseSeconds(429, "120") == 120);
    assert(DesktopHttpTransport::rateLimitPauseSeconds(429, "1") == 1);
    assert(DesktopHttpTransport::rateLimitPauseSeconds(429, "86400") == 86400);
    for (const auto value : {"", "0", "abc", " 30", "30 ", "+30", "3.5", "60s", "1e2", "-5"}) {
        assert(DesktopHttpTransport::rateLimitPauseSeconds(429, value) == 60);
    }
    // A pause longer than a day is not a pause this client will hold: it looks
    // again on its own, and the server can ask again. This also covers values so
    // long that they would otherwise overflow.
    for (const auto value : {"999999999", "99999999999999999999"}) {
        assert(DesktopHttpTransport::rateLimitPauseSeconds(429, value) == 86400);
    }
    for (const auto status : {200u, 301u, 401u, 403u, 404u, 408u, 500u, 503u}) {
        assert(DesktopHttpTransport::rateLimitPauseSeconds(status, "120") == 0);
    }

    std::filesystem::create_directories(root / "package");
    DesktopUploadQueueService queue(root / "queue.json", root);
    assert(queue.load());
    assert(queue.enqueue({"rate-limited", "rate-limited", "session", root / "package",
        UploadQueueStatus::retry, {}, 3, "", owner.userId, owner.workspaceId}));
    DesktopUploadRecoveryScheduler scheduler(queue);
    assert(runWorker(scheduler, RecoveryTrigger::scheduled, [](const UploadCustodyItem&, auto) {
        DesktopTransportResult result{DesktopTransportStatus::retryableFailure, std::nullopt};
        result.safeReason = "transport_unavailable";
        result.retryAfterSeconds = 1;
        return result;
    }) == 1);
    // Waiting is not failing: the row stays retryable with its attempt count, and
    // no automatic pass may start while the pause the server asked for is running.
    assert(queue.items()[0].status == UploadQueueStatus::retry && queue.items()[0].safeReason == "rate_limited");
    assert(queue.items()[0].attempts == 3);
    assert(scheduler.deferralRemainingMs() > 0);
    assert(!scheduler.startAsync(RecoveryTrigger::scheduled, [](const UploadCustodyItem&, auto) {
        return DesktopTransportResult{DesktopTransportStatus::uploaded, std::nullopt};
    }));

    // The pause is bounded, and the ordinary cadence takes over when it elapses.
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while (scheduler.deferralRemainingMs() > 0) {
        assert(std::chrono::steady_clock::now() < deadline);
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    assert(runWorker(scheduler, RecoveryTrigger::scheduled, [](const UploadCustodyItem&, auto) {
        return DesktopTransportResult{DesktopTransportStatus::uploaded, std::nullopt};
    }) == 1);
    assert(queue.items()[0].status == UploadQueueStatus::uploaded);

    // A failure the server did not ask to delay still spends an attempt.
    assert(queue.enqueue({"plain-failure", "plain-failure", "session", root / "package",
        UploadQueueStatus::retry, {}, 3, "", owner.userId, owner.workspaceId}));
    assert(runWorker(scheduler, RecoveryTrigger::scheduled, [](const UploadCustodyItem&, auto) {
        return DesktopTransportResult{DesktopTransportStatus::retryableFailure, std::nullopt};
    }) == 1);
    assert(queue.items()[1].status == UploadQueueStatus::retry && queue.items()[1].attempts == 4);
    assert(queue.items()[1].safeReason == "transport_unavailable" && scheduler.deferralRemainingMs() == 0);
}

void testConfirmedIdentitySnapshot() {
    using namespace graf::windows;
    // The shell confirms the account once for the session it holds. The transport
    // reuses that snapshot instead of asking /auth/me for every attempt, and only
    // falls back to the server when it has no confirmed identity. The count of
    // requests is the point of the test: the old behaviour asked for every try.
    std::size_t calls = 0;
    const DesktopHttpTransport::IdentityGet counter = [&calls](const DesktopHttpConfig&, std::string_view path) {
        ++calls;
        const auto spaces = "{\"spaces\":[{\"id\":\"" + owner.workspaceId + "\",\"active\":true}]}";
        return DesktopHttpTransport::IdentityResponse{
            200, path == "/desktop/settings/spaces" ? spaces : meResponse(owner.userId, owner.workspaceId), false};
    };

    DesktopHttpConfig config;
    config.sessionToken = "00000000-0000-4000-8000-0000000000ff";
    config.workspaceId = owner.workspaceId;
    config.confirmedIdentity = owner;
    const auto snapshot = DesktopHttpTransport::resolveAccountIdentity(config, counter);
    assert(snapshot.identity && snapshot.identity->userId == owner.userId &&
           snapshot.identity->workspaceId == owner.workspaceId);
    assert(calls == 0);

    // Without a snapshot the client asks, and an unknown workspace still needs the
    // spaces bootstrap before /auth/me.
    auto unresolved = config;
    unresolved.confirmedIdentity.reset();
    assert(DesktopHttpTransport::resolveAccountIdentity(unresolved, counter).identity.has_value());
    assert(calls == 1);
    unresolved.workspaceId.clear();
    assert(DesktopHttpTransport::resolveAccountIdentity(unresolved, counter).identity.has_value());
    assert(calls == 3);

    // A snapshot is not authority by itself: it must describe a real account and
    // agree with the workspace it travels with. A cancelled or incomplete attempt
    // asks nothing at all.
    auto mismatched = config;
    mismatched.workspaceId = owner.userId;
    assert(!DesktopHttpTransport::resolveAccountIdentity(mismatched, counter).identity);
    auto invalid = config;
    invalid.confirmedIdentity = DesktopAccountIdentity{"not-a-uuid", owner.workspaceId};
    assert(!DesktopHttpTransport::resolveAccountIdentity(invalid, counter).identity);
    auto unclaimed = config;
    unclaimed.confirmedIdentity.reset();
    unclaimed.sessionToken.clear();
    assert(!DesktopHttpTransport::resolveAccountIdentity(unclaimed, counter).identity);
    auto cancelledConfig = config;
    cancelledConfig.cancellation = std::make_shared<const std::atomic_bool>(true);
    const auto cancelledResult = DesktopHttpTransport::resolveAccountIdentity(cancelledConfig, counter);
    assert(!cancelledResult.identity && cancelledResult.status == DesktopTransportStatus::retryableFailure);
    assert(calls == 3);

    // The owner check still runs against whatever identity was resolved, and the
    // old local row of another account is refused before any audio request.
    UploadCustodyItem foreign;
    foreign.localRecordingId = "foreign";
    foreign.ownerUserId = owner.workspaceId;
    foreign.ownerWorkspaceId = owner.workspaceId;
    assert(DesktopHttpTransport::ownerBlockReason(foreign, snapshot.identity) == "account_mismatch");
}

int runLocalCacheHttpsFixture() {
#ifdef _WIN32
#ifdef _MSC_VER
    _set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
    _CrtSetReportMode(_CRT_ASSERT, _CRTDBG_MODE_FILE);
    _CrtSetReportFile(_CRT_ASSERT, _CRTDBG_FILE_STDERR);
#endif
    using namespace graf::windows;
    const auto baseline = CustodyOwnedMemory::usedBytes();
    {
        constexpr std::uint64_t now = 1'794'902'400'000ULL; // 2026-11-17T08:00:00Z, synthetic.
        ProtectedDesktopHttpConfig config;
        config.baseOrigin = "https://localhost:49318";
        config.workspaceId = owner.workspaceId;
        config.deviceId = "33333333-3333-4333-8333-333333333333";
        config.sessionToken = "synthetic-local-cache-https-session";
        config.clientVersion = "t128-local-cache-https-fixture";
        config.cancellation = std::make_shared<std::atomic<bool>>(false);
        config.confirmedIdentity = BasicDesktopAccountIdentity<CustodyString>{CustodyString(owner.userId),
            CustodyString(owner.workspaceId), config.deviceId};
        unsigned cases = 0;
        for (const auto recording : {"44444444-4444-4444-8444-444444444441",
                                    "44444444-4444-4444-8444-444444444442",
                                    "44444444-4444-4444-8444-444444444443"}) {
            const auto caseBaseline = CustodyOwnedMemory::usedBytes();
            {
                const auto revision = std::string(recording) + "--initial";
                const LocalCacheProofQuery query{config.baseOrigin, owner.userId, owner.workspaceId, config.deviceId,
                    recording, revision, "55555555-5555-4555-8555-555555555555"};
                // Empty GET callback exercises production WinHTTP, including normal TLS verification.
                const auto proof = DesktopHttpTransport::localCacheProof(config, query,
                    std::chrono::steady_clock::now() + std::chrono::seconds(5), {}, [now = now] { return now; });
                const auto verdict = DesktopHttpTransport::localCacheProofEligibility(config, query, proof, now);
                assert(verdict == (cases == 0 ? "potentially_eligible" : "proof_missing"));
                if (cases == 0) {
                    assert(proof.serverMediaRevisionId() == "66666666-6666-4666-8666-666666666666");
                    assert(proof.finalizedUploadSessionId() == "88888888-8888-4888-8888-888888888888");
                } else {
                    assert(proof.serverMediaRevisionId().empty() && proof.finalizedUploadSessionId().empty());
                }
            }
            assert(CustodyOwnedMemory::usedBytes() == caseBaseline);
            ++cases;
        }
        assert(cases == 3);
    }
    assert(CustodyOwnedMemory::usedBytes() == baseline);
    std::fputs("LOCAL_CACHE_HTTPS cases=3 owned_memory_baseline=pass\n", stderr);
    return 0;
#else
    std::fputs("LOCAL_CACHE_HTTPS unavailable: Windows WinHTTP required\n", stderr);
    return 2;
#endif
}

void testSummarySyncBatchAndTracker() {
    using namespace graf::windows;
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(20);
    auto cancel = std::make_shared<std::atomic_bool>(false);
    DesktopHttpConfig config;
    config.baseOrigin = "https://example.test";
    config.workspaceId = owner.workspaceId;
    config.sessionToken = "synthetic-summary-session";
    config.scopedAccount = DeletionScope{owner.userId, owner.workspaceId};
    config.confirmedIdentity = owner;
    config.cancellation = cancel;

    const auto makeTarget = [](const std::string& suffix, std::uint64_t updatedMs) {
        return DesktopHttpTransport::SummarySyncTarget{
            "sess-" + suffix, "rec-dir-" + suffix, "local-rec-" + suffix, "", updatedMs};
    };
    const auto makeBody = [](const std::string& localRec, const std::string& meetingId,
                             const std::string& summaryStatus, const std::string& deletionState = "none") {
        return std::string(R"({"local_recording_id":")") + localRec +
            R"(","meeting":{"meeting_id":")" + meetingId +
            R"(","access_state":"owner","deletion_state":")" + deletionState +
            R"("},"conflict":{"state":"none"},"review":{"summary_status":")" + summaryStatus + R"("}})";
    };

    // Unscoped, missing confirmedIdentity, or mismatched configs never call the wire.
    unsigned sends = 0;
    auto noSend = [&](const DesktopHttpConfig&, const DesktopHttpTransport::UploadRequest&) {
        ++sends; return DesktopHttpTransport::UploadResponse{};
    };
    auto unscoped = config; unscoped.scopedAccount.reset();
    assert(DesktopHttpTransport::fetchSummarySyncBatch(unscoped, {makeTarget("a", 10)}, deadline, noSend).results.empty());
    auto noConfirmed = config; noConfirmed.confirmedIdentity.reset();
    assert(DesktopHttpTransport::fetchSummarySyncBatch(noConfirmed, {makeTarget("a", 10)}, deadline, noSend).results.empty());
    auto mismatch = config; mismatch.confirmedIdentity = DesktopAccountIdentity{"other-user", owner.workspaceId};
    assert(DesktopHttpTransport::fetchSummarySyncBatch(mismatch, {makeTarget("a", 10)}, deadline, noSend).results.empty());
    assert(sends == 0);

    // Normal poll: generating, available, empty/whitespace deletion_state -> nullopt, transient 500 -> ok=false.
    const auto t1 = makeTarget("1", 100);
    const auto t2 = makeTarget("2", 200);
    const auto t3 = makeTarget("3", 300);
    const std::string m1 = "11111111-1111-4111-8111-000000000001";
    const std::string m2 = "11111111-1111-4111-8111-000000000002";
    auto batch = DesktopHttpTransport::fetchSummarySyncBatch(config, {t1, t2, t3}, deadline,
        [&](const DesktopHttpConfig& scoped, const DesktopHttpTransport::UploadRequest& req) {
            ++sends;
            assert(req.method == "GET" && req.jsonBody && req.body.empty());
            assert(scoped.scopedAccount && scoped.scopedAccount->userId == owner.userId);
            if (req.path.find("rec-dir-1") != std::string::npos) {
                assert(req.path == "/api/v1/desktop/recordings/rec-dir-1/sync-state?local_media_revision_id=rec-dir-1--initial");
                return DesktopHttpTransport::UploadResponse{200, makeBody(t1.localRecordingId, m1, "generating", "   "), false, {}, "2000000000"};
            }
            if (req.path.find("rec-dir-2") != std::string::npos) {
                return DesktopHttpTransport::UploadResponse{200, makeBody(t2.localRecordingId, m2, "available"), false, {}, "2000000100"};
            }
            return DesktopHttpTransport::UploadResponse{500, "{}", true};
        });
    assert(sends == 3 && batch.authErrorStatus == 0 && batch.retryAfterSeconds == 0);
    assert(batch.authExpiresAt && *batch.authExpiresAt == 2000000100);
    assert(batch.results.size() == 3);
    assert(batch.results[0].ok && batch.results[0].meetingId == m1 && batch.results[0].summaryStatus == "generating");
    assert(!batch.results[0].deletionState.has_value()); // whitespace deletion_state is nullopt, never deletion
    assert(batch.results[1].ok && batch.results[1].meetingId == m2 && batch.results[1].summaryStatus == "available");
    assert(!batch.results[2].ok && batch.results[2].transportFailed);

    // Tracker preserves pending state across transient errors and stops terminal rows after 300s tail.
    DesktopHttpTransport::SummarySyncTracker tracker;
    const std::vector<DesktopHttpTransport::SummarySyncTarget> snapshot{t1, t2, t3};
    assert(!tracker.noteSnapshot(snapshot));
    assert(!tracker.noteSnapshot(snapshot));
    tracker.applyBatch(batch, 1000);
    auto obs = tracker.buildObservations(snapshot);
    assert(obs.size() == 3);
    assert(obs[0].summaryStatus == "generating" && obs[0].meetingId == m1);
    assert(obs[1].summaryStatus == "available" && obs[1].meetingId == m2);
    assert(!obs[2].summaryStatus.has_value());

    // Transient failure never erases prior state; terminal row retires after 300s tail.
    DesktopHttpTransport::SummarySyncBatchResponse failedPoll;
    failedPoll.results.push_back({"sess-1", "", std::nullopt, std::nullopt, 503, true, false});
    tracker.applyBatch(failedPoll, 2000);
    assert(tracker.buildObservations(snapshot)[0].summaryStatus == "generating");
    assert(tracker.selectTargets(snapshot, 300999).size() == 3);
    assert(tracker.selectTargets(snapshot, 301000).size() == 2); // t2 retired after 300s tail

    // HTTP 404 stops polling immediately so missing server records never occupy slots forever.
    DesktopHttpTransport::SummarySyncBatchResponse missingPoll;
    missingPoll.results.push_back({"sess-3", "", std::nullopt, std::nullopt, 404, false, false});
    tracker.applyBatch(missingPoll, 301500);
    const auto after404 = tracker.selectTargets(snapshot, 301500);
    assert(after404.size() == 1 && after404[0].sessionId == "sess-1");

    // Deletion stops polling immediately.
    DesktopHttpTransport::SummarySyncBatchResponse deletedPoll;
    deletedPoll.results.push_back({"sess-1", m1, "available", "requested", 200, false, true});
    tracker.applyBatch(deletedPoll, 302000);
    assert(tracker.selectTargets(snapshot, 302000).empty());

    // not_requested / unavailable / partial / nullopt stop after 24h idle.
    auto idleTarget = makeTarget("idle", 500);
    DesktopHttpTransport::SummarySyncTracker idleTracker;
    DesktopHttpTransport::SummarySyncBatchResponse idleBatch;
    idleBatch.results.push_back({"sess-idle", m1, "not_requested", "none", 200, false, true});
    idleTracker.applyBatch(idleBatch, 1000);
    assert(idleTracker.selectTargets({idleTarget}, 1000 + DesktopHttpTransport::kSummarySyncIdleMaxAgeMs - 1).size() == 1);
    assert(idleTracker.selectTargets({idleTarget}, 1000 + DesktopHttpTransport::kSummarySyncIdleMaxAgeMs).empty());

    // Brand-new uploaded row triggers noteSnapshot == true once; pruning drops removed rows.
    auto t4 = makeTarget("4", 400);
    assert(tracker.noteSnapshot({t1, t2, t3, t4}));
    assert(!tracker.noteSnapshot({t1, t2, t3, t4}));
    assert(tracker.prune({t4}));
    assert(tracker.buildObservations({t4}).size() == 1);

    // Selection caps at kMaxSummarySyncTargets (8) and rotates fairly across rounds so older rows never starve.
    std::vector<DesktopHttpTransport::SummarySyncTarget> many;
    for (int i = 0; i < 12; ++i) many.push_back(makeTarget("m" + std::to_string(i), static_cast<std::uint64_t>(i + 1)));
    const auto round1 = tracker.selectTargets(many, 5000);
    assert(round1.size() == DesktopHttpTransport::kMaxSummarySyncTargets);
    assert(round1.front().updatedAtMs == 12 && round1.back().updatedAtMs == 5);
    const auto round2 = tracker.selectTargets(many, 6000);
    assert(round2.size() == DesktopHttpTransport::kMaxSummarySyncTargets);
    assert(round2[0].updatedAtMs == 4 && round2[3].updatedAtMs == 1); // oldest 4 rotated to the front

    // 401/403 and 429 stop the batch immediately.
    unsigned authSends = 0;
    const auto authBatch = DesktopHttpTransport::fetchSummarySyncBatch(config, {t1, t2}, deadline,
        [&](const DesktopHttpConfig&, const DesktopHttpTransport::UploadRequest&) {
            ++authSends; return DesktopHttpTransport::UploadResponse{401, "{}"};
        });
    assert(authSends == 1 && authBatch.authErrorStatus == 401);

    unsigned rateSends = 0;
    const auto rateBatch = DesktopHttpTransport::fetchSummarySyncBatch(config, {t1, t2}, deadline,
        [&](const DesktopHttpConfig&, const DesktopHttpTransport::UploadRequest&) {
            ++rateSends; return DesktopHttpTransport::UploadResponse{429, "{}", false, "45"};
        });
    assert(rateSends == 1 && rateBatch.retryAfterSeconds == 45);

    tracker.reset();
    assert(tracker.buildObservations({t4})[0].summaryStatus == std::nullopt);
}

int main(int argc, char** argv) {
    using namespace graf::windows;
    if (argc == 2 && std::string_view(argv[1]) == "--local-cache-https-fixture") {
        return runLocalCacheHttpsFixture();
    }
    if (argc == 2 && std::string_view(argv[1]) == "--calendar-match-receipt") {
        testCalendarMatchReceipt();
        testScopedCalendarMatchReceipt();
        return 0;
    }
    if (argc == 2 && std::string_view(argv[1]) == "--atomic-result") {
#ifdef _MSC_VER
        _set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
        _CrtSetReportMode(_CRT_ASSERT, _CRTDBG_MODE_FILE);
        _CrtSetReportFile(_CRT_ASSERT, _CRTDBG_FILE_STDERR);
#endif
        const auto root = std::filesystem::temp_directory_path() /
            ("graf-atomic-result-" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
        testAtomicUploadResult(root);
        testPermanentRejectionDurability(root / "permanent");
        std::fputs("UPLOAD_RESULT permanent_rejection_durability=pass\n", stderr);
        std::filesystem::remove_all(root);
        return 0;
    }
    testLocalCacheProof();
    testSyncAccessDecoder();
    testSyncDecoder();
    testAccountIdentity();
    testWorkspaceBootstrap();
    testIdentityFailures();
    testReplacementSessionKey();
    const auto root = std::filesystem::temp_directory_path() /
        ("graf-feature-200-recovery-" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    const auto path = root / "desktop-upload-queue.json";
    const auto package = root / "recording";
    std::filesystem::create_directories(package);
    testSyncAccessNoErase(root / "sync-access");
    testAtomicUploadResult(root / "atomic-result");
    std::fputs("UPLOAD_RECOVERY manual_retry=begin\n", stderr);
    testManualRetry(root / "manual");
    std::fputs("UPLOAD_RECOVERY manual_retry=end\n", stderr);
    std::fputs("UPLOAD_RECOVERY permanent_rejection=begin\n", stderr);
    testPermanentRejectionDurability(root / "permanent-durability");
    std::fputs("UPLOAD_RECOVERY permanent_rejection=end\n", stderr);
    std::fputs("UPLOAD_RECOVERY problem_responses=begin\n", stderr);
    testUploadProblemResponses(root / "problem-responses");
    std::fputs("UPLOAD_RECOVERY problem_responses=end\n", stderr);
    testMultiPartMissingRangeAlignment(root / "multipart-alignment");
    testSyncNonownerStopsContinuation(root / "sync-nonowner");
    testSyncNotRetryableRecovery(root / "sync-not-retryable");
    testRetryClassClassification(root / "retry-class");
    testRateLimitPause(root / "rate-limit");
    testSessionDeadlineHeader();
    testConfirmedIdentitySnapshot();
    testTransientIdentityRecovery(root / "identity-recovery");
    testWorkerTeardown(root / "worker-teardown");
    testWorker(root / "worker");
    testOwnerRecovery(root / "owner");
    DesktopUploadQueueService queue(path, root); assert(queue.load());
    assert(queue.enqueue({"recording", "directory", "session", package, UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    assert(queue.enqueue({"auth-recording", "auth-directory", "auth-session", package, UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    assert(queue.enqueue({"invalid-recording", "invalid-directory", "invalid-session", package, UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    DesktopUploadRecoveryScheduler scheduler(queue);
    assert(runWorker(scheduler, RecoveryTrigger::launch, [](const UploadCustodyItem& item, auto) {
        if (item.localRecordingId == "auth-recording") return DesktopTransportResult{DesktopTransportStatus::authRequired, std::nullopt};
        if (item.localRecordingId == "invalid-recording") return DesktopTransportResult{DesktopTransportStatus::invalidPackage, std::nullopt};
        const auto decoded = DesktopHttpTransport::decodeSyncState(syncState("finalized", "processing_failed"), item.localRecordingId);
        assert(decoded && decoded->truth.finalized && !decoded->blockedByConflict);
        return DesktopTransportResult{DesktopTransportStatus::uploaded, decoded->truth};
    }) == 3);
    assert(queue.items()[0].status == UploadQueueStatus::uploaded);
    const std::array<std::uint64_t, 3> uploadedBytes{10, 20, 30};
    assert(queue.items()[0].acceptedBytes == uploadedBytes);
    assert(queue.items()[1].status == UploadQueueStatus::needsAuth);
    assert(queue.items()[2].status == UploadQueueStatus::quarantined);

    auto authRecovered = std::make_shared<std::atomic_bool>(false);
    DesktopUploadRecoveryScheduler authScheduler(queue);
    assert(runWorker(authScheduler, RecoveryTrigger::authRecovered, [authRecovered](const UploadCustodyItem& item, auto) {
        assert(item.localRecordingId == "auth-recording");
        authRecovered->store(true);
        return DesktopTransportResult{DesktopTransportStatus::uploaded,
                                      UploadServerTruth{"auth-recording", true, true, {1, 2, 3}, true}};
    }) == 1);
    assert(authRecovered->load() && queue.items()[1].status == UploadQueueStatus::uploaded);

    assert(queue.enqueue({"retry-recording", "retry-directory", "retry-session", package, UploadQueueStatus::pending, {}, 0, "", owner.userId, owner.workspaceId}));
    DesktopUploadRecoveryScheduler retryScheduler(queue);
    assert(runWorker(retryScheduler, RecoveryTrigger::networkRecovered, [](const UploadCustodyItem&, auto) {
        return DesktopTransportResult{
            DesktopTransportStatus::retryableFailure,
            UploadServerTruth{"retry-recording", true, true, {11, 22, 33}, false},
        };
    }) == 1);
    assert(queue.items()[3].status == UploadQueueStatus::retry);
    const std::array<std::uint64_t, 3> retriedBytes{11, 22, 33};
    assert(queue.items()[3].acceptedBytes == retriedBytes);
    testSummarySyncBatchAndTracker();
    std::filesystem::remove_all(root);
    return 0;
}
