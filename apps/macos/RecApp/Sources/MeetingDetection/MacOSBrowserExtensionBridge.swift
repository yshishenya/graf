import Darwin
import Foundation
import TwoBrainRecShared

public enum BrowserMicMuteState: String, Codable, Equatable, Sendable {
    case muted
    case unmuted
    case unknown
}

public struct BrowserExtensionMeetingEvent: Codable, Equatable, Sendable {
    public let version: Int
    public let browser: String
    public let tabId: String
    public let origin: String
    public let pathClass: String
    public let pageState: BrowserMeetingPageState
    public let sanitizedTitle: String?
    public let micActive: Bool
    public let micMuteState: BrowserMicMuteState
    public let audible: Bool
    public let observedAt: Date

    private enum CodingKeys: String, CodingKey {
        case version, browser, tabId, origin, pathClass, pageState, sanitizedTitle, micActive, micMuteState, audible, observedAt
    }

    public init(
        version: Int = 1,
        browser: String,
        tabId: String,
        origin: String,
        pathClass: String,
        pageState: BrowserMeetingPageState,
        sanitizedTitle: String? = nil,
        micActive: Bool,
        micMuteState: BrowserMicMuteState = .unknown,
        audible: Bool,
        observedAt: Date = Date()
    ) {
        self.version = version
        self.browser = browser
        self.tabId = tabId
        self.origin = origin
        self.pathClass = pathClass
        self.pageState = pageState
        self.sanitizedTitle = sanitizedTitle
        self.micActive = micActive
        self.micMuteState = micMuteState
        self.audible = audible
        self.observedAt = observedAt
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        version = try container.decode(Int.self, forKey: .version)
        browser = try container.decode(String.self, forKey: .browser)
        tabId = try container.decode(String.self, forKey: .tabId)
        origin = try container.decode(String.self, forKey: .origin)
        pathClass = try container.decode(String.self, forKey: .pathClass)
        pageState = try container.decode(BrowserMeetingPageState.self, forKey: .pageState)
        sanitizedTitle = try container.decodeIfPresent(String.self, forKey: .sanitizedTitle)
        micActive = try container.decode(Bool.self, forKey: .micActive)
        if let rawMute = try container.decodeIfPresent(String.self, forKey: .micMuteState) {
            guard let parsed = BrowserMicMuteState(rawValue: rawMute) else {
                throw DecodingError.dataCorruptedError(
                    forKey: .micMuteState,
                    in: container,
                    debugDescription: "Invalid micMuteState value"
                )
            }
            micMuteState = parsed
        } else {
            micMuteState = .unknown
        }
        audible = try container.decode(Bool.self, forKey: .audible)
        observedAt = try container.decode(Date.self, forKey: .observedAt)
    }

    public var host: String? {
        guard let url = URL(string: origin),
              let scheme = url.scheme?.lowercased(),
              scheme == "https" else {
            return nil
        }
        return MeetingServiceCatalog.sanitizedDomain(for: url)
    }

    public func isSafePayload() -> Bool {
        let allowedPathClasses: Set<String> = ["meeting_room", "landing", "settings", "page", "join_intent"]
        guard version == 1,
              browser.range(of: #"^[a-z0-9_.-]{1,64}$"#, options: .regularExpression) != nil,
              tabId.range(of: #"^[A-Za-z0-9_.:-]{1,80}$"#, options: .regularExpression) != nil,
              origin.utf8.count <= 256,
              let components = URLComponents(string: origin),
              let scheme = components.scheme?.lowercased(), scheme == "https",
              components.user == nil, components.password == nil,
              components.query == nil, components.fragment == nil,
              components.path.isEmpty,
              host != nil,
              allowedPathClasses.contains(pathClass) else {
            return false
        }
        if let sanitizedTitle {
            guard sanitizedTitle.count <= 200,
                  !sanitizedTitle.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) }),
                  MeetingTitleExtractor.isSafeTitle(sanitizedTitle) else {
                return false
            }
        }
        return true
    }
}

/// Validates sanitized Native Messaging JSON payloads from our Chromium/Firefox extension
/// over a private local Unix socket (`0600`). Query strings, tokens, cookies and paths are rejected.
public final class MacOSBrowserExtensionBridge: @unchecked Sendable {
    public static let nativeMessagingHostName = "pro.2brain.graf.bridge"
    public static let maxFrameBytes = 16 * 1024

    public typealias MicMuteStateCallback = @Sendable (
        _ tabKey: String,
        _ browser: String,
        _ newState: BrowserMicMuteState,
        _ previousState: BrowserMicMuteState
    ) -> Void

