import AVFoundation
import CryptoKit
import Foundation
import TwoBrainRecShared

/// Active v5 capture path. It drains independent PTS-bearing source batches and
/// delegates ordering, gaps and mixing to `RecordingAudioTimeline`; it never
/// pairs samples by FIFO position or pads them to a wall-clock stop time.
public final class LocalRecordingWriter: @unchecked Sendable {
    private static let drainInterval = DispatchTimeInterval.milliseconds(10)
    /// A live tick is deliberately bounded so a burst cannot monopolize the
    /// capture queue. Stop uses a larger per-source bound and fails closed only
    /// when the source is still producing beyond that finite drain.
    private static let maximumTotalBatchesPerLiveDrain = 128
    // Keep finalization responsive even when a broken source ignores the stop
    // boundary.  1,024 batches still covers a bounded burst of several dozen
    // seconds at the writer frame limit while keeping the fail-closed path
    // comfortably below the user-visible stop budget.
    private static let maximumBatchesAtStop = 1_024
    private static let batchFrameLimit = 8_192

    private let store: LocalRecordingStore
    private let manifestService: LocalRecordingManifestService
    private let microphoneSampleSourceFactory: @Sendable () -> TimestampedLocalRecordingSampleSource?
    private let incomingSampleSourceFactory: @Sendable () -> TimestampedLocalRecordingSampleSource?
    private let recordMicrophone: Bool
    private let maximumRecordingDurationSeconds: Int
    private let diagnosticLogger: (@Sendable (String) -> Void)?
    private let queue = DispatchQueue(label: "pro.2brain.graf.v5-local-recording-writer", qos: .userInitiated)
    private let interruptionLock = NSLock()
    private var interruptionRequested = false

    /// May interrupt an in-flight Stop without waiting behind its writer queue.
    public func preserveRecordingForInterruption() {
        interruptionLock.withLock { interruptionRequested = true }
    }

    private var active: V5ActiveRecording?
    private var lastFinalizedManifest: LocalRecordingManifest?

    public init(
        store: LocalRecordingStore = LocalRecordingStore(),
        manifestService: LocalRecordingManifestService = LocalRecordingManifestService(),
        microphoneSampleSourceFactory: @escaping @Sendable () -> TimestampedLocalRecordingSampleSource? = { nil },
        incomingSampleSourceFactory: @escaping @Sendable () -> TimestampedLocalRecordingSampleSource? = { nil },
        recordMicrophone: Bool = true,
        maximumRecordingDurationSeconds: Int = LocalRecordingManifest.maximumRecordingDurationSeconds,
        diagnosticLogger: (@Sendable (String) -> Void)? = nil
    ) {
        self.store = store
        self.manifestService = manifestService
        self.microphoneSampleSourceFactory = microphoneSampleSourceFactory
        self.incomingSampleSourceFactory = incomingSampleSourceFactory
        self.recordMicrophone = recordMicrophone
        self.maximumRecordingDurationSeconds = max(1, maximumRecordingDurationSeconds)
        self.diagnosticLogger = diagnosticLogger
    }

    public var isRecording: Bool {
        queue.sync { active != nil }
    }

    public func isRecordingAsync() async -> Bool {
        await withCheckedContinuation { continuation in
            queue.async { continuation.resume(returning: self.active != nil) }
        }
    }

    public func currentLevels(now: Date = Date()) -> LiveRecordingLevels {
        queue.sync { levelsOnQueue(now: now) }
    }

    public func currentLevelsAsync(now: Date = Date()) async -> LiveRecordingLevels {
        await withCheckedContinuation { continuation in
            queue.async { continuation.resume(returning: self.levelsOnQueue(now: now)) }
        }
    }

    public func start(
        sessionId: String,
        startedAt: Date,
        fileStem: String? = nil,
        scopeApproval: CaptureScopeApproval? = nil,
        permissions: SystemAudioPermissionSnapshot? = nil,
        microphoneSelection: RecordingMicrophoneSelection? = nil,
        targetMuteCapability: TargetMuteCapability? = nil,
        meetingMuteTruthEvidence: [MeetingMuteTruthEvidence] = [],
        limitationCopyShownAt: Date? = nil,
        requiresStartAcceptance: Bool = false
    ) throws -> LocalRecordingDirectory {
        return try queue.sync {
            try startOnQueue(
                sessionId: sessionId,
                startedAt: startedAt,
                fileStem: fileStem,
                scopeApproval: scopeApproval,
                permissions: permissions,
                microphoneSelection: microphoneSelection,
                targetMuteCapability: targetMuteCapability,
                meetingMuteTruthEvidence: meetingMuteTruthEvidence,
                limitationCopyShownAt: limitationCopyShownAt,
                requiresStartAcceptance: requiresStartAcceptance
            )
        }
    }

    public func startAsync(
        sessionId: String,
        startedAt: Date,
        fileStem: String? = nil,
        scopeApproval: CaptureScopeApproval? = nil,
        permissions: SystemAudioPermissionSnapshot? = nil,
        microphoneSelection: RecordingMicrophoneSelection? = nil,
        targetMuteCapability: TargetMuteCapability? = nil,
        meetingMuteTruthEvidence: [MeetingMuteTruthEvidence] = [],
        limitationCopyShownAt: Date? = nil,
        requiresStartAcceptance: Bool = false
    ) async throws -> LocalRecordingDirectory {
        return try await withCheckedThrowingContinuation { continuation in
            queue.async {
                do {
                    continuation.resume(returning: try self.startOnQueue(
                        sessionId: sessionId,
                        startedAt: startedAt,
                        fileStem: fileStem,
                        scopeApproval: scopeApproval,
                        permissions: permissions,
                        microphoneSelection: microphoneSelection,
                        targetMuteCapability: targetMuteCapability,
                        meetingMuteTruthEvidence: meetingMuteTruthEvidence,
                        limitationCopyShownAt: limitationCopyShownAt,
                        requiresStartAcceptance: requiresStartAcceptance
                    ))
                } catch {
                    continuation.resume(throwing: error)
                }
            }
        }
    }

