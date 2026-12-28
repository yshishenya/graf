#include "Audio/SystemMicrophoneMute.h"
#include "Shell/FloatingRecordingPill.h"
#include "Shell/GlobalMicrophoneHotkey.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <cmath>
#include <map>
#include <set>
#include <string>
#include <vector>

using namespace graf::windows;

namespace {

class FakeMuteBackend final : public ISystemMicrophoneMuteBackend {
public:
    std::string defaultId = "win-mic-1";
    std::map<std::string, bool> muted;
    std::map<std::string, bool> supportsMute{{"win-mic-1", true}, {"win-mic-2", true}};
    std::map<std::string, float> volumes{{"win-mic-1", 0.75F}};
    std::map<std::string, bool> supportsVolume{{"win-mic-1", true}, {"win-mic-2", true}};
    bool lockExternalMute = false;
    bool failSetMuted = false;
    bool failSetVolume = false;
    std::vector<std::pair<std::string, bool>> setMutedCalls;
    std::vector<std::pair<std::string, float>> setVolumeCalls;
    int stopObservingCalls = 0;
    std::function<void(SystemMicrophoneExternalEvent)> observer;

    std::optional<std::string> defaultInputDeviceId() override {
        return defaultId.empty() ? std::nullopt : std::optional<std::string>(defaultId);
    }

    std::optional<bool> readMuted(const std::string& deviceId) override {
        if (!supportsMute[deviceId]) return std::nullopt;
        const auto it = muted.find(deviceId);
        return it == muted.end() ? false : it->second;
    }

    bool setMuted(bool value, const std::string& deviceId) override {
        setMutedCalls.emplace_back(deviceId, value);
        if (!supportsMute[deviceId] || failSetMuted) return false;
        if (!value && lockExternalMute) return true;
        muted[deviceId] = value;
        return true;
    }

    std::optional<float> readVolume(const std::string& deviceId) override {
        if (!supportsVolume[deviceId]) return std::nullopt;
        const auto it = volumes.find(deviceId);
        return it == volumes.end() ? std::nullopt : std::optional<float>(it->second);
    }

    bool setVolume(float volume, const std::string& deviceId) override {
        setVolumeCalls.emplace_back(deviceId, volume);
        if (!supportsVolume[deviceId] || failSetVolume) return false;
        volumes[deviceId] = volume;
        return true;
    }

    void startObserving(
        const std::string&,
        bool,
        std::function<void(SystemMicrophoneExternalEvent)> callback) override {
        observer = std::move(callback);
    }

    void stopObserving() override {
        ++stopObservingCalls;
        observer = {};
    }
};

class InMemoryRecoveryStore final : public ISystemMicrophoneMuteRecoveryStore {
public:
    std::optional<SystemMicrophoneMuteSnapshot> saved;
    int saveCalls = 0;
    int clearCalls = 0;

    std::optional<SystemMicrophoneMuteSnapshot> load() override { return saved; }
    void save(const SystemMicrophoneMuteSnapshot& snapshot) override {
        saved = snapshot;
        ++saveCalls;
    }
    void clear() override {
        saved.reset();
        ++clearCalls;
    }
};

class FakeHotkeyRegistrar final : public IGlobalHotkeyRegistrar {
public:
    std::set<std::wstring> occupied;
    std::optional<WindowsHotkeyBinding> registered;
    std::function<void()> handler;
    int unregisterCalls = 0;

    bool registerBinding(const WindowsHotkeyBinding& binding, std::function<void()> cb) override {
        if (occupied.count(binding.displayLabel) != 0) return false;
        registered = binding;
        handler = std::move(cb);
        return true;
    }

