#include "WindowsPermissionCompanion.h"

#include "ShellPalette.h"
#include "WindowChrome.h"
#include "../Support/AppStrings.h"

#ifdef _WIN32
#include <dwmapi.h>
#pragma comment(lib, "dwmapi.lib")
#endif

#include <algorithm>
#include <utility>

namespace graf::windows {

CompanionRect computeCompanionPlacement(CompanionRect workArea, int dpi) noexcept {
    const int safeDpi = dpi > 0 ? dpi : 96;
    const auto scale = [safeDpi](int logical) noexcept {
        return (logical * safeDpi + 48) / 96;
    };
    const int width = std::min(scale(276), std::max(scale(240), workArea.width - scale(32)));
    const int height = std::min(scale(186), std::max(scale(156), workArea.height - scale(48)));
    const int margin = scale(20);
    const int x = workArea.x + std::max(0, workArea.width - width - margin);
    const int y = workArea.y + std::max(margin, (workArea.height - height) / 3);
    return {x, y, width, height};
}

WindowsPermissionCompanion::~WindowsPermissionCompanion() {
    close();
}

bool WindowsPermissionCompanion::visible() const noexcept {
#ifdef _WIN32
    return hwnd_ != nullptr && IsWindow(hwnd_) && IsWindowVisible(hwnd_);
#else
    return false;
#endif
}

#ifdef _WIN32
namespace {
constexpr wchar_t kCompanionClassName[] = L"GrafPermissionCompanionWindow";
constexpr UINT_PTR kCompanionAutoReturnTimer = 101;
constexpr int kOpenSettingsButtonId = 1001;
constexpr int kDismissButtonId = 1002;

COLORREF toColorRef(ShellColor color) noexcept {
    const auto r = static_cast<BYTE>((color.rgb >> 16) & 0xFF);
    const auto g = static_cast<BYTE>((color.rgb >> 8) & 0xFF);
    const auto b = static_cast<BYTE>(color.rgb & 0xFF);
    return RGB(r, g, b);
}

bool registerCompanionClass(HINSTANCE instance) {
    WNDCLASSEXW existing{};
    if (GetClassInfoExW(instance, kCompanionClassName, &existing)) return true;
    WNDCLASSEXW wc{};
    wc.cbSize = sizeof(wc);
    wc.style = CS_HREDRAW | CS_VREDRAW;
    wc.lpfnWndProc = &DefWindowProcW;
    wc.hInstance = instance;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.lpszClassName = kCompanionClassName;
    return RegisterClassExW(&wc) != 0;
}

CompanionRect activeMonitorWorkArea() noexcept {
    POINT cursor{};
    GetCursorPos(&cursor);
    const HMONITOR monitor = MonitorFromPoint(cursor, MONITOR_DEFAULTTOPRIMARY);
    MONITORINFO info{};
    info.cbSize = sizeof(info);
    if (monitor && GetMonitorInfoW(monitor, &info)) {
        return {
            info.rcWork.left,
            info.rcWork.top,
            info.rcWork.right - info.rcWork.left,
            info.rcWork.bottom - info.rcWork.top
        };
    }
    return {0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN)};
}
} // namespace

