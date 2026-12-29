import AppKit
import SwiftUI
import TwoBrainRecShared

public struct MeetingDetectionSettingsView: View {
    public static var windowTitle: String { GrafL10n.tr("common.settings") }
    public static let windowSize = NSSize(width: 1040, height: 800)
    public static var pageTitle: String { GrafL10n.tr("meetingDetection.settings.pageTitle") }
    public static var autoRecordSectionTitle: String { GrafL10n.tr("meetingDetection.settings.autoRecordSection") }
    public static var applyToAllTitle: String { GrafL10n.tr("meetingDetection.settings.applyToAll") }
    /// Что значит выбранное правило. Нужно, чтобы «Всегда» не включало автозапись молча.
    public static func ruleExplanation(for rule: AutomaticRecordingRule?) -> String? {
        switch rule {
        case .always:
            return GrafL10n.tr("meetingDetection.settings.ruleAlwaysHelp")
        case .ask:
            return GrafL10n.tr("meetingDetection.settings.ruleAskHelp")
        case .never:
            return GrafL10n.tr("meetingDetection.settings.ruleNeverHelp")
        case nil:
            return nil
        }
    }

    private let store: MeetingDetectionSettingsStore
    private let registryStore: MeetingTargetRegistryStore
    private let bridgeInstaller: BrowserExtensionBridgeInstaller
    private let notificationCenter: NotificationCenter

    @State private var settings: MeetingDetectionSettings
    @State private var promptCapableTargets: [MeetingTargetRegistryTarget] = []
    @State private var saveError: String?
    @State private var pendingRules: [String: AutomaticRecordingRule] = [:]
    @State private var search = ""
    @State private var settingsAvailable: Bool
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared
    @State private var bridgeStatus: BrowserExtensionBridgeStatus
    @State private var bridgeRefreshInProgress = false
    @State private var browserAccessibilityTrusted = MacOSBrowserAccessibilityProvider.isTrusted()

    public init(
        store: MeetingDetectionSettingsStore = MeetingDetectionSettingsStore(),
        registryStore: MeetingTargetRegistryStore = MeetingTargetRegistryStore(
            cacheURL: MeetingDetectionAppModule.targetRegistryCacheURL(),
            bundledRegistryURL: MeetingDetectionAppModule.bundledTargetRegistryURL
        ),
        bridgeInstaller: BrowserExtensionBridgeInstaller = BrowserExtensionBridgeInstaller(),
        notificationCenter: NotificationCenter = .default
    ) {
        self.store = store
        self.registryStore = registryStore
        self.bridgeInstaller = bridgeInstaller
        self.notificationCenter = notificationCenter
        let loaded = try? store.load()
        _settings = State(initialValue: loaded ?? MeetingDetectionSettings())
        _settingsAvailable = State(initialValue: loaded != nil)
        _promptCapableTargets = State(initialValue: Self.loadPromptCapableTargets(from: registryStore))
        _bridgeStatus = State(initialValue: bridgeInstaller.currentStatus())
    }

    public var body: some View {
        let _ = localeObserver.locale
        content
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(DesktopDesignTokens.background)
        .tint(DesktopMeetingShellChrome.shellAccentColor)
        .onAppear {
            reloadSettings()
            reloadRegistryTargets()
            bridgeStatus = bridgeInstaller.currentStatus()
            browserAccessibilityTrusted = MacOSBrowserAccessibilityProvider.isTrusted()
        }
        .onReceive(notificationCenter.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            browserAccessibilityTrusted = MacOSBrowserAccessibilityProvider.isTrusted()
        }
        .onReceive(notificationCenter.publisher(for: .twoBrainRecMeetingDetectionSettingsDidChange)) { _ in
            reloadSettings()
            reloadRegistryTargets()
        }
        .onReceive(notificationCenter.publisher(for: .twoBrainRecMeetingTargetRegistryDidChange)) { _ in
            reloadRegistryTargets()
        }
    }

