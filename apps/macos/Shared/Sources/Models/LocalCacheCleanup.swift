import Foundation

public enum LocalCacheCleanupAction: String, Codable, CaseIterable, Equatable, Sendable {
    case manualCleanup = "manual_cleanup"
    case automaticEviction = "automatic_eviction"
}

public enum LocalCacheCleanupReceiptState: String, Codable, Equatable, Sendable {
    case pending
    case completed
    case noop
}

/// Durable, non-private evidence of a local transcription cleanup. It never
/// contains a path, title, transcript, token or raw server identifier.
public struct LocalCacheCleanupReceipt: Codable, Equatable, Sendable {
    public static let schemaVersion = "local-cache-cleanup-receipt.v1"

    public let schemaVersion: String
    public let action: LocalCacheCleanupAction
    public let state: LocalCacheCleanupReceiptState
    public let localRecordingFingerprint: String
    public let meetingFingerprint: String
    public let mediaRevisionFingerprint: String
    public let playbackRevisionFingerprint: String
    public let verifiedAt: Date
    public let bytes: Int64
    public let ownerScopeFingerprint: String
    public let appVersion: String
    public let createdAt: Date

    public init(
        action: LocalCacheCleanupAction,
        state: LocalCacheCleanupReceiptState,
        localRecordingFingerprint: String,
        meetingFingerprint: String,
        mediaRevisionFingerprint: String,
        playbackRevisionFingerprint: String,
        verifiedAt: Date,
        bytes: Int64,
        ownerScopeFingerprint: String,
        appVersion: String,
        createdAt: Date
    ) {
        self.schemaVersion = Self.schemaVersion
        self.action = action
        self.state = state
        self.localRecordingFingerprint = localRecordingFingerprint
        self.meetingFingerprint = meetingFingerprint
        self.mediaRevisionFingerprint = mediaRevisionFingerprint
        self.playbackRevisionFingerprint = playbackRevisionFingerprint
        self.verifiedAt = verifiedAt
        self.bytes = max(0, bytes)
        self.ownerScopeFingerprint = ownerScopeFingerprint
        self.appVersion = appVersion
        self.createdAt = createdAt
    }

    public func withState(
        _ state: LocalCacheCleanupReceiptState,
        createdAt: Date
    ) -> LocalCacheCleanupReceipt {
        LocalCacheCleanupReceipt(
            action: action,
            state: state,
            localRecordingFingerprint: localRecordingFingerprint,
            meetingFingerprint: meetingFingerprint,
            mediaRevisionFingerprint: mediaRevisionFingerprint,
            playbackRevisionFingerprint: playbackRevisionFingerprint,
            verifiedAt: verifiedAt,
            bytes: bytes,
            ownerScopeFingerprint: ownerScopeFingerprint,
            appVersion: appVersion,
            createdAt: createdAt
        )
    }

    /// Action + local recording + local revision identify one cleanup ledger
    /// entry. The playback revision stays in the content, so a pending intent
    /// can be found before the network proof is fetched.
    public var fileStem: String {
        Self.fileStem(
            action: action,
            localRecordingFingerprint: localRecordingFingerprint,
            mediaRevisionFingerprint: mediaRevisionFingerprint
        )
    }

    public static func fileStem(
        action: LocalCacheCleanupAction,
        localRecordingFingerprint: String,
        mediaRevisionFingerprint: String
    ) -> String {
        "receipt-\(action.rawValue)-\(localRecordingFingerprint)-\(mediaRevisionFingerprint)"
    }
}

public enum LocalCacheCleanupOutcome: Equatable, Sendable {
    case completed(bytes: Int64)
    case noop
    case notEligible(primaryReason: LocalCacheEligibilityReason, allReasons: [LocalCacheEligibilityReason])
    case unexpectedMissing
    case scopeChanged
    case localFileChanged
    case failed(code: String)
}

