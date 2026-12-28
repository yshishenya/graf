import Foundation
import TwoBrainRecShared

/// Что показывает и разрешает меню «Запись» в каждом состоянии записи.
/// Правила повторяют каноническую матрицу F294: остановка доступна, пока запись
/// идёт или начинается, и недоступна при сохранении и без записи.
struct RecordingMenuState: Equatable {
    static var startTitle: String { SystemAudioStatusLabels.recordButtonTitle }
    static var stopTitle: String { SystemAudioStatusLabels.stopButtonTitle }
    static var muteTitle: String { SystemAudioStatusLabels.pauseButtonTitle }
    static var unmuteTitle: String { SystemAudioStatusLabels.resumeButtonTitle }

    var canStart: Bool
    var canStop: Bool
    var canToggleMicrophone: Bool
    /// Действие, которое выполнит пункт микрофона, когда он доступен.
    var microphoneAction: DesktopControlAction
    var microphoneTitle: String

    @MainActor
    static func resolve(_ snapshot: DesktopControlSnapshot) -> RecordingMenuState {
        let canStart = !snapshot.active && !snapshot.transitioning
        let canStop = !snapshot.stopping && (snapshot.active || snapshot.transitioning)

        var microphoneAction = DesktopControlAction.pause
        var canToggleMicrophone = false
        if let session = snapshot.session, !snapshot.transitioning {
            if CaptureStatusItem.shouldEnableResumeButton(for: session, pauseDisabled: false) {
                microphoneAction = .resume
                canToggleMicrophone = true
            } else if CaptureStatusItem.shouldEnablePauseButton(for: session, pauseDisabled: false) {
                canToggleMicrophone = true
            }
        }
        return RecordingMenuState(
            canStart: canStart,
            canStop: canStop,
            canToggleMicrophone: canToggleMicrophone,
            microphoneAction: microphoneAction,
            microphoneTitle: microphoneAction == .resume ? unmuteTitle : muteTitle
        )
    }
}
