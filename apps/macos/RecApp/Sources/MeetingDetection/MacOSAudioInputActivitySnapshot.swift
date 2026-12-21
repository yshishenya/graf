import CoreAudio
import Darwin
import Foundation
import Security

/// Current input/output IO metadata only; this neither captures audio nor requests permission.
public enum MacOSAudioInputActivitySnapshot {
    public struct ProcessActivity: Equatable, Sendable {
        public let bundleID: String
        public let pid: pid_t?
        public let hasInput: Bool
        public let hasOutput: Bool
        public let displayName: String?
        public let signingTeamID: String?
        public let applicationURL: URL?

        public init(
            bundleID: String,
            pid: pid_t? = nil,
            hasInput: Bool,
            hasOutput: Bool = false,
            displayName: String? = nil,
            signingTeamID: String? = nil,
            applicationURL: URL? = nil
        ) {
            self.bundleID = bundleID
            self.pid = pid
            self.hasInput = hasInput
            self.hasOutput = hasOutput
            self.displayName = displayName
            self.signingTeamID = signingTeamID
            self.applicationURL = applicationURL
        }
    }

    public struct ActivitySnapshot: Equatable, Sendable {
        public let processes: [ProcessActivity]
        public let isComplete: Bool

        public init(processes: [ProcessActivity], isComplete: Bool = true) {
            self.processes = processes
            self.isComplete = isComplete
        }

        public var activeInputBundleIDs: Set<String> {
            Set(processes.filter(\.hasInput).map(\.bundleID))
        }

        public var activeDuplexBundleIDs: Set<String> {
            Set(processes.filter { $0.hasInput && $0.hasOutput }.map(\.bundleID))
        }
    }

    public struct Value: Equatable, Sendable {
        public let activeBundleIDs: Set<String>
        public let isComplete: Bool

        public init(activeBundleIDs: Set<String>, isComplete: Bool = true) {
            self.activeBundleIDs = activeBundleIDs
            self.isComplete = isComplete
        }
    }

    struct Readings: Sendable {
        var propertyData: @Sendable (AudioObjectID, AudioObjectPropertySelector) -> Data?
        var executableURL: @Sendable (pid_t) -> URL?
        var applicationBundleID: @Sendable (URL) -> String?
        var processBundleID: @Sendable (AudioObjectID) -> String? = { _ in nil }
        var applicationDisplayName: @Sendable (URL) -> String? = { _ in nil }
        var applicationTeamID: @Sendable (URL) -> String? = { _ in nil }

        static var live: Self {
            Self(propertyData: readPropertyData, executableURL: { pid in
                var path = [CChar](repeating: 0, count: 4 * Int(MAXPATHLEN))
                guard proc_pidpath(pid, &path, UInt32(path.count)) > 0 else { return nil }
                return URL(fileURLWithPath: String(cString: path))
            }, applicationBundleID: { Bundle(url: $0)?.bundleIdentifier },
            processBundleID: readProcessBundleID,
            applicationDisplayName: { url in
                guard let bundle = Bundle(url: url) else { return nil }
                return (bundle.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String)
                    ?? (bundle.object(forInfoDictionaryKey: "CFBundleName") as? String)
                    ?? url.deletingPathExtension().lastPathComponent
            },
            applicationTeamID: cachedTeamID(for:))
        }
    }

    public static func activeAudioProcesses() -> ActivitySnapshot? {
        activeAudioProcesses(readings: .live)
    }

