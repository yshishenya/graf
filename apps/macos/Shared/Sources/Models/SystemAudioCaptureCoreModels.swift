import Foundation

public enum CapturePermissionState: String, Codable, Sendable {
    case unknown
    case granted
    case denied
    case restricted
    case stale
}

public enum SystemAudioCaptureScopeKind: String, Codable, Sendable {
    case application
    case window
    case display
}

public enum CaptureScopeApprovalMode: String, Codable, Sendable {
    case manualSelection
    case userConfirmedSuggestedScope
    case priorUserAuthorization
}

public enum CaptureScopeEligibleReason: String, Codable, Sendable {
    case approvedMeetingApp
    case approvedBrowserMeeting
    case manualMeetingScope
}

public enum AudioCaptureSourceKind: String, Codable, Sendable {
    case microphone
    case systemAudio
    case canonicalMix = "canonical_mix"
}

public enum PhysicalWorkingDeviceKind: String, Codable, Sendable {
    case physical
    case otherVirtual = "other_virtual"
    case aggregate
    case multiOutput = "multi_output"
    case bluetooth
    case unknown
}

public enum CaptureHealthPhase: String, Codable, Sendable {
    case idle
    case activeRecording
    case stop
    case quit
}

public enum CaptureHealthGateStatus: String, Codable, Sendable {
    case passed
    case degraded
    case failed
    case blocked
}

public struct CaptureScopeApproval: Codable, Equatable, Sendable {
    public var scopeApprovalId: String
    public var scopeKind: SystemAudioCaptureScopeKind
    public var sourceDisplayName: String
    public var approvedBy: String
    public var approvedAt: Date
    public var approvalMode: CaptureScopeApprovalMode
    public var eligibleReason: CaptureScopeEligibleReason
    public var notTriggerForBackgroundAudio: Bool

    public init(
        scopeApprovalId: String,
        scopeKind: SystemAudioCaptureScopeKind,
        sourceDisplayName: String,
        approvedBy: String = "user",
        approvedAt: Date,
        approvalMode: CaptureScopeApprovalMode,
        eligibleReason: CaptureScopeEligibleReason,
        notTriggerForBackgroundAudio: Bool = true
    ) {
        self.scopeApprovalId = scopeApprovalId
        self.scopeKind = scopeKind
        self.sourceDisplayName = sourceDisplayName
        self.approvedBy = approvedBy
        self.approvedAt = approvedAt
        self.approvalMode = approvalMode
        self.eligibleReason = eligibleReason
        self.notTriggerForBackgroundAudio = notTriggerForBackgroundAudio
    }

    public var isAcceptedForMeetingRecording: Bool {
        approvedBy == "user" && notTriggerForBackgroundAudio
    }
}

public struct SystemAudioCaptureSession: Codable, Equatable, Sendable {
    public var sessionId: String
    public var permissionState: CapturePermissionState
    public var scopeApprovalId: String?
    public var scopeKind: SystemAudioCaptureScopeKind
    public var sourceDisplayName: String
    public var startedAt: Date?
    public var stoppedAt: Date?
    public var monotonicStartMs: Int?
    public var monotonicStopMs: Int?
    public var sampleRate: Double
    public var channelCount: Int
    public var frameCount: Int64
    public var droppedFrameCount: Int64
    public var silentFrameCount: Int64
    public var protectedFrameCount: Int64
    public var lastFrameAt: Date?
    public var failureReason: LocalRecordingFailureReason

    public init(
        sessionId: String,
        permissionState: CapturePermissionState,
        scopeApprovalId: String? = nil,
        scopeKind: SystemAudioCaptureScopeKind,
        sourceDisplayName: String,
        startedAt: Date? = nil,
        stoppedAt: Date? = nil,
        monotonicStartMs: Int? = nil,
        monotonicStopMs: Int? = nil,
        sampleRate: Double = 0,
        channelCount: Int = 0,
        frameCount: Int64 = 0,
        droppedFrameCount: Int64 = 0,
        silentFrameCount: Int64 = 0,
        protectedFrameCount: Int64 = 0,
        lastFrameAt: Date? = nil,
        failureReason: LocalRecordingFailureReason = .none
    ) {
        self.sessionId = sessionId
        self.permissionState = permissionState
        self.scopeApprovalId = scopeApprovalId
        self.scopeKind = scopeKind
        self.sourceDisplayName = sourceDisplayName
        self.startedAt = startedAt
        self.stoppedAt = stoppedAt
        self.monotonicStartMs = monotonicStartMs
        self.monotonicStopMs = monotonicStopMs
        self.sampleRate = sampleRate
        self.channelCount = channelCount
        self.frameCount = frameCount
        self.droppedFrameCount = droppedFrameCount
        self.silentFrameCount = silentFrameCount
        self.protectedFrameCount = protectedFrameCount
        self.lastFrameAt = lastFrameAt
        self.failureReason = failureReason
    }

