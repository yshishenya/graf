import Foundation
import TwoBrainRecShared

public struct MeetingDetectionTelemetryConfiguration: Equatable, Sendable {
    public let clientVersion: String
    public let osVersionMajor: String
    public let candidateFilterVersion: String

    public init(
        clientVersion: String = "local-macos",
        osVersionMajor: String = ProcessInfo.processInfo.operatingSystemVersion.majorVersion.description,
        candidateFilterVersion: String = MeetingDetectionCandidateFilter.version
    ) {
        self.clientVersion = clientVersion
        self.osVersionMajor = osVersionMajor
        self.candidateFilterVersion = candidateFilterVersion
    }
}

public final class MeetingDetectionTelemetryRollupStore: @unchecked Sendable {
    public typealias Clock = @Sendable () -> Date

    private let directoryURL: URL
    private let configuration: MeetingDetectionTelemetryConfiguration
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder
    private let calendar: Calendar
    private let clock: Clock
    private let queue = DispatchQueue(label: "pro.2brain.graf.meeting-detection-rollups", qos: .utility)

    public init(
        directoryURL: URL? = nil,
        channel: GrafAppChannel = .current,
        configuration: MeetingDetectionTelemetryConfiguration = MeetingDetectionTelemetryConfiguration(),
        encoder: JSONEncoder = MeetingDetectionCoding.encoder(),
        decoder: JSONDecoder = MeetingDetectionCoding.decoder(),
        calendar: Calendar = Calendar(identifier: .gregorian),
        clock: @escaping Clock = Date.init
    ) {
        self.directoryURL = directoryURL ?? Self.defaultRollupDirectoryURL(channel: channel)
        self.configuration = configuration
        self.encoder = encoder
        self.decoder = decoder
        var utcCalendar = calendar
        utcCalendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .gmt
        self.calendar = utcCalendar
        self.clock = clock
    }

    public static func defaultRollupDirectoryURL(
        fileManager: FileManager = .default,
        applicationSupportURL: URL? = nil,
        channel: GrafAppChannel = .current
    ) -> URL {
        MeetingDetectionAppModule.applicationSupportDirectory(
            fileManager: fileManager,
            applicationSupportURL: applicationSupportURL,
            channel: channel
        )
            .appendingPathComponent("TelemetryRollups", isDirectory: true)
    }

    public func recordObservation(
        _ observation: MeetingDetectionAppObservation,
        decision: MeetingDetectionCandidateDecision,
        registryVersion: String,
        settings: MeetingDetectionSettings,
        userRememberedCount: Int = 0,
        now: Date? = nil
    ) throws -> MeetingDetectionTelemetryDocument {
        try queue.sync {
            let timestamp = now ?? clock()
            var document = try loadOrCreateDocument(
                registryVersion: registryVersion,
                settings: settings,
                day: timestamp
            )
            let rollup = Self.rollup(
                from: observation,
                decision: decision,
                userRememberedCount: userRememberedCount
            )
            document.unknownNativeAppRollups.append(rollup)
            document.resourceRollup.diskBytesWritten += 1
            try save(document, for: timestamp)
            _ = try pruneLocked(now: timestamp, maxAgeDays: 14, maxTotalBytes: 1_000_000)
            return document
        }
    }

    public func recordBrowserDomainObservation(
        rawDomain: String,
        candidateScore: Int,
        reasons: [MeetingDetectionCandidateReason] = [.stableMicDuration],
        manualRecordNearbyCount: Int = 0,
        calendarOrJoinHintCount: Int = 0,
        userRememberedCount: Int = 0,
        registryVersion: String,
        settings: MeetingDetectionSettings,
        now: Date? = nil
    ) throws -> MeetingDetectionTelemetryDocument? {
        guard let host = Self.sanitizedBareDomain(rawDomain) else { return nil }
        return try queue.sync {
            let timestamp = now ?? clock()
            var document = try loadOrCreateDocument(
                registryVersion: registryVersion,
                settings: settings,
                day: timestamp
            )
            let allowRaw = settings.uploadMode == .automaticCandidateUpload &&
                settings.unknownIdentityUploadAllowed &&
                candidateScore >= 4
            let rollup = MeetingDetectionUnknownBrowserDomainRollup(
                identityMode: allowRaw ? "raw_candidate_allowed" : "redacted",
                uploadEligibility: allowRaw ? "server_candidate_upload" : "local_only_low_score",
                candidateScore: min(20, max(0, candidateScore)),
                candidateReasons: reasons.isEmpty ? [.stableMicDuration] : reasons,
                domain: allowRaw ? host : nil,
                stableObservationCount: 1,
                manualRecordNearbyCount: max(0, manualRecordNearbyCount),
                calendarOrJoinHintCount: max(0, calendarOrJoinHintCount),
                userRememberedCount: max(0, userRememberedCount)
            )
            document.unknownBrowserDomainRollups.append(rollup)
            document.resourceRollup.diskBytesWritten += 1
            try save(document, for: timestamp)
            _ = try pruneLocked(now: timestamp, maxAgeDays: 14, maxTotalBytes: 1_000_000)
            return document
        }
    }

