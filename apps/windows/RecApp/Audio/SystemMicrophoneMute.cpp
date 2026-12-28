#include "SystemMicrophoneMute.h"

#include <algorithm>
#include <cmath>
#include <locale>
#include <mutex>
#include <sstream>
#include <utility>

#ifdef _WIN32
#include <windows.h>
#include <endpointvolume.h>
#include <mmdeviceapi.h>
#include <wrl/client.h>
#include <wrl/implements.h>
#include "../Contracts/JsonReader.h"
#include "../Contracts/JsonString.h"
#endif

namespace graf::windows {

SystemMicrophoneMuteController::SystemMicrophoneMuteController(
    ISystemMicrophoneMuteBackend& backend,
    ISystemMicrophoneMuteRecoveryStore& recoveryStore,
    Clock clock,
    WallClock wallClock)
    : backend_(backend),
      recoveryStore_(recoveryStore),
      clock_(std::move(clock)),
      wallClock_(std::move(wallClock)) {}

SystemMicrophoneMuteController::~SystemMicrophoneMuteController() {
    endMonitoringAndRestore();
}

bool SystemMicrophoneMuteController::recoverIfNeeded() {
    const auto snapshot = recoveryStore_.load();
    if (!snapshot) return false;
    const bool restored = restoreSnapshot(*snapshot, true);
    if (restored) {
        recoveryStore_.clear();
        if (ownedSnapshot_ && *ownedSnapshot_ == *snapshot) {
            ownedSnapshot_.reset();
        }
    }
    return restored;
}

void SystemMicrophoneMuteController::beginMonitoring(const std::string& selectedDeviceId) {
    recordingActive_ = true;
    monitoringFollowsDefault_ = selectedDeviceId.empty();
    agcReassertTimes_.clear();
    if (monitoringFollowsDefault_) {
        const auto def = backend_.defaultInputDeviceId();
        monitoringDeviceId_ = def.value_or("");
    } else {
        monitoringDeviceId_ = selectedDeviceId;
    }
    if (!monitoringDeviceId_.empty()) {
        startBackendObservation(monitoringDeviceId_, monitoringFollowsDefault_);
    }
}

void SystemMicrophoneMuteController::endMonitoringAndRestore() {
    recordingActive_ = false;
    backend_.stopObserving();
    monitoringDeviceId_.clear();
    monitoringFollowsDefault_ = false;
    agcReassertTimes_.clear();
    restoreIfOwned();
    activeScope_ = MicrophoneMuteScope::none;
    pauseOrigin_ = MicrophoneMuteOrigin::userControl;
}

SystemMicrophoneMuteApplyResult SystemMicrophoneMuteController::applyMute(
    const std::string& selectedDeviceId,
    MicrophoneMuteOrigin origin) {
    pauseOrigin_ = origin;
    const auto targetId = resolveTargetDeviceId(selectedDeviceId);

    if (origin == MicrophoneMuteOrigin::externalSystemMute) {
        activeScope_ = MicrophoneMuteScope::externalSystem;
        return {SystemMicrophoneMuteApplyOutcome::alreadyMutedExternally,
                SystemMicrophoneMuteMethod::muteProperty,
                "external_system_mute"};
    }

    if (targetId.empty()) {
        activeScope_ = MicrophoneMuteScope::recordingOnly;
        return {SystemMicrophoneMuteApplyOutcome::recordingOnly,
                SystemMicrophoneMuteMethod::muteProperty,
                "no_device"};
    }

    if (ownedSnapshot_ && ownedSnapshot_->deviceId == targetId) {
        activeScope_ = MicrophoneMuteScope::systemAndRecording;
        return {SystemMicrophoneMuteApplyOutcome::mutedSystemAndRecording,
                ownedSnapshot_->method,
                {}};
    }

    const auto existingMute = backend_.readMuted(targetId);
    if (existingMute.has_value() && *existingMute) {
        ownedSnapshot_.reset();
        activeScope_ = MicrophoneMuteScope::externalSystem;
        return {SystemMicrophoneMuteApplyOutcome::alreadyMutedExternally,
                SystemMicrophoneMuteMethod::muteProperty,
                "already_muted"};
    }

    // Попытка 1: штатный флаг IAudioEndpointVolume::SetMute (с журналом восстановления ДО вызова).
    SystemMicrophoneMuteSnapshot muteSnapshot;
    muteSnapshot.deviceId = targetId;
    muteSnapshot.method = SystemMicrophoneMuteMethod::muteProperty;
    muteSnapshot.previousMuted = false;
    muteSnapshot.appliedAtUnixSeconds = wallClock_();
    recoveryStore_.save(muteSnapshot);

    if (backend_.setMuted(true, targetId)) {
        ownedSnapshot_ = muteSnapshot;
        activeScope_ = MicrophoneMuteScope::systemAndRecording;
        return {SystemMicrophoneMuteApplyOutcome::mutedSystemAndRecording,
                SystemMicrophoneMuteMethod::muteProperty,
                {}};
    }

    // Попытка 2: запасной вариант через громкость микрофона (если драйвер не поддерживает Mute).
    const auto currentVolume = backend_.readVolume(targetId);
    if (currentVolume.has_value() && std::isfinite(*currentVolume)) {
        const float clamped = (std::max)(0.0F, (std::min)(1.0F, *currentVolume));
        if (clamped <= 0.001F) {
            recoveryStore_.clear();
            activeScope_ = MicrophoneMuteScope::externalSystem;
            return {SystemMicrophoneMuteApplyOutcome::alreadyMutedExternally,
                    SystemMicrophoneMuteMethod::volumeFallback,
                    "already_zero_volume"};
        }
        SystemMicrophoneMuteSnapshot volumeSnapshot;
        volumeSnapshot.deviceId = targetId;
        volumeSnapshot.method = SystemMicrophoneMuteMethod::volumeFallback;
        volumeSnapshot.previousVolume = clamped;
        volumeSnapshot.appliedAtUnixSeconds = wallClock_();
        recoveryStore_.save(volumeSnapshot);

        if (backend_.setVolume(0.0F, targetId)) {
            ownedSnapshot_ = volumeSnapshot;
            activeScope_ = MicrophoneMuteScope::systemAndRecording;
            return {SystemMicrophoneMuteApplyOutcome::mutedSystemAndRecording,
                    SystemMicrophoneMuteMethod::volumeFallback,
                    {}};
        }
    }

    recoveryStore_.clear();
    activeScope_ = MicrophoneMuteScope::recordingOnly;
    return {SystemMicrophoneMuteApplyOutcome::recordingOnly,
            SystemMicrophoneMuteMethod::muteProperty,
            "property_not_supported"};
}

void SystemMicrophoneMuteController::rollbackAfterFailedPause() {
    restoreIfOwned();
    activeScope_ = MicrophoneMuteScope::none;
    pauseOrigin_ = MicrophoneMuteOrigin::userControl;
}

bool SystemMicrophoneMuteController::restoreForResume(
    const std::string& selectedDeviceId,
    MicrophoneMuteOrigin origin) {
    struct ResetScope {
        MicrophoneMuteScope& scope;
        MicrophoneMuteOrigin& pauseOrigin;
        std::vector<std::chrono::steady_clock::time_point>& agc;
        ~ResetScope() {
            scope = MicrophoneMuteScope::none;
            pauseOrigin = MicrophoneMuteOrigin::userControl;
            agc.clear();
        }
    } reset{activeScope_, pauseOrigin_, agcReassertTimes_};

    if (ownedSnapshot_) {
        const auto snapshot = *ownedSnapshot_;
        const bool restored = restoreSnapshot(snapshot, false);
        if (restored) {
            ownedSnapshot_.reset();
            recoveryStore_.clear();
        }
        return restored;
    }

    if (origin != MicrophoneMuteOrigin::externalSystemMute) {
        const auto targetId = resolveTargetDeviceId(selectedDeviceId);
        if (!targetId.empty()) {
            const auto muted = backend_.readMuted(targetId);
            if (muted.has_value() && *muted) {
                if (!backend_.setMuted(false, targetId)) return false;
                const auto after = backend_.readMuted(targetId);
                return !after.has_value() || !*after;
            }
            const auto volume = backend_.readVolume(targetId);
            if (volume.has_value() && std::isfinite(*volume) && *volume <= 0.001F) {
                return false;
            }
        }
    }
    return true;
}

void SystemMicrophoneMuteController::restoreIfOwned() {
    if (!ownedSnapshot_) return;
    const auto snapshot = *ownedSnapshot_;
    if (restoreSnapshot(snapshot, false)) {
        ownedSnapshot_.reset();
        recoveryStore_.clear();
    }
}

void SystemMicrophoneMuteController::handleExternalEvent(const SystemMicrophoneExternalEvent& event) {
    if (!recordingActive_) return;
    switch (event.kind) {
    case SystemMicrophoneExternalEventKind::defaultInputChanged: {
        if (!monitoringFollowsDefault_) return;
        const bool hadOwnedMute = ownedSnapshot_ && ownedSnapshot_->deviceId != event.deviceId;
        if (hadOwnedMute) {
            restoreIfOwned();
            activeScope_ = MicrophoneMuteScope::recordingOnly;
        }
        monitoringDeviceId_ = event.deviceId;
        if (!monitoringDeviceId_.empty()) {
            startBackendObservation(monitoringDeviceId_, true);
        }
        if (hadOwnedMute && onDefaultInputChangedWhileMuted) {
            onDefaultInputChangedWhileMuted(event.deviceId);
        }
        break;
    }
    case SystemMicrophoneExternalEventKind::muted:
        if (ownedSnapshot_) return;
        if (activeScope_ == MicrophoneMuteScope::none) {
            activeScope_ = MicrophoneMuteScope::externalSystem;
            pauseOrigin_ = MicrophoneMuteOrigin::externalSystemMute;
            if (onExternalMuteRequested) onExternalMuteRequested(MicrophoneMuteOrigin::externalSystemMute);
        }
        break;
    case SystemMicrophoneExternalEventKind::unmuted:
        if (ownedSnapshot_) {
            // Fail-closed для приватности: не снимаем паузу в записи без действия пользователя.
            activeScope_ = MicrophoneMuteScope::externalUnmuteConflict;
            if (onExternalUnmuteConflict) onExternalUnmuteConflict();
        } else if (activeScope_ == MicrophoneMuteScope::externalSystem &&
                   pauseOrigin_ == MicrophoneMuteOrigin::externalSystemMute) {
            if (onExternalUnmuteRequested) onExternalUnmuteRequested(MicrophoneMuteOrigin::externalSystemMute);
        }
        break;
    case SystemMicrophoneExternalEventKind::volumeRaisedWhileMuted: {
        if (!ownedSnapshot_ || ownedSnapshot_->method != SystemMicrophoneMuteMethod::volumeFallback) return;
        if (!std::isfinite(event.volume) || event.volume <= 0.01F) return;
        const auto now = clock_();
        agcReassertTimes_.erase(
            std::remove_if(agcReassertTimes_.begin(), agcReassertTimes_.end(),
                           [&](const auto& ts) { return now - ts >= kAgcWindow; }),
            agcReassertTimes_.end());
        if (agcReassertTimes_.size() < kMaxAgcReassertions) {
            agcReassertTimes_.push_back(now);
            if (!backend_.setVolume(0.0F, ownedSnapshot_->deviceId)) {
                activeScope_ = MicrophoneMuteScope::externalUnmuteConflict;
                if (onExternalUnmuteConflict) onExternalUnmuteConflict();
            }
        } else {
            activeScope_ = MicrophoneMuteScope::externalUnmuteConflict;
            if (onExternalUnmuteConflict) onExternalUnmuteConflict();
        }
        break;
    }
    }
}

std::string SystemMicrophoneMuteController::resolveTargetDeviceId(const std::string& selectedDeviceId) {
    if (!selectedDeviceId.empty()) return selectedDeviceId;
    if (!monitoringDeviceId_.empty()) return monitoringDeviceId_;
    return backend_.defaultInputDeviceId().value_or("");
}

bool SystemMicrophoneMuteController::restoreSnapshot(
    const SystemMicrophoneMuteSnapshot& snapshot,
    bool onlyIfStillMuted) {
    if (snapshot.method == SystemMicrophoneMuteMethod::muteProperty) {
        if (onlyIfStillMuted) {
            const auto current = backend_.readMuted(snapshot.deviceId);
            if (!current.has_value()) return false;
            if (!*current) return true;
        }
        return backend_.setMuted(snapshot.previousMuted, snapshot.deviceId);
    }
    if (onlyIfStillMuted) {
        const auto current = backend_.readVolume(snapshot.deviceId);
        if (!current.has_value()) return false;
        if (*current > 0.02F) return true;
    }
    return backend_.setVolume(snapshot.previousVolume, snapshot.deviceId);
}

void SystemMicrophoneMuteController::startBackendObservation(const std::string& deviceId, bool followDefault) {
    backend_.startObserving(deviceId, followDefault, [this](SystemMicrophoneExternalEvent event) {
        handleExternalEvent(event);
    });
}

#ifdef _WIN32
namespace {

constexpr wchar_t kRecoveryRegKey[] = L"Software\\GRAF\\Windows\\Capture";
constexpr wchar_t kRecoveryRegValue[] = L"OsMicMuteRecovery";

// Уникальный идентификатор контекста: позволяет отличить собственные вызовы SetMute/SetVolume
// от внешних нажатий на клавишу ноутбука, гарнитуре или в микшере Windows.
const GUID kGrafMuteEventContextGuid = {
    0x6F7E29B4, 0x3D1C, 0x4E8A, {0x9C, 0x25, 0x47, 0xA1, 0x8B, 0x52, 0x0E, 0x11}
};

std::wstring utf8ToWide(const std::string& value) {
    if (value.empty()) return {};
    const int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS,
                                           value.data(), static_cast<int>(value.size()), nullptr, 0);
    if (length <= 0) return {};
    std::wstring result(static_cast<std::size_t>(length), L'\0');
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS,
                            value.data(), static_cast<int>(value.size()), result.data(), length) != length) {
        return {};
    }
    return result;
}

