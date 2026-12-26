#pragma once

#include "../Audio/AudioTypes.h"
#include "../Audio/WasapiCaptureWorker.h"
#include "../Core/WindowsDesktopSession.h"
#include "../Permissions/WindowsReadinessGate.h"
#include "../Shell/RecordingIndicator.h"

#include <functional>
#include <chrono>
#include <atomic>
#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include <variant>

namespace graf::windows {

struct CaptureFinalization {
    bool savedLocal = false;
    ReasonCode reason = ReasonCode::none;
    bool trustedPrefixRetained = false;
    // Feature 6796: the recording was deliberately not kept because it was
    // shorter than the product threshold. It is neither a save nor a failure.
    bool shortRecordingDiscarded = false;
};

struct PrivacyCheckpointResult {
    bool committed = false;
    bool fatal = true;
};

class WindowsCaptureSessionController final {
public:
    using BatchSink = std::function<ReasonCode(AudioBatch)>;
    // UI-thread polling callback: nullopt means native writer work is pending.
    // The callback owns dispatch; it must not wait for that work on the UI thread.
    using Finalizer = std::function<std::optional<CaptureFinalization>(ReasonCode, RecordingStopReason)>;
    using MicrophonePauseHandler = std::function<void(bool)>;
    using MicrophoneEndHandler = std::function<ReasonCode()>;
    // Dispatcher only, serialized with the audio sink. Never called by UI/WASAPI.
    using PrivacyCheckpoint = std::function<PrivacyCheckpointResult(bool, std::uint64_t, std::uint64_t)>;
    // UI-owner-thread only, synchronous, no event pumping. Automatic starts
    // bind this to their decision/session before workers start. Empty = manual.
    using StartGuard = std::function<bool(std::string_view)>;

    WindowsCaptureSessionController(std::string sessionId, BatchSink batchSink = {},
                                    Finalizer finalizer = {},
                                    MicrophonePauseHandler microphonePauseHandler = {},
                                    PrivacyCheckpoint privacyCheckpoint = {},
                                    MicrophoneEndHandler microphoneEndHandler = {});
    ~WindowsCaptureSessionController();

    WindowsCaptureSessionController(const WindowsCaptureSessionController&) = delete;
    WindowsCaptureSessionController& operator=(const WindowsCaptureSessionController&) = delete;

    void setEndpoints(WasapiEndpointSnapshot render, WasapiEndpointSnapshot microphone,
                      bool explicitlySelectedMicrophone = false,
                      bool enableRouteRecovery = false);
    // Record returns starting; health polling promotes it only after both
    // endpoints are ready. Stop may return stopping while cancellation unwinds.
    // Continue polling until terminal: only the UI poll finalizes a pending Stop.
    [[nodiscard]] TransitionResult record(const ReadinessInputs& readiness, StartGuard startGuard = {});
    [[nodiscard]] TransitionResult pause();
    [[nodiscard]] TransitionResult resume();
    [[nodiscard]] bool privacyPending() const noexcept { return privacyPending_; }
    [[nodiscard]] ReasonCode privacyError() const noexcept { return privacyError_; }
    // Only a deliberate stop can make a short recording eligible for discard.
    // App exit, shutdown and error paths pass interruption so the recoverable
    // fragment is always kept.
    [[nodiscard]] TransitionResult stop(
        RecordingStopReason reason = RecordingStopReason::userRequested);
    [[nodiscard]] TransitionResult pollHealth();

    // Commands, health polling and these views are UI-thread-only. Workers
    // serialize the sink and latch faults; they never mutate session/indicator.
    [[nodiscard]] const WindowsDesktopSession& session() const noexcept { return session_; }
    [[nodiscard]] const RecordingIndicator& indicator() const noexcept { return indicator_; }
    [[nodiscard]] const CaptureFinalization& finalization() const noexcept { return finalization_; }
    [[nodiscard]] bool waitingAfterDrainTimeout() const noexcept {
        return drainTimedOut_ && (session_.state() == SessionState::stopping || session_.state() == SessionState::finalizing);
    }
    [[nodiscard]] CaptureClockDiagnostics clockDiagnostics(AudioSource source) const noexcept;

private:
    friend class NativeCapture;
    // Reserve a visible, stoppable start without opening either audio device.
    // Only NativeCapture's genuine writer ACK may launch a deferred reservation.
    [[nodiscard]] TransitionResult prepareRecording(const ReadinessInputs* readiness, StartGuard guard);
    [[nodiscard]] TransitionResult launchPreparedRecording(const ReadinessInputs& readiness);
    bool awaitingPreparation_ = false;
    [[nodiscard]] ReasonCode drainAbandonedCapture() noexcept;
    struct SourceEndOfStream {
        AudioSource source = AudioSource::systemRender;
        bool microphoneLost = false;
    };
    struct QueuedBatch {
        AudioBatch batch;
        std::uint64_t sequence = 0;
    };
    using DispatchItem = std::variant<QueuedBatch, SourceEndOfStream>;

