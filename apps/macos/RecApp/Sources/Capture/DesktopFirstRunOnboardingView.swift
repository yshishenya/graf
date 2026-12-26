import AppKit
import SwiftUI
import TwoBrainRecShared

public enum DesktopOnboardingWizardStep: Int, CaseIterable, Sendable {
    case sound = 0
    case workflow = 1
    case calendar = 2
    case finish = 3

    public var shortTitle: String {
        switch self {
        case .sound: return "1. Звук"
        case .workflow: return "2. Автозапись"
        case .calendar: return "3. Календарь"
        case .finish: return "Готово"
        }
    }
}

public enum DesktopOnboardingAutoRecordPreset: String, CaseIterable, Sendable {
    case ask
    case always
    case never

    public var title: String {
        switch self {
        case .ask: return "Спрашивать перед записью"
        case .always: return "Записывать автоматически"
        case .never: return "Только вручную"
        }
    }

    public var badge: String? {
        self == .ask ? "Рекомендуем" : nil
    }

    public var detail: String {
        switch self {
        case .ask:
            return "При начале звонка появится карточка с отсчётом 8 секунд: можно нажать «Записать» или «Не записывать»."
        case .always:
            return "GRAF сам начнёт запись при входе в звонок. В любой момент можно остановить в один клик."
        case .never:
            return "Запись запускается только вручную кнопкой или горячей клавишей ⌘⇧R."
        }
    }

    public var rule: AutomaticRecordingRule {
        switch self {
        case .ask: return .ask
        case .always: return .always
        case .never: return .never
        }
    }
}

/// Единый 3-шаговый мастер первого запуска macOS:
/// Шаг 1 — Звук (разрешения + плавающий проводник с перетаскиванием + 10-сек тест звука);
/// Шаг 2 — Автозапись, автозапуск при входе в macOS и памятка строки меню/клавиш;
/// Шаг 3 — Календарь (Яндекс / Google или пропуск; пропускается автоматически, если уже подключён);
/// Финал — Сводка готовности, подтверждение 7 дней доступа и переход к примеру итогов.
@MainActor
public struct DesktopFirstRunOnboardingView: View {
    @Binding var step: DesktopOnboardingWizardStep
    let permissionStatus: DesktopPermissionOnboardingStatus
    let applicationName: String
    let isRequestingPermission: Bool
    let isCheckingPermission: Bool
    let recoverySuggested: Bool
    let restartAvailable: Bool
    let microphoneAttempted: Bool
    let systemAudioAttempted: Bool
    let settingsError: String?
    let hasConnectedCalendar: Bool
    let microphoneInputs: [PhysicalAudioDevice]
    let selectedMicrophoneDeviceId: String?
    let systemAudioAuthorizer: SystemAudioPermissionAuthorizing

    @ObservedObject var launchAtLogin: LaunchAtLoginController
    @ObservedObject var soundTest: OnboardingSoundTestService

    let onSelectMicrophone: (String?) -> Void
    let onRequestMicrophone: () -> Void
    let onRequestSystemAudio: () -> Void
    let onOpenMicrophoneSettings: () -> Void
    let onOpenSystemAudioSettings: () -> Void
    let onRefreshPermissions: () -> Void
    let onRestart: () -> Void
    let onApplyAutoRecordPreset: (DesktopOnboardingAutoRecordPreset) -> Void
    let onOpenCalendarSettings: () -> Void
    let onOpenDemoMeeting: () -> Void
    let onFinish: () -> Void
    let onDefer: () -> Void

    @State private var selectedPreset: DesktopOnboardingAutoRecordPreset = .ask
    @State private var autoStartDesired: Bool = true
    @ScaledMetric(relativeTo: .body) private var cardWidth: CGFloat = 600

