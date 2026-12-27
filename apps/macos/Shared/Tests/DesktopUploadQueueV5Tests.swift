import AVFoundation
import CryptoKit
import Foundation
@testable import TwoBrainRecAppCore
import TwoBrainRecShared

#if canImport(XCTest)
import XCTest

final class DesktopUploadQueueTests: XCTestCase {
    func testStartAcceptanceCachedQueueRejectsInvalidManifestAcrossRetryRescanAndRestart() async throws {
        for invalidation in ["pending", "unknown", "session", "directory", "missing", "read-error", "malformed"] {
            for entry in ["cached", "retry", "rescan", "restart"] {
                let root = temporaryRoot()
                defer { try? FileManager.default.removeItem(at: root) }
                let package = try makeV5RecordingPackage(root: root, directoryId: "acceptance", sessionId: "acceptance-session")
                let queueURL = root.appendingPathComponent("queue.json")
                let client = ReconcileThenUploadClient(reconciliation: nil, result: .init(state: .uploaded, serverTruth: .init()))
                let service = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root,
                    client: client, clock: { Date(timeIntervalSince1970: 100) })
                let cached = try XCTUnwrap(service.scanTrustedSyntheticRecordingFixtures().first)
                XCTAssertTrue(cached.isUploadEligible)
                XCTAssertEqual(cached.attemptCount, 0)
                XCTAssertEqual(cached.serverCreationAttempted, false)
                try Self.invalidateStartAcceptanceManifest(at: package.manifestURL, reason: invalidation)

                let processing = entry == "restart"
                    ? DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root,
                        client: client, clock: { Date(timeIntervalSince1970: 100) })
                    : service
                // A local refusal may be returned as a blocked item or thrown. Neither may send.
                if entry == "retry" { _ = try? processing.retry(itemId: cached.id) }
                if entry == "rescan" { _ = try? processing.scanAndEnqueueCompletedRecordings() }
                for _ in 0..<2 {
                    _ = try? await processing.processTrustedSyntheticDueItems()
                }
                let context = "\(invalidation)/\(entry)"
                XCTAssertTrue(client.reconciledItems.isEmpty, context)
                XCTAssertTrue(client.uploadedItems.isEmpty, context)
                let persisted = try XCTUnwrap(processing.loadItems().first { $0.id == cached.id })
                XCTAssertEqual(persisted.attemptCount, 0, context)
                XCTAssertEqual(persisted.serverCreationAttempted, false, context)
                XCTAssertTrue(persisted.retryRecords.isEmpty, context)
                XCTAssertTrue(FileManager.default.fileExists(atPath: package.transcriptionURL.path), context)
                XCTAssertTrue(FileManager.default.fileExists(atPath: package.reviewURL.path), context)
            }
        }
    }

    func testStartAcceptanceRechecksManifestAfterProgressBeforeAnyClientCall() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeV5RecordingPackage(root: root, directoryId: "acceptance", sessionId: "acceptance-session")
        let manifestURL = package.manifestURL
        let client = ReconcileThenUploadClient(reconciliation: nil, result: .init(state: .uploaded, serverTruth: .init()))
        let service = DesktopUploadQueueService(queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root, client: client, clock: { Date(timeIntervalSince1970: 100) })
        let cached = try XCTUnwrap(service.scanTrustedSyntheticRecordingFixtures().first)
        // Install pending during the existing asynchronous observer boundary, without throwing.
        let pending = try Self.startAcceptanceManifestData(at: manifestURL, value: "pending")
        _ = try? await service.processTrustedSyntheticDueItems { _ in
            try? pending.write(to: manifestURL, options: .atomic)
        }
        XCTAssertEqual(try Data(contentsOf: manifestURL), pending)
        XCTAssertTrue(client.reconciledItems.isEmpty)
        XCTAssertTrue(client.uploadedItems.isEmpty)
        let persisted = try XCTUnwrap(service.loadItems().first { $0.id == cached.id })
        XCTAssertEqual(persisted.attemptCount, 0)
        XCTAssertEqual(persisted.serverCreationAttempted, false)
        XCTAssertTrue(persisted.retryRecords.isEmpty)
    }

    func testStartAcceptanceRechecksManifestAfterReconcileBeforeUpload() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeV5RecordingPackage(root: root, directoryId: "acceptance", sessionId: "acceptance-session")
        let manifestURL = package.manifestURL
        let pending = try Self.startAcceptanceManifestData(at: manifestURL, value: "pending")
        let client = ReconcileThenUploadClient(reconciliation: nil,
            result: .init(state: .uploaded, serverTruth: .init()), onReconcile: {
                try pending.write(to: manifestURL, options: .atomic)
            })
        let service = DesktopUploadQueueService(queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root, client: client, clock: { Date(timeIntervalSince1970: 100) })
        _ = try service.scanTrustedSyntheticRecordingFixtures()
        _ = try? await service.processTrustedSyntheticDueItems()
        XCTAssertEqual(client.reconciledItems.count, 1)
        XCTAssertEqual(try Data(contentsOf: manifestURL), pending)
        XCTAssertTrue(client.uploadedItems.isEmpty)
    }

    func testStartAcceptanceAcceptedAndLegacyManifestRemainUploadableAfterRestart() async throws {
        for acceptance in [nil, "accepted"] as [String?] {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            let package = try makeV5RecordingPackage(root: root, directoryId: "acceptance", sessionId: "acceptance-session")
            if let acceptance {
                try Self.startAcceptanceManifestData(at: package.manifestURL, value: acceptance)
                    .write(to: package.manifestURL, options: .atomic)
            }
            let queueURL = root.appendingPathComponent("queue.json")
            let client = ReconcileThenUploadClient(reconciliation: nil, result: .init(state: .uploaded, serverTruth: .init()))
            let service = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root,
                client: client, clock: { Date(timeIntervalSince1970: 100) })
            let cached = try XCTUnwrap(service.scanTrustedSyntheticRecordingFixtures().first)
            XCTAssertTrue(cached.isUploadEligible)
            let restarted = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root,
                client: client, clock: { Date(timeIntervalSince1970: 100) })
            _ = try restarted.retry(itemId: cached.id)
            _ = try restarted.scanAndEnqueueCompletedRecordings()
            let result = try await restarted.processTrustedSyntheticDueItems()
            XCTAssertEqual(client.reconciledItems.count, 1)
            XCTAssertEqual(client.uploadedItems.count, 1)
            XCTAssertEqual(result.first?.state, .uploaded)
            XCTAssertEqual(result.first?.attemptCount, 1)
            XCTAssertEqual(result.first?.serverCreationAttempted, true)
        }
    }

    // Raw JSON deliberately compiles against the pre-F277 model, which ignores the new key.
    private static func startAcceptanceManifestData(at url: URL, value: String) throws -> Data {
        var object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
        object["startAcceptance"] = value
        return try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    private static func invalidateStartAcceptanceManifest(at url: URL, reason: String) throws {
        switch reason {
        case "missing": try FileManager.default.removeItem(at: url)
        case "read-error":
            try FileManager.default.removeItem(at: url)
            try FileManager.default.createDirectory(at: url, withIntermediateDirectories: false)
        case "malformed": try Data("{".utf8).write(to: url, options: .atomic)
        default:
            var object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
            switch reason {
            case "session": object["sessionId"] = "other-session"
            case "directory": object["directoryId"] = "other-directory"
            default: object["startAcceptance"] = reason
            }
            try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]).write(to: url, options: .atomic)
        }
    }

    func testScanSkipsAnUnreadableRecordingFolderAndStillQueuesTheOthers() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let good = try makeV5RecordingPackage(root: root, directoryId: "good", sessionId: "good-session")
        let broken = try makeV5RecordingPackage(root: root, directoryId: "broken", sessionId: "broken-session")
        // The folder's manifest names another file, so building its queue item fails.
        var brokenManifest = try LocalRecordingManifestService().read(from: broken.manifestURL)
        brokenManifest.manifestFileName = "missing-manifest.json"
        try LocalRecordingManifestService().write(brokenManifest, to: broken.manifestURL)
        XCTAssertTrue(FileManager.default.fileExists(atPath: good.manifestURL.path))

        let service = DesktopUploadQueueService(queueURL: root.appendingPathComponent("queue.json"), recordingsRootURL: root, client: nil)
        let scanned = try service.scanAndEnqueueCompletedRecordings()

        XCTAssertEqual(scanned.map(\.sessionId), ["good-session"])
    }

    func testShortRecordingCleanupAndRestartLeaveHistoricalPackageAlone() throws {
        for savingState in ["absent", "current"] {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            let package = try makeV5RecordingPackage(root: root, directoryId: "short", sessionId: "short-session")
            let historical = try makeV5RecordingPackage(root: root, directoryId: "historical", sessionId: "old-session")
            let service = DesktopUploadQueueService(queueURL: root.appendingPathComponent("queue.json"), recordingsRootURL: root, client: nil)
            var manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
            if savingState != "absent" {
                let saving = try service.enqueueSaving(manifest: manifest, directoryURL: package.directoryURL)
                XCTAssertEqual(saving.transcriptionAudioPath, package.transcriptionURL.path)
                XCTAssertEqual(saving.reviewAudioPath, package.reviewURL.path)
            }
            manifest.applyShortRecordingPolicy(stopReason: .userRequested)
            XCTAssertEqual(manifest.shortRecordingDiscarded, true)
            try LocalRecordingManifestService().write(manifest, to: package.manifestURL)
            XCTAssertThrowsError(try service.enqueue(manifest: manifest, directoryURL: package.directoryURL))
            let restarted = DesktopUploadQueueService(queueURL: root.appendingPathComponent("queue.json"), recordingsRootURL: root, client: nil)
            XCTAssertEqual(try restarted.scanAndEnqueueCompletedRecordings().map(\.sessionId), ["old-session"])
            XCTAssertFalse(FileManager.default.fileExists(atPath: package.directoryURL.path))
            XCTAssertTrue(FileManager.default.fileExists(atPath: historical.transcriptionURL.path))
            XCTAssertEqual(try restarted.scanAndEnqueueCompletedRecordings().count, 1)
        }
    }

    func testShortRecordingRefusesUncertainQueueOwnershipAndUpload() async throws {
        let mutations: [(inout DesktopUploadQueueItem) -> Void] = [
            { $0.attemptCount = 1 }, { $0.serverCreationAttempted = true },
            { $0.serverCreationAttempted = nil }, { $0.meetingId = "server" },
            { $0.mediaRevisionId = "revision" }, { $0.uploadSessionId = "upload" },
            { $0.serverTruth = ServerTruthFingerprint(meetingId: "server") },
            { $0.sessionId = "other" }, { $0.manifestPath += ".other" },
            { $0.state = .queued; $0.retryMode = .automatic }
        ]
        for mutate in mutations {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            let package = try makeV5RecordingPackage(root: root, directoryId: "short", sessionId: "short-session")
            let queueURL = root.appendingPathComponent("queue.json")
            let client = ReconcileThenUploadClient(reconciliation: nil, result: DesktopUploadResult(state: .uploaded, serverTruth: .init()))
            let service = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: client)
            var manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
            var item = try service.enqueueSaving(manifest: manifest, directoryURL: package.directoryURL)
            mutate(&item)
            try JSONEncoder.uploadQueueTestEncoder.encode(DesktopUploadQueueDocument(updatedAt: Date(), items: [item])).write(to: queueURL)
            manifest.applyShortRecordingPolicy(stopReason: .meetingEnded)
            try LocalRecordingManifestService().write(manifest, to: package.manifestURL)
            let restarted = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: client)
            _ = try restarted.scanAndEnqueueCompletedRecordings()
            _ = try await restarted.processTrustedSyntheticDueItems()
            XCTAssertTrue(client.uploadedItems.isEmpty)
            XCTAssertTrue(client.reconciledItems.isEmpty)
            XCTAssertTrue(FileManager.default.fileExists(atPath: package.transcriptionURL.path))
            XCTAssertEqual(try LocalRecordingManifestService().read(from: package.manifestURL).shortRecordingDiscarded, true)
        }
    }

    func testShortRecordingCleanupRefusesOtherArtifactReferences() throws {
        for withSaving in [false, true] {
            for reference in ["manifest", "parent", "symlink", "derived", "sibling"] {
                let root = temporaryRoot()
                defer { try? FileManager.default.removeItem(at: root) }
                let package = try makeV5RecordingPackage(root: root, directoryId: "short", sessionId: "short-session")
                let queueURL = root.appendingPathComponent("queue.json")
                let service = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: nil)
                var manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
                let own = try service.enqueueSaving(manifest: manifest, directoryURL: package.directoryURL)
                var other = own
                other.id = "other-id"
                other.sessionId = "other-session"
                other.directoryId = "other-directory"
                other.directoryPath = root.appendingPathComponent("other").path
                other.manifestPath = other.directoryPath + "/manifest.json"
                switch reference {
                case "manifest": other.manifestPath = package.manifestURL.path
                case "parent": other.manifestPath = root.path + "/short/../short/manifest.json"
                case "symlink":
                    try FileManager.default.createSymbolicLink(at: root.appendingPathComponent("alias"), withDestinationURL: root)
                    other.manifestPath = root.path + "/alias/short/manifest.json"
                case "derived": other.directoryPath = package.directoryURL.path + "/nested"
                default:
                    other.directoryPath = root.path + "/short2"
                    other.manifestPath = root.path + "/short2/manifest.json"
                }
                let items = (withSaving ? [own] : []) + [other]
                try JSONEncoder.uploadQueueTestEncoder.encode(DesktopUploadQueueDocument(updatedAt: Date(), items: items)).write(to: queueURL)
                manifest.applyShortRecordingPolicy(stopReason: .meetingEnded)
                try LocalRecordingManifestService().write(manifest, to: package.manifestURL)
                let itemsBefore = try JSONDecoder.uploadQueueTestDecoder.decode(DesktopUploadQueueDocument.self, from: Data(contentsOf: queueURL)).items
                let audioBefore = try Data(contentsOf: package.transcriptionURL)
                let markerBefore = try Data(contentsOf: package.manifestURL)
                for _ in 0..<2 {
                    let restarted = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: nil)
                    _ = try restarted.scanAndEnqueueCompletedRecordings()
                    if reference == "sibling" {
                        XCTAssertFalse(FileManager.default.fileExists(atPath: package.directoryURL.path))
                        XCTAssertEqual(try restarted.loadItems().map(\.id), [other.id])
                    } else {
                        XCTAssertEqual(try Data(contentsOf: package.transcriptionURL), audioBefore, reference)
                        XCTAssertEqual(try Data(contentsOf: package.manifestURL), markerBefore, reference)
                        let persisted = try JSONDecoder.uploadQueueTestDecoder.decode(DesktopUploadQueueDocument.self, from: Data(contentsOf: queueURL))
                        XCTAssertEqual(persisted.items, itemsBefore, reference)
                    }
                }
            }
        }
    }

    func testShortRecordingCleanupFailureRetainsMarkerAndRetries() throws {
        let root = temporaryRoot()
        let outside = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root); try? FileManager.default.removeItem(at: outside) }
        try FileManager.default.createDirectory(at: outside, withIntermediateDirectories: true)
        let foreignFile = outside.appendingPathComponent("keep")
        try Data([1, 2, 3]).write(to: foreignFile)
        let package = try makeV5RecordingPackage(root: root, directoryId: "short", sessionId: "short-session")
        let service = DesktopUploadQueueService(queueURL: root.appendingPathComponent("queue.json"), recordingsRootURL: root, client: nil)
        var manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
        _ = try service.enqueueSaving(manifest: manifest, directoryURL: package.directoryURL)
        manifest.applyShortRecordingPolicy(stopReason: .userRequested)
        try LocalRecordingManifestService().write(manifest, to: package.manifestURL)
        let link = package.directoryURL.appendingPathComponent("escape")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: outside)
        XCTAssertTrue(try service.scanAndEnqueueCompletedRecordings().isEmpty)
        XCTAssertTrue(try service.loadItems().isEmpty)
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.manifestURL.path))
        XCTAssertEqual(try Data(contentsOf: foreignFile), Data([1, 2, 3]))
        try FileManager.default.removeItem(at: link)
        // A partial cleanup after a crash is also safe to finish.
        try FileManager.default.removeItem(at: package.reviewURL)
        XCTAssertTrue(try service.scanAndEnqueueCompletedRecordings().isEmpty)
        XCTAssertFalse(FileManager.default.fileExists(atPath: package.directoryURL.path))
        XCTAssertEqual(try Data(contentsOf: foreignFile), Data([1, 2, 3]))
    }

    func testShortRecordingSavingSnapshotCannotStartUpload() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeV5RecordingPackage(root: root, directoryId: "saving", sessionId: "saving-session")
        let queueURL = root.appendingPathComponent("queue.json")
        let client = ReconcileThenUploadClient(reconciliation: nil, result: DesktopUploadResult(state: .uploaded, serverTruth: .init()))
        let service = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: client)
        let manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
        var item = try service.enqueueSaving(manifest: manifest, directoryURL: package.directoryURL)
        item.retryMode = .automatic // Simulate a stale otherwise-uploadable saving snapshot.
        try JSONEncoder.uploadQueueTestEncoder.encode(DesktopUploadQueueDocument(updatedAt: Date(), items: [item])).write(to: queueURL)
        let restarted = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: client)
        _ = try await restarted.processTrustedSyntheticDueItems()
        XCTAssertTrue(client.uploadedItems.isEmpty)
        XCTAssertTrue(client.reconciledItems.isEmpty)
    }

    func testSavingStateRoundTripsAndCannotUpload() throws {
        let data = try JSONEncoder().encode(UploadItemState.saving)
        let decoded = try JSONDecoder().decode(UploadItemState.self, from: data)

        XCTAssertEqual(decoded, .saving)
        XCTAssertEqual(decoded.displayName, "Сохраняется")
        XCTAssertFalse(decoded.isTerminal)
        XCTAssertFalse(decoded.canAutomaticallyRetry)
        XCTAssertLessThan(decoded.sortPriority, UploadItemState.uploading.sortPriority)
    }

    func testSavingItemBecomesReadyWithTheSameIdentity() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let directory = try LocalRecordingStore(rootURL: root).createDirectory(sessionId: "saving-session")
        let manifestService = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 10) })
        let active = manifestService.activeV5Manifest(
            sessionId: "saving-session",
            directoryId: directory.directoryId,
            startedAt: Date(timeIntervalSince1970: 10),
            scopeApproval: captureScope(sourceDisplayName: "Synthetic Meeting"),
            permissions: SystemAudioPermissionSnapshot(
                microphone: .granted,
                systemAudio: .granted,
                evaluatedAt: Date(timeIntervalSince1970: 9)
            )
        )
        try manifestService.write(active, to: directory.manifestURL)
        let queue = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let saving = try queue.enqueueSaving(manifest: active, directoryURL: directory.directoryURL)
        _ = try makeV5RecordingPackage(
            root: root,
            directoryId: directory.directoryId,
            sessionId: active.sessionId
        )
        let final = try manifestService.read(from: directory.manifestURL)
        let queued = try queue.enqueue(manifest: final, directoryURL: directory.directoryURL)

        XCTAssertEqual(saving.state, .saving)
        XCTAssertEqual(queued.state, .queued)
        XCTAssertEqual(queued.id, saving.id)
        XCTAssertEqual(try queue.loadItems().count, 1)
        XCTAssertTrue(queued.artifactProfile.isUploadable)
    }

    func testDamagedItemCannotBeSentAndCanBeDeletedLocally() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let directory = try LocalRecordingStore(rootURL: root).createDirectory(sessionId: "damaged-session")
        let manifestService = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 10) })
        var damaged = manifestService.activeV5Manifest(
            sessionId: "damaged-session",
            directoryId: directory.directoryId,
            startedAt: Date(timeIntervalSince1970: 10),
            scopeApproval: captureScope(sourceDisplayName: "Synthetic Meeting"),
            permissions: SystemAudioPermissionSnapshot(
                microphone: .granted,
                systemAudio: .granted,
                evaluatedAt: Date(timeIntervalSince1970: 9)
            )
        )
        damaged.status = .failed
        damaged.transcriptionReadiness = .failed
        damaged.failureReason = .finalizationFailed
        damaged.captureFailureCode = "recording_recovery_not_possible"
        try manifestService.write(damaged, to: directory.manifestURL)
        let queue = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let blocked = try XCTUnwrap(queue.scanTrustedSyntheticRecordingFixtures(localOnly: true).first)
        let retry = try queue.retry(itemId: blocked.id)
        let deleted = try queue.deleteLocalCopy(itemId: blocked.id)

        XCTAssertEqual(blocked.state, .blocked)
        XCTAssertFalse(blocked.artifactProfile.isUploadable)
        XCTAssertEqual(retry.state, .blocked)
        XCTAssertEqual(deleted.state, .terminalDeleted)
        XCTAssertFalse(FileManager.default.fileExists(atPath: directory.directoryURL.path))
    }

    func testFollowUpReasonsRemainBoundedAcrossRepeatedRetries() {
        var localPurgeReason = "initial"
        var scheduledReason = "initial"
        for _ in 0..<1_000 {
            localPurgeReason = DesktopUploadFollowUpReason.localPurgeAcknowledgementRetry
            scheduledReason = DesktopUploadFollowUpReason.scheduledRetry
        }

        XCTAssertEqual(localPurgeReason, "local_purge_ack_retry")
        XCTAssertEqual(scheduledReason, "scheduled_retry")
        XCTAssertEqual(DesktopUploadFollowUpReason.processing(after: "processing_follow_up"), "processing_follow_up")
    }
    func testBackendRoleMappingUsesTransportVocabulary() {
        XCTAssertEqual(DesktopUploadTransportRole.role(forLocalTrackRole: .mixedMeetingAudio), .media)
        XCTAssertEqual(DesktopUploadTransportRole.role(forLocalTrackRole: .reviewPlayback), .playback)
    }

    func testV5ProfileRequiresExactFinalFilenames() {
        let valid = makeV5ArtifactProfile()
        var renamed = valid
        renamed.trackCompleteness[1].fileName = "unexpected.wav"

        XCTAssertTrue(valid.isV5Package)
        XCTAssertFalse(renamed.isV5Package)
    }

    func testV5PackageQueuesOnlyCanonicalWAVAndRequiredPlaybackM4A() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeV5RecordingPackage(
            root: root,
            directoryId: "v5-package",
            sessionId: "v5-session"
        )
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)

        XCTAssertEqual(item.state, .queued)
        XCTAssertTrue(item.artifactProfile.isV5Package)
        XCTAssertTrue(item.artifactProfile.isUploadable)
        XCTAssertEqual(item.artifactProfile.trackCompleteness.map(\.transportRole), [.manifest, .media, .playback])
        XCTAssertEqual(
            item.artifactProfile.trackCompleteness.map(\.fileName),
            ["manifest.json", "meeting-transcription.wav", "meeting-review.m4a"]
        )
        XCTAssertEqual(
            URL(fileURLWithPath: item.transcriptionAudioPath).resolvingSymlinksInPath(),
            package.transcriptionURL.resolvingSymlinksInPath()
        )
    }

    func testProcessDueItemsPublishesMonotonicIntermediateV5Progress() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeV5RecordingPackage(
            root: root,
            directoryId: "v5-progress-package",
            sessionId: "v5-progress-session"
        )
        let collector = UploadProgressCollector()
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: ProgressPublishingUploadClient(),
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let queued = try XCTUnwrap(service.scanTrustedSyntheticRecordingFixtures().first)
        let finished = try await service.processTrustedSyntheticDueItems { items in
            await collector.append(items)
        }
        let observed = await collector.progressFractions(for: queued.id)

        XCTAssertEqual(try XCTUnwrap(finished.first).state, .uploaded)
        XCTAssertGreaterThanOrEqual(observed.count, 4)
        XCTAssertEqual(try XCTUnwrap(observed.first), 0, accuracy: 0.0001)
        XCTAssertTrue(zip(observed, observed.dropFirst()).allSatisfy { $0 <= $1 })
        XCTAssertTrue(observed.contains { $0 > 0 && $0 < 1 })
        XCTAssertNotEqual(observed[1], 0.5, accuracy: 0.0001)
    }

    func testTerminalUploadStateDoesNotRegressToQueued() {
        let item = makeQueueItem(state: .uploaded, retryMode: .terminal)
        let changed = item.withTransition(to: .queued, now: Date(timeIntervalSince1970: 20))

        XCTAssertEqual(changed.state, .uploaded)
        XCTAssertEqual(changed.retryMode, .terminal)
    }

    func testUploadQueueDisplayCopyIsProductFacing() {
        XCTAssertEqual(UploadItemState.blocked.displayName, "Нужна проверка")
        XCTAssertEqual(UploadRetryMode.manualOnly.displayName, "Ручная проверка")

        let manual = makeQueueItem(state: .blocked, retryMode: .manualOnly)
        let automatic = makeQueueItem(state: .retrying, retryMode: .automatic)

        XCTAssertNil(manual.nextActionLabel)
        XCTAssertNil(automatic.nextActionLabel)
    }

    func testLocalModeMeetingListPrioritizesNewestLocalOnlyRecording() {
        let olderQueued = makeQueueItem(
            id: "older-queued",
            state: .queued,
            retryMode: .automatic,
            createdAt: Date(timeIntervalSince1970: 30),
            updatedAt: Date(timeIntervalSince1970: 100)
        )
        let newestBlocked = makeQueueItem(
            id: "newest-blocked",
            state: .blocked,
            retryMode: .manualOnly,
            createdAt: Date(timeIntervalSince1970: 60),
            updatedAt: Date(timeIntervalSince1970: 100)
        )

        let rows = DesktopMeetingShellLocalQueuePolicy.allRowsForLocalMode([
            olderQueued,
            newestBlocked
        ])

        XCTAssertEqual(rows.first?.id, "newest-blocked")
    }

    func testPendingLocalPurgeDeletesLocalArtifactsBeforeAcknowledgement() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "purge-directory",
            sessionId: "purge-session"
        )
        let meetingId = "72000000-0000-0000-0000-000000000001"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        item.meetingId = meetingId
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: meetingId)
        let client = LocalPurgeOnlyClient(
            tasks: [task],
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: meetingId,
                    serverStatus: "ingested_pending_processing"
                )
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()

        XCTAssertEqual(client.acknowledgements.first?.state, .acknowledged)
        XCTAssertEqual(client.acknowledgements.first?.reasonCode, "local_artifacts_deleted")
        XCTAssertFalse(FileManager.default.fileExists(atPath: package.directoryURL.path))
        let saved = try XCTUnwrap(service.loadItems().first)
        XCTAssertEqual(saved.state, .terminalDeleted)
        XCTAssertEqual(saved.retentionDecision.decision, .terminalDeleted)
        XCTAssertFalse(saved.retentionDecision.localArtifactsRetained)
    }

    func testPartialContinuityRecordingRefusesServerLocalPurgeAndKeepsArtifacts() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "partial-purge-directory",
            sessionId: "partial-purge-session",
            partialContinuity: true
        )
        let meetingId = "72000000-0000-0000-0000-000000000031"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        XCTAssertEqual(item.partialContinuity, true)
        item.meetingId = meetingId
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: meetingId)
        let client = LocalPurgeOnlyClient(
            tasks: [task],
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: meetingId,
                    serverStatus: "ingested_pending_processing"
                )
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()

        XCTAssertEqual(client.acknowledgements.first?.state, .failed)
        // A protected partial recording is a refusal with artifacts still
        // present, so the safe reason is local_purge_failed, not unverified.
        XCTAssertEqual(client.acknowledgements.first?.reasonCode, "local_purge_failed")
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.directoryURL.path))
        let saved = try XCTUnwrap(service.loadItems().first)
        XCTAssertNotEqual(saved.state, .terminalDeleted)
        XCTAssertEqual(saved.partialContinuity, true)
    }

    func testPartialContinuityRecordingPurgesWhenServerMeetingDeleted() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "partial-deleted-directory",
            sessionId: "partial-deleted-session",
            partialContinuity: true
        )
        let meetingId = "72000000-0000-0000-0000-000000000032"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        XCTAssertEqual(item.partialContinuity, true)
        item.meetingId = meetingId
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: meetingId)
        let client = LocalPurgeOnlyClient(
            tasks: [task],
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: meetingId,
                    deletionState: "deleted"
                ),
                conflictState: .serverMeetingDeleted
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()

        XCTAssertEqual(client.acknowledgements.first?.state, .acknowledged)
        XCTAssertEqual(client.acknowledgements.first?.reasonCode, "local_artifacts_deleted")
        XCTAssertFalse(FileManager.default.fileExists(atPath: package.directoryURL.path))
        let saved = try XCTUnwrap(service.loadItems().first)
        XCTAssertEqual(saved.state, .terminalDeleted)
        XCTAssertFalse(saved.retentionDecision.localArtifactsRetained)
    }

    func testScanRefreshKeepsPartialContinuityWhenManifestNoLongerCarriesIt() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "partial-refresh-directory",
            sessionId: "partial-refresh-session",
            partialContinuity: true
        )
        let firstService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let first = try XCTUnwrap(firstService.scanTrustedSyntheticRecordingFixtures().first)
        XCTAssertEqual(first.partialContinuity, true)

        // A later scan of an older/rewritten manifest must not erase the durable
        // partial marker from the queue document.
        let rewritten = try makeManifest(
            directoryId: "partial-refresh-directory",
            sessionId: "partial-refresh-session",
            transcriptionURL: package.transcriptionURL,
            reviewURL: package.reviewURL
        )
        try LocalRecordingManifestService().write(rewritten, to: package.manifestURL)

        let refreshService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 120) }
        )
        let refreshed = try XCTUnwrap(refreshService.scanTrustedSyntheticRecordingFixtures().first)

        XCTAssertEqual(refreshed.id, first.id)
        XCTAssertEqual(refreshed.partialContinuity, true)
    }

    func testLocalPurgeUnknownSyncStateDoesNotDeleteRecordingBuffers() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "unknown-sync-directory",
            sessionId: "unknown-sync-session"
        )
        let meetingId = "72000000-0000-0000-0000-000000000006"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        item.meetingId = meetingId
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: meetingId)
        let client = LocalPurgeOnlyClient(tasks: [task])
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()

        XCTAssertEqual(client.reconciledItems.map(\.id), [item.id])
        XCTAssertEqual(client.acknowledgements.first?.state, .failed)
        XCTAssertEqual(client.acknowledgements.first?.reasonCode, "local_purge_failed")
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.directoryURL.path))
        XCTAssertNotEqual(try XCTUnwrap(service.loadItems().first).state, .terminalDeleted)
    }

    func testLocalPurgeReconciledMeetingMismatchDoesNotDeleteRecordingBuffers() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "meeting-mismatch-directory",
            sessionId: "meeting-mismatch-session"
        )
        let taskMeetingId = "72000000-0000-0000-0000-000000000007"
        let currentMeetingId = "72000000-0000-0000-0000-000000000008"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        item.meetingId = taskMeetingId
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: taskMeetingId)
        let client = LocalPurgeOnlyClient(
            tasks: [task],
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: currentMeetingId,
                    serverStatus: "ingested_pending_processing"
                )
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()

        XCTAssertEqual(client.reconciledItems.map(\.id), [item.id])
        XCTAssertEqual(client.acknowledgements.first?.state, .failed)
        XCTAssertEqual(client.acknowledgements.first?.reasonCode, "local_purge_failed")
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.directoryURL.path))
        let saved = try XCTUnwrap(service.loadItems().first)
        XCTAssertEqual(saved.meetingId, currentMeetingId)
        XCTAssertNotEqual(saved.state, .terminalDeleted)
    }

    func testLocalPurgeReconciliationErrorPreservesAlreadyDeletedTruth() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "already-deleted-directory",
            sessionId: "already-deleted-session"
        )
        let meetingId = "72000000-0000-0000-0000-000000000009"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        item.meetingId = meetingId
        try FileManager.default.removeItem(at: package.directoryURL)
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: meetingId)
        let client = LocalPurgeOnlyClient(
            tasks: [task],
            reconciliationError: DesktopUploadClientError.invalidResponse
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()

        XCTAssertEqual(client.acknowledgements.first?.state, .acknowledged)
        XCTAssertEqual(client.acknowledgements.first?.reasonCode, "local_artifacts_deleted")
        XCTAssertEqual(try XCTUnwrap(service.loadItems().first).state, .terminalDeleted)
    }

    func testLocalPurgeRejectsRetiredExportTaskTypeAtDecodeBoundary() {
        let payload = """
        {
          "task_id": "71000000-0000-0000-0000-000000000001",
          "meeting_id": "72000000-0000-0000-0000-000000000002",
          "task_type": "purge_local_exports",
          "state": "pending",
          "safe_reason": "delete_requested",
          "expires_at": "2026-06-17T00:00:00Z",
          "ack_url": null
        }
        """.data(using: .utf8)!
        XCTAssertThrowsError(try JSONDecoder.uploadQueueTestDecoder.decode(DesktopLocalPurgeTask.self, from: payload))
    }

    func testLocalPurgeRefusesPathsOutsideRecordingRootAndReportsFailedAck() async throws {
        let root = temporaryRoot()
        let outsideRoot = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        defer { try? FileManager.default.removeItem(at: outsideRoot) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "outside-path-directory",
            sessionId: "outside-path-session"
        )
        let outsideDirectory = outsideRoot.appendingPathComponent("outside-recording", isDirectory: true)
        try FileManager.default.createDirectory(at: outsideDirectory, withIntermediateDirectories: true)
        let outsideManifest = outsideDirectory.appendingPathComponent("manifest.json")
        let outsideCanonicalAudio = outsideDirectory.appendingPathComponent("meeting-transcription.wav")
        let outsideReviewAudio = outsideDirectory.appendingPathComponent("meeting-review.m4a")
        try Data(repeating: 3, count: 16).write(to: outsideManifest)
        try Data(repeating: 4, count: 16).write(to: outsideCanonicalAudio)
        try Data(repeating: 5, count: 16).write(to: outsideReviewAudio)
        let meetingId = "72000000-0000-0000-0000-000000000003"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        item.meetingId = meetingId
        item.directoryPath = outsideDirectory.path
        item.manifestPath = outsideManifest.path
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: meetingId)
        let client = LocalPurgeOnlyClient(
            tasks: [task],
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: meetingId,
                    serverStatus: "ingested_pending_processing"
                )
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()

        XCTAssertEqual(client.acknowledgements.first?.state, .failed)
        XCTAssertEqual(client.acknowledgements.first?.reasonCode, "local_purge_failed")
        XCTAssertTrue(FileManager.default.fileExists(atPath: outsideDirectory.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.directoryURL.path))
        XCTAssertNotEqual(try XCTUnwrap(service.loadItems().first).state, .terminalDeleted)
    }

    func testPendingLocalPurgeReconcilesBeforeDeletingLocalArtifacts() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "purge-reconcile-directory",
            sessionId: "purge-reconcile-session"
        )
        let meetingId = "72000000-0000-0000-0000-000000000004"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        item.meetingId = meetingId
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: meetingId)
        let client = LocalPurgeOnlyClient(
            tasks: [task],
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(meetingId: meetingId),
                conflictState: .accessRevoked,
                conflictReason: "access_revoked",
                nextAction: "sign_in_again"
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()

        XCTAssertEqual(client.reconciledItems.map(\.id), [item.id])
        XCTAssertEqual(client.acknowledgements.first?.state, .failed)
        XCTAssertEqual(client.acknowledgements.first?.reasonCode, "local_purge_failed")
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.directoryURL.path))
        let saved = try XCTUnwrap(service.loadItems().first)
        XCTAssertEqual(saved.syncConflictState, .accessRevoked)
        XCTAssertNotEqual(saved.state, .terminalDeleted)
    }

    func testLocalPurgeAckFailureDoesNotFinalizeLocalQueueState() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "ack-failure-directory",
            sessionId: "ack-failure-session"
        )
        let meetingId = "72000000-0000-0000-0000-000000000005"
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        item.meetingId = meetingId
        item.state = .uploaded
        item.retryMode = .terminal
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let task = try makeLocalPurgeTask(meetingId: meetingId)
        let client = LocalPurgeOnlyClient(
            tasks: [task],
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(meetingId: meetingId)
            ),
            acknowledgementError: DesktopUploadClientError.invalidResponse
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 200) }
        )

        do {
            _ = try await service.acknowledgeTrustedSyntheticLocalPurgeTasks()
            XCTFail("acknowledgePendingLocalPurgeTasks should surface server ack failure")
        } catch DesktopUploadClientError.invalidResponse {
        }

        XCTAssertFalse(FileManager.default.fileExists(atPath: package.directoryURL.path))
        let saved = try XCTUnwrap(service.loadItems().first)
        XCTAssertEqual(saved.state, .uploaded)
        XCTAssertEqual(saved.retryMode, .terminal)
        XCTAssertNotEqual(saved.retentionDecision.decision, .terminalDeleted)
    }

    func testScanEnqueuesCompletedRecordingOnce() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(root: root, directoryId: "package-1", sessionId: "session-1")
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let firstScan = try service.scanAndEnqueueCompletedRecordings()
        let secondScan = try service.scanAndEnqueueCompletedRecordings()

        XCTAssertTrue(FileManager.default.fileExists(atPath: package.manifestURL.path))
        XCTAssertEqual(firstScan.count, 1)
        XCTAssertEqual(secondScan.count, 1)
        XCTAssertEqual(secondScan.first?.directoryId, "package-1")
        XCTAssertEqual(secondScan.first?.sessionId, "session-1")
        XCTAssertEqual(secondScan.first?.state, .queued)
        XCTAssertTrue(secondScan.first?.artifactProfile.isUploadable == true)
    }

    func testScanPersistsRecordingMetadataFromManifestStartStopAndScopeTitle() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "package-1", sessionId: "session-1")
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
        let savedDocument = try JSONDecoder.uploadQueueTestDecoder.decode(
            DesktopUploadQueueDocument.self,
            from: Data(contentsOf: queueURL)
        )
        let savedItem = try XCTUnwrap(savedDocument.items.first)
        let displayLabel = localMinuteLabel(Date(timeIntervalSince1970: 10), separator: " ")
        let basenameLabel = localMinuteLabel(Date(timeIntervalSince1970: 10), separator: "_")
            .replacingOccurrences(of: ":", with: "-")

        XCTAssertEqual(item.recordingMetadata?.recordingStartedAt, Date(timeIntervalSince1970: 10))
        XCTAssertEqual(item.recordingMetadata?.recordingStoppedAt, Date(timeIntervalSince1970: 11))
        XCTAssertEqual(item.recordingMetadata?.title, "Display - \(displayLabel)")
        XCTAssertEqual(item.recordingMetadata?.titleSource, .appContext)
        XCTAssertEqual(item.recordingMetadata?.titleConfidence, .high)
        XCTAssertTrue(
            item.recordingMetadata?.safeFileBasename.hasPrefix("\(basenameLabel)_") == true
        )
        XCTAssertTrue(
            RecordingFileNaming.isCanonicalFileStem(item.recordingMetadata?.safeFileBasename ?? "")
        )
        XCTAssertEqual(savedItem.recordingMetadata, item.recordingMetadata)
    }

    func testRefreshPreservesPersistedRecordingMetadataAndStableIdentityWhenScopeChanges() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "package-1",
            sessionId: "session-1",
            scopeApproval: captureScope(sourceDisplayName: "Zoom")
        )
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let first = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
        let selectedEventId = "00000000-0000-0000-0000-000000000060"
        var persisted = first
        persisted.calendarContextEventId = selectedEventId
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: first.updatedAt, items: [persisted]))
            .write(to: queueURL, options: [.atomic])
        let refreshedService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 200) }
        )
        let changedManifest = try makeManifest(
            directoryId: "package-1",
            sessionId: "session-1",
            transcriptionURL: package.transcriptionURL,
            reviewURL: package.reviewURL,
            scopeApproval: captureScope(sourceDisplayName: "Slack")
        )
        try LocalRecordingManifestService().write(changedManifest, to: package.manifestURL)

        let refreshed = try XCTUnwrap(refreshedService.scanAndEnqueueCompletedRecordings().first)

        XCTAssertEqual(refreshed.recordingMetadata, first.recordingMetadata)
        XCTAssertEqual(refreshed.calendarContextEventId, selectedEventId)
        XCTAssertEqual(refreshed.recordingMetadata?.recordingStartedAt, first.recordingMetadata?.recordingStartedAt)
        XCTAssertEqual(refreshed.recordingMetadata?.recordingStoppedAt, first.recordingMetadata?.recordingStoppedAt)
        XCTAssertEqual(refreshed.localMediaRevisionId, first.localMediaRevisionId)
        XCTAssertEqual(
            DesktopUploadClient.idempotencyKey(item: refreshed, scope: "meeting"),
            DesktopUploadClient.idempotencyKey(item: first, scope: "meeting")
        )
    }

    func testEnqueuePersistsCalendarContextEventId() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "calendar-package",
            sessionId: "calendar-session"
        )
        let manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let eventId = "00000000-0000-0000-0000-000000000060"

        let item = try service.enqueue(
            manifest: manifest,
            directoryURL: package.directoryURL,
            reason: "calendar_prompt_recording",
            calendarContextEventId: eventId
        )

        XCTAssertEqual(item.calendarContextEventId, eventId)
        XCTAssertEqual(try service.loadItems().first?.calendarContextEventId, eventId)
    }

    func testEnqueuePersistsOpaqueCalendarAttempt() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "calendar-auto-package",
            sessionId: "calendar-auto-session"
        )
        let manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try service.enqueue(
            manifest: manifest,
            directoryURL: package.directoryURL,
            reason: "calendar_auto_resolved",
            calendarMatchAttemptId: CalendarSettingsFixtures.attemptID
        )
        let saved = try XCTUnwrap(service.loadItems().first)
        let persistedQueue = try String(contentsOf: queueURL, encoding: .utf8)

        XCTAssertEqual(item.calendarMatchAttemptId, CalendarSettingsFixtures.attemptID)
        XCTAssertNil(item.calendarContextEventId)
        XCTAssertEqual(saved.calendarMatchAttemptId, CalendarSettingsFixtures.attemptID)
        XCTAssertFalse(persistedQueue.contains("calendarMatchDecisionIntent"))
    }

    // FR-032: a late resolve cannot mutate the create payload after upload has started.
    func testLateCalendarAttemptCannotChangeStartedUploadIdentity() {
        let queued = makeQueueItem(state: .queued, retryMode: .automatic)
        let uploading = queued.withTransition(
            to: .uploading,
            now: Date(timeIntervalSince1970: 200)
        )
        var alreadyAttempted = queued
        alreadyAttempted.attemptCount = 1

        XCTAssertTrue(DesktopUploadQueueService.canPersistCalendarMatchAttempt(in: queued))
        XCTAssertFalse(DesktopUploadQueueService.canPersistCalendarMatchAttempt(in: uploading))
        XCTAssertFalse(DesktopUploadQueueService.canPersistCalendarMatchAttempt(in: alreadyAttempted))
    }

    func testEnqueuePersistsSelectedEventAndOpaqueAttemptsWithoutChangingCaptureTruth() throws {
        // FR-038/FR-051: server attempts own intent; the queue keeps only IDs needed by upload.
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let selectedPackage = try makeRecordingPackage(
            root: root,
            directoryId: "calendar-selected-package",
            sessionId: "calendar-selected-session"
        )
        let declinedPackage = try makeRecordingPackage(
            root: root,
            directoryId: "calendar-declined-package",
            sessionId: "calendar-declined-session"
        )
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let selectedEventId = "98000000-0000-0000-0000-000000000001"

        _ = try service.enqueue(
            manifest: LocalRecordingManifestService().read(from: selectedPackage.manifestURL),
            directoryURL: selectedPackage.directoryURL,
            reason: "calendar_user_selected",
            calendarContextEventId: selectedEventId,
            calendarMatchAttemptId: "98000000-0000-0000-0000-000000000011"
        )
        _ = try service.enqueue(
            manifest: LocalRecordingManifestService().read(from: declinedPackage.manifestURL),
            directoryURL: declinedPackage.directoryURL,
            reason: "calendar_user_declined",
            calendarMatchAttemptId: "98000000-0000-0000-0000-000000000012"
        )
        let saved = try service.loadItems()
        let selected = try XCTUnwrap(saved.first { $0.directoryId == "calendar-selected-package" })
        let declined = try XCTUnwrap(saved.first { $0.directoryId == "calendar-declined-package" })

        XCTAssertEqual(selected.calendarContextEventId, selectedEventId)
        XCTAssertEqual(selected.calendarMatchAttemptId, "98000000-0000-0000-0000-000000000011")
        XCTAssertNil(declined.calendarContextEventId)
        XCTAssertEqual(declined.calendarMatchAttemptId, "98000000-0000-0000-0000-000000000012")
    }

    func testRefreshAndRetryPreserveOpaqueCalendarAttempt() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "calendar-retry-package",
            sessionId: "calendar-retry-session"
        )
        let manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
        let queueURL = root.appendingPathComponent("queue.json")
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let initial = try initialService.enqueue(
            manifest: manifest,
            directoryURL: package.directoryURL,
            reason: "calendar_auto_resolved",
            calendarMatchAttemptId: CalendarSettingsFixtures.attemptID
        )

        let retried = try initialService.retry(itemId: initial.id)
        let restartedService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 200) }
        )
        let refreshed = try XCTUnwrap(restartedService.scanAndEnqueueCompletedRecordings().first)

        XCTAssertEqual(retried.calendarMatchAttemptId, CalendarSettingsFixtures.attemptID)
        XCTAssertEqual(refreshed.calendarMatchAttemptId, CalendarSettingsFixtures.attemptID)
        XCTAssertEqual(refreshed.attemptCount, initial.attemptCount)
    }

    func testResolveFailureDoesNotFabricateCalendarAttemptDuringEnqueue() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "calendar-failed-package",
            sessionId: "calendar-failed-session"
        )
        let manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try service.enqueue(
            manifest: manifest,
            directoryURL: package.directoryURL,
            reason: "calendar_resolve_failed"
        )

        XCTAssertNil(item.calendarMatchAttemptId)
        XCTAssertNil(try service.loadItems().first?.calendarMatchAttemptId)
    }

    // FR-012, FR-049: recovery discovery is not a retrospective calendar-match trigger.
    func testRecoveryScanDoesNotFabricateCalendarAttemptAndKeepsOrdinaryUploadAvailable() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(
            root: root,
            directoryId: "calendar-recovery-package",
            sessionId: "calendar-recovery-session"
        )
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let recovered = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
        let createPayload = try DesktopUploadClient.createMeetingPayload(for: recovered)

        XCTAssertNil(recovered.calendarMatchAttemptId)
        XCTAssertNil(createPayload.calendar_match_attempt_id)
        XCTAssertEqual(recovered.state, .queued)
        XCTAssertEqual(recovered.retryMode, .automatic)
        XCTAssertTrue(recovered.artifactProfile.isUploadable)
    }

    // FR-012, FR-032: a failed live resolve remains no-context across retry/restart.
    func testFailedResolveRetryAndRecoveryScanPreserveTruthfulAttemptAbsence() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "calendar-failed-retry-package",
            sessionId: "calendar-failed-retry-session"
        )
        let manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let failedResolveItem = try service.enqueue(
            manifest: manifest,
            directoryURL: package.directoryURL,
            reason: "calendar_resolve_failed"
        )
        let retried = try service.retry(itemId: failedResolveItem.id)
        let restartedService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 200) }
        )
        let recovered = try XCTUnwrap(restartedService.scanAndEnqueueCompletedRecordings().first)

        XCTAssertNil(failedResolveItem.calendarMatchAttemptId)
        XCTAssertNil(retried.calendarMatchAttemptId)
        XCTAssertNil(recovered.calendarMatchAttemptId)
        XCTAssertNil(try DesktopUploadClient.createMeetingPayload(for: recovered).calendar_match_attempt_id)
        XCTAssertEqual(recovered.state, .queued)
        XCTAssertEqual(recovered.retryMode, .automatic)
        XCTAssertTrue(recovered.artifactProfile.isUploadable)
    }


    func testMissingFilesConsentAndPermissionsStillBlockUpload() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(
            root: root,
            directoryId: "missing-canonical-package",
            sessionId: "missing-canonical-session",
            includeCanonicalAudio: false
        )
        _ = try makeRecordingPackage(
            root: root,
            directoryId: "permission-denied-package",
            sessionId: "permission-denied-session",
            permissions: SystemAudioPermissionSnapshot(
                microphone: .denied,
                systemAudio: .granted,
                evaluatedAt: Date(timeIntervalSince1970: 9)
            )
        )
        _ = try makeRecordingPackage(
            root: root,
            directoryId: "scope-rejected-package",
            sessionId: "scope-rejected-session",
            scopeApproval: CaptureScopeApproval(
                scopeApprovalId: "scope-rejected",
                scopeKind: .display,
                sourceDisplayName: "Display",
                approvedBy: "system",
                approvedAt: Date(timeIntervalSince1970: 9),
                approvalMode: .userConfirmedSuggestedScope,
                eligibleReason: .manualMeetingScope
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let items = try service.scanAndEnqueueCompletedRecordings()
        let byDirectory = Dictionary(uniqueKeysWithValues: items.map { ($0.directoryId, $0) })

        XCTAssertEqual(byDirectory["missing-canonical-package"]?.state, .blocked)
        XCTAssertEqual(byDirectory["missing-canonical-package"]?.failureReason, "local_artifacts_not_uploadable")
        XCTAssertEqual(byDirectory["permission-denied-package"]?.state, .blocked)
        XCTAssertEqual(byDirectory["permission-denied-package"]?.failureReason, LocalRecordingFailureReason.permissionDenied.rawValue)
        XCTAssertEqual(byDirectory["scope-rejected-package"]?.state, .blocked)
        XCTAssertEqual(byDirectory["scope-rejected-package"]?.failureReason, LocalRecordingFailureReason.scopeUnavailable.rawValue)
    }

    func testRevokedPromptStartStaysLocalAfterRescanEvenWithInitiallyGrantedPermissions() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "revoked-start", sessionId: "synthetic-start",
            status: .failed, failureReason: .permissionDenied)
        let queueURL = root.appendingPathComponent("queue.json")
        for _ in 0..<2 {
            let service = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: nil)
            let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
            XCTAssertEqual(item.state, .blocked)
            XCTAssertFalse(item.artifactProfile.isUploadable)
            XCTAssertNil(item.meetingId)
            XCTAssertEqual(item.attemptCount, 0)
        }
    }

    func testOfflineQueueSurvivesRestartWithoutServerTruth() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(root: root, directoryId: "offline-package-1", sessionId: "offline-session-1")
        let queueURL = root.appendingPathComponent("queue.json")
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let enqueued = try XCTUnwrap(initialService.scanAndEnqueueCompletedRecordings().first)
        let restartedService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 200) }
        )
        let recoveredItems = try restartedService.scanAndEnqueueCompletedRecordings()
        let reloaded = try XCTUnwrap(recoveredItems.first)
        let documentData = try Data(contentsOf: queueURL)
        let document = try JSONDecoder.uploadQueueTestDecoder.decode(DesktopUploadQueueDocument.self, from: documentData)

        XCTAssertEqual(document.schemaVersion, DesktopUploadQueueDocument.schemaVersion)
        XCTAssertEqual(reloaded.id, enqueued.id)
        XCTAssertEqual(reloaded.state, .queued)
        XCTAssertEqual(reloaded.retryMode, .automatic)
        XCTAssertEqual(reloaded.localMediaRevisionId, "offline-package-1--initial")
        XCTAssertNil(reloaded.meetingId)
        XCTAssertNil(reloaded.mediaRevisionId)
        XCTAssertNil(reloaded.serverTruth.meetingId)
        XCTAssertEqual(recoveredItems.count, 1)
        let custody = DesktopUploadCustodyProjection(
            item: reloaded,
            now: Date(timeIntervalSince1970: 200)
        )
        XCTAssertEqual(custody.custodyState, .serverUnknownLocalSaved)
        XCTAssertEqual(custody.retryClass, .automatic)
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.manifestURL.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.transcriptionURL.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.reviewURL.path))
    }

    func testMalformedQueueDocumentIsQuarantinedAsBlockedCustodyTruth() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let queueURL = root.appendingPathComponent("upload-queue.json")
        try Data("{ broken queue".utf8).write(to: queueURL)
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.loadItems().first)
        let quarantineURLs = try FileManager.default.contentsOfDirectory(
            at: root.appendingPathComponent("Quarantine", isDirectory: true),
            includingPropertiesForKeys: nil
        )

        XCTAssertEqual(item.state, .blocked)
        XCTAssertEqual(item.retryMode, .manualOnly)
        XCTAssertEqual(item.syncConflictState, .queueDocumentMalformed)
        XCTAssertEqual(item.failureReason, "queue_document_malformed")
        XCTAssertEqual(item.directoryPath, "metadata-only")
        XCTAssertTrue(item.retentionDecision.localArtifactsRetained)
        XCTAssertEqual(quarantineURLs.count, 1)
        XCTAssertTrue(LocalCustodyFileProtection.isProtected(queueURL))
        XCTAssertTrue(LocalCustodyFileProtection.isProtected(try XCTUnwrap(quarantineURLs.first)))
    }

    func testRetiredQueueSchemaIsQuarantinedAsMalformed() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let retired = Data(#"{"schemaVersion":"desktop-upload-queue.v2","updatedAt":0,"items":[]}"#.utf8)
        try retired.write(to: queueURL)
        let service = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: nil)

        let item = try XCTUnwrap(service.loadItems().first)
        let quarantineURLs = try FileManager.default.contentsOfDirectory(
            at: root.appendingPathComponent("Quarantine", isDirectory: true),
            includingPropertiesForKeys: nil
        )

        XCTAssertEqual(item.syncConflictState, .queueDocumentMalformed)
        XCTAssertEqual(quarantineURLs.count, 1)
        XCTAssertEqual(try Data(contentsOf: try XCTUnwrap(quarantineURLs.first)), retired)
    }

    func testHistoricalRolesInMixedV3QueueDoNotQuarantineV5ItemsOrDeletionOperations() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let v5Package = try makeRecordingPackage(root: root, directoryId: "v5-keep-dir", sessionId: "v5-keep-session")
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let v5Item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)

        let historicalProfile = ArtifactCompletenessProfile(
            schemaVersion: "local-recording-manifest.v3",
            manifestPresent: true,
            manifestSha256: String(repeating: "a", count: 64),
            manifestSizeBytes: 128,
            durationSeconds: 45,
            trackCompleteness: [],
            isUploadable: true
        )
        let historicalItem = DesktopUploadQueueItem(
            id: "hist-item-1",
            sessionId: "hist-session-1",
            directoryId: "hist-dir-1",
            directoryPath: root.appendingPathComponent("hist-dir-1").path,
            manifestPath: root.appendingPathComponent("hist-dir-1/manifest.json").path,
            state: .blocked,
            failureCategory: .schemaIncompatibility,
            failureReason: "unsupported_recording_source",
            retryMode: .manualOnly,
            retentionDeadline: Date(timeIntervalSince1970: 10_000),
            createdAt: Date(timeIntervalSince1970: 50),
            updatedAt: Date(timeIntervalSince1970: 50),
            artifactProfile: historicalProfile,
            retentionDecision: RetentionDecision(
                decision: .manualOnly,
                decidedAt: Date(timeIntervalSince1970: 50),
                reason: "historical",
                localArtifactsRetained: true,
                policyReference: "test"
            )
        )
        let operationID = try XCTUnwrap(UUID(uuidString: "99999999-9999-4999-8999-999999999999"))
        let scope = try RecordingDeletionScope(
            serverOrigin: "https://rec.2brain.pro",
            workspaceID: "22222222-2222-4222-8222-222222222222",
            actorUserID: "11111111-1111-4111-8111-111111111111"
        )
        let operation = try RecordingDeletionOperation(
            id: operationID,
            scope: scope,
            target: .meeting("66666666-6666-4666-8666-666666666666"),
            requestedAt: Date(timeIntervalSince1970: 90)
        )
        let document = DesktopUploadQueueDocument(
            updatedAt: Date(timeIntervalSince1970: 100),
            items: [historicalItem, v5Item],
            deletionOperations: [operation]
        )
        var rawObject = try XCTUnwrap(
            try JSONSerialization.jsonObject(
                with: JSONEncoder.uploadQueueTestEncoder.encode(document)
            ) as? [String: Any]
        )
        var encodedItems = try XCTUnwrap(rawObject["items"] as? [[String: Any]])
        var profile = try XCTUnwrap(encodedItems[0]["artifactProfile"] as? [String: Any])
        profile["trackCompleteness"] = [
            ["transportRole": "microphone", "fileName": "mic.m4a", "present": true, "byteCount": 100],
            ["transportRole": "system", "fileName": "system.m4a", "present": true, "byteCount": 200]
        ]
        encodedItems[0]["artifactProfile"] = profile
        rawObject["items"] = encodedItems
        try JSONSerialization.data(withJSONObject: rawObject).write(to: queueURL, options: [.atomic])

        let reloadedService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 120) }
        )
        let loadedItems = try reloadedService.loadItems()
        let loadedOperations = try reloadedService.loadDeletionOperations(scope: scope)
        XCTAssertEqual(loadedItems.count, 2)
        XCTAssertEqual(loadedItems.first(where: { $0.id == v5Item.id })?.directoryPath, v5Item.directoryPath)
        let loadedHistorical = try XCTUnwrap(loadedItems.first(where: { $0.id == historicalItem.id }))
        XCTAssertTrue(loadedHistorical.hasUnsupportedRecordingSource)
        XCTAssertFalse(loadedHistorical.isUploadEligible)
        XCTAssertEqual(loadedHistorical.artifactProfile.trackCompleteness, [])
        XCTAssertEqual(loadedOperations.map(\.id), [operationID])
        XCTAssertFalse(FileManager.default.fileExists(atPath: root.appendingPathComponent("Quarantine").path))
    }

    func testQueueDocumentUsesCompleteFileProtectionAndUserOnlyPermissions() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "protected-package", sessionId: "protected-session")
        let queueURL = root.appendingPathComponent("upload-queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        _ = try service.scanAndEnqueueCompletedRecordings()

        XCTAssertTrue(LocalCustodyFileProtection.isProtected(queueURL))
    }

    func testScanRefreshesExistingNonTerminalItemWhenLocalArtifactProfileChanges() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "refresh-package-1", sessionId: "refresh-session-1")
        let queueURL = root.appendingPathComponent("queue.json")
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var staleItem = try XCTUnwrap(initialService.scanAndEnqueueCompletedRecordings().first)
        staleItem.state = .blocked
        staleItem.failureCategory = .schemaIncompatibility
        staleItem.failureReason = "local_recording_package_not_uploadable"
        staleItem.retryMode = .manualOnly
        staleItem.nextRetryAt = nil
        staleItem.artifactProfile.isUploadable = false
        let staleDocument = DesktopUploadQueueDocument(
            updatedAt: Date(timeIntervalSince1970: 110),
            items: [staleItem]
        )
        try JSONEncoder.uploadQueueTestEncoder
            .encode(staleDocument)
            .write(to: queueURL, options: [.atomic])
        let refreshService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 120) }
        )

        let refreshed = try XCTUnwrap(refreshService.scanAndEnqueueCompletedRecordings().first)

        XCTAssertEqual(refreshed.id, staleItem.id)
        XCTAssertEqual(refreshed.state, .queued)
        XCTAssertEqual(refreshed.retryMode, .automatic)
        XCTAssertNil(refreshed.failureReason)
        XCTAssertTrue(refreshed.artifactProfile.isUploadable)
        XCTAssertEqual(refreshed.createdAt, staleItem.createdAt)
    }


    func testScanClearsStaleLocalFilesMissingConflictWhenUploadingItemIsUploadableAfterRestart() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "stale-upload-package-1", sessionId: "stale-upload-session-1")
        let queueURL = root.appendingPathComponent("queue.json")
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var staleUploadingItem = try XCTUnwrap(initialService.scanAndEnqueueCompletedRecordings().first)
        staleUploadingItem.state = .uploading
        staleUploadingItem.attemptCount = 4
        staleUploadingItem.retryMode = .automatic
        staleUploadingItem.nextRetryAt = nil
        staleUploadingItem.syncConflictState = .localFilesMissing
        let staleDocument = DesktopUploadQueueDocument(
            updatedAt: Date(timeIntervalSince1970: 110),
            items: [staleUploadingItem]
        )
        try JSONEncoder.uploadQueueTestEncoder
            .encode(staleDocument)
            .write(to: queueURL, options: [.atomic])
        let restartScanService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 120) }
        )

        let refreshed = try XCTUnwrap(restartScanService.scanAndEnqueueCompletedRecordings().first)

        XCTAssertEqual(refreshed.id, staleUploadingItem.id)
        XCTAssertEqual(refreshed.state, .queued)
        XCTAssertEqual(refreshed.retryMode, .automatic)
        XCTAssertEqual(refreshed.nextRetryAt, Date(timeIntervalSince1970: 120))
        XCTAssertEqual(refreshed.syncConflictState, .none)
        XCTAssertNil(refreshed.failureReason)
        XCTAssertTrue(refreshed.artifactProfile.isUploadable)
        XCTAssertEqual(refreshed.attemptCount, 4)
        XCTAssertEqual(refreshed.createdAt, staleUploadingItem.createdAt)
    }

    func testReenqueuePreservesServerRevisionTruth() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(root: root, directoryId: "reenqueue-package-1", sessionId: "reenqueue-session-1")
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
        let linked = item.withTransition(
            to: .retrying,
            now: Date(timeIntervalSince1970: 120),
            serverTruth: ServerTruthFingerprint(
                meetingId: "server-meeting-042",
                mediaRevisionId: "server-media-revision-042",
                uploadSessionId: "server-upload-session-042",
                acceptedBytesByTrack: ["manifest": 32],
                desktopTruthRule: "server_ranges_authoritative"
            )
        )
        let document = DesktopUploadQueueDocument(
            updatedAt: Date(timeIntervalSince1970: 120),
            items: [linked]
        )
        let encoded = try JSONEncoder.uploadQueueTestEncoder.encode(document)
        try encoded.write(to: queueURL, options: [.atomic])
        let manifest = try LocalRecordingManifestService().read(from: package.manifestURL)
        let reenqueueService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 140) }
        )

        let reenqueue = try reenqueueService.enqueue(
            manifest: manifest,
            directoryURL: package.directoryURL,
            reason: "app_restart_scan"
        )

        XCTAssertEqual(reenqueue.meetingId, "server-meeting-042")
        XCTAssertEqual(reenqueue.mediaRevisionId, "server-media-revision-042")
        XCTAssertEqual(reenqueue.uploadSessionId, "server-upload-session-042")
        XCTAssertEqual(reenqueue.localMediaRevisionId, "reenqueue-package-1--initial")
        XCTAssertEqual(reenqueue.syncGeneration, linked.syncGeneration)
        XCTAssertEqual(reenqueue.serverTruth.acceptedBytesByTrack["manifest"], 32)
    }

    func testRefreshOfV5PackagePreservesExistingUploadSession() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "reenqueue-package-m4a", sessionId: "reenqueue-session-m4a")
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
        let linked = item.withTransition(
            to: .retrying,
            now: Date(timeIntervalSince1970: 120),
            serverTruth: ServerTruthFingerprint(
                meetingId: "server-meeting-m4a",
                mediaRevisionId: "server-media-revision-m4a",
                uploadSessionId: "server-upload-session-v5",
                acceptedBytesByTrack: ["manifest": 32],
                expectedTrackRoles: ["media", "playback", "manifest"],
                desktopTruthRule: "server_ranges_authoritative"
            )
        )
        let document = DesktopUploadQueueDocument(
            updatedAt: Date(timeIntervalSince1970: 120),
            items: [linked]
        )
        let encoded = try JSONEncoder.uploadQueueTestEncoder.encode(document)
        try encoded.write(to: queueURL, options: [.atomic])
        let refreshService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 140) }
        )

        let refreshed = try XCTUnwrap(refreshService.scanAndEnqueueCompletedRecordings().first)

        XCTAssertEqual(refreshed.meetingId, "server-meeting-m4a")
        XCTAssertEqual(refreshed.mediaRevisionId, "server-media-revision-m4a")
        XCTAssertEqual(refreshed.uploadSessionId, "server-upload-session-v5")
        XCTAssertEqual(refreshed.serverTruth.uploadSessionId, "server-upload-session-v5")
        XCTAssertEqual(refreshed.serverTruth.acceptedBytesByTrack["manifest"], 32)
        XCTAssertEqual(
            refreshed.serverTruth.expectedTrackRoles,
            ["media", "playback", "manifest"]
        )
        XCTAssertEqual(
            refreshed.artifactProfile.trackCompleteness.map(\.transportRole),
            [.manifest, .media, .playback]
        )
    }

    func testProcessDueItemsReconcilesBeforeUploadAndPersistsServerRanges() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "reconcile-package-1", sessionId: "reconcile-session-1")
        let queueURL = root.appendingPathComponent("queue.json")
        let client = ReconcileThenUploadClient(
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: "server-meeting-us3",
                    mediaRevisionId: "server-media-revision-us3",
                    uploadSessionId: "server-upload-session-us3",
                    acceptedBytesByTrack: ["media": 64],
                    desktopTruthRule: "server_ranges_authoritative"
                )
            ),
            result: DesktopUploadResult(
                state: .uploaded,
                serverTruth: ServerTruthFingerprint(
                    meetingId: "server-meeting-us3",
                    mediaRevisionId: "server-media-revision-us3",
                    uploadSessionId: "server-upload-session-us3",
                    acceptedBytesByTrack: ["media": 128],
                    desktopTruthRule: "server_ranges_authoritative"
                )
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        _ = try service.scanTrustedSyntheticRecordingFixtures()
        _ = try await service.processTrustedSyntheticDueItems()

        let uploadedItem = try XCTUnwrap(client.uploadedItems.first)
        let savedItem = try XCTUnwrap(service.loadItems().first)
        XCTAssertEqual(uploadedItem.meetingId, "server-meeting-us3")
        XCTAssertEqual(uploadedItem.mediaRevisionId, "server-media-revision-us3")
        XCTAssertEqual(uploadedItem.uploadSessionId, "server-upload-session-us3")
        XCTAssertEqual(uploadedItem.serverTruth.acceptedBytesByTrack["media"], 64)
        XCTAssertEqual(savedItem.state, .uploaded)
        XCTAssertEqual(savedItem.serverTruth.acceptedBytesByTrack["media"], 128)
        XCTAssertGreaterThanOrEqual(savedItem.syncGeneration, 2)
    }

    func testProcessDueItemsTreatsServerFinalizedReconciliationAsUploadedWithoutDuplicateUpload() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "finalized-response-loss", sessionId: "finalized-session")
        let queueURL = root.appendingPathComponent("queue.json")
        let client = ReconcileThenUploadClient(
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: "server-meeting-finalized",
                    mediaRevisionId: "server-media-finalized",
                    uploadSessionId: "server-session-finalized",
                    serverStatus: "ingested_pending_processing",
                    processingStatus: "pending_processing",
                    acceptedBytesByTrack: ["media": 128, "playback": 128, "manifest": 64],
                    desktopTruthRule: "server_ranges_authoritative"
                )
            ),
            result: DesktopUploadResult(
                state: .uploaded,
                serverTruth: ServerTruthFingerprint(meetingId: "should-not-upload")
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        _ = try service.scanTrustedSyntheticRecordingFixtures()
        let items = try await service.processTrustedSyntheticDueItems()

        let savedItem = try XCTUnwrap(items.first)
        XCTAssertTrue(client.uploadedItems.isEmpty)
        XCTAssertEqual(savedItem.state, .uploaded)
        XCTAssertEqual(savedItem.retryMode, .terminal)
        XCTAssertEqual(savedItem.meetingId, "server-meeting-finalized")
        XCTAssertEqual(savedItem.mediaRevisionId, "server-media-finalized")
        XCTAssertEqual(savedItem.uploadSessionId, "server-session-finalized")
        XCTAssertEqual(savedItem.retentionDecision.decision, .terminalUploaded)
        XCTAssertTrue(savedItem.retentionDecision.localArtifactsRetained)
    }

    func testProcessDueItemsRefreshesUploadedProcessingStatusWithoutReuploading() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let queueURL = root.appendingPathComponent("queue.json")
        let finalizedAt = Date(timeIntervalSince1970: 100)
        var uploaded = makeQueueItem(
            state: .uploaded,
            retryMode: .terminal,
            serverTruth: ServerTruthFingerprint(
                meetingId: "server-meeting-processed",
                mediaRevisionId: "server-media-processed",
                uploadSessionId: "server-session-processed",
                serverStatus: "ingested_pending_processing",
                processingStatus: "not_submitted",
                acceptedBytesByTrack: ["media": 128, "playback": 128, "manifest": 64],
                finalizedAt: finalizedAt,
                desktopTruthRule: "server_ranges_authoritative"
            ),
            updatedAt: finalizedAt
        )
        uploaded.ownerScope = syntheticRecordingScope
        uploaded.lastReconciledAt = finalizedAt
        uploaded.syncGeneration = 1
        let document = DesktopUploadQueueDocument(updatedAt: finalizedAt, items: [uploaded])
        try JSONEncoder.uploadQueueTestEncoder
            .encode(document)
            .write(to: queueURL, options: [.atomic])
        let client = ReconcileThenUploadClient(
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: "server-meeting-processed",
                    mediaRevisionId: "server-media-processed",
                    uploadSessionId: "server-session-processed",
                    serverStatus: "ingested_pending_processing",
                    processingStatus: "processed",
                    acceptedBytesByTrack: ["media": 128, "playback": 128, "manifest": 64],
                    finalizedAt: finalizedAt,
                    desktopTruthRule: "server_ranges_authoritative"
                )
            ),
            result: DesktopUploadResult(
                state: .uploaded,
                serverTruth: ServerTruthFingerprint(meetingId: "should-not-reupload")
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 130) }
        )

        let items = try await service.processTrustedSyntheticDueItems()

        let savedItem = try XCTUnwrap(items.first)
        XCTAssertTrue(client.uploadedItems.isEmpty)
        XCTAssertEqual(client.reconciledItems.map(\.id), [uploaded.id])
        XCTAssertEqual(savedItem.state, .uploaded)
        XCTAssertEqual(savedItem.retryMode, .terminal)
        XCTAssertEqual(savedItem.serverTruth.processingStatus, "processed")
        XCTAssertEqual(savedItem.syncConflictState, .none)
        XCTAssertEqual(savedItem.failureCategory, .none)
        XCTAssertNil(savedItem.failureReason)
        XCTAssertEqual(savedItem.lastReconciledAt, Date(timeIntervalSince1970: 130))
        XCTAssertEqual(savedItem.syncGeneration, 2)
    }

    func testReconciliationConflictBlocksUploadAndPreservesServerTruth() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "conflict-package-1", sessionId: "conflict-session-1")
        let queueURL = root.appendingPathComponent("queue.json")
        let client = ReconcileThenUploadClient(
            reconciliation: DesktopUploadReconciliation(
                serverTruth: ServerTruthFingerprint(
                    meetingId: "server-meeting-conflict",
                    mediaRevisionId: "server-media-revision-conflict",
                    uploadSessionId: "server-upload-session-conflict",
                    acceptedBytesByTrack: ["media": 64],
                    desktopTruthRule: "server_ranges_authoritative"
                ),
                conflictState: .accessRevoked,
                conflictReason: "access_revoked",
                nextAction: "sign_in_again"
            ),
            result: DesktopUploadResult(
                state: .uploaded,
                serverTruth: ServerTruthFingerprint(meetingId: "should-not-upload")
            )
        )
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: client,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        _ = try service.scanTrustedSyntheticRecordingFixtures()
        _ = try await service.processTrustedSyntheticDueItems()

        let savedItem = try XCTUnwrap(service.loadItems().first)
        XCTAssertTrue(client.uploadedItems.isEmpty)
        XCTAssertEqual(savedItem.state, .blocked)
        XCTAssertEqual(savedItem.retryMode, .manualOnly)
        XCTAssertEqual(savedItem.failureCategory, .serverValidation)
        XCTAssertEqual(savedItem.failureReason, "access_revoked")
        XCTAssertEqual(savedItem.syncConflictState, .accessRevoked)
        XCTAssertEqual(savedItem.meetingId, "server-meeting-conflict")
        XCTAssertEqual(savedItem.mediaRevisionId, "server-media-revision-conflict")
        XCTAssertEqual(savedItem.serverTruth.acceptedBytesByTrack["media"], 64)
        XCTAssertEqual(savedItem.retentionDecision.decision, .manualOnly)
        XCTAssertTrue(savedItem.retentionDecision.localArtifactsRetained)
    }

    func testCustodyServerDeletedKeepsAdminAttentionWithoutLeakingPath() throws {
        let item = makeQueueItem(
            state: .blocked,
            retryMode: .manualOnly,
            failureReason: "/Users/test/private/recordings/package/meeting-transcription.wav Bearer leaked-token",
            syncConflictState: .serverMeetingDeleted,
            updatedAt: Date(timeIntervalSince1970: 20)
        )
        let projection = DesktopUploadCustodyProjection(
            item: item,
            now: Date(timeIntervalSince1970: 900)
        )
        let summary = try XCTUnwrap(DesktopUploadCustodySummary.summary(for: [item], now: Date(timeIntervalSince1970: 900)))

        XCTAssertEqual(projection.owner, .workspaceAdmin)
        XCTAssertEqual(projection.normalUserAction, .none)
        XCTAssertTrue(projection.requiresUserAttention)
        XCTAssertEqual(projection.metadataSafety, .metadataOnly)
        XCTAssertFalse(summary.detail.contains("/Users/test"))
        XCTAssertFalse(summary.detail.contains("Bearer"))
        XCTAssertFalse(summary.accessibilityLabel.contains("/Users/test"))
        XCTAssertFalse(summary.accessibilityLabel.contains("Bearer"))
    }

    func testRetentionExpiryMarksRecoverableConflictWithoutDeletingArtifacts() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "package-retention-conflict", sessionId: "session-retention-conflict")
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            policy: LocalBufferPolicy(
                maxBytesPerDevice: 2_000_000_000,
                warningFraction: 0.75,
                criticalFraction: 0.9,
                minimumDiskReserveBytes: 20 * 1024 * 1024,
                retentionDays: 1
            ),
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let item = try XCTUnwrap(service.scanTrustedSyntheticRecordingFixtures().first)
        _ = try service.stopRetry(itemId: item.id)
        _ = try service.retry(itemId: item.id)
        let expiredService = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            policy: LocalBufferPolicy(
                maxBytesPerDevice: 2_000_000_000,
                warningFraction: 0.75,
                criticalFraction: 0.9,
                minimumDiskReserveBytes: 20 * 1024 * 1024,
                retentionDays: 1
            ),
            client: nil,
            clock: { Date(timeIntervalSince1970: 200_000) }
        )

        let expired = try XCTUnwrap(expiredService.applyRetentionExpiry().first)

        XCTAssertEqual(expired.state, .blocked)
        XCTAssertEqual(expired.retryMode, .manualOnly)
        XCTAssertEqual(expired.syncConflictState, .retentionExpired)
        XCTAssertTrue(expired.retentionDecision.localArtifactsRetained)
        XCTAssertTrue(FileManager.default.fileExists(atPath: expired.transcriptionAudioPath))
        XCTAssertTrue(FileManager.default.fileExists(atPath: expired.reviewAudioPath))
    }

    func testMuteTruthMetadataDoesNotChangeUploadCompletenessDecision() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(
            root: root,
            directoryId: "package-mute-truth",
            sessionId: "session-mute-truth",
            includeMuteTruth: true
        )
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)

        XCTAssertEqual(item.state, .queued)
        XCTAssertTrue(item.artifactProfile.isUploadable)
        XCTAssertEqual(item.artifactProfile.trackCompleteness.map(\.transportRole), [.manifest, .media, .playback])
    }

    func testMicrophoneSampleGraphMetadataDoesNotChangeUploadCompletenessDecision() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(
            root: root,
            directoryId: "package-mic-graph",
            sessionId: "session-mic-graph",
            includeMicrophoneGraphMetadata: true
        )
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)

        XCTAssertEqual(item.state, .queued)
        XCTAssertTrue(item.artifactProfile.isUploadable)
        XCTAssertEqual(item.artifactProfile.trackCompleteness.map(\.transportRole), [.manifest, .media, .playback])
        XCTAssertGreaterThan(item.artifactProfile.trackCompleteness[1].byteCount, 0)
        XCTAssertGreaterThan(item.artifactProfile.trackCompleteness[2].byteCount, 0)
        XCTAssertGreaterThan(item.artifactProfile.manifestSizeBytes, 128)
    }

    func testMicrophoneSampleGraphMetadataDoesNotChangeUploadFileDescriptors() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(
            root: root,
            directoryId: "package-mic-graph-descriptors",
            sessionId: "session-mic-graph-descriptors",
            includeMicrophoneGraphMetadata: true
        )
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)

        let descriptors = DesktopUploadClient.uploadFileDescriptors(for: item)

        XCTAssertEqual(descriptors.map(\.transportRole), [.manifest, .media, .playback])
        XCTAssertEqual(
            descriptors.map { $0.url.lastPathComponent },
            ["manifest.json", "meeting-transcription.wav", "meeting-review.m4a"]
        )
    }

    func testV5PackageIncludesRequiredReviewPlaybackDescriptor() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(
            root: root,
            directoryId: "package-review-m4a",
            sessionId: "session-review-m4a"
        )
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)

        let descriptors = DesktopUploadClient.uploadFileDescriptors(for: item)

        XCTAssertTrue(item.artifactProfile.isUploadable)
        XCTAssertEqual(item.artifactProfile.trackCompleteness.map(\.transportRole), [.manifest, .media, .playback])
        XCTAssertEqual(descriptors.map(\.transportRole), [.manifest, .media, .playback])
        XCTAssertEqual(descriptors.last?.url.lastPathComponent, "meeting-review.m4a")
        XCTAssertEqual(descriptors.last?.codec, "m4a-aac-lc")
        XCTAssertEqual(descriptors.last?.sampleRateHz, 48_000)
    }

    func testInvalidReviewM4ABlocksV5Package() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "package-invalid-review-m4a",
            sessionId: "session-invalid-review-m4a"
        )
        try Data(repeating: 4, count: 256).write(to: package.directoryURL.appendingPathComponent("meeting-review.m4a"))
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
        let descriptors = DesktopUploadClient.uploadFileDescriptors(for: item)

        XCTAssertFalse(item.artifactProfile.isUploadable)
        XCTAssertEqual(item.state, .blocked)
        XCTAssertEqual(item.artifactProfile.trackCompleteness.map(\.transportRole), [.manifest, .media, .playback])
        XCTAssertTrue(descriptors.isEmpty)
    }

    func testWAVAtReviewPathBlocksV5Package() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "package-renamed-wav-review-m4a",
            sessionId: "session-renamed-wav-review-m4a"
        )
        try writeTestReviewWAV(to: package.directoryURL.appendingPathComponent("meeting-review.m4a"))
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
        let descriptors = DesktopUploadClient.uploadFileDescriptors(for: item)

        XCTAssertFalse(item.artifactProfile.isUploadable)
        XCTAssertEqual(item.state, .blocked)
        XCTAssertEqual(item.artifactProfile.trackCompleteness.map(\.transportRole), [.manifest, .media, .playback])
        XCTAssertTrue(descriptors.isEmpty)
    }

    func testIncompletePackageBecomesBlockedAndManualOnly() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "package-2", sessionId: "session-2", includeCanonicalAudio: false)
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let items = try service.scanAndEnqueueCompletedRecordings()

        XCTAssertEqual(items.first?.state, .blocked)
        XCTAssertEqual(items.first?.retryMode, .manualOnly)
        XCTAssertEqual(items.first?.failureCategory, .localResource)
    }

    func testV5CaptureFailureUsesExactLocalReasonAndSavedAudioDuration() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeV5RecordingPackage(
            root: root,
            directoryId: "capture-failed-package",
            sessionId: "capture-failed-session"
        )
        let manifestService = LocalRecordingManifestService()
        var manifest = try manifestService.read(from: package.manifestURL)
        manifest.stoppedAt = manifest.startedAt.addingTimeInterval(40)
        manifest.status = .failed
        manifest.failureReason = .captureFailed
        manifest.captureFailureCode = "aec_capture_failed"
        try manifestService.write(manifest, to: package.manifestURL)
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.scanTrustedSyntheticRecordingFixtures().first)

        XCTAssertEqual(item.state, .blocked)
        XCTAssertEqual(item.failureCategory, .localResource)
        XCTAssertEqual(item.failureReason, "aec_capture_failed")
        XCTAssertLessThan(item.artifactProfile.durationSeconds, 40)
        XCTAssertEqual(
            try service.localReviewAudioURL(itemId: item.id).standardizedFileURL.resolvingSymlinksInPath(),
            package.reviewURL.standardizedFileURL.resolvingSymlinksInPath()
        )
        XCTAssertTrue(
            DesktopUploadQueueService.canProjectLocalAudioSave(
                item: item,
                recordingsRootURL: root
            )
        )
        XCTAssertFalse(
            SystemAudioStatusLabels.captureFailureDetail(
                failureCode: "aec_capture_failed",
                hasPlayableFragment: (try? service.localReviewAudioURL(itemId: item.id)) != nil
            ).isEmpty
        )

        var staleItem = item
        staleItem.failureCategory = .schemaIncompatibility
        staleItem.failureReason = "local_recording_package_not_uploadable"
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: staleItem.updatedAt, items: [staleItem]))
            .write(to: root.appendingPathComponent("queue.json"), options: [.atomic])
        let refreshedService = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 101) }
        )

        let refreshed = try XCTUnwrap(refreshedService.scanTrustedSyntheticRecordingFixtures().first)
        XCTAssertEqual(refreshed.state, .blocked)
        XCTAssertEqual(refreshed.failureCategory, .localResource)
        XCTAssertEqual(refreshed.failureReason, "aec_capture_failed")
    }

    func testV5CaptureFailureWithoutSavedAudioPreservesZeroDuration() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeV5RecordingPackage(
            root: root,
            directoryId: "capture-failed-without-audio",
            sessionId: "capture-failed-without-audio-session"
        )
        try FileManager.default.removeItem(at: package.transcriptionURL)
        try FileManager.default.removeItem(at: package.reviewURL)
        let manifestService = LocalRecordingManifestService()
        var manifest = try manifestService.read(from: package.manifestURL)
        manifest.stoppedAt = manifest.startedAt.addingTimeInterval(40)
        manifest.status = .failed
        manifest.failureReason = .captureFailed
        manifest.captureFailureCode = "aec_capture_failed"
        try manifestService.write(manifest, to: package.manifestURL)
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )

        let item = try XCTUnwrap(service.scanAndEnqueueCompletedRecordings().first)
        let row = try XCTUnwrap(
            EmbeddedCabinetLocalRecordingRow.rows(
                for: [item],
                recordingsRootURL: root
            ).first
        )

        XCTAssertEqual(item.artifactProfile.durationSeconds, 0)
        XCTAssertEqual(row.durationSeconds, 0)
        XCTAssertFalse(row.canSave)
        XCTAssertFalse(row.showsPartialDuration)
        XCTAssertThrowsError(try service.localReviewAudioURL(itemId: item.id))
        XCTAssertFalse(LocalRecordingPresentation.from(.failed).detail?.contains("Откройте запись") == true)
        XCTAssertFalse(
            SystemAudioStatusLabels.captureFailureDetail(
                failureCode: "aec_capture_failed",
                hasPlayableFragment: (try? service.localReviewAudioURL(itemId: item.id)) != nil
            ).isEmpty
        )
    }

    func testPostCaptureLocalFileLossIsNotProjectedAsPartialCapture() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeV5RecordingPackage(
            root: root,
            directoryId: "post-capture-file-loss",
            sessionId: "post-capture-file-loss-session"
        )
        let queueURL = root.appendingPathComponent("queue.json")
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        _ = try service.scanAndEnqueueCompletedRecordings()
        try FileManager.default.removeItem(at: package.transcriptionURL)

        let refreshed = try DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 101) }
        ).scanAndEnqueueCompletedRecordings()
        let item = try XCTUnwrap(refreshed.first)
        let row = try XCTUnwrap(
            EmbeddedCabinetLocalRecordingRow.rows(
                for: [item],
                recordingsRootURL: root
            ).first
        )

        XCTAssertEqual(item.failureCategory, .localResource)
        XCTAssertNil(item.captureFailureCode)
        XCTAssertEqual(row.status, "Не удалось отправить")
        XCTAssertFalse(row.showsPartialDuration)
    }

    func testDeleteLocalCopyRechecksCurrentStateAfterRetryWasAccepted() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeRecordingPackage(
            root: root,
            directoryId: "delete-race-package",
            sessionId: "delete-race-session"
        )
        let queueURL = root.appendingPathComponent("queue.json")
        let initialService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
        item.state = .queued
        item.failureCategory = .none
        item.failureReason = nil
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])

        let refreshedService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil,
            clock: { Date(timeIntervalSince1970: 101) }
        )

        XCTAssertFalse(
            DesktopUploadQueueService.canDeleteLocalCopy(
                item: item,
                recordingsRootURL: root
            )
        )
        XCTAssertThrowsError(try refreshedService.deleteLocalCopy(itemId: item.id)) { error in
            XCTAssertEqual(
                String(describing: error),
                "local_deletion_unavailable:\(item.id)"
            )
        }
        XCTAssertTrue(FileManager.default.fileExists(atPath: package.directoryURL.path))
        XCTAssertEqual(try refreshedService.loadItems().first?.state, .queued)
    }

    func testLocalPlaybackRejectsMissingTrackAndPathOutsideRecordingRoot() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let outsideRoot = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: outsideRoot) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: outsideRoot, withIntermediateDirectories: true)
        try Data([0]).write(to: outsideRoot.appendingPathComponent("meeting-review.m4a"))
        let queueURL = root.appendingPathComponent("queue.json")
        var item = makeQueueItem(id: "unsafe-playback", state: .blocked, retryMode: .manualOnly)
        item.directoryPath = outsideRoot.path
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let service = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil
        )

        XCTAssertThrowsError(try service.localReviewAudioURL(itemId: item.id))

        item.directoryPath = root.appendingPathComponent("missing-track", isDirectory: true).path
        item.artifactProfile.trackCompleteness.removeAll { $0.transportRole == .playback }
        try FileManager.default.createDirectory(atPath: item.directoryPath, withIntermediateDirectories: true)
        try Data([0]).write(to: URL(fileURLWithPath: item.reviewAudioPath))
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])
        let missingTrackService = DesktopUploadQueueService(
            queueURL: queueURL,
            recordingsRootURL: root,
            client: nil
        )

        XCTAssertThrowsError(try missingTrackService.localReviewAudioURL(itemId: item.id))

        let unreadablePackage = try makeV5RecordingPackage(
            root: root,
            directoryId: "unreadable-playback",
            sessionId: "unreadable-playback-session"
        )
        let unreadableService = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("unreadable-queue.json"),
            recordingsRootURL: root,
            client: nil
        )
        let unreadableItem = try XCTUnwrap(unreadableService.scanTrustedSyntheticRecordingFixtures().first)
        try FileManager.default.setAttributes(
            [.posixPermissions: 0],
            ofItemAtPath: unreadablePackage.reviewURL.path
        )

        XCTAssertEqual(
            EmbeddedCabinetLocalRecordingRow.rows(
                for: [unreadableItem],
                recordingsRootURL: unreadableService.recordingsRootURL
            ).first?.canSave,
            false
        )
        XCTAssertThrowsError(try unreadableService.localReviewAudioURL(itemId: unreadableItem.id))
    }

    func testRetentionExpiryMovesRetryingItemToManualOnlyWithoutDeletingArtifacts() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeRecordingPackage(root: root, directoryId: "package-3", sessionId: "session-3")
        let service = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            policy: LocalBufferPolicy(
                maxBytesPerDevice: 2_000_000_000,
                warningFraction: 0.75,
                criticalFraction: 0.9,
                minimumDiskReserveBytes: 20 * 1024 * 1024,
                retentionDays: 1
            ),
            client: nil,
            clock: { Date(timeIntervalSince1970: 100) }
        )
        let item = try service.scanTrustedSyntheticRecordingFixtures().first!
        _ = try service.stopRetry(itemId: item.id)
        _ = try service.retry(itemId: item.id)
        let expiredService = DesktopUploadQueueService(
            queueURL: root.appendingPathComponent("queue.json"),
            recordingsRootURL: root,
            policy: LocalBufferPolicy(
                maxBytesPerDevice: 2_000_000_000,
                warningFraction: 0.75,
                criticalFraction: 0.9,
                minimumDiskReserveBytes: 20 * 1024 * 1024,
                retentionDays: 1
            ),
            client: nil,
            clock: { Date(timeIntervalSince1970: 200_000) }
        )

        let expired = try expiredService.applyRetentionExpiry()

        XCTAssertEqual(expired.first?.state, .blocked)
        XCTAssertEqual(expired.first?.retryMode, .manualOnly)
        XCTAssertEqual(expired.first?.retentionDecision.localArtifactsRetained, true)
        XCTAssertEqual(expired.first?.failureReason, "automatic_retry_window_expired")
    }

    func testUploadedProcessingFollowUpStopsAfterProcessedStatus() {
        let active = makeQueueItem(
            state: .uploaded,
            retryMode: .terminal,
            serverTruth: ServerTruthFingerprint(
                meetingId: "meeting-active",
                processingStatus: "workflow_started",
                finalizedAt: Date(timeIntervalSince1970: 100)
            ),
            updatedAt: Date(timeIntervalSince1970: 100)
        )
        let processed = makeQueueItem(
            state: .uploaded,
            retryMode: .terminal,
            serverTruth: ServerTruthFingerprint(
                meetingId: "meeting-processed",
                processingStatus: "processed",
                finalizedAt: Date(timeIntervalSince1970: 100)
            ),
            updatedAt: Date(timeIntervalSince1970: 100)
        )

        XCTAssertTrue(DesktopUploadQueueService.needsProcessingFollowUp(
            active,
            now: Date(timeIntervalSince1970: 130)
        ))
        XCTAssertFalse(DesktopUploadQueueService.needsProcessingFollowUp(
            processed,
            now: Date(timeIntervalSince1970: 130)
        ))
        for status in ["queued", "generating", "blocked_dependency"] {
            var pending = processed
            pending.serverTruth.summaryStatus = status
            XCTAssertTrue(DesktopUploadQueueService.needsProcessingFollowUp(
                pending, now: Date(timeIntervalSince1970: 100_000)
            ))
            pending.serverTruth.accessState = "revoked"
            XCTAssertFalse(DesktopUploadQueueService.needsProcessingFollowUp(pending))
            pending.serverTruth.accessState = "owner"
            pending.serverTruth.deletionState = "complete"
            XCTAssertFalse(DesktopUploadQueueService.needsProcessingFollowUp(pending))
            pending.serverTruth.deletionState = "none"
            pending.serverTruth.summaryStatus = "available"
            XCTAssertFalse(DesktopUploadQueueService.needsProcessingFollowUp(pending))
        }
    }

    func testNextScheduledRetryDateSelectsEarliestFutureAutomaticRetry() {
        let now = Date(timeIntervalSince1970: 100)
        var dueNow = makeQueueItem(id: "due-now", state: .queued, retryMode: .automatic)
        dueNow.nextRetryAt = now
        var later = makeQueueItem(id: "later", state: .retrying, retryMode: .automatic)
        later.nextRetryAt = Date(timeIntervalSince1970: 160)
        var sooner = makeQueueItem(id: "sooner", state: .retrying, retryMode: .automatic)
        sooner.nextRetryAt = Date(timeIntervalSince1970: 130)
        var manual = makeQueueItem(id: "manual", state: .blocked, retryMode: .manualOnly)
        manual.nextRetryAt = Date(timeIntervalSince1970: 120)

        let next = DesktopUploadQueueService.nextScheduledRetryDate(
            for: [dueNow, later, sooner, manual],
            now: now
        )

        XCTAssertEqual(next, Date(timeIntervalSince1970: 130))
    }

    func testSalvagedManualRetrySurvivesRescanAndUploads() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeSalvagedRecordingPackage(
            root: root,
            directoryId: "salvaged-manual-retry",
            sessionId: "salvaged-manual-retry-session"
        )
        let queueURL = root.appendingPathComponent("queue.json")
        let client = ReconcileThenUploadClient(
            reconciliation: nil,
            result: DesktopUploadResult(state: .uploaded, serverTruth: .init())
        )
        let makeService = { (now: Date) -> DesktopUploadQueueService in
            let service = DesktopUploadQueueService(
                queueURL: queueURL,
                recordingsRootURL: root,
                client: client,
                clock: { now }
            )
            service.setDeletionScope(syntheticRecordingScope)
            return service
        }

        let discovered = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 100)).scanTrustedSyntheticRecordingFixtures().first)
        XCTAssertEqual(discovered.state, .degraded)
        XCTAssertEqual(discovered.retryMode, .manualOnly)
        XCTAssertTrue(discovered.isUploadEligible)
        XCTAssertEqual(
            EmbeddedCabinetLocalRecordingRow.rows(for: [discovered], recordingsRootURL: root).first?.canSend,
            true
        )

        let idleRescan = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 101)).scanAndEnqueueCompletedRecordings().first)
        XCTAssertEqual(idleRescan.state, .degraded)
        XCTAssertEqual(idleRescan.retryMode, .manualOnly)
        XCTAssertEqual(idleRescan.updatedAt, discovered.updatedAt)

        let retried = try makeService(Date(timeIntervalSince1970: 102)).retry(itemId: discovered.id)
        XCTAssertEqual(retried.state, .queued)
        XCTAssertEqual(retried.retryMode, .automatic)
        XCTAssertEqual(retried.nextRetryAt, Date(timeIntervalSince1970: 102))
        XCTAssertEqual(retried.retentionDecision.reason, "manual_retry_requested")

        let retryService = makeService(Date(timeIntervalSince1970: 103))
        let refreshedAfterRetry = try XCTUnwrap(retryService.scanAndEnqueueCompletedRecordings().first)
        XCTAssertEqual(refreshedAfterRetry.state, .queued)
        XCTAssertEqual(refreshedAfterRetry.retryMode, .automatic)
        XCTAssertEqual(refreshedAfterRetry.nextRetryAt, Date(timeIntervalSince1970: 102))
        XCTAssertEqual(refreshedAfterRetry.retentionDecision.reason, "manual_retry_requested")
        XCTAssertEqual(refreshedAfterRetry.updatedAt, retried.updatedAt)

        _ = try retryService.applyRetentionExpiry()
        let uploaded = try await retryService.processTrustedSyntheticDueItems()
        XCTAssertEqual(client.uploadedItems.count, 1)
        XCTAssertEqual(uploaded.first?.id, discovered.id)
        XCTAssertEqual(uploaded.first?.state, .uploaded)
    }

    func testManualRetryExtendsExpiredRetentionWindowForSalvagedRecording() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeSalvagedRecordingPackage(
            root: root,
            directoryId: "salvaged-expired-window",
            sessionId: "salvaged-expired-window-session"
        )
        let queueURL = root.appendingPathComponent("queue.json")
        let client = ReconcileThenUploadClient(
            reconciliation: nil,
            result: DesktopUploadResult(state: .uploaded, serverTruth: .init())
        )
        let policy = LocalBufferPolicy(
            maxBytesPerDevice: 2_000_000_000,
            warningFraction: 0.75,
            criticalFraction: 0.9,
            minimumDiskReserveBytes: 20 * 1024 * 1024,
            retentionDays: 1
        )
        let makeService = { (now: Date) -> DesktopUploadQueueService in
            let service = DesktopUploadQueueService(
                queueURL: queueURL,
                recordingsRootURL: root,
                policy: policy,
                client: client,
                clock: { now }
            )
            service.setDeletionScope(syntheticRecordingScope)
            return service
        }

        let discovered = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 100)).scanTrustedSyntheticRecordingFixtures().first)
        XCTAssertEqual(discovered.state, .degraded)

        let expiredNow = Date(timeIntervalSince1970: 200_000)
        let retryService = makeService(expiredNow)
        let retried = try retryService.retry(itemId: discovered.id)
        XCTAssertEqual(retried.state, .queued)
        XCTAssertEqual(retried.retryMode, .automatic)
        XCTAssertGreaterThan(retried.retentionDeadline, expiredNow)

        let rescanned = try XCTUnwrap(retryService.scanAndEnqueueCompletedRecordings().first)
        XCTAssertEqual(rescanned.state, .queued)
        XCTAssertEqual(rescanned.retryMode, .automatic)
        XCTAssertGreaterThan(rescanned.retentionDeadline, expiredNow)

        let afterExpiryCheck = try XCTUnwrap(retryService.applyRetentionExpiry().first)
        XCTAssertEqual(afterExpiryCheck.state, .queued)
        XCTAssertEqual(afterExpiryCheck.retryMode, .automatic)
        XCTAssertEqual(afterExpiryCheck.syncConflictState, .none)

        let uploaded = try await retryService.processTrustedSyntheticDueItems()
        XCTAssertEqual(client.uploadedItems.count, 1)
        XCTAssertEqual(uploaded.first?.state, .uploaded)
    }

    func testRescanPreservesRetryingBackoffAndCancelledBlockedState() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeV5RecordingPackage(
            root: root,
            directoryId: "rescan-preserve-state",
            sessionId: "rescan-preserve-state-session"
        )
        let queueURL = root.appendingPathComponent("queue.json")
        let makeService = { (now: Date) -> DesktopUploadQueueService in
            let service = DesktopUploadQueueService(
                queueURL: queueURL,
                recordingsRootURL: root,
                client: nil,
                clock: { now }
            )
            service.setDeletionScope(syntheticRecordingScope)
            return service
        }

        var item = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 100)).scanTrustedSyntheticRecordingFixtures().first)
        item.state = .retrying
        item.failureCategory = .network
        item.failureReason = "network_timeout"
        item.retryMode = .automatic
        item.nextRetryAt = Date(timeIntervalSince1970: 160)
        item.updatedAt = Date(timeIntervalSince1970: 110)
        try JSONEncoder.uploadQueueTestEncoder
            .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
            .write(to: queueURL, options: [.atomic])

        let rescanService = makeService(Date(timeIntervalSince1970: 120))
        let rescannedRetrying = try XCTUnwrap(rescanService.scanAndEnqueueCompletedRecordings().first)
        XCTAssertEqual(rescannedRetrying.state, .retrying)
        XCTAssertEqual(rescannedRetrying.failureCategory, .network)
        XCTAssertEqual(rescannedRetrying.failureReason, "network_timeout")
        XCTAssertEqual(rescannedRetrying.retryMode, .automatic)
        XCTAssertEqual(rescannedRetrying.nextRetryAt, Date(timeIntervalSince1970: 160))
        XCTAssertEqual(rescannedRetrying.updatedAt, Date(timeIntervalSince1970: 110))

        _ = try rescanService.stopRetry(itemId: item.id)
        let rescannedCancelled = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 130)).scanAndEnqueueCompletedRecordings().first)
        XCTAssertEqual(rescannedCancelled.state, .blocked)
        XCTAssertEqual(rescannedCancelled.failureCategory, .cancelled)
        XCTAssertEqual(rescannedCancelled.failureReason, "automatic_retry_stopped_by_user")
        XCTAssertEqual(rescannedCancelled.retryMode, .manualOnly)
    }

    func testManualRetryExtendsNearlyExpiredRetentionWindowForSalvagedRecording() throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        _ = try makeSalvagedRecordingPackage(
            root: root,
            directoryId: "salvaged-near-expiry",
            sessionId: "salvaged-near-expiry-session"
        )
        let queueURL = root.appendingPathComponent("queue.json")
        let policy = LocalBufferPolicy(
            maxBytesPerDevice: 2_000_000_000,
            warningFraction: 0.75,
            criticalFraction: 0.9,
            minimumDiskReserveBytes: 20 * 1024 * 1024,
            retentionDays: 1
        )
        let makeService = { (now: Date) -> DesktopUploadQueueService in
            let service = DesktopUploadQueueService(
                queueURL: queueURL,
                recordingsRootURL: root,
                policy: policy,
                client: nil,
                clock: { now }
            )
            service.setDeletionScope(syntheticRecordingScope)
            return service
        }

        let discovered = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 100)).scanTrustedSyntheticRecordingFixtures().first)
        // 100 seconds before retentionDeadline (< 1 hour grace threshold)
        let nearExpiryNow = discovered.retentionDeadline.addingTimeInterval(-100)
        let retried = try makeService(nearExpiryNow).retry(itemId: discovered.id)

        XCTAssertEqual(retried.state, .queued)
        XCTAssertEqual(retried.retryMode, .automatic)
        XCTAssertGreaterThanOrEqual(
            retried.retentionDeadline.timeIntervalSince(nearExpiryNow),
            TimeInterval(policy.retentionDays) * 86_400
        )
    }

    func testBlockedFailedPackageSalvagedThenManualRetryUploads() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let package = try makeV5RecordingPackage(
            root: root,
            directoryId: "blocked-then-salvaged",
            sessionId: "blocked-then-salvaged-session"
        )
        try FileManager.default.removeItem(at: package.reviewURL)
        let manifestService = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 20) })
        var failedManifest = try manifestService.read(from: package.manifestURL)
        failedManifest.status = .failed
        failedManifest.transcriptionReadiness = .failed
        failedManifest.failureReason = .noFrames
        failedManifest.captureFailureCode = "missing_required_source"
        failedManifest.tracks = []
        failedManifest.startAcceptance = .accepted
        try manifestService.write(failedManifest, to: package.manifestURL)

        let queueURL = root.appendingPathComponent("queue.json")
        let client = ReconcileThenUploadClient(
            reconciliation: nil,
            result: DesktopUploadResult(state: .uploaded, serverTruth: .init())
        )
        let makeService = { (now: Date) -> DesktopUploadQueueService in
            let service = DesktopUploadQueueService(
                queueURL: queueURL,
                recordingsRootURL: root,
                client: client,
                clock: { now }
            )
            service.setDeletionScope(syntheticRecordingScope)
            return service
        }

        let blocked = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 100)).scanTrustedSyntheticRecordingFixtures().first)
        XCTAssertEqual(blocked.state, .blocked)
        XCTAssertEqual(blocked.failureCategory, .localResource)
        XCTAssertFalse(blocked.artifactProfile.isUploadable)

        let salvagedOutcomes = CaptureRecoveryService(clock: { Date(timeIntervalSince1970: 105) })
            .salvageRecoverableRecordings(in: root, manifestService: manifestService)
        XCTAssertEqual(salvagedOutcomes.count, 1)

        let salvagedItem = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 106)).scanAndEnqueueCompletedRecordings().first)
        XCTAssertEqual(salvagedItem.state, .degraded)
        XCTAssertEqual(salvagedItem.retryMode, .manualOnly)
        XCTAssertEqual(salvagedItem.retentionDecision.reason, "local_artifact_salvaged")
        XCTAssertTrue(salvagedItem.isUploadEligible)

        let retryService = makeService(Date(timeIntervalSince1970: 107))
        let retried = try retryService.retry(itemId: salvagedItem.id)
        XCTAssertEqual(retried.state, .queued)
        XCTAssertEqual(retried.retryMode, .automatic)

        let rescanned = try XCTUnwrap(retryService.scanAndEnqueueCompletedRecordings().first)
        XCTAssertEqual(rescanned.state, .queued)
        XCTAssertEqual(rescanned.retryMode, .automatic)

        _ = try retryService.applyRetentionExpiry()
        let uploaded = try await retryService.processTrustedSyntheticDueItems()
        XCTAssertEqual(client.uploadedItems.count, 1)
        XCTAssertEqual(uploaded.first?.state, .uploaded)
    }

    func testRescanPreservesProtectedBlockedCategoriesAndRetryGuardsActiveOrTerminalStates() throws {
        let protectedCases: [(category: UploadFailureCategory, reason: String, conflict: DesktopSyncConflictState)] = [
            (.authSession, "auth_required", .none),
            (.storageQuota, "package_bytes_exceeded", .none),
            (.serverValidation, "invalid_payload", .none),
            (.schemaIncompatibility, "server_track_mismatch", .none),
            (.network, "network_timeout", .none),
            (.cancelled, "automatic_retry_stopped_by_user", .none),
            (.localResource, "recording_start_not_accepted", .none),
            (.unknown, "automatic_retry_window_expired", .retentionExpired)
        ]

        for (index, entry) in protectedCases.enumerated() {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            _ = try makeV5RecordingPackage(
                root: root,
                directoryId: "protected-blocked-\(index)",
                sessionId: "protected-blocked-session-\(index)"
            )
            let queueURL = root.appendingPathComponent("queue.json")
            let makeService = { (now: Date) -> DesktopUploadQueueService in
                let service = DesktopUploadQueueService(
                    queueURL: queueURL,
                    recordingsRootURL: root,
                    client: nil,
                    clock: { now }
                )
                service.setDeletionScope(syntheticRecordingScope)
                return service
            }

            var item = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 100)).scanTrustedSyntheticRecordingFixtures().first)
            item.state = .blocked
            item.failureCategory = entry.category
            item.failureReason = entry.reason
            item.retryMode = .manualOnly
            item.nextRetryAt = nil
            item.syncConflictState = entry.conflict
            item.updatedAt = Date(timeIntervalSince1970: 110)
            try JSONEncoder.uploadQueueTestEncoder
                .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
                .write(to: queueURL, options: [.atomic])

            let rescanned = try XCTUnwrap(makeService(Date(timeIntervalSince1970: 120)).scanAndEnqueueCompletedRecordings().first)
            XCTAssertEqual(rescanned.state, .blocked, "case \(index) (\(entry.reason)) must stay blocked")
            XCTAssertEqual(rescanned.failureCategory, entry.category)
            XCTAssertEqual(rescanned.failureReason, entry.reason)
            XCTAssertEqual(rescanned.retryMode, .manualOnly)
            XCTAssertEqual(rescanned.syncConflictState, entry.conflict)
            XCTAssertEqual(rescanned.updatedAt, Date(timeIntervalSince1970: 110))
        }

        // Verify retry(itemId:) leaves active (.saving/.uploading) and terminal (.uploaded) states untouched.
        for protectedState in [UploadItemState.saving, .uploading, .uploaded] {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            _ = try makeV5RecordingPackage(
                root: root,
                directoryId: "retry-guard-\(protectedState.rawValue)",
                sessionId: "retry-guard-session-\(protectedState.rawValue)"
            )
            let queueURL = root.appendingPathComponent("queue.json")
            let initialService = DesktopUploadQueueService(
                queueURL: queueURL,
                recordingsRootURL: root,
                client: nil,
                clock: { Date(timeIntervalSince1970: 100) }
            )
            initialService.setDeletionScope(syntheticRecordingScope)
            var item = try XCTUnwrap(initialService.scanTrustedSyntheticRecordingFixtures().first)
            item.state = protectedState
            item.retentionDeadline = Date(timeIntervalSince1970: 500)
            item.updatedAt = Date(timeIntervalSince1970: 110)
            try JSONEncoder.uploadQueueTestEncoder
                .encode(DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item]))
                .write(to: queueURL, options: [.atomic])

            let lateService = DesktopUploadQueueService(
                queueURL: queueURL,
                recordingsRootURL: root,
                client: nil,
                clock: { Date(timeIntervalSince1970: 10_000) }
            )
            lateService.setDeletionScope(syntheticRecordingScope)
            let unchanged = try lateService.retry(itemId: item.id)
            XCTAssertEqual(unchanged.state, protectedState)
            XCTAssertEqual(unchanged.retentionDeadline, Date(timeIntervalSince1970: 500))
        }
    }

    private func makeSalvagedRecordingPackage(
        root: URL,
        directoryId: String,
        sessionId: String
    ) throws -> V5TestRecordingPackage {
        let package = try makeV5RecordingPackage(
            root: root,
            directoryId: directoryId,
            sessionId: sessionId
        )
        let manifestService = LocalRecordingManifestService()
        var manifest = try manifestService.read(from: package.manifestURL)
        manifest.status = .degraded
        manifest.transcriptionReadiness = .degraded
        manifest.failureReason = .timelineMisaligned
        manifest.captureFailureCode = "recording_salvaged_after_failure"
        manifest.partialContinuity = true
        manifest.startAcceptance = .accepted
        manifest.tracks = manifest.tracks.map { track in
            var copy = track
            copy.status = .degraded
            copy.timelineAligned = false
            return copy
        }
        try manifestService.write(manifest, to: package.manifestURL)
        return package
    }

    private func makeQueueItem(
        id: String = "queue-id",
        state: UploadItemState = .queued,
        retryMode: UploadRetryMode = .automatic,
        failureReason: String? = nil,
        syncConflictState: DesktopSyncConflictState = .none,
        meetingId: String? = nil,
        serverTruth: ServerTruthFingerprint = ServerTruthFingerprint(),
        createdAt: Date = Date(timeIntervalSince1970: 1),
        updatedAt: Date = Date(timeIntervalSince1970: 1),
        partialContinuity: Bool? = nil
    ) -> DesktopUploadQueueItem {
        let profile = ArtifactCompletenessProfile(
            schemaVersion: LocalRecordingManifest.schemaVersion,
            manifestPresent: true,
            manifestSha256: String(repeating: "a", count: 64),
            manifestSizeBytes: 128,
            durationSeconds: 1,
            trackCompleteness: [
                UploadTrackCompleteness(
                    transportRole: .manifest,
                    fileName: "manifest.json",
                    present: true,
                    byteCount: 128,
                    sha256: String(repeating: "a", count: 64)
                ),
                UploadTrackCompleteness(
                    transportRole: .media,
                    fileName: "meeting-transcription.wav",
                    present: true,
                    byteCount: 100,
                    sha256: String(repeating: "b", count: 64)
                ),
                UploadTrackCompleteness(
                    transportRole: .playback,
                    fileName: "meeting-review.m4a",
                    present: true,
                    byteCount: 100,
                    sha256: String(repeating: "c", count: 64)
                )
            ],
            isUploadable: true
        )
        return DesktopUploadQueueItem(
            id: id,
            sessionId: "session",
            directoryId: "directory",
            directoryPath: "/tmp/directory",
            manifestPath: "/tmp/directory/manifest.json",
            state: state,
            failureReason: failureReason,
            retryMode: retryMode,
            retentionDeadline: Date(timeIntervalSince1970: 1_000),
            createdAt: createdAt,
            updatedAt: updatedAt,
            meetingId: meetingId,
            syncConflictState: syncConflictState,
            artifactProfile: profile,
            serverTruth: serverTruth,
            retentionDecision: RetentionDecision(
                decision: .retain,
                decidedAt: Date(timeIntervalSince1970: 1),
                reason: "test",
                localArtifactsRetained: true,
                policyReference: "test"
            ),
            partialContinuity: partialContinuity
        )
    }

    func testPartialContinuityRoundTripsInQueueDocument() throws {
        let item = makeQueueItem(state: .uploaded, partialContinuity: true)
        let data = try JSONEncoder.uploadQueueTestEncoder.encode(
            DesktopUploadQueueDocument(updatedAt: item.updatedAt, items: [item])
        )
        let decoded = try JSONDecoder.uploadQueueTestDecoder.decode(
            DesktopUploadQueueDocument.self,
            from: data
        )

        XCTAssertEqual(decoded.items.first?.partialContinuity, true)
    }

    private func temporaryRoot() -> URL {
        FileManager.default.temporaryDirectory
            .appendingPathComponent("desktop-upload-queue-tests-\(UUID().uuidString)", isDirectory: true)
    }

    private func localMinuteLabel(_ date: Date, separator: String) -> String {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = .current
        formatter.dateFormat = "yyyy-MM-dd\(separator)HH:mm"
        return formatter.string(from: date)
    }

    private func captureScope(sourceDisplayName: String) -> CaptureScopeApproval {
        CaptureScopeApproval(
            scopeApprovalId: "scope-\(sourceDisplayName)",
            scopeKind: .display,
            sourceDisplayName: sourceDisplayName,
            approvedAt: Date(timeIntervalSince1970: 10),
            approvalMode: .userConfirmedSuggestedScope,
            eligibleReason: .manualMeetingScope
        )
    }

    private func makeLocalPurgeTask(
        meetingId: String,
        taskType: DesktopLocalPurgeTaskType = .purgeLocalBuffers,
        state: String = "pending"
    ) throws -> DesktopLocalPurgeTask {
        let payload = """
        {
          "task_id": "71000000-0000-0000-0000-000000000001",
          "meeting_id": "\(meetingId)",
          "task_type": "\(taskType.rawValue)",
          "state": "\(state)",
          "safe_reason": "delete_requested",
          "expires_at": "2026-06-17T00:00:00Z",
          "ack_url": null
        }
        """.data(using: .utf8)!
        return try JSONDecoder.uploadQueueTestDecoder.decode(DesktopLocalPurgeTask.self, from: payload)
    }

    private func makeRecordingPackage(
        root: URL,
        directoryId: String,
        sessionId: String,
        includeCanonicalAudio: Bool = true,
        includeMuteTruth: Bool = false,
        includeMicrophoneGraphMetadata: Bool = false,
        includeReviewAudio: Bool = true,
        status: LocalRecordingSessionStatus = .saved,
        transcriptionReadiness: TranscriptionReadinessState = .ready,
        failureReason: LocalRecordingFailureReason = .none,
        scopeApproval: CaptureScopeApproval? = nil,
        permissions: SystemAudioPermissionSnapshot? = nil,
        partialContinuity: Bool = false
    ) throws -> TestRecordingPackage {
        let directoryURL = root.appendingPathComponent(directoryId, isDirectory: true)
        try FileManager.default.createDirectory(at: directoryURL, withIntermediateDirectories: true)
        let package = TestRecordingPackage(
            directoryURL: directoryURL,
            manifestURL: directoryURL.appendingPathComponent("manifest.json"),
            transcriptionURL: directoryURL.appendingPathComponent("meeting-transcription.wav"),
            reviewURL: directoryURL.appendingPathComponent("meeting-review.m4a")
        )
        if includeCanonicalAudio {
            try writeTestTranscriptionAudio(to: package.transcriptionURL)
        }
        if includeReviewAudio {
            try writeTestReviewAudio(to: package.reviewURL)
        }
        let manifest = try makeManifest(
            directoryId: directoryId,
            sessionId: sessionId,
            transcriptionURL: package.transcriptionURL,
            reviewURL: package.reviewURL,
            includeMuteTruth: includeMuteTruth,
            includeMicrophoneGraphMetadata: includeMicrophoneGraphMetadata,
            status: status,
            transcriptionReadiness: transcriptionReadiness,
            failureReason: failureReason,
            scopeApproval: scopeApproval,
            permissions: permissions,
            partialContinuity: partialContinuity
        )
        try LocalRecordingManifestService().write(manifest, to: package.manifestURL)
        return package
    }

    private func makeV5RecordingPackage(
        root: URL,
        directoryId: String,
        sessionId: String
    ) throws -> V5TestRecordingPackage {
        let directoryURL = root.appendingPathComponent(directoryId, isDirectory: true)
        try FileManager.default.createDirectory(at: directoryURL, withIntermediateDirectories: true)
        let package = V5TestRecordingPackage(
            directoryURL: directoryURL,
            manifestURL: directoryURL.appendingPathComponent("manifest.json"),
            transcriptionURL: directoryURL.appendingPathComponent("meeting-transcription.wav"),
            reviewURL: directoryURL.appendingPathComponent("meeting-review.m4a")
        )
        try writeTestTranscriptionAudio(to: package.transcriptionURL)
        try writeTestReviewAudio(to: package.reviewURL)

        let startedAt = Date(timeIntervalSince1970: 10)
        let stoppedAt = Date(timeIntervalSince1970: 11)
        let manifest = LocalRecordingManifest(
            schemaVersion: LocalRecordingManifest.schemaVersion,
            sessionId: sessionId,
            createdAt: startedAt,
            startedAt: startedAt,
            stoppedAt: stoppedAt,
            status: .saved,
            directoryId: directoryId,
            transcriptionReadiness: .ready,
            mediaScribeSourceMode: "single_wav_v1",
            canonicalMixProfile: LocalRecordingManifest.canonicalMixProfileVersion,
            tracks: [
                LocalRecordingTrack(
                    trackId: "canonical-media",
                    role: .mixedMeetingAudio,
                    sourceKind: .canonicalMix,
                    mediaScribeField: .mediaFile,
                    status: .saved,
                    fileName: package.transcriptionURL.lastPathComponent,
                    format: "wav-pcm-s16le",
                    sampleRate: 16_000,
                    channelCount: 1,
                    bitsPerSample: 16,
                    durationMs: 1_000,
                    byteCount: Int64(try Data(contentsOf: package.transcriptionURL).count),
                    sha256: try testSHA256(package.transcriptionURL),
                    frameCount: 16_000,
                    timelineStartMs: 0,
                    timelineAligned: true
                ),
                LocalRecordingTrack(
                    trackId: "review-playback",
                    role: .reviewPlayback,
                    sourceKind: .canonicalMix,
                    mediaScribeField: .playbackFile,
                    status: .saved,
                    fileName: package.reviewURL.lastPathComponent,
                    format: "m4a-aac-lc",
                    sampleRate: 48_000,
                    channelCount: 1,
                    bitsPerSample: 0,
                    durationMs: 1_000,
                    byteCount: Int64(try Data(contentsOf: package.reviewURL).count),
                    sha256: try testSHA256(package.reviewURL),
                    frameCount: 48_000,
                    aacPresentationFrameDelta: 0,
                    timelineStartMs: 0,
                    timelineAligned: true
                )
            ],
            durationDifferenceSeconds: 0,
            scopeApproval: captureScope(sourceDisplayName: "Display"),
            permissions: SystemAudioPermissionSnapshot(
                microphone: .granted,
                systemAudio: .granted,
                evaluatedAt: startedAt
            )
        )
        try LocalRecordingManifestService().write(manifest, to: package.manifestURL)
        return package
    }

    private func makeV5ArtifactProfile() -> ArtifactCompletenessProfile {
        ArtifactCompletenessProfile(
            schemaVersion: LocalRecordingManifest.schemaVersion,
            manifestPresent: true,
            manifestSha256: String(repeating: "a", count: 64),
            manifestSizeBytes: 128,
            durationSeconds: 1,
            trackCompleteness: [
                UploadTrackCompleteness(
                    transportRole: .manifest,
                    fileName: "manifest.json",
                    present: true,
                    byteCount: 128,
                    sha256: String(repeating: "a", count: 64),
                    durationSeconds: 1
                ),
                UploadTrackCompleteness(
                    transportRole: .media,
                    fileName: "meeting-transcription.wav",
                    present: true,
                    byteCount: 256,
                    sha256: String(repeating: "b", count: 64),
                    durationSeconds: 1
                ),
                UploadTrackCompleteness(
                    transportRole: .playback,
                    fileName: "meeting-review.m4a",
                    present: true,
                    byteCount: 256,
                    sha256: String(repeating: "c", count: 64),
                    durationSeconds: 1
                )
            ],
            isUploadable: true
        )
    }

    private func writeTestTranscriptionAudio(to url: URL) throws {
        let format = AVAudioFormat(standardFormatWithSampleRate: 16_000, channels: 1)!
        var file: AVAudioFile? = try AVAudioFile(
            forWriting: url,
            settings: [
                AVFormatIDKey: Int(kAudioFormatLinearPCM),
                AVSampleRateKey: 16_000.0,
                AVNumberOfChannelsKey: 1,
                AVLinearPCMBitDepthKey: 16,
                AVLinearPCMIsFloatKey: false,
                AVLinearPCMIsBigEndianKey: false,
                AVLinearPCMIsNonInterleaved: false
            ]
        )
        let frameCount = 16_000
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frameCount))!
        buffer.frameLength = AVAudioFrameCount(frameCount)
        if let channel = buffer.floatChannelData?[0] {
            for index in 0..<frameCount {
                channel[index] = 0.05
            }
        }
        try file?.write(from: buffer)
        file = nil
    }

    private func testSHA256(_ url: URL) throws -> String {
        SHA256.hash(data: try Data(contentsOf: url))
            .map { String(format: "%02x", $0) }
            .joined()
    }

    private func writeTestReviewAudio(to url: URL) throws {
        let format = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 1)!
        let file = try AVAudioFile(
            forWriting: url,
            settings: [
                AVFormatIDKey: Int(kAudioFormatMPEG4AAC),
                AVSampleRateKey: 48_000.0,
                AVNumberOfChannelsKey: 1,
                AVEncoderBitRateKey: 64_000
            ]
        )
        let frameCount = 4_800
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frameCount))!
        buffer.frameLength = AVAudioFrameCount(frameCount)
        if let channel = buffer.floatChannelData?[0] {
            for index in 0..<frameCount {
                channel[index] = 0.05
            }
        }
        try file.write(from: buffer)
    }

    private func writeTestReviewWAV(to url: URL) throws {
        let format = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 1)!
        let wavURL = url
            .deletingLastPathComponent()
            .appendingPathComponent("\(UUID().uuidString)-review.wav")
        defer { try? FileManager.default.removeItem(at: wavURL) }
        var file: AVAudioFile? = try AVAudioFile(
            forWriting: wavURL,
            settings: [
                AVFormatIDKey: Int(kAudioFormatLinearPCM),
                AVSampleRateKey: 48_000.0,
                AVNumberOfChannelsKey: 1,
                AVLinearPCMBitDepthKey: 16,
                AVLinearPCMIsFloatKey: false,
                AVLinearPCMIsBigEndianKey: false,
                AVLinearPCMIsNonInterleaved: false
            ]
        )
        let frameCount = 4_800
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frameCount))!
        buffer.frameLength = AVAudioFrameCount(frameCount)
        if let channel = buffer.floatChannelData?[0] {
            for index in 0..<frameCount {
                channel[index] = 0.05
            }
        }
        try file?.write(from: buffer)
        file = nil
        try? FileManager.default.removeItem(at: url)
        try FileManager.default.moveItem(at: wavURL, to: url)
    }

    private func makeManifest(
        directoryId: String,
        sessionId: String,
        transcriptionURL: URL,
        reviewURL: URL,
        includeMuteTruth: Bool = false,
        includeMicrophoneGraphMetadata: Bool = false,
        status: LocalRecordingSessionStatus = .saved,
        transcriptionReadiness: TranscriptionReadinessState = .ready,
        failureReason: LocalRecordingFailureReason = .none,
        scopeApproval: CaptureScopeApproval? = nil,
        permissions: SystemAudioPermissionSnapshot? = nil,
        partialContinuity: Bool = false
    ) throws -> LocalRecordingManifest {
        let startedAt = Date(timeIntervalSince1970: 10)
        let stoppedAt = Date(timeIntervalSince1970: 11)
        let selection = includeMicrophoneGraphMetadata ? uploadQueueRecordingMicrophoneSelection(
            sessionId: sessionId,
            resolvedAt: Date(timeIntervalSince1970: 9)
        ) : nil
        let transcriptionExists = FileManager.default.fileExists(atPath: transcriptionURL.path)
        let reviewExists = FileManager.default.fileExists(atPath: reviewURL.path)
        let transcriptionData = transcriptionExists ? try Data(contentsOf: transcriptionURL) : Data()
        let reviewData = reviewExists ? try Data(contentsOf: reviewURL) : Data()
        let tracks = [
            LocalRecordingTrack(
                trackId: "canonical-media",
                role: .mixedMeetingAudio,
                sourceKind: .canonicalMix,
                mediaScribeField: .mediaFile,
                status: transcriptionExists ? .saved : .missing,
                fileName: "meeting-transcription.wav",
                format: "wav-pcm-s16le",
                sampleRate: 16_000,
                channelCount: 1,
                bitsPerSample: 16,
                durationMs: 1_000,
                byteCount: Int64(transcriptionData.count),
                sha256: transcriptionExists ? try testSHA256(transcriptionURL) : nil,
                frameCount: 160_000,
                timelineStartMs: 0,
                timelineAligned: true
            ),
            LocalRecordingTrack(
                trackId: "review-playback",
                role: .reviewPlayback,
                sourceKind: .canonicalMix,
                mediaScribeField: .playbackFile,
                status: reviewExists ? .saved : .missing,
                fileName: "meeting-review.m4a",
                format: "m4a-aac-lc",
                sampleRate: 48_000,
                channelCount: 1,
                bitsPerSample: 0,
                durationMs: 1_000,
                byteCount: Int64(reviewData.count),
                sha256: reviewExists ? try testSHA256(reviewURL) : nil,
                frameCount: 48_000,
                aacPresentationFrameDelta: 0,
                timelineStartMs: 0,
                timelineAligned: true
            )
        ]
        return LocalRecordingManifest(
            schemaVersion: LocalRecordingManifest.schemaVersion,
            sessionId: sessionId,
            createdAt: startedAt,
            startedAt: startedAt,
            stoppedAt: stoppedAt,
            status: status,
            directoryId: directoryId,
            transcriptionReadiness: transcriptionReadiness,
            mediaScribeSourceMode: "single_wav_v1",
            canonicalMixProfile: LocalRecordingManifest.canonicalMixProfileVersion,
            tracks: tracks,
            failureReason: failureReason,
            durationDifferenceSeconds: 0,
            scopeApproval: scopeApproval ?? CaptureScopeApproval(
                scopeApprovalId: "scope",
                scopeKind: .display,
                sourceDisplayName: "Display",
                approvedAt: startedAt,
                approvalMode: .userConfirmedSuggestedScope,
                eligibleReason: .manualMeetingScope
            ),
            permissions: permissions ?? SystemAudioPermissionSnapshot(
                microphone: .granted,
                systemAudio: .granted,
                evaluatedAt: startedAt
            ),
            microphoneSelection: selection,
            microphoneStream: selection.map {
                AppOwnedMicrophoneStreamSession(
                    sessionId: sessionId,
                    selection: $0,
                    permissionState: .granted,
                    streamKind: .appOwnedSampleSource,
                    startedAt: startedAt,
                    stoppedAt: stoppedAt,
                    sampleRate: 48_000,
                    channelCount: 1,
                    writerSampleRate: 16_000,
                    writerChannelCount: 1,
                    frameCount: 160_000,
                    failureReason: .none
                )
            },
            microphoneStreamHealth: selection.map { _ in
                MicrophoneStreamHealth(
                    gateStatus: .passed,
                    failureReason: .none,
                    framesObserved: true,
                    timingConfidence: .usable,
                    silenceStatus: .audible,
                    cleanupReadiness: .readyForFutureProcessing,
                    evidenceCodes: ["mic_graph_ready", "incoming_reference_present"]
                )
            },
            privacySegments: includeMuteTruth ? [
                ProductPrivacySegment(
                    segmentId: "\(sessionId)-privacy-1",
                    sessionId: sessionId,
                    control: .pause,
                    startedAt: Date(timeIntervalSince1970: 12),
                    endedAt: Date(timeIntervalSince1970: 13),
                    startMonotonicMs: 2_000,
                    endMonotonicMs: 3_000
                )
            ] : nil,
            meetingMuteTruth: includeMuteTruth ? MuteTruthDecision(
                sessionId: sessionId,
                decision: .meetingMuteUnproven,
                reason: .productPauseSegmentsPresent,
                privacySegmentIds: ["\(sessionId)-privacy-1"],
                targetEvidenceIds: ["\(sessionId)-evidence-1"],
                decidedAt: stoppedAt
            ) : nil,
            meetingMuteTruthEvidence: includeMuteTruth ? [
                MeetingMuteTruthEvidence(
                    evidenceId: "\(sessionId)-evidence-1",
                    sessionId: sessionId,
                    targetId: "chrome_telemost",
                    targetDisplayName: "Chrome + Telemost",
                    source: .productPause,
                    status: .meetingMuteUnproven,
                    freshness: .unavailable,
                    limitationCopyShown: true,
                    recordedAt: startedAt
                )
            ] : nil,
            targetMuteCapability: includeMuteTruth ? .chromeTelemost : nil,
            limitationCopyShownAt: includeMuteTruth ? startedAt : nil,
            partialContinuity: partialContinuity ? true : nil
        )
    }


    private func uploadQueueRecordingMicrophoneSelection(
        sessionId: String,
        resolvedAt: Date
    ) -> RecordingMicrophoneSelection {
        RecordingMicrophoneSelection(
            selectionId: "\(sessionId)-selection",
            mode: .userSelected,
            inputDeviceId: "built-in-mic",
            inputDisplayName: "Built-in Microphone",
            deviceClass: .builtIn,
            workingDeviceKind: .physical,
            selectionResult: .accepted,
            resolvedAt: resolvedAt
        )
    }

    private struct TestRecordingPackage {
        let directoryURL: URL
        let manifestURL: URL
        let transcriptionURL: URL
        let reviewURL: URL
    }

    private struct V5TestRecordingPackage {
        let directoryURL: URL
        let manifestURL: URL
        let transcriptionURL: URL
        let reviewURL: URL
    }

    private actor UploadProgressCollector {
        private var snapshots: [[DesktopUploadQueueItem]] = []

        func append(_ items: [DesktopUploadQueueItem]) {
            snapshots.append(items)
        }

        func progressFractions(for itemId: String) -> [Double] {
            snapshots.compactMap { items in
                items.first(where: { $0.id == itemId })?.progressFraction
            }
        }
    }

    private final class ProgressPublishingUploadClient: @unchecked Sendable, DesktopUploadClientProtocol {
        func reconcile(_: DesktopUploadQueueItem) async throws -> DesktopUploadReconciliation? {
            nil
        }

        func upload(_ item: DesktopUploadQueueItem) async throws -> DesktopUploadResult {
            try await upload(item) { _ in }
        }

        func upload(
            _ item: DesktopUploadQueueItem,
            onProgress: @escaping DesktopUploadProgressHandler
        ) async throws -> DesktopUploadResult {
            let tracks = Dictionary(
                uniqueKeysWithValues: item.artifactProfile.trackCompleteness.map { ($0.transportRole.rawValue, $0.byteCount) }
            )
            let common = ServerTruthFingerprint(
                meetingId: "progress-meeting",
                mediaRevisionId: "progress-revision",
                uploadSessionId: "progress-session",
                serverStatus: "uploading",
                processingStatus: "not_submitted",
                expectedTrackRoles: ["manifest", "media", "playback"]
            )
            let manifestBytes = tracks["manifest", default: 0]
            let mediaBytes = tracks["media", default: 0]
            let playbackBytes = tracks["playback", default: 0]

            try await onProgress(ServerTruthFingerprint(
                meetingId: common.meetingId,
                mediaRevisionId: common.mediaRevisionId,
                uploadSessionId: common.uploadSessionId,
                serverStatus: common.serverStatus,
                processingStatus: common.processingStatus,
                acceptedBytesByTrack: ["manifest": manifestBytes, "media": mediaBytes / 4],
                expectedTrackRoles: common.expectedTrackRoles
            ))
            try await onProgress(ServerTruthFingerprint(
                meetingId: common.meetingId,
                mediaRevisionId: common.mediaRevisionId,
                uploadSessionId: common.uploadSessionId,
                serverStatus: common.serverStatus,
                processingStatus: common.processingStatus,
                acceptedBytesByTrack: ["manifest": manifestBytes, "media": mediaBytes * 3 / 4, "playback": playbackBytes / 3],
                expectedTrackRoles: common.expectedTrackRoles
            ))

            return DesktopUploadResult(
                state: .uploaded,
                serverTruth: ServerTruthFingerprint(
                    meetingId: common.meetingId,
                    mediaRevisionId: common.mediaRevisionId,
                    uploadSessionId: common.uploadSessionId,
                    serverStatus: "ingested_pending_processing",
                    processingStatus: "pending_processing",
                    acceptedBytesByTrack: tracks,
                    expectedTrackRoles: common.expectedTrackRoles,
                    finalizedAt: Date(timeIntervalSince1970: 101)
                )
            )
        }

        func listLocalPurgeTasks() async throws -> [DesktopLocalPurgeTask] {
            []
        }

        func acknowledgeLocalPurgeTask(
            _ task: DesktopLocalPurgeTask,
            state _: DesktopLocalPurgeTaskState,
            reasonCode _: String,
            completedAt _: Date?
        ) async throws -> DesktopLocalPurgeTask {
            task
        }
    }

    private final class LocalPurgeOnlyClient: @unchecked Sendable, DesktopUploadClientProtocol {
        struct Acknowledgement {
            let taskId: String
            let state: DesktopLocalPurgeTaskState
            let reasonCode: String
        }

        private let tasks: [DesktopLocalPurgeTask]
        private let reconciliation: DesktopUploadReconciliation?
        private let reconciliationError: Error?
        private let acknowledgementError: Error?
        private(set) var reconciledItems: [DesktopUploadQueueItem] = []
        private(set) var acknowledgements: [Acknowledgement] = []

        init(
            tasks: [DesktopLocalPurgeTask],
            reconciliation: DesktopUploadReconciliation? = nil,
            reconciliationError: Error? = nil,
            acknowledgementError: Error? = nil
        ) {
            self.tasks = tasks
            self.reconciliation = reconciliation
            self.reconciliationError = reconciliationError
            self.acknowledgementError = acknowledgementError
        }

        func reconcile(_ item: DesktopUploadQueueItem) async throws -> DesktopUploadReconciliation? {
            reconciledItems.append(item)
            if let reconciliationError {
                throw reconciliationError
            }
            return reconciliation
        }

        func upload(_ item: DesktopUploadQueueItem) async throws -> DesktopUploadResult {
            throw DesktopUploadQueueServiceError.packageNotFound(item.id)
        }

        func listLocalPurgeTasks() async throws -> [DesktopLocalPurgeTask] {
            tasks
        }

        func acknowledgeLocalPurgeTask(
            _ task: DesktopLocalPurgeTask,
            state: DesktopLocalPurgeTaskState,
            reasonCode: String,
            completedAt: Date?
        ) async throws -> DesktopLocalPurgeTask {
            acknowledgements.append(Acknowledgement(taskId: task.taskId, state: state, reasonCode: reasonCode))
            if let acknowledgementError {
                throw acknowledgementError
            }
            let payload = """
            {
              "task_id": "\(task.taskId)",
              "meeting_id": "\(task.meetingId)",
              "task_type": "\(task.taskType.rawValue)",
              "state": "\(state.rawValue)",
              "safe_reason": "\(reasonCode)",
              "expires_at": "2026-06-17T00:00:00Z",
              "ack_url": null
            }
            """.data(using: .utf8)!
            return try JSONDecoder.uploadQueueTestDecoder.decode(DesktopLocalPurgeTask.self, from: payload)
        }
    }

    private final class ReconcileThenUploadClient: @unchecked Sendable, DesktopUploadClientProtocol {
        private let reconciliation: DesktopUploadReconciliation?
        private let result: DesktopUploadResult
        private let onReconcile: (@Sendable () throws -> Void)?
        private(set) var reconciledItems: [DesktopUploadQueueItem] = []
        private(set) var uploadedItems: [DesktopUploadQueueItem] = []

        init(reconciliation: DesktopUploadReconciliation?, result: DesktopUploadResult,
             onReconcile: (@Sendable () throws -> Void)? = nil) {
            self.reconciliation = reconciliation
            self.result = result
            self.onReconcile = onReconcile
        }

        func reconcile(_ item: DesktopUploadQueueItem) async throws -> DesktopUploadReconciliation? {
            reconciledItems.append(item)
            try onReconcile?()
            return reconciliation
        }

        func upload(_ item: DesktopUploadQueueItem) async throws -> DesktopUploadResult {
            uploadedItems.append(item)
            return result
        }

        func listLocalPurgeTasks() async throws -> [DesktopLocalPurgeTask] {
            []
        }

        func acknowledgeLocalPurgeTask(
            _ task: DesktopLocalPurgeTask,
            state: DesktopLocalPurgeTaskState,
            reasonCode: String,
            completedAt: Date?
        ) async throws -> DesktopLocalPurgeTask {
            task
        }
    }

}
#endif

