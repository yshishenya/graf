import AppKit
import CoreGraphics
import Foundation
import TwoBrainRecShared

public struct MacOSWindowSnapshot: Equatable, Sendable {
    public let pid: pid_t
    public let bundleID: String?
    public let ownerName: String
    public let windowTitle: String
    public let layer: Int

    public init(pid: pid_t, bundleID: String?, ownerName: String, windowTitle: String, layer: Int = 0) {
        self.pid = pid
        self.bundleID = bundleID
        self.ownerName = ownerName
        self.windowTitle = windowTitle
        self.layer = layer
    }
}

/// Reads on-screen window titles using the existing Screen Recording permission
/// (no additional macOS prompt) and inspects local PWA wrapper Info.plist files.
/// Never logs raw titles or URLs.
public enum MacOSWindowMetadataProvider {
    public static func visibleWindows(targetPIDs: Set<pid_t>? = nil) -> [MacOSWindowSnapshot] {
        guard let list = CGWindowListCopyWindowInfo(
            [.optionOnScreenOnly, .excludeDesktopElements],
            kCGNullWindowID
        ) as? [[String: Any]] else {
            return []
        }

        var results: [MacOSWindowSnapshot] = []
        results.reserveCapacity(min(list.count, 64))
        var bundleCache: [pid_t: String] = [:]

        for entry in list {
            guard let pidNumber = entry[kCGWindowOwnerPID as String] as? NSNumber else { continue }
            let pid = pid_t(pidNumber.int32Value)
            if let targetPIDs, !targetPIDs.contains(pid) { continue }
            let layer = (entry[kCGWindowLayer as String] as? NSNumber)?.intValue ?? 0
            guard layer == 0 else { continue }
            guard let rawTitle = entry[kCGWindowName as String] as? String else { continue }
            let title = rawTitle.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !title.isEmpty else { continue }
            let ownerName = (entry[kCGWindowOwnerName as String] as? String) ?? ""
            let bundleID: String?
            if let cached = bundleCache[pid] {
                bundleID = cached.isEmpty ? nil : cached
            } else {
                let resolved = NSRunningApplication(processIdentifier: pid)?.bundleIdentifier
                bundleCache[pid] = resolved ?? ""
                bundleID = resolved
            }
            results.append(MacOSWindowSnapshot(
                pid: pid,
                bundleID: bundleID,
                ownerName: ownerName,
                windowTitle: title,
                layer: layer
            ))
        }
        return results
    }

    public static func windowTitles(forBundleID bundleID: String) -> [String] {
        let lower = bundleID.lowercased()
        return visibleWindows()
            .filter { $0.bundleID?.lowercased() == lower }
            .map(\.windowTitle)
    }

    /// Extract launch URL from a macOS Chrome/Edge/Yandex/Brave/Vivaldi/Safari Web App bundle.
    public static func pwaLaunchURL(forApplicationURL appURL: URL) -> URL? {
        let infoURL = appURL.appendingPathComponent("Contents/Info.plist")
        guard let data = try? Data(contentsOf: infoURL),
              let plist = try? PropertyListSerialization.propertyList(from: data, options: [], format: nil) as? [String: Any]
        else {
            return nil
        }
        return pwaLaunchURL(fromInfoPlist: plist)
    }

    static func pwaLaunchURL(fromInfoPlist plist: [String: Any]) -> URL? {
        let directKeys = [
            "CrAppModeShortcutURL",
            "WKWebAppStartURL",
            "StartURL",
            "WebAppURL"
        ]
        for key in directKeys {
            if let raw = plist[key] as? String, let url = validatedHTTPURL(raw) {
                return url
            }
        }
        if let manifest = plist["Manifest"] as? [String: Any],
           let raw = manifest["start_url"] as? String,
           let url = validatedHTTPURL(raw) {
            return url
        }
        if let wkManifest = plist["WKWebAppManifest"] as? [String: Any] {
            if let raw = wkManifest["start_url"] as? String, let url = validatedHTTPURL(raw) {
                return url
            }
            if let raw = wkManifest["scope"] as? String, let url = validatedHTTPURL(raw) {
                return url
            }
        }
        return nil
    }

    private static func validatedHTTPURL(_ raw: String) -> URL? {
        guard raw.utf8.count <= 4096,
              let url = URL(string: raw.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = url.scheme?.lowercased(),
              scheme == "https" || scheme == "http",
              url.host?.isEmpty == false else {
            return nil
        }
        return url
    }
}
