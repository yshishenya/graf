import Foundation
import TwoBrainRecShared
import WebKit

extension Notification.Name {
    static let twoBrainRecMicMuteHotkeyDidChange = Notification.Name("pro.2brain.graf.micMuteHotkeyDidChange")
}

/// Локальный мост страницы `/desktop/settings/recording` для настройки глобальной клавиши Mute.
/// Не передаёт идентификаторы аккаунта или внешние URL; проверяет nonce, main frame и точный маршрут.
@MainActor
final class EmbeddedCabinetHotkeySettingsBridge: NSObject, @preconcurrency WKScriptMessageHandlerWithReply {
    static let handlerName = "grafHotkeySettings"

    struct Request: Decodable {
        let version: Int
        let nonce: String
        let action: String
        let active: Bool?
        let code: String?
        let ctrl: Bool?
        let alt: Bool?
        let shift: Bool?
        let meta: Bool?
    }

    private let routePolicy: DesktopCabinetRoutePolicy
    private let preferences: InterfacePreferencesStore
    private weak var webView: WKWebView?
    private var nonce: String?

    init(
        routePolicy: DesktopCabinetRoutePolicy,
        preferences: InterfacePreferencesStore = InterfacePreferencesStore()
    ) {
        self.routePolicy = routePolicy
        self.preferences = preferences
        super.init()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(refresh),
            name: .twoBrainRecMicMuteHotkeyDidChange,
            object: nil
        )
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
    }

    func activate(_ webView: WKWebView) {
        guard !webView.isLoading,
              EmbeddedCabinetRecordingSettingsBridge.isSettingsURL(webView.url, policy: routePolicy) else {
            return
        }
        self.webView = webView
        let nonce = UUID().uuidString
        self.nonce = nonce
        webView.evaluateJavaScript("window.GRAFHotkeySettings?.connect('\(nonce)')", completionHandler: nil)
    }

    func invalidate() {
        nonce = nil
        webView = nil
        GlobalHotkeyCoordinator.shared.setSuspended(false)
    }

    @objc private func refresh() {
        guard let webView, nonce != nil, !webView.isLoading,
              EmbeddedCabinetRecordingSettingsBridge.isSettingsURL(webView.url, policy: routePolicy) else { return }
        webView.evaluateJavaScript("window.GRAFHotkeySettings?.refresh()", completionHandler: nil)
    }

    static func allowedRequest(
        _ body: Any,
        sourceURL: URL?,
        currentURL: URL?,
        isMainFrame: Bool,
        isLoading: Bool,
        nonce: String?,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Request? {
        guard let nonce, isMainFrame, !isLoading,
              EmbeddedCabinetRecordingSettingsBridge.isSettingsURL(sourceURL, policy: routePolicy),
              EmbeddedCabinetRecordingSettingsBridge.isSettingsURL(currentURL, policy: routePolicy),
              let object = body as? [String: Any],
              let data = try? JSONSerialization.data(withJSONObject: object),
              let request = try? JSONDecoder().decode(Request.self, from: data),
              request.version == 1, request.nonce == nonce else {
            return nil
        }
        var keys: Set<String> = ["version", "nonce", "action"]
        switch request.action {
        case "read", "reset", "disable":
            break
        case "suspend":
            guard request.active != nil else { return nil }
            keys.insert("active")
        case "set":
            guard request.code != nil,
                  request.ctrl != nil,
                  request.alt != nil,
                  request.shift != nil,
                  request.meta != nil else { return nil }
            keys.formUnion(["code", "ctrl", "alt", "shift", "meta"])
        default:
            return nil
        }
        return Set(object.keys) == keys ? request : nil
    }

    static func payload(for status: GlobalHotkeyStatus) -> [String: Any] {
        let displayBinding = status.activeBinding ?? status.configuredBinding
        var result: [String: Any] = [
            "version": 1,
            "platform": "macos",
            "mode": status.mode.rawValue,
            "displayLabel": displayBinding?.displayLabel ?? "",
            "keyCaps": displayBinding?.keyCaps ?? [],
            "defaultLabel": GlobalHotkeyBinding.primary.displayLabel,
            "defaultKeyCaps": GlobalHotkeyBinding.primary.keyCaps,
            "fallbackUsed": status.fallbackUsed,
            "conflict": status.conflict,
            "tone": status.tone.rawValue,
            "message": status.message,
        ]
        if let conflictLabel = status.conflictLabel {
            result["conflictLabel"] = conflictLabel
        }
        return result
    }

    func response(to request: Request) -> [String: Any] {
        let coordinator = GlobalHotkeyCoordinator.shared
        switch request.action {
        case "read":
            return Self.payload(for: coordinator.inspectStatus())

        case "suspend":
            coordinator.setSuspended(request.active == true)
            return Self.payload(for: coordinator.inspectStatus())

        case "reset":
            let status = coordinator.applyAndPersist(.default, preferences: preferences)
            NotificationCenter.default.post(name: .twoBrainRecMicMuteHotkeyDidChange, object: nil)
            return Self.payload(for: status)

        case "disable":
            let status = coordinator.applyAndPersist(.disabled, preferences: preferences)
            NotificationCenter.default.post(name: .twoBrainRecMicMuteHotkeyDidChange, object: nil)
            return Self.payload(for: status)

        case "set":
            let built = GlobalHotkeyBinding.makeBinding(
                code: request.code ?? "",
                ctrl: request.ctrl == true,
                alt: request.alt == true,
                shift: request.shift == true,
                meta: request.meta == true
            )
            switch built {
            case .failure(let error):
                let current = coordinator.inspectStatus()
                let shown = current.activeBinding ?? current.configuredBinding
                var payload = Self.payload(for: GlobalHotkeyStatus(
                    mode: current.mode,
                    configuredBinding: shown,
                    activeBinding: current.activeBinding,
                    conflict: true,
                    tone: .warning,
                    message: error.userMessage
                ))
                payload["rejected"] = true
                return payload

            case .success(let binding):
                let candidate = GlobalHotkeyPreference(mode: .custom, customBinding: binding)
                let status = coordinator.applyAndPersist(candidate, preferences: preferences)
                let rejected = status.conflict && coordinator.preference.customBinding != binding
                if !rejected {
                    NotificationCenter.default.post(name: .twoBrainRecMicMuteHotkeyDidChange, object: nil)
                }
                var payload = Self.payload(for: status)
                if rejected {
                    payload["rejected"] = true
                }
                return payload
            }

        default:
            return Self.payload(for: coordinator.inspectStatus())
        }
    }

    func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage,
        replyHandler: @escaping RecordingSettingsReply
    ) {
        guard let webView, message.webView === webView,
              message.name == Self.handlerName,
              let request = Self.allowedRequest(
                message.body,
                sourceURL: message.frameInfo.documentRequestURL,
                currentURL: webView.url,
                isMainFrame: message.frameInfo.isMainFrame,
                isLoading: webView.isLoading,
                nonce: nonce,
                routePolicy: routePolicy
              ) else {
            replyHandler(nil, GrafL10n.tr("hotkey.bridge.unavailableHere"))
            return
        }
        replyHandler(response(to: request), nil)
    }
}