public enum LocalCacheByteFormat {
    public static func string(from bytes: Int64) -> String {
        let clamped = Double(max(0, bytes))
        let locale = GrafL10n.currentLocale
        let formatter = NumberFormatter()
        formatter.locale = locale.foundationLocale
        formatter.numberStyle = .decimal
        formatter.minimumFractionDigits = 0
        if clamped >= 1_000_000_000 {
            formatter.maximumFractionDigits = 2
            let number = formatter.string(from: NSNumber(value: clamped / 1_000_000_000)) ?? "0"
            return GrafL10n.format("bytes.gb", ["value": number], locale: locale)
        }
        if clamped >= 1_000_000 {
            formatter.maximumFractionDigits = 1
            let number = formatter.string(from: NSNumber(value: clamped / 1_000_000)) ?? "0"
            return GrafL10n.format("bytes.mb", ["value": number], locale: locale)
        }
        formatter.maximumFractionDigits = 0
        let number = formatter.string(from: NSNumber(value: (clamped / 1_000).rounded())) ?? "0"
        return GrafL10n.format("bytes.kb", ["value": number], locale: locale)
    }
}

/// One local WAV that is locally eligible for the manual cleanup surface. It
/// carries only a date and a byte count; the panel never renders a meeting
/// title or a path.
public struct LocalCacheCleanupCandidate: Identifiable, Equatable, Sendable {
    public let itemID: String
    public let startedAt: Date
    public let bytes: Int64

    public var id: String { itemID }

    public init(itemID: String, startedAt: Date, bytes: Int64) {
        self.itemID = itemID
        self.startedAt = startedAt
        self.bytes = max(0, bytes)
    }
}

/// Shared local eligibility for the manual surface. Server proof is revalidated
/// by `LocalCacheCleanupService`; this policy only decides whether the action
/// should be offered at all.
public enum LocalCacheCleanupCandidatePolicy {
    public static let maximumPanelCandidates = 30

    public static func cleanupBytes(for item: DesktopUploadQueueItem) -> Int64? {
        guard item.state == .uploaded,
              item.isV5Package,
              item.partialContinuity != true,
              !item.lifecycleBlocksContent,
              item.isLocalUnbound != true,
              item.meetingId != nil || item.serverTruth.meetingId != nil,
              let bytes = LocalCacheEligibility.expectedTranscriptionBytes(for: item),
              bytes > 0 else {
            return nil
        }
        return bytes
    }

    public static func eligibleCandidateCount(for items: [DesktopUploadQueueItem]) -> Int {
        items.reduce(into: 0) { count, item in
            if cleanupBytes(for: item) != nil { count += 1 }
        }
    }

    public static func panelCandidates(
        for items: [DesktopUploadQueueItem],
        limit: Int = maximumPanelCandidates
    ) -> [LocalCacheCleanupCandidate] {
        guard limit > 0 else { return [] }
        return items
            .compactMap { item -> LocalCacheCleanupCandidate? in
                guard let bytes = cleanupBytes(for: item) else { return nil }
                return LocalCacheCleanupCandidate(
                    itemID: item.id,
                    startedAt: item.displayStartedAt,
                    bytes: bytes
                )
            }
            .sorted {
                if $0.startedAt != $1.startedAt { return $0.startedAt < $1.startedAt }
                return $0.itemID < $1.itemID
            }
            .prefix(limit)
            .map { $0 }
    }
}

public enum LocalCacheCleanupCopy {
    public static var actionTitle: String { GrafL10n.tr("localCache.actionTitle") }
    public static var confirmationTitle: String { GrafL10n.tr("localCache.confirmationTitle") }
    public static var confirmationBody: String { GrafL10n.tr("localCache.confirmationBody") }
    public static var cancelTitle: String { GrafL10n.tr("common.cancel") }
    public static var success: String { GrafL10n.tr("localCache.success") }
    public static var noop: String { GrafL10n.tr("localCache.noop") }
    public static var unexpectedMissing: String { GrafL10n.tr("localCache.unexpectedMissing") }
    public static var scopeChanged: String { GrafL10n.tr("localCache.scopeChanged") }
    public static var localFileChanged: String { GrafL10n.tr("localCache.localFileChanged") }
    public static var defaultUnavailable: String { GrafL10n.tr("localCache.defaultUnavailable") }

