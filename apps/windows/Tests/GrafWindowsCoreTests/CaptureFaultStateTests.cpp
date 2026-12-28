#include "../../RecApp/Audio/ClockMapper.h"
#include "../../RecApp/Audio/AudioNormalizer.h"
#include "../../RecApp/Audio/RecordingAudioTimeline.h"
#include "../../RecApp/Capture/WindowsCaptureSessionController.h"
#include "AutomaticRecordingTestSupport.h"
#include "../../RecApp/Recording/LocalRecordingPackage.h"
#include "../../RecApp/Upload/DesktopUploadRecoveryScheduler.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <algorithm>
#include <cassert>
#include "../GeneratedRecordingFixtures.h"
#include <atomic>
#include <stdexcept>
#include <thread>
#include <chrono>
#include <fstream>
#include <future>
#include <cstdlib>
#include <new>
#include <utility>
#if defined(_MSC_VER) && defined(_DEBUG)
#include <crtdbg.h>
#endif

// Fail one samples allocation on the capture thread, not the process heap.
namespace {
thread_local bool failSampleAllocation = false;
thread_local std::size_t stopAllocationFloor = 0, stopAllocationOrdinal = 0, stopAllocationCalls = 0;
}
void* operator new(std::size_t bytes) {
    if (stopAllocationFloor && bytes >= stopAllocationFloor && ++stopAllocationCalls == stopAllocationOrdinal)
        throw std::bad_alloc();
    if (failSampleAllocation && bytes == 480 * sizeof(float)) {
        failSampleAllocation = false;
        throw std::bad_alloc();
    }
    if (void* memory = std::malloc(bytes ? bytes : 1)) return memory;
    throw std::bad_alloc();
}
void operator delete(void* memory) noexcept { std::free(memory); }
void operator delete(void* memory, std::size_t) noexcept { std::free(memory); }

#ifdef _WIN32
#include <windows.h>
#include <mmdeviceapi.h>
#include <wrl/client.h>
#include <cstdio>
#include <process.h>
#else
#include <spawn.h>
#include <sys/wait.h>
extern char** environ;
#endif

