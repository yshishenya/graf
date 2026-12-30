import Combine
import Foundation

/// Supported UI locales for GRAF macOS.
public enum GrafLocale: String, Codable, CaseIterable, Equatable, Hashable, Sendable {
    case ru = "ru-RU"
    case en = "en-US"

    public var bcp47: String { rawValue }

    public var languageCode: String {
        switch self {
        case .ru: return "ru"
        case .en: return "en"
        }
    }

    public var foundationLocale: Locale {
        switch self {
        case .ru: return Locale(identifier: "ru_RU")
        case .en: return Locale(identifier: "en_US")
        }
    }

    public static func parse(_ raw: String?) -> GrafLocale? {
        guard let trimmed = raw?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !trimmed.isEmpty else {
            return nil
        }
        let normalized = trimmed.replacingOccurrences(of: "_", with: "-")
        if normalized == "ru" || normalized.hasPrefix("ru-") {
            return .ru
        }
        if normalized == "en" || normalized.hasPrefix("en-") {
            return .en
        }
        return nil
    }

    /// Resolves effective locale from OS preferred languages:
    /// primary language starting with `ru` resolves to `.ru`;
    /// any other explicit primary language resolves to `.en`;
    /// an empty list falls back to `defaultWhenEmpty`.
    public static func resolveFromPreferredLanguages(
        _ languages: [String],
        defaultWhenEmpty: GrafLocale = .ru
    ) -> GrafLocale {
        for raw in languages {
            let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            guard !trimmed.isEmpty else { continue }
            let normalized = trimmed.replacingOccurrences(of: "_", with: "-")
            if normalized == "ru" || normalized.hasPrefix("ru-") {
                return .ru
            }
            return .en
        }
        return defaultWhenEmpty
    }
}

/// Server/desktop language selection mode.
public enum GrafLocaleMode: String, Codable, CaseIterable, Equatable, Hashable, Sendable {
    case auto = "auto"
    case manual = "manual"

    public static func parse(_ raw: String?) -> GrafLocaleMode? {
        guard let trimmed = raw?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !trimmed.isEmpty else {
            return nil
        }
        return GrafLocaleMode(rawValue: trimmed)
    }
}

/// Persisted locale preference synced between the embedded web cabinet and native macOS UI.
public struct GrafLocalePreference: Equatable, Codable, Sendable {
    public let locale: GrafLocale
    public let mode: GrafLocaleMode

    public init(locale: GrafLocale, mode: GrafLocaleMode) {
        self.locale = locale
        self.mode = mode
    }
}

/// Single catalog entry with Russian and English variants.
public struct GrafL10nEntry: Equatable, Sendable {
    public let key: String
    public let ru: String
    public let en: String

    public init(key: String, ru: String, en: String) {
        self.key = key
        self.ru = ru
        self.en = en
    }

    public func value(for locale: GrafLocale) -> String {
        switch locale {
        case .ru: return ru
        case .en: return en
        }
    }
}

/// Pure-Swift, concurrency-safe bilingual localization engine for GRAF macOS.
/// Has zero Bundle / `.xcstrings` dependency so it behaves identically in
/// `swift test`, `TwoBrainRecShared`, `TwoBrainRecAppCore`, and packaged `.app` bundles.
public enum GrafL10n {
    public static let localeDefaultsKey = "pro.2brain.graf.locale"
    public static let localeModeDefaultsKey = "pro.2brain.graf.localeMode"
    public static let didChangeNotification = Notification.Name("pro.2brain.graf.localeDidChange")

    @TaskLocal private static var taskLocalLocale: GrafLocale?

    private final class State: @unchecked Sendable {
        private let lock = NSLock()
        private var storedLocale: GrafLocale?
        private var storedMode: GrafLocaleMode
        private var cachedSystemLocale: GrafLocale

        init() {
            self.cachedSystemLocale = GrafLocale.resolveFromPreferredLanguages(Locale.preferredLanguages)
            if GrafL10n.isRunningTests {
                self.storedLocale = nil
                self.storedMode = .auto
            } else if let saved = GrafL10n.loadPreference(from: .standard) {
                self.storedLocale = saved.locale
                self.storedMode = saved.mode
            } else {
                self.storedLocale = nil
                self.storedMode = .auto
            }
            NotificationCenter.default.addObserver(
                forName: NSLocale.currentLocaleDidChangeNotification,
                object: nil,
                queue: nil
            ) { [weak self] _ in
                guard let self, self.refreshSystemLocale() else { return }
                GrafL10n.postDidChangeNotification()
            }
        }

