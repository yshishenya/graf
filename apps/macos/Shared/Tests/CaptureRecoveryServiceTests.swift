import Foundation
@testable import TwoBrainRecAppCore
import TwoBrainRecShared

#if canImport(XCTest)
import XCTest

final class CaptureRecoveryServiceTests: XCTestCase {
    func testRecoveryRepairsCheckpointedWAVRebuildsPlaybackAndIsIdempotent() throws {
        let root = recoveryRoot("repair")
        defer { try? FileManager.default.removeItem(at: root) }
        let directory = try LocalRecordingStore(rootURL: root).createDirectory(sessionId: "repair")
        let service = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 30) })
        try service.write(
            service.activeV5Manifest(
                sessionId: "repair",
                directoryId: directory.directoryId,
                fileStem: directory.fileStem,
                startedAt: Date(timeIntervalSince1970: 10),
                scopeApproval: recoveryScopeApproval(),
                permissions: recoveryPermissions()
            ),
            to: directory.manifestURL
        )
        try writeInterruptedPCM16WAV(
            to: directory.directoryURL.appendingPathComponent("meeting-transcription.partial.wav"),
            frameCount: 16_000,
            declaredFrameCount: 0
        )
        let recovery = CaptureRecoveryService(clock: { Date(timeIntervalSince1970: 40) })

        let first = recovery.recoverIncompleteRecordings(in: root, manifestService: service)
        let second = recovery.recoverIncompleteRecordings(in: root, manifestService: service)

        let outcome = try XCTUnwrap(first.first)
        XCTAssertEqual(first.count, 1)
        XCTAssertEqual(second.count, 0)
        XCTAssertEqual(outcome.disposition, .ready)
        XCTAssertEqual(outcome.manifest.status, .saved)
        XCTAssertEqual(outcome.manifest.captureFailureCode, "recording_recovered_after_interruption")
        XCTAssertTrue(outcome.manifest.isComplete)
        XCTAssertTrue(FileManager.default.fileExists(atPath: directory.transcriptionAudioURL.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: directory.reviewAudioURL.path))
        XCTAssertFalse(FileManager.default.fileExists(
            atPath: directory.directoryURL.appendingPathComponent("meeting-transcription.partial.wav").path
        ))
    }

    func testRecoveryRepairsCheckpointedPartialWAVTailBeyondDeclaredHeaderFrames() throws {
        let root = recoveryRoot("checkpointed-tail")
        defer { try? FileManager.default.removeItem(at: root) }
        let directory = try LocalRecordingStore(rootURL: root).createDirectory(sessionId: "checkpointed-tail")
        let service = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 30) })
        try service.write(
            service.activeV5Manifest(
                sessionId: "checkpointed-tail",
                directoryId: directory.directoryId,
                fileStem: directory.fileStem,
                startedAt: Date(timeIntervalSince1970: 10),
                scopeApproval: recoveryScopeApproval(),
                permissions: recoveryPermissions()
            ),
            to: directory.manifestURL
        )
        // Simulate crash after a 1s checkpoint (16_000 declared frames) with 2.5s (40_000 frames) written.
        try writeInterruptedPCM16WAV(
            to: directory.directoryURL.appendingPathComponent("meeting-transcription.partial.wav"),
            frameCount: 40_000,
            declaredFrameCount: 16_000
        )
        let recovery = CaptureRecoveryService(clock: { Date(timeIntervalSince1970: 40) })

        let outcomes = recovery.recoverIncompleteRecordings(in: root, manifestService: service)

        let outcome = try XCTUnwrap(outcomes.first)
        XCTAssertEqual(outcome.disposition, .ready)
        let mediaTrack = try XCTUnwrap(outcome.manifest.tracks.first(where: { $0.role == .mixedMeetingAudio }))
        XCTAssertEqual(mediaTrack.frameCount, 40_000)
        XCTAssertEqual(mediaTrack.durationMs, 2_500)
        let reviewTrack = try XCTUnwrap(outcome.manifest.tracks.first(where: { $0.role == .reviewPlayback }))
        XCTAssertEqual(reviewTrack.durationMs, 2_500)
    }

    func testRecoveryClassifiesEmptyInterruptedPackageAsDamagedOnce() throws {
        let root = recoveryRoot("damaged")
        defer { try? FileManager.default.removeItem(at: root) }
        let directory = try LocalRecordingStore(rootURL: root).createDirectory(sessionId: "damaged")
        let service = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 30) })
        try service.write(
            service.activeV5Manifest(
                sessionId: "damaged",
                directoryId: directory.directoryId,
                startedAt: Date(timeIntervalSince1970: 10),
                scopeApproval: recoveryScopeApproval(),
                permissions: recoveryPermissions()
            ),
            to: directory.manifestURL
        )
        try Data(repeating: 0, count: 44).write(
            to: directory.directoryURL.appendingPathComponent("meeting-transcription.partial.wav")
        )
        let recovery = CaptureRecoveryService(clock: { Date(timeIntervalSince1970: 40) })

        let first = recovery.recoverIncompleteRecordings(in: root, manifestService: service)
        let second = recovery.recoverIncompleteRecordings(in: root, manifestService: service)

        let outcome = try XCTUnwrap(first.first)
        XCTAssertEqual(first.count, 1)
        XCTAssertEqual(second.count, 0)
        XCTAssertEqual(outcome.disposition, .damaged)
        XCTAssertEqual(outcome.manifest.status, .failed)
        XCTAssertEqual(outcome.manifest.captureFailureCode, "recording_recovery_not_possible")
        XCTAssertEqual(outcome.manifest.transcriptionReadiness, .failed)
    }

    func testRecoverySalvagesFailedPackageWithValidWAVAndRebuildsM4A() throws {
        let root = recoveryRoot("salvage-failed")
        defer { try? FileManager.default.removeItem(at: root) }
        let directory = try LocalRecordingStore(rootURL: root).createDirectory(
            sessionId: "salvage-failed",
            startedAt: Date(timeIntervalSince1970: 1_782_473_400),
            contextLabel: "Запись клиента"
        )
        let service = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 1_782_473_460) })
        let failedManifest = service.v5Manifest(
            sessionId: "salvage-failed",
            directoryId: directory.directoryId,
            fileStem: directory.fileStem,
            startedAt: Date(timeIntervalSince1970: 1_782_473_400),
            stoppedAt: Date(timeIntervalSince1970: 1_782_473_440),
            tracks: [],
            failureReason: .noFrames,
            scopeApproval: recoveryScopeApproval(),
            permissions: recoveryPermissions(),
            captureFailureCode: "missing_required_source",
            echoProcessor: .webrtcAEC3,
            echoProcessingHealth: EchoProcessingHealth(state: .degraded, reason: .sourceStopped)
        )
        try service.write(failedManifest, to: directory.manifestURL)
        // Simulate an interrupted package that kept valid 5s of 16 kHz WAV without finalized .m4a.
        try writeInterruptedPCM16WAV(
            to: directory.transcriptionAudioURL,
            frameCount: 80_000,
            declaredFrameCount: 80_000
        )

        let recovery = CaptureRecoveryService(clock: { Date(timeIntervalSince1970: 1_782_473_470) })
        let salvaged = recovery.salvageRecoverableRecordings(in: root, manifestService: service)
        let outcome = try XCTUnwrap(salvaged.first)

        XCTAssertEqual(salvaged.count, 1)
        XCTAssertEqual(outcome.manifest.status, .degraded)
        XCTAssertEqual(outcome.manifest.transcriptionReadiness, .degraded)
        XCTAssertEqual(outcome.manifest.captureFailureCode, "recording_salvaged_after_failure")
        XCTAssertEqual(outcome.manifest.partialContinuity, true)
        XCTAssertTrue(FileManager.default.fileExists(atPath: directory.reviewAudioURL.path))
        XCTAssertEqual(
            outcome.manifest.tracks.first(where: { $0.role == .reviewPlayback })?.fileName,
            directory.reviewAudioURL.lastPathComponent
        )

        // Second pass must be idempotent once salvaged.
        XCTAssertTrue(recovery.salvageRecoverableRecordings(in: root, manifestService: service).isEmpty)
    }

    func testRecoverySalvageSkipsPendingOrEmptyFailedPackages() throws {
        let root = recoveryRoot("salvage-skip")
        defer { try? FileManager.default.removeItem(at: root) }
        let directory = try LocalRecordingStore(rootURL: root).createDirectory(sessionId: "salvage-skip")
        let service = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 30) })
        var pending = service.v5Manifest(
            sessionId: "salvage-skip",
            directoryId: directory.directoryId,
            fileStem: directory.fileStem,
            startedAt: Date(timeIntervalSince1970: 10),
            stoppedAt: Date(timeIntervalSince1970: 20),
            tracks: [],
            failureReason: .captureFailed,
            scopeApproval: recoveryScopeApproval(),
            permissions: recoveryPermissions(),
            captureFailureCode: "start_not_accepted",
            echoProcessor: .webrtcAEC3,
            echoProcessingHealth: EchoProcessingHealth(state: .failed)
        )
        pending.startAcceptance = LocalRecordingStartAcceptance.pending
        try service.write(pending, to: directory.manifestURL)
        try writeInterruptedPCM16WAV(
            to: directory.transcriptionAudioURL,
            frameCount: 32_000,
            declaredFrameCount: 32_000
        )

        let recovery = CaptureRecoveryService(clock: { Date(timeIntervalSince1970: 40) })
        XCTAssertTrue(recovery.salvageRecoverableRecordings(in: root, manifestService: service).isEmpty)
    }

    func testRecoverySalvageSkipsLocallyDeletedPackagesAndPreservesAECFailures() throws {
        let root = recoveryRoot("salvage-aec-deleted")
        defer { try? FileManager.default.removeItem(at: root) }
        let service = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 1_782_473_500) })

        let deletedDir = try LocalRecordingStore(rootURL: root).createDirectory(sessionId: "salvage-deleted")
        var deletedManifest = service.v5Manifest(
            sessionId: "salvage-deleted",
            directoryId: deletedDir.directoryId,
            fileStem: deletedDir.fileStem,
            startedAt: Date(timeIntervalSince1970: 1_782_473_400),
            stoppedAt: Date(timeIntervalSince1970: 1_782_473_440),
            tracks: [],
            failureReason: .noFrames,
            scopeApproval: recoveryScopeApproval(),
            permissions: recoveryPermissions(),
            captureFailureCode: "missing_required_source",
            echoProcessor: .webrtcAEC3,
            echoProcessingHealth: EchoProcessingHealth(state: .degraded, reason: .sourceStopped)
        )
        deletedManifest.localDeletionRegistered = true
        try service.write(deletedManifest, to: deletedDir.manifestURL)
        try writeInterruptedPCM16WAV(
            to: deletedDir.transcriptionAudioURL,
            frameCount: 32_000,
            declaredFrameCount: 32_000
        )

        let aecDir = try LocalRecordingStore(rootURL: root).createDirectory(sessionId: "salvage-aec")
        let aecManifest = service.v5Manifest(
            sessionId: "salvage-aec",
            directoryId: aecDir.directoryId,
            fileStem: aecDir.fileStem,
            startedAt: Date(timeIntervalSince1970: 1_782_473_400),
            stoppedAt: Date(timeIntervalSince1970: 1_782_473_440),
            tracks: [],
            failureReason: .captureFailed,
            scopeApproval: recoveryScopeApproval(),
            permissions: recoveryPermissions(),
            captureFailureCode: "aec_capture_failed",
            echoProcessor: .webrtcAEC3,
            echoProcessingHealth: EchoProcessingHealth(state: .failed, reason: .processCaptureFailed)
        )
        try service.write(aecManifest, to: aecDir.manifestURL)
        try writeInterruptedPCM16WAV(
            to: aecDir.transcriptionAudioURL,
            frameCount: 48_000,
            declaredFrameCount: 48_000
        )

        let recovery = CaptureRecoveryService(clock: { Date(timeIntervalSince1970: 1_782_473_510) })
        let outcomes = recovery.salvageRecoverableRecordings(in: root, manifestService: service)
        XCTAssertEqual(outcomes.map(\.directoryId), [aecDir.directoryId])
        let aecOutcome = try XCTUnwrap(outcomes.first)
        XCTAssertEqual(aecOutcome.manifest.status, .failed)
        XCTAssertEqual(aecOutcome.manifest.failureReason, .captureFailed)
        XCTAssertEqual(aecOutcome.manifest.captureFailureCode, "aec_capture_failed")
        XCTAssertEqual(aecOutcome.manifest.echoProcessingHealth?.state, .failed)
        XCTAssertTrue(FileManager.default.fileExists(atPath: aecDir.reviewAudioURL.path))
        XCTAssertTrue(recovery.salvageRecoverableRecordings(in: root, manifestService: service).isEmpty)
        XCTAssertTrue(try service.read(from: deletedDir.manifestURL).localDeletionRegistered)
    }

    func testRecoverySalvageRefusesToReblessSavedPackageWhenWAVHashMismatches() throws {
        let root = recoveryRoot("salvage-tampered-saved")
        defer { try? FileManager.default.removeItem(at: root) }
        let service = LocalRecordingManifestService(clock: { Date(timeIntervalSince1970: 1_782_473_600) })
        let directory = try LocalRecordingStore(rootURL: root).createDirectory(
            sessionId: "salvage-tampered-saved",
            startedAt: Date(timeIntervalSince1970: 1_782_473_500),
            contextLabel: "Целостность"
        )
        try writeInterruptedPCM16WAV(
            to: directory.transcriptionAudioURL,
            frameCount: 16_000,
            declaredFrameCount: 16_000
        )
        let originalBytes = try FileManager.default.attributesOfItem(atPath: directory.transcriptionAudioURL.path)[.size] as? Int64 ?? 0
        let expectedSha = String(repeating: "a", count: 64)
        var savedManifest = service.v5Manifest(
            sessionId: "salvage-tampered-saved",
            directoryId: directory.directoryId,
            fileStem: directory.fileStem,
            startedAt: Date(timeIntervalSince1970: 1_782_473_500),
            stoppedAt: Date(timeIntervalSince1970: 1_782_473_520),
            tracks: [
                LocalRecordingTrack(
                    trackId: "salvage-tampered-saved-canonical-media",
                    role: .mixedMeetingAudio,
                    sourceKind: .canonicalMix,
                    mediaScribeField: .mediaFile,
                    status: .saved,
                    fileName: directory.transcriptionAudioURL.lastPathComponent,
                    format: "wav-pcm-s16le",
                    sampleRate: 16_000,
                    channelCount: 1,
                    bitsPerSample: 16,
                    durationMs: 1_000,
                    byteCount: originalBytes,
                    sha256: expectedSha,
                    frameCount: 16_000,
                    timelineAligned: true,
                    failureReason: .none
                )
            ],
            failureReason: .none,
            scopeApproval: recoveryScopeApproval(),
            permissions: recoveryPermissions(),
            echoProcessor: .webrtcAEC3,
            echoProcessingHealth: EchoProcessingHealth(state: .completed)
        )
        savedManifest.status = .saved
        savedManifest.transcriptionReadiness = .ready
        try service.write(savedManifest, to: directory.manifestURL)

        let recovery = CaptureRecoveryService(clock: { Date(timeIntervalSince1970: 1_782_473_610) })
        let outcomes = recovery.salvageRecoverableRecordings(in: root, manifestService: service)
        let outcome = try XCTUnwrap(outcomes.first)

        XCTAssertEqual(outcome.disposition, .damaged)
        XCTAssertEqual(outcome.manifest.status, .failed)
        XCTAssertEqual(outcome.manifest.captureFailureCode, "recording_media_integrity_mismatch")
        XCTAssertEqual(
            outcome.manifest.tracks.first(where: { $0.role == .mixedMeetingAudio })?.sha256,
            expectedSha
        )
        XCTAssertFalse(outcome.manifest.isComplete)
        XCTAssertTrue(recovery.salvageRecoverableRecordings(in: root, manifestService: service).isEmpty)
    }
}