    /// Deliberately synchronous: callers can validate their MainActor decision
    /// and commit the same session without a new cancellation suspension.
    public func acceptStart(sessionId: String) throws {
        try queue.sync {
            guard let active, active.sessionId == sessionId else {
                throw LocalRecordingWriterError.notRecording
            }
            guard active.startAcceptance == .pending else { return }
            var manifest = try manifestService.read(from: active.directory.manifestURL)
            guard manifest.sessionId == sessionId,
                  manifest.directoryId == active.directory.directoryId,
                  manifest.status == .active, manifest.startAcceptance == .pending else {
                throw LocalRecordingWriterError.notRecording
            }
            manifest.startAcceptance = .accepted
            manifest.scopeApproval = active.scopeApproval
            try manifestService.write(manifest, to: active.directory.manifestURL)
            active.startAcceptance = .accepted
        }
    }

    public func pausePrivacyAsync(startedAt: Date = Date()) async throws {
        try await withCheckedThrowingContinuation { continuation in
            queue.async {
                do {
                    try self.pausePrivacyOnQueue(startedAt: startedAt)
                    continuation.resume()
                } catch {
                    continuation.resume(throwing: error)
                }
            }
        }
    }

    public func resumePrivacyAsync(endedAt: Date = Date()) async throws {
        try await withCheckedThrowingContinuation { continuation in
            queue.async {
                do {
                    try self.resumePrivacyOnQueue(endedAt: endedAt)
                    continuation.resume()
                } catch {
                    continuation.resume(throwing: error)
                }
            }
        }
    }

    public func stop(
        stoppedAt: Date = Date(),
        failureReason: LocalRecordingFailureReason = .none,
        stopReason: RecordingStopReason? = nil
    ) throws -> LocalRecordingManifest {
        try queue.sync { try stopOnQueue(stoppedAt: stoppedAt, failureReason: failureReason, stopReason: stopReason) }
    }

    public func stopAsync(
        stoppedAt: Date = Date(),
        failureReason: LocalRecordingFailureReason = .none,
        stopReason: RecordingStopReason? = nil
    ) async throws -> LocalRecordingManifest {
        try await withCheckedThrowingContinuation { continuation in
            queue.async {
                do {
                    continuation.resume(returning: try self.stopOnQueue(
                        stoppedAt: stoppedAt,
                        failureReason: failureReason,
                        stopReason: stopReason
                    ))
                } catch {
                    continuation.resume(throwing: error)
                }
            }
        }
    }

    public func currentDirectoryURL() -> URL? {
        queue.sync { active?.directory.directoryURL }
    }

    public func currentDirectoryURLAsync() async -> URL? {
        await withCheckedContinuation { continuation in
            queue.async { continuation.resume(returning: self.active?.directory.directoryURL) }
        }
    }

    private func startOnQueue(
        sessionId: String,
        startedAt: Date,
        fileStem: String?,
        scopeApproval: CaptureScopeApproval?,
        permissions: SystemAudioPermissionSnapshot?,
        microphoneSelection: RecordingMicrophoneSelection?,
        targetMuteCapability: TargetMuteCapability?,
        meetingMuteTruthEvidence: [MeetingMuteTruthEvidence],
        limitationCopyShownAt: Date?,
        requiresStartAcceptance: Bool
    ) throws -> LocalRecordingDirectory {
        guard active == nil else { throw LocalRecordingWriterError.alreadyRecording }
        lastFinalizedManifest = nil
        interruptionLock.withLock { interruptionRequested = false }
        let rawContextLabel = scopeApproval?.sourceDisplayName
        let resolvedContextLabel = rawContextLabel == "Current display/system audio" ? nil : rawContextLabel
        let directory: LocalRecordingDirectory
        do {
            directory = try store.createDirectory(
                sessionId: sessionId,
                fileStem: fileStem,
                startedAt: startedAt,
                contextLabel: resolvedContextLabel
            )
        } catch {
            throw LocalRecordingWriterError.directoryUnavailable
        }

        do {
            let rawMicrophoneSource = recordMicrophone ? microphoneSampleSourceFactory() : nil
            let privacySource = rawMicrophoneSource.map { PrivacySuppressingSampleSource(base: $0) }
            let microphoneSource = privacySource ?? rawMicrophoneSource
            let incomingSource = incomingSampleSourceFactory()
            let canonicalWriter = try CanonicalRecordingWriter(directory: directory)
            let echoProcessor = try RecordingEchoProcessor()
            let timelineConfiguration = RecordingAudioTimelineConfiguration(
                maximumOutputFrames: Int64(maximumRecordingDurationSeconds) * Int64(RecordingAudioTimeline.canonicalSampleRate)
            )
            let timeline = RecordingAudioTimeline(
                configuration: timelineConfiguration,
                diagnosticLogger: diagnosticLogger,
                echoProcessor: echoProcessor
            ) { [canonicalWriter] chunk in
                try canonicalWriter.append(chunk)
            }
            var initialManifest = manifestService.activeV5Manifest(
                    sessionId: sessionId,
                    directoryId: directory.directoryId,
                    fileStem: directory.fileStem,
                    startedAt: startedAt,
                    scopeApproval: requiresStartAcceptance ? nil : scopeApproval,
                    permissions: permissions,
                    microphoneSelection: microphoneSelection,
                    targetMuteCapability: targetMuteCapability,
                    meetingMuteTruthEvidence: meetingMuteTruthEvidence,
                    limitationCopyShownAt: limitationCopyShownAt
                )
            initialManifest.startAcceptance = requiresStartAcceptance ? .pending : .accepted
            try manifestService.write(initialManifest, to: directory.manifestURL)
            let timer = DispatchSource.makeTimerSource(queue: queue)
            let active = V5ActiveRecording(
                sessionId: sessionId,
                startedAt: startedAt,
                directory: directory,
                canonicalWriter: canonicalWriter,
                timeline: timeline,
                echoProcessor: echoProcessor,
                microphoneSource: microphoneSource,
                incomingSource: incomingSource,
                privacySource: privacySource,
                scopeApproval: scopeApproval,
                permissions: permissions,
                microphoneSelection: microphoneSelection,
                targetMuteCapability: targetMuteCapability,
                meetingMuteTruthEvidence: meetingMuteTruthEvidence,
                limitationCopyShownAt: limitationCopyShownAt,
                recordMicrophone: recordMicrophone,
                startAcceptance: initialManifest.startAcceptance ?? .pending
            )
            if recordMicrophone && microphoneSource == nil {
                active.recordFailure(.deviceUnavailable)
            }
            if incomingSource == nil {
                active.recordFailure(.deviceUnavailable)
            }
            timer.schedule(deadline: .now(), repeating: Self.drainInterval)
            timer.setEventHandler { [weak self, weak active] in
                guard let self, let active, self.active === active else { return }
                self.drainAvailable(
                    for: active,
                    maximumBatchesPerSource: Self.maximumTotalBatchesPerLiveDrain / 2,
                    failWhenLimitIsReached: false
                )
            }
            self.active = active
            active.timer = timer
            timer.resume()
            return directory
        } catch is RecordingEchoProcessorError {
            try? FileManager.default.removeItem(at: directory.directoryURL)
            throw LocalRecordingWriterError.echoProcessorUnavailable
        } catch {
            try? FileManager.default.removeItem(at: directory.directoryURL)
            throw LocalRecordingWriterError.directoryUnavailable
        }
    }

