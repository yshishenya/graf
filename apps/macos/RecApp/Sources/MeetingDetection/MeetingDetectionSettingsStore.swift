import Foundation
import TwoBrainRecShared

public extension Notification.Name {
    static let twoBrainRecMeetingDetectionSettingsDidChange = Notification.Name(
        "pro.2brain.graf.meetingDetectionSettingsDidChange"
    )
    static let twoBrainRecMeetingTargetRegistryDidChange = Notification.Name(
        "pro.2brain.graf.meetingTargetRegistryDidChange"
    )
}

public struct MeetingDetectionSettings: Codable, Equatable, Sendable {
    public var uploadMode: MeetingDetectionUploadMode
    public var unknownIdentityUploadAllowed: Bool
    public var automaticRecordingRules: [String: AutomaticRecordingRule]
    public var unknownTargetRule: AutomaticRecordingRule
    public var customTargetRules: [String: AutomaticRecordingRule]
    public var customTargetDisplayNames: [String: String]
    public var browserAccessibilityEnabled: Bool
    public var browserScriptingEnabled: Bool

    public init(
        uploadMode: MeetingDetectionUploadMode = .automaticCandidateUpload,
        unknownIdentityUploadAllowed: Bool = true,
        automaticRecordingRules: [String: AutomaticRecordingRule] = [:],
        unknownTargetRule: AutomaticRecordingRule = .ask,
        customTargetRules: [String: AutomaticRecordingRule] = [:],
        customTargetDisplayNames: [String: String] = [:],
        browserAccessibilityEnabled: Bool = false,
        browserScriptingEnabled: Bool = false
    ) {
        self.uploadMode = uploadMode
        self.unknownIdentityUploadAllowed = unknownIdentityUploadAllowed
        self.automaticRecordingRules = automaticRecordingRules
        self.unknownTargetRule = unknownTargetRule
        self.customTargetRules = customTargetRules
        self.customTargetDisplayNames = customTargetDisplayNames
        self.browserAccessibilityEnabled = browserAccessibilityEnabled
        self.browserScriptingEnabled = browserScriptingEnabled
    }

    private enum CodingKeys: String, CodingKey {
        case uploadMode
        case unknownIdentityUploadAllowed
        case automaticRecordingRules
        case unknownTargetRule
        case customTargetRules
        case customTargetDisplayNames
        case browserAccessibilityEnabled
        case browserScriptingEnabled
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        uploadMode = try container.decodeIfPresent(
            MeetingDetectionUploadMode.self,
            forKey: .uploadMode
        ) ?? .automaticCandidateUpload
        unknownIdentityUploadAllowed = try container.decodeIfPresent(
            Bool.self,
            forKey: .unknownIdentityUploadAllowed
        ) ?? true
        automaticRecordingRules = try container.decodeIfPresent(
            [String: AutomaticRecordingRule].self,
            forKey: .automaticRecordingRules
        ) ?? [:]
        unknownTargetRule = try container.decodeIfPresent(
            AutomaticRecordingRule.self,
            forKey: .unknownTargetRule
        ) ?? .ask
        customTargetRules = try container.decodeIfPresent(
            [String: AutomaticRecordingRule].self,
            forKey: .customTargetRules
        ) ?? [:]
        customTargetDisplayNames = try container.decodeIfPresent(
            [String: String].self,
            forKey: .customTargetDisplayNames
        ) ?? [:]
        browserAccessibilityEnabled = try container.decodeIfPresent(
            Bool.self,
            forKey: .browserAccessibilityEnabled
        ) ?? false
        browserScriptingEnabled = try container.decodeIfPresent(
            Bool.self,
            forKey: .browserScriptingEnabled
        ) ?? false
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(uploadMode, forKey: .uploadMode)
        try container.encode(unknownIdentityUploadAllowed, forKey: .unknownIdentityUploadAllowed)
        try container.encode(automaticRecordingRules, forKey: .automaticRecordingRules)
        try container.encode(unknownTargetRule, forKey: .unknownTargetRule)
        try container.encode(customTargetRules, forKey: .customTargetRules)
        try container.encode(customTargetDisplayNames, forKey: .customTargetDisplayNames)
        try container.encode(browserAccessibilityEnabled, forKey: .browserAccessibilityEnabled)
        try container.encode(browserScriptingEnabled, forKey: .browserScriptingEnabled)
    }

