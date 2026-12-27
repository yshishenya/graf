import Foundation

public enum MeetingDetectionMode: String, Codable, Sendable {
    case detectOnly = "detect_only"
    case detectAndAsk = "detect_and_ask"
}

public enum MeetingDetectionUploadMode: String, Codable, Sendable {
    case localOnly = "local_only"
    case manualExport = "manual_export"
    case workspaceOptIn = "workspace_opt_in"
    case dogfoodOptIn = "dogfood_opt_in"
    case automaticCandidateUpload = "automatic_candidate_upload"
}

public enum MeetingDetectionSupportMode: String, Codable, Sendable {
    case promptEnabled = "prompt_enabled"
    case diagnosticOnly = "diagnostic_only"
    case blockedMissingBundle = "blocked_missing_bundle"
    case manualOrBrowserOnly = "manual_or_browser_only"
    case disabled
}

/// Честный статус автозаписи: производитель и потребитель используют один тип,
/// поэтому «заблокировано» не может отобразиться как «включено».
public enum MeetingDetectionStatus: Equatable, Sendable {
    case notStarted
    case configured
    case configuredForApp(String)
    case blocked
    case detecting(String)
    case meetingFound(String)
    case candidate
    case unavailable
    case notSaved
    case failed

    public var label: String {
        switch self {
        case .notStarted:
            return GrafL10n.tr("meetingDetection.status.notStarted")
        case .configured:
            return GrafL10n.tr("meetingDetection.status.configured")
        case .configuredForApp(let displayName):
            return GrafL10n.format("meetingDetection.status.configuredForApp", ["app": displayName])
        case .blocked:
            return GrafL10n.tr("meetingDetection.status.blocked")
        case .detecting(let displayName):
            return GrafL10n.format("meetingDetection.status.detecting", ["app": displayName])
        case .meetingFound(let displayName):
            return GrafL10n.format("meetingDetection.status.meetingFound", ["app": displayName])
        case .candidate:
            return GrafL10n.tr("meetingDetection.status.candidate")
        case .unavailable:
            return GrafL10n.tr("meetingDetection.status.unavailable")
        case .notSaved:
            return GrafL10n.tr("meetingDetection.status.notSaved")
        case .failed:
            return GrafL10n.tr("meetingDetection.status.failed")
        }
    }

    public var summary: String? {
        switch self {
        case .notStarted:
            return nil
        case .configured:
            return GrafL10n.tr("meetingDetection.summary.configured")
        case .configuredForApp(let displayName):
            return GrafL10n.format("meetingDetection.summary.configuredForApp", ["app": displayName])
        case .blocked:
            return GrafL10n.tr("meetingDetection.summary.blocked")
        case .detecting:
            return GrafL10n.tr("meetingDetection.summary.detecting")
        case .meetingFound, .candidate:
            return GrafL10n.tr("meetingDetection.summary.meetingFound")
        case .unavailable:
            return GrafL10n.tr("meetingDetection.summary.unavailable")
        case .notSaved:
            return GrafL10n.tr("meetingDetection.summary.notSaved")
        case .failed:
            return GrafL10n.tr("meetingDetection.summary.failed")
        }
    }
}

public enum MeetingDetectionTargetFamily: String, Codable, Sendable {
    case nativeApp = "native_app"
    case browserMeeting = "browser_meeting"
    case provider
    case manualOnly = "manual_only"
}

public enum MeetingDetectionPlatform: String, Codable, Sendable {
    case macos
    case windows
    case browser
    case crossPlatform = "cross_platform"
}

public enum MeetingDetectionMarket: String, Codable, Sendable {
    case global
    case russia
    case enterprise
    case unknown
}

public enum MeetingDetectionEvidence: String, Codable, Sendable {
    case runtimeVerified = "runtime_verified"
    case runtimeStartVerified = "runtime_start_verified"
    case packageVerified = "package_verified"
    case installedVerified = "installed_verified"
    case confirmed
    case seed
    case verifyRequired = "verify_required"
    case futureWindows = "future_windows"
}

public enum MeetingDetectionSignal: String, Codable, Sendable {
    case macOSAudioHALAssertion = "macos_audio_hal_assertion"
    case macOSAudioOutputAssertion = "macos_audio_output_assertion"
    case windowMetadata = "window_metadata"
    case browserMetadata = "browser_metadata"
    case browserExtension = "browser_extension"
    case calendarOrJoinIntent = "calendar_or_join_intent"
    case windowsFutureAdapter = "windows_future_adapter"
    case calendarOverlap = "calendar_overlap"
    case joinIntent = "join_intent"
    case systemAudioActivity = "system_audio_activity"
    case manualRecordNearby = "manual_record_nearby"
    case adapterHealth = "adapter_health"
}