    private func stopOnQueue(
        stoppedAt: Date,
        failureReason: LocalRecordingFailureReason,
        stopReason: RecordingStopReason?
    ) throws -> LocalRecordingManifest {
        guard let active else {
            if let lastFinalizedManifest {
                return lastFinalizedManifest
            }
            throw LocalRecordingWriterError.notRecording
        }
        active.timer?.cancel()
        finalizePrivacySegment(for: active, endedAt: stoppedAt)
        defer { self.active = nil }

        if !active.reachedMaximumDuration {
            drainAvailable(
                for: active,
                maximumBatchesPerSource: Self.maximumBatchesAtStop,
                failWhenLimitIsReached: true
            )
        }
        var artifact: CanonicalRecordingArtifact?
        if active.terminalFailureReason == nil, failureReason == .none {
            do {
                try active.timeline.finish()
                artifact = try active.canonicalWriter.finish()
                if active.timeline.metrics.microphoneStoppedDuringCapture {
                    active.recordFailure(.timelineMisaligned, code: "microphone_disconnected_continued_system_audio")
                } else if active.timeline.metrics.microphoneGapDegraded {
                    active.recordFailure(.timelineMisaligned, code: "microphone_gap_bridged_degraded")
                }
            } catch {
                // The timeline may have already emitted a valid prefix before
                // a bad source boundary. Keep that prefix and describe the
                // failure instead of deleting it.
                active.recordFailure(
                    Self.failureReason(
                        for: error,
                        hasOutput: active.timeline.metrics.outputFrameCount > 0
                    ),
                    code: Self.failureCode(for: error)
                )
                _ = active.timeline.finishPreservingAvailableAudio()
                artifact = active.canonicalWriter.finishPreservingAudio()
            }
        } else {
            if active.terminalFailureReason == nil {
                do {
                    try active.timeline.finish()
                } catch {
                    active.recordFailure(
                        Self.failureReason(
                            for: error,
                            hasOutput: active.timeline.metrics.outputFrameCount > 0
                        ),
                        code: Self.failureCode(for: error)
                    )
                    _ = active.timeline.finishPreservingAvailableAudio()
                }
            } else {
                _ = active.timeline.finishPreservingAvailableAudio()
            }
            artifact = active.canonicalWriter.finishPreservingAudio()
        }
        if artifact == nil, active.terminalFailureReason == nil {
            active.recordFailure(.finalizationFailed, code: "canonical_artifact_unavailable")
        }
        let resolvedFailure = failureReason != .none
            ? failureReason
            : active.terminalFailureReason ?? .none

        let partialContinuity = failureReason == .none
            && active.terminalFailureReason == .timelineMisaligned
            && active.timeline.metrics.outputFrameCount > 0
            && artifact != nil
        let tracks: [LocalRecordingTrack]
        tracks = makeTracks(
            for: active,
            artifact: artifact,
            failureReason: resolvedFailure,
            partialContinuity: partialContinuity
        )

        let microphoneStream = microphoneStream(for: active, stoppedAt: stoppedAt)
        let microphoneHealth = microphoneStream.map { stream in
            MicrophoneStreamHealth(
                gateStatus: stream.frameCount > 0 && stream.failureReason == .none ? .passed : .failed,
                failureReason: stream.failureReason,
                framesObserved: stream.frameCount > 0,
                timingConfidence: stream.frameCount > 0 ? .usable : .missing,
                silenceStatus: stream.frameCount > 0 ? .audible : .unknown,
                lastLevel: active.lastMicrophoneLevel,
                lastLevelAt: active.lastMicrophoneFrameAt,
                cleanupReadiness: stream.frameCount > 0 ? .readyForFutureProcessing : .unproven,
                evidenceCodes: stream.frameCount > 0 ? ["app_owned_pts_capture"] : ["no_timestamped_mic_frames"]
            )
        }
        var manifest = manifestService.v5Manifest(
            sessionId: active.sessionId,
            directoryId: active.directory.directoryId,
            fileStem: active.directory.fileStem,
            startedAt: active.startedAt,
            stoppedAt: stoppedAt,
            tracks: tracks,
            failureReason: failureReason != .none ? failureReason : active.terminalFailureReason ?? resolvedFailure,
            scopeApproval: active.startAcceptance == .accepted ? active.scopeApproval : nil,
            permissions: active.permissions,
            microphoneSelection: active.microphoneSelection,
            microphoneStream: microphoneStream,
            microphoneStreamHealth: microphoneHealth,
            privacySegments: active.privacySegments,
            targetMuteCapability: active.targetMuteCapability,
            meetingMuteTruthEvidence: active.meetingMuteTruthEvidence,
            limitationCopyShownAt: active.limitationCopyShownAt,
            captureFailureCode: active.terminalFailureCode,
            partialContinuity: partialContinuity,
            echoProcessor: .webrtcAEC3,
            echoProcessingHealth: echoProcessingHealth(
                for: active,
                failureReason: resolvedFailure,
                artifactAvailable: artifact != nil
            )
        )
        manifest.startAcceptance = active.startAcceptance
        interruptionLock.withLock {
            manifest.applyShortRecordingPolicy(stopReason: interruptionRequested ? nil : stopReason)
        }
        try manifestService.write(manifest, to: active.directory.manifestURL)
        lastFinalizedManifest = manifest
        return manifest
    }