std::string wideToUtf8(const wchar_t* value) {
    if (!value || !*value) return {};
    const int length = WideCharToMultiByte(CP_UTF8, 0, value, -1, nullptr, 0, nullptr, nullptr);
    if (length <= 1) return {};
    std::string result(static_cast<std::size_t>(length), '\0');
    if (WideCharToMultiByte(CP_UTF8, 0, value, -1, result.data(), length, nullptr, nullptr) != length) {
        return {};
    }
    result.pop_back();
    return result;
}

std::string escapeJsonString(const std::string& input) {
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(input.size() + 2);
    out.push_back('"');
    for (unsigned char c : input) {
        switch (c) {
        case '"': out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\b': out += "\\b"; break;
        case '\f': out += "\\f"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (c < 0x20) {
                out += "\\u00";
                out.push_back(kHex[(c >> 4) & 0x0F]);
                out.push_back(kHex[c & 0x0F]);
            } else {
                out.push_back(static_cast<char>(c));
            }
            break;
        }
    }
    out.push_back('"');
    return out;
}

std::optional<std::string> decodeJsonStringField(const json_detail::JsonReader<>::Fields& fields, std::string_view key) {
    const auto it = fields.find(key);
    if (it == fields.end()) return std::nullopt;
    std::string decoded;
    if (!json_detail::decodeString(it->second, 8192, false, [&](char b) { decoded.push_back(b); })) {
        return std::nullopt;
    }
    return decoded;
}