    friend struct CaptureSessionTestPeer;
    [[nodiscard]] bool startWorkers();
    [[nodiscard]] ReasonCode captureFailureReason() const noexcept;
    void stopWorkers() noexcept;
    [[nodiscard]] bool enqueueBatch(AudioBatch batch);
    [[nodiscard]] bool enqueueSourceEnd(AudioSource source) noexcept;
    void dispatchLoop() noexcept;
    void requestDispatcherStop() noexcept;
    void joinDispatcher() noexcept;
    [[nodiscard]] TransitionResult finishStop();
    void markDrainTimedOut();
    [[nodiscard]] bool handleBatch(AudioBatch batch);
    // Caller holds dispatchMutex_; the stamp survives dequeue and sink waits.
    [[nodiscard]] std::optional<QueuedBatch> stampBatch(AudioBatch batch);
    [[nodiscard]] bool processBatch(QueuedBatch queued, bool requireAccepting = false);
    struct PrivacyTime { std::uint64_t wallMs = 0, monotonicMs = 0; };
    struct PrivacyCommand { bool pause = false; PrivacyTime time; };
    struct PrivacyCompletion {
        bool pause = false, applied = false, done = true;
        ReasonCode reason = ReasonCode::none;
    };
    [[nodiscard]] std::optional<PrivacyTime> privacyTime() const noexcept;
    [[nodiscard]] std::optional<PrivacyTime> privacyTime(std::chrono::system_clock::time_point wall,
        std::chrono::steady_clock::time_point steady) const noexcept;
    [[nodiscard]] TransitionResult requestPrivacy(bool pause);
    [[nodiscard]] bool applyPrivacyBoundary(bool pause, std::optional<std::uint64_t> expectedEpoch = {},
        std::chrono::steady_clock::time_point deadline = std::chrono::steady_clock::time_point::max());
    [[nodiscard]] bool processPrivacy(const PrivacyCommand& command) noexcept;
    void adoptPrivacyCompletion();
    void latchFault(ReasonCode reason) noexcept;
    void selectedMicrophoneLost(const WasapiCaptureWorker* worker) noexcept;

    WindowsDesktopSession session_;
    BatchSink batchSink_;
    Finalizer finalizer_;
    MicrophonePauseHandler microphonePauseHandler_;
    PrivacyCheckpoint privacyCheckpoint_;
    MicrophoneEndHandler microphoneEndHandler_;
    std::atomic_bool microphoneLossAllowed_{false};
    std::atomic_bool microphoneLost_{false};
    bool privacyPending_ = false; // UI owner only; includes unconsumed completion.
    ReasonCode privacyError_ = ReasonCode::none;
    std::chrono::steady_clock::time_point recordingClockStart_{};
    StartGuard startGuard_;
    bool checkingStart_ = false;
    RecordingIndicator indicator_;
    std::unique_ptr<WasapiCaptureWorker> renderWorker_;
    std::unique_ptr<WasapiCaptureWorker> microphoneWorker_;
    bool systemAudioOnly_ = false;
    CaptureFinalization finalization_;
    // Latched when a deliberate stop is accepted; interruption is the default
    // so an unclassified or fault-driven finalization keeps its audio.
    RecordingStopReason stopReason_ = RecordingStopReason::interruption;
    bool pollingFinalizer_ = false; // UI-thread-only reentrancy guard.
    std::chrono::steady_clock::time_point startupDeadline_{};
    std::chrono::steady_clock::time_point drainDeadline_{};
    bool drainTimedOut_ = false; // UI-thread-only; independent of the first capture fault.
    std::atomic_bool acceptingBatches_{false};
    std::atomic<ReasonCode> captureFault_{ReasonCode::none};
    std::mutex captureMutex_;
    std::chrono::steady_clock::time_point sinkCompletedAt_{}; // Protected by captureMutex_.
    static constexpr std::size_t maxPendingBatches_ = 256;
    std::mutex dispatchMutex_;
    // One value-only control slot, not another audio FIFO or a native owner.
    std::optional<PrivacyCommand> privacyCommand_;
    std::optional<PrivacyCompletion> privacyCompletion_;
    std::optional<PrivacyTime> privacyStopTime_;
    std::uint64_t lastAcceptedSequence_ = 0; // All privacy fields use dispatchMutex_.
    std::uint64_t lastSuppressedSequence_ = 0;
    // Even = recording, odd = paused. Writes share the FIFO boundary mutex;
    // native acquisition reads without holding it across COM or normalization.
    std::atomic<std::uint64_t> microphonePrivacyEpoch_{0};
    std::condition_variable dispatchCondition_;
    std::deque<DispatchItem> pendingBatches_;
    std::thread dispatchThread_;
    std::atomic_bool dispatchFinished_{true};
    // Published by the release-store to dispatchFinished_, read only after its
    // acquire fence. A late UI poll must not change the actual drain duration.
    std::chrono::steady_clock::time_point dispatchCompletedAt_{};
    std::atomic_bool dispatchBusy_{false};
    bool dispatchStopRequested_ = false;
    bool sourceEndsEnqueued_ = false;
    std::uint8_t sourceEndsQueued_ = 0; // Under dispatchMutex_, including early mic EOS.
    std::atomic<std::uint8_t> sourceEndsProcessed_{0};
    static constexpr std::size_t sourceCount_ = 2;
    static constexpr std::size_t maxDataBatches_ = maxPendingBatches_ - sourceCount_;
};

} // namespace graf::windows