    func pausePrivacyOnQueue(startedAt: Date) throws {
        dispatchPrecondition(condition: .onQueue(queue))
        guard let active else { throw LocalRecordingWriterError.notRecording }
        guard active.activePrivacySegment == nil else { return }
        active.activePrivacySegment = ProductPrivacySegment(
            segmentId: "\(active.sessionId)-privacy-\(active.privacySegments.count + 1)",
            sessionId: active.sessionId,
            control: .pause,
            startedAt: startedAt,
            startMonotonicMs: monotonicMs(for: startedAt, relativeTo: active.startedAt),
            localMicTreatment: .silenced,
            initiator: .user,
            diagnosticSafe: true
        )
        do {
            try persistPrivacyCheckpointOnQueue(for: active)
        } catch {
            active.activePrivacySegment = nil
            throw error
        }
        active.privacySource?.update(state: .paused)
        if let pending = active.pendingBatches[.microphone], let privacySource = active.privacySource {
            active.pendingBatches[.microphone] = privacySource.suppressPrefetchedBatch(pending)
        }
    }

    func resumePrivacyOnQueue(endedAt: Date) throws {
        dispatchPrecondition(condition: .onQueue(queue))
        guard let active else { throw LocalRecordingWriterError.notRecording }
        guard active.privacySource?.update(state: .capturing) != false else {
            throw LocalRecordingPrivacyError.resumeBoundaryUnavailable
        }
        finalizePrivacySegment(for: active, endedAt: endedAt)
        // Keep the last durable checkpoint conservative if this write fails:
        // an open segment is safer than losing evidence of user-requested mute.
        try? persistPrivacyCheckpointOnQueue(for: active)
    }

    private func persistPrivacyCheckpointOnQueue(for active: V5ActiveRecording) throws {
        var manifest = try manifestService.read(from: active.directory.manifestURL)
        var segments = active.privacySegments
        if let activeSegment = active.activePrivacySegment {
            segments.append(activeSegment)
        }
        manifest.privacySegments = segments
        manifest.meetingMuteTruth = MuteTruthDecision.mvpDecision(
            sessionId: active.sessionId,
            privacySegments: segments,
            targetEvidence: active.meetingMuteTruthEvidence,
            targetCapability: active.targetMuteCapability,
            decidedAt: Date()
        )
        try manifestService.write(manifest, to: active.directory.manifestURL)
    }

    private func drainAvailable(
        for active: V5ActiveRecording,
        maximumBatchesPerSource: Int,
        failWhenLimitIsReached: Bool
    ) {
        guard active.terminalFailureReason == nil else { return }
        if active.reachedMaximumDuration {
            discardExcessSourceBatches(for: active, maximumBatchesPerSource: maximumBatchesPerSource)
            return
        }
        let sources: [(TimestampedLocalRecordingSampleSource?, RecordingAudioInput)] = [
            (active.microphoneSource, .microphone), (active.incomingSource, .systemAudio)
        ]
        var drained: [RecordingAudioInput: Int] = [:]
        let perSourceLimit = max(1, maximumBatchesPerSource)
        // One batch per source is retained across live ticks. Batch counts do
        // not represent time: native mic callbacks are smaller than system ones.
        for _ in 0..<(perSourceLimit * 2) {
            for (source, kind) in sources {
                guard let source else { continue }
                if source.hasTimestampedOverflow {
                    logSourceProgress(for: active, trigger: "source_overflow")
                    active.recordFailure(.writeFailed, code: "source_overflow")
                    return
                }
                if active.pendingBatches[kind] == nil {
                    active.pendingBatches[kind] = source.readTimestampedBatch(maximumFrameCount: Self.batchFrameLimit)
                }
                if failWhenLimitIsReached, drained[kind, default: 0] >= perSourceLimit,
                   active.pendingBatches[kind] != nil {
                    logSourceProgress(for: active, trigger: "stop_drain_limit_exceeded")
                    active.recordFailure(.writeFailed, code: "stop_drain_limit_exceeded")
                    return
                }
            }
            // Invalid timestamps must reach the timeline's fail-closed check,
            // rather than waiting indefinitely behind comparable valid batches.
            guard let next = active.pendingBatches.first(where: { !$0.value.presentationTime.seconds.isFinite }) ?? active.pendingBatches.min(by: {
                $0.value.presentationTime.seconds == $1.value.presentationTime.seconds
                    ? $0.key == .microphone : $0.value.presentationTime.seconds < $1.value.presentationTime.seconds
            }) else { break }
            do {
                if let microphone = active.pendingBatches[.microphone],
                   let system = active.pendingBatches[.systemAudio],
                   normalizedClockDomain(microphone.presentationTime.clockDomain) != normalizedClockDomain(system.presentationTime.clockDomain) {
                    throw RecordingAudioTimelineError.uncomparablePresentationTimes
                }
                active.pendingBatches.removeValue(forKey: next.key)
                drained[next.key, default: 0] += 1
                try active.timeline.append(source: next.key, batch: next.value)
                active.observe(batch: next.value, source: next.key)
                if active.timeline.hasReachedMaximumOutputFrames {
                    active.reachedMaximumDuration = true
                    active.pendingBatches.removeAll(keepingCapacity: false)
                    discardExcessSourceBatches(for: active, maximumBatchesPerSource: perSourceLimit)
                    return
                }
            } catch {
                logSourceProgress(for: active, trigger: Self.failureCode(for: error))
                active.recordFailure(
                    Self.failureReason(
                        for: error,
                        hasOutput: active.timeline.metrics.outputFrameCount > 0
                    ),
                    code: Self.failureCode(for: error)
                )
                return
            }
        }
        // Check the finite stop bound even when both sources hit it on the
        // final iteration. No extra batch is passed to the timeline.
        if failWhenLimitIsReached {
            for (source, kind) in sources where drained[kind, default: 0] >= perSourceLimit {
                if active.pendingBatches[kind] != nil || source?.readTimestampedBatch(maximumFrameCount: Self.batchFrameLimit) != nil {
                    logSourceProgress(for: active, trigger: "stop_drain_limit_exceeded")
                    active.recordFailure(.writeFailed, code: "stop_drain_limit_exceeded")
                    return
                }
            }
        }
        if ProcessInfo.processInfo.systemUptime - active.lastSourceDiagnosticUptime >= 30 {
            active.lastSourceDiagnosticUptime = ProcessInfo.processInfo.systemUptime
            logSourceProgress(for: active, trigger: "periodic")
        }
    }