    public var body: some View {
        VStack(spacing: 0) {
            wizardProgressHeader
                .padding(.horizontal, 28)
                .padding(.top, 22)
                .padding(.bottom, 12)
            Divider().opacity(0.4)
            ScrollView {
                stepBody
                    .padding(.horizontal, 28)
                    .padding(.vertical, 22)
            }
            Divider().opacity(0.4)
            wizardFooter
                .padding(.horizontal, 28)
                .padding(.vertical, 18)
        }
        .frame(width: min(cardWidth, 680))
        .frame(maxHeight: min(720, max(440, (NSApp.keyWindow?.screen?.visibleFrame.height ?? 860) - 120)))
        .background(DesktopDesignTokens.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
        )
        .shadow(color: .black.opacity(0.35), radius: 28, y: 12)
        .onExitCommand(perform: onDefer)
        .onDisappear {
            soundTest.stopAll()
        }
        .onAppear {
            autoStartDesired = launchAtLogin.isEnabled || launchAtLogin.state == .notRegistered
        }
    }

    private var wizardProgressHeader: some View {
        HStack(spacing: 10) {
            ForEach(DesktopOnboardingWizardStep.allCases, id: \.self) { item in
                let isCurrent = item == step
                let isDone = item.rawValue < step.rawValue
                HStack(spacing: 6) {
                    if isDone {
                        Image(systemName: "checkmark.circle.fill")
                            .foregroundStyle(DesktopDesignTokens.green)
                    } else {
                        Circle()
                            .fill(isCurrent ? DesktopMeetingShellChrome.shellAccentColor : DesktopDesignTokens.surface2)
                            .frame(width: 8, height: 8)
                    }
                    Text(item.shortTitle)
                        .font(.system(size: DesktopDesignTokens.FontSize.helper, weight: isCurrent ? .semibold : .regular))
                        .foregroundStyle(isCurrent ? DesktopDesignTokens.text : DesktopDesignTokens.muted)
                }
                if item != .finish {
                    Spacer(minLength: 4)
                }
            }
        }
    }

    @ViewBuilder
    private var stepBody: some View {
        switch step {
        case .sound:
            soundStepView
        case .workflow:
            workflowStepView
        case .calendar:
            calendarStepView
        case .finish:
            finishStepView
        }
    }

