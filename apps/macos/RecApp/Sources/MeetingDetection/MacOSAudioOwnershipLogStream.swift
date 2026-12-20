import Foundation
import TwoBrainRecShared

public enum MacOSAudioOwnershipObserverPhase: String, Equatable, Sendable {
    case snapshotUnavailable = "snapshot_unavailable"
}

public enum MacOSAudioOwnershipObservation: Equatable, Sendable {
    case reconcile(generation: Int)
    case snapshot(events: [MacOSAudioOwnershipEvent], isComplete: Bool, generation: Int)
    case lifecycle(phase: MacOSAudioOwnershipObserverPhase, generation: Int)
    case ownership(MacOSAudioOwnershipEvent)
}

public final class MacOSAudioOwnershipLogStream: @unchecked Sendable {
    private let snapshotProvider: @Sendable () -> MacOSAudioInputActivitySnapshot.Value?
    private let snapshotIntervalNanoseconds: UInt64
    private let snapshotClock: @Sendable () -> Date
    private let stateQueue = DispatchQueue(label: "pro.2brain.graf.audio-ownership-log-stream")
    private var stopRequested = false
    private var restartRequested = false

    public init(
        snapshotProvider: @escaping @Sendable () -> MacOSAudioInputActivitySnapshot.Value? = MacOSAudioInputActivitySnapshot.activeBundleIDs,
        snapshotIntervalNanoseconds: UInt64 = 2_000_000_000,
        snapshotClock: @escaping @Sendable () -> Date = { Date() }
    ) {
        self.snapshotProvider = snapshotProvider
        self.snapshotIntervalNanoseconds = snapshotIntervalNanoseconds
        self.snapshotClock = snapshotClock
    }

    public func observations() -> AsyncStream<MacOSAudioOwnershipObservation> {
        AsyncStream { continuation in
            let supervisor = Task.detached(priority: .utility) { [weak self] in
                guard let self else {
                    continuation.finish()
                    return
                }
                await self.runCurrentInputSnapshots(
                    provider: self.snapshotProvider,
                    continuation: continuation
                )
            }
            continuation.onTermination = { [weak self] _ in
                supervisor.cancel()
                self?.stop()
            }
        }
    }

    public func restart() {
        stateQueue.sync {
            guard !stopRequested else { return }
            restartRequested = true
        }
    }

    public func stop() {
        stateQueue.sync {
            stopRequested = true
            restartRequested = false
        }
    }

    private func runCurrentInputSnapshots(
        provider: @Sendable () -> MacOSAudioInputActivitySnapshot.Value?,
        continuation: AsyncStream<MacOSAudioOwnershipObservation>.Continuation
    ) async {
        var generation = 0
        while !Task.isCancelled, !isStopped {
            if generation == 0 || consumePendingRestart() {
                generation += 1
                continuation.yield(.reconcile(generation: generation))
            }
            if let snapshot = provider() {
                let now = snapshotClock()
                continuation.yield(.snapshot(events: snapshot.activeBundleIDs.sorted().map {
                    MacOSAudioOwnershipEvent(bundleID: $0, source: .coreAudioInput, state: .active, observedAt: now)
                }, isComplete: snapshot.isComplete, generation: generation))
            } else {
                continuation.yield(.lifecycle(phase: .snapshotUnavailable, generation: generation))
            }
            do {
                try await Task.sleep(nanoseconds: snapshotIntervalNanoseconds)
            } catch {
                break
            }
        }
        continuation.finish()
    }

    private var isStopped: Bool {
        stateQueue.sync { stopRequested }
    }

    private func consumePendingRestart() -> Bool {
        stateQueue.sync {
            let pending = restartRequested
            restartRequested = false
            return pending
        }
    }
}
