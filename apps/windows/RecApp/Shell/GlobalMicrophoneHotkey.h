#pragma once

#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <vector>

namespace graf::windows {

struct WindowsHotkeyBinding {
    std::uint32_t modifiers = 0;
    std::uint32_t virtualKey = 'M';
    std::wstring displayLabel;

    [[nodiscard]] bool operator==(const WindowsHotkeyBinding& other) const noexcept {
        return modifiers == other.modifiers &&
               virtualKey == other.virtualKey &&
               displayLabel == other.displayLabel;
    }

    [[nodiscard]] static std::vector<WindowsHotkeyBinding> candidates();
};

class IGlobalHotkeyRegistrar {
public:
    virtual ~IGlobalHotkeyRegistrar() = default;
    [[nodiscard]] virtual bool registerBinding(
        const WindowsHotkeyBinding& binding,
        std::function<void()> handler) = 0;
    virtual void unregister() = 0;
};

/// Регистрирует глобальное сочетание только на время активной записи (`Ctrl+Alt+M`, запасное `Ctrl+Alt+Shift+M`).
/// Не требует прав администратора и не мешает другим приложениям вне звонка.
class GlobalMicrophoneHotkeyController final {
public:
    GlobalMicrophoneHotkeyController(
        IGlobalHotkeyRegistrar& registrar,
        std::vector<WindowsHotkeyBinding> candidates = WindowsHotkeyBinding::candidates());
    ~GlobalMicrophoneHotkeyController();

    GlobalMicrophoneHotkeyController(const GlobalMicrophoneHotkeyController&) = delete;
    GlobalMicrophoneHotkeyController& operator=(const GlobalMicrophoneHotkeyController&) = delete;

    std::function<void()> onToggle;
    std::function<void(const std::wstring&)> onLabelChanged;

    void setRecordingActive(bool active);
    [[nodiscard]] std::optional<WindowsHotkeyBinding> activate();
    void deactivate();

    [[nodiscard]] const std::optional<WindowsHotkeyBinding>& activeBinding() const noexcept {
        return activeBinding_;
    }

private:
    IGlobalHotkeyRegistrar& registrar_;
    std::vector<WindowsHotkeyBinding> candidates_;
    std::optional<WindowsHotkeyBinding> activeBinding_;
};

class NativeGlobalMicrophoneHotkey final {
public:
    NativeGlobalMicrophoneHotkey();
    ~NativeGlobalMicrophoneHotkey();

    NativeGlobalMicrophoneHotkey(const NativeGlobalMicrophoneHotkey&) = delete;
    NativeGlobalMicrophoneHotkey& operator=(const NativeGlobalMicrophoneHotkey&) = delete;

    std::function<void()> onToggle;
    std::function<void(const std::wstring&)> onLabelChanged;

    void setRecordingActive(bool active);
    void deactivate();
    [[nodiscard]] std::wstring activeLabel() const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

} // namespace graf::windows
