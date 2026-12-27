#pragma once

#ifdef _WIN32
#include <windows.h>
#ifdef GetClassName
#undef GetClassName
#endif
#ifdef GetCurrentTime
#undef GetCurrentTime
#endif

#include "../Upload/ProductAttributionHandoff.h"

#include <winrt/Microsoft.Windows.AppLifecycle.h>

#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <string_view>

namespace graf::windows::app {

struct PendingActivationSnapshot {
    bool bringForward = false;
    std::optional<graf::windows::ProductAttributionHandoff> handoff;
    std::optional<std::string> sharedRoute;
    std::optional<std::string> authCode;
    std::uint64_t sharedRevision = 0;
};

[[nodiscard]] std::int64_t attributionNow() noexcept;
void cancelPendingSharedActivation(bool closing = false);
[[nodiscard]] PendingActivationSnapshot takePendingActivation();
[[nodiscard]] std::uint64_t currentPendingSharedRevision();
[[nodiscard]] std::optional<std::string> pendingSharedRouteSnapshot();
[[nodiscard]] bool hasPendingSharedRoute();
[[nodiscard]] bool isPendingActivationClosed();
[[nodiscard]] bool clearPendingSharedRouteIfRevision(std::uint64_t revision);

bool receiveProtocolActivation(std::string_view uri) noexcept;
bool receiveProtocolActivation(std::wstring_view uri) noexcept;
void receiveActivation(const winrt::Microsoft::Windows::AppLifecycle::AppActivationArguments& args) noexcept;
void redirectActivation(
    const winrt::Microsoft::Windows::AppLifecycle::AppInstance& instance,
    const winrt::Microsoft::Windows::AppLifecycle::AppActivationArguments& args);

[[nodiscard]] std::filesystem::path localAppData();
[[nodiscard]] std::filesystem::path localCustodyRoot();

} // namespace graf::windows::app
#endif