namespace graf::windows {
AudioBatch syntheticLifecycleBatch() {
    return {AudioSource::systemRender, 48'000, 1, 0, 1, 1, false,
            std::vector<float>(480, 0.0F)};
}

// Exercise the real controller's sink/Stop/polling without requiring a microphone.
// Only acquisition is bypassed; production state, finalizer and worker errors run.
struct CaptureSessionTestPeer {
    static ReasonCode abandon(WindowsCaptureSessionController& controller) {
        return controller.drainAbandonedCapture();
    }
    static std::size_t eosItemSize() { return sizeof(WindowsCaptureSessionController::DispatchItem); }
    static void nativeStop(WasapiCaptureWorker& worker, std::int32_t result) {
        worker.completeNativeStop(result);
    }
    static void nativeStop(WindowsCaptureSessionController& controller, bool render, std::int32_t result) {
        nativeStop(*(render ? controller.renderWorker_ : controller.microphoneWorker_), result);
    }
    template<class Run>
    static void device(WasapiCaptureWorker& worker, Run run) { worker.deviceRunForTesting_ = std::move(run); }
    static bool packet(WasapiCaptureWorker& worker, ClockMapper& mapper, AudioNormalizer& normalizer,
        ClockObservation packet, const void* data,
        const std::function<CaptureReleaseResult(std::uint32_t)>& release) {
        return worker.consumePacket(mapper, normalizer, packet, data, 1, true, release, worker.capturePrivacyEpoch());
    }
    static bool packetWithEpoch(WasapiCaptureWorker& worker, ClockMapper& mapper, AudioNormalizer& normalizer,
        ClockObservation packet, const void* data,
        const std::function<CaptureReleaseResult(std::uint32_t)>& release,
        std::optional<std::uint64_t> epoch) {
        return worker.consumePacket(mapper, normalizer, packet, data, 1, true, release, epoch);
    }
    static std::optional<std::uint64_t> privacyEpoch(const WasapiCaptureWorker& worker) {
        return worker.capturePrivacyEpoch();
    }
    static void bindPrivacyEpoch(WasapiCaptureWorker& worker, const std::atomic<std::uint64_t>* epoch) noexcept {
        worker.microphonePrivacyEpoch_ = epoch;
    }
    static void prepareForStreamReopen(WasapiCaptureWorker& worker) noexcept {
        worker.prepareForStreamReopen();
    }
    static auto resumeMicrophone(
        WasapiCaptureWorker& worker,
        const std::function<bool(const WasapiCaptureWorker::ResumeReceipt&, std::chrono::steady_clock::time_point)>& apply
    ) {
        return worker.resumeMicrophone(apply);
    }
    static void privacyEpoch(WindowsCaptureSessionController& controller, std::uint64_t epoch) {
        std::lock_guard<std::mutex> lock(controller.dispatchMutex_);
        controller.microphonePrivacyEpoch_.store(epoch, std::memory_order_release);
    }
    static bool packet(WindowsCaptureSessionController& controller, bool render,
                       ClockMapper& mapper, AudioNormalizer& normalizer, ClockObservation observation) {
        auto& worker = render ? controller.renderWorker_ : controller.microphoneWorker_;
        return packet(*worker, mapper, normalizer, observation, reinterpret_cast<const void*>(1),
            [](std::uint32_t frames) { assert(frames == 480); return CaptureReleaseResult{true, 0}; });
    }
#ifdef _WIN32
    static std::wstring wideId(const std::string& value) { return WasapiCaptureWorker::utf8ToWide(value); }
    static std::string narrowId(const wchar_t* value) { return WasapiEndpointEnumerator::narrow(value); }
#endif
    template<class Render, class Microphone>
    static void devices(WindowsCaptureSessionController& controller, Render render, Microphone microphone) {
        controller.setEndpoints({"render", "Synthetic render", WasapiDataFlow::render, 48'000, 1, true, false, 1},
                                {"mic", "Synthetic microphone", WasapiDataFlow::capture, 48'000, 1, true, true, 1});
        assert(!controller.renderWorker_->microphonePrivacyEpoch_ &&
            controller.microphoneWorker_->microphonePrivacyEpoch_ == &controller.microphonePrivacyEpoch_);
        controller.renderWorker_->deviceRunForTesting_ = std::move(render);
        controller.microphoneWorker_->deviceRunForTesting_ = std::move(microphone);
    }
    static void expireStartup(WindowsCaptureSessionController& controller) {
        controller.startupDeadline_ = std::chrono::steady_clock::now() - std::chrono::seconds(1);
    }
    static bool finished(const WindowsCaptureSessionController& controller) {
        return (!controller.renderWorker_ || controller.renderWorker_->finished()) &&
            (!controller.microphoneWorker_ || controller.microphoneWorker_->finished());
    }
    static bool microphoneFinished(const WindowsCaptureSessionController& controller) {
        return controller.microphoneWorker_->finished();
    }
    static bool renderFinished(const WindowsCaptureSessionController& controller) {
        return controller.renderWorker_->finished();
    }
    static void begin(WindowsCaptureSessionController& controller) {
        assert(controller.session_.beginReadinessCheck().accepted());
        assert(controller.session_.markReady().accepted());
        assert(controller.session_.beginStart().accepted());
        controller.acceptingBatches_.store(true);
        assert(controller.session_.startRecording().accepted());
        controller.recordingClockStart_ = std::chrono::steady_clock::now();
        controller.indicator_.publish(controller.session_.state());
    }
    // Boundary-only prerequisites, NOT a public/durable Pause acceptance.
    static TransitionResult boundary(WindowsCaptureSessionController& controller, bool pause) {
        if (controller.session_.state() != (pause ? SessionState::recording : SessionState::paused))
            return {TransitionStatus::rejected, controller.session_.state()};
        if (!controller.applyPrivacyBoundary(pause))
            return {TransitionStatus::rejected, controller.session_.state(), ReasonCode::queueOverflow};
        const auto result = pause ? controller.session_.pause() : controller.session_.resume();
        controller.indicator_.publish(controller.session_.state());
        return result;
    }
    static bool push(WindowsCaptureSessionController& controller) {
        return controller.handleBatch(syntheticLifecycleBatch());
    }
    static void failMicrophoneWorker(WindowsCaptureSessionController& controller) {
        // Пустой идентификатор устройства — тот же отказ, что видит человек,
        // когда микрофон пропадает на ходу.
        controller.microphoneWorker_ = std::make_unique<WasapiCaptureWorker>(WasapiEndpointSnapshot{}, false);
        assert(controller.microphoneWorker_->start([](AudioBatch) { return true; }) ==
               CaptureWorkerError::invalidEndpoint);
    }
    static void failRenderWorker(WindowsCaptureSessionController& controller) {
        // Отказ системного звука на ходу: устройство воспроизведения пропало.
        controller.renderWorker_ = std::make_unique<WasapiCaptureWorker>(WasapiEndpointSnapshot{}, true);
        assert(controller.renderWorker_->start([](AudioBatch) { return true; }) ==
               CaptureWorkerError::invalidEndpoint);
    }
    static void failWorker(WindowsCaptureSessionController& controller) {
        controller.renderWorker_ = std::make_unique<WasapiCaptureWorker>(WasapiEndpointSnapshot{}, true);
        assert(controller.renderWorker_->start([](AudioBatch) { return true; }) ==
               CaptureWorkerError::invalidEndpoint);
    }
    static bool stopped(const WindowsCaptureSessionController& controller) {
        return !controller.acceptingBatches_.load() &&
            (!controller.renderWorker_ || !controller.renderWorker_->running()) &&
            (!controller.microphoneWorker_ || !controller.microphoneWorker_->running());
    }
    static std::uint8_t sourceEndMask(const WindowsCaptureSessionController& controller) {
        return controller.sourceEndsProcessed_.load();
    }
    static void startDispatcher(WindowsCaptureSessionController& controller) {
        controller.dispatchFinished_.store(false);
        controller.dispatchThread_ = std::thread([&controller] { controller.dispatchLoop(); });
    }
    static bool dispatcherFinished(const WindowsCaptureSessionController& controller) {
        return controller.dispatchFinished_.load(std::memory_order_acquire);
    }
    static void drainDeadline(WindowsCaptureSessionController& controller,
                              std::chrono::steady_clock::time_point deadline) {
        controller.drainDeadline_ = deadline;
    }
    static void latchFault(WindowsCaptureSessionController& controller, ReasonCode reason) {
        controller.latchFault(reason);
    }
    static ReasonCode firstFault(const WindowsCaptureSessionController& controller) {
        return controller.captureFault_.load();
    }
    static bool enqueue(WindowsCaptureSessionController& controller, int sequence) {
        auto batch = syntheticLifecycleBatch();
        batch.ptsFrames = sequence;
        return controller.enqueueBatch(std::move(batch));
    }
    static bool enqueue(WindowsCaptureSessionController& controller, AudioBatch batch) {
        return controller.enqueueBatch(std::move(batch));
    }
    static std::size_t pending(WindowsCaptureSessionController& controller) {
        std::lock_guard<std::mutex> lock(controller.dispatchMutex_);
        return controller.pendingBatches_.size();
    }
    static bool dispatcherIdle(WindowsCaptureSessionController& controller) {
        std::lock_guard<std::mutex> lock(controller.dispatchMutex_);
        return !controller.dispatchBusy_.load(std::memory_order_acquire) &&
            controller.pendingBatches_.empty();
    }
    static std::uint64_t privacyBoundary(WindowsCaptureSessionController& controller) {
        std::lock_guard<std::mutex> lock(controller.dispatchMutex_);
        return controller.lastSuppressedSequence_;
    }
    static void lastSequence(WindowsCaptureSessionController& controller, std::uint64_t value) {
        std::lock_guard<std::mutex> lock(controller.dispatchMutex_);
        controller.lastAcceptedSequence_ = value;
    }
    static WasapiCaptureWorker& packetWorker(WindowsCaptureSessionController& controller) {
        controller.microphoneWorker_ = std::make_unique<WasapiCaptureWorker>(
            WasapiEndpointSnapshot{"mic", "Synthetic microphone", WasapiDataFlow::capture, 48'000, 1, true, true, 1}, false);
        controller.microphoneWorker_->microphonePrivacyEpoch_ = &controller.microphonePrivacyEpoch_;
        return *controller.microphoneWorker_;
    }
    using ResumeSample = WasapiCaptureWorker::ResumeClockSample;
    static ResumeSample resumeSample(std::uint64_t position = 479 * 8) {
        return {0, position, 384'000, 48'000, 997, 1000, 1000, 10'000'000,
            std::chrono::system_clock::now(), std::chrono::steady_clock::now()};
    }
    static void serviceResume(WasapiCaptureWorker& worker, const std::function<ResumeSample()>& clock) {
        worker.servicePrivacyResume(clock);
    }
    static std::uint64_t resumeSerial(const WasapiCaptureWorker& worker) { return worker.resumeRequestSerial(); }
    static std::uint64_t resumeSerial(const WindowsCaptureSessionController& controller) {
        return resumeSerial(*controller.microphoneWorker_);
    }
    static auto recordingStart(const WindowsCaptureSessionController& controller) { return controller.recordingClockStart_; }
    // Fake only the native source/clock. Public Resume still uses the real
    // worker mailbox, dispatcher admission fence, epoch and completion.
    static WasapiCaptureWorker& resumeDevice(WindowsCaptureSessionController& controller,
        std::function<ResumeSample()> clock = [] { return CaptureSessionTestPeer::resumeSample(); }, ResumeSample initial = resumeSample()) {
        auto& worker = packetWorker(controller);
        device(worker, [&worker, clock = std::move(clock), initial](const auto& running, auto&, const auto&) {
            ClockMapper mapper;
            AudioNormalizer normalizer;
            const std::vector<float> samples(480, 0.5F);
            assert(packet(worker, mapper, normalizer,
                {0, 0, initial.sampleRate, 0, 480, initial.position, initial.frequency, 0}, samples.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }));
            while (running.load()) {
                serviceResume(worker, clock);
                std::this_thread::yield();
            }
        });
        assert(worker.start([](AudioBatch) { return true; }) == CaptureWorkerError::none);
        return worker;
    }
};
}

namespace {
template<class Predicate>
void waitUntilImpl(Predicate predicate, const char* text, int line) {
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    while (!predicate()) {
        if (std::chrono::steady_clock::now() >= deadline) {
            // Место ожидания важнее самого факта: без него непонятно, какое
            // условие не наступило.
            std::fprintf(stderr, "waitUntil timeout at line %d: %s\n", line, text);
            std::fflush(stderr);
            assert(false);
        }
        std::this_thread::yield();
    }
}
#define waitUntil(predicate) waitUntilImpl((predicate), #predicate, __LINE__)

void eosAllocationFailureDoesNotHang() {
    using namespace graf::windows;
    bool rejectedRender = false, rejectedMicrophone = false;
    // Vary the actual deque boundary; no allocator geometry is duplicated.
    for (std::size_t queued = 0; queued != 65; ++queued) for (std::size_t cut : {1U, 2U}) {
        std::atomic<bool> entered{false}, release{false};
        WindowsCaptureSessionController controller("eos-allocation-cut", [&](AudioBatch) {
            entered.store(true);
            while (!release.load()) std::this_thread::yield();
            return ReasonCode::none;
        }, [](ReasonCode failure, RecordingStopReason) {
            return std::optional<CaptureFinalization>{{failure == ReasonCode::none, failure}};
        });
        CaptureSessionTestPeer::begin(controller);
        CaptureSessionTestPeer::startDispatcher(controller);
        assert(CaptureSessionTestPeer::enqueue(controller, 0));
        waitUntil([&] { return entered.load(); });
        for (std::size_t i = 0; i < queued; ++i)
            assert(CaptureSessionTestPeer::enqueue(controller, static_cast<int>(i + 1)));
        stopAllocationCalls = 0; stopAllocationOrdinal = cut;
        stopAllocationFloor = CaptureSessionTestPeer::eosItemSize();
        (void)controller.stop(); // Must not throw or strand the dispatcher.
        stopAllocationFloor = 0;
        release.store(true);
        waitUntil([&] {
            (void)controller.pollHealth();
            return controller.session().state() == SessionState::failed || controller.session().state() == SessionState::savedLocal;
        });
        const auto mask = CaptureSessionTestPeer::sourceEndMask(controller);
        if (mask != 3) {
            assert(controller.session().state() == SessionState::failed);
            assert(controller.session().reason() == ReasonCode::queueOverflow);
            assert(!controller.finalization().savedLocal);
            rejectedRender |= (mask & 1) == 0;
            rejectedMicrophone |= (mask & 2) == 0;
        }
    }
    assert(rejectedRender && rejectedMicrophone);
}

// Simulates device/COM calls that cannot return until explicitly released, but
// runs inside the actual WasapiCaptureWorker thread and cancellation lifecycle.
struct DeviceStage {
    std::atomic_bool entered{false}, allowStartup{false}, initialized{false};
    std::atomic_bool cleaning{false}, allowCleanup{false};
    std::atomic<int> callbacks{0};
    void run(const std::atomic_bool& running, std::atomic_bool& ready,
             const graf::windows::CaptureBatchCallback& callback) {
        entered.store(true);
        waitUntil([&] { return allowStartup.load(); });
        if (running.load()) ready.store(true);
        initialized.store(true);
        while (running.load()) {
            assert(callback(graf::windows::syntheticLifecycleBatch()));
            ++callbacks;
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
        // A callback already in the device path when Stop won must be discarded.
        assert(callback(graf::windows::syntheticLifecycleBatch()));
        ++callbacks;
        cleaning.store(true);
        waitUntil([&] { return allowCleanup.load(); });
    }
};

void finalAutomaticStartGate() {
    using namespace graf::windows;
    using namespace graf::windows::testing;
    // Exercise all production callers of pollHealth, not just the timer path.
    for (int entry = 0; entry != 3; ++entry) for (int scenario = 0; scenario != 11; ++scenario) {
        const auto root = std::filesystem::temp_directory_path() /
            ("graf-start-gate-" + std::to_string(DetectionClock::now().time_since_epoch().count()) +
             "-" + std::to_string(entry) + "-" + std::to_string(scenario));
        assert(std::filesystem::create_directory(root));
        const std::string id = "11111111-1111-4111-8111-111111111111";
        const auto package = root / id;
        const auto ledger = root / "queue.json";
        VerifiedTargetRegistry registry;
        assert(registry.registerTarget(target()));
        Preferences storage;
        AutomaticRecordingPolicy policy(registry, storage.store());
        assert(policy.setPreference(target(), AutomaticRecordingPreference::always));
        const auto decision = observeFor(policy, 0, 5);
        assert(decision.shouldStart && policy.bindStart(decision.generation, id));
        auto observed = snapshot(at(6s));
        auto prerequisites = ready();
        auto now = at(6s);
        int checked = 0, finalized = 0;
        std::atomic<int> delivered{0};
        {
            DesktopUploadQueueService queue(ledger, root);
            assert(queue.load());
            // This is the automatic-start fence/legacy recovery test. Count
            // accepted callbacks, then create isolated compatibility input only
            // after finalization. Actual protected V5 is tested by NativeCapture.
            std::atomic<std::uint64_t> acceptedFrames{0};
#ifdef _WIN32
            GeneratedProtectedRecording protectedCapture("automatic-start-guard");
            prerequisites.capture.storageWritable = protectedCapture.writer->package()->current().phase == CustodyPackagePhase::capturing;
#endif
            DeviceStage render, microphone;
            render.allowCleanup.store(true); microphone.allowCleanup.store(true);
            WindowsCaptureSessionController controller(id, [&](AudioBatch) {
#ifdef _WIN32
                CanonicalAudioFrame frame;
                frame.ptsFrames = static_cast<std::int64_t>(acceptedFrames.load()*480);
                assert(protectedCapture.writer->append(frame));
#endif
                ++acceptedFrames;
                ++delivered;
                return ReasonCode::none;
            }, [&](ReasonCode reason, RecordingStopReason stopReason) {
                ++finalized;
#ifdef _WIN32
                const auto sealed = protectedCapture.writer->finalize(reason,stopReason);
                assert(sealed.keepablePackage() == (acceptedFrames.load() >= 3000 && reason == ReasonCode::none));
                // The compatibility fixture below opens another real encoder.
                // Release terminal native writers first; never raise the shared
                // four-dirty-block limit to accommodate two test recordings.
                protectedCapture.writer.reset(); protectedCapture.store.reset();
#endif
                if (!acceptedFrames.load()) return CaptureFinalization{false, reason};
                const auto result = makeGeneratedLegacyPackage(package, acceptedFrames.load(), reason, stopReason);
                const bool keepable = reason == ReasonCode::none && !result.shortRecordingDiscarded;
                if (keepable) {
                    UploadCustodyItem item;
                    item.localRecordingId = item.directoryId = item.sessionId = id;
                    item.packageDirectory = package;
                    item.ownerUserId = "22222222-2222-4222-8222-222222222222";
                    item.ownerWorkspaceId = "33333333-3333-4333-8333-333333333333";
                    assert(queue.enqueue(item));
                }
                return CaptureFinalization{keepable, reason};
            });
            const auto generatedDevice = [&](DeviceStage& stage) {
                return [&, device = &stage](const auto& running, auto& deviceReady, const auto& callback) {
                    device->run(running, deviceReady, [&](AudioBatch batch) {
                        // Both generated devices share the dispatch queue with
                        // the producer below. Bound all three, not just that one.
                        while (running.load() && CaptureSessionTestPeer::pending(controller) >= 32)
                            std::this_thread::sleep_for(std::chrono::milliseconds(1));
                        return callback(std::move(batch));
                    });
                };
            };
            CaptureSessionTestPeer::devices(controller, generatedDevice(render), generatedDevice(microphone));
            const auto guardedStart = controller.record(prerequisites.capture, [&](std::string_view session) {
                ++checked;
                assert(delivered.load() == 0 && acceptedFrames.load() == 0);
#ifdef _WIN32
                assert(protectedCapture.writer->frameCount() == 0);
#endif
                if (scenario == 9) throw std::runtime_error("synthetic guard failure");
                if (scenario == 10) {
                    assert(controller.pollHealth().state == SessionState::starting);
                    assert(controller.resume().state == SessionState::starting);
                    (void)controller.stop();
                    return true; // A reentrant Stop must win even over a late true result.
                }
                return policy.acceptStart(decision.generation, session, observed, prerequisites, now);
            });
            assert(guardedStart.state == SessionState::starting);
            render.allowStartup.store(true);
            waitUntil([&] { return render.callbacks.load() > 2; });
            assert(controller.pollHealth().state == SessionState::starting);
            assert(!controller.record(prerequisites.capture).accepted()); // Cannot replace a bound guard with manual.
            assert(controller.pause().state == SessionState::starting);
            assert(controller.resume().state == SessionState::starting);
            assert(delivered.load() == 0 && checked == 0 && !std::filesystem::exists(package));
            switch (scenario) {
            case 1: policy.cancel(); break;
            case 2: assert(policy.setPreference(target(), AutomaticRecordingPreference::never)); break;
            case 3: observed.observations.clear(); break;
            case 4: ++observed.observations.front().processCreatedAt; break;
            case 5: now = at(9s); break;
            case 6: (void)controller.stop(); break;
            case 7: prerequisites.capture.microphonePermissionGranted = false; break;
            case 8: assert(policy.setAllPreferences(AutomaticRecordingPreference::ask)); break;
            }
            microphone.allowStartup.store(true);
            waitUntil([&] { return microphone.initialized.load(); });
            if (entry == 0) (void)controller.pollHealth();
            if (entry == 1) (void)controller.pause();
            if (entry == 2) (void)controller.resume();
            if (scenario == 0) {
                // The startup gate is not a durable privacy checkpoint. A
                // controller without that callback cannot grant public Pause.
                assert(controller.session().state() == SessionState::recording);
                waitUntil([&] { return delivered.load() > 0; });
                (void)controller.pollHealth();
                assert(checked == 1);
                // Produce the existing 30 s keep threshold, then deliberately
                // Stop; short-recording policy is not bypassed by this test.
                // Use the actual dispatcher, not a tight synchronous producer
                // competing with it for the sink mutex while native IO runs.
                // Bound generated input; the separate overflow test still
                // exercises all 254 data slots and both reserved EOS slots.
                const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(180);
                while (delivered.load() < 3000) {
                    assert(CaptureSessionTestPeer::firstFault(controller) == ReasonCode::none);
                    if (std::chrono::steady_clock::now() >= deadline) {
                        std::fprintf(stderr, "GENERATED_START_GATE entry=%d scenario=%d delivered=%d pending=%zu fault=%u\n",
                            entry, scenario, delivered.load(), CaptureSessionTestPeer::pending(controller),
                            static_cast<unsigned>(CaptureSessionTestPeer::firstFault(controller)));
                        std::fflush(stderr);
                    }
                    assert(std::chrono::steady_clock::now() < deadline);
                    if (CaptureSessionTestPeer::pending(controller) < 32)
                        assert(CaptureSessionTestPeer::enqueue(controller, delivered.load()));
                    else std::this_thread::sleep_for(std::chrono::milliseconds(1));
                }
                (void)controller.stop();
            } else {
                assert(controller.session().state() != SessionState::recording &&
                       controller.session().state() != SessionState::paused);
                assert(delivered.load() == 0);
            }
            waitUntil([&] { (void)controller.pollHealth(); return !controller.indicator().snapshot().visible; });
            assert(finalized == 1 && checked == (scenario == 6 ? 0 : 1));
            assert((acceptedFrames.load() > 0) == (scenario == 0));
#ifdef _WIN32
            assert((LocalRecordingPackage::inspect(package, root).integrity == PackageIntegrity::valid) == (scenario == 0));
#else
            const auto snapshot = LocalRecordingPackage::inspect(package, root);
            assert(snapshot.integrity != PackageIntegrity::valid);
            if (scenario == 0) assert(snapshot.integrity == PackageIntegrity::malformed && snapshot.durationMs >= 30'000);
#endif
        }
        // Reconstruct custody and recovery from disk; no in-memory policy or
        // controller state participates in this decision after restart.
        DesktopUploadQueueService restarted(ledger, root);
        assert(restarted.load());
        assert(restarted.requestRetry(id) == (scenario == 0));
        DesktopUploadRecoveryScheduler recovery(restarted);
        std::atomic<int> transportCalls{0};
        assert(recovery.startAsync(RecoveryTrigger::launch, [&](const auto&, const auto&) {
            ++transportCalls;
            DesktopTransportResult result;
            result.status = DesktopTransportStatus::uploaded;
            return result;
        }) == (scenario == 0));
        waitUntil([&] { (void)recovery.drain(); return !recovery.busy(); });
        assert(transportCalls.load() == (scenario == 0 ? 1 : 0));
        if (scenario != 0) assert(!std::filesystem::exists(package) && restarted.items().empty());
        std::filesystem::remove_all(root);
    }
}

[[noreturn]] void interruptBeforeAcceptance(const std::filesystem::path& root, bool cancelled) {
    using namespace graf::windows;
    using namespace graf::windows::testing;
    VerifiedTargetRegistry registry;
    assert(registry.registerTarget(target()));
    Preferences storage;
    AutomaticRecordingPolicy policy(registry, storage.store());
    assert(policy.setPreference(target(), AutomaticRecordingPreference::always));
    const auto decision = observeFor(policy, 0, 5);
    assert(policy.bindStart(decision.generation, "interrupted"));
    std::atomic<std::uint64_t> acceptedFrames{0};
    DeviceStage render, microphone;
    WindowsCaptureSessionController controller("interrupted", [&](AudioBatch) {
        ++acceptedFrames; return ReasonCode::none;
    });
    CaptureSessionTestPeer::devices(controller,
        [&](const auto& running, auto& ready, const auto& callback) { render.run(running, ready, callback); },
        [&](const auto& running, auto& ready, const auto& callback) { microphone.run(running, ready, callback); });
    assert(controller.record(ready().capture, [&](std::string_view session) {
        return policy.acceptStart(decision.generation, session, snapshot(at(6s)), ready(), at(6s));
    }).state == SessionState::starting);
    render.allowStartup.store(true);
    waitUntil([&] { return render.callbacks.load() > 2; });
    if (cancelled) policy.cancel();
    microphone.allowStartup.store(true);
    waitUntil([&] { return microphone.callbacks.load() > 2; });
    // Both workers deliver callbacks, but no owner-thread acceptance occurred.
    // Terminate the process without Stop, finalization or any C++ destructor.
    assert(acceptedFrames.load() == 0 && !std::filesystem::exists(root / "interrupted"));
    std::_Exit(73);
}

void interruptedStartRecovery(const char* executable) {
    using namespace graf::windows;
    for (const auto* mode : {"--interrupt-start-pending", "--interrupt-start-cancelled"}) {
        const auto root = std::filesystem::temp_directory_path() /
            ("graf-start-interrupted-" + std::to_string(DetectionClock::now().time_since_epoch().count()));
        assert(std::filesystem::create_directory(root));
        const auto path = root.string();
#ifdef _WIN32
        assert(_spawnl(_P_WAIT, executable, executable, mode, path.c_str(), static_cast<const char*>(nullptr)) == 73);
#else
        pid_t child = 0;
        char* arguments[] = {const_cast<char*>(executable), const_cast<char*>(mode),
                             const_cast<char*>(path.c_str()), nullptr};
        assert(posix_spawnp(&child, executable, nullptr, nullptr, arguments, environ) == 0);
        int status = 0;
        assert(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 73);
#endif
        DesktopUploadQueueService queue(root / "queue.json", root);
        assert(queue.load());
        (void)queue.sweepDiscardedShortRecordings();
        assert(queue.items().empty() && !queue.requestRetry("interrupted"));
        assert(LocalRecordingPackage::inspect(root / "interrupted", root).integrity == PackageIntegrity::missing);
        DesktopUploadRecoveryScheduler recovery(queue);
        for (auto trigger : {RecoveryTrigger::launch, RecoveryTrigger::activation, RecoveryTrigger::authRecovered,
                             RecoveryTrigger::networkRecovered, RecoveryTrigger::wake, RecoveryTrigger::scheduled}) {
            assert(!recovery.startAsync(trigger, [](const auto&, const auto&) {
                assert(false); // No transport, even if auth/network return after restart.
                return DesktopTransportResult{};
            }));
        }
        assert(std::filesystem::is_empty(root));
        std::filesystem::remove(root);
    }
}

void oldDecisionCannotOpenNewSession() {
    using namespace graf::windows;
    using namespace graf::windows::testing;
    VerifiedTargetRegistry registry;
    assert(registry.registerTarget(target()));
    Preferences storage;
    AutomaticRecordingPolicy policy(registry, storage.store());
    assert(policy.setPreference(target(), AutomaticRecordingPreference::always));
    auto decision = observeFor(policy, 0, 5);
    const auto oldGeneration = decision.generation;
    for (int session = 0; session != 2; ++session) {
        const std::string id = session == 0 ? "A" : "B";
        const auto now = session == 0 ? at(6s) : at(28s);
        assert(policy.bindStart(decision.generation, id));
        DeviceStage render, microphone;
        render.allowCleanup.store(true); microphone.allowCleanup.store(true);
        std::atomic<int> delivered{0};
        int checks = 0;
        WindowsCaptureSessionController controller(id, [&](AudioBatch) { ++delivered; return ReasonCode::none; });
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto& ready, const auto& callback) { render.run(running, ready, callback); },
            [&](const auto& running, auto& ready, const auto& callback) { microphone.run(running, ready, callback); });
        assert(controller.record(ready().capture, [&](std::string_view actualSession) {
            ++checks;
            if (session == 1) {
                // A late callback cannot consume B's intent, even when handed
                // B's actual session id. B's own guard must still work afterward.
                assert(!policy.acceptStart(oldGeneration, actualSession, snapshot(now), ready(), now));
                assert(!policy.acceptStart(decision.generation, "A", snapshot(now), ready(), now));
            }
            return policy.acceptStart(decision.generation, actualSession, snapshot(now), ready(), now);
        }).state == SessionState::starting);
        render.allowStartup.store(true);
        waitUntil([&] { return render.callbacks.load() > 2; });
        if (session == 0) { policy.cancel(); (void)controller.stop(); }
        microphone.allowStartup.store(true);
        waitUntil([&] { return microphone.initialized.load(); });
        (void)controller.pollHealth();
        if (session == 1) {
            assert(controller.session().state() == SessionState::recording);
            (void)controller.pollHealth();
            assert(checks == 1);
            waitUntil([&] { return delivered.load() > 0; });
            (void)controller.stop();
        }
        waitUntil([&] { (void)controller.pollHealth(); return !controller.indicator().snapshot().visible; });
        if (session == 0) {
            assert(delivered.load() == 0 && checks == 0);
            auto absent = snapshot(at(21s)); absent.observations.clear();
            (void)policy.update(absent, ready(), at(21s));
            decision = observeFor(policy, 22, 27);
            assert(decision.shouldStart && decision.generation != oldGeneration);
        }
    }
}
}

namespace {
    class PrivacyAec final : public graf::windows::IAec3Processor {
    public:
        bool process(const float* system, const float* mic, float* output) noexcept override {
            for (std::size_t i = 0; i < 480; ++i) {
                assert(system[i] == 0.25F);
                output[i] = mic[i] * 0.5F;
            }
            ++calls;
            return true;
        }
        unsigned calls = 0;
    };
void privacyPauseKeepsQueuedAndExtractedAudioSuppressed() {
    using namespace graf::windows;
    const auto audio = [](AudioSource source, std::int64_t pts, std::size_t count) {
        return AudioBatch{source, 48'000, 1, pts, 1, 1, false,
            std::vector<float>(count, source == AudioSource::microphone ? 0.5F : 0.25F),
            static_cast<std::uint64_t>(pts)};
    };
    bool allSuppressed = true;
    for (const bool extracted : {false, true}) for (const auto count : {240U, 480U}) {
        PrivacyAec aec;
        RecordingAudioTimeline timeline(aec);
        assert(timeline.push(audio(AudioSource::systemRender, 0, 480)));
        assert(timeline.push(audio(AudioSource::microphone, 0, 480)));
        const auto prefix = timeline.takeFrames();
        std::vector<CanonicalAudioFrame> output;
        int finalized = 0;
        bool extractionObserved = !extracted;
        WindowsCaptureSessionController* current = nullptr;
        WindowsCaptureSessionController controller("privacy-accepted-fifo", [&](AudioBatch batch) {
            if (!timeline.push(std::move(batch))) return ReasonCode::clockDiscontinuity;
            for (auto& frame : timeline.takeFrames()) output.push_back(std::move(frame));
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == ReasonCode::none && timeline.close());
            assert(CaptureSessionTestPeer::sourceEndMask(*current) == 3);
            ++finalized;
            return CaptureFinalization{true, ReasonCode::none};
        }, [&](bool paused) {
            if (!paused && extracted) {
                // Resume holds captureMutex_. Observe the real dispatcher's pop,
                // then release it to process an item no longer in the deque.
                CaptureSessionTestPeer::startDispatcher(*current);
                const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
                while (CaptureSessionTestPeer::pending(*current) == 2 &&
                       std::chrono::steady_clock::now() < deadline) std::this_thread::yield();
                extractionObserved = CaptureSessionTestPeer::pending(*current) == 1;
            }
            timeline.setMicrophonePaused(paused);
        });
        current = &controller;
        CaptureSessionTestPeer::begin(controller);
        assert(CaptureSessionTestPeer::enqueue(controller, audio(AudioSource::microphone, 480, count)));
        assert(CaptureSessionTestPeer::boundary(controller, true).accepted());
        assert(CaptureSessionTestPeer::enqueue(controller, audio(AudioSource::microphone, 480 + count, count)));
        assert(CaptureSessionTestPeer::boundary(controller, false).accepted());
        if (!extracted) CaptureSessionTestPeer::startDispatcher(controller);
        const auto resumedPts = 480 + 2 * count;
        assert(CaptureSessionTestPeer::enqueue(controller, audio(AudioSource::microphone, resumedPts, 480)));
        assert(CaptureSessionTestPeer::enqueue(controller, audio(AudioSource::systemRender, 480, 2 * count + 480)));
        (void)controller.stop();
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(extractionObserved && finalized == 1);
        assert(controller.stop().status == TransitionStatus::idempotent && finalized == 1);
        assert(output.size() == 2 * count / 480 + 1 && aec.calls == output.size() + 1);
        bool suppressed = true;
        for (std::size_t index = 0; index < output.size(); ++index) {
            const auto& frame = output[index];
            assert(frame.ptsFrames == 480 + static_cast<std::int64_t>(index) * 480);
            for (std::size_t i = 0; i < 480; ++i) {
                assert(frame.system[i] == 0.25F);
                const auto expected = frame.ptsFrames < resumedPts ? 0.0F : 0.25F;
                suppressed = suppressed && frame.microphone[i] == expected;
                assert(frame.mixed[i] == (frame.ptsFrames < resumedPts ? 0.125F : 0.25F));
            }
        }
        assert(prefix.size() == 1 && prefix[0].ptsFrames == 0);
        for (const auto sample : prefix[0].microphone) assert(sample == 0.25F);
        std::printf("privacy_fifo extracted=%d batch_frames=%u suppressed=%d\n", extracted, count, suppressed);
        allSuppressed = allSuppressed && suppressed;
    }
    // A continuously running producer and a nonempty FIFO cannot strand Resume.
    {
        PrivacyAec aec;
        RecordingAudioTimeline timeline(aec);
        std::vector<CanonicalAudioFrame> output;
        int finalized = 0;
        WindowsCaptureSessionController controller("privacy-continuous-fifo", [&](AudioBatch batch) {
            if (!timeline.push(std::move(batch))) return ReasonCode::clockDiscontinuity;
            for (auto& frame : timeline.takeFrames()) output.push_back(std::move(frame));
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == ReasonCode::none && timeline.close());
            ++finalized;
            return CaptureFinalization{true, ReasonCode::none};
        }, [&](bool paused) { timeline.setMicrophonePaused(paused); });
        CaptureSessionTestPeer::begin(controller);
        std::atomic_bool run{true};
        std::atomic<unsigned> produced{0};
        std::atomic<unsigned> permitted{8};
        std::thread producer([&] {
            while (run.load()) {
                if (produced.load() >= permitted.load()) { std::this_thread::yield(); continue; }
                assert(CaptureSessionTestPeer::enqueue(controller,
                    audio(AudioSource::microphone, produced.load() * 480, 480)));
                ++produced;
            }
        });
        waitUntil([&] { return produced.load() >= 8; });
        for (int repeat = 0; repeat < 4; ++repeat) {
            assert(CaptureSessionTestPeer::pending(controller) != 0);
            assert(CaptureSessionTestPeer::boundary(controller, true).accepted());
            assert(CaptureSessionTestPeer::boundary(controller, true).status == TransitionStatus::rejected);
            const auto beforePaused = produced.load();
            permitted.store(beforePaused + 2);
            waitUntil([&] { return produced.load() == beforePaused + 2; });
            assert(CaptureSessionTestPeer::boundary(controller, false).accepted());
            const auto boundary = CaptureSessionTestPeer::privacyBoundary(controller);
            assert(CaptureSessionTestPeer::boundary(controller, false).status == TransitionStatus::rejected);
            assert(CaptureSessionTestPeer::privacyBoundary(controller) == boundary);
            const auto beforeResumed = produced.load();
            permitted.store(beforeResumed + 2);
            waitUntil([&] { return produced.load() == beforeResumed + 2; });
        }
        const auto boundary = CaptureSessionTestPeer::privacyBoundary(controller);
        run.store(false);
        producer.join();
        const auto accepted = produced.load();
        assert(accepted == 24 && boundary == 22);
        assert(CaptureSessionTestPeer::enqueue(controller, audio(AudioSource::microphone, accepted * 480, 480)));
        for (unsigned index = 0; index <= accepted; ++index)
            assert(CaptureSessionTestPeer::enqueue(controller, audio(AudioSource::systemRender, index * 480, 480)));
        CaptureSessionTestPeer::startDispatcher(controller);
        (void)controller.stop();
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(finalized == 1 && CaptureSessionTestPeer::sourceEndMask(controller) == 3);
        assert(output.size() == accepted + 1 && aec.calls == output.size());
        for (std::size_t index = 0; index < output.size(); ++index) {
            assert(output[index].ptsFrames == static_cast<std::int64_t>(index) * 480);
            for (const auto sample : output[index].microphone)
                assert(sample == (index < boundary ? 0.0F : 0.25F));
        }
    }
    // Audio sequence cannot wrap and accidentally grant an old block new identity.
    {
        unsigned delivered = 0, finalized = 0;
        WindowsCaptureSessionController controller("privacy-sequence-overflow", [&](AudioBatch) {
            ++delivered;
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == ReasonCode::queueOverflow);
            ++finalized;
            return CaptureFinalization{false, reason};
        });
        CaptureSessionTestPeer::begin(controller);
        CaptureSessionTestPeer::lastSequence(controller, std::numeric_limits<std::uint64_t>::max() - 1);
        assert(CaptureSessionTestPeer::enqueue(controller, audio(AudioSource::microphone, 0, 480)));
        assert(!CaptureSessionTestPeer::enqueue(controller, audio(AudioSource::microphone, 480, 480)));
        CaptureSessionTestPeer::startDispatcher(controller);
        (void)controller.stop();
        waitUntil([&] { return controller.pollHealth().state == SessionState::failed; });
        assert(delivered == 1 && finalized == 1 && CaptureSessionTestPeer::sourceEndMask(controller) == 3);
        assert(controller.finalization().reason == ReasonCode::queueOverflow);
    }
    std::fflush(stdout);
    assert(allSuppressed); // Only privacy may fail after Stop/EOS/join cleanup.
}

void privacyPauseKeepsUnreadPacketsSuppressed(std::uint64_t boundary = 1440, bool delayedAck = false,
                                            bool fixedFence = false) {
    using namespace graf::windows;
    PrivacyAec aec;
    RecordingAudioTimeline timeline(aec);
    std::vector<CanonicalAudioFrame> output;
    std::atomic<unsigned> producedFrames{0}, opens{0}, closes{0};
    std::atomic_bool capturePausedPackets{false}, unreadReady{false}, readUnread{false}, delivered{false};
    const std::uint64_t base = fixedFence ? 4320 : 0;
    std::atomic<std::uint64_t> earlyWall{0}, earlyMonotonic{0};
    unsigned clockCalls = 0;
    std::uint64_t resumeSerial = 0;
    unsigned finalized = 0, releases = 0;
    WindowsCaptureSessionController controller("privacy-unread-source", [&](AudioBatch batch) {
        if (!timeline.push(std::move(batch))) return ReasonCode::clockDiscontinuity;
        for (auto& frame : timeline.takeFrames()) {
            output.push_back(std::move(frame));
            ++producedFrames;
        }
        return ReasonCode::none;
    }, [&](ReasonCode reason, RecordingStopReason) {
        assert(reason == ReasonCode::none && timeline.close());
        ++finalized;
        return CaptureFinalization{true, ReasonCode::none};
    }, [&](bool paused) {
        if (!paused && delayedAck) std::this_thread::sleep_for(std::chrono::milliseconds(1100));
        timeline.setMicrophonePaused(paused);
    },
    [&](bool opening, std::uint64_t wall, std::uint64_t monotonic) {
        assert(wall > 0);
        if (fixedFence && !opening && closes.load() == 0) {
            assert(wall == earlyWall.load() && monotonic == earlyMonotonic.load());
        }
        if (opening) ++opens; else ++closes;
        return PrivacyCheckpointResult{true, false}; // Control protocol only, not durable storage proof.
    });
    CaptureSessionTestPeer::begin(controller);
    auto& worker = CaptureSessionTestPeer::packetWorker(controller);
    CaptureSessionTestPeer::device(worker, [&](const auto& running, auto& ready, const auto&) {
        ClockMapper mapper;
        AudioNormalizer normalizer;
        ready.store(true);
        const auto packet = [&](unsigned index, const float* samples) {
            const auto initialPosition = fixedFence ? 460ULL : 479ULL;
            assert(CaptureSessionTestPeer::packet(worker, mapper, normalizer,
                {base * 10'000'000 / 48'000 + index * 100'000ULL, base + index * 480ULL, 48'000, 0, 480,
                 (base + (index == 0 ? initialPosition : index == 3 ? 1919ULL : 1440ULL)) * 8, 384'000, 0}, samples,
                [&](std::uint32_t count) {
                    assert(count == 480); ++releases;
                    return CaptureReleaseResult{true, 0};
                }));
        };
        const std::vector<float> prefix(480, 0.5F);
        packet(0, prefix.data());
        waitUntil([&] { return capturePausedPackets.load(); });
        // Model two source packets captured while paused, not an already-acquired
        // batch: no privacy epoch is read until packet() runs after Resume.
        const std::vector<float> unread(960, 0.5F);
        unreadReady.store(true);
        while (!readUnread.load() && running.load()) {
            CaptureSessionTestPeer::serviceResume(worker, [&] {
                auto sample = CaptureSessionTestPeer::resumeSample(boundary * 8 - 1);
                if (!fixedFence) return sample;
                ++clockCalls;
                assert(clockCalls <= 2);
                assert(CaptureSessionTestPeer::privacyEpoch(worker) == std::optional<std::uint64_t>{1});
                if (clockCalls == 1) {
                    // This old position is monotonic but B4791 precedes the released end4800.
                    // It must keep this request pending without opening the microphone.
                    resumeSerial = CaptureSessionTestPeer::resumeSerial(controller);
                    assert(resumeSerial != 0 && closes.load() == 0);
                    sample.position = 4790 * 8;
                    sample.before100ns = 1'050'000;
                    sample.paired100ns = 1'040'000;
                    sample.after100ns = 1'050'010;
                    earlyWall.store(std::chrono::duration_cast<std::chrono::milliseconds>(
                        sample.wall.time_since_epoch()).count());
                    earlyMonotonic.store(std::chrono::duration_cast<std::chrono::milliseconds>(
                        sample.steady - CaptureSessionTestPeer::recordingStart(controller)).count());
                } else {
                    assert(CaptureSessionTestPeer::resumeSerial(controller) == resumeSerial && closes.load() == 0);
                    // Ensure the later receipt differs even after floor-to-ms.
                    std::this_thread::sleep_for(std::chrono::milliseconds(3));
                    sample.wall = std::chrono::system_clock::now();
                    sample.steady = std::chrono::steady_clock::now();
                    sample.before100ns = 1'100'000;
                    sample.paired100ns = 1'065'000; // After fixed L, before this call.
                    sample.after100ns = 1'100'010;
                    sample.position = 5112 * 8; // B5113, unread4800..5279 crosses B.
                }
                return sample;
            });
            std::this_thread::yield();
        }
        packet(1, unread.data());
        packet(2, unread.data() + 480);
        const std::vector<float> fresh(480, 0.75F);
        packet(3, fresh.data());
        delivered.store(true);
        while (running.load()) std::this_thread::yield();
    });
    CaptureSessionTestPeer::startDispatcher(controller);
    assert(worker.start([&](AudioBatch batch) {
        return CaptureSessionTestPeer::enqueue(controller, std::move(batch));
    }) == CaptureWorkerError::none);
    const auto render = [&](unsigned index) {
        assert(CaptureSessionTestPeer::enqueue(controller,
            AudioBatch{AudioSource::systemRender, 48'000, 1, static_cast<std::int64_t>(base + index * 480), 1, 1, false,
                std::vector<float>(480, 0.25F), index * 480ULL}));
    };
    render(0);
    waitUntil([&] { return producedFrames.load() == 1; });
    assert(controller.pause().status == TransitionStatus::idempotent);
    waitUntil([&] { return controller.pollHealth().state == SessionState::paused && !controller.privacyPending(); });
    assert(opens.load() == 1);
    capturePausedPackets.store(true);
    waitUntil([&] { return unreadReady.load(); });
    render(1); render(2); // System stream continues while the microphone source has unread packets.
    assert(controller.resume().status == TransitionStatus::idempotent);
    if (fixedFence) {
        waitUntil([&] { (void)controller.pollHealth(); return !controller.privacyPending(); });
        assert(controller.session().state() == SessionState::recording &&
            "resume_fixed_fence_must_accept_post_request_witness");
    }
    waitUntil([&] { return controller.pollHealth().state == SessionState::recording && !controller.privacyPending(); });
    assert(closes.load() == 1);
    readUnread.store(true);
    render(3);
    waitUntil([&] { return delivered.load() && producedFrames.load() == 4; });
    (void)controller.stop();
    waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
    assert(worker.finished() && worker.lastError() == CaptureWorkerError::none && releases == 4);
    assert(finalized == 1 && CaptureSessionTestPeer::sourceEndMask(controller) == 3 && closes.load() == 2);
    assert(output.size() == 4 && aec.calls == 4);
    bool oldSuppressed = true;
    for (std::size_t index = 0; index < output.size(); ++index) {
        assert(output[index].ptsFrames == static_cast<std::int64_t>(base + index * 480));
        for (std::size_t sample = 0; sample < 480; ++sample) {
            const auto& frame = output[index];
            assert(frame.system[sample] == 0.25F && frame.mixed[sample] == 0.125F + 0.5F * frame.microphone[sample]);
            if (index == 0) assert(frame.microphone[sample] == 0.25F); // Trusted prefix unchanged.
            else if (index == 3) assert(frame.microphone[sample] == 0.375F); // New microphone must return.
            else oldSuppressed = oldSuppressed && frame.microphone[sample] ==
                (base + index * 480 + sample < boundary ? 0.0F : 0.25F);
        }
    }
    std::printf("privacy_unread boundary=%llu source_packets=2 releases=%u frames=%zu aec=%u eos=3 finalizer=%u old_suppressed=%d delayed_ack=%d\n",
        static_cast<unsigned long long>(boundary), releases, output.size(), aec.calls, finalized, oldSuppressed, delayedAck);
    std::fflush(stdout);
    assert(oldSuppressed && "resume_must_not_rejuvenate_unread_microphone_packets");
    if (fixedFence) assert(clockCalls == 2);
}

void privacyPauseKeepsPrefetchedPacketsSuppressed() {
    using namespace graf::windows;
    bool allSuppressed = true;
    // 0: release; 1: normalized callback; 2: acquisition snapshot before consume.
    for (const unsigned holdStage : {0U, 1U, 2U}) for (const bool acquiredPaused : {false, true}) {
        PrivacyAec aec;
        RecordingAudioTimeline timeline(aec);
        std::vector<CanonicalAudioFrame> output;
        int finalized = 0;
        WindowsCaptureSessionController controller("privacy-prefetched", [&](AudioBatch batch) {
            if (!timeline.push(std::move(batch))) return ReasonCode::clockDiscontinuity;
            for (auto& frame : timeline.takeFrames()) output.push_back(std::move(frame));
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == ReasonCode::none && timeline.close());
            ++finalized;
            return CaptureFinalization{true, ReasonCode::none};
        }, [&](bool paused) { timeline.setMicrophonePaused(paused); });
        CaptureSessionTestPeer::begin(controller);
        if (acquiredPaused) assert(CaptureSessionTestPeer::boundary(controller, true).accepted());
        auto& worker = CaptureSessionTestPeer::packetWorker(controller);
        std::atomic_bool held{false}, release{false}, delivered{false};
        unsigned callbacks = 0, releases = 0;
        CaptureSessionTestPeer::device(worker, [&](const auto& running, auto&, const auto&) {
            ClockMapper mapper;
            AudioNormalizer normalizer;
            const std::vector<float> samples(480, 0.5F);
            const auto releasePacket = [&](std::uint32_t count) {
                assert(count == 480);
                if (releases++ == 0 && holdStage == 0) {
                    held.store(true);
                    waitUntil([&] { return release.load(); });
                }
                return CaptureReleaseResult{true, 0};
            };
            const auto epoch = CaptureSessionTestPeer::privacyEpoch(worker);
            if (holdStage == 2) {
                held.store(true);
                waitUntil([&] { return release.load(); });
            }
            assert(CaptureSessionTestPeer::packetWithEpoch(worker, mapper, normalizer,
                {0, 0, 48'000, 0, 480}, samples.data(), releasePacket, epoch));
            assert(CaptureSessionTestPeer::packet(worker, mapper, normalizer,
                {100'000, 480, 48'000, 0, 480}, samples.data(), releasePacket));
            delivered.store(true);
            while (running.load()) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        });
        assert(worker.start([&](AudioBatch batch) {
            assert(batch.microphonePrivacyEpoch == std::optional<std::uint64_t>{callbacks == 0 ? (acquiredPaused ? 1U : 0U) : 2U});
            if (callbacks++ == 0 && holdStage == 1) {
                held.store(true);
                waitUntil([&] { return release.load(); });
            }
            return CaptureSessionTestPeer::enqueue(controller, std::move(batch));
        }) == CaptureWorkerError::none);
        waitUntil([&] { return held.load(); });
        if (!acquiredPaused) assert(CaptureSessionTestPeer::boundary(controller, true).accepted());
        assert(CaptureSessionTestPeer::boundary(controller, false).accepted());
        release.store(true);
        waitUntil([&] { return delivered.load(); });
        assert(callbacks == 2 && releases == 2 && worker.lastError() == CaptureWorkerError::none);
        for (const auto pts : {0, 480})
            assert(CaptureSessionTestPeer::enqueue(controller,
                AudioBatch{AudioSource::systemRender, 48'000, 1, pts, 1, 1, false,
                    std::vector<float>(480, 0.25F), static_cast<std::uint64_t>(pts)}));
        CaptureSessionTestPeer::startDispatcher(controller);
        (void)controller.stop();
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(finalized == 1 && CaptureSessionTestPeer::sourceEndMask(controller) == 3);
        assert(worker.finished() && output.size() == 2 && aec.calls == 2);
        bool suppressed = true;
        for (std::size_t index = 0; index < output.size(); ++index) {
            assert(output[index].ptsFrames == static_cast<std::int64_t>(index * 480));
            for (std::size_t sample = 0; sample < 480; ++sample) {
                assert(output[index].system[sample] == 0.25F);
                const auto expected = index == 0 ? 0.0F : 0.25F;
                suppressed = suppressed && output[index].microphone[sample] == expected;
                assert(output[index].mixed[sample] == (index == 0 ? 0.125F : 0.25F));
            }
        }
        std::printf("privacy_prefetch hold_stage=%u acquired_paused=%d suppressed=%d\n",
            holdStage, acquiredPaused, suppressed);
        allSuppressed = allSuppressed && suppressed;
    }
    std::fflush(stdout);
    assert(allSuppressed); // The real worker/dispatcher/EOS have completed first.
    for (const auto stamp : {std::optional<std::uint64_t>{}, std::optional<std::uint64_t>{1}})
    for (const bool releaseSucceeds : {false, true}) {
        WindowsCaptureSessionController controller("privacy-required-snapshot");
        auto& worker = CaptureSessionTestPeer::packetWorker(controller);
        unsigned callbacks = 0, releases = 0;
        bool accepted = false, untouched = false;
        CaptureSessionTestPeer::device(worker, [&](const auto&, auto&, const auto&) {
            ClockMapper mapper;
            AudioNormalizer normalizer;
            const std::vector<float> samples(480, 0.5F);
            accepted = CaptureSessionTestPeer::packetWithEpoch(worker, mapper, normalizer,
                {0, 0, 48'000, 0, 480}, stamp ? samples.data() : reinterpret_cast<const void*>(1),
                [&](std::uint32_t count) { assert(count == 480); ++releases; return CaptureReleaseResult{releaseSucceeds, releaseSucceeds ? 0 : -1}; }, stamp);
            untouched = normalizer.healthy();
        });
        assert(worker.start([&](AudioBatch) { ++callbacks; return true; }) == CaptureWorkerError::none);
        waitUntil([&] { return worker.finished(); });
        assert(!accepted && untouched && callbacks == 0 && releases == 1 && worker.lastError() ==
            (releaseSucceeds ? CaptureWorkerError::normalizationFailed : CaptureWorkerError::releaseFailed));
    }
    {
        unsigned finalized = 0;
        WindowsCaptureSessionController controller("privacy-epoch-overflow", [](AudioBatch) { return ReasonCode::none; },
            [&](ReasonCode reason, RecordingStopReason) { assert(reason == ReasonCode::none); ++finalized; return CaptureFinalization{true, reason}; });
        CaptureSessionTestPeer::begin(controller);
        CaptureSessionTestPeer::privacyEpoch(controller, std::numeric_limits<std::uint64_t>::max() - 1);
        assert(CaptureSessionTestPeer::boundary(controller, true).accepted());
        const auto resume = CaptureSessionTestPeer::boundary(controller, false);
        assert(resume.status == TransitionStatus::rejected && resume.state == SessionState::paused && resume.reason == ReasonCode::queueOverflow);
        assert(CaptureSessionTestPeer::boundary(controller, false).status == TransitionStatus::rejected);
        CaptureSessionTestPeer::startDispatcher(controller);
        assert(controller.stop().accepted());
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(finalized == 1 && CaptureSessionTestPeer::sourceEndMask(controller) == 3);
    }
}
void privacyCommandsDoNotWaitOnSink() {
    using namespace graf::windows;
    std::atomic_bool entered{false}, released{false}, returned{false};
    auto ui = std::async(std::launch::async, [&] {
        WindowsCaptureSessionController controller("privacy-ui-fence", [&](AudioBatch) {
            entered.store(true);
            waitUntil([&] { return released.load(); });
            return ReasonCode::none;
        }, [](ReasonCode reason, RecordingStopReason) {
            assert(reason == ReasonCode::none);
            return CaptureFinalization{true, reason};
        });
        CaptureSessionTestPeer::begin(controller);
        CaptureSessionTestPeer::startDispatcher(controller);
        assert(CaptureSessionTestPeer::enqueue(controller, syntheticLifecycleBatch()));
        waitUntil([&] { return entered.load(); });
        (void)controller.pause();
        returned.store(true);
        waitUntil([&] { return released.load(); });
        (void)controller.stop();
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(CaptureSessionTestPeer::sourceEndMask(controller) == 3);
    });
    waitUntil([&] { return entered.load(); });
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(1);
    while (!returned.load() && std::chrono::steady_clock::now() < deadline) std::this_thread::yield();
    const bool nonblocking = returned.load();
    released.store(true);
    ui.get(); // Retire native/dispatcher ownership before the named RED assertion.
    assert(nonblocking && "privacy_command_must_not_wait_for_inflight_sink_on_ui");
}
void privacyAsyncAdmissionAndClose() {
    using namespace graf::windows;
    std::atomic<unsigned> opens{0}, closes{0}, delivered{0}, suppressed{0};
    std::atomic_bool releaseFirst{false}, releaseSecond{false}, releaseClose{false}, micPaused{false};
    unsigned finalized = 0;
    const auto ui = std::this_thread::get_id();
    WindowsCaptureSessionController controller("privacy-async-admission", [&](AudioBatch batch) {
        suppressed.fetch_add(batch.microphoneSuppressed ? 1 : 0); ++delivered;
        return ReasonCode::none;
    }, [&](ReasonCode reason, RecordingStopReason) {
        assert(reason == ReasonCode::none && closes.load() == 2);
        ++finalized; return CaptureFinalization{true, reason};
    }, [&](bool pause) { micPaused.store(pause); },
    [&](bool opening, std::uint64_t wall, std::uint64_t) {
        assert(std::this_thread::get_id() != ui && wall > 0);
        if (opening) {
            const auto n = ++opens;
            if (n == 1) { waitUntil([&] { return releaseFirst.load(); }); return PrivacyCheckpointResult{false, false}; }
            assert(n == 2); waitUntil([&] { return releaseSecond.load(); });
            return PrivacyCheckpointResult{true, false};
        }
        if (++closes == 1) waitUntil([&] { return releaseClose.load(); });
        return PrivacyCheckpointResult{false, false}; // Nonfatal CLOSE / already closed at Stop.
    });
    CaptureSessionTestPeer::begin(controller);
    auto& resumeDevice = CaptureSessionTestPeer::resumeDevice(controller);
    waitUntil([&] { return resumeDevice.ready(); });
    CaptureSessionTestPeer::startDispatcher(controller);
    assert(controller.pause().status == TransitionStatus::idempotent && controller.privacyPending());
    waitUntil([&] { return opens.load() == 1; });
    assert(controller.pollHealth().state == SessionState::recording && !micPaused.load());
    for (int i = 0; i != 8; ++i) { (void)controller.pause(); (void)controller.resume(); }
    assert(opens.load() == 1 && controller.privacyPending());
    releaseFirst.store(true);
    waitUntil([&] { (void)controller.pollHealth(); return !controller.privacyPending(); });
    assert(controller.session().state() == SessionState::recording && !micPaused.load() &&
        controller.privacyError() == ReasonCode::storageUnavailable && CaptureSessionTestPeer::privacyBoundary(controller) == 0);
    (void)controller.pause(); waitUntil([&] { return opens.load() == 2; });
    for (int i = 0; i != 8; ++i) {
        auto batch = syntheticLifecycleBatch(); batch.source = AudioSource::microphone;
        assert(CaptureSessionTestPeer::enqueue(controller, std::move(batch)));
    }
    releaseSecond.store(true);
    waitUntil([&] { return controller.pollHealth().state == SessionState::paused; });
    waitUntil([&] { return delivered.load() == 8; });
    assert(micPaused.load() && suppressed.load() == 8 && !controller.privacyPending());
    (void)controller.resume(); waitUntil([&] { return closes.load() == 1; });
    waitUntil([&] { return controller.pollHealth().state == SessionState::recording; });
    assert(!micPaused.load() && controller.privacyPending()); // Resume ACK does not wait for CLOSE IO.
    (void)controller.pause(); assert(opens.load() == 2 && controller.privacyPending());
    for (int i = 0; i != 8; ++i) {
        auto batch = syntheticLifecycleBatch(); batch.source = AudioSource::microphone;
        assert(CaptureSessionTestPeer::enqueue(controller, std::move(batch)));
    }
    releaseClose.store(true);
    waitUntil([&] { (void)controller.pollHealth(); return !controller.privacyPending(); });
    waitUntil([&] { return delivered.load() == 16; });
    assert(suppressed.load() == 8 && controller.session().state() == SessionState::recording &&
        controller.privacyError() == ReasonCode::storageUnavailable);
    (void)controller.stop();
    waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
    assert(finalized == 1 && CaptureSessionTestPeer::sourceEndMask(controller) == 3);
}
void privacyAsyncStopAndFatalClose() {
    using namespace graf::windows;
    {
        std::atomic_bool boundaryAccepted{false}, releaseBoundary{false}, stopReturned{false};
        auto ui = std::async(std::launch::async, [&] {
            WindowsCaptureSessionController controller("privacy-stop-after-boundary", [](AudioBatch) { return ReasonCode::none; },
                [](ReasonCode reason, RecordingStopReason) { return CaptureFinalization{true, reason}; },
                [&](bool paused) {
                    assert(paused); boundaryAccepted.store(true);
                    waitUntil([&] { return releaseBoundary.load(); });
                }, [](bool, std::uint64_t, std::uint64_t) { return PrivacyCheckpointResult{true, false}; });
            CaptureSessionTestPeer::begin(controller); CaptureSessionTestPeer::startDispatcher(controller);
            (void)controller.pause(); waitUntil([&] { return boundaryAccepted.load(); });
            // Boundary accepted before Stop; finishing its handler must not
            // make Stop wait for captureMutex_ or resurrect the paused UI.
            assert(controller.stop().state == SessionState::stopping);
            stopReturned.store(true);
            waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
            assert(!controller.privacyPending());
        });
        waitUntil([&] { return boundaryAccepted.load(); });
        const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(1);
        while (!stopReturned.load() && std::chrono::steady_clock::now() < deadline) std::this_thread::yield();
        const bool nonblocking = stopReturned.load();
        releaseBoundary.store(true); ui.get();
        assert(nonblocking && "stop_must_not_wait_for_an_already_accepted_privacy_handler");
    }
    for (const bool duringOpen : {false, true}) {
        std::atomic_bool held{false}, release{false};
        std::atomic<unsigned> opens{0}, closes{0}, pauses{0};
        unsigned finalized = 0;
        WindowsCaptureSessionController* current = nullptr;
        WindowsCaptureSessionController controller("privacy-async-stop", [&](AudioBatch) {
            held.store(true); waitUntil([&] { return release.load(); }); return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == ReasonCode::none && closes.load() == 1 &&
                CaptureSessionTestPeer::sourceEndMask(*current) == 3);
            ++finalized; return CaptureFinalization{true, reason};
        }, [&](bool) { ++pauses; }, [&](bool opening, std::uint64_t, std::uint64_t) {
            if (opening) {
                ++opens; held.store(true); waitUntil([&] { return release.load(); });
                return PrivacyCheckpointResult{true, false};
            }
            ++closes; return PrivacyCheckpointResult{false, false};
        });
        current = &controller;
        CaptureSessionTestPeer::begin(controller); CaptureSessionTestPeer::startDispatcher(controller);
        if (!duringOpen) {
            assert(CaptureSessionTestPeer::enqueue(controller, syntheticLifecycleBatch()));
            waitUntil([&] { return held.load(); });
        }
        (void)controller.pause();
        if (duringOpen) waitUntil([&] { return held.load(); });
        assert(controller.session().state() == SessionState::recording && controller.privacyPending());
        assert(controller.stop().state == SessionState::stopping && !controller.privacyPending());
        release.store(true);
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(opens.load() == (duringOpen ? 1U : 0U) && pauses.load() == 0 && finalized == 1);
        for (int i = 0; i != 4; ++i) assert(controller.pollHealth().state == SessionState::savedLocal);
    }
    {
        std::atomic<unsigned> resumed{0}, closes{0};
        unsigned finalized = 0;
        WindowsCaptureSessionController controller("privacy-fatal-close", [](AudioBatch) { return ReasonCode::none; },
            [&](ReasonCode reason, RecordingStopReason) {
                assert(reason == ReasonCode::storageUnavailable); ++finalized;
                return CaptureFinalization{false, reason};
            }, [&](bool pause) { if (!pause) ++resumed; },
            [&](bool opening, std::uint64_t, std::uint64_t) {
                if (opening) return PrivacyCheckpointResult{true, false};
                ++closes; return PrivacyCheckpointResult{false, true};
            });
        CaptureSessionTestPeer::begin(controller);
        auto& resumeDevice = CaptureSessionTestPeer::resumeDevice(controller);
        waitUntil([&] { return resumeDevice.ready(); });
        CaptureSessionTestPeer::startDispatcher(controller);
        (void)controller.pause(); waitUntil([&] { return controller.pollHealth().state == SessionState::paused; });
        (void)controller.resume(); waitUntil([&] { return controller.pollHealth().state == SessionState::failed; });
        assert(resumed.load() == 1 && closes.load() == 2 && finalized == 1 &&
            CaptureSessionTestPeer::sourceEndMask(controller) == 3);
    }
    {
        WindowsCaptureSessionController controller("privacy-missing-checkpoint", [](AudioBatch) { return ReasonCode::none; });
        CaptureSessionTestPeer::begin(controller); CaptureSessionTestPeer::startDispatcher(controller);
        assert(controller.pause().status == TransitionStatus::rejected && !controller.privacyPending() &&
            controller.session().state() == SessionState::recording);
        (void)controller.stop();
        waitUntil([&] { return controller.pollHealth().state == SessionState::failed; });
    }
}

void privacyResumeClockGuards() {
    using namespace graf::windows;
    for (unsigned fault = 0; fault != 17; ++fault) {
        std::atomic_bool valid{false};
        std::atomic<unsigned> clockReads{0};
        std::atomic<unsigned> closes{0};
        unsigned finalized = 0;
        WindowsCaptureSessionController controller("privacy-resume-clock", [](AudioBatch) { return ReasonCode::none; },
            [&](ReasonCode reason, RecordingStopReason) { ++finalized; return CaptureFinalization{true, reason}; },
            {}, [&](bool opening, std::uint64_t, std::uint64_t) {
                if (!opening) ++closes;
                return PrivacyCheckpointResult{true, false};
            });
        CaptureSessionTestPeer::begin(controller);
        auto initial = CaptureSessionTestPeer::resumeSample();
        if (fault == 9) initial.position = 0; // B behind released end without a backward clock.
        if (fault == 10) { initial.frequency = 8'000; initial.sampleRate = 192'000; initial.position = 20; }
        if (fault == 12) { initial.frequency = initial.sampleRate = 8'000; initial.position = 479; }
        auto& worker = CaptureSessionTestPeer::resumeDevice(controller, [&] {
            const auto read = ++clockReads;
            auto sample = CaptureSessionTestPeer::resumeSample();
            if (fault == 10) { sample.frequency = 8'000; sample.sampleRate = 192'000; sample.position = 20; }
            if (fault == 12) { sample.frequency = sample.sampleRate = 8'000; sample.position = 479; }
            if (valid.load()) return sample;
            switch (fault) {
            case 0: sample.result = 1; sample.paired100ns = 998; break; // Stale cannot hide S_FALSE.
            case 1: sample.paired100ns = 998; break;
            case 2: sample.paired100ns = 1001; break; // Exactly after+1, no future tolerance.
            case 3: --sample.position; break;
            case 4: ++sample.frequency; break;
            case 5: ++sample.sampleRate; break;
            case 6: sample.before100ns = 1001; break;
            case 7: sample.qpcFrequency = 0; break;
            case 8: sample.steady = {}; break;
            case 9: sample.position = 0; break;
            case 10: sample.position = std::numeric_limits<std::uint64_t>::max(); break;
            case 11: throw std::runtime_error("synthetic resume clock failure");
            case 12: sample.position = std::numeric_limits<std::uint64_t>::max(); break; // Final +1 overflow.
            case 13: // A second old witness cannot hide a QPF frequency change.
                sample.paired100ns = 998;
                if (read != 1) sample.qpcFrequency = 3'125'000;
                break;
            case 14:
                sample.before100ns = std::numeric_limits<std::uint64_t>::max() - 1;
                sample.after100ns = sample.paired100ns = std::numeric_limits<std::uint64_t>::max();
                break; // Fixed L addition overflow.
            case 15:
                sample.wall = std::chrono::system_clock::time_point{} - std::chrono::system_clock::duration{1};
                sample.paired100ns = 998;
                break;
            case 16:
                sample.qpcFrequency = std::numeric_limits<std::uint64_t>::max();
                sample.paired100ns = 998;
                break;
            }
            return sample;
        }, initial);
        waitUntil([&] { return worker.ready(); });
        CaptureSessionTestPeer::startDispatcher(controller);
        (void)controller.pause();
        waitUntil([&] { return controller.pollHealth().state == SessionState::paused && !controller.privacyPending(); });
        (void)controller.resume();
        waitUntil([&] { (void)controller.pollHealth(); return !controller.privacyPending(); });
        assert(controller.session().state() == SessionState::paused &&
            controller.privacyError() == ReasonCode::clockDiscontinuity && closes.load() == 0);
        assert(fault == 1 ? clockReads.load() > 1 : clockReads.load() == (fault == 13 ? 2U : 1U));
        valid.store(true);
        (void)controller.resume();
        waitUntil([&] { return controller.pollHealth().state == SessionState::recording && !controller.privacyPending(); });
        assert(closes.load() == 1);
        (void)controller.stop();
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(worker.finished() && worker.lastError() == CaptureWorkerError::none && finalized == 1 &&
            CaptureSessionTestPeer::sourceEndMask(controller) == 3);
    }
    std::puts("privacy_resume_clock rejected=17 retry=17 eos=17 finalizer=17");
}

void privacyResumeFenceIntegerEdges() {
    using namespace graf::windows;
    // Explicit expected fences, not a duplicate implementation of the formula.
    const std::pair<std::uint64_t, std::uint64_t> cases[] = {
        {1, 10'001'002}, {3, 3'334'336}, {3'125'000, 1006}, {10'000'000, 1003},
        {10'000'001, 1003}, {24'000'000, 1003}, {9'223'372'036'854'775'807ULL, 1003}};
    for (const auto& entry : cases) {
        const auto frequency = entry.first, lower = entry.second;
        unsigned finalized = 0;
        std::atomic<unsigned> reads{0}, closes{0};
        std::uint64_t serial = 0;
        WindowsCaptureSessionController controller("privacy-fence-edges", [](AudioBatch) { return ReasonCode::none; },
            [&](ReasonCode reason, RecordingStopReason) { ++finalized; return CaptureFinalization{true, reason}; },
            {}, [&](bool opening, std::uint64_t, std::uint64_t) {
                if (!opening) ++closes;
                return PrivacyCheckpointResult{true, false};
            });
        CaptureSessionTestPeer::begin(controller);
        auto& worker = CaptureSessionTestPeer::resumeDevice(controller, [&] {
            auto sample = CaptureSessionTestPeer::resumeSample();
            const auto read = ++reads;
            assert(read <= 2);
            const auto request = CaptureSessionTestPeer::resumeSerial(controller);
            if (read == 1) serial = request; else assert(serial == request);
            sample.qpcFrequency = frequency;
            sample.before100ns = read == 1 ? 1000 : lower + 10;
            sample.after100ns = lower + 10;
            sample.paired100ns = read == 1 ? lower - 1 : lower;
            return sample;
        });
        waitUntil([&] { return worker.ready(); });
        CaptureSessionTestPeer::startDispatcher(controller);
        (void)controller.pause();
        waitUntil([&] { return controller.pollHealth().state == SessionState::paused && !controller.privacyPending(); });
        (void)controller.resume();
        waitUntil([&] { return controller.pollHealth().state == SessionState::recording && !controller.privacyPending(); });
        assert(reads.load() == 2 && closes.load() == 1);
        (void)controller.stop();
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(worker.finished() && worker.lastError() == CaptureWorkerError::none && finalized == 1 &&
            CaptureSessionTestPeer::sourceEndMask(controller) == 3);
    }
    std::puts("privacy_resume_fence integer_edges=7 fixed_serial=7 eos=7 finalizer=7");
}

void privacyResumeLateClock() {
    using namespace graf::windows;
    for (const bool stop : {false, true}) {
        std::atomic_bool entered{false}, release{false};
        std::atomic<unsigned> reads{0}, closes{0};
        WindowsCaptureSessionController controller("privacy-resume-late-clock", [](AudioBatch) { return ReasonCode::none; },
            [](ReasonCode reason, RecordingStopReason) { return CaptureFinalization{true, reason}; }, {},
            [&](bool opening, std::uint64_t, std::uint64_t) {
                if (!opening) ++closes;
                return PrivacyCheckpointResult{true, false};
            });
        CaptureSessionTestPeer::begin(controller);
        auto& worker = CaptureSessionTestPeer::resumeDevice(controller, [&] {
            if (++reads == 1) {
                entered.store(true);
                waitUntil([&] { return release.load(); });
            }
            return CaptureSessionTestPeer::resumeSample();
        });
        waitUntil([&] { return worker.ready(); });
        CaptureSessionTestPeer::startDispatcher(controller);
        (void)controller.pause();
        waitUntil([&] { return controller.pollHealth().state == SessionState::paused && !controller.privacyPending(); });
        (void)controller.resume();
        waitUntil([&] { return entered.load(); });
        if (stop) {
            const auto before = std::chrono::steady_clock::now();
            assert(controller.stop().state == SessionState::stopping);
            assert(std::chrono::steady_clock::now() - before < std::chrono::milliseconds(100));
        } else {
            waitUntil([&] { (void)controller.pollHealth(); return !controller.privacyPending(); });
            assert(controller.session().state() == SessionState::paused && closes.load() == 0);
            const auto oldSerial = CaptureSessionTestPeer::resumeSerial(worker);
            (void)controller.resume(); // New serial, same odd epoch, while the old clock call is still held.
            waitUntil([&] { return CaptureSessionTestPeer::resumeSerial(worker) > oldSerial; });
        }
        release.store(true);
        if (!stop) {
            waitUntil([&] { return controller.pollHealth().state == SessionState::recording && !controller.privacyPending(); });
            assert(reads.load() == 2 && closes.load() == 1);
            (void)controller.stop();
        }
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(worker.finished() && worker.lastError() == CaptureWorkerError::none &&
            CaptureSessionTestPeer::sourceEndMask(controller) == 3);
    }
    std::puts("privacy_resume_late retry=1 stop=1 late_epoch_commit=0");
}

void privacyResumeCommittedAck() {
    using namespace graf::windows;
    for (unsigned mode = 0; mode != 3; ++mode) {
        std::atomic_bool committed{false}, release{false};
        std::atomic<unsigned> resumed{0};
        unsigned finalized = 0;
        WindowsCaptureSessionController controller("privacy-resume-committed-ack", [](AudioBatch) { return ReasonCode::none; },
            [&](ReasonCode reason, RecordingStopReason) {
                if (reason != (mode == 2 ? ReasonCode::finalizationFailed : ReasonCode::none))
                    std::fprintf(stderr, "resume_ack mode=%u reason=%d\n", mode, static_cast<int>(reason));
                assert(reason == (mode == 2 ? ReasonCode::finalizationFailed : ReasonCode::none));
                ++finalized; return CaptureFinalization{mode != 2, reason};
            }, [&](bool paused) {
                if (paused) return;
                ++resumed;
                if (mode == 2) throw std::runtime_error("synthetic post-commit handler failure");
                committed.store(true);
                waitUntil([&] { return release.load(); });
            }, [](bool, std::uint64_t, std::uint64_t) { return PrivacyCheckpointResult{true, false}; });
        CaptureSessionTestPeer::begin(controller);
        auto& worker = CaptureSessionTestPeer::resumeDevice(controller);
        waitUntil([&] { return worker.ready(); });
        CaptureSessionTestPeer::startDispatcher(controller);
        (void)controller.pause();
        waitUntil([&] { return controller.pollHealth().state == SessionState::paused && !controller.privacyPending(); });
        (void)controller.resume();
        if (mode != 2) {
            waitUntil([&] { return committed.load(); });
            if (mode == 1) assert(controller.stop().state == SessionState::stopping);
            // The epoch already committed; expiration cannot turn its ACK into
            // rejection or let acquisition discard the installed frontier.
            std::this_thread::sleep_for(std::chrono::milliseconds(1100));
            release.store(true);
            if (mode == 0) {
                waitUntil([&] { return controller.pollHealth().state == SessionState::recording && !controller.privacyPending(); });
                (void)controller.stop();
            }
        }
        waitUntil([&] { return controller.pollHealth().state == (mode == 2 ? SessionState::failed : SessionState::savedLocal); });
        assert(worker.finished() && finalized == 1 && resumed.load() == 1 &&
            CaptureSessionTestPeer::sourceEndMask(controller) == 3);
    }
    std::puts("privacy_resume_ack accepted_after_deadline=1 stop_after_commit=1 throwing_handler=1");
}
}

int main(int argc, char** argv) {
#ifdef _MSC_VER
    _set_error_mode(_OUT_TO_STDERR);
    _set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
#ifdef _DEBUG
    _CrtSetReportMode(_CRT_ASSERT, _CRTDBG_MODE_FILE);
    _CrtSetReportFile(_CRT_ASSERT, _CRTDBG_FILE_STDERR);
#endif
#endif
    if (argc == 2 && std::string_view(argv[1]) == "--privacy-async") {
        privacyCommandsDoNotWaitOnSink();
        privacyAsyncAdmissionAndClose();
        privacyAsyncStopAndFatalClose();
        return 0;
    }
    if (argc == 2 && std::string_view(argv[1]) == "--privacy-fifo") {
        privacyPauseKeepsQueuedAndExtractedAudioSuppressed();
        return 0;
    }
    if (argc == 2 && std::string_view(argv[1]) == "--privacy-prefetch") {
        privacyPauseKeepsPrefetchedPacketsSuppressed();
        return 0;
    }
    if (argc == 2 && std::string_view(argv[1]) == "--privacy-unread") {
        privacyPauseKeepsUnreadPacketsSuppressed();
        privacyPauseKeepsUnreadPacketsSuppressed(1200);
        privacyPauseKeepsUnreadPacketsSuppressed(1440, true);
        privacyPauseKeepsUnreadPacketsSuppressed(5113, false, true);
        return 0;
    }
    if (argc == 2 && std::string_view(argv[1]) == "--privacy-resume-clock") {
        privacyPauseKeepsUnreadPacketsSuppressed(5113, false, true);
        privacyResumeClockGuards();
        privacyResumeFenceIntegerEdges();
        privacyResumeLateClock();
        privacyResumeCommittedAck();
        return 0;
    }
    if (argc == 3 && std::string_view(argv[1]) == "--interrupt-start-pending") interruptBeforeAcceptance(argv[2], false);
    if (argc == 3 && std::string_view(argv[1]) == "--interrupt-start-cancelled") interruptBeforeAcceptance(argv[2], true);
    privacyCommandsDoNotWaitOnSink();
    privacyAsyncAdmissionAndClose();
    privacyAsyncStopAndFatalClose();
    privacyPauseKeepsQueuedAndExtractedAudioSuppressed();
    privacyPauseKeepsPrefetchedPacketsSuppressed();
    privacyPauseKeepsUnreadPacketsSuppressed();
    privacyPauseKeepsUnreadPacketsSuppressed(1200);
    privacyPauseKeepsUnreadPacketsSuppressed(1440, true);
    privacyPauseKeepsUnreadPacketsSuppressed(5113, false, true);
    privacyResumeClockGuards();
    privacyResumeFenceIntegerEdges();
    privacyResumeLateClock();
    privacyResumeCommittedAck();
    interruptedStartRecovery(argv[0]);
    finalAutomaticStartGate();
    oldDecisionCannotOpenNewSession();
    eosAllocationFailureDoesNotHang();
    using namespace graf::windows;
#ifdef _WIN32
    // Exercise the exact IMMDevice GetId -> enumeration -> GetDevice conversion
    // helpers. Synthetic Unicode includes both BMP and surrogate-pair characters.
    const std::wstring wideEndpoint = L"{0.0.1.00000000}.{00000000-0000-0000-0000-000000000001}-\u041c\u0438\u043a-\u97f3-\U0001F3A4";
    const std::string utf8Endpoint = u8"{0.0.1.00000000}.{00000000-0000-0000-0000-000000000001}-\u041c\u0438\u043a-\u97f3-\U0001F3A4";
    assert(CaptureSessionTestPeer::wideId(utf8Endpoint) == wideEndpoint);
    assert(CaptureSessionTestPeer::narrowId(wideEndpoint.c_str()) == utf8Endpoint);
    assert(CaptureSessionTestPeer::wideId("X") == L"X");
    assert(CaptureSessionTestPeer::narrowId(L"X") == "X");
    assert(CaptureSessionTestPeer::wideId({}).empty());
    assert(CaptureSessionTestPeer::narrowId(nullptr).empty());
    assert(CaptureSessionTestPeer::narrowId(L"").empty());
    assert(CaptureSessionTestPeer::wideId(std::string("a\0b", 3)).empty());
    assert(CaptureSessionTestPeer::wideId("\xC0\xAF").empty());
    assert(CaptureSessionTestPeer::wideId("\xE2\x82").empty());
    const std::wstring invalidUtf16(1, static_cast<wchar_t>(0xD800));
    assert(CaptureSessionTestPeer::narrowId(invalidUtf16.c_str()).empty());

    // Optional read-only VM check: no audio activation/capture and no device IDs
    // or names in output. Zero installed endpoints is valid on CI.
    unsigned roundtrips = 0;
    const auto com = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    if (SUCCEEDED(com)) {
        {
            Microsoft::WRL::ComPtr<IMMDeviceEnumerator> enumerator;
            Microsoft::WRL::ComPtr<IMMDeviceCollection> endpoints;
            if (SUCCEEDED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                    IID_PPV_ARGS(&enumerator))) &&
                SUCCEEDED(enumerator->EnumAudioEndpoints(eAll, DEVICE_STATE_ACTIVE, &endpoints))) {
                UINT count = 0;
                assert(SUCCEEDED(endpoints->GetCount(&count)));
                for (UINT index = 0; index < count; ++index) {
                    Microsoft::WRL::ComPtr<IMMDevice> endpoint, resolved;
                    if (FAILED(endpoints->Item(index, &endpoint))) continue;
                    LPWSTR raw = nullptr;
                    if (FAILED(endpoint->GetId(&raw)) || raw == nullptr) continue;
                    const auto roundtrip = CaptureSessionTestPeer::wideId(CaptureSessionTestPeer::narrowId(raw));
                    assert(roundtrip == raw);
                    CoTaskMemFree(raw);
                    assert(SUCCEEDED(enumerator->GetDevice(roundtrip.c_str(), &resolved)));
                    ++roundtrips;
                }
            }
        }
        CoUninitialize();
    }
    std::printf("Native endpoint ID roundtrips: %u (no capture)\n", roundtrips);
#endif
    ClockMapper mapper;
    // A discontinuous startup packet is not a usable clock origin. The next
    // clean packet may have unrelated positions; only it starts the segment.
    ClockMapper startupClock;
    const auto discarded = startupClock.observe({900'000, 8'000, 48'000, ClockObservation::dataDiscontinuity, 480});
    assert(!discarded.valid && discarded.discardStartup && discarded.fault == ClockFault::none);
    assert(startupClock.healthy());
    assert(startupClock.observe({100'000, 10, 48'000, 0, 480}).valid);
    assert(mapper.observe({0, 0, 48'000, 0, 480}).valid);
    assert(mapper.observe({100'000, 480, 48'000, 0, 480}).valid);
    assert(mapper.observe({90'000, 960, 48'000, 0, 480}).fault == ClockFault::nonMonotonic);
    ClockMapper longRun;
    assert(longRun.observe({300'000'000'000'001ULL, 1'440'000'000'000ULL, 48'000, 0, 480}).valid);
    assert(longRun.observe({300'000'000'100'001ULL, 1'440'000'000'480ULL, 48'000, 0, 480}).valid);
    // IAudioCaptureClient::GetBuffer has already converted QPC to 100 ns,
    // including on the observed 24 MHz ARM64 host. Never scale it again.
    ClockMapper wasapi;
    ClockObservation packet;
    packet.qpc100ns = 1'000'000'000;
    packet.deviceFrames = 240;
    packet.frameCount = 480;
    assert(wasapi.observe(packet).valid);
    packet.qpc100ns += 100'000;
    packet.deviceFrames += 480;
    const auto nextPacket = wasapi.observe(packet);
    assert(nextPacket.valid && nextPacket.driftPpm == 0 && nextPacket.qpc100ns == 1'000'100'000);
    packet.flags = ClockObservation::timestampError;
    assert(!wasapi.observe(packet).valid && !wasapi.healthy());
    wasapi.reset(2);
    packet.flags = 0;
    assert(wasapi.observe(packet).valid);
    ClockMapper missingTimestamp;
    packet.flags = ClockObservation::timestampError;
    assert(!missingTimestamp.observe(packet).valid);

    // Every first/next flag combination uses the same production decision.
    for (std::uint32_t flags = 0; flags <= 8; ++flags) {
        ClockMapper first;
        const auto observation = first.observe({100'000, 10, 48'000, flags, 480});
        assert(observation.valid == (flags == 0 || flags == ClockObservation::silent));
        assert(observation.discardStartup == (flags == ClockObservation::dataDiscontinuity));
        const auto fault = flags == 8 ? ClockFault::invalidPacket :
            (flags & ClockObservation::timestampError) ? ClockFault::timestampError :
            flags == 3 ? ClockFault::discontinuity : ClockFault::none;
        assert(observation.fault == fault);
        for (const auto initial : {0U, ClockObservation::dataDiscontinuity, ClockObservation::silent}) {
            ClockMapper next;
            (void)next.observe({100'000, 10, 48'000, initial, 480});
            const auto second = next.observe({200'000, 490, 48'000, flags, 480});
            assert(!second.discardStartup);
            assert(second.valid == (flags == 0 || flags == ClockObservation::silent));
            if (!second.valid) {
                assert(!next.healthy());
                assert(next.observe({300'000, 970, 48'000, 0, 480}).fault == second.fault);
            }
        }
    }
    for (const auto count : {0U, 4'801U}) {
        ClockMapper invalid;
        const auto result = invalid.observe({100'000, 10, 48'000, ClockObservation::dataDiscontinuity, count});
        assert(!result.discardStartup && result.fault == ClockFault::invalidPacket);
    }
    for (const auto rate : {7'999U, 192'001U}) {
        ClockMapper invalid;
        assert(invalid.observe({100'000, 10, rate, 1, 480}).fault == ClockFault::invalidPacket);
    }
    ClockMapper changedRate;
    assert(changedRate.observe({100'000, 10, 48'000, 1, 480}).discardStartup);
    assert(changedRate.observe({200'000, 490, 44'100, 0, 441}).fault == ClockFault::invalidPacket);
    ClockMapper mismatch, drift;
    assert(mismatch.observe({100'000, 0, 48'000, 0, 482}).valid);
    assert(mismatch.observe({201'522, 448, 48'000, 0, 487}).fault == ClockFault::sampleCountMismatch);
    assert(drift.observe({100'000, 0, 48'000, 0, 480}).valid);
    assert(drift.observe({250'000, 480, 48'000, 0, 480}).fault == ClockFault::clockDrift);

    // Bounded packet timestamp jitter must not accumulate into a false clock
    // fault when every observation remains within the original QPC envelope.
    ClockMapper jitter;
    for (std::uint64_t packetIndex = 0; packetIndex < 65; ++packetIndex) {
        const auto jitter100ns = packetIndex % 2 == 0 ? -4'000LL : 4'000LL;
        const auto qpc = static_cast<std::uint64_t>(1'000'000'000LL +
            static_cast<std::int64_t>(packetIndex * 100'000) + jitter100ns);
        assert(jitter.observe({qpc, packetIndex * 480, 48'000, 0, 480}).valid);
    }

    // A single 2.5 ms timestamp step is rejected even when the next packet's
    // timestamp returns to the prior trajectory; the first fault is sticky.
    ClockMapper timestampStep;
    for (std::uint64_t packetIndex = 0; packetIndex <= 10; ++packetIndex) {
        const auto step100ns = packetIndex == 10 ? 25'000ULL : 0ULL;
        const auto observation = timestampStep.observe({
            1'000'000'000 + packetIndex * 100'000 + step100ns,
            packetIndex * 480, 48'000, 0, 480});
        if (packetIndex < 10) assert(observation.valid);
        else assert(!observation.valid && observation.fault == ClockFault::clockDrift);
    }
    const auto recoveredTimestamp = timestampStep.observe({1'001'100'000, 5'280, 48'000, 0, 480});
    assert(!recoveredTimestamp.valid && recoveredTimestamp.fault == ClockFault::clockDrift);

    // Pin the current drift boundary at 63 packet intervals: 1.08 ms remains
    // inside the fixed uncertainty, while 1.09 ms is outside it.
    for (const auto [extraQpc100ns, expectedFault] : {
             std::pair<std::uint64_t, ClockFault>{10'800, ClockFault::none},
             {10'900, ClockFault::clockDrift}}) {
        ClockMapper boundary;
        assert(boundary.observe({1'000'000'000, 0, 48'000, 0, 480}).valid);
        for (std::uint64_t packetIndex = 1; packetIndex < 63; ++packetIndex) {
            assert(boundary.observe({1'000'000'000 + packetIndex * 100'000,
                packetIndex * 480, 48'000, 0, 480}).valid);
        }
        const auto edge = boundary.observe({1'000'000'000 + 63 * 100'000 + extraQpc100ns,
            63 * 480, 48'000, 0, 480});
        assert(edge.valid == (expectedFault == ClockFault::none));
        assert(edge.fault == expectedFault);
    }

    // Run the actual packet consumer inside the real worker thread. An invalid
    // data pointer proves startup audio is never read; the release callback sees
    // the full count, and failures cannot claim discarded or recorded frames.
    for (const bool render : {false, true}) for (const bool releaseSucceeds : {false, true}) {
        WasapiCaptureWorker worker({"synthetic", "Synthetic", render ? WasapiDataFlow::render : WasapiDataFlow::capture,
                                    44'100, 1, true, true, 1}, render);
        std::atomic_bool consumed{false};
        AudioBatch output;
        int releases = 0, callbacks = 0;
        CaptureSessionTestPeer::device(worker, [&](const auto& running, auto&, const auto&) {
            ClockMapper clock;
            AudioNormalizer normalizer;
            const auto release = [&](std::uint32_t frames) {
                assert(frames == 441);
                ++releases;
                return CaptureReleaseResult{releaseSucceeds, releaseSucceeds ? 0 : -1};
            };
            assert(CaptureSessionTestPeer::packet(worker, clock, normalizer,
                {900'000, 8'000, 44'100, 1, 441}, reinterpret_cast<const void*>(1), release) == releaseSucceeds);
            assert(!worker.ready() && callbacks == 0 && normalizer.healthy());
            assert(worker.clockDiagnostics().startupDiscardedFrames == (releaseSucceeds ? 441U : 0U));
            const std::vector<float> samples(441, 0.25F);
            assert(CaptureSessionTestPeer::packet(worker, clock, normalizer,
                {100'000, 10, 44'100, 0, 441}, samples.data(), release) == releaseSucceeds);
            if (releaseSucceeds) {
                AudioNormalizer baseline;
                AudioBatch expected, input;
                input.sampleRate = 44'100; input.channels = 1;
                input.clockDomain = input.routeGeneration = 1; input.samples = samples;
                assert(baseline.normalize(std::move(input), 100'000, expected));
                assert(callbacks == 1 && worker.ready());
                assert(output.samples == expected.samples && output.ptsFrames == expected.ptsFrames);
                assert(output.normalizedFrameOffset == 0);
                assert(output.source == (render ? AudioSource::systemRender : AudioSource::microphone));
            }
            consumed.store(true);
            while (running.load()) std::this_thread::yield();
        });
        assert(worker.start([&](AudioBatch batch) { ++callbacks; output = std::move(batch); return true; }) == CaptureWorkerError::none);
        waitUntil([&] { return consumed.load(); });
        assert(worker.ready() == releaseSucceeds && releases == 2);
        assert(worker.lastError() == (releaseSucceeds ? CaptureWorkerError::none : CaptureWorkerError::releaseFailed));
        const auto diagnostics = worker.clockDiagnostics();
        assert(diagnostics.traceCount > 0 && diagnostics.lastTrace.frameCount == 441);
        assert(diagnostics.lastTrace.stage == (releaseSucceeds ? CaptureStage::callback : CaptureStage::releaseBuffer));
        worker.stop();
        waitUntil([&] { return worker.finished(); });
        assert(!worker.ready() && worker.clockDiagnostics().fault == ClockFault::none);
    }

    // Allocation failure must release before native Stop, without reading the
    // packet or advancing normalization/callbacks. Run both native source roles.
    for (const bool render : {false, true}) for (const bool releaseSucceeds : {false, true}) {
        WasapiCaptureWorker worker({"allocation", "Synthetic",
            render ? WasapiDataFlow::render : WasapiDataFlow::capture, 48'000, 1, true, true, 1}, render);
        AudioNormalizer normalizer;
        int releases = 0, callbacks = 0;
        bool stopped = false, rejected = false;
        CaptureSessionTestPeer::device(worker, [&](const auto&, auto&, const auto&) {
            ClockMapper clock;
            const std::function<CaptureReleaseResult(std::uint32_t)> release = [&](std::uint32_t frames) {
                assert(frames == 480 && !stopped);
                ++releases;
                return CaptureReleaseResult{releaseSucceeds, releaseSucceeds ? 0 : -2147024882};
            };
            failSampleAllocation = true;
            rejected = !CaptureSessionTestPeer::packet(worker, clock, normalizer,
                {100'000, 0, 48'000, 0, 480}, reinterpret_cast<const void*>(1), release);
            assert(!failSampleAllocation && releases == 1);
            const auto trace = worker.clockDiagnostics();
            assert(trace.traceCount == 1 && trace.lastTrace.stage == CaptureStage::releaseBuffer);
            assert(trace.lastTrace.frameCount == 480 && trace.lastTrace.released == releaseSucceeds);
            assert(trace.lastTrace.hresult == (releaseSucceeds ? 0 : -2147024882));
            CaptureSessionTestPeer::nativeStop(worker, 0);
            stopped = true;
        });
        assert(worker.start([&](AudioBatch) { ++callbacks; return true; }) == CaptureWorkerError::none);
        waitUntil([&] { return worker.finished(); });
        assert(releases == 1 && stopped && rejected && callbacks == 0 && !worker.ready());
        assert(worker.lastError() == (releaseSucceeds ? CaptureWorkerError::normalizationFailed :
            CaptureWorkerError::releaseFailed));
        const auto trace = worker.clockDiagnostics();
        assert(trace.traceCount == 2 && trace.lastTrace.stage == CaptureStage::stop && trace.lastTrace.hresult == 0);
        AudioBatch input, output;
        input.sampleRate = 48'000; input.channels = 1;
        input.routeGeneration = input.clockDomain = 1;
        input.samples.assign(480, 0.0F);
        assert(normalizer.normalize(std::move(input), 100'000, output));
        assert(output.normalizedFrameOffset == 0 && output.samples.size() == 480);
    }

    // AUDCLNT_BUFFERFLAGS_SILENT is a valid packet with no data pointer. The
    // worker must release it and deliver explicit zero samples, never read a
    // fabricated pointer or treat the packet as a missing source.
    {
        WasapiCaptureWorker worker({"silent", "Silent", WasapiDataFlow::capture,
                                    48'000, 1, true, true, 1}, false);
        std::atomic_bool consumed{false};
        AudioBatch output;
        CaptureSessionTestPeer::device(worker, [&](const auto& running, auto&, const auto&) {
            ClockMapper clock;
            AudioNormalizer normalizer;
            std::uint32_t releasedFrames = 0;
            const auto release = [&](std::uint32_t frames) {
                releasedFrames = frames;
                return CaptureReleaseResult{true, 0};
            };
            assert(CaptureSessionTestPeer::packet(worker, clock, normalizer,
                {100'000, 10, 48'000, ClockObservation::silent, 480}, nullptr, release));
            assert(releasedFrames == 480);
            consumed.store(true);
            while (running.load()) std::this_thread::yield();
        });
        assert(worker.start([&](AudioBatch batch) { output = std::move(batch); return true; }) == CaptureWorkerError::none);
        waitUntil([&] { return consumed.load(); });
        assert(worker.lastError() == CaptureWorkerError::none && worker.ready());
        assert(output.samples.size() == 480);
        assert(std::all_of(output.samples.begin(), output.samples.end(), [](float value) { return value == 0.0F; }));
        worker.stop();
        waitUntil([&] { return worker.finished(); });
    }

    // Only exact native clock measurements may publish audio. Positive S_FALSE
    // still releases the acquired packet once and fails before touching audio.
    for (const std::int32_t result : {1, -1}) {
        WasapiCaptureWorker worker({"clock-result", "Synthetic", WasapiDataFlow::capture,
                                    48'000, 1, true, true, 1}, false);
        int released = 0, callbacks = 0;
        CaptureSessionTestPeer::device(worker, [&](const auto&, auto&, const auto&) {
            ClockMapper clock;
            AudioNormalizer normalizer;
            assert(!CaptureSessionTestPeer::packet(worker, clock, normalizer,
                {100'000, 0, 48'000, 0, 480, 1'000, 384'000, result},
                reinterpret_cast<const void*>(1), [&](std::uint32_t frames) {
                    assert(frames == 480);
                    ++released;
                    return CaptureReleaseResult{true, 0};
                }));
        });
        assert(worker.start([&](AudioBatch) { ++callbacks; return true; }) == CaptureWorkerError::none);
        waitUntil([&] { return worker.finished(); });
        assert(released == 1 && callbacks == 0 && !worker.ready());
        assert(worker.lastError() == CaptureWorkerError::audioClockFailed);
    }

    // Trace storage wraps at 64 metadata events, sequence preserves evidence of
    // overwritten events, and a new worker attempt resets both size and sequence.
    {
        WasapiCaptureWorker worker({"trace", "Synthetic", WasapiDataFlow::capture,
                                    48'000, 1, true, true, 1}, false);
        for (const int packets : {40, 1}) {
            CaptureSessionTestPeer::device(worker, [&](const auto&, auto&, const auto&) {
                ClockMapper clock;
                AudioNormalizer normalizer;
                for (int i = 0; i < packets; ++i) {
                    assert(CaptureSessionTestPeer::packet(worker, clock, normalizer,
                        {100'000ULL + i * 100'000ULL, i * 480ULL, 48'000,
                         ClockObservation::silent, 480, 8'000, 384'000}, nullptr,
                        [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }));
                }
            });
            assert(worker.start([](AudioBatch) { return true; }) == CaptureWorkerError::none);
            waitUntil([&] { return worker.finished(); });
            const auto trace = worker.clockDiagnostics();
            assert(trace.traceCount == static_cast<std::uint32_t>(std::min(64, packets * 3)));
            assert(trace.lastTrace.sequence == static_cast<std::uint64_t>(packets * 3));
            assert(trace.lastTrace.stage == CaptureStage::callback);
        }
    }

    // Completion is published only after cleanup, including exceptions. A new
    // attempt must not expose the preceding attempt's completion timestamp.
    {
        WasapiCaptureWorker worker({"completion", "Synthetic", WasapiDataFlow::capture,
                                    48'000, 1, true, true, 1}, false);
        assert(worker.finishedAt() == std::chrono::steady_clock::time_point{});
        auto previousCompletion = worker.finishedAt();
        for (const bool throws : {false, true}) {
            std::atomic_bool entered{false}, release{false};
            CaptureSessionTestPeer::device(worker, [&](const auto&, auto&, const auto&) {
                entered.store(true);
                waitUntil([&] { return release.load(); });
                if (throws) throw std::runtime_error("synthetic cleanup failure");
            });
            const auto beforeStart = std::chrono::steady_clock::now();
            assert(worker.start([](AudioBatch) { return true; }) == CaptureWorkerError::none);
            waitUntil([&] { return entered.load(); });
            worker.stop();
            assert(!worker.finished());
            assert(worker.finishedAt() == std::chrono::steady_clock::time_point{});
            const auto beforeRelease = std::chrono::steady_clock::now();
            release.store(true);
            waitUntil([&] { return worker.finished(); });
            const auto completed = worker.finishedAt();
            assert(completed >= beforeStart && completed >= beforeRelease && completed >= previousCompletion);
            assert(completed <= std::chrono::steady_clock::now());
            assert(worker.lastError() == (throws ? CaptureWorkerError::initializationFailed : CaptureWorkerError::none));
            previousCompletion = completed;
        }
    }

    // Native Stop results use HRESULT success semantics (including S_FALSE),
    // retain the exact result and cannot replace an earlier capture fault.
    for (const std::int32_t stopResult : {0, 1, -2147467259}) {
        for (const bool priorFault : {false, true}) {
            WasapiCaptureWorker worker({"native-stop", "Synthetic", WasapiDataFlow::capture,
                                        48'000, 1, true, true, 1}, false);
            CaptureSessionTestPeer::device(worker, [&](const auto&, auto&, const auto&) {
                if (priorFault) {
                    ClockMapper clock;
                    AudioNormalizer normalizer;
                    assert(!CaptureSessionTestPeer::packet(worker, clock, normalizer,
                        {100'000, 0, 48'000, 0, 0, 8'000, 384'000}, nullptr,
                        [](std::uint32_t frames) { assert(frames == 0); return CaptureReleaseResult{true, 0}; }));
                }
                CaptureSessionTestPeer::nativeStop(worker, stopResult);
            });
            assert(worker.start([](AudioBatch) { assert(false); return false; }) == CaptureWorkerError::none);
            waitUntil([&] { return worker.finished(); });
            assert(worker.lastError() == (priorFault ? CaptureWorkerError::clockDiscontinuity :
                stopResult < 0 ? CaptureWorkerError::stopFailed : CaptureWorkerError::none));
            const auto diagnostics = worker.clockDiagnostics();
            assert(diagnostics.lastTrace.stage == CaptureStage::stop);
            assert(diagnostics.lastTrace.hresult == stopResult);
            assert(diagnostics.lastTrace.frameCount == 0 && diagnostics.lastTrace.qpcPosition == 0);
        }
    }

    // A readiness block is an accepted state transition, not permission to launch.
    {
        unsigned batches = 0, finalizations = 0;
        WindowsCaptureSessionController denied("hardware-readiness-denied", [&](AudioBatch) {
            ++batches; return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            ++finalizations; return CaptureFinalization{false, reason};
        });
        const auto blocked = denied.record(ReadinessInputs{});
        assert(blocked.accepted() && blocked.state == SessionState::blocked &&
            blocked.reason == ReasonCode::microphonePermissionDenied);
        assert(!denied.indicator().snapshot().visible && batches == 0 && finalizations == 0);
        assert(!denied.record(ReadinessInputs{}).accepted());
    }
    // Regression: real worker error must not skip the finalizer, including startup.
    ReadinessInputs ready;
    ready.microphonePermissionGranted = true;
    ready.microphoneEndpointReady = ready.renderEndpointReady = true;
    ready.formatNormalizationReady = ready.aecReady = ready.storageWritable = ready.aacEncoderReady = true;
    // Each native source reports its Stop result before the completion fence.
    // A finalizer attempting to return success must not erase a Stop failure.
    for (const bool failRender : {false, true}) for (const std::int32_t stopResult : {0, 1, -2147467259}) {
        int finalized = 0;
        WindowsCaptureSessionController controller("native-stop-result", [](AudioBatch) { return ReasonCode::none; },
            [&](ReasonCode reason, RecordingStopReason) {
                ++finalized;
                assert(reason == (stopResult < 0 ? ReasonCode::finalizationFailed : ReasonCode::none));
                return CaptureFinalization{true, ReasonCode::none};
            });
        const auto run = [&](bool render, const auto& running, auto& sourceReady) {
            sourceReady.store(true);
            waitUntil([&] { return !running.load(); });
            CaptureSessionTestPeer::nativeStop(controller, render, render == failRender ? stopResult : 0);
        };
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto& sourceReady, const auto&) { run(true, running, sourceReady); },
            [&](const auto& running, auto& sourceReady, const auto&) { run(false, running, sourceReady); });
        assert(controller.record(ready).state == SessionState::starting);
        waitUntil([&] { return controller.pollHealth().state == SessionState::recording; });
        (void)controller.stop();
        const auto expectedState = stopResult < 0 ? SessionState::failed : SessionState::savedLocal;
        waitUntil([&] { return controller.pollHealth().state == expectedState; });
        assert(finalized == 1);
        assert(controller.finalization().reason == (stopResult < 0 ? ReasonCode::finalizationFailed : ReasonCode::none));
        assert(controller.stop().status == TransitionStatus::idempotent && finalized == 1);
    }
    int startupFinalizations = 0;
    WindowsCaptureSessionController startup("startup-failure", [](AudioBatch) { return ReasonCode::none; },
        [&](ReasonCode reason, RecordingStopReason) {
            ++startupFinalizations;
            // Пустой идентификатор устройства — это недоступное устройство, и
            // причина называется по источнику: первым стартует системный звук.
            // Раньше любая ошибка старта сводилась к «устройство отключилось»,
            // и человек читал неверное объяснение.
            assert(reason == ReasonCode::renderEndpointUnavailable);
            return CaptureFinalization{false, reason};
        });
    startup.setEndpoints({}, {});
    const auto startupFailure = startup.record(ready);
    assert(startupFailure.state == SessionState::stopping || startupFailure.state == SessionState::failed);
    waitUntil([&] { return startup.pollHealth().state == SessionState::failed; });
    assert(startup.stop().status == TransitionStatus::idempotent && startupFinalizations == 1);

    // Discard alone never signals ready: with no usable data the original
    // deadline still wins. A following fault also survives terminal snapshotting.
    for (const bool clockFailure : {false, true}) {
        std::atomic<int> discardedSources{0};
        std::atomic_bool fail{false};
        std::atomic<int> delivered{0};
        int finalized = 0;
        WindowsCaptureSessionController controller("discard-startup", [&](AudioBatch) {
            ++delivered;
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == (clockFailure ? ReasonCode::clockDiscontinuity : ReasonCode::renderEndpointUnavailable));
            ++finalized;
            return CaptureFinalization{false, reason};
        });
        const auto run = [&](bool render, const auto& running) {
            ClockMapper mapper;
            AudioNormalizer normalizer;
            assert(CaptureSessionTestPeer::packet(controller, render, mapper, normalizer, {100'000, 0, 48'000, 1, 480}));
            ++discardedSources;
            while (running.load()) {
                if (!render && fail.load()) {
                    assert(!CaptureSessionTestPeer::packet(controller, render, mapper, normalizer, {200'000, 480, 48'000, 1, 480}));
                    return;
                }
                std::this_thread::yield();
            }
        };
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto&, const auto&) { run(true, running); },
            [&](const auto& running, auto&, const auto&) { run(false, running); });
        assert(controller.record(ready).state == SessionState::starting);
        waitUntil([&] { return discardedSources.load() == 2; });
        assert(controller.pollHealth().state == SessionState::starting);
        assert(controller.indicator().snapshot().visible && controller.indicator().snapshot().stopAvailable);
        if (clockFailure) {
            fail.store(true);
            waitUntil([&] { return CaptureSessionTestPeer::microphoneFinished(controller); });
        } else {
            CaptureSessionTestPeer::expireStartup(controller);
        }
        const auto stopping = controller.pollHealth();
        assert(stopping.state == SessionState::stopping || stopping.state == SessionState::failed);
        assert(CaptureSessionTestPeer::stopped(controller));
        assert(delivered.load() == 0);
        waitUntil([&] { return controller.pollHealth().state == SessionState::failed; });
        const auto terminal = controller.pollHealth();
        assert(terminal.state == SessionState::failed && finalized == 1);
        assert(controller.finalization().reason ==
               (clockFailure ? ReasonCode::clockDiscontinuity : ReasonCode::renderEndpointUnavailable));
        const auto render = controller.clockDiagnostics(AudioSource::systemRender);
        const auto microphone = controller.clockDiagnostics(AudioSource::microphone);
        assert(render.startupDiscardedFrames == 480 && microphone.startupDiscardedFrames == 480);
        assert(render.fault == ClockFault::none);
        assert(microphone.fault == (clockFailure ? ClockFault::discontinuity : ClockFault::none));
        assert(!controller.indicator().snapshot().visible);
        assert(controller.pollHealth().status == TransitionStatus::idempotent && finalized == 1);
        assert(controller.clockDiagnostics(AudioSource::microphone).fault == microphone.fault);
    }

    // Asynchronous two-endpoint startup, cancellation/deadline, and real worker
    // cleanup fences. The UI thread keeps ownership of the lease and finalizer.
    for (const int scenario : {0, 1, 2}) { // success, Stop during startup, deadline
        DeviceStage render, microphone;
        std::atomic<int> delivered{0};
        int finalized = 0;
        const auto uiThread = std::this_thread::get_id();
        WindowsCaptureSessionController* current = nullptr;
        WindowsCaptureSessionController controller("async-start", [&](AudioBatch) {
            ++delivered;
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(std::this_thread::get_id() == uiThread);
            assert(CaptureSessionTestPeer::finished(*current));
            assert(current->indicator().snapshot().visible);
            assert(current->stop().status == TransitionStatus::idempotent);
            WindowsDesktopSession competing("during-finalizer");
            assert(!competing.beginReadinessCheck().accepted());
            ++finalized;
            assert(reason == (scenario == 2 ? ReasonCode::microphoneEndpointUnavailable : ReasonCode::none));
            return CaptureFinalization{scenario != 1, reason};
        });
        current = &controller;
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto& deviceReady, const auto& callback) { render.run(running, deviceReady, callback); },
            [&](const auto& running, auto& deviceReady, const auto& callback) { microphone.run(running, deviceReady, callback); });
        const auto beforeStart = std::chrono::steady_clock::now();
        assert(controller.record(ready).state == SessionState::starting);
        assert(std::chrono::steady_clock::now() - beforeStart < std::chrono::milliseconds(500));
        waitUntil([&] { return render.entered.load() && microphone.entered.load(); });
        assert(controller.indicator().snapshot().visible && controller.indicator().snapshot().stopAvailable);
        assert(controller.record(ready).status == TransitionStatus::rejected);
        render.allowStartup.store(true);
        waitUntil([&] { return render.callbacks.load() > 2; });
        assert(delivered.load() == 0); // First endpoint cannot feed the timeline alone.
        assert(controller.pollHealth().state == SessionState::starting);
        if (scenario == 0) {
            microphone.allowStartup.store(true);
            waitUntil([&] { return microphone.initialized.load(); });
            assert(delivered.load() == 0); // Workers cannot publish UI state or open the sink.
            assert(controller.pollHealth().state == SessionState::recording);
            waitUntil([&] { return delivered.load() > 0; });
        }
        const auto beforeStop = std::chrono::steady_clock::now();
        if (scenario == 2) {
            CaptureSessionTestPeer::expireStartup(controller);
            assert(controller.pollHealth().state == SessionState::stopping);
            assert(controller.pollHealth().state == SessionState::stopping && finalized == 0);
            assert(delivered.load() == 0);
        }
        const auto stopped = controller.stop();
        assert(stopped.status == (scenario == 2 ? TransitionStatus::idempotent : TransitionStatus::accepted));
        assert(std::chrono::steady_clock::now() - beforeStop < std::chrono::milliseconds(500));
        assert(controller.stop().status == TransitionStatus::idempotent);
        assert(controller.pollHealth().state == SessionState::stopping && finalized == 0);
        assert(controller.indicator().snapshot().visible);
        WindowsDesktopSession competing("during-cleanup");
        assert(!competing.beginReadinessCheck().accepted());
        microphone.allowStartup.store(true);
        waitUntil([&] { return render.cleaning.load() && microphone.cleaning.load(); });
        // Stop fences new callbacks, but batches accepted before that fence are
        // still drained in FIFO order. Stabilize the observation before
        // checking that a late callback did not add work.
        waitUntil([&] { return CaptureSessionTestPeer::dispatcherIdle(controller); });
        const int stoppedAt = delivered.load();
        assert(CaptureSessionTestPeer::push(controller));
        assert(delivered.load() == stoppedAt);
        render.allowCleanup.store(true);
        assert(controller.pollHealth().state == SessionState::stopping && finalized == 0);
        microphone.allowCleanup.store(true);
        const auto expectedState = scenario == 0 ? SessionState::savedLocal : SessionState::failed;
        waitUntil([&] { return controller.pollHealth().state == expectedState; });
        const auto terminal = controller.pollHealth();
        assert(terminal.state == expectedState);
        assert(CaptureSessionTestPeer::sourceEndMask(controller) == 3);
        if (scenario == 2) {
            assert(controller.finalization().reason == ReasonCode::microphoneEndpointUnavailable);
        }
        assert(!controller.indicator().snapshot().visible && finalized == 1);
        assert(controller.stop().status == TransitionStatus::idempotent);
        assert(controller.pollHealth().status == TransitionStatus::idempotent && finalized == 1);
        assert(competing.beginReadinessCheck().accepted());
    }

    // Either mandatory source failing ends the trusted segment immediately.
    {
        DeviceStage render, microphone;
        int finalized = 0;
        WindowsCaptureSessionController controller("degraded-microphone", [](AudioBatch) { return ReasonCode::none; },
            [&](ReasonCode reason, RecordingStopReason) {
                assert(reason == ReasonCode::microphoneEndpointUnavailable);
                ++finalized;
                return CaptureFinalization{false, reason, true};
            });
        render.allowStartup.store(true); microphone.allowStartup.store(true);
        render.allowCleanup.store(true); microphone.allowCleanup.store(true);
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto& deviceReady, const auto& callback) { render.run(running, deviceReady, callback); },
            [&](const auto& running, auto& deviceReady, const auto& callback) { microphone.run(running, deviceReady, callback); });
        assert(controller.record(ready).state == SessionState::starting);
        waitUntil([&] { return render.initialized.load() && microphone.initialized.load(); });
        assert(controller.pollHealth().state == SessionState::recording);
        CaptureSessionTestPeer::failMicrophoneWorker(controller);
        (void)controller.pollHealth();
        assert(CaptureSessionTestPeer::stopped(controller));
        assert(CaptureSessionTestPeer::push(controller));
        assert(controller.stop().status == TransitionStatus::idempotent);
        render.allowCleanup.store(true);
        waitUntil([&] { return controller.pollHealth().state == SessionState::failed; });
        assert(finalized == 1);
        assert(!controller.finalization().savedLocal && controller.finalization().trustedPrefixRetained);
        assert(controller.finalization().reason == ReasonCode::microphoneEndpointUnavailable);
        assert(controller.indicator().snapshot().statusText == "Запись завершилась с ошибкой");
    }

    // The microphone must never continue unpaired after the render source fails.
    {
        DeviceStage render, microphone;
        std::atomic<int> delivered{0};
        int finalized = 0;
        WindowsCaptureSessionController controller("degraded-render", [&](AudioBatch) {
            ++delivered;
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == ReasonCode::renderEndpointUnavailable);
            ++finalized;
            return CaptureFinalization{false, reason, true};
        });
        render.allowStartup.store(true); microphone.allowStartup.store(true);
        render.allowCleanup.store(true); microphone.allowCleanup.store(true);
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto& deviceReady, const auto& callback) { render.run(running, deviceReady, callback); },
            [&](const auto& running, auto& deviceReady, const auto& callback) { microphone.run(running, deviceReady, callback); });
        assert(controller.record(ready).state == SessionState::starting);
        waitUntil([&] { return render.initialized.load() && microphone.initialized.load(); });
        assert(controller.pollHealth().state == SessionState::recording);
        waitUntil([&] { return delivered.load() > 0; });
        CaptureSessionTestPeer::failRenderWorker(controller);
        (void)controller.pollHealth();
        assert(CaptureSessionTestPeer::stopped(controller));
        assert(controller.stop().status == TransitionStatus::idempotent);
        waitUntil([&] { return controller.pollHealth().state == SessionState::failed; });
        assert(finalized == 1);
        const auto stoppedAt = delivered.load();
        assert(CaptureSessionTestPeer::push(controller) && delivered.load() == stoppedAt);
        assert(!controller.finalization().savedLocal && controller.finalization().trustedPrefixRetained);
        assert(controller.finalization().reason == ReasonCode::renderEndpointUnavailable);
    }

    // A failed startup never opens the sink, even if the other source is live.
    {
        DeviceStage render;
        std::atomic_bool failMicrophone{false};
        std::atomic<int> delivered{0};
        int finalized = 0;
        WindowsCaptureSessionController controller("async-failure", [&](AudioBatch) {
            ++delivered;
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == ReasonCode::microphoneEndpointUnavailable);
            ++finalized;
            return CaptureFinalization{true, reason};
        });
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto& deviceReady, const auto& callback) { render.run(running, deviceReady, callback); },
            [&](const auto&, auto&, const auto&) {
                waitUntil([&] { return failMicrophone.load(); });
                throw std::runtime_error("synthetic device startup failure");
            });
        assert(controller.record(ready).state == SessionState::starting);
        waitUntil([&] { return render.entered.load(); });
        failMicrophone.store(true);
        waitUntil([&] { return CaptureSessionTestPeer::microphoneFinished(controller); });
        assert(controller.pollHealth().state == SessionState::stopping && finalized == 0);
        assert(controller.indicator().snapshot().state == SessionState::stopping);
        render.allowStartup.store(true);
        waitUntil([&] { return render.initialized.load(); });
        assert(controller.pollHealth().state == SessionState::stopping);
        assert(delivered.load() == 0);
        render.allowCleanup.store(true);
        assert(controller.stop().status == TransitionStatus::idempotent);
        waitUntil([&] { return controller.pollHealth().state == SessionState::failed; });
        assert(finalized == 1);
        assert(controller.finalization().reason == ReasonCode::microphoneEndpointUnavailable);
    }

    // Exactly 254 data slots and two reserved typed EOS slots; accepted data
    // drain FIFO before finalization. Overflow and sink failure cannot save as normal.
    for (const int failure : {0, 1, 2, 3}) { // none, overflow, rejected/throwing sink
        std::atomic_bool entered{false}, release{false};
        std::vector<std::int64_t> delivered;
        int finalized = 0;
        WindowsCaptureSessionController* current = nullptr;
        WindowsCaptureSessionController controller("bounded-dispatch", [&](AudioBatch batch) {
            entered.store(true);
            waitUntil([&] { return release.load(); });
            delivered.push_back(batch.ptsFrames);
            if (failure == 3) throw std::runtime_error("synthetic sink failure");
            return failure != 2 ? ReasonCode::none : ReasonCode::clockDiscontinuity;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(release.load());
            assert(CaptureSessionTestPeer::sourceEndMask(*current) == 3);
            assert(reason == (failure == 1 ? ReasonCode::queueOverflow :
                             failure == 2 ? ReasonCode::clockDiscontinuity :
                             failure == 3 ? ReasonCode::finalizationFailed : ReasonCode::none));
            ++finalized;
            return CaptureFinalization{true, ReasonCode::none};
        });
        current = &controller;
        CaptureSessionTestPeer::begin(controller);
        CaptureSessionTestPeer::startDispatcher(controller);
        assert(CaptureSessionTestPeer::enqueue(controller, 0));
        waitUntil([&] { return entered.load(); });
        for (int sequence = 1; sequence <= 254; ++sequence)
            assert(CaptureSessionTestPeer::enqueue(controller, sequence));
        assert(CaptureSessionTestPeer::pending(controller) == 254);
        if (failure == 1) assert(!CaptureSessionTestPeer::enqueue(controller, 255));
        const auto before = std::chrono::steady_clock::now();
        assert(controller.stop().state == SessionState::stopping);
        assert(std::chrono::steady_clock::now() - before < std::chrono::milliseconds(500));
        assert(CaptureSessionTestPeer::pending(controller) == 256);
        assert(CaptureSessionTestPeer::enqueue(controller, 256)); // late data discarded
        assert(CaptureSessionTestPeer::pending(controller) == 256);
        assert(controller.stop().status == TransitionStatus::idempotent && finalized == 0);
        release.store(true);
        const auto expected = failure == 0 ? SessionState::savedLocal : SessionState::failed;
        waitUntil([&] { return controller.pollHealth().state == expected; });
        assert(finalized == 1);
        assert(delivered.size() == (failure >= 2 ? 1U : 255U));
        for (std::size_t i = 0; i < delivered.size(); ++i) assert(delivered[i] == static_cast<std::int64_t>(i));
    }

    // Completion time, not UI polling cadence, decides whether drain expired.
    // Move only the deadline in these deterministic boundary cases; the existing
    // real five-second test below still checks the production duration.
    for (const bool abandoned : {false, true})
    for (const bool late : {true, false}) for (const bool priorFault : {false, true}) {
        std::atomic_bool entered{false}, release{false};
        int finalized = 0;
        WindowsCaptureSessionController* current = nullptr;
        const auto expectedReason = priorFault ? ReasonCode::clockDiscontinuity :
            late ? ReasonCode::finalizationFailed : ReasonCode::none;
        WindowsCaptureSessionController controller("drain-between-polls", [&](AudioBatch) {
            entered.store(true);
            waitUntil([&] { return release.load(); });
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == expectedReason);
            assert(CaptureSessionTestPeer::sourceEndMask(*current) == 3);
            ++finalized;
            return CaptureFinalization{true, ReasonCode::none, true, late};
        });
        current = &controller;
        CaptureSessionTestPeer::begin(controller);
        CaptureSessionTestPeer::startDispatcher(controller);
        assert(CaptureSessionTestPeer::enqueue(controller, 0));
        waitUntil([&] { return entered.load(); });
        if (priorFault) CaptureSessionTestPeer::latchFault(controller, ReasonCode::clockDiscontinuity);
        assert(controller.stop().state == SessionState::stopping);
        if (late) CaptureSessionTestPeer::drainDeadline(controller, std::chrono::steady_clock::now());
        release.store(true);
        // No health poll while the sink returns and both EOS cross the queue.
        waitUntil([&] { return CaptureSessionTestPeer::dispatcherFinished(controller); });
        if (!late) CaptureSessionTestPeer::drainDeadline(controller, std::chrono::steady_clock::now());
        if (abandoned) {
            assert(CaptureSessionTestPeer::abandon(controller) == expectedReason);
            assert(finalized == 0); // Abandonment must not call the UI finalizer.
            continue;
        }
        const auto terminal = controller.pollHealth();
        assert(terminal.state == (expectedReason == ReasonCode::none ? SessionState::savedLocal : SessionState::failed));
        assert(controller.finalization().reason == expectedReason && controller.finalization().trustedPrefixRetained);
        assert(!controller.finalization().shortRecordingDiscarded);
        assert(CaptureSessionTestPeer::firstFault(controller) ==
               (priorFault ? ReasonCode::clockDiscontinuity : ReasonCode::none));
        assert(controller.stop().status == TransitionStatus::idempotent);
        assert(controller.pollHealth().status == TransitionStatus::idempotent && finalized == 1);
    }

    // EOS and dispatcher completion must not wait for a UI health poll or for
    // device cleanup. Finalization still waits for both native completion fences.
    // A worker completing before the deadline cannot fail just because UI polls
    // later; either worker completing after it must fail even with an idle queue.
    for (const bool abandoned : {false, true}) for (const int lateSource : {-1, 0, 1}) {
        DeviceStage render, microphone;
        render.allowStartup.store(true); microphone.allowStartup.store(true);
        std::atomic<int> delivered{0};
        int finalized = 0;
        WindowsCaptureSessionController* current = nullptr;
        WindowsCaptureSessionController controller("worker-drain-between-polls", [&](AudioBatch) {
            ++delivered;
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == (lateSource < 0 ? ReasonCode::none : ReasonCode::finalizationFailed));
            assert(CaptureSessionTestPeer::finished(*current));
            assert(CaptureSessionTestPeer::sourceEndMask(*current) == 3);
            ++finalized;
            return CaptureFinalization{true, ReasonCode::none, true};
        });
        current = &controller;
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto& deviceReady, const auto& callback) { render.run(running, deviceReady, callback); },
            [&](const auto& running, auto& deviceReady, const auto& callback) { microphone.run(running, deviceReady, callback); });
        assert(controller.record(ready).state == SessionState::starting);
        waitUntil([&] { return render.initialized.load() && microphone.initialized.load(); });
        assert(controller.pollHealth().state == SessionState::recording);
        waitUntil([&] { return delivered.load() > 0; });
        assert(controller.stop().state == SessionState::stopping && finalized == 0);
        waitUntil([&] { return render.cleaning.load() && microphone.cleaning.load(); });
        // Neither worker has returned, yet all accepted data and EOS can drain.
        waitUntil([&] { return CaptureSessionTestPeer::dispatcherFinished(controller); });
        assert(CaptureSessionTestPeer::sourceEndMask(controller) == 3 && finalized == 0);
        assert(!CaptureSessionTestPeer::finished(controller));
        const auto beforeCleanup = delivered.load();
        if (lateSource >= 0) {
            auto& onTime = lateSource == 0 ? microphone : render;
            onTime.allowCleanup.store(true);
            waitUntil([&] { return lateSource == 0
                ? CaptureSessionTestPeer::microphoneFinished(controller)
                : CaptureSessionTestPeer::renderFinished(controller); });
            CaptureSessionTestPeer::drainDeadline(controller, std::chrono::steady_clock::now());
        }
        render.allowCleanup.store(true); microphone.allowCleanup.store(true);
        waitUntil([&] { return CaptureSessionTestPeer::finished(controller); });
        if (lateSource < 0)
            CaptureSessionTestPeer::drainDeadline(controller, std::chrono::steady_clock::now());
        if (abandoned) {
            assert(CaptureSessionTestPeer::abandon(controller) ==
                (lateSource < 0 ? ReasonCode::none : ReasonCode::finalizationFailed));
            assert(finalized == 0 && delivered.load() == beforeCleanup);
            continue;
        }
        const auto terminal = controller.pollHealth();
        assert(terminal.state == (lateSource < 0 ? SessionState::savedLocal : SessionState::failed));
        assert(controller.finalization().trustedPrefixRetained && finalized == 1);
        assert(delivered.load() == beforeCleanup);
        assert(controller.stop().status == TransitionStatus::idempotent);
        assert(controller.pollHealth().status == TransitionStatus::idempotent && finalized == 1);
    }

    // The direct adapter also records actual sink completion. Acquiring its
    // fence on a later poll must neither hide a late sink nor blame a late UI.
    for (const bool late : {true, false}) {
        std::atomic_bool entered{false}, release{false};
        int finalized = 0;
        WindowsCaptureSessionController controller("direct-drain-between-polls", [&](AudioBatch) {
            entered.store(true);
            waitUntil([&] { return release.load(); });
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(reason == (late ? ReasonCode::finalizationFailed : ReasonCode::none));
            ++finalized;
            return CaptureFinalization{true, ReasonCode::none, true};
        });
        CaptureSessionTestPeer::begin(controller);
        std::thread producer([&] { assert(CaptureSessionTestPeer::push(controller)); });
        waitUntil([&] { return entered.load(); });
        assert(controller.stop().state == SessionState::stopping && finalized == 0);
        if (late) CaptureSessionTestPeer::drainDeadline(controller, std::chrono::steady_clock::now());
        release.store(true);
        producer.join();
        if (!late) CaptureSessionTestPeer::drainDeadline(controller, std::chrono::steady_clock::now());
        assert(controller.pollHealth().state == (late ? SessionState::failed : SessionState::savedLocal));
        assert(controller.finalization().trustedPrefixRetained && finalized == 1);
        assert(controller.stop().status == TransitionStatus::idempotent);
        assert(controller.pollHealth().status == TransitionStatus::idempotent && finalized == 1);
    }

    // The timeout is visible while draining; the first fault survives EOS
    // and a later asynchronous result, which must never look like a save.
    {
        std::atomic_bool entered{false}, release{false};
        int polls = 0;
        bool complete = false;
        WindowsCaptureSessionController controller("drain-timeout-sticky", [&](AudioBatch) {
            entered.store(true);
            waitUntil([&] { return release.load(); });
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) -> std::optional<CaptureFinalization> {
            assert(reason == ReasonCode::aecUnavailable && release.load());
            ++polls;
            if (!complete) return std::nullopt;
            return CaptureFinalization{true, ReasonCode::clockDiscontinuity, true};
        });
        CaptureSessionTestPeer::begin(controller);
        CaptureSessionTestPeer::startDispatcher(controller);
        assert(CaptureSessionTestPeer::enqueue(controller, 0));
        waitUntil([&] { return entered.load(); });
        CaptureSessionTestPeer::latchFault(controller, ReasonCode::aecUnavailable);
        assert(controller.stop().state == SessionState::stopping);
        CaptureSessionTestPeer::drainDeadline(controller, std::chrono::steady_clock::now());
        assert(controller.pollHealth().reason == ReasonCode::finalizationFailed && polls == 0);
        assert(controller.waitingAfterDrainTimeout());
        release.store(true);
        waitUntil([&] { return CaptureSessionTestPeer::dispatcherFinished(controller); });
        assert(controller.pollHealth().state == SessionState::finalizing && polls == 1);
        assert(controller.waitingAfterDrainTimeout());
        assert(controller.pollHealth().reason == ReasonCode::finalizationFailed && polls == 2);
        complete = true;
        assert(controller.pollHealth().state == SessionState::failed && polls == 3);
        assert(controller.finalization().reason == ReasonCode::aecUnavailable);
        assert(!controller.waitingAfterDrainTimeout());
        assert(!controller.finalization().savedLocal && controller.finalization().trustedPrefixRetained);
        assert(controller.pollHealth().status == TransitionStatus::idempotent && polls == 3);
    }

    // Five seconds is a visible failure deadline, not permission to detach a
    // live sink or finalize over its memory. Exercise real monotonic elapsed time.
    {
        std::atomic_bool entered{false}, release{false};
        int finalized = 0;
        WindowsCaptureSessionController controller("drain-deadline", [&](AudioBatch) {
            entered.store(true);
            while (!release.load()) std::this_thread::yield();
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(release.load() && reason == ReasonCode::finalizationFailed);
            ++finalized;
            return CaptureFinalization{true, ReasonCode::none, true};
        });
        CaptureSessionTestPeer::begin(controller);
        CaptureSessionTestPeer::startDispatcher(controller);
        assert(CaptureSessionTestPeer::enqueue(controller, 0));
        waitUntil([&] { return entered.load(); });
        assert(controller.stop().state == SessionState::stopping);
        const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(5'050);
        while (std::chrono::steady_clock::now() < deadline) {
            assert(controller.pollHealth().state == SessionState::stopping && finalized == 0);
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        const auto before = std::chrono::steady_clock::now();
        const auto pending = controller.pollHealth();
        assert(std::chrono::steady_clock::now() - before < std::chrono::milliseconds(500));
        assert(pending.state == SessionState::stopping && pending.reason == ReasonCode::finalizationFailed);
        assert(controller.indicator().snapshot().visible);
        assert(controller.indicator().snapshot().reason == ReasonCode::finalizationFailed);
        assert(controller.finalization().reason == ReasonCode::finalizationFailed && finalized == 0);
        WindowsDesktopSession competing("drain-still-owns-lease");
        assert(!competing.beginReadinessCheck().accepted());
        assert(controller.stop().status == TransitionStatus::idempotent);
        release.store(true);
        waitUntil([&] { return controller.pollHealth().state == SessionState::failed; });
        assert(!controller.finalization().savedLocal && finalized == 1);
        assert(competing.beginReadinessCheck().accepted());
    }

    // Stop must not block on an already-entered writer callback either. The
    // completion fence holds finalization until that accepted batch returns.
    {
        DeviceStage render, microphone;
        render.allowStartup.store(true); microphone.allowStartup.store(true);
        render.allowCleanup.store(true); microphone.allowCleanup.store(true);
        std::atomic_bool sinkEntered{false}, releaseSink{false};
        int finalized = 0;
        WindowsCaptureSessionController controller("slow-sink", [&](AudioBatch) {
            sinkEntered.store(true);
            waitUntil([&] { return releaseSink.load(); });
            return ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            assert(releaseSink.load() && reason == ReasonCode::none);
            ++finalized;
            return CaptureFinalization{true, reason};
        });
        CaptureSessionTestPeer::devices(controller,
            [&](const auto& running, auto& deviceReady, const auto& callback) { render.run(running, deviceReady, callback); },
            [&](const auto& running, auto& deviceReady, const auto& callback) { microphone.run(running, deviceReady, callback); });
        assert(controller.record(ready).state == SessionState::starting);
        waitUntil([&] { return render.initialized.load() && microphone.initialized.load(); });
        assert(controller.pollHealth().state == SessionState::recording);
        waitUntil([&] { return sinkEntered.load(); });
        const auto beforeStop = std::chrono::steady_clock::now();
        assert(controller.stop().state == SessionState::stopping);
        assert(std::chrono::steady_clock::now() - beforeStop < std::chrono::milliseconds(500));
        assert(controller.pollHealth().state == SessionState::stopping && finalized == 0);
        releaseSink.store(true);
        waitUntil([&] { return controller.pollHealth().state == SessionState::savedLocal; });
        assert(finalized == 1);
    }

    for (const bool workerFault : {false, true}) {
        int finalized = 0;
        int acceptedBatches = 0;
        bool reject = false;
        WindowsCaptureSessionController* current = nullptr;
        WindowsCaptureSessionController controller("fault", [&](AudioBatch) {
            ++acceptedBatches;
            return reject ? ReasonCode::clockDiscontinuity : ReasonCode::none;
        }, [&](ReasonCode reason, RecordingStopReason) {
            ++finalized;
            // Синтетический сбой подставлен системному звуку: пустой
            // идентификатор устройства называется недоступным устройством.
            assert(reason == (workerFault ? ReasonCode::renderEndpointUnavailable : ReasonCode::clockDiscontinuity));
            assert(CaptureSessionTestPeer::stopped(*current));
            assert(current->indicator().snapshot().visible);
            assert(current->indicator().snapshot().state == SessionState::finalizing);
            assert(current->stop().status == TransitionStatus::idempotent);
            WindowsDesktopSession competing("competing");
            assert(!competing.beginReadinessCheck().accepted());
            // Even a faulty caller cannot relabel a retained prefix as normal.
            return CaptureFinalization{true, ReasonCode::none, true};
        });
        current = &controller;
        CaptureSessionTestPeer::begin(controller);
        assert(CaptureSessionTestPeer::push(controller));
        if (workerFault) CaptureSessionTestPeer::failWorker(controller);
        else {
            reject = true;
            std::thread producer([&] { assert(CaptureSessionTestPeer::push(controller)); });
            producer.join();
            // Worker callback must not mutate the UI-owned reference.
            assert(controller.session().state() == SessionState::recording);
            assert(controller.indicator().snapshot().visible);
        }
        assert(controller.pollHealth().state == SessionState::failed);
        assert(!controller.indicator().snapshot().visible);
        assert(controller.finalization().trustedPrefixRetained && !controller.finalization().savedLocal);
        const int beforeLateCallback = acceptedBatches;
        assert(CaptureSessionTestPeer::push(controller));
        assert(acceptedBatches == beforeLateCallback);
        assert(controller.pollHealth().status == TransitionStatus::idempotent);
        assert(controller.stop().status == TransitionStatus::idempotent && finalized == 1);
    }

    // Pending native writer work never releases the lease/indicator or blocks
    // Stop. Only UI health polls invoke the callback; completion is applied once.
    for (const bool fail : {false, true}) {
        int polls = 0, dispatches = 0;
        bool complete = false;
        const auto uiThread = std::this_thread::get_id();
        WindowsCaptureSessionController* current = nullptr;
        WindowsCaptureSessionController controller("pending-finalizer", [](AudioBatch) { return ReasonCode::none; },
            [&](ReasonCode reason, RecordingStopReason) -> std::optional<CaptureFinalization> {
                assert(std::this_thread::get_id() == uiThread && reason == ReasonCode::none);
                assert(current->session().state() == SessionState::finalizing);
                assert(current->indicator().snapshot().visible);
                assert(current->stop().status == TransitionStatus::idempotent);
                // Nested UI polling cannot re-enter the finalizer callback.
                assert(current->pollHealth().state == SessionState::finalizing);
                if (polls++ == 0) ++dispatches;
                if (!complete) return std::nullopt;
                if (fail) throw std::runtime_error("synthetic asynchronous finalizer failure");
                return CaptureFinalization{true, ReasonCode::none};
            });
        current = &controller;
        CaptureSessionTestPeer::begin(controller);
        assert(controller.stop().state == SessionState::finalizing && polls == 1);
        WindowsDesktopSession competing("pending-writer-lease");
        assert(!competing.beginReadinessCheck().accepted());
        for (int index = 0; index < 3; ++index) {
            const int previousPolls = polls;
            assert(controller.stop().status == TransitionStatus::idempotent && polls == previousPolls);
            assert(controller.pollHealth().state == SessionState::finalizing && polls == previousPolls + 1);
            assert(controller.indicator().snapshot().visible && dispatches == 1);
        }
        complete = true;
        // Drain has already completed: its deadline must not time the separate
        // writer job or convert a late UI result poll into capture failure.
        CaptureSessionTestPeer::drainDeadline(controller, std::chrono::steady_clock::now());
        const auto terminal = controller.pollHealth();
        assert(terminal.state == (fail ? SessionState::failed : SessionState::savedLocal));
        assert(!controller.indicator().snapshot().visible && dispatches == 1);
        const int finalPolls = polls;
        assert(controller.stop().status == TransitionStatus::idempotent);
        assert(controller.pollHealth().status == TransitionStatus::idempotent && polls == finalPolls);
        assert(competing.beginReadinessCheck().accepted());
    }

    // Concurrent producer vs UI snapshots, privacy pause, and Stop fencing.
    std::atomic<int> batches{0};
    std::atomic<bool> run{true};
    int normalFinalizations = 0;
    bool paused = false;
    WindowsCaptureSessionController normal("normal", [&](AudioBatch) {
        ++batches;
        return ReasonCode::none;
    }, [&](ReasonCode reason, RecordingStopReason) {
        assert(reason == ReasonCode::none);
        ++normalFinalizations;
        return CaptureFinalization{true, ReasonCode::none};
    }, [&](bool value) { paused = value; });
    CaptureSessionTestPeer::begin(normal);
    assert(CaptureSessionTestPeer::boundary(normal, true).state == SessionState::paused && paused);
    assert(CaptureSessionTestPeer::boundary(normal, false).state == SessionState::recording && !paused);
    std::thread producer([&] {
        while (run.load()) assert(CaptureSessionTestPeer::push(normal));
    });
    while (batches.load() == 0) std::this_thread::yield();
    for (int index = 0; index < 1000; ++index) {
        const auto snapshot = normal.indicator().snapshot();
        assert(snapshot.visible && snapshot.state == SessionState::recording);
    }
    const auto stopping = normal.stop();
    assert(stopping.state == SessionState::savedLocal || stopping.state == SessionState::stopping);
    run.store(false);
    producer.join();
    if (normal.session().state() == SessionState::stopping) {
        waitUntil([&] { return normal.pollHealth().state == SessionState::savedLocal; });
    }
    const int stoppedAt = batches.load();
    assert(CaptureSessionTestPeer::push(normal));
    assert(batches.load() == stoppedAt);
    assert(normal.stop().status == TransitionStatus::idempotent && normalFinalizations == 1);

    WindowsCaptureSessionController throwing("throwing", [](AudioBatch) { return ReasonCode::none; },
        [](ReasonCode, RecordingStopReason) -> CaptureFinalization { throw std::runtime_error("synthetic finalizer fault"); });
    CaptureSessionTestPeer::begin(throwing);
    assert(throwing.stop().reason == ReasonCode::finalizationFailed);
    assert(CaptureSessionTestPeer::stopped(throwing));
    assert(throwing.stop().status == TransitionStatus::idempotent);

    // Transient clock discontinuity under allowRouteRecovery resets ClockMapper/AudioNormalizer
    // cleanly, bumps routeGeneration, and marks the next emitted batch as discontinuity = true.
    {
        CaptureWorkerConfig recoveryConfig;
        recoveryConfig.allowRouteRecovery = true;
        WasapiCaptureWorker worker({"recovery-worker", "Synthetic", WasapiDataFlow::capture,
                                    48'000, 1, true, true, 1}, false, recoveryConfig);
        std::vector<AudioBatch> emitted;
        CaptureSessionTestPeer::device(worker, [&](const auto&, auto&, const auto&) {
            ClockMapper clock;
            AudioNormalizer normalizer;
            const std::vector<float> pcm1(480, 0.25F);
            const std::vector<float> pcm2(480, 0.125F);
            assert(CaptureSessionTestPeer::packet(worker, clock, normalizer,
                {100'000, 0, 48'000, 0, 480, 480, 48'000}, pcm1.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }));
            // Inject non-monotonic audioClockPosition to trigger route recovery reset.
            assert(CaptureSessionTestPeer::packet(worker, clock, normalizer,
                {200'000, 480, 48'000, 0, 480, 100, 48'000}, pcm1.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }));
            assert(CaptureSessionTestPeer::packet(worker, clock, normalizer,
                {300'000, 0, 48'000, 0, 480, 480, 48'000}, pcm2.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }));
        });
        assert(worker.start([&](AudioBatch b) { emitted.push_back(std::move(b)); return true; }) == CaptureWorkerError::none);
        waitUntil([&] { return worker.finished(); });
        assert(worker.lastError() == CaptureWorkerError::none);
        assert(emitted.size() == 2);
        assert(emitted[0].routeGeneration == 1 && !emitted[0].discontinuity);
        assert(emitted[1].routeGeneration == 2 && emitted[1].discontinuity);
    }

    // Reopening a microphone stream after a prior pause/resume cycle must clear the
    // old stream's resumeFrame boundary so deviceFrames=0 on the new stream is not suppressed,
    // while keeping microphonePrivacyEpoch intact (paused stays suppressed, active stays unmuted).
    {
        std::atomic<std::uint64_t> privacyEpoch{0};
        CaptureWorkerConfig reopenConfig;
        reopenConfig.allowRouteRecovery = true;
        reopenConfig.followDefaultDevice = true;
        WasapiCaptureWorker worker({"reopen-worker", "Synthetic", WasapiDataFlow::capture,
                                    48'000, 1, true, true, 1}, false, reopenConfig);
        CaptureSessionTestPeer::bindPrivacyEpoch(worker, &privacyEpoch);
        std::vector<AudioBatch> emitted;
        std::atomic<bool> readyToResume{false};
        std::atomic<bool> resumed{false};
        CaptureSessionTestPeer::device(worker, [&](const auto&, auto&, const auto&) {
            ClockMapper clock;
            AudioNormalizer normalizer;
            const std::vector<float> pcm(480, 0.25F);
            // Stream 1 advances to deviceFrames = 480_000 (10s) and pauses (epoch 1).
            assert(CaptureSessionTestPeer::packetWithEpoch(worker, clock, normalizer,
                {100'000, 480'000, 48'000, 0, 480, 480'000, 48'000}, pcm.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }, 0));
            privacyEpoch.store(1, std::memory_order_release);
            assert(CaptureSessionTestPeer::packetWithEpoch(worker, clock, normalizer,
                {200'000, 480'480, 48'000, 0, 480, 480'480, 48'000}, pcm.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }, 1));
            readyToResume.store(true, std::memory_order_release);

            while (!resumed.load(std::memory_order_acquire)) {
                CaptureSessionTestPeer::serviceResume(worker, [] {
                    CaptureSessionTestPeer::ResumeSample sample;
                    sample.result = 0;
                    sample.frequency = 48'000;
                    sample.sampleRate = 48'000;
                    sample.position = 480'960;
                    sample.qpcFrequency = 10'000'000;
                    sample.before100ns = 1'000'000;
                    sample.paired100ns = 2'000'000;
                    sample.after100ns = 2'000'000;
                    sample.wall = std::chrono::system_clock::now();
                    sample.steady = std::chrono::steady_clock::now();
                    return sample;
                });
                std::this_thread::yield();
            }

            // In-stream clock recovery while staying on the same open stream must preserve
            // the accepted resumeFrame frontier on unread packets queued before resume.
            privacyEpoch.store(2, std::memory_order_release);
            // Trigger one in-stream clock recovery reset without reopening the stream.
            assert(CaptureSessionTestPeer::packetWithEpoch(worker, clock, normalizer,
                {250'000, 480'480, 48'000, 0, 480, 0, 48'000, -1}, pcm.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }, 2));
            // Unread packet still on the same stream (< 480'961) must keep prefix suppression.
            assert(CaptureSessionTestPeer::packetWithEpoch(worker, clock, normalizer,
                {275'000, 480'480, 48'000, 0, 480, 480'960, 48'000}, pcm.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; }, 2));

            // Simulate default microphone disconnect & reopen onto a new stream starting at deviceFrames = 0.
            CaptureSessionTestPeer::prepareForStreamReopen(worker);
            clock = ClockMapper{};
            normalizer = AudioNormalizer{};
            assert(CaptureSessionTestPeer::packetWithEpoch(worker, clock, normalizer,
                {300'000, 0, 48'000, 0, 480, 0, 48'000}, pcm.data(),
                [](std::uint32_t) { return CaptureReleaseResult{true, 0}; },
                privacyEpoch.load(std::memory_order_acquire)));
        });
        assert(worker.start([&](AudioBatch b) { emitted.push_back(std::move(b)); return true; }) == CaptureWorkerError::none);
        waitUntil([&] { return readyToResume.load(std::memory_order_acquire); });
        auto receipt = CaptureSessionTestPeer::resumeMicrophone(worker, [&](const auto&, auto) {
            privacyEpoch.store(2, std::memory_order_release);
            return true;
        });
        assert(receipt.has_value());
        resumed.store(true, std::memory_order_release);
        waitUntil([&] { return worker.finished(); });
        assert(worker.lastError() == CaptureWorkerError::none);
        assert(emitted.size() == 4);
        const auto& postClockReset = emitted[2];
        assert(postClockReset.routeGeneration == 2 && postClockReset.discontinuity);
        assert(!postClockReset.microphoneSuppressed);
        assert(postClockReset.samples.size() == 480 &&
               std::all_of(postClockReset.samples.begin(), postClockReset.samples.end(),
                           [](float v) { return v == 0.0F; }));
        const auto& postReopen = emitted.back();
        assert(postReopen.routeGeneration == 3 && postReopen.discontinuity);
        assert(!postReopen.microphoneSuppressed);
        assert(postReopen.samples.size() == 480 && postReopen.samples[0] == 0.25F);
    }
    return 0;
}