public enum BrowserMeetingPageState: String, Codable, Hashable, Sendable {
    case joinedMeeting = "joined_meeting"
    case landingPage = "landing_page"
    case newMeeting = "new_meeting"
    case joinPage = "join_page"
    case waitingRoom = "waiting_room"
    case prejoin
    case settings
    case deviceTest = "device_test"
    case mediaPlayback = "media_playback"
    case voiceSearch = "voice_search"
    case unknown
}

public enum BrowserMeetingServiceFamilyResolver {
    public static func serviceFamily(for url: URL) -> String? {
        guard let host = url.host?.lowercased() else {
            return nil
        }
        if let entry = MeetingServiceCatalog.builtInBrowserHostFamilies.first(where: {
            host == $0.domain || host.hasSuffix("." + $0.domain)
        }) {
            return entry.family
        }
        return nil
    }
}

public enum BrowserMeetingTargetEvaluationKind: Equatable, Sendable {
    case safeJoinedTarget(targetID: String, mode: MeetingDetectionSupportMode)
    case manualOnly(targetID: String?, reason: String)
}

public struct BrowserMeetingTargetEvaluation: Equatable, Sendable {
    public let kind: BrowserMeetingTargetEvaluationKind
    public let serviceFamily: String?
    public let signals: [MeetingDetectionSignal]

    public init(
        kind: BrowserMeetingTargetEvaluationKind,
        serviceFamily: String?,
        signals: [MeetingDetectionSignal] = []
    ) {
        self.kind = kind
        self.serviceFamily = serviceFamily
        self.signals = signals
    }
}

public struct BrowserMeetingServiceMatcher: Sendable {
    public init() {}

    public func evaluate(
        evidence: BrowserTargetEvidence,
        registry: MeetingTargetRegistryDocument
    ) -> BrowserMeetingTargetEvaluation {
        guard evidence.metadataAvailable == true else {
            return BrowserMeetingTargetEvaluation(
                kind: .manualOnly(targetID: nil, reason: "browser_metadata_unavailable"),
                serviceFamily: nil
            )
        }
        guard let serviceFamily = normalized(evidence.serviceFamily) else {
            return BrowserMeetingTargetEvaluation(
                kind: .manualOnly(targetID: nil, reason: "browser_service_family_missing"),
                serviceFamily: nil
            )
        }

        let target = registry.targets.first { target in
            guard target.targetFamily == .browserMeeting ||
                target.platform == .browser ||
                target.platform == .crossPlatform else {
                return false
            }
            return target.browserServicePatterns.contains { pattern in
                normalized(pattern.serviceFamily) == serviceFamily
            }
        }

        guard let target else {
            return BrowserMeetingTargetEvaluation(
                kind: .manualOnly(targetID: nil, reason: "unsupported_browser_service"),
                serviceFamily: serviceFamily
            )
        }

        let metadataSignals: [MeetingDetectionSignal] = [.browserMetadata]
        guard evidence.pageState == .joinedMeeting else {
            return BrowserMeetingTargetEvaluation(
                kind: .manualOnly(targetID: target.id, reason: "unsupported_browser_metadata"),
                serviceFamily: serviceFamily,
                signals: metadataSignals
            )
        }
        guard evidence.calendarOrJoinIntentPresent == true else {
            return BrowserMeetingTargetEvaluation(
                kind: .manualOnly(targetID: target.id, reason: "calendar_or_join_intent_missing"),
                serviceFamily: serviceFamily,
                signals: metadataSignals
            )
        }
        guard matchesPromptQualityPattern(evidence: evidence, target: target, serviceFamily: serviceFamily) else {
            return BrowserMeetingTargetEvaluation(
                kind: .manualOnly(targetID: target.id, reason: "unsupported_browser_metadata"),
                serviceFamily: serviceFamily,
                signals: metadataSignals + [.calendarOrJoinIntent]
            )
        }

        return BrowserMeetingTargetEvaluation(
            kind: .safeJoinedTarget(targetID: target.id, mode: target.mode),
            serviceFamily: serviceFamily,
            signals: metadataSignals + [.calendarOrJoinIntent]
        )
    }

    private func matchesPromptQualityPattern(
        evidence: BrowserTargetEvidence,
        target: MeetingTargetRegistryTarget,
        serviceFamily: String
    ) -> Bool {
        guard let hostCategory = normalized(evidence.hostCategory),
              let patternClass = normalized(evidence.patternClass)
        else {
            return false
        }
        return target.browserServicePatterns.contains { pattern in
            normalized(pattern.serviceFamily) == serviceFamily &&
                normalized(pattern.hostCategory) == hostCategory &&
                normalized(pattern.patternClass) == patternClass
        }
    }

