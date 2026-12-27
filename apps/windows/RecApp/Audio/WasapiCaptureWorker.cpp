#include "WasapiCaptureWorker.h"

#include "AudioNormalizer.h"
#include "ClockMapper.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <condition_variable>
#include <cstring>
#include <limits>
#include <mutex>
#include <thread>

#ifdef _WIN32
#include <audioclient.h>
#include <avrt.h>
#include <ksmedia.h>
#include <mmdeviceapi.h>
#include <wrl/client.h>
#include <wrl/implements.h>
#include <windows.h>

namespace {
class EndpointLossObserver final : public Microsoft::WRL::RuntimeClass<
    Microsoft::WRL::RuntimeClassFlags<Microsoft::WRL::ClassicCom>, IMMNotificationClient> {
public:
    explicit EndpointLossObserver(std::function<void(LPCWSTR, bool, DWORD)> changed)
        : changed_(std::move(changed)) {}
    void close() { std::lock_guard<std::mutex> lock(mutex_); changed_ = {}; }
    HRESULT STDMETHODCALLTYPE OnDeviceStateChanged(LPCWSTR id, DWORD state) override {
        return notify(id, false, state);
    }
    HRESULT STDMETHODCALLTYPE OnDeviceRemoved(LPCWSTR id) override { return notify(id, true, 0); }
    HRESULT STDMETHODCALLTYPE OnDeviceAdded(LPCWSTR) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE OnDefaultDeviceChanged(EDataFlow, ERole, LPCWSTR) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE OnPropertyValueChanged(LPCWSTR, const PROPERTYKEY) override { return S_OK; }
private:
    HRESULT notify(LPCWSTR id, bool removed, DWORD state) noexcept {
        std::lock_guard<std::mutex> lock(mutex_);
        try { if (changed_) changed_(id, removed, state); } catch (...) {}
        return S_OK;
    }
    std::mutex mutex_;
    std::function<void(LPCWSTR, bool, DWORD)> changed_;
};

struct EndpointLossRegistration {
    Microsoft::WRL::ComPtr<IMMDeviceEnumerator> enumerator;
    Microsoft::WRL::ComPtr<EndpointLossObserver> observer;
    ~EndpointLossRegistration() {
        if (observer) {
            // Revoke the callback and fence in-flight notifications before the
            // worker completion can release its controller/session owner.
            observer->close();
            enumerator->UnregisterEndpointNotificationCallback(observer.Get());
        }
    }
};

struct MmcssRegistration {
    HANDLE handle = nullptr;
    MmcssRegistration() noexcept {
        DWORD taskIndex = 0;
        handle = AvSetMmThreadCharacteristicsW(L"Audio", &taskIndex);
    }
    ~MmcssRegistration() {
        if (handle != nullptr) AvRevertMmThreadCharacteristics(handle);
    }
};

struct LoopbackSilenceKeepalive {
    Microsoft::WRL::ComPtr<IAudioClient> client;
    Microsoft::WRL::ComPtr<IAudioRenderClient> render;
    UINT32 bufferFrames = 0;
    bool started = false;

    void start(IMMDevice* device, REFERENCE_TIME duration) noexcept {
        if (!device) return;
        WAVEFORMATEX* mixFormat = nullptr;
        if (FAILED(device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr,
                reinterpret_cast<void**>(client.GetAddressOf()))) || !client) return;
        if (FAILED(client->GetMixFormat(&mixFormat)) || !mixFormat) { client.Reset(); return; }
        const HRESULT init = client->Initialize(AUDCLNT_SHAREMODE_SHARED, 0, duration, 0, mixFormat, nullptr);
        CoTaskMemFree(mixFormat);
        if (FAILED(init) || FAILED(client->GetBufferSize(&bufferFrames)) || bufferFrames == 0 ||
            FAILED(client->GetService(IID_PPV_ARGS(&render))) || !render) {
            render.Reset();
            client.Reset();
            return;
        }
        BYTE* buffer = nullptr;
        if (SUCCEEDED(render->GetBuffer(bufferFrames, &buffer))) {
            (void)render->ReleaseBuffer(bufferFrames, AUDCLNT_BUFFERFLAGS_SILENT);
        }
        if (SUCCEEDED(client->Start())) {
            started = true;
        } else {
            render.Reset();
            client.Reset();
        }
    }

    void topUp() noexcept {
        if (!started || !client || !render) return;
        UINT32 padding = 0;
        if (FAILED(client->GetCurrentPadding(&padding)) || padding >= bufferFrames) return;
        const UINT32 available = bufferFrames - padding;
        BYTE* buffer = nullptr;
        if (SUCCEEDED(render->GetBuffer(available, &buffer))) {
            (void)render->ReleaseBuffer(available, AUDCLNT_BUFFERFLAGS_SILENT);
        }
    }

    ~LoopbackSilenceKeepalive() {
        if (started && client) (void)client->Stop();
    }
};

graf::windows::PcmSampleFormat inspectFormat(const WAVEFORMATEX& format) {
    using graf::windows::PcmSampleFormat;
    PcmSampleFormat result = PcmSampleFormat::unsupported;
    const auto mapPcmBits = [](WORD bits) -> PcmSampleFormat {
        switch (bits) {
        case 16: return PcmSampleFormat::pcm16;
        case 24: return PcmSampleFormat::pcm24;
        case 32: return PcmSampleFormat::pcm32;
        default: return PcmSampleFormat::unsupported;
        }
    };
    if (format.wFormatTag == WAVE_FORMAT_IEEE_FLOAT && format.wBitsPerSample == 32) {
        result = PcmSampleFormat::float32;
    } else if (format.wFormatTag == WAVE_FORMAT_PCM) {
        result = mapPcmBits(format.wBitsPerSample);
    } else if (format.wFormatTag == WAVE_FORMAT_EXTENSIBLE &&
               format.cbSize >= sizeof(WAVEFORMATEXTENSIBLE) - sizeof(WAVEFORMATEX)) {
        const auto& extensible = reinterpret_cast<const WAVEFORMATEXTENSIBLE&>(format);
        if (extensible.SubFormat == KSDATAFORMAT_SUBTYPE_IEEE_FLOAT && format.wBitsPerSample == 32) {
            result = PcmSampleFormat::float32;
        } else if (extensible.SubFormat == KSDATAFORMAT_SUBTYPE_PCM &&
                   extensible.Samples.wValidBitsPerSample > 0 &&
                   extensible.Samples.wValidBitsPerSample <= format.wBitsPerSample) {
            result = mapPcmBits(format.wBitsPerSample);
        }
    }
    const auto bytesPerSample = result != PcmSampleFormat::unsupported ? format.wBitsPerSample / 8 : 0;
    if (format.nChannels == 0 || format.nChannels > 32 || format.nSamplesPerSec < 8'000 ||
        format.nSamplesPerSec > 192'000 ||
        bytesPerSample == 0 || format.nBlockAlign != format.nChannels * bytesPerSample ||
        format.nAvgBytesPerSec != format.nSamplesPerSec * format.nBlockAlign) {
        return PcmSampleFormat::unsupported;
    }
    return result;
}