    public var canBeAccepted: Bool {
        permissionState == .granted &&
            scopeApprovalId != nil &&
            frameCount > 0 &&
            failureReason == .none
    }
}

public struct MicrophoneCaptureSession: Codable, Equatable, Sendable {
    public var sessionId: String
    public var permissionState: CapturePermissionState
    public var inputDeviceId: String?
    public var inputDisplayName: String
    public var startedAt: Date?
    public var stoppedAt: Date?
    public var monotonicStartMs: Int?
    public var monotonicStopMs: Int?
    public var sampleRate: Double
    public var channelCount: Int
    public var frameCount: Int64
    public var droppedFrameCount: Int64
    public var silentFrameCount: Int64
    public var lastFrameAt: Date?
    public var failureReason: LocalRecordingFailureReason

    public init(
        sessionId: String,
        permissionState: CapturePermissionState,
        inputDeviceId: String? = nil,
        inputDisplayName: String,
        startedAt: Date? = nil,
        stoppedAt: Date? = nil,
        monotonicStartMs: Int? = nil,
        monotonicStopMs: Int? = nil,
        sampleRate: Double = 0,
        channelCount: Int = 0,
        frameCount: Int64 = 0,
        droppedFrameCount: Int64 = 0,
        silentFrameCount: Int64 = 0,
        lastFrameAt: Date? = nil,
        failureReason: LocalRecordingFailureReason = .none
    ) {
        self.sessionId = sessionId
        self.permissionState = permissionState
        self.inputDeviceId = inputDeviceId
        self.inputDisplayName = inputDisplayName
        self.startedAt = startedAt
        self.stoppedAt = stoppedAt
        self.monotonicStartMs = monotonicStartMs
        self.monotonicStopMs = monotonicStopMs
        self.sampleRate = sampleRate
        self.channelCount = channelCount
        self.frameCount = frameCount
        self.droppedFrameCount = droppedFrameCount
        self.silentFrameCount = silentFrameCount
        self.lastFrameAt = lastFrameAt
        self.failureReason = failureReason
    }

    public var canBeAccepted: Bool {
        permissionState == .granted && frameCount > 0 && failureReason == .none
    }
}

public enum RecordingMicrophoneSelectionMode: String, Codable, Sendable {
    case userSelected = "user_selected"
    case macOSDefaultFallback = "macos_default_fallback"
}

public enum RecordingMicrophoneSelectionResult: String, Codable, Sendable {
    case accepted
    case rejected
    case unavailable
}

public enum RecordingMicrophoneSelectionRejectionReason: String, Codable, Sendable {
    case unsupportedVirtualInput = "unsupported_virtual_input"
    case deviceUnavailable = "device_unavailable"
    case inputIdentityUnproven = "input_identity_unproven"

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let value = try container.decode(String.self)
        if value == "unsupported_self_routing_input" {
            self = .unsupportedVirtualInput
            return
        }
        guard let reason = Self(rawValue: value) else {
            throw DecodingError.dataCorruptedError(
                in: container,
                debugDescription: "Unknown microphone selection rejection reason"
            )
        }
        self = reason
    }
}

public struct RecordingMicrophoneSelection: Codable, Equatable, Sendable {
    public var selectionId: String
    public var mode: RecordingMicrophoneSelectionMode
    public var inputDeviceId: String?
    public var inputDisplayName: String?
    public var deviceClass: PhysicalDeviceClass?
    public var workingDeviceKind: PhysicalWorkingDeviceKind?
    public var selectionResult: RecordingMicrophoneSelectionResult
    public var rejectionReason: RecordingMicrophoneSelectionRejectionReason?
    public var resolvedAt: Date
    public var diagnosticSafe: Bool

