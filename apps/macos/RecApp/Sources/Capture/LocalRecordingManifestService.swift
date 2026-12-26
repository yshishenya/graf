import Foundation
import Darwin
import TwoBrainRecShared

public struct LocalRecordingManifestService: Sendable {
    public typealias Clock = @Sendable () -> Date
    typealias BeforeCommit = @Sendable (LocalRecordingManifest, URL) throws -> Void

    private let clock: Clock
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder
    private let beforeCommit: BeforeCommit?

    public init(clock: @escaping Clock = Date.init) {
        self.init(clock: clock, beforeCommit: nil)
    }

    /// Fault injection observes a protected staging file; it cannot replace
    /// the production commit or report a failure after a successful rename.
    init(clock: @escaping Clock = Date.init, beforeCommit: BeforeCommit?) {
        self.clock = clock
        self.beforeCommit = beforeCommit
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        encoder.dateEncodingStrategy = .iso8601
        self.encoder = encoder
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        self.decoder = decoder
    }

    public func activeV5Manifest(
        sessionId: String,
        directoryId: String,
        fileStem: String? = nil,
        startedAt: Date,
        scopeApproval: CaptureScopeApproval? = nil,
        permissions: SystemAudioPermissionSnapshot? = nil,
        microphoneSelection: RecordingMicrophoneSelection? = nil,
        targetMuteCapability: TargetMuteCapability? = nil,
        meetingMuteTruthEvidence: [MeetingMuteTruthEvidence] = [],
        limitationCopyShownAt: Date? = nil
    ) -> LocalRecordingManifest {
        let safeStem = RecordingFileNaming.sanitizeFileStem(fileStem)
        let wavName = safeStem.map { "\($0).wav" } ?? RecordingFileNaming.legacyTranscriptionFileName
        let m4aName = safeStem.map { "\($0).m4a" } ?? RecordingFileNaming.legacyReviewFileName
        let tracks = [
            LocalRecordingTrack(
                trackId: "canonical-media",
                role: .mixedMeetingAudio,
                sourceKind: .canonicalMix,
                mediaScribeField: .mediaFile,
                status: .recording,
                fileName: wavName,
                format: "wav-pcm-s16le",
                sampleRate: CanonicalRecordingWriter.transcriptionSampleRate,
                channelCount: 1,
                bitsPerSample: 16,
                durationMs: 0,
                byteCount: 0,
                frameCount: 0
            ),
            LocalRecordingTrack(
                trackId: "review-playback",
                role: .reviewPlayback,
                sourceKind: .canonicalMix,
                mediaScribeField: .playbackFile,
                status: .recording,
                fileName: m4aName,
                format: "m4a-aac-lc",
                sampleRate: CanonicalRecordingWriter.canonicalSampleRate,
                channelCount: 1,
                durationMs: 0,
                byteCount: 0,
                frameCount: 0
            )
        ]
        let createdAt = clock()
        return LocalRecordingManifest(
            sessionId: sessionId,
            createdAt: createdAt,
            startedAt: startedAt,
            stoppedAt: startedAt,
            status: .active,
            directoryId: directoryId,
            fileStem: safeStem,
            transcriptionReadiness: .degraded,
            tracks: tracks,
            scopeApproval: scopeApproval,
            permissions: permissions,
            microphoneSelection: microphoneSelection,
            meetingMuteTruth: MuteTruthDecision.mvpDecision(
                sessionId: sessionId,
                privacySegments: [],
                targetEvidence: meetingMuteTruthEvidence,
                targetCapability: targetMuteCapability,
                decidedAt: createdAt
            ),
            meetingMuteTruthEvidence: meetingMuteTruthEvidence,
            targetMuteCapability: targetMuteCapability,
            limitationCopyShownAt: limitationCopyShownAt,
            echoProcessor: .webrtcAEC3,
            echoProcessingHealth: EchoProcessingHealth(state: .active)
        )
    }