    private func normalized(_ value: String?) -> String? {
        guard let trimmed = value?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !trimmed.isEmpty
        else {
            return nil
        }
        return trimmed
    }
}

public enum MeetingDetectionCandidateReason: String, Codable, Hashable, Sendable {
    case stableMicDuration = "stable_mic_duration"
    case repeatedObservation = "repeated_observation"
    case manualRecordNearby = "manual_record_nearby"
    case calendarOrJoinHint = "calendar_or_join_hint"
    case vksNameToken = "vks_name_token"
    case knownVKSVendor = "known_vks_vendor"
    case knownRegistryNeighbor = "known_registry_neighbor"
    case longDurationBucket = "long_duration_bucket"
}

public enum MeetingDetectionSuppressionReason: String, Codable, Hashable, Sendable {
    case lowScore = "low_score"
    case shortDuration = "short_duration"
    case browserBundle = "browser_bundle"
    case audioUtility = "audio_utility"
    case systemService = "system_service"
    case mediaPlayer = "media_player"
    case audioEditor = "audio_editor"
    case game
    case screenRecorder = "screen_recorder"
    case knownNonTarget = "known_non_target"
    case workspaceUploadDisabled = "workspace_upload_disabled"
    case unsafeMetadata = "unsafe_metadata"
}

public enum MeetingDetectionNonTargetRuleKind: String, Codable, Sendable {
    case bundleID = "bundle_id"
    case bundlePrefix = "bundle_prefix"
    case displayNameToken = "display_name_token"
    case category
    case windowsProcessName = "windows_process_name"
    case browserServiceFamily = "browser_service_family"
}

public struct MeetingTargetBrowserServicePattern: Codable, Equatable, Sendable {
    public let serviceFamily: String
    public let hostCategory: String
    public let patternClass: String

    public init(serviceFamily: String, hostCategory: String, patternClass: String) {
        self.serviceFamily = serviceFamily
        self.hostCategory = hostCategory
        self.patternClass = patternClass
    }
}

public struct MeetingDetectionNonTargetRule: Codable, Equatable, Sendable {
    public let platform: MeetingDetectionPlatform
    public let ruleKind: MeetingDetectionNonTargetRuleKind
    public let ruleValue: String
    public let reasonCode: String

    public init(
        platform: MeetingDetectionPlatform,
        ruleKind: MeetingDetectionNonTargetRuleKind,
        ruleValue: String,
        reasonCode: String
    ) {
        self.platform = platform
        self.ruleKind = ruleKind
        self.ruleValue = ruleValue
        self.reasonCode = reasonCode
    }
}

public struct MeetingTargetRegistryTarget: Codable, Equatable, Sendable {
    public let id: String
    public let displayName: String
    public let market: MeetingDetectionMarket
    public let platform: MeetingDetectionPlatform
    public let targetFamily: MeetingDetectionTargetFamily
    public let mode: MeetingDetectionSupportMode
    public let evidence: MeetingDetectionEvidence
    public let requiredSignals: [MeetingDetectionSignal]
    public let nativeBundleIds: [String]
    public let nativeBundleIdPrefixes: [String]
    public let signingTeamIds: [String]
    public let windowsProcessNames: [String]
    public let windowsPublishers: [String]
    public let browserServicePatterns: [MeetingTargetBrowserServicePattern]
    public let hostDomains: [String]
    public let roomPathPatterns: [String]
    public let excludePathPatterns: [String]
    public let titleCleanupSuffixes: [String]
    public let supportsCustomDomains: Bool
    public let comments: String?

    public var isVerifiedNativePromptTarget: Bool {
        platform == .macos &&
            targetFamily == .nativeApp &&
            mode == .promptEnabled &&
            !nativeBundleIds.isEmpty &&
            evidence != .verifyRequired &&
            evidence != .futureWindows
    }

    public var isBrowserPromptTarget: Bool {
        targetFamily == .browserMeeting &&
            (mode == .promptEnabled || mode == .manualOrBrowserOnly) &&
            !browserServicePatterns.isEmpty
    }

    public var isConfigurablePromptTarget: Bool {
        isVerifiedNativePromptTarget || isBrowserPromptTarget
    }

