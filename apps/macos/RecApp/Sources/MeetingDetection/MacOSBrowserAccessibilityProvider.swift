import AppKit
import ApplicationServices
import Foundation

public struct MacOSBrowserTabObservation: Equatable, Sendable {
    public let browserBundleID: String
    public let url: URL?
    public let title: String?
    public let isActiveTab: Bool
    public let hasAudioOrMicIndicator: Bool
    public let source: String

    public init(
        browserBundleID: String,
        url: URL? = nil,
        title: String? = nil,
        isActiveTab: Bool = true,
        hasAudioOrMicIndicator: Bool = false,
        source: String
    ) {
        self.browserBundleID = browserBundleID
        self.url = url
        self.title = title
        self.isActiveTab = isActiveTab
        self.hasAudioOrMicIndicator = hasAudioOrMicIndicator
        self.source = source
    }
}

/// Optional universal browser inspector using macOS Accessibility (`AXUIElement`).
/// Works across Chrome, Safari, Firefox, Arc, Zen, Brave, Edge, Vivaldi, Opera, Yandex Browser.
/// Never prompts automatically; callers check `isTrusted()` and call `requestPermission()`
/// strictly from an explicit user action in Settings.
public enum MacOSBrowserAccessibilityProvider {
    public static func isTrusted() -> Bool {
        AXIsProcessTrusted()
    }

    @discardableResult
    public static func requestPermission() -> Bool {
        let key = "AXTrustedCheckOptionPrompt" as CFString
        let options = [key: true] as CFDictionary
        return AXIsProcessTrustedWithOptions(options)
    }

    public static func observeTabs(pid: pid_t, bundleID: String, enabled: Bool) -> [MacOSBrowserTabObservation] {
        guard enabled, isTrusted(), pid > 0 else { return [] }
        let appElement = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(appElement, 0.25)
        guard let windows = copyAttribute(appElement, kAXWindowsAttribute as String) as? [AXUIElement] else {
            return []
        }

        var observations: [MacOSBrowserTabObservation] = []
        for window in windows.prefix(8) {
            let windowTitle = (copyAttribute(window, kAXTitleAttribute as String) as? String)?
                .trimmingCharacters(in: .whitespacesAndNewlines)
            var foundURL: URL?
            var foundAudioTabs: [String] = []
            // Stay in browser chrome (maxDepth 5) and never enter AXWebArea DOM inputs.
            scanElement(window, depth: 0, maxDepth: 5, budget: &foundURL, audioTabs: &foundAudioTabs)

            if foundURL != nil || (windowTitle?.isEmpty == false) {
                observations.append(MacOSBrowserTabObservation(
                    browserBundleID: bundleID,
                    url: foundURL,
                    title: windowTitle,
                    isActiveTab: true,
                    hasAudioOrMicIndicator: false,
                    source: "accessibility_window"
                ))
            }
            for tabTitle in foundAudioTabs.prefix(4) {
                observations.append(MacOSBrowserTabObservation(
                    browserBundleID: bundleID,
                    url: nil,
                    title: tabTitle,
                    isActiveTab: false,
                    hasAudioOrMicIndicator: true,
                    source: "accessibility_audio_tab"
                ))
            }
        }
        return observations
    }

    private static let audioTabMarkers: [String] = [
        "audio playing", "playing audio", "using your microphone",
        "using your camera", "tab muted", "воспроизводится звук",
        "вкладка использует микрофон", "использует камеру"
    ]

    private static func scanElement(
        _ element: AXUIElement,
        depth: Int,
        maxDepth: Int,
        budget foundURL: inout URL?,
        audioTabs: inout [String]
    ) {
        guard depth <= maxDepth else { return }
        if foundURL != nil && audioTabs.count >= 4 { return }

        let role = copyAttribute(element, kAXRoleAttribute as String) as? String
        // Never descend into web page content (eliminates reading form inputs and speeds up scans).
        if role == "AXWebArea" { return }
        let desc = (copyAttribute(element, kAXDescriptionAttribute as String) as? String) ?? ""
        let title = (copyAttribute(element, kAXTitleAttribute as String) as? String) ?? ""
        let help = (copyAttribute(element, kAXHelpAttribute as String) as? String) ?? ""

        if foundURL == nil, role == (kAXTextFieldRole as String) || role == (kAXComboBoxRole as String) {
            let meta = (desc + " " + title).lowercased()
            let looksLikeAddressBar = meta.contains("address") || meta.contains("url") ||
                meta.contains("location") || meta.contains("адрес") || meta.contains("search bar")
            if looksLikeAddressBar, let raw = copyAttribute(element, kAXValueAttribute as String) as? String {
                foundURL = normalizedAddressBarURL(raw)
            }
        }

        if role == (kAXRadioButtonRole as String) || role == "AXTabButton" {
            let combined = "\(title) \(desc) \(help)".lowercased()
            if audioTabMarkers.contains(where: { combined.contains($0) }) {
                let candidate = !title.isEmpty ? title : desc
                if !candidate.isEmpty {
                    audioTabs.append(candidate)
                }
            }
        }

        guard let children = copyAttribute(element, kAXChildrenAttribute as String) as? [AXUIElement] else {
            return
        }
        for child in children.prefix(40) {
            scanElement(child, depth: depth + 1, maxDepth: maxDepth, budget: &foundURL, audioTabs: &audioTabs)
        }
    }

    static func normalizedAddressBarURL(_ raw: String) -> URL? {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, trimmed.utf8.count <= 4096, !trimmed.contains(" ") else { return nil }
        let candidate = trimmed.contains("://") ? trimmed : "https://\(trimmed)"
        guard let url = URL(string: candidate),
              let components = URLComponents(url: url, resolvingAgainstBaseURL: false),
              components.user == nil, components.password == nil,
              let scheme = components.scheme?.lowercased(),
              scheme == "https" || scheme == "http",
              let host = components.host, host.contains(".") else {
            return nil
        }
        return url
    }

    private static func copyAttribute(_ element: AXUIElement, _ attribute: String) -> CFTypeRef? {
        AXUIElementSetMessagingTimeout(element, 0.25)
        var value: CFTypeRef?
        let status = AXUIElementCopyAttributeValue(element, attribute as CFString, &value)
        return status == .success ? value : nil
    }
}