std::optional<std::uint64_t> counter100ns(LONGLONG counter, LONGLONG frequency) {
    if (counter < 0 || frequency <= 0) return std::nullopt;
    constexpr std::uint64_t units = 10'000'000;
    const auto ticks = static_cast<std::uint64_t>(counter), rate = static_cast<std::uint64_t>(frequency);
    const auto whole = ticks / rate, remainder = ticks % rate;
    const auto maximum = std::numeric_limits<std::uint64_t>::max();
    if (whole > maximum / units || remainder > maximum / units) return std::nullopt;
    const auto fraction = remainder * units / rate;
    if (whole * units > maximum - fraction) return std::nullopt;
    return whole * units + fraction;
}
}
#endif

namespace graf::windows {

#ifdef _WIN32
WasapiCaptureWorker::ResumeClockSample WasapiCaptureWorker::readResumeClockSample(
    ::IAudioClock* clock, std::uint64_t audioClockFrequency, std::uint32_t sampleRate) {
    ResumeClockSample sample;
    LARGE_INTEGER frequency{}, before{}, after{};
    sample.wall = std::chrono::system_clock::now();
    sample.steady = std::chrono::steady_clock::now();
    if (!QueryPerformanceFrequency(&frequency) || frequency.QuadPart <= 0 ||
        !QueryPerformanceCounter(&before)) return sample;
    sample.result = static_cast<std::int32_t>(clock->GetPosition(&sample.position, &sample.paired100ns));
    if (!QueryPerformanceCounter(&after)) { sample.result = -1; return sample; }
    const auto first = counter100ns(before.QuadPart, frequency.QuadPart);
    const auto last = counter100ns(after.QuadPart, frequency.QuadPart);
    if (!first || !last) { sample.result = -1; return sample; }
    sample.before100ns = *first;
    sample.after100ns = *last;
    sample.qpcFrequency = static_cast<std::uint64_t>(frequency.QuadPart);
    sample.frequency = audioClockFrequency;
    sample.sampleRate = sampleRate;
    return sample;
}

std::wstring WasapiCaptureWorker::utf8ToWide(const std::string& value) {
    if (value.empty() || value.size() > static_cast<std::size_t>(std::numeric_limits<int>::max()) ||
        value.find('\0') != std::string::npos) return {};
    const auto bytes = static_cast<int>(value.size());
    const int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(), bytes, nullptr, 0);
    if (length <= 0) return {};
    std::wstring result(static_cast<std::size_t>(length), L'\0');
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(), bytes, result.data(), length) != length)
        return {};
    return result;
}
#endif

struct WasapiCaptureWorker::Impl {
    static constexpr std::size_t maxTraceEvents = 64;
    WasapiEndpointSnapshot endpoint;
    bool renderLoopback = false;
    CaptureWorkerConfig config;
    CaptureBatchCallback callback;
    std::atomic_bool running{false};
    std::atomic_bool ready{false};
    std::atomic_bool finished{true};
    std::chrono::steady_clock::time_point finishedAt{};
    std::atomic<CaptureWorkerError> error{CaptureWorkerError::none};
    std::atomic<ClockFault> clockFault{ClockFault::none};
    std::atomic<std::uint32_t> startupDiscardedFrames{0};
    mutable std::mutex traceMutex;
    std::array<CaptureStageTrace, maxTraceEvents> trace{};
    std::size_t traceStart = 0;
    std::size_t traceSize = 0;
    std::uint64_t nextTraceSequence = 0;
    std::thread thread;
    enum class ResumeStatus { rejected, pending, ready, accepted };
    std::mutex resumeMutex;
    std::condition_variable resumeCondition;
    ResumeStatus resumeStatus = ResumeStatus::rejected;
    std::uint64_t resumeSerial = 0, acceptedResumeSerial = 0, requestedEpoch = 0;
    std::chrono::steady_clock::time_point resumeDeadline{};
    ResumeReceipt resumeReceipt;
    std::uint64_t resumeQpcFrequency = 0, resumeLower100ns = 0;
    // Written/read only by the acquisition thread, including while it waits
    // for the dispatcher ACK. An accepted boundary survives future requests.
    std::optional<std::uint64_t> resumeFrame;
    std::uint64_t resumeFrameEpoch = 0;
    std::optional<std::uint64_t> releasedEnd;
    std::uint64_t lastClockPosition = 0, streamFrequency = 0;
    std::uint32_t streamSampleRate = 0;
    bool pendingDiscontinuity = false;
    unsigned consecutiveRecoveryResets = 0;

    void resetStreamClockAndResumeStateLocked() noexcept {
        resumeStatus = ResumeStatus::rejected;
        resumeFrame.reset();
        resumeFrameEpoch = 0;
        resumeQpcFrequency = 0;
        resumeLower100ns = 0;
        releasedEnd.reset();
        lastClockPosition = streamFrequency = 0;
        streamSampleRate = 0;
    }

    void recordTrace(CaptureStage stage, std::int32_t hresult = 0, std::uint32_t flags = 0,
                     std::uint32_t frameCount = 0, std::uint64_t devicePosition = 0,
                     std::uint64_t qpcPosition = 0, std::uint64_t audioClockPosition = 0,
                     std::uint64_t audioClockFrequency = 0, bool released = false) noexcept {
        std::lock_guard<std::mutex> lock(traceMutex);
        CaptureStageTrace event;
        event.sequence = ++nextTraceSequence;
        event.stage = stage;
        event.hresult = hresult;
        event.flags = flags;
        event.frameCount = frameCount;
        event.devicePosition = devicePosition;
        event.qpcPosition = qpcPosition;
        event.audioClockPosition = audioClockPosition;
        event.audioClockFrequency = audioClockFrequency;
        event.released = released;
        const auto index = (traceStart + traceSize) % maxTraceEvents;
        if (traceSize < maxTraceEvents) ++traceSize;
        else traceStart = (traceStart + 1) % maxTraceEvents;
        trace[index] = event;
    }

