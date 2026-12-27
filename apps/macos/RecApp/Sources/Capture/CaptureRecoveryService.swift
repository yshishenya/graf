import AVFoundation
import Foundation
import TwoBrainRecShared

public enum LocalRecordingRecoveryDisposition: String, Sendable {
    case ready
    case damaged
}

public struct LocalRecordingRecoveryOutcome: Equatable, Sendable {
    public let directoryId: String
    public let disposition: LocalRecordingRecoveryDisposition
    public let manifest: LocalRecordingManifest
}

public final class CaptureRecoveryService {
    public typealias Clock = @Sendable () -> Date

    private let clock: Clock

    public init(clock: @escaping Clock = Date.init) {
        self.clock = clock
    }

    public func recoverIncompleteRecordings(
        in rootURL: URL,
        manifestService: LocalRecordingManifestService = LocalRecordingManifestService()
    ) -> [LocalRecordingRecoveryOutcome] {
        let directories = (try? FileManager.default.contentsOfDirectory(
            at: rootURL,
            includingPropertiesForKeys: [.isDirectoryKey],
            options: [.skipsHiddenFiles]
        )) ?? []
        return directories.compactMap { directory in
            let manifestURL = directory.appendingPathComponent("manifest.json")
            guard let manifest = try? manifestService.read(from: manifestURL),
                  manifest.status == .active
            else {
                return nil
            }
            return recoverIncompleteRecording(
                manifest,
                directoryURL: directory,
                manifestURL: manifestURL,
                manifestService: manifestService
            )
        }
    }

    /// Scans previously finalized/blocked/failed local recording folders and salvages
    /// any package that contains valid captured audio (or a recoverable partial WAV)
    /// so users can save it locally or send it for transcription instead of hitting
    /// a dead end. Never overrides start-acceptance refusals, <30s discards, or healthy saved pairs.
    public func salvageRecoverableRecordings(
        in rootURL: URL,
        manifestService: LocalRecordingManifestService = LocalRecordingManifestService()
    ) -> [LocalRecordingRecoveryOutcome] {
        let directories = (try? FileManager.default.contentsOfDirectory(
            at: rootURL,
            includingPropertiesForKeys: [.isDirectoryKey],
            options: [.skipsHiddenFiles]
        )) ?? []
        return directories.compactMap { directory in
            let manifestURL = directory.appendingPathComponent("manifest.json")
            guard let manifest = try? manifestService.read(from: manifestURL),
                  manifest.status != .active,
                  !manifest.localDeletionRegistered,
                  manifest.shortRecordingDiscarded != true,
                  manifest.startAcceptance != .pending,
                  manifest.externalEgressStarted == false,
                  manifest.transcriptionStarted == false,
                  manifest.scopeApproval?.isAcceptedForMeetingRecording == true,
                  manifest.permissions?.allowsAcceptedRecording == true,
                  manifest.captureFailureCode != "recording_recovery_not_possible",
                  manifest.captureFailureCode != "recording_media_integrity_mismatch",
                  shouldAttemptSalvage(manifest: manifest, directoryURL: directory)
            else {
                return nil
            }
            return salvageStuckRecording(
                manifest,
                directoryURL: directory,
                manifestURL: manifestURL,
                manifestService: manifestService
            )
        }
    }

    private func isNonUploadSafeRescueOnly(_ manifest: LocalRecordingManifest) -> Bool {
        if manifest.echoProcessingHealth?.state == .failed {
            return true
        }
        if let code = manifest.captureFailureCode,
           code.hasPrefix("aec_") || code == "source_overflow" {
            return true
        }
        switch manifest.failureReason {
        case .captureFailed, .deviceUnavailable, .permissionDenied,
             .scopeUnavailable, .protectedAudioBlocked, .cpuGateFailed,
             .directoryUnavailable:
            return true
        case .none, .emptyRequiredTrack, .formatNotReady, .timelineMisaligned,
             .silentInput, .noFrames, .stoppedBeforeFrames, .writeFailed,
             .finalizationFailed, .appClosed, .unknown:
            return false
        }
    }

