import Combine
import Foundation
import TwoBrainRecShared

/// Synchronizes server-emitted `<meta name="graf-locale">` and `<meta name="graf-locale-mode">`
/// from top-level same-origin cabinet HTML documents into `GrafL10n`.
@MainActor
public final class DesktopLocaleContext: ObservableObject {
    public static let shared = DesktopLocaleContext()

    @Published public private(set) var lastSyncedPreference: GrafLocalePreference?

    public init() {}

    public static func canRead(from url: URL, routePolicy: DesktopCabinetRoutePolicy) -> Bool {
        guard routePolicy.sharesSessionOrigin(with: url) else { return false }
        let decision = routePolicy.decision(for: url)
        guard decision.decision == .allow else { return false }
        return [
            .meetingList,
            .meetingDetail,
            .meetingShare,
            .meetingDeletionReport,
            .settings,
            .calendarSettings,
            .meetingDetectionSettings,
            .billing,
            .authLogin,
            .authSignup
        ].contains(decision.route.kind)
    }

    @discardableResult
    public func update(
        from body: Any,
        origin: URL,
        routePolicy: DesktopCabinetRoutePolicy? = nil,
        defaults: UserDefaults = .standard,
        persistToDefaults: Bool = true
    ) -> Bool {
        if let routePolicy, !Self.canRead(from: origin, routePolicy: routePolicy) {
            return false
        }
        guard let fields = body as? [String: String] else { return false }
        let rawMetaLocale = fields["locale"]?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let rawMetaMode = fields["mode"]?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        // Ignore documents that do not emit GRAF locale metadata (e.g., synthetic fixtures or older servers).
        guard !rawMetaLocale.isEmpty else { return false }
        guard let locale = GrafLocale.parse(rawMetaLocale) else { return false }
        let mode: GrafLocaleMode
        if rawMetaMode.isEmpty {
            mode = .auto
        } else if let parsedMode = GrafLocaleMode.parse(rawMetaMode) {
            mode = parsedMode
        } else {
            return false
        }
        let preference = GrafLocalePreference(locale: locale, mode: mode)
        lastSyncedPreference = preference
        GrafL10n.syncServerPreference(
            locale: locale,
            mode: mode,
            defaults: defaults,
            persistToDefaults: persistToDefaults
        )
        return true
    }

    public static let documentScript = """
    (() => {
      const read = (name) => document.querySelector(`meta[name="${name}"]`)?.content ?? '';
      return {
        locale: read('graf-locale'),
        mode: read('graf-locale-mode'),
        htmlLocale: document.documentElement?.getAttribute('data-locale') ?? '',
        htmlLang: document.documentElement?.getAttribute('lang') ?? '',
        documentURL: document.URL
      };
    })()
    """
}
