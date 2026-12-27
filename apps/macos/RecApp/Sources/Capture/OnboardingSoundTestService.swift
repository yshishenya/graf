import AVFoundation
import Foundation
import TwoBrainRecShared

/// Эфемерная 10-секундная проверка звука в мастере онбординга.
/// Никогда не создаёт файл записи, не ставит ничего в очередь загрузки
/// и не вызывает предупреждение «Записи короче 30 секунд не сохраняются».
@MainActor
public final class OnboardingSoundTestService: ObservableObject {
    @Published public private(set) var isMicrophoneListening = false
    @Published public private(set) var microphoneLevel: Double = 0
    @Published public private(set) var microphoneDetected = false
    @Published public private(set) var isTestingSystemAudio = false
    @Published public private(set) var systemAudioDetected = false
    @Published public private(set) var statusNote: String?

    private var micEngine: AVAudioEngine?
    private var playbackEngine: AVAudioEngine?
    private var autoStopTask: Task<Void, Never>?

    public init() {}

    public func startMicrophoneCheck() {
        stopMicrophoneCheck()
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
            statusNote = GrafL10n.tr("soundTest.needMicPermission")
            return
        }
        let engine = AVAudioEngine()
        let inputNode = engine.inputNode
        let format = inputNode.outputFormat(forBus: 0)
        guard format.channelCount > 0, format.sampleRate > 0 else {
            statusNote = GrafL10n.tr("soundTest.micOpenFailed")
            return
        }
        inputNode.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            guard let channelData = buffer.floatChannelData else { return }
            let frameLength = Int(buffer.frameLength)
            guard frameLength > 0 else { return }
            let samples = channelData[0]
            var sum: Float = 0
            for idx in 0..<frameLength {
                let s = samples[idx]
                sum += s * s
            }
            let rms = Double(sqrt(sum / Float(frameLength)))
            let normalized = min(1.0, rms * 8.0)
            Task { @MainActor [weak self] in
                guard let self, self.isMicrophoneListening else { return }
                self.microphoneLevel = normalized
                if normalized >= 0.08 {
                    self.microphoneDetected = true
                }
            }
        }
        do {
            try engine.start()
            micEngine = engine
            isMicrophoneListening = true
            statusNote = nil
            autoStopTask?.cancel()
            autoStopTask = Task { [weak self] in
                try? await Task.sleep(for: .seconds(30))
                await MainActor.run {
                    self?.stopMicrophoneCheck()
                }
            }
        } catch {
            inputNode.removeTap(onBus: 0)
            statusNote = GrafL10n.tr("soundTest.micStartFailed")
        }
    }

    public func stopMicrophoneCheck() {
        autoStopTask?.cancel()
        autoStopTask = nil
        if let engine = micEngine {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
            micEngine = nil
        }
        isMicrophoneListening = false
        microphoneLevel = 0
    }

    /// Проигрывает короткий мягкий тестовый сигнал (1,2 сек) в системный вывод
    /// и проверяет, что ScreenCaptureKit готов захватывать системный звук.
    public func runSystemAudioCheck(authorizer: SystemAudioPermissionAuthorizing) async {
        guard !isTestingSystemAudio else { return }
        isTestingSystemAudio = true
        statusNote = nil
        defer { isTestingSystemAudio = false }

        playTestChime()
        let verified = await authorizer.verifyCurrentPermission()
        try? await Task.sleep(for: .milliseconds(900))
        if verified == .granted {
            systemAudioDetected = true
            statusNote = GrafL10n.tr("soundTest.systemAudioReady")
        } else if verified == .stale {
            systemAudioDetected = false
            statusNote = GrafL10n.tr("soundTest.systemAudioStale")
        } else {
            systemAudioDetected = false
            statusNote = GrafL10n.tr("soundTest.systemAudioUnavailable")
        }
    }

    public func stopAll() {
        stopMicrophoneCheck()
        playbackEngine?.stop()
        playbackEngine = nil
    }

    private func playTestChime() {
        playbackEngine?.stop()
        let engine = AVAudioEngine()
        let player = AVAudioPlayerNode()
        engine.attach(player)
        let sampleRate: Double = 44_100
        let duration: Double = 0.85
        let frameCount = AVAudioFrameCount(sampleRate * duration)
        guard let format = AVAudioFormat(standardFormatWithSampleRate: sampleRate, channels: 1),
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frameCount) else {
            return
        }
        buffer.frameLength = frameCount
        if let samples = buffer.floatChannelData?[0] {
            for i in 0..<Int(frameCount) {
                let t = Double(i) / sampleRate
                let freq = t < 0.42 ? 523.25 : 659.25
                let localT = t < 0.42 ? (t / 0.42) : ((t - 0.42) / 0.43)
                let env = sin(.pi * min(max(localT, 0), 1))
                samples[i] = Float(0.18 * env * sin(2.0 * .pi * freq * t))
            }
        }
        engine.connect(player, to: engine.mainMixerNode, format: format)
        do {
            try engine.start()
            player.scheduleBuffer(buffer) { [weak self, weak engine] in
                Task { @MainActor [weak self, weak engine] in
                    guard let self, let engine, self.playbackEngine === engine else { return }
                    engine.stop()
                    self.playbackEngine = nil
                }
            }
            player.play()
            playbackEngine = engine
        } catch {
            engine.stop()
        }
    }
}
