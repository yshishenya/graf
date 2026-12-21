import Foundation
import TwoBrainRecShared

public struct LocalRecordingStore: Sendable {
    public let rootURL: URL

    public init(rootURL: URL? = nil, channel: GrafAppChannel = .current) {
        if let rootURL {
            self.rootURL = rootURL
        } else {
            self.rootURL = Self.defaultRootURL(channel: channel)
        }
    }

    public static func defaultRootURL(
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
            .appendingPathComponent("Recordings", isDirectory: true)
    }

    public func createDirectory(
        sessionId: String,
        fileStem: String? = nil,
        startedAt: Date = Date(),
        contextLabel: String? = nil,
        displayTimeZone: TimeZone = .current
    ) throws -> LocalRecordingDirectory {
        let safeId = Self.safeIdentifier(sessionId)
        let directoryId = "\(Self.timestamp())-\(safeId)"
        let directoryURL = rootURL.appendingPathComponent(directoryId, isDirectory: true)
        try FileManager.default.createDirectory(
            at: directoryURL,
            withIntermediateDirectories: true
        )
        let resolvedFileStem = RecordingFileNaming.sanitizeFileStem(fileStem)
            ?? RecordingFileNaming.buildCanonicalFileStem(
                startedAt: startedAt,
                timeZone: displayTimeZone,
                contextLabel: contextLabel,
                directoryId: directoryId,
                sessionId: sessionId
            )
        return LocalRecordingDirectory(
            directoryId: directoryId,
            directoryURL: directoryURL,
            manifestURL: directoryURL.appendingPathComponent("manifest.json"),
            transcriptionAudioURL: directoryURL.appendingPathComponent("\(resolvedFileStem).wav"),
            reviewAudioURL: directoryURL.appendingPathComponent("\(resolvedFileStem).m4a"),
            fileStem: resolvedFileStem
        )
    }

    public static func safeIdentifier(_ value: String) -> String {
        let scalars = value.unicodeScalars.map { scalar -> Character in
            let v = scalar.value
            let isAsciiAlphaNum = (v >= 0x30 && v <= 0x39) || (v >= 0x41 && v <= 0x5A) || (v >= 0x61 && v <= 0x7A)
            let isAllowedPunct = v == 0x2D || v == 0x5F
            return (isAsciiAlphaNum || isAllowedPunct) ? Character(scalar) : "-"
        }
        var cleaned = String(scalars)
        while cleaned.contains("--") {
            cleaned = cleaned.replacingOccurrences(of: "--", with: "-")
        }
        cleaned = cleaned.trimmingCharacters(in: CharacterSet(charactersIn: "-_"))
        return cleaned.isEmpty ? UUID().uuidString : cleaned
    }

    private static func timestamp() -> String {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        return formatter.string(from: Date())
    }
}

public struct LocalRecordingDirectory: Equatable, Sendable {
    public let directoryId: String
    public let directoryURL: URL
    public let manifestURL: URL
    public let transcriptionAudioURL: URL
    public let reviewAudioURL: URL
    public let fileStem: String

    public init(
        directoryId: String,
        directoryURL: URL,
        manifestURL: URL,
        transcriptionAudioURL: URL,
        reviewAudioURL: URL,
        fileStem: String? = nil
    ) {
        self.directoryId = directoryId
        self.directoryURL = directoryURL
        self.manifestURL = manifestURL
        self.transcriptionAudioURL = transcriptionAudioURL
        self.reviewAudioURL = reviewAudioURL
        if let resolved = RecordingFileNaming.sanitizeFileStem(fileStem) {
            self.fileStem = resolved
        } else {
            let leaf = reviewAudioURL.lastPathComponent
            if leaf.hasSuffix(".m4a"), let stem = RecordingFileNaming.sanitizeFileStem(String(leaf.dropLast(4))) {
                self.fileStem = stem
            } else {
                self.fileStem = "meeting-review"
            }
        }
    }
}