    public static var accessibilityAction: String { GrafL10n.tr("localCache.accessibilityAction") }
    public static var accessibilityConfirmation: String { GrafL10n.tr("localCache.accessibilityConfirmation") }

    public static var cacheTitle: String { GrafL10n.tr("localCache.title") }
    public static var cacheExplanation: String { GrafL10n.tr("localCache.explanation") }
    public static var autoEvictionToggle: String { GrafL10n.tr("localCache.autoEvictionToggle") }
    public static var autoEvictionToggleDetail: String { GrafL10n.tr("localCache.autoEvictionDetail") }
    public static var autoEvictionDisabled: String { GrafL10n.tr("localCache.autoEvictionDisabled") }
    public static var autoEvictionOperatorOverride: String { GrafL10n.tr("localCache.autoEvictionOperatorOverride") }
    public static var cacheWarning: String { GrafL10n.tr("localCache.warning") }

    public static func spaceLine(size: String) -> String {
        GrafL10n.format("localCache.spaceLine", ["size": size])
    }

    public static func confirmButtonTitle(size: String) -> String {
        GrafL10n.format("localCache.confirmButton", ["size": size])
    }

    public static func evictionResult(size: String) -> String {
        GrafL10n.format("localCache.evictionResult", ["size": size])
    }

    public static func statusLine(used: String, budget: String) -> String {
        GrafL10n.format("localCache.statusLine", ["used": used, "budget": budget])
    }

    public static func accessibilityStatus(used: String, budget: String) -> String {
        GrafL10n.format("localCache.accessibilityStatus", ["used": used, "budget": budget])
    }

    public static func accessibilityToggle(detail: String) -> String {
        GrafL10n.format("localCache.accessibilityToggle", ["detail": detail])
    }

    public static func reason(_ code: LocalCacheEligibilityReason) -> String {
        switch code {
        case .proofMissing:
            return GrafL10n.tr("localCache.reason.proofMissing")
        case .proofStale:
            return GrafL10n.tr("localCache.reason.proofStale")
        case .revisionMismatch:
            return GrafL10n.tr("localCache.reason.revisionMismatch")
        case .playbackNotAvailable:
            return GrafL10n.tr("localCache.reason.playbackNotAvailable")
        case .playbackNotVerified:
            return GrafL10n.tr("localCache.reason.playbackNotVerified")
        case .archiveAudioFalse, .archiveAudioUnknown:
            return GrafL10n.tr("localCache.reason.archiveAudioFalse")
        case .retentionUnsafe, .retentionUnknown, .retentionExpired, .retentionTooClose:
            return GrafL10n.tr("localCache.reason.retentionUnsafe")
        case .deletionOperationOpen:
            return GrafL10n.tr("localCache.reason.deletionOpen")
        case .confirmedDeletion:
            return GrafL10n.tr("localCache.reason.confirmedDeletion")
        case .accountScopeMismatch:
            return GrafL10n.tr("localCache.reason.accountScopeMismatch")
        case .localArtifactsMissing, .localArtifactsOutsideRoot:
            return GrafL10n.tr("localCache.reason.localArtifactsMissing")
        case .localIntegrityUnverified:
            return GrafL10n.tr("localCache.reason.localIntegrityUnverified")
        case .dependencyUnavailable:
            return GrafL10n.tr("localCache.reason.dependencyUnavailable")
        default:
            return defaultUnavailable
        }
    }

    public static func outcomeMessage(_ outcome: LocalCacheCleanupOutcome) -> String {
        switch outcome {
        case .completed:
            return success
        case .noop:
            return noop
        case .unexpectedMissing:
            return unexpectedMissing
        case .scopeChanged:
            return scopeChanged
        case .localFileChanged:
            return localFileChanged
        case .notEligible(let primaryReason, _):
            return reason(primaryReason)
        case .failed:
            return defaultUnavailable
        }
    }
}
