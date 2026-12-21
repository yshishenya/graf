#pragma once

#include "../Audio/SystemMicrophoneMute.h"
#include "../Contracts/WindowsDesktopContracts.h"
#include "RecordingNoticePresenter.h"

#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <string>

namespace graf::windows {

enum class FloatingPillNoticeTone {
    mutedSystem,
    mutedRecordingOnly,
    unmuted,
    warning,
};

struct FloatingPillNotice {
    std::wstring title;
    std::wstring subtitle;
    FloatingPillNoticeTone tone = FloatingPillNoticeTone::mutedSystem;
    std::uint64_t sequence = 0;
};

struct FloatingPillState {
    SessionState state = SessionState::idle;
    bool stopAvailable = false;
    bool privacyPending = false;
    std::uint64_t elapsedSeconds = 0;
    MicrophoneMuteScope muteScope = MicrophoneMuteScope::none;
    std::wstring hotkeyLabel;
    std::optional<FloatingPillNotice> notice;
    bool canHideForSession = true;
    std::string sessionId;
};

/// Чистая геометрия плавающей кнопки (единые размеры с macOS по ориентиру Krisp 3.20.9).
/// Координаты в DIP при dpi=96, на Windows масштабируются под DPI монитора.
struct FloatingPillLayout {
    static constexpr int kPillWidthDip = 48;
    static constexpr int kPillHeightDip = 148;
    static constexpr int kDefaultMarginDip = 16;
    static constexpr int kSnapThresholdDip = 48;
    static constexpr int kCalloutGapDip = 10;
    static constexpr int kCalloutMinWidthDip = 220;
    static constexpr int kCalloutMaxWidthDip = 340;
    static constexpr int kCalloutWidthDip = 264;
    static constexpr int kCalloutHeightDip = 58;

    [[nodiscard]] static int scale(int dip, int dpi) noexcept;
    [[nodiscard]] static NoticeRect defaultFrame(NoticeRect workArea, int dpi = 96) noexcept;
    [[nodiscard]] static NoticeRect clampOrigin(int x, int y, NoticeRect workArea, int dpi = 96) noexcept;
    [[nodiscard]] static NoticeRect snappedFrame(int x, int y, NoticeRect workArea, int dpi = 96) noexcept;
    [[nodiscard]] static NoticeRect calloutFrame(
        NoticeRect pillFrame,
        NoticeRect workArea,
        int dpi = 96,
        int widthPx = 0,
        int heightPx = 0) noexcept;
    [[nodiscard]] static bool shouldShow(SessionState state, bool hiddenForSession) noexcept;
    [[nodiscard]] static std::wstring formatElapsed(std::uint64_t seconds);
};

/// Нативная плавающая кнопка управления микрофоном и записью поверх всех окон на Windows:
/// - без заголовка окна, не забирает фокус у Zoom / Teams / браузера (`WS_EX_NOACTIVATE`);
/// - скрывается из демонстрации экрана (`WDA_EXCLUDEFROMCAPTURE` при поддержке ОС);
/// - перетаскивается с прилипанием к краям монитора и сохранением позиции в реестре;
/// - показывает временную боковую плашку статуса после переключения микрофона;
/// - поддерживает светлую/тёмную темы, Высокую контрастность и фокус с клавиатуры (`F6`).
class FloatingRecordingPill final {
public:
    FloatingRecordingPill();
    ~FloatingRecordingPill();

    FloatingRecordingPill(const FloatingRecordingPill&) = delete;
    FloatingRecordingPill& operator=(const FloatingRecordingPill&) = delete;

    std::function<void()> onToggleMicrophone;
    std::function<void()> onStopRecording;
    std::function<void()> onOpenMainWindow;

    void setDarkTheme(bool isDark);
    void update(const FloatingPillState& state);
    void hide();
    void resetPosition();
    void focus();

    [[nodiscard]] bool available() const noexcept;
    [[nodiscard]] bool visible() const noexcept;
    [[nodiscard]] bool hiddenForSession() const noexcept;
    [[nodiscard]] std::optional<NoticeRect> screenFrame() const noexcept;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

} // namespace graf::windows