std::optional<bool> parseJsonBoolField(const json_detail::JsonReader<>::Fields& fields, std::string_view key) {
    const auto it = fields.find(key);
    if (it == fields.end()) return std::nullopt;
    if (it->second == "true") return true;
    if (it->second == "false") return false;
    return std::nullopt;
}

std::optional<double> parseJsonDoubleField(const json_detail::JsonReader<>::Fields& fields, std::string_view key) {
    const auto it = fields.find(key);
    if (it == fields.end()) return std::nullopt;
    std::istringstream stream{std::string(it->second)};
    stream.imbue(std::locale::classic());
    double value = 0.0;
    if (!(stream >> value) || !std::isfinite(value)) return std::nullopt;
    char trailing = '\0';
    if (stream >> trailing) return std::nullopt;
    return value;
}

std::optional<std::int64_t> parseJsonIntField(const json_detail::JsonReader<>::Fields& fields, std::string_view key) {
    const auto it = fields.find(key);
    if (it == fields.end()) return std::nullopt;
    std::istringstream stream{std::string(it->second)};
    stream.imbue(std::locale::classic());
    std::int64_t value = 0;
    if (!(stream >> value)) return std::nullopt;
    char trailing = '\0';
    if (stream >> trailing) return std::nullopt;
    return value;
}

