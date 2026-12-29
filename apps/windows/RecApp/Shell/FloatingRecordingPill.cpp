#include "FloatingRecordingPill.h"

#include "../Support/AppStrings.h"

#include <algorithm>
#include <cmath>
#include <string>

#ifdef _WIN32
#include "ShellPalette.h"
#include "WindowChrome.h"
#include <windows.h>
#include <windowsx.h>
#include <commctrl.h>
#include <oleacc.h>
#include <cwchar>
#include <vector>
#ifdef _MSC_VER
#pragma comment(lib, "Comctl32.lib")
#endif
#endif

namespace graf::windows {

int FloatingPillLayout::scale(int dip, int dpi) noexcept {
    const int safeDpi = dpi > 0 ? dpi : 96;
    return (dip * safeDpi + 48) / 96;
}

NoticeRect FloatingPillLayout::defaultFrame(NoticeRect workArea, int dpi) noexcept {
    const int w = scale(kPillWidthDip, dpi);
    const int h = scale(kPillHeightDip, dpi);
    const int margin = scale(kDefaultMarginDip, dpi);
    const int x = workArea.x + workArea.width - w - margin;
    // По высоте чуть выше центра — не перекрывает нижнюю панель Zoom и верхнюю карточку уведомлений.
    const int y = workArea.y + static_cast<int>(std::lround((workArea.height - h) * 0.44));
    return clampOrigin(x, y, workArea, dpi);
}

NoticeRect FloatingPillLayout::clampOrigin(int x, int y, NoticeRect workArea, int dpi) noexcept {
    const int w = scale(kPillWidthDip, dpi);
    const int h = scale(kPillHeightDip, dpi);
    const int maxX = (std::max)(workArea.x, workArea.x + workArea.width - w);
    const int maxY = (std::max)(workArea.y, workArea.y + workArea.height - h);
    return {
        (std::min)((std::max)(x, workArea.x), maxX),
        (std::min)((std::max)(y, workArea.y), maxY),
        w,
        h,
    };
}

NoticeRect FloatingPillLayout::snappedFrame(int x, int y, NoticeRect workArea, int dpi) noexcept {
    auto rect = clampOrigin(x, y, workArea, dpi);
    const int margin = scale(kDefaultMarginDip, dpi);
    const int threshold = scale(kSnapThresholdDip, dpi);
    const int distLeft = rect.x - workArea.x;
    const int distRight = (workArea.x + workArea.width) - (rect.x + rect.width);
    if (distLeft <= threshold && distLeft <= distRight) {
        rect.x = workArea.x + (std::min)(margin, (std::max)(0, workArea.width - rect.width));
    } else if (distRight <= threshold) {
        rect.x = (std::max)(workArea.x, workArea.x + workArea.width - rect.width - margin);
    }
    return clampOrigin(rect.x, rect.y, workArea, dpi);
}

NoticeRect FloatingPillLayout::calloutFrame(
    NoticeRect pillFrame,
    NoticeRect workArea,
    int dpi,
    int widthPx,
    int heightPx) noexcept {
    const int gap = scale(kCalloutGapDip, dpi);
    const int pad = scale(8, dpi);
    const int maxAvailW = (std::max)(1, workArea.width - pad * 2);
    const int maxAvailH = (std::max)(1, workArea.height - pad * 2);
    const int w = (std::min)(maxAvailW, widthPx > 0 ? widthPx : scale(kCalloutWidthDip, dpi));
    const int h = (std::min)(maxAvailH, heightPx > 0 ? heightPx : scale(kCalloutHeightDip, dpi));
    const int pillMidX = pillFrame.x + pillFrame.width / 2;
    const int workMidX = workArea.x + workArea.width / 2;
    int x = pillMidX >= workMidX ? pillFrame.x - gap - w : pillFrame.x + pillFrame.width + gap;
    const int maxX = (std::max)(workArea.x + pad, workArea.x + workArea.width - w - pad);
    x = (std::min)((std::max)(x, workArea.x + pad), maxX);
    int y = pillFrame.y + (pillFrame.height - h) / 2;
    const int maxY = (std::max)(workArea.y + pad, workArea.y + workArea.height - h - pad);
    y = (std::min)((std::max)(y, workArea.y + pad), maxY);
    return {x, y, w, h};
}

bool FloatingPillLayout::shouldShow(SessionState state, bool hiddenForSession) noexcept {
    if (hiddenForSession) return false;
    return state == SessionState::starting ||
           state == SessionState::recording ||
           state == SessionState::paused ||
           state == SessionState::degraded;
}

std::wstring FloatingPillLayout::formatElapsed(std::uint64_t seconds) {
    const auto hours = seconds / 3600;
    const auto minutes = (seconds % 3600) / 60;
    const auto rest = seconds % 60;
    const auto pad2 = [](std::uint64_t v) {
        return v < 10 ? L"0" + std::to_wstring(v) : std::to_wstring(v);
    };
    if (hours > 0) {
        return std::to_wstring(hours) + L":" + pad2(minutes) + L":" + pad2(rest);
    }
    return std::to_wstring(minutes) + L":" + pad2(rest);
}

#ifdef _WIN32
namespace {

constexpr wchar_t kPillClassName[] = L"GRAF.FloatingRecordingPill";
constexpr wchar_t kCalloutClassName[] = L"GRAF.FloatingRecordingCallout";
constexpr wchar_t kPositionRegKey[] = L"Software\\GRAF\\Windows\\Capture";
constexpr wchar_t kPositionRegX[] = L"FloatingPillX";
constexpr wchar_t kPositionRegY[] = L"FloatingPillY";
constexpr UINT_PTR kPulseTimerId = 1;
constexpr UINT_PTR kCalloutTimerId = 2;
constexpr UINT kMenuToggleMic = 1;
constexpr UINT kMenuStop = 2;
constexpr UINT kMenuOpen = 3;
constexpr UINT kMenuReset = 4;
constexpr UINT kMenuHide = 5;
constexpr int kCtrlMicButton = 101;
constexpr int kCtrlStopButton = 102;

#ifndef WDA_EXCLUDEFROMCAPTURE
#define WDA_EXCLUDEFROMCAPTURE 0x00000011
#endif

struct SavedPillPos {
    bool present = false;
    int x = 0;
    int y = 0;
};

SavedPillPos loadSavedPosition() noexcept {
    SavedPillPos result;
    DWORD x = 0, y = 0, bytes = sizeof(DWORD);
    if (RegGetValueW(HKEY_CURRENT_USER, kPositionRegKey, kPositionRegX,
                     RRF_RT_REG_DWORD, nullptr, &x, &bytes) == ERROR_SUCCESS) {
        bytes = sizeof(DWORD);
        if (RegGetValueW(HKEY_CURRENT_USER, kPositionRegKey, kPositionRegY,
                         RRF_RT_REG_DWORD, nullptr, &y, &bytes) == ERROR_SUCCESS) {
            result.present = true;
            result.x = static_cast<int>(x);
            result.y = static_cast<int>(y);
        }
    }
    return result;
}

void savePosition(int x, int y) noexcept {
    HKEY key = nullptr;
    if (RegCreateKeyExW(HKEY_CURRENT_USER, kPositionRegKey, 0, nullptr, 0,
                        KEY_SET_VALUE, nullptr, &key, nullptr) != ERROR_SUCCESS) {
        return;
    }
    const DWORD dx = static_cast<DWORD>(x);
    const DWORD dy = static_cast<DWORD>(y);
    (void)RegSetValueExW(key, kPositionRegX, 0, REG_DWORD, reinterpret_cast<const BYTE*>(&dx), sizeof(dx));
    (void)RegSetValueExW(key, kPositionRegY, 0, REG_DWORD, reinterpret_cast<const BYTE*>(&dy), sizeof(dy));
    RegCloseKey(key);
}

void clearSavedPosition() noexcept {
    HKEY key = nullptr;
    if (RegOpenKeyExW(HKEY_CURRENT_USER, kPositionRegKey, 0, KEY_SET_VALUE, &key) == ERROR_SUCCESS) {
        (void)RegDeleteValueW(key, kPositionRegX);
        (void)RegDeleteValueW(key, kPositionRegY);
        RegCloseKey(key);
    }
}

bool animationsEnabled() noexcept {
    BOOL enabled = TRUE;
    if (SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &enabled, 0)) {
        return enabled != FALSE;
    }
    return true;
}

NoticeRect workAreaForPoint(POINT pt) noexcept {
    MONITORINFO info{};
    info.cbSize = sizeof(info);
    if (GetMonitorInfoW(MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST), &info)) {
        return {info.rcWork.left, info.rcWork.top,
                info.rcWork.right - info.rcWork.left, info.rcWork.bottom - info.rcWork.top};
    }
    return {0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN)};
}

NoticeRect workAreaForWindow(HWND hwnd) noexcept {
    MONITORINFO info{};
    info.cbSize = sizeof(info);
    if (hwnd && GetMonitorInfoW(MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), &info)) {
        return {info.rcWork.left, info.rcWork.top,
                info.rcWork.right - info.rcWork.left, info.rcWork.bottom - info.rcWork.top};
    }
    return workAreaForPoint({0, 0});
}

int dpiForPoint(POINT pt) noexcept {
    const auto monitor = MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST);
    if (monitor) {
        using GetDpiForMonitorFn = HRESULT(WINAPI*)(HMONITOR, int, UINT*, UINT*);
        static const auto getDpiForMonitor = []() -> GetDpiForMonitorFn {
            const HMODULE shcore = LoadLibraryW(L"Shcore.dll");
            if (!shcore) return nullptr;
            return reinterpret_cast<GetDpiForMonitorFn>(
                reinterpret_cast<void*>(GetProcAddress(shcore, "GetDpiForMonitor")));
        }();
        if (getDpiForMonitor) {
            UINT dpiX = 0, dpiY = 0;
            if (SUCCEEDED(getDpiForMonitor(monitor, 0 /* MDT_EFFECTIVE_DPI */, &dpiX, &dpiY)) && dpiX > 0) {
                return static_cast<int>(dpiX);
            }
        }
        const auto dc = GetDC(nullptr);
        if (dc) {
            const int dpi = GetDeviceCaps(dc, LOGPIXELSX);
            ReleaseDC(nullptr, dc);
            if (dpi > 0) return dpi;
        }
    }
    return 96;
}

