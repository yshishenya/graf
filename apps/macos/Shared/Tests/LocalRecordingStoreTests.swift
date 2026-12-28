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
        XCTAssertEqual(directory.transcriptionAudioURL.lastPathComponent, "\(directory.fileStem).wav")
        XCTAssertEqual(directory.reviewAudioURL.lastPathComponent, "\(directory.fileStem).m4a")

        let localized = try LocalRecordingStore(rootURL: root)
            .createDirectory(
                sessionId: "kyrgyz-sync",
                startedAt: Date(timeIntervalSince1970: 1_782_473_400),
                contextLabel: "Кыргызча жолугушуу: ң, ө, ү"
            )
        XCTAssertTrue(localized.fileStem.contains("Кыргызча_жолугушуу_ң_ө_ү"))
        XCTAssertEqual(localized.transcriptionAudioURL.lastPathComponent, "\(localized.fileStem).wav")
        XCTAssertEqual(localized.reviewAudioURL.lastPathComponent, "\(localized.fileStem).m4a")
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
