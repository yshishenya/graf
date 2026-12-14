import Foundation
import TwoBrainRecAppCore

#if canImport(XCTest)
import XCTest

final class LocalRecordingStoreTests: XCTestCase {
    func testCreatesSafeSessionDirectoryAndArtifactURLs() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("local-recording-store-tests-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }

        let directory = try LocalRecordingStore(rootURL: root)
            .createDirectory(sessionId: "session/with unsafe spaces")

        XCTAssertTrue(FileManager.default.fileExists(atPath: directory.directoryURL.path))
        XCTAssertFalse(directory.directoryId.contains("/"))
        XCTAssertEqual(directory.manifestURL.lastPathComponent, "manifest.json")
        XCTAssertEqual(directory.transcriptionAudioURL.lastPathComponent, "meeting-transcription.wav")
        XCTAssertEqual(directory.reviewAudioURL.lastPathComponent, "meeting-review.m4a")
    }

    func testDefaultRootUsesChannelFolder() {
        let applicationSupport = FileManager.default.temporaryDirectory
            .appendingPathComponent("local-recording-root-tests-\(UUID().uuidString)", isDirectory: true)

        let production = LocalRecordingStore.defaultRootURL(
            fileManager: .default,
            applicationSupportURL: applicationSupport,
            channel: .production
        )
        let dev = LocalRecordingStore.defaultRootURL(
            fileManager: .default,
            applicationSupportURL: applicationSupport,
            channel: .installedDev
        )

        XCTAssertEqual(
            production.standardizedFileURL,
            applicationSupport.appendingPathComponent("GRAF/Recordings", isDirectory: true).standardizedFileURL
        )
        XCTAssertEqual(
            dev.standardizedFileURL,
            applicationSupport.appendingPathComponent("GRAF Dev/Recordings", isDirectory: true).standardizedFileURL
        )
    }
}
#endif