    @ViewBuilder
    private var soundStepView: some View {
        if !permissionStatus.isReady {
            DesktopPermissionOnboardingView(
                status: permissionStatus,
                applicationName: applicationName,
                isRequesting: isRequestingPermission,
                isChecking: isCheckingPermission,
                recoverySuggested: recoverySuggested,
                restartAvailable: restartAvailable,
                microphoneAttempted: microphoneAttempted,
                systemAudioAttempted: systemAudioAttempted,
                settingsError: settingsError,
                onRequestMicrophone: onRequestMicrophone,
                onRequestSystemAudio: onRequestSystemAudio,
                onOpenMicrophoneSettings: onOpenMicrophoneSettings,
                onOpenSystemAudioSettings: onOpenSystemAudioSettings,
                onRefresh: onRefreshPermissions,
                onDismiss: onDefer,
                onFinish: { step = .workflow },
                onRestart: onRestart
            )
        } else {
            VStack(alignment: .leading, spacing: 18) {
                HStack(spacing: 12) {
                    Image(systemName: "checkmark.seal.fill")
                        .font(.system(size: 28))
                        .foregroundStyle(DesktopDesignTokens.green)
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Разрешения выданы — проверим звук")
                            .font(.system(size: DesktopDesignTokens.FontSize.headingLarge, weight: .semibold))
                        Text("Короткая 10-секундная проверка: файл не сохраняется и ничего не отправляется на сервер.")
                            .font(.system(size: DesktopDesignTokens.FontSize.helper))
                            .foregroundStyle(DesktopDesignTokens.muted)
                    }
                }

                if !microphoneInputs.isEmpty {
                    HStack {
                        Text("Микрофон")
                            .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .medium))
                        Spacer()
                        Picker("Микрофон", selection: Binding(
                            get: { selectedMicrophoneDeviceId ?? "__default__" },
                            set: { onSelectMicrophone($0 == "__default__" ? nil : $0) }
                        )) {
                            Text("По умолчанию macOS").tag("__default__")
                            ForEach(microphoneInputs, id: \.id) { device in
                                Text(device.displayName).tag(device.id)
                            }
                        }
                        .labelsHidden()
                        .frame(maxWidth: 260)
                    }
                    .padding(12)
                    .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10))
                }

                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        Label(
                            soundTest.microphoneDetected ? "Ваш голос слышен" : "Ваш голос (микрофон)",
                            systemImage: soundTest.microphoneDetected ? "checkmark.circle.fill" : "mic.fill"
                        )
                        .foregroundStyle(soundTest.microphoneDetected ? DesktopDesignTokens.green : DesktopDesignTokens.text)
                        Spacer()
                        Button(soundTest.isMicrophoneListening ? "Остановить" : "Проверить микрофон") {
                            if soundTest.isMicrophoneListening {
                                soundTest.stopMicrophoneCheck()
                            } else {
                                soundTest.startMicrophoneCheck()
                            }
                        }
                        .buttonStyle(DesktopWebButtonStyle(.secondary))
                    }
                    GeometryReader { geo in
                        ZStack(alignment: .leading) {
                            Capsule().fill(DesktopDesignTokens.surface)
                            Capsule()
                                .fill(soundTest.microphoneDetected ? DesktopDesignTokens.green : DesktopMeetingShellChrome.shellAccentColor)
                                .frame(width: max(6, geo.size.width * soundTest.microphoneLevel))
                                .animation(.linear(duration: 0.08), value: soundTest.microphoneLevel)
                        }
                    }
                    .frame(height: 8)
                    Text("Нажмите «Проверить микрофон» и скажите пару слов — шкала оживёт.")
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                }
                .padding(14)
                .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10))

                HStack {
                    VStack(alignment: .leading, spacing: 4) {
                        Label(
                            soundTest.systemAudioDetected ? "Звук собеседников работает" : "Звук собеседников",
                            systemImage: soundTest.systemAudioDetected ? "checkmark.circle.fill" : "speaker.wave.2.fill"
                        )
                        .foregroundStyle(soundTest.systemAudioDetected ? DesktopDesignTokens.green : DesktopDesignTokens.text)
                        Text("Проиграем короткий мягкий сигнал и подтвердим захват системного звука.")
                            .font(.system(size: DesktopDesignTokens.FontSize.helper))
                            .foregroundStyle(DesktopDesignTokens.muted)
                    }
                    Spacer()
                    Button(soundTest.isTestingSystemAudio ? "Проверяем…" : "Проверить звук") {
                        Task { await soundTest.runSystemAudioCheck(authorizer: systemAudioAuthorizer) }
                    }
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                    .disabled(soundTest.isTestingSystemAudio)
                }
                .padding(14)
                .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10))

                if let note = soundTest.statusNote {
                    Text(note)
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                }
            }
        }
    }

    private var workflowStepView: some View {
        VStack(alignment: .leading, spacing: 18) {
            VStack(alignment: .leading, spacing: 6) {
                Text("Как GRAF работает на встречах")
                    .font(.system(size: DesktopDesignTokens.FontSize.headingLarge, weight: .semibold))
                Text("Выберите удобное поведение при старте звонка — его всегда можно изменить в «Настройках → Запись».")
                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    .foregroundStyle(DesktopDesignTokens.muted)
            }

            VStack(spacing: 10) {
                ForEach(DesktopOnboardingAutoRecordPreset.allCases, id: \.self) { preset in
                    let selected = preset == selectedPreset
                    Button {
                        selectedPreset = preset
                    } label: {
                        HStack(alignment: .top, spacing: 12) {
                            Image(systemName: selected ? "largecircle.fill.circle" : "circle")
                                .foregroundStyle(selected ? DesktopMeetingShellChrome.shellAccentColor : DesktopDesignTokens.muted)
                                .padding(.top, 2)
                            VStack(alignment: .leading, spacing: 4) {
                                HStack(spacing: 8) {
                                    Text(preset.title)
                                        .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .semibold))
                                    if let badge = preset.badge {
                                        Text(badge)
                                            .font(.system(size: 11, weight: .semibold))
                                            .padding(.horizontal, 8)
                                            .padding(.vertical, 2)
                                            .background(DesktopMeetingShellChrome.shellAccentColor.opacity(0.16), in: Capsule())
                                            .foregroundStyle(DesktopMeetingShellChrome.shellAccentColor)
                                    }
                                }
                                Text(preset.detail)
                                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                                    .foregroundStyle(DesktopDesignTokens.muted)
                                    .multilineTextAlignment(.leading)
                            }
                            Spacer()
                        }
                        .padding(12)
                        .background(
                            selected ? DesktopMeetingShellChrome.shellAccentColor.opacity(0.08) : DesktopDesignTokens.surface2,
                            in: RoundedRectangle(cornerRadius: 10)
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: 10)
                                .stroke(selected ? DesktopMeetingShellChrome.shellAccentColor.opacity(0.6) : .clear, lineWidth: 1)
                        )
                    }
                    .buttonStyle(.plain)
                }
            }

            Text("Автоопределение работает для приложений на Mac (Zoom, Телемост, Teams, Telegram, Slack и др.). Для звонков в браузере (Google Meet, веб-Телемост) нажимайте кнопку записи вручную.")
                .font(.system(size: DesktopDesignTokens.FontSize.helper))
                .foregroundStyle(DesktopDesignTokens.muted)

            Toggle(isOn: $autoStartDesired) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Запускать GRAF вместе с Mac")
                        .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .medium))
                    Text("Чтобы автозапись и напоминания о встречах работали после перезагрузки.")
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                }
            }
            .toggleStyle(.switch)
            .padding(12)
            .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10))

            if let error = launchAtLogin.lastErrorMessage {
                Text(error)
                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    .foregroundStyle(DesktopDesignTokens.amber)
            }

            HStack(alignment: .top, spacing: 12) {
                Image(systemName: "menubar.rectangle")
                    .font(.system(size: 20))
                    .foregroundStyle(DesktopMeetingShellChrome.shellAccentColor)
                VStack(alignment: .leading, spacing: 4) {
                    Text("Где живёт GRAF и быстрые клавиши")
                        .font(.system(size: DesktopDesignTokens.FontSize.label, weight: .semibold))
                    Text("Закройте окно — GRAF останется в верхней строке меню (во время записи там горит красная точка). Клавиши: ⌘⇧R — запись, ⌘⇧M — выкл. микрофон, ⌘⇧S — стоп.")
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                }
            }
            .padding(12)
            .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10))
        }
    }

    private var calendarStepView: some View {
        VStack(alignment: .leading, spacing: 18) {
            VStack(alignment: .leading, spacing: 6) {
                Text("Подключите календарь — встречи появятся сами")
                    .font(.system(size: DesktopDesignTokens.FontSize.headingLarge, weight: .semibold))
                Text("Необязательно прямо сейчас, но с календарём GRAF намного удобнее.")
                    .font(.system(size: DesktopDesignTokens.FontSize.helper))
                    .foregroundStyle(DesktopDesignTokens.muted)
            }

            VStack(alignment: .leading, spacing: 10) {
                Label("Напоминание перед звонком и вход в 1 клик прямо из строки меню", systemImage: "bell.badge")
                Label("Название встречи и список участников подставятся в итоги сами", systemImage: "person.2")
                Label("GRAF никогда не начнёт запись сам только из-за календаря", systemImage: "hand.raised")
            }
            .font(.system(size: DesktopDesignTokens.FontSize.label))
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10))

            HStack(spacing: 12) {
                Button("Подключить Яндекс или Google Календарь") {
                    onOpenCalendarSettings()
                }
                .buttonStyle(DesktopWebButtonStyle(.primary))
            }

            Text("Пока поддерживаются Яндекс Календарь (по паролю приложения) и Google Календарь. Outlook и корпоративные серверы — в планах.")
                .font(.system(size: DesktopDesignTokens.FontSize.helper))
                .foregroundStyle(DesktopDesignTokens.muted)
        }
    }

    private var finishStepView: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 12) {
                Image(systemName: "sparkles")
                    .font(.system(size: 28))
                    .foregroundStyle(DesktopDesignTokens.green)
                VStack(alignment: .leading, spacing: 4) {
                    Text("GRAF готов к первой встрече")
                        .font(.system(size: DesktopDesignTokens.FontSize.headingLarge, weight: .semibold))
                    Text("7 дней полного доступа уже включены — записывайте встречи без ограничений и без привязки карты.")
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                }
            }

            VStack(alignment: .leading, spacing: 10) {
                Label("Звук настроен и готов к записи", systemImage: "checkmark.circle.fill")
                    .foregroundStyle(DesktopDesignTokens.green)
                Label("Автозапись: \(selectedPreset.title)", systemImage: "checkmark.circle.fill")
                    .foregroundStyle(DesktopDesignTokens.green)
                Label(
                    launchAtLogin.isEnabled ? "Автозапуск с Mac включён" : "Автозапуск можно включить в «Объектах входа»",
                    systemImage: launchAtLogin.isEnabled ? "checkmark.circle.fill" : "circle"
                )
                .foregroundStyle(launchAtLogin.isEnabled ? DesktopDesignTokens.green : DesktopDesignTokens.muted)
                Label(
                    hasConnectedCalendar ? "Календарь подключён" : "Календарь можно подключить позже в настройках",
                    systemImage: hasConnectedCalendar ? "checkmark.circle.fill" : "circle"
                )
                .foregroundStyle(hasConnectedCalendar ? DesktopDesignTokens.green : DesktopDesignTokens.muted)
            }
            .font(.system(size: DesktopDesignTokens.FontSize.label))
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 10))
        }
    }

    @ViewBuilder
    private var wizardFooter: some View {
        switch step {
        case .sound:
            if permissionStatus.isReady {
                HStack {
                    Button("Пропустить проверку") {
                        soundTest.stopAll()
                        step = .workflow
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(DesktopDesignTokens.muted)
                    Spacer()
                    Button("Отлично, идём дальше") {
                        soundTest.stopAll()
                        step = .workflow
                    }
                    .buttonStyle(DesktopWebButtonStyle(.primary))
                    .keyboardShortcut(.defaultAction)
                }
            } else {
                HStack {
                    Text("После выдачи разрешений вы сразу сможете проверить звук.")
                        .font(.system(size: DesktopDesignTokens.FontSize.helper))
                        .foregroundStyle(DesktopDesignTokens.muted)
                    Spacer()
                }
            }
        case .workflow:
            HStack {
                Button("Назад") { step = .sound }
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                Spacer()
                Button("Настроить позже", action: onDefer)
                    .buttonStyle(.plain)
                    .foregroundStyle(DesktopDesignTokens.muted)
                Button("Продолжить") {
                    onApplyAutoRecordPreset(selectedPreset)
                    if autoStartDesired != launchAtLogin.isEnabled {
                        launchAtLogin.setEnabled(autoStartDesired)
                    }
                    step = hasConnectedCalendar ? .finish : .calendar
                }
                .buttonStyle(DesktopWebButtonStyle(.primary))
                .keyboardShortcut(.defaultAction)
            }
        case .calendar:
            HStack {
                Button("Назад") { step = .workflow }
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                Spacer()
                Button("Подключу позже") { step = .finish }
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                Button("Готово") { step = .finish }
                    .buttonStyle(DesktopWebButtonStyle(.primary))
                    .keyboardShortcut(.defaultAction)
            }
        case .finish:
            HStack {
                Button("Перейти к моим встречам", action: onFinish)
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                Spacer()
                Button("Посмотреть пример итогов", action: onOpenDemoMeeting)
                    .buttonStyle(DesktopWebButtonStyle(.primary))
                    .keyboardShortcut(.defaultAction)
            }
        }
    }
}
