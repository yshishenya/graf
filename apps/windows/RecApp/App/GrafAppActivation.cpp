#include "GrafAppActivation.h"

#ifdef _WIN32
#include "../Shell/WindowsOnboardingState.h"
#include "../Web/WebViewRoutePolicy.h"

#include <combaseapi.h>
#include <knownfolders.h>
#include <shlobj.h>

#include <winrt/Windows.ApplicationModel.Activation.h>
#include <winrt/Windows.Foundation.h>

#include <chrono>
#include <memory>
#include <mutex>
#include <thread>
#include <utility>

namespace graf::windows::app {
namespace {

struct PendingActivation {
    bool bringForward = false;
    bool closed = false;
    std::optional<graf::windows::ProductAttributionHandoff> handoff;
    std::optional<std::string> sharedRoute;
    std::optional<std::string> authCode;
    std::uint64_t sharedRevision = 0;
};

std::mutex activationMutex;
PendingActivation pendingActivation;

} // namespace

std::int64_t attributionNow() noexcept {
    return std::chrono::duration_cast<std::chrono::seconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
}

void cancelPendingSharedActivation(bool closing) {
    std::lock_guard<std::mutex> lock(activationMutex);
    pendingActivation.sharedRoute.reset();
    ++pendingActivation.sharedRevision;
    if (closing) pendingActivation.closed = true;
}

PendingActivationSnapshot takePendingActivation() {
    std::lock_guard<std::mutex> lock(activationMutex);
    PendingActivationSnapshot snapshot;
    snapshot.bringForward = std::exchange(pendingActivation.bringForward, false);
    snapshot.handoff = std::exchange(pendingActivation.handoff, std::nullopt);
    snapshot.sharedRoute = pendingActivation.sharedRoute;
    snapshot.authCode = std::exchange(pendingActivation.authCode, std::nullopt);
    snapshot.sharedRevision = pendingActivation.sharedRevision;
    return snapshot;
}

std::uint64_t currentPendingSharedRevision() {
    std::lock_guard<std::mutex> lock(activationMutex);
    return pendingActivation.sharedRevision;
}

std::optional<std::string> pendingSharedRouteSnapshot() {
    std::lock_guard<std::mutex> lock(activationMutex);
    return pendingActivation.sharedRoute;
}

bool hasPendingSharedRoute() {
    std::lock_guard<std::mutex> lock(activationMutex);
    return pendingActivation.sharedRoute.has_value();
}

bool isPendingActivationClosed() {
    std::lock_guard<std::mutex> lock(activationMutex);
    return pendingActivation.closed;
}

bool clearPendingSharedRouteIfRevision(std::uint64_t revision) {
    std::lock_guard<std::mutex> lock(activationMutex);
    if (pendingActivation.sharedRevision == revision) {
        pendingActivation.sharedRoute.reset();
        return true;
    }
    return false;
}

bool receiveProtocolActivation(std::string_view uri) noexcept {
    try {
        if (uri.size() > graf::windows::ProductAttributionHandoff::maximumLinkBytes) return false;
        if (auto authCode = graf::windows::WindowsOnboardingState::parseAuthCallbackCode(uri)) {
            std::lock_guard<std::mutex> lock(activationMutex);
            if (pendingActivation.closed) return false;
            pendingActivation.bringForward = true;
            pendingActivation.authCode = std::move(authCode);
            return true;
        }
        auto shared = graf::windows::WebViewRoutePolicy::sharedMeetingRoute(uri);
        auto handoff = shared ? std::optional<graf::windows::ProductAttributionHandoff>{}
            : graf::windows::ProductAttributionHandoff::parse(uri, attributionNow());
        if (!shared && !handoff) return false;
        std::lock_guard<std::mutex> lock(activationMutex);
        if (pendingActivation.closed) return false;
        pendingActivation.bringForward = true;
        if (shared) {
            pendingActivation.sharedRoute = std::move(shared);
            ++pendingActivation.sharedRevision;
        }
        if (handoff) pendingActivation.handoff = std::move(handoff);
        return true;
    } catch (...) {
        return false;
    }
}

bool receiveProtocolActivation(std::wstring_view uri) noexcept {
    if (uri.size() > graf::windows::ProductAttributionHandoff::maximumLinkBytes) return false;
    try {
        return receiveProtocolActivation(winrt::to_string(uri));
    } catch (...) {
        return false;
    }
}

void receiveActivation(const winrt::Microsoft::Windows::AppLifecycle::AppActivationArguments& args) noexcept {
    try {
        using winrt::Microsoft::Windows::AppLifecycle::ExtendedActivationKind;
        if (args.Kind() == ExtendedActivationKind::Protocol) {
            const auto protocol = args.Data().try_as<winrt::Windows::ApplicationModel::Activation::IProtocolActivatedEventArgs>();
            if (!protocol) return;
            const auto uri = protocol.Uri().RawUri();
            (void)receiveProtocolActivation(std::wstring_view(uri.c_str(), uri.size()));
            return;
        }
        if (args.Kind() != ExtendedActivationKind::Launch) return;
        std::lock_guard<std::mutex> lock(activationMutex);
        if (!pendingActivation.closed) pendingActivation.bringForward = true;
    } catch (...) {
    }
}

void redirectActivation(
    const winrt::Microsoft::Windows::AppLifecycle::AppInstance& instance,
    const winrt::Microsoft::Windows::AppLifecycle::AppActivationArguments& args) {
    struct RedirectCompletion {
        winrt::handle event{CreateEventW(nullptr, TRUE, FALSE, nullptr)};
        HRESULT result = E_FAIL;
    };
    auto completion = std::make_shared<RedirectCompletion>();
    if (!completion->event) winrt::throw_last_error();
    std::thread([completion, target = winrt::agile_ref(instance), activation = winrt::agile_ref(args)] {
        try {
            winrt::init_apartment(winrt::apartment_type::multi_threaded);
            target.get().RedirectActivationToAsync(activation.get()).get();
            completion->result = S_OK;
        } catch (...) {
            completion->result = winrt::to_hresult();
        }
        SetEvent(completion->event.get());
    }).detach();
    HANDLE event = completion->event.get();
    DWORD index = 0;
    winrt::check_hresult(CoWaitForMultipleHandles(COWAIT_DISPATCH_CALLS, 30000, 1, &event, &index));
    winrt::check_hresult(completion->result);
}

std::filesystem::path localAppData() {
    PWSTR raw = nullptr;
    if (FAILED(SHGetKnownFolderPath(FOLDERID_LocalAppData, KF_FLAG_DEFAULT, nullptr, &raw)) || raw == nullptr) {
        return {};
    }
    std::filesystem::path result(raw);
    CoTaskMemFree(raw);
    return result;
}

std::filesystem::path localCustodyRoot() {
    const auto appData = localAppData();
    if (appData.empty()) return {};
    return appData / "GRAF" / "recordings";
}

} // namespace graf::windows::app
#endif
