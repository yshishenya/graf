import Foundation
import TwoBrainRecShared
import WebKit

public extension Notification.Name {
    static let grafOnboardingBridgeAction = Notification.Name("graf.onboardingBridgeAction")
    static let grafOnboardingReadinessDidChange = Notification.Name("graf.onboardingReadinessDidChange")
}

/// Единый nonce-защищённый мост между встроенным кабинетом и нативным онбордингом macOS.
/// Поддерживает команды чеклиста «Быстрый старт» и запуск входа через системный браузер.
@MainActor
final class EmbeddedCabinetOnboardingBridge: NSObject, WKScriptMessageHandler {
    static let onboardingHandlerName = "grafOnboarding"
    static let desktopAuthHandlerName = "grafDesktopAuth"

    struct BridgePayload: Decodable {
        let version: Int
        let nonce: String
        let action: String
        let provider: String?
        let authProvider: String?
        let manualCode: String?
    }

    private let routePolicy: DesktopCabinetRoutePolicy
    private weak var webView: WKWebView?
    private var onboardingNonce: String?
    private var desktopAuthNonce: String?
    private var lastReadinessJSON: String?
    private var notificationTokens: [NSObjectProtocol] = []

    init(routePolicy: DesktopCabinetRoutePolicy) {
        self.routePolicy = routePolicy
        super.init()
        let failToken = NotificationCenter.default.addObserver(
            forName: .grafDesktopBrowserAuthDidFail,
            object: nil,
            queue: .main
        ) { [weak self] note in
            let message = (note.userInfo?["message"] as? String) ?? GrafL10n.tr("browserAuth.genericFailed")
            Task { @MainActor [weak self] in
                self?.showDesktopAuthError(message)
            }
        }
        let readyToken = NotificationCenter.default.addObserver(
            forName: .grafOnboardingReadinessDidChange,
            object: nil,
            queue: .main
        ) { [weak self] note in
            let info = note.userInfo ?? [:]
            let permissionsReady = (info["permissionsReady"] as? Bool) ?? false
            let microphoneReady = (info["microphoneReady"] as? Bool) ?? false
            let systemAudioReady = (info["systemAudioReady"] as? Bool) ?? false
            let autoStartEnabled = (info["autoStartEnabled"] as? Bool) ?? false
            let appDisplayName = (info["appDisplayName"] as? String) ?? "GRAF"
            Task { @MainActor [weak self] in
                self?.pushReadiness(
                    permissionsReady: permissionsReady,
                    microphoneReady: microphoneReady,
                    systemAudioReady: systemAudioReady,
                    autoStartEnabled: autoStartEnabled,
                    appDisplayName: appDisplayName
                )
            }
        }
        notificationTokens = [failToken, readyToken]
    }

    func activate(_ webView: WKWebView) {
        onboardingNonce = nil
        desktopAuthNonce = nil
        guard !webView.isLoading, let url = webView.url else { return }
        let decision = routePolicy.decision(for: url)
        guard decision.decision == .allow else { return }
        self.webView = webView

        if decision.route.kind == .authLogin || decision.route.kind == .authSignup {
            let authNonce = UUID().uuidString
            desktopAuthNonce = authNonce
            webView.evaluateJavaScript("window.GRAFDesktopAuth?.connect('\(authNonce)')", completionHandler: nil)
        } else {
            let nonce = UUID().uuidString
            onboardingNonce = nonce
            webView.evaluateJavaScript("window.GRAFOnboarding?.connect('\(nonce)')", completionHandler: nil)
            if let lastReadinessJSON {
                webView.evaluateJavaScript("window.GRAFOnboarding?.update(\(lastReadinessJSON))", completionHandler: nil)
            }
        }
    }

    func pushReadiness(
        permissionsReady: Bool,
        microphoneReady: Bool,
        systemAudioReady: Bool,
        autoStartEnabled: Bool,
        appDisplayName: String
    ) {
        let payload: [String: Any] = [
            "platform": "macos",
            "permissionsReady": permissionsReady,
            "microphoneReady": microphoneReady,
            "systemAudioReady": systemAudioReady,
            "autoStartEnabled": autoStartEnabled,
            "appDisplayName": appDisplayName,
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else { return }
        lastReadinessJSON = json
        webView?.evaluateJavaScript("window.GRAFOnboarding?.update(\(json))", completionHandler: nil)
    }

    func showDesktopAuthError(_ message: String) {
        guard let escaped = try? JSONSerialization.data(withJSONObject: [message]),
              let arr = String(data: escaped, encoding: .utf8) else { return }
        webView?.evaluateJavaScript("window.GRAFDesktopAuth?.showError((\(arr))[0])", completionHandler: nil)
    }

    func invalidate() {
        onboardingNonce = nil
        desktopAuthNonce = nil
        webView?.evaluateJavaScript("window.GRAFOnboarding?.disconnect()", completionHandler: nil)
        webView = nil
        for token in notificationTokens {
            NotificationCenter.default.removeObserver(token)
        }
        notificationTokens.removeAll()
    }

    func userContentController(
        _: WKUserContentController,
        didReceive message: WKScriptMessage
    ) {
        guard message.frameInfo.isMainFrame,
              let sourceURL = message.webView?.url,
              let object = message.body as? [String: Any],
              let data = try? JSONSerialization.data(withJSONObject: object),
              let payload = try? JSONDecoder().decode(BridgePayload.self, from: data),
              payload.version == 1 else {
            return
        }
        let routeDecision = routePolicy.decision(for: sourceURL)
        guard routeDecision.decision == .allow else { return }
        let isAuthRoute = routeDecision.route.kind == .authLogin || routeDecision.route.kind == .authSignup

        if message.name == Self.onboardingHandlerName {
            guard !isAuthRoute, let expected = onboardingNonce, payload.nonce == expected else { return }
            let allowed = ["openPermissionSetup", "startManualRecording", "openAudioTest", "openWizard"]
            guard allowed.contains(payload.action) else { return }
            NotificationCenter.default.post(
                name: .grafOnboardingBridgeAction,
                object: nil,
                userInfo: ["action": payload.action]
            )
            return
        }

        if message.name == Self.desktopAuthHandlerName {
            guard isAuthRoute, let expected = desktopAuthNonce, payload.nonce == expected else { return }
            switch payload.action {
            case "startBrowserOAuth":
                guard let provider = payload.provider else { return }
                let started = DesktopBrowserAuthController.shared.startInSystemBrowser(
                    baseURL: routePolicy.cabinetBaseURL,
                    provider: provider,
                    authProvider: payload.authProvider
                )
                if !started {
                    showDesktopAuthError(GrafL10n.tr("browserAuth.openBrowserFailed"))
                }
            case "submitManualCode":
                DesktopBrowserAuthController.shared.submitManualCode(payload.manualCode ?? "")
            case "cancelBrowserOAuth":
                DesktopBrowserAuthController.shared.cancel()
            default:
                break
            }
        }
    }
}