class RegistryRecoveryStore final : public ISystemMicrophoneMuteRecoveryStore {
public:
    std::optional<SystemMicrophoneMuteSnapshot> load() override {
        wchar_t buffer[4096]{};
        DWORD bytes = sizeof(buffer);
        if (RegGetValueW(HKEY_CURRENT_USER, kRecoveryRegKey, kRecoveryRegValue,
                         RRF_RT_REG_SZ, nullptr, buffer, &bytes) != ERROR_SUCCESS) {
            return std::nullopt;
        }
        const auto utf8 = wideToUtf8(buffer);
        if (utf8.empty()) return std::nullopt;
        json_detail::JsonReader<> reader(utf8, 8, true);
        const auto fields = reader.read();
        if (!fields) return std::nullopt;
        const auto deviceId = decodeJsonStringField(*fields, "deviceId");
        const auto methodStr = decodeJsonStringField(*fields, "method");
        if (!deviceId || deviceId->empty() || !methodStr) return std::nullopt;
        SystemMicrophoneMuteSnapshot snapshot;
        snapshot.deviceId = *deviceId;
        if (*methodStr == "mute_property") {
            snapshot.method = SystemMicrophoneMuteMethod::muteProperty;
        } else if (*methodStr == "volume_fallback") {
            snapshot.method = SystemMicrophoneMuteMethod::volumeFallback;
        } else {
            return std::nullopt;
        }
        snapshot.previousMuted = parseJsonBoolField(*fields, "previousMuted").value_or(false);
        snapshot.previousVolume = static_cast<float>(
            (std::max)(0.0, (std::min)(1.0, parseJsonDoubleField(*fields, "previousVolume").value_or(1.0))));
        snapshot.appliedAtUnixSeconds = parseJsonIntField(*fields, "appliedAt").value_or(0);
        return snapshot;
    }