    public init(
        selectionId: String,
        mode: RecordingMicrophoneSelectionMode,
        inputDeviceId: String? = nil,
        inputDisplayName: String? = nil,
        deviceClass: PhysicalDeviceClass? = nil,
        workingDeviceKind: PhysicalWorkingDeviceKind? = nil,
        selectionResult: RecordingMicrophoneSelectionResult,
        rejectionReason: RecordingMicrophoneSelectionRejectionReason? = nil,
        resolvedAt: Date,
        diagnosticSafe: Bool = true
    ) {
        self.selectionId = selectionId
        self.mode = mode
        self.inputDeviceId = inputDeviceId
        self.inputDisplayName = inputDisplayName
        self.deviceClass = deviceClass
        self.workingDeviceKind = workingDeviceKind
        self.selectionResult = selectionResult
        self.rejectionReason = rejectionReason
        self.resolvedAt = resolvedAt
        self.diagnosticSafe = diagnosticSafe
    }

    public var isAccepted: Bool {
        selectionResult == .accepted && diagnosticSafe
    }
}

public enum MicrophoneStreamKind: String, Codable, Sendable {
    case appOwnedSampleSource = "app_owned_sample_source"
    case historicalSource = "historical_source"

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        self = Self(rawValue: try container.decode(String.self)) ?? .historicalSource
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

public enum MicrophoneTimingConfidence: String, Codable, Sendable {
    case usable
    case degraded
    case missing
    case unknown
}

public enum MicrophoneSilenceStatus: String, Codable, Sendable {
    case audible
    case silent
    case clipped
    case notMeasured = "not_measured"
    case unknown
}

public enum FutureProcessingReadiness: String, Codable, Sendable {
    case readyForFutureProcessing = "ready_for_future_processing"
    case unproven
    case historicalPackage = "historical_package"
    case blocked

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        self = Self(rawValue: try container.decode(String.self)) ?? .historicalPackage
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

public struct AppOwnedMicrophoneStreamSession: Codable, Equatable, Sendable {
    public var sessionId: String
    public var selection: RecordingMicrophoneSelection
    public var permissionState: CapturePermissionState
    public var streamKind: MicrophoneStreamKind
    public var startedAt: Date?
    public var stoppedAt: Date?
    public var monotonicStartMs: Int?
    public var monotonicStopMs: Int?
    public var sampleRate: Double
    public var channelCount: Int
    public var writerSampleRate: Double
    public var writerChannelCount: Int
    public var frameCount: Int64
    public var droppedFrameCount: Int64
    public var silentFrameCount: Int64
    public var clippedFrameCount: Int64
    public var routeChangeCount: Int
    public var lastFrameAt: Date?
    public var failureReason: LocalRecordingFailureReason
    public var diagnosticSafe: Bool

    public init(
        sessionId: String,
        selection: RecordingMicrophoneSelection,
        permissionState: CapturePermissionState,
        streamKind: MicrophoneStreamKind,
        startedAt: Date? = nil,
        stoppedAt: Date? = nil,
        monotonicStartMs: Int? = nil,
        monotonicStopMs: Int? = nil,
        sampleRate: Double = 0,
        channelCount: Int = 0,
        writerSampleRate: Double = 0,
        writerChannelCount: Int = 0,
        frameCount: Int64 = 0,
        droppedFrameCount: Int64 = 0,
        silentFrameCount: Int64 = 0,
        clippedFrameCount: Int64 = 0,
        routeChangeCount: Int = 0,
        lastFrameAt: Date? = nil,
        failureReason: LocalRecordingFailureReason = .none,
        diagnosticSafe: Bool = true
    ) {
        self.sessionId = sessionId
        self.selection = selection
        self.permissionState = permissionState
        self.streamKind = streamKind
        self.startedAt = startedAt
        self.stoppedAt = stoppedAt
        self.monotonicStartMs = monotonicStartMs
        self.monotonicStopMs = monotonicStopMs
        self.sampleRate = sampleRate
        self.channelCount = channelCount
        self.writerSampleRate = writerSampleRate
        self.writerChannelCount = writerChannelCount
        self.frameCount = frameCount
        self.droppedFrameCount = droppedFrameCount
        self.silentFrameCount = silentFrameCount
        self.clippedFrameCount = clippedFrameCount
        self.routeChangeCount = routeChangeCount
        self.lastFrameAt = lastFrameAt
        self.failureReason = failureReason
        self.diagnosticSafe = diagnosticSafe
    }