    /// New capture has one canonical ASR WAV and one playback-only M4A.
    public func v5Manifest(
        sessionId: String,
        directoryId: String,
        fileStem: String? = nil,
        startedAt: Date,
        stoppedAt: Date,
        tracks: [LocalRecordingTrack],
        failureReason: LocalRecordingFailureReason = .none,
        scopeApproval: CaptureScopeApproval? = nil,
        permissions: SystemAudioPermissionSnapshot? = nil,
        microphoneSelection: RecordingMicrophoneSelection? = nil,
        microphoneStream: AppOwnedMicrophoneStreamSession? = nil,
        microphoneStreamHealth: MicrophoneStreamHealth? = nil,
        captureHealth: CaptureHealthSnapshot? = nil,
        privacySegments: [ProductPrivacySegment] = [],
        targetMuteCapability: TargetMuteCapability? = nil,
        meetingMuteTruthEvidence: [MeetingMuteTruthEvidence] = [],
        limitationCopyShownAt: Date? = nil,
        captureFailureCode: String? = nil,
        partialContinuity: Bool = false,
        echoProcessor: EchoProcessorDescriptor,
        echoProcessingHealth: EchoProcessingHealth
    ) -> LocalRecordingManifest {
        // `timeline_misaligned` is a legacy persisted value. Only the explicit
        // partial-continuity path may create it for a new package.
        let persistedFailureReason = failureReason == .timelineMisaligned && !partialContinuity
            ? .captureFailed
            : failureReason
        let durationDifferenceSeconds = Self.v5DurationDifferenceSeconds(tracks: tracks)
        let hasExactV5Artifacts = tracks.count == 2 &&
            Set(tracks.map(\.role)) == Set([.mixedMeetingAudio, .reviewPlayback]) &&
            tracks.first(where: { $0.role == .mixedMeetingAudio })?.isCanonicalTranscriptionArtifact == true &&
            tracks.first(where: { $0.role == .reviewPlayback })?.isReviewPlaybackArtifact == true
        let complete = hasExactV5Artifacts &&
            scopeApproval?.isAcceptedForMeetingRecording == true &&
            permissions?.allowsAcceptedRecording == true &&
            durationDifferenceSeconds <= 0.1 &&
            persistedFailureReason == .none &&
            echoProcessor == .webrtcAEC3 &&
            echoProcessingHealth.permitsNormalPackage
        let status: LocalRecordingSessionStatus = if complete {
            .saved
        } else if Self.isBlockedFailure(persistedFailureReason) {
            .blocked
        } else if partialContinuity {
            .degraded
        } else if persistedFailureReason != .none || tracks.contains(where: { $0.status == .failed }) {
            .failed
        } else {
            .degraded
        }
        let readiness: TranscriptionReadinessState = if complete {
            .ready
        } else if status == .failed {
            .failed
        } else {
            .degraded
        }
        let createdAt = clock()
        let muteTruthDecision = MuteTruthDecision.mvpDecision(
            sessionId: sessionId,
            privacySegments: privacySegments,
            targetEvidence: meetingMuteTruthEvidence,
            targetCapability: targetMuteCapability,
            decidedAt: createdAt
        )

        let resolvedFileStem = RecordingFileNaming.sanitizeFileStem(fileStem) ?? {
            guard let reviewName = tracks.first(where: { $0.role == .reviewPlayback })?.fileName,
                  reviewName.hasSuffix(".m4a"),
                  reviewName != RecordingFileNaming.legacyReviewFileName else {
                return nil
            }
            return RecordingFileNaming.sanitizeFileStem(String(reviewName.dropLast(4)))
        }()

        return LocalRecordingManifest(
            schemaVersion: LocalRecordingManifest.schemaVersion,
            sessionId: sessionId,
            createdAt: createdAt,
            startedAt: startedAt,
            stoppedAt: stoppedAt,
            finalizedAt: stoppedAt,
            status: status,
            directoryId: directoryId,
            fileStem: resolvedFileStem,
            transcriptionReadiness: readiness,
            mediaScribeSourceMode: "single_wav_v1",
            canonicalMixProfile: LocalRecordingManifest.canonicalMixProfileVersion,
            tracks: tracks,
            localDeletionRegistered: false,
            failureReason: complete ? .none : persistedFailureReason,
            captureFailureCode: captureFailureCode,
            durationDifferenceSeconds: durationDifferenceSeconds,
            scopeApproval: scopeApproval,
            permissions: permissions,
            microphoneSelection: microphoneSelection,
            microphoneStream: microphoneStream,
            microphoneStreamHealth: microphoneStreamHealth,
            captureHealth: captureHealth,
            privacySegments: privacySegments,
            meetingMuteTruth: muteTruthDecision,
            meetingMuteTruthEvidence: meetingMuteTruthEvidence,
            targetMuteCapability: targetMuteCapability,
            limitationCopyShownAt: limitationCopyShownAt,
            echoProcessor: echoProcessor,
            echoProcessingHealth: echoProcessingHealth,
            partialContinuity: partialContinuity ? true : nil
        )
    }