    private let lock = NSLock()
    private var activeTabs: [String: BrowserExtensionMeetingEvent] = [:]
    private var lastJoinedMuteStateByTab: [String: BrowserMicMuteState] = [:]
    private var micMuteCallback: MicMuteStateCallback?
    private let staleInterval: TimeInterval
    private var listenFD: Int32 = -1
    private var socketPath: String?
    private var acceptQueue: DispatchQueue?
    private var isStopping = false

    public var onMicMuteStateChange: MicMuteStateCallback? {
        get {
            lock.lock()
            defer { lock.unlock() }
            return micMuteCallback
        }
        set {
            lock.lock()
            micMuteCallback = newValue
            lock.unlock()
        }
    }

    public init(staleInterval: TimeInterval = 30) {
        self.staleInterval = staleInterval
    }

    deinit {
        stopListening()
    }

    /// Start listening on a private local Unix domain socket (`0600`) for
    /// length-prefixed Native Messaging JSON frames or newline-delimited JSON.
    @discardableResult
    public func startListening(at url: URL = MacOSBrowserExtensionBridge.socketURL()) -> Bool {
        lock.lock()
        if listenFD >= 0 {
            lock.unlock()
            return true
        }
        isStopping = false
        lock.unlock()

        try? FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(),
            withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        _ = chmod(url.deletingLastPathComponent().path, 0o700)
        let path = url.path
        guard path.utf8.count < MemoryLayout.size(ofValue: sockaddr_un().sun_path) else {
            return false
        }
        unlink(path)
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        withUnsafeMutableBytes(of: &addr.sun_path) { dest in
            path.utf8CString.withUnsafeBytes { src in
                dest.copyBytes(from: src.prefix(dest.count - 1))
            }
        }
        let bindResult = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard bindResult == 0 else {
            close(fd)
            return false
        }
        _ = chmod(path, 0o600)
        guard listen(fd, 8) == 0 else {
            close(fd)
            unlink(path)
            return false
        }

        let queue = DispatchQueue(label: "pro.2brain.graf.browser-extension-bridge", qos: .utility)
        lock.lock()
        listenFD = fd
        socketPath = path
        acceptQueue = queue
        lock.unlock()

        queue.async { [weak self] in
            self?.acceptLoop(listenFD: fd)
        }
        return true
    }

    public func stopListening() {
        lock.lock()
        isStopping = true
        let fd = listenFD
        let path = socketPath
        listenFD = -1
        socketPath = nil
        acceptQueue = nil
        lock.unlock()
        if fd >= 0 {
            close(fd)
        }
        if let path {
            unlink(path)
        }
    }

