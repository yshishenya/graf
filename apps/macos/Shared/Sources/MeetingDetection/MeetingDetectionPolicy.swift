import Foundation

public enum MeetingDetectionPolicyAction: Equatable, Sendable {
    case suppress(reason: String)
    case detectOnly(targetID: String?)
    case prompt(targetID: String)
    case heuristicPrompt(targetID: String, displayName: String, allowTimeoutAutoStart: Bool)
    case autoRecord(targetID: String)
}

public struct MeetingDetectionCapturePrerequisites: Equatable, Sendable {
    public let recordingAlreadyActive: Bool
    public let visibleRecordingStateAvailable: Bool
    public let oneActionStopAvailable: Bool
    public let captureRouteReady: Bool
    public let recordingPrerequisite: RecordingPrerequisiteSnapshot?

    public init(
        recordingAlreadyActive: Bool = false,
        visibleRecordingStateAvailable: Bool = true,
        oneActionStopAvailable: Bool = true,
        captureRouteReady: Bool = true,
        recordingPrerequisite: RecordingPrerequisiteSnapshot? = nil
    ) {
        self.recordingAlreadyActive = recordingAlreadyActive
        self.visibleRecordingStateAvailable = visibleRecordingStateAvailable
        self.oneActionStopAvailable = oneActionStopAvailable
        self.captureRouteReady = captureRouteReady
        self.recordingPrerequisite = recordingPrerequisite
    }

    public var allowsRecordingStart: Bool {
        !recordingAlreadyActive &&
            visibleRecordingStateAvailable &&
            oneActionStopAvailable &&
            captureRouteReady &&
            (recordingPrerequisite?.allowsRecording ?? true)
    }

    public var blockedReasonCode: String {
        if recordingAlreadyActive {
            return RecordingStartBlocker.alreadyRecording.rawValue
        }
        if !visibleRecordingStateAvailable {
            return RecordingStartBlocker.indicatorUnavailable.rawValue
        }
        if !oneActionStopAvailable {
            return "one_action_stop_unavailable"
        }
        if !captureRouteReady {
            return RecordingStartBlocker.captureUnavailable.rawValue
        }
        if let recordingPrerequisite, recordingPrerequisite.blockedReason != .none {
            return recordingPrerequisite.blockedReason.rawValue
        }
        return "capture_prerequisite_blocked"
    }
}

public struct MeetingDetectionPolicy: Sendable {
    public init() {}

    public func action(
        for decision: MeetingDetectionCandidateDecision,
        settings: MeetingDetectionSettingsSnapshot,
        prerequisites: MeetingDetectionCapturePrerequisites
    ) -> MeetingDetectionPolicyAction {
        switch decision.kind {
        case .suppressed:
            return .suppress(reason: decision.suppressionReasons.first?.rawValue ?? "suppressed")
        case .candidateUpload:
            return .detectOnly(targetID: nil)
        case .knownTarget(let targetID, let mode):
            guard mode == .promptEnabled else {
                return .detectOnly(targetID: targetID)
            }
            if settings.recordingRule(for: targetID) == .never {
                return .suppress(reason: "target_policy_never")
            }
            guard prerequisites.allowsRecordingStart else {
                return .suppress(reason: prerequisites.blockedReasonCode)
            }
            switch settings.recordingRule(for: targetID) {
            case .never:
                return .suppress(reason: "target_policy_never")
            case .always:
                return .autoRecord(targetID: targetID)
            case .ask:
                return .prompt(targetID: targetID)
            }
        }
    }

    public func action(
        for browserEvaluation: BrowserMeetingTargetEvaluation,
        settings: MeetingDetectionSettingsSnapshot,
        prerequisites: MeetingDetectionCapturePrerequisites
    ) -> MeetingDetectionPolicyAction {
        switch browserEvaluation.kind {
        case .manualOnly(let targetID, _):
            return .detectOnly(targetID: targetID)
        case .safeJoinedTarget(let targetID, let mode):
            return action(
                for: MeetingDetectionCandidateDecision(
                    kind: .knownTarget(targetID: targetID, mode: mode),
                    candidateScore: 0,
                    candidateReasons: [.calendarOrJoinHint]
                ),
                settings: settings,
                prerequisites: prerequisites
            )
        }
    }
    public func action(
        for heuristic: HeuristicEvaluationResult,
        settings: MeetingDetectionSettingsSnapshot,
        prerequisites: MeetingDetectionCapturePrerequisites
    ) -> MeetingDetectionPolicyAction {
        switch heuristic {
        case .suppress(let reason):
            return .suppress(reason: reason)
        case .strongMatch(let targetID, _, _):
            let rule = settings.resolvedRule(for: targetID, isUnknown: false)
            if rule == .never {
                return .suppress(reason: "target_policy_never")
            }
            guard prerequisites.allowsRecordingStart else {
                return .suppress(reason: prerequisites.blockedReasonCode)
            }
            return rule == .always ? .autoRecord(targetID: targetID) : .prompt(targetID: targetID)
        case .mediumHeuristic(let targetID, let displayName, _):
            let rule = settings.resolvedRule(for: targetID, isUnknown: true)
            if rule == .never {
                return .suppress(reason: "unknown_target_policy_never")
            }
            guard prerequisites.allowsRecordingStart else {
                return .suppress(reason: prerequisites.blockedReasonCode)
            }
            if rule == .always && settings.customTargetRules[targetID] == .always {
                return .autoRecord(targetID: targetID)
            }
            // Medium heuristics never auto-start on the 8-second countdown unless explicitly remembered.
            return .heuristicPrompt(
                targetID: targetID,
                displayName: displayName,
                allowTimeoutAutoStart: false
            )
        }
    }
}

public struct MeetingDetectionSettingsSnapshot: Equatable, Sendable {
    public let automaticRecordingRules: [String: AutomaticRecordingRule]
    public let customTargetRules: [String: AutomaticRecordingRule]
    public let unknownTargetRule: AutomaticRecordingRule

    public init(
        automaticRecordingRules: [String: AutomaticRecordingRule] = [:],
        customTargetRules: [String: AutomaticRecordingRule] = [:],
        unknownTargetRule: AutomaticRecordingRule = .ask
    ) {
        self.automaticRecordingRules = automaticRecordingRules
        self.customTargetRules = customTargetRules
        self.unknownTargetRule = unknownTargetRule
    }

    public func recordingRule(for targetID: String) -> AutomaticRecordingRule {
        resolvedRule(for: targetID, isUnknown: false)
    }

    public func resolvedRule(for targetID: String, isUnknown: Bool) -> AutomaticRecordingRule {
        if let custom = customTargetRules[targetID] {
            return custom
        }
        if let rule = automaticRecordingRules[targetID] {
            return rule
        }
        return isUnknown ? unknownTargetRule : .ask
    }
}
