#pragma once

#include <chrono>
#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <vector>

namespace graf::windows {

enum class MicrophoneMuteScope {
    none = 0,
    systemAndRecording = 1,
    recordingOnly = 2,
    externalSystem = 3,
    externalUnmuteConflict = 4,
};

enum class MicrophoneMuteOrigin {
    userControl = 0,
    externalSystemMute = 1,
};

enum class SystemMicrophoneMuteMethod {
    muteProperty = 0,
    volumeFallback = 1,
};

struct SystemMicrophoneMuteSnapshot {
    std::string deviceId;
    SystemMicrophoneMuteMethod method = SystemMicrophoneMuteMethod::muteProperty;
    bool previousMuted = false;
    float previousVolume = 1.0F;
    std::int64_t appliedAtUnixSeconds = 0;

    [[nodiscard]] bool operator==(const SystemMicrophoneMuteSnapshot& other) const noexcept {
        return deviceId == other.deviceId &&
               method == other.method &&
               previousMuted == other.previousMuted &&
               previousVolume == other.previousVolume &&
               appliedAtUnixSeconds == other.appliedAtUnixSeconds;
    }
};

enum class SystemMicrophoneMuteApplyOutcome {
    mutedSystemAndRecording,
    alreadyMutedExternally,
    recordingOnly,
};

struct SystemMicrophoneMuteApplyResult {
    SystemMicrophoneMuteApplyOutcome outcome = SystemMicrophoneMuteApplyOutcome::recordingOnly;
    SystemMicrophoneMuteMethod method = SystemMicrophoneMuteMethod::muteProperty;
    std::string reason;
};

enum class SystemMicrophoneExternalEventKind {
    muted,
    unmuted,
    volumeRaisedWhileMuted,
    defaultInputChanged,
};

struct SystemMicrophoneExternalEvent {
    SystemMicrophoneExternalEventKind kind = SystemMicrophoneExternalEventKind::muted;
    float volume = 0.0F;
    std::string deviceId;
};

class ISystemMicrophoneMuteRecoveryStore {
public:
    virtual ~ISystemMicrophoneMuteRecoveryStore() = default;
    [[nodiscard]] virtual std::optional<SystemMicrophoneMuteSnapshot> load() = 0;
    virtual void save(const SystemMicrophoneMuteSnapshot& snapshot) = 0;
    virtual void clear() = 0;
};

class ISystemMicrophoneMuteBackend {
public:
    virtual ~ISystemMicrophoneMuteBackend() = default;
    [[nodiscard]] virtual std::optional<std::string> defaultInputDeviceId() = 0;
    [[nodiscard]] virtual std::optional<bool> readMuted(const std::string& deviceId) = 0;
    [[nodiscard]] virtual bool setMuted(bool muted, const std::string& deviceId) = 0;
    [[nodiscard]] virtual std::optional<float> readVolume(const std::string& deviceId) = 0;
    [[nodiscard]] virtual bool setVolume(float volume, const std::string& deviceId) = 0;
    virtual void startObserving(
        const std::string& deviceId,
        bool followDefaultInput,
        std::function<void(SystemMicrophoneExternalEvent)> callback) = 0;
    virtual void stopObserving() = 0;
};

/// Чистая кроссплатформенная логика единого системного Mute микрофона:
/// - выключает устройство ОС (`IAudioEndpointVolume::SetMute` с запасным `SetMasterVolumeLevelScalar`);
/// - сохраняет снимок восстановления ДО переключения (защита от аварийного завершения);
/// - отличает собственные изменения от внешних (по GUID контекста на Windows);
/// - защищает `volumeFallback` от автоподъёма громкости браузером (AGC) в пределах окна;
/// - при внешнем включении во время Mute от GRAF оставляет запись на паузе (fail-closed).
class SystemMicrophoneMuteController final {
public:
    using Clock = std::function<std::chrono::steady_clock::time_point()>;
    using WallClock = std::function<std::int64_t()>;

    SystemMicrophoneMuteController(
        ISystemMicrophoneMuteBackend& backend,
        ISystemMicrophoneMuteRecoveryStore& recoveryStore,
        Clock clock = [] { return std::chrono::steady_clock::now(); },
        WallClock wallClock = [] {
            return std::chrono::duration_cast<std::chrono::seconds>(
                std::chrono::system_clock::now().time_since_epoch()).count();
        });
    ~SystemMicrophoneMuteController();