private func recoveryRoot(_ name: String) -> URL {
    FileManager.default.temporaryDirectory
        .appendingPathComponent("capture-recovery-\(name)-\(UUID().uuidString)", isDirectory: true)
}

private func writeInterruptedPCM16WAV(
    to url: URL,
    frameCount: Int,
    declaredFrameCount: Int
) throws {
    var data = Data(repeating: 0, count: 44)
    for _ in 0..<frameCount {
        var sample = Int16(2_000).littleEndian
        withUnsafeBytes(of: &sample) { data.append(contentsOf: $0) }
    }
    let declaredBytes = UInt32(declaredFrameCount * 2)
    data.replaceSubrange(0..<44, with: recoveryWAVHeader(dataByteCount: declaredBytes))
    try data.write(to: url)
}

private func recoveryWAVHeader(dataByteCount: UInt32) -> Data {
    var data = Data()
    data.append(contentsOf: [0x52, 0x49, 0x46, 0x46])
    data.recoveryAppendLE(UInt32(36) + dataByteCount)
    data.append(contentsOf: [0x57, 0x41, 0x56, 0x45])
    data.append(contentsOf: [0x66, 0x6d, 0x74, 0x20])
    data.recoveryAppendLE(UInt32(16))
    data.recoveryAppendLE(UInt16(1))
    data.recoveryAppendLE(UInt16(1))
    data.recoveryAppendLE(UInt32(16_000))
    data.recoveryAppendLE(UInt32(32_000))
    data.recoveryAppendLE(UInt16(2))
    data.recoveryAppendLE(UInt16(16))
    data.append(contentsOf: [0x64, 0x61, 0x74, 0x61])
    data.recoveryAppendLE(dataByteCount)
    return data
}

private extension Data {
    mutating func recoveryAppendLE<T: FixedWidthInteger>(_ value: T) {
        var value = value.littleEndian
        Swift.withUnsafeBytes(of: &value) { append(contentsOf: $0) }
    }
}

private func recoveryScopeApproval() -> CaptureScopeApproval {
    CaptureScopeApproval(
        scopeApprovalId: "recovery-scope",
        scopeKind: .display,
        sourceDisplayName: "Synthetic Meeting",
        approvedAt: Date(timeIntervalSince1970: 9),
        approvalMode: .userConfirmedSuggestedScope,
        eligibleReason: .manualMeetingScope
    )
}

private func recoveryPermissions() -> SystemAudioPermissionSnapshot {
    SystemAudioPermissionSnapshot(
        microphone: .granted,
        systemAudio: .granted,
        evaluatedAt: Date(timeIntervalSince1970: 9)
    )
}
#endif