    CaptureClockDiagnostics diagnostics() const noexcept {
        CaptureClockDiagnostics result;
        result.startupDiscardedFrames = startupDiscardedFrames.load();
        result.fault = clockFault.load();
        std::lock_guard<std::mutex> lock(traceMutex);
        result.traceCount = static_cast<std::uint32_t>(traceSize);
        if (traceSize != 0) {
            result.lastTrace = trace[(traceStart + traceSize - 1) % maxTraceEvents];
        }
        return result;
    }

    void run(WasapiCaptureWorker& owner) {
#ifndef _WIN32
        (void)owner;
        error.store(CaptureWorkerError::unsupportedPlatform);
#else
        HRESULT init = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        if (FAILED(init)) {
            recordTrace(CaptureStage::initialize, static_cast<std::int32_t>(init));
            error.store(CaptureWorkerError::initializationFailed);
            return;
        }
        struct NativeResources {
            ~NativeResources() {
                CoUninitialize();
            }
        } resources;
        MmcssRegistration mmcss;
        Microsoft::WRL::ComPtr<IMMDeviceEnumerator> enumerator;
        const auto enumeratorResult = CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                                       IID_PPV_ARGS(&enumerator));
        recordTrace(CaptureStage::initialize, static_cast<std::int32_t>(enumeratorResult));
        if (FAILED(enumeratorResult)) {
            error.store(CaptureWorkerError::initializationFailed);
            return;
        }
        const auto isInvalidatedHr = [](HRESULT hr) noexcept {
            return hr == AUDCLNT_E_DEVICE_INVALIDATED ||
                hr == AUDCLNT_E_RESOURCES_INVALIDATED ||
                hr == AUDCLNT_E_SERVICE_NOT_RUNNING;
        };
        unsigned reopenAttempts = 0;
        constexpr unsigned maxReopenAttempts = 6;
        bool needDefaultEndpoint = false;
        while (running.load() && error.load() == CaptureWorkerError::none) {
            bool scheduleReopen = false;
            unsigned sustainedPackets = 0;
            {
                struct AttemptResources {
                    HANDLE eventHandle = nullptr;
                    WAVEFORMATEX* format = nullptr;
                    ~AttemptResources() {
                        if (format != nullptr) CoTaskMemFree(format);
                        if (eventHandle != nullptr) CloseHandle(eventHandle);
                    }
                } attemptResources;
                // Declared after the apartment guard so COM interfaces release first.
                Microsoft::WRL::ComPtr<IMMDevice> device;
                Microsoft::WRL::ComPtr<IAudioClient> client;
                Microsoft::WRL::ComPtr<IAudioCaptureClient> capture;
                Microsoft::WRL::ComPtr<IAudioClock> audioClock;
                LoopbackSilenceKeepalive loopbackKeepalive;
                EndpointLossRegistration notifications;
                auto& eventHandle = attemptResources.eventHandle;
                auto& format = attemptResources.format;
                do {
                    if (!running.load()) break;
                    HRESULT deviceResult = E_INVALIDARG;
                    if (needDefaultEndpoint) {
                        deviceResult = enumerator->GetDefaultAudioEndpoint(
                            renderLoopback ? eRender : eCapture, eConsole, &device);
                    } else {
                        const auto id = WasapiCaptureWorker::utf8ToWide(endpoint.stableId);
                        if (!id.empty()) deviceResult = enumerator->GetDevice(id.c_str(), &device);
                    }
                    recordTrace(CaptureStage::initialize, static_cast<std::int32_t>(deviceResult));
                    if (FAILED(deviceResult)) {
                        if (config.allowRouteRecovery && config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                            scheduleReopen = true;
                            break;
                        }
                        error = CaptureWorkerError::invalidEndpoint;
                        break;
                    }
                    if (!needDefaultEndpoint && owner.endpointLost_ && !config.followDefaultDevice) {
                        const auto id = WasapiCaptureWorker::utf8ToWide(endpoint.stableId);
                        notifications.enumerator = enumerator;
                        notifications.observer = Microsoft::WRL::Make<EndpointLossObserver>(
                            [&, id](LPCWSTR changed, bool removed, DWORD state) {
                                if (!changed || id != changed || (!removed && state != DEVICE_STATE_UNPLUGGED)) return;
                                Microsoft::WRL::ComPtr<IMMDevice> current;
                                const auto found = enumerator->GetDevice(id.c_str(), &current);
                                if (removed && found == HRESULT_FROM_WIN32(ERROR_NOT_FOUND))
                                    owner.observeEndpointLoss(endpoint.stableId, std::nullopt, true);
                                else if (found == S_OK) {
                                    DWORD fresh = 0;
                                    if (current->GetState(&fresh) == S_OK)
                                        owner.observeEndpointLoss(endpoint.stableId, fresh, false);
                                }
                            });
                        if (!notifications.observer || enumerator->RegisterEndpointNotificationCallback(
                                notifications.observer.Get()) != S_OK) {
                            error.store(CaptureWorkerError::initializationFailed);
                            break;
                        }
                    }
                    if (!running.load()) break;
                    const auto activateResult = device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr,
                                                                  reinterpret_cast<void**>(client.GetAddressOf()));
                    if (FAILED(activateResult)) {
                        if (isInvalidatedHr(activateResult) && config.allowRouteRecovery &&
                            config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                            scheduleReopen = true;
                            break;
                        }
                        error = activateResult == E_ACCESSDENIED ? CaptureWorkerError::accessDenied
                                                                 : CaptureWorkerError::initializationFailed;
                        break;
                    }
                    if (!running.load()) break;
                    const auto formatResult = client->GetMixFormat(&format);
                    recordTrace(CaptureStage::initialize, static_cast<std::int32_t>(formatResult));
                    if (FAILED(formatResult)) {
                        if (isInvalidatedHr(formatResult) && config.allowRouteRecovery &&
                            config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                            scheduleReopen = true;
                            break;
                        }
                        error = CaptureWorkerError::initializationFailed;
                        break;
                    }
                    if (!running.load()) break;
                    const auto pcmFormat = inspectFormat(*format);
                    if (pcmFormat == PcmSampleFormat::unsupported) {
                        error.store(CaptureWorkerError::unsupportedFormat);
                        break;
                    }
                    eventHandle = CreateEventW(nullptr, FALSE, FALSE, nullptr);
                    if (eventHandle == nullptr) { error = CaptureWorkerError::initializationFailed; break; }
                    constexpr REFERENCE_TIME bufferDuration = 1'000'000;
                    DWORD flags = AUDCLNT_STREAMFLAGS_EVENTCALLBACK;
                    if (renderLoopback) flags |= AUDCLNT_STREAMFLAGS_LOOPBACK;
                    const auto initializeResult = client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, bufferDuration, 0,
                                                                     format, nullptr);
                    if (FAILED(initializeResult)) {
                        if (isInvalidatedHr(initializeResult) && config.allowRouteRecovery &&
                            config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                            scheduleReopen = true;
                            break;
                        }
                        error = initializeResult == E_ACCESSDENIED ? CaptureWorkerError::accessDenied
                                                                   : CaptureWorkerError::initializationFailed;
                        break;
                    }
                    if (!running.load()) break;
                    const auto eventResult = client->SetEventHandle(eventHandle);
                    recordTrace(CaptureStage::initialize, static_cast<std::int32_t>(eventResult));
                    if (FAILED(eventResult)) {
                        if (isInvalidatedHr(eventResult) && config.allowRouteRecovery &&
                            config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                            scheduleReopen = true;
                            break;
                        }
                        error = CaptureWorkerError::initializationFailed;
                        break;
                    }
                    if (!running.load()) break;
                    const auto captureResult = client->GetService(IID_PPV_ARGS(&capture));
                    recordTrace(CaptureStage::initialize, static_cast<std::int32_t>(captureResult));
                    if (FAILED(captureResult)) {
                        if (isInvalidatedHr(captureResult) && config.allowRouteRecovery &&
                            config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                            scheduleReopen = true;
                            break;
                        }
                        error.store(CaptureWorkerError::initializationFailed);
                        break;
                    }
                    UINT64 audioClockFrequency = 0;
                    const auto audioClockResult = client->GetService(IID_PPV_ARGS(&audioClock));
                    recordTrace(CaptureStage::audioClock, static_cast<std::int32_t>(audioClockResult),
                                0, 0, 0, 0, 0, audioClockFrequency);
                    const auto frequencyResult = audioClockResult == S_OK
                        ? audioClock->GetFrequency(&audioClockFrequency) : E_FAIL;
                    recordTrace(CaptureStage::audioClock, static_cast<std::int32_t>(frequencyResult),
                                0, 0, 0, 0, 0, audioClockFrequency);
                    if (audioClockResult != S_OK || frequencyResult != S_OK || audioClockFrequency == 0) {
                        const auto failedHr = audioClockResult != S_OK ? audioClockResult : frequencyResult;
                        if (isInvalidatedHr(failedHr) && config.allowRouteRecovery &&
                            config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                            scheduleReopen = true;
                            break;
                        }
                        error.store(CaptureWorkerError::initializationFailed);
                        break;
                    }
                    if (!running.load()) break;
                    const std::function<CaptureReleaseResult(std::uint32_t)> releasePacket = [&](std::uint32_t consumed) {
                        const auto releaseResult = capture->ReleaseBuffer(consumed);
                        return CaptureReleaseResult{SUCCEEDED(releaseResult), static_cast<std::int32_t>(releaseResult)};
                    };
                    const std::function<ResumeClockSample()> readResumeClock = [&] {
                        return readResumeClockSample(audioClock.Get(), audioClockFrequency, format->nSamplesPerSec);
                    };
                    if (renderLoopback) {
                        loopbackKeepalive.start(device.Get(), bufferDuration);
                    }
                    const auto startResult = client->Start();
                    if (FAILED(startResult)) {
                        if (isInvalidatedHr(startResult) && config.allowRouteRecovery &&
                            config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                            scheduleReopen = true;
                            break;
                        }
                        error.store(startResult == E_ACCESSDENIED ? CaptureWorkerError::accessDenied
                                                                  : CaptureWorkerError::initializationFailed);
                        break;
                    }
                    static_assert(ClockObservation::dataDiscontinuity == AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY &&
                        ClockObservation::silent == AUDCLNT_BUFFERFLAGS_SILENT &&
                        ClockObservation::timestampError == AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR);
                    ClockMapper clockMapper;
                    AudioNormalizer normalizer(config.maxBatchFrames * 6);
                    while (running.load() && error.load() == CaptureWorkerError::none) {
                        owner.servicePrivacyResume(readResumeClock);
                        if (!running.load() || error.load() != CaptureWorkerError::none) break;
                        if (renderLoopback) loopbackKeepalive.topUp();
                        const auto waitResult = WaitForSingleObject(eventHandle, 50);
                        recordTrace(CaptureStage::wait, static_cast<std::int32_t>(waitResult));
                        if (waitResult == WAIT_TIMEOUT) continue;
                        if (waitResult != WAIT_OBJECT_0) {
                            error.store(CaptureWorkerError::waitFailed);
                            break;
                        }
                        if (!running.load()) break;
                        UINT32 frames = 0;
                        auto packetResult = capture->GetNextPacketSize(&frames);
                        recordTrace(CaptureStage::nextPacketSize, static_cast<std::int32_t>(packetResult), 0, frames);
                        if (FAILED(packetResult)) {
                            if (isInvalidatedHr(packetResult)) {
                                if (config.allowRouteRecovery && config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                                    scheduleReopen = true;
                                } else {
                                    error.store(CaptureWorkerError::deviceInvalidated);
                                }
                            } else {
                                error.store(CaptureWorkerError::packetReadFailed);
                            }
                            break;
                        }
                        while (frames > 0 && running.load()) {
                            owner.servicePrivacyResume(readResumeClock);
                            if (!running.load() || error.load() != CaptureWorkerError::none) break;
                            const auto privacyEpoch = owner.capturePrivacyEpoch();
                            BYTE* data = nullptr; UINT32 count = 0; DWORD flagsRead = 0;
                            UINT64 devicePosition = 0; UINT64 qpcPosition = 0;
                            const auto bufferResult = capture->GetBuffer(&data, &count, &flagsRead,
                                                                         &devicePosition, &qpcPosition);
                            recordTrace(CaptureStage::getBuffer, static_cast<std::int32_t>(bufferResult), flagsRead,
                                        count, devicePosition, qpcPosition);
                            if (FAILED(bufferResult)) {
                                if (isInvalidatedHr(bufferResult)) {
                                    if (config.allowRouteRecovery && config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                                        scheduleReopen = true;
                                    } else {
                                        error.store(CaptureWorkerError::deviceInvalidated);
                                    }
                                } else {
                                    error.store(CaptureWorkerError::bufferReadFailed);
                                }
                                break;
                            }
                            if (count == 0) {
                                const auto releaseResult = capture->ReleaseBuffer(0);
                                recordTrace(CaptureStage::releaseBuffer, static_cast<std::int32_t>(releaseResult),
                                            flagsRead, count, devicePosition, qpcPosition, 0, audioClockFrequency,
                                            SUCCEEDED(releaseResult));
                                packetResult = capture->GetNextPacketSize(&frames);
                                recordTrace(CaptureStage::nextPacketSize, static_cast<std::int32_t>(packetResult),
                                            0, frames);
                                if (FAILED(releaseResult)) {
                                    error.store(CaptureWorkerError::releaseFailed);
                                    break;
                                }
                                if (FAILED(packetResult)) {
                                    if (isInvalidatedHr(packetResult)) {
                                        if (config.allowRouteRecovery && config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                                            scheduleReopen = true;
                                        } else {
                                            error.store(CaptureWorkerError::deviceInvalidated);
                                        }
                                    } else {
                                        error.store(CaptureWorkerError::packetReadFailed);
                                    }
                                    break;
                                }
                                continue;
                            }
                            UINT64 audioClockPosition = 0;
                            const auto positionResult = audioClock->GetPosition(&audioClockPosition, nullptr);
                            recordTrace(CaptureStage::audioClock, static_cast<std::int32_t>(positionResult), flagsRead,
                                        count, devicePosition, qpcPosition, audioClockPosition, audioClockFrequency);
                            if (!owner.consumePacket(clockMapper, normalizer,
                                    {qpcPosition, devicePosition, format->nSamplesPerSec, flagsRead, count,
                                     audioClockPosition, audioClockFrequency, static_cast<std::int32_t>(positionResult)},
                                    data, format->nChannels, pcmFormat, releasePacket, privacyEpoch)) break;
                            if (++sustainedPackets >= 10) reopenAttempts = 0;
                            packetResult = capture->GetNextPacketSize(&frames);
                            recordTrace(CaptureStage::nextPacketSize, static_cast<std::int32_t>(packetResult),
                                        0, frames);
                            if (FAILED(packetResult)) {
                                if (isInvalidatedHr(packetResult)) {
                                    if (config.allowRouteRecovery && config.followDefaultDevice && reopenAttempts < maxReopenAttempts) {
                                        scheduleReopen = true;
                                    } else {
                                        error.store(CaptureWorkerError::deviceInvalidated);
                                    }
                                } else {
                                    error.store(CaptureWorkerError::packetReadFailed);
                                }
                                break;
                            }
                        }
                        if (scheduleReopen) break;
                    }
                    if (!scheduleReopen) {
                        owner.completeNativeStop(static_cast<std::int32_t>(client->Stop()));
                    } else {
                        (void)client->Stop();
                    }
                } while (false);
            }
            if (!scheduleReopen) break;
            ++reopenAttempts;
            owner.prepareForStreamReopen();
            needDefaultEndpoint = true;
            for (unsigned step = 0; step < 5 && running.load(); ++step) {
                std::this_thread::sleep_for(std::chrono::milliseconds(20));
            }
        }
        // All native resources must be released before the outer thread wrapper
        // publishes finished; UI finalization relies on that completion fence.