    private func shouldAttemptSalvage(manifest: LocalRecordingManifest, directoryURL: URL) -> Bool {
        let expectedWavName = resolvedTrackFileName(manifest: manifest, role: .mixedMeetingAudio, ext: "wav")
        let expectedM4aName = resolvedTrackFileName(manifest: manifest, role: .reviewPlayback, ext: "m4a")
        let wavURL = directoryURL.appendingPathComponent(expectedWavName)
        let m4aURL = directoryURL.appendingPathComponent(expectedM4aName)
        let partialURL = directoryURL.appendingPathComponent("meeting-transcription.partial.wav")
        let legacyWavURL = directoryURL.appendingPathComponent(RecordingFileNaming.legacyTranscriptionFileName)
        let hasCandidateWav = Self.isValidTranscriptionWAV(wavURL) ||
            Self.isValidTranscriptionWAV(legacyWavURL) ||
            FileManager.default.fileExists(atPath: partialURL.path)
        let hasValidM4a = Self.isValidReviewAudio(m4aURL, matching: wavURL)
        if !manifest.isV5Package {
            return hasCandidateWav && (manifest.status != .saved || !hasValidM4a)
        }
        if manifest.isComplete || manifest.status == .saved {
            return Self.isValidTranscriptionWAV(wavURL) && !hasValidM4a
        }
        if isNonUploadSafeRescueOnly(manifest) {
            return hasCandidateWav && !hasValidM4a
        }
        let needsFailureRescue = manifest.status == .failed || manifest.status == .blocked ||
            manifest.failureReason == .noFrames || manifest.failureReason == .finalizationFailed
        if needsFailureRescue {
            return hasCandidateWav
        }
        return !hasValidM4a && Self.isValidTranscriptionWAV(wavURL)
    }