COLORREF paletteColor(const wchar_t* key, COLORREF fallback, bool dark) {
    const std::uint32_t fallbackRgb =
        (static_cast<std::uint32_t>(GetRValue(fallback)) << 16) |
        (static_cast<std::uint32_t>(GetGValue(fallback)) << 8) |
        static_cast<std::uint32_t>(GetBValue(fallback));
    const auto rgb = shellPaletteBlendedRgb(key, L"GrafPanelBrush", dark, fallbackRgb);
    return RGB((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF);
}

COLORREF adjustLuminance(COLORREF color, int delta) noexcept {
    const auto clampByte = [](int v) noexcept -> BYTE {
        return static_cast<BYTE>(v < 0 ? 0 : (v > 255 ? 255 : v));
    };
    return RGB(
        clampByte(static_cast<int>(GetRValue(color)) + delta),
        clampByte(static_cast<int>(GetGValue(color)) + delta),
        clampByte(static_cast<int>(GetBValue(color)) + delta));
}

struct OwnerDrawMenuItem {
    MSAAMENUINFO accessibility{};
    std::wstring text;
    bool separator = false;
    bool disabled = false;
    COLORREF background = 0;
    COLORREF textColor = 0;
    COLORREF mutedColor = 0;
    COLORREF selectedColor = 0;
    COLORREF selectedTextColor = 0;
    COLORREF lineColor = 0;
    HFONT font = nullptr;
    int dpi = 96;
};

} // namespace

struct FloatingRecordingPill::Impl {
    FloatingRecordingPill& owner;
    HWND window = nullptr;
    HWND calloutWindow = nullptr;
    HWND tooltip = nullptr;
    HWND micButton = nullptr;
    HWND stopButton = nullptr;
    bool isDark = true;
    bool isVisible = false;
    bool hovered = false;
    bool trackingMouse = false;
    int hoveredButton = 0; // 0 = нет, 1 = микрофон, 2 = стоп
    bool dragging = false;
    bool didMove = false;
    bool pulseHigh = true;
    int focusedButton = 0; // 0 = нет, 1 = микрофон, 2 = стоп
    POINT dragStartCursor{};
    POINT dragStartWindow{};
    FloatingPillState state;
    std::string lastSessionId;
    bool hiddenForSession = false;
    std::uint64_t lastNoticeSequence = 0;
    FloatingPillNotice activeNotice;
    int lastCalloutWidth = 0;
    int lastCalloutHeight = 0;
    std::wstring lastTooltipText;
    std::wstring lastMicTooltipText;
    std::wstring lastStopTooltipText;

    explicit Impl(FloatingRecordingPill& ownerRef) : owner(ownerRef) {}
    ~Impl() { destroyWindows(); }

    int currentDpi() const noexcept {
        if (window) {
            const UINT dpi = GetDpiForWindow(window);
            if (dpi > 0) return static_cast<int>(dpi);
        }
        return 96;
    }

    RECT micButtonRect() const noexcept {
        const int dpi = currentDpi();
        const int w = FloatingPillLayout::scale(FloatingPillLayout::kPillWidthDip, dpi);
        const int size = FloatingPillLayout::scale(36, dpi);
        const int left = (w - size) / 2;
        const int top = FloatingPillLayout::scale(56, dpi);
        return {left, top, left + size, top + size};
    }

    RECT stopButtonRect() const noexcept {
        const int dpi = currentDpi();
        const int w = FloatingPillLayout::scale(FloatingPillLayout::kPillWidthDip, dpi);
        const int size = FloatingPillLayout::scale(30, dpi);
        const int left = (w - size) / 2;
        const int top = FloatingPillLayout::scale(104, dpi);
        return {left, top, left + size, top + size};
    }

    RECT logoRect() const noexcept {
        const int dpi = currentDpi();
        const int w = FloatingPillLayout::scale(FloatingPillLayout::kPillWidthDip, dpi);
        const int size = FloatingPillLayout::scale(28, dpi);
        const int left = (w - size) / 2;
        const int top = FloatingPillLayout::scale(19, dpi);
        return {left, top, left + size, top + size};
    }

    bool canToggleMic() const noexcept {
        return !state.privacyPending &&
               (state.state == SessionState::recording || state.state == SessionState::paused);
    }

    bool ensureWindows() {
        const auto instance = GetModuleHandleW(nullptr);
        if (!window) {
            WNDCLASSW wc{};
            wc.lpfnWndProc = &Impl::pillWindowProc;
            wc.hInstance = instance;
            wc.lpszClassName = kPillClassName;
            wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
            if (!RegisterClassW(&wc) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) {
                return false;
            }
            const auto saved = loadSavedPosition();
            const POINT probe{saved.present ? saved.x : 0, saved.present ? saved.y : 0};
            const auto work = workAreaForPoint(probe);
            const int dpi = dpiForPoint(probe);
            const auto rect = saved.present
                ? FloatingPillLayout::snappedFrame(saved.x, saved.y, work, dpi)
                : FloatingPillLayout::defaultFrame(work, dpi);
            const std::wstring pillTitle(AppStrings::Text(StringId::PillWindowTitle));
            window = CreateWindowExW(
                WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                kPillClassName,
                pillTitle.c_str(),
                WS_POPUP,
                rect.x, rect.y, rect.width, rect.height,
                nullptr, nullptr, instance, this);
            if (!window) return false;
            // Скрываем плавающую кнопку от демонстрации экрана (Zoom / Teams / Meet).
            (void)SetWindowDisplayAffinity(window, WDA_EXCLUDEFROMCAPTURE);
            applyRoundedRegion(window, rect.width, rect.height,
                               FloatingPillLayout::scale(24, currentDpi()));
            const auto micRect = micButtonRect();
            const std::wstring muteLabel(AppStrings::Text(StringId::CommonMuteMicrophone));
            micButton = CreateWindowExW(
                0, L"BUTTON", muteLabel.c_str(),
                WS_CHILD | WS_VISIBLE | BS_OWNERDRAW | WS_TABSTOP,
                micRect.left, micRect.top, micRect.right - micRect.left, micRect.bottom - micRect.top,
                window, reinterpret_cast<HMENU>(static_cast<INT_PTR>(kCtrlMicButton)), instance, nullptr);
            const auto stopRect = stopButtonRect();
            const std::wstring stopLabel(AppStrings::Text(StringId::CommonStopRecording));
            stopButton = CreateWindowExW(
                0, L"BUTTON", stopLabel.c_str(),
                WS_CHILD | WS_VISIBLE | BS_OWNERDRAW | WS_TABSTOP,
                stopRect.left, stopRect.top, stopRect.right - stopRect.left, stopRect.bottom - stopRect.top,
                window, reinterpret_cast<HMENU>(static_cast<INT_PTR>(kCtrlStopButton)), instance, nullptr);
            wireButton(micButton);
            wireButton(stopButton);
            setupTooltip();
        }
        if (!calloutWindow) {
            WNDCLASSW wc{};
            wc.lpfnWndProc = &Impl::calloutWindowProc;
            wc.hInstance = instance;
            wc.lpszClassName = kCalloutClassName;
            wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
            if (RegisterClassW(&wc) || GetLastError() == ERROR_CLASS_ALREADY_EXISTS) {
                calloutWindow = CreateWindowExW(
                    WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT,
                    kCalloutClassName,
                    L"",
                    WS_POPUP,
                    0, 0, 10, 10,
                    nullptr, nullptr, instance, this);
                if (calloutWindow) {
                    (void)SetWindowDisplayAffinity(calloutWindow, WDA_EXCLUDEFROMCAPTURE);
                }
            }
        }
        return true;
    }

    static void applyRoundedRegion(HWND hwnd, int w, int h, int radius) noexcept {
        if (!hwnd || w <= 0 || h <= 0) return;
        const auto region = CreateRoundRectRgn(0, 0, w + 1, h + 1, radius * 2, radius * 2);
        if (region) {
            if (!SetWindowRgn(hwnd, region, TRUE)) {
                DeleteObject(region);
            }
        }
    }

    void setupTooltip() {
        if (!window || tooltip) return;
        tooltip = CreateWindowExW(WS_EX_TOPMOST, TOOLTIPS_CLASSW, nullptr,
                                  WS_POPUP | TTS_ALWAYSTIP | TTS_NOPREFIX,
                                  CW_USEDEFAULT, CW_USEDEFAULT, CW_USEDEFAULT, CW_USEDEFAULT,
                                  window, nullptr, GetModuleHandleW(nullptr), nullptr);
        if (!tooltip) return;
        const auto addTool = [this](HWND target, const wchar_t* initialText) {
            if (!target) return;
            TOOLINFOW ti{};
            ti.cbSize = sizeof(ti);
            ti.uFlags = TTF_IDISHWND | TTF_SUBCLASS;
            ti.hwnd = window;
            ti.uId = reinterpret_cast<UINT_PTR>(target);
            ti.lpszText = const_cast<LPWSTR>(initialText);
            SendMessageW(tooltip, TTM_ADDTOOLW, 0, reinterpret_cast<LPARAM>(&ti));
        };
        addTool(window, L"GRAF");
        addTool(micButton, L"GRAF");
        addTool(stopButton, L"GRAF");
    }