#endif
    }
};

void WasapiCaptureWorker::prepareForStreamReopen() noexcept {
    ++impl_->config.routeGeneration;
    impl_->pendingDiscontinuity = true;
    {
        std::lock_guard<std::mutex> lock(impl_->resumeMutex);
        impl_->resetStreamClockAndResumeStateLocked();
    }
    impl_->resumeCondition.notify_all();
    impl_->clockFault.store(ClockFault::none);
}

void WasapiCaptureWorker::completeNativeStop(std::int32_t hresult) noexcept {
    impl_->recordTrace(CaptureStage::stop, hresult);
    // Stop returns S_FALSE when already stopped: it is success, unlike an
    // imprecise IAudioClock measurement. Negative HRESULTs are failures.
    if (hresult < 0) {
        auto expected = CaptureWorkerError::none;
        (void)impl_->error.compare_exchange_strong(expected, CaptureWorkerError::stopFailed);
    }
}

std::optional<std::uint64_t> WasapiCaptureWorker::capturePrivacyEpoch() const noexcept {
    if (impl_->renderLoopback || !microphonePrivacyEpoch_) return std::nullopt;
    return microphonePrivacyEpoch_->load(std::memory_order_acquire);
}

std::uint64_t WasapiCaptureWorker::resumeRequestSerial() const {
    std::lock_guard<std::mutex> lock(impl_->resumeMutex);
    return impl_->resumeSerial;
}

