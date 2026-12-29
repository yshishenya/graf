#include "WindowChrome.h"

#ifdef _WIN32
#include "ShellPalette.h"

#include <dwmapi.h>
#pragma comment(lib, "dwmapi.lib")

#ifdef GRAF_WINDOWS_APP_SDK
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Microsoft.UI.h>
#include <winrt/Windows.UI.h>
#endif

namespace graf::windows {
namespace {

COLORREF paletteColorRef(std::wstring_view key, bool isDark, COLORREF fallback,
                         std::wstring_view backgroundKey = L"GrafBackgroundBrush") noexcept {
    const std::uint32_t fallbackRgb =
        (static_cast<std::uint32_t>(GetRValue(fallback)) << 16) |
        (static_cast<std::uint32_t>(GetGValue(fallback)) << 8) |
        static_cast<std::uint32_t>(GetBValue(fallback));
    const auto rgb = shellPaletteBlendedRgb(key, backgroundKey, isDark, fallbackRgb);
    return RGB((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF);
}

#ifdef GRAF_WINDOWS_APP_SDK
winrt::Windows::UI::Color paletteUiColor(std::wstring_view key, bool isDark, BYTE alpha,
    winrt::Windows::UI::Color fallback) noexcept {
    for (const auto& entry : shellPaletteEntries()) {
        if (entry.key != key) continue;
        const auto value = shellPaletteColor(entry, isDark);
        return winrt::Windows::UI::ColorHelper::FromArgb(
            alpha,
            static_cast<BYTE>((value.rgb >> 16) & 0xFF),
            static_cast<BYTE>((value.rgb >> 8) & 0xFF),
            static_cast<BYTE>(value.rgb & 0xFF));
    }
    return fallback;
}
#endif

} // namespace

bool systemThemeIsDark() noexcept {
    DWORD appsUseLightTheme = 1;
    DWORD size = sizeof(appsUseLightTheme);
    HKEY key = nullptr;
    if (RegOpenKeyExW(HKEY_CURRENT_USER,
                      L"SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
                      0, KEY_QUERY_VALUE, &key) == ERROR_SUCCESS) {
        if (RegQueryValueExW(key, L"AppsUseLightTheme", nullptr, nullptr,
                            reinterpret_cast<LPBYTE>(&appsUseLightTheme), &size) != ERROR_SUCCESS) {
            appsUseLightTheme = 1;
        }
        RegCloseKey(key);
    }
    return appsUseLightTheme == 0;
}

bool shellHighContrast() noexcept {
    HIGHCONTRASTW contrast{sizeof(HIGHCONTRASTW)};
    return SystemParametersInfoW(SPI_GETHIGHCONTRAST, sizeof(contrast), &contrast, 0) &&
        (contrast.dwFlags & HCF_HIGHCONTRASTON) != 0;
}

void applyWindowChrome(HWND window, bool isDark) noexcept {
    if (!window) return;
    const bool highContrast = shellHighContrast();
    BOOL dark = isDark && !highContrast ? TRUE : FALSE;
    if (FAILED(DwmSetWindowAttribute(window, 20, &dark, sizeof(dark)))) {
        (void)DwmSetWindowAttribute(window, 19, &dark, sizeof(dark));
    }
    const auto caption = highContrast ? DWMWA_COLOR_DEFAULT :
        paletteColorRef(L"GrafBackgroundBrush", isDark, isDark ? RGB(23, 24, 27) : RGB(245, 246, 248));
    const auto text = highContrast ? DWMWA_COLOR_DEFAULT :
        paletteColorRef(L"GrafTextBrush", isDark, isDark ? RGB(240, 241, 244) : RGB(29, 34, 43));
    const auto border = highContrast ? DWMWA_COLOR_DEFAULT :
        paletteColorRef(L"GrafLineSoftBrush", isDark, isDark ? RGB(70, 74, 84) : RGB(226, 229, 235));
    (void)DwmSetWindowAttribute(window, DWMWA_CAPTION_COLOR, &caption, sizeof(caption));
    (void)DwmSetWindowAttribute(window, DWMWA_TEXT_COLOR, &text, sizeof(text));
    (void)DwmSetWindowAttribute(window, DWMWA_BORDER_COLOR, &border, sizeof(border));
}

#ifdef GRAF_WINDOWS_APP_SDK
void applyTitleBarChrome(
    winrt::Microsoft::UI::Windowing::AppWindowTitleBar const& titleBar,
    bool isDark,
    bool highContrast) noexcept {
    if (!titleBar) return;
    try {
        if (highContrast) {
            titleBar.ButtonBackgroundColor(nullptr);
            titleBar.ButtonHoverBackgroundColor(nullptr);
            titleBar.ButtonPressedBackgroundColor(nullptr);
            titleBar.ButtonInactiveBackgroundColor(nullptr);
            titleBar.ButtonForegroundColor(nullptr);
            titleBar.ButtonHoverForegroundColor(nullptr);
            titleBar.ButtonPressedForegroundColor(nullptr);
            titleBar.ButtonInactiveForegroundColor(nullptr);
            return;
        }
        const auto transparent = winrt::Microsoft::UI::Colors::Transparent();
        const auto fg = paletteUiColor(L"GrafTextBrush", isDark, 255,
            isDark ? winrt::Windows::UI::ColorHelper::FromArgb(255, 240, 241, 244)
                   : winrt::Windows::UI::ColorHelper::FromArgb(255, 29, 34, 43));
        const auto muted = paletteUiColor(L"GrafMutedTextBrush", isDark, 255,
            isDark ? winrt::Windows::UI::ColorHelper::FromArgb(255, 160, 166, 178)
                   : winrt::Windows::UI::ColorHelper::FromArgb(255, 102, 112, 128));
        const auto hoverBg = paletteUiColor(L"GrafSurface2Brush", isDark, 255,
            isDark ? winrt::Windows::UI::ColorHelper::FromArgb(255, 42, 46, 54)
                   : winrt::Windows::UI::ColorHelper::FromArgb(255, 238, 240, 244));
        const auto pressedBg = paletteUiColor(L"GrafSurface3Brush", isDark, 255,
            isDark ? winrt::Windows::UI::ColorHelper::FromArgb(255, 56, 61, 71)
                   : winrt::Windows::UI::ColorHelper::FromArgb(255, 224, 228, 234));

        titleBar.ButtonBackgroundColor(transparent);
        titleBar.ButtonInactiveBackgroundColor(transparent);
        titleBar.ButtonHoverBackgroundColor(hoverBg);
        titleBar.ButtonPressedBackgroundColor(pressedBg);
        titleBar.ButtonForegroundColor(fg);
        titleBar.ButtonHoverForegroundColor(fg);
        titleBar.ButtonPressedForegroundColor(fg);
        titleBar.ButtonInactiveForegroundColor(muted);
    } catch (...) {
    }
}
#endif

} // namespace graf::windows
#else

namespace graf::windows {
[[maybe_unused]] constexpr bool windowChromePlatformSupported = false;
} // namespace graf::windows
#endif