    void layoutButtons() noexcept {
        if (micButton) {
            const auto r = micButtonRect();
            SetWindowPos(micButton, nullptr, r.left, r.top, r.right - r.left, r.bottom - r.top,
                         SWP_NOZORDER | SWP_NOACTIVATE);
        }
        if (stopButton) {
            const auto r = stopButtonRect();
            SetWindowPos(stopButton, nullptr, r.left, r.top, r.right - r.left, r.bottom - r.top,
                         SWP_NOZORDER | SWP_NOACTIVATE);
        }
    }

    void syncChildButtons() noexcept {
        const bool paused = state.state == SessionState::paused;
        const bool degraded = state.state == SessionState::degraded;
        if (window) {
            try {
                const std::wstring title(AppStrings::Text(StringId::PillWindowTitle));
                SetWindowTextW(window, title.c_str());
            } catch (...) {}
        }
        if (micButton) {
            try {
                const std::wstring label(AppStrings::Text(degraded
                    ? StringId::PillMicUnavailable
                    : paused ? StringId::CommonUnmuteMicrophone : StringId::CommonMuteMicrophone));
                SetWindowTextW(micButton, label.c_str());
            } catch (...) {}
            EnableWindow(micButton, canToggleMic() ? TRUE : FALSE);
            InvalidateRect(micButton, nullptr, FALSE);
        }
        if (stopButton) {
            try {
                const std::wstring stopLabel(AppStrings::Text(StringId::CommonStopRecording));
                SetWindowTextW(stopButton, stopLabel.c_str());
            } catch (...) {}
            EnableWindow(stopButton, state.stopAvailable ? TRUE : FALSE);
            InvalidateRect(stopButton, nullptr, FALSE);
        }
    }

    void updateTooltip() {
        if (!tooltip || !window) return;
        const auto elapsed = FloatingPillLayout::formatElapsed(state.elapsedSeconds);
        const std::wstring hotkey = state.hotkeyLabel.empty() ? L"" : (L" (" + state.hotkeyLabel + L")");
        std::wstring text;
        if (state.state == SessionState::paused) {
            const StringId id = state.muteScope == MicrophoneMuteScope::recordingOnly
                ? StringId::PillTooltipPausedRecordingOnly
                : state.muteScope == MicrophoneMuteScope::externalUnmuteConflict
                    ? StringId::PillTooltipPausedExternalConflict
                    : state.muteScope == MicrophoneMuteScope::none
                        ? StringId::PillTooltipPausedSystemAudio
                        : StringId::PillTooltipPausedEverywhere;
            text = AppStrings::Format(id, {elapsed, hotkey});
        } else if (state.state == SessionState::degraded) {
            text = AppStrings::Format(StringId::PillTooltipDegraded, {elapsed});
        } else if (state.state == SessionState::starting) {
            text = std::wstring(AppStrings::Text(StringId::IndicatorStartingEllipsis));
        } else {
            text = AppStrings::Format(StringId::PillTooltipRecording, {elapsed, hotkey});
        }
        const auto updateTool = [this](HWND target, std::wstring& cache, const std::wstring& value) {
            if (!target || value == cache) return;
            cache = value;
            TOOLINFOW ti{};
            ti.cbSize = sizeof(ti);
            ti.uFlags = TTF_IDISHWND;
            ti.hwnd = window;
            ti.uId = reinterpret_cast<UINT_PTR>(target);
            ti.lpszText = cache.data();
            SendMessageW(tooltip, TTM_UPDATETIPTEXTW, 0, reinterpret_cast<LPARAM>(&ti));
        };
        updateTool(window, lastTooltipText, text);
        const bool paused = state.state == SessionState::paused;
        const bool degraded = state.state == SessionState::degraded;
        const std::wstring micTip = degraded
            ? std::wstring(AppStrings::Text(StringId::PillMicUnavailable))
            : std::wstring(AppStrings::Text(paused ? StringId::CommonUnmuteMicrophone : StringId::CommonMuteMicrophone)) + hotkey;
        updateTool(micButton, lastMicTooltipText, micTip);
        updateTool(stopButton, lastStopTooltipText, std::wstring(AppStrings::Text(StringId::CommonStopRecording)));
    }

    void destroyWindows() noexcept {
        if (window) {
            KillTimer(window, kPulseTimerId);
            KillTimer(window, kCalloutTimerId);
        }
        if (tooltip) { DestroyWindow(tooltip); tooltip = nullptr; }
        if (calloutWindow) { DestroyWindow(calloutWindow); calloutWindow = nullptr; }
        micButton = nullptr;
        stopButton = nullptr;
        if (window) { DestroyWindow(window); window = nullptr; }
        isVisible = false;
        hovered = false;
        trackingMouse = false;
        hoveredButton = 0;
        lastTooltipText.clear();
        lastMicTooltipText.clear();
        lastStopTooltipText.clear();
    }

    void syncPulseTimer() noexcept {
        if (!window) return;
        const bool shouldPulse = isVisible && animationsEnabled() &&
            (state.state == SessionState::recording || state.state == SessionState::paused ||
             state.state == SessionState::degraded);
        if (shouldPulse) {
            (void)SetTimer(window, kPulseTimerId, 900, nullptr);
        } else {
            KillTimer(window, kPulseTimerId);
            pulseHigh = true;
        }
    }

    void positionOnShow() {
        if (!window) return;
        const auto saved = loadSavedPosition();
        const POINT probe{saved.present ? saved.x : 0, saved.present ? saved.y : 0};
        const auto work = workAreaForPoint(probe);
        const int dpi = dpiForPoint(probe);
        const auto rect = saved.present
            ? FloatingPillLayout::snappedFrame(saved.x, saved.y, work, dpi)
            : FloatingPillLayout::defaultFrame(work, dpi);
        SetWindowPos(window, HWND_TOPMOST, rect.x, rect.y, rect.width, rect.height,
                     SWP_NOACTIVATE | SWP_SHOWWINDOW);
        applyRoundedRegion(window, rect.width, rect.height,
                           FloatingPillLayout::scale(24, currentDpi()));
    }

    SIZE measureCalloutSize(const FloatingPillNotice& notice, int dpi) const noexcept {
        const int padX = FloatingPillLayout::scale(14, dpi);
        const int padY = FloatingPillLayout::scale(10, dpi);
        const int dotSpace = FloatingPillLayout::scale(18, dpi);
        const int minW = FloatingPillLayout::scale(FloatingPillLayout::kCalloutMinWidthDip, dpi);
        const int maxW = FloatingPillLayout::scale(FloatingPillLayout::kCalloutMaxWidthDip, dpi);
        const int maxTextW = (std::max)(120, maxW - padX * 2 - dotSpace);
        const int minH = FloatingPillLayout::scale(FloatingPillLayout::kCalloutHeightDip, dpi);

        HDC dc = GetDC(calloutWindow ? calloutWindow : window);
        if (!dc) return {FloatingPillLayout::scale(FloatingPillLayout::kCalloutWidthDip, dpi), minH};

        NONCLIENTMETRICSW metrics{};
        metrics.cbSize = sizeof(metrics);
        (void)SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, sizeof(metrics), &metrics, 0, static_cast<UINT>(dpi));
        metrics.lfMessageFont.lfHeight = -FloatingPillLayout::scale(13, dpi);
        metrics.lfMessageFont.lfWeight = FW_SEMIBOLD;
        const auto titleFont = CreateFontIndirectW(&metrics.lfMessageFont);
        metrics.lfMessageFont.lfHeight = -FloatingPillLayout::scale(11, dpi);
        metrics.lfMessageFont.lfWeight = FW_NORMAL;
        const auto subFont = CreateFontIndirectW(&metrics.lfMessageFont);
        if (!titleFont || !subFont) {
            if (titleFont) DeleteObject(titleFont);
            if (subFont) DeleteObject(subFont);
            ReleaseDC(calloutWindow ? calloutWindow : window, dc);
            return {FloatingPillLayout::scale(FloatingPillLayout::kCalloutWidthDip, dpi), minH};
        }

        const auto oldF = SelectObject(dc, titleFont);
        RECT tr{0, 0, maxTextW, 0};
        DrawTextW(dc, notice.title.c_str(), -1, &tr, DT_CALCRECT | DT_WORDBREAK | DT_EDITCONTROL | DT_NOPREFIX);
        int textW = tr.right - tr.left;
        int totalH = tr.bottom - tr.top;

        if (!notice.subtitle.empty()) {
            SelectObject(dc, subFont);
            RECT sr{0, 0, maxTextW, 0};
            DrawTextW(dc, notice.subtitle.c_str(), -1, &sr, DT_CALCRECT | DT_WORDBREAK | DT_EDITCONTROL | DT_NOPREFIX);
            textW = (std::max)(textW, static_cast<int>(sr.right - sr.left));
            totalH += FloatingPillLayout::scale(3, dpi) + (sr.bottom - sr.top);
        }

        SelectObject(dc, oldF);
        DeleteObject(titleFont);
        DeleteObject(subFont);
        ReleaseDC(calloutWindow ? calloutWindow : window, dc);