    public var provesGraphReadiness: Bool {
        streamKind == .appOwnedSampleSource &&
            permissionState == .granted &&
            selection.isAccepted &&
            frameCount > 0 &&
            writerSampleRate == 16_000 &&
            writerChannelCount == 1 &&
            failureReason == .none &&
            diagnosticSafe
    }
}

public struct MicrophoneStreamHealth: Codable, Equatable, Sendable {
    public var gateStatus: CaptureHealthGateStatus
    public var failureReason: LocalRecordingFailureReason
    public var framesObserved: Bool
    public var timingConfidence: MicrophoneTimingConfidence
    public var silenceStatus: MicrophoneSilenceStatus
    public var lastLevel: Double?
    public var lastLevelAt: Date?
    public var cleanupReadiness: FutureProcessingReadiness
    public var evidenceCodes: [String]
    public var diagnosticSafe: Bool

    public init(
        gateStatus: CaptureHealthGateStatus,
        failureReason: LocalRecordingFailureReason,
        framesObserved: Bool,
        timingConfidence: MicrophoneTimingConfidence,
        silenceStatus: MicrophoneSilenceStatus,
        lastLevel: Double? = nil,
        lastLevelAt: Date? = nil,
        cleanupReadiness: FutureProcessingReadiness,
        evidenceCodes: [String] = [],
        diagnosticSafe: Bool = true
    ) {
        self.gateStatus = gateStatus
        self.failureReason = failureReason
        self.framesObserved = framesObserved
        self.timingConfidence = timingConfidence
        self.silenceStatus = silenceStatus
        self.lastLevel = lastLevel
        self.lastLevelAt = lastLevelAt
        self.cleanupReadiness = cleanupReadiness
        self.evidenceCodes = evidenceCodes
        self.diagnosticSafe = diagnosticSafe
    }
}

public struct SystemAudioPermissionSnapshot: Codable, Equatable, Sendable {
    public var microphone: CapturePermissionState
    public var systemAudio: CapturePermissionState
    public var evaluatedAt: Date

    public init(
        microphone: CapturePermissionState,
        systemAudio: CapturePermissionState,
        evaluatedAt: Date
    ) {
        self.microphone = microphone
        self.systemAudio = systemAudio
        self.evaluatedAt = evaluatedAt
    }

    public var allowsAcceptedRecording: Bool {
        microphone == .granted && systemAudio == .granted
    }
}

public enum SystemAudioPermissionOutcome: String, Codable, Sendable {
    case accepted
    case degradedAttempt
    case blocked
}

public enum SystemAudioPermissionRecoveryAction: String, Codable, Sendable {
    case grantMicrophone = "grant_microphone"
    case grantSystemAudio = "grant_system_audio"
    case grantBoth = "grant_both"
    case retryPermissionCheck = "retry_permission_check"
}

public struct SystemAudioPermissionPresentation: Codable, Equatable, Sendable {
    public var title: String
    public var message: String
    public var recoveryAction: SystemAudioPermissionRecoveryAction

    public init(
        title: String,
        message: String,
        recoveryAction: SystemAudioPermissionRecoveryAction
    ) {
        self.title = title
        self.message = message
        self.recoveryAction = recoveryAction
    }
}

public struct SystemAudioPermissionGateResult: Codable, Equatable, Sendable {
    public var snapshot: SystemAudioPermissionSnapshot
    public var outcome: SystemAudioPermissionOutcome
    public var presentation: SystemAudioPermissionPresentation?
    public var manifestFailureReason: LocalRecordingFailureReason

    public init(
        snapshot: SystemAudioPermissionSnapshot,
        outcome: SystemAudioPermissionOutcome,
        presentation: SystemAudioPermissionPresentation?,
        manifestFailureReason: LocalRecordingFailureReason
    ) {
        self.snapshot = snapshot
        self.outcome = outcome
        self.presentation = presentation
        self.manifestFailureReason = manifestFailureReason
    }

    public var allowsAcceptedRecording: Bool {
        outcome == .accepted && snapshot.allowsAcceptedRecording
    }

    public var allowsExplicitDegradedAttempt: Bool {
        outcome == .degradedAttempt
    }
}

public struct CaptureHealthSnapshot: Codable, Equatable, Sendable {
    public var recordingSessionId: String
    public var phase: CaptureHealthPhase
    public var sampledAt: Date
    public var coreaudiodCpuPercent: Double
    public var appCpuPercent: Double
    public var helperCpuPercent: Double
    public var memoryMb: Double
    public var durationDifferenceSeconds: Double
    public var micFrameCount: Int64
    public var incomingFrameCount: Int64
    public var droppedFrameCount: Int64
    public var silentFrameCount: Int64
    public var protectedFrameCount: Int64
    public var gateStatus: CaptureHealthGateStatus
    public var failureReason: LocalRecordingFailureReason

