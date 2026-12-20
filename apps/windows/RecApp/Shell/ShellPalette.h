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

// Цвета всплывающих карточек уведомлений, синхронизированные с `ShellPalette`
// без обязательной линковки `ShellPalette.cpp` в изолированные CTest-цели.
struct ShellNoticePaletteTokens {
    static constexpr ShellColor backgroundDark{0x1D1F23};
    static constexpr ShellColor backgroundLight{0xFFFFFF};
    static constexpr ShellColor foregroundDark{0xF0F1F4};
    static constexpr ShellColor foregroundLight{0x1D222B};
    static constexpr ShellColor borderDark{0x7E8898};
    static constexpr ShellColor borderLight{0x7A8494};
    static constexpr ShellColor accentDark{0x7056E9};
    static constexpr ShellColor accentLight{0x6248D5};
};

}  // namespace graf::windows