        const int width = (std::min)(maxW, (std::max)(minW, textW + padX * 2 + dotSpace));
        const int height = (std::max)(minH, totalH + padY * 2);
        return {width, height};
    }

    void showCallout(const FloatingPillNotice& notice) {
        if (!window || !calloutWindow || !isVisible) return;
        activeNotice = notice;
        RECT wr{};
        if (!GetWindowRect(window, &wr)) return;
        const NoticeRect pill{wr.left, wr.top, wr.right - wr.left, wr.bottom - wr.top};
        const auto work = workAreaForWindow(window);
        const int dpi = currentDpi();
        const auto measured = measureCalloutSize(notice, dpi);
        lastCalloutWidth = measured.cx;
        lastCalloutHeight = measured.cy;
        const auto target = FloatingPillLayout::calloutFrame(pill, work, dpi, measured.cx, measured.cy);
        SetWindowPos(calloutWindow, HWND_TOPMOST, target.x, target.y, target.width, target.height,
                     SWP_NOACTIVATE | SWP_SHOWWINDOW);
        applyRoundedRegion(calloutWindow, target.width, target.height, FloatingPillLayout::scale(12, dpi));
        InvalidateRect(calloutWindow, nullptr, TRUE);
        (void)SetTimer(window, kCalloutTimerId, 2600, nullptr);
    }

    void repositionCallout() {
        if (!window || !calloutWindow || !IsWindowVisible(calloutWindow)) return;
        RECT wr{};
        if (!GetWindowRect(window, &wr)) return;
        const NoticeRect pill{wr.left, wr.top, wr.right - wr.left, wr.bottom - wr.top};
        const auto work = workAreaForWindow(window);
        const int dpi = currentDpi();
        const auto target = FloatingPillLayout::calloutFrame(pill, work, dpi, lastCalloutWidth, lastCalloutHeight);
        SetWindowPos(calloutWindow, HWND_TOPMOST, target.x, target.y, target.width, target.height,
                     SWP_NOACTIVATE);
    }

    void paintPill(HDC dc, const RECT& client) const {
        const bool hc = shellHighContrast();
        const COLORREF bg = hc ? GetSysColor(COLOR_WINDOW)
            : (isDark ? RGB(28, 31, 32) : RGB(254, 254, 254));
        const COLORREF border = hc ? GetSysColor(COLOR_WINDOWTEXT)
            : (isDark ? RGB(58, 61, 63) : RGB(210, 211, 212));
        const int dpi = currentDpi();

        const auto bgBrush = CreateSolidBrush(bg);
        FillRect(dc, &client, bgBrush);
        DeleteObject(bgBrush);

        const int radius = FloatingPillLayout::scale(24, dpi);
        const auto borderPen = CreatePen(PS_SOLID, (std::max)(1, FloatingPillLayout::scale(1, dpi)), border);
        const auto oldPen = SelectObject(dc, borderPen);
        const auto oldBrush = SelectObject(dc, GetStockObject(NULL_BRUSH));
        RoundRect(dc, 0, 0, client.right, client.bottom, radius * 2, radius * 2);
        SelectObject(dc, oldBrush);
        SelectObject(dc, oldPen);
        DeleteObject(borderPen);

        // Точки перетаскивания (проявляются при наведении, как в Krisp).
        if (hovered || dragging) {
            const COLORREF gripColor = hc ? GetSysColor(COLOR_WINDOWTEXT)
                : (isDark ? RGB(130, 134, 138) : RGB(150, 154, 160));
            const auto gripBrush = CreateSolidBrush(gripColor);
            const auto prevB = SelectObject(dc, gripBrush);
            const auto prevP = SelectObject(dc, GetStockObject(NULL_PEN));
            const int dot = (std::max)(2, FloatingPillLayout::scale(3, dpi));
            const int gap = FloatingPillLayout::scale(6, dpi);
            const int startX = (client.right - (dot * 3 + gap * 2)) / 2;
            const int topY = FloatingPillLayout::scale(12, dpi);
            for (int i = 0; i < 3; ++i) {
                const int dx = startX + i * (dot + gap);
                Ellipse(dc, dx, topY, dx + dot, topY + dot);
            }
            SelectObject(dc, prevP);
            SelectObject(dc, prevB);
            DeleteObject(gripBrush);
        }

        // Индикатор активной записи в виде фирменного логотипа GRAF (phi-кольцо как в трее).
        const bool paused = state.state == SessionState::paused;
        const bool degraded = state.state == SessionState::degraded;
        const bool starting = state.state == SessionState::starting;
        COLORREF logoColor = paused || degraded ? RGB(240, 167, 66)
            : starting ? RGB(171, 153, 255) : RGB(235, 58, 65);
        if (!pulseHigh) {
            logoColor = RGB(GetRValue(logoColor) / 2 + GetRValue(bg) / 2,
                            GetGValue(logoColor) / 2 + GetGValue(bg) / 2,
                            GetBValue(logoColor) / 2 + GetBValue(bg) / 2);
        }
        const int logoSize = FloatingPillLayout::scale(22, dpi);
        const int logoX = (client.right - logoSize) / 2;
        const int logoY = FloatingPillLayout::scale(22, dpi);
        const int strokeW = (std::max)(2, FloatingPillLayout::scale(2, dpi));
        const int inset = FloatingPillLayout::scale(3, dpi);
        const auto logoPen = CreatePen(PS_SOLID, strokeW, logoColor);
        const auto logoBrush = CreateSolidBrush(logoColor);
        const auto prevB = SelectObject(dc, GetStockObject(NULL_BRUSH));
        const auto prevP = SelectObject(dc, logoPen);
        Ellipse(dc, logoX + inset, logoY + inset, logoX + logoSize - inset, logoY + logoSize - inset);
        SelectObject(dc, GetStockObject(NULL_PEN));
        SelectObject(dc, logoBrush);
        const int tickW = (std::max)(2, FloatingPillLayout::scale(2, dpi));
        const int tickH = (std::max)(3, FloatingPillLayout::scale(3, dpi));
        const int tickX = logoX + (logoSize - tickW) / 2;
        RoundRect(dc, tickX, logoY, tickX + tickW, logoY + tickH + 1, tickW, tickW);
        RoundRect(dc, tickX, logoY + logoSize - tickH - 1, tickX + tickW, logoY + logoSize, tickW, tickW);
        const int centerDot = FloatingPillLayout::scale(6, dpi);
        const int centerX = logoX + (logoSize - centerDot) / 2;
        const int centerY = logoY + (logoSize - centerDot) / 2;
        Ellipse(dc, centerX, centerY, centerX + centerDot, centerY + centerDot);
        SelectObject(dc, prevP);
        SelectObject(dc, prevB);
        DeleteObject(logoBrush);
        DeleteObject(logoPen);

        // Кнопки микрофона и остановки рисуются нативными дочерними окнами BUTTON (ODT_BUTTON)
        // для корректной работы UIA/MSAA, экранного диктора и Tab-фокуса.
    }

    void paintButtonControl(HDC dc, const RECT& client, int controlId, bool hasFocus,
                            bool isHovered, bool isPressed) const {
        const bool hc = shellHighContrast();
        const COLORREF parentBg = hc ? GetSysColor(COLOR_WINDOW)
            : (isDark ? RGB(28, 31, 32) : RGB(254, 254, 254));
        const auto pBrush = CreateSolidBrush(parentBg);
        FillRect(dc, &client, pBrush);
        DeleteObject(pBrush);

        const int dpi = currentDpi();
        const bool paused = state.state == SessionState::paused;
        const bool degraded = state.state == SessionState::degraded;
        if (controlId == kCtrlMicButton) {
            const bool enabled = canToggleMic();
            const bool isPartial = paused && (state.muteScope == MicrophoneMuteScope::recordingOnly ||
                                              state.muteScope == MicrophoneMuteScope::externalUnmuteConflict ||
                                              state.muteScope == MicrophoneMuteScope::none);
            const bool hasConflict = paused && state.muteScope == MicrophoneMuteScope::externalUnmuteConflict;
            COLORREF micBg = paused ? (isPartial ? RGB(217, 119, 6) : RGB(235, 58, 65))
                : (isDark ? RGB(58, 61, 63) : RGB(234, 236, 240));
            COLORREF micFg = paused ? RGB(255, 255, 255)
                : degraded ? RGB(240, 167, 66)
                : (isDark ? RGB(255, 255, 255) : RGB(28, 31, 32));
            if (hc) {
                micBg = paused ? GetSysColor(COLOR_HIGHLIGHT) : GetSysColor(COLOR_BTNFACE);
                micFg = paused ? GetSysColor(COLOR_HIGHLIGHTTEXT) : GetSysColor(COLOR_BTNTEXT);
            } else if (!enabled) {
                micBg = RGB(GetRValue(micBg) / 2 + GetRValue(parentBg) / 2,
                            GetGValue(micBg) / 2 + GetGValue(parentBg) / 2,
                            GetBValue(micBg) / 2 + GetBValue(parentBg) / 2);
                micFg = RGB(GetRValue(micFg) / 2 + GetRValue(parentBg) / 2,
                            GetGValue(micFg) / 2 + GetGValue(parentBg) / 2,
                            GetBValue(micFg) / 2 + GetBValue(parentBg) / 2);
            } else if (isPressed) {
                micBg = adjustLuminance(micBg, isDark ? -14 : -18);
            } else if (isHovered) {
                micBg = adjustLuminance(micBg, paused ? 14 : (isDark ? 16 : -10));
            }
            drawCircleButton(dc, client, micBg, hasFocus);
            drawMicGlyph(dc, client, micFg, paused || degraded);
            if (hasConflict && !hc) {
                const int badge = FloatingPillLayout::scale(8, dpi);
                const int bx = client.right - badge - FloatingPillLayout::scale(1, dpi);
                const int by = client.top + FloatingPillLayout::scale(1, dpi);
                const auto badgeBrush = CreateSolidBrush(RGB(255, 255, 255));
                const auto badgePen = CreatePen(PS_SOLID, (std::max)(1, FloatingPillLayout::scale(1, dpi)), RGB(217, 119, 6));
                const auto ob = SelectObject(dc, badgeBrush);
                const auto op = SelectObject(dc, badgePen);
                Ellipse(dc, bx, by, bx + badge, by + badge);
                SelectObject(dc, op);
                SelectObject(dc, ob);
                DeleteObject(badgePen);
                DeleteObject(badgeBrush);
            }
        } else if (controlId == kCtrlStopButton) {
            COLORREF stopBg = hc ? GetSysColor(COLOR_BTNFACE)
                : (isDark ? RGB(48, 52, 56) : RGB(238, 240, 244));
            if (!hc && state.stopAvailable) {
                if (isPressed) stopBg = adjustLuminance(stopBg, isDark ? -10 : -18);
                else if (isHovered) stopBg = isDark ? RGB(74, 42, 46) : RGB(252, 232, 234);
            }
            const COLORREF stopFg = hc ? GetSysColor(COLOR_BTNTEXT)
                : (isDark ? RGB(255, 107, 107) : RGB(180, 35, 44));
            drawCircleButton(dc, client, stopBg, hasFocus);
            const int sq = FloatingPillLayout::scale(10, dpi);
            const int sx = (client.left + client.right - sq) / 2;
            const int sy = (client.top + client.bottom - sq) / 2;
            const auto stopBrush = CreateSolidBrush(state.stopAvailable ? stopFg : RGB(140, 144, 150));
            const RECT stopRect{sx, sy, sx + sq, sy + sq};
            FillRect(dc, &stopRect, stopBrush);
            DeleteObject(stopBrush);
        }
    }

    void drawCircleButton(HDC dc, const RECT& r, COLORREF fill, bool focusRing) const {
        const auto brush = CreateSolidBrush(fill);
        const auto pen = focusRing
            ? CreatePen(PS_SOLID, (std::max)(2, FloatingPillLayout::scale(2, currentDpi())),
                        shellHighContrast() ? GetSysColor(COLOR_HIGHLIGHT) : RGB(171, 153, 255))
            : static_cast<HPEN>(GetStockObject(NULL_PEN));
        const auto oldB = SelectObject(dc, brush);
        const auto oldP = SelectObject(dc, pen);
        Ellipse(dc, r.left, r.top, r.right, r.bottom);
        SelectObject(dc, oldP);
        SelectObject(dc, oldB);
        if (focusRing) DeleteObject(pen);
        DeleteObject(brush);
    }

    void drawMicGlyph(HDC dc, const RECT& r, COLORREF fg, bool slashed) const {
        const int dpi = currentDpi();
        const int cx = (r.left + r.right) / 2;
        const int cy = (r.top + r.bottom) / 2;
        const int capW = FloatingPillLayout::scale(8, dpi);
        const int capH = FloatingPillLayout::scale(12, dpi);
        const auto brush = CreateSolidBrush(fg);
        const auto pen = CreatePen(PS_SOLID, (std::max)(1, FloatingPillLayout::scale(2, dpi)), fg);
        const auto oldB = SelectObject(dc, brush);
        const auto oldP = SelectObject(dc, pen);

        RoundRect(dc, cx - capW / 2, cy - capH / 2 - FloatingPillLayout::scale(2, dpi),
                  cx + capW / 2, cy + capH / 2 - FloatingPillLayout::scale(2, dpi), capW, capW);
        SelectObject(dc, GetStockObject(NULL_BRUSH));
        const int arcR = FloatingPillLayout::scale(7, dpi);
        Arc(dc, cx - arcR, cy - arcR + FloatingPillLayout::scale(1, dpi),
            cx + arcR, cy + arcR - FloatingPillLayout::scale(1, dpi),
            cx - arcR, cy, cx + arcR, cy);
        MoveToEx(dc, cx, cy + arcR - FloatingPillLayout::scale(1, dpi), nullptr);
        LineTo(dc, cx, cy + arcR + FloatingPillLayout::scale(3, dpi));
        MoveToEx(dc, cx - FloatingPillLayout::scale(4, dpi), cy + arcR + FloatingPillLayout::scale(3, dpi), nullptr);
        LineTo(dc, cx + FloatingPillLayout::scale(4, dpi), cy + arcR + FloatingPillLayout::scale(3, dpi));

        if (slashed) {
            const int d = FloatingPillLayout::scale(9, dpi);
            MoveToEx(dc, cx - d, cy - d, nullptr);
            LineTo(dc, cx + d, cy + d);
        }

        SelectObject(dc, oldP);
        SelectObject(dc, oldB);
        DeleteObject(pen);
        DeleteObject(brush);
    }

    void paintCallout(HDC dc, const RECT& client) const {
        const bool hc = shellHighContrast();
        const int dpi = currentDpi();
        const COLORREF bg = hc ? GetSysColor(COLOR_WINDOW)
            : (isDark ? RGB(28, 31, 32) : RGB(254, 254, 254));
        const COLORREF border = hc ? GetSysColor(COLOR_WINDOWTEXT)
            : (isDark ? RGB(58, 61, 63) : RGB(210, 211, 212));
        const COLORREF titleColor = hc ? GetSysColor(COLOR_WINDOWTEXT)
            : (isDark ? RGB(255, 255, 255) : RGB(28, 31, 32));
        const COLORREF subColor = hc ? GetSysColor(COLOR_GRAYTEXT)
            : (isDark ? RGB(188, 190, 191) : RGB(88, 91, 93));
        const COLORREF dotColor = activeNotice.tone == FloatingPillNoticeTone::mutedSystem ? RGB(235, 58, 65)
            : activeNotice.tone == FloatingPillNoticeTone::unmuted ? RGB(47, 201, 166)
            : RGB(240, 167, 66);

        const auto bgBrush = CreateSolidBrush(bg);
        FillRect(dc, &client, bgBrush);
        DeleteObject(bgBrush);
        const auto pen = CreatePen(PS_SOLID, 1, border);
        const auto oldP = SelectObject(dc, pen);
        const auto oldB = SelectObject(dc, GetStockObject(NULL_BRUSH));
        const int radius = FloatingPillLayout::scale(12, dpi);
        RoundRect(dc, 0, 0, client.right, client.bottom, radius * 2, radius * 2);
        SelectObject(dc, oldB);
        SelectObject(dc, oldP);
        DeleteObject(pen);

        const int padX = FloatingPillLayout::scale(14, dpi);
        const int padY = FloatingPillLayout::scale(10, dpi);
        const int dotSize = FloatingPillLayout::scale(9, dpi);
        const int dotSpace = FloatingPillLayout::scale(18, dpi);
        const int textX = padX + dotSpace;
        const int textW = (std::max)(60, static_cast<int>(client.right) - textX - padX);

        NONCLIENTMETRICSW metrics{};
        metrics.cbSize = sizeof(metrics);
        (void)SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, sizeof(metrics), &metrics, 0, static_cast<UINT>(dpi));
        metrics.lfMessageFont.lfHeight = -FloatingPillLayout::scale(13, dpi);
        metrics.lfMessageFont.lfWeight = FW_SEMIBOLD;
        const auto titleFont = CreateFontIndirectW(&metrics.lfMessageFont);
        metrics.lfMessageFont.lfHeight = -FloatingPillLayout::scale(11, dpi);
        metrics.lfMessageFont.lfWeight = FW_NORMAL;
        const auto subFont = CreateFontIndirectW(&metrics.lfMessageFont);
        if (!titleFont || !subFont) {
            if (titleFont) DeleteObject(titleFont);
            if (subFont) DeleteObject(subFont);
            return;
        }

        SetBkMode(dc, TRANSPARENT);
        const auto oldF = SelectObject(dc, titleFont);
        RECT tMeasure{0, 0, textW, 0};
        DrawTextW(dc, activeNotice.title.c_str(), -1, &tMeasure, DT_CALCRECT | DT_WORDBREAK | DT_EDITCONTROL | DT_NOPREFIX);
        const int titleH = tMeasure.bottom - tMeasure.top;
        int subH = 0;
        if (!activeNotice.subtitle.empty()) {
            SelectObject(dc, subFont);
            RECT sMeasure{0, 0, textW, 0};
            DrawTextW(dc, activeNotice.subtitle.c_str(), -1, &sMeasure, DT_CALCRECT | DT_WORDBREAK | DT_EDITCONTROL | DT_NOPREFIX);
            subH = sMeasure.bottom - sMeasure.top;
        }
        const int gapY = activeNotice.subtitle.empty() ? 0 : FloatingPillLayout::scale(3, dpi);
        const int startY = (std::max)(padY, (static_cast<int>(client.bottom) - (titleH + gapY + subH)) / 2);

        const int dotY = startY + FloatingPillLayout::scale(3, dpi);
        const auto dBrush = CreateSolidBrush(dotColor);
        const auto pB = SelectObject(dc, dBrush);
        const auto pP = SelectObject(dc, GetStockObject(NULL_PEN));
        Ellipse(dc, padX, dotY, padX + dotSize, dotY + dotSize);
        SelectObject(dc, pP);
        SelectObject(dc, pB);
        DeleteObject(dBrush);

        RECT tr{textX, startY, textX + textW, startY + titleH};
        SelectObject(dc, titleFont);
        SetTextColor(dc, titleColor);
        DrawTextW(dc, activeNotice.title.c_str(), -1, &tr, DT_WORDBREAK | DT_EDITCONTROL | DT_NOPREFIX);
        if (!activeNotice.subtitle.empty()) {
            RECT sr{textX, startY + titleH + gapY, textX + textW, startY + titleH + gapY + subH};
            SelectObject(dc, subFont);
            SetTextColor(dc, subColor);
            DrawTextW(dc, activeNotice.subtitle.c_str(), -1, &sr, DT_WORDBREAK | DT_EDITCONTROL | DT_NOPREFIX);
        }
        SelectObject(dc, oldF);
        DeleteObject(titleFont);
        DeleteObject(subFont);
    }

    void showContextMenu(POINT pt) {
        const auto menu = CreatePopupMenu();
        if (!menu) return;
        const int dpi = currentDpi();
        const bool hc = shellHighContrast();
        const COLORREF bg = hc ? GetSysColor(COLOR_MENU)
            : paletteColor(L"GrafPanelBrush", RGB(29, 31, 35), isDark);
        const COLORREF text = hc ? GetSysColor(COLOR_MENUTEXT)
            : paletteColor(L"GrafTextBrush", RGB(240, 241, 244), isDark);
        const COLORREF muted = hc ? GetSysColor(COLOR_GRAYTEXT)
            : paletteColor(L"GrafMutedTextBrush", RGB(173, 178, 188), isDark);
        const COLORREF selected = hc ? GetSysColor(COLOR_HIGHLIGHT)
            : paletteColor(L"GrafAccentSolidBrush", RGB(112, 86, 233), isDark);
        const COLORREF selectedText = hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : RGB(255, 255, 255);
        const COLORREF line = hc ? GetSysColor(COLOR_MENUTEXT)
            : paletteColor(L"GrafLineSoftBrush", RGB(70, 74, 84), isDark);

        NONCLIENTMETRICSW metrics{};
        metrics.cbSize = sizeof(metrics);
        (void)SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, sizeof(metrics), &metrics, 0, static_cast<UINT>(dpi));
        metrics.lfMenuFont.lfHeight = -FloatingPillLayout::scale(13, dpi);
        const auto font = CreateFontIndirectW(&metrics.lfMenuFont);
        const auto brush = CreateSolidBrush(bg);

        std::vector<std::unique_ptr<OwnerDrawMenuItem>> items;
        const auto append = [&](const std::wstring& label, UINT id, bool separator, bool disabled) {
            auto item = std::make_unique<OwnerDrawMenuItem>();
            item->text = label;
            item->separator = separator;
            item->disabled = disabled;
            item->background = bg;
            item->textColor = text;
            item->mutedColor = muted;
            item->selectedColor = selected;
            item->selectedTextColor = selectedText;
            item->lineColor = line;
            item->font = font;
            item->dpi = dpi;
            item->accessibility.dwMSAASignature = MSAA_MENU_SIG;
            item->accessibility.cchWText = static_cast<DWORD>(item->text.size());
            item->accessibility.pszWText = item->text.data();
            const UINT flags = MF_OWNERDRAW | (separator ? MF_SEPARATOR : 0U) |
                (disabled || separator ? MF_DISABLED | MF_GRAYED : MF_ENABLED);
            const auto ptr = item.get();
            items.push_back(std::move(item));
            AppendMenuW(menu, flags, id, reinterpret_cast<LPCWSTR>(ptr));
        };

        const auto elapsed = FloatingPillLayout::formatElapsed(state.elapsedSeconds);
        const bool paused = state.state == SessionState::paused;
        const bool starting = state.state == SessionState::starting;
        const bool degraded = state.state == SessionState::degraded;
        if (starting) {
            append(std::wstring(AppStrings::Text(StringId::IndicatorStartingEllipsis)), 0, false, true);
        } else if (degraded) {
            append(AppStrings::Format(StringId::PillTooltipDegraded, {elapsed}), 0, false, true);
        } else {
            append(AppStrings::Format(paused ? StringId::PillMenuMicMutedElapsed : StringId::PillMenuRecordingElapsed, {elapsed}),
                   0, false, true);
        }
        if (paused) {
            const StringId scopeId = state.muteScope == MicrophoneMuteScope::recordingOnly
                ? StringId::PillMenuScopeRecordingOnly
                : state.muteScope == MicrophoneMuteScope::externalUnmuteConflict
                    ? StringId::PillMenuScopeExternalConflict
                    : state.muteScope == MicrophoneMuteScope::none
                        ? StringId::PillMenuScopeSystemAudio
                        : StringId::PillMenuScopeEverywhere;
            append(std::wstring(AppStrings::Text(scopeId)), 0, false, true);
        }
        append(L"", 0, true, true);
        const std::wstring suffix = state.hotkeyLabel.empty() ? L"" : (L" (" + state.hotkeyLabel + L")");
        append(std::wstring(AppStrings::Text(paused ? StringId::CommonUnmuteMicrophone : StringId::CommonMuteMicrophone)) + suffix,
               kMenuToggleMic, false, !canToggleMic());
        append(std::wstring(AppStrings::Text(StringId::CommonStopRecording)), kMenuStop, false, !state.stopAvailable);
        append(L"", 0, true, true);
        append(std::wstring(AppStrings::Text(StringId::CommonOpenGraf)), kMenuOpen, false, false);
        append(std::wstring(AppStrings::Text(StringId::PillMenuResetPosition)), kMenuReset, false, false);
        if (state.canHideForSession) {
            append(std::wstring(AppStrings::Text(StringId::PillMenuHideForSession)), kMenuHide, false, false);
        }

        MENUINFO info{};
        info.cbSize = sizeof(info);
        info.fMask = MIM_BACKGROUND;
        info.hbrBack = brush;
        SetMenuInfo(menu, &info);

        SetForegroundWindow(window);
        const UINT command = TrackPopupMenuEx(menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
                                              pt.x, pt.y, window, nullptr);
        DestroyMenu(menu);
        DeleteObject(brush);
        DeleteObject(font);
        PostMessageW(window, WM_NULL, 0, 0);

        try {
            switch (command) {
            case kMenuToggleMic:
                if (canToggleMic() && owner.onToggleMicrophone) owner.onToggleMicrophone();
                break;
            case kMenuStop:
                if (state.stopAvailable && owner.onStopRecording) owner.onStopRecording();
                break;
            case kMenuOpen:
                if (owner.onOpenMainWindow) owner.onOpenMainWindow();
                break;
            case kMenuReset:
                owner.resetPosition();
                break;
            case kMenuHide:
                if (state.canHideForSession) {
                    hiddenForSession = true;
                    owner.hide();
                }
                break;
            default:
                break;
            }
        } catch (...) {}
    }

    static LRESULT CALLBACK calloutWindowProc(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam) {
        auto* self = reinterpret_cast<Impl*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (message == WM_NCCREATE) {
            const auto* create = reinterpret_cast<const CREATESTRUCTW*>(lParam);
            self = static_cast<Impl*>(create->lpCreateParams);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(self));
        }
        if (self && message == WM_ERASEBKGND) return 1;
        if (self && message == WM_PAINT) {
            PAINTSTRUCT ps{};
            HDC dc = BeginPaint(hwnd, &ps);
            RECT rc{};
            GetClientRect(hwnd, &rc);
            self->paintCallout(dc, rc);
            EndPaint(hwnd, &ps);
            return 0;
        }
        if (self && message == WM_MOUSEACTIVATE) return MA_NOACTIVATE;
        return DefWindowProcW(hwnd, message, wParam, lParam);
    }

    static constexpr wchar_t kPillButtonProcProp[] = L"GrafPillButtonProc";

    static void wireButton(HWND child) noexcept {
        if (!child) return;
        const auto old = GetWindowLongPtrW(child, GWLP_WNDPROC);
        if (!SetPropW(child, kPillButtonProcProp, reinterpret_cast<HANDLE>(old))) return;
        SetLastError(ERROR_SUCCESS);
        (void)SetWindowLongPtrW(child, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(&Impl::buttonProc));
    }

    static LRESULT CALLBACK buttonProc(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam) {
        const auto old = reinterpret_cast<WNDPROC>(GetPropW(hwnd, kPillButtonProcProp));
        if (message == WM_GETDLGCODE) return DLGC_WANTALLKEYS;
        const auto parent = GetParent(hwnd);
        auto* self = parent ? reinterpret_cast<Impl*>(GetWindowLongPtrW(parent, GWLP_USERDATA)) : nullptr;
        if (message == WM_KEYDOWN) {
            if (wParam == VK_TAB && parent) {
                const bool previous = GetKeyState(VK_SHIFT) < 0;
                if (HWND next = GetNextDlgTabItem(parent, hwnd, previous ? TRUE : FALSE)) {
                    SetFocus(next);
                }
                return 0;
            }
            if (wParam == VK_RETURN || wParam == VK_SPACE) {
                SendMessageW(hwnd, BM_CLICK, 0, 0);
                return 0;
            }
            if (wParam == VK_ESCAPE && parent) {
                if (self) self->focusedButton = 0;
                SetFocus(parent);
                InvalidateRect(hwnd, nullptr, FALSE);
                InvalidateRect(parent, nullptr, FALSE);
                return 0;
            }
        }
        if (message == WM_KEYUP && (wParam == VK_RETURN || wParam == VK_SPACE)) return 0;
        if (message == WM_MOUSEMOVE && self) {
            const int id = GetDlgCtrlID(hwnd);
            const int btn = id == kCtrlMicButton ? 1 : (id == kCtrlStopButton ? 2 : 0);
            if (self->hoveredButton != btn) {
                TRACKMOUSEEVENT tme{};
                tme.cbSize = sizeof(tme);
                tme.dwFlags = TME_LEAVE;
                tme.hwndTrack = hwnd;
                TrackMouseEvent(&tme);
                self->hoveredButton = btn;
                if (!self->hovered && parent) {
                    self->hovered = true;
                    InvalidateRect(parent, nullptr, FALSE);
                }
                InvalidateRect(hwnd, nullptr, FALSE);
            }
        }
        if (message == WM_MOUSELEAVE && self) {
            const int id = GetDlgCtrlID(hwnd);
            const int btn = id == kCtrlMicButton ? 1 : (id == kCtrlStopButton ? 2 : 0);
            if (self->hoveredButton == btn) {
                self->hoveredButton = 0;
                InvalidateRect(hwnd, nullptr, FALSE);
            }
            if (parent) {
                POINT cursor{};
                RECT wr{};
                if (GetCursorPos(&cursor) && GetWindowRect(parent, &wr) && !PtInRect(&wr, cursor)) {
                    self->hovered = false;
                    self->trackingMouse = false;
                    InvalidateRect(parent, nullptr, FALSE);
                }
            }
        }
        if (message == WM_SETCURSOR && LOWORD(lParam) == HTCLIENT) {
            SetCursor(LoadCursorW(nullptr, IsWindowEnabled(hwnd) ? IDC_HAND : IDC_ARROW));
            return TRUE;
        }
        if (message == WM_SETFOCUS && self) {
            const int id = GetDlgCtrlID(hwnd);
            self->focusedButton = id == kCtrlMicButton ? 1 : (id == kCtrlStopButton ? 2 : 0);
            InvalidateRect(hwnd, nullptr, FALSE);
        }
        if (message == WM_KILLFOCUS && self) {
            const auto next = reinterpret_cast<HWND>(wParam);
            if (next != self->micButton && next != self->stopButton) {
                self->focusedButton = 0;
            }
            InvalidateRect(hwnd, nullptr, FALSE);
        }
        if (message == WM_NCDESTROY) {
            RemovePropW(hwnd, kPillButtonProcProp);
        }
        return old ? CallWindowProcW(old, hwnd, message, wParam, lParam) : DefWindowProcW(hwnd, message, wParam, lParam);
    }

    static LRESULT CALLBACK pillWindowProc(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam) {
        auto* self = reinterpret_cast<Impl*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (message == WM_NCCREATE) {
            const auto* create = reinterpret_cast<const CREATESTRUCTW*>(lParam);
            self = static_cast<Impl*>(create->lpCreateParams);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(self));
        }
        if (!self) return DefWindowProcW(hwnd, message, wParam, lParam);

        switch (message) {
        case WM_MOUSEACTIVATE:
            return MA_NOACTIVATE;
        case WM_ERASEBKGND:
            return 1;
        case WM_PAINT: {
            PAINTSTRUCT ps{};
            HDC dc = BeginPaint(hwnd, &ps);
            RECT rc{};
            GetClientRect(hwnd, &rc);
            const int w = rc.right - rc.left;
            const int h = rc.bottom - rc.top;
            if (w > 0 && h > 0) {
                HDC memDc = CreateCompatibleDC(dc);
                HBITMAP memBmp = memDc ? CreateCompatibleBitmap(dc, w, h) : nullptr;
                if (memDc && memBmp) {
                    const auto oldBmp = SelectObject(memDc, memBmp);
                    self->paintPill(memDc, rc);
                    BitBlt(dc, 0, 0, w, h, memDc, 0, 0, SRCCOPY);
                    SelectObject(memDc, oldBmp);
                    DeleteObject(memBmp);
                    DeleteDC(memDc);
                } else {
                    if (memBmp) DeleteObject(memBmp);
                    if (memDc) DeleteDC(memDc);
                    self->paintPill(dc, rc);
                }
            }
            EndPaint(hwnd, &ps);
            return 0;
        }
        case WM_SETCURSOR:
            if (LOWORD(lParam) == HTCLIENT) {
                if (self->dragging) {
                    SetCursor(LoadCursorW(nullptr, IDC_SIZEALL));
                    return TRUE;
                }
                POINT cursor{};
                if (GetCursorPos(&cursor) && ScreenToClient(hwnd, &cursor)) {
                    const auto logo = self->logoRect();
                    SetCursor(LoadCursorW(nullptr, PtInRect(&logo, cursor) ? IDC_HAND : IDC_ARROW));
                    return TRUE;
                }
            }
            break;
        case WM_MOUSEMOVE:
            if (!self->trackingMouse) {
                TRACKMOUSEEVENT tme{};
                tme.cbSize = sizeof(tme);
                tme.dwFlags = TME_LEAVE;
                tme.hwndTrack = hwnd;
                TrackMouseEvent(&tme);
                self->trackingMouse = true;
                self->hovered = true;
                InvalidateRect(hwnd, nullptr, FALSE);
            }
            if (self->dragging) {
                POINT cursor{};
                GetCursorPos(&cursor);
                const int dx = cursor.x - self->dragStartCursor.x;
                const int dy = cursor.y - self->dragStartCursor.y;
                if (std::abs(dx) > 2 || std::abs(dy) > 2) self->didMove = true;
                const int nx = self->dragStartWindow.x + dx;
                const int ny = self->dragStartWindow.y + dy;
                SetWindowPos(hwnd, HWND_TOPMOST, nx, ny, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE);
                self->repositionCallout();
            }
            return 0;
        case WM_MOUSELEAVE: {
            self->trackingMouse = false;
            POINT cursor{};
            RECT wr{};
            if (!GetCursorPos(&cursor) || !GetWindowRect(hwnd, &wr) || !PtInRect(&wr, cursor)) {
                self->hovered = false;
                InvalidateRect(hwnd, nullptr, FALSE);
            }
            return 0;
        }
        case WM_LBUTTONDOWN: {
            self->dragging = true;
            self->didMove = false;
            GetCursorPos(&self->dragStartCursor);
            RECT wr{};
            GetWindowRect(hwnd, &wr);
            self->dragStartWindow = {wr.left, wr.top};
            SetCapture(hwnd);
            return 0;
        }
        case WM_LBUTTONUP: {
            const bool moved = self->didMove;
            self->dragging = false;
            self->didMove = false;
            ReleaseCapture();
            if (moved) {
                RECT wr{};
                if (GetWindowRect(hwnd, &wr)) {
                    const auto work = workAreaForWindow(hwnd);
                    const auto snapped = FloatingPillLayout::snappedFrame(wr.left, wr.top, work, self->currentDpi());
                    SetWindowPos(hwnd, HWND_TOPMOST, snapped.x, snapped.y, snapped.width, snapped.height,
                                 SWP_NOACTIVATE);
                    savePosition(snapped.x, snapped.y);
                    self->repositionCallout();
                }
            } else {
                const POINT clickPt{GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam)};
                const auto logo = self->logoRect();
                if (PtInRect(&logo, clickPt) && self->owner.onOpenMainWindow) {
                    try { self->owner.onOpenMainWindow(); } catch (...) {}
                }
            }
            return 0;
        }
        case WM_CONTEXTMENU: {
            POINT pt{GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam)};
            if (pt.x == -1 && pt.y == -1) {
                RECT wr{};
                GetWindowRect(hwnd, &wr);
                pt = {wr.left, wr.bottom};
            }
            self->showContextMenu(pt);
            return 0;
        }
        case WM_MEASUREITEM: {
            auto* m = reinterpret_cast<MEASUREITEMSTRUCT*>(lParam);
            const auto* item = reinterpret_cast<const OwnerDrawMenuItem*>(m->itemData);
            if (!item) return TRUE;
            const int dpi = item->dpi > 0 ? item->dpi : 96;
            const int minWidth = FloatingPillLayout::scale(220, dpi);
            const int maxWidth = FloatingPillLayout::scale(420, dpi);
            if (item->separator) {
                m->itemHeight = static_cast<UINT>(FloatingPillLayout::scale(9, dpi));
                m->itemWidth = static_cast<UINT>(minWidth);
                return TRUE;
            }
            int height = FloatingPillLayout::scale(28, dpi);
            int width = FloatingPillLayout::scale(240, dpi);
            if (HDC dc = GetDC(hwnd)) {
                const auto oldF = item->font ? SelectObject(dc, item->font) : nullptr;
                SIZE sz{};
                if (GetTextExtentPoint32W(dc, item->text.c_str(), static_cast<int>(item->text.size()), &sz)) {
                    width = (std::min)(maxWidth, (std::max)(minWidth, static_cast<int>(sz.cx) + FloatingPillLayout::scale(36, dpi)));
                }
                TEXTMETRICW tm{};
                if (GetTextMetricsW(dc, &tm)) {
                    height = (std::max)(height, static_cast<int>(tm.tmHeight) + FloatingPillLayout::scale(12, dpi));
                }
                if (oldF) SelectObject(dc, oldF);
                ReleaseDC(hwnd, dc);
            }
            m->itemHeight = static_cast<UINT>(height);
            m->itemWidth = static_cast<UINT>(width);
            return TRUE;
        }
        case WM_COMMAND: {
            const int id = LOWORD(wParam);
            const int code = HIWORD(wParam);
            if (code == BN_CLICKED) {
                try {
                    if (id == kCtrlMicButton && self->canToggleMic() && self->owner.onToggleMicrophone) {
                        self->owner.onToggleMicrophone();
                    } else if (id == kCtrlStopButton && self->state.stopAvailable && self->owner.onStopRecording) {
                        self->owner.onStopRecording();
                    }
                } catch (...) {}
                return 0;
            }
            break;
        }
        case WM_DRAWITEM: {
            auto* d = reinterpret_cast<const DRAWITEMSTRUCT*>(lParam);
            if (d->CtlType == ODT_BUTTON) {
                const int ctrlId = static_cast<int>(d->CtlID);
                const bool btnHover = (ctrlId == kCtrlMicButton && self->hoveredButton == 1) ||
                                      (ctrlId == kCtrlStopButton && self->hoveredButton == 2);
                self->paintButtonControl(d->hDC, d->rcItem, ctrlId,
                                         (d->itemState & ODS_FOCUS) != 0,
                                         btnHover,
                                         (d->itemState & ODS_SELECTED) != 0);
                return TRUE;
            }
            const auto* item = reinterpret_cast<const OwnerDrawMenuItem*>(d->itemData);
            if (!item) return TRUE;
            const bool sel = (d->itemState & ODS_SELECTED) != 0 && !item->disabled;
            const auto bg = CreateSolidBrush(sel ? item->selectedColor : item->background);
            FillRect(d->hDC, &d->rcItem, bg);
            DeleteObject(bg);
            if (item->separator) {
                RECT line = d->rcItem;
                line.top += FloatingPillLayout::scale(4, item->dpi);
                line.bottom = line.top + 1;
                line.left += FloatingPillLayout::scale(10, item->dpi);
                line.right -= FloatingPillLayout::scale(10, item->dpi);
                const auto lb = CreateSolidBrush(item->lineColor);
                FillRect(d->hDC, &line, lb);
                DeleteObject(lb);
                return TRUE;
            }
            SetBkMode(d->hDC, TRANSPARENT);
            SetTextColor(d->hDC, sel ? item->selectedTextColor : (item->disabled ? item->mutedColor : item->textColor));
            const auto oldF = SelectObject(d->hDC, item->font);
            RECT tr = d->rcItem;
            tr.left += FloatingPillLayout::scale(12, item->dpi);
            tr.right -= FloatingPillLayout::scale(12, item->dpi);
            DrawTextW(d->hDC, item->text.c_str(), -1, &tr, DT_SINGLELINE | DT_VCENTER | DT_LEFT | DT_END_ELLIPSIS | DT_NOPREFIX);
            SelectObject(d->hDC, oldF);
            return TRUE;
        }
        case WM_TIMER:
            if (wParam == kPulseTimerId) {
                self->pulseHigh = !self->pulseHigh;
                InvalidateRect(hwnd, nullptr, FALSE);
                return 0;
            }
            if (wParam == kCalloutTimerId) {
                KillTimer(hwnd, kCalloutTimerId);
                if (self->calloutWindow) ShowWindow(self->calloutWindow, SW_HIDE);
                return 0;
            }
            break;
        case WM_CAPTURECHANGED:
            self->dragging = false;
            self->didMove = false;
            return 0;
        case WM_DPICHANGED: {
            const auto* suggested = reinterpret_cast<const RECT*>(lParam);
            if (suggested) {
                const int w = suggested->right - suggested->left;
                const int h = suggested->bottom - suggested->top;
                const int dpi = HIWORD(wParam);
                SetWindowPos(hwnd, HWND_TOPMOST, suggested->left, suggested->top, w, h, SWP_NOACTIVATE);
                applyRoundedRegion(hwnd, w, h, FloatingPillLayout::scale(24, dpi));
                self->layoutButtons();
                if (self->calloutWindow && IsWindowVisible(self->calloutWindow)) {
                    const auto measured = self->measureCalloutSize(self->activeNotice, dpi);
                    self->lastCalloutWidth = measured.cx;
                    self->lastCalloutHeight = measured.cy;
                    const NoticeRect pill{suggested->left, suggested->top, w, h};
                    const auto work = workAreaForWindow(hwnd);
                    const auto target = FloatingPillLayout::calloutFrame(pill, work, dpi, measured.cx, measured.cy);
                    SetWindowPos(self->calloutWindow, HWND_TOPMOST, target.x, target.y, target.width, target.height, SWP_NOACTIVATE);
                    applyRoundedRegion(self->calloutWindow, target.width, target.height, FloatingPillLayout::scale(12, dpi));
                    InvalidateRect(self->calloutWindow, nullptr, TRUE);
                }
                InvalidateRect(hwnd, nullptr, FALSE);
            }
            return 0;
        }
        case WM_DISPLAYCHANGE: {
            RECT wr{};
            if (self->isVisible && GetWindowRect(hwnd, &wr)) {
                const auto work = workAreaForWindow(hwnd);
                const int dpi = self->currentDpi();
                const auto rect = FloatingPillLayout::snappedFrame(wr.left, wr.top, work, dpi);
                SetWindowPos(hwnd, HWND_TOPMOST, rect.x, rect.y, rect.width, rect.height, SWP_NOACTIVATE);
                applyRoundedRegion(hwnd, rect.width, rect.height, FloatingPillLayout::scale(24, dpi));
                self->layoutButtons();
                self->repositionCallout();
                InvalidateRect(hwnd, nullptr, FALSE);
            }
            return 0;
        }
        case WM_KEYDOWN:
            if (wParam == VK_TAB) {
                self->focusedButton = self->focusedButton == 1 ? 2 : 1;
                InvalidateRect(hwnd, nullptr, FALSE);
                return 0;
            }
            if (wParam == VK_SPACE || wParam == VK_RETURN) {
                try {
                    if (self->focusedButton == 1 && self->canToggleMic() && self->owner.onToggleMicrophone) {
                        self->owner.onToggleMicrophone();
                    } else if (self->focusedButton == 2 && self->state.stopAvailable && self->owner.onStopRecording) {
                        self->owner.onStopRecording();
                    }
                } catch (...) {}
                return 0;
            }
            if (wParam == VK_ESCAPE) {
                self->focusedButton = 0;
                InvalidateRect(hwnd, nullptr, FALSE);
                return 0;
            }
            break;
        case WM_KILLFOCUS:
            self->focusedButton = 0;
            InvalidateRect(hwnd, nullptr, FALSE);
            return 0;
        default:
            break;
        }
        return DefWindowProcW(hwnd, message, wParam, lParam);
    }
};