    public init(
        recordingSessionId: String,
        phase: CaptureHealthPhase,
        sampledAt: Date,
        coreaudiodCpuPercent: Double,
        appCpuPercent: Double,
        helperCpuPercent: Double = 0,
        memoryMb: Double = 0,
        durationDifferenceSeconds: Double = 0,
        micFrameCount: Int64 = 0,
        incomingFrameCount: Int64 = 0,
        droppedFrameCount: Int64 = 0,
        silentFrameCount: Int64 = 0,
        protectedFrameCount: Int64 = 0,
        gateStatus: CaptureHealthGateStatus = .passed,
        failureReason: LocalRecordingFailureReason = .none
    ) {
        self.recordingSessionId = recordingSessionId
        self.phase = phase
        self.sampledAt = sampledAt
        self.coreaudiodCpuPercent = coreaudiodCpuPercent
        self.appCpuPercent = appCpuPercent
        self.helperCpuPercent = helperCpuPercent
        self.memoryMb = memoryMb
        self.durationDifferenceSeconds = durationDifferenceSeconds
        self.micFrameCount = micFrameCount
        self.incomingFrameCount = incomingFrameCount
        self.droppedFrameCount = droppedFrameCount
        self.silentFrameCount = silentFrameCount
        self.protectedFrameCount = protectedFrameCount
        self.gateStatus = gateStatus
        self.failureReason = failureReason
    }

    public var appHelperCpuPercent: Double {
        appCpuPercent + helperCpuPercent
    }

    public var passesCaptureHealthGate: Bool {
        gateStatus == .passed
    }
}

public struct SystemAudioCPUGatePolicy: Codable, Equatable, Sendable {
    public var idleCoreaudiodMaxPercent: Double
    public var idleAppHelperMaxPercent: Double
    public var activeCoreaudiodMaxPercent: Double
    public var activeAppHelperMaxPercent: Double
    public var sustainedSampleCount: Int

    public init(
        idleCoreaudiodMaxPercent: Double = 5,
        idleAppHelperMaxPercent: Double = 5,
        activeCoreaudiodMaxPercent: Double = 10,
        activeAppHelperMaxPercent: Double = 25,
        sustainedSampleCount: Int = 3
    ) {
        self.idleCoreaudiodMaxPercent = idleCoreaudiodMaxPercent
        self.idleAppHelperMaxPercent = idleAppHelperMaxPercent
        self.activeCoreaudiodMaxPercent = activeCoreaudiodMaxPercent
        self.activeAppHelperMaxPercent = activeAppHelperMaxPercent
        self.sustainedSampleCount = max(1, sustainedSampleCount)
    }
}

public struct SystemAudioCPUSample: Codable, Equatable, Sendable {
    public var recordingSessionId: String
    public var phase: CaptureHealthPhase
    public var sampledAt: Date
    public var coreaudiodCpuPercent: Double
    public var appCpuPercent: Double
    public var helperCpuPercent: Double
    public var memoryMb: Double

    public init(
        recordingSessionId: String,
        phase: CaptureHealthPhase,
        sampledAt: Date,
        coreaudiodCpuPercent: Double,
        appCpuPercent: Double,
        helperCpuPercent: Double = 0,
        memoryMb: Double = 0
    ) {
        self.recordingSessionId = recordingSessionId
        self.phase = phase
        self.sampledAt = sampledAt
        self.coreaudiodCpuPercent = coreaudiodCpuPercent
        self.appCpuPercent = appCpuPercent
        self.helperCpuPercent = helperCpuPercent
        self.memoryMb = memoryMb
    }

    public var appHelperCpuPercent: Double {
        appCpuPercent + helperCpuPercent
    }
}

public struct SystemAudioCPUGateEvaluation: Codable, Equatable, Sendable {
    public var phase: CaptureHealthPhase
    public var sampleCount: Int
    public var gateStatus: CaptureHealthGateStatus
    public var failureReason: LocalRecordingFailureReason
    public var maxCoreaudiodCpuPercent: Double
    public var maxAppHelperCpuPercent: Double
    public var sustainedCoreaudiodExceeded: Bool
    public var sustainedAppHelperExceeded: Bool