    void save(const SystemMicrophoneMuteSnapshot& snapshot) override {
        HKEY key = nullptr;
        if (RegCreateKeyExW(HKEY_CURRENT_USER, kRecoveryRegKey, 0, nullptr, 0,
                            KEY_SET_VALUE, nullptr, &key, nullptr) != ERROR_SUCCESS) {
            return;
        }
        const std::string method = snapshot.method == SystemMicrophoneMuteMethod::muteProperty
            ? "mute_property" : "volume_fallback";
        std::ostringstream json;
        json.imbue(std::locale::classic());
        json << "{\"deviceId\":" << escapeJsonString(snapshot.deviceId)
             << ",\"method\":" << escapeJsonString(method)
             << ",\"previousMuted\":" << (snapshot.previousMuted ? "true" : "false")
             << ",\"previousVolume\":" << snapshot.previousVolume
             << ",\"appliedAt\":" << snapshot.appliedAtUnixSeconds
             << "}";
        const auto wide = utf8ToWide(json.str());
        if (!wide.empty()) {
            (void)RegSetValueExW(key, kRecoveryRegValue, 0, REG_SZ,
                                 reinterpret_cast<const BYTE*>(wide.c_str()),
                                 static_cast<DWORD>((wide.size() + 1) * sizeof(wchar_t)));
        }
        RegCloseKey(key);
    }

    void clear() override {
        HKEY key = nullptr;
        if (RegOpenKeyExW(HKEY_CURRENT_USER, kRecoveryRegKey, 0, KEY_SET_VALUE, &key) == ERROR_SUCCESS) {
            (void)RegDeleteValueW(key, kRecoveryRegValue);
            RegCloseKey(key);
        }
    }
};

class EndpointVolumeObserver final : public Microsoft::WRL::RuntimeClass<
    Microsoft::WRL::RuntimeClassFlags<Microsoft::WRL::ClassicCom>, IAudioEndpointVolumeCallback> {
public:
    explicit EndpointVolumeObserver(std::function<void(SystemMicrophoneExternalEvent)> callback)
        : callback_(std::move(callback)) {}

    void close() {
        std::lock_guard<std::mutex> lock(mutex_);
        callback_ = {};
    }

    HRESULT STDMETHODCALLTYPE OnNotify(PAUDIO_VOLUME_NOTIFICATION_DATA data) override {
        if (!data) return E_POINTER;
        std::lock_guard<std::mutex> lock(mutex_);
        const bool currentMuted = data->bMuted != FALSE;
        if (IsEqualGUID(data->guidEventContext, kGrafMuteEventContextGuid)) {
            lastMuted_ = currentMuted;
            return S_OK;
        }
        if (!callback_) return S_OK;
        try {
            if (currentMuted != lastMuted_) {
                lastMuted_ = currentMuted;
                callback_({lastMuted_ ? SystemMicrophoneExternalEventKind::muted
                                      : SystemMicrophoneExternalEventKind::unmuted,
                           data->fMasterVolume, {}});
            } else if (data->fMasterVolume > 0.01F) {
                callback_({SystemMicrophoneExternalEventKind::volumeRaisedWhileMuted,
                           data->fMasterVolume, {}});
            }
        } catch (...) {}
        return S_OK;
    }

    void setInitialMuted(bool muted) noexcept {
        std::lock_guard<std::mutex> lock(mutex_);
        lastMuted_ = muted;
    }

private:
    std::mutex mutex_;
    bool lastMuted_ = false;
    std::function<void(SystemMicrophoneExternalEvent)> callback_;
};

class DefaultCaptureObserver final : public Microsoft::WRL::RuntimeClass<
    Microsoft::WRL::RuntimeClassFlags<Microsoft::WRL::ClassicCom>, IMMNotificationClient> {
public:
    explicit DefaultCaptureObserver(std::function<void(SystemMicrophoneExternalEvent)> callback,
                                    std::string initialEffectiveId = {})
        : lastEffectiveId_(std::move(initialEffectiveId)), callback_(std::move(callback)) {}

    void close() {
        std::lock_guard<std::mutex> lock(mutex_);
        callback_ = {};
    }

    HRESULT STDMETHODCALLTYPE OnDefaultDeviceChanged(EDataFlow flow, ERole role, LPCWSTR id) override {
        if (flow != eCapture || (role != eCommunications && role != eConsole)) return S_OK;
        std::string effectiveId;
        {
            Microsoft::WRL::ComPtr<IMMDeviceEnumerator> enumerator;
            if (SUCCEEDED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                           IID_PPV_ARGS(&enumerator)))) {
                Microsoft::WRL::ComPtr<IMMDevice> device;
                if (SUCCEEDED(enumerator->GetDefaultAudioEndpoint(eCapture, eConsole, &device)) ||
                    SUCCEEDED(enumerator->GetDefaultAudioEndpoint(eCapture, eCommunications, &device))) {
                    LPWSTR rawId = nullptr;
                    if (SUCCEEDED(device->GetId(&rawId)) && rawId) {
                        effectiveId = wideToUtf8(rawId);
                        CoTaskMemFree(rawId);
                    }
                }
            }
            if (effectiveId.empty() && role == eConsole) {
                effectiveId = wideToUtf8(id);
            }
        }
        std::lock_guard<std::mutex> lock(mutex_);
        if (!callback_ || effectiveId.empty() || effectiveId == lastEffectiveId_) return S_OK;
        lastEffectiveId_ = effectiveId;
        try {
            callback_({SystemMicrophoneExternalEventKind::defaultInputChanged, 0.0F, effectiveId});
        } catch (...) {}
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE OnDeviceStateChanged(LPCWSTR, DWORD) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE OnDeviceAdded(LPCWSTR) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE OnDeviceRemoved(LPCWSTR) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE OnPropertyValueChanged(LPCWSTR, const PROPERTYKEY) override { return S_OK; }

