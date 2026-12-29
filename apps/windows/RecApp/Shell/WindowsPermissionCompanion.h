#pragma once

#include <functional>
#include <string>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#ifdef GetClassName
#undef GetClassName
#endif
#ifdef GetCurrentTime
#undef GetCurrentTime
#endif
#endif

namespace graf::windows {

struct CompanionRect {
    int x = 0;
    int y = 0;
    int width = 0;
    int height = 0;
};

struct CompanionState {
    std::wstring appDisplayName = L"GRAF";
    bool granted = false;
    bool darkTheme = true;
};

// Pure layout helper tested in portable CMake builds: positions the companion
// panel at the right edge of the active monitor work area with DPI scaling.
[[nodiscard]] CompanionRect computeCompanionPlacement(CompanionRect workArea, int dpi) noexcept;

// Non-activating floating companion panel shown beside Windows Settings
// (`ms-settings:privacy-microphone`) so the user sees the exact app name and
// two switches without losing focus in Settings. Automatically flips to a
// confirmation state and returns to GRAF when microphone access turns on.
class WindowsPermissionCompanion final {
public:
    WindowsPermissionCompanion() = default;
    ~WindowsPermissionCompanion();

    WindowsPermissionCompanion(const WindowsPermissionCompanion&) = delete;
    WindowsPermissionCompanion& operator=(const WindowsPermissionCompanion&) = delete;

    void show(
        const CompanionState& state,
        std::function<void()> onOpenSettings,
        std::function<void()> onDismiss,
        std::function<void()> onReturnToApp);
    void update(const CompanionState& state);
    void close() noexcept;

    [[nodiscard]] bool visible() const noexcept;

private:
#ifdef _WIN32
    static LRESULT CALLBACK windowProc(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam);
    LRESULT handleMessage(UINT message, WPARAM wParam, LPARAM lParam);
    void paint(HDC hdc);
    void paintButton(const DRAWITEMSTRUCT* item);
    void createFonts();
    void layoutButtons();
    void updateThemeBrushes();

    HWND hwnd_ = nullptr;
    HWND openSettingsButton_ = nullptr;
    HWND dismissButton_ = nullptr;
    HFONT titleFont_ = nullptr;
    HFONT bodyFont_ = nullptr;
    HFONT badgeFont_ = nullptr;
    HBRUSH backgroundBrush_ = nullptr;
    int dpi_ = 96;
    bool highContrast_ = false;
#endif
    CompanionState state_{};
    bool autoReturnScheduled_ = false;
    std::function<void()> onOpenSettings_;
    std::function<void()> onDismiss_;
    std::function<void()> onReturnToApp_;
};

} // namespace graf::windows
