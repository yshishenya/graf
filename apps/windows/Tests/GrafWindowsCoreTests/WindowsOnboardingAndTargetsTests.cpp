#include "../../RecApp/Audio/RecordingAudioTimeline.h"
#include "../../RecApp/MeetingDetection/AutomaticRecordingPolicy.h"
#include "../../RecApp/MeetingDetection/VerifiedTargetRegistry.h"
#include "../../RecApp/MeetingDetection/WindowsTargetDetector.h"
#include "../../RecApp/Permissions/WindowsReadinessGate.h"
#include "../../RecApp/Shell/WindowsAppUpdateController.h"
#include "../../RecApp/Shell/WindowsOnboardingState.h"
#include "../../RecApp/Shell/WindowsPermissionCompanion.h"
#include "../../RecApp/Upload/DesktopHttpTransport.h"
#include "../../RecApp/Web/WebViewBridge.h"
#include "../../RecApp/Web/WebViewRoutePolicy.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <string>
#include <vector>

namespace {

class PassThroughAec final : public graf::windows::IAec3Processor {
public:
    bool process(const float*, const float* mic, float* out) noexcept override {
        for (int i = 0; i < 480; ++i) out[i] = mic[i];
        return true;
    }
};

void testPublisherTargetRegistryAndJsonCatalog() {
    using namespace graf::windows;
    auto registry = VerifiedTargetRegistry::bundled();
    // Preserves legacy exact pins while bundling universal publisher rules.
    assert(registry.targets().size() == 2);
    assert(registry.publisherRules().size() >= 25);

    const std::string validSha(64, 'a');
    const std::string validSignerSha(64, 'b');

    // Zoom match via publisher subject + exe basename.
    const auto* zoomRule = registry.findByPublisherAndExecutable(
        "CN=Zoom Video Communications, Inc., O=Zoom Video Communications, Inc., C=US",
        "Zoom.exe");
    assert(zoomRule != nullptr);
    assert(zoomRule->targetKey == "zoom");
    assert(zoomRule->displayName == "Zoom");

    // Microsoft Teams x64 match even when binary hash changed after auto-update.
    const auto* teamsRule = registry.findByPublisherAndExecutable(
        "CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US",
        "ms-teams.exe");
    assert(teamsRule != nullptr);
    assert(teamsRule->targetKey == "microsoft_teams_new");

    // Yandex Telemost (ASCII + Cyrillic publisher subjects) & Telegram match.
    assert(registry.findByPublisherAndExecutable("CN=YANDEX LLC, C=RU", "Telemost.exe")->targetKey == "yandex_telemost");
    assert(registry.findByPublisherAndExecutable("CN=ООО «ЯНДЕКС», C=RU", "Telemost.exe")->targetKey == "yandex_telemost");
    assert(registry.findByPublisherAndExecutable("CN=Telegram FZ-LLC", "Telegram.exe")->targetKey == "telegram_desktop");

    const auto zoom = registry.catalogIdentityForKey("zoom");
    const auto teams = registry.catalogIdentityForKey("microsoft_teams_new");
    assert(zoom.has_value() && zoom->targetKey == "zoom");
    assert(teams.has_value() && teams->targetKey == "microsoft_teams_new");

    // AutomaticRecordingPolicy honors saved preferences (including "never") for dynamic targets.
    std::string persistedPrefs;
    AutomaticRecordingPreferenceStore store{
        [&]() -> std::optional<std::string> { return persistedPrefs.empty() ? std::nullopt : std::optional<std::string>(persistedPrefs); },
        [&](std::string_view bytes) -> bool { persistedPrefs = std::string(bytes); return true; }
    };
    AutomaticRecordingPolicy policy(registry, store);
    assert(policy.settings().applications.size() >= 15);
    assert(policy.setAllPreferences(AutomaticRecordingPreference::never));
    assert(policy.preference(*zoom) == AutomaticRecordingPreference::never);
    assert(policy.preference(*teams) == AutomaticRecordingPreference::never);

    TargetObservation zoomObs;
    zoomObs.identity = *zoom;
    zoomObs.identity.executableFingerprint = validSha;
    zoomObs.identity.publisherFingerprint = validSignerSha;
    zoomObs.processId = 5555;
    zoomObs.processCreatedAt = 999999;
    zoomObs.signatureVerified = true;
    zoomObs.isPublisherVerified = true;
    zoomObs.hasCaptureStream = true;
    zoomObs.hasRenderStream = true;
    zoomObs.executableName = "Zoom.exe";
    zoomObs.publisherSubject = "CN=Zoom Video Communications, Inc.";
    AutomaticRecordingPrerequisites prereqs;
    prereqs.capture.microphonePermissionGranted = true;
    prereqs.capture.microphoneEndpointReady = true;
    prereqs.capture.renderEndpointReady = true;
    prereqs.capture.formatNormalizationReady = true;
    prereqs.capture.aecReady = true;
    prereqs.capture.storageWritable = true;
    prereqs.capture.aacEncoderReady = true;
    prereqs.visibleIndicatorAvailable = true;
    prereqs.oneActionStopAvailable = true;
    const auto t0 = DetectionClock::now();
    for (int sec = 0; sec <= 15; ++sec) {
        TargetDetectionSnapshot snap;
        snap.status = TargetDetectionStatus::ready;
        snap.observedAt = t0 + std::chrono::seconds(sec);
        snap.observations.push_back(zoomObs);
        const auto decision = policy.update(snap, prereqs, t0 + std::chrono::seconds(sec));
        assert(!decision.shouldStart);
        assert(decision.state != AutomaticPromptState::countdown);
    }
    // Per-app preference update for publisher-matched Zoom succeeds & persists across reload.
    assert(policy.setPreference(*zoom, AutomaticRecordingPreference::always));
    AutomaticRecordingPolicy reloaded(registry, store);
    assert(reloaded.preference(*zoom) == AutomaticRecordingPreference::always);
    assert(reloaded.preference(*teams) == AutomaticRecordingPreference::never);

    // Wrong publisher or spoofed exe must fail closed!
    assert(registry.findByPublisherAndExecutable("CN=Evil Corp", "Zoom.exe") == nullptr);
    assert(registry.findByPublisherAndExecutable("CN=Microsoft Corporation", "notepad.exe") == nullptr);

    // Prompt candidate accepts verified publisher-matched observation and rejects tampered/unverified.
    assert(WindowsTargetDetector::isPromptCandidate(zoomObs, registry));
    zoomObs.signatureVerified = false;
    assert(!WindowsTargetDetector::isPromptCandidate(zoomObs, registry));
    zoomObs.signatureVerified = true;
    zoomObs.publisherSubject = "CN=Untrusted Signer";
    assert(!WindowsTargetDetector::isPromptCandidate(zoomObs, registry));
}

void testSystemAudioOnlyReadinessAndTimeline() {
    using namespace graf::windows;
    ReadinessInputs inputs;
    inputs.microphonePermissionGranted = true;
    inputs.microphoneEndpointReady = false;
    inputs.renderEndpointReady = true;
    inputs.formatNormalizationReady = true;
    inputs.aecReady = true;
    inputs.storageWritable = true;
    inputs.aacEncoderReady = true;

    // Default strict mode blocks missing microphone.
    inputs.allowSystemAudioOnly = false;
    auto strictGate = WindowsReadinessGate::evaluate(inputs);
    assert(!strictGate.recordingReady);
    assert(strictGate.blockerCount == 1);
    assert(strictGate.blockers[0] == ReasonCode::microphoneEndpointUnavailable);

    // System-audio-only mode permits capture when no physical mic exists.
    inputs.allowSystemAudioOnly = true;
    auto relaxedGate = WindowsReadinessGate::evaluate(inputs);
    assert(relaxedGate.recordingReady);
    assert(relaxedGate.blockerCount == 0);

    // Still blocks if render or storage or AAC is missing!
    inputs.renderEndpointReady = false;
    assert(!WindowsReadinessGate::evaluate(inputs).recordingReady);
    inputs.renderEndpointReady = true;
    inputs.aacEncoderReady = false;
    assert(!WindowsReadinessGate::evaluate(inputs).recordingReady);

    // RecordingAudioTimeline in system-audio-only mode drains canonical frames
    // directly from system render batches with silent mic channel.
    PassThroughAec aec;
    RecordingAudioTimeline timeline(aec);
    timeline.beginSystemAudioOnly();
    AudioBatch renderBatch;
    renderBatch.source = AudioSource::systemRender;
    renderBatch.sampleRate = 48'000;
    renderBatch.channels = 1;
    renderBatch.routeGeneration = 1;
    renderBatch.clockDomain = 1;
    renderBatch.ptsFrames = 960;
    renderBatch.normalizedFrameOffset = 0;
    renderBatch.samples.assign(960, 0.4F);
    assert(timeline.push(std::move(renderBatch)));
    const auto frames = timeline.takeFrames();
    assert(frames.size() == 2);
    assert(frames[0].ptsFrames == 960);
    assert(frames[0].microphone[0] == 0.0F);
    assert(frames[0].system[0] > 0.39F);
    assert(timeline.healthy());
}

void testOnboardingStatePkceAndRouting() {
    using namespace graf::windows;
    // Flags round-trip
    WindowsOnboardingFlags flags;
    flags.completed = true;
    flags.deferred = false;
    flags.firstRecordingHintSeen = true;
    flags.firstCloseHintSeen = true;
    flags.allowSystemAudioOnly = true;
    flags.resumeStep = WindowsOnboardingStep::calendar;
    const auto serialized = WindowsOnboardingState::serializeFlags(flags);
    const auto parsed = WindowsOnboardingState::parseFlags(serialized);
    assert(parsed.completed == flags.completed);
    assert(parsed.deferred == flags.deferred);
    assert(parsed.firstRecordingHintSeen == flags.firstRecordingHintSeen);
    assert(parsed.firstCloseHintSeen == flags.firstCloseHintSeen);
    assert(parsed.allowSystemAudioOnly == flags.allowSystemAudioOnly);
    assert(parsed.resumeStep == flags.resumeStep);

    // RFC 7636 PKCE S256 exact vector
    const std::string verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
    const std::string expected = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM";
    assert(WindowsOnboardingState::computePkceS256Challenge(verifier) == expected);

    const auto start = WindowsOnboardingState::prepareBrowserAuth(
        "https://rec.2brain.pro", "vk", "mail_ru", "grafrec", verifier);
    assert(start.codeVerifier == verifier);
    assert(start.codeChallenge == expected);
    assert(start.browserUrl.find("provider=vk") != std::string::npos);
    assert(start.browserUrl.find("auth_provider=mail_ru") != std::string::npos);
    assert(start.browserUrl.find("challenge=" + expected) != std::string::npos);

    // Disallowed provider rejected
    const auto badStart = WindowsOnboardingState::prepareBrowserAuth(
        "https://rec.2brain.pro", "evil", "", "grafrec", verifier);
    assert(badStart.browserUrl.empty());

    // Callback URI & manual 6-digit code
    assert(WindowsOnboardingState::parseAuthCallbackCode("grafrec://auth?code=valid_code_1234567890") ==
           std::optional<std::string>("valid_code_1234567890"));
    assert(WindowsOnboardingState::parseAuthCallbackCode("grafrec-dev://auth?code=dev_token_1234567890") ==
           std::optional<std::string>("dev_token_1234567890"));
    assert(!WindowsOnboardingState::parseAuthCallbackCode("https://rec.2brain.pro/auth?code=valid_code_1234567890").has_value());
    assert(!WindowsOnboardingState::parseAuthCallbackCode("grafrec://auth?code=short").has_value());

    assert(WindowsOnboardingState::normalizeManualCode("123 456") == std::optional<std::string>("123456"));
    assert(WindowsOnboardingState::normalizeManualCode("123-456") == std::optional<std::string>("123456"));
    assert(!WindowsOnboardingState::normalizeManualCode("12345").has_value());
    assert(!WindowsOnboardingState::normalizeManualCode("12ab56").has_value());

    // WebView2 missing classification & dynamic Store display name
    const auto missingWv2 = WindowsOnboardingState::classifyWebViewFailure("environment:0x80070002");
    assert(missingWv2.isMissingWebViewRuntime);
    assert(!missingWv2.downloadUrl.empty());
    const auto genericErr = WindowsOnboardingState::classifyWebViewFailure("network_reset");
    assert(!genericErr.isMissingWebViewRuntime);

    const auto guide = WindowsOnboardingState::formatMicrophoneGuide("GRAF.REC");
    assert(guide.find("GRAF.REC") != std::string::npos);
    assert(guide.find("ё") == std::string::npos);
    assert(guide.find("Ё") == std::string::npos);
    assert(WindowsOnboardingState::parseFlags("{\"resumeStep\":3}").resumeStep == WindowsOnboardingStep::calendar);

    const auto bridgeJson = WindowsOnboardingState::readinessBridgeJson(true, true, true, "GRAF.REC");
    assert(bridgeJson.find("\"platform\":\"windows\"") != std::string::npos);
    assert(bridgeJson.find("\"permissionsReady\":true") != std::string::npos);
    assert(bridgeJson.find("\"appDisplayName\":\"GRAF.REC\"") != std::string::npos);

    // Companion placement stays inside workArea across DPI values
    for (int dpi : {96, 144, 192}) {
        const CompanionRect work{0, 0, 1920, 1080};
        const auto rect = computeCompanionPlacement(work, dpi);
        assert(rect.x >= work.x);
        assert(rect.y >= work.y);
        assert(rect.x + rect.width <= work.x + work.width);
        assert(rect.y + rect.height <= work.y + work.height);
    }

    // Route policy allows demo meeting & onboarding routes
    WebViewRoutePolicy policy("https://rec.2brain.pro");
    assert(policy.evaluate("https://rec.2brain.pro/desktop/meetings/demo").decision == RouteDecision::allow);
    assert(policy.evaluate("https://rec.2brain.pro/onboarding/demo-audio.wav").decision == RouteDecision::allow);
    assert(policy.evaluate("https://rec.2brain.pro/desktop/onboarding/state").decision == RouteDecision::allow);

    // Bridge allows onboarding_action with valid nonce
    WebViewBridge bridge("https://rec.2brain.pro");
    bridge.rotateNonce("n1");
    WebViewBridgeEnvelope env{"graf.desktop.bridge", 1, 1, "n1", "https://rec.2brain.pro",
                              BridgeDirection::webToNative, "onboarding_action",
                              R"({"action":"openPermissionSetup"})", 1};
    assert(bridge.validate(env) == BridgeValidationError::none);

    // Store-managed update detail text has no ё/Ё or forbidden internal words
    const auto storeDetail = appUpdateDetail(AppUpdateResult{AppUpdateState::unavailable, AppUpdateReason::storeManaged});
    assert(storeDetail.find(L"Microsoft Store") != std::wstring::npos);
    assert(storeDetail.find(L'ё') == std::wstring::npos && storeDetail.find(L'Ё') == std::wstring::npos);
}

void testDesktopAuthExchangeAndTargetCatalogHttpHelpers() {
    using namespace graf::windows;
    const std::string verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
    int calls = 0;
    const auto mockSend = [&](const DesktopHttpConfig&, const DesktopHttpTransport::UploadRequest& req) {
        ++calls;
        DesktopHttpTransport::UploadResponse resp;
        if (req.path == "/desktop/auth/exchange") {
            resp.status = 200;
            resp.body = R"({"session_token":"tok_abc123","cookie_name":"__Host-twobrain_rec_owner_session","expires_at":1900000000})";
            return resp;
        }
        if (req.path == "/desktop/meeting-detection/windows-targets") {
            resp.status = 200;
            resp.body = R"({"schema_version":1,"targets":[]})";
            return resp;
        }
        resp.status = 404;
        return resp;
    };

    const auto ok = DesktopHttpTransport::exchangeDesktopAuthCode(
        "https://rec.2brain.pro", "grant_code_1234567890", verifier, {}, mockSend);
    assert(ok.ok);
    assert(ok.sessionToken == "tok_abc123");
    assert(ok.expiresAtUnix == 1900000000);

    // Invalid verifier rejected before calling transport
    const int callsBefore = calls;
    const auto bad = DesktopHttpTransport::exchangeDesktopAuthCode(
        "https://rec.2brain.pro", "grant_code_1234567890", "too-short", {}, mockSend);
    assert(!bad.ok);
    assert(calls == callsBefore);

    const auto cat = DesktopHttpTransport::fetchWindowsTargetCatalog("https://rec.2brain.pro", mockSend);
    assert(cat.ok && cat.bodyJson.find("schema_version") != std::string::npos);
}

} // namespace

int main() {
    testPublisherTargetRegistryAndJsonCatalog();
    testSystemAudioOnlyReadinessAndTimeline();
    testOnboardingStatePkceAndRouting();
    testDesktopAuthExchangeAndTargetCatalogHttpHelpers();
    return 0;
}