void WindowsPermissionCompanion::show(
    const CompanionState& state,
    std::function<void()> onOpenSettings,
    std::function<void()> onDismiss,
    std::function<void()> onReturnToApp) {
    state_ = state;
    if (state_.appDisplayName.empty()) state_.appDisplayName = L"GRAF";
    onOpenSettings_ = std::move(onOpenSettings);
    onDismiss_ = std::move(onDismiss);
    onReturnToApp_ = std::move(onReturnToApp);
    autoReturnScheduled_ = false;

    if (hwnd_ && IsWindow(hwnd_)) {
        update(state_);
        ShowWindow(hwnd_, SW_SHOWNOACTIVATE);
        return;
    }

    const HINSTANCE instance = GetModuleHandleW(nullptr);
    if (!registerCompanionClass(instance)) return;

    const auto workArea = activeMonitorWorkArea();
    dpi_ = 96;
    const auto initialRect = computeCompanionPlacement(workArea, dpi_);

    const std::wstring windowTitle(AppStrings::Text(StringId::CompanionWindowTitle));
    hwnd_ = CreateWindowExW(
        WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
        kCompanionClassName,
        windowTitle.c_str(),
        WS_POPUP,
        initialRect.x,
        initialRect.y,
        initialRect.width,
        initialRect.height,
        nullptr,
        nullptr,
        instance,
        this);
    if (!hwnd_) return;

    SetWindowLongPtrW(hwnd_, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(this));
    SetWindowLongPtrW(hwnd_, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(&WindowsPermissionCompanion::windowProc));

    static constexpr DWORD kDwmwaWindowCornerPreference = 33;
    const DWORD cornerPref = 2; // DWMWCP_ROUND
    (void)DwmSetWindowAttribute(hwnd_, kDwmwaWindowCornerPreference, &cornerPref, sizeof(cornerPref));

    const UINT windowDpi = GetDpiForWindow(hwnd_);
    if (windowDpi >= 72) {
        dpi_ = static_cast<int>(windowDpi);
        const auto scaledRect = computeCompanionPlacement(workArea, dpi_);
        SetWindowPos(hwnd_, HWND_TOPMOST, scaledRect.x, scaledRect.y, scaledRect.width, scaledRect.height,
            SWP_NOACTIVATE);
    }

    createFonts();

    const std::wstring openSettingsLabel(AppStrings::Text(StringId::CompanionOpenSettingsButton));
    openSettingsButton_ = CreateWindowExW(
        0, L"BUTTON", openSettingsLabel.c_str(),
        WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
        0, 0, 100, 28, hwnd_, reinterpret_cast<HMENU>(static_cast<INT_PTR>(kOpenSettingsButtonId)),
        instance, nullptr);
    const std::wstring dismissLabel(AppStrings::Text(StringId::CompanionDismissButton));
    dismissButton_ = CreateWindowExW(
        0, L"BUTTON", dismissLabel.c_str(),
        WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
        0, 0, 80, 28, hwnd_, reinterpret_cast<HMENU>(static_cast<INT_PTR>(kDismissButtonId)),
        instance, nullptr);
    if (bodyFont_) {
        SendMessageW(openSettingsButton_, WM_SETFONT, reinterpret_cast<WPARAM>(bodyFont_), TRUE);
        SendMessageW(dismissButton_, WM_SETFONT, reinterpret_cast<WPARAM>(bodyFont_), TRUE);
    }

    updateThemeBrushes();
    layoutButtons();
    if (openSettingsButton_) {
        ShowWindow(openSettingsButton_, state_.granted ? SW_HIDE : SW_SHOW);
    }
    ShowWindow(hwnd_, SW_SHOWNOACTIVATE);
    UpdateWindow(hwnd_);

    if (state_.granted && !autoReturnScheduled_) {
        autoReturnScheduled_ = true;
        SetTimer(hwnd_, kCompanionAutoReturnTimer, 1200, nullptr);
    }
}

void WindowsPermissionCompanion::update(const CompanionState& state) {
    const bool wasGranted = state_.granted;
    const bool themeChanged = state_.darkTheme != state.darkTheme || highContrast_ != shellHighContrast();
    state_ = state;
    if (state_.appDisplayName.empty()) state_.appDisplayName = L"GRAF";
    if (!hwnd_ || !IsWindow(hwnd_)) return;
    if (themeChanged) updateThemeBrushes();
    const std::wstring windowTitle(AppStrings::Text(StringId::CompanionWindowTitle));
    SetWindowTextW(hwnd_, windowTitle.c_str());
    if (openSettingsButton_) {
        const std::wstring openLabel(AppStrings::Text(StringId::CompanionOpenSettingsButton));
        SetWindowTextW(openSettingsButton_, openLabel.c_str());
        ShowWindow(openSettingsButton_, state_.granted ? SW_HIDE : SW_SHOW);
    }
    if (dismissButton_) {
        const std::wstring dismissLabel(AppStrings::Text(StringId::CompanionDismissButton));
        SetWindowTextW(dismissButton_, dismissLabel.c_str());
    }
    if (state_.granted && !wasGranted && !autoReturnScheduled_) {
        autoReturnScheduled_ = true;
        SetTimer(hwnd_, kCompanionAutoReturnTimer, 1200, nullptr);
    }
    RedrawWindow(hwnd_, nullptr, nullptr, RDW_INVALIDATE | RDW_ALLCHILDREN);
}