    private func salvageStuckRecording(
        _ existing: LocalRecordingManifest,
        directoryURL: URL,
        manifestURL: URL,
        manifestService: LocalRecordingManifestService
    ) -> LocalRecordingRecoveryOutcome? {
        do {
            let preserveOriginalState = existing.status == .saved || existing.isComplete ||
                isNonUploadSafeRescueOnly(existing)
            let recordedMediaTrack = existing.tracks.first(where: { $0.role == .mixedMeetingAudio })
            if existing.status == .saved || existing.isComplete {
                let expectedWavName = resolvedTrackFileName(manifest: existing, role: .mixedMeetingAudio, ext: "wav")
                let expectedWavURL = directoryURL.appendingPathComponent(expectedWavName)
                guard Self.isValidTranscriptionWAV(expectedWavURL),
                      matchesRecordedMediaEvidence(expectedWavURL, recordedTrack: recordedMediaTrack)
                else {
                    let mismatch = mediaIntegrityMismatchManifest(from: existing)
                    try manifestService.write(mismatch, to: manifestURL)
                    return LocalRecordingRecoveryOutcome(
                        directoryId: existing.directoryId,
                        disposition: .damaged,
                        manifest: mismatch
                    )
                }
            }
            let transcriptionURL = try recoverTranscriptionAudio(in: directoryURL, manifest: existing)
            let reviewURL = try recoverReviewAudio(
                in: directoryURL,
                manifest: existing,
                transcriptionURL: transcriptionURL
            )
            if preserveOriginalState {
                let hasRecordedEvidence = recordedMediaTrack.map { !($0.sha256 ?? "").isEmpty } ?? false
                let mediaEvidenceVerified = !hasRecordedEvidence ||
                    matchesRecordedMediaEvidence(transcriptionURL, recordedTrack: recordedMediaTrack)
                guard mediaEvidenceVerified else {
                    let mismatch = mediaIntegrityMismatchManifest(from: existing)
                    try manifestService.write(mismatch, to: manifestURL)
                    return LocalRecordingRecoveryOutcome(
                        directoryId: existing.directoryId,
                        disposition: .damaged,
                        manifest: mismatch
                    )
                }
                let targetTrackStatus: LocalRecordingTrackStatus = existing.status == .saved ? .saved : .failed
                var rebuiltTracks = try recoveredTracks(
                    sessionId: existing.sessionId,
                    transcriptionURL: transcriptionURL,
                    reviewURL: reviewURL,
                    trackStatus: targetTrackStatus,
                    timelineAligned: existing.status == .saved,
                    trackFailureReason: existing.status == .saved ? .none : existing.failureReason
                )
                if let recordedMediaTrack,
                   hasRecordedEvidence,
                   let mediaIndex = rebuiltTracks.firstIndex(where: { $0.role == .mixedMeetingAudio }) {
                    rebuiltTracks[mediaIndex] = recordedMediaTrack
                }
                var updated = existing
                updated.tracks = rebuiltTracks
                try manifestService.write(updated, to: manifestURL)
                removeRecoveryPartials(in: directoryURL)
                return LocalRecordingRecoveryOutcome(
                    directoryId: existing.directoryId,
                    disposition: .ready,
                    manifest: updated
                )
            }
            let tracks = try recoveredTracks(
                sessionId: existing.sessionId,
                transcriptionURL: transcriptionURL,
                reviewURL: reviewURL,
                trackStatus: .degraded,
                timelineAligned: false,
                trackFailureReason: .timelineMisaligned
            )
            let recoveredDurationMs = tracks
                .first(where: { $0.role == .mixedMeetingAudio })?
                .durationMs ?? 0
            let stoppedAt = existing.stoppedAt >= existing.startedAt
                ? existing.stoppedAt
                : existing.startedAt.addingTimeInterval(Double(recoveredDurationMs) / 1_000)
            let privacySegments = finalizedPrivacySegments(
                existing.privacySegments ?? [],
                stoppedAt: stoppedAt,
                startedAt: existing.startedAt
            )
            let preservedEchoHealth = existing.echoProcessingHealth ?? EchoProcessingHealth(
                state: .degraded,
                reason: .sourceStopped,
                processedFrameCount: tracks.first(where: { $0.role == .reviewPlayback })?.frameCount ?? 0
            )
            var salvaged = manifestService.v5Manifest(
                sessionId: existing.sessionId,
                directoryId: existing.directoryId,
                fileStem: existing.fileStem,
                startedAt: existing.startedAt,
                stoppedAt: stoppedAt,
                tracks: tracks,
                failureReason: .timelineMisaligned,
                scopeApproval: existing.scopeApproval,
                permissions: existing.permissions,
                microphoneSelection: existing.microphoneSelection,
                microphoneStream: existing.microphoneStream,
                microphoneStreamHealth: existing.microphoneStreamHealth,
                captureHealth: existing.captureHealth,
                privacySegments: privacySegments,
                targetMuteCapability: existing.targetMuteCapability,
                meetingMuteTruthEvidence: existing.meetingMuteTruthEvidence ?? [],
                limitationCopyShownAt: existing.limitationCopyShownAt,
                captureFailureCode: "recording_salvaged_after_failure",
                partialContinuity: true,
                echoProcessor: existing.echoProcessor ?? .webrtcAEC3,
                echoProcessingHealth: preservedEchoHealth
            )
            salvaged.startAcceptance = existing.startAcceptance
            salvaged.recordingMetadata = existing.recordingMetadata
            try manifestService.write(salvaged, to: manifestURL)
            removeRecoveryPartials(in: directoryURL)
            return LocalRecordingRecoveryOutcome(
                directoryId: existing.directoryId,
                disposition: .ready,
                manifest: salvaged
            )
        } catch {
            return nil
        }
    }