FloatingRecordingPill::FloatingRecordingPill() : impl_(std::make_unique<Impl>(*this)) {}
FloatingRecordingPill::~FloatingRecordingPill() = default;

void FloatingRecordingPill::setDarkTheme(bool isDark) {
    if (impl_->isDark == isDark) return;
    impl_->isDark = isDark;
    if (impl_->window) RedrawWindow(impl_->window, nullptr, nullptr, RDW_INVALIDATE | RDW_ALLCHILDREN);
    if (impl_->calloutWindow) InvalidateRect(impl_->calloutWindow, nullptr, FALSE);
}

void FloatingRecordingPill::update(const FloatingPillState& state) {
    if (state.sessionId != impl_->lastSessionId) {
        impl_->lastSessionId = state.sessionId;
        impl_->hiddenForSession = false;
    }
    impl_->state = state;
    const bool show = FloatingPillLayout::shouldShow(
        state.state, impl_->hiddenForSession && state.canHideForSession);
    if (!show) {
        hide();
        return;
    }
    if (!impl_->ensureWindows()) return;
    if (!impl_->isVisible) {
        impl_->positionOnShow();
        impl_->isVisible = true;
    }
    impl_->updateTooltip();
    impl_->syncChildButtons();
    impl_->syncPulseTimer();
    InvalidateRect(impl_->window, nullptr, FALSE);
    if (state.notice && state.notice->sequence != impl_->lastNoticeSequence) {
        impl_->lastNoticeSequence = state.notice->sequence;
        impl_->showCallout(*state.notice);
    }
}