    public init(
        id: String,
        displayName: String,
        market: MeetingDetectionMarket,
        platform: MeetingDetectionPlatform,
        targetFamily: MeetingDetectionTargetFamily,
        mode: MeetingDetectionSupportMode,
        evidence: MeetingDetectionEvidence,
        requiredSignals: [MeetingDetectionSignal],
        nativeBundleIds: [String] = [],
        nativeBundleIdPrefixes: [String] = [],
        signingTeamIds: [String] = [],
        windowsProcessNames: [String] = [],
        windowsPublishers: [String] = [],
        browserServicePatterns: [MeetingTargetBrowserServicePattern] = [],
        hostDomains: [String] = [],
        roomPathPatterns: [String] = [],
        excludePathPatterns: [String] = [],
        titleCleanupSuffixes: [String] = [],
        supportsCustomDomains: Bool = false,
        comments: String? = nil
    ) {
        self.id = id
        self.displayName = displayName
        self.market = market
        self.platform = platform
        self.targetFamily = targetFamily
        self.mode = mode
        self.evidence = evidence
        self.requiredSignals = requiredSignals
        self.nativeBundleIds = nativeBundleIds
        self.nativeBundleIdPrefixes = nativeBundleIdPrefixes
        self.signingTeamIds = signingTeamIds
        self.windowsProcessNames = windowsProcessNames
        self.windowsPublishers = windowsPublishers
        self.browserServicePatterns = browserServicePatterns
        self.hostDomains = hostDomains
        self.roomPathPatterns = roomPathPatterns
        self.excludePathPatterns = excludePathPatterns
        self.titleCleanupSuffixes = titleCleanupSuffixes
        self.supportsCustomDomains = supportsCustomDomains
        self.comments = comments
    }

    private enum CodingKeys: String, CodingKey {
        case id
        case displayName
        case market
        case platform
        case targetFamily
        case mode
        case evidence
        case requiredSignals
        case nativeBundleIds
        case nativeBundleIdPrefixes
        case signingTeamIds
        case windowsProcessNames
        case windowsPublishers
        case browserServicePatterns
        case hostDomains
        case roomPathPatterns
        case excludePathPatterns
        case titleCleanupSuffixes
        case supportsCustomDomains
        case comments
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        displayName = try container.decode(String.self, forKey: .displayName)
        market = try container.decode(MeetingDetectionMarket.self, forKey: .market)
        platform = try container.decode(MeetingDetectionPlatform.self, forKey: .platform)
        targetFamily = try container.decode(MeetingDetectionTargetFamily.self, forKey: .targetFamily)
        mode = try container.decode(MeetingDetectionSupportMode.self, forKey: .mode)
        evidence = try container.decode(MeetingDetectionEvidence.self, forKey: .evidence)
        requiredSignals = try container.decode([MeetingDetectionSignal].self, forKey: .requiredSignals)
        nativeBundleIds = try container.decodeIfPresent([String].self, forKey: .nativeBundleIds) ?? []
        nativeBundleIdPrefixes = try container.decodeIfPresent([String].self, forKey: .nativeBundleIdPrefixes) ?? []
        signingTeamIds = try container.decodeIfPresent([String].self, forKey: .signingTeamIds) ?? []
        windowsProcessNames = try container.decodeIfPresent([String].self, forKey: .windowsProcessNames) ?? []
        windowsPublishers = try container.decodeIfPresent([String].self, forKey: .windowsPublishers) ?? []
        browserServicePatterns = try container.decodeIfPresent(
            [MeetingTargetBrowserServicePattern].self,
            forKey: .browserServicePatterns
        ) ?? []
        hostDomains = try container.decodeIfPresent([String].self, forKey: .hostDomains) ?? []
        roomPathPatterns = try container.decodeIfPresent([String].self, forKey: .roomPathPatterns) ?? []
        excludePathPatterns = try container.decodeIfPresent([String].self, forKey: .excludePathPatterns) ?? []
        titleCleanupSuffixes = try container.decodeIfPresent([String].self, forKey: .titleCleanupSuffixes) ?? []
        supportsCustomDomains = try container.decodeIfPresent(Bool.self, forKey: .supportsCustomDomains) ?? false
        comments = try container.decodeIfPresent(String.self, forKey: .comments)
    }
}

public enum MeetingDetectionStartReason: String, Codable, Equatable, Sendable {
    case promptButton = "prompt_button"
    case promptTimeout = "prompt_timeout"
    case savedTargetPolicy = "saved_target_policy"

    public var isAutomatic: Bool { self != .promptButton }
}

public enum AutomaticRecordingRule: String, Codable, CaseIterable, Equatable, Sendable {
    case always
    case ask
    case never

    public var displayName: String {
        switch self {
        case .always: return GrafL10n.tr("meetingDetection.rule.always")
        case .ask: return GrafL10n.tr("meetingDetection.rule.ask")
        case .never: return GrafL10n.tr("meetingDetection.rule.never")
        }
    }
}

public enum MeetingDetectionPromptAction: Equatable, Sendable {
    case start
    case skip
    case timeout
}