    private func recoverIncompleteRecording(
        _ activeManifest: LocalRecordingManifest,
        directoryURL: URL,
        manifestURL: URL,
        manifestService: LocalRecordingManifestService
    ) -> LocalRecordingRecoveryOutcome {
        if activeManifest.startAcceptance == .pending {
            var blocked = activeManifest
            blocked.status = .blocked
            blocked.transcriptionReadiness = .failed
            blocked.failureReason = .permissionDenied
            blocked.scopeApproval = nil
            blocked.captureFailureCode = "recording_start_not_accepted"
            // Failure leaves the original durable pending checkpoint. Do not
            // repair, rename or remove its audio, even when it is valid.
            try? manifestService.write(blocked, to: manifestURL)
            return LocalRecordingRecoveryOutcome(directoryId: blocked.directoryId,
                disposition: .damaged, manifest: blocked)
        }
        do {
            let transcriptionURL = try recoverTranscriptionAudio(in: directoryURL, manifest: activeManifest)
            let reviewURL = try recoverReviewAudio(
                in: directoryURL,
                manifest: activeManifest,
                transcriptionURL: transcriptionURL
            )
            let tracks = try recoveredTracks(
                sessionId: activeManifest.sessionId,
                transcriptionURL: transcriptionURL,
                reviewURL: reviewURL
            )
            let recoveredDurationMs = tracks
                .first(where: { $0.role == .mixedMeetingAudio })?
                .durationMs ?? 0
            let stoppedAt = recoveredDurationMs > 0
                ? activeManifest.startedAt.addingTimeInterval(Double(recoveredDurationMs) / 1_000)
                : clock()
            let privacySegments = finalizedPrivacySegments(
                activeManifest.privacySegments ?? [],
                stoppedAt: stoppedAt,
                startedAt: activeManifest.startedAt
            )
            var manifest = manifestService.v5Manifest(
                sessionId: activeManifest.sessionId,
                directoryId: activeManifest.directoryId,
                fileStem: activeManifest.fileStem,
                startedAt: activeManifest.startedAt,
                stoppedAt: stoppedAt,
                tracks: tracks,
                scopeApproval: activeManifest.scopeApproval,
                permissions: activeManifest.permissions,
                microphoneSelection: activeManifest.microphoneSelection,
                privacySegments: privacySegments,
                targetMuteCapability: activeManifest.targetMuteCapability,
                meetingMuteTruthEvidence: activeManifest.meetingMuteTruthEvidence ?? [],
                limitationCopyShownAt: activeManifest.limitationCopyShownAt,
                captureFailureCode: "recording_recovered_after_interruption",
                echoProcessor: activeManifest.echoProcessor ?? .webrtcAEC3,
                echoProcessingHealth: EchoProcessingHealth(
                    state: .completed,
                    processedFrameCount: tracks.first(where: { $0.role == .reviewPlayback })?.frameCount ?? 0
                )
            )
            manifest.startAcceptance = activeManifest.startAcceptance
            try manifestService.write(manifest, to: manifestURL)
            removeRecoveryPartials(in: directoryURL)
            return LocalRecordingRecoveryOutcome(
                directoryId: activeManifest.directoryId,
                disposition: .ready,
                manifest: manifest
            )
        } catch {
            let manifest = damagedManifest(from: activeManifest)
            try? manifestService.write(manifest, to: manifestURL)
            return LocalRecordingRecoveryOutcome(
                directoryId: activeManifest.directoryId,
                disposition: .damaged,
                manifest: manifest
            )
        }
    }

    private func resolvedTrackFileName(
        manifest: LocalRecordingManifest,
        role: AudioTrackRole,
        ext: String
    ) -> String {
        if let declared = manifest.tracks.first(where: { $0.role == role })?.fileName,
           RecordingFileNaming.isSafeLocalBasename(declared, expectedExtension: ext) {
            return declared
        }
        if let stem = RecordingFileNaming.sanitizeFileStem(manifest.fileStem) {
            return "\(stem).\(ext)"
        }
        return ext == "wav"
            ? RecordingFileNaming.legacyTranscriptionFileName
            : RecordingFileNaming.legacyReviewFileName
    }

