import Foundation

/// Opt-in AppleScript tab inspector for scriptable macOS browsers (reads background tabs too).
/// Strictly gated behind `enabled == true` so GRAF never triggers Automation prompts unprompted.
public enum MacOSBrowserScriptingProvider {
    private static let chromiumBundleIDs: Set<String> = [
        "com.google.chrome",
        "com.google.chrome.beta",
        "com.google.chrome.canary",
        "com.microsoft.edgemac",
        "com.microsoft.edgemac.beta",
        "ru.yandex.desktop.yandex-browser",
        "com.yandex.browser",
        "com.brave.browser",
        "com.vivaldi.vivaldi",
        "com.operasoftware.opera",
        "com.operasoftware.operagx",
        "company.thebrowser.browser",
        "org.chromium.chromium"
    ]

    private static let safariBundleIDs: Set<String> = [
        "com.apple.safari",
        "com.apple.safaritechnologypreview"
    ]

    public static func supportsScripting(bundleID: String) -> Bool {
        let lower = bundleID.lowercased()
        return chromiumBundleIDs.contains(lower) || safariBundleIDs.contains(lower)
    }

    public static func observeAllTabs(bundleID: String, enabled: Bool) -> [MacOSBrowserTabObservation] {
        guard enabled, supportsScripting(bundleID: bundleID) else { return [] }
        let lower = bundleID.lowercased()
        let scriptText: String
        if safariBundleIDs.contains(lower) {
            scriptText = safariScript(bundleID: bundleID)
        } else if lower == "company.thebrowser.browser" {
            scriptText = arcScript()
        } else {
            scriptText = chromiumScript(bundleID: bundleID)
        }
        let boundedScript = "with timeout of 1 seconds\n\(scriptText)\nend timeout"
        let rawOutput = runScriptOffMainThread(boundedScript)
        guard let raw = rawOutput else { return [] }
        return parseTabLines(raw, bundleID: bundleID)
    }

    private static func runScriptOffMainThread(_ source: String) -> String? {
        final class OutputBox: @unchecked Sendable {
            private let lock = NSLock()
            private var data = Data()
            func set(_ newData: Data) {
                lock.lock()
                data = newData
                lock.unlock()
            }
            func get() -> Data {
                lock.lock()
                defer { lock.unlock() }
                return data
            }
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        process.arguments = ["-e", source]
        let outPipe = Pipe()
        let errPipe = Pipe()
        process.standardOutput = outPipe
        process.standardError = errPipe
        let outBox = OutputBox()
        let readGroup = DispatchGroup()
        let sema = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in sema.signal() }
        do {
            try process.run()
        } catch {
            return nil
        }
        // Drain stdout and stderr concurrently so >64 KiB output cannot deadlock the child.
        readGroup.enter()
        DispatchQueue.global(qos: .utility).async {
            outBox.set(outPipe.fileHandleForReading.readDataToEndOfFile())
            readGroup.leave()
        }
        readGroup.enter()
        DispatchQueue.global(qos: .utility).async {
            _ = errPipe.fileHandleForReading.readDataToEndOfFile()
            readGroup.leave()
        }
        if sema.wait(timeout: .now() + .milliseconds(1500)) == .timedOut {
            process.terminate()
            _ = sema.wait(timeout: .now() + .milliseconds(250))
            return nil
        }
        _ = readGroup.wait(timeout: .now() + .milliseconds(250))
        guard process.terminationStatus == 0 else { return nil }
        return String(data: outBox.get(), encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func parseTabLines(_ raw: String, bundleID: String) -> [MacOSBrowserTabObservation] {
        var tabs: [MacOSBrowserTabObservation] = []
        let lines = raw.contains("\u{1E}")
            ? raw.split(separator: "\u{1E}", omittingEmptySubsequences: true)
            : raw.split(separator: "\n", omittingEmptySubsequences: true)
        for line in lines.prefix(200) {
            let parts = line.contains("\u{1F}")
                ? line.split(separator: "\u{1F}", omittingEmptySubsequences: false)
                : line.split(separator: "\t", omittingEmptySubsequences: false)
            guard parts.count >= 2 else { continue }
            let urlText = String(parts[0]).trimmingCharacters(in: .whitespacesAndNewlines)
            let titleText = String(parts[1])
                .replacingOccurrences(of: "\n", with: " ")
                .replacingOccurrences(of: "\r", with: " ")
                .replacingOccurrences(of: "\t", with: " ")
                .trimmingCharacters(in: .whitespacesAndNewlines)
            let isActive = parts.count >= 3 ? parts[2] == "1" : false
            guard let url = URL(string: urlText),
                  let scheme = url.scheme?.lowercased(),
                  scheme == "https" || scheme == "http",
                  url.host?.isEmpty == false else {
                continue
            }
            tabs.append(MacOSBrowserTabObservation(
                browserBundleID: bundleID,
                url: url,
                title: titleText.isEmpty ? nil : titleText,
                isActiveTab: isActive,
                hasAudioOrMicIndicator: false,
                source: "applescript_tab"
            ))
        }
        return tabs
    }

    private static func chromiumScript(bundleID: String) -> String {
        let escaped = bundleID.replacingOccurrences(of: "\"", with: "")
        return """
        set sep to ASCII character 31
        set recSep to ASCII character 30
        tell application id "\(escaped)"
            set output to ""
            set winList to every window
            repeat with w in winList
                try
                    set activeIdx to active tab index of w
                on error
                    set activeIdx to -1
                end try
                set tabIdx to 0
                repeat with t in (every tab of w)
                    set tabIdx to tabIdx + 1
                    set tabFlag to "0"
                    if tabIdx is activeIdx then set tabFlag to "1"
                    try
                        set u to URL of t
                        set ti to title of t
                        set output to output & u & sep & ti & sep & tabFlag & recSep
                    end try
                end repeat
            end repeat
            return output
        end tell
        """
    }

    private static func arcScript() -> String {
        """
        set sep to ASCII character 31
        set recSep to ASCII character 30
        tell application id "company.thebrowser.Browser"
            set output to ""
            repeat with w in (every window)
                try
                    set activeURL to URL of active tab of w
                on error
                    set activeURL to ""
                end try
                repeat with t in (every tab of w)
                    try
                        set u to URL of t
                        set ti to title of t
                        set tabFlag to "0"
                        if u is activeURL then set tabFlag to "1"
                        set output to output & u & sep & ti & sep & tabFlag & recSep
                    end try
                end repeat
            end repeat
            return output
        end tell
        """
    }

    private static func safariScript(bundleID: String) -> String {
        let escaped = bundleID.replacingOccurrences(of: "\"", with: "")
        return """
        set sep to ASCII character 31
        set recSep to ASCII character 30
        tell application id "\(escaped)"
            set output to ""
            repeat with w in (every window)
                try
                    set curTab to current tab of w
                    set curURL to URL of curTab
                on error
                    set curURL to ""
                end try
                repeat with t in (every tab of w)
                    try
                        set u to URL of t
                        set ti to name of t
                        set tabFlag to "0"
                        if u is curURL then set tabFlag to "1"
                        set output to output & u & sep & ti & sep & tabFlag & recSep
                    end try
                end repeat
            end repeat
            return output
        end tell
        """
    }
}