        @discardableResult
        func refreshSystemLocale() -> Bool {
            let resolved = GrafLocale.resolveFromPreferredLanguages(Locale.preferredLanguages)
            lock.lock()
            let effectiveChanged = cachedSystemLocale != resolved
                && storedMode == .auto
                && !GrafL10n.isRunningTests
            cachedSystemLocale = resolved
            lock.unlock()
            return effectiveChanged
        }

        func snapshot() -> (locale: GrafLocale?, mode: GrafLocaleMode, systemLocale: GrafLocale) {
            lock.lock()
            defer { lock.unlock() }
            return (storedLocale, storedMode, cachedSystemLocale)
        }

        @discardableResult
        func update(locale: GrafLocale?, mode: GrafLocaleMode) -> Bool {
            lock.lock()
            defer { lock.unlock() }
            let changed = storedLocale != locale || storedMode != mode
            storedLocale = locale
            storedMode = mode
            return changed
        }
    }

    private static let state = State()

    public static let isRunningTests: Bool = {
        let env = ProcessInfo.processInfo.environment
        if env["XCTestConfigurationFilePath"] != nil
            || env["XCTestBundlePath"] != nil
            || env["XCTestSessionIdentifier"] != nil {
            return true
        }
        return NSClassFromString("XCTestCase") != nil
            || ProcessInfo.processInfo.processName.hasPrefix("swiftpm-testing-helper")
    }()

    /// Current effective locale taking `@TaskLocal` test overrides, persisted manual preference,
    /// XCTest default (`.ru`), and cached OS preferred languages into account.
    public static var currentLocale: GrafLocale {
        if let override = taskLocalLocale {
            return override
        }
        let snapshot = state.snapshot()
        if snapshot.mode == .manual, let storedLocale = snapshot.locale {
            return storedLocale
        }
        if isRunningTests {
            return .ru
        }
        return snapshot.systemLocale
    }

    /// Current effective locale selection mode (`auto` or `manual`).
    public static var currentMode: GrafLocaleMode {
        state.snapshot().mode
    }

    /// Pure resolution helper for deterministic unit tests and runtime evaluation.
    public static func resolveEffectiveLocale(
        storedLocale: GrafLocale?,
        storedMode: GrafLocaleMode,
        preferredLanguages: [String] = Locale.preferredLanguages,
        isRunningTests: Bool = Self.isRunningTests
    ) -> GrafLocale {
        if storedMode == .manual, let storedLocale {
            return storedLocale
        }
        if isRunningTests {
            return .ru
        }
        return GrafLocale.resolveFromPreferredLanguages(preferredLanguages)
    }

    /// Executes a synchronous closure with an isolated locale override (thread- and task-safe).
    public static func withLocale<T>(_ locale: GrafLocale, perform: () throws -> T) rethrows -> T {
        try $taskLocalLocale.withValue(locale, operation: perform)
    }

    /// Executes an async closure with an isolated locale override (task-safe).
    public static func withLocale<T>(
        _ locale: GrafLocale,
        isolation: isolated (any Actor)? = #isolation,
        perform: () async throws -> T
    ) async rethrows -> T {
        try await $taskLocalLocale.withValue(locale, operation: perform, isolation: isolation)
    }

    /// Reads a persisted locale preference from `UserDefaults`.
    public static func loadPreference(from defaults: UserDefaults = .standard) -> GrafLocalePreference? {
        guard let locale = GrafLocale.parse(defaults.string(forKey: localeDefaultsKey)) else {
            return nil
        }
        let mode = GrafLocaleMode.parse(defaults.string(forKey: localeModeDefaultsKey)) ?? .auto
        return GrafLocalePreference(locale: locale, mode: mode)
    }

    /// Persists a locale preference to `UserDefaults`.
    public static func savePreference(_ preference: GrafLocalePreference, to defaults: UserDefaults = .standard) {
        defaults.set(preference.locale.bcp47, forKey: localeDefaultsKey)
        defaults.set(preference.mode.rawValue, forKey: localeModeDefaultsKey)
    }

    /// Persists and applies a server-confirmed locale preference (`graf-locale` + `graf-locale-mode`),
    /// posting `didChangeNotification` when the effective locale or mode changes.
    @discardableResult
    public static func syncServerPreference(
        locale: GrafLocale,
        mode: GrafLocaleMode,
        defaults: UserDefaults = .standard,
        persistToDefaults: Bool = true
    ) -> Bool {
        let previousEffective = currentLocale
        let previousMode = currentMode
        if persistToDefaults {
            savePreference(GrafLocalePreference(locale: locale, mode: mode), to: defaults)
        }
        let storedChanged = state.update(locale: locale, mode: mode)
        let nextEffective = currentLocale
        let changed = storedChanged || previousEffective != nextEffective || previousMode != mode
        if changed {
            postDidChangeNotification()
        }
        return changed
    }