    private func recoverTranscriptionAudio(in directoryURL: URL, manifest: LocalRecordingManifest) throws -> URL {
        let targetName = resolvedTrackFileName(manifest: manifest, role: .mixedMeetingAudio, ext: "wav")
        let finalURL = directoryURL.appendingPathComponent(targetName)
        let legacyURL = directoryURL.appendingPathComponent(RecordingFileNaming.legacyTranscriptionFileName)
        let partialURL = directoryURL.appendingPathComponent("meeting-transcription.partial.wav")
        let candidate: URL
        if FileManager.default.fileExists(atPath: finalURL.path) {
            candidate = finalURL
        } else if FileManager.default.fileExists(atPath: legacyURL.path) {
            candidate = legacyURL
        } else if FileManager.default.fileExists(atPath: partialURL.path) {
            candidate = partialURL
        } else if let discovered = try? FileManager.default.contentsOfDirectory(
            at: directoryURL,
            includingPropertiesForKeys: nil,
            options: [.skipsHiddenFiles]
        ).first(where: {
            $0.lastPathComponent != "meeting-transcription.partial.wav" &&
                RecordingFileNaming.isSafeLocalBasename($0.lastPathComponent, expectedExtension: "wav")
        }) {
            candidate = discovered
        } else {
            candidate = finalURL
        }
        let canTrustValidFinalizedWAV = candidate != partialURL && (
            manifest.status == .saved ||
                manifest.isComplete ||
                isNonUploadSafeRescueOnly(manifest)
        )
        if canTrustValidFinalizedWAV, Self.isValidTranscriptionWAV(candidate) {
            try LocalCustodyFileProtection.apply(to: candidate)
            return candidate
        }
        let attributes = try FileManager.default.attributesOfItem(atPath: candidate.path)
        guard let size = (attributes[.size] as? NSNumber)?.uint64Value,
              size > 44
        else {
            throw CanonicalRecordingWriterError.noFrames
        }
        let dataByteCount = (size - 44) & ~UInt64(1)
        guard dataByteCount > 0, dataByteCount <= UInt64(UInt32.max) else {
            throw CanonicalRecordingWriterError.finalizationFailed
        }
        let handle = try FileHandle(forUpdating: candidate)
        defer { try? handle.close() }
        try handle.truncate(atOffset: 44 + dataByteCount)
        try handle.seek(toOffset: 0)
        try handle.write(contentsOf: CanonicalRecordingWriter.pcm16MonoWAVHeader(
            dataByteCount: UInt32(dataByteCount)
        ))
        try handle.synchronize()
        let destinationURL = candidate == partialURL ? finalURL : candidate
        if candidate != destinationURL {
            try? FileManager.default.removeItem(at: destinationURL)
            try FileManager.default.moveItem(at: candidate, to: destinationURL)
        }
        try LocalCustodyFileProtection.apply(to: destinationURL)
        guard Self.isValidTranscriptionWAV(destinationURL) else {
            throw CanonicalRecordingWriterError.finalizationFailed
        }
        return destinationURL
    }