    private func acceptLoop(listenFD: Int32) {
        while true {
            lock.lock()
            let stopping = isStopping
            lock.unlock()
            if stopping { break }
            let clientFD = accept(listenFD, nil, nil)
            if clientFD < 0 {
                if errno == EINTR { continue }
                break
            }
            defer { close(clientFD) }
            // Bounded receive timeout so a stalled local peer never blocks acceptLoop.
            var timeout = timeval(tv_sec: 2, tv_usec: 0)
            _ = setsockopt(clientFD, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))

            var header = [UInt8](repeating: 0, count: 4)
            guard Self.readExact(fd: clientFD, into: &header, count: 4) else { continue }
            let payloadData: Data
            // Every valid length-prefixed frame (<= 16 KiB) has zero bytes in header[2..3],
            // whereas a UTF-8 JSON object starting with '{' never contains NUL bytes.
            let isNewlineJSON = header[0] == UInt8(ascii: "{") && !header.contains(0)
            if isNewlineJSON {
                var body = Data(header)
                var chunk = [UInt8](repeating: 0, count: 2048)
                var sawNewline = body.contains(0x0A)
                while !sawNewline && body.count <= Self.maxFrameBytes {
                    let n = read(clientFD, &chunk, min(chunk.count, Self.maxFrameBytes + 1 - body.count))
                    if n < 0 {
                        if errno == EINTR { continue }
                        break
                    }
                    if n == 0 { break }
                    if let nlIndex = chunk[0..<n].firstIndex(of: 0x0A) {
                        body.append(contentsOf: chunk[0..<nlIndex])
                        sawNewline = true
                    } else {
                        body.append(contentsOf: chunk[0..<n])
                    }
                }
                guard body.count <= Self.maxFrameBytes else { continue }
                payloadData = body
            } else {
                let length = Int(header[0]) | (Int(header[1]) << 8) | (Int(header[2]) << 16) | (Int(header[3]) << 24)
                guard length > 0, length <= Self.maxFrameBytes else { continue }
                var body = [UInt8](repeating: 0, count: length)
                guard Self.readExact(fd: clientFD, into: &body, count: length) else { continue }
                payloadData = Data(body)
            }
            if let event = Self.decodeValidatedEvent(from: payloadData) {
                _ = ingest(event: event)
            }
        }
    }

    private static func readExact(fd: Int32, into buffer: inout [UInt8], count: Int) -> Bool {
        var offset = 0
        while offset < count {
            let n = buffer.withUnsafeMutableBytes { buf in
                read(fd, buf.baseAddress!.advanced(by: offset), count - offset)
            }
            if n < 0 {
                if errno == EINTR { continue }
                return false
            }
            if n == 0 { return false }
            offset += n
        }
        return true
    }

    public static func decodeValidatedEvent(from data: Data) -> BrowserExtensionMeetingEvent? {
        guard !data.isEmpty, data.count <= maxFrameBytes else { return nil }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        guard let event = try? decoder.decode(BrowserExtensionMeetingEvent.self, from: data),
              event.isSafePayload() else {
            return nil
        }
        return event
    }

    @discardableResult
    public func ingest(event: BrowserExtensionMeetingEvent, now: Date = Date()) -> Bool {
        guard event.isSafePayload() else { return false }
        let age = now.timeIntervalSince(event.observedAt)
        guard age >= -60, age <= staleInterval else { return false }
        let key = "\(event.browser):\(event.tabId)"
        var callbackToInvoke: (MicMuteStateCallback, BrowserMicMuteState, BrowserMicMuteState)?
        lock.lock()
        let previousJoinedMute = lastJoinedMuteStateByTab[key]
        if event.pageState == .unknown || (!event.micActive && !event.audible && event.pageState != .joinedMeeting) {
            activeTabs.removeValue(forKey: key)
            if let prev = previousJoinedMute, prev != .unknown {
                lastJoinedMuteStateByTab.removeValue(forKey: key)
                if let cb = micMuteCallback {
                    callbackToInvoke = (cb, .unknown, prev)
                }
            } else {
                lastJoinedMuteStateByTab.removeValue(forKey: key)
            }
        } else {
            if activeTabs.count >= 64 {
                pruneLocked(now: now)
            }
            activeTabs[key] = event
            if event.pageState == .joinedMeeting {
                let prev = previousJoinedMute ?? .unknown
                if event.micMuteState != prev {
                    lastJoinedMuteStateByTab[key] = event.micMuteState
                    if let cb = micMuteCallback {
                        callbackToInvoke = (cb, event.micMuteState, prev)
                    }
                }
            } else if let prev = previousJoinedMute, prev != .unknown {
                lastJoinedMuteStateByTab.removeValue(forKey: key)
                if let cb = micMuteCallback {
                    callbackToInvoke = (cb, .unknown, prev)
                }
            }
        }
        lock.unlock()
        if let (cb, newState, oldState) = callbackToInvoke {
            cb(key, event.browser, newState, oldState)
        }
        return true
    }

    public func currentEvents(now: Date = Date()) -> [BrowserExtensionMeetingEvent] {
        lock.lock()
        defer { lock.unlock() }
        pruneLocked(now: now)
        return activeTabs.values.sorted { $0.observedAt > $1.observedAt }
    }

    private func pruneLocked(now: Date) {
        activeTabs = activeTabs.filter {
            let age = now.timeIntervalSince($0.value.observedAt)
            return age >= -60 && age <= staleInterval
        }
        lastJoinedMuteStateByTab = lastJoinedMuteStateByTab.filter { activeTabs[$0.key] != nil }
    }

    public static func socketURL(applicationSupportDirectory: URL = MeetingDetectionAppModule.applicationSupportDirectory()) -> URL {
        applicationSupportDirectory.appendingPathComponent("bridge.sock")
    }

    public static func nativeMessagingHostManifest(
        executablePath: String,
        chromiumExtensionOrigins: [String],
        firefoxExtensionIDs: [String] = []
    ) -> [String: Any] {
        var manifest: [String: Any] = [
            "name": nativeMessagingHostName,
            "description": "GRAF Desktop meeting metadata bridge",
            "path": executablePath,
            "type": "stdio",
            "allowed_origins": chromiumExtensionOrigins
        ]
        if !firefoxExtensionIDs.isEmpty {
            manifest["allowed_extensions"] = firefoxExtensionIDs
        }
        return manifest
    }
}