    public init(
        phase: CaptureHealthPhase,
        sampleCount: Int,
        gateStatus: CaptureHealthGateStatus,
        failureReason: LocalRecordingFailureReason,
        maxCoreaudiodCpuPercent: Double,
        maxAppHelperCpuPercent: Double,
        sustainedCoreaudiodExceeded: Bool,
        sustainedAppHelperExceeded: Bool
    ) {
        self.phase = phase
        self.sampleCount = sampleCount
        self.gateStatus = gateStatus
        self.failureReason = failureReason
        self.maxCoreaudiodCpuPercent = maxCoreaudiodCpuPercent
        self.maxAppHelperCpuPercent = maxAppHelperCpuPercent
        self.sustainedCoreaudiodExceeded = sustainedCoreaudiodExceeded
        self.sustainedAppHelperExceeded = sustainedAppHelperExceeded
    }

    public var passed: Bool {
        gateStatus == .passed && failureReason == .none
    }
}

public enum SystemAudioCPUGateEvaluator {
    public static func evaluate(
        samples: [SystemAudioCPUSample],
        phase: CaptureHealthPhase,
        policy: SystemAudioCPUGatePolicy = SystemAudioCPUGatePolicy()
    ) -> SystemAudioCPUGateEvaluation {
        let phaseSamples = samples.filter { $0.phase == phase }
        let maxCoreaudiod = phaseSamples.map(\.coreaudiodCpuPercent).max() ?? 0
        let maxAppHelper = phaseSamples.map(\.appHelperCpuPercent).max() ?? 0

        guard !phaseSamples.isEmpty else {
            return SystemAudioCPUGateEvaluation(
                phase: phase,
                sampleCount: 0,
                gateStatus: .failed,
                failureReason: .cpuGateFailed,
                maxCoreaudiodCpuPercent: 0,
                maxAppHelperCpuPercent: 0,
                sustainedCoreaudiodExceeded: false,
                sustainedAppHelperExceeded: false
            )
        }

        let coreaudiodLimit: Double
        let appHelperLimit: Double
        let sustained: Bool
        switch phase {
        case .activeRecording:
            coreaudiodLimit = policy.activeCoreaudiodMaxPercent
            appHelperLimit = policy.activeAppHelperMaxPercent
            sustained = true
        case .idle, .stop, .quit:
            coreaudiodLimit = policy.idleCoreaudiodMaxPercent
            appHelperLimit = policy.idleAppHelperMaxPercent
            sustained = false
        }

        let coreaudiodExceeded = sustained
            ? hasSustainedExceedance(
                phaseSamples.map(\.coreaudiodCpuPercent),
                limit: coreaudiodLimit,
                sampleCount: policy.sustainedSampleCount
            )
            : phaseSamples.contains { $0.coreaudiodCpuPercent >= coreaudiodLimit }
        let appHelperExceeded = sustained
            ? hasSustainedExceedance(
                phaseSamples.map(\.appHelperCpuPercent),
                limit: appHelperLimit,
                sampleCount: policy.sustainedSampleCount
            )
            : phaseSamples.contains { $0.appHelperCpuPercent >= appHelperLimit }

        let passed = !coreaudiodExceeded && !appHelperExceeded
        return SystemAudioCPUGateEvaluation(
            phase: phase,
            sampleCount: phaseSamples.count,
            gateStatus: passed ? .passed : .failed,
            failureReason: passed ? .none : .cpuGateFailed,
            maxCoreaudiodCpuPercent: maxCoreaudiod,
            maxAppHelperCpuPercent: maxAppHelper,
            sustainedCoreaudiodExceeded: sustained && coreaudiodExceeded,
            sustainedAppHelperExceeded: sustained && appHelperExceeded
        )
    }

    private static func hasSustainedExceedance(
        _ values: [Double],
        limit: Double,
        sampleCount: Int
    ) -> Bool {
        var consecutive = 0
        for value in values {
            if value > limit {
                consecutive += 1
                if consecutive >= sampleCount {
                    return true
                }
            } else {
                consecutive = 0
            }
        }
        return false
    }
}

public enum SystemAudioStatusLabels {
    public static var captureRegion: String { GrafL10n.tr("capture.region") }
    public static var recordingStopped: String { GrafL10n.tr("capture.recordingStopped") }