std::optional<WasapiCaptureWorker::ResumeReceipt> WasapiCaptureWorker::resumeMicrophone(
    const std::function<bool(const ResumeReceipt&, std::chrono::steady_clock::time_point)>& apply) {
    auto& state = *impl_;
    std::unique_lock<std::mutex> lock(state.resumeMutex);
    const auto epoch = capturePrivacyEpoch();
    if (!apply || !running() || lastError() != CaptureWorkerError::none || !epoch || !(*epoch & 1U) ||
        *epoch == std::numeric_limits<std::uint64_t>::max() ||
        state.resumeSerial == std::numeric_limits<std::uint64_t>::max()) return std::nullopt;
    const auto serial = ++state.resumeSerial;
    state.requestedEpoch = *epoch;
    state.resumeDeadline = std::chrono::steady_clock::now() + std::chrono::seconds(1);
    state.resumeQpcFrequency = 0;
    const auto deadline = state.resumeDeadline;
    state.resumeStatus = Impl::ResumeStatus::pending;
    state.resumeCondition.wait_until(lock, deadline, [&] {
        return state.resumeSerial != serial || state.resumeStatus != Impl::ResumeStatus::pending || !running();
    });
    if (state.resumeSerial != serial) return std::nullopt;
    bool accepted = false;
    try {
        if (state.resumeStatus == Impl::ResumeStatus::ready && running() &&
            lastError() == CaptureWorkerError::none && std::chrono::steady_clock::now() <= deadline)
            accepted = apply(state.resumeReceipt, deadline);
    } catch (...) {
        // Epoch might already have committed. Never continue capture without
        // a known boundary or leave the acquisition thread waiting for ACK.
        state.error.store(CaptureWorkerError::initializationFailed);
        state.resumeStatus = Impl::ResumeStatus::rejected;
        state.resumeCondition.notify_all();
        throw;
    }
    state.resumeStatus = accepted ? Impl::ResumeStatus::accepted : Impl::ResumeStatus::rejected;
    if (accepted) state.acceptedResumeSerial = serial; // Irreversible after epoch commit, even past deadline.
    state.resumeCondition.notify_all();
    return accepted ? std::optional<ResumeReceipt>{state.resumeReceipt} : std::nullopt;
}

