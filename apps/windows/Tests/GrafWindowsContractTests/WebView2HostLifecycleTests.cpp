// Regressions for the WebView2 host lifecycle (Feature 200, T080).
//
// The real control only exists in the packaged/native lane. Everything pinned
// here is the part that decides *whether* and *where* the control may be
// driven: the runtime state machine, the safe failure detail, the retry target
// and the gates a web document has to pass. Those rules must hold even when the
// browser cannot start, because that is exactly the offline case they exist for.

#ifdef NDEBUG
#undef NDEBUG
#endif

#include "../../RecApp/Web/WebView2Host.h"

#include <cassert>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

namespace graf::windows {

// Executes the production transition/generation gate with native effects held
// at explicit checkpoints. Actual XAML Close/profile/CDP are a separate lane.
struct WebView2AccountStorageFixture {
    unsigned closes = 0, recreates = 0, navigates = 0;
    bool closeFails = false, dispatchFails = false;
    std::string lastNavigatedUrl;
    std::vector<std::uint64_t> clears;
    WebView2Host host;
    static constexpr auto origin = "https://rec.2brain.pro";
    static constexpr auto url = "https://rec.2brain.pro/desktop/meetings";
    static constexpr auto user = "00000000-0000-4000-8000-000000000001";
    static constexpr auto a = "00000000-0000-4000-8000-000000000002";
    static constexpr auto b = "00000000-0000-4000-8000-000000000003";
    static constexpr auto c = "00000000-0000-4000-8000-000000000004";
    WebView2AccountStorageFixture() { install(); }
    ~WebView2AccountStorageFixture() { host.close(); }
    void install() {
        host.alive_ = std::make_shared<std::atomic_bool>(true);
        host.nativeClose_ = [this] { ++closes; if (closeFails) throw std::runtime_error("close"); };
        host.nativeNavigate_ = [this](std::string_view target) {
            ++navigates;
            lastNavigatedUrl = std::string(target);
        };
        host.nativeClearAccountStorage_ = [this](auto revision) {
            clears.push_back(revision);
            if (dispatchFails) throw std::runtime_error("dispatch");
        };
        host.nativePrepareAccountStorage_ = [this] {
            const auto close = std::exchange(host.nativeClose_, {});
            close();
            ++recreates;
            host.closeControl(true);
            install();
        };
        host.setRuntimeState(WebRuntimeState::initializing);
    }
    void account(const char* workspace, const char* token = "session", std::uint64_t generation = 1) {
        host.bindUserTimeAccount(origin, user, workspace, token, generation);
    }
    void document() {
        host.currentUrl_ = host.committedDocumentUrl_ = url;
        host.setRuntimeState(WebRuntimeState::ready);
        host.documentNonce_ = "old-document";
        host.bridge_.rotateNonce(host.documentNonce_);
    }
    bool cookie(std::string token, bool reconciled) {
        return host.reconcileAuthSessionForDocument(host.documentGeneration_, host.documentNonce_, url,
            std::move(token), reconciled);
    }
    static void run() {
        {
            WebView2AccountStorageFixture f;
            f.account(a); f.document();
            f.account(a, "renewed", 2);
            f.host.bindUserTimeAccount({}, {}, {}, {}, 3);
            f.account(a, "renewed", 3);
            assert(f.recreates == 0 && !f.host.accountStorageBlocked());
            f.document();
            assert(!f.cookie("partial", false)); // Unknown cookie read is not logout.
            assert(f.cookie("renewed", true)); // Same nonempty cookie is not logout.
            assert(f.recreates == 0);
            const auto oldAlive = f.host.alive_;
            const auto oldGeneration = f.host.documentGeneration();
            f.account(b, "renewed", 3); // Same-cookie workspace switch still needs cleanup, from native tuple proof.
            assert(!oldAlive->load() && f.host.documentGeneration() > oldGeneration);
            assert(f.host.documentNonce_.empty() && f.host.accountStorageBlocked());
            assert(f.recreates == 1 && f.closes == 1 && f.clears.empty() && f.navigates == 0);
            assert(f.host.navigate(url).decision == RouteDecision::deny);
            assert(f.host.evaluatePopupNavigation(url, 0).decision == RouteDecision::deny);
            assert(f.host.beginDocumentNavigation(url, 1, false, 0).decision == RouteDecision::deny);
            f.host.startAccountStorageClear();
            assert(f.clears.size() == 1);
            f.host.bindUserTimeAccount({}, {}, {}, {}, 4);
            f.account(b, "renewed-b", 4);
            assert(f.host.accountStorage_->requested == f.clears.front()); // Unknown/renewal cannot create cleanup generations.
            f.account(c); f.account(c); // A->B->C retains the running blank Core.
            assert(f.closes == 1 && f.recreates == 1 && f.clears.size() == 1);
            f.host.completeAccountStorageClear(f.clears.front() + 99, true);
            assert(f.clears.size() == 1 && f.navigates == 0);
            f.host.completeAccountStorageClear(f.clears.front(), true);
            assert(f.clears.size() == 2 && f.navigates == 0 && f.host.accountStorageBlocked());
            f.host.completeAccountStorageClear(f.clears.back(), true);
            assert(f.navigates == 1 && !f.host.accountStorageBlocked());
            f.host.completeAccountStorageClear(f.clears.back(), true);
            f.account(c);
            assert(f.navigates == 1 && f.recreates == 1); // No duplicate completion/first-bind loop.
        }
        for (unsigned failure = 0; failure != 5; ++failure) {
            WebView2AccountStorageFixture f;
            f.account(a); f.document();
            f.closeFails = failure == 0;
            if (failure == 1) {
                WebView2Host::PaymentPopup popup{};
                popup.cleanup = [] { throw std::runtime_error("child-close"); };
                f.host.paymentPopup_ = std::move(popup);
            }
            f.dispatchFails = failure == 2;
            f.account(b);
            f.host.startAccountStorageClear();
            if (failure == 4) f.host.handleProcessFailure(WebProcessFailure::renderExited, 1);
            if (failure >= 2) f.host.completeAccountStorageClear(f.clears.front(), failure != 3);
            assert(f.host.accountStorageBlocked() && f.host.accountStorage_->failed.load() && f.navigates == 0);
            f.account(c); f.host.startAccountStorageClear(); f.host.reload();
            assert(f.navigates == 0 && f.clears.size() <= 1); // No automatic retry after any uncertain result.
        }
        {
            WebView2AccountStorageFixture f;
            f.account(a); f.document();
            f.account(b); f.host.startAccountStorageClear();
            f.host.close();
            assert(f.closes == 1 && f.host.accountStorage_->retired.load()); // Running clear not closed by shutdown.
            f.host.completeAccountStorageClear(f.clears.front(), true);
            assert(f.navigates == 0 && f.host.accountStorageBlocked());
        }
        {
            WebView2AccountStorageFixture f;
            f.account(a); f.document();
            bool revokedInOwner = false;
            f.host.setAuthSessionHandler([&](std::string token, bool known) {
                assert(token.empty() && known);
                revokedInOwner = f.host.accountStorageBlocked() && f.host.documentNonce_.empty();
            });
            assert(!f.cookie({}, true)); // Confirmed logout revokes before calling the owner.
            assert(revokedInOwner && f.recreates == 1);
        }
        {
            WebView2AccountStorageFixture f;
            f.account(a); f.document();
            f.host.nativePrepareAccountStorage_ = {}; // Actual attach exists, but initialization/configuration is incomplete.
            f.account(b);
            assert(f.host.accountStorageBlocked() && f.host.accountStorage_->failed.load());
            assert(f.navigates == 0 && f.clears.empty()); // A missing actual-context proof cannot bypass cleanup.
        }
        {
            WebView2AccountStorageFixture f;
            f.account(a); f.document();
            const std::string logoutUrl = std::string(origin) + "/logout";
            const std::string loginUrl =
                std::string(origin) + "/login?next=%2Fdesktop%2Fsettings%2Faccount&error=account_linking_other_profile_required";
            int signedOutCalls = 0;
            f.host.setAuthSessionHandler([&](std::string token, bool known) {
                if (known) {
                    assert(token.empty());
                    ++signedOutCalls;
                }
            });
            // Ordinary /login recovery without /logout does not arm post-logout cookie reconciliation.
            assert(f.host.beginDocumentNavigation(loginUrl, 9, false, 0, "GET").decision == RouteDecision::allow);
            assert(f.host.completeDocumentNavigation(loginUrl, 9, {200, true, "text/html"}, 1) ==
                WebResponseDecision::interactiveForm);
            assert(!f.host.logoutCookieReconcilePending_);

            // POST /logout -> 303 redirect to /login?... arms post-logout cookie reconciliation and preserves exact login URL across storage clear.
            f.document();
            assert(f.host.beginDocumentNavigation(logoutUrl, 10, false, 1, "POST").decision == RouteDecision::allow);
            assert(f.host.beginDocumentNavigation(loginUrl, 10, true, 1, "GET").decision == RouteDecision::allow);
            assert(f.host.completeDocumentNavigation(loginUrl, 10, {200, true, "text/html"}, 2) ==
                WebResponseDecision::interactiveForm);
            assert(f.host.logoutCookieReconcilePending_);
            assert(f.host.runtimeState() == WebRuntimeState::authRequired);
            assert(f.host.documentNonce_.empty());
            assert(f.host.authSessionDocumentCurrent(f.host.documentGeneration(), {}, loginUrl));
            assert(!f.host.authSessionDocumentCurrent(f.host.documentGeneration(), "nonce", loginUrl));
            assert(!f.host.reconcileAuthSessionForDocument(f.host.documentGeneration(), {}, loginUrl, {}, true));
            assert(signedOutCalls == 1 && f.recreates == 1 && f.host.accountStorageBlocked());
            f.host.startAccountStorageClear();
            assert(f.clears.size() == 1);
            f.host.completeAccountStorageClear(f.clears.back(), true);
            assert(!f.host.accountStorageBlocked() && f.navigates == 1 && f.lastNavigatedUrl == loginUrl);
        }
    }
};

struct WebView2ExportRequestFixture {
    static void run() {
        WebView2Host host;
        constexpr auto origin = "https://rec.2brain.pro";
        constexpr auto url = "https://rec.2brain.pro/desktop/meetings";
        constexpr auto workspaceA = "00000000-0000-4000-8000-000000000002";
        constexpr auto workspaceB = "00000000-0000-4000-8000-000000000003";
        const auto account = [&](const char* workspace) {
            host.bindUserTimeAccount(origin, "00000000-0000-4000-8000-000000000001", workspace, "session", 1);
        };
        const auto ready = [&] {
            host.currentUrl_ = url;
            host.documentNonce_ = "document";
            host.setRuntimeState(WebRuntimeState::ready);
        };
        const auto current = [&](std::uint64_t request) {
            return host.exportRequestCurrent(request, host.documentGeneration(), "document", url);
        };
        account(workspaceA);
        ready();
        const auto a = host.beginExportRequest();
        const auto b = host.beginExportRequest();
        assert(!current(a) && current(b));
        assert(!host.exportRequestCurrent(b, host.documentGeneration(), "old-document", url));
        assert(!host.exportRequestCurrent(b, host.documentGeneration() + 1, "document", url));
        assert(!host.exportRequestCurrent(b, host.documentGeneration(), "document", "https://rec.2brain.pro/desktop/settings"));
        account(workspaceA);
        assert(current(b));
        assert(host.beginDocumentNavigation("https://invalid.test/", 3, false, 100).decision != RouteDecision::allow);
        assert(current(b)); // A rejected attempt leaves the old document ready.
        account(workspaceB);
        assert(!current(b));
        account(workspaceA);
        assert(!current(b)); // Returning to the old account cannot revive its request.
        const auto c = host.beginExportRequest();
        host.setRuntimeState(WebRuntimeState::initializing);
        ready();
        assert(!current(c)); // Even if the URL and document nonce are reused.
        const auto d = host.beginExportRequest();
        assert(current(d));
        assert(host.beginDocumentNavigation(url, 4, false, 101).decision == RouteDecision::allow);
        ready();
        assert(!current(d));
        constexpr auto blobA = "blob:https://rec.2brain.pro/00000000-0000-4000-8000-00000000000a";
        constexpr auto blobB = "blob:https://rec.2brain.pro/00000000-0000-4000-8000-00000000000b";
        assert(!host.consumeExportDownload(blobA, 200)); // No proof from a page.
        assert(!host.registerExportDownload(blobA, "https://rec.2brain.pro/desktop/settings", host.exportAuthorityRevision_, 200));
        assert(!host.registerExportDownload("blob:https://foreign.test/00000000-0000-4000-8000-00000000000a", url, host.exportAuthorityRevision_, 200));
        assert(host.registerExportDownload(blobA, url, host.exportAuthorityRevision_, 200));
        assert(!host.registerExportDownload(blobA, url, host.exportAuthorityRevision_, 201)); // No duplicate authorization.
        assert(host.beginDocumentNavigation(url, 5, false, 201).decision == RouteDecision::allow);
        ready();
        assert(host.registerExportDownload(blobB, url, host.exportAuthorityRevision_, 202));
        assert(!host.consumeExportDownload(blobA, 203)); // Late A cannot consume the proof for B.
        const auto e = host.consumeExportDownload(blobB, 203);
        assert(e && current(e));
        assert(!host.consumeExportDownload(blobB, 204)); // Consumed once.
        assert(host.registerExportDownload(blobA, url, host.exportAuthorityRevision_, 300));
        assert(!host.consumeExportDownload(blobA, 8300)); // Expired.
        const auto sentAuthority = host.exportAuthorityRevision_;
        assert(host.registerExportDownload(blobB, url, sentAuthority, 8301));
        account(workspaceB);
        assert(!host.consumeExportDownload(blobB, 8302));
        assert(!host.registerExportDownload(blobA, url, sentAuthority, 8302)); // Sent before the switch, handled after.
        assert(host.registerExportDownload(blobA, url, host.exportAuthorityRevision_, 8302));
        const std::string audio = "https://rec.2brain.pro/api/v1/cabinet/meetings/123/downloads/audio";
        const auto audioA = audio + "#graf-export=00000000-0000-4000-8000-00000000000a";
        const auto audioB = audio + "#graf-export=00000000-0000-4000-8000-00000000000b";
        assert(!host.registerExportDownload(audio, url, host.exportAuthorityRevision_, 9000));
        assert(host.registerExportDownload(audioA, url, host.exportAuthorityRevision_, 9000));
        assert(host.registerExportDownload(audioB, url, host.exportAuthorityRevision_, 9001));
        assert(!host.pendingExportDownload(audio, 9002) && !host.pendingExportDownload(audioA, 9002));
        assert(!host.consumeExportDownload(audioA, 9002)); // Same endpoint, different request.
        assert(host.pendingExportDownload(audioB, 18000)); // The server can take more than eight seconds.
        assert(host.exportResponseIsAttachment("attachment; filename=recording.wav"));
        assert(host.exportResponseIsAttachment("  ATTACHMENT \t; filename=recording.wav"));
        for (const auto disposition : {"", "inline; filename=recording.wav", "attachment-unknown", "attachment, inline"})
            assert(!host.exportResponseIsAttachment(disposition));
        const auto audioRequest = host.consumeExportDownload(audioB, 18000);
        assert(audioRequest && current(audioRequest));
        assert(!host.consumeExportDownload(audioB, 18001));
        assert(host.registerExportDownload(audioA, url, host.exportAuthorityRevision_, 18002));
        assert(!host.consumeExportDownload(audioA, 78002)); // The window eventually expires.
        host.close();
        assert(!current(e));
    }
};

} // namespace graf::windows

