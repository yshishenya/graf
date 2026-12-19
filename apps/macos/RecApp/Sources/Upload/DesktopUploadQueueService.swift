import AVFoundation
import CryptoKit
import Foundation
import TwoBrainRecShared

public enum DesktopUploadQueueServiceError: Error, CustomStringConvertible, Sendable {
    case shortRecordingDiscarded
    case manifestMissing(URL)
    case packageNotFound(String)
    case localArtifactOutsideRecordingsRoot(String)
    case localPlaybackUnavailable(String)
    case localDeletionUnavailable(String)

    public var description: String {
        switch self {
        case .shortRecordingDiscarded:
            return "short_recording_discarded"
        case .manifestMissing(let url):
            return "manifest_missing:\(url.lastPathComponent)"
        case .packageNotFound(let id):
            return "package_not_found:\(id)"
        case .localArtifactOutsideRecordingsRoot(let path):
            return "local_artifact_outside_recordings_root:\(URL(fileURLWithPath: path).lastPathComponent)"
        case .localPlaybackUnavailable(let itemId):
            return "local_playback_unavailable:\(itemId)"
        case .localDeletionUnavailable(let itemId):
            return "local_deletion_unavailable:\(itemId)"
        }
    }
}

public enum DesktopUploadFollowUpReason {
    public static let localPurgeAcknowledgementRetry = "local_purge_ack_retry"
    public static let scheduledRetry = "scheduled_retry"

    public static func processing(after reason: String) -> String {
        reason.hasPrefix("processing_follow_up") ? "processing_follow_up" : "processing_follow_up_after_\(reason)"
    }
}

private extension LocalRecordingManifest {
    var isServerUploadEligible: Bool {
        isV5Package && shortRecordingDiscarded != true &&
            Self.sessionStatusAllowsUpload(status, failureReason: failureReason) &&
            !externalEgressStarted &&
            !transcriptionStarted &&
            scopeApproval?.isAcceptedForMeetingRecording == true &&
            permissions?.allowsAcceptedRecording == true &&
            Self.isUploadSafeFailure(failureReason) &&
            tracks.allSatisfy(\.isServerUploadEligible)
    }

    private static func sessionStatusAllowsUpload(
        _ status: LocalRecordingSessionStatus,
        failureReason: LocalRecordingFailureReason
    ) -> Bool {
        switch status {
        case .saved, .degraded:
            return true
        case .failed:
            return isUploadSafeFailure(failureReason)
        case .active, .blocked:
            return false
        }
    }

    private static func isUploadSafeFailure(_ reason: LocalRecordingFailureReason) -> Bool {
        switch reason {
        case .none, .emptyRequiredTrack, .formatNotReady, .timelineMisaligned,
             .silentInput, .noFrames, .stoppedBeforeFrames, .historicalPackage:
            return true
        case .directoryUnavailable, .writeFailed, .finalizationFailed,
             .permissionDenied, .scopeUnavailable, .protectedAudioBlocked, .captureFailed,
             .cpuGateFailed, .deviceUnavailable,
             .appClosed, .unknown:
            return false
        }
    }
}

private extension LocalRecordingTrack {
    var isServerUploadEligible: Bool {
        Self.trackStatusAllowsUpload(status, failureReason: failureReason) &&
            Self.isUploadSafeFailure(failureReason)
    }

    private static func trackStatusAllowsUpload(
        _ status: LocalRecordingTrackStatus,
        failureReason: LocalRecordingFailureReason
    ) -> Bool {
        switch status {
        case .saved, .degraded:
            return true
        case .failed, .blocked:
            return isUploadSafeFailure(failureReason)
        case .pending, .recording, .missing:
            return false
        }
    }

    private static func isUploadSafeFailure(_ reason: LocalRecordingFailureReason) -> Bool {
        switch reason {
        case .none, .emptyRequiredTrack, .formatNotReady, .timelineMisaligned,
             .silentInput, .noFrames, .stoppedBeforeFrames, .historicalPackage:
            return true
        case .directoryUnavailable, .writeFailed, .finalizationFailed,
             .permissionDenied, .scopeUnavailable, .protectedAudioBlocked, .captureFailed,
             .cpuGateFailed, .deviceUnavailable,
             .appClosed, .unknown:
            return false
        }
    }
}

public final class DesktopUploadQueueService: @unchecked Sendable {
    public typealias Clock = @Sendable () -> Date
    public typealias ProgressObserver = @Sendable ([DesktopUploadQueueItem]) async -> Void
    private static let processingFollowUpWindowSeconds: TimeInterval = 15 * 60
    private static let uploadedReconciliationStaleSeconds: TimeInterval = 60
    private static let finalProcessingStatuses: Set<String> = [
        "processed",
        "blocked",
        "failed_terminal",
        "canceled"
    ]

    private let queueURL: URL
    public let recordingsRootURL: URL
    private let policy: LocalBufferPolicy
    private let manifestService: LocalRecordingManifestService
    private let client: DesktopUploadClientProtocol?
    private let clock: Clock
    private let queue = DispatchQueue(label: "pro.2brain.graf.desktop-upload-queue", qos: .utility)
    private var document: DesktopUploadQueueDocument?
    private var activeSupportIncidentItemIDs: Set<String> = []
    private var deletionExecutionInProgress = false
    private var localPurgeInProgress = false
    private var allowsOfflineScopeRestore = true
    private var deletionScopeGeneration = 0
    private var activeDeletionScope: RecordingDeletionScope?
    private var lifecycleSyncTask: (id: UUID, task: Task<Void, Error>)?
    private var lifecyclePriorityItemIDs: Set<String> = []
    private var visibleLifecycleItemIDs: Set<String> = []
    private var lifecycleBackgroundCursor: String?
    private var deletionScopeRefreshTask: (id: UUID, task: Task<Bool, Error>)?

    public init(
        queueURL: URL? = nil,
        recordingsRootURL: URL? = nil,
        channel: GrafAppChannel = .current,
        policy: LocalBufferPolicy = LocalBufferService.defaultPolicy,
        manifestService: LocalRecordingManifestService = LocalRecordingManifestService(),
        client: DesktopUploadClientProtocol? = DesktopUploadClient.configuredFromEnvironment(),
        clock: @escaping Clock = Date.init
    ) {
        self.queueURL = queueURL ?? Self.defaultQueueURL(channel: channel)
        self.recordingsRootURL = recordingsRootURL ?? LocalRecordingStore(channel: channel).rootURL
        self.policy = policy
        self.manifestService = manifestService
        self.client = client
        self.clock = clock
    }

    public static func defaultQueueURL(
        fileManager: FileManager = .default,
        applicationSupportURL: URL? = nil,
        channel: GrafAppChannel = .current
    ) -> URL {
        let base = MeetingDetectionAppModule.applicationSupportBaseURL(
            fileManager: fileManager,
            applicationSupportURL: applicationSupportURL
        )
        return base
            .appendingPathComponent(channel.applicationSupportFolderName, isDirectory: true)
            .appendingPathComponent("UploadQueue", isDirectory: true)
            .appendingPathComponent("upload-queue.json")
    }

