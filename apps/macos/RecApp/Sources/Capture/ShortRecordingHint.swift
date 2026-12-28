import Foundation
import TwoBrainRecShared

/// Подсказка «запись короче 30 секунд не сохраняется».
///
/// Раньше человек узнавал об этом только после остановки. Теперь подсказка видна
/// рядом с таймером и в плашке записи, пока запись еще короткая. Она ничего не
/// блокирует и не меняет правило сохранения: остановить запись можно в любой момент.
public enum ShortRecordingHint {
    public static let thresholdSeconds = Int(LocalRecordingManifest.shortRecordingThresholdSeconds)

    /// Запас на задержку запуска: срок считается по звуку, а таймер идет с начала сеанса.
    /// Подсказка живет чуть дольше порога, чтобы не пропасть раньше, чем запись станет сохраняемой.
    public static let graceSeconds = 3

    public static var text: String {
        GrafL10n.format("shortHint.text", ["seconds": "\(thresholdSeconds)"])
    }
    public static var compactText: String {
        GrafL10n.format("shortHint.compact", ["seconds": "\(thresholdSeconds)"])
    }

    public static func isShown(for session: CaptureSession, now: Date) -> Bool {
        switch session.state {
        case .active, .paused, .degraded:
            break
        case .idle, .detecting, .ready, .starting, .stopping, .stopped, .failed, .finalized:
            return false
        }
        let elapsed = session.startedAt.map { now.timeIntervalSince($0) } ?? 0
        return elapsed < Double(thresholdSeconds + graceSeconds)
    }
}