    /// Resets in-memory state back to automatic mode (useful for tests).
    public static func resetInMemoryPreference() {
        let changed = state.update(locale: nil, mode: .auto)
        if changed {
            postDidChangeNotification()
        }
    }

    private static func postDidChangeNotification() {
        if Thread.isMainThread {
            NotificationCenter.default.post(name: didChangeNotification, object: nil)
        } else {
            DispatchQueue.main.async {
                NotificationCenter.default.post(name: didChangeNotification, object: nil)
            }
        }
    }

    /// Looks up a localized string by catalog key.
    public static func tr(_ key: String, locale: GrafLocale = currentLocale) -> String {
        guard let entry = GrafL10nCatalog.entriesByKey[key] else {
            assertionFailure("Missing GrafL10n catalog key: \(key)")
            return key
        }
        return entry.value(for: locale)
    }

    /// Formats a localized string template replacing `{placeholder}` tokens.
    public static func format(
        _ key: String,
        _ arguments: [String: String],
        locale: GrafLocale = currentLocale
    ) -> String {
        var result = tr(key, locale: locale)
        for (name, value) in arguments {
            result = result.replacingOccurrences(of: "{\(name)}", with: value)
        }
        return result
    }

    /// All catalog entries for automated parity and hygiene tests.
    public static var allEntries: [GrafL10nEntry] {
        GrafL10nCatalog.allEntries
    }

    /// Slavic 3-form Russian plural rule + standard 2-form English plural rule.
    public static func pluralForm(
        _ count: Int,
        locale: GrafLocale = currentLocale,
        ruOne: String,
        ruFew: String,
        ruMany: String,
        enOne: String,
        enOther: String
    ) -> String {
        let value = abs(count)
        switch locale {
        case .ru:
            if (11...14).contains(value % 100) { return ruMany }
            switch value % 10 {
            case 1: return ruOne
            case 2...4: return ruFew
            default: return ruMany
            }
        case .en:
            return value == 1 ? enOne : enOther
        }
    }

    /// Localized recording count: "1 запись" / "2 записи" / "5 записей" vs "1 recording" / "2 recordings".
    public static func recordings(_ count: Int, locale: GrafLocale = currentLocale) -> String {
        "\(count) " + pluralForm(
            count,
            locale: locale,
            ruOne: "запись",
            ruFew: "записи",
            ruMany: "записей",
            enOne: "recording",
            enOther: "recordings"
        )
    }

    /// Localized seconds in accusative/duration form: "1 секунду" / "2 секунды" / "5 секунд" vs "1 second" / "2 seconds".
    public static func secondsInDuration(_ count: Int, locale: GrafLocale = currentLocale) -> String {
        let value = max(0, count)
        return "\(value) " + pluralForm(
            value,
            locale: locale,
            ruOne: "секунду",
            ruFew: "секунды",
            ruMany: "секунд",
            enOne: "second",
            enOther: "seconds"
        )
    }

    /// Localized minutes count: "1 минута" / "2 минуты" / "5 минут" vs "1 minute" / "2 minutes".
    public static func minutes(_ count: Int, locale: GrafLocale = currentLocale) -> String {
        let value = max(0, count)
        return "\(value) " + pluralForm(
            value,
            locale: locale,
            ruOne: "минута",
            ruFew: "минуты",
            ruMany: "минут",
            enOne: "minute",
            enOther: "minutes"
        )
    }

    /// Compact seconds unit for pills/durations: "8 с" vs "8s".
    public static func compactSeconds(_ count: Int, locale: GrafLocale = currentLocale) -> String {
        let value = max(0, count)
        switch locale {
        case .ru: return "\(value) с"
        case .en: return "\(value)s"
        }
    }
}

/// Observable MainActor bridge so SwiftUI views refresh immediately when the user switches
/// language in the embedded web cabinet, without recreating the WebView or losing state.
@MainActor
public final class GrafLocaleObserver: ObservableObject {
    public static let shared = GrafLocaleObserver()

    @Published public private(set) var locale: GrafLocale
    @Published public private(set) var mode: GrafLocaleMode
    private var cancellable: AnyCancellable?

    public init() {
        self.locale = GrafL10n.currentLocale
        self.mode = GrafL10n.currentMode
        self.cancellable = NotificationCenter.default
            .publisher(for: GrafL10n.didChangeNotification)
            .receive(on: RunLoop.main)
            .sink { [weak self] _ in
                self?.refresh()
            }
    }

    public func refresh() {
        let nextLocale = GrafL10n.currentLocale
        let nextMode = GrafL10n.currentMode
        if locale != nextLocale { locale = nextLocale }
        if mode != nextMode { mode = nextMode }
    }
}