void WasapiCaptureWorker::servicePrivacyResume(const std::function<ResumeClockSample()>& readClock) {
    auto& state = *impl_;
    std::unique_lock<std::mutex> lock(state.resumeMutex);
    if (state.resumeStatus != Impl::ResumeStatus::pending) return;
    const auto serial = state.resumeSerial, epoch = state.requestedEpoch;
    const auto deadline = state.resumeDeadline;
    lock.unlock();
    ResumeClockSample sample;
    try { sample = readClock(); } catch (...) { /* Reject this control; normal capture fault gates remain. */ }
    lock.lock();
    if (state.resumeSerial != serial || state.resumeStatus != Impl::ResumeStatus::pending) return;
    const auto reject = [&] {
        state.resumeStatus = Impl::ResumeStatus::rejected;
        state.resumeCondition.notify_all();
    };
    const auto maximum = std::numeric_limits<std::uint64_t>::max();
    if (!running() || lastError() != CaptureWorkerError::none || capturePrivacyEpoch() != epoch ||
        std::chrono::steady_clock::now() > deadline || sample.result != 0 ||
        sample.frequency < 8'000 || sample.frequency > 10'000'000 ||
        sample.sampleRate < 8'000 || sample.sampleRate > 192'000 ||
        sample.frequency != state.streamFrequency || sample.sampleRate != state.streamSampleRate ||
        !state.releasedEnd || sample.position < state.lastClockPosition ||
        sample.before100ns > sample.after100ns || sample.qpcFrequency == 0 ||
        sample.qpcFrequency > static_cast<std::uint64_t>(std::numeric_limits<std::int64_t>::max()) ||
        (state.resumeQpcFrequency && sample.qpcFrequency != state.resumeQpcFrequency) ||
        sample.paired100ns > sample.after100ns || sample.wall < std::chrono::system_clock::time_point{} ||
        sample.steady < deadline - std::chrono::seconds(1) || sample.steady > std::chrono::steady_clock::now()) {
        reject(); return;
    }
    // The frequency bounds make remainder*rate safe; the integral part and
    // inclusive-current-frame +1 still need their own overflow checks.
    const auto quotient = sample.position / sample.frequency;
    const auto fraction = (sample.position % sample.frequency) * sample.sampleRate / sample.frequency;
    if (quotient > maximum / sample.sampleRate ||
        quotient * sample.sampleRate > maximum - fraction - 1) { reject(); return; }
    const auto boundary = quotient * sample.sampleRate + fraction + 1;
    if (!state.resumeQpcFrequency) {
        // Fixed post-T0 fence: ceil(one QPC tick), 100ns quantization,
        // and strict ordering. Never move it on a later clock attempt.
        const auto padding = 10'000'000 / sample.qpcFrequency +
            (10'000'000 % sample.qpcFrequency != 0) + 2;
        if (sample.before100ns > maximum - padding) { reject(); return; }
        state.resumeLower100ns = sample.before100ns + padding;
        state.resumeQpcFrequency = sample.qpcFrequency;
        state.resumeReceipt = {epoch, sample.wall, sample.steady};
    }
    const bool stale = sample.paired100ns < state.resumeLower100ns;
    // Only a fresh witness can set the boundary. An older position can trail the drained packets.
    if (!stale && boundary < *state.releasedEnd) { reject(); return; }
    state.lastClockPosition = sample.position;
    if (stale) return; // Drain paused packets; original deadline remains.
    state.resumeFrame = boundary;
    state.resumeFrameEpoch = epoch + 1;
    state.resumeStatus = Impl::ResumeStatus::ready;
    state.resumeCondition.notify_all();
    state.resumeCondition.wait_until(lock, deadline, [&] {
        return state.resumeSerial != serial || state.resumeStatus != Impl::ResumeStatus::ready || !running();
    });
    // A later request may already reuse the slot. Its status cannot overwrite
    // the committed result of this request before the worker observes ACK.
    if (state.acceptedResumeSerial == serial) return;
    state.resumeFrame.reset();
    if (state.resumeSerial == serial) reject();
}

bool WasapiCaptureWorker::decodePcmSamples(
    PcmSampleFormat sampleFormat, const void* data, std::size_t sampleCount,
    std::vector<float>& destination) noexcept {
    if (destination.size() < sampleCount) return false;
    if (sampleCount == 0) return true;
    if (data == nullptr || sampleFormat == PcmSampleFormat::unsupported) return false;
    switch (sampleFormat) {
    case PcmSampleFormat::float32: {
        std::memcpy(destination.data(), data, sampleCount * sizeof(float));
        return true;
    }
    case PcmSampleFormat::pcm16: {
        const auto* bytes = static_cast<const std::uint8_t*>(data);
        for (std::size_t i = 0; i < sampleCount; ++i) {
            std::int16_t sample = 0;
            std::memcpy(&sample, bytes + i * sizeof(std::int16_t), sizeof(sample));
            destination[i] = static_cast<float>(sample) / 32768.0F;
        }
        return true;
    }
    case PcmSampleFormat::pcm24: {
        const auto* bytes = static_cast<const std::uint8_t*>(data);
        for (std::size_t i = 0; i < sampleCount; ++i) {
            const auto* p = bytes + i * 3;
            std::uint32_t raw = static_cast<std::uint32_t>(p[0]) |
                (static_cast<std::uint32_t>(p[1]) << 8U) |
                (static_cast<std::uint32_t>(p[2]) << 16U);
            if ((raw & 0x00800000U) != 0U) raw |= 0xFF000000U;
            std::int32_t sample = 0;
            std::memcpy(&sample, &raw, sizeof(sample));
            destination[i] = static_cast<float>(sample) / 8388608.0F;
        }
        return true;
    }
    case PcmSampleFormat::pcm32: {
        const auto* bytes = static_cast<const std::uint8_t*>(data);
        for (std::size_t i = 0; i < sampleCount; ++i) {
            std::int32_t sample = 0;
            std::memcpy(&sample, bytes + i * sizeof(std::int32_t), sizeof(sample));
            destination[i] = static_cast<float>(static_cast<double>(sample) / 2147483648.0);
        }
        return true;
    }
    case PcmSampleFormat::unsupported:
        break;
    }
    return false;
}