    private func discardExcessSourceBatches(
        for active: V5ActiveRecording,
        maximumBatchesPerSource: Int
    ) {
        let limit = max(1, maximumBatchesPerSource)
        for source in [active.microphoneSource, active.incomingSource] {
            guard let source else { continue }
            for _ in 0..<limit {
                if source.readTimestampedBatch(maximumFrameCount: Self.batchFrameLimit) == nil {
                    break
                }
            }
        }
    }

    private func normalizedClockDomain(_ domain: RecordingAudioClockDomain) -> RecordingAudioClockDomain {
        domain == .sourcePresentationTime ? .hostTime : domain
    }

    private func logSourceProgress(for active: V5ActiveRecording, trigger: String) {
        guard let diagnosticLogger else { return }
        for (source, kind) in [(active.microphoneSource, RecordingAudioInput.microphone), (active.incomingSource, .systemAudio)] {
            guard let snapshot = source?.timestampedDiagnostics else { continue }
            var lagMs = -1.0
            if let frontier = snapshot.capturedFrontier,
               let processed = active.lastPresentationEndSeconds[kind],
               let domain = active.clockDomains[kind],
               normalizedClockDomain(domain) == normalizedClockDomain(frontier.clockDomain) {
                lagMs = (frontier.seconds - processed) * 1_000
            }
            let pending = active.pendingBatches[kind]
            let pendingFrames = (pending?.samples.count ?? 0) / max(1, pending?.format.channelCount ?? 1)
            diagnosticLogger(String(format: "recording_writer_progress trigger=%@ source=%@ queued_frames=%lld pending_frames=%ld accepted_minus_processed_ms=%.3f last_batch_frames=%ld rate=%g channels=%ld capture_age_ms=%.3f",
                trigger, kind.rawValue, snapshot.queuedFrameCount, pendingFrames, lagMs,
                snapshot.lastBatchFrameCount, snapshot.lastBatchFormat?.sampleRate ?? 0,
                snapshot.lastBatchFormat?.channelCount ?? 0,
                snapshot.lastCapturedUptime.map { max(0, ProcessInfo.processInfo.systemUptime - $0) * 1_000 } ?? -1))
        }
    }

    private func makeTracks(
        for active: V5ActiveRecording,
        artifact: CanonicalRecordingArtifact?,
        failureReason: LocalRecordingFailureReason,
        partialContinuity: Bool = false
    ) -> [LocalRecordingTrack] {
        let persistedFailureReason = failureReason == .timelineMisaligned && !partialContinuity
            ? .captureFailed
            : failureReason
        guard let artifact else {
            return missingTracks(
                directory: active.directory,
                failureReason: persistedFailureReason == .none ? .noFrames : persistedFailureReason
            )
        }
        guard let mediaBytes = try? byteCount(of: artifact.transcriptionAudioURL),
              let playbackBytes = try? byteCount(of: artifact.reviewAudioURL),
              let playbackFile = try? AVAudioFile(forReading: artifact.reviewAudioURL),
              let mediaHash = try? Self.sha256(of: artifact.transcriptionAudioURL),
              let playbackHash = try? Self.sha256(of: artifact.reviewAudioURL)
        else {
            return missingTracks(
                directory: active.directory,
                failureReason: persistedFailureReason == .none ? .finalizationFailed : persistedFailureReason
            )
        }
        let playbackDurationMs = Int((Double(playbackFile.length) / playbackFile.fileFormat.sampleRate) * 1_000)
        let aacPresentationFrameDelta = playbackFile.length - artifact.canonicalFrameCount
        let trackStatus: LocalRecordingTrackStatus = persistedFailureReason == .none ? .saved : .degraded
        let timelineAligned = persistedFailureReason == .none && !partialContinuity
        let media = LocalRecordingTrack(
            trackId: "mixed-meeting-audio",
            role: .mixedMeetingAudio,
            sourceKind: .canonicalMix,
            mediaScribeField: .mediaFile,
            status: trackStatus,
            fileName: artifact.transcriptionAudioURL.lastPathComponent,
            format: "wav-pcm-s16le",
            sampleRate: CanonicalRecordingWriter.transcriptionSampleRate,
            channelCount: 1,
            bitsPerSample: 16,
            durationMs: artifact.transcriptionDurationMs,
            byteCount: mediaBytes,
            sha256: mediaHash,
            frameCount: artifact.transcriptionFrameCount,
            timelineStartMs: 0,
            timelineAligned: timelineAligned,
            failureReason: persistedFailureReason
        )
        let playback = LocalRecordingTrack(
            trackId: "review-playback",
            role: .reviewPlayback,
            sourceKind: .canonicalMix,
            mediaScribeField: .playbackFile,
            status: trackStatus,
            fileName: artifact.reviewAudioURL.lastPathComponent,
            format: "m4a-aac-lc",
            sampleRate: playbackFile.fileFormat.sampleRate,
            channelCount: Int(playbackFile.fileFormat.channelCount),
            bitsPerSample: 0,
            durationMs: playbackDurationMs,
            byteCount: playbackBytes,
            sha256: playbackHash,
            frameCount: playbackFile.length,
            aacPresentationFrameDelta: aacPresentationFrameDelta,
            timelineStartMs: 0,
            timelineAligned: timelineAligned,
            failureReason: persistedFailureReason
        )
        return [media, playback]
    }