    private func recoverReviewAudio(
        in directoryURL: URL,
        manifest: LocalRecordingManifest,
        transcriptionURL: URL
    ) throws -> URL {
        let stemFromWav = transcriptionURL.lastPathComponent.hasSuffix(".wav")
            && transcriptionURL.lastPathComponent != RecordingFileNaming.legacyTranscriptionFileName
            ? String(transcriptionURL.lastPathComponent.dropLast(4))
            : nil
        let targetName: String
        if let declared = manifest.tracks.first(where: { $0.role == .reviewPlayback })?.fileName,
           RecordingFileNaming.isSafeLocalBasename(declared, expectedExtension: "m4a") {
            targetName = declared
        } else if let stem = stemFromWav, RecordingFileNaming.sanitizeFileStem(stem) != nil {
            targetName = "\(stem).m4a"
        } else if let stem = RecordingFileNaming.sanitizeFileStem(manifest.fileStem) {
            targetName = "\(stem).m4a"
        } else {
            targetName = RecordingFileNaming.legacyReviewFileName
        }
        let finalURL = directoryURL.appendingPathComponent(targetName)
        let partialURL = directoryURL.appendingPathComponent("meeting-review.partial.m4a")
        if Self.isValidReviewAudio(finalURL, matching: transcriptionURL) {
            return finalURL
        }
        if Self.isValidReviewAudio(partialURL, matching: transcriptionURL) {
            try? FileManager.default.removeItem(at: finalURL)
            try FileManager.default.moveItem(at: partialURL, to: finalURL)
            try LocalCustodyFileProtection.apply(to: finalURL)
            return finalURL
        }
        try? FileManager.default.removeItem(at: finalURL)
        _ = try CanonicalRecordingWriter.rebuildReviewAudio(
            from: transcriptionURL,
            to: finalURL
        )
        guard Self.isValidReviewAudio(finalURL) else {
            throw CanonicalRecordingWriterError.finalizationFailed
        }
        return finalURL
    }

    private func recoveredTracks(
        sessionId: String,
        transcriptionURL: URL,
        reviewURL: URL,
        trackStatus: LocalRecordingTrackStatus = .saved,
        timelineAligned: Bool = true,
        trackFailureReason: LocalRecordingFailureReason = .none
    ) throws -> [LocalRecordingTrack] {
        let transcription = try AVAudioFile(forReading: transcriptionURL)
        let review = try AVAudioFile(forReading: reviewURL)
        let transcriptionFrames = transcription.length
        let reviewFrames = review.length
        let transcriptionBytes = try Self.fileSize(transcriptionURL)
        let reviewBytes = try Self.fileSize(reviewURL)
        let durationMs = Int(Double(transcriptionFrames) / transcription.fileFormat.sampleRate * 1_000)
        return [
            LocalRecordingTrack(
                trackId: "\(sessionId)-canonical-media",
                role: .mixedMeetingAudio,
                sourceKind: .canonicalMix,
                mediaScribeField: .mediaFile,
                status: trackStatus,
                fileName: transcriptionURL.lastPathComponent,
                format: "wav-pcm-s16le",
                sampleRate: transcription.fileFormat.sampleRate,
                channelCount: Int(transcription.fileFormat.channelCount),
                bitsPerSample: 16,
                durationMs: durationMs,
                byteCount: transcriptionBytes,
                sha256: try LocalRecordingWriter.sha256(of: transcriptionURL),
                frameCount: transcriptionFrames,
                timelineAligned: timelineAligned,
                failureReason: trackFailureReason
            ),
            LocalRecordingTrack(
                trackId: "\(sessionId)-review-playback",
                role: .reviewPlayback,
                sourceKind: .canonicalMix,
                mediaScribeField: .playbackFile,
                status: trackStatus,
                fileName: reviewURL.lastPathComponent,
                format: "m4a-aac-lc",
                sampleRate: review.fileFormat.sampleRate,
                channelCount: Int(review.fileFormat.channelCount),
                durationMs: Int(Double(reviewFrames) / review.fileFormat.sampleRate * 1_000),
                byteCount: reviewBytes,
                sha256: try LocalRecordingWriter.sha256(of: reviewURL),
                frameCount: reviewFrames,
                aacPresentationFrameDelta: reviewFrames - (transcriptionFrames * 3),
                timelineAligned: timelineAligned,
                failureReason: trackFailureReason
            )
        ]
    }

    private func matchesRecordedMediaEvidence(
        _ wavURL: URL,
        recordedTrack: LocalRecordingTrack?
    ) -> Bool {
        guard let recordedTrack,
              let recordedSha = recordedTrack.sha256,
              !recordedSha.isEmpty,
              let audioFile = try? AVAudioFile(forReading: wavURL),
              let byteCount = try? Self.fileSize(wavURL),
              let actualSha = try? LocalRecordingWriter.sha256(of: wavURL)
        else {
            return false
        }
        return recordedTrack.byteCount == byteCount &&
            recordedTrack.frameCount == audioFile.length &&
            recordedSha == actualSha
    }