    static func activeAudioProcesses(readings: Readings) -> ActivitySnapshot? {
        guard let data = readings.propertyData(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyProcessObjectList),
              data.count % MemoryLayout<AudioObjectID>.size == 0 else { return nil }
        let processObjects = data.withUnsafeBytes { bytes in
            stride(from: 0, to: data.count, by: MemoryLayout<AudioObjectID>.size).map {
                bytes.loadUnaligned(fromByteOffset: $0, as: AudioObjectID.self)
            }
        }
        var byBundle: [String: ProcessActivity] = [:]
        var isComplete = true
        for process in processObjects {
            guard let runningInput: UInt32 = scalar(process, selector: kAudioProcessPropertyIsRunningInput, readings: readings),
                  runningInput == 0 || runningInput == 1 else {
                isComplete = false
                continue
            }
            let rawOutput: UInt32? = scalar(process, selector: kAudioProcessPropertyIsRunningOutput, readings: readings)
            if rawOutput == nil { isComplete = false }
            let runningOutput: UInt32 = rawOutput ?? 0
            let hasInput = runningInput == 1
            let hasOutput = runningOutput == 1
            guard hasInput || hasOutput else { continue }

            let pid: pid_t? = scalar(process, selector: kAudioProcessPropertyPID, readings: readings)
            let resolvedBundleID: String?
            let resolvedAppURL: URL?
            var isHelperProcess = false
            if let pid, pid > 0, let executable = readings.executableURL(pid) {
                guard let appURL = containingApplicationURL(for: executable) else { continue }
                guard let bundleID = validBundleID(readings.applicationBundleID(appURL)) else {
                    isComplete = false
                    continue
                }
                resolvedBundleID = bundleID
                resolvedAppURL = appURL
                isHelperProcess = executable.path.contains("/Helpers/") || executable.lastPathComponent.contains("Helper")
            } else {
                isComplete = false
                resolvedBundleID = validBundleID(readings.processBundleID(process))
                resolvedAppURL = nil
            }
            guard let bundleID = resolvedBundleID else { continue }
            if let existing = byBundle[bundleID] {
                let preferredPID: pid_t? = (!isHelperProcess && pid != nil) ? pid : existing.pid
                byBundle[bundleID] = ProcessActivity(
                    bundleID: bundleID,
                    pid: preferredPID,
                    hasInput: existing.hasInput || hasInput,
                    hasOutput: existing.hasOutput || hasOutput,
                    displayName: existing.displayName ?? resolvedAppURL.flatMap(readings.applicationDisplayName),
                    signingTeamID: existing.signingTeamID ?? resolvedAppURL.flatMap(readings.applicationTeamID),
                    applicationURL: existing.applicationURL ?? resolvedAppURL
                )
            } else {
                byBundle[bundleID] = ProcessActivity(
                    bundleID: bundleID,
                    pid: pid,
                    hasInput: hasInput,
                    hasOutput: hasOutput,
                    displayName: resolvedAppURL.flatMap(readings.applicationDisplayName),
                    signingTeamID: resolvedAppURL.flatMap(readings.applicationTeamID),
                    applicationURL: resolvedAppURL
                )
            }
        }
        return ActivitySnapshot(
            processes: byBundle.values.sorted { $0.bundleID < $1.bundleID },
            isComplete: isComplete
        )
    }

    private final class TeamIDCache: @unchecked Sendable {
        static let shared = TeamIDCache()
        private let lock = NSLock()
        private var entries: [String: String] = [:]

        func value(for appURL: URL) -> String? {
            let key = appURL.standardizedFileURL.path
            lock.lock()
            if let cached = entries[key] {
                lock.unlock()
                return cached.isEmpty ? nil : cached
            }
            lock.unlock()

            var staticCode: SecStaticCode?
            var teamID = ""
            if SecStaticCodeCreateWithPath(appURL as CFURL, [], &staticCode) == errSecSuccess,
               let staticCode {
                var info: CFDictionary?
                if SecCodeCopySigningInformation(staticCode, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess,
                   let dict = info as? [String: Any],
                   let raw = dict[kSecCodeInfoTeamIdentifier as String] as? String {
                    teamID = raw
                }
            }
            lock.lock()
            if entries.count >= 256 { entries.removeAll() }
            entries[key] = teamID
            lock.unlock()
            return teamID.isEmpty ? nil : teamID
        }
    }

