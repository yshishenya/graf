import Foundation
import TwoBrainRecShared

/// Pure disk-budget policy evaluation for local recordings.
public struct LocalBufferService {
    public static let defaultPolicy = LocalBufferPolicy.productBaseline

    public init() {}

    public func riskState(usedBytes: Int64, freeDiskBytes: Int64, policy: LocalBufferPolicy) -> LocalBufferRiskState {
        guard policy.maxBytesPerDevice > 0 else {
            return .critical
        }

        let clampedWarning = min(max(policy.warningFraction, 0), 1)
        let clampedCritical = min(max(policy.criticalFraction, clampedWarning), 1)
        let warningLimit = Int64(Double(policy.maxBytesPerDevice) * clampedWarning)
        let criticalLimit = Int64(Double(policy.maxBytesPerDevice) * clampedCritical)

        if freeDiskBytes <= policy.minimumDiskReserveBytes {
            return .mustDegradeOrStop
        }

        if usedBytes >= policy.maxBytesPerDevice {
            return .mustDegradeOrStop
        }

        if usedBytes >= criticalLimit {
            return .critical
        }

        if usedBytes >= warningLimit {
            return .warning
        }

        return .healthy
    }
}

public struct LocalRecordingStorageProbe: Sendable {
    public typealias Measurement = @Sendable (URL) throws -> Int64

    private let rootURL: URL
    private let usedBytes: Int64
    private let policy: LocalBufferPolicy
    private let availableBytes: Measurement
    private let capacityBytes: Measurement

    public init(
        rootURL: URL = LocalRecordingStore().rootURL,
        usedBytes: Int64,
        policy: LocalBufferPolicy = LocalBufferService.defaultPolicy,
        availableBytes: @escaping Measurement = Self.measureAvailableBytes,
        capacityBytes: @escaping Measurement = Self.measureCapacityBytes
    ) {
        self.rootURL = rootURL
        self.usedBytes = usedBytes
        self.policy = policy
        self.availableBytes = availableBytes
        self.capacityBytes = capacityBytes
    }

    public func riskState() -> LocalBufferRiskState {
        do {
            let resolvedPolicy = policy.resolved(
                diskCapacityBytes: try? capacityBytes(rootURL)
            )
            return LocalBufferService().riskState(
                usedBytes: max(usedBytes, 0),
                freeDiskBytes: try availableBytes(rootURL),
                policy: resolvedPolicy
            )
        } catch {
            return .mustDegradeOrStop
        }
    }

    public static func measureAvailableBytes(at rootURL: URL) throws -> Int64 {
        let values = try volumeValues(at: rootURL, keys: [
            .volumeAvailableCapacityForImportantUsageKey,
            .volumeAvailableCapacityKey,
        ])
        if let available = values.volumeAvailableCapacityForImportantUsage {
            return available
        }
        if let available = values.volumeAvailableCapacity {
            return Int64(available)
        }
        throw CocoaError(.fileReadUnknown)
    }

    public static func measureCapacityBytes(at rootURL: URL) throws -> Int64 {
        let values = try volumeValues(at: rootURL, keys: [.volumeTotalCapacityKey])
        if let capacity = values.volumeTotalCapacity {
            return Int64(capacity)
        }
        throw CocoaError(.fileReadUnknown)
    }

    private static func volumeValues(
        at rootURL: URL,
        keys: Set<URLResourceKey>
    ) throws -> URLResourceValues {
        var capacityURL = rootURL
        while !FileManager.default.fileExists(atPath: capacityURL.path),
              capacityURL.path != "/" {
            capacityURL.deleteLastPathComponent()
        }
        return try capacityURL.resourceValues(forKeys: keys)
    }
}