    private func missingTracks(
        directory: LocalRecordingDirectory,
        failureReason: LocalRecordingFailureReason
    ) -> [LocalRecordingTrack] {
        let status: LocalRecordingTrackStatus = switch failureReason {
        case .writeFailed, .finalizationFailed, .captureFailed, .deviceUnavailable, .appClosed:
            .failed
        case .permissionDenied, .scopeUnavailable, .protectedAudioBlocked:
            .blocked
        default:
            .missing
        }
        return [
            LocalRecordingTrack(
                trackId: "mixed-meeting-audio",
                role: .mixedMeetingAudio,
                sourceKind: .canonicalMix,
                mediaScribeField: .mediaFile,
                status: status,
                fileName: directory.transcriptionAudioURL.lastPathComponent,
                format: "wav-pcm-s16le",
                sampleRate: CanonicalRecordingWriter.transcriptionSampleRate,
                channelCount: 1,
                bitsPerSample: 16,
                durationMs: 0,
                byteCount: 0,
                frameCount: 0,
                timelineStartMs: 0,
                timelineAligned: false,
                failureReason: failureReason
            ),
            LocalRecordingTrack(
                trackId: "review-playback",
                role: .reviewPlayback,
                sourceKind: .canonicalMix,
                mediaScribeField: .playbackFile,
                status: status,
                fileName: directory.reviewAudioURL.lastPathComponent,
                format: "m4a-aac-lc",
                sampleRate: CanonicalRecordingWriter.canonicalSampleRate,
                channelCount: 1,
                bitsPerSample: 0,
                durationMs: 0,
                byteCount: 0,
                frameCount: 0,
                timelineStartMs: 0,
                timelineAligned: false,
                failureReason: failureReason
            )
        ]
    }

    private func microphoneStream(for active: V5ActiveRecording, stoppedAt: Date) -> AppOwnedMicrophoneStreamSession? {
        guard let microphoneSelection = active.microphoneSelection else { return nil }
        let failure = active.microphoneFrameCount > 0 ? .none : active.terminalFailureReason ?? .noFrames
        return AppOwnedMicrophoneStreamSession(
            sessionId: active.sessionId,
            selection: microphoneSelection,
            permissionState: active.permissions?.microphone ?? .unknown,
            streamKind: .appOwnedSampleSource,
            startedAt: active.startedAt,
            stoppedAt: stoppedAt,
            monotonicStartMs: 0,
            monotonicStopMs: monotonicMs(for: stoppedAt, relativeTo: active.startedAt),
            sampleRate: CanonicalRecordingWriter.canonicalSampleRate,
            channelCount: 1,
            writerSampleRate: CanonicalRecordingWriter.transcriptionSampleRate,
            writerChannelCount: 1,
            frameCount: active.microphoneFrameCount,
            droppedFrameCount: 0,
            silentFrameCount: 0,
            clippedFrameCount: 0,
            routeChangeCount: active.timeline.metrics.continuityRouteChangeCount,
            lastFrameAt: active.lastMicrophoneFrameAt,
            failureReason: failure
        )
    }

    private func levelsOnQueue(now: Date) -> LiveRecordingLevels {
        guard let active else { return .inactive }
        return LiveRecordingLevels(
            isRecording: true,
            microphoneLevel: active.lastMicrophoneLevel,
            incomingLevel: active.lastIncomingLevel,
            microphoneUpdatedAt: active.lastMicrophoneFrameAt,
            incomingUpdatedAt: active.lastIncomingFrameAt,
            integrityFailureCode: active.terminalFailureCode,
            reachedMaximumDuration: active.reachedMaximumDuration
        )
    }

    private func finalizePrivacySegment(for active: V5ActiveRecording, endedAt: Date) {
        guard let segment = active.activePrivacySegment else { return }
        active.privacySegments.append(segment.finalized(
            endedAt: endedAt,
            endMonotonicMs: monotonicMs(for: endedAt, relativeTo: active.startedAt),
            treatment: .silenced
        ))
        active.activePrivacySegment = nil
    }

    private static func failureReason(
        for error: Error,
        hasOutput: Bool = false
    ) -> LocalRecordingFailureReason {
        return switch error {
        case RecordingAudioTimelineError.routeGenerationChanged,
             RecordingAudioTimelineError.renderReferenceMissing,
             RecordingAudioTimelineError.sourceStopped,
             RecordingAudioTimelineError.gapExceedsBound,
             RecordingAudioTimelineError.lateBatch:
            // A continuity break, a stopped source, or an unrecoverable
            // timestamp jump with a playable prefix is a truthful partial
            // recording, not a dead capture. Without a prefix it stays failed.
            hasOutput ? .timelineMisaligned : .captureFailed
        case RecordingAudioTimelineError.uncomparablePresentationTimes,
             RecordingAudioTimelineError.formatChanged,
             RecordingAudioTimelineError.echoProcessingFailed(_),
             RecordingAudioTimelineError.echoProcessingOutputInvalid:
            .captureFailed
        case RecordingAudioTimelineError.missingRequiredSource:
            hasOutput ? .timelineMisaligned : .noFrames
        case RecordingAudioTimelineError.sourceOverflow:
            .writeFailed
        case CanonicalRecordingWriterError.noFrames:
            .noFrames
        case CanonicalRecordingWriterError.finalizationFailed,
             CanonicalRecordingWriterError.conversionFailed:
            .finalizationFailed
        default:
            .captureFailed
        }
    }