void WindowsPermissionCompanion::close() noexcept {
    autoReturnScheduled_ = false;
    if (hwnd_ && IsWindow(hwnd_)) {
        KillTimer(hwnd_, kCompanionAutoReturnTimer);
        SetWindowLongPtrW(hwnd_, GWLP_USERDATA, 0);
        DestroyWindow(hwnd_);
    }
    hwnd_ = nullptr;
    openSettingsButton_ = nullptr;
    dismissButton_ = nullptr;
    if (titleFont_) { DeleteObject(titleFont_); titleFont_ = nullptr; }
    if (bodyFont_) { DeleteObject(bodyFont_); bodyFont_ = nullptr; }
    if (badgeFont_) { DeleteObject(badgeFont_); badgeFont_ = nullptr; }
    if (backgroundBrush_) { DeleteObject(backgroundBrush_); backgroundBrush_ = nullptr; }
}

void WindowsPermissionCompanion::createFonts() {
    if (titleFont_) { DeleteObject(titleFont_); titleFont_ = nullptr; }
    if (bodyFont_) { DeleteObject(bodyFont_); bodyFont_ = nullptr; }
    if (badgeFont_) { DeleteObject(badgeFont_); badgeFont_ = nullptr; }
    DWORD textScale = 100, bytes = sizeof(textScale);
    if (RegGetValueW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Accessibility", L"TextScaleFactor",
        RRF_RT_REG_DWORD, nullptr, &textScale, &bytes) != ERROR_SUCCESS) textScale = 100;
    textScale = std::clamp<DWORD>(textScale, 100, 175);
    const auto scaleFont = [this, textScale](int px) {
        return MulDiv(MulDiv(px, dpi_, 96), static_cast<int>(textScale), 100);
    };
    titleFont_ = CreateFontW(-scaleFont(15), 0, 0, 0, FW_SEMIBOLD, FALSE, FALSE, FALSE,
        DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
        DEFAULT_PITCH | FF_SWISS, L"Segoe UI");
    bodyFont_ = CreateFontW(-scaleFont(13), 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE,
        DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
        DEFAULT_PITCH | FF_SWISS, L"Segoe UI");
    badgeFont_ = CreateFontW(-scaleFont(12), 0, 0, 0, FW_SEMIBOLD, FALSE, FALSE, FALSE,
        DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
        DEFAULT_PITCH | FF_SWISS, L"Segoe UI");
}

void WindowsPermissionCompanion::updateThemeBrushes() {
    if (backgroundBrush_) DeleteObject(backgroundBrush_);
    const bool hc = shellHighContrast();
    highContrast_ = hc;
    const COLORREF bg = hc ? GetSysColor(COLOR_WINDOW)
        : toColorRef(state_.darkTheme ? ShellNoticePaletteTokens::backgroundDark
                                      : ShellNoticePaletteTokens::backgroundLight);
    backgroundBrush_ = CreateSolidBrush(bg);
}

