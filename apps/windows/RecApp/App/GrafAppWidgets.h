#pragma once

#ifdef _WIN32
#include <windows.h>
#ifdef GetClassName
#undef GetClassName
#endif
#ifdef GetCurrentTime
#undef GetCurrentTime
#endif

#include <winrt/Microsoft.UI.Xaml.h>
#include <winrt/Microsoft.UI.Xaml.Controls.h>
#include <winrt/Microsoft.UI.Xaml.Media.h>
#include <winrt/Windows.UI.Text.h>

#include <cstdint>
#include <string>
#include <string_view>

namespace graf::windows::app {

void applyWindowIcon(const winrt::Microsoft::UI::Xaml::Window& window) noexcept;
void refreshShellPalette(bool isDark, bool force = false);
[[nodiscard]] HWND nativeWindowHandle(winrt::Microsoft::UI::Xaml::Window const& window) noexcept;
void resizeWindowLogical(
    winrt::Microsoft::UI::Xaml::Window const& window,
    std::int32_t logicalWidth,
    std::int32_t logicalHeight,
    bool centerOnWorkArea = false);

[[nodiscard]] winrt::Microsoft::UI::Xaml::Media::Brush themeBrush(std::wstring_view name);
void styleText(
    winrt::Microsoft::UI::Xaml::Controls::TextBlock const& text,
    double size = 13.0,
    winrt::Windows::UI::Text::FontWeight weight = winrt::Windows::UI::Text::FontWeights::Normal(),
    bool muted = false);
void setAccessible(
    winrt::Microsoft::UI::Xaml::DependencyObject const& element,
    std::wstring name,
    std::wstring help = {});
void applyShellButtonPalette(winrt::Microsoft::UI::Xaml::Controls::Button const& button);
[[nodiscard]] winrt::Microsoft::UI::Xaml::Controls::Button styledButton(
    std::wstring label,
    bool primary = false);
[[nodiscard]] winrt::Microsoft::UI::Xaml::Controls::Button dangerButton(
    std::wstring label);
[[nodiscard]] winrt::Microsoft::UI::Xaml::Controls::Button iconButton(
    winrt::Microsoft::UI::Xaml::Controls::Symbol symbol,
    std::wstring label);
[[nodiscard]] winrt::Microsoft::UI::Xaml::Controls::Border card(
    winrt::Microsoft::UI::Xaml::UIElement const& child,
    double padding = 14.0);

} // namespace graf::windows::app
#endif
