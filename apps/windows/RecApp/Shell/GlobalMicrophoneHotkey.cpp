#include "GlobalMicrophoneHotkey.h"

#include <utility>

#ifdef _WIN32
#include <windows.h>
#endif

namespace graf::windows {

std::vector<WindowsHotkeyBinding> WindowsHotkeyBinding::candidates() {
#ifdef _WIN32
    constexpr std::uint32_t baseMods = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT;
    return {
        {baseMods, 'M', L"Ctrl+Alt+M"},
        {baseMods | MOD_SHIFT, 'M', L"Ctrl+Alt+Shift+M"},
    };
#else
    return {
        {0x0003U, 'M', L"Ctrl+Alt+M"},
        {0x0007U, 'M', L"Ctrl+Alt+Shift+M"},
    };
#endif
}

GlobalMicrophoneHotkeyController::GlobalMicrophoneHotkeyController(
    IGlobalHotkeyRegistrar& registrar,
    std::vector<WindowsHotkeyBinding> candidates)
    : registrar_(registrar), candidates_(std::move(candidates)) {}

GlobalMicrophoneHotkeyController::~GlobalMicrophoneHotkeyController() {
    deactivate();
}

void GlobalMicrophoneHotkeyController::setRecordingActive(bool active) {
    if (active) {
        (void)activate();
    } else {
        deactivate();
    }
}

std::optional<WindowsHotkeyBinding> GlobalMicrophoneHotkeyController::activate() {
    if (activeBinding_) return activeBinding_;
    for (const auto& candidate : candidates_) {
        if (registrar_.registerBinding(candidate, [this] {
                if (onToggle) onToggle();
            })) {
            activeBinding_ = candidate;
            if (onLabelChanged) onLabelChanged(candidate.displayLabel);
            return activeBinding_;
        }
    }
    if (onLabelChanged) onLabelChanged(L"");
    return std::nullopt;
}

void GlobalMicrophoneHotkeyController::deactivate() {
    if (!activeBinding_) return;
    registrar_.unregister();
    activeBinding_.reset();
    if (onLabelChanged) onLabelChanged(L"");
}

#ifdef _WIN32
namespace {

class Win32GlobalHotkeyRegistrar final : public IGlobalHotkeyRegistrar {
public:
    static constexpr int kHotkeyId = 1;

    ~Win32GlobalHotkeyRegistrar() override { destroyWindow(); }

    bool registerBinding(const WindowsHotkeyBinding& binding, std::function<void()> handler) override {
        unregister();
        if (!ensureWindow()) return false;
        if (!RegisterHotKey(window_, kHotkeyId, binding.modifiers, binding.virtualKey)) {
            return false;
        }
        handler_ = std::move(handler);
        registered_ = true;
        return true;
    }

    void unregister() override {
        if (registered_ && window_) {
            (void)UnregisterHotKey(window_, kHotkeyId);
        }
        registered_ = false;
        handler_ = {};
    }

private:
    static LRESULT CALLBACK windowProc(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam) {
        auto* self = reinterpret_cast<Win32GlobalHotkeyRegistrar*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (message == WM_NCCREATE) {
            const auto* create = reinterpret_cast<const CREATESTRUCTW*>(lParam);
            self = static_cast<Win32GlobalHotkeyRegistrar*>(create->lpCreateParams);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(self));
        }
        if (self && message == WM_HOTKEY && static_cast<int>(wParam) == kHotkeyId) {
            try {
                if (self->handler_) self->handler_();
            } catch (...) {}
            return 0;
        }
        return DefWindowProcW(hwnd, message, wParam, lParam);
    }

    bool ensureWindow() {
        if (window_) return true;
        const auto instance = GetModuleHandleW(nullptr);
        static constexpr wchar_t kClassName[] = L"GRAF.GlobalMicHotkey";
        WNDCLASSW wc{};
        wc.lpfnWndProc = &Win32GlobalHotkeyRegistrar::windowProc;
        wc.hInstance = instance;
        wc.lpszClassName = kClassName;
        if (!RegisterClassW(&wc) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) {
            return false;
        }
        window_ = CreateWindowExW(0, kClassName, L"", 0, 0, 0, 0, 0, HWND_MESSAGE, nullptr, instance, this);
        return window_ != nullptr;
    }

    void destroyWindow() {
        unregister();
        if (window_) {
            DestroyWindow(window_);
            window_ = nullptr;
        }
    }

    HWND window_ = nullptr;
    bool registered_ = false;
    std::function<void()> handler_;
};

} // namespace

struct NativeGlobalMicrophoneHotkey::Impl {
    Win32GlobalHotkeyRegistrar registrar;
    GlobalMicrophoneHotkeyController controller;

    Impl() : controller(registrar) {}
};

NativeGlobalMicrophoneHotkey::NativeGlobalMicrophoneHotkey() : impl_(std::make_unique<Impl>()) {
    impl_->controller.onToggle = [this] {
        if (onToggle) onToggle();
    };
    impl_->controller.onLabelChanged = [this](const std::wstring& label) {
        if (onLabelChanged) onLabelChanged(label);
    };
}

NativeGlobalMicrophoneHotkey::~NativeGlobalMicrophoneHotkey() {
    deactivate();
}

void NativeGlobalMicrophoneHotkey::setRecordingActive(bool active) {
    impl_->controller.setRecordingActive(active);
}

void NativeGlobalMicrophoneHotkey::deactivate() {
    impl_->controller.deactivate();
}

std::wstring NativeGlobalMicrophoneHotkey::activeLabel() const {
    const auto& binding = impl_->controller.activeBinding();
    return binding ? binding->displayLabel : std::wstring{};
}

#else

struct NativeGlobalMicrophoneHotkey::Impl {};
NativeGlobalMicrophoneHotkey::NativeGlobalMicrophoneHotkey() : impl_(std::make_unique<Impl>()) {}
NativeGlobalMicrophoneHotkey::~NativeGlobalMicrophoneHotkey() = default;
void NativeGlobalMicrophoneHotkey::setRecordingActive(bool) {}
void NativeGlobalMicrophoneHotkey::deactivate() {}
std::wstring NativeGlobalMicrophoneHotkey::activeLabel() const { return {}; }

#endif

} // namespace graf::windows