/// Единая точка доступа к `GlobalMicrophoneHotkeyController` для `AppLifecycleDelegate` и моста настроек.
@MainActor
public final class GlobalHotkeyCoordinator {
    public static let shared = GlobalHotkeyCoordinator()
    private var controller: GlobalMicrophoneHotkeyController?

    private init() {}

    public func attach(_ controller: GlobalMicrophoneHotkeyController) {
        self.controller = controller
    }

    public var preference: GlobalHotkeyPreference {
        controller?.preference ?? .default
    }

    public func inspectStatus() -> GlobalHotkeyStatus {
        guard let controller else {
            return GlobalHotkeyStatus(
                mode: .default,
                configuredBinding: .primary,
                activeBinding: .primary,
                tone: .ok,
                message: GrafL10n.tr("hotkey.status.readyForRecording")
            )
        }
        return controller.inspectCurrentStatus()
    }

    public func setSuspended(_ suspended: Bool) {
        controller?.setSuspended(suspended)
    }

    @discardableResult
    public func applyAndPersist(
        _ newPreference: GlobalHotkeyPreference,
        preferences: InterfacePreferencesStore
    ) -> GlobalHotkeyStatus {
        guard let controller else {
            if newPreference.mode == .custom {
                guard let binding = newPreference.customBinding,
                      GlobalHotkeyBinding.validate(binding) == nil else {
                    return inspectStatus()
                }
            }
            preferences.saveMicMuteHotkeyPreference(newPreference)
            return inspectStatus()
        }
        let status = controller.applyPreference(newPreference)
        if controller.preference == newPreference {
            preferences.saveMicMuteHotkeyPreference(newPreference)
        }
        return status
    }
}