public struct MeetingDetectionPromptDecision: Equatable, Sendable {
    public let action: MeetingDetectionPromptAction
    public let rememberChoice: Bool

    public init(action: MeetingDetectionPromptAction, rememberChoice: Bool) {
        self.action = action
        self.rememberChoice = rememberChoice
    }

    public var persistedRule: AutomaticRecordingRule? {
        guard rememberChoice else { return nil }
        switch action {
        case .start: return .always
        case .skip: return .never
        case .timeout: return nil
        }
    }
}

public struct MeetingTargetRegistryDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let registryVersion: String
    public let generatedAt: Date
    public let expiresAt: Date?
    public let targets: [MeetingTargetRegistryTarget]
    public let nonTargetRules: [MeetingDetectionNonTargetRule]
    public let etag: String?

    public init(
        schemaVersion: Int = 1,
        registryVersion: String,
        generatedAt: Date,
        expiresAt: Date? = nil,
        targets: [MeetingTargetRegistryTarget],
        nonTargetRules: [MeetingDetectionNonTargetRule] = [],
        etag: String? = nil
    ) {
        self.schemaVersion = schemaVersion
        self.registryVersion = registryVersion
        self.generatedAt = generatedAt
        self.expiresAt = expiresAt
        self.targets = targets
        self.nonTargetRules = nonTargetRules
        self.etag = etag
    }

    private enum CodingKeys: String, CodingKey {
        case schemaVersion
        case registryVersion
        case generatedAt
        case expiresAt
        case targets
        case nonTargetRules
        case etag
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        schemaVersion = try container.decode(Int.self, forKey: .schemaVersion)
        registryVersion = try container.decode(String.self, forKey: .registryVersion)
        generatedAt = try container.decode(Date.self, forKey: .generatedAt)
        expiresAt = try container.decodeIfPresent(Date.self, forKey: .expiresAt)
        targets = try container.decode([MeetingTargetRegistryTarget].self, forKey: .targets)
        nonTargetRules = try container.decodeIfPresent(
            [MeetingDetectionNonTargetRule].self,
            forKey: .nonTargetRules
        ) ?? []
        etag = try container.decodeIfPresent(String.self, forKey: .etag)
    }

    public func target(forBundleID bundleID: String) -> MeetingTargetRegistryTarget? {
        let normalizedBundleID = bundleID.lowercased()
        if let exact = targets.first(where: { target in
            target.nativeBundleIds.contains { $0.lowercased() == normalizedBundleID }
        }) {
            return exact
        }
        return targets.first { target in
            target.nativeBundleIdPrefixes.contains { prefix in
                normalizedBundleID.hasPrefix(prefix.lowercased())
            }
        }
    }
}

public enum MeetingDetectionRegistrySource: String, Codable, Sendable {
    case remote
    case remoteCache = "remote_cache"
    case bundled
}

public struct MeetingDetectionAppObservation: Equatable, Sendable {
    public let bundleID: String
    public let displayName: String
    public let signingTeamID: String?
    public let version: String?
    public let stableObservationCount: Int
    public let activeDurationSeconds: TimeInterval
    public let manualRecordNearbyCount: Int
    public let calendarOrJoinHintCount: Int

    public init(
        bundleID: String,
        displayName: String,
        signingTeamID: String? = nil,
        version: String? = nil,
        stableObservationCount: Int,
        activeDurationSeconds: TimeInterval,
        manualRecordNearbyCount: Int = 0,
        calendarOrJoinHintCount: Int = 0
    ) {
        self.bundleID = bundleID
        self.displayName = displayName
        self.signingTeamID = signingTeamID
        self.version = version
        self.stableObservationCount = stableObservationCount
        self.activeDurationSeconds = activeDurationSeconds
        self.manualRecordNearbyCount = manualRecordNearbyCount
        self.calendarOrJoinHintCount = calendarOrJoinHintCount
    }
}

public enum MeetingDetectionCandidateDecisionKind: Equatable, Sendable {
    case knownTarget(targetID: String, mode: MeetingDetectionSupportMode)
    case candidateUpload
    case suppressed
}

public struct MeetingDetectionCandidateDecision: Equatable, Sendable {
    public let kind: MeetingDetectionCandidateDecisionKind
    public let candidateScore: Int
    public let candidateReasons: [MeetingDetectionCandidateReason]
    public let suppressionReasons: [MeetingDetectionSuppressionReason]

    public init(
        kind: MeetingDetectionCandidateDecisionKind,
        candidateScore: Int,
        candidateReasons: [MeetingDetectionCandidateReason] = [],
        suppressionReasons: [MeetingDetectionSuppressionReason] = []
    ) {
        self.kind = kind
        self.candidateScore = candidateScore
        self.candidateReasons = candidateReasons
        self.suppressionReasons = suppressionReasons
    }