    void unregister() override {
        registered.reset();
        handler = {};
        ++unregisterCalls;
    }
};

void testMuteAndRestore() {
    FakeMuteBackend backend;
    InMemoryRecoveryStore store;
    SystemMicrophoneMuteController controller(backend, store);

    controller.beginMonitoring("");
    const auto applied = controller.applyMute("", MicrophoneMuteOrigin::userControl);
    assert(applied.outcome == SystemMicrophoneMuteApplyOutcome::mutedSystemAndRecording);
    assert(applied.method == SystemMicrophoneMuteMethod::muteProperty);
    assert(backend.muted["win-mic-1"]);
    assert(store.saved.has_value());
    assert(controller.activeScope() == MicrophoneMuteScope::systemAndRecording);

    assert(controller.restoreForResume("", MicrophoneMuteOrigin::userControl));
    assert(!backend.muted["win-mic-1"]);
    assert(!store.saved.has_value());
    assert(controller.activeScope() == MicrophoneMuteScope::none);
}

void testVolumeFallbackAndAgcCap() {
    FakeMuteBackend backend;
    backend.supportsMute["win-mic-1"] = false;
    backend.volumes["win-mic-1"] = 0.75F;
    InMemoryRecoveryStore store;
    auto now = std::chrono::steady_clock::time_point{};
    SystemMicrophoneMuteController controller(backend, store, [&] { return now; });

    int conflicts = 0;
    controller.onExternalUnmuteConflict = [&] { ++conflicts; };

    controller.beginMonitoring("win-mic-1");
    const auto applied = controller.applyMute("win-mic-1", MicrophoneMuteOrigin::userControl);
    assert(applied.outcome == SystemMicrophoneMuteApplyOutcome::mutedSystemAndRecording);
    assert(applied.method == SystemMicrophoneMuteMethod::volumeFallback);
    assert(std::fabs(backend.volumes["win-mic-1"]) < 0.001F);

    for (int i = 0; i < 3; ++i) {
        now += std::chrono::seconds(1);
        controller.handleExternalEvent({SystemMicrophoneExternalEventKind::volumeRaisedWhileMuted, 0.8F, {}});
    }
    assert(conflicts == 0);
    assert(backend.setVolumeCalls.size() == 4);

    now += std::chrono::seconds(1);
    controller.handleExternalEvent({SystemMicrophoneExternalEventKind::volumeRaisedWhileMuted, 0.8F, {}});
    assert(conflicts == 1);
    assert(controller.activeScope() == MicrophoneMuteScope::externalUnmuteConflict);

    assert(controller.restoreForResume("win-mic-1", MicrophoneMuteOrigin::userControl));
    assert(std::fabs(backend.volumes["win-mic-1"] - 0.75F) < 0.001F);
}

void testOwnershipAndRecoveryAndFailClosed() {
    // Не забираем владение чужим системным Mute.
    {
        FakeMuteBackend backend;
        backend.muted["win-mic-1"] = true;
        InMemoryRecoveryStore store;
        SystemMicrophoneMuteController controller(backend, store);
        controller.beginMonitoring("win-mic-1");
        const auto res = controller.applyMute("win-mic-1", MicrophoneMuteOrigin::userControl);
        assert(res.outcome == SystemMicrophoneMuteApplyOutcome::alreadyMutedExternally);
        assert(!controller.ownedSnapshot().has_value());
        controller.endMonitoringAndRestore();
        assert(backend.muted["win-mic-1"]);
    }

    // Явное включение в GRAF при заблокированном аппаратном переключателе возвращает false.
    {
        FakeMuteBackend backend;
        backend.muted["win-mic-1"] = true;
        backend.lockExternalMute = true;
        InMemoryRecoveryStore store;
        SystemMicrophoneMuteController controller(backend, store);
        (void)controller.applyMute("win-mic-1", MicrophoneMuteOrigin::externalSystemMute);
        assert(!controller.restoreForResume("win-mic-1", MicrophoneMuteOrigin::userControl));
    }

    // Откат при ошибке локальной паузы и восстановление после сбоя.
    {
        FakeMuteBackend backend;
        InMemoryRecoveryStore store;
        SystemMicrophoneMuteController controller(backend, store);
        (void)controller.applyMute("win-mic-1", MicrophoneMuteOrigin::userControl);
        controller.rollbackAfterFailedPause();
        assert(!backend.muted["win-mic-1"]);
        assert(!store.saved.has_value());

        store.saved = SystemMicrophoneMuteSnapshot{
            "win-mic-1", SystemMicrophoneMuteMethod::muteProperty, false, 1.0F, 1};
        backend.muted["win-mic-1"] = true;
        assert(controller.recoverIfNeeded());
        assert(!backend.muted["win-mic-1"]);
        assert(!store.saved.has_value());
    }

    // Внешнее включение при владении GRAF оставляет запись на паузе (fail-closed) и смена устройства возвращает старое.
    {
        FakeMuteBackend backend;
        InMemoryRecoveryStore store;
        SystemMicrophoneMuteController controller(backend, store);
        int muteEvents = 0, unmuteEvents = 0, conflicts = 0;
        controller.onExternalMuteRequested = [&](MicrophoneMuteOrigin) { ++muteEvents; };
        controller.onExternalUnmuteRequested = [&](MicrophoneMuteOrigin) { ++unmuteEvents; };
        controller.onExternalUnmuteConflict = [&] { ++conflicts; };

        controller.beginMonitoring("");
        controller.handleExternalEvent({SystemMicrophoneExternalEventKind::muted, 0.0F, {}});
        assert(muteEvents == 1);
        controller.handleExternalEvent({SystemMicrophoneExternalEventKind::unmuted, 0.0F, {}});
        assert(unmuteEvents == 1);
        assert(conflicts == 0);

        (void)controller.restoreForResume("", MicrophoneMuteOrigin::externalSystemMute);
        (void)controller.applyMute("", MicrophoneMuteOrigin::userControl);
        controller.handleExternalEvent({SystemMicrophoneExternalEventKind::unmuted, 0.0F, {}});
        assert(conflicts == 1);
        assert(unmuteEvents == 1);
        assert(controller.activeScope() == MicrophoneMuteScope::externalUnmuteConflict);

        std::string switchedDevice;
        controller.onDefaultInputChangedWhileMuted = [&](const std::string& id) { switchedDevice = id; };
        controller.handleExternalEvent({SystemMicrophoneExternalEventKind::defaultInputChanged, 0.0F, "win-mic-2"});
        assert(!backend.muted["win-mic-1"]);
        assert(controller.activeScope() == MicrophoneMuteScope::recordingOnly);
        assert(switchedDevice == "win-mic-2");
        assert(controller.monitoringDeviceId() == "win-mic-2");
    }
}

void testGlobalHotkey() {
    FakeHotkeyRegistrar registrar;
    registrar.occupied.insert(L"Ctrl+Alt+M");
    std::vector<std::wstring> labels;
    int toggles = 0;
    GlobalMicrophoneHotkeyController controller(registrar);
    controller.onLabelChanged = [&](const std::wstring& label) { labels.push_back(label); };
    controller.onToggle = [&] { ++toggles; };

    controller.setRecordingActive(false);
    assert(!controller.activeBinding().has_value());

    controller.setRecordingActive(true);
    assert(controller.activeBinding().has_value());
    assert(controller.activeBinding()->displayLabel == L"Ctrl+Alt+Shift+M");
    registrar.handler();
    assert(toggles == 1);

    controller.setRecordingActive(false);
    assert(!controller.activeBinding().has_value());
    assert(registrar.unregisterCalls == 1);
    assert(labels.size() == 2 && labels[0] == L"Ctrl+Alt+Shift+M" && labels[1].empty());

    registrar.occupied.insert(L"Ctrl+Alt+Shift+M");
    assert(!controller.activate().has_value());
}

void testFloatingPillLayout() {
    const NoticeRect work{0, 0, 1920, 1040};
    const auto def = FloatingPillLayout::defaultFrame(work, 96);
    assert(def.width == 48 && def.height == 148);
    assert(def.x == 1920 - 48 - 16);

    const auto leftSnap = FloatingPillLayout::snappedFrame(10, 400, work, 96);
    assert(leftSnap.x == 16);
    const auto rightSnap = FloatingPillLayout::snappedFrame(1860, 400, work, 96);
    assert(rightSnap.x == 1920 - 48 - 16);
    const auto middle = FloatingPillLayout::snappedFrame(700, 400, work, 96);
    assert(middle.x == 700);

    const auto clamped = FloatingPillLayout::clampOrigin(-50, 2000, work, 96);
    assert(clamped.x == 0 && clamped.y + clamped.height == 1040);

    const auto calloutLeft = FloatingPillLayout::calloutFrame(rightSnap, work, 96);
    assert(calloutLeft.x + calloutLeft.width <= rightSnap.x);
    const auto calloutRight = FloatingPillLayout::calloutFrame(leftSnap, work, 96);
    assert(calloutRight.x >= leftSnap.x + leftSnap.width);

    const auto dynamicCallout = FloatingPillLayout::calloutFrame(rightSnap, work, 96, 340, 108);
    assert(dynamicCallout.width == 340);
    assert(dynamicCallout.height == 108);
    assert(dynamicCallout.x + dynamicCallout.width <= rightSnap.x);
    assert(dynamicCallout.y >= work.y + 8 && dynamicCallout.y + dynamicCallout.height <= work.y + work.height - 8);

    const NoticeRect smallWork{0, 0, 260, 120};
    const auto clampedCallout = FloatingPillLayout::calloutFrame(FloatingPillLayout::defaultFrame(smallWork, 96), smallWork, 96, 400, 200);
    assert(clampedCallout.width == 260 - 16);
    assert(clampedCallout.height == 120 - 16);

    assert(FloatingPillLayout::scale(48, 144) == 72);
    assert(FloatingPillLayout::formatElapsed(65) == L"1:05");
    assert(FloatingPillLayout::formatElapsed(3665) == L"1:01:05");

    assert(FloatingPillLayout::shouldShow(SessionState::starting, false));
    assert(FloatingPillLayout::shouldShow(SessionState::recording, false));
    assert(FloatingPillLayout::shouldShow(SessionState::paused, false));
    assert(FloatingPillLayout::shouldShow(SessionState::degraded, false));
    assert(!FloatingPillLayout::shouldShow(SessionState::recording, true));
    assert(!FloatingPillLayout::shouldShow(SessionState::idle, false));
    assert(!FloatingPillLayout::shouldShow(SessionState::stopping, false));
    assert(!FloatingPillLayout::shouldShow(SessionState::finalizing, false));
}

void testReviewRegressions() {
    // 1. При ошибке возврата снимок владения и журнал восстановления сохраняются.
    {
        FakeMuteBackend backend;
        InMemoryRecoveryStore store;
        SystemMicrophoneMuteController controller(backend, store);
        controller.beginMonitoring("win-mic-1");
        const auto applied = controller.applyMute("win-mic-1", MicrophoneMuteOrigin::userControl);
        assert(applied.outcome == SystemMicrophoneMuteApplyOutcome::mutedSystemAndRecording);

        backend.failSetMuted = true;
        assert(!controller.restoreForResume("win-mic-1", MicrophoneMuteOrigin::userControl));
        assert(controller.ownedSnapshot().has_value());
        assert(store.saved.has_value());

        controller.restoreIfOwned();
        assert(controller.ownedSnapshot().has_value());
        assert(store.saved.has_value());

        assert(!controller.recoverIfNeeded());
        assert(controller.ownedSnapshot().has_value());
        assert(store.saved.has_value());

        backend.failSetMuted = false;
        assert(controller.recoverIfNeeded());
        assert(!controller.ownedSnapshot().has_value());
        assert(!store.saved.has_value());

        // Недоступное устройство сохраняет журнал восстановления (и muteProperty, и volumeFallback).
        store.saved = SystemMicrophoneMuteSnapshot{
            "offline-mic", SystemMicrophoneMuteMethod::muteProperty, false, 1.0F, 1};
        assert(!controller.recoverIfNeeded());
        assert(store.saved.has_value());
        store.saved = SystemMicrophoneMuteSnapshot{
            "offline-mic", SystemMicrophoneMuteMethod::volumeFallback, false, 0.7F, 1};
        assert(!controller.recoverIfNeeded());
        assert(store.saved.has_value());
    }

    // 2. Отказ при повторном обнулении громкости сразу сообщает о конфликте.
    {
        FakeMuteBackend backend;
        backend.supportsMute["win-mic-1"] = false;
        backend.volumes["win-mic-1"] = 0.75F;
        InMemoryRecoveryStore store;
        SystemMicrophoneMuteController controller(backend, store);
        int conflicts = 0;
        controller.onExternalUnmuteConflict = [&] { ++conflicts; };

        controller.beginMonitoring("win-mic-1");
        const auto applied = controller.applyMute("win-mic-1", MicrophoneMuteOrigin::userControl);
        assert(applied.method == SystemMicrophoneMuteMethod::volumeFallback);

        backend.failSetVolume = true;
        controller.handleExternalEvent({SystemMicrophoneExternalEventKind::volumeRaisedWhileMuted, 0.8F, {}});
        assert(conflicts == 1);
        assert(controller.activeScope() == MicrophoneMuteScope::externalUnmuteConflict);
    }

    // 3. Внешне обнулённая громкость без поддержки Mute не даёт ложноположительного resume.
    {
        FakeMuteBackend backend;
        backend.supportsMute["win-mic-1"] = false;
        backend.volumes["win-mic-1"] = 0.0F;
        InMemoryRecoveryStore store;
        SystemMicrophoneMuteController controller(backend, store);

        controller.beginMonitoring("win-mic-1");
        const auto applied = controller.applyMute("win-mic-1", MicrophoneMuteOrigin::userControl);
        assert(applied.outcome == SystemMicrophoneMuteApplyOutcome::alreadyMutedExternally);
        assert(!controller.ownedSnapshot().has_value());
        assert(!controller.restoreForResume("win-mic-1", MicrophoneMuteOrigin::userControl));
    }
}

} // namespace

int main() {
    testMuteAndRestore();
    testVolumeFallbackAndAgcCap();
    testOwnershipAndRecoveryAndFailClosed();
    testGlobalHotkey();
    testFloatingPillLayout();
    testReviewRegressions();
    return 0;
}