    public static func captureFailureDetail(failureCode: String, hasPlayableFragment: Bool) -> String {
        let reason: String
        switch failureCode {
        case "source_overflow":
            reason = GrafL10n.tr("capture.failure.sourceOverflow")
        case "stop_drain_limit_exceeded":
            reason = GrafL10n.tr("capture.failure.stopDrainLimit")
        case "canonical_artifact_unavailable":
            reason = GrafL10n.tr("capture.failure.canonicalUnavailable")
        case "render_reference_missing":
            reason = GrafL10n.tr("capture.failure.renderReferenceMissing")
        case "missing_required_source":
            reason = GrafL10n.tr("capture.failure.missingRequiredSource")
        case "route_generation_changed":
            reason = GrafL10n.tr("capture.failure.routeGenerationChanged")
        case "gap_exceeds_bound":
            reason = GrafL10n.tr("capture.failure.gapExceedsBound")
        case "microphone_disconnected_continued_system_audio":
            reason = GrafL10n.tr("capture.failure.micDisconnectedContinued")
        case "microphone_gap_bridged_degraded":
            reason = GrafL10n.tr("capture.failure.micGapBridged")
        case "aec_capture_failed", "aec_output_invalid":
            reason = GrafL10n.tr("capture.failure.aecFailed")
        case "source_stopped":
            reason = GrafL10n.tr("capture.failure.sourceStopped")
        default:
            reason = GrafL10n.tr("capture.failure.default")
        }
        let result = hasPlayableFragment
            ? GrafL10n.tr("capture.failure.fragmentSaved")
            : GrafL10n.tr("capture.failure.noFragment")
        return GrafL10n.format("capture.failure.detail", ["reason": reason, "result": result])
    }

    /// Название микрофона, когда macOS его не назвала. Прежняя английская запись
    /// «Default Microphone» могла сохраниться в старых записях, ее тоже переводим в текущий язык.
    public static var defaultMicrophoneName: String { GrafL10n.tr("capture.defaultMicrophone") }
    public static let legacyEnglishDefaultMicrophoneName = "Default Microphone"
    public static var recordButtonTitle: String { GrafL10n.tr("capture.recordButton") }
    public static var recordButtonAccessibilityLabel: String { GrafL10n.tr("capture.recordButtonA11y") }
    public static var stopButtonTitle: String { GrafL10n.tr("capture.stopButton") }
    public static var stopButtonAccessibilityLabel: String { GrafL10n.tr("capture.stopButtonA11y") }
    public static var pauseButtonTitle: String { GrafL10n.tr("capture.muteMicButton") }
    public static var pauseButtonAccessibilityLabel: String { GrafL10n.tr("capture.muteMicA11y") }
    public static var resumeButtonTitle: String { GrafL10n.tr("capture.unmuteMicButton") }
    public static var resumeButtonAccessibilityLabel: String { GrafL10n.tr("capture.unmuteMicA11y") }
    public static var recordingMicrophoneMenuAccessibilityLabel: String { GrafL10n.tr("capture.micMenuA11y") }
    public static var recordingSourceTitle: String { GrafL10n.tr("capture.sourceTitle") }
    public static var recordingSourceSystemAudio: String { GrafL10n.tr("capture.sourceSystemAudio") }
    public static var recordingSourceUnknown: String { GrafL10n.tr("capture.sourceUnknown") }
    public static var localRecordingPausedStatus: String { GrafL10n.tr("capture.localPausedStatus") }
    public static var meetingMuteTruthLimitationCopy: String { GrafL10n.tr("capture.muteTruthLimitation") }
    public static var captureAudioTitle: String { GrafL10n.tr("capture.audioLevelsTitle") }
    public static var microphoneTitle: String { GrafL10n.tr("capture.microphoneTitle") }
    public static var incomingTitle: String { GrafL10n.tr("capture.incomingTitle") }
    public static var microphonePendingStatus: String { GrafL10n.tr("capture.micPending") }
    public static var speakerPendingStatus: String { GrafL10n.tr("capture.speakerPending") }
    public static var metersWaiting: String { GrafL10n.tr("capture.metersWaiting") }
    public static var activeState: String { GrafL10n.tr("capture.meterActive") }
    public static var silentState: String { GrafL10n.tr("capture.meterSilent") }
    public static var waitingForRecordingAudio: String { GrafL10n.tr("capture.waitingForAudio") }
    public static var calendarGenericMeetingTitle: String { GrafL10n.tr("calendar.genericMeetingTitle") }
    public static var calendarJoinPromptMessage: String { GrafL10n.tr("calendar.joinPromptMessage") }
    public static var calendarJoinOverlapPromptMessage: String { GrafL10n.tr("calendar.joinOverlapMessage") }
    public static var calendarRecordPromptMessage: String { GrafL10n.tr("calendar.recordPromptMessage") }
    public static var calendarOverlapPromptMessage: String { GrafL10n.tr("calendar.overlapPromptMessage") }
    public static var calendarPromptJoinActionTitle: String { GrafL10n.tr("calendar.joinAction") }
    public static var calendarPromptRecordActionTitle: String { GrafL10n.tr("calendar.recordAction") }
    public static var calendarPromptRecordWithoutContextActionTitle: String { GrafL10n.tr("calendar.recordWithoutContextAction") }
    public static var calendarPromptDismissActionTitle: String { GrafL10n.tr("calendar.dismissAction") }
    public static var meetingDetectionSettingsTitle: String { GrafL10n.tr("meetingDetection.settings.pageTitle") }
    public static let recordingMeterFreshnessWindowSeconds: TimeInterval = 1.5