    public var policySummary: MeetingDetectionPolicySummary {
        MeetingDetectionPolicySummary(
            detectionMode: .detectAndAsk,
            uploadMode: uploadMode,
            unknownIdentityUploadAllowed: unknownIdentityUploadAllowed
        )
    }

    public func allowsDetectorAssistedStart(
        reason: MeetingDetectionStartReason,
        targetID: String
    ) -> Bool {
        guard recordingRule(for: targetID) != .never else { return false }
        guard reason == .savedTargetPolicy else { return true }
        return recordingRule(for: targetID) == .always
    }

    public func recordingRule(for targetID: String) -> AutomaticRecordingRule {
        if let custom = customTargetRules[targetID] {
            return custom
        }
        if let rule = automaticRecordingRules[targetID] {
            return rule
        }
        return .ask
    }

    public mutating func setRecordingRule(_ rule: AutomaticRecordingRule, for targetID: String) {
        if customTargetRules[targetID] != nil {
            customTargetRules[targetID] = rule
        } else {
            automaticRecordingRules[targetID] = rule
        }
    }

    public mutating func rememberCustomTarget(
        id: String,
        displayName: String,
        rule: AutomaticRecordingRule
    ) {
        let safeName = String(displayName.trimmingCharacters(in: .whitespacesAndNewlines).prefix(80))
        customTargetRules[id] = rule
        if !safeName.isEmpty {
            customTargetDisplayNames[id] = safeName
        }
    }

    public mutating func removeCustomTarget(id: String) {
        customTargetRules.removeValue(forKey: id)
        customTargetDisplayNames.removeValue(forKey: id)
    }
}

public final class MeetingDetectionSettingsStore: @unchecked Sendable {
    private let settingsURL: URL
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder
    // ponytail: one queue for tiny local settings files; split by path only if writes contend.
    private static let queue = DispatchQueue(label: "pro.2brain.graf.meeting-detection-settings", qos: .utility)

    public init(
        settingsURL: URL? = nil,
        channel: GrafAppChannel = .current,
        encoder: JSONEncoder = MeetingDetectionCoding.encoder(),
        decoder: JSONDecoder = MeetingDetectionCoding.decoder()
    ) {
        self.settingsURL = settingsURL ?? Self.defaultSettingsURL(channel: channel)
        self.encoder = encoder
        self.decoder = decoder
    }

    public static func defaultSettingsURL(channel: GrafAppChannel = .current) -> URL {
        MeetingDetectionAppModule.settingsURL(channel: channel)
    }

    public func load() throws -> MeetingDetectionSettings {
        try Self.queue.sync { try loadLocked() }
    }

    public func save(_ settings: MeetingDetectionSettings) throws {
        try Self.queue.sync { try saveLocked(settings) }
    }

    /// Patch the latest persisted state so another settings surface cannot lose changes.
    public func update(_ transform: (inout MeetingDetectionSettings) -> Void) throws -> MeetingDetectionSettings {
        try Self.queue.sync {
            var settings = try loadLocked()
            transform(&settings)
            try saveLocked(settings)
            return settings
        }
    }

    /// Adds only missing verified applications as `ask` and preserves every
    /// existing explicit rule. This also creates the first-install document.
    public func applyFirstInstallDefaults(targetIDs: Set<String>) throws -> MeetingDetectionSettings? {
        guard !targetIDs.isEmpty else { return nil }
        return try Self.queue.sync {
            let current = try loadLocked()
            var updated = current
            for targetID in targetIDs where updated.automaticRecordingRules[targetID] == nil {
                updated.automaticRecordingRules[targetID] = .ask
            }
            guard updated != current else { return nil }
            try saveLocked(updated)
            return updated
        }
    }

    private func loadLocked() throws -> MeetingDetectionSettings {
        guard FileManager.default.fileExists(atPath: settingsURL.path) else {
            return MeetingDetectionSettings()
        }
        return try decoder.decode(
            MeetingDetectionSettings.self,
            from: Data(contentsOf: settingsURL)
        )
    }

    private func saveLocked(_ settings: MeetingDetectionSettings) throws {
        try FileManager.default.createDirectory(
            at: settingsURL.deletingLastPathComponent(),
            withIntermediateDirectories: true
        )
        try encoder.encode(settings).write(to: settingsURL, options: [.atomic])
    }
}