    public var shouldUploadCandidateIdentity: Bool {
        kind == .candidateUpload
    }
}

public struct MeetingDetectionRollupWindow: Codable, Equatable, Sendable {
    public let bucket: String
    public let startedAt: Date
    public let endedAt: Date

    public init(bucket: String = "day", startedAt: Date, endedAt: Date) {
        self.bucket = bucket
        self.startedAt = startedAt
        self.endedAt = endedAt
    }
}

public struct MeetingDetectionPolicySummary: Codable, Equatable, Sendable {
    public let detectionMode: MeetingDetectionMode
    public let uploadMode: MeetingDetectionUploadMode
    public let unknownIdentityUploadAllowed: Bool

    public init(
        detectionMode: MeetingDetectionMode,
        uploadMode: MeetingDetectionUploadMode,
        unknownIdentityUploadAllowed: Bool
    ) {
        self.detectionMode = detectionMode
        self.uploadMode = uploadMode
        self.unknownIdentityUploadAllowed = unknownIdentityUploadAllowed
    }
}

public struct MeetingDetectionDurationBuckets: Codable, Equatable, Sendable {
    public var under5s: Int
    public var from5sTo30s: Int
    public var from30sTo5m: Int
    public var over5m: Int

    public init(
        under5s: Int = 0,
        from5sTo30s: Int = 0,
        from30sTo5m: Int = 0,
        over5m: Int = 0
    ) {
        self.under5s = under5s
        self.from5sTo30s = from5sTo30s
        self.from30sTo5m = from30sTo5m
        self.over5m = over5m
    }

    public static func bucket(for durationSeconds: TimeInterval) -> MeetingDetectionDurationBuckets {
        if durationSeconds < 5 {
            return MeetingDetectionDurationBuckets(under5s: 1)
        }
        if durationSeconds < 30 {
            return MeetingDetectionDurationBuckets(from5sTo30s: 1)
        }
        if durationSeconds < 300 {
            return MeetingDetectionDurationBuckets(from30sTo5m: 1)
        }
        return MeetingDetectionDurationBuckets(over5m: 1)
    }
}

public struct MeetingDetectionUnknownNativeAppRollup: Codable, Equatable, Sendable {
    public let identityMode: String
    public let uploadEligibility: String
    public let candidateScore: Int
    public let candidateReasons: [MeetingDetectionCandidateReason]
    public let suppressionReasons: [MeetingDetectionSuppressionReason]
    public let bundleId: String?
    public let displayName: String?
    public let signingTeamId: String?
    public let version: String?
    public let stableObservationCount: Int
    public let durationBuckets: MeetingDetectionDurationBuckets
    public let manualRecordNearbyCount: Int
    public let calendarOrJoinHintCount: Int
    public let userRememberedCount: Int

    public init(
        identityMode: String,
        uploadEligibility: String,
        candidateScore: Int,
        candidateReasons: [MeetingDetectionCandidateReason],
        suppressionReasons: [MeetingDetectionSuppressionReason] = [],
        bundleId: String?,
        displayName: String?,
        signingTeamId: String?,
        version: String?,
        stableObservationCount: Int,
        durationBuckets: MeetingDetectionDurationBuckets,
        manualRecordNearbyCount: Int,
        calendarOrJoinHintCount: Int,
        userRememberedCount: Int = 0
    ) {
        self.identityMode = identityMode
        self.uploadEligibility = uploadEligibility
        self.candidateScore = candidateScore
        self.candidateReasons = candidateReasons
        self.suppressionReasons = suppressionReasons
        self.bundleId = bundleId
        self.displayName = displayName
        self.signingTeamId = signingTeamId
        self.version = version
        self.stableObservationCount = stableObservationCount
        self.durationBuckets = durationBuckets
        self.manualRecordNearbyCount = manualRecordNearbyCount
        self.calendarOrJoinHintCount = calendarOrJoinHintCount
        self.userRememberedCount = userRememberedCount
    }