void WindowsPermissionCompanion::layoutButtons() {
    if (!hwnd_) return;
    RECT rc{};
    GetClientRect(hwnd_, &rc);
    const auto scale = [this](int px) { return MulDiv(px, dpi_, 96); };
    const int pad = scale(16);
    const int btnHeight = scale(30);
    const int y = std::max(pad, static_cast<int>(rc.bottom) - pad - btnHeight);
    const int dismissWidth = scale(84);
    const int openWidth = std::max(scale(130), static_cast<int>(rc.right) - 2 * pad - dismissWidth - scale(8));
    if (openSettingsButton_) {
        MoveWindow(openSettingsButton_, pad, y, openWidth, btnHeight, TRUE);
    }
    if (dismissButton_) {
        MoveWindow(dismissButton_, pad + openWidth + scale(8), y, dismissWidth, btnHeight, TRUE);
    }
}

LRESULT CALLBACK WindowsPermissionCompanion::windowProc(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam) {
    auto* self = reinterpret_cast<WindowsPermissionCompanion*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
    if (self) return self->handleMessage(message, wParam, lParam);
    return DefWindowProcW(hwnd, message, wParam, lParam);
}

LRESULT WindowsPermissionCompanion::handleMessage(UINT message, WPARAM wParam, LPARAM lParam) {
    switch (message) {
    case WM_MOUSEACTIVATE:
        // Keep focus inside Windows Settings when the user clicks the helper.
        return MA_NOACTIVATE;
    case WM_SIZE:
        layoutButtons();
        return 0;
    case WM_DPICHANGED: {
        const int newDpi = HIWORD(wParam);
        if (newDpi >= 72) {
            dpi_ = newDpi;
            createFonts();
            if (bodyFont_) {
                if (openSettingsButton_) SendMessageW(openSettingsButton_, WM_SETFONT, reinterpret_cast<WPARAM>(bodyFont_), FALSE);
                if (dismissButton_) SendMessageW(dismissButton_, WM_SETFONT, reinterpret_cast<WPARAM>(bodyFont_), FALSE);
            }
        }
        if (const auto* suggested = reinterpret_cast<const RECT*>(lParam)) {
            SetWindowPos(hwnd_, HWND_TOPMOST, suggested->left, suggested->top,
                         suggested->right - suggested->left, suggested->bottom - suggested->top,
                         SWP_NOACTIVATE);
        }
        layoutButtons();
        RedrawWindow(hwnd_, nullptr, nullptr, RDW_INVALIDATE | RDW_ALLCHILDREN);
        return 0;
    }
    case WM_SYSCOLORCHANGE:
    case WM_SETTINGCHANGE:
        updateThemeBrushes();
        RedrawWindow(hwnd_, nullptr, nullptr, RDW_INVALIDATE | RDW_ALLCHILDREN);
        return 0;
    case WM_DRAWITEM: {
        const auto* item = reinterpret_cast<const DRAWITEMSTRUCT*>(lParam);
        if (item && item->CtlType == ODT_BUTTON) {
            paintButton(item);
            return TRUE;
        }
        return FALSE;
    }
    case WM_ERASEBKGND:
        return 1;
    case WM_PAINT: {
        PAINTSTRUCT ps{};
        HDC hdc = BeginPaint(hwnd_, &ps);
        paint(hdc);
        EndPaint(hwnd_, &ps);
        return 0;
    }
    case WM_COMMAND: {
        const int id = LOWORD(wParam);
        if (id == kOpenSettingsButtonId && onOpenSettings_) {
            onOpenSettings_();
            return 0;
        }
        if (id == kDismissButtonId) {
            auto dismiss = onDismiss_;
            close();
            if (dismiss) dismiss();
            return 0;
        }
        return 0;
    }
    case WM_TIMER:
        if (wParam == kCompanionAutoReturnTimer) {
            auto onReturn = onReturnToApp_;
            close();
            if (onReturn) onReturn();
            return 0;
        }
        return 0;
    default:
        return DefWindowProcW(hwnd_, message, wParam, lParam);
    }
}

