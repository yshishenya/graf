import AppKit
import SwiftUI
import TwoBrainRecShared

public struct MeetingDetectionSettingsView: View {
    public static let windowTitle = "Настройки"
    public static let windowSize = NSSize(width: 1040, height: 800)
    public static let pageTitle = "Запись встреч"
    public static let autoRecordSectionTitle = "Автозапись для приложений"
    public static let applyToAllTitle = "Для всех приложений"
    /// Что значит выбранное правило. Нужно, чтобы «Всегда» не включало автозапись молча.
    public static func ruleExplanation(for rule: AutomaticRecordingRule?) -> String? {
        switch rule {
        case .always:
            return "«Всегда»: GRAF начинает запись сразу, как находит встречу в этих приложениях, без карточки и отсчета."
        case .ask:
            return "«Спрашивать»: GRAF покажет карточку на 8 секунд, и запись начнется сама, если вы не откажетесь."
        case .never:
            return "«Никогда»: GRAF не записывает встречи в этих приложениях сам. Начать запись можно вручную."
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
    @State private var bridgeStatus: BrowserExtensionBridgeStatus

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
        content
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(nsColor: .windowBackgroundColor))
        .tint(DesktopMeetingShellChrome.shellAccentColor)
        .onAppear {
            reloadSettings()
            reloadRegistryTargets()
            bridgeStatus = bridgeInstaller.currentStatus()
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
                    Text("Выберите, что делать, когда начинается встреча.")
                }
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

                if let saveError {
                    HStack {
                        Text(saveError).foregroundStyle(DesktopDesignTokens.red)
                        Button("Повторить") {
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
                            Text("Для приложений выбраны разные правила.")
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
                        TextField("Выберите приложение или начните вводить", text: $search)
                            .textFieldStyle(.roundedBorder)
                            .accessibilityLabel("Приложения")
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
                            .accessibilityLabel("Очистить поиск")
                        }
                    }
                    .frame(maxWidth: 380)
                    .frame(minHeight: 32)
                    Divider()
                    if promptCapableTargets.isEmpty {
                        Text("Список приложений пока недоступен. Попробуйте открыть настройки позже.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Button("Повторить загрузку") { reloadRegistryTargets() }
                            .frame(minHeight: 40)
                    } else if filteredTargets.isEmpty {
                        Text("Приложения не найдены. Измените поиск.").foregroundStyle(.secondary)
                    } else {
                        VStack(spacing: 0) {
                            ForEach(filteredTargets, id: \.id) { target in
                                HStack(spacing: 12) {
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(target.displayName)
                                            .fontWeight(.medium)
                                            .fixedSize(horizontal: false, vertical: true)
                                        if target.isBrowserPromptTarget {
                                            Text("В браузере")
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
                    Text("Незнакомые приложения и сайты")
                        .font(.headline)
                    HStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Если звонок идет в новом приложении или на сайте")
                                .fontWeight(.medium)
                            Text("По умолчанию GRAF спрашивает без автозапуска по таймеру.")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        AutomaticRecordingRulePicker(
                            title: "Незнакомые приложения и сайты",
                            selection: unknownTargetRuleBinding,
                            isDisabled: !settingsAvailable
                        )
                    }

                    if !settings.customTargetRules.isEmpty {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("Запомненные приложения и сайты")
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
                                    Button("Удалить") {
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
                    Text("Точное чтение вкладок браузеров")
                        .font(.headline)
                    Text("Обычное распознавание заголовков окон работает сразу. Включите дополнительные каналы, если нужно точнее определять фоновые вкладки в любом браузере.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    Toggle("Универсальный доступ macOS (для всех браузеров, включая Firefox, Arc, Zen)", isOn: browserAccessibilityBinding)
                        .disabled(!settingsAvailable)
                    if settings.browserAccessibilityEnabled && !MacOSBrowserAccessibilityProvider.isTrusted() {
                        HStack(spacing: 12) {
                            Text("Нужно выдать разрешение в Системных настройках.")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Button("Выдать доступ") {
                                MacOSBrowserAccessibilityProvider.requestPermission()
                            }
                        }
                    }
                    Toggle("Чтение фоновых вкладок через AppleScript (Safari, Chrome, Edge, Яндекс Браузер, Brave, Arc)", isOn: browserScriptingBinding)
                        .disabled(!settingsAvailable)
                }

                Divider()

                VStack(alignment: .leading, spacing: 12) {
                    Text("Расширение для браузера")
                        .font(.headline)
                    Text("GRAF автоматически регистрирует локальный мост Native Messaging во всех установленных браузерах при запуске и после каждого обновления. Само расширение включается в браузере в один клик.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(bridgeStatus.summaryText)
                        .font(.callout)
                    if !bridgeStatus.detectedBrowsers.isEmpty {
                        Text("Найдены: " + bridgeStatus.detectedBrowsers.map(\.displayName).joined(separator: ", "))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    HStack(spacing: 12) {
                        Button("Обновить подключение") {
                            let installer = bridgeInstaller
                            Task.detached(priority: .utility) {
                                let updated = installer.provisionIfNeeded(force: true)
                                await MainActor.run {
                                    bridgeStatus = updated
                                }
                            }
                        }
                        if let storeURL = bridgeStatus.detectedBrowsers.compactMap({ bridgeInstaller.storeURL(for: $0) }).first {
                            Button("Установить расширение") {
                                NSWorkspace.shared.open(storeURL)
                            }
                        }
                        if let privacyURL = URL(string: bridgeInstaller.currentConfig.privacyPolicyUrl),
                           privacyURL.scheme == "https" {
                            Button("Политика данных расширения") {
                                NSWorkspace.shared.open(privacyURL)
                            }
                            .buttonStyle(.plain)
                            .foregroundStyle(.secondary)
                        }
                    }
                }

                Divider()

                VStack(alignment: .leading, spacing: 12) {
                    Text("Статистика распознавания встреч")
                        .font(.headline)
                    Toggle("Отправлять обезличенные сигналы о новых сервисах встреч", isOn: telemetryUploadBinding)
                        .disabled(!settingsAvailable)
                    Text("Включено по умолчанию. Отправляются только технические метаданные: домен сервиса без пути и параметров, имя и подпись программы, счётчики. Без звука, расшифровок и названий встреч.")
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
            saveError = "Не сохранено. Повторите попытку."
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
            saveError = "Не сохранено. Повторите попытку."
        }
    }

    private func reloadSettings() {
        guard let loaded = try? store.load() else {
            settingsAvailable = false
            saveError = "Настройки временно недоступны"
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
                Text("Разные правила").tag(nil as AutomaticRecordingRule?)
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
        case .account: "Аккаунт"
        case .recording: "Запись"
        case .notifications: "Уведомления"
        case .calendar: "Календарь"
        case .billing: "Оплата"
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
            "Аккаунт, вход и устройства доступны в кабинете GRAF."
        case .calendar:
            "Календарь и подключение провайдеров доступны в кабинете GRAF."
        case .billing:
            "Тариф, оплата и история платежей доступны в кабинете GRAF."
        case .recording, .notifications:
            ""
        }
    }
}

public struct LocalSettingsFallbackView: View {
    @State private var selected: LocalSettingsSection
    @ScaledMetric(relativeTo: .body) private var sidebarWidth: CGFloat = 208
    private let onOpenAll: () -> Void

    public init(section: String, onOpenAll: @escaping () -> Void) {
        selected = LocalSettingsSection(rawValue: section) ?? .recording
        self.onOpenAll = onOpenAll
    }

    public var body: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 12) {
                Button(action: onOpenAll) {
                    Label("Все настройки GRAF", systemImage: "chevron.left")
                }
                .buttonStyle(.plain)
                .frame(minHeight: 40)

                Text("На этом Mac")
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

                Text("Кабинет недоступен. Локальные настройки продолжают работать.")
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
                Button("Повторить") {
                    onOpenAll()
                }
                .buttonStyle(DesktopWebButtonStyle(.primary))
                .frame(minHeight: 40)
                Button("Локальные настройки") {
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
