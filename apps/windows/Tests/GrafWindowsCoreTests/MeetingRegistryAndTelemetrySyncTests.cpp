#include "../../RecApp/MeetingDetection/MeetingDetectionTelemetrySync.h"
#include "../../RecApp/MeetingDetection/MeetingTargetRegistrySync.h"
#include "../../RecApp/MeetingDetection/VerifiedTargetRegistry.h"
#include "../../RecApp/MeetingDetection/WindowsWindowMetadataProvider.h"

#include <cassert>
#include <chrono>
#include <cstdio>
#include <iostream>
#include <string>

int main() {
    using namespace graf::windows;
    using namespace std::chrono_literals;

    // 1. Scheduler cadence: startup -> hourly -> wake force -> backoff -> 401 halt -> auth reset.
    RegistrySyncScheduler scheduler;
    const auto t0 = std::chrono::steady_clock::now();
    assert(scheduler.shouldFetch(t0, false));
    scheduler.markInFlight(t0);
    assert(!scheduler.shouldFetch(t0, true));
    scheduler.markSuccess(t0);
    assert(!scheduler.shouldFetch(t0 + 10min, false));
    assert(scheduler.shouldFetch(t0 + 10min, true)); // wake/activate triggers refresh when healthy
    assert(scheduler.shouldFetch(t0 + 61min, false));

    scheduler.markFailure(t0, 503);
    assert(!scheduler.shouldFetch(t0 + 30s, true)); // respects backoff
    assert(scheduler.shouldFetch(t0 + 61s, false));

    scheduler.markFailure(t0, 401);
    assert(scheduler.authRejected());
    assert(!scheduler.shouldFetch(t0 + 2h, true));
    scheduler.resetForAuthChange();
    assert(!scheduler.authRejected());
    assert(scheduler.shouldFetch(t0, false));

    // 2. Remote catalog decode applies browser rules, Windows publisher rules, and non-target rules
    //    while preserving immutable Tier-1 SHA-256 pins.
    auto registry = VerifiedTargetRegistry::bundled();
    const auto initialPinCount = registry.targets().size();
    assert(initialPinCount >= 2);
    const std::string remoteJson = R"json({
        "schemaVersion": 1,
        "registryVersion": "2026.12.21.99",
        "etag": "abc123",
        "targets": [
            {
                "id": "custom_corp_vks_web",
                "displayName": "CorpVKS",
                "platform": "browser",
                "targetFamily": "browser_meeting",
                "mode": "manual_or_browser_only",
                "hostDomains": ["video.corp.ru"],
                "roomPathPatterns": ["/meet/", "/room/"],
                "excludePathPatterns": ["/pricing"],
                "browserServicePatterns": [{"serviceFamily": "corpvks", "hostCategory": "first_party", "patternClass": "meeting_room"}]
            },
            {
                "id": "acme_meet",
                "displayName": "Acme Meet",
                "platform": "windows",
                "targetFamily": "native_app",
                "mode": "prompt_enabled",
                "windowsProcessNames": ["acmemeet.exe"],
                "windowsPublishers": ["Acme Meetings Inc."]
            },
            {
                "id": "unsafe_short_pub",
                "displayName": "Bad",
                "platform": "windows",
                "targetFamily": "native_app",
                "mode": "prompt_enabled",
                "windowsProcessNames": ["bad.exe"],
                "windowsPublishers": ["ab"]
            }
        ],
        "nonTargetRules": [
            {"platform": "windows", "ruleKind": "windows_process_name", "ruleValue": "noise.exe", "reasonCode": "audio_utility"},
            {"platform": "browser", "ruleKind": "display_name_token", "ruleValue": "radio.corp.ru", "reasonCode": "media_player"}
        ]
    })json";
    assert(MeetingTargetRegistrySync::decodeAndApply(remoteJson, "\"server-etag-1\"", registry));
    assert(registry.targets().size() == initialPinCount);
    assert(registry.catalogVersion() == "2026.12.21.99");
    assert(registry.catalogEtag() == "server-etag-1");
    assert(registry.findByPublisherAndExecutable("CN=Acme Meetings Inc., O=Acme", "acmemeet.exe") != nullptr);
    assert(registry.findByPublisherAndExecutable("CN=ab", "bad.exe") == nullptr);
    assert(registry.isNonTarget("windows", "windows_process_name", "noise.exe"));
    assert(registry.isNonTarget("browser", "display_name_token", "Stream radio.corp.ru"));

    auto classified = WindowsWindowMetadataProvider::classifyBrowserUrl(
        "https://video.corp.ru/room/123?pwd=secret", registry.browserRules());
    assert(classified.has_value());
    assert(classified->targetKey == "custom_corp_vks_web");
    assert(classified->isMeetingRoom);
    assert(!classified->isExcluded);

    auto pricing = WindowsWindowMetadataProvider::classifyBrowserUrl(
        "https://video.corp.ru/pricing", registry.browserRules());
    assert(pricing.has_value());
    assert(pricing->isExcluded);
    assert(!pricing->isMeetingRoom);

    const std::string emptyRemoteJson = R"json({
        "schemaVersion": 1,
        "registryVersion": "2026.12.21.100",
        "targets": [],
        "nonTargetRules": [
            {"platform": "browser", "ruleKind": "display_name_token", "ruleValue": "call.co", "reasonCode": "media_player"}
        ]
    })json";
    assert(MeetingTargetRegistrySync::decodeAndApply(emptyRemoteJson, "W/\"weak-etag\"", registry));
    assert(registry.catalogEtag() == "weak-etag");
    // Revoked remote publisher rule must be removed immediately.
    assert(registry.findByPublisherAndExecutable("CN=Acme Meetings Inc., O=Acme", "acmemeet.exe") == nullptr);
    // Domain boundary rule: call.co must NOT suppress recall.com.
    assert(!registry.isNonTarget("browser", "display_name_token", "recall.com"));
    assert(registry.isNonTarget("browser", "display_name_token", "sub.call.co"));

    // Multi-exe x multi-publisher must NOT produce weakened Cartesian pairs;
    // single-publisher native_app with platform='macos' IS accepted.
    const std::string cartesianJson = R"json({
        "schemaVersion": 1,
        "registryVersion": "2026.12.21.101",
        "targets": [
            {
                "id": "cart_test",
                "displayName": "Cart",
                "platform": "macos",
                "targetFamily": "native_app",
                "mode": "prompt_enabled",
                "windowsProcessNames": ["a.exe", "b.exe"],
                "windowsPublishers": ["Pub One Inc.", "Pub Two Inc."]
            },
            {
                "id": "single_pub_mac",
                "displayName": "SinglePub",
                "platform": "macos",
                "targetFamily": "native_app",
                "mode": "prompt_enabled",
                "windowsProcessNames": ["singlepub.exe"],
                "windowsPublishers": ["SinglePub Corp."]
            }
        ]
    })json";
    assert(MeetingTargetRegistrySync::decodeAndApply(cartesianJson, "etag-cart", registry));
    assert(registry.findByPublisherAndExecutable("CN=Pub One Inc.", "b.exe") == nullptr);
    assert(registry.findByPublisherAndExecutable("CN=SinglePub Corp.", "singlepub.exe") != nullptr);

    // 3. Rejects invalid JSON / wrong schemaVersion / duplicate keys.
    assert(!MeetingTargetRegistrySync::decodeAndApply(R"({"schemaVersion":2,"registryVersion":"2026.12.21.1","targets":[]})", "", registry));
    assert(!MeetingTargetRegistrySync::decodeAndApply(R"({"schemaVersion":1,"schemaVersion":1,"registryVersion":"2026.12.21.1","targets":[]})", "", registry));

    // 4. Atomic disk cache roundtrip.
    const std::string cachePath = "/tmp/graf_win_registry_cache_test.json";
    assert(MeetingTargetRegistrySync::saveCache(cachePath, "etag-42", remoteJson));
    const auto loaded = MeetingTargetRegistrySync::loadCache(cachePath);
    assert(loaded.has_value());
    assert(loaded->etag == "etag-42");
    std::remove(cachePath.c_str());

    // 5. Telemetry rollup validation: strips/rejects unsafe domains, URLs, IPs, paths, opt-out.
    MeetingDetectionTelemetrySync telemetry;
    assert(!MeetingDetectionTelemetrySync::isSafeBareDomain("https://video.corp.ru"));
    assert(!MeetingDetectionTelemetrySync::isSafeBareDomain("video.corp.ru/room/123"));
    assert(!MeetingDetectionTelemetrySync::isSafeBareDomain("192.168.1.1"));
    assert(!MeetingDetectionTelemetrySync::isSafeBareDomain("video.corp.local"));
    assert(!MeetingDetectionTelemetrySync::isSafeBareDomain("evil..corp.ru"));
    assert(!MeetingDetectionTelemetrySync::isSafeBareDomain("-evil.corp.ru"));
    assert(!MeetingDetectionTelemetrySync::isSafeBareDomain("evil-.corp.ru"));
    assert(!MeetingDetectionTelemetrySync::isSafeBareDomain("evil.-sub.corp.ru"));
    assert(MeetingDetectionTelemetrySync::isSafeBareDomain("video.corp.ru"));

    telemetry.recordBrowserDomain({"video.corp.ru/room/secret", 5, 1, 0, 0, 0}, true);
    telemetry.recordBrowserDomain({"app.newvks.ru", 6, 1, 1, 0, 1}, false); // opt-out ignored
    assert(!telemetry.hasPendingSignals());

    telemetry.recordBrowserDomain({"app.newvks.ru", 6, 1, 1, 0, 1}, true);
    telemetry.recordWindowsPublisher({
        "NewVKS.EXE",
        "NewVKS LLC",
        "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "NewVKS",
        7, 1, 1, 0, 0
    }, true);
    // Reject non-exe / bad sha256.
    telemetry.recordWindowsPublisher({"bad.bat", "Bad", "zzzz", "Bad", 5, 1, 0, 0, 0}, true);
    assert(telemetry.hasPendingSignals());
    assert(telemetry.shouldUpload(t0, true));
    assert(!telemetry.shouldUpload(t0, false));

    const auto payload = telemetry.buildPayloadJson(
        "windows-test", "11", registry.catalogVersion(),
        "2026-12-21T00:00:00Z", "2026-12-21T12:00:00Z");
    assert(payload.find("\"platform\":\"windows\"") != std::string::npos);
    assert(payload.find("\"bucket\":\"day\"") != std::string::npos);
    assert(payload.find("\"detectionMode\":\"detect_and_ask\"") != std::string::npos);
    assert(payload.find("\"domain\":\"app.newvks.ru\"") != std::string::npos);
    assert(payload.find("\"executableName\":\"NewVKS.exe\"") != std::string::npos);
    assert(payload.find("secret") == std::string::npos);
    assert(payload.find("http://") == std::string::npos);
    assert(payload.find("https://") == std::string::npos);

    const auto k1 = MeetingDetectionTelemetrySync::buildIdempotencyKey("2026-12-21", payload);
    const auto k2 = MeetingDetectionTelemetrySync::buildIdempotencyKey("2026-12-21", payload);
    assert(k1 == k2);
    // Backoff on 500, retain on 429, halt on 401, drop on 422.
    telemetry.markInFlight();
    assert(!telemetry.shouldUpload(t0, true));
    telemetry.markResult(500, t0);
    assert(telemetry.hasPendingSignals());
    assert(!telemetry.shouldUpload(t0 + 10s, true));
    assert(telemetry.shouldUpload(t0 + 61s, true));
    telemetry.markResult(429, t0 + 61s);
    assert(telemetry.hasPendingSignals());
    assert(!telemetry.shouldUpload(t0 + 2h, true));
    telemetry.markResult(401, t0 + 25h);
    assert(telemetry.authRejected());
    assert(!telemetry.shouldUpload(t0 + 48h, true));
    telemetry.resetForAuthChange();
    assert(!telemetry.authRejected());
    telemetry.markResult(422, t0 + 48h);
    assert(!telemetry.hasPendingSignals());

    // 6. Telemetry preference store defaults to enabled and clearPendingSignals preserves auth state.
    const auto defaultStore = MeetingDetectionTelemetryPreferenceStore::native();
    assert(defaultStore.read());
    telemetry.recordBrowserDomain({"fresh.vks.ru", 6, 1, 1, 0, 0}, true);
    assert(telemetry.hasPendingSignals());
    telemetry.clearPendingSignals();
    assert(!telemetry.hasPendingSignals());
    assert(!telemetry.authRejected());

    // 7. Codex regressions: auth reset clears inFlight_, counters clamp to server schema,
    // fragment routes & title-only browser matches set isMeetingRoom=true.
    RegistrySyncScheduler sched;
    sched.markInFlight(t0);
    sched.resetForAuthChange();
    assert(sched.shouldFetch(t0, false));

    for (int i = 0; i < 505; ++i) {
        telemetry.recordBrowserDomain({"spam.vks.ru", 6, 1, 1, 1, 1}, true);
    }
    const auto clamped = telemetry.buildPayloadJson(
        "windows-test", "11", registry.catalogVersion(),
        "2026-12-21T00:00:00Z", "2026-12-21T12:00:00Z");
    assert(clamped.find("\"stableObservationCount\":500") != std::string::npos);
    assert(clamped.find("\"manualRecordNearbyCount\":50") != std::string::npos);
    assert(clamped.find("\"calendarOrJoinHintCount\":50") != std::string::npos);
    assert(clamped.find("\"userRememberedCount\":1") != std::string::npos);

    const auto frag = WindowsWindowMetadataProvider::classifyBrowserUrl(
        "https://call.element.io/#/room/example", {});
    assert(frag.has_value() && frag->isMeetingRoom);

    const auto titleOnly = WindowsWindowMetadataProvider::classifyWindowTitle(
        "Planning - Google Meet - Google Chrome");
    assert(titleOnly.has_value() && titleOnly->isMeetingRoom && titleOnly->isUnknownHost);

    assert(registry.isConfigurableTargetKey("zoom"));

    // 8. Round-2 Codex regressions: telemetry resetForAuthChange clears inFlight_,
    // and meet.jit.si/<room> is recognized as a meeting room.
    telemetry.markInFlight();
    telemetry.resetForAuthChange();
    assert(telemetry.shouldUpload(t0, true));
    const auto jitsi = WindowsWindowMetadataProvider::classifyBrowserUrl(
        "https://meet.jit.si/sync", {});
    assert(jitsi.has_value() && jitsi->isMeetingRoom);

    telemetry.clearPendingAfterUpload(t0);
    assert(!telemetry.hasPendingSignals());

    std::cout << "MeetingRegistryAndTelemetrySyncTests PASSED\n";
    return 0;
}