    private func mediaIntegrityMismatchManifest(from existing: LocalRecordingManifest) -> LocalRecordingManifest {
        var manifest = existing
        let stoppedAt = clock()
        manifest.stoppedAt = stoppedAt
        manifest.finalizedAt = stoppedAt
        manifest.status = .failed
        manifest.transcriptionReadiness = .failed
        manifest.failureReason = .finalizationFailed
        manifest.captureFailureCode = "recording_media_integrity_mismatch"
        manifest.tracks = existing.tracks.map { track in
            var failed = track
            failed.status = .failed
            failed.failureReason = .finalizationFailed
            return failed
        }
        return manifest
    }

    private func damagedManifest(from active: LocalRecordingManifest) -> LocalRecordingManifest {
        var manifest = active
        let stoppedAt = clock()
        manifest.stoppedAt = stoppedAt
        manifest.finalizedAt = stoppedAt
        manifest.status = .failed
        manifest.transcriptionReadiness = .failed
        manifest.failureReason = .finalizationFailed
        manifest.captureFailureCode = "recording_recovery_not_possible"
        manifest.tracks = manifest.tracks.map { track in
            var failed = track
            failed.status = .failed
            failed.failureReason = .finalizationFailed
            return failed
        }
        manifest.echoProcessingHealth = EchoProcessingHealth(
            state: .failed,
            reason: .finalizationFailed
        )
        return manifest
    }

    private func removeRecoveryPartials(in directoryURL: URL) {
        for name in ["meeting-transcription.partial.wav", "meeting-review.partial.m4a"] {
            try? FileManager.default.removeItem(at: directoryURL.appendingPathComponent(name))
        }
    }

    private func finalizedPrivacySegments(
        _ segments: [ProductPrivacySegment],
        stoppedAt: Date,
        startedAt: Date
    ) -> [ProductPrivacySegment] {
        let endMonotonicMs = Int(max(0, stoppedAt.timeIntervalSince(startedAt) * 1_000))
        return segments.map { segment in
            guard segment.endedAt == nil else { return segment }
            return segment.finalized(
                endedAt: stoppedAt,
                endMonotonicMs: max(segment.startMonotonicMs, endMonotonicMs),
                treatment: .silenced
            )
        }
    }

    private static func isValidTranscriptionWAV(_ url: URL) -> Bool {
        guard let file = try? AVAudioFile(forReading: url),
              file.length > 0,
              Int(file.fileFormat.sampleRate.rounded()) == Int(CanonicalRecordingWriter.transcriptionSampleRate),
              file.fileFormat.channelCount == 1,
              (file.fileFormat.settings[AVFormatIDKey] as? NSNumber)?.intValue == Int(kAudioFormatLinearPCM) else {
            return false
        }
        return true
    }

    private static func isValidReviewAudio(_ url: URL, matching transcriptionURL: URL? = nil) -> Bool {
        guard let file = try? AVAudioFile(forReading: url) else { return false }
        guard file.length > 0 &&
            Int(file.fileFormat.sampleRate.rounded()) == Int(CanonicalRecordingWriter.canonicalSampleRate) &&
            file.fileFormat.channelCount == 1 &&
            (file.fileFormat.settings[AVFormatIDKey] as? NSNumber)?.intValue == Int(kAudioFormatMPEG4AAC)
        else { return false }
        guard let transcriptionURL,
              let transcription = try? AVAudioFile(forReading: transcriptionURL)
        else { return true }
        let reviewDuration = Double(file.length) / file.fileFormat.sampleRate
        let transcriptionDuration = Double(transcription.length) / transcription.fileFormat.sampleRate
        return abs(reviewDuration - transcriptionDuration) <= 0.1
    }

    private static func fileSize(_ url: URL) throws -> Int64 {
        let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
        return (attributes[.size] as? NSNumber)?.int64Value ?? 0
    }
}