    public static func liveSummary(
        recordingIsActive: Bool,
        microphoneIsLive: Bool,
        incomingIsLive: Bool
    ) -> String {
        guard recordingIsActive else {
            return metersWaiting
        }
        if microphoneIsLive && incomingIsLive {
            return GrafL10n.tr("capture.liveSummary.both")
        }
        if microphoneIsLive {
            return GrafL10n.tr("capture.liveSummary.micOnly")
        }
        if incomingIsLive {
            return GrafL10n.tr("capture.liveSummary.incomingOnly")
        }
        return GrafL10n.tr("capture.liveSummary.none")
    }

    public static func microphoneDetail(recordingIsActive: Bool, microphoneIsLive: Bool) -> String {
        guard recordingIsActive else { return waitingForRecordingAudio }
        return microphoneIsLive
            ? GrafL10n.tr("capture.micDetail.live")
            : GrafL10n.tr("capture.micDetail.silent")
    }

    public static func incomingDetail(recordingIsActive: Bool, incomingIsLive: Bool) -> String {
        guard recordingIsActive else { return waitingForRecordingAudio }
        return incomingIsLive
            ? GrafL10n.tr("capture.incomingDetail.live")
            : GrafL10n.tr("capture.incomingDetail.silent")
    }

    public static func meterState(isLive: Bool) -> String {
        isLive ? activeState : silentState
    }

    public static func meterAccessibilityLabel(title: String, detail: String) -> String {
        "\(title): \(detail)"
    }

    public static func recordingSourceAccessibilityLabel(_ source: String) -> String {
        "\(recordingSourceTitle): \(source)"
    }

    public static func calendarPromptAccessibilityLabel(title: String, action: String) -> String {
        GrafL10n.format("calendar.promptA11y", ["title": title, "action": action])
    }

    public static func meetingDetectionAccessibilityLabel(status: String, health: String?) -> String {
        [
            meetingDetectionSettingsTitle,
            status,
            health
        ]
        .compactMap { $0 }
        .joined(separator: ". ")
    }
}

public enum SystemAudioAccessibilityIdentifier {
    public static let captureControls = "systemAudio.capture.controls"
    public static let recordButton = "systemAudio.record.button"
    public static let pauseButton = "systemAudio.pause.button"
    public static let resumeButton = "systemAudio.resume.button"
    public static let stopButton = "systemAudio.stop.button"
    public static let statusSurface = "systemAudio.status.surface"
    public static let recordingSource = "systemAudio.status.source"
    public static let shortRecordingHint = "systemAudio.status.shortRecordingHint"
    public static let blockerBanner = "systemAudio.blocker.banner"
    public static let localRecordingStatus = "systemAudio.localRecording.status"
    public static let recordingMicrophoneMenu = "systemAudio.recordingMicrophone.menu"
    public static let recordingMicrophoneStatus = "systemAudio.recordingMicrophone.status"
    public static let recordingMicrophoneRecovery = "systemAudio.recordingMicrophone.recovery"
    public static let muteTruthWarning = "systemAudio.muteTruth.warning"
    public static let storageWarning = "systemAudio.storage.warning"
    public static let calendarPrompt = "systemAudio.calendar.prompt"
    public static let calendarPromptPrimaryButton = "systemAudio.calendar.prompt.primary"
    public static let calendarPromptDismissButton = "systemAudio.calendar.prompt.dismiss"
    public static let meetingDetectionStatus = "systemAudio.meetingDetection.status"
    public static let meetingDetectionSettingsButton = "systemAudio.meetingDetection.settingsButton"
    public static let meters = "systemAudio.meters"
    public static let microphoneMeter = "systemAudio.meter.microphone"
    public static let incomingMeter = "systemAudio.meter.incoming"
}
