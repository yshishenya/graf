#pragma once

#include "AudioTypes.h"

#include <array>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <vector>

namespace graf::windows {

enum class TimelineFault {
    none,
    invalidFormat,
    invalidTimestamp,
    routeChanged,
    clockDiscontinuity,
    queueOverflow,
    aecProcessFailed,
};

struct TimelineLimits {
    std::size_t maxBufferedFrames = 960'000;
    std::size_t clockRecoveryFrames = 48;
    std::size_t continuityBridgeFrames = 96'000;
    bool allowRouteRebase = false;
};

struct CanonicalAudioFrame {
    std::int64_t ptsFrames = 0;
    std::array<float, 480> system{};
    std::array<float, 480> microphone{};
    std::array<float, 480> mixed{};
};

class IAec3Processor {
public:
    virtual ~IAec3Processor() = default;
    [[nodiscard]] virtual bool process(
        const float* renderReference,
        const float* microphone,
        float* cleanedMicrophone) noexcept = 0;
};

class RecordingAudioTimeline final {
public:
    explicit RecordingAudioTimeline(IAec3Processor& processor, TimelineLimits limits = {});

    [[nodiscard]] bool push(AudioBatch batch);
    // Typed source EOS closes input without inventing silence or advancing the
    // timeline. Any complete common prefix is drained before the writer reads
    // frames; unmatched tails remain untrusted and are not padded.
    [[nodiscard]] bool close();
    // Dispatcher EOS after the last accepted microphone batch. B is its exact
    // verified end, while only real render samples can advance the output.
    [[nodiscard]] bool endMicrophone();
    // Explicitly begin a system-audio-only timeline when no physical microphone
    // is available and the user allowed system-audio-only capture.
    void beginSystemAudioOnly() noexcept { microphoneEndPts_ = 0; }
    void resetSystemAudioOnly() noexcept { if (commonStartPts_ < 0) microphoneEndPts_ = -1; }
    [[nodiscard]] std::vector<CanonicalAudioFrame> takeFrames();
    void setMicrophonePaused(bool paused) noexcept;

    [[nodiscard]] bool healthy() const noexcept { return fault_ == TimelineFault::none; }
    [[nodiscard]] TimelineFault fault() const noexcept { return fault_; }
    [[nodiscard]] std::uint64_t processedFrames() const noexcept { return processedFrames_; }
    [[nodiscard]] std::int64_t nextFramePts() const noexcept { return nextFramePts_; }
    [[nodiscard]] std::uint64_t trimmedFrames(AudioSource source) const noexcept {
        return source == AudioSource::systemRender ? system_.trimmedFrames : microphone_.trimmedFrames;
    }

private:
    struct SourceState {
        std::deque<float> samples;
        std::int64_t startPts = -1;
        std::int64_t firstSamplePts = -1;
        std::uint64_t nextNormalizedOffset = 0;
        std::uint64_t trimmedFrames = 0;
        std::int64_t endPts = -1;
        float lastSample = 0.0F;
        std::uint64_t routeGeneration = 0;
        std::uint16_t channels = 0;

        [[nodiscard]] bool contains(std::int64_t pts) const noexcept {
            return !samples.empty() && pts >= startPts &&
                static_cast<std::uint64_t>(pts - startPts) < samples.size();
        }
        [[nodiscard]] float at(std::int64_t pts) const noexcept {
            return samples[static_cast<std::size_t>(pts - startPts)];
        }
        void erasePrefixUntil(std::int64_t pts) noexcept;
    };

    [[nodiscard]] bool normalizeAndStore(AudioBatch&& batch);
    void drain();
    void fail(TimelineFault fault) noexcept;

    IAec3Processor& processor_;
    TimelineLimits limits_;
    SourceState system_;
    SourceState microphone_;
    std::vector<CanonicalAudioFrame> frames_;
    std::int64_t commonStartPts_ = -1;
    std::int64_t nextFramePts_ = -1;
    std::uint64_t clockDomain_ = 0;
    std::uint64_t processedFrames_ = 0;
    std::int64_t microphoneEndPts_ = -1;
    bool microphonePaused_ = false;
    bool closed_ = false;
    TimelineFault fault_ = TimelineFault::none;
};

} // namespace graf::windows
