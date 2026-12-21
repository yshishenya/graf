#pragma once

#ifdef _WIN32
#include <windows.h>

#ifdef GRAF_WINDOWS_APP_SDK
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.UI.h>
#include <winrt/Microsoft.UI.Windowing.h>
#endif
#endif

namespace graf::windows {

#ifdef _WIN32
[[nodiscard]] bool systemThemeIsDark() noexcept;
[[nodiscard]] bool shellHighContrast() noexcept;
void applyWindowChrome(HWND window, bool isDark) noexcept;

#ifdef GRAF_WINDOWS_APP_SDK
void applyTitleBarChrome(
    winrt::Microsoft::UI::Windowing::AppWindowTitleBar const& titleBar,
    bool isDark,
    bool highContrast) noexcept;
#endif
#endif

} // namespace graf::windows
