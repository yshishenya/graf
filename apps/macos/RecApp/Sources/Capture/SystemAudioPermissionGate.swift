import Foundation
import TwoBrainRecShared

public struct SystemAudioPermissionGate: Sendable {
    public typealias Clock = @Sendable () -> Date

    private let clock: Clock

    public init(clock: @escaping Clock = Date.init) {
        self.clock = clock
    }

    public func evaluate(
        microphone: CapturePermissionState,
        systemAudio: CapturePermissionState,
        explicitDegradedAttempt: Bool = false
    ) -> SystemAudioPermissionGateResult {
        let snapshot = SystemAudioPermissionSnapshot(
            microphone: microphone,
            systemAudio: systemAudio,
            evaluatedAt: clock()
        )

        if snapshot.allowsAcceptedRecording {
            return SystemAudioPermissionGateResult(
                snapshot: snapshot,
                outcome: .accepted,
                presentation: nil,
                manifestFailureReason: .none
            )
        }

        let presentation = presentation(microphone: microphone, systemAudio: systemAudio)
        return SystemAudioPermissionGateResult(
            snapshot: snapshot,
            outcome: explicitDegradedAttempt ? .degradedAttempt : .blocked,
            presentation: presentation,
            manifestFailureReason: .permissionDenied
        )
    }

    private func presentation(
        microphone: CapturePermissionState,
        systemAudio: CapturePermissionState
    ) -> SystemAudioPermissionPresentation {
        if microphone == .stale || systemAudio == .stale {
            return SystemAudioPermissionPresentation(
                title: GrafL10n.tr("permissionGate.stale.title"),
                message: GrafL10n.tr("permissionGate.stale.message"),
                recoveryAction: .retryPermissionCheck
            )
        }

        let micMissing = microphone != .granted
        let systemMissing = systemAudio != .granted

        if micMissing && systemMissing {
            return SystemAudioPermissionPresentation(
                title: GrafL10n.tr("permissionGate.both.title"),
                message: GrafL10n.tr("permissionGate.both.message"),
                recoveryAction: .grantBoth
            )
        }
        if micMissing {
            return SystemAudioPermissionPresentation(
                title: GrafL10n.tr("permissionGate.mic.title"),
                message: GrafL10n.tr("permissionGate.mic.message"),
                recoveryAction: .grantMicrophone
            )
        }
        if systemMissing {
            return SystemAudioPermissionPresentation(
                title: GrafL10n.tr("permissionGate.systemAudio.title"),
                message: GrafL10n.tr("permissionGate.systemAudio.message"),
                recoveryAction: .grantSystemAudio
            )
        }
        return SystemAudioPermissionPresentation(
            title: GrafL10n.tr("permissionGate.stale.title"),
            message: GrafL10n.tr("permissionGate.stale.message"),
            recoveryAction: .retryPermissionCheck
        )
    }
}