private:
    std::mutex mutex_;
    std::string lastEffectiveId_;
    std::function<void(SystemMicrophoneExternalEvent)> callback_;
};

class WasapiMicrophoneMuteBackend final : public ISystemMicrophoneMuteBackend {
public:
    WasapiMicrophoneMuteBackend() = default;
    ~WasapiMicrophoneMuteBackend() override { stopObserving(); }

    std::optional<std::string> defaultInputDeviceId() override {
        Microsoft::WRL::ComPtr<IMMDeviceEnumerator> enumerator;
        if (FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                    IID_PPV_ARGS(&enumerator)))) {
            return std::nullopt;
        }
        Microsoft::WRL::ComPtr<IMMDevice> device;
        if (FAILED(enumerator->GetDefaultAudioEndpoint(eCapture, eConsole, &device)) &&
            FAILED(enumerator->GetDefaultAudioEndpoint(eCapture, eCommunications, &device))) {
            return std::nullopt;
        }
        LPWSTR rawId = nullptr;
        if (FAILED(device->GetId(&rawId)) || !rawId) return std::nullopt;
        const auto id = wideToUtf8(rawId);
        CoTaskMemFree(rawId);
        return id.empty() ? std::nullopt : std::optional<std::string>(id);
    }

    std::optional<bool> readMuted(const std::string& deviceId) override {
        auto volume = activateVolume(deviceId);
        if (!volume) return std::nullopt;
        BOOL muted = FALSE;
        if (FAILED(volume->GetMute(&muted))) return std::nullopt;
        return muted != FALSE;
    }

    bool setMuted(bool muted, const std::string& deviceId) override {
        auto volume = activateVolume(deviceId);
        if (!volume) return false;
        return SUCCEEDED(volume->SetMute(muted ? TRUE : FALSE, &kGrafMuteEventContextGuid));
    }

    std::optional<float> readVolume(const std::string& deviceId) override {
        auto volume = activateVolume(deviceId);
        if (!volume) return std::nullopt;
        float scalar = 0.0F;
        if (FAILED(volume->GetMasterVolumeLevelScalar(&scalar)) || !std::isfinite(scalar)) {
            return std::nullopt;
        }
        return (std::max)(0.0F, (std::min)(1.0F, scalar));
    }

    bool setVolume(float level, const std::string& deviceId) override {
        auto volume = activateVolume(deviceId);
        if (!volume) return false;
        const float clamped = (std::max)(0.0F, (std::min)(1.0F, level));
        return SUCCEEDED(volume->SetMasterVolumeLevelScalar(clamped, &kGrafMuteEventContextGuid));
    }

    void startObserving(
        const std::string& deviceId,
        bool followDefaultInput,
        std::function<void(SystemMicrophoneExternalEvent)> callback) override {
        stopObserving();
        std::lock_guard<std::mutex> lock(obsMutex_);
        if (FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                    IID_PPV_ARGS(&enumerator_)))) {
            return;
        }
        if (auto volume = activateVolume(deviceId)) {
            BOOL muted = FALSE;
            (void)volume->GetMute(&muted);
            auto observer = Microsoft::WRL::Make<EndpointVolumeObserver>(callback);
            observer->setInitialMuted(muted != FALSE);
            if (SUCCEEDED(volume->RegisterControlChangeNotify(observer.Get()))) {
                observedVolume_ = volume;
                volumeObserver_ = observer;
            }
        }
        if (followDefaultInput) {
            auto defObserver = Microsoft::WRL::Make<DefaultCaptureObserver>(std::move(callback), deviceId);
            if (SUCCEEDED(enumerator_->RegisterEndpointNotificationCallback(defObserver.Get()))) {
                defaultObserver_ = defObserver;
            }
        }
    }

    void stopObserving() override {
        std::lock_guard<std::mutex> lock(obsMutex_);
        if (volumeObserver_) {
            volumeObserver_->close();
            if (observedVolume_) {
                (void)observedVolume_->UnregisterControlChangeNotify(volumeObserver_.Get());
            }
            volumeObserver_.Reset();
        }
        observedVolume_.Reset();
        if (defaultObserver_) {
            defaultObserver_->close();
            if (enumerator_) {
                (void)enumerator_->UnregisterEndpointNotificationCallback(defaultObserver_.Get());
            }
            defaultObserver_.Reset();
        }
        enumerator_.Reset();
    }

