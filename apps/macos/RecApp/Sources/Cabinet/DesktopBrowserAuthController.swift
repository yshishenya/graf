import AppKit
import CryptoKit
import Foundation
import WebKit

public extension Notification.Name {
    static let grafDesktopBrowserAuthDidComplete = Notification.Name("graf.desktopBrowserAuthDidComplete")
    static let grafDesktopBrowserAuthDidFail = Notification.Name("graf.desktopBrowserAuthDidFail")
}

/// Управляет входом через системный браузер с PKCE S256, возвратом по grafrec://auth
/// и резервным 6-значным кодом переноса.
@MainActor
public final class DesktopBrowserAuthController {
    public static let shared = DesktopBrowserAuthController()

    private struct PendingAttempt {
        let codeVerifier: String
        let baseURL: URL
        let createdAt: Date
    }

    private var pending: PendingAttempt?
    private var isExchanging = false
    private let attemptTTLSeconds: TimeInterval = 600

    public init() {}

    public var hasPendingAttempt: Bool {
        guard let pending else { return false }
        return Date().timeIntervalSince(pending.createdAt) < attemptTTLSeconds
    }

    public static func generateCodeVerifier() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        _ = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        return Data(bytes)
            .base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    public static func pkceS256Challenge(for verifier: String) -> String {
        let digest = SHA256.hash(data: Data(verifier.utf8))
        return Data(digest)
            .base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    public static func desktopScheme(for baseURL: URL) -> String {
        let host = (baseURL.host ?? "").lowercased()
        if host == "127.0.0.1" || host == "localhost" {
            return "grafrec-dev"
        }
        return "grafrec"
    }

    public static func parseAuthCallbackCode(from url: URL) -> String? {
        guard let scheme = url.scheme?.lowercased(),
              scheme == "grafrec" || scheme == "grafrec-dev",
              url.host?.lowercased() == "auth",
              let components = URLComponents(url: url, resolvingAgainstBaseURL: false),
              let code = components.queryItems?.first(where: { $0.name == "code" })?.value?
                  .trimmingCharacters(in: .whitespacesAndNewlines),
              !code.isEmpty else {
            return nil
        }
        return code
    }

    @discardableResult
    public func startInSystemBrowser(
        baseURL: URL,
        provider: String,
        authProvider: String? = nil,
        nextPath: String = "/desktop/meetings"
    ) -> Bool {
        let normalized = provider.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard normalized == "yandex" || normalized == "vk" else { return false }
        let verifier = Self.generateCodeVerifier()
        let challenge = Self.pkceS256Challenge(for: verifier)
        let scheme = Self.desktopScheme(for: baseURL)
        pending = PendingAttempt(codeVerifier: verifier, baseURL: baseURL, createdAt: Date())

        var components = URLComponents(url: baseURL.appendingPathComponent("desktop/auth/start"), resolvingAgainstBaseURL: false)
        var items = [
            URLQueryItem(name: "provider", value: normalized),
            URLQueryItem(name: "challenge", value: challenge),
            URLQueryItem(name: "scheme", value: scheme),
            URLQueryItem(name: "next", value: nextPath),
        ]
        if let authProvider, !authProvider.isEmpty {
            items.append(URLQueryItem(name: "auth_provider", value: authProvider))
        }
        components?.queryItems = items
        guard let url = components?.url else { return false }
        return NSWorkspace.shared.open(url)
    }

    public func cancel() {
        pending = nil
    }

    public func handleIncomingURL(_ url: URL) -> Bool {
        guard let code = Self.parseAuthCallbackCode(from: url) else {
            return false
        }
        Task { @MainActor in
            await self.exchange(code: code, manualCode: nil)
        }
        return true
    }

    public func submitManualCode(_ rawCode: String) {
        let digits = rawCode.filter(\.isNumber)
        guard digits.count == 6 else {
            postFailure("Введите 6 цифр кода из браузера.")
            return
        }
        Task { @MainActor in
            await self.exchange(code: nil, manualCode: digits)
        }
    }

    private func exchange(code: String?, manualCode: String?) async {
        guard !isExchanging else { return }
        guard let attempt = pending, Date().timeIntervalSince(attempt.createdAt) < attemptTTLSeconds else {
            pending = nil
            postFailure("Время ожидания входа истекло. Нажмите способ входа ещё раз.")
            return
        }
        isExchanging = true
        defer { isExchanging = false }
        let endpoint = attempt.baseURL.appendingPathComponent("desktop/auth/exchange")
        var request = URLRequest(url: endpoint)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        var body: [String: String] = ["code_verifier": attempt.codeVerifier]
        if let code { body["code"] = code }
        if let manualCode { body["manual_code"] = manualCode }
        request.httpBody = try? JSONSerialization.data(withJSONObject: body)

        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                  json["ok"] as? Bool == true,
                  let sessionToken = json["session_token"] as? String,
                  let cookieName = json["cookie_name"] as? String else {
                postFailure("Код не подошёл или истёк. Запросите вход в браузере ещё раз.")
                return
            }
            let cookieSecure = (json["cookie_secure"] as? Bool) ?? (attempt.baseURL.scheme?.lowercased() == "https")
            let nextPath = (json["next_path"] as? String) ?? "/desktop/meetings"
            let expiresTimestamp = (json["expires_at"] as? Double) ?? (Date().timeIntervalSince1970 + 86_400)

            var props: [HTTPCookiePropertyKey: Any] = [
                .name: cookieName,
                .value: sessionToken,
                .path: "/",
                .domain: attempt.baseURL.host ?? "rec.2brain.pro",
                .expires: Date(timeIntervalSince1970: expiresTimestamp),
                HTTPCookiePropertyKey("HttpOnly"): "TRUE",
                .sameSitePolicy: HTTPCookieStringPolicy.sameSiteLax,
            ]
            if cookieSecure {
                props[.secure] = "TRUE"
            }
            guard let cookie = HTTPCookie(properties: props) else {
                postFailure("Не удалось сохранить сессию входа.")
                return
            }
            pending = nil
            HTTPCookieStorage.shared.setCookie(cookie)
            let store = WKWebsiteDataStore.default().httpCookieStore
            await store.setCookie(cookie)
            NotificationCenter.default.post(name: .twoBrainRecDesktopAuthSessionDidChange, object: nil)
            NotificationCenter.default.post(
                name: .grafDesktopBrowserAuthDidComplete,
                object: nil,
                userInfo: ["nextPath": nextPath]
            )
        } catch {
            postFailure("Не удалось связаться с сервером GRAF. Проверьте подключение и попробуйте снова.")
        }
    }

    private func postFailure(_ message: String) {
        NotificationCenter.default.post(
            name: .grafDesktopBrowserAuthDidFail,
            object: nil,
            userInfo: ["message": message]
        )
    }
}