private extension JSONDecoder {
    static var uploadQueueTestDecoder: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }
}

private extension JSONEncoder {
    static var uploadQueueTestEncoder: JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        return encoder
    }
}

// Upload/purge regressions start with a capture whose test account is known.
// Unknown legacy recovery is exercised separately by RecordingDeletionLifecycleTests.
private let syntheticRecordingScope = try! RecordingDeletionScope(
    serverOrigin: "https://graf.invalid", workspaceID: "synthetic-workspace", actorUserID: "synthetic-owner"
)

private extension DesktopUploadQueueService {
    func scanTrustedSyntheticRecordingFixtures(localOnly: Bool = false) throws -> [DesktopUploadQueueItem] {
        setDeletionScope(localOnly ? nil : syntheticRecordingScope)
        let service = LocalRecordingManifestService()
        let knownIDs = Set(try loadItems().map(\.directoryId))
        for directory in (try? FileManager.default.contentsOfDirectory(at: recordingsRootURL, includingPropertiesForKeys: nil)) ?? [] {
            guard let manifest = try? service.read(from: directory.appendingPathComponent("manifest.json")),
                  manifest.status != .active, !knownIDs.contains(manifest.directoryId) else { continue }
            _ = try enqueue(manifest: manifest, directoryURL: directory)
        }
        return try scanAndEnqueueCompletedRecordings()
    }

    func processTrustedSyntheticDueItems(onProgress: @escaping ProgressObserver = { _ in }) async throws -> [DesktopUploadQueueItem] {
        setDeletionScope(syntheticRecordingScope)
        return try await processDueItems(onProgress: onProgress)
    }

    func acknowledgeTrustedSyntheticLocalPurgeTasks() async throws -> [DesktopLocalPurgeTask] {
        setDeletionScope(syntheticRecordingScope)
        return try await acknowledgePendingLocalPurgeTasks()
    }
}