void FloatingRecordingPill::hide() {
    if (!impl_->isVisible && !impl_->window) return;
    impl_->isVisible = false;
    if (impl_->window) {
        KillTimer(impl_->window, kPulseTimerId);
        KillTimer(impl_->window, kCalloutTimerId);
        ShowWindow(impl_->window, SW_HIDE);
    }
    if (impl_->calloutWindow) {
        ShowWindow(impl_->calloutWindow, SW_HIDE);
    }
}

void FloatingRecordingPill::resetPosition() {
    clearSavedPosition();
    if (!impl_->window) return;
    const auto work = workAreaForPoint({0, 0});
    const int dpi = dpiForPoint({0, 0});
    const auto rect = FloatingPillLayout::defaultFrame(work, dpi);
    SetWindowPos(impl_->window, HWND_TOPMOST, rect.x, rect.y, rect.width, rect.height, SWP_NOACTIVATE);
    Impl::applyRoundedRegion(impl_->window, rect.width, rect.height, FloatingPillLayout::scale(24, dpi));
    impl_->layoutButtons();
    impl_->repositionCallout();
    InvalidateRect(impl_->window, nullptr, FALSE);
}

void FloatingRecordingPill::focus() {
    if (!impl_->window || !impl_->isVisible) return;
    SetForegroundWindow(impl_->window);
    if (impl_->micButton && impl_->canToggleMic()) {
        SetFocus(impl_->micButton);
    } else if (impl_->stopButton && impl_->state.stopAvailable) {
        SetFocus(impl_->stopButton);
    } else {
        SetFocus(impl_->window);
    }
    InvalidateRect(impl_->window, nullptr, FALSE);
}