    static func matchesAppSearch(_ text: String, query: String) -> Bool {
        func normalized(_ value: String) -> String {
            value.lowercased().precomposedStringWithCompatibilityMapping
                .replacingOccurrences(of: "−", with: "-").replacingOccurrences(of: "–", with: "-")
                .split(whereSeparator: \.isWhitespace).joined(separator: " ")
        }
        let normalizedQuery = normalized(query)
        return normalizedQuery.isEmpty || normalized(text).contains(normalizedQuery)
    }

    private var filteredTargets: [MeetingTargetRegistryTarget] {
        promptCapableTargets.filter { Self.matchesAppSearch($0.displayName, query: search) }
    }

    private var content: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                VStack(alignment: .leading, spacing: 10) {
                    Text(Self.pageTitle)
                        .font(.title2.weight(.semibold))
                        .foregroundStyle(.primary)
                    Text(GrafL10n.tr("meetingDetection.settings.subtitle"))
                }
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

                if let saveError {
                    HStack {
                        Text(saveError).foregroundStyle(DesktopDesignTokens.red)
                        Button(GrafL10n.tr("common.retry")) {
                            if pendingRules.isEmpty { reloadSettings() } else { updateRules(pendingRules) }
                        }
                        .frame(minHeight: 40)
                    }.font(.callout)
                }
                VStack(alignment: .leading, spacing: 16) {
                    Text(Self.autoRecordSectionTitle)
                        .font(.headline)

                    VStack(alignment: .leading, spacing: 8) {
                        HStack(spacing: 12) {
                            Text(Self.applyToAllTitle)
                                .fontWeight(.medium)
                                .frame(maxWidth: .infinity, alignment: .leading)
                            AutomaticRecordingRulePicker(
                                title: Self.applyToAllTitle,
                                selection: bulkRuleBinding,
                                isDisabled: promptCapableTargets.isEmpty || !settingsAvailable
                            )
                        }
                        if !promptCapableTargets.isEmpty && bulkRuleBinding.wrappedValue == nil {
                            Text(GrafL10n.tr("meetingDetection.settings.mixedRulesNote"))
                                .font(.callout)
                                .foregroundStyle(.secondary)
                        } else if !promptCapableTargets.isEmpty,
                                  let explanation = Self.ruleExplanation(for: bulkRuleBinding.wrappedValue) {
                            Text(explanation)
                                .font(.callout)
                                .foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }

                    HStack(spacing: 6) {
                        TextField(GrafL10n.tr("meetingDetection.settings.searchPlaceholder"), text: $search)
                            .textFieldStyle(.roundedBorder)
                            .accessibilityLabel(GrafL10n.tr("meetingDetection.settings.appsA11y"))
                        if !search.isEmpty {
                            Button {
                                search = ""
                            } label: {
                                Image(systemName: "xmark.circle.fill")
                                    .foregroundStyle(.secondary)
                            }
                            .buttonStyle(.plain)
                            .frame(minWidth: 32, minHeight: 32)
                            .contentShape(Rectangle())
                            .accessibilityLabel(GrafL10n.tr("meetingDetection.settings.clearSearchA11y"))
                        }
                    }
                    .frame(maxWidth: 380)
                    .frame(minHeight: 32)
                    Divider()
                    if promptCapableTargets.isEmpty {
                        Text(GrafL10n.tr("meetingDetection.settings.emptyTargets"))
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Button(GrafL10n.tr("meetingDetection.settings.reloadTargets")) { reloadRegistryTargets() }
                            .frame(minHeight: 40)
                    } else if filteredTargets.isEmpty {
                        Text(GrafL10n.tr("meetingDetection.settings.noMatches")).foregroundStyle(.secondary)
                    } else {
                        VStack(spacing: 0) {
                            ForEach(filteredTargets, id: \.id) { target in
                                HStack(spacing: 12) {
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(target.displayName)
                                            .fontWeight(.medium)
                                            .fixedSize(horizontal: false, vertical: true)
                                        if target.isBrowserPromptTarget {
                                            Text(GrafL10n.tr("meetingDetection.settings.inBrowser"))
                                                .font(.caption)
                                                .foregroundStyle(.secondary)
                                        }
                                    }
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    AutomaticRecordingRulePicker(
                                        title: target.displayName,
                                        selection: ruleBinding(for: target.id),
                                        isDisabled: promptCapableTargets.isEmpty || !settingsAvailable
                                    )
                                }
                                .frame(minHeight: 40)
                                if target.id != filteredTargets.last?.id {
                                    Divider()
                                }
                            }
                        }
                    }
                }