    SystemMicrophoneMuteController(const SystemMicrophoneMuteController&) = delete;
    SystemMicrophoneMuteController& operator=(const SystemMicrophoneMuteController&) = delete;

    std::function<void(MicrophoneMuteOrigin)> onExternalMuteRequested;
    std::function<void(MicrophoneMuteOrigin)> onExternalUnmuteRequested;
    std::function<void()> onExternalUnmuteConflict;
    std::function<void(const std::string&)> onDefaultInputChangedWhileMuted;

    [[nodiscard]] bool recoverIfNeeded();
    void beginMonitoring(const std::string& selectedDeviceId);
    void endMonitoringAndRestore();

    [[nodiscard]] SystemMicrophoneMuteApplyResult applyMute(
        const std::string& selectedDeviceId,
        MicrophoneMuteOrigin origin);
    void rollbackAfterFailedPause();
    [[nodiscard]] bool restoreForResume(
        const std::string& selectedDeviceId,
        MicrophoneMuteOrigin origin);
    void restoreIfOwned();

    void handleExternalEvent(const SystemMicrophoneExternalEvent& event);

    [[nodiscard]] const std::optional<SystemMicrophoneMuteSnapshot>& ownedSnapshot() const noexcept {
        return ownedSnapshot_;
    }
    [[nodiscard]] MicrophoneMuteScope activeScope() const noexcept { return activeScope_; }
    [[nodiscard]] MicrophoneMuteOrigin pauseOrigin() const noexcept { return pauseOrigin_; }
    [[nodiscard]] const std::string& monitoringDeviceId() const noexcept { return monitoringDeviceId_; }

private:
    static constexpr std::size_t kMaxAgcReassertions = 3;
    static constexpr std::chrono::seconds kAgcWindow{10};

    [[nodiscard]] std::string resolveTargetDeviceId(const std::string& selectedDeviceId);
    [[nodiscard]] bool restoreSnapshot(const SystemMicrophoneMuteSnapshot& snapshot, bool onlyIfStillMuted);
    void startBackendObservation(const std::string& deviceId, bool followDefault);

    ISystemMicrophoneMuteBackend& backend_;
    ISystemMicrophoneMuteRecoveryStore& recoveryStore_;
    Clock clock_;
    WallClock wallClock_;

    std::optional<SystemMicrophoneMuteSnapshot> ownedSnapshot_;
    MicrophoneMuteScope activeScope_ = MicrophoneMuteScope::none;
    MicrophoneMuteOrigin pauseOrigin_ = MicrophoneMuteOrigin::userControl;
    std::string monitoringDeviceId_;
    bool monitoringFollowsDefault_ = false;
    bool recordingActive_ = false;
    std::vector<std::chrono::steady_clock::time_point> agcReassertTimes_;
};

/// Реализация для Windows (WASAPI / Core Audio IAudioEndpointVolume + Registry recovery).
/// На не-Windows платформах работает как безопасная заглушка для переносимых тестов.
class NativeSystemMicrophoneMuteService final {
public:
    NativeSystemMicrophoneMuteService();
    ~NativeSystemMicrophoneMuteService();

    NativeSystemMicrophoneMuteService(const NativeSystemMicrophoneMuteService&) = delete;
    NativeSystemMicrophoneMuteService& operator=(const NativeSystemMicrophoneMuteService&) = delete;

    std::function<void(MicrophoneMuteOrigin)> onExternalMuteRequested;
    std::function<void(MicrophoneMuteOrigin)> onExternalUnmuteRequested;
    std::function<void()> onExternalUnmuteConflict;
    std::function<void(const std::string&)> onDefaultInputChangedWhileMuted;

    [[nodiscard]] bool recoverIfNeeded();
    void beginMonitoring(const std::string& selectedDeviceId);
    void endMonitoringAndRestore();
    [[nodiscard]] SystemMicrophoneMuteApplyResult applyMute(
        const std::string& selectedDeviceId,
        MicrophoneMuteOrigin origin);
    void rollbackAfterFailedPause();
    [[nodiscard]] bool restoreForResume(
        const std::string& selectedDeviceId,
        MicrophoneMuteOrigin origin);
    void drainPendingEvents();

    [[nodiscard]] MicrophoneMuteScope activeScope() const noexcept;
    [[nodiscard]] MicrophoneMuteOrigin pauseOrigin() const noexcept;
    [[nodiscard]] bool ownsOsMute() const noexcept;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

} // namespace graf::windows