namespace {

using graf::windows::RouteDecision;
using graf::windows::RouteEvaluation;
using graf::windows::RouteKind;
using graf::windows::WebRuntimeState;
using graf::windows::WebView2Host;
using graf::windows::WebViewLocalRecordingRow;

constexpr const char* kTrusted = "https://rec.2brain.pro";

void testNotificationV2IsNotStoppedByRecordingV1HostGuard() {
    // The real native dispatch is behind _WIN32. Pin its wiring as well as the
    // portable parser tests; this is not a live WebView messaging test.
    const auto root = std::filesystem::path(__FILE__).parent_path().parent_path().parent_path();
    std::ifstream input(root / "RecApp/Web/WebView2Host.cpp");
    assert(input.is_open());
    const std::string text{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
    const auto begin = text.find("const auto request = payload.GetNamedObject(L\"request\")");
    const auto parse = text.find("NativeSettingsBridge::parseNotificationPayload(", begin);
    const auto recordingVersion = text.find("request.GetNamedNumber(L\"version\") != 1.0", begin);
    assert(begin != std::string::npos && parse != std::string::npos && recordingVersion != std::string::npos);
    assert(parse < recordingVersion); // recording-only v1 guard, after the notification branch
}

void testProtectedPlaybackWindowCallbackWiring() {
    // Source wiring only: actual WinUI callback/engine acceptance belongs to the native lane.
    const auto root = std::filesystem::path(__FILE__).parent_path().parent_path().parent_path();
    std::ifstream input(root / "RecApp/AppMain.cpp"); assert(input.is_open());
    const std::string text{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
    const auto begin = text.find("void showLocalPlayback(");
    const auto end = text.find("void pollLocalPlayback()", begin);
    assert(begin != std::string::npos && end != std::string::npos);
    const auto window = text.substr(begin, end - begin);
    for (const auto callback : {"playbackButton_.Click([this, generation]", "playbackSeek_.ValueChanged([this, generation]", "playbackWindow_.Closed([this, generation]", "playbackPanel_.KeyDown([this, generation]"}) {
        const auto at = window.find(callback); assert(at != std::string::npos);
        const auto guard = window.find("generation != playbackWindowGeneration_", at);
        assert(guard != std::string::npos && guard - at < 160);
    }
    assert(window.find("playbackStatus_.TextWrapping(TextWrapping::Wrap)") != std::string::npos);
    assert(window.find("TextTrimming::CharacterEllipsis") == std::string::npos);
    assert(window.find("SetLiveSetting(playbackStatus_") != std::string::npos);
    assert(window.find("scroll.VerticalScrollBarVisibility(ScrollBarVisibility::Auto)") != std::string::npos);
    assert(window.find("scroll.HorizontalScrollBarVisibility(ScrollBarVisibility::Disabled)") != std::string::npos);
    assert(window.find("scroll.BringIntoViewOnFocusChange(true)") != std::string::npos);
    assert(window.find("scroll.Content(playbackPanel_)") != std::string::npos);
    assert(window.find("playbackWindow_.Content(scroll)") != std::string::npos);
    assert(window.find("VirtualKey::Escape") != std::string::npos);
    const auto retryClick = window.find("if (state.terminal && FAILED(state.media.error))");
    assert(retryClick != std::string::npos && "protected_playback_retry_must_wait_for_actual_terminal");
    assert(window.find("pendingPlayback_ = *playbackRequest_", retryClick) != std::string::npos);
    const auto poll = text.substr(end, text.find("void handleLocalRecording(", end) - end);
    assert(poll.find("const bool retry = !pendingPlayback_ && state.terminal && FAILED(state.media.error)") != std::string::npos);
    assert(poll.find("playbackButton_.IsEnabled(usable || retry)") != std::string::npos);
    assert(poll.find("L\"Повторить\"") != std::string::npos);
    assert(poll.find("L\"Повторить открытие локальной записи\"") != std::string::npos);
    const auto dismiss = text.find("void dismissPlaybackWindow()");
    const auto invalidate = text.find("++playbackWindowGeneration_", dismiss);
    const auto close = text.find("closing.Close()", dismiss);
    assert(dismiss != std::string::npos && invalidate < close && close != std::string::npos);
    const auto handler = text.find("void handleLocalRecording(");
    assert(handler != std::string::npos && text.find("if (action == \"open\")", handler) < text.find("!capture_->localQueueComplete()", handler));
    assert(text.find("meeting-review.m4a") == std::string::npos); // No external plaintext player fallback.
}

void testAccountStorageNativeWiring() {
    // Wiring only. Portable execution above proves the shared gate; actual
    // profile/Close/session namespace/dispatcher acceptance needs WinUI runtime.
    const auto root = std::filesystem::path(__FILE__).parent_path().parent_path().parent_path();
    const auto read = [](const auto& path) {
        std::ifstream input(path); assert(input.is_open());
        return std::string{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
    };
    const auto source = read(root / "RecApp/Web/WebView2Host.cpp");
    const auto prepare = source.find("nativePrepareAccountStorage_ = [this, core]");
    const auto clear = source.find("nativeClearAccountStorage_ = [this, alive", prepare);
    const auto body = source.substr(clear, source.find("const auto responseTimer", clear) - clear);
    assert(prepare != std::string::npos && clear != std::string::npos);
    assert(source.find("close();", prepare) < source.find("recreate();", prepare));
    assert(body.find("storage->control = control") < body.find("Storage.clearDataForOrigin"));
    assert(body.find("policy_.trustedOrigin()") != std::string::npos);
    assert(body.find("CreateStringValue(L\"local_storage\")") != std::string::npos);
    assert(body.find("operation.GetResults()") < body.find("completeAccountStorageClear(revision, success)"));
    assert(body.find("storage->retired.load()") < body.find("control.Close()"));
    assert(body.find("if (dispatcher.TryEnqueue(") != std::string::npos);
    assert(body.find("storage->failed.store(true)") != std::string::npos);
    assert(source.find("if (!accountStorageBlocked())\n                core.Navigate(") != std::string::npos);
    const auto ensured = source.find("ensured.GetResults();");
    assert(ensured != std::string::npos && source.find("startAccountStorageClear();", ensured) - ensured < 160);
    assert(source.find("name == storage.name") != std::string::npos); // Empty default name participates in equality.
    assert(source.find("options.ProfileName(accountStorage_->name)") != std::string::npos);
    assert(source.find("AllDomStorage") == std::string::npos);
    const auto main = read(root / "RecApp/AppMain.cpp");
    const auto recreate = main.substr(main.find("host.setRecreateHandler("), 1100);
    assert(recreate.find("recreationEnvironment()") < recreate.find("RemoveAt(index)"));
    assert(recreate.find("webView_ = WebView2()") < recreate.find("attach(webView_, environment)"));
}

std::string lastNavigation(std::vector<RouteEvaluation>& seen) {
    assert(!seen.empty());
    return seen.back().normalizedUrl;
}

} // namespace

void testOnlyTheThreeAppearancesTheCabinetOwnsAreAccepted() {
    using graf::windows::WebView2Host;
    // The announcement decides the appearance of native windows, so it is read as
    // strictly as macOS reads it: the three values the cabinet itself sets, and
    // nothing else. An empty or unknown value must not become an appearance.
    assert(WebView2Host::isAllowedAppearance("light"));
    assert(WebView2Host::isAllowedAppearance("dark"));
    assert(WebView2Host::isAllowedAppearance("system"));
    assert(!WebView2Host::isAllowedAppearance(""));
    assert(!WebView2Host::isAllowedAppearance("Dark"));
    assert(!WebView2Host::isAllowedAppearance("high-contrast"));
    assert(!WebView2Host::isAllowedAppearance("light; rm -rf"));
}

void testTheSessionCookieIsExtendedOnlyOnTheAppsOwnTerms() {
    using graf::windows::WebView2Host;
    // The deadline the server named goes onto the cabinet's session cookie, but
    // only while that cookie still holds the token the request used and only for
    // a deadline in the future. macOS rewrites the same cookie under the same
    // three conditions.
    assert(WebView2Host::authCookieShouldBeExtended("token", "token", 2'000'000'000, 1'900'000'000));
    // A cookie that already changed belongs to another session.
    assert(!WebView2Host::authCookieShouldBeExtended("other", "token", 2'000'000'000, 1'900'000'000));
    // No token means the app is not holding the session the deadline is for.
    assert(!WebView2Host::authCookieShouldBeExtended("token", "", 2'000'000'000, 1'900'000'000));
    assert(!WebView2Host::authCookieShouldBeExtended("", "", 2'000'000'000, 1'900'000'000));
    // A deadline that has passed would shorten a session the server extended.
    assert(!WebView2Host::authCookieShouldBeExtended("token", "token", 1'800'000'000, 1'900'000'000));
    assert(!WebView2Host::authCookieShouldBeExtended("token", "token", 1'900'000'000, 1'900'000'000));
}

void testDocumentResponseLatch() {
    using namespace graf::windows;
    const auto url = std::string(kTrusted) + "/desktop/meetings/123";
    for (const bool responseFirst : {false, true}) {
        for (const bool reselect : {false, true}) {
            WebView2Host host;
            int logouts = 0;
            host.setAuthSessionHandler([&](std::string, bool currentCookieRead) { assert(!currentCookieRead); ++logouts; });
            (void)host.beginDocumentNavigation(url, 1, false, 0, "");
            // Request tagging has no dependency on early browser headers.
            const auto tag = host.documentRequestTag(url);
            assert(!tag.empty());
            assert(host.documentRequestTag("https://bank.test/3ds").empty());
            const WebDocumentResponse metadata{200, true, "text/html", reselect ? "reselect-space" : ""};
            const auto response = [&] {
                assert(host.observeDocumentResponseHeaders(url, tag, "document", "GET", metadata));
            };
            if (responseFirst) response();
            assert(host.tryFinishDocumentNavigation(1) == WebResponseDecision::ignore);
            assert(host.observeDocumentCompletion(url, 1, 200, true, false, 2));
            if (!responseFirst) {
                assert(host.tryFinishDocumentNavigation(3) == WebResponseDecision::ignore);
                assert(host.runtimeState() == WebRuntimeState::initializing && logouts == 0);
                response();
            }
            assert(host.tryFinishDocumentNavigation(4) ==
                (reselect ? WebResponseDecision::workspaceReselection : WebResponseDecision::cabinet));
            assert(logouts == (reselect ? 1 : 0));
            assert(host.tryFinishDocumentNavigation(5) == WebResponseDecision::ignore);
            assert(!host.observeDocumentResponseHeaders(url, tag, "document", "GET", metadata));
        }
    }
    {
        WebView2Host host;
        (void)host.beginDocumentNavigation(url, 1, false, 0, "");
        const auto oldTag = host.documentRequestTag(url);
        assert(host.observeDocumentCompletion(url, 1, 200, true, false, 1));
        (void)host.beginDocumentNavigation(url, 2, false, 2, "");
        const auto tag = host.documentRequestTag(url);
        assert(tag != oldTag);
        assert(!host.observeDocumentCompletion(url, 1, 200, true, false, 3));
        assert(!host.observeDocumentResponseHeaders(url, oldTag, "document", "GET", {200, true, "", "reselect-space"}));
        for (const auto dest : {"iframe", "frame", "empty", ""})
            assert(!host.observeDocumentResponseHeaders(url, tag, dest, "GET", {200}));
        for (const auto& badTag : {std::string{}, oldTag, tag + "x", "-" + tag})
            assert(!host.observeDocumentResponseHeaders(url, badTag, "document", "GET", {200}));
        assert(!host.observeDocumentResponseHeaders(url + "/other", tag, "document", "GET", {200}));
        assert(host.tryFinishDocumentNavigation(6000) == WebResponseDecision::ignore); // No old timer ownership.
        assert(host.observeDocumentCompletion(url, 2, 200, true, false, 6001));
        assert(!host.observeDocumentCompletion(url, 2, 200, true, false, 10999)); // Cannot slide the deadline.
        assert(host.tryFinishDocumentNavigation(11000) == WebResponseDecision::ignore);
        assert(host.tryFinishDocumentNavigation(11001) == WebResponseDecision::unavailable);
        assert(host.failureDetail().find("response-metadata-timeout") == 0);
        assert(!host.observeDocumentResponseHeaders(url, tag, "document", "GET", {200}));
        assert(host.tryFinishDocumentNavigation(11002) == WebResponseDecision::ignore);
    }
    {
        WebView2Host host;
        (void)host.beginDocumentNavigation(url, 7, false, 0, "");
        const auto oldTag = host.documentRequestTag(url);
        // Redirects retain NavigationId but must not retain the response tag.
        (void)host.beginDocumentNavigation(url, 7, true, 1, "");
        const auto tag = host.documentRequestTag(url);
        assert(tag != oldTag);
        assert(!host.observeDocumentResponseHeaders(url, oldTag, "document", "GET", {200}));
        assert(host.observeDocumentCompletion(url, 7, 200, true, false, 2));
        assert(host.observeDocumentResponseHeaders(url, tag, "document", "GET", {200}));
        assert(host.tryFinishDocumentNavigation(5002) == WebResponseDecision::unavailable); // A late callback cannot beat timeout.
        (void)host.beginDocumentNavigation(url, 8, false, 5003, "");
        assert(host.observeDocumentCompletion(std::string(kTrusted) + "/billing", 8, 200, true, false, 5004));
        assert(host.tryFinishDocumentNavigation(5004) == WebResponseDecision::blocked);
    }
    {
        WebView2Host host;
        const auto login = std::string(kTrusted) + "/login/email/verify";
        (void)host.beginDocumentNavigation(login, 1, false, 0, "");
        const auto tag = host.documentRequestTag(login);
        assert(host.observeDocumentCompletion(login, 1, 400, false, true, 1));
        assert(host.tryFinishDocumentNavigation(2) == WebResponseDecision::ignore);
        assert(host.observeDocumentResponseHeaders(login, tag, "document", "POST", {400, true, "text/html"}));
        assert(host.tryFinishDocumentNavigation(3) == WebResponseDecision::interactiveForm);
        (void)host.beginDocumentNavigation(url, 2, false, 4, "");
        assert(host.observeDocumentCompletion(url, 2, 0, false, false, 5));
        assert(host.tryFinishDocumentNavigation(5) == WebResponseDecision::unavailable); // TLS/network needs no metadata wait.
        (void)host.beginDocumentNavigation(url, 3, false, 6, "");
        assert(host.observeDocumentCompletion(url, 3, 200, true, false, 7));
        host.close();
        assert(host.tryFinishDocumentNavigation(6000) == WebResponseDecision::ignore);
    }
}

void testPublicDocumentLifecycleWithoutNativeAuthority() {
    using namespace graf::windows;
    const auto root = std::string(kTrusted) + "/api/v1/cabinet/public-shares/" + std::string(32, 'a');
    const std::string scope = "workspace_id=11111111-1111-4111-8111-111111111111";
    const auto reader = root + "?" + scope + "#recording?position_ms=42";
    const auto media = root + "/playback?" + scope + "&media_version=0123456789abcdef01234567";
    const auto continuation = root + "/continue?" + scope + "&action=sign-in&tab=recording&position_ms=42";
    const auto returnFromLogin = std::string(kTrusted) + "/shared-meeting/continue";

    // Network request URLs omit the fragment retained by document completion.
    // A media resource cannot become a public document even if a server labels
    // it HTML. A reader needs actual HTML and a correlated GET, not just 200.
    for (const auto& target : {reader, media}) {
        for (const auto mime : {"", "application/json", "audio/mp4", "text/plain", "text/html"}) {
            if (target == reader && std::string_view(mime) == "text/html") continue;
            WebView2Host host;
            (void)host.beginDocumentNavigation(target, 1, false, 0, "GET");
            const auto request = target.substr(0, target.find('#'));
            const auto tag = host.documentRequestTag(request);
            assert(!tag.empty());
            assert(host.observeDocumentResponseHeaders(request, tag, "document", "GET", {200, true, mime}));
            assert(host.observeDocumentCompletion(target, 1, 200, true, false, 1));
            (void)host.tryFinishDocumentNavigation(2);
            assert(host.runtimeState() != WebRuntimeState::unprivileged);
            assert(host.runtimeState() != WebRuntimeState::ready);
            assert(!host.routePolicy().allowsNativeBridge(target));
        }
    }
    {
        WebView2Host host;
        (void)host.beginDocumentNavigation(reader, 1, false, 0, "POST");
        const auto request = reader.substr(0, reader.find('#'));
        const auto tag = host.documentRequestTag(request);
        assert(host.observeDocumentResponseHeaders(request, tag, "document", "POST", {200, true, "text/html"}));
        assert(host.observeDocumentCompletion(reader, 1, 200, true, false, 1));
        (void)host.tryFinishDocumentNavigation(2);
        assert(host.runtimeState() != WebRuntimeState::unprivileged);
        assert(host.runtimeState() != WebRuntimeState::ready);
    }

    for (const auto& target : {reader, continuation, returnFromLogin}) {
        const auto request = target.substr(0, target.find('#'));
        for (const bool responseFirst : {false, true}) {
            WebView2Host host;
            // Known local IDs and row flags must not grant a public document
            // actions. No private state, nonce or browser events are fabricated.
            WebViewLocalRecordingRow row;
            row.id = "generated-local-recording";
            row.canOpen = row.canSend = row.canDelete = true;
            host.setLocalRecordings({row});
            const auto first = host.beginDocumentNavigation(target, 1, false, 0, "GET");
            assert(first.decision == RouteDecision::allow && first.kind == RouteKind::publicReader);
            const auto oldTag = host.documentRequestTag(request);
            (void)host.beginDocumentNavigation(target, 2, false, 1, "GET");
            const auto tag = host.documentRequestTag(request);
            assert(!oldTag.empty() && !tag.empty() && oldTag != tag);
            assert(host.runtimeState() == WebRuntimeState::initializing);
            assert(!host.observeDocumentCompletion(target, 1, 200, true, false, 2));
            const WebDocumentResponse html{200, true, "text/html; charset=utf-8"};
            assert(!host.observeDocumentResponseHeaders(request, oldTag, "document", "GET", html));
            assert(!host.observeDocumentResponseHeaders(request, tag, "iframe", "GET", html));
            assert(!host.observeDocumentResponseHeaders(request, tag, "video", "GET", html));
            assert(!host.observeDocumentResponseHeaders(media, tag, "document", "GET", html));
            assert(!host.observeDocumentResponseHeaders(request, tag + "x", "document", "GET", html));
            const auto response = [&] {
                assert(host.observeDocumentResponseHeaders(request, tag, "document", "GET", html));
            };
            if (responseFirst) response();
            assert(host.tryFinishDocumentNavigation(3) == WebResponseDecision::ignore);
            assert(host.observeDocumentCompletion(target, 2, 200, true, false, 4));
            if (!responseFirst) {
                assert(host.tryFinishDocumentNavigation(5) == WebResponseDecision::ignore);
                assert(host.runtimeState() == WebRuntimeState::initializing);
                response();
            }
            assert(host.tryFinishDocumentNavigation(6) == WebResponseDecision::cabinet);
            assert(host.runtimeState() == WebRuntimeState::unprivileged &&
                "T121_public_HTML_must_display_without_native_authority");
            assert(host.currentUrl() == target && host.failureDetail().empty());
            assert(!host.routePolicy().allowsNativeBridge(target));
            assert(!host.genericHostObjectsAllowed());
            for (const auto action : {"open", "send", "delete"})
                assert(!host.localRecordingActionAllowed(action, row.id));
            assert(!host.localPlaybackDocumentCurrent(host.documentGeneration(), "old-document-nonce"));
            assert(!host.canGoBack() && !host.canGoForward()); // No new SafeHistory permission.
            assert(host.tryFinishDocumentNavigation(7) == WebResponseDecision::ignore);
            assert(!host.observeDocumentResponseHeaders(request, tag, "document", "GET", html));
            host.close();
            assert(host.tryFinishDocumentNavigation(8) == WebResponseDecision::ignore);
        }
    }
}

void testPublicDisplayHandlerCannotReactivateReplacedDocument() {
    using namespace graf::windows;
    const auto request = std::string(kTrusted) + "/api/v1/cabinet/public-shares/" + std::string(32, 'a') +
        "?workspace_id=11111111-1111-4111-8111-111111111111";
    for (const bool closing : {false, true}) {
        WebView2Host host;
        host.setRuntimeHandler([&](WebRuntimeState state) {
            if (state != WebRuntimeState::unprivileged) return;
            if (closing) host.close();
            else (void)host.beginDocumentNavigation(request + "#outcomes", 2, false, 3, "GET");
        });
        (void)host.beginDocumentNavigation(request, 1, false, 0, "GET");
        const auto tag = host.documentRequestTag(request);
        assert(host.observeDocumentResponseHeaders(request, tag, "document", "GET", {200, true, "text/html"}));
        assert(host.observeDocumentCompletion(request, 1, 200, true, false, 1));
        assert(host.tryFinishDocumentNavigation(2) == WebResponseDecision::ignore);
        assert(host.runtimeState() == (closing ? WebRuntimeState::closed : WebRuntimeState::initializing));
        assert(!host.observeDocumentResponseHeaders(request, tag, "document", "GET", {200, true, "text/html"}));
    }
}

void testSharedReaderRecoveryKeepsContextWithoutPublicAttribution() {
    using namespace graf::windows;
    const auto root = std::string(kTrusted) + "/api/v1/cabinet/public-shares/" + std::string(32, 'a');
    const std::string query = "workspace_id=11111111-1111-4111-8111-111111111111&media_version=0123456789abcdef01234567";
    const auto reader = root + "?" + query + "#recording?position_ms=42";
    WebView2Host host;
    unsigned decorators = 0, unknownReads = 0;
    host.setSignInUrlBuilder([&](std::string_view plain) { ++decorators; return std::string(plain) + "&source=synthetic"; });
    host.setAuthSessionHandler([&](std::string token, bool currentCookieRead) {
        assert(token.empty() && !currentCookieRead); ++unknownReads;
    });
    assert(host.navigate(reader).decision == RouteDecision::allow);
    assert(host.safeRecoveryUrl() == reader && "T121_policy_shared_recovery_must_preserve_query_and_fragment");
    assert(host.recoveryUrl() == reader);
    (void)host.beginDocumentNavigation(reader, 1, false, 0, "GET");
    const auto request = reader.substr(0, reader.find('#'));
    assert(host.observeDocumentResponseHeaders(request, host.documentRequestTag(request), "document", "GET", {401, true, "text/html"}));
    assert(host.observeDocumentCompletion(reader, 1, 401, false, true, 1));
    assert(host.tryFinishDocumentNavigation(2) == WebResponseDecision::expiredSession);
    assert(unknownReads == 1 && host.runtimeState() == WebRuntimeState::authRequired);
    const auto signIn = host.signInUrl();
    assert(signIn == host.routePolicy().recoveryUrl(WebResponseDecision::expiredSession, reader));
    assert(signIn.substr(0, root.size() + 10) == root + "/continue?");
    assert(signIn.find("workspace_id=11111111-1111-4111-8111-111111111111") != std::string::npos);
    assert(signIn.find("media_version=0123456789abcdef01234567") != std::string::npos);
    assert(signIn.find("action=sign-in") != std::string::npos);
    assert(signIn.find("tab=recording") != std::string::npos && signIn.find("position_ms=42") != std::string::npos);
    assert(host.recoveryUrl() == signIn && decorators == 0);
    assert(!host.routePolicy().allowsNativeBridge(signIn));

    const auto addressed = std::string(kTrusted) + "/shared-meetings/22222222-2222-4222-8222-222222222222?" + query + "#recording?position_ms=42";
    WebView2Host own;
    unsigned ownDecorators = 0;
    own.setSignInUrlBuilder([&](std::string_view plain) { ++ownDecorators; return std::string(plain) + "&source=synthetic"; });
    assert(own.navigate(addressed).decision == RouteDecision::allow);
    assert(own.safeRecoveryUrl() == addressed && own.recoveryUrl() == addressed);
    const auto expected = std::string(kTrusted) + "/login?next=%2Fshared-meetings%2F22222222-2222-4222-8222-222222222222"
        "%3Fworkspace_id%3D11111111-1111-4111-8111-111111111111%26media_version%3D0123456789abcdef01234567%23recording%3Fposition_ms%3D42";
    assert(own.signInUrl() == expected + "&source=synthetic" && ownDecorators == 1);

    // A ready HTTPS reader can still carry a legacy, unversioned fragment.
    const auto workspace = query.substr(0, query.find('&'));
    const auto publicTab = root + "?" + workspace + "#recording";
    const auto addressTab = std::string(kTrusted) +
        "/shared-meetings/22222222-2222-4222-8222-222222222222?" + workspace + "#recording";
    for (const auto& tab : {publicTab, addressTab}) {
        WebView2Host incoming;
        assert(incoming.navigate(tab + "?position_ms=0").decision == RouteDecision::allow);
        assert(incoming.safeRecoveryUrl() == tab && incoming.recoveryUrl() == tab);
        incoming.handleProcessFailure(WebProcessFailure::renderExited, 1); // Before any NavigationStarting.
        std::string replay;
        incoming.setNavigationHandler([&](const RouteEvaluation& result) { replay = result.normalizedUrl; });
        incoming.reload();
        assert(replay == tab && "T121 early retry must use the canonical reader URL");
        const auto retrySignIn = incoming.signInUrl();
        if (tab == publicTab)
            assert(retrySignIn == root + "/continue?" + workspace + "&action=sign-in&tab=recording");
        else
            assert(retrySignIn == std::string(kTrusted) + "/login?next=%2Fshared-meetings%2F22222222-2222-4222-8222-222222222222"
                "%3Fworkspace_id%3D11111111-1111-4111-8111-111111111111%23recording");
    }
}

void testHttpErrorDocumentGate() {
    using namespace graf::windows;
    const auto login = std::string(kTrusted) + "/login";
    const auto email = std::string(kTrusted) + "/desktop/settings/account/email-link/start";
    for (const bool headersFirst : {false, true}) {
        for (const int status : {400, 429, 503}) {
            for (const auto& target : {login, email}) {
                WebView2Host host;
                (void)host.beginDocumentNavigation(target, 1, false, 0, "");
                const auto tag = host.documentRequestTag(target);
                if (headersFirst)
                    assert(host.observeDocumentResponseHeaders(target, tag, "document", "POST", {status, true, "text/html"}));
                assert(host.observeDocumentCompletion(target, 1, status, false, true, 1));
                if (!headersFirst) {
                    assert(host.tryFinishDocumentNavigation(2) == WebResponseDecision::ignore);
                    assert(!host.observeDocumentResponseHeaders(target, tag, "iframe", "POST", {status, true, "text/html"}));
                    assert(host.observeDocumentResponseHeaders(target, tag, "document", "POST", {status, true, "text/html"}));
                }
                assert(host.tryFinishDocumentNavigation(3) == WebResponseDecision::interactiveForm);
                assert(host.runtimeState() != WebRuntimeState::ready);
            }
        }
    }
    for (const int status : {0, 200, 400, 503}) {
        WebView2Host host;
        (void)host.beginDocumentNavigation(login, 1, false, 0, "");
        assert(host.observeDocumentResponseHeaders(login, host.documentRequestTag(login), "document", "GET", {status, true, "text/html"}));
        // A known transport/cancellation error cannot become a form solely
        // because response headers or an HTTP error status were observed.
        assert(host.observeDocumentCompletion(login, 1, status, false, false, 1));
        assert(host.tryFinishDocumentNavigation(2) == WebResponseDecision::unavailable);
    }
    WebView2Host missing;
    (void)missing.beginDocumentNavigation(login, 1, false, 0, "");
    assert(missing.observeDocumentCompletion(login, 1, 400, false, true, 1));
    assert(missing.tryFinishDocumentNavigation(2) == WebResponseDecision::ignore);
    assert(missing.tryFinishDocumentNavigation(5001) == WebResponseDecision::unavailable);
}

void testAuthRecoveryPresentation() {
    using namespace graf::windows;
    for (const bool reselect : {false, true}) {
        WebView2Host host;
        const auto page = std::string(kTrusted) + "/billing/checkout?source=synthetic#details";
        assert(host.pendingAuthRecovery() == WebResponseDecision::ignore);
        int cleared = 0;
        host.setAuthSessionHandler([&](std::string value, bool currentCookieRead) { assert(value.empty() && !currentCookieRead); ++cleared; });
        (void)host.beginDocumentNavigation(page, 1, false, 0, "GET");
        const auto reason = reselect ? WebResponseDecision::workspaceReselection : WebResponseDecision::expiredSession;
        assert(host.completeDocumentNavigation(page, 1,
            {reselect ? 503 : 401, true, "text/html", reselect ? "reselect-space" : ""}, 1) == reason);
        assert(cleared == 1 && host.pendingAuthRecovery() == reason);
        assert(host.runtimeState() == WebRuntimeState::authRequired);
        assert(host.currentUrl() == page);
        const auto target = host.recoveryUrl();
        assert(target == std::string(kTrusted) + "/login?next=%2Fbilling%2Fcheckout");
        // The native button chooses the validated GET target, not reload of the failed action.
        assert(host.navigate(target).decision == RouteDecision::allow);
        (void)host.beginDocumentNavigation(target, 2, false, 2, "GET");
        assert(host.pendingAuthRecovery() == WebResponseDecision::ignore);
        assert(host.completeDocumentNavigation(target, 2, {429, true, "text/html"}, 3) == WebResponseDecision::interactiveForm);
        assert(host.runtimeState() == WebRuntimeState::authRequired);
        assert(host.pendingAuthRecovery() == WebResponseDecision::ignore); // Do not cover the working form.
        assert(cleared == 1);
        host.close();
        assert(host.pendingAuthRecovery() == WebResponseDecision::ignore);
    }
}

void testProcessFailureRecovery() {
    using namespace graf::windows;
    const auto url = std::string(kTrusted) + "/desktop/meetings";
    for (const auto state : {WebRuntimeState::ready, WebRuntimeState::initializing,
                            WebRuntimeState::authRequired, WebRuntimeState::unprivileged}) {
        WebView2Host host;
        host.setRuntimeState(state);
        int changes = 0;
        host.setRuntimeHandler([&](auto) { ++changes; });
        host.handleProcessFailure(WebProcessFailure::automaticallyRecoverable, 123);
        assert(host.runtimeState() == state && changes == 0);
        assert(host.failureDetail().empty());
    }
    // A GPU restart during navigation must not discard the real response latch.
    {
        WebView2Host host;
        (void)host.beginDocumentNavigation(url, 1, false, 0, "");
        const auto tag = host.documentRequestTag(url);
        host.handleProcessFailure(WebProcessFailure::automaticallyRecoverable, 0);
        assert(host.observeDocumentCompletion(url, 1, 200, true, false, 1));
        assert(host.observeDocumentResponseHeaders(url, tag, "document", "GET", {200}));
        assert(host.tryFinishDocumentNavigation(2) == WebResponseDecision::cabinet);
    }
    for (const auto failure : {WebProcessFailure::browserExited, WebProcessFailure::renderExited,
                              WebProcessFailure::renderUnresponsive, WebProcessFailure::frameRenderExited}) {
        WebView2Host host;
        (void)host.beginDocumentNavigation(url, 1, false, 0, "");
        const auto tag = host.documentRequestTag(url);
        int recreations = 0;
        host.setRecreateHandler([&] { ++recreations; });
        host.handleProcessFailure(failure, static_cast<std::int32_t>(0xC0000005u));
        assert(host.runtimeState() == WebRuntimeState::unavailable);
        assert(host.failureDetail().find("0xC0000005") != std::string::npos);
        assert(!host.observeDocumentResponseHeaders(url, tag, "document", "GET", {200}));
        assert(!host.observeDocumentCompletion(url, 1, 200, true, false, 1));
        host.reload();
        assert(recreations == (failure == WebProcessFailure::browserExited ? 1 : 0));
        host.close();
        host.handleProcessFailure(failure, 0);
        assert(host.runtimeState() == WebRuntimeState::closed);
    }
}

void testPaymentPopupAdmissionAndLifetime() {
    using namespace graf::windows;
    const std::string billing = std::string(kTrusted) + "/billing";
    const auto loadBilling = [&](WebView2Host& host) {
        assert(host.beginDocumentNavigation(billing, 1, false, 0).decision == RouteDecision::allow);
        assert(host.completeDocumentNavigation(billing, 1, {200}, 1) == WebResponseDecision::cabinet);
        host.setRuntimeState(WebRuntimeState::ready);
    };
    for (const auto target : {"https://api.yookassa.ru/confirm", "https://rec.2brain.pro/billing/checkout/start"}) {
        WebView2Host host;
        loadBilling(host);
        WebView2Host::PopupSource source{host.documentGeneration(), 7, 7, true};
        int cleanups = 0;
        assert(host.beginPaymentPopup(target, source, 100, [&] { ++cleanups; }));
        assert(host.runtimeState() == WebRuntimeState::unprivileged);
        assert(host.canGoBack());
        assert(!host.canGoForward());
        assert(!host.localRecordingActionAllowed("send", "any"));
        assert(!host.beginPaymentPopup(target, source, 101, [] {})); // one owned child
        assert(host.handOffPaymentPopup(source, 102));
        assert(!host.handOffPaymentPopup(source, 103)); // no repeated NewWindow assignment
        assert(host.evaluatePaymentPopupDocument(target, 104).decision == RouteDecision::allow);
        assert(host.evaluatePaymentPopupDocument("https://api.yookassa.ru/confirm", 105).decision == RouteDecision::allow);
        assert(host.evaluatePaymentPopupDocument("https://bank.test/3ds", 106).decision == RouteDecision::allow);
        assert(host.paymentNavigationAllowedAt(106));
        assert(host.evaluatePaymentPopupDocument(billing, 107).decision == RouteDecision::allow);
        assert(!host.paymentNavigationAllowedAt(107)); // return ends external authority before load
        assert(host.evaluatePaymentPopupDocument("https://bank.test/again", 108).decision == RouteDecision::deny);
        host.cancelPaymentPopup();
        host.close();
        assert(cleanups == 1);
    }
    // URL equality cannot prove a main-frame source, even for a same-origin iframe.
    for (int invalid = 0; invalid != 5; ++invalid) {
        WebView2Host host;
        loadBilling(host);
        WebView2Host::PopupSource proof{host.documentGeneration(), 7, 7, true};
        if (invalid == 0) proof.isMainFrame = false;
        if (invalid == 1) proof.frameId = 0;
        if (invalid == 2) proof.coreFrameId = 0;
        if (invalid == 3) proof.frameId = 8;
        if (invalid == 4) ++proof.documentGeneration;
        assert(!host.beginPaymentPopup("https://yookassa.ru/pay", proof, 100, [] {}));
        assert(host.runtimeState() == WebRuntimeState::ready);
    }
    for (const auto url : {"about:blank", "https://bank.test/first", "https://yookassa.ru.evil.test/pay",
             "http://yookassa.ru/pay", "https://user@yookassa.ru/pay", "file:///checkout"}) {
        WebView2Host host;
        loadBilling(host);
        assert(!host.beginPaymentPopup(url, {host.documentGeneration(), 7, 7, true}, 100, [] {}));
    }
    for (int interruption = 0; interruption != 6; ++interruption) {
        WebView2Host host;
        loadBilling(host);
        const WebView2Host::PopupSource proof{host.documentGeneration(), 7, 7, true};
        int cleanups = 0;
        assert(host.beginPaymentPopup("https://yookassa.ru/pay", proof, 100, [&] { ++cleanups; }));
        if (interruption == 0) (void)host.beginDocumentNavigation(billing, 2, false, 101);
        if (interruption == 1) host.close();
        if (interruption == 2) host.handleProcessFailure(WebProcessFailure::renderExited, 0);
        if (interruption == 3) host.setRuntimeState(WebRuntimeState::authRequired);
        if (interruption == 4) assert(!host.handOffPaymentPopup(proof, 900100));
        if (interruption == 5) assert(!host.handOffPaymentPopup({proof.documentGeneration, 8, 8, true}, 101));
        if (interruption >= 4) {
            assert(host.runtimeState() == WebRuntimeState::unavailable);
            assert(host.failureDetail().find("payment-popup-binding") == 0);
            assert(!host.localRecordingActionAllowed("send", "any"));
        }
        assert(!host.handOffPaymentPopup(proof, 102));
        host.cancelPaymentPopup();
        assert(cleanups == 1);
        assert(!host.paymentNavigationAllowedAt(102));
    }
    {
        WebView2Host host;
        loadBilling(host);
        const WebView2Host::PopupSource old{host.documentGeneration(), 7, 7, true};
        assert(host.beginPaymentPopup("https://yookassa.ru/pay", old, 100, [] {}));
        (void)host.beginDocumentNavigation(billing, 2, false, 101);
        assert(host.completeDocumentNavigation(billing, 2, {200}, 102) == WebResponseDecision::cabinet);
        host.setRuntimeState(WebRuntimeState::ready);
        const WebView2Host::PopupSource current{host.documentGeneration(), 9, 9, true};
        int currentCleanups = 0;
        assert(host.beginPaymentPopup("https://yookassa.ru/pay", current, 103, [&] { ++currentCleanups; }));
        assert(!host.handOffPaymentPopup(old, 104));
        assert(currentCleanups == 0 && host.failureDetail().empty());
        assert(host.handOffPaymentPopup(current, 105));
        assert(!host.localRecordingActionAllowed("send", "any"));
        host.close();
        assert(currentCleanups == 1);
    }
    for (const bool reload : {false, true}) {
        WebView2Host host;
        loadBilling(host);
        int cleanups = 0;
        std::vector<RouteEvaluation> navigations;
        host.setNavigationHandler([&](RouteEvaluation route) { navigations.push_back(std::move(route)); });
        assert(host.beginPaymentPopup("https://yookassa.ru/pay", {host.documentGeneration(), 7, 7, true}, 100, [&] { ++cleanups; }));
        host.forward();
        assert(navigations.empty());
        if (reload) host.reload(); else host.back();
        assert(cleanups == 1 && navigations.size() == 1);
        assert(navigations.front().normalizedUrl == billing);
    }
    {
        WebView2Host host;
        loadBilling(host);
        const WebView2Host::PopupSource proof{host.documentGeneration(), 7, 7, true};
        int cleanups = 0;
        assert(host.beginPaymentPopup("https://rec.2brain.pro/billing/checkout/start", proof, 100, [&] { ++cleanups; }));
        assert(host.handOffPaymentPopup(proof, 101));
        // Same-origin checkout is not a licence for a first arbitrary bank hop.
        assert(host.evaluatePaymentPopupDocument("https://bank.test/first", 102).decision == RouteDecision::deny);
        assert(cleanups == 1);
        assert(!host.paymentNavigationAllowedAt(102));
    }
}

void testNestedPaymentPopupKeepsOriginalDeadline() {
    using namespace graf::windows;
    WebView2Host host;
    const auto billing = std::string(kTrusted) + "/billing";
    (void)host.beginDocumentNavigation(billing, 1, false, 0);
    (void)host.completeDocumentNavigation(billing, 1, {200}, 1);
    host.setRuntimeState(WebRuntimeState::ready);
    const auto generation = host.documentGeneration();
    int parentCleanup = 0, childCleanup = 0;
    assert(host.beginPaymentPopup("https://yookassa.ru/pay", {generation, 7, 7, true}, 100, [&] { ++parentCleanup; }));
    assert(host.handOffPaymentPopup({generation, 7, 7, true}, 101));
    assert(host.paymentPopupChildCurrent(generation, 1, 101));
    assert(!host.bindPaymentPopupFrame(0, generation, 1, 101));
    assert(!host.bindPaymentPopupFrame(11, generation + 1, 1, 101));
    assert(host.bindPaymentPopupFrame(11, generation, 1, 101));
    assert(host.evaluatePaymentPopupDocument("https://yookassa.ru/pay", 102).decision == RouteDecision::allow);
    assert(!host.beginPaymentPopup("https://bank.test/3ds", {generation, 7, 7, true}, 200, [] {}));
    assert(!host.beginPaymentPopup("https://bank.test/3ds", {generation, 12, 11, false}, 200, [] {}));
    assert(host.beginPaymentPopup("https://bank.test/3ds", {generation, 11, 11, true}, 900098, [&] { ++childCleanup; }));
    assert(host.handOffPaymentPopup({generation, 11, 11, true}, 900099));
    assert(!host.paymentPopupChildCurrent(generation, 1, 900099));
    assert(!host.bindPaymentPopupFrame(11, generation, 1, 900099));
    assert(host.paymentPopupChildCurrent(generation, 2, 900099));
    // Replacing the active child revokes the previous opener immediately, even
    // before the new child's first ContentLoading supplies a positive frame ID.
    assert(!host.beginPaymentPopup("https://bank.test/stale", {generation, 11, 11, true}, 900099, [] {}));
    assert(host.bindPaymentPopupFrame(17, generation, 2, 900099));
    assert(!host.bindPaymentPopupFrame(11, generation, 1, 900099));
    assert(host.paymentPopupLiveAt(900099));
    assert(!host.paymentPopupLiveAt(900100));
    assert(host.evaluatePaymentPopupDocument("https://bank.test/next", 900100).decision == RouteDecision::deny);
    assert(parentCleanup == 1 && childCleanup == 1);
    host.close();
    assert(!host.bindPaymentPopupFrame(17, generation, 2, 900099));
    assert(parentCleanup == 1 && childCleanup == 1);
}

void testLatePopupReturnKeepsParentDeadline() {
    using namespace graf::windows;
    WebView2Host host;
    const auto billing = std::string(kTrusted) + "/billing";
    const std::string provider = "https://yookassa.ru/pay";
    (void)host.beginDocumentNavigation(billing, 1, false, 0);
    assert(host.completeDocumentNavigation(billing, 1, {200}, 1) == WebResponseDecision::cabinet);
    host.setRuntimeState(WebRuntimeState::ready);
    assert(host.beginDocumentNavigation(provider, 2, false, 100).decision == RouteDecision::allow);
    assert(host.completeDocumentNavigation(provider, 2, {200}, 101) == WebResponseDecision::externalDocument);
    const WebView2Host::PopupSource source{host.documentGeneration(), 7, 7, true};
    int cleanups = 0;
    assert(host.beginPaymentPopup("https://bank.test/3ds", source, 899000, [&] { ++cleanups; }));
    assert(host.handOffPaymentPopup(source, 899001));
    assert(host.bindPaymentPopupFrame(11, source.documentGeneration, 1, 899002));
    assert(host.evaluatePaymentPopupDocument(billing, 899999).decision == RouteDecision::allow);
    assert(!host.paymentNavigationAllowedAt(899999)); // Return stopped external authority.
    assert(host.paymentPopupLiveAt(899999));
    assert(!host.paymentPopupLiveAt(900100)); // But must not reset the parent's clock.
    assert(host.evaluatePaymentPopupDocument(billing, 900100).decision == RouteDecision::deny);
    assert(cleanups == 1);
    host.close();
    assert(cleanups == 1);
}

int main() {
    graf::windows::WebView2AccountStorageFixture::run();
    graf::windows::WebView2ExportRequestFixture::run();
    testLatePopupReturnKeepsParentDeadline();
    testNestedPaymentPopupKeepsOriginalDeadline();
    testPaymentPopupAdmissionAndLifetime();
    testNotificationV2IsNotStoppedByRecordingV1HostGuard();
    testProtectedPlaybackWindowCallbackWiring();
    testAccountStorageNativeWiring();
    testHttpErrorDocumentGate();
    testAuthRecoveryPresentation();
    testProcessFailureRecovery();
    testDocumentResponseLatch();
    testPublicDocumentLifecycleWithoutNativeAuthority();
    testPublicDisplayHandlerCannotReactivateReplacedDocument();
    testSharedReaderRecoveryKeepsContextWithoutPublicAttribution();
    {
        // WebView2's popup event does not carry a reusable request body. Both a
        // provider popup and a same-origin checkout POST must fail explicitly,
        // never become Navigate(Uri) GET or an external-browser handoff.
        using namespace graf::windows;
        for (const auto target : {"https://api.yookassa.ru/confirm", "https://rec.2brain.pro/billing/checkout/start"}) {
            WebView2Host host;
            const auto billing = std::string(kTrusted) + "/billing";
            (void)host.beginDocumentNavigation(billing, 1, false, 0);
            (void)host.completeDocumentNavigation(billing, 1, {200}, 1);
            assert(host.evaluatePopupNavigation(target, 2).decision == RouteDecision::deny);
            assert(host.failureDetail().find("payment-popup-request-unavailable") == 0);
            assert(!host.paymentNavigationAllowedAt(2));
        }
    }
    // T102/T103 use the same event transitions as the native adapter, with an
    // injected monotonic clock. No browser, network, cookie or payment fixture.
    {
        using namespace graf::windows;
        WebView2Host host;
        const std::string billing = std::string(kTrusted) + "/billing/checkout";
        int logoutCalls = 0;
        host.setAuthSessionHandler([&](std::string token, bool currentCookieRead) { assert(!currentCookieRead); if (token.empty()) ++logoutCalls; });
        assert(host.beginDocumentNavigation(billing, 1, false, 0).decision == RouteDecision::allow);
        assert(host.completeDocumentNavigation(billing, 1, {200}, 1) == WebResponseDecision::cabinet);
        const auto start = std::string(kTrusted) + "/billing/checkout/start";
        assert(host.beginDocumentNavigation(start, 2, false, 2).decision == RouteDecision::allow);
        assert(host.beginDocumentNavigation("https://api.yookassa.ru/confirm", 2, true, 3).kind == RouteKind::paymentProvider);
        assert(host.completeDocumentNavigation("https://api.yookassa.ru/confirm", 2, {200}, 4) == WebResponseDecision::externalDocument);
        assert(host.runtimeState() == WebRuntimeState::unprivileged);
        assert(host.beginDocumentNavigation("https://bank.test/3ds", 3, false, 5).kind == RouteKind::paymentProvider);
        assert(host.completeDocumentNavigation("https://bank.test/3ds", 3, {200}, 6) == WebResponseDecision::externalDocument);
        assert(logoutCalls == 0);
        assert(host.safeRecoveryUrl() == billing);
        assert(!host.localRecordingActionAllowed("send", "any"));
        // A replaced navigation cannot clear a live payment or install a bridge.
        assert(host.completeDocumentNavigation(billing, 1, {200}, 7) == WebResponseDecision::ignore);
        assert(host.paymentNavigationAllowedAt(8));
        (void)host.beginDocumentNavigation("https://bank.test/error", 33, false, 8);
        assert(host.completeDocumentNavigation("https://bank.test/error", 33, {401}, 8) == WebResponseDecision::externalDocument);
        assert(logoutCalls == 0 && !host.paymentNavigationAllowedAt(8));
        assert(host.beginDocumentNavigation(billing, 4, false, 9).decision == RouteDecision::allow);
        assert(host.completeDocumentNavigation(billing, 4, {401}, 10) == WebResponseDecision::expiredSession);
        assert(!host.paymentNavigationAllowedAt(11));
        assert(logoutCalls == 1);
        const auto login = host.recoveryUrl();
        assert(login == std::string(kTrusted) + "/login?next=%2Fbilling%2Fcheckout");
        assert(host.beginDocumentNavigation(login, 5, false, 12).decision == RouteDecision::allow);
        assert(host.completeDocumentNavigation(login, 5, {429}, 13) == WebResponseDecision::interactiveForm);
        assert(host.runtimeState() == WebRuntimeState::authRequired);
        assert(host.safeRecoveryUrl() == billing);
        assert(host.beginDocumentNavigation(billing, 6, false, 14).decision == RouteDecision::allow);
        assert(host.completeDocumentNavigation(billing, 6, {403}, 15) == WebResponseDecision::accessDenied);
        assert(logoutCalls == 1); // No fake logout for cabinet 403 either.
        assert(host.recoveryUrl() == std::string(kTrusted) + "/desktop/meetings");
    }
    {
        using namespace graf::windows;
        WebView2Host host;
        const auto billing = std::string(kTrusted) + "/billing";
        (void)host.beginDocumentNavigation(billing, 1, false, 0);
        (void)host.completeDocumentNavigation(billing, 1, {200}, 1);
        (void)host.beginDocumentNavigation("https://yookassa.ru/confirm", 2, false, 100);
        (void)host.completeDocumentNavigation("https://yookassa.ru/confirm", 2, {200}, 101);
        assert(host.paymentNavigationAllowedAt(900099));
        assert(host.beginDocumentNavigation("https://bank.test/3ds", 3, true, 900100).decision == RouteDecision::deny);
        assert(!host.paymentNavigationAllowedAt(900100));
        assert(host.runtimeState() == WebRuntimeState::unavailable);
        host.close();
        assert(!host.paymentNavigationAllowedAt(101));
    }
    {
        using namespace graf::windows;
        WebView2Host host;
        const auto detail = std::string(kTrusted) + "/desktop/meetings/123";
        (void)host.beginDocumentNavigation(detail, 1, false, 0);
        (void)host.completeDocumentNavigation(detail, 1, {200}, 1);
        (void)host.beginDocumentNavigation(std::string(kTrusted) + "/billing/checkout/start", 2, false, 2);
        (void)host.completeDocumentNavigation(std::string(kTrusted) + "/billing/checkout/start", 2, {503}, 3);
        // A payment action is never replayed by recovery, even if native code
        // tries to navigate to it as a GET.
        assert(host.recoveryUrl().find("/checkout/start") == std::string::npos);
    }
    testTheSessionCookieIsExtendedOnlyOnTheAppsOwnTerms();
    {
        WebView2Host host;
        const auto billing = std::string(kTrusted) + "/billing/checkout";
        (void)host.navigate(billing);
        const auto plain = std::string(kTrusted) + "/login?next=%2Fbilling%2Fcheckout";
        assert(host.signInUrl() == plain);
        host.setSignInUrlBuilder([](std::string_view url) { return std::string(url) + "&utm_source=synthetic"; });
        assert(host.signInUrl() == plain + "&utm_source=synthetic");
        for (const auto suffix : {"&next=https://evil.test", "&%6eext=/billing", "#fragment", "&workspace_id=other"}) {
            host.setSignInUrlBuilder([suffix](std::string_view url) { return std::string(url) + suffix; });
            assert(host.signInUrl() == plain);
        }
        host.setSignInUrlBuilder([](std::string_view) { return std::string("https://evil.test/login"); });
        assert(host.signInUrl() == plain);
        host.setSignInUrlBuilder([](std::string_view) -> std::string { throw std::runtime_error("optional decoration failed"); });
        assert(host.signInUrl() == plain);
    }
    {
        using namespace graf::windows;
        WebView2Host host;
        const auto detail = std::string(kTrusted) + "/desktop/meetings/123";
        (void)host.beginDocumentNavigation(detail, 1, false, 0, "");
        const auto oldGeneration = host.documentGeneration();
        (void)host.beginDocumentNavigation(detail, 2, false, 1, "");
        assert(!host.observeDocumentResponse(detail, oldGeneration, "GET", {200, true, "", "reselect-space"}));
        assert(!host.observeDocumentResponse("https://bank.test/3ds", host.documentGeneration(), "GET", {200}));
        assert(host.observeDocumentResponse(detail, host.documentGeneration(), "POST", {200}));
        assert(host.safeRecoveryUrl().empty()); // Unknown/POST never becomes a retry document.
        (void)host.completeDocumentNavigation(detail, 2, {200}, 2);
        assert(!host.observeDocumentResponse(detail, host.documentGeneration(), "GET", {200}));
        (void)host.beginDocumentNavigation(detail, 3, false, 3, "");
        assert(host.observeDocumentResponse(detail, host.documentGeneration(), "GET", {200}));
        assert(host.safeRecoveryUrl() == detail);
        (void)host.completeDocumentNavigation(detail, 3, {200}, 4);
        const auto login = std::string(kTrusted) + "/login";
        (void)host.beginDocumentNavigation(login, 4, false, 5);
        // A login document's history.replaceState cannot turn its completion
        // into authority for a different cabinet page with the same nav id.
        assert(host.completeDocumentNavigation(detail, 4, {200}, 6) == WebResponseDecision::blocked);
    }
    {
        using namespace graf::windows;
        WebView2Host host;
        const auto billing = std::string(kTrusted) + "/billing";
        (void)host.beginDocumentNavigation(billing, 1, false, 0);
        (void)host.completeDocumentNavigation(billing, 1, {200}, 1);
        (void)host.beginDocumentNavigation("https://yookassa.ru/confirm", 2, false, 2);
        (void)host.completeDocumentNavigation("https://yookassa.ru/confirm", 2, {200}, 3);
        // Expiry removes external authority, not the ability to leave the bank.
        assert(host.beginDocumentNavigation(billing, 3, false, 900002).decision == RouteDecision::allow);
        assert(!host.paymentNavigationAllowedAt(900002));
        (void)host.completeDocumentNavigation(billing, 3, {200}, 900003);
        (void)host.beginDocumentNavigation("https://yookassa.ru/confirm", 4, false, 900004);
        assert(host.completeDocumentNavigation("https://yookassa.ru/confirm", 4, {0, false}, 900005) == WebResponseDecision::unavailable);
        assert(!host.paymentNavigationAllowedAt(900005));
    }
    testOnlyTheThreeAppearancesTheCabinetOwnsAreAccepted();
    // A host that was never attached claims nothing: no runtime, no failure, no
    // history, and no capability it cannot honour.
    {
        WebView2Host host;
        assert(host.runtimeState() == WebRuntimeState::unavailable);
        assert(host.failureDetail().empty());
        assert(host.currentUrl().empty());
        assert(!host.canGoBack());
        assert(!host.canGoForward());
        assert(!host.genericHostObjectsAllowed());
        assert(host.routePolicy().trustedOrigin() == kTrusted);
    }

    // Retry before any approved route goes to the default cabinet route, so an
    // unavailable runtime never leaves the user without a destination.
    {
        WebView2Host host;
        std::vector<RouteEvaluation> seen;
        host.setNavigationHandler([&seen](const RouteEvaluation& evaluation) { seen.push_back(evaluation); });
        host.reload();
        assert(seen.size() == 1);
        assert(seen.front().decision == RouteDecision::allow);
        assert(seen.front().kind == RouteKind::meetings);
        assert(seen.front().normalizedUrl == std::string(kTrusted) + "/desktop/meetings");
    }

    // A refused document is refused at the policy, and it must not become the
    // destination a later retry replays.
    {
        WebView2Host host;
        std::vector<RouteEvaluation> seen;
        host.setNavigationHandler([&seen](const RouteEvaluation& evaluation) { seen.push_back(evaluation); });

        seen.clear();
        const auto denied = host.navigate("file:///tmp/index.html");
        assert(denied.decision == RouteDecision::deny);
        assert(seen.size() == 1);
        seen.clear();
        host.reload();
        assert(lastNavigation(seen) == std::string(kTrusted) + "/desktop/meetings");

        // An off-origin page is a legal "open in the system browser" request,
        // not a legal document, so it is not a retry destination either.
        seen.clear();
        const auto external = host.navigate("https://evil.example/desktop/meetings");
        assert(external.decision == RouteDecision::openExternal);
        seen.clear();
        host.reload();
        assert(lastNavigation(seen) == std::string(kTrusted) + "/desktop/meetings");
    }

    // An approved route does become the retry destination: a transient network
    // failure must return the user to where they were, not to the entry page.
    {
        WebView2Host host;
        std::vector<RouteEvaluation> seen;
        host.setNavigationHandler([&seen](const RouteEvaluation& evaluation) { seen.push_back(evaluation); });

        const auto approved = host.navigate(std::string(kTrusted) + "/desktop/settings");
        assert(approved.decision == RouteDecision::allow);
        assert(approved.kind == RouteKind::settings);
        assert(approved.normalizedUrl == std::string(kTrusted) + "/desktop/settings");

        seen.clear();
        host.reload();
        assert(seen.size() == 1);
        assert(seen.front().decision == RouteDecision::allow);
        assert(seen.front().normalizedUrl == approved.normalizedUrl);
    }

    // Closing is final for driving the control. The host still reports what a
    // caller asked for, but it must not schedule any further navigation.
    {
        WebView2Host host;
        std::vector<RouteEvaluation> seen;
        host.setNavigationHandler([&seen](const RouteEvaluation& evaluation) { seen.push_back(evaluation); });
        (void)host.navigate(std::string(kTrusted) + "/desktop/settings");

        host.close();
        assert(host.runtimeState() == WebRuntimeState::closed);
        assert(host.runtimeState() != WebRuntimeState::ready);

        seen.clear();
        host.reload();
        assert(seen.empty());
        // The caller is still told what the policy decided, but nothing is
        // scheduled and the destination is not remembered.
        (void)host.navigate(std::string(kTrusted) + "/desktop/meetings");
        assert(seen.size() == 1);
        seen.clear();
        host.reload();
        assert(seen.empty());

        // A closed host no longer accepts a new destination either.
        (void)host.navigate(std::string(kTrusted) + "/desktop/settings");
        seen.clear();
        host.reload();
        assert(seen.empty());

        // Closing twice is a no-op rather than a second teardown.
        host.close();
        assert(host.runtimeState() == WebRuntimeState::closed);
    }

    // A throwing UI callback must not escape: setRuntimeState is noexcept, and a
    // broken presentation layer degrades the host instead of terminating it.
    {
        WebView2Host host;
        std::vector<WebRuntimeState> states;
        host.setRuntimeHandler([&states](WebRuntimeState state) {
            states.push_back(state);
            throw std::runtime_error("presentation layer failed");
        });
        host.setRuntimeState(WebRuntimeState::ready);
        assert(states.size() == 1 && states.front() == WebRuntimeState::ready);
        assert(host.runtimeState() == WebRuntimeState::unavailable);
        assert(host.failureDetail().empty());

        host.setRuntimeHandler({});
        host.setRuntimeState(WebRuntimeState::ready);
        assert(host.runtimeState() == WebRuntimeState::ready);
    }

    // The local-recording actions the cabinet may ask for are gated on a ready
    // runtime and on the row actually offering the action.
    {
        WebView2Host host;
        WebViewLocalRecordingRow openable;
        openable.id = "row-open";
        openable.canOpen = true;
        openable.uploadComplete = false;
        WebViewLocalRecordingRow sendable;
        sendable.id = "row-send";
        sendable.canSend = true;
        host.setLocalRecordings({openable, sendable});

        // Nothing is allowed while the runtime is not ready.
        assert(!host.localRecordingActionAllowed("open", "row-open"));
        host.setRuntimeState(WebRuntimeState::ready);
        assert(host.localRecordingActionAllowed("open", "row-open"));
        assert(host.localRecordingActionAllowed("send", "row-send"));
        assert(!host.localRecordingActionAllowed("send", "row-open"));
        assert(!host.localRecordingActionAllowed("delete", "row-open"));
        assert(!host.localRecordingActionAllowed("open", "row-missing"));
        assert(!host.localRecordingActionAllowed("open", ""));
        assert(!host.localRecordingActionAllowed("open", std::string(301, 'x')));

        // Leaving ready revokes the gate again.
        host.setRuntimeState(WebRuntimeState::unavailable);
        assert(!host.localRecordingActionAllowed("open", "row-open"));
        assert(!host.localRecordingActionAllowed("send", "row-send"));
    }

    // Quit is accepted only as the exact documented payload.
    {
        assert(WebView2Host::isAllowedQuitPayload(R"({"action":"quit"})"));
        assert(!WebView2Host::isAllowedQuitPayload(R"({"action":"quit","extra":1})"));
        assert(!WebView2Host::isAllowedQuitPayload(""));
        assert(!WebView2Host::isAllowedQuitPayload("quit"));
    }

    // The cabinet localizes the row itself, so it receives the instant in wire
    // form and a prefix instead of a date already rendered on this machine.
    {
        WebViewLocalRecordingRow unmeasured;
        assert(!std::optional<std::uint64_t>(unmeasured.durationSeconds).has_value() &&
            "unknown_duration_is_not_measured_zero");
        unmeasured.canOpen = true;
        WebView2Host::applyLocalPackageTiming(unmeasured, 0, 0, true);
        assert(!std::optional<std::uint64_t>(unmeasured.sessionDurationSeconds).has_value());
        assert(!unmeasured.showsPartialDuration && unmeasured.startedAt.empty());
        WebView2Host::applyLocalPackageTiming(unmeasured, 1'789722300000ULL, 1'789722363000ULL, true);
        assert(!std::optional<std::uint64_t>(unmeasured.durationSeconds).has_value());
        assert(unmeasured.sessionDurationSeconds == 63 && !unmeasured.showsPartialDuration);
        WebView2Host::applyLocalPackageTiming(unmeasured, 0, 0, true);
        assert(!std::optional<std::uint64_t>(unmeasured.sessionDurationSeconds).has_value() &&
            "missing_timing_revokes_previous_session_duration");
        unmeasured.durationSeconds = 0;
        WebView2Host::applyLocalPackageTiming(unmeasured, 0, 0, true);
        assert(std::optional<std::uint64_t>(unmeasured.durationSeconds).has_value());
        assert(unmeasured.durationSeconds == 0 && unmeasured.sessionDurationSeconds == 0 && !unmeasured.showsPartialDuration);

        WebViewLocalRecordingRow row;
        row.durationSeconds = 90;
        row.canOpen = true;
        WebView2Host::applyLocalPackageTiming(row, 1'789722300000ULL, 1'789722363000ULL, false);
        assert(row.startedAt == "2026-09-18T09:05:00Z");
        assert(row.generatedTitlePrefix == "Запись ");
        // The longer of the two: the saved audio here outlives the session clock.
        assert(row.sessionDurationSeconds == 90);
        assert(!row.showsPartialDuration);

        // An interrupted recording keeps its whole session length, so the saved
        // part can be reported as a part. Rounding up never reports 0 seconds.
        WebViewLocalRecordingRow partial;
        partial.durationSeconds = 10;
        partial.canOpen = true;
        WebView2Host::applyLocalPackageTiming(partial, 1'789722300000ULL, 1'789722363000ULL, true);
        assert(partial.durationSeconds == 10 && partial.sessionDurationSeconds == 63);
        assert(partial.showsPartialDuration);

        // The same fault without a playable prefix is not offered as playable,
        // and a package with no readable bounds keeps the plain title.
        WebViewLocalRecordingRow unplayable;
        unplayable.durationSeconds = 10;
        WebView2Host::applyLocalPackageTiming(unplayable, 1'789722300000ULL, 1'789722363000ULL, true);
        assert(!unplayable.showsPartialDuration && unplayable.sessionDurationSeconds == 63);
        WebViewLocalRecordingRow unknown;
        unknown.durationSeconds = 10;
        unknown.canOpen = true;
        WebView2Host::applyLocalPackageTiming(unknown, 0, 0, true);
        assert(unknown.startedAt.empty() && unknown.generatedTitlePrefix.empty());
        assert(unknown.sessionDurationSeconds == 10 && !unknown.showsPartialDuration);
    }

    // A deletion the cabinet asks for has to pass a gate of its own: the message
    // shape, the page it came from, and the rows this app actually offers for
    // deletion. None of it needs a browser, so all of it is pinned here.
    {
        using graf::windows::CabinetDeletionInput;
        using graf::windows::DeletionTarget;
        using graf::windows::RecordingDeletionBridge;
        using graf::windows::WebView2Host;

        const std::string row = "0BADCA32-921E-4284-B63C-BFBFB837B7C7";
        const std::string origin = "D4C613C4-C35B-4208-8549-23307BA3FC39";
        const std::string meeting = "33333333-3333-4333-8333-333333333333";
        const std::string otherMeeting = "55555555-5555-4555-8555-555555555555";
        const std::string request = "44444444-4444-4444-8444-444444444444";

        const auto selection = [&](std::vector<std::string> localIds, std::vector<std::string> meetingIds) {
            CabinetDeletionInput input;
            input.version = 1;
            input.action = "deleteSelection";
            input.requestId = request;
            input.localIds = std::move(localIds);
            input.meetingIds = std::move(meetingIds);
            return input;
        };

        WebView2Host host;
        WebViewLocalRecordingRow deletable;
        deletable.id = row;
        // The server knows this local copy by its directory, which is not
        // necessarily the row id the page was shown.
        deletable.originId = origin;
        deletable.canDelete = true;
        host.setLocalRecordings({deletable});

        const std::string list = std::string(kTrusted) + "/desktop/meetings";
        const std::string page = std::string(kTrusted) + "/desktop/meetings/" + meeting;
        const std::string shared = std::string(kTrusted) + "/shared-meetings/" + meeting + "?workspace_id=" + meeting;
        const std::string settings = std::string(kTrusted) + "/desktop/settings";

        // A page that is not a meeting list, and a runtime that is not ready,
        // accept nothing at all.
        assert(!host.deletionSelectionFrom(selection({row}, {}), list));
        assert(!host.deletionSelectionFrom(selection({row}, {}), "file:///tmp/index.html"));
        host.setRuntimeState(WebRuntimeState::ready);
        assert(!host.deletionSelectionFrom(selection({row}, {}), ""));
        assert(!host.deletionSelectionFrom(selection({row}, {}), "file:///tmp/index.html"));

        // The meeting list takes local rows and meetings alike.
        const auto onList = host.deletionSelectionFrom(selection({row}, {meeting}), list);
        assert(onList && onList->total() == 2);

        // The rows the gate decides against are the rows the page was shown, and
        // the selection resolves to what the lane that executes it has to name: the
        // server identifier for a local copy, never the row id.
        assert(host.cabinetRows().size() == 1 && host.cabinetRows()[0].originId == origin);
        const auto resolved = RecordingDeletionBridge::targets(*onList, host.cabinetRows());
        assert(resolved.size() == 2);
        assert(resolved[0].target == DeletionTarget::ownOrigin && resolved[0].targetId == origin);
        assert(resolved[1].target == DeletionTarget::meeting && resolved[1].targetId == meeting);

        // On a meeting page only that meeting, or local rows alone, may be named.
        assert(WebView2Host::meetingIdOnPage(page) == meeting);
        assert(host.deletionSelectionFrom(selection({}, {meeting}), page));
        assert(host.deletionSelectionFrom(selection({row}, {}), page));
        assert(!host.deletionSelectionFrom(selection({}, {otherMeeting}), page));
        assert(!host.deletionSelectionFrom(selection({row}, {meeting}), page));
        assert(!host.deletionSelectionFrom(selection({row}, {otherMeeting}), page));
        // A shared meeting is one meeting too, and the same rule applies.
        assert(WebView2Host::meetingIdOnPage(shared) == meeting);
        assert(host.deletionSelectionFrom(selection({}, {meeting}), shared));
        assert(!host.deletionSelectionFrom(selection({}, {otherMeeting}), shared));
        // The list itself is not a meeting.
        assert(WebView2Host::meetingIdOnPage(list).empty());
        assert(WebView2Host::meetingIdOnPage(std::string(kTrusted) + "/desktop/meetings/" + meeting + "#recording") == meeting);

        // A page that is not a meeting page is not a deletion surface, whatever
        // the message says.
        assert(!host.deletionSelectionFrom(selection({row}, {meeting}), settings));
        assert(!host.deletionSelectionFrom(selection({}, {meeting}), settings));
        // A page on the trusted origin that only looks like a meeting page is not
        // one for the route policy either.
        assert(!host.deletionSelectionFrom(selection({}, {meeting}),
            std::string(kTrusted) + "/desktop/meetings/" + meeting + "/deletion-report"));

        // A row the app does not offer for deletion is refused on the page that
        // does show it, not merely on a page that does not.
        WebViewLocalRecordingRow kept;
        kept.id = "3EBBD476-2D97-40D8-9612-F26105C90069";
        kept.canDelete = false;
        host.setLocalRecordings({deletable, kept});
        assert(!host.deletionSelectionFrom(selection({kept.id}, {}), list));
        assert(host.deletionSelectionFrom(selection({row}, {}), list));
    }

    return 0;
}
