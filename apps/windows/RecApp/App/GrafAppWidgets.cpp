#include "GrafAppWidgets.h"

#ifdef _WIN32
#include "../Shell/ShellPalette.h"
#include "../Shell/WindowChrome.h"

#include <microsoft.ui.xaml.window.h>
#include <winrt/Microsoft.UI.Windowing.h>
#include <winrt/Microsoft.UI.Xaml.Automation.h>
#include <winrt/Windows.ApplicationModel.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.h>
#include <winrt/Windows.Storage.h>
#include <winrt/Windows.UI.h>

#include <algorithm>
#include <utility>

namespace graf::windows::app {

using namespace winrt;
using namespace winrt::Microsoft::UI::Xaml;
using namespace winrt::Microsoft::UI::Xaml::Controls;
using namespace winrt::Microsoft::UI::Xaml::Media;
using winrt::Windows::UI::Text::FontWeight;

void applyWindowIcon(const Window& window) noexcept {
    try {
        const auto package = winrt::Windows::ApplicationModel::Package::Current();
        window.AppWindow().SetIcon(package.InstalledLocation().Path() + L"\\Assets\\Graf.ico");
    } catch (...) {
    }
}

void refreshShellPalette(bool isDark, bool force) {
    const bool highContrast = graf::windows::shellHighContrast();
    static bool initialized = false;
    static bool lastDark = false;
    static bool lastHighContrast = false;
    if (!force && initialized && lastDark == isDark && lastHighContrast == highContrast) return;
    initialized = true;
    lastDark = isDark;
    lastHighContrast = highContrast;

    const auto contrastColor = [](std::wstring_view key) {
        if (key.find(L"RecordingStrip") != std::wstring_view::npos) return COLOR_HIGHLIGHT;
        if (key == L"GrafDisabledIconBrush") return COLOR_GRAYTEXT;
        if (key.find(L"TextBrush") != std::wstring_view::npos) return COLOR_WINDOWTEXT;
        if (key.find(L"Stroke") != std::wstring_view::npos ||
            key.find(L"Line") != std::wstring_view::npos) {
            return COLOR_WINDOWTEXT;
        }
        if (key == L"GrafAccentForegroundBrush" || key == L"GrafWarningButtonFgBrush") return COLOR_HIGHLIGHTTEXT;
        if (key == L"GrafWarningBrush" || key == L"GrafDangerBrush" || key == L"GrafSuccessBrush") {
            return COLOR_WINDOWTEXT;
        }
        if (key.find(L"DangerSolid") != std::wstring_view::npos ||
            key.find(L"DangerHover") != std::wstring_view::npos ||
            key.find(L"DangerPressed") != std::wstring_view::npos ||
            key.find(L"WarningButton") != std::wstring_view::npos) {
            return COLOR_HIGHLIGHT;
        }
        if (key.find(L"Accent") != std::wstring_view::npos) return COLOR_HIGHLIGHT;
        return COLOR_WINDOW;
    };

    auto resources = Application::Current().Resources();
    for (const auto& entry : graf::windows::shellPaletteEntries()) {
        const auto palette = graf::windows::shellPaletteColor(entry, isDark);
        const auto system = GetSysColor(contrastColor(std::wstring_view(entry.key)));
        const auto red = highContrast ? GetRValue(system) : static_cast<BYTE>(palette.rgb >> 16);
        const auto green = highContrast ? GetGValue(system) : static_cast<BYTE>(palette.rgb >> 8);
        const auto blue = highContrast ? GetBValue(system) : static_cast<BYTE>(palette.rgb & 0xFF);
        const auto alpha = highContrast ? static_cast<BYTE>(255)
                                        : static_cast<BYTE>(palette.alpha * 255.0 + 0.5);
        const auto value = winrt::Windows::UI::ColorHelper::FromArgb(alpha, red, green, blue);
        const auto key = box_value(entry.key);
        if (resources.HasKey(key)) {
            if (const auto brush = resources.Lookup(key).try_as<SolidColorBrush>()) {
                brush.Color(value);
                continue;
            }
        }
        resources.Insert(key, SolidColorBrush(value));
    }
}

HWND nativeWindowHandle(Window const& window) noexcept {
    HWND handle = nullptr;
    try {
        auto native = window.as<::IWindowNative>();
        if (native) (void)native->get_WindowHandle(&handle);
    } catch (...) {
        handle = nullptr;
    }
    return handle;
}

void resizeWindowLogical(Window const& window, std::int32_t logicalWidth, std::int32_t logicalHeight, bool centerOnWorkArea) {
    try {
        const auto handle = nativeWindowHandle(window);
        const auto dpi = handle ? static_cast<double>(GetDpiForWindow(handle)) : 96.0;
        const auto scale = dpi > 0.0 ? dpi / 96.0 : 1.0;
        auto width = static_cast<std::int32_t>(logicalWidth * scale + 0.5);
        auto height = static_cast<std::int32_t>(logicalHeight * scale + 0.5);
        try {
            const auto area = winrt::Microsoft::UI::Windowing::DisplayArea::GetFromWindowId(
                window.AppWindow().Id(), winrt::Microsoft::UI::Windowing::DisplayAreaFallback::Primary);
            const auto work = area.WorkArea();
            if (work.Width > 0 && work.Height > 0) {
                width = (std::min)(width, work.Width);
                height = (std::min)(height, work.Height);
            }
        } catch (...) {
        }
        window.AppWindow().Resize(winrt::Windows::Graphics::SizeInt32{width, height});
        if (centerOnWorkArea) {
            try {
                const auto area = winrt::Microsoft::UI::Windowing::DisplayArea::GetFromWindowId(
                    window.AppWindow().Id(), winrt::Microsoft::UI::Windowing::DisplayAreaFallback::Primary);
                const auto work = area.WorkArea();
                if (work.Width > 0 && work.Height > 0) {
                    const auto left = work.X + (work.Width - width) / 2;
                    const auto top = work.Y + (work.Height - height) / 2;
                    window.AppWindow().Move(winrt::Windows::Graphics::PointInt32{left, top});
                }
            } catch (...) {
            }
        }
    } catch (...) {
    }
}

Brush themeBrush(std::wstring_view name) {
    return Application::Current().Resources().Lookup(box_value(hstring(name))).as<Brush>();
}

void styleText(TextBlock const& text, double size, FontWeight weight, bool muted) {
    text.FontSize(size);
    text.FontWeight(weight);
    text.TextWrapping(TextWrapping::Wrap);
    text.Foreground(themeBrush(muted ? L"GrafMutedTextBrush" : L"GrafTextBrush"));
}

void setAccessible(DependencyObject const& element, std::wstring name, std::wstring help) {
    element.SetValue(winrt::Microsoft::UI::Xaml::Automation::AutomationProperties::NameProperty(), box_value(name));
    if (!help.empty()) {
        element.SetValue(winrt::Microsoft::UI::Xaml::Automation::AutomationProperties::HelpTextProperty(), box_value(help));
    }
}

void applyShellButtonPalette(Button const& button) {
    if (graf::windows::shellHighContrast()) return;
    button.CornerRadius(CornerRadius{8, 8, 8, 8});
    auto resources = button.Resources();
    const std::pair<const wchar_t*, const wchar_t*> entries[] = {
        {L"ButtonBackground", L"GrafSurface2Brush"},
        {L"ButtonBackgroundPointerOver", L"GrafSurface3Brush"},
        {L"ButtonBackgroundPressed", L"GrafSurfaceBrush"},
        {L"ButtonBackgroundDisabled", L"GrafPanelBrush"},
        {L"ButtonForeground", L"GrafTextBrush"},
        {L"ButtonForegroundPointerOver", L"GrafTextBrush"},
        {L"ButtonForegroundPressed", L"GrafTextBrush"},
        {L"ButtonForegroundDisabled", L"GrafMutedTextBrush"},
        {L"ButtonBorderBrush", L"GrafLineBrush"},
        {L"ButtonBorderBrushPointerOver", L"GrafAccentBrush"},
        {L"ButtonBorderBrushPressed", L"GrafAccentSolidBrush"},
        {L"ButtonBorderBrushDisabled", L"GrafLineSoftBrush"},
    };
    for (const auto& [key, token] : entries) {
        resources.Insert(box_value(key), themeBrush(token));
    }
}

Button styledButton(std::wstring label, bool primary) {
    auto button = Button();
    button.Content(box_value(label));
    button.MinHeight(36);
    button.Padding(Thickness{14, 0, 14, 0});
    if (primary) {
        button.Style(Application::Current().Resources().Lookup(box_value(L"AccentButtonStyle")).as<Style>());
        button.CornerRadius(CornerRadius{8, 8, 8, 8});
        if (graf::windows::shellHighContrast()) return button;
        auto accent = button.Resources();
        const std::pair<const wchar_t*, const wchar_t*> accents[] = {
            {L"AccentButtonBackground", L"GrafAccentSolidBrush"},
            {L"AccentButtonBackgroundPointerOver", L"GrafAccentHoverBrush"},
            {L"AccentButtonBackgroundPressed", L"GrafAccentPressedBrush"},
            {L"AccentButtonBackgroundDisabled", L"GrafSurface3Brush"},
            {L"AccentButtonForeground", L"GrafAccentForegroundBrush"},
            {L"AccentButtonForegroundPointerOver", L"GrafAccentForegroundBrush"},
            {L"AccentButtonForegroundPressed", L"GrafAccentForegroundBrush"},
            {L"AccentButtonForegroundDisabled", L"GrafMutedTextBrush"},
            {L"AccentButtonBorderBrush", L"GrafAccentSolidBrush"},
            {L"AccentButtonBorderBrushPointerOver", L"GrafAccentHoverBrush"},
            {L"AccentButtonBorderBrushPressed", L"GrafAccentPressedBrush"},
            {L"AccentButtonBorderBrushDisabled", L"GrafLineSoftBrush"},
        };
        for (const auto& [key, token] : accents) {
            accent.Insert(box_value(key), themeBrush(token));
        }
        return button;
    }
    applyShellButtonPalette(button);
    return button;
}

Button dangerButton(std::wstring label) {
    auto button = Button();
    button.Content(box_value(label));
    button.MinHeight(36);
    button.Padding(Thickness{12, 0, 12, 0});
    button.Style(Application::Current().Resources().Lookup(box_value(L"AccentButtonStyle")).as<Style>());
    button.CornerRadius(CornerRadius{8, 8, 8, 8});
    if (graf::windows::shellHighContrast()) return button;
    auto danger = button.Resources();
    const std::pair<const wchar_t*, const wchar_t*> entries[] = {
        {L"AccentButtonBackground", L"GrafDangerSolidBrush"},
        {L"AccentButtonBackgroundPointerOver", L"GrafDangerHoverBrush"},
        {L"AccentButtonBackgroundPressed", L"GrafDangerPressedBrush"},
        {L"AccentButtonBackgroundDisabled", L"GrafSurface3Brush"},
        {L"AccentButtonForeground", L"GrafAccentForegroundBrush"},
        {L"AccentButtonForegroundPointerOver", L"GrafAccentForegroundBrush"},
        {L"AccentButtonForegroundPressed", L"GrafAccentForegroundBrush"},
        {L"AccentButtonForegroundDisabled", L"GrafMutedTextBrush"},
        {L"AccentButtonBorderBrush", L"GrafDangerSolidBrush"},
        {L"AccentButtonBorderBrushPointerOver", L"GrafDangerHoverBrush"},
        {L"AccentButtonBorderBrushPressed", L"GrafDangerPressedBrush"},
        {L"AccentButtonBorderBrushDisabled", L"GrafLineSoftBrush"},
    };
    for (const auto& [key, token] : entries) {
        danger.Insert(box_value(key), themeBrush(token));
    }
    return button;
}

Button iconButton(Symbol symbol, std::wstring label) {
    auto button = styledButton(L"");
    button.Content(SymbolIcon(symbol));
    button.Width(40);
    button.Height(40);
    button.Padding(Thickness{0, 0, 0, 0});
    setAccessible(button, label);
    ToolTipService::SetToolTip(button, box_value(label));
    return button;
}

Border card(UIElement const& child, double padding) {
    auto result = Border();
    result.Child(child);
    result.Padding(Thickness{padding, padding, padding, padding});
    result.Background(themeBrush(L"CardBackgroundFillColorDefaultBrush"));
    result.BorderBrush(themeBrush(L"CardStrokeColorDefaultBrush"));
    result.BorderThickness(Thickness{1, 1, 1, 1});
    result.CornerRadius(CornerRadius{8, 8, 8, 8});
    return result;
}

} // namespace graf::windows::app
#endif