    private static func failureCode(for error: Error) -> String {
        switch error {
        case RecordingAudioTimelineError.invalidTimestamp:
            "invalid_timestamp"
        case RecordingAudioTimelineError.invalidFormat:
            "invalid_format"
        case RecordingAudioTimelineError.invalidSamples:
            "invalid_samples"
        case RecordingAudioTimelineError.formatChanged:
            "format_changed"
        case RecordingAudioTimelineError.uncomparablePresentationTimes:
            "uncomparable_presentation_times"
        case RecordingAudioTimelineError.routeGenerationChanged:
            "route_generation_changed"
        case RecordingAudioTimelineError.sourceOverflow:
            "source_overflow"
        case RecordingAudioTimelineError.gapExceedsBound:
            "gap_exceeds_bound"
        case RecordingAudioTimelineError.lateBatch:
            "late_batch"
        case RecordingAudioTimelineError.missingRequiredSource:
            "missing_required_source"
        case RecordingAudioTimelineError.converterFailed:
            "converter_failed"
        case RecordingAudioTimelineError.renderReferenceMissing:
            "render_reference_missing"
        case RecordingAudioTimelineError.echoProcessingFailed(let processorError):
            switch processorError {
            case .unavailable: "aec_unavailable"
            case .invalidFrame: "aec_invalid_frame"
            case .renderFailed: "aec_render_failed"
            case .captureFailed: "aec_capture_failed"
            case .closed: "aec_closed"
            case .internalFailure: "aec_internal_failure"
            }
        case RecordingAudioTimelineError.echoProcessingOutputInvalid:
            "aec_output_invalid"
        case RecordingAudioTimelineError.sourceStopped:
            "source_stopped"
        case RecordingAudioTimelineError.alreadyFinished:
            "already_finished"
        case CanonicalRecordingWriterError.noFrames:
            "no_frames"
        case CanonicalRecordingWriterError.invalidChunk:
            "invalid_canonical_chunk"
        case CanonicalRecordingWriterError.nonContiguousChunk:
            "non_contiguous_canonical_chunk"
        case CanonicalRecordingWriterError.finalArtifactAlreadyExists:
            "final_artifact_already_exists"
        case CanonicalRecordingWriterError.conversionFailed:
            "conversion_failed"
        case CanonicalRecordingWriterError.finalizationFailed:
            "finalization_failed"
        case CanonicalRecordingWriterError.alreadyFinalized:
            "already_finalized"
        default:
            "capture_failure"
        }
    }

    private func echoProcessingHealth(
        for active: V5ActiveRecording,
        failureReason: LocalRecordingFailureReason,
        artifactAvailable: Bool
    ) -> EchoProcessingHealth {
        let statistics = try? active.echoProcessor.statistics()
        let completed = failureReason == .none && artifactAvailable
        return EchoProcessingHealth(
            state: completed ? .completed : .degraded,
            reason: completed ? nil : Self.echoFailureReason(
                code: active.terminalFailureCode,
                processorError: active.echoProcessor.terminalError
            ),
            processedFrameCount: active.timeline.metrics.echoProcessedFrameCount,
            processErrorCount: active.timeline.metrics.processErrorCount,
            resetCount: 0,
            ptsGapCount: active.timeline.metrics.ptsGapCount,
            estimatedDriftPpm: active.estimatedDriftPpm,
            hostUnderrunCount: active.timeline.metrics.hostUnderrunCount,
            hostOverrunCount: active.timeline.metrics.hostOverrunCount,
            clippedSampleCount: active.timeline.metrics.clippedSampleCount,
            nonFiniteSampleCount: active.timeline.metrics.nonFiniteSampleCount,
            aecDelayMs: statistics?.delayMs,
            echoReturnLossDb: statistics?.echoReturnLossDb,
            echoReturnLossEnhancementDb: statistics?.echoReturnLossEnhancementDb,
            processingTimeP95Ms: active.timeline.metrics.processingTimeP95Ms
        )
    }

    private static func echoFailureReason(
        code: String?,
        processorError: RecordingEchoProcessorError?
    ) -> EchoProcessingFailureReason {
        switch processorError {
        case .renderFailed:
            return .processReverseFailed
        case .captureFailed, .closed, .internalFailure:
            return .processCaptureFailed
        case .invalidFrame:
            return .nonFiniteSamples
        case .unavailable:
            return .processorUnavailable
        case nil:
            break
        }
        switch code {
        case "render_reference_missing":
            return .renderReferenceMissing
        case "route_generation_changed":
            return .routeChanged
        case "invalid_format", "format_changed", "converter_failed":
            return .formatChanged
        case "uncomparable_presentation_times":
            return .timebaseChanged
        case "gap_exceeds_bound", "late_batch", "microphone_gap_bridged_degraded":
            return .ptsDiscontinuity
        case "microphone_disconnected_continued_system_audio":
            return .sourceStopped
        case "source_overflow", "stop_drain_limit_exceeded":
            return .sourceOverflow
        case "invalid_samples", "aec_invalid_frame", "aec_output_invalid":
            return .nonFiniteSamples
        case "aec_render_failed":
            return .processReverseFailed
        case "aec_capture_failed", "aec_closed", "aec_internal_failure":
            return .processCaptureFailed
        case "aec_unavailable":
            return .processorUnavailable
        case "finalization_failed", "canonical_artifact_unavailable", "conversion_failed":
            return .finalizationFailed
        default:
            return .sourceStopped
        }
    }

    fileprivate static func rmsLevel(_ samples: [Float]) -> Double {
        guard !samples.isEmpty else { return 0 }
        let meanSquare = samples.reduce(0.0) { partial, sample in
            partial + Double(sample * sample)
        } / Double(samples.count)
        return min(1, sqrt(meanSquare))
    }