bool WasapiCaptureWorker::consumePacket(ClockMapper& mapper, AudioNormalizer& normalizer,
    ClockObservation packet, const void* data, std::uint16_t channels, bool float32,
    const std::function<CaptureReleaseResult(std::uint32_t)>& releaseBuffer,
    std::optional<std::uint64_t> privacyEpoch) {
    return consumePacket(mapper, normalizer, packet, data, channels,
        float32 ? PcmSampleFormat::float32 : PcmSampleFormat::pcm16, releaseBuffer, privacyEpoch);
}

bool WasapiCaptureWorker::consumePacket(ClockMapper& mapper, AudioNormalizer& normalizer,
    ClockObservation packet, const void* data, std::uint16_t channels, PcmSampleFormat sampleFormat,
    const std::function<CaptureReleaseResult(std::uint32_t)>& releaseBuffer,
    std::optional<std::uint64_t> privacyEpoch) {
    const auto release = [&] {
        const auto result = releaseBuffer(packet.frameCount);
        impl_->recordTrace(CaptureStage::releaseBuffer, result.hresult, packet.flags,
                           packet.frameCount, packet.deviceFrames, packet.qpc100ns,
                           packet.audioClockPosition, packet.audioClockFrequency, result.succeeded);
        if (result.succeeded) return true;
        impl_->error.store(CaptureWorkerError::releaseFailed);
        return false;
    };
    if (impl_->error.load() != CaptureWorkerError::none) { (void)release(); return false; }
    if (!impl_->renderLoopback && microphonePrivacyEpoch_ &&
        (!privacyEpoch || *privacyEpoch > microphonePrivacyEpoch_->load(std::memory_order_acquire))) {
        impl_->error.store(CaptureWorkerError::normalizationFailed);
        (void)release();
        return false; // A bound native source requires an existing, not future epoch.
    }
    if (packet.frameCount > impl_->config.maxBatchFrames || channels == 0 || channels > 32) {
        impl_->clockFault.store(ClockFault::invalidPacket);
        impl_->error.store(CaptureWorkerError::bufferOverflow);
        (void)release();
        return false;
    }
    const auto resetRecoveryPipeline = [&] {
        ++impl_->consecutiveRecoveryResets;
        ++impl_->config.routeGeneration;
        mapper = ClockMapper{};
        normalizer = AudioNormalizer(impl_->config.maxBatchFrames * 6);
        impl_->releasedEnd.reset();
        impl_->lastClockPosition = 0;
        impl_->pendingDiscontinuity = true;
    };
    if (packet.audioClockResult != 0) {
        if (impl_->config.allowRouteRecovery && impl_->consecutiveRecoveryResets < 16) {
            resetRecoveryPipeline();
            (void)release();
            return true;
        }
        impl_->error.store(CaptureWorkerError::audioClockFailed);
        (void)release();
        return false;
    }
    if (packet.deviceFrames > std::numeric_limits<std::uint64_t>::max() - packet.frameCount ||
        (impl_->releasedEnd && packet.audioClockPosition < impl_->lastClockPosition)) {
        if (impl_->config.allowRouteRecovery && impl_->consecutiveRecoveryResets < 16) {
            resetRecoveryPipeline();
            (void)release();
            return true;
        }
        impl_->clockFault.store(ClockFault::nonMonotonic);
        impl_->error.store(CaptureWorkerError::clockDiscontinuity);
        (void)release(); return false;
    }
    const auto mapping = mapper.observe(packet);
    if (mapping.discardStartup) {
        // Do not touch the audio pointer or advance normalizer/sink state.
        if (!release()) return false;
        impl_->startupDiscardedFrames.store(packet.frameCount);
        return true;
    }
    if (!mapping.valid) {
        if (impl_->config.allowRouteRecovery && impl_->consecutiveRecoveryResets < 16) {
            resetRecoveryPipeline();
            (void)release();
            return true;
        }
        impl_->clockFault.store(mapping.fault);
        impl_->error.store(CaptureWorkerError::clockDiscontinuity);
        (void)release();
        return false;
    }
    AudioBatch batch;
    batch.source = impl_->renderLoopback ? AudioSource::systemRender : AudioSource::microphone;
    batch.sampleRate = packet.sampleRate;
    batch.channels = channels;
    batch.routeGeneration = impl_->config.routeGeneration;
    batch.clockDomain = impl_->config.clockDomain;
    try {
        batch.samples.resize(static_cast<std::size_t>(packet.frameCount) * channels);
    } catch (...) {
        impl_->error.store(CaptureWorkerError::normalizationFailed);
        (void)release(); // Release failure takes priority over the allocation error.
        return false;
    }
    const bool silent = (packet.flags & ClockObservation::silent) != 0;
    if (!silent && !decodePcmSamples(sampleFormat, data, batch.samples.size(), batch.samples)) {
        impl_->error.store(CaptureWorkerError::normalizationFailed);
        (void)release();
        return false;
    }
    if (!release()) return false;
    if (!impl_->renderLoopback) {
        batch.microphonePrivacyEpoch = privacyEpoch;
        batch.microphoneSuppressed = privacyEpoch &&
            ((*privacyEpoch & 1U) || privacyEpoch != capturePrivacyEpoch());
        if (impl_->resumeFrame && privacyEpoch == impl_->resumeFrameEpoch &&
            *impl_->resumeFrame > packet.deviceFrames)
            batch.microphoneSuppressedPrefixFrames = static_cast<std::uint32_t>(
                std::min<std::uint64_t>(*impl_->resumeFrame - packet.deviceFrames, packet.frameCount));
    }
    AudioBatch normalized;
    // The normalizer validates finite samples as well as the packet format.
    const auto normalizedOk = normalizer.normalize(std::move(batch), mapping.qpc100ns, normalized);
    impl_->recordTrace(CaptureStage::normalize, normalizedOk ? 0 : -1, packet.flags,
                       packet.frameCount, packet.deviceFrames, packet.qpc100ns,
                       packet.audioClockPosition, packet.audioClockFrequency);
    if (!normalizedOk) {
        if (impl_->config.allowRouteRecovery && impl_->consecutiveRecoveryResets < 16) {
            resetRecoveryPipeline();
            return true;
        }
        impl_->error.store(CaptureWorkerError::normalizationFailed);
        return false;
    }
    impl_->consecutiveRecoveryResets = 0;
    impl_->releasedEnd = packet.deviceFrames + packet.frameCount;
    impl_->lastClockPosition = packet.audioClockPosition;
    impl_->streamFrequency = packet.audioClockFrequency;
    impl_->streamSampleRate = packet.sampleRate;
    if (impl_->running.load() && !normalized.samples.empty()) {
        if (impl_->pendingDiscontinuity) {
            normalized.discontinuity = true;
            impl_->pendingDiscontinuity = false;
        }
        try {
            const auto accepted = impl_->callback(std::move(normalized));
            impl_->recordTrace(CaptureStage::callback, accepted ? 0 : -1, packet.flags,
                               packet.frameCount, packet.deviceFrames, packet.qpc100ns,
                               packet.audioClockPosition, packet.audioClockFrequency);
            if (!accepted) {
                impl_->error.store(CaptureWorkerError::sinkRejected);
                return false;
            }
        } catch (...) {
            impl_->recordTrace(CaptureStage::callback, -1, packet.flags, packet.frameCount,
                               packet.deviceFrames, packet.qpc100ns, packet.audioClockPosition,
                               packet.audioClockFrequency);
            impl_->error.store(CaptureWorkerError::initializationFailed);
            return false;
        }
        impl_->ready.store(true);
    }
    return true;
}

