import AppKit
import Foundation

public final class InterfacePreferencesStore {
    public static let minimumWindowSize = NSSize(width: 1040, height: 680)
    public static let windowFrameKey = "pro.2brain.graf.windowFrame"
    public static let inspectorExpandedKey = "pro.2brain.graf.inspectorExpanded"
    public static let selectedMicrophoneKey = "pro.2brain.graf.selectedMicrophoneDeviceID"
    public static let floatingPillOriginKey = "pro.2brain.graf.floatingPillOrigin"
    public static let micMuteHotkeyPreferenceKey = "pro.2brain.graf.micMuteGlobalHotkey"

    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    public var windowFrame: NSRect? {
        guard let value = defaults.string(forKey: Self.windowFrameKey) else { return nil }
        let frame = NSRectFromString(value)
        guard frame.width >= Self.minimumWindowSize.width,
              frame.height >= Self.minimumWindowSize.height,
              frame.width.isFinite,
              frame.height.isFinite else {
            return nil
        }
        return frame
    }

    public func saveWindowFrame(_ frame: NSRect) {
        guard frame.width.isFinite,
              frame.height.isFinite,
              frame.width >= Self.minimumWindowSize.width,
              frame.height >= Self.minimumWindowSize.height else {
            return
        }
        defaults.set(NSStringFromRect(frame), forKey: Self.windowFrameKey)
    }

    public static func clampedFrame(
        _ frame: NSRect,
        to visibleFrame: NSRect,
        minimumSize: NSSize = minimumWindowSize
    ) -> NSRect {
        var result = frame
        result.size.width = max(minimumSize.width, min(frame.width, visibleFrame.width))
        result.size.height = max(minimumSize.height, min(frame.height, visibleFrame.height))
        result.origin.x = min(max(frame.origin.x, visibleFrame.minX), visibleFrame.maxX - result.width)
        result.origin.y = min(max(frame.origin.y, visibleFrame.minY), visibleFrame.maxY - result.height)
        return result
    }

    public var inspectorExpanded: Bool {
        defaults.bool(forKey: Self.inspectorExpandedKey)
    }

    public func saveInspectorExpanded(_ value: Bool) {
        defaults.set(value, forKey: Self.inspectorExpandedKey)
    }

    public var selectedMicrophoneDeviceID: String? {
        guard let value = defaults.string(forKey: Self.selectedMicrophoneKey), !value.isEmpty else { return nil }
        return value
    }

    public func saveSelectedMicrophoneDeviceID(_ value: String?) {
        if let value, !value.isEmpty {
            defaults.set(value, forKey: Self.selectedMicrophoneKey)
        } else {
            defaults.removeObject(forKey: Self.selectedMicrophoneKey)
        }
    }

    public var floatingPillOrigin: NSPoint? {
        guard let value = defaults.string(forKey: Self.floatingPillOriginKey) else { return nil }
        let point = NSPointFromString(value)
        guard point.x.isFinite, point.y.isFinite else { return nil }
        return point
    }

    public func saveFloatingPillOrigin(_ value: NSPoint?) {
        if let value, value.x.isFinite, value.y.isFinite {
            defaults.set(NSStringFromPoint(value), forKey: Self.floatingPillOriginKey)
        } else {
            defaults.removeObject(forKey: Self.floatingPillOriginKey)
        }
    }

    public var micMuteHotkeyPreference: GlobalHotkeyPreference {
        guard let data = defaults.data(forKey: Self.micMuteHotkeyPreferenceKey),
              let decoded = try? JSONDecoder().decode(GlobalHotkeyPreference.self, from: data) else {
            return .default
        }
        if decoded.mode == .custom {
            guard let binding = decoded.customBinding,
                  GlobalHotkeyBinding.validate(binding) == nil else {
                return .default
            }
        }
        return decoded
    }

    public func saveMicMuteHotkeyPreference(_ preference: GlobalHotkeyPreference) {
        guard let data = try? JSONEncoder().encode(preference) else { return }
        defaults.set(data, forKey: Self.micMuteHotkeyPreferenceKey)
    }
}