    public func loadItems() throws -> [DesktopUploadQueueItem] {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            if allowsOfflineScopeRestore, activeDeletionScope == nil,
               let context = document.lastAuthenticatedContext,
               context.sessionFingerprint == client?.recordingSessionFingerprint {
                activeDeletionScope = context.scope
                document = try loadDocumentOnQueue()
            }
            return document.items.filter { !isShortRecordingDiscarded($0) }.map { projectLifecycle($0, in: document) }.sortedForDisplay()
        }
    }

    public var queueFileURL: URL {
        queueURL
    }

    /// Read-only scope/generation pair for the cleanup and eviction fences.
    public func deletionScopeFence() -> (scope: RecordingDeletionScope?, generation: UInt64) {
        queue.sync { (activeDeletionScope, UInt64(max(0, deletionScopeGeneration))) }
    }

    public func isDeletionScopeCurrent(
        scope: RecordingDeletionScope?,
        generation: UInt64
    ) -> Bool {
        queue.sync {
            activeDeletionScope == scope && UInt64(max(0, deletionScopeGeneration)) == generation
        }
    }

    /// Called with an authenticated native context, never a WebView supplied account.
    public func setDeletionScope(_ scope: RecordingDeletionScope?) {
        let cancelled = queue.sync { () -> ([Task<Void, Error>], Task<Bool, Error>?) in
            activeDeletionScope = scope; allowsOfflineScopeRestore = false; deletionScopeGeneration += 1
            let cancelled = [lifecycleSyncTask?.task].compactMap { $0 }
            lifecycleSyncTask = nil
            lifecyclePriorityItemIDs.removeAll()
            visibleLifecycleItemIDs.removeAll()
            lifecycleBackgroundCursor = nil
            let refresh = deletionScopeRefreshTask?.task
            deletionScopeRefreshTask = nil
            return (cancelled, refresh)
        }
        cancelled.0.forEach { $0.cancel() }
        cancelled.1?.cancel()
    }

    public func setVisibleRecordingItemIDs(_ ids: [String]) {
        queue.sync { visibleLifecycleItemIDs = Set(ids.prefix(100)) }
    }

    private func projectLifecycle(_ item: DesktopUploadQueueItem, in document: DesktopUploadQueueDocument) -> DesktopUploadQueueItem {
        var projected = item
        projected.lifecycleAccessAvailable = item.isLocalUnbound == true ||
            (item.ownerScope != nil && item.ownerScope == activeDeletionScope)
        projected.deletionOperation = document.deletionOperations.first { operation in
            guard operation.blocksContent, let owner = item.ownerScope,
                  operation.scope.serverOrigin == owner.serverOrigin,
                  operation.scope.workspaceID == owner.workspaceID else { return false }
            switch operation.target {
            case .meeting(let id):
                return id == item.meetingId || id == item.serverTruth.meetingId
            case .ownOrigin(let id):
                return operation.scope == owner && id == item.directoryId
            }
        }
        return projected
    }

    public func refreshDeletionScope() async throws {
        // Activation/manual refresh joins an ongoing lookup instead of adding a third HTTP.
        if let sync = queue.sync(execute: { lifecycleSyncTask?.task }) {
            try await sync.value
            return
        }
        try await joinOrStartDeletionScopeRefresh()
    }

    /// The lifecycle sync itself calls this directly: joining its own task would wait on itself.
    private func joinOrStartDeletionScopeRefresh() async throws {
        let refresh = queue.sync { () -> Task<Bool, Error> in
            if let existing = deletionScopeRefreshTask { return existing.task }
            let id = UUID(), generation = deletionScopeGeneration
            let task = Task {
                defer { self.queue.sync { if self.deletionScopeRefreshTask?.id == id { self.deletionScopeRefreshTask = nil } } }
                return try await self.refreshDeletionScopeContext(generation: generation)
            }
            deletionScopeRefreshTask = (id, task)
            return task
        }
        _ = try await refresh.value
    }

    private func refreshDeletionScopeContext(generation: Int) async throws -> Bool {
        guard let client else { return false }
        try Task.checkCancellation()
        let fingerprint = client.recordingSessionFingerprint
        let scope = try await client.recordingDeletionScope()
        try Task.checkCancellation()
        let applied = try queue.sync { () -> Bool in
            guard deletionScopeGeneration == generation, fingerprint == client.recordingSessionFingerprint else { return false }
            var document = try loadDocumentOnQueue()
            document.lastAuthenticatedContext = scope.flatMap { scope in
                fingerprint.map { RecordingAuthenticatedContext(scope: scope, sessionFingerprint: $0) }
            }
            document.updatedAt = clock()
            try saveDocumentOnQueue(document)
            if activeDeletionScope != scope {
                lifecycleBackgroundCursor = nil
            }
            activeDeletionScope = scope
            allowsOfflineScopeRestore = true
            return true
        }
        return applied
    }

    public func synchronizeRecordingLifecycle(priorityItemIDs: [String] = []) async throws {
        guard client != nil else { return }
        let task = queue.sync { () -> Task<Void, Error> in
            lifecyclePriorityItemIDs.formUnion(priorityItemIDs)
            lifecyclePriorityItemIDs.formUnion(visibleLifecycleItemIDs)
            if let existing = lifecycleSyncTask { return existing.task }
            let id = UUID()
            let generation = deletionScopeGeneration
            let task = Task { try await self.runRecordingLifecycleSync(id: id, generation: generation) }
            lifecycleSyncTask = (id, task)
            return task
        }
        try await task.value
    }

    private func runRecordingLifecycleSync(id: UUID, generation: Int) async throws {
        defer {
            queue.sync {
                if lifecycleSyncTask?.id == id { lifecycleSyncTask = nil }
            }
        }
        guard let client else { return }
        try Task.checkCancellation()
        try await joinOrStartDeletionScopeRefresh()
        guard let scope = queue.sync(execute: { activeDeletionScope }) else { return }
        var checked: Set<String> = []
        var checkedBackground = false
        while true {
            try Task.checkCancellation()
            var backgroundPage = false
            let batch = try queue.sync { () throws -> [String] in
                guard deletionScopeGeneration == generation, activeDeletionScope == scope else { throw CancellationError() }
                let document = try loadDocumentOnQueue()
                let items = document.items.map { projectLifecycle($0, in: document) }
                    .filter { $0.ownerScope == scope && !$0.hasConfirmedDeletion }
                let origins = Set(items.map(\.directoryId)).subtracting(checked).sorted()
                let priority = Set(items.filter { lifecyclePriorityItemIDs.contains($0.id) || $0.deletionOperation != nil }.map(\.directoryId)).subtracting(checked)
                // Each origin is checked once; repeated opens cannot starve history.
                if !priority.isEmpty {
                    return Array(origins.filter { priority.contains($0) }.prefix(100))
                }
                if !checkedBackground {
                    checkedBackground = true
                    let following = origins.filter { $0 > (lifecycleBackgroundCursor ?? "") }
                    let page = Array((following.isEmpty ? origins : following).prefix(100))
                    if !page.isEmpty { backgroundPage = true; return page }
                }
                // Clear atomically: a trigger arriving after this point starts a new cycle.
                lifecyclePriorityItemIDs.removeAll()
                if lifecycleSyncTask?.id == id { lifecycleSyncTask = nil }
                return []
            }
            guard !batch.isEmpty else { return }
            let entries = try await client.recordingLifecycle(origins: batch, scope: scope)
            try Task.checkCancellation()
            guard entries.count == batch.count,
                  Set(entries.filter { $0.target_type == "own_origin" }.map(\.target_id)) == Set(batch),
                  entries.allSatisfy({ entry in
                      switch entry.state {
                      case "allowed", "unavailable": return true
                      case "deletion_accepted", "canceled_before_creation":
                          return entry.receipt?.matches(.ownOrigin(entry.target_id)) == true
                      default: return false
                      }
                  })
            else { throw DesktopUploadClientError.invalidResponse }
            try queue.sync {
                guard activeDeletionScope == scope, deletionScopeGeneration == generation else { throw CancellationError() }
                var document = try loadDocumentOnQueue()
                for entry in entries where entry.target_type == "own_origin" && batch.contains(entry.target_id) {
                    if ["deletion_accepted", "canceled_before_creation"].contains(entry.state), let receipt = entry.receipt {
                        let target = RecordingDeletionTarget.ownOrigin(entry.target_id)
                        let index = document.deletionOperations.firstIndex { $0.scope == scope && $0.target == target && $0.blocksContent }
                        let operation = try index.map { document.deletionOperations[$0] } ?? RecordingDeletionOperation(scope: scope, target: target, requestedAt: clock())
                        let accepted = try operation.accepting(receipt, at: clock())
                        if let index { document.deletionOperations[index] = accepted }
                        else { document.deletionOperations.append(accepted) }
                        if let meetingID = receipt.meetingID {
                            for index in document.items.indices where document.items[index].ownerScope == scope && document.items[index].directoryId == entry.target_id {
                                document.items[index].meetingId = meetingID
                            }
                        }
                    } else if entry.state == "unavailable" {
                        for index in document.items.indices where document.items[index].ownerScope == scope && document.items[index].directoryId == entry.target_id {
                            // Unknown never authorizes purge or clears an existing deletion.
                            if document.items[index].meetingId != nil {
                                document.items[index].serverTruth.accessState = "unknown"
                            }
                        }
                    } else if entry.state == "allowed" {
                        for index in document.items.indices where document.items[index].ownerScope == scope && document.items[index].directoryId == entry.target_id {
                            document.items[index].serverTruth.accessState = "owner"
                        }
                    }
                }
                document.updatedAt = clock()
                try saveDocumentOnQueue(document)
                if backgroundPage { lifecycleBackgroundCursor = batch.last }
            }
            checked.formUnion(batch)
        }
    }

    private func checkingDeletionContext(_ client: any DesktopUploadClientProtocol,
                                         scope: RecordingDeletionScope, generation: Int) -> any DesktopUploadClientProtocol {
        guard let native = client as? DesktopUploadClient else { return client }
        return native.checkingRecordingContext { [self] in
            guard queue.sync(execute: { activeDeletionScope == scope && deletionScopeGeneration == generation }) else {
                throw CancellationError()
            }
        }
    }

    public func processDeletionRequests(onProgress: @escaping ProgressObserver = { _ in }) async throws {
        guard let configuredClient = client else { return }
        let context = queue.sync { () -> (RecordingDeletionScope, Int)? in
            guard !deletionExecutionInProgress, let scope = activeDeletionScope else { return nil }
            deletionExecutionInProgress = true
            return (scope, deletionScopeGeneration)
        }
        guard let (scope, generation) = context else { return }
        defer { queue.sync { deletionExecutionInProgress = false } }
        let client = checkingDeletionContext(configuredClient, scope: scope, generation: generation)
        var firstFailure: Error?
        for operation in try loadDeletionOperations(scope: scope) where !operation.phase.isAccepted && operation.phase != .rejected && (operation.nextAttemptAt ?? .distantPast) <= clock() {
            guard queue.sync(execute: { activeDeletionScope == scope }) else { return }
            _ = try updateDeletionOperation(id: operation.id, scope: scope, phase: .sending)
            do {
                let receipt = try await client.requestRecordingDeletion(operation)
                try queue.sync {
                    var document = try loadDocumentOnQueue()
                    guard let index = document.deletionOperations.firstIndex(where: { $0.id == operation.id && $0.scope == scope }) else {
                        throw RecordingDeletionError.invalidIdentity
                    }
                    document.deletionOperations[index] = try document.deletionOperations[index].accepting(receipt, at: clock())
                    if case .ownOrigin(let origin) = operation.target, let meetingID = receipt.meetingID {
                        for itemIndex in document.items.indices where document.items[itemIndex].ownerScope == scope && document.items[itemIndex].directoryId == origin {
                            document.items[itemIndex].meetingId = meetingID
                        }
                    }
                    document.updatedAt = clock()
                    try saveDocumentOnQueue(document)
                }
            } catch {
                // A missing/ambiguous response is not evidence that deletion failed.
                let rejected: Bool
                if case DesktopUploadClientError.httpStatus(403, "deletion_forbidden") = error { rejected = true }
                else { rejected = false }
                _ = try updateDeletionOperation(id: operation.id, scope: scope, phase: rejected ? .rejected : .resolving)
                let waitReason: RecordingDeletionWaitReason
                if error is RecordingDeletionRetryAfter { waitReason = .rateLimit }
                else if case DesktopUploadClientError.httpStatus(401, _) = error { waitReason = .authentication }
                else if case DesktopUploadClientError.httpStatus(404, "http_error") = error { waitReason = .serverUpdate }
                else if case DesktopUploadClientError.httpStatus(426, "recording_deletion_update_required") = error { waitReason = .serverUpdate }
                else { waitReason = .connection }
                let retryDelay = (error as? RecordingDeletionRetryAfter)?.delay
                try queue.sync {
                    var document = try loadDocumentOnQueue()
                    for index in document.deletionOperations.indices where document.deletionOperations[index].scope == scope {
                        if document.deletionOperations[index].id == operation.id {
                            document.deletionOperations[index] = document.deletionOperations[index].waitingBecause(rejected ? nil : waitReason)
                        }
                        if let retryDelay, !document.deletionOperations[index].phase.isAccepted {
                            document.deletionOperations[index] = document.deletionOperations[index].waiting(until: clock().addingTimeInterval(retryDelay))
                        }
                    }
                    try saveDocumentOnQueue(document)
                }
                if firstFailure == nil { firstFailure = error }
                // A shared network/auth/rate failure affects the whole scope. Keep the rest durable
                // for the next bounded pass instead of waiting for 100 identical timeouts.
                let targetUnavailable: Bool
                if case DesktopUploadClientError.httpStatus(404, "meeting_not_found") = error { targetUnavailable = true }
                else { targetUnavailable = false }
                if !rejected && !targetUnavailable { try await publishProgress(onProgress); break }
            }
            try await publishProgress(onProgress)
        }
        try finishAcceptedOriginDeletions(scope: scope)
        if let firstFailure { throw firstFailure }
    }

    private func finishAcceptedOriginDeletions(scope: RecordingDeletionScope) throws {
        try queue.sync {
            guard activeDeletionScope == scope else { return }
            var document = try loadDocumentOnQueue()
            var firstFailure: Error?
            for index in document.deletionOperations.indices {
                let operation = document.deletionOperations[index]
                guard operation.scope == scope, operation.phase == .accepted,
                      operation.receipt?.receiptType == .originCancellation,
                      case .ownOrigin(let origin) = operation.target else { continue }
                let items = document.items.filter { $0.ownerScope == scope && $0.directoryId == origin }
                guard !items.isEmpty else { continue }
                do {
                    try deleteLocalArtifacts(for: items)
                    guard items.allSatisfy(hasVerifiedDeletedLocalArtifacts) else { continue }
                    document.deletionOperations[index] = operation.applying(.verified, at: clock()).waitingBecause(nil)
                } catch {
                    document.deletionOperations[index] = operation.waitingBecause(.localCleanup)
                    if firstFailure == nil { firstFailure = error }
                }
            }
            document.updatedAt = clock()
            try saveDocumentOnQueue(document)
            if let firstFailure { throw firstFailure }
        }
    }

    @discardableResult
    public func requestDeletion(
        itemIDs: [String],
        meetingIDs: [String] = [],
        localOnlyItemIDs: Set<String> = []
    ) throws -> [RecordingDeletionOperation] {
        guard (1...100).contains(itemIDs.count + meetingIDs.count) else { throw RecordingDeletionError.invalidIdentity }
        let uniqueItemIDs = Set(itemIDs)
        guard localOnlyItemIDs.isSubset(of: uniqueItemIDs) else { throw RecordingDeletionError.invalidIdentity }
        return try queue.sync {
            let document = try loadDocumentOnQueue()
            let now = clock()
            var targets = Set(meetingIDs).map(RecordingDeletionTarget.meeting)
            var localOnlyIndices: [(index: Int, item: DesktopUploadQueueItem)] = []
            for id in uniqueItemIDs {
                guard let index = document.items.firstIndex(where: { $0.id == id }) else { throw RecordingDeletionError.invalidIdentity }
                let item = projectLifecycle(document.items[index], in: document)
                guard !item.lifecycleBlocksContent, item.state != .saving else { throw RecordingDeletionError.invalidIdentity }
                let isLocalOnly = item.serverCreationAttempted == false && item.meetingId == nil && item.serverTruth.meetingId == nil
                if localOnlyItemIDs.contains(id) && !isLocalOnly {
                    throw RecordingDeletionError.scopeChanged
                }
                if isLocalOnly {
                    localOnlyIndices.append((index, item))
                } else {
                    guard item.ownerScope != nil, item.ownerScope == activeDeletionScope else { throw RecordingDeletionError.invalidIdentity }
                    // Prefer the same target as the server row when its identity is already known.
                    targets.append(item.meetingId.map(RecordingDeletionTarget.meeting) ?? .ownOrigin(item.directoryId))
                }
            }
            var operations: [RecordingDeletionOperation] = []
            if !targets.isEmpty {
                guard let scope = activeDeletionScope else { throw RecordingDeletionError.invalidIdentity }
                operations = try targets.map { try RecordingDeletionOperation(scope: scope, target: $0, requestedAt: now) }
            }
            // Validate every item and build all operations before mutating the queue document.
            var updatedDocument = document
            for entry in localOnlyIndices {
                // Reuse the existing local tombstone; no invented remote account or meeting.
                updatedDocument.items[entry.index] = entry.item.withTransition(
                    to: .terminalDeleted, now: now, retryMode: .terminal,
                    retentionDecision: RetentionDecision(decision: .terminalDeleted, decidedAt: now,
                        reason: "local_copy_deleted_by_user", localArtifactsRetained: true,
                        policyReference: "local_buffer.user_delete")
                )
            }
            let stored = try appendDeletionRequests(operations, to: &updatedDocument)
            updatedDocument.updatedAt = now
            try saveDocumentOnQueue(updatedDocument)
            return stored
        }
    }

    public func currentDeletionOperations() throws -> [RecordingDeletionOperation] {
        try queue.sync { try loadDocumentOnQueue().deletionOperations.filter { $0.scope == activeDeletionScope } }
    }

    public func finishLocalOnlyDeletions() throws {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            var firstFailure: Error?
            for index in document.items.indices {
                let item = document.items[index]
                guard item.state == .terminalDeleted,
                      (item.isLocalUnbound == true || item.ownerScope == activeDeletionScope && item.ownerScope != nil),
                      item.serverCreationAttempted == false,
                      item.retentionDecision.reason == "local_copy_deleted_by_user",
                      item.retentionDecision.localArtifactsRetained else { continue }
                do {
                    try deleteLocalArtifacts(for: [item])
                    guard hasVerifiedDeletedLocalArtifacts(for: item) else { continue }
                    document.items[index].retentionDecision.localArtifactsRetained = false
                } catch { if firstFailure == nil { firstFailure = error } }
            }
            document.updatedAt = clock()
            try saveDocumentOnQueue(document)
            if let firstFailure { throw firstFailure }
        }
    }

    public func loadDeletionOperations(scope: RecordingDeletionScope) throws -> [RecordingDeletionOperation] {
        try queue.sync {
            try loadDocumentOnQueue().deletionOperations.filter { $0.scope == scope }
        }
    }

    /// Save the entire confirmed selection before the caller starts any HTTP or file effect.
    /// This method records intent only; it does not authorize or execute physical deletion.
    @discardableResult
    public func persistDeletionRequests(_ operations: [RecordingDeletionOperation]) throws -> [RecordingDeletionOperation] {
        guard !operations.isEmpty, operations.count <= 100,
              operations.allSatisfy({ $0.phase == .queued && $0.scope == operations[0].scope })
        else { throw RecordingDeletionError.invalidIdentity }
        return try queue.sync {
            var document = try loadDocumentOnQueue()
            let persisted = try appendDeletionRequests(operations, to: &document)
            document.updatedAt = clock()
            try saveDocumentOnQueue(document)
            return persisted
        }
    }

    private func appendDeletionRequests(_ operations: [RecordingDeletionOperation], to document: inout DesktopUploadQueueDocument) throws -> [RecordingDeletionOperation] {
        var persisted: [RecordingDeletionOperation] = []
        for operation in operations {
            if let reusedID = document.deletionOperations.first(where: { $0.id == operation.id }),
               reusedID.scope != operation.scope || reusedID.target != operation.target {
                throw RecordingDeletionError.duplicateOperation
            }
            if let existing = document.deletionOperations.first(where: {
                $0.scope == operation.scope && $0.target == operation.target && $0.blocksContent
            }) {
                persisted.append(existing)
            } else {
                // A rejected attempt can be retried with a fresh operation ID only.
                guard !document.deletionOperations.contains(where: { $0.id == operation.id }) else {
                    throw RecordingDeletionError.duplicateOperation
                }
                document.deletionOperations.append(operation)
                persisted.append(operation)
            }
        }
        return persisted
    }


    @discardableResult
    public func updateDeletionOperation(
        id: UUID, scope: RecordingDeletionScope, phase: RecordingDeletionPhase
    ) throws -> RecordingDeletionOperation {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            guard let index = document.deletionOperations.firstIndex(where: { $0.id == id && $0.scope == scope }) else {
                throw RecordingDeletionError.invalidIdentity
            }
            let now = clock()
            let updated = document.deletionOperations[index].applying(phase, at: now)
            document.deletionOperations[index] = updated
            document.updatedAt = now
            try saveDocumentOnQueue(document)
            return updated
        }
    }

    @discardableResult
    public func scanAndEnqueueCompletedRecordings() throws -> [DesktopUploadQueueItem] {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            guard !document.items.contains(where: { $0.syncConflictState == .queueDocumentMalformed }) else {
                // Recovery must establish the old identities before any package is sent again.
                return document.items.filter { !isShortRecordingDiscarded($0) }.sortedForDisplay()
            }
            let directories = (try? FileManager.default.contentsOfDirectory(
                at: recordingsRootURL,
                includingPropertiesForKeys: [.isDirectoryKey],
                options: [.skipsHiddenFiles]
            )) ?? []

            var changed = false
            for directory in directories {
                let manifestURL = directory.appendingPathComponent("manifest.json")
                guard FileManager.default.fileExists(atPath: manifestURL.path),
                      let manifest = try? manifestService.read(from: manifestURL)
                else {
                    continue
                }
                if manifest.shortRecordingDiscarded == true {
                    do {
                        try discardShortRecordingOnQueue(manifest, directory: directory, document: &document)
                    } catch {
                        NSLog("short_recording_cleanup_pending")
                    }
                    continue
                }
                guard manifest.status != .active else { continue }
                // One unreadable recording folder must not stop the scan of the
                // others: a repeating failure here would block every upload.
                guard let item = try? makeItem(
                    manifest: manifest,
                    directoryURL: directory,
                    now: clock()
                ) else {
                    NSLog("local_recording_scan_item_skipped")
                    continue
                }
                if let existingIndex = document.items.firstIndex(where: { $0.id == item.id }) {
                    guard !document.items[existingIndex].state.isTerminal,
                          !document.items[existingIndex].lifecycleBlocksContent else {
                        continue
                    }
                    let existing = document.items[existingIndex]
                    let merged = mergeRefreshedLocalItem(
                        existing: existing,
                        refreshed: item,
                        now: clock()
                    )
                    if merged != existing {
                        document.items[existingIndex] = merged
                        changed = true
                    }
                    continue
                }
                document.items.append(item)
                changed = true
            }

            if changed {
                document.items = document.items.sortedForDisplay()
                document.updatedAt = clock()
                try saveDocumentOnQueue(document)
            }
            return document.items.map { normalizeRetiredItem($0, in: document, now: clock()) }
                .filter { !isShortRecordingDiscarded($0) }.sortedForDisplay()
        }
    }

    @discardableResult
    public func enqueue(
        manifest: LocalRecordingManifest,
        directoryURL: URL,
        reason: String = "local_recording_finalized",
        calendarContextEventId: String? = nil,
        calendarMatchAttemptId: String? = nil
    ) throws -> DesktopUploadQueueItem {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            let now = clock()
            var item = try makeItem(
                manifest: manifest,
                directoryURL: directoryURL,
                now: now,
                reason: reason,
                calendarContextEventId: calendarContextEventId,
                calendarMatchAttemptId: calendarMatchAttemptId
            )
            item.ownerScope = activeDeletionScope
            item.isLocalUnbound = activeDeletionScope == nil
            item.serverCreationAttempted = false
            var savedItem = item

            if let index = document.items.firstIndex(where: { $0.id == item.id }) {
                let existing = document.items[index]
                if existing.state.isTerminal {
                    return existing
                }
                let merged = Self.preservingQueueState(from: existing, over: item)
                document.items[index] = merged
                savedItem = merged
            } else {
                document.items.append(item)
            }

            document.items = document.items.sortedForDisplay()
            document.updatedAt = now
            try saveDocumentOnQueue(document)
            return normalizeRetiredItem(savedItem, in: document, now: now)
        }
    }

    @discardableResult
    public func enqueueSaving(
        manifest: LocalRecordingManifest,
        directoryURL: URL,
        calendarContextEventId: String? = nil,
        calendarMatchAttemptId: String? = nil
    ) throws -> DesktopUploadQueueItem {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            let now = clock()
            var item = try makeItem(
                manifest: manifest,
                directoryURL: directoryURL,
                now: now,
                reason: "local_recording_saving",
                calendarContextEventId: calendarContextEventId,
                calendarMatchAttemptId: calendarMatchAttemptId
            )
            item.ownerScope = activeDeletionScope
            item.isLocalUnbound = activeDeletionScope == nil
            item.serverCreationAttempted = false
            item.state = .saving
            item.failureCategory = .none
            item.failureReason = nil
            item.retryMode = .manualOnly
            item.nextRetryAt = nil
            if let index = document.items.firstIndex(where: { $0.id == item.id }) {
                guard !document.items[index].state.isTerminal else { return document.items[index] }
                document.items[index] = Self.preservingQueueState(from: document.items[index], over: item)
                item = document.items[index]
            } else {
                document.items.append(item)
            }
            document.items = document.items.sortedForDisplay()
            document.updatedAt = now
            try saveDocumentOnQueue(document)
            return normalizeRetiredItem(item, in: document, now: now)
        }
    }

    @discardableResult
    public func persistCalendarMatchAttempt(
        localRecordingId: String,
        attemptId: String
    ) throws -> DesktopUploadQueueItem? {
        let normalizedAttemptId = attemptId.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedAttemptId.isEmpty else { return nil }

        return try queue.sync {
            var document = try loadDocumentOnQueue()
            guard let index = document.items.firstIndex(where: { $0.directoryId == localRecordingId }) else {
                return nil
            }
            guard Self.canPersistCalendarMatchAttempt(in: document.items[index]) else {
                return nil
            }
            let now = clock()
            document.items[index].calendarMatchAttemptId = normalizedAttemptId
            document.items[index].updatedAt = now
            document.items = document.items.sortedForDisplay()
            document.updatedAt = now
            try saveDocumentOnQueue(document)
            return document.items.first { $0.directoryId == localRecordingId }
        }
    }

    public static func canPersistCalendarMatchAttempt(
        in item: DesktopUploadQueueItem
    ) -> Bool {
        item.attemptCount == 0 &&
            item.state != .uploading &&
            !item.state.isTerminal &&
            item.meetingId == nil &&
            item.serverTruth.meetingId == nil
    }

    @discardableResult
    public func retry(itemId: String) throws -> DesktopUploadQueueItem {
        try updateItem(itemId: itemId) { item, now in
            guard !item.hasUnsupportedRecordingSource else { return item.retiringUnsupportedUpload(at: now) }
            guard !item.lifecycleBlocksContent else { return item }
            guard RecordingStartAcceptanceGate.allows(item) else {
                return Self.refusingUnacceptedStart(item, now: now)
            }
            let blockedFailureReason = item.failureReason ?? "local_artifacts_not_uploadable"
            var next = item.withTransition(
                to: item.isUploadEligible ? .queued : .blocked,
                now: now,
                failureCategory: item.isUploadEligible ? UploadFailureCategory.none : .localResource,
                failureReason: item.isUploadEligible ? nil : blockedFailureReason,
                retryMode: item.isUploadEligible ? .automatic : .manualOnly,
                nextRetryAt: item.isUploadEligible ? now : nil,
                syncConflictState: item.isUploadEligible ? DesktopSyncConflictState.none : .localFilesMissing,
                retentionDecision: RetentionDecision(
                    decision: item.isUploadEligible ? .retain : .manualOnly,
                    decidedAt: now,
                    reason: "manual_retry_requested",
                    localArtifactsRetained: true,
                    policyReference: "local_buffer.retention_days.\(self.policy.retentionDays)"
                )
            )
            if item.isLocalUnbound == true, let scope = self.activeDeletionScope {
                next.ownerScope = scope
                next.isLocalUnbound = false
            }
            return next
        }
    }

    @discardableResult
    public func stopRetry(itemId: String) throws -> DesktopUploadQueueItem {
        try updateItem(itemId: itemId) { item, now in
            item.withTransition(
                to: .blocked,
                now: now,
                failureCategory: .cancelled,
                failureReason: "automatic_retry_stopped_by_user",
                retryMode: .manualOnly,
                nextRetryAt: nil,
                retentionDecision: RetentionDecision(
                    decision: .manualOnly,
                    decidedAt: now,
                    reason: "automatic_retry_stopped_by_user",
                    localArtifactsRetained: true,
                    policyReference: "local_buffer.retention_days.\(self.policy.retentionDays)"
                )
            )
        }
    }

    @discardableResult
    public func deleteLocalCopy(itemId: String) throws -> DesktopUploadQueueItem {
        let items = try loadItems()
        guard let item = items.first(where: { $0.id == itemId }), item.isLocalUnbound == true,
              item.serverCreationAttempted == false else { throw DesktopUploadQueueServiceError.localDeletionUnavailable(itemId) }
        _ = try requestDeletion(itemIDs: [itemId], localOnlyItemIDs: [itemId])
        try finishLocalOnlyDeletions()
        guard let deleted = try loadItems().first(where: { $0.id == itemId }) else { throw DesktopUploadQueueServiceError.localDeletionUnavailable(itemId) }
        return deleted
    }

    public func localPlaybackURL(itemId: String) throws -> URL {
        try queue.sync {
            let document = try loadDocumentOnQueue()
            guard let storedItem = document.items.first(where: { $0.id == itemId }) else {
                throw DesktopUploadQueueServiceError.packageNotFound(itemId)
            }
            let item = projectLifecycle(storedItem, in: document)
            guard Self.canOpenLocalPlayback(item: item, recordingsRootURL: recordingsRootURL)
            else {
                throw DesktopUploadQueueServiceError.localPlaybackUnavailable(itemId)
            }
            return URL(fileURLWithPath: item.reviewAudioPath)
        }
    }

    public static func canOpenLocalPlayback(
        item: DesktopUploadQueueItem,
        recordingsRootURL: URL
    ) -> Bool {
        guard canProjectLocalPlayback(item: item, recordingsRootURL: recordingsRootURL),
              let playbackTrack = playbackTrack(for: item),
              let artifact = reviewAudioArtifact(URL(fileURLWithPath: item.reviewAudioPath)),
              artifact.byteCount == playbackTrack.byteCount
        else {
            return false
        }
        return playbackTrack.sha256 == nil || playbackTrack.sha256 == artifact.sha256
    }

    /// Projects the inexpensive part of the playback contract for frequent UI refreshes.
    /// Full audio parsing and hashing remain reserved for the native-open authorization path.
    public static func canProjectLocalPlayback(
        item: DesktopUploadQueueItem,
        recordingsRootURL: URL
    ) -> Bool {
        guard !item.lifecycleBlocksContent,
              let playbackTrack = playbackTrack(for: item),
              isInsideRecordingsRoot(item.reviewAudioPath, rootURL: recordingsRootURL),
              FileManager.default.fileExists(atPath: item.reviewAudioPath),
              FileManager.default.isReadableFile(atPath: item.reviewAudioPath),
              fileSize(URL(fileURLWithPath: item.reviewAudioPath)) == playbackTrack.byteCount
        else {
            return false
        }
        return true
    }

    public static func canDeleteLocalCopy(
        item: DesktopUploadQueueItem,
        recordingsRootURL: URL
    ) -> Bool {
        !item.lifecycleBlocksContent && item.state != .saving &&
            item.isLocalUnbound == true && item.serverCreationAttempted == false &&
            item.meetingId == nil && item.serverTruth.meetingId == nil &&
            isInsideRecordingsRoot(item.directoryPath, rootURL: recordingsRootURL)
    }

    private static func playbackTrack(
        for item: DesktopUploadQueueItem
    ) -> UploadTrackCompleteness? {
        item.artifactProfile.trackCompleteness.first(where: {
            $0.transportRole == .playback && $0.present
        })
    }

    @discardableResult
    public func applyRetentionExpiry() throws -> [DesktopUploadQueueItem] {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            let now = clock()
            var changed = false
            document.items = document.items.map { item in
                guard !item.state.isTerminal,
                      now >= item.retentionDeadline,
                      item.retryMode == .automatic
                else {
                    return item
                }
                changed = true
                return item.withTransition(
                    to: .blocked,
                    now: now,
                    failureCategory: item.failureCategory == .none ? .network : item.failureCategory,
                    failureReason: "automatic_retry_window_expired",
                    retryMode: .manualOnly,
                    nextRetryAt: nil,
                    syncConflictState: .retentionExpired,
                    retentionDecision: RetentionDecision(
                        decision: .manualOnly,
                        decidedAt: now,
                        reason: "automatic_retry_window_expired",
                        localArtifactsRetained: true,
                        policyReference: "local_buffer.retention_days.\(policy.retentionDays)"
                    )
                )
            }
            if changed {
                document.updatedAt = now
                try saveDocumentOnQueue(document)
            }
            return document.items.sortedForDisplay()
        }
    }

    @discardableResult
    public func submitSupportIncident(
        itemId: String,
        using submitter: any DesktopSupportIncidentSubmitting
    ) async throws -> DesktopSupportIncidentResponse {
        try await submitSupportIncident(itemIds: [itemId], using: submitter)
    }

    @discardableResult
    public func submitSupportIncident(
        itemIds: [String],
        using submitter: any DesktopSupportIncidentSubmitting
    ) async throws -> DesktopSupportIncidentResponse {
        let context = client?.supportIncidentContext() ?? .unknown
        let submission = try markSupportIncidentSending(itemIds: itemIds, context: context)
        defer { queue.sync { activeSupportIncidentItemIDs.subtract(submission.itemIds) } }
        let requestContext = supportIncidentRequestContext(
            execution: submission.execution, itemIds: submission.itemIds
        )
        do {
            let response = try await submitter.submitSupportIncident(report: submission.report, context: requestContext)
            try queue.sync {
                try validateSupportIncidentExecution(submission.execution, itemIds: submission.itemIds)
                try markSupportIncidentResponse(itemIds: submission.itemIds, report: submission.report, response: response)
            }
            return response
        } catch {
            try queue.sync {
                try validateSupportIncidentExecution(submission.execution, itemIds: submission.itemIds)
                try markSupportIncidentFailed(itemIds: submission.itemIds, report: submission.report, error: error)
            }
            throw error
        }
    }

    /// Builds the same bounded v2 metadata-only report used for submission.
    /// The queue core returns text only; AppKit owns clipboard side effects.
    public func supportIncidentReportText(itemIds: [String]) throws -> String? {
        let context = client?.supportIncidentContext() ?? .unknown
        return try queue.sync {
            let document = try loadDocumentOnQueue()
            let affectedItems = try supportIncidentItems(itemIds: itemIds, in: document)
            let primary = affectedItems[0]
            let projection = DesktopUploadCustodyProjection(item: primary, now: clock())
            return DesktopSupportIncidentReport(
                item: primary,
                projection: projection,
                context: context,
                affectedItems: affectedItems
            )?.clipboardText
        }
    }

    @discardableResult
    public func syncSupportIncident(
        itemId: String,
        using submitter: any DesktopSupportIncidentSubmitting
    ) async throws -> DesktopSupportIncidentResponse {
        try await syncSupportIncident(itemIds: [itemId], using: submitter)
    }

    @discardableResult
    public func syncSupportIncident(
        itemIds: [String],
        using submitter: any DesktopSupportIncidentSubmitting
    ) async throws -> DesktopSupportIncidentResponse {
        let draft = try markSupportIncidentSyncing(itemIds: itemIds)
        defer { queue.sync { activeSupportIncidentItemIDs.subtract(draft.itemIds) } }
        let requestContext = supportIncidentRequestContext(
            execution: draft.execution, itemIds: draft.itemIds
        )
        do {
            let response = try await submitter.syncSupportIncident(incidentID: draft.incidentNumber, context: requestContext)
            try queue.sync {
                try validateSupportIncidentExecution(draft.execution, itemIds: draft.itemIds)
                try markSupportIncidentResponse(
                    itemIds: draft.itemIds, reportFingerprint: draft.reportFingerprint,
                    dedupeKey: draft.dedupeKey, response: response
                )
            }
            return response
        } catch {
            try queue.sync {
                try validateSupportIncidentExecution(draft.execution, itemIds: draft.itemIds)
                try markSupportIncidentPendingAfterSyncFailure(draft: draft, error: error)
            }
            throw error
        }
    }

    @discardableResult
    public func processDueItems(
        onProgress: @escaping ProgressObserver = { _ in }
    ) async throws -> [DesktopUploadQueueItem] {
        guard let client else {
            return try loadItems()
        }

        let dueItems: [DesktopUploadQueueItem] = try queue.sync {
            let document = try loadDocumentOnQueue()
            let now = clock()
            let projected = document.items.map { projectLifecycle($0, in: document) }
            return projected.filter { item in
                guard item.ownerScope != nil, item.state != .saving, !isShortRecordingDiscarded(item),
                      !item.state.isTerminal, !item.lifecycleBlocksContent,
                      item.retryMode == .automatic, item.isUploadEligible else { return false }
                return (item.nextRetryAt ?? now) <= now
            }
        }

        for item in dueItems {
            try await upload(item: item, client: client, onProgress: onProgress)
        }
        await reconcileUploadedItemsIfNeeded(
            client: client,
            excludingItemIds: Set(dueItems.map(\.id))
        )
        return try loadItems()
    }

    public static func nextScheduledRetryDate(
        for items: [DesktopUploadQueueItem],
        now: Date = Date()
    ) -> Date? {
        items
            .filter {
                !$0.state.isTerminal &&
                    $0.retryMode == .automatic &&
                    $0.isUploadEligible &&
                    ($0.nextRetryAt ?? now) > now
            }
            .compactMap(\.nextRetryAt)
            .min()
    }

    public static func needsProcessingFollowUp(
        _ item: DesktopUploadQueueItem,
        now: Date = Date()
    ) -> Bool {
        guard item.state == .uploaded,
              item.serverTruth.meetingId != nil || item.meetingId != nil,
              item.serverTruth.deletionState == nil || item.serverTruth.deletionState == "none",
              item.serverTruth.accessState == nil || item.serverTruth.accessState == "owner"
        else {
            return false
        }
        guard let status = normalizedProcessingStatus(item.serverTruth.processingStatus) else {
            return true
        }
        if status == "processed", item.syncConflictState == .none,
           let summary = item.serverTruth.summaryStatus,
           ["queued", "generating", "blocked_dependency"].contains(summary) {
            return true
        }
        if status == "processed", item.syncConflictState == .none, item.serverTruth.summaryStatus == "not_requested" {
            // The automatic summary dispatcher can run after the transcript sync.
            return now.timeIntervalSince(item.serverTruth.finalizedAt ?? item.createdAt) < 86400
        }
        guard !finalProcessingStatuses.contains(status) else {
            return false
        }
        let referenceDate = item.serverTruth.finalizedAt ?? item.lastReconciledAt ?? item.updatedAt
        return now.timeIntervalSince(referenceDate) <= processingFollowUpWindowSeconds
    }

    public func acknowledgePendingLocalPurgeTasks(
        beforeLocalPurge: @Sendable ([String]) async -> Void = { _ in }
    ) async throws -> [DesktopLocalPurgeTask] {
        guard let configuredClient = client else {
            return []
        }
        let canRun = queue.sync { () -> Bool in
            guard !localPurgeInProgress else { return false }
            localPurgeInProgress = true
            return true
        }
        guard canRun else { return [] }
        defer { queue.sync { localPurgeInProgress = false } }
        let (scope, generation) = queue.sync { (activeDeletionScope, deletionScopeGeneration) }
        let client: any DesktopUploadClientProtocol = try (configuredClient as? DesktopUploadClient).map {
            guard let scope else { throw RecordingDeletionError.invalidIdentity }
            return checkingDeletionContext(try $0.scoped(to: scope), scope: scope, generation: generation)
        } ?? configuredClient
        await reconcileUploadedItemsIfNeeded(client: client, excludingItemIds: [])
        var tasks = try await client.listLocalPurgeTasks()
        if let scope {
            let pendingItems = try loadItems().filter { $0.ownerScope == scope && $0.hasConfirmedDeletion && $0.state != .terminalDeleted }
            let missing = Set(pendingItems.compactMap(\.meetingId)).subtracting(tasks.map(\.meetingId))
            for meetingID in missing {
                if let task = try await client.ensureLocalPurgeTask(meetingID: meetingID, scope: scope) { tasks.append(task) }
            }
        }
        var items = try queue.sync {
            try loadDocumentOnQueue().items.filter { $0.ownerScope == scope }
        }
        var updatedTasks: [DesktopLocalPurgeTask] = []
        for task in tasks where task.state != .acknowledged {
            var candidateIdsToFinalize = Set<String>()
            var verificationOverride: DesktopLocalPurgeVerificationState?
            let candidates = localPurgeCandidates(for: task, items: items).filter { $0.ownerScope == scope }
            if candidates.isEmpty && task.state != .pending && task.state != .claimed { continue }
            if task.taskType == .purgeLocalBuffers, !candidates.isEmpty {
                do {
                    let purgeableCandidates = try await reconcileLocalPurgeCandidates(
                        candidates,
                        task: task,
                        client: client
                    )
                    if purgeableCandidates.count != candidates.count {
                        verificationOverride = .failed
                    }
                    if !purgeableCandidates.isEmpty {
                        await beforeLocalPurge(purgeableCandidates.map(\.id))
                        guard queue.sync(execute: { activeDeletionScope == scope && deletionScopeGeneration == generation }) else { return updatedTasks }
                        try deleteLocalArtifacts(for: purgeableCandidates)
                        candidateIdsToFinalize = Set(purgeableCandidates.map(\.id))
                    }
                } catch {
                    if !candidates.allSatisfy(hasVerifiedDeletedLocalArtifacts) {
                        verificationOverride = .failed
                    }
                }
                items = try queue.sync {
                    try loadDocumentOnQueue().items.filter { $0.ownerScope == scope }
                }
            } else if task.taskType != .purgeLocalBuffers, !candidates.isEmpty {
                verificationOverride = .unverified
            }
            let verificationState = verificationOverride ?? localPurgeVerificationState(for: task, items: items)
            let acknowledgement = DesktopLocalPurgeAcknowledgement(
                verificationState: verificationState,
                clientVersion: nil,
                completedAt: clock()
            )
            guard queue.sync(execute: { activeDeletionScope == scope && deletionScopeGeneration == generation }) else { return updatedTasks }
            let updated = try await client.acknowledgeLocalPurgeTask(
                task,
                state: acknowledgement.state,
                reasonCode: acknowledgement.reasonCode,
                completedAt: acknowledgement.completedAt
            )
            updatedTasks.append(updated)
            if acknowledgement.state == .acknowledged {
                try markLocalPurgeAcknowledged(
                    itemIds: candidateIdsToFinalize.isEmpty ? Set(candidates.map(\.id)) : candidateIdsToFinalize,
                    task: task
                )
                items = try queue.sync {
                    try loadDocumentOnQueue().items.filter { $0.ownerScope == scope }
                }
            }
        }
        return updatedTasks
    }

    private func reconcileLocalPurgeCandidates(
        _ items: [DesktopUploadQueueItem],
        task: DesktopLocalPurgeTask,
        client: DesktopUploadClientProtocol
    ) async throws -> [DesktopUploadQueueItem] {
        var purgeable: [DesktopUploadQueueItem] = []
        for item in items {
            let serverTruth = if let native = client as? DesktopUploadClient {
                try await native.reconcileServerTruth(item)
            } else {
                try await client.reconcile(item)
            }
            guard let reconciliation = serverTruth else {
                continue
            }
            let reconciled = try applyLocalPurgeReconciliation(itemId: item.id, reconciliation: reconciliation)
            if Self.localPurgeReconciliationAllowsBufferDelete(reconciliation, item: reconciled, task: task) {
                purgeable.append(reconciled)
            }
        }
        return purgeable
    }

    private func applyLocalPurgeReconciliation(
        itemId: String,
        reconciliation: DesktopUploadReconciliation
    ) throws -> DesktopUploadQueueItem {
        try updateItem(itemId: itemId) { current, now in
            var next = current
            next.serverTruth = reconciliation.serverTruth
            next.meetingId = reconciliation.serverTruth.meetingId ?? next.meetingId
            next.mediaRevisionId = reconciliation.serverTruth.mediaRevisionId ?? next.mediaRevisionId
            next.uploadSessionId = reconciliation.serverTruth.uploadSessionId ?? next.uploadSessionId
            next.lastReconciledAt = now
            next.syncGeneration += 1
            next.syncConflictState = reconciliation.conflictState
            if reconciliation.conflictState == .none || reconciliation.conflictState == .serverMeetingDeleted {
                next.failureCategory = .none
                next.failureReason = nil
            } else {
                next.failureCategory = .serverValidation
                next.failureReason = reconciliation.conflictReason ?? reconciliation.conflictState.rawValue
            }
            return next
        }
    }

    private static func localPurgeReconciliationAllowsBufferDelete(
        _ reconciliation: DesktopUploadReconciliation,
        item: DesktopUploadQueueItem,
        task: DesktopLocalPurgeTask
    ) -> Bool {
        // A partial recording's WAV is the only transcription-grade copy of the
        // preserved prefix. Server-initiated local purge is a different path
        // from F296 cache eviction and must respect the same guard.
        guard item.partialContinuity != true else {
            return false
        }
        guard reconciliation.serverTruth.meetingId == task.meetingId else {
            return false
        }
        if reconciliation.conflictState == .serverMeetingDeleted {
            return true
        }
        if item.state == .uploaded && reconciliation.conflictState == .none {
            return true
        }
        return reconciliation.canContinueUpload &&
            reconciliationShowsServerFinalized(reconciliation.serverTruth)
    }

    private func markLocalPurgeAcknowledged(
        itemIds: Set<String>,
        task: DesktopLocalPurgeTask
    ) throws {
        guard task.taskType == .purgeLocalBuffers, !itemIds.isEmpty else {
            return
        }
        let now = clock()
        try queue.sync {
            var document = try loadDocumentOnQueue()
            var changed = false
            document.items = document.items.map { item in
                guard itemIds.contains(item.id), Self.localArtifactsDeleted(for: item) else {
                    return item
                }
                changed = true
                return item.withTransition(
                    to: .terminalDeleted,
                    now: now,
                    failureCategory: UploadFailureCategory.none,
                    failureReason: nil,
                    retryMode: .terminal,
                    nextRetryAt: nil,
                    syncConflictState: .serverMeetingDeleted,
                    retentionDecision: RetentionDecision(
                        decision: .terminalDeleted,
                        decidedAt: now,
                        reason: "local_purge_acknowledged",
                        localArtifactsRetained: false,
                        policyReference: "local_purge.\(task.taskType.rawValue)"
                    )
                )
            }
            if changed {
                document.updatedAt = now
                try saveDocumentOnQueue(document)
            }
        }
    }

    private func localPurgeVerificationState(
        for task: DesktopLocalPurgeTask,
        items: [DesktopUploadQueueItem]
    ) -> DesktopLocalPurgeVerificationState {
        guard task.taskType == .purgeLocalBuffers else {
            return .unverified
        }
        let candidates = localPurgeCandidates(for: task, items: items)
        guard !candidates.isEmpty else {
            return .unverified
        }
        if candidates.allSatisfy(hasVerifiedDeletedLocalArtifacts) {
            return .deleted
        }
        if candidates.allSatisfy(Self.localArtifactsTombstoned) {
            return .tombstoned
        }
        if candidates.allSatisfy(Self.localArtifactsCryptographicallyUnrecoverable) {
            return .cryptographicallyUnrecoverable
        }
        return .failed
    }

    private func localPurgeCandidates(
        for task: DesktopLocalPurgeTask,
        items: [DesktopUploadQueueItem]
    ) -> [DesktopUploadQueueItem] {
        items.filter { item in
            item.serverTruth.meetingId == task.meetingId || item.meetingId == task.meetingId
        }
    }

    private func isShortRecordingDiscarded(_ item: DesktopUploadQueueItem) -> Bool {
        let directoryManifest = URL(fileURLWithPath: item.directoryPath).appendingPathComponent("manifest.json")
        return [directoryManifest, URL(fileURLWithPath: item.manifestPath)].contains {
            (try? manifestService.read(from: $0))?.shortRecordingDiscarded == true
        }
    }

    /// The marker outlives all audio. Interrupted cleanup is retried by the next scan.
    private func discardShortRecordingOnQueue(
        _ manifest: LocalRecordingManifest,
        directory: URL,
        document: inout DesktopUploadQueueDocument
    ) throws {
        let files = FileManager.default
        let manifestURL = directory.appendingPathComponent("manifest.json")
        guard manifest.shortRecordingDiscarded == true, manifest.isV5Package,
              manifest.status == .blocked, manifest.failureReason == .none,
              manifest.captureFailureCode == nil, !manifest.externalEgressStarted, !manifest.transcriptionStarted,
              manifest.directoryId == directory.lastPathComponent, manifest.manifestFileName == "manifest.json",
              !manifest.sessionId.isEmpty, isInsideRecordingsRoot(directory.path),
              (try directory.resourceValues(forKeys: [.isSymbolicLinkKey])).isSymbolicLink != true,
              isInsideRecordingsRoot(manifestURL.path)
        else { throw DesktopUploadQueueServiceError.shortRecordingDiscarded }
        let id = DesktopUploadQueueItem.deterministicId(directoryId: manifest.directoryId, sessionId: manifest.sessionId)
        func matchesPath(_ path: String, _ expected: URL) -> Bool {
            func normalized(_ url: URL) -> String {
                let url = url.standardizedFileURL
                return url.deletingLastPathComponent().resolvingSymlinksInPath()
                    .appendingPathComponent(url.lastPathComponent).path
            }
            return normalized(URL(fileURLWithPath: path)) == normalized(expected)
        }
        let matching = document.items.filter {
            $0.id == id || $0.directoryId == manifest.directoryId || $0.sessionId == manifest.sessionId ||
                [$0.directoryPath, $0.manifestPath, $0.microphonePath, $0.systemAudioPath,
                 $0.transcriptionAudioPath, $0.reviewAudioPath].contains { path in
                    !path.isEmpty && path != "metadata-only" &&
                        (matchesPath(path, directory) || Self.isInsideRecordingsRoot(path, rootURL: directory))
                }
        }
        guard matching.count <= 1, matching.allSatisfy({ item in
            item.id == id && item.sessionId == manifest.sessionId && item.directoryId == manifest.directoryId &&
                matchesPath(item.directoryPath, directory) && matchesPath(item.manifestPath, manifestURL) &&
                ((item.microphonePath == "metadata-only" && item.systemAudioPath == "metadata-only") ||
                 // Older v5 queue entries stored these unused paths. Keep their cleanup readable.
                 (matchesPath(item.microphonePath, directory.appendingPathComponent("mic.wav")) &&
                  matchesPath(item.systemAudioPath, directory.appendingPathComponent("incoming.wav")))) &&
                item.state == .saving && item.attemptCount == 0 && item.serverCreationAttempted == false &&
                item.meetingId == nil && item.mediaRevisionId == nil && item.uploadSessionId == nil &&
                item.serverTruth == ServerTruthFingerprint() && item.retryRecords.isEmpty &&
                item.syncConflictState == .none && item.retentionDecision.localArtifactsRetained &&
                !projectLifecycle(item, in: document).lifecycleBlocksContent
        }), !document.deletionOperations.contains(where: { $0.target == .ownOrigin(manifest.directoryId) })
        else { throw DesktopUploadQueueServiceError.shortRecordingDiscarded }
        let children = try files.contentsOfDirectory(at: directory, includingPropertiesForKeys: [.isRegularFileKey, .isSymbolicLinkKey])
        for child in children {
            let values = try child.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
            guard isInsideRecordingsRoot(child.path), values.isRegularFile == true, values.isSymbolicLink != true else {
                throw DesktopUploadQueueServiceError.shortRecordingDiscarded
            }
        }
        if !matching.isEmpty {
            var updated = document
            updated.items.removeAll { $0.id == id }
            updated.updatedAt = clock()
            try saveDocumentOnQueue(updated)
            document = updated
        }
        for child in children where child.lastPathComponent != "manifest.json" {
            try files.removeItem(at: child)
        }
        try files.removeItem(at: manifestURL)
        // Do not recursively remove anything created since the directory was inspected.
        if try files.contentsOfDirectory(atPath: directory.path).isEmpty {
            try files.removeItem(at: directory)
        }
    }

    private struct VerifiedLocalDeletionPlan {
        let directoryURL: URL
        let manifestURL: URL
        let artifactFileURLs: [URL]
    }

    private static func normalizedLeafPath(_ url: URL) -> String {
        let standardized = url.standardizedFileURL
        var parent = standardized.deletingLastPathComponent()
        var missing: [String] = [standardized.lastPathComponent]
        while !FileManager.default.fileExists(atPath: parent.path), parent.path != "/" {
            missing.append(parent.lastPathComponent)
            parent.deleteLastPathComponent()
        }
        var resolved = parent.resolvingSymlinksInPath()
        for component in missing.reversed() {
            resolved.appendPathComponent(component)
        }
        return resolved.standardizedFileURL.path
    }

    private func verifiedLocalDeletionPlan(for item: DesktopUploadQueueItem) throws -> VerifiedLocalDeletionPlan {
        let directoryId = item.directoryId.trimmingCharacters(in: .whitespacesAndNewlines)
        let sessionId = item.sessionId.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !directoryId.isEmpty,
              !sessionId.isEmpty,
              !directoryId.contains("/"),
              !directoryId.contains("\\"),
              directoryId != ".",
              directoryId != ".."
        else {
            throw DesktopUploadQueueServiceError.localDeletionUnavailable(item.id)
        }

        let directoryURL = URL(fileURLWithPath: item.directoryPath).standardizedFileURL
        guard isInsideRecordingsRoot(directoryURL.path),
              directoryURL.lastPathComponent == directoryId
        else {
            throw DesktopUploadQueueServiceError.localArtifactOutsideRecordingsRoot(item.directoryPath)
        }

        let expectedManifestURL = directoryURL.appendingPathComponent("manifest.json").standardizedFileURL
        let manifestURL = URL(fileURLWithPath: item.manifestPath).standardizedFileURL
        let normalizedDirectoryPath = Self.normalizedLeafPath(directoryURL)
        let normalizedManifestPath = Self.normalizedLeafPath(manifestURL)
        guard normalizedManifestPath == Self.normalizedLeafPath(expectedManifestURL) else {
            throw DesktopUploadQueueServiceError.localArtifactOutsideRecordingsRoot(item.manifestPath)
        }

        var artifactFileURLs: [URL] = []
        var seen = Set<String>()
        let candidatePaths = Self.localArtifactFiles(for: item) + [
            item.microphonePath,
            item.systemAudioPath,
            item.transcriptionAudioPath,
            item.reviewAudioPath,
            directoryURL.appendingPathComponent("meeting-transcription.partial.wav").path,
            directoryURL.appendingPathComponent("meeting-review.partial.m4a").path,
        ].filter { !$0.isEmpty && $0 != "metadata-only" }
        for rawPath in candidatePaths {
            let fileURL = URL(fileURLWithPath: rawPath).standardizedFileURL
            guard isInsideRecordingsRoot(fileURL.path),
                  Self.isInsideRecordingsRoot(fileURL.path, rootURL: directoryURL),
                  Self.normalizedLeafPath(fileURL.deletingLastPathComponent()) == normalizedDirectoryPath
            else {
                throw DesktopUploadQueueServiceError.localArtifactOutsideRecordingsRoot(rawPath)
            }
            let normalized = Self.normalizedLeafPath(fileURL)
            if normalized != normalizedManifestPath, seen.insert(normalized).inserted {
                artifactFileURLs.append(fileURL)
            }
        }

        let files = FileManager.default
        if files.fileExists(atPath: directoryURL.path) {
            let dirValues = try directoryURL.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
            guard dirValues.isDirectory == true, dirValues.isSymbolicLink != true else {
                throw DesktopUploadQueueServiceError.localDeletionUnavailable(item.id)
            }
            for url in artifactFileURLs + [manifestURL] where files.fileExists(atPath: url.path) {
                let values = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
                guard values.isRegularFile == true, values.isSymbolicLink != true else {
                    throw DesktopUploadQueueServiceError.localDeletionUnavailable(item.id)
                }
            }
            if files.fileExists(atPath: manifestURL.path) {
                let manifest = try manifestService.read(from: manifestURL)
                guard manifest.directoryId == directoryId, manifest.sessionId == sessionId else {
                    throw DesktopUploadQueueServiceError.localDeletionUnavailable(item.id)
                }
            }
        }

        return VerifiedLocalDeletionPlan(
            directoryURL: directoryURL,
            manifestURL: manifestURL,
            artifactFileURLs: artifactFileURLs
        )
    }

    private func deleteLocalArtifacts(for items: [DesktopUploadQueueItem]) throws {
        // Verify every target package before deleting any file (fail-closed).
        let plans = try items.map(verifiedLocalDeletionPlan)
        let files = FileManager.default
        for plan in plans {
            for fileURL in plan.artifactFileURLs where files.fileExists(atPath: fileURL.path) {
                try files.removeItem(at: fileURL)
            }
            if files.fileExists(atPath: plan.manifestURL.path) {
                try files.removeItem(at: plan.manifestURL)
            }
            if files.fileExists(atPath: plan.directoryURL.path),
               try files.contentsOfDirectory(atPath: plan.directoryURL.path).isEmpty {
                try files.removeItem(at: plan.directoryURL)
            }
        }
    }

    private func hasVerifiedDeletedLocalArtifacts(for item: DesktopUploadQueueItem) -> Bool {
        guard let plan = try? verifiedLocalDeletionPlan(for: item) else { return false }
        let files = FileManager.default
        let knownFiles = plan.artifactFileURLs + [plan.manifestURL]
        guard knownFiles.allSatisfy({ !files.fileExists(atPath: $0.path) }) else { return false }
        return !files.fileExists(atPath: plan.directoryURL.path)
    }

    private func localArtifactPathsInsideRecordingsRoot(for item: DesktopUploadQueueItem) throws -> [String] {
        try Self.localArtifactPaths(for: item)
            .filter { !$0.isEmpty && $0 != "metadata-only" }
            .map { path in
                guard isInsideRecordingsRoot(path) else {
                    throw DesktopUploadQueueServiceError.localArtifactOutsideRecordingsRoot(path)
                }
                return path
            }
    }

    private func isInsideRecordingsRoot(_ path: String) -> Bool {
        Self.isInsideRecordingsRoot(path, rootURL: recordingsRootURL)
    }

    private static func isInsideRecordingsRoot(_ path: String, rootURL: URL) -> Bool {
        func resolvedPath(_ url: URL) -> String {
            var ancestor = url.standardizedFileURL
            var missing: [String] = []
            while !FileManager.default.fileExists(atPath: ancestor.path), ancestor.path != "/" {
                missing.append(ancestor.lastPathComponent)
                ancestor.deleteLastPathComponent()
            }
            var resolved = ancestor.resolvingSymlinksInPath()
            for component in missing.reversed() { resolved.appendPathComponent(component) }
            return resolved.standardizedFileURL.path
        }
        return resolvedPath(URL(fileURLWithPath: path)).hasPrefix(resolvedPath(rootURL) + "/")
    }

    private static func localArtifactsDeleted(for item: DesktopUploadQueueItem) -> Bool {
        let paths = localArtifactPaths(for: item)
        guard !paths.isEmpty else { return false }
        return paths.allSatisfy { !FileManager.default.fileExists(atPath: $0) }
    }

    private static func localArtifactsTombstoned(for item: DesktopUploadQueueItem) -> Bool {
        guard !localArtifactFiles(for: item).contains(where: { FileManager.default.fileExists(atPath: $0) }) else {
            return false
        }
        return localPurgeTombstonePaths(for: item).contains { FileManager.default.fileExists(atPath: $0) }
    }

    private static func localArtifactsCryptographicallyUnrecoverable(for item: DesktopUploadQueueItem) -> Bool {
        item.retentionDecision.decision == .terminalDeleted &&
            !item.retentionDecision.localArtifactsRetained &&
            !localArtifactFiles(for: item).contains(where: { FileManager.default.fileExists(atPath: $0) })
    }

    private static func localArtifactPaths(for item: DesktopUploadQueueItem) -> [String] {
        [item.directoryPath] + localArtifactFiles(for: item)
    }

    private static func localArtifactFiles(for item: DesktopUploadQueueItem) -> [String] {
        let roles = Set(item.artifactProfile.trackCompleteness.map(\.transportRole))
        var files = [item.manifestPath]
        if roles.contains(.microphone) { files.append(item.microphonePath) }
        if roles.contains(.system) { files.append(item.systemAudioPath) }
        if roles.contains(.media) { files.append(item.transcriptionAudioPath) }
        if roles.contains(.playback) { files.append(item.reviewAudioPath) }
        return files.filter { !$0.isEmpty && $0 != "metadata-only" }
    }

    private static func localPurgeTombstonePaths(for item: DesktopUploadQueueItem) -> [String] {
        let directoryURL = URL(fileURLWithPath: item.directoryPath)
        return [
            directoryURL.appendingPathComponent(".2brain-local-purge-tombstone.json").path,
            directoryURL.deletingLastPathComponent().appendingPathComponent("\(directoryURL.lastPathComponent).purged").path
        ]
    }


    public static func custodyProjections(
        for items: [DesktopUploadQueueItem],
        now: Date = Date()
    ) -> [DesktopUploadCustodyProjection] {
        items.sortedForDisplay().map { DesktopUploadCustodyProjection(item: $0, now: now) }
    }

    private func upload(
        item: DesktopUploadQueueItem,
        client: DesktopUploadClientProtocol,
        onProgress: @escaping ProgressObserver
    ) async throws {
        let generation = queue.sync { deletionScopeGeneration }
        guard RecordingStartAcceptanceGate.allows(item) else {
            _ = try updateItem(itemId: item.id, expectedGeneration: generation) { current, now in
                Self.refusingUnacceptedStart(current, now: now)
            }
            return
        }
        let started = try updateItem(itemId: item.id, expectedGeneration: generation) { current, now in
            guard current.state != .saving, !current.state.isTerminal,
                  current.retryMode == .automatic, current.isUploadEligible,
                  !isShortRecordingDiscarded(current), !current.lifecycleBlocksContent else { return current }
            return current.withTransition(
                to: .uploading,
                now: now,
                failureCategory: UploadFailureCategory.none,
                failureReason: nil,
                retryMode: .automatic,
                nextRetryAt: nil
            )
        }
        guard started.state == .uploading, started.isUploadEligible, !isShortRecordingDiscarded(started),
              !started.lifecycleBlocksContent else { return }
        try await publishProgress(onProgress)

        do {
            let attemptClient: any DesktopUploadClientProtocol
            if let native = client as? DesktopUploadClient {
                attemptClient = native.checkingRecordingStartAcceptance(for: started) { [self] in
                    try recordUploadAttempt(started: started, stateBefore: item.state, generation: generation)
                }
            } else {
                // Protocol test clients are themselves the observable transport boundary.
                _ = try currentUploadItem(itemId: started.id, generation: generation)
                try recordUploadAttempt(started: started, stateBefore: item.state, generation: generation)
                attemptClient = client
            }
            let current = try currentUploadItem(itemId: started.id, generation: generation)
            let reconciled = try await reconcileBeforeUpload(current, client: attemptClient)
            try await publishProgress(onProgress)
            guard reconciled.syncConflictState == .none, !reconciled.lifecycleBlocksContent else {
                return
            }
            guard reconciled.state != .uploaded else {
                return
            }
            let eligible = try currentUploadItem(itemId: started.id, generation: generation)
            let result = try await attemptClient.upload(eligible) { [self] reportedProgress in
                _ = try currentUploadItem(itemId: started.id, generation: generation)
                let currentProgress = try updateItem(itemId: reconciled.id, expectedGeneration: generation) { current, now in
                    guard current.state == .uploading, current.isUploadEligible else {
                        return current
                    }
                    return current.withTransition(
                        to: .uploading,
                        now: now,
                        serverTruth: current.serverTruth.mergingConfirmedProgress(reportedProgress)
                    )
                }
                guard !currentProgress.lifecycleBlocksContent, queue.sync(execute: { deletionScopeGeneration == generation }) else { throw CancellationError() }
                try await publishProgress(onProgress)
                _ = try currentUploadItem(itemId: started.id, generation: generation)
            }
            _ = try currentUploadItem(itemId: started.id, generation: generation)
            _ = try updateItem(itemId: started.id, expectedGeneration: generation) { current, now in
                guard current.state == .uploading, current.retryMode == .automatic,
                      current.isUploadEligible, !current.lifecycleBlocksContent else { return current }
                var next = current.withTransition(
                    to: result.state,
                    now: now,
                    failureCategory: UploadFailureCategory.none,
                    failureReason: nil,
                    retryMode: .terminal,
                    nextRetryAt: nil,
                    serverTruth: result.serverTruth,
                    retentionDecision: RetentionDecision(
                        decision: .terminalUploaded,
                        decidedAt: now,
                        reason: "server_finalized_upload",
                        localArtifactsRetained: true,
                        policyReference: "server_truth.finalized"
                    )
                )
                next.retryRecords.append(
                    RetryRecord(
                        attemptNumber: next.attemptCount,
                        startedAt: reconciled.updatedAt,
                        finishedAt: now,
                        stateBefore: .uploading,
                        stateAfter: result.state,
                        failureCategory: .none,
                        acceptedBytesByTrack: result.serverTruth.acceptedBytesByTrack
                    )
                )
                return next
            }
            try await publishProgress(onProgress)
        } catch is RecordingStartAcceptanceGate.Refusal {
            _ = try updateItem(itemId: started.id, expectedGeneration: generation) { current, now in
                Self.refusingUnacceptedStart(current, now: now)
            }
            try await publishProgress(onProgress)
        } catch {
            let category = (error as? DesktopUploadClientError)?.failureCategory ?? .network
            let reason = String(describing: error)
            _ = try updateItem(itemId: started.id, expectedGeneration: generation) { current, now in
                guard current.state == .uploading, current.retryMode == .automatic,
                      current.isUploadEligible, !current.lifecycleBlocksContent else { return current }
                let nextRetry = nextRetryDate(
                    attemptCount: current.attemptCount,
                    now: now,
                    retentionDeadline: current.retentionDeadline
                )
                let retryMode: UploadRetryMode = category.isAutomaticallyRetryable && nextRetry != nil
                    ? .automatic
                    : .manualOnly
                let state: UploadItemState = retryMode == .automatic ? .retrying : .blocked
                var next = current.withTransition(
                    to: state,
                    now: now,
                    failureCategory: category,
                    failureReason: reason,
                    retryMode: retryMode,
                    nextRetryAt: nextRetry,
                    retentionDecision: RetentionDecision(
                        decision: retryMode == .automatic ? .retain : .manualOnly,
                        decidedAt: now,
                        reason: reason,
                        localArtifactsRetained: true,
                        policyReference: "local_buffer.retention_days.\(policy.retentionDays)"
                    )
                )
                next.retryRecords.append(
                    RetryRecord(
                        attemptNumber: next.attemptCount,
                        startedAt: started.updatedAt,
                        finishedAt: now,
                        stateBefore: .uploading,
                        stateAfter: state,
                        failureCategory: category,
                        failureReason: reason,
                        nextRetryAt: nextRetry
                    )
                )
                return next
            }
            try await publishProgress(onProgress)
        }
    }

    /// Count once, immediately before a transport request, after its live local admission.
    private func recordUploadAttempt(
        started: DesktopUploadQueueItem, stateBefore: UploadItemState, generation: Int
    ) throws {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            guard generation == deletionScopeGeneration,
                  let index = document.items.firstIndex(where: { $0.id == started.id }) else { throw CancellationError() }
            var current = projectLifecycle(document.items[index], in: document)
            guard current.state == .uploading, current.retryMode == .automatic,
                  current.isUploadEligible, !current.lifecycleBlocksContent,
                  !isShortRecordingDiscarded(current) else { throw CancellationError() }
            try RecordingStartAcceptanceGate.check(current)
            guard current.attemptCount == started.attemptCount else { return }
            let now = clock()
            current.serverCreationAttempted = true
            current.attemptCount += 1
            current.retryRecords.append(RetryRecord(attemptNumber: current.attemptCount,
                startedAt: now, stateBefore: stateBefore, stateAfter: .uploading, failureCategory: .none))
            document.items[index] = current
            document.updatedAt = now
            try saveDocumentOnQueue(document)
        }
    }

    private static func refusingUnacceptedStart(_ item: DesktopUploadQueueItem, now: Date) -> DesktopUploadQueueItem {
        guard !item.state.isTerminal, !item.lifecycleBlocksContent else { return item }
        return item.withTransition(to: .blocked, now: now, failureCategory: .localResource,
            failureReason: "recording_start_not_accepted", retryMode: .manualOnly, nextRetryAt: nil)
    }

    /// Re-read after every suspension: a scan, cancellation or lifecycle update
    /// can revoke eligibility while a prior snapshot is in flight.
    private func currentUploadItem(itemId: String, generation: Int) throws -> DesktopUploadQueueItem {
        try queue.sync {
            let document = try loadDocumentOnQueue()
            guard generation == deletionScopeGeneration,
                  let stored = document.items.first(where: { $0.id == itemId }) else { throw CancellationError() }
            let current = projectLifecycle(stored, in: document)
            guard current.state == .uploading, current.retryMode == .automatic,
                  current.isUploadEligible, !current.lifecycleBlocksContent,
                  !isShortRecordingDiscarded(current) else { throw CancellationError() }
            try RecordingStartAcceptanceGate.check(current)
            return current
        }
    }

    private func publishProgress(_ observer: ProgressObserver) async throws {
        await observer(try loadItems())
    }

    private func reconcileBeforeUpload(
        _ item: DesktopUploadQueueItem,
        client: DesktopUploadClientProtocol
    ) async throws -> DesktopUploadQueueItem {
        let generation = queue.sync { deletionScopeGeneration }
        try RecordingStartAcceptanceGate.check(item)
        let result = try await client.reconcile(item)
        try RecordingStartAcceptanceGate.check(item)
        guard let reconciliation = result else {
            return item
        }
        return try updateItem(itemId: item.id, expectedGeneration: generation) { current, now in
            guard current.state == .uploading, current.retryMode == .automatic,
                  current.isUploadEligible else { return current }
            var next = current
            next.serverTruth = reconciliation.serverTruth
            next.meetingId = reconciliation.serverTruth.meetingId ?? next.meetingId
            next.mediaRevisionId = reconciliation.serverTruth.mediaRevisionId ?? next.mediaRevisionId
            next.uploadSessionId = reconciliation.serverTruth.uploadSessionId ?? next.uploadSessionId
            if reconciliation.conflictState == .uploadSessionExpired && reconciliation.nextAction == "create_upload_session" {
                next.uploadSessionId = nil
                next.serverTruth.uploadSessionId = nil
            }
            next.lastReconciledAt = now
            next.syncGeneration += 1
            if reconciliation.canContinueUpload {
                if Self.reconciliationShowsServerFinalized(reconciliation.serverTruth) {
                    next.state = .uploaded
                    next.retryMode = .terminal
                    next.nextRetryAt = nil
                    next.failureCategory = .none
                    next.failureReason = nil
                    next.syncConflictState = .none
                    next.retentionDecision = RetentionDecision(
                        decision: .terminalUploaded,
                        decidedAt: now,
                        reason: "server_reconciliation_finalized",
                        localArtifactsRetained: true,
                        policyReference: "server_truth.reconciliation"
                    )
                    return next
                }
                next.syncConflictState = .none
                return next
            }
            next.state = .blocked
            next.failureCategory = .serverValidation
            next.failureReason = reconciliation.conflictReason ?? reconciliation.conflictState.rawValue
            next.retryMode = .manualOnly
            next.nextRetryAt = nil
            next.syncConflictState = reconciliation.conflictState
            next.retentionDecision = RetentionDecision(
                decision: .manualOnly,
                decidedAt: now,
                reason: next.failureReason ?? "server_reconciliation_conflict",
                localArtifactsRetained: true,
                policyReference: "server_truth.reconciliation"
            )
            return next
        }
    }

    private func reconcileUploadedItemsIfNeeded(
        client: DesktopUploadClientProtocol,
        excludingItemIds: Set<String>
    ) async {
        let generation = queue.sync { deletionScopeGeneration }
        let candidates: [DesktopUploadQueueItem]
        do {
            candidates = try queue.sync {
                let document = try loadDocumentOnQueue()
                let now = clock()
                return document.items.filter {
                    projectLifecycle($0, in: document).lifecycleAccessAvailable && !excludingItemIds.contains($0.id) &&
                        Self.shouldReconcileUploadedItem($0, now: now)
                }
            }
        } catch {
            return
        }

        for item in candidates {
            do {
                let serverTruth = if let native = client as? DesktopUploadClient {
                    try await native.reconcileServerTruth(item)
                } else {
                    try await client.reconcile(item)
                }
                guard let reconciliation = serverTruth else {
                    continue
                }
                try applyUploadedReconciliation(itemId: item.id, reconciliation: reconciliation, generation: generation)
            } catch {
                continue
            }
        }
    }

    private static func shouldReconcileUploadedItem(_ item: DesktopUploadQueueItem, now: Date) -> Bool {
        guard item.state == .uploaded,
              item.serverTruth.meetingId != nil || item.meetingId != nil
        else {
            return false
        }
        if needsProcessingFollowUp(item, now: now) {
            return true
        }
        guard let lastReconciledAt = item.lastReconciledAt else {
            return true
        }
        return now.timeIntervalSince(lastReconciledAt) >= uploadedReconciliationStaleSeconds
    }

    private static func normalizedProcessingStatus(_ status: String?) -> String? {
        let normalized = status?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return normalized?.isEmpty == false ? normalized : nil
    }

    private static func reconciliationShowsServerFinalized(_ serverTruth: ServerTruthFingerprint) -> Bool {
        let status = serverTruth.serverStatus?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return status == "ingested_pending_processing" ||
            status == "degraded" ||
            serverTruth.finalizedAt != nil
    }

    private func applyUploadedReconciliation(
        itemId: String,
        reconciliation: DesktopUploadReconciliation,
        generation: Int
    ) throws {
        _ = try updateItem(itemId: itemId, expectedGeneration: generation) { current, now in
            guard current.state == .uploaded else {
                return current
            }
            var next = current
            next.serverTruth = reconciliation.serverTruth
            next.meetingId = reconciliation.serverTruth.meetingId ?? next.meetingId
            next.mediaRevisionId = reconciliation.serverTruth.mediaRevisionId ?? next.mediaRevisionId
            next.uploadSessionId = reconciliation.serverTruth.uploadSessionId ?? next.uploadSessionId
            next.lastReconciledAt = now
            next.syncGeneration += 1
            next.syncConflictState = reconciliation.conflictState
            if reconciliation.conflictState == .none {
                next.failureCategory = .none
                next.failureReason = nil
            } else {
                next.failureCategory = .serverValidation
                next.failureReason = reconciliation.conflictReason ?? reconciliation.conflictState.rawValue
            }
            return next
        }
    }

    private func updateItem(
        itemId: String,
        expectedGeneration: Int? = nil,
        update: (DesktopUploadQueueItem, Date) -> DesktopUploadQueueItem
    ) throws -> DesktopUploadQueueItem {
        try queue.sync {
            var document = try loadDocumentOnQueue()
            guard let index = document.items.firstIndex(where: { $0.id == itemId }) else {
                throw DesktopUploadQueueServiceError.packageNotFound(itemId)
            }
            let now = clock()
            let current = projectLifecycle(document.items[index], in: document)
            guard expectedGeneration == nil || expectedGeneration == deletionScopeGeneration else { return current }
            let proposed = update(current, now)
            // Some reconciliation paths assign fields directly rather than withTransition.
            let fenced = !current.lifecycleAccessAvailable || current.deletionOperation?.blocksContent == true ||
                (current.hasConfirmedDeletion && !proposed.hasConfirmedDeletion) ? current : proposed
            let updated = normalizeRetiredItem(fenced, in: document, now: now)
            document.items[index] = updated
            document.items = document.items.sortedForDisplay()
            document.updatedAt = now
            try saveDocumentOnQueue(document)
            return updated
        }
    }

    private func makeItem(
        manifest: LocalRecordingManifest,
        directoryURL: URL,
        now: Date,
        reason: String = "local_recording_discovered",
        calendarContextEventId: String? = nil,
        calendarMatchAttemptId: String? = nil
    ) throws -> DesktopUploadQueueItem {
        guard manifest.shortRecordingDiscarded != true,
              (try? manifestService.read(from: directoryURL.appendingPathComponent("manifest.json")))?.shortRecordingDiscarded != true else {
            throw DesktopUploadQueueServiceError.shortRecordingDiscarded
        }
        let manifestURL = directoryURL.appendingPathComponent(manifest.manifestFileName)
        let microphoneURL = directoryURL.appendingPathComponent("mic.wav")
        let systemAudioURL = directoryURL.appendingPathComponent("incoming.wav")
        let transcriptionURL = directoryURL.appendingPathComponent("meeting-transcription.wav")
        guard FileManager.default.fileExists(atPath: manifestURL.path) else {
            throw DesktopUploadQueueServiceError.manifestMissing(manifestURL)
        }

        var profile = Self.artifactProfile(
            manifest: manifest,
            manifestURL: manifestURL,
            microphoneURL: microphoneURL,
            systemAudioURL: systemAudioURL,
            reviewAudioURL: directoryURL.appendingPathComponent("meeting-review.m4a"),
            transcriptionURL: transcriptionURL
        )
        do {
            try RecordingStartAcceptanceGate.check(manifestURL: manifestURL,
                sessionId: manifest.sessionId, directoryId: manifest.directoryId)
        } catch {
            profile.isUploadable = false
        }
        let state: UploadItemState = profile.isUploadable ? .queued : .blocked
        let failureCategory: UploadFailureCategory = profile.isUploadable
            ? .none
            : (manifest.isV5Package ? .localResource : .schemaIncompatibility)
        let retryMode: UploadRetryMode = profile.isUploadable ? .automatic : .manualOnly
        let retentionDeadline = Calendar.current.date(
            byAdding: .day,
            value: policy.retentionDays,
            to: manifest.stoppedAt
        ) ?? now
        let recordingMetadata = manifest.recordingMetadata ?? RecordingMetadataResolver(clock: clock).resolve(
            startedAt: manifest.startedAt,
            stoppedAt: manifest.stoppedAt,
            directoryId: manifest.directoryId,
            sessionId: manifest.sessionId,
            approvedAppName: manifest.scopeApproval?.sourceDisplayName
        )
        return DesktopUploadQueueItem(
            id: DesktopUploadQueueItem.deterministicId(
                directoryId: manifest.directoryId,
                sessionId: manifest.sessionId
            ),
            sessionId: manifest.sessionId,
            directoryId: manifest.directoryId,
            localMediaRevisionId: DesktopUploadQueueItem.initialMediaRevisionId(directoryId: manifest.directoryId),
            directoryPath: directoryURL.path,
            manifestPath: manifestURL.path,
            // Required decoder fields survive for old queues, but new packages
            // never claim to produce separate microphone/system files.
            microphonePath: manifest.isV5Package ? "metadata-only" : microphoneURL.path,
            systemAudioPath: manifest.isV5Package ? "metadata-only" : systemAudioURL.path,
            state: state,
            failureCategory: failureCategory,
            failureReason: profile.isUploadable ? nil : Self.blockedFailureReason(
                manifest: manifest,
                profile: profile
            ),
            captureFailureCode: manifest.captureFailureCode,
            retryMode: retryMode,
            nextRetryAt: profile.isUploadable ? now : nil,
            retentionDeadline: retentionDeadline,
            createdAt: now,
            updatedAt: now,
            calendarContextEventId: calendarContextEventId,
            calendarMatchAttemptId: calendarMatchAttemptId,
            recordingMetadata: recordingMetadata,
            artifactProfile: profile,
            retentionDecision: RetentionDecision(
                decision: .retain,
                decidedAt: now,
                reason: reason,
                localArtifactsRetained: true,
                policyReference: "local_buffer.retention_days.\(policy.retentionDays)"
            ),
            partialContinuity: manifest.partialContinuity
        )
    }

    private func mergeRefreshedLocalItem(
        existing: DesktopUploadQueueItem,
        refreshed: DesktopUploadQueueItem,
        now: Date
    ) -> DesktopUploadQueueItem {
        var merged = Self.preservingQueueState(from: existing, over: refreshed)
        if refreshed.artifactProfile.isUploadable && existing.syncConflictState == .localFilesMissing {
            merged.syncConflictState = .none
        }
        if !refreshed.artifactProfile.isUploadable && existing.state == .blocked {
            merged.state = existing.state
            merged.failureCategory = refreshed.failureCategory
            merged.failureReason = existing.failureCategory == .schemaIncompatibility
                && refreshed.failureCategory == .localResource
                ? refreshed.failureReason
                : Self.mostSpecificFailureReason(
                    existing: existing.failureReason,
                    refreshed: refreshed.failureReason
                )
            merged.retryMode = existing.retryMode
            merged.nextRetryAt = existing.nextRetryAt
            merged.retentionDecision = existing.retentionDecision
        } else if refreshed.artifactProfile.isUploadable && existing.state == .blocked {
            merged.state = .queued
            merged.failureCategory = .none
            merged.failureReason = nil
            merged.retryMode = .automatic
            merged.nextRetryAt = now
            merged.retentionDecision = RetentionDecision(
                decision: .retain,
                decidedAt: now,
                reason: "local_artifact_profile_refreshed",
                localArtifactsRetained: true,
                policyReference: "local_buffer.retention_days.\(policy.retentionDays)"
            )
        }
        return merged
    }

    private static func preservingQueueState(
        from existing: DesktopUploadQueueItem,
        over refreshed: DesktopUploadQueueItem
    ) -> DesktopUploadQueueItem {
        var merged = refreshed
        merged.ownerScope = existing.ownerScope
        merged.isLocalUnbound = existing.isLocalUnbound
        merged.serverCreationAttempted = existing.serverCreationAttempted
        merged.attemptCount = existing.attemptCount
        merged.meetingId = existing.meetingId
        merged.localMediaRevisionId = existing.localMediaRevisionId
        merged.mediaRevisionId = existing.mediaRevisionId
        merged.uploadSessionId = existing.uploadSessionId
        merged.syncGeneration = existing.syncGeneration
        merged.lastReconciledAt = existing.lastReconciledAt
        merged.syncConflictState = existing.syncConflictState
        merged.serverTruth = existing.serverTruth
        merged.retryRecords = existing.retryRecords
        merged.createdAt = existing.createdAt
        merged.supportIncidentSubmission = existing.supportIncidentSubmission
        merged.partialContinuity = existing.partialContinuity ?? refreshed.partialContinuity
        merged.calendarContextEventId = existing.calendarContextEventId ?? refreshed.calendarContextEventId
        merged.calendarMatchAttemptId = existing.calendarMatchAttemptId ?? refreshed.calendarMatchAttemptId
        if let existingMetadata = existing.recordingMetadata,
           var refreshedMetadata = refreshed.recordingMetadata {
            refreshedMetadata.recordingStartedAt = existingMetadata.recordingStartedAt
            refreshedMetadata.title = existingMetadata.title
            refreshedMetadata.titleStatus = existingMetadata.titleStatus
            refreshedMetadata.titleSource = existingMetadata.titleSource
            refreshedMetadata.titleConfidence = existingMetadata.titleConfidence
            refreshedMetadata.titleGeneratedAt = existingMetadata.titleGeneratedAt
            refreshedMetadata.safeFileBasename = existingMetadata.safeFileBasename
            refreshedMetadata.stableSuffix = existingMetadata.stableSuffix
            refreshedMetadata.suppressedSources = existingMetadata.suppressedSources
            refreshedMetadata.recordingDisplayTimeZoneOffsetMinutes = existingMetadata.recordingDisplayTimeZoneOffsetMinutes
            merged.recordingMetadata = refreshedMetadata
        } else {
            merged.recordingMetadata = existing.recordingMetadata ?? refreshed.recordingMetadata
        }
        return merged
    }

    private struct SupportIncidentExecution: Sendable {
        let scope: RecordingDeletionScope?
        let generation: Int
        let sessionFingerprint: String?
        let sessionGeneration: UInt64
    }

    private func supportIncidentExecution() -> SupportIncidentExecution {
        SupportIncidentExecution(scope: activeDeletionScope, generation: deletionScopeGeneration,
                                 sessionFingerprint: client?.recordingSessionFingerprint,
                                 sessionGeneration: DesktopCabinetSessionBridge.generation)
    }

    /// Caller holds the queue through validation and any result write.
    private func validateSupportIncidentExecution(_ execution: SupportIncidentExecution, itemIds: [String]) throws {
        guard DesktopCabinetSessionBridge.isCurrentSession(execution.sessionGeneration),
              execution.scope == activeDeletionScope, execution.generation == deletionScopeGeneration,
              execution.sessionFingerprint == client?.recordingSessionFingerprint else { throw CancellationError() }
        _ = try supportIncidentItems(itemIds: itemIds, in: loadDocumentOnQueue())
    }

    private func supportIncidentRequestContext(
        execution: SupportIncidentExecution, itemIds: [String]
    ) -> DesktopSupportIncidentRequestContext {
        DesktopSupportIncidentRequestContext(scope: execution.scope, sessionGeneration: execution.sessionGeneration) { [self] in
            try queue.sync { try validateSupportIncidentExecution(execution, itemIds: itemIds) }
        }
    }

    private struct SupportIncidentSubmissionDraft {
        var execution: SupportIncidentExecution
        var itemIds: [String]
        var report: DesktopSupportIncidentReport
    }

    private struct SupportIncidentSyncDraft {
        var execution: SupportIncidentExecution
        var itemIds: [String]
        var incidentNumber: String
        var reportFingerprint: String
        var dedupeKey: String
        var copyFallbackAvailable: Bool
    }

    /// Called on the queue before report construction, persistence or network work.
    private func supportIncidentItems(
        itemIds: [String], in document: DesktopUploadQueueDocument
    ) throws -> [DesktopUploadQueueItem] {
        guard !itemIds.isEmpty else {
            throw DesktopUploadQueueServiceError.packageNotFound("unknown")
        }
        return try itemIds.map { itemId in
            guard let stored = document.items.first(where: { $0.id == itemId }) else {
                throw DesktopUploadQueueServiceError.packageNotFound(itemId)
            }
            let item = projectLifecycle(stored, in: document)
            guard item.lifecycleAccessAvailable else {
                throw DesktopUploadClientError.httpStatus(403, "support_incident.scope_unavailable")
            }
            return item
        }
    }

    private func markSupportIncidentSending(
        itemIds: [String],
        context: DesktopSupportIncidentReportContext
    ) throws -> SupportIncidentSubmissionDraft {
        try queue.sync {
            let execution = supportIncidentExecution()
            var document = try loadDocumentOnQueue()
            let affectedItems = try supportIncidentItems(itemIds: itemIds, in: document)
            guard activeSupportIncidentItemIDs.isDisjoint(with: itemIds) else {
                throw DesktopUploadClientError.httpStatus(409, "support_incident.request_in_progress")
            }
            guard let index = document.items.firstIndex(where: { $0.id == affectedItems[0].id })
            else {
                throw DesktopUploadQueueServiceError.packageNotFound(itemIds.first ?? "unknown")
            }
            let now = clock()
            let item = affectedItems[0]
            let projection = DesktopUploadCustodyProjection(item: item, now: now)
            guard let report = DesktopSupportIncidentReport(
                item: item,
                projection: projection,
                context: context,
                affectedItems: affectedItems
            ) else {
                var next = item
                next.updatedAt = now
                next.supportIncidentSubmission = .unavailable(attemptedAt: now)
                document.items[index] = next
                document.updatedAt = now
                try saveDocumentOnQueue(document)
                throw DesktopUploadClientError.httpStatus(422, "support_incident.unavailable")
            }

            let changedIds = Set(affectedItems.map(\.id))
            document.items = document.items.map { candidate in
                guard changedIds.contains(candidate.id) else { return candidate }
                var next = candidate
                next.updatedAt = now
                next.supportIncidentSubmission = .sending(
                    reportFingerprint: report.safeReportFingerprint,
                    dedupeKey: report.dedupeKey,
                    attemptedAt: now
                )
                return next
            }
            document.items = document.items.sortedForDisplay()
            document.updatedAt = now
            try saveDocumentOnQueue(document)
            activeSupportIncidentItemIDs.formUnion(changedIds)
            return SupportIncidentSubmissionDraft(execution: execution, itemIds: Array(changedIds), report: report)
        }
    }

    private func markSupportIncidentResponse(
        itemIds: [String],
        report: DesktopSupportIncidentReport,
        response: DesktopSupportIncidentResponse
    ) throws {
        if response.isPendingSync {
            try markSupportIncidentPending(
                itemIds: itemIds,
                reportFingerprint: report.safeReportFingerprint,
                dedupeKey: report.dedupeKey,
                incidentNumber: response.incidentId,
                copyFallbackAvailable: response.copyFallbackAvailable
            )
            return
        }
        try markSupportIncidentSent(
            itemIds: itemIds,
            reportFingerprint: report.safeReportFingerprint,
            dedupeKey: report.dedupeKey,
            response: response
        )
    }

    private func markSupportIncidentResponse(
        itemIds: [String],
        reportFingerprint: String,
        dedupeKey: String,
        response: DesktopSupportIncidentResponse
    ) throws {
        if response.isPendingSync {
            try markSupportIncidentPending(
                itemIds: itemIds,
                reportFingerprint: reportFingerprint,
                dedupeKey: dedupeKey,
                incidentNumber: response.incidentId,
                copyFallbackAvailable: response.copyFallbackAvailable
            )
            return
        }
        try markSupportIncidentSent(
            itemIds: itemIds,
            reportFingerprint: reportFingerprint,
            dedupeKey: dedupeKey,
            response: response
        )
    }

    private func markSupportIncidentSent(
        itemIds: [String],
        reportFingerprint: String,
        dedupeKey: String,
        response: DesktopSupportIncidentResponse
    ) throws {
        let changedIds = Set(itemIds)
        try updateSupportIncidentSubmission(itemIds: changedIds) { item, now in
            item.supportIncidentSubmission = .sent(
                reportFingerprint: reportFingerprint,
                dedupeKey: dedupeKey,
                incidentNumber: response.incidentId,
                githubIssueNumber: response.githubIssueNumber,
                attemptedAt: now,
                copyFallbackAvailable: response.copyFallbackAvailable
            )
        }
    }

    private func markSupportIncidentPending(
        itemIds: [String],
        reportFingerprint: String,
        dedupeKey: String,
        incidentNumber: String,
        copyFallbackAvailable: Bool,
        failureCode: String? = nil
    ) throws {
        let changedIds = Set(itemIds)
        try updateSupportIncidentSubmission(itemIds: changedIds) { item, now in
            item.supportIncidentSubmission = .pendingSync(
                reportFingerprint: reportFingerprint,
                dedupeKey: dedupeKey,
                incidentNumber: incidentNumber,
                attemptedAt: now,
                copyFallbackAvailable: copyFallbackAvailable,
                failureCode: failureCode
            )
        }
    }

    private func markSupportIncidentSyncing(itemIds: [String]) throws -> SupportIncidentSyncDraft {
        try queue.sync {
            let execution = supportIncidentExecution()
            var document = try loadDocumentOnQueue()
            let affectedItems = try supportIncidentItems(itemIds: itemIds, in: document)
            guard activeSupportIncidentItemIDs.isDisjoint(with: itemIds) else {
                throw DesktopUploadClientError.httpStatus(409, "support_incident.request_in_progress")
            }
            guard let submission = affectedItems[0].supportIncidentSubmission,
                  submission.state == .pendingSync,
                  let incidentNumber = submission.incidentNumber?.trimmingCharacters(in: .whitespacesAndNewlines),
                  !incidentNumber.isEmpty,
                  let reportFingerprint = submission.localReportFingerprint,
                  let dedupeKey = submission.dedupeKey
            else {
                throw DesktopUploadClientError.httpStatus(409, "support_incident.sync_unavailable")
            }
            let changedIds = Set(affectedItems.map(\.id))
            let now = clock()
            document.items = document.items.map { candidate in
                guard changedIds.contains(candidate.id) else { return candidate }
                var next = candidate
                next.updatedAt = now
                next.supportIncidentSubmission = DesktopSupportIncidentSubmissionState(
                    state: .sending,
                    localReportFingerprint: reportFingerprint,
                    dedupeKey: dedupeKey,
                    incidentNumber: incidentNumber,
                    lastSubmissionAttemptAt: now,
                    copyFallbackAvailable: submission.copyFallbackAvailable,
                    accessibilityLabel: DesktopSupportIncidentActionCopy.sendingMessage
                )
                return next
            }
            document.items = document.items.sortedForDisplay()
            document.updatedAt = now
            try saveDocumentOnQueue(document)
            activeSupportIncidentItemIDs.formUnion(changedIds)
            return SupportIncidentSyncDraft(
                execution: execution,
                itemIds: Array(changedIds),
                incidentNumber: incidentNumber,
                reportFingerprint: reportFingerprint,
                dedupeKey: dedupeKey,
                copyFallbackAvailable: submission.copyFallbackAvailable
            )
        }
    }

    private func markSupportIncidentPendingAfterSyncFailure(
        draft: SupportIncidentSyncDraft,
        error: Error
    ) throws {
        let failure = Self.supportIncidentFailure(error)
        try markSupportIncidentPending(
            itemIds: draft.itemIds,
            reportFingerprint: draft.reportFingerprint,
            dedupeKey: draft.dedupeKey,
            incidentNumber: draft.incidentNumber,
            copyFallbackAvailable: draft.copyFallbackAvailable,
            failureCode: failure.code
        )
    }

    private func markSupportIncidentFailed(
        itemIds: [String],
        report: DesktopSupportIncidentReport,
        error: Error
    ) throws {
        let failure = Self.supportIncidentFailure(error)
        let changedIds = Set(itemIds)
        try updateSupportIncidentSubmission(itemIds: changedIds) { item, now in
            item.supportIncidentSubmission = .failedWithCopyFallback(
                reportFingerprint: report.safeReportFingerprint,
                dedupeKey: report.dedupeKey,
                attemptedAt: now,
                failureCategory: failure.category,
                failureCode: failure.code
            )
        }
    }

    // Called only after execution validation, while the caller holds queue.sync.
    private func updateSupportIncidentSubmission(
        itemIds: Set<String>,
        update: (inout DesktopUploadQueueItem, Date) -> Void
    ) throws {
        var document = try loadDocumentOnQueue()
        let now = clock()
        var changed = false
        document.items = document.items.map { item in
            guard itemIds.contains(item.id) else { return item }
            var next = item
            next.updatedAt = now
            update(&next, now)
            changed = true
            return next
        }
        if changed {
            document.items = document.items.sortedForDisplay()
            document.updatedAt = now
            try saveDocumentOnQueue(document)
        }
    }

    private static func supportIncidentFailure(_ error: Error) -> (category: String, code: String) {
        if let clientError = error as? DesktopUploadClientError {
            switch clientError {
            case .httpStatus(_, let code):
                return (clientError.failureCategory.rawValue, code)
            case .invalidBaseURL:
                return (clientError.failureCategory.rawValue, "support_incident.invalid_base_url")
            case .invalidArtifactPackage:
                return (clientError.failureCategory.rawValue, "support_incident.invalid_artifact_package")
            case .invalidResponse:
                return (clientError.failureCategory.rawValue, "support_incident.invalid_response")
            case .localFileMissing:
                return (clientError.failureCategory.rawValue, "support_incident.local_file_missing")
            case .serverStillMissingRanges:
                return (clientError.failureCategory.rawValue, "support_incident.server_still_missing_ranges")
            }
        }
        return (UploadFailureCategory.network.rawValue, "support_incident.unavailable")
    }

    private static func blockedFailureReason(
        manifest: LocalRecordingManifest,
        profile: ArtifactCompletenessProfile
    ) -> String {
        if !manifest.isV5Package { return DesktopUploadQueueItem.unsupportedRecordingSourceReason }
        if manifest.captureFailureCode == "recording_recovery_not_possible" {
            return "recording_recovery_not_possible"
        }
        if let captureFailureCode = manifest.captureFailureCode?.trimmingCharacters(in: .whitespacesAndNewlines),
           !captureFailureCode.isEmpty {
            return captureFailureCode
        }
        if manifest.scopeApproval?.isAcceptedForMeetingRecording != true {
            return LocalRecordingFailureReason.scopeUnavailable.rawValue
        }
        if manifest.permissions?.allowsAcceptedRecording != true {
            return LocalRecordingFailureReason.permissionDenied.rawValue
        }
        let requiredRoles: Set<DesktopUploadTransportRole> = [.manifest, .media, .playback]
        let presentRoles = Set(
            profile.trackCompleteness
                .filter(\.present)
                .map(\.transportRole)
        )
        if !requiredRoles.isSubset(of: presentRoles) {
            return "local_artifacts_not_uploadable"
        }
        if manifest.failureReason != .none {
            return manifest.failureReason.rawValue
        }
        return "local_recording_package_not_uploadable"
    }

    private static func mostSpecificFailureReason(
        existing: String?,
        refreshed: String?
    ) -> String? {
        guard let refreshed, !refreshed.isEmpty else { return existing }
        guard let existing, !existing.isEmpty else { return refreshed }
        let genericReasons: Set<String> = [
            "local_recording_package_not_uploadable",
            "local_artifacts_not_uploadable"
        ]
        return genericReasons.contains(existing) ? refreshed : existing
    }

    public static func artifactProfile(
        manifest: LocalRecordingManifest,
        manifestURL: URL,
        microphoneURL: URL,
        systemAudioURL: URL,
        reviewAudioURL: URL? = nil,
        transcriptionURL: URL? = nil
    ) -> ArtifactCompletenessProfile {
        let manifestSize = fileSize(manifestURL)
        let microphoneSize = fileSize(microphoneURL)
        let systemAudioSize = fileSize(systemAudioURL)
        let reviewAudio = reviewAudioURL.flatMap(reviewAudioArtifact)
        let sessionDurationSeconds = max(
            1,
            Int(ceil(Double(max(0, manifest.stoppedAt.timeIntervalSince(manifest.startedAt)))))
        )
        if manifest.isV5Package {
            let mediaURL = transcriptionURL ?? manifestURL
                .deletingLastPathComponent()
                .appendingPathComponent("meeting-transcription.wav")
            let mediaAudio = transcriptionAudioArtifact(mediaURL)
            let manifestTrack = UploadTrackCompleteness(
                transportRole: .manifest,
                fileName: "manifest.json",
                present: manifestSize > 0,
                byteCount: manifestSize,
                sha256: sha256Hex(url: manifestURL),
                durationSeconds: 1
            )
            let mediaTrack = UploadTrackCompleteness(
                transportRole: .media,
                fileName: "meeting-transcription.wav",
                present: mediaAudio != nil,
                byteCount: mediaAudio?.byteCount ?? fileSize(mediaURL),
                sha256: mediaAudio?.sha256,
                durationSeconds: mediaAudio?.durationSeconds ?? sessionDurationSeconds
            )
            let playbackTrack = UploadTrackCompleteness(
                transportRole: .playback,
                fileName: "meeting-review.m4a",
                present: reviewAudio != nil,
                byteCount: reviewAudio?.byteCount ?? (reviewAudioURL.map(fileSize) ?? 0),
                sha256: reviewAudio?.sha256,
                durationSeconds: reviewAudio?.durationSeconds ?? sessionDurationSeconds
            )
            let tracks = [manifestTrack, mediaTrack, playbackTrack]
            let manifestTracksByRole = Dictionary(
                uniqueKeysWithValues: manifest.tracks.map { ($0.role, $0) }
            )
            let integrityMatches =
                manifestTracksByRole[.mixedMeetingAudio]?.byteCount == mediaTrack.byteCount &&
                manifestTracksByRole[.mixedMeetingAudio]?.sha256 == mediaTrack.sha256 &&
                manifestTracksByRole[.reviewPlayback]?.byteCount == playbackTrack.byteCount &&
                manifestTracksByRole[.reviewPlayback]?.sha256 == playbackTrack.sha256
            let uploadable = manifest.isServerUploadEligible &&
                (manifest.isComplete || manifest.partialContinuity == true) &&
                integrityMatches &&
                tracks.allSatisfy(\.uploadable)
            let savedDurationSeconds = max(
                mediaAudio?.durationSeconds ?? 0,
                reviewAudio?.durationSeconds ?? 0
            )
            return ArtifactCompletenessProfile(
                schemaVersion: manifest.schemaVersion,
                manifestPresent: manifestTrack.present,
                microphonePresent: false,
                systemAudioPresent: false,
                manifestSha256: manifestTrack.sha256,
                microphoneSha256: nil,
                systemAudioSha256: nil,
                manifestSizeBytes: manifestSize,
                microphoneSizeBytes: 0,
                systemAudioSizeBytes: 0,
                durationSeconds: savedDurationSeconds,
                trackCompleteness: tracks,
                isUploadable: uploadable,
                qualityWarningReason: uploadable ? Self.qualityWarningReason(for: manifest) : nil
            )
        }
        let manifestTrack = UploadTrackCompleteness(
            transportRole: .manifest,
            fileName: "manifest.json",
            present: manifestSize > 0,
            byteCount: manifestSize,
            sha256: sha256Hex(url: manifestURL),
            durationSeconds: 1
        )
        let microphoneTrack = UploadTrackCompleteness(
            transportRole: .microphone,
            fileName: "mic.wav",
            present: microphoneSize > 44,
            byteCount: microphoneSize,
            sha256: sha256Hex(url: microphoneURL),
            durationSeconds: sessionDurationSeconds
        )
        let systemTrack = UploadTrackCompleteness(
            transportRole: .system,
            fileName: "incoming.wav",
            present: systemAudioSize > 44,
            byteCount: systemAudioSize,
            sha256: sha256Hex(url: systemAudioURL),
            durationSeconds: sessionDurationSeconds
        )
        var tracks = [microphoneTrack, systemTrack, manifestTrack]
        if let reviewAudio {
            tracks.append(UploadTrackCompleteness(
                transportRole: .playback,
                fileName: "meeting-review.m4a",
                present: true,
                byteCount: reviewAudio.byteCount,
                sha256: reviewAudio.sha256,
                durationSeconds: reviewAudio.durationSeconds
            ))
        }
        // Inventory only: keep historical paths/bytes for reading and purge.
        // These tracks can never authorize an upload, regardless of old quality metadata.
        return ArtifactCompletenessProfile(
            schemaVersion: manifest.schemaVersion,
            manifestPresent: manifestTrack.present,
            microphonePresent: microphoneTrack.present,
            systemAudioPresent: systemTrack.present,
            manifestSha256: manifestTrack.sha256,
            microphoneSha256: microphoneTrack.sha256,
            systemAudioSha256: systemTrack.sha256,
            manifestSizeBytes: manifestSize,
            microphoneSizeBytes: microphoneSize,
            systemAudioSizeBytes: systemAudioSize,
            durationSeconds: sessionDurationSeconds,
            trackCompleteness: tracks,
            isUploadable: false,
            qualityWarningReason: nil
        )
    }

    private static func qualityWarningReason(for manifest: LocalRecordingManifest) -> String? {
        if let reason = uploadableQualityWarningReason(manifest.failureReason) {
            return reason
        }
        for track in manifest.tracks {
            if let reason = uploadableQualityWarningReason(track.failureReason) {
                return reason
            }
        }
        return nil
    }

    private static func uploadableQualityWarningReason(_ reason: LocalRecordingFailureReason) -> String? {
        switch reason {
        case .emptyRequiredTrack, .formatNotReady, .timelineMisaligned,
             .silentInput, .noFrames, .stoppedBeforeFrames, .historicalPackage:
            return reason.rawValue
        case .none, .directoryUnavailable, .writeFailed, .finalizationFailed,
             .permissionDenied, .scopeUnavailable, .protectedAudioBlocked, .captureFailed,
             .cpuGateFailed, .deviceUnavailable,
             .appClosed, .unknown:
            return nil
        }
    }

    private func loadDocumentOnQueue() throws -> DesktopUploadQueueDocument {
        if let document {
            return try recoverInterruptedSupportIncidents(in: document)
        }
        guard FileManager.default.fileExists(atPath: queueURL.path) else {
            let empty = DesktopUploadQueueDocument(updatedAt: clock(), items: [])
            document = empty
            return empty
        }
        let data = try Data(contentsOf: queueURL)
        let loadedDocument: DesktopUploadQueueDocument
        do {
            loadedDocument = try JSONDecoder.uploadQueueDecoder.decode(DesktopUploadQueueDocument.self, from: data)
        } catch RecordingDeletionError.unsupportedQueueSchema {
            // An older binary must never replace a newer queue and forget its tombstones.
            throw RecordingDeletionError.unsupportedQueueSchema
        } catch {
            let now = clock()
            try quarantineMalformedQueueDocument(data: data, now: now)
            let quarantined = DesktopUploadQueueDocument(
                updatedAt: now,
                items: [malformedQueueDocumentItem(now: now)]
            )
            try saveDocumentOnQueue(quarantined)
            document = quarantined
            return quarantined
        }
        var loaded = loadedDocument
        let now = clock()
        var needsSave = false
        loaded.items = loaded.items.map { item in
            let normalized = normalizeRetiredItem(item, in: loaded, now: now)
            if normalized != item { needsSave = true }
            return normalized
        }.sortedForDisplay()
        if needsSave {
            loaded.updatedAt = now
            try saveDocumentOnQueue(loaded)
        }
        document = loaded
        return try recoverInterruptedSupportIncidents(in: loaded)
    }

    private func recoverInterruptedSupportIncidents(in document: DesktopUploadQueueDocument) throws -> DesktopUploadQueueDocument {
        var recovered = document
        let now = clock()
        var changed = false
        recovered.items = document.items.map { item in
            guard let submission = item.supportIncidentSubmission, submission.state == .sending,
                  !activeSupportIncidentItemIDs.contains(item.id),
                  projectLifecycle(item, in: document).lifecycleAccessAvailable else { return item }
            // Recovery is local owner work, never application of a cancelled request's late result.
            var next = item
            next.updatedAt = now
            if let incidentNumber = submission.incidentNumber {
                next.supportIncidentSubmission = .pendingSync(
                    reportFingerprint: submission.localReportFingerprint ?? "unknown",
                    dedupeKey: submission.dedupeKey ?? "unknown",
                    incidentNumber: incidentNumber, attemptedAt: now,
                    copyFallbackAvailable: submission.copyFallbackAvailable,
                    failureCode: "support_incident.interrupted"
                )
            } else {
                next.supportIncidentSubmission = .failedWithCopyFallback(
                    reportFingerprint: submission.localReportFingerprint ?? "unknown",
                    dedupeKey: submission.dedupeKey ?? "unknown", attemptedAt: now,
                    failureCategory: UploadFailureCategory.network.rawValue,
                    failureCode: "support_incident.interrupted"
                )
            }
            changed = true
            return next
        }
        if changed {
            recovered.updatedAt = now
            try saveDocumentOnQueue(recovered)
        }
        return recovered
    }

    private func saveDocumentOnQueue(_ document: DesktopUploadQueueDocument) throws {
        var document = document
        document.items = document.items.map { normalizeRetiredItem($0, in: document, now: clock()) }
        let data = try JSONEncoder.uploadQueueEncoder.encode(document)
        try LocalCustodyFileProtection.write(data, to: queueURL)
        self.document = document
    }

    private func normalizeRetiredItem(_ item: DesktopUploadQueueItem, in document: DesktopUploadQueueDocument, now: Date) -> DesktopUploadQueueItem {
        guard item.hasUnsupportedRecordingSource else { return item }
        var normalized = projectLifecycle(item, in: document).retiringUnsupportedUpload(at: now)
        // Access/operation projections are ephemeral; do not manufacture a
        // persisted difference simply because no owner is currently signed in.
        normalized.lifecycleAccessAvailable = item.lifecycleAccessAvailable
        normalized.deletionOperation = item.deletionOperation
        return normalized
    }

    private func quarantineMalformedQueueDocument(data: Data, now: Date) throws {
        let quarantineDirectory = queueURL
            .deletingLastPathComponent()
            .appendingPathComponent("Quarantine", isDirectory: true)
        let timestamp = Int(now.timeIntervalSince1970)
        let quarantineURL = quarantineDirectory
            .appendingPathComponent("upload-queue.\(timestamp).malformed.json")
        try LocalCustodyFileProtection.write(data, to: quarantineURL)
        try? FileManager.default.removeItem(at: queueURL)
    }

    private func malformedQueueDocumentItem(now: Date) -> DesktopUploadQueueItem {
        let profile = ArtifactCompletenessProfile(
            schemaVersion: LocalRecordingManifest.schemaVersion,
            manifestPresent: false,
            microphonePresent: false,
            systemAudioPresent: false,
            manifestSha256: nil,
            microphoneSha256: nil,
            systemAudioSha256: nil,
            manifestSizeBytes: 0,
            microphoneSizeBytes: 0,
            systemAudioSizeBytes: 0,
            durationSeconds: 1,
            trackCompleteness: [],
            isUploadable: false
        )
        return DesktopUploadQueueItem(
            id: DesktopUploadQueueItem.deterministicId(
                directoryId: "queue-document-malformed",
                sessionId: "local-custody"
            ),
            sessionId: "local-custody",
            directoryId: "queue-document-malformed",
            localMediaRevisionId: "queue-document-malformed--metadata",
            directoryPath: "metadata-only",
            manifestPath: "metadata-only",
            microphonePath: "metadata-only",
            systemAudioPath: "metadata-only",
            state: .blocked,
            failureCategory: .schemaIncompatibility,
            failureReason: "queue_document_malformed",
            retryMode: .manualOnly,
            retentionDeadline: Calendar.current.date(byAdding: .day, value: policy.retentionDays, to: now) ?? now,
            createdAt: now,
            updatedAt: now,
            syncConflictState: .queueDocumentMalformed,
            artifactProfile: profile,
            retentionDecision: RetentionDecision(
                decision: .manualOnly,
                decidedAt: now,
                reason: "queue_document_malformed",
                localArtifactsRetained: true,
                policyReference: "local_upload_custody.queue_document"
            )
        )
    }

    private static func fileSize(_ url: URL) -> Int64 {
        (try? FileManager.default.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.int64Value ?? 0
    }

    private static func reviewAudioArtifact(_ url: URL) -> (byteCount: Int64, sha256: String?, durationSeconds: Int)? {
        let byteCount = fileSize(url)
        guard byteCount > 0,
              let file = try? AVAudioFile(forReading: url),
              (file.fileFormat.settings[AVFormatIDKey] as? NSNumber)?.intValue == Int(kAudioFormatMPEG4AAC),
              Int(file.fileFormat.sampleRate.rounded()) == 48_000,
              Int(file.fileFormat.channelCount) == 1,
              file.length > 0
        else {
            return nil
        }
        return (
            byteCount,
            sha256Hex(url: url),
            max(1, Int(ceil(Double(file.length) / file.fileFormat.sampleRate)))
        )
    }

    private static func transcriptionAudioArtifact(
        _ url: URL
    ) -> (byteCount: Int64, sha256: String?, durationSeconds: Int)? {
        let byteCount = fileSize(url)
        guard byteCount > 44,
              url.pathExtension.lowercased() == "wav",
              let file = try? AVAudioFile(forReading: url),
              (file.fileFormat.settings[AVFormatIDKey] as? NSNumber)?.intValue == Int(kAudioFormatLinearPCM),
              Int(file.fileFormat.sampleRate.rounded()) == 16_000,
              Int(file.fileFormat.channelCount) == 1,
              (file.fileFormat.settings[AVLinearPCMBitDepthKey] as? NSNumber)?.intValue == 16,
              file.length > 0
        else {
            return nil
        }
        return (
            byteCount,
            sha256Hex(url: url),
            max(1, Int(ceil(Double(file.length) / file.fileFormat.sampleRate)))
        )
    }

    private static func sha256Hex(url: URL) -> String? {
        guard let handle = try? FileHandle(forReadingFrom: url) else { return nil }
        defer { try? handle.close() }
        var hasher = SHA256()
        while autoreleasepool(invoking: {
            let data = try? handle.read(upToCount: 1024 * 1024)
            guard let data, !data.isEmpty else { return false }
            hasher.update(data: data)
            return true
        }) {}
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private func nextRetryDate(
        attemptCount: Int,
        now: Date,
        retentionDeadline: Date
    ) -> Date? {
        let delay = min(pow(2.0, Double(min(max(attemptCount, 1), 8))) * 5, 120)
        let candidate = now.addingTimeInterval(delay)
        return candidate < retentionDeadline ? candidate : nil
    }
}

public struct DesktopUploadQueueSummary: Equatable, Sendable {
    public let primaryItem: DesktopUploadQueueItem
    public let pendingCount: Int
    public let totalCount: Int

    public init(primaryItem: DesktopUploadQueueItem, pendingCount: Int, totalCount: Int) {
        self.primaryItem = primaryItem
        self.pendingCount = pendingCount
        self.totalCount = totalCount
    }

    public var title: String {
        pendingCount > 1
            ? "\(primaryItem.state.displayName) + еще \(pendingCount - 1)"
            : primaryItem.state.displayName
    }

    public var detail: String {
        if let conflictDetail = primaryItem.syncConflictState.safeDetail {
            return conflictDetail
        }
        if primaryItem.state == .queued && primaryItem.serverTruth.meetingId == nil {
            return "локальная копия сохранена, отправим при сети"
        }
        if primaryItem.state == .retrying && primaryItem.serverTruth.meetingId == nil {
            return "локальная копия сохранена, повторим отправку"
        }
        if primaryItem.state == .uploading {
            return "отправляем локальную копию на сервер"
        }
        if primaryItem.state == .uploaded && primaryItem.serverTruth.meetingId == nil {
            return "серверный обзор пока не подтвержден"
        }
        if let reason = primaryItem.failureReason, !reason.isEmpty {
            return Self.failureReasonText(reason)
        }
        return primaryItem.retryMode.displayName
    }

    private static func failureReasonText(_ reason: String) -> String {
        switch reason {
        case "local_recording_package_not_uploadable", "local_artifacts_not_uploadable":
            return "нужна ручная проверка локальной записи"
        case DesktopUploadQueueItem.unsupportedRecordingSourceReason, LocalRecordingFailureReason.historicalPackage.rawValue:
            return "отправка записи старого формата больше не поддерживается; локальная копия сохранена"
        case LocalRecordingFailureReason.silentInput.rawValue:
            return "микрофон был слишком тихим или пустым; отправим как есть"
        case LocalRecordingFailureReason.permissionDenied.rawValue:
            return "нужно разрешение на запись микрофона и системного звука"
        case LocalRecordingFailureReason.scopeUnavailable.rawValue:
            return "не подтвержден источник встречи для отправки"
        case LocalRecordingFailureReason.timelineMisaligned.rawValue:
            return "дорожки записи не совпали по времени"
        case LocalRecordingFailureReason.formatNotReady.rawValue:
            return "аудиоформат еще не готов для сервера"
        case LocalRecordingFailureReason.emptyRequiredTrack.rawValue,
             LocalRecordingFailureReason.noFrames.rawValue,
             LocalRecordingFailureReason.stoppedBeforeFrames.rawValue:
            return "в записи недостаточно звука, чтобы получить текст"
        case LocalRecordingFailureReason.protectedAudioBlocked.rawValue:
            return "защищенный звук не отправляется на сервер"
        case LocalRecordingFailureReason.captureFailed.rawValue,
             LocalRecordingFailureReason.finalizationFailed.rawValue,
             LocalRecordingFailureReason.writeFailed.rawValue:
            return "запись не завершилась корректно"
        case "automatic_retry_window_expired":
            return "автоповтор остановлен"
        default:
            return "нужна проверка"
        }
    }
}

private extension Array where Element == DesktopUploadQueueItem {
    func sortedForDisplay() -> [DesktopUploadQueueItem] {
        sorted {
            if $0.state.sortPriority != $1.state.sortPriority {
                return $0.state.sortPriority < $1.state.sortPriority
            }
            if $0.updatedAt != $1.updatedAt {
                return $0.updatedAt > $1.updatedAt
            }
            return $0.id < $1.id
        }
    }
}

private extension JSONEncoder {
    static var uploadQueueEncoder: JSONEncoder {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        encoder.dateEncodingStrategy = .iso8601
        return encoder
    }
}

private extension JSONDecoder {
    static var uploadQueueDecoder: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }
}