private:
    static Microsoft::WRL::ComPtr<IAudioEndpointVolume> activateVolume(const std::string& deviceId) {
        if (deviceId.empty()) return {};
        const auto wideId = utf8ToWide(deviceId);
        if (wideId.empty()) return {};
        Microsoft::WRL::ComPtr<IMMDeviceEnumerator> enumerator;
        if (FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                    IID_PPV_ARGS(&enumerator)))) {
            return {};
        }
        Microsoft::WRL::ComPtr<IMMDevice> device;
        if (FAILED(enumerator->GetDevice(wideId.c_str(), &device)) || !device) return {};
        Microsoft::WRL::ComPtr<IAudioEndpointVolume> volume;
        if (FAILED(device->Activate(__uuidof(IAudioEndpointVolume), CLSCTX_ALL, nullptr,
                                    reinterpret_cast<void**>(volume.GetAddressOf())))) {
            return {};
        }
        return volume;
    }

    std::mutex obsMutex_;
    Microsoft::WRL::ComPtr<IMMDeviceEnumerator> enumerator_;
    Microsoft::WRL::ComPtr<IAudioEndpointVolume> observedVolume_;
    Microsoft::WRL::ComPtr<EndpointVolumeObserver> volumeObserver_;
    Microsoft::WRL::ComPtr<DefaultCaptureObserver> defaultObserver_;
};

class QueuedBackendAdapter final : public ISystemMicrophoneMuteBackend {
public:
    QueuedBackendAdapter(
        ISystemMicrophoneMuteBackend& inner,
        std::function<void(SystemMicrophoneExternalEvent)> enqueue)
        : inner_(inner), enqueue_(std::move(enqueue)) {}

    std::optional<std::string> defaultInputDeviceId() override { return inner_.defaultInputDeviceId(); }
    std::optional<bool> readMuted(const std::string& deviceId) override { return inner_.readMuted(deviceId); }
    bool setMuted(bool muted, const std::string& deviceId) override { return inner_.setMuted(muted, deviceId); }
    std::optional<float> readVolume(const std::string& deviceId) override { return inner_.readVolume(deviceId); }
    bool setVolume(float volume, const std::string& deviceId) override { return inner_.setVolume(volume, deviceId); }
    void startObserving(
        const std::string& deviceId,
        bool followDefaultInput,
        std::function<void(SystemMicrophoneExternalEvent)>) override {
        // Всегда направляем события с COM-потока в потокобезопасную очередь для UI-потока.
        inner_.startObserving(deviceId, followDefaultInput, enqueue_);
    }
    void stopObserving() override { inner_.stopObserving(); }

private:
    ISystemMicrophoneMuteBackend& inner_;
    std::function<void(SystemMicrophoneExternalEvent)> enqueue_;
};

} // namespace

struct NativeSystemMicrophoneMuteService::Impl {
    WasapiMicrophoneMuteBackend rawBackend;
    QueuedBackendAdapter backend;
    RegistryRecoveryStore store;
    SystemMicrophoneMuteController controller;
    std::mutex eventMutex;
    std::vector<SystemMicrophoneExternalEvent> pendingEvents;
    bool initialized = false;

    Impl()
        : backend(rawBackend, [this](SystemMicrophoneExternalEvent event) { queueEvent(std::move(event)); }),
          controller(backend, store) {}

    void queueEvent(SystemMicrophoneExternalEvent event) {
        std::lock_guard<std::mutex> lock(eventMutex);
        if (pendingEvents.size() >= 64) pendingEvents.erase(pendingEvents.begin());
        pendingEvents.push_back(std::move(event));
    }

    void wireCallbacks(NativeSystemMicrophoneMuteService& owner) {
        controller.onExternalMuteRequested = [&owner](MicrophoneMuteOrigin origin) {
            if (owner.onExternalMuteRequested) owner.onExternalMuteRequested(origin);
        };
        controller.onExternalUnmuteRequested = [&owner](MicrophoneMuteOrigin origin) {
            if (owner.onExternalUnmuteRequested) owner.onExternalUnmuteRequested(origin);
        };
        controller.onExternalUnmuteConflict = [&owner] {
            if (owner.onExternalUnmuteConflict) owner.onExternalUnmuteConflict();
        };
        controller.onDefaultInputChangedWhileMuted = [&owner](const std::string& deviceId) {
            if (owner.onDefaultInputChangedWhileMuted) owner.onDefaultInputChangedWhileMuted(deviceId);
        };
        initialized = true;
    }
};