WasapiCaptureWorker::WasapiCaptureWorker(WasapiEndpointSnapshot endpoint, bool renderLoopback,
                                         CaptureWorkerConfig config)
    : impl_(std::make_unique<Impl>()) {
    impl_->endpoint = std::move(endpoint);
    impl_->renderLoopback = renderLoopback;
    impl_->config = config;
}

WasapiCaptureWorker::~WasapiCaptureWorker() {
    joinStopped();
}

void WasapiCaptureWorker::observeEndpointLoss(std::string_view id, std::optional<std::uint32_t> state,
                                             bool removedAndAbsent) noexcept {
    // DEVICE_STATE_UNPLUGGED is 0x8. A fresh contradictory/error state never
    // grants continuation, nor does absence without the native removal event.
    if (impl_->renderLoopback || id != impl_->endpoint.stableId ||
        !((state && *state == 0x8) || (!state && removedAndAbsent))) return;
    try { if (endpointLost_) endpointLost_(); } catch (...) {}
}

void WasapiCaptureWorker::joinStopped() {
    stop();
    // Destruction is the final ownership fence, not a cancellable UI operation.
    // A driver/COM call cannot safely be force-terminated or detached with its sink.
    if (impl_->thread.joinable()) impl_->thread.join();
}

CaptureWorkerError WasapiCaptureWorker::start(CaptureBatchCallback callback) {
    if (!callback) return CaptureWorkerError::initializationFailed;
    if (!finished()) return CaptureWorkerError::alreadyRunning;
    if (impl_->endpoint.stableId.empty() || impl_->endpoint.channels == 0 ||
        (impl_->renderLoopback && impl_->endpoint.flow != WasapiDataFlow::render) ||
        (!impl_->renderLoopback && !WasapiEndpointEnumerator::isAllowedMicrophone(impl_->endpoint))) {
        impl_->error.store(CaptureWorkerError::invalidEndpoint);
        impl_->running.store(false);
        return CaptureWorkerError::invalidEndpoint;
    }
    if (impl_->thread.joinable()) impl_->thread.join();
    {
        std::lock_guard<std::mutex> lock(impl_->resumeMutex);
        impl_->resetStreamClockAndResumeStateLocked();
    }
    impl_->callback = std::move(callback);
    impl_->error.store(CaptureWorkerError::none);
    impl_->clockFault.store(ClockFault::none);
    impl_->startupDiscardedFrames.store(0);
    impl_->pendingDiscontinuity = false;
    impl_->consecutiveRecoveryResets = 0;
    {
        std::lock_guard<std::mutex> lock(impl_->traceMutex);
        impl_->traceStart = 0;
        impl_->traceSize = 0;
        impl_->nextTraceSequence = 0;
    }
    impl_->ready.store(false);
    impl_->finishedAt = {};
    impl_->running.store(true);
    impl_->finished.store(false);
    try {
        impl_->thread = std::thread([this] {
            try {
                if (impl_->running.load()) {
                    if (deviceRunForTesting_) deviceRunForTesting_(impl_->running, impl_->ready, impl_->callback);
                    else impl_->run(*this);
                }
            } catch (...) { impl_->error.store(CaptureWorkerError::initializationFailed); }
            impl_->running.store(false);
            impl_->resumeCondition.notify_all();
            // run() has returned: native resources and the final callback are
            // gone. Publish their actual completion, not a later UI poll time.
            impl_->finishedAt = std::chrono::steady_clock::now();
            impl_->finished.store(true, std::memory_order_release);
        });
    } catch (...) {
        impl_->error.store(CaptureWorkerError::initializationFailed);
        impl_->running.store(false);
        impl_->finishedAt = std::chrono::steady_clock::now();
        impl_->finished.store(true, std::memory_order_release);
        return CaptureWorkerError::initializationFailed;
    }
    return CaptureWorkerError::none;
}

void WasapiCaptureWorker::stop() noexcept {
    if (impl_ == nullptr) return;
    impl_->running.store(false);
    impl_->resumeCondition.notify_all(); // Bounded waits tolerate a lost notification; UI never waits for its mutex.
}

bool WasapiCaptureWorker::ready() const noexcept { return impl_->ready.load() && impl_->running.load(); }

bool WasapiCaptureWorker::finished() const noexcept { return impl_->finished.load(std::memory_order_acquire); }

std::chrono::steady_clock::time_point WasapiCaptureWorker::finishedAt() const noexcept {
    return finished() ? impl_->finishedAt : std::chrono::steady_clock::time_point{};
}

bool WasapiCaptureWorker::running() const noexcept { return impl_ != nullptr && impl_->running.load(); }

CaptureWorkerError WasapiCaptureWorker::lastError() const noexcept {
    return impl_ == nullptr ? CaptureWorkerError::initializationFailed : impl_->error.load();
}

CaptureClockDiagnostics WasapiCaptureWorker::clockDiagnostics() const noexcept {
    return impl_->diagnostics();
}

} // namespace graf::windows
