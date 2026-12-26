#include "RecordingAudioTimeline.h"

#include <algorithm>
#include <cmath>
#include <limits>

namespace graf::windows {

RecordingAudioTimeline::RecordingAudioTimeline(IAec3Processor& processor, TimelineLimits limits)
    : processor_(processor), limits_(limits) {}

bool RecordingAudioTimeline::push(AudioBatch batch) {
    if (closed_ || !healthy() || batch.samples.empty() ||
        (batch.source == AudioSource::microphone && microphoneEndPts_ >= 0)) {
        return false;
    }
    if (!normalizeAndStore(std::move(batch))) {
        return false;
    }
    drain();
    return healthy();
}

bool RecordingAudioTimeline::close() {
    if (closed_) return healthy();
    closed_ = true;
    drain();
    return healthy();
}

bool RecordingAudioTimeline::endMicrophone() {
    if (microphoneEndPts_ >= 0) return healthy();
    if (closed_ || !healthy()) {
        fail(TimelineFault::invalidTimestamp);
        return false;
    }
    if (commonStartPts_ < 0 || microphone_.endPts < commonStartPts_) {
        if (!limits_.allowRouteRebase || system_.routeGeneration == 0 || system_.firstSamplePts < 0) {
            fail(TimelineFault::invalidTimestamp);
            return false;
        }
        if (commonStartPts_ < 0) {
            commonStartPts_ = system_.firstSamplePts;
            nextFramePts_ = commonStartPts_;
        }
        microphoneEndPts_ = commonStartPts_;
        drain();
        return healthy();
    }
    microphoneEndPts_ = microphone_.endPts;
    drain();
    return healthy();
}

std::vector<CanonicalAudioFrame> RecordingAudioTimeline::takeFrames() {
    std::vector<CanonicalAudioFrame> result;
    result.swap(frames_);
    return result;
}

void RecordingAudioTimeline::SourceState::erasePrefixUntil(std::int64_t pts) noexcept {
    if (samples.empty() || pts <= startPts) return;
    const auto drop = std::min<std::size_t>(
        samples.size(), static_cast<std::size_t>(pts - startPts));
    samples.erase(samples.begin(), samples.begin() + static_cast<std::ptrdiff_t>(drop));
    startPts = samples.empty() ? -1 : startPts + static_cast<std::int64_t>(drop);
}

void RecordingAudioTimeline::setMicrophonePaused(bool paused) noexcept {
    microphonePaused_ = paused;
    if (paused) {
        // Resume must never restore pending audio or the interpolation cache.
        std::fill(microphone_.samples.begin(), microphone_.samples.end(), 0.0F);
        microphone_.lastSample = 0.0F;
    }
}

bool RecordingAudioTimeline::normalizeAndStore(AudioBatch&& batch) {
    if (batch.sampleRate != 48'000 || batch.channels == 0 ||
        batch.routeGeneration == 0 || batch.clockDomain == 0 ||
        (!limits_.allowRouteRebase && batch.discontinuity)) {
        fail(batch.discontinuity ? TimelineFault::routeChanged : TimelineFault::invalidFormat);
        return false;
    }
    const auto frameCount = batch.samples.size() / batch.channels;
    if (batch.source != AudioSource::systemRender && batch.source != AudioSource::microphone) {
        fail(TimelineFault::invalidFormat);
        return false;
    }
    if (frameCount == 0 ||
        frameCount * batch.channels != batch.samples.size()) {
        fail(TimelineFault::invalidFormat);
        return false;
    }
    if (batch.ptsFrames < 0 || frameCount > static_cast<std::uint64_t>(
        std::numeric_limits<std::int64_t>::max() - batch.ptsFrames)) {
        fail(TimelineFault::invalidTimestamp);
        return false;
    }
    for (const auto sample : batch.samples) {
        if (!std::isfinite(sample)) {
            fail(TimelineFault::invalidFormat);
            return false;
        }
    }

    auto& state = batch.source == AudioSource::systemRender ? system_ : microphone_;
    auto& other = batch.source == AudioSource::systemRender ? microphone_ : system_;
    if (!limits_.allowRouteRebase && state.routeGeneration != 0 && state.routeGeneration != batch.routeGeneration) {
        fail(TimelineFault::routeChanged);
        return false;
    }
    if (!limits_.allowRouteRebase && state.channels != 0 && state.channels != batch.channels) {
        fail(TimelineFault::invalidFormat);
        return false;
    }
    if (clockDomain_ == 0) {
        clockDomain_ = batch.clockDomain;
    } else if (clockDomain_ != batch.clockDomain) {
        fail(TimelineFault::clockDiscontinuity);
        return false;
    }
    const bool routeTransition = limits_.allowRouteRebase && state.routeGeneration != 0 &&
        (batch.discontinuity || state.routeGeneration != batch.routeGeneration ||
         state.channels != batch.channels || batch.normalizedFrameOffset != state.nextNormalizedOffset);
    if (frameCount > std::numeric_limits<std::uint64_t>::max() - batch.normalizedFrameOffset ||
        (!routeTransition && state.routeGeneration != 0 && batch.normalizedFrameOffset != state.nextNormalizedOffset)) {
        fail(TimelineFault::invalidTimestamp);
        return false;
    }

    const auto inputEnd = batch.ptsFrames + static_cast<std::int64_t>(frameCount);
    auto start = batch.ptsFrames;
    if (state.endPts >= 0) {
        // Both timestamps are nonnegative, so their difference cannot overflow.
        const auto delta = batch.ptsFrames - state.endPts;
        if (delta < 0) {
            const auto overlap = static_cast<std::uint64_t>(-delta);
            const auto recovery = std::min<std::size_t>(48, limits_.clockRecoveryFrames);
            if (!routeTransition && overlap > recovery) {
                fail(TimelineFault::invalidTimestamp);
                return false;
            }
            if (routeTransition && inputEnd <= state.endPts) {
                state.nextNormalizedOffset = batch.normalizedFrameOffset + frameCount;
                state.routeGeneration = batch.routeGeneration;
                state.channels = batch.channels;
                return true;
            }
        } else {
            const auto recovery = std::min<std::size_t>(48, limits_.clockRecoveryFrames);
            const auto maxGap = limits_.allowRouteRebase
                ? std::max(recovery, limits_.continuityBridgeFrames)
                : recovery;
            if (static_cast<std::uint64_t>(delta) > maxGap) {
                fail(TimelineFault::clockDiscontinuity);
                return false;
            }
        }
        start = state.endPts;
    }

    if (state.routeGeneration == 0) {
        state.firstSamplePts = batch.ptsFrames;
    }
    if (commonStartPts_ < 0 &&
        (other.routeGeneration != 0 || (batch.source == AudioSource::systemRender && microphoneEndPts_ == 0))) {
        // Preserve absolute QPC offsets; never move either first batch to zero.
        commonStartPts_ = other.routeGeneration != 0
            ? std::max(batch.ptsFrames, other.firstSamplePts)
            : batch.ptsFrames;
        nextFramePts_ = commonStartPts_;
        if (other.routeGeneration != 0) other.erasePrefixUntil(commonStartPts_);
    }
    // Early-source packets may still precede the common interval during startup.
    start = std::max(start, commonStartPts_);
    if (start < nextFramePts_) {
        fail(TimelineFault::invalidTimestamp);
        return false;
    }
    const auto retained = inputEnd > start ? static_cast<std::uint64_t>(inputEnd - start) : 0;
    if (state.samples.size() > limits_.maxBufferedFrames ||
        retained > limits_.maxBufferedFrames - state.samples.size()) {
        fail(TimelineFault::queueOverflow);
        return false;
    }

    const auto monoSample = [&batch](std::size_t frame) {
        double sum = 0.0;
        for (std::size_t channel = 0; channel < batch.channels; ++channel) {
            sum += batch.samples[frame * batch.channels + channel];
        }
        return static_cast<float>(sum / batch.channels);
    };
    // Validate raw samples and metadata above, even when their audio is suppressed.
    const bool suppress = batch.source == AudioSource::microphone &&
        (microphonePaused_ || batch.microphoneSuppressed);
    const auto firstSample = suppress ? 0.0F : monoSample(0);
    if (start < inputEnd && state.samples.empty()) {
        state.startPts = start;
    }
    for (auto pts = start; pts < inputEnd; ++pts) {
        float value;
        if (suppress) {
            value = 0.0F;
        } else if (pts < batch.ptsFrames) {
            const auto gap = batch.ptsFrames - state.endPts;
            if (gap <= 48) {
                const auto fraction = static_cast<double>(pts - state.endPts + 1) /
                    static_cast<double>(gap + 1);
                value = static_cast<float>(state.lastSample +
                    (static_cast<double>(firstSample) - state.lastSample) * fraction);
            } else {
                const auto offset = pts - state.endPts;
                if (offset < 48) {
                    const auto gain = 1.0 - static_cast<double>(offset + 1) / 49.0;
                    value = static_cast<float>(state.lastSample * gain);
                } else {
                    value = 0.0F;
                }
            }
        } else {
            value = monoSample(static_cast<std::size_t>(pts - batch.ptsFrames));
        }
        state.samples.push_back(value);
    }
    state.nextNormalizedOffset = batch.normalizedFrameOffset + frameCount;
    if (state.endPts > batch.ptsFrames) state.trimmedFrames += std::min<std::uint64_t>(
        static_cast<std::uint64_t>(state.endPts - batch.ptsFrames), frameCount);
    if (inputEnd > state.endPts) {
        state.endPts = inputEnd;
        state.lastSample = suppress ? 0.0F : monoSample(frameCount - 1);
    }
    state.routeGeneration = batch.routeGeneration;
    state.channels = batch.channels;
    return true;
}

void RecordingAudioTimeline::drain() {
    if (!healthy() || nextFramePts_ < 0) {
        return;
    }
    while (healthy()) {
        if (nextFramePts_ > std::numeric_limits<std::int64_t>::max() - 480) {
            return; // No complete representable frame remains.
        }
        const auto frameEnd = nextFramePts_ + 480;
        const auto microphonePresent = [&](std::int64_t pts) {
            return (microphoneEndPts_ >= 0 && pts >= microphoneEndPts_) ||
                microphone_.contains(pts);
        };
        if (!system_.contains(nextFramePts_) || !microphonePresent(nextFramePts_)) {
            return;
        }
        if (!system_.contains(frameEnd - 1) || !microphonePresent(frameEnd - 1)) {
            return;
        }
        if (frames_.size() >= limits_.maxBufferedFrames / 480) {
            fail(TimelineFault::queueOverflow);
            return;
        }

        CanonicalAudioFrame frame;
        frame.ptsFrames = nextFramePts_;
        for (std::size_t offset = 0; offset < frame.system.size(); ++offset) {
            const auto pts = nextFramePts_ + static_cast<std::int64_t>(offset);
            const bool ended = microphoneEndPts_ >= 0 && pts >= microphoneEndPts_;
            if (!system_.contains(pts) || (!ended && !microphone_.contains(pts))) {
                return;
            }
            frame.system[offset] = system_.at(pts);
            frame.microphone[offset] = microphonePaused_ || ended ? 0.0F : microphone_.at(pts);
        }
        if (!processor_.process(frame.system.data(), frame.microphone.data(), frame.microphone.data())) {
            fail(TimelineFault::aecProcessFailed);
            return;
        }
        for (std::size_t offset = 0; offset < frame.mixed.size(); ++offset) {
            auto cleaned = frame.microphone[offset];
            if (!std::isfinite(cleaned)) {
                fail(TimelineFault::aecProcessFailed);
                return;
            }
            if (microphoneEndPts_ >= 0 && nextFramePts_ + static_cast<std::int64_t>(offset) >= microphoneEndPts_)
                cleaned = frame.microphone[offset] = 0.0F;
            const auto mixed = 0.5 * (static_cast<double>(frame.system[offset]) + cleaned);
            frame.mixed[offset] = static_cast<float>(std::clamp(mixed, -1.0, 1.0));
        }
        frames_.push_back(frame);
        ++processedFrames_;
        system_.erasePrefixUntil(frameEnd);
        microphone_.erasePrefixUntil(frameEnd);
        nextFramePts_ = frameEnd;
    }
}

void RecordingAudioTimeline::fail(TimelineFault fault) noexcept {
    if (fault_ == TimelineFault::none) {
        fault_ = fault;
    }
}

} // namespace graf::windows
