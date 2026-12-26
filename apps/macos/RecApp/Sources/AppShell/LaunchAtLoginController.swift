import Foundation
import ServiceManagement

public enum LaunchAtLoginState: String, Equatable, Sendable {
    case enabled
    case notRegistered
    case requiresApproval
    case notFound
    case unavailable
}

@MainActor
public final class LaunchAtLoginController: ObservableObject {
    @Published public private(set) var state: LaunchAtLoginState = .unavailable
    @Published public private(set) var lastErrorMessage: String?

    public init() {
        refresh()
    }

    public var isEnabled: Bool {
        state == .enabled
    }

    public func refresh() {
        switch SMAppService.mainApp.status {
        case .enabled:
            state = .enabled
        case .notRegistered:
            state = .notRegistered
        case .requiresApproval:
            state = .requiresApproval
        case .notFound:
            state = .notFound
        @unknown default:
            state = .unavailable
        }
    }

    @discardableResult
    public func setEnabled(_ enabled: Bool) -> Bool {
        lastErrorMessage = nil
        do {
            if enabled {
                try SMAppService.mainApp.register()
            } else {
                try SMAppService.mainApp.unregister()
            }
            refresh()
            if enabled && state == .requiresApproval {
                lastErrorMessage = "Подтвердите автозапуск GRAF в «Системных настройках → Основные → Объекты входа»."
            }
            return true
        } catch {
            refresh()
            lastErrorMessage = enabled
                ? "Не удалось включить автозапуск. Можно включить вручную в «Системных настройках → Объекты входа»."
                : "Не удалось выключить автозапуск."
            return false
        }
    }
}