void WindowsPermissionCompanion::paintButton(const DRAWITEMSTRUCT* item) {
    if (!item) return;
    const auto scale = [this](int px) { return MulDiv(px, dpi_, 96); };
    const bool hc = shellHighContrast();
    const bool primary = static_cast<int>(item->CtlID) == kOpenSettingsButtonId;
    const bool pressed = (item->itemState & ODS_SELECTED) != 0;
    const COLORREF cardBg = hc ? GetSysColor(COLOR_WINDOW)
        : toColorRef(state_.darkTheme ? ShellNoticePaletteTokens::backgroundDark
                                      : ShellNoticePaletteTokens::backgroundLight);
    if (auto clearBrush = CreateSolidBrush(cardBg)) {
        FillRect(item->hDC, &item->rcItem, clearBrush);
        DeleteObject(clearBrush);
    }
    COLORREF fill = primary
        ? (hc ? GetSysColor(COLOR_HIGHLIGHT)
              : toColorRef(state_.darkTheme ? ShellNoticePaletteTokens::accentDark
                                            : ShellNoticePaletteTokens::accentLight))
        : (hc ? GetSysColor(COLOR_BTNFACE)
              : (state_.darkTheme ? RGB(42, 46, 52) : RGB(240, 242, 245)));
    if (pressed && !hc) {
        const auto step = [](BYTE c, int d) -> BYTE {
            const int v = static_cast<int>(c) + d;
            return static_cast<BYTE>(v < 0 ? 0 : (v > 255 ? 255 : v));
        };
        const int delta = state_.darkTheme ? -14 : -18;
        fill = RGB(step(GetRValue(fill), delta), step(GetGValue(fill), delta), step(GetBValue(fill), delta));
    }
    const COLORREF borderCol = hc ? GetSysColor(COLOR_WINDOWTEXT)
        : primary ? fill
        : toColorRef(state_.darkTheme ? ShellNoticePaletteTokens::borderDark
                                      : ShellNoticePaletteTokens::borderLight);
    const COLORREF textCol = primary
        ? (hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : RGB(255, 255, 255))
        : (hc ? GetSysColor(COLOR_BTNTEXT)
              : toColorRef(state_.darkTheme ? ShellNoticePaletteTokens::foregroundDark
                                            : ShellNoticePaletteTokens::foregroundLight));

    auto brush = CreateSolidBrush(fill);
    auto pen = CreatePen(PS_SOLID, (std::max)(1, scale(1)), borderCol);
    auto oldB = SelectObject(item->hDC, brush);
    auto oldP = SelectObject(item->hDC, pen);
    const int radius = scale(12);
    RoundRect(item->hDC, item->rcItem.left, item->rcItem.top, item->rcItem.right, item->rcItem.bottom, radius, radius);
    wchar_t text[256]{};
    GetWindowTextW(item->hwndItem, text, 256);
    auto oldFont = SelectObject(item->hDC, bodyFont_ ? bodyFont_ : GetStockObject(DEFAULT_GUI_FONT));
    SetBkMode(item->hDC, TRANSPARENT);
    SetTextColor(item->hDC, textCol);
    RECT tr = item->rcItem;
    InflateRect(&tr, -scale(8), 0);
    DrawTextW(item->hDC, text, -1, &tr, DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS | DT_NOPREFIX);
    if (item->itemState & ODS_FOCUS) {
        RECT fr = item->rcItem;
        InflateRect(&fr, -scale(2), -scale(2));
        DrawFocusRect(item->hDC, &fr);
    }
    SelectObject(item->hDC, oldFont);
    SelectObject(item->hDC, oldP);
    SelectObject(item->hDC, oldB);
    DeleteObject(pen);
    DeleteObject(brush);
}