    static func sanitizedBareDomain(_ raw: String) -> String? {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let intranetSuffixes = [".local", ".internal", ".lan", ".home.arpa", ".invalid", ".localhost"]
        let forbiddenTokens = ["secret", "password", "passcode", "token", "x-amz-", "signed_url", "raw_audio", "transcript_text"]
        guard !trimmed.isEmpty, trimmed.count <= 200,
              !trimmed.contains("://"), !trimmed.contains("/"),
              !trimmed.contains("?"), !trimmed.contains("#"),
              !trimmed.contains("@"), !trimmed.contains(".."),
              !intranetSuffixes.contains(where: { trimmed.hasSuffix($0) }),
              !forbiddenTokens.contains(where: { trimmed.contains($0) }),
              trimmed.range(of: #"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"#, options: .regularExpression) != nil,
              trimmed.range(of: #"^\d{1,3}(?:\.\d{1,3}){3}$"#, options: .regularExpression) == nil
        else { return nil }
        return trimmed
    }

    public func pendingDocuments() throws -> [MeetingDetectionTelemetryDocument] {
        try queue.sync {
            try rollupFileURLs().compactMap { url in
                try decoder.decode(MeetingDetectionTelemetryDocument.self, from: Data(contentsOf: url))
            }
        }
    }

    public func pendingDocumentURLs() throws -> [URL] {
        try queue.sync {
            try rollupFileURLs()
        }
    }

    public func removeDocument(at url: URL) throws {
        try queue.sync {
            if FileManager.default.fileExists(atPath: url.path) {
                try FileManager.default.removeItem(at: url)
            }
        }
    }

    @discardableResult
    public func prune(now: Date? = nil, maxAgeDays: Int = 14, maxTotalBytes: Int = 1_000_000) throws -> [URL] {
        try queue.sync {
            try pruneLocked(now: now ?? clock(), maxAgeDays: maxAgeDays, maxTotalBytes: maxTotalBytes)
        }
    }

    public func documentURL(for day: Date) -> URL {
        directoryURL.appendingPathComponent("rollup-\(Self.dayFormatter.string(from: calendar.startOfDay(for: day))).json")
    }

    public static func uploadableCopy(
        of document: MeetingDetectionTelemetryDocument
    ) -> MeetingDetectionTelemetryDocument? {
        var copy = document
        copy.unknownNativeAppRollups = document.unknownNativeAppRollups.filter {
            $0.uploadEligibility == "server_candidate_upload" &&
                $0.identityMode == "raw_candidate_allowed" &&
                $0.bundleId != nil
        }
        copy.unknownBrowserDomainRollups = document.unknownBrowserDomainRollups.filter {
            $0.uploadEligibility == "server_candidate_upload" &&
                $0.identityMode == "raw_candidate_allowed" &&
                $0.domain != nil
        }
        guard !copy.unknownNativeAppRollups.isEmpty ||
                !copy.unknownBrowserDomainRollups.isEmpty ||
                !copy.targetRollups.isEmpty else {
            return nil
        }
        return copy
    }

    private func loadOrCreateDocument(
        registryVersion: String,
        settings: MeetingDetectionSettings,
        day: Date
    ) throws -> MeetingDetectionTelemetryDocument {
        let url = documentURL(for: day)
        if FileManager.default.fileExists(atPath: url.path) {
            return try decoder.decode(MeetingDetectionTelemetryDocument.self, from: Data(contentsOf: url))
        }
        let start = calendar.startOfDay(for: day)
        let end = calendar.date(byAdding: .day, value: 1, to: start) ?? day
        return MeetingDetectionTelemetryDocument(
            clientVersion: configuration.clientVersion,
            osVersionMajor: configuration.osVersionMajor,
            registryVersion: registryVersion,
            candidateFilterVersion: configuration.candidateFilterVersion,
            createdAt: day,
            rollupWindow: MeetingDetectionRollupWindow(startedAt: start, endedAt: end),
            policy: settings.policySummary
        )
    }

    private func save(_ document: MeetingDetectionTelemetryDocument, for day: Date) throws {
        try FileManager.default.createDirectory(at: directoryURL, withIntermediateDirectories: true)
        try encoder.encode(document).write(to: documentURL(for: day), options: [.atomic])
    }

    private func rollupFileURLs() throws -> [URL] {
        guard FileManager.default.fileExists(atPath: directoryURL.path) else {
            return []
        }
        return try FileManager.default.contentsOfDirectory(
            at: directoryURL,
            includingPropertiesForKeys: [.contentModificationDateKey, .fileSizeKey],
            options: [.skipsHiddenFiles]
        )
        .filter { $0.lastPathComponent.hasPrefix("rollup-") && $0.pathExtension == "json" }
        .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    private func pruneLocked(now: Date, maxAgeDays: Int, maxTotalBytes: Int) throws -> [URL] {
        let cutoff = calendar.date(byAdding: .day, value: -maxAgeDays, to: now) ?? now
        var removed: [URL] = []
        var files = try rollupFileURLs().map { url in
            (url: url, attributes: try FileManager.default.attributesOfItem(atPath: url.path))
        }
        for file in files {
            let fileDay = Self.dayDate(from: file.url) ??
                (file.attributes[.modificationDate] as? Date ?? .distantPast)
            if fileDay < cutoff {
                try FileManager.default.removeItem(at: file.url)
                removed.append(file.url)
            }
        }
        files = try rollupFileURLs().map { url in
            (url: url, attributes: try FileManager.default.attributesOfItem(atPath: url.path))
        }
        var totalBytes = files.reduce(0) { partial, file in
            partial + ((file.attributes[.size] as? NSNumber)?.intValue ?? 0)
        }
        for file in files.sorted(by: { lhs, rhs in
            let left = lhs.attributes[.modificationDate] as? Date ?? .distantPast
            let right = rhs.attributes[.modificationDate] as? Date ?? .distantPast
            return left < right
        }) where totalBytes > maxTotalBytes {
            let size = (file.attributes[.size] as? NSNumber)?.intValue ?? 0
            try FileManager.default.removeItem(at: file.url)
            totalBytes -= size
            removed.append(file.url)
        }
        return removed
    }

    private static func rollup(
        from observation: MeetingDetectionAppObservation,
        decision: MeetingDetectionCandidateDecision,
        userRememberedCount: Int = 0
    ) -> MeetingDetectionUnknownNativeAppRollup {
        let isUploadable = decision.shouldUploadCandidateIdentity
        let suppressionReasons = decision.suppressionReasons
        let candidateReasons = decision.candidateReasons.isEmpty ? [.stableMicDuration] : decision.candidateReasons
        return MeetingDetectionUnknownNativeAppRollup(
            identityMode: isUploadable ? "raw_candidate_allowed" : "redacted",
            uploadEligibility: isUploadable ? "server_candidate_upload" : uploadEligibility(for: suppressionReasons),
            candidateScore: decision.candidateScore,
            candidateReasons: candidateReasons,
            suppressionReasons: suppressionReasons,
            bundleId: isUploadable ? observation.bundleID : nil,
            displayName: isUploadable ? observation.displayName : nil,
            signingTeamId: isUploadable ? observation.signingTeamID : nil,
            version: isUploadable ? observation.version : nil,
            stableObservationCount: observation.stableObservationCount,
            durationBuckets: .bucket(for: observation.activeDurationSeconds),
            manualRecordNearbyCount: observation.manualRecordNearbyCount,
            calendarOrJoinHintCount: observation.calendarOrJoinHintCount,
            userRememberedCount: max(0, userRememberedCount)
        )
    }

    private static func uploadEligibility(
        for suppressionReasons: [MeetingDetectionSuppressionReason]
    ) -> String {
        suppressionReasons.contains(.knownNonTarget) ? "local_only_non_target" : "local_only_low_score"
    }

    private static let dayFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter
    }()

    private static func dayDate(from url: URL) -> Date? {
        let name = url.deletingPathExtension().lastPathComponent
        guard name.hasPrefix("rollup-") else {
            return nil
        }
        return dayFormatter.date(from: String(name.dropFirst("rollup-".count)))
    }
}
