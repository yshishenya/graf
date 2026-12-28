import Foundation
import TwoBrainRecShared

/// Кто попросил завершить приложение.
enum ApplicationQuitOrigin: Equatable {
    /// Пользователь: ⌘Q, «Закрыть GRAF» в меню или в меню-баре, Dock.
    case user
    /// Система: выход из учётной записи, перезагрузка или выключение Mac.
    case system

    /// Причина завершения из Apple Event `quit` (ключ `why?`). Система задаёт её
    /// при выходе из учётной записи, перезагрузке и выключении. Без причины
    /// запрос считается обычным пользовательским.
    static func resolve(quitReasonCode: UInt32?) -> ApplicationQuitOrigin {
        guard let quitReasonCode else { return .user }
        return systemReasonCodes.contains(quitReasonCode) ? .system : .user
    }

    /// Ключ `why?` (kAEQuitReason) в Apple Event завершения.
    static let quitReasonKeyword: UInt32 = fourCharCode("why?")

    private static let systemReasonCodes: Set<UInt32> = [
        fourCharCode("shut"), // kAEShutDown
        fourCharCode("rest"), // kAERestart
        fourCharCode("rlgo"), // kAEReallyLogOut
        fourCharCode("logo")  // kAELogOut
    ]

    static func fourCharCode(_ value: String) -> UInt32 {
        value.utf8.reduce(0) { ($0 << 8) | UInt32($1) }
    }
}

/// Решение о подтверждении выхода. Чистая модель: окно показывает делегат.
struct QuitConfirmationPolicy: Equatable {
    enum Decision: Equatable {
        /// Выйти как раньше, без вопроса.
        case terminate
        /// Сначала спросить, завершать ли запись.
        case askToFinishRecording
    }

    enum Choice: Equatable {
        case finishAndQuit
        case keepRecording
    }

    /// Вопрос нужен, пока запись идёт или микрофон на паузе. Выход, который
    /// запросила система, и перезапуск приложения самим приложением не
    /// блокируются: система не должна ждать ответа.
    static func decision(
        recordingState: GrafTrayRecordingState,
        origin: ApplicationQuitOrigin,
        relaunchRequested: Bool
    ) -> Decision {
        guard origin == .user, !relaunchRequested else { return .terminate }
        switch recordingState {
        case .recording, .paused, .degraded:
            return .askToFinishRecording
        case .idle, .starting, .failed, .stopping:
            return .terminate
        }
    }

    static func shouldTerminate(after choice: Choice) -> Bool {
        choice == .finishAndQuit
    }

    static var title: String { GrafL10n.tr("quit.title") }
    static var message: String { GrafL10n.tr("quit.message") }
    static var finishAndQuitTitle: String { GrafL10n.tr("quit.finishAndQuit") }
    static var keepRecordingTitle: String { GrafL10n.tr("quit.keepRecording") }

    /// Кнопки в порядке добавления в окно: первая — по умолчанию (Return),
    /// поэтому безопасный вариант стоит первым.
    static var buttons: [(title: String, choice: Choice)] {
        [
            (keepRecordingTitle, .keepRecording),
            (finishAndQuitTitle, .finishAndQuit)
        ]
    }

    /// Номер ответа окна NSAlert (первая кнопка = 1000) в выбор пользователя.
    /// Любой неожиданный ответ означает «продолжить запись».
    static func choice(forAlertResponseIndex index: Int) -> Choice {
        buttons.indices.contains(index) ? buttons[index].choice : .keepRecording
    }
}