void WindowsPermissionCompanion::paint(HDC hdc) {
    RECT rc{};
    GetClientRect(hwnd_, &rc);
    if (backgroundBrush_) {
        FillRect(hdc, &rc, backgroundBrush_);
    }

    const auto scale = [this](int px) { return MulDiv(px, dpi_, 96); };
    const int pad = scale(16);
    const bool hc = shellHighContrast();
    const COLORREF fg = hc ? GetSysColor(COLOR_WINDOWTEXT)
        : toColorRef(state_.darkTheme ? ShellNoticePaletteTokens::foregroundDark
                                      : ShellNoticePaletteTokens::foregroundLight);
    const COLORREF border = hc ? GetSysColor(COLOR_WINDOWTEXT)
        : toColorRef(state_.darkTheme ? ShellNoticePaletteTokens::borderDark
                                      : ShellNoticePaletteTokens::borderLight);
    const COLORREF accent = hc ? GetSysColor(COLOR_HIGHLIGHT)
        : toColorRef(state_.darkTheme ? ShellNoticePaletteTokens::accentDark
                                      : ShellNoticePaletteTokens::accentLight);

    HPEN borderPen = CreatePen(PS_SOLID, 1, border);
    HGDIOBJ oldPen = SelectObject(hdc, borderPen);
    HGDIOBJ oldBrush = SelectObject(hdc, GetStockObject(NULL_BRUSH));
    const int corner = scale(16);
    RoundRect(hdc, rc.left, rc.top, rc.right, rc.bottom, corner, corner);
    SelectObject(hdc, oldBrush);
    SelectObject(hdc, oldPen);
    DeleteObject(borderPen);

    SetBkMode(hdc, TRANSPARENT);
    int y = pad;

    HGDIOBJ oldFont = SelectObject(hdc, badgeFont_ ? badgeFont_ : GetStockObject(DEFAULT_GUI_FONT));
    SetTextColor(hdc, accent);
    RECT badgeRc{pad, y, rc.right - pad, y + scale(18)};
    const std::wstring badge(AppStrings::Text(state_.granted ? StringId::CompanionBadgeDone : StringId::CompanionBadgeHelper));
    DrawTextW(hdc, badge.c_str(), -1, &badgeRc, DT_LEFT | DT_SINGLELINE | DT_END_ELLIPSIS);
    y += scale(22);

    SelectObject(hdc, titleFont_ ? titleFont_ : GetStockObject(DEFAULT_GUI_FONT));
    SetTextColor(hdc, fg);
    RECT titleRc{pad, y, rc.right - pad, y + scale(26)};
    const std::wstring title = state_.granted
        ? std::wstring(AppStrings::Text(StringId::CompanionTitleGranted))
        : AppStrings::Format(StringId::CompanionTitleEnableApp, {state_.appDisplayName});
    DrawTextW(hdc, title.c_str(), -1, &titleRc, DT_LEFT | DT_SINGLELINE | DT_END_ELLIPSIS);
    y += scale(30);

    SelectObject(hdc, bodyFont_ ? bodyFont_ : GetStockObject(DEFAULT_GUI_FONT));
    RECT bodyRc{pad, y, rc.right - pad, rc.bottom - scale(52)};
    const std::wstring body = state_.granted
        ? std::wstring(AppStrings::Text(StringId::CompanionBodyGranted))
        : AppStrings::Format(StringId::CompanionBodyWaiting, {state_.appDisplayName});
    DrawTextW(hdc, body.c_str(), -1, &bodyRc, DT_LEFT | DT_WORDBREAK);

    SelectObject(hdc, oldFont);
}

#else

void WindowsPermissionCompanion::show(
    const CompanionState& state,
    std::function<void()> onOpenSettings,
    std::function<void()> onDismiss,
    std::function<void()> onReturnToApp) {
    state_ = state;
    onOpenSettings_ = std::move(onOpenSettings);
    onDismiss_ = std::move(onDismiss);
    onReturnToApp_ = std::move(onReturnToApp);
}

void WindowsPermissionCompanion::update(const CompanionState& state) {
    state_ = state;
}

void WindowsPermissionCompanion::close() noexcept {
    autoReturnScheduled_ = false;
}

#endif

} // namespace graf::windows