    private static func cachedTeamID(for appURL: URL) -> String? {
        TeamIDCache.shared.value(for: appURL)
    }

    public static func activeBundleIDs() -> Value? {
        activeBundleIDs(readings: .live)
    }

    static func activeBundleIDs(readings: Readings) -> Value? {
        guard let data = readings.propertyData(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyProcessObjectList),
              data.count % MemoryLayout<AudioObjectID>.size == 0 else { return nil }
        let processes = data.withUnsafeBytes { bytes in
            stride(from: 0, to: data.count, by: MemoryLayout<AudioObjectID>.size).map {
                bytes.loadUnaligned(fromByteOffset: $0, as: AudioObjectID.self)
            }
        }
        var bundles: Set<String> = []
        var isComplete = true
        for process in processes {
            guard let running: UInt32 = scalar(process, selector: kAudioProcessPropertyIsRunningInput, readings: readings),
                  running == 0 || running == 1 else {
                isComplete = false
                continue
            }
            guard running == 1 else { continue }
            let pid: pid_t? = scalar(process, selector: kAudioProcessPropertyPID, readings: readings)
            if let pid, pid > 0, let executable = readings.executableURL(pid) {
                // A known executable outside an app cannot match the verified app registry.
                guard let appURL = containingApplicationURL(for: executable) else { continue }
                // The outer app is authoritative, even when CoreAudio names its nested helper.
                guard let bundleID = validBundleID(readings.applicationBundleID(appURL)) else {
                    isComplete = false
                    continue
                }
                bundles.insert(bundleID)
            } else {
                isComplete = false
                // This is exact current process metadata, never a guess from a helper's name.
                if let bundleID = validBundleID(readings.processBundleID(process)) {
                    bundles.insert(bundleID)
                }
            }
        }
        return Value(activeBundleIDs: bundles, isComplete: isComplete)
    }

    private static func validBundleID(_ value: String?) -> String? {
        guard let value, value.split(separator: ".", omittingEmptySubsequences: false).allSatisfy({ !$0.isEmpty }),
              value.contains("."), value.utf8.allSatisfy({
                  (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 46 || $0 == 95
              }) else { return nil }
        return value
    }

    static func containingApplicationURL(for executable: URL) -> URL? {
        let components = executable.standardizedFileURL.pathComponents
        guard let index = components.firstIndex(where: { $0.hasSuffix(".app") }) else { return nil }
        return URL(fileURLWithPath: NSString.path(withComponents: Array(components.prefix(index + 1))), isDirectory: true)
    }

    private static func property(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        .init(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    }

    private static func scalar<T>(_ process: AudioObjectID, selector: AudioObjectPropertySelector, readings: Readings) -> T? {
        guard let data = readings.propertyData(process, selector), data.count == MemoryLayout<T>.size else { return nil }
        return data.withUnsafeBytes { $0.loadUnaligned(as: T.self) }
    }

    private static func readProcessBundleID(_ process: AudioObjectID) -> String? {
        var address = property(kAudioProcessPropertyBundleID)
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout.size(ofValue: value))
        let status = withUnsafeMutablePointer(to: &value) {
            AudioObjectGetPropertyData(process, &address, 0, nil, &size, $0)
        }
        guard status == noErr, size == MemoryLayout.size(ofValue: value) else { return nil }
        // CoreAudio transfers this returned CFObject to the caller.
        return value?.takeRetainedValue() as String?
    }

    private static func readPropertyData(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> Data? {
        var address = property(selector)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(object, &address, 0, nil, &size) == noErr else { return nil }
        guard size > 0 else { return Data() }
        var data = Data(count: Int(size))
        let status = data.withUnsafeMutableBytes {
            AudioObjectGetPropertyData(object, &address, 0, nil, &size, $0.baseAddress!)
        }
        guard status == noErr, size <= data.count else { return nil }
        data.count = Int(size)
        return data
    }
}