NativeSystemMicrophoneMuteService::NativeSystemMicrophoneMuteService()
    : impl_(std::make_unique<Impl>()) {}

NativeSystemMicrophoneMuteService::~NativeSystemMicrophoneMuteService() {
    if (impl_) {
        impl_->controller.endMonitoringAndRestore();
    }
}

bool NativeSystemMicrophoneMuteService::recoverIfNeeded() {
    if (!impl_->initialized) impl_->wireCallbacks(*this);
    return impl_->controller.recoverIfNeeded();
}

void NativeSystemMicrophoneMuteService::beginMonitoring(const std::string& selectedDeviceId) {
    if (!impl_->initialized) impl_->wireCallbacks(*this);
    {
        std::lock_guard<std::mutex> lock(impl_->eventMutex);
        impl_->pendingEvents.clear();
    }
    impl_->controller.beginMonitoring(selectedDeviceId);
}

void NativeSystemMicrophoneMuteService::endMonitoringAndRestore() {
    impl_->controller.endMonitoringAndRestore();
    std::lock_guard<std::mutex> lock(impl_->eventMutex);
    impl_->pendingEvents.clear();
}

SystemMicrophoneMuteApplyResult NativeSystemMicrophoneMuteService::applyMute(
    const std::string& selectedDeviceId,
    MicrophoneMuteOrigin origin) {
    if (!impl_->initialized) impl_->wireCallbacks(*this);
    return impl_->controller.applyMute(selectedDeviceId, origin);
}

void NativeSystemMicrophoneMuteService::rollbackAfterFailedPause() {
    impl_->controller.rollbackAfterFailedPause();
}

bool NativeSystemMicrophoneMuteService::restoreForResume(
    const std::string& selectedDeviceId,
    MicrophoneMuteOrigin origin) {
    return impl_->controller.restoreForResume(selectedDeviceId, origin);
}

void NativeSystemMicrophoneMuteService::drainPendingEvents() {
    std::vector<SystemMicrophoneExternalEvent> batch;
    {
        std::lock_guard<std::mutex> lock(impl_->eventMutex);
        batch.swap(impl_->pendingEvents);
    }
    for (const auto& event : batch) {
        impl_->controller.handleExternalEvent(event);
    }
}

MicrophoneMuteScope NativeSystemMicrophoneMuteService::activeScope() const noexcept {
    return impl_->controller.activeScope();
}

MicrophoneMuteOrigin NativeSystemMicrophoneMuteService::pauseOrigin() const noexcept {
    return impl_->controller.pauseOrigin();
}

bool NativeSystemMicrophoneMuteService::ownsOsMute() const noexcept {
    return impl_->controller.ownedSnapshot().has_value();
}

#else

struct NativeSystemMicrophoneMuteService::Impl {};

NativeSystemMicrophoneMuteService::NativeSystemMicrophoneMuteService() : impl_(std::make_unique<Impl>()) {}
NativeSystemMicrophoneMuteService::~NativeSystemMicrophoneMuteService() = default;
bool NativeSystemMicrophoneMuteService::recoverIfNeeded() { return false; }
void NativeSystemMicrophoneMuteService::beginMonitoring(const std::string&) {}
void NativeSystemMicrophoneMuteService::endMonitoringAndRestore() {}
SystemMicrophoneMuteApplyResult NativeSystemMicrophoneMuteService::applyMute(
    const std::string&, MicrophoneMuteOrigin) {
    return {SystemMicrophoneMuteApplyOutcome::recordingOnly,
            SystemMicrophoneMuteMethod::muteProperty,
            "platform_unavailable"};
}
void NativeSystemMicrophoneMuteService::rollbackAfterFailedPause() {}
bool NativeSystemMicrophoneMuteService::restoreForResume(const std::string&, MicrophoneMuteOrigin) { return true; }
void NativeSystemMicrophoneMuteService::drainPendingEvents() {}
MicrophoneMuteScope NativeSystemMicrophoneMuteService::activeScope() const noexcept {
    return MicrophoneMuteScope::none;
}
MicrophoneMuteOrigin NativeSystemMicrophoneMuteService::pauseOrigin() const noexcept {
    return MicrophoneMuteOrigin::userControl;
}
bool NativeSystemMicrophoneMuteService::ownsOsMute() const noexcept { return false; }

#endif

} // namespace graf::windows
