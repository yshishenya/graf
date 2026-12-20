#include "Audio/AudioNormalizer.h"
#include "Audio/ClockMapper.h"
#include "Audio/RecordingAudioTimeline.h"
#include "Audio/WasapiCaptureWorker.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <limits>
#include <string_view>
#include <utility>

using namespace graf::windows;

namespace {
AudioBatch batch(std::int64_t pts, std::size_t count, std::uint32_t rate = 48'000) {
    return {AudioSource::systemRender, rate, 1, pts, 1, 1, false, std::vector<float>(count, 0.25F)};
}

void sourceClockRegressions() {
    ClockMapper system, microphone;
    constexpr std::uint64_t epoch = 1'000'000'000;
    // Independent device origins must not become presentation origins.
    assert(system.observe({epoch - 200'000, 0, 48'000, ClockObservation::dataDiscontinuity, 480}).discardStartup);
    assert(microphone.observe({epoch - 100'000, 0, 48'000, ClockObservation::dataDiscontinuity, 480}).discardStartup);
    const auto render = system.observe({epoch, 23'000, 48'000, 0, 480});
    const auto mic = microphone.observe({epoch + 100'000, 700, 48'000, 0, 480});
    assert(render.valid && mic.valid);
    assert(render.qpc100ns == epoch);
    assert(mic.qpc100ns - render.qpc100ns == 100'000);

    // Each PTS is the packet QPC, even for variable packet lengths and when
    // multiple queued packets see the same current IAudioClock position.
    ClockMapper nativePackets;
    assert(nativePackets.observe({epoch, 42, 48'000, 0, 240, 8'000, 384'000}).valid);
    const auto shortPacket = nativePackets.observe(
        {epoch + 50'123, 282, 48'000, 0, 960, 8'000, 384'000});
    assert(shortPacket.valid && shortPacket.qpc100ns == epoch + 50'123);
    const auto longPacket = nativePackets.observe(
        {epoch + 250'000, 1'242, 48'000, 0, 120, 8'000, 384'000});
    assert(longPacket.valid && longPacket.qpc100ns == epoch + 250'000);
    // A current audio clock cannot excuse packet gaps, backwards/repeated QPC,
    // changed frequency (including newly appearing/disappearing clocks), or drift.
    const ClockObservation invalidPackets[] = {
        {epoch + 100'000, 448, 48'000, 0, 480, 8'000, 384'000},
        {epoch - 1, 480, 48'000, 0, 480, 8'000, 384'000},
        {epoch, 480, 48'000, 0, 480, 8'000, 384'000},
        {epoch + 100'000, 0, 48'000, 0, 480, 8'000, 384'000},
        {epoch + 100'000, 480, 48'000, 0, 480, 7'999, 384'000},
        {epoch + 100'000, 480, 48'000, 0, 480, 8'000, 48'000},
        {epoch + 100'000, 480, 48'000, 0, 480, 8'000, 0},
        {epoch + 150'000, 480, 48'000, 0, 480, 8'000, 384'000},
        {epoch + 100'000, 480, 48'000, ClockObservation::timestampError, 480, 8'000, 384'000},
        {epoch + 100'000, 480, 48'000, ClockObservation::dataDiscontinuity, 480, 8'000, 384'000},
    };
    for (const auto& invalid : invalidPackets) {
        ClockMapper clock;
        assert(clock.observe({epoch, 0, 48'000, 0, 480, 8'000, 384'000}).valid);
        assert(!clock.observe(invalid).valid && !clock.healthy());
        assert(!clock.observe({epoch + 200'000, 960, 48'000, 0, 480, 9'000, 384'000}).valid);
    }
    ClockMapper appearingClock;
    assert(appearingClock.observe({epoch, 0, 48'000, 0, 480}).valid);
    assert(!appearingClock.observe({epoch + 100'000, 480, 48'000, 0, 480, 8'000, 384'000}).valid);
    ClockMapper startupClock;
    assert(startupClock.observe({epoch, 0, 48'000, ClockObservation::dataDiscontinuity,
                                 480, 8'000, 384'000}).discardStartup);
    assert(startupClock.observe({epoch + 100'000, 480, 48'000, 0, 480, 7'999, 384'000}).fault ==
           ClockFault::nonMonotonic);
    ClockMapper badAudioClock;
    assert(badAudioClock.observe({epoch, 0, 48'000, 0, 480, 0, 384'000}).valid);
    // GetPosition is a running stream clock rather than a packet boundary;
    // its delta may include scheduling time between observations.
    assert(badAudioClock.observe({epoch + 100'000, 480, 48'000, 0, 480,
                                  4'000, 384'000}).valid);
    const auto repeatedAudioClock = badAudioClock.observe(
        {epoch + 200'000, 960, 48'000, 0, 480, 4'000, 384'000});
    assert(repeatedAudioClock.valid && repeatedAudioClock.qpc100ns > epoch + 100'000);

    ClockMapper rounded;
    assert(rounded.observe({epoch, 0, 48'000, 0, 480}).valid);
    // One frame of timestamp quantization is not a settled 2083 ppm drift.
    assert(rounded.observe({epoch + 100'208, 480, 48'000, 0, 480}).valid);
    assert(rounded.observe({epoch + 200'000, 960, 48'000, 0, 480}).valid);

    // 60 minutes of metadata only: not the SC-003 audio/performance gate.
    for (const auto frequency : {0ULL, 384'000ULL}) for (const int ppm : {-100, 0, 100, 1'000}) {
        ClockMapper drift;
        bool valid = true;
        for (std::uint64_t packet = 0; packet <= 360'000 && valid; ++packet) {
            const auto ticks = static_cast<std::uint64_t>(std::llround(
                static_cast<double>(packet) * 100'000 / (1.0 + ppm * 0.000001)));
            valid = drift.observe({epoch + ticks, packet * 480 + 900, 48'000, 0, 480,
                                   packet * 3'840, frequency}).valid;
        }
        assert(valid == (ppm != 1'000));
    }
    ClockMapper inconsistentCount;
    assert(inconsistentCount.observe({epoch, 0, 48'000, 0, 482}).valid);
    assert(!inconsistentCount.observe({epoch + 101'522, 448, 48'000, 0, 487}).valid);
}

std::vector<float> partitioned(const std::vector<std::size_t>& sizes, std::uint64_t epoch = 0) {
    AudioNormalizer normalizer;
    std::vector<float> samples;
    std::int64_t inputPosition = 0;
    for (const auto count : sizes) {
        auto input = batch(inputPosition, count, 44'100);
        for (std::size_t i = 0; i < count; ++i)
            input.samples[i] = std::sin(static_cast<float>(inputPosition + i) * 0.01F);
        AudioBatch output;
        const auto qpc = static_cast<std::uint64_t>(std::llround(inputPosition * 10'000'000.0 / 44'100));
        assert(normalizer.normalize(std::move(input), epoch + qpc, output));
        if (!output.samples.empty()) {
            const auto origin = static_cast<std::int64_t>((epoch * 48'000 + 5'000'000) / 10'000'000);
            assert(output.ptsFrames == origin + static_cast<std::int64_t>(samples.size()));
            samples.insert(samples.end(), output.samples.begin(), output.samples.end());
        }
        inputPosition += static_cast<std::int64_t>(count);
    }
    return samples;
}

class PassthroughAec final : public IAec3Processor {
public:
    bool process(const float*, const float* microphone, float* cleaned) noexcept override {
        for (std::size_t i = 0; i < 480; ++i) cleaned[i] = microphone[i];
        return true;
    }
};

void privacyPartialPrefix() {
    unsigned cases = 0;
    for (const auto rate : {8'000U, 44'100U, 48'000U, 192'000U})
    for (const auto channels : {1U, 2U}) for (const bool single : {false, true})
    for (const auto source : {AudioSource::microphone, AudioSource::systemRender}) {
        const auto frames = rate / 100;
        for (const auto prefix : {0U, 1U, frames / 2, frames - 1, frames}) {
            AudioNormalizer actual, reference;
            std::uint64_t position = 0, emitted = 0;
            for (unsigned stage = 0; stage < 3; ++stage) {
                const auto end = position + frames;
                while (position < end) {
                    const auto count = single ? 1U : frames;
                    auto input = batch(0, count * channels, rate);
                    input.source = source;
                    input.channels = static_cast<std::uint16_t>(channels);
                    input.microphonePrivacyEpoch = 2;
                    for (std::size_t i = 0; i < input.samples.size(); ++i)
                        input.samples[i] = 0.2F + static_cast<float>((position * channels + i) % 53) * 0.001F;
                    auto ordinary = input;
                    if (source == AudioSource::systemRender) {
                        input.microphoneSuppressedPrefixFrames = std::numeric_limits<std::uint32_t>::max();
                    } else if (stage == 1 && position < frames + prefix) {
                        input.microphoneSuppressedPrefixFrames = static_cast<std::uint32_t>(
                            std::min<std::uint64_t>(count, frames + prefix - position));
                    }
                    const auto qpc = (position * 10'000'000 + rate / 2) / rate;
                    AudioBatch output, expected;
                    assert(reference.normalize(std::move(ordinary), qpc, expected));
                    assert(actual.normalize(std::move(input), qpc, output));
                    assert(output.samples.size() == expected.samples.size());
                    assert(output.ptsFrames == expected.ptsFrames &&
                        output.normalizedFrameOffset == emitted &&
                        output.routeGeneration == expected.routeGeneration &&
                        output.clockDomain == expected.clockDomain && output.channels == 1 &&
                        output.sampleRate == 48'000 && output.microphoneSuppressedPrefixFrames == 0);
                    for (std::size_t i = 0; i < output.samples.size(); ++i) {
                        // Check the source position, not a rounded count of output
                        // prefix frames. A blend starting in old data is all zero.
                        const auto left = (emitted + i) * rate / 48'000;
                        const auto firstOld = frames - (rate == 48'000 ? 0U : 1U);
                        const bool old = source == AudioSource::microphone && prefix != 0 &&
                            left >= firstOld && left < frames + prefix;
                        assert(std::abs(output.samples[i] - (old ? 0.0F : expected.samples[i])) < 0.00001F &&
                            "partial_privacy_prefix_must_not_blend_or_mute_fresh_suffix");
                    }
                    emitted += output.samples.size();
                    position += count;
                }
            }
            const auto expectedCount = rate == 48'000 ? 1440U :
                ((3 * frames - 1) * 48'000 + rate - 1) / rate;
            assert(actual.healthy() && emitted == expectedCount);
            ++cases;
        }
    }
    unsigned invalid = 0;
    for (const bool started : {false, true}) for (unsigned mutation = 0; mutation < 8; ++mutation) {
        AudioNormalizer broken;
        AudioBatch output;
        if (started) assert(broken.normalize(batch(0, 480), 0, output));
        auto input = batch(0, 480);
        input.source = AudioSource::microphone;
        input.microphoneSuppressedPrefixFrames = 100;
        switch (mutation) {
        case 0: input.microphoneSuppressedPrefixFrames = 481; break;
        case 1: input.samples[0] = std::numeric_limits<float>::quiet_NaN(); break;
        case 2: input.samples[99] = std::numeric_limits<float>::infinity(); break;
        case 3: input.samples[100] = std::numeric_limits<float>::quiet_NaN(); break;
        case 4: input.sampleRate = 0; break;
        case 5: input.routeGeneration = 0; break;
        case 6: input.clockDomain = 0; break;
        case 7: input.discontinuity = true; break;
        }
        assert(!broken.normalize(std::move(input), started ? 100'000 : 0, output));
        assert(!broken.healthy() && output.samples.empty());
        assert(!broken.normalize(batch(0, 480), 200'000, output));
        ++invalid;
    }
    std::printf("privacy_prefix cases=%u invalid=%u\n", cases, invalid);
}

void privacyResamplerBoundary() {
    bool allCorrect = true;
    for (const auto source : {AudioSource::microphone, AudioSource::systemRender})
    for (const auto rate : {44'100U, 48'000U}) for (const bool single : {false, true})
    for (const bool pausePacket : {false, true}) {
        AudioNormalizer normalizer;
        std::uint64_t inputPosition = 0, outputPosition = 0;
        bool correct = true, audioCorrect = true;
        std::vector<float> prefix;
        for (unsigned stage = 0; stage < 4; ++stage) {
            const auto epoch = stage == 0 ? 0ULL : stage == 1 && pausePacket ? 1ULL : 2ULL;
            const auto total = rate / 100;
            std::vector<float> samples;
            const auto start = inputPosition;
            while (inputPosition < start + total) {
                const auto count = single ? 1U : total;
                auto input = batch(0, count, rate);
                input.source = source;
                input.microphonePrivacyEpoch = epoch;
                input.microphoneSuppressed = source == AudioSource::systemRender; // Must be ignored.
                AudioBatch output;
                const auto qpc = static_cast<std::uint64_t>(std::llround(inputPosition * 10'000'000.0 / rate));
                assert(normalizer.normalize(std::move(input), qpc, output));
                assert(output.normalizedFrameOffset == outputPosition && output.ptsFrames == static_cast<std::int64_t>(outputPosition));
                correct = correct && output.microphonePrivacyEpoch ==
                    (source == AudioSource::microphone ? std::optional<std::uint64_t>{epoch} : std::nullopt);
                correct = correct && output.microphoneSuppressed == (source == AudioSource::microphone && epoch == 1);
                outputPosition += output.samples.size();
                samples.insert(samples.end(), output.samples.begin(), output.samples.end());
                inputPosition += count;
            }
            assert(samples.size() == (stage == 0 && rate == 44'100 ? 479U : 480U));
            for (std::size_t index = 0; index < samples.size(); ++index) {
                const bool oldTail = rate == 44'100 && index == 0 &&
                    (stage == 1 || (stage == 2 && pausePacket));
                const auto expected = source == AudioSource::microphone && (epoch == 1 || oldTail) ? 0.0F : 0.25F;
                audioCorrect = audioCorrect && std::abs(samples[index] - expected) < 0.00001F;
            }
            if (stage == 0) prefix = samples;
            for (const auto value : prefix) assert(value == 0.25F);
        }
        assert(normalizer.healthy() && outputPosition == (rate == 44'100 ? 1919U : 1920U));
        correct = correct && audioCorrect;
        std::printf("privacy_resampler microphone=%d rate=%u single=%d paused_packet=%d correct=%d audio=%d\n",
            source == AudioSource::microphone, rate, single, pausePacket, correct, audioCorrect);
        allCorrect = allCorrect && correct;
    }
    std::fflush(stdout);
    assert(allCorrect);
    // Privacy must not make invalid raw input acceptable, before or after startup.
    for (const bool started : {false, true}) for (unsigned mutation = 0; mutation < 10; ++mutation) {
        AudioNormalizer broken;
        AudioBatch output;
        if (started) assert(broken.normalize(batch(0, 480), 0, output));
        auto input = batch(0, 480);
        input.source = AudioSource::microphone;
        input.microphonePrivacyEpoch = 1;
        input.microphoneSuppressed = true;
        switch (mutation) {
        case 0: input.samples[0] = std::numeric_limits<float>::quiet_NaN(); break;
        case 1: input.samples[0] = std::numeric_limits<float>::infinity(); break;
        case 2: input.sampleRate = 0; break;
        case 3: input.channels = 0; break;
        case 4: input.routeGeneration = 0; break;
        case 5: input.clockDomain = 0; break;
        case 6: input.discontinuity = true; break;
        case 7: input.samples.clear(); break;
        case 8: input.channels = 7; break;
        case 9: input.samples.resize(4801); break;
        }
        assert(!broken.normalize(std::move(input), started ? 100'000 : 0, output));
        assert(!broken.healthy() && !broken.normalize(batch(0, 480), 200'000, output));
    }
}

void pcmDecodingAndTimelineEdgeRegressions() {
    std::vector<float> out;
    // Empty/null/unsupported inputs reject cleanly without leaving garbage.
    assert(!WasapiCaptureWorker::decodePcmSamples(PcmSampleFormat::unsupported, nullptr, 4, out));
    assert(!WasapiCaptureWorker::decodePcmSamples(PcmSampleFormat::pcm16, nullptr, 4, out));
    assert(WasapiCaptureWorker::decodePcmSamples(PcmSampleFormat::pcm16, nullptr, 0, out) && out.empty());

    // Undersized destination must reject cleanly without allocating.
    assert(!WasapiCaptureWorker::decodePcmSamples(PcmSampleFormat::float32, &out, 1, out));

    // Float32 passthrough.
    const float floats[]{-1.0F, 0.25F, 0.5F, 1.0F};
    out.assign(4, 0.0F);
    assert(WasapiCaptureWorker::decodePcmSamples(PcmSampleFormat::float32, floats, 4, out));
    assert(out.size() == 4 && std::abs(out[0] - (-1.0F)) < 1e-6F && std::abs(out[1] - 0.25F) < 1e-6F);

    // Signed 16-bit PCM.
    const std::int16_t pcm16[]{0, 16384, -32768};
    out.assign(3, 0.0F);
    assert(WasapiCaptureWorker::decodePcmSamples(PcmSampleFormat::pcm16, pcm16, 3, out));
    assert(out.size() == 3 && std::abs(out[0]) < 1e-6F &&
           std::abs(out[1] - 0.5F) < 1e-4F && std::abs(out[2] - (-1.0F)) < 1e-4F);

    // Packed 24-bit little-endian PCM (0, +0.5, -1.0).
    const std::uint8_t pcm24[]{
        0x00, 0x00, 0x00,
        0x00, 0x00, 0x40,
        0x00, 0x00, 0x80,
    };
    out.assign(3, 0.0F);
    assert(WasapiCaptureWorker::decodePcmSamples(PcmSampleFormat::pcm24, pcm24, 3, out));
    assert(out.size() == 3 && std::abs(out[0]) < 1e-6F &&
           std::abs(out[1] - 0.5F) < 1e-6F && std::abs(out[2] - (-1.0F)) < 1e-6F);

    // Signed 32-bit PCM (including 24-in-32 left-justified streams).
    const std::int32_t pcm32[]{0, 1073741824, std::numeric_limits<std::int32_t>::min()};
    out.assign(3, 0.0F);
    assert(WasapiCaptureWorker::decodePcmSamples(PcmSampleFormat::pcm32, pcm32, 3, out));
    assert(out.size() == 3 && std::abs(out[0]) < 1e-6F &&
           std::abs(out[1] - 0.5F) < 1e-6F && std::abs(out[2] - (-1.0F)) < 1e-6F);

    // Deque-backed timeline must handle batches wholly preceding commonStartPts_,
    // overlapping batches across commonStartPts_, and paused microphone intervals.
    PassthroughAec aec;
    RecordingAudioTimeline timeline(aec);
    auto earlyMic = batch(0, 480);
    earlyMic.source = AudioSource::microphone;
    assert(timeline.push(std::move(earlyMic)));
    auto overlapMic = batch(480, 960);
    overlapMic.source = AudioSource::microphone;
    overlapMic.normalizedFrameOffset = 480;
    assert(timeline.push(std::move(overlapMic)));
    auto sysStart = batch(960, 480);
    sysStart.source = AudioSource::systemRender;
    assert(timeline.push(std::move(sysStart)));
    const auto firstBlock = timeline.takeFrames();
    assert(firstBlock.size() == 1 && firstBlock[0].ptsFrames == 960);
    timeline.setMicrophonePaused(true);
    auto pausedMic = batch(1440, 480);
    pausedMic.source = AudioSource::microphone;
    pausedMic.normalizedFrameOffset = 1440;
    assert(timeline.push(std::move(pausedMic)));
    auto sysNext = batch(1440, 480);
    sysNext.source = AudioSource::systemRender;
    sysNext.normalizedFrameOffset = 480;
    assert(timeline.push(std::move(sysNext)));
    const auto pausedBlock = timeline.takeFrames();
    assert(pausedBlock.size() == 1 && pausedBlock[0].ptsFrames == 1440);
    assert(std::all_of(pausedBlock[0].microphone.begin(), pausedBlock[0].microphone.end(), [](float s) { return s == 0.0F; }));
    assert(timeline.healthy());
}

void pipeline(std::uint32_t microphoneRate, int ppm, bool singleSample = false) {
    PassthroughAec aec;
    TimelineLimits limits;
    // Exact clocks must not need timeline repair for resampler partitioning.
    if (ppm == 0) limits.clockRecoveryFrames = 0;
    RecordingAudioTimeline timeline(aec, limits);
    ClockMapper clocks[2];
    AudioNormalizer normalizers[2];
    std::uint64_t positions[2]{};
    std::uint32_t packets[2]{};
    constexpr std::uint64_t epoch = 1'000'000'000;
    std::int64_t previousPts = -1;
    std::size_t outputBlocks = 0;
    const auto rate = [&](int source) { return source == 0 ? 48'000U : microphoneRate; };
    const auto qpc = [&](int source) {
        const auto factor = 1.0 + (source == 0 ? ppm : -ppm) * 0.000001;
        return epoch + (source == 0 ? 0 : 100'000) + static_cast<std::uint64_t>(std::llround(
            static_cast<double>(positions[source]) * 10'000'000 / (rate(source) * factor)));
    };
    while (positions[0] < 3 * rate(0) || positions[1] < 3 * rate(1)) {
        const int source = positions[0] >= 3 * rate(0) ? 1 :
            positions[1] >= 3 * rate(1) ? 0 : qpc(0) <= qpc(1) ? 0 : 1;
        const auto hz = rate(source);
        const std::uint32_t sizes[]{1, 2, hz / 100 - 3, hz / 100, hz / 50};
        const auto count = static_cast<std::uint32_t>(std::min<std::uint64_t>(
            singleSample ? 1 : sizes[packets[source]++ % 5], 3 * hz - positions[source]));
        const auto mapping = clocks[source].observe({qpc(source),
            positions[source] + (source == 0 ? 20'000 : 700), hz, 0, count});
        assert(mapping.valid);
        auto input = batch(0, count, hz);
        input.source = source == 0 ? AudioSource::systemRender : AudioSource::microphone;
        AudioBatch output;
        assert(normalizers[source].normalize(std::move(input), mapping.qpc100ns, output));
        if (!output.samples.empty()) {
            const auto pts = output.ptsFrames;
            const auto countOut = output.samples.size();
            const auto accepted = timeline.push(std::move(output));
            if (!accepted) std::fprintf(stderr, "pipeline rate=%u ppm=%d source=%d input=%llu pts=%lld count=%zu fault=%d\n",
                hz, ppm, source, static_cast<unsigned long long>(positions[source]),
                static_cast<long long>(pts), countOut, static_cast<int>(timeline.fault()));
            assert(accepted);
            for (const auto& frame : timeline.takeFrames()) {
                if (previousPts >= 0) assert(frame.ptsFrames == previousPts + 480);
                else assert(frame.ptsFrames >= 4'800'480 && frame.ptsFrames <= 4'800'482);
                previousPts = frame.ptsFrames;
                assert(std::all_of(frame.system.begin(), frame.system.end(), [](float sample) {
                    return std::abs(sample - 0.25F) < 0.00001F;
                }));
                ++outputBlocks;
            }
        }
        positions[source] += count;
    }
    assert(timeline.healthy() && outputBlocks >= 297 && outputBlocks <= 300);
}
}

int main(int argc, char** argv) {
    privacyPartialPrefix();
    if (argc == 2 && std::string_view(argv[1]) == "--privacy-prefix") return 0;
    privacyResamplerBoundary();
    if (argc == 2 && std::string_view(argv[1]) == "--privacy-resampler") return 0;
    sourceClockRegressions();
    pcmDecodingAndTimelineEdgeRegressions();
    for (const auto epoch : {0ULL, 113ULL, 1'000'000'113ULL}) {
        const auto whole = partitioned({882}, epoch);
        for (const auto& sizes : {std::vector<std::size_t>{441, 441},
                                  std::vector<std::size_t>{1, 2, 37, 101, 1, 300, 440}}) {
            const auto split = partitioned(sizes, epoch);
            assert(split.size() == whole.size());
            for (std::size_t i = 0; i < split.size(); ++i)
                assert(std::abs(split[i] - whole[i]) < 0.00001F);
        }
    }
    // PTS jitter belongs to the shared timeline, not resampler phase.
    AudioNormalizer jitter;
    AudioBatch jitterOutput;
    assert(jitter.normalize(batch(0, 480), 0, jitterOutput));
    assert(jitter.normalize(batch(0, 480), 100'417, jitterOutput));
    assert(jitterOutput.ptsFrames == 482 && jitterOutput.samples.size() == 480);
    AudioNormalizer channels;
    assert(channels.normalize(batch(0, 480), 0, jitterOutput));
    auto stereoChange = batch(0, 960);
    stereoChange.channels = 2;
    assert(!channels.normalize(std::move(stereoChange), 100'000, jitterOutput));
    for (const bool started : {false, true}) {
        AudioNormalizer broken;
        if (started) assert(broken.normalize(batch(0, 480), 0, jitterOutput));
        auto flagged = batch(started ? 480 : 0, 480);
        flagged.discontinuity = true;
        assert(!broken.normalize(std::move(flagged), started ? 100'000 : 0, jitterOutput));
        assert(!broken.healthy());
    }

    AudioNormalizer normalizer;
    AudioBatch input;
    input.source = AudioSource::microphone;
    input.sampleRate = 44'100;
    input.channels = 2;
    input.ptsFrames = 0;
    input.clockDomain = 1;
    input.routeGeneration = 1;
    input.samples.resize(441 * 2);
    for (std::size_t frame = 0; frame < 441; ++frame) {
        input.samples[frame * 2] = 0.25F;
        input.samples[frame * 2 + 1] = 0.5F;
    }
    AudioBatch output;
    assert(normalizer.normalize(std::move(input), 0, output));
    assert(normalizer.healthy());
    assert(output.sampleRate == 48'000 && output.channels == 1);
    assert(output.samples.size() == 479);
    assert(std::all_of(output.samples.begin(), output.samples.end(), [](float sample) {
        return std::isfinite(sample) && std::abs(sample - 0.375F) < 0.001F;
    }));

    AudioNormalizer nativeRate;
    AudioBatch first;
    first.source = AudioSource::systemRender;
    first.sampleRate = 48'000;
    first.channels = 1;
    first.ptsFrames = 0;
    first.clockDomain = 1;
    first.routeGeneration = 1;
    first.samples.assign(480, 0.125F);
    AudioBatch firstOutput;
    assert(nativeRate.normalize(std::move(first), 0, firstOutput));
    assert(firstOutput.ptsFrames == 0 && firstOutput.samples.size() == 480);

    AudioBatch second;
    second.source = AudioSource::systemRender;
    second.sampleRate = 48'000;
    second.channels = 1;
    second.ptsFrames = 480;
    second.clockDomain = 1;
    second.routeGeneration = 1;
    second.samples.assign(480, 0.25F);
    AudioBatch secondOutput;
    assert(nativeRate.normalize(std::move(second), 100'000, secondOutput));
    assert(secondOutput.ptsFrames == 480 && secondOutput.samples.size() == 480);
    for (const auto rate : {44'100U, 48'000U})
        for (const int ppm : {-100, 0, 100}) pipeline(rate, ppm);
    pipeline(48'000, 100, true);
    return 0;
}