                Divider()

                VStack(alignment: .leading, spacing: 14) {
                    Text(GrafL10n.tr("meetingDetection.settings.unknownSection"))
                        .font(.headline)
                    HStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(GrafL10n.tr("meetingDetection.settings.unknownRowTitle"))
                                .fontWeight(.medium)
                            Text(GrafL10n.tr("meetingDetection.settings.unknownRowSubtitle"))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        AutomaticRecordingRulePicker(
                            title: GrafL10n.tr("meetingDetection.settings.unknownSection"),
                            selection: unknownTargetRuleBinding,
                            isDisabled: !settingsAvailable
                        )
                    }

                    if !settings.customTargetRules.isEmpty {
                        VStack(alignment: .leading, spacing: 8) {
                            Text(GrafL10n.tr("meetingDetection.settings.rememberedSection"))
                                .font(.subheadline.weight(.medium))
                            ForEach(settings.customTargetRules.keys.sorted(), id: \.self) { id in
                                HStack(spacing: 12) {
                                    Text(settings.customTargetDisplayNames[id] ?? id)
                                        .frame(maxWidth: .infinity, alignment: .leading)
                                    AutomaticRecordingRulePicker(
                                        title: settings.customTargetDisplayNames[id] ?? id,
                                        selection: ruleBinding(for: id),
                                        isDisabled: !settingsAvailable
                                    )
                                    Button(GrafL10n.tr("meetingDetection.settings.removeButton")) {
                                        removeCustomTarget(id: id)
                                    }
                                    .buttonStyle(.plain)
                                    .foregroundStyle(.secondary)
                                }
                                .frame(minHeight: 36)
                            }
                        }
                    }
                }

                Divider()

                VStack(alignment: .leading, spacing: 12) {
                    Text(GrafL10n.tr("meetingDetection.settings.browserTabsSection"))
                        .font(.headline)
                    Text(GrafL10n.tr("meetingDetection.settings.browserTabsSubtitle"))
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    Toggle(GrafL10n.tr("meetingDetection.settings.accessibilityToggle"), isOn: browserAccessibilityBinding)
                        .disabled(!settingsAvailable)
                    if settings.browserAccessibilityEnabled && !browserAccessibilityTrusted {
                        HStack(spacing: 12) {
                            Text(GrafL10n.tr("meetingDetection.settings.accessibilityNeedPermission"))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Button(GrafL10n.tr("meetingDetection.settings.grantAccessButton")) {
                                MacOSBrowserAccessibilityProvider.requestPermission()
                            }
                            .buttonStyle(DesktopWebButtonStyle(.secondary))
                            .controlSize(.small)
                        }
                    }
                    Toggle(GrafL10n.tr("meetingDetection.settings.appleScriptToggle"), isOn: browserScriptingBinding)
                        .disabled(!settingsAvailable)
                }

                Divider()

                VStack(alignment: .leading, spacing: 12) {
                    Text(GrafL10n.tr("meetingDetection.settings.extensionSection"))
                        .font(.headline)
                    Text(GrafL10n.tr("meetingDetection.settings.extensionSubtitle"))
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(bridgeStatus.summaryText)
                        .font(.callout)
                    if !bridgeStatus.detectedBrowsers.isEmpty {
                        Text(GrafL10n.format(
                            "meetingDetection.settings.detectedBrowsers",
                            ["browsers": bridgeStatus.detectedBrowsers.map(\.displayName).joined(separator: ", ")]
                        ))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    HStack(spacing: 12) {
                        Button {
                            guard !bridgeRefreshInProgress else { return }
                            bridgeRefreshInProgress = true
                            let installer = bridgeInstaller
                            Task.detached(priority: .utility) {
                                let updated = installer.provisionIfNeeded(force: true)
                                await MainActor.run {
                                    bridgeStatus = updated
                                    bridgeRefreshInProgress = false
                                }
                            }
                        } label: {
                            HStack(spacing: 6) {
                                if bridgeRefreshInProgress {
                                    ProgressView()
                                        .controlSize(.mini)
                                }
                                Text(GrafL10n.tr("meetingDetection.settings.refreshBridgeButton"))
                            }
                        }
                        .buttonStyle(DesktopWebButtonStyle(.secondary))
                        .controlSize(.small)
                        .disabled(bridgeRefreshInProgress)
                        if let storeURL = bridgeStatus.detectedBrowsers.compactMap({ bridgeInstaller.storeURL(for: $0) }).first {
                            Button(GrafL10n.tr("meetingDetection.settings.installExtensionButton")) {
                                NSWorkspace.shared.open(storeURL)
                            }
                            .buttonStyle(DesktopWebButtonStyle(.secondary))
                            .controlSize(.small)
                        }
                        if let privacyURL = URL(string: bridgeInstaller.currentConfig.privacyPolicyUrl),
                           privacyURL.scheme == "https" {
                            Button(GrafL10n.tr("meetingDetection.settings.extensionPrivacyButton")) {
                                NSWorkspace.shared.open(privacyURL)
                            }
                            .buttonStyle(.plain)
                            .foregroundStyle(.secondary)
                        }
                    }
                }

                Divider()

                VStack(alignment: .leading, spacing: 12) {
                    Text(GrafL10n.tr("meetingDetection.settings.telemetrySection"))
                        .font(.headline)
                    Toggle(GrafL10n.tr("meetingDetection.settings.telemetryToggle"), isOn: telemetryUploadBinding)
                        .disabled(!settingsAvailable)
                    Text(GrafL10n.tr("meetingDetection.settings.telemetryDetail"))
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .topLeading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var bulkRuleBinding: Binding<AutomaticRecordingRule?> {
        Binding(
            get: {
                let rules = promptCapableTargets.map { pendingRules[$0.id] ?? settings.recordingRule(for: $0.id) }
                guard let first = rules.first, rules.allSatisfy({ $0 == first }) else { return nil }
                return first
            },
            set: { rule in
                guard let rule else { return }
                updateRules(Dictionary(uniqueKeysWithValues: promptCapableTargets.map { ($0.id, rule) }))
            }
        )
    }

    private func ruleBinding(for targetID: String) -> Binding<AutomaticRecordingRule> {
        Binding(
            get: { pendingRules[targetID] ?? settings.recordingRule(for: targetID) },
            set: { rule in
                updateRules([targetID: rule])
            }
        )
    }

    private var unknownTargetRuleBinding: Binding<AutomaticRecordingRule> {
        Binding(
            get: { settings.unknownTargetRule },
            set: { rule in
                updateSettings { $0.unknownTargetRule = rule }
            }
        )
    }

    private var browserAccessibilityBinding: Binding<Bool> {
        Binding(
            get: { settings.browserAccessibilityEnabled },
            set: { enabled in
                updateSettings { $0.browserAccessibilityEnabled = enabled }
                if enabled && !MacOSBrowserAccessibilityProvider.isTrusted() {
                    MacOSBrowserAccessibilityProvider.requestPermission()
                }
            }
        )
    }

    private var browserScriptingBinding: Binding<Bool> {
        Binding(
            get: { settings.browserScriptingEnabled },
            set: { enabled in
                updateSettings { $0.browserScriptingEnabled = enabled }
            }
        )
    }

    private var telemetryUploadBinding: Binding<Bool> {
        Binding(
            get: {
                settings.uploadMode == .automaticCandidateUpload &&
                    settings.unknownIdentityUploadAllowed
            },
            set: { enabled in
                updateSettings { draft in
                    draft.unknownIdentityUploadAllowed = enabled
                    draft.uploadMode = enabled ? .automaticCandidateUpload : .localOnly
                }
            }
        )
    }

    private func removeCustomTarget(id: String) {
        updateSettings { $0.removeCustomTarget(id: id) }
    }

    private func updateSettings(_ transform: (inout MeetingDetectionSettings) -> Void) {
        do {
            settings = try store.update(transform)
            settingsAvailable = true
            saveError = nil
            notificationCenter.post(name: .twoBrainRecMeetingDetectionSettingsDidChange, object: nil)
        } catch {
            saveError = GrafL10n.tr("meetingDetection.settings.saveFailed")
        }
    }

    private func updateRules(_ changes: [String: AutomaticRecordingRule]) {
        let changes = pendingRules.merging(changes) { _, latest in latest }
        do {
            settings = try store.update { draft in
                for (targetID, rule) in changes { draft.setRecordingRule(rule, for: targetID) }
            }
            pendingRules = [:]
            settingsAvailable = true
            saveError = nil
            notificationCenter.post(name: .twoBrainRecMeetingDetectionSettingsDidChange, object: nil)
        } catch {
            pendingRules = changes
            saveError = GrafL10n.tr("meetingDetection.settings.saveFailed")
        }
    }

    private func reloadSettings() {
        guard let loaded = try? store.load() else {
            settingsAvailable = false
            saveError = GrafL10n.tr("meetingDetection.settings.unavailable")
            return
        }
        settings = loaded
        settingsAvailable = true
        if pendingRules.isEmpty { saveError = nil }
    }

    private func reloadRegistryTargets() {
        guard let registry = try? registryStore.resolve().document else {
            promptCapableTargets = []
            return
        }
        promptCapableTargets = Self.promptCapableTargets(in: registry)
    }

    private static func loadPromptCapableTargets(
        from registryStore: MeetingTargetRegistryStore
    ) -> [MeetingTargetRegistryTarget] {
        guard let registry = try? registryStore.resolve().document else {
            return []
        }
        return promptCapableTargets(in: registry)
    }

    private static func promptCapableTargets(
        in registry: MeetingTargetRegistryDocument
    ) -> [MeetingTargetRegistryTarget] {
        return registry.targets
            .filter(\.isConfigurablePromptTarget)
            .sorted { $0.displayName.localizedCaseInsensitiveCompare($1.displayName) == .orderedAscending }
    }
}

private struct AutomaticRecordingRulePicker: View {
    let title: String
    @Binding var selection: AutomaticRecordingRule?
    var isDisabled = false

    init(
        title: String,
        selection: Binding<AutomaticRecordingRule>,
        isDisabled: Bool = false
    ) {
        self.title = title
        _selection = Binding(
            get: { selection.wrappedValue },
            set: { selection.wrappedValue = $0 ?? .ask }
        )
        self.isDisabled = isDisabled
    }

    init(
        title: String,
        selection: Binding<AutomaticRecordingRule?>,
        isDisabled: Bool = false
    ) {
        self.title = title
        _selection = selection
        self.isDisabled = isDisabled
    }

    private var pickerSelection: Binding<AutomaticRecordingRule?> {
        Binding(
            get: { selection },
            set: { rule in
                guard let rule else { return }
                selection = rule
            }
        )
    }

    var body: some View {
        Picker(title, selection: pickerSelection) {
            if selection == nil {
                Text(GrafL10n.tr("meetingDetection.settings.mixedRulesOption")).tag(nil as AutomaticRecordingRule?)
            }
            ForEach(AutomaticRecordingRule.allCases, id: \.self) { rule in
                Text(rule.displayName).tag(Optional(rule))
            }
        }
        .labelsHidden()
        .frame(width: 220, height: 32)
        .disabled(isDisabled)
    }
}

/// Local controls remain reachable while the cabinet is unavailable.
public enum LocalSettingsSection: String, CaseIterable, Equatable, Sendable {
    case account
    case recording
    case notifications
    case calendar
    case billing

    public var title: String {
        switch self {
        case .account: GrafL10n.tr("localSettings.section.account")
        case .recording: GrafL10n.tr("localSettings.section.recording")
        case .notifications: GrafL10n.tr("localSettings.section.notifications")
        case .calendar: GrafL10n.tr("localSettings.section.calendar")
        case .billing: GrafL10n.tr("localSettings.section.billing")
        }
    }

    public var systemImage: String {
        switch self {
        case .account: "person.crop.circle"
        case .recording: "record.circle"
        case .notifications: "bell"
        case .calendar: "calendar"
        case .billing: "creditcard"
        }
    }

    public var isAvailableLocally: Bool {
        self == .recording || self == .notifications
    }

    public var unavailableMessage: String {
        switch self {
        case .account:
            GrafL10n.tr("localSettings.unavailable.account")
        case .calendar:
            GrafL10n.tr("localSettings.unavailable.calendar")
        case .billing:
            GrafL10n.tr("localSettings.unavailable.billing")
        case .recording, .notifications:
            ""
        }
    }
}

public struct LocalSettingsFallbackView: View {
    @State private var selected: LocalSettingsSection
    @ScaledMetric(relativeTo: .body) private var sidebarWidth: CGFloat = 208
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared
    private let onOpenAll: () -> Void

    public init(section: String, onOpenAll: @escaping () -> Void) {
        selected = LocalSettingsSection(rawValue: section) ?? .recording
        self.onOpenAll = onOpenAll
    }

    public var body: some View {
        let _ = localeObserver.locale
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 12) {
                Button(action: onOpenAll) {
                    Label(GrafL10n.tr("localSettings.allSettings"), systemImage: "chevron.left")
                }
                .buttonStyle(.plain)
                .frame(minHeight: 40)

                Text(GrafL10n.tr("localSettings.onThisMac"))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .padding(.top, 16)

                ForEach(LocalSettingsSection.allCases.filter(\.isAvailableLocally), id: \.rawValue) { section in
                    Button {
                        selected = section
                    } label: {
                        Label(section.title, systemImage: section.systemImage)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(10)
                            .background(
                                selected == section ? DesktopDesignTokens.accentSurface : .clear,
                                in: RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.xs)
                            )
                    }
                    .buttonStyle(.plain)
                    .frame(minHeight: 40)
                    .accessibilityAddTraits(selected == section ? .isSelected : [])
                }

                Spacer()

                Text(GrafL10n.tr("localSettings.offlineFooter"))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .padding(16)
            .frame(width: min(max(sidebarWidth, 208), 280))
            .frame(maxHeight: .infinity)
            .background(DesktopDesignTokens.surface2)

            Divider()

            content
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .accessibilityIdentifier("desktop.localSettingsFallback")
    }

    @ViewBuilder
    private var content: some View {
        if selected.isAvailableLocally {
            if selected == .notifications {
                DesktopNotificationsSettingsView()
            } else {
                MeetingDetectionSettingsView()
            }
        } else {
            unavailableSection
        }
    }

    private var unavailableSection: some View {
        VStack(alignment: .center, spacing: 16) {
            Image(systemName: "lock.trianglebadge.exclamationmark")
                .font(.system(size: 26, weight: .semibold))
                .foregroundStyle(DesktopDesignTokens.amber)
            Text(selected.title)
                .font(.title3.weight(.semibold))
            Text(selected.unavailableMessage)
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 420)
            HStack(spacing: 12) {
                Button(GrafL10n.tr("common.retry")) {
                    onOpenAll()
                }
                .buttonStyle(DesktopWebButtonStyle(.primary))
                .frame(minHeight: 40)
                Button(GrafL10n.tr("localSettings.localSettingsButton")) {
                    selected = .recording
                }
                .buttonStyle(DesktopWebButtonStyle(.secondary))
                .frame(minHeight: 40)
            }
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .contain)
    }
}
