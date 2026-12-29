#pragma once

#include <cstdint>
#include <string_view>
#include <vector>

namespace graf::windows {

// Цвет оформления оболочки: значение и прозрачность.
struct ShellColor {
    std::uint32_t rgb = 0;
    double alpha = 1.0;
};

// Одна кисть оболочки в двух темах. Значения совпадают с палитрой кабинета
// (`cabinet.css`, тёмная и светлая темы) и с macOS `DesktopDesignTokens`, чтобы
// приложение и веб выглядели одинаково. Светлые значения нужны не «на всякий
// случай»: кабинет умеет отдавать светлую тему, и окно должно следовать ей.
struct ShellPaletteEntry {
    const wchar_t* key;
    ShellColor dark;
    ShellColor light;
};

// Какая тема действует. Объявление кабинета решает всё, кроме «system»: там
// решает система. Неизвестное значение не становится оформлением.
[[nodiscard]] bool resolveShellIsDark(std::string_view announced, bool systemIsDark);

// Полный набор кистей оболочки в порядке применения.
[[nodiscard]] const std::vector<ShellPaletteEntry>& shellPaletteEntries();

// Цвет кисти для темы. Отдельная функция нужна проверкам и сборке кистей.
[[nodiscard]] ShellColor shellPaletteColor(const ShellPaletteEntry& entry, bool isDark);

// Смешивает полупрозрачный цвет с непрозрачным фоном для GDI/DWM, которые
// игнорируют альфа-канал (без этого `rgba(255,255,255,0.10)` превращается в белый `#FFFFFF`).
[[nodiscard]] inline constexpr std::uint32_t compositeShellColorRgb(
    ShellColor foreground, std::uint32_t backgroundRgb) noexcept {
    const double a = foreground.alpha < 0.0 ? 0.0 : (foreground.alpha > 1.0 ? 1.0 : foreground.alpha);
    const auto blend = [a](std::uint32_t fg, std::uint32_t bg) noexcept -> std::uint32_t {
        return static_cast<std::uint32_t>(fg * a + bg * (1.0 - a) + 0.5);
    };
    const auto r = blend((foreground.rgb >> 16) & 0xFFU, (backgroundRgb >> 16) & 0xFFU);
    const auto g = blend((foreground.rgb >> 8) & 0xFFU, (backgroundRgb >> 8) & 0xFFU);
    const auto b = blend(foreground.rgb & 0xFFU, backgroundRgb & 0xFFU);
    return (r << 16) | (g << 8) | b;
}

// Возвращает итоговый RGB-цвет кисти палитры с учётом её альфа-канала поверх
// указанного фона (для GDI/DWM-поверхностей, не поддерживающих прозрачность).
[[nodiscard]] std::uint32_t shellPaletteBlendedRgb(
    std::wstring_view key,
    std::wstring_view backgroundKey,
    bool isDark,
    std::uint32_t fallbackRgb) noexcept;

// Цвета всплывающих карточек уведомлений, синхронизированные с `ShellPalette`
// без обязательной линковки `ShellPalette.cpp` в изолированные CTest-цели.
struct ShellNoticePaletteTokens {
    static constexpr ShellColor backgroundDark{0x1D1F23};
    static constexpr ShellColor backgroundLight{0xFFFFFF};
    static constexpr ShellColor foregroundDark{0xF0F1F4};
    static constexpr ShellColor foregroundLight{0x1D222B};
    static constexpr ShellColor borderDark{0x34363A};
    static constexpr ShellColor borderLight{0xD8DCE2};
    static constexpr ShellColor accentDark{0x7056E9};
    static constexpr ShellColor accentLight{0x6248D5};
};

}  // namespace graf::windows