    public func write(_ manifest: LocalRecordingManifest, to url: URL) throws {
        let data = try encoder.encode(manifest)
        let temporaryURL = url.deletingLastPathComponent()
            .appendingPathComponent(".manifest-\(UUID().uuidString).tmp")
        defer { try? FileManager.default.removeItem(at: temporaryURL) }
        // All fallible protection, data writes, flushes and closes precede
        // the commit. In particular chmod must not fail *after* acceptance.
        try LocalCustodyFileProtection.write(data, to: temporaryURL)
        let handle = try FileHandle(forWritingTo: temporaryURL)
        do {
            try handle.synchronize()
            try handle.close()
        } catch {
            try? handle.close()
            throw error
        }
        try beforeCommit?(manifest, temporaryURL)
        guard rename(temporaryURL.path, url.path) == 0 else {
            throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        }
        // No throwing operation after this linearization point. This is a
        // process-crash boundary, not a claim about power-loss durability.
    }

    public func read(from url: URL) throws -> LocalRecordingManifest {
        let data = try Data(contentsOf: url)
        let manifest = try decoder.decode(LocalRecordingManifest.self, from: data)
        return normalized(manifest)
    }

    public func normalized(_ manifest: LocalRecordingManifest) -> LocalRecordingManifest {
        guard let captureHealth = manifest.captureHealth else {
            return manifest
        }

        let failureReason = Self.resolveCaptureHealthFailureReason(for: manifest)
        let gateStatus = Self.gateStatus(for: failureReason)
        guard captureHealth.failureReason != failureReason || captureHealth.gateStatus != gateStatus else {
            return manifest
        }

        var normalizedHealth = captureHealth
        normalizedHealth.failureReason = failureReason
        normalizedHealth.gateStatus = gateStatus
        var normalizedManifest = manifest
        normalizedManifest.captureHealth = normalizedHealth
        return normalizedManifest
    }

    private static func resolveCaptureHealthFailureReason(for manifest: LocalRecordingManifest) -> LocalRecordingFailureReason {
        if manifest.failureReason != .none {
            return manifest.failureReason
        }
        if let trackReason = manifest.tracks.first(where: { $0.failureReason != .none })?.failureReason {
            return trackReason
        }
        if let microphoneReason = manifest.microphoneStreamHealth?.failureReason,
           microphoneReason != .none {
            return microphoneReason
        }
        if manifest.tracks.contains(where: { !$0.timelineAligned }) {
            return .timelineMisaligned
        }
        return .none
    }

    private static func gateStatus(for failureReason: LocalRecordingFailureReason) -> CaptureHealthGateStatus {
        switch failureReason {
        case .none:
            .passed
        case .permissionDenied, .scopeUnavailable, .protectedAudioBlocked:
            .blocked
        case .directoryUnavailable, .captureFailed, .writeFailed, .finalizationFailed,
             .timelineMisaligned, .cpuGateFailed, .deviceUnavailable,
             .appClosed:
            .failed
        case .emptyRequiredTrack, .formatNotReady, .silentInput, .noFrames,
             .stoppedBeforeFrames, .unknown:
            .degraded
        }
    }

    private static func isBlockedFailure(_ reason: LocalRecordingFailureReason) -> Bool {
        switch reason {
        case .permissionDenied, .scopeUnavailable, .protectedAudioBlocked:
            return true
        case .none, .directoryUnavailable, .writeFailed, .finalizationFailed,
             .emptyRequiredTrack, .formatNotReady, .timelineMisaligned,
             .silentInput, .noFrames, .captureFailed, .cpuGateFailed,
             .stoppedBeforeFrames, .deviceUnavailable,
             .appClosed, .unknown:
            return false
        }
    }

    private static func v5DurationDifferenceSeconds(tracks: [LocalRecordingTrack]) -> Double {
        guard let media = tracks.first(where: { $0.role == .mixedMeetingAudio }),
              let playback = tracks.first(where: { $0.role == .reviewPlayback })
        else {
            return 0
        }
        return Double(abs(media.durationMs - playback.durationMs)) / 1000
    }

}