bool FloatingRecordingPill::available() const noexcept {
    return impl_->window != nullptr && impl_->isVisible;
}

bool FloatingRecordingPill::visible() const noexcept {
    return impl_->isVisible && impl_->window != nullptr && IsWindowVisible(impl_->window) != FALSE;
}

bool FloatingRecordingPill::hiddenForSession() const noexcept {
    return impl_->hiddenForSession;
}

std::optional<NoticeRect> FloatingRecordingPill::screenFrame() const noexcept {
    if (!visible()) return std::nullopt;
    RECT rc{};
    if (!GetWindowRect(impl_->window, &rc)) return std::nullopt;
    return NoticeRect{rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top};
}

#else

struct FloatingRecordingPill::Impl {
    bool isVisible = false;
    bool hiddenForSession = false;
};

FloatingRecordingPill::FloatingRecordingPill() : impl_(std::make_unique<Impl>()) {}
FloatingRecordingPill::~FloatingRecordingPill() = default;
void FloatingRecordingPill::setDarkTheme(bool) {}
void FloatingRecordingPill::update(const FloatingPillState& state) {
    impl_->isVisible = FloatingPillLayout::shouldShow(state.state, impl_->hiddenForSession && state.canHideForSession);
}
void FloatingRecordingPill::hide() { impl_->isVisible = false; }
void FloatingRecordingPill::resetPosition() {}
void FloatingRecordingPill::focus() {}
bool FloatingRecordingPill::available() const noexcept { return impl_->isVisible; }
bool FloatingRecordingPill::visible() const noexcept { return impl_->isVisible; }
bool FloatingRecordingPill::hiddenForSession() const noexcept { return impl_->hiddenForSession; }
std::optional<NoticeRect> FloatingRecordingPill::screenFrame() const noexcept { return std::nullopt; }

#endif

} // namespace graf::windows
