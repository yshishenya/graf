import Darwin
import Foundation

// Компактный нативный помощник Native Messaging (stdio <-> Unix-сокет bridge.sock).
// Встраивается внутрь GRAF.app/Contents/Helpers/graf-browser-bridge-host, подписывается
// Developer ID и обновляется вместе с приложением (включая Sparkle), без Python.
signal(SIGPIPE, SIG_IGN)
private let maxFrameBytes = 16 * 1024

private func resolveSocketPath() -> String {
    let env = ProcessInfo.processInfo.environment
    let base: URL
    if let override = env["GRAF_APPLICATION_SUPPORT_DIRECTORY"], !override.isEmpty {
        base = URL(fileURLWithPath: override, isDirectory: true)
    } else {
        base = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support", isDirectory: true)
    }

    let channelFolder: String
    if let explicit = env["GRAF_APP_CHANNEL"], explicit == "dev" {
        channelFolder = "GRAF Dev"
    } else if let explicit = env["GRAF_APP_CHANNEL"], explicit == "prod" {
        channelFolder = "GRAF"
    } else {
        // Определяем канал по раскрытому пути бинарника (с учётом симлинков).
        let components = URL(fileURLWithPath: CommandLine.arguments[0])
            .resolvingSymlinksInPath()
            .pathComponents
        if components.contains("GRAF Dev.app") {
            channelFolder = "GRAF Dev"
        } else if components.contains("GRAF.app") {
            channelFolder = "GRAF"
        } else {
            let prod = base.appendingPathComponent("GRAF/MeetingDetection/bridge.sock").path
            let dev = base.appendingPathComponent("GRAF Dev/MeetingDetection/bridge.sock").path
            channelFolder = (FileManager.default.fileExists(atPath: prod) || !FileManager.default.fileExists(atPath: dev))
                ? "GRAF" : "GRAF Dev"
        }
    }

    return base
        .appendingPathComponent(channelFolder, isDirectory: true)
        .appendingPathComponent("MeetingDetection", isDirectory: true)
        .appendingPathComponent("bridge.sock")
        .path
}

private func readExact(fd: Int32, count: Int) -> [UInt8]? {
    var buffer = [UInt8](repeating: 0, count: count)
    var offset = 0
    while offset < count {
        let readCount = buffer.withUnsafeMutableBytes { raw -> Int in
            guard let base = raw.baseAddress else { return -1 }
            return Darwin.read(fd, base.advanced(by: offset), count - offset)
        }
        if readCount < 0 {
            if errno == EINTR { continue }
            return nil
        }
        if readCount == 0 {
            return nil
        }
        offset += readCount
    }
    return buffer
}

private func writeExact(fd: Int32, bytes: [UInt8]) -> Bool {
    var offset = 0
    while offset < bytes.count {
        let written = bytes.withUnsafeBytes { raw -> Int in
            guard let base = raw.baseAddress else { return -1 }
            return Darwin.write(fd, base.advanced(by: offset), bytes.count - offset)
        }
        if written < 0 {
            if errno == EINTR { continue }
            return false
        }
        if written == 0 {
            return false
        }
        offset += written
    }
    return true
}

private func encodeFrame(_ payload: [UInt8]) -> [UInt8] {
    var len = UInt32(payload.count).littleEndian
    let header = withUnsafeBytes(of: &len) { Array($0) }
    return header + payload
}

private func forward(payload: [UInt8], socketPath: String) -> Bool {
    let utf8 = Array(socketPath.utf8)
    var addr = sockaddr_un()
    let maxLen = MemoryLayout.size(ofValue: addr.sun_path)
    guard utf8.count < maxLen else { return false }

    let sock = Darwin.socket(AF_UNIX, SOCK_STREAM, 0)
    guard sock >= 0 else { return false }
    defer { _ = Darwin.close(sock) }

    var timeout = timeval(tv_sec: 1, tv_usec: 0)
    _ = setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
    _ = setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))

    addr.sun_family = sa_family_t(AF_UNIX)
    withUnsafeMutablePointer(to: &addr.sun_path) { ptr in
        ptr.withMemoryRebound(to: UInt8.self, capacity: maxLen) { dest in
            for idx in 0..<utf8.count {
                dest[idx] = utf8[idx]
            }
            dest[utf8.count] = 0
        }
    }

    let addrLen = socklen_t(MemoryLayout<sa_family_t>.size + utf8.count + 1)
    let connected = withUnsafePointer(to: &addr) { ptr in
        ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockAddr in
            Darwin.connect(sock, sockAddr, addrLen)
        }
    }
    guard connected == 0 else { return false }
    return writeExact(fd: sock, bytes: encodeFrame(payload))
}

guard let header = readExact(fd: STDIN_FILENO, count: 4) else {
    exit(0)
}
let length = header.withUnsafeBytes { raw -> UInt32 in
    UInt32(littleEndian: raw.loadUnaligned(as: UInt32.self))
}
guard length > 0, length <= UInt32(maxFrameBytes), let payload = readExact(fd: STDIN_FILENO, count: Int(length)) else {
    exit(0)
}

let ok = forward(payload: payload, socketPath: resolveSocketPath())
let reply = Array((ok ? "{\"ok\":true}" : "{\"ok\":false}").utf8)
_ = writeExact(fd: STDOUT_FILENO, bytes: encodeFrame(reply))
