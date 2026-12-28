import AVFoundation
import Foundation
@testable import TwoBrainRecAppCore
import TwoBrainRecShared

#if canImport(XCTest)
import XCTest

final class LocalAudioExportTests: XCTestCase {
    func testApprovedLocalAudioExportCopiesWritableCanonicalFileAndBlocksAfterDeletion() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("local-audio-export-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }

        let directory = try LocalRecordingStore(rootURL: root).createDirectory(
            sessionId: "export-session",
            startedAt: Date(timeIntervalSince1970: 1_782_473_400),
            contextLabel: "Кыргызча синк ң"
        )
        let writer = try CanonicalRecordingWriter(directory: directory)
        try writer.append(
            RecordingAudioTimelineChunk(
                startFrameIndex: 0,
                samples: Array(repeating: 0.25, count: 48_000)
            )
        )
        let artifact = try writer.finish()
        let wavURL = artifact.transcriptionAudioURL
        let m4aURL = artifact.reviewAudioURL
        let stem = directory.fileStem
        let payload = try Data(contentsOf: m4aURL)
        let wavBytes = try Data(contentsOf: wavURL)
        let reviewFile = try AVAudioFile(forReading: m4aURL)
        let transcriptionFile = try AVAudioFile(forReading: wavURL)

        var manifest = LocalRecordingManifestService().v5Manifest(
            sessionId: "export-session",
            directoryId: directory.directoryId,
            fileStem: stem,
            startedAt: Date(timeIntervalSince1970: 1_782_473_400),
            stoppedAt: Date(timeIntervalSince1970: 1_782_473_401),
            tracks: [
                LocalRecordingTrack(
                    trackId: "media",
                    role: .mixedMeetingAudio,
                    sourceKind: .canonicalMix,
                    mediaScribeField: .mediaFile,
                    status: .saved,
                    fileName: "\(stem).wav",
                    format: "wav-pcm-s16le",
                    sampleRate: 16_000,
                    channelCount: 1,
                    bitsPerSample: 16,
                    durationMs: 1_000,
                    byteCount: Int64(wavBytes.count),
                    sha256: DesktopUploadClient.sha256Hex(data: wavBytes),
                    frameCount: transcriptionFile.length,
                    timelineStartMs: 0,
                    timelineAligned: true
                ),
                LocalRecordingTrack(
                    trackId: "playback",
                    role: .reviewPlayback,
                    sourceKind: .canonicalMix,
                    mediaScribeField: .playbackFile,
                    status: .saved,
                    fileName: "\(stem).m4a",
                    format: "m4a-aac-lc",
                    sampleRate: 48_000,
                    channelCount: 1,
                    bitsPerSample: 0,
                    durationMs: 1_000,
                    byteCount: Int64(payload.count),
                    sha256: DesktopUploadClient.sha256Hex(data: payload),
                    frameCount: reviewFile.length,
                    aacPresentationFrameDelta: reviewFile.length - (transcriptionFile.length * 3),
                    timelineStartMs: 0,
                    timelineAligned: true
                )
            ],
            scopeApproval: CaptureScopeApproval(
                scopeApprovalId: "scope-export",
                scopeKind: .display,
                sourceDisplayName: "Кыргызча синк ң",
                approvedAt: Date(timeIntervalSince1970: 1_782_473_399),
                approvalMode: .userConfirmedSuggestedScope,
                eligibleReason: .manualMeetingScope
            ),
            permissions: SystemAudioPermissionSnapshot(
                microphone: .granted,
                systemAudio: .granted,
                evaluatedAt: Date(timeIntervalSince1970: 1_782_473_399)
            ),
            echoProcessor: .webrtcAEC3,
            echoProcessingHealth: EchoProcessingHealth(state: .completed)
        )
        manifest.startAcceptance = LocalRecordingStartAcceptance.accepted
        try LocalRecordingManifestService().write(manifest, to: directory.manifestURL)

        var item = DesktopUploadQueueItem(
            id: "export-item",
            sessionId: manifest.sessionId,
            directoryId: manifest.directoryId,
            directoryPath: directory.directoryURL.path,
            manifestPath: directory.manifestURL.path,
            state: .queued,
            retryMode: .automatic,
            retentionDeadline: Date(timeIntervalSinceNow: 3600),
            createdAt: Date(timeIntervalSince1970: 1_782_473_401),
            updatedAt: Date(timeIntervalSince1970: 1_782_473_401),
            artifactProfile: ArtifactCompletenessProfile(
                schemaVersion: LocalRecordingManifest.schemaVersion,
                manifestPresent: true,
                manifestSha256: nil,
                manifestSizeBytes: 512,
                durationSeconds: 1,
                trackCompleteness: [
                    UploadTrackCompleteness(
                        transportRole: .manifest,
                        fileName: "manifest.json",
                        present: true,
                        byteCount: 512,
                        sha256: nil
                    ),
                    UploadTrackCompleteness(
                        transportRole: .media,
                        fileName: "\(stem).wav",
                        present: true,
                        byteCount: Int64(wavBytes.count),
                        sha256: nil,
                        durationSeconds: 1
                    ),
                    UploadTrackCompleteness(
                        transportRole: .playback,
                        fileName: "\(stem).m4a",
                        present: true,
                        byteCount: Int64(payload.count),
                        sha256: nil,
                        durationSeconds: 1
                    )
                ],
                isUploadable: true
            ),
            retentionDecision: RetentionDecision(
                decision: .retain,
                decidedAt: Date(timeIntervalSince1970: 1_782_473_401),
                reason: "queued",
                localArtifactsRetained: true,
                policyReference: "test"
            )
        )
        let scope = try RecordingDeletionScope(
            serverOrigin: "https://graf.invalid",
            workspaceID: "workspace-export",
            actorUserID: "user-export"
        )
        item.ownerScope = scope
        item.serverCreationAttempted = false

        let queueURL = root.appendingPathComponent("queue.json")
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        try encoder.encode(DesktopUploadQueueDocument(updatedAt: Date(), items: [item])).write(to: queueURL)

        let service = DesktopUploadQueueService(queueURL: queueURL, recordingsRootURL: root, client: nil)
        service.setDeletionScope(scope)

        let loaded = try XCTUnwrap(service.loadItems().first)
        XCTAssertTrue(stem.contains("Кыргызча_синк_ң"))
        XCTAssertFalse(RecordingFileNaming.isSafeLocalBasename("CON.foo.m4a", expectedExtension: "m4a"))
        XCTAssertEqual(loaded.exportAudioFileName, "\(stem).m4a")
        XCTAssertTrue(DesktopUploadQueueService.canProjectLocalAudioSave(item: loaded, recordingsRootURL: root))

        let exportDestination = root.appendingPathComponent(loaded.exportAudioFileName)
        try Data("stale".utf8).write(to: exportDestination)
        try service.exportLocalReviewAudio(itemId: item.id, to: exportDestination)
        XCTAssertEqual(try Data(contentsOf: exportDestination), payload)

        let attrs = try FileManager.default.attributesOfItem(atPath: exportDestination.path)
        let mode = (attrs[.posixPermissions] as? NSNumber)?.intValue ?? 0
        XCTAssertEqual(mode & 0o600, 0o600)

        let itemId = item.id
        let raceDestination = root.appendingPathComponent("race-\(loaded.exportAudioFileName)")
        try Data("preexisting".utf8).write(to: raceDestination)
        service.beforeAudioExportCommit = { _ in
            _ = try? service.requestDeletion(itemIDs: [itemId], localOnlyItemIDs: [itemId])
            try? service.finishLocalOnlyDeletions()
        }
        XCTAssertThrowsError(try service.exportLocalReviewAudio(itemId: itemId, to: raceDestination))
        service.beforeAudioExportCommit = nil
        XCTAssertEqual(try Data(contentsOf: raceDestination), Data("preexisting".utf8))
        let strayTemps = try FileManager.default.contentsOfDirectory(atPath: root.path).filter { $0.hasPrefix(".graf-export-") }
        XCTAssertTrue(strayTemps.isEmpty)

        XCTAssertThrowsError(try service.localReviewAudioURL(itemId: item.id))
        XCTAssertThrowsError(try service.exportLocalReviewAudio(itemId: item.id, to: exportDestination))
    }
}
#endif