    static func sha256(of url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        var hitEnd = false
        while !hitEnd {
            try autoreleasepool {
                let data = try handle.read(upToCount: 64 * 1024) ?? Data()
                if data.isEmpty {
                    hitEnd = true
                } else {
                    hasher.update(data: data)
                }
            }
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private func byteCount(of url: URL) throws -> Int64 {
        guard let value = try fileAttributes(at: url)[.size] as? NSNumber else {
            throw CanonicalRecordingWriterError.finalizationFailed
        }
        return value.int64Value
    }

    private func fileAttributes(at url: URL) throws -> [FileAttributeKey: Any] {
        try FileManager.default.attributesOfItem(atPath: url.path)
    }

    private func monotonicMs(for date: Date, relativeTo startedAt: Date) -> Int {
        Int(max(0, date.timeIntervalSince(startedAt) * 1_000))
    }
}

private final class V5ActiveRecording {
    let sessionId: String
    let startedAt: Date
    let directory: LocalRecordingDirectory
    let canonicalWriter: CanonicalRecordingWriter
    let timeline: RecordingAudioTimeline
    let echoProcessor: RecordingEchoProcessor
    let microphoneSource: TimestampedLocalRecordingSampleSource?
    let incomingSource: TimestampedLocalRecordingSampleSource?
    let privacySource: PrivacySuppressingSampleSource?
    let scopeApproval: CaptureScopeApproval?
    let permissions: SystemAudioPermissionSnapshot?
    let microphoneSelection: RecordingMicrophoneSelection?
    let targetMuteCapability: TargetMuteCapability?
    let meetingMuteTruthEvidence: [MeetingMuteTruthEvidence]
    let limitationCopyShownAt: Date?
    let recordMicrophone: Bool
    var startAcceptance: LocalRecordingStartAcceptance
    var timer: DispatchSourceTimer?
    var terminalFailureReason: LocalRecordingFailureReason?
    var terminalFailureCode: String?
    var reachedMaximumDuration = false
    var lastMicrophoneLevel: Double = 0
    var lastIncomingLevel: Double = 0
    var lastMicrophoneFrameAt: Date?
    var lastIncomingFrameAt: Date?
    var microphoneFrameCount: Int64 = 0
    var privacySegments: [ProductPrivacySegment] = []
    var activePrivacySegment: ProductPrivacySegment?
    var firstPresentationSeconds: [RecordingAudioInput: Double] = [:]
    var lastPresentationEndSeconds: [RecordingAudioInput: Double] = [:]
    var clockDomains: [RecordingAudioInput: RecordingAudioClockDomain] = [:]
    var pendingBatches: [RecordingAudioInput: RecordingAudioBatch] = [:]
    var lastSourceDiagnosticUptime: TimeInterval = 0

    init(
        sessionId: String,
        startedAt: Date,
        directory: LocalRecordingDirectory,
        canonicalWriter: CanonicalRecordingWriter,
        timeline: RecordingAudioTimeline,
        echoProcessor: RecordingEchoProcessor,
        microphoneSource: TimestampedLocalRecordingSampleSource?,
        incomingSource: TimestampedLocalRecordingSampleSource?,
        privacySource: PrivacySuppressingSampleSource?,
        scopeApproval: CaptureScopeApproval?,
        permissions: SystemAudioPermissionSnapshot?,
        microphoneSelection: RecordingMicrophoneSelection?,
        targetMuteCapability: TargetMuteCapability?,
        meetingMuteTruthEvidence: [MeetingMuteTruthEvidence],
        limitationCopyShownAt: Date?,
        recordMicrophone: Bool,
        startAcceptance: LocalRecordingStartAcceptance
    ) {
        self.sessionId = sessionId
        self.startedAt = startedAt
        self.directory = directory
        self.canonicalWriter = canonicalWriter
        self.timeline = timeline
        self.echoProcessor = echoProcessor
        self.microphoneSource = microphoneSource
        self.incomingSource = incomingSource
        self.privacySource = privacySource
        self.scopeApproval = scopeApproval
        self.permissions = permissions
        self.microphoneSelection = microphoneSelection
        self.targetMuteCapability = targetMuteCapability
        self.meetingMuteTruthEvidence = meetingMuteTruthEvidence
        self.limitationCopyShownAt = limitationCopyShownAt
        self.recordMicrophone = recordMicrophone
        self.startAcceptance = startAcceptance
    }

    func recordFailure(_ reason: LocalRecordingFailureReason, code: String? = nil) {
        if terminalFailureReason == nil {
            terminalFailureReason = reason
            terminalFailureCode = code
        }
    }

    func observe(batch: RecordingAudioBatch, source: RecordingAudioInput) {
        let frameCount = Int64(batch.samples.count / max(1, batch.format.channelCount))
        firstPresentationSeconds[source] = min(
            firstPresentationSeconds[source] ?? batch.presentationTime.seconds,
            batch.presentationTime.seconds
        )
        lastPresentationEndSeconds[source] = max(
            lastPresentationEndSeconds[source] ?? batch.presentationTime.seconds,
            batch.presentationTime.seconds + Double(frameCount) / batch.format.sampleRate
        )
        clockDomains[source] = batch.presentationTime.clockDomain
        let level = LocalRecordingWriter.rmsLevel(batch.samples)
        switch source {
        case .microphone:
            microphoneFrameCount += frameCount
            lastMicrophoneLevel = level
            lastMicrophoneFrameAt = Date()
        case .systemAudio:
            lastIncomingLevel = level
            lastIncomingFrameAt = Date()
        }
    }

    var estimatedDriftPpm: Double? {
        guard clockDomains[.microphone] == clockDomains[.systemAudio],
              let microphoneStart = firstPresentationSeconds[.microphone],
              let microphoneEnd = lastPresentationEndSeconds[.microphone],
              let systemStart = firstPresentationSeconds[.systemAudio],
              let systemEnd = lastPresentationEndSeconds[.systemAudio]
        else { return nil }
        let systemDuration = systemEnd - systemStart
        guard systemDuration > 0 else { return nil }
        let value = ((microphoneEnd - microphoneStart) - systemDuration) / systemDuration * 1_000_000
        return value.isFinite ? min(1_000_000, max(-1_000_000, value)) : nil
    }
}