    private enum CodingKeys: String, CodingKey {
        case identityMode, uploadEligibility, candidateScore, candidateReasons, suppressionReasons
        case bundleId, displayName, signingTeamId, version, stableObservationCount
        case durationBuckets, manualRecordNearbyCount, calendarOrJoinHintCount, userRememberedCount
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        identityMode = try c.decode(String.self, forKey: .identityMode)
        uploadEligibility = try c.decode(String.self, forKey: .uploadEligibility)
        candidateScore = try c.decode(Int.self, forKey: .candidateScore)
        candidateReasons = try c.decode([MeetingDetectionCandidateReason].self, forKey: .candidateReasons)
        suppressionReasons = try c.decodeIfPresent([MeetingDetectionSuppressionReason].self, forKey: .suppressionReasons) ?? []
        bundleId = try c.decodeIfPresent(String.self, forKey: .bundleId)
        displayName = try c.decodeIfPresent(String.self, forKey: .displayName)
        signingTeamId = try c.decodeIfPresent(String.self, forKey: .signingTeamId)
        version = try c.decodeIfPresent(String.self, forKey: .version)
        stableObservationCount = try c.decode(Int.self, forKey: .stableObservationCount)
        durationBuckets = try c.decode(MeetingDetectionDurationBuckets.self, forKey: .durationBuckets)
        manualRecordNearbyCount = try c.decode(Int.self, forKey: .manualRecordNearbyCount)
        calendarOrJoinHintCount = try c.decode(Int.self, forKey: .calendarOrJoinHintCount)
        userRememberedCount = try c.decodeIfPresent(Int.self, forKey: .userRememberedCount) ?? 0
    }
}

public struct MeetingDetectionUnknownBrowserDomainRollup: Codable, Equatable, Sendable {
    public let identityMode: String
    public let uploadEligibility: String
    public let candidateScore: Int
    public let candidateReasons: [MeetingDetectionCandidateReason]
    public let suppressionReasons: [MeetingDetectionSuppressionReason]
    public let domain: String?
    public let stableObservationCount: Int
    public let manualRecordNearbyCount: Int
    public let calendarOrJoinHintCount: Int
    public let userRememberedCount: Int

    public init(
        identityMode: String,
        uploadEligibility: String,
        candidateScore: Int,
        candidateReasons: [MeetingDetectionCandidateReason],
        suppressionReasons: [MeetingDetectionSuppressionReason] = [],
        domain: String?,
        stableObservationCount: Int = 1,
        manualRecordNearbyCount: Int = 0,
        calendarOrJoinHintCount: Int = 0,
        userRememberedCount: Int = 0
    ) {
        self.identityMode = identityMode
        self.uploadEligibility = uploadEligibility
        self.candidateScore = candidateScore
        self.candidateReasons = candidateReasons
        self.suppressionReasons = suppressionReasons
        self.domain = domain
        self.stableObservationCount = stableObservationCount
        self.manualRecordNearbyCount = manualRecordNearbyCount
        self.calendarOrJoinHintCount = calendarOrJoinHintCount
        self.userRememberedCount = userRememberedCount
    }

    private enum CodingKeys: String, CodingKey {
        case identityMode, uploadEligibility, candidateScore, candidateReasons, suppressionReasons
        case domain, stableObservationCount, manualRecordNearbyCount, calendarOrJoinHintCount, userRememberedCount
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        identityMode = try c.decode(String.self, forKey: .identityMode)
        uploadEligibility = try c.decode(String.self, forKey: .uploadEligibility)
        candidateScore = try c.decode(Int.self, forKey: .candidateScore)
        candidateReasons = try c.decode([MeetingDetectionCandidateReason].self, forKey: .candidateReasons)
        suppressionReasons = try c.decodeIfPresent([MeetingDetectionSuppressionReason].self, forKey: .suppressionReasons) ?? []
        domain = try c.decodeIfPresent(String.self, forKey: .domain)
        stableObservationCount = try c.decode(Int.self, forKey: .stableObservationCount)
        manualRecordNearbyCount = try c.decodeIfPresent(Int.self, forKey: .manualRecordNearbyCount) ?? 0
        calendarOrJoinHintCount = try c.decodeIfPresent(Int.self, forKey: .calendarOrJoinHintCount) ?? 0
        userRememberedCount = try c.decodeIfPresent(Int.self, forKey: .userRememberedCount) ?? 0
    }
}

public struct MeetingDetectionResourceRollup: Codable, Equatable, Sendable {
    public var cpuP95PercentBucket: String
    public var memoryOverheadBucketMb: String
    public var parserRestartCount: Int
    public var droppedEventCount: Int
    public var diskBytesWritten: Int
    public var uploadAttemptCount: Int

    public init(
        cpuP95PercentBucket: String = "under_1",
        memoryOverheadBucketMb: String = "under_10",
        parserRestartCount: Int = 0,
        droppedEventCount: Int = 0,
        diskBytesWritten: Int = 0,
        uploadAttemptCount: Int = 0
    ) {
        self.cpuP95PercentBucket = cpuP95PercentBucket
        self.memoryOverheadBucketMb = memoryOverheadBucketMb
        self.parserRestartCount = parserRestartCount
        self.droppedEventCount = droppedEventCount
        self.diskBytesWritten = diskBytesWritten
        self.uploadAttemptCount = uploadAttemptCount
    }
}

public struct MeetingDetectionTelemetryDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let clientVersion: String
    public let platform: String
    public let osVersionMajor: String
    public let registryVersion: String
    public let candidateFilterVersion: String
    public let createdAt: Date
    public let rollupWindow: MeetingDetectionRollupWindow
    public let policy: MeetingDetectionPolicySummary
    public var targetRollups: [String]
    public var unknownNativeAppRollups: [MeetingDetectionUnknownNativeAppRollup]
    public var unknownBrowserDomainRollups: [MeetingDetectionUnknownBrowserDomainRollup]
    public var resourceRollup: MeetingDetectionResourceRollup

    private enum CodingKeys: String, CodingKey {
        case schemaVersion, clientVersion, platform, osVersionMajor, registryVersion
        case candidateFilterVersion, createdAt, rollupWindow, policy
        case targetRollups, unknownNativeAppRollups, unknownBrowserDomainRollups, resourceRollup
    }

    public init(
        schemaVersion: Int = 1,
        clientVersion: String,
        platform: String = "macos",
        osVersionMajor: String,
        registryVersion: String,
        candidateFilterVersion: String,
        createdAt: Date,
        rollupWindow: MeetingDetectionRollupWindow,
        policy: MeetingDetectionPolicySummary,
        targetRollups: [String] = [],
        unknownNativeAppRollups: [MeetingDetectionUnknownNativeAppRollup] = [],
        unknownBrowserDomainRollups: [MeetingDetectionUnknownBrowserDomainRollup] = [],
        resourceRollup: MeetingDetectionResourceRollup = MeetingDetectionResourceRollup()
    ) {
        self.schemaVersion = schemaVersion
        self.clientVersion = clientVersion
        self.platform = platform
        self.osVersionMajor = osVersionMajor
        self.registryVersion = registryVersion
        self.candidateFilterVersion = candidateFilterVersion
        self.createdAt = createdAt
        self.rollupWindow = rollupWindow
        self.policy = policy
        self.targetRollups = targetRollups
        self.unknownNativeAppRollups = unknownNativeAppRollups
        self.unknownBrowserDomainRollups = unknownBrowserDomainRollups
        self.resourceRollup = resourceRollup
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        schemaVersion = try c.decode(Int.self, forKey: .schemaVersion)
        clientVersion = try c.decode(String.self, forKey: .clientVersion)
        platform = try c.decode(String.self, forKey: .platform)
        osVersionMajor = try c.decode(String.self, forKey: .osVersionMajor)
        registryVersion = try c.decode(String.self, forKey: .registryVersion)
        candidateFilterVersion = try c.decode(String.self, forKey: .candidateFilterVersion)
        createdAt = try c.decode(Date.self, forKey: .createdAt)
        rollupWindow = try c.decode(MeetingDetectionRollupWindow.self, forKey: .rollupWindow)
        policy = try c.decode(MeetingDetectionPolicySummary.self, forKey: .policy)
        targetRollups = try c.decodeIfPresent([String].self, forKey: .targetRollups) ?? []
        unknownNativeAppRollups = try c.decodeIfPresent([MeetingDetectionUnknownNativeAppRollup].self, forKey: .unknownNativeAppRollups) ?? []
        unknownBrowserDomainRollups = try c.decodeIfPresent([MeetingDetectionUnknownBrowserDomainRollup].self, forKey: .unknownBrowserDomainRollups) ?? []
        resourceRollup = try c.decode(MeetingDetectionResourceRollup.self, forKey: .resourceRollup)
    }
}

public enum MacOSAudioOwnershipState: String, Equatable, Sendable {
    case active
    case inactive
}

public enum MacOSAudioOwnershipSource: String, Equatable, Hashable, Sendable {
    case coreAudioInput = "core_audio_input"
    case audioHAL = "audio_hal"
    case sensorIndicator = "sensor_indicator"
}

public struct MacOSAudioOwnershipEvent: Equatable, Sendable {
    public let bundleID: String
    public let displayName: String?
    public let processID: Int?
    public let source: MacOSAudioOwnershipSource
    public let state: MacOSAudioOwnershipState
    public let observedAt: Date

    public init(
        bundleID: String,
        displayName: String? = nil,
        processID: Int? = nil,
        source: MacOSAudioOwnershipSource = .coreAudioInput,
        state: MacOSAudioOwnershipState,
        observedAt: Date
    ) {
        self.bundleID = bundleID
        self.displayName = displayName
        self.processID = processID
        self.source = source
        self.state = state
        self.observedAt = observedAt
    }
}

public enum MeetingDetectionCoding {
    public static func encoder() -> JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]
        return encoder
    }

    public static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }
}
