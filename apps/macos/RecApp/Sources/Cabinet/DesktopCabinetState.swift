import Foundation
import TwoBrainRecShared

public enum DesktopCabinetState: String, CaseIterable, Equatable, Sendable {
    case notConfigured
    case loading
    case ready
    case offline
    case timeout
    /// Сервер ответил ошибкой 5xx: интернет у человека работает.
    case serverUnavailable
    case expiredSession
    case workspaceReselectionRequired
    case accessDenied
    case notFound
    case malformedResponse
    case blockedRoute

    private static var localRecordingBoundary: String { GrafL10n.tr("cabinet.localRecordingBoundary") }

    public var userMessage: String {
        let boundary = Self.localRecordingBoundary
        switch self {
        case .notConfigured:
            return GrafL10n.format("cabinet.state.notConfigured", ["boundary": boundary])
        case .loading:
            return GrafL10n.tr("cabinet.state.loading")
        case .ready:
            return GrafL10n.tr("cabinet.state.ready")
        case .offline:
            return GrafL10n.format("cabinet.state.offline", ["boundary": boundary])
        case .timeout:
            return GrafL10n.format("cabinet.state.timeout", ["boundary": boundary])
        case .serverUnavailable:
            return GrafL10n.format("cabinet.state.serverUnavailable", ["boundary": boundary])
        case .expiredSession:
            return GrafL10n.format("cabinet.state.expiredSession", ["boundary": boundary])
        case .workspaceReselectionRequired:
            return GrafL10n.format("cabinet.state.workspaceReselect", ["boundary": boundary])
        case .accessDenied:
            return GrafL10n.format("cabinet.state.accessDenied", ["boundary": boundary])
        case .notFound:
            return GrafL10n.format("cabinet.state.notFound", ["boundary": boundary])
        case .malformedResponse:
            return GrafL10n.format("cabinet.state.malformedResponse", ["boundary": boundary])
        case .blockedRoute:
            return GrafL10n.format("cabinet.state.blockedRoute", ["boundary": boundary])
        }
    }

    public var unavailableTitle: String {
        switch self {
        case .expiredSession:
            return GrafL10n.tr("cabinet.title.expiredSession")
        case .workspaceReselectionRequired:
            return GrafL10n.tr("cabinet.title.workspaceReselect")
        case .accessDenied:
            return GrafL10n.tr("cabinet.title.accessDenied")
        case .notFound:
            return GrafL10n.tr("cabinet.title.notFound")
        case .offline, .timeout:
            return GrafL10n.tr("cabinet.title.offlineOrTimeout")
        case .serverUnavailable:
            return GrafL10n.tr("cabinet.title.serverUnavailable")
        case .notConfigured:
            return GrafL10n.tr("cabinet.title.notConfigured")
        case .blockedRoute:
            return GrafL10n.tr("cabinet.title.blockedRoute")
        case .malformedResponse:
            return GrafL10n.tr("cabinet.title.malformedResponse")
        case .loading, .ready:
            return GrafL10n.tr("cabinet.title.meetings")
        }
    }

    public var unavailableSystemImage: String {
        switch self {
        case .expiredSession:
            return "person.crop.circle.badge.exclamationmark"
        case .workspaceReselectionRequired:
            return "person.crop.circle.badge.xmark"
        case .accessDenied:
            return "lock.trianglebadge.exclamationmark"
        case .notFound:
            return "questionmark.folder"
        case .offline, .timeout, .notConfigured:
            return "wifi.slash"
        case .serverUnavailable:
            return "exclamationmark.icloud"
        case .blockedRoute:
            return "hand.raised"
        case .malformedResponse:
            return "exclamationmark.triangle"
        case .loading, .ready:
            return "rectangle.stack.fill"
        }
    }

    public var recoveryActionTitle: String? {
        switch self {
        case .expiredSession:
            return GrafL10n.tr("cabinet.action.signIn")
        case .workspaceReselectionRequired:
            return GrafL10n.tr("cabinet.action.signInAndSelect")
        case .offline, .timeout, .serverUnavailable, .malformedResponse:
            return GrafL10n.tr("common.retry")
        case .accessDenied, .notFound, .blockedRoute:
            return GrafL10n.tr("cabinet.action.backToMeetings")
        default:
            return nil
        }
    }

    public var recoverySystemImage: String {
        switch self {
        case .expiredSession:
            return "person.crop.circle"
        case .workspaceReselectionRequired:
            return "person.crop.circle"
        case .offline, .timeout, .serverUnavailable, .malformedResponse:
            return "arrow.clockwise"
        case .accessDenied, .notFound, .blockedRoute:
            return "arrow.left"
        default:
            return "arrow.right"
        }
    }

    public var shouldShowEmbeddedSurface: Bool {
        switch self {
        case .loading, .ready:
            return true
        case .notConfigured, .offline, .timeout, .serverUnavailable, .expiredSession, .workspaceReselectionRequired, .accessDenied, .notFound, .malformedResponse, .blockedRoute:
            return false
        }
    }

    public static func state(forHTTPStatus statusCode: Int) -> DesktopCabinetState? {
        switch statusCode {
        case 200..<400:
            return nil
        case 401:
            return .expiredSession
        case 403:
            return .accessDenied
        case 404:
            return .notFound
        case 408, 504:
            return .timeout
        case 500..<600:
            return .serverUnavailable
        default:
            return .malformedResponse
        }
    }

    public static func state(forHTTPResponse response: HTTPURLResponse) -> DesktopCabinetState? {
        if response.value(forHTTPHeaderField: "X-GRAF-Cabinet-Recovery") == "reselect-space" {
            return .workspaceReselectionRequired
        }
        return state(forHTTPStatus: response.statusCode)
    }

    public static func state(forNavigationError error: Error, currentState: DesktopCabinetState) -> DesktopCabinetState {
        let nsError = error as NSError
        if isExpectedNavigationCancellation(nsError) {
            return currentState
        }
        if nsError.domain == NSURLErrorDomain {
            switch nsError.code {
            case NSURLErrorTimedOut:
                return .timeout
            default:
                return .offline
            }
        }
        return .offline
    }

    private static func isExpectedNavigationCancellation(_ error: NSError) -> Bool {
        if error.domain == NSURLErrorDomain, error.code == NSURLErrorCancelled {
            return true
        }
        // WKError.frameLoadInterruptedByPolicyChange uses code 102 after app-driven cancels.
        if error.domain == "WebKitErrorDomain", error.code == 102 {
            return true
        }
        return false
    }
}

public enum DesktopCabinetAccessibilityIdentifier {
    public static let captureRegion = "desktop-native-capture-region"
    public static let uploadTruthRegion = "desktop-native-upload-truth-region"
    public static let workspace = "desktop-cabinet-workspace"
    public static let embeddedSurface = "desktop-cabinet-embedded-surface"
    public static let unavailableState = "desktop-cabinet-unavailable-state"
    public static let nativeShellRegion = "desktop-native-shell-region"
    public static let navigationBack = "desktop-cabinet-navigation-back"
    public static let navigationForward = "desktop-cabinet-navigation-forward"
    public static let navigationReload = "desktop-cabinet-navigation-reload"
    public static let navigationHome = "desktop-cabinet-navigation-home"
}

public enum DesktopCabinetRecoveryTarget: Equatable, Sendable {
    case embedded(URL)
    case external(URL)
}

public enum DesktopCabinetWorkspace {
    public static func defaultRoute(configuration: DesktopCabinetConfiguration) -> URL {
        configuration.meetingsURL()
    }

    public static func loginRoute(configuration: DesktopCabinetConfiguration, next: String = "/desktop/meetings") -> URL {
        var components = URLComponents(url: configuration.baseURL.appending(path: "login"), resolvingAgainstBaseURL: false)
        var queryItems = [URLQueryItem(name: "next", value: next)]
        if let workspaceId = configuration.workspaceId {
            queryItems.append(URLQueryItem(name: "workspace_id", value: workspaceId))
        }
        components?.queryItems = queryItems
        return components?.url ?? configuration.baseURL.appending(path: "login")
    }

    /// Маршрут входа вместе с метками кампании (FR-022).
    ///
    /// Один путь на все входы в кабинет, чтобы метки кампании не терялись.
    public static func signInRoute(
        configuration: DesktopCabinetConfiguration,
        handoff: ProductAttributionHandoff?,
        next: String = "/desktop/meetings"
    ) -> URL {
        let route = loginRoute(configuration: configuration, next: next)
        guard let handoff else { return route }
        return handoff.applyingSignInQueryItems(to: route)
    }

    public static func detailRoute(meetingId: String, configuration: DesktopCabinetConfiguration) -> URL {
        configuration.meetingDetailURL(meetingId: meetingId)
    }

    public static func recoveryTarget(
        for state: DesktopCabinetState,
        configuration: DesktopCabinetConfiguration
    ) -> DesktopCabinetRecoveryTarget? {
        recoveryTarget(
            for: state,
            currentRoute: nil,
            initialRoute: nil,
            configuration: configuration
        )
    }

    /// Returns a safe document route for a recovery action. A failed resource
    /// request must not replace the last useful meeting page with an API URL.
    public static func recoveryTarget(
        for state: DesktopCabinetState,
        currentRoute: URL?,
        initialRoute: URL?,
        configuration: DesktopCabinetConfiguration
    ) -> DesktopCabinetRecoveryTarget? {
        if shouldUseLocalLoginRecovery(for: state, configuration: configuration) {
            let next = retryableDocumentRoute(currentRoute: currentRoute, initialRoute: initialRoute, configuration: configuration)
            return .embedded(sharedLoginContinuation(next) ?? loginRoute(configuration: configuration, next: firstPartyPath(next)))
        }
        switch state {
        case .expiredSession, .workspaceReselectionRequired:
            let nextRoute = retryableDocumentRoute(
                currentRoute: currentRoute,
                initialRoute: initialRoute,
                configuration: configuration
            )
            return .embedded(sharedLoginContinuation(nextRoute) ?? loginRoute(configuration: configuration, next: firstPartyPath(nextRoute)))
        case .offline, .timeout, .serverUnavailable, .malformedResponse, .blockedRoute:
            return .embedded(
                retryableDocumentRoute(
                    currentRoute: currentRoute,
                    initialRoute: initialRoute,
                    configuration: configuration
                )
            )
        case .accessDenied, .notFound:
            return .embedded(configuration.meetingsURL())
        default:
            return nil
        }
    }

    private static func sharedLoginContinuation(_ url: URL) -> URL? {
        guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.path.hasPrefix("/api/v1/cabinet/public-shares/"),
              SharedMeetingHandoff.safeToken(String(parts.path.dropFirst("/api/v1/cabinet/public-shares/".count)))
        else { return nil }
        let fragment = parts.fragment ?? "outcomes"
        parts.path += "/continue"
        parts.fragment = nil
        parts.queryItems?.append(URLQueryItem(name: "action", value: "sign-in"))
        parts.queryItems?.append(URLQueryItem(name: "tab", value: fragment.hasPrefix("recording") ? "recording" : "outcomes"))
        let prefix = "recording?position_ms="
        if fragment.hasPrefix(prefix) {
            parts.queryItems?.append(URLQueryItem(name: "position_ms", value: String(fragment.dropFirst(prefix.count))))
        }
        return parts.url
    }

    private static func firstPartyPath(_ url: URL) -> String {
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return url.path }
        return parts.percentEncodedPath + (parts.percentEncodedQuery.map { "?" + $0 } ?? "") + (parts.percentEncodedFragment.map { "#" + $0 } ?? "")
    }

    public static func shouldUseLocalLoginRecovery(
        for state: DesktopCabinetState,
        configuration: DesktopCabinetConfiguration
    ) -> Bool {
        configuration.isLocalDevelopment &&
            [.offline, .timeout, .serverUnavailable, .expiredSession, .malformedResponse].contains(state)
    }

    private static func retryableDocumentRoute(
        currentRoute: URL?,
        initialRoute: URL?,
        configuration: DesktopCabinetConfiguration
    ) -> URL {
        let policy = DesktopCabinetRoutePolicy(baseURL: configuration.baseURL)
        for route in [currentRoute, initialRoute].compactMap({ $0 }) {
            let decision = policy.decision(for: route)
            if decision.decision == .allow,
               [.meetingList, .meetingDetail, .meetingDeletionReport, .settings, .calendarSettings,
                .meetingDetectionSettings, .billing].contains(decision.route.kind) {
                return route
            }
        }
        return configuration.meetingsURL()
    }

    public static func calendarSettingsRecoveryTarget(
        for state: DesktopCabinetState,
        configuration: DesktopCabinetConfiguration
    ) -> DesktopCabinetRecoveryTarget? {
        switch state {
        case .expiredSession:
            return .embedded(loginRoute(configuration: configuration, next: "/desktop/settings/integrations/calendar"))
        case .offline, .timeout, .serverUnavailable, .malformedResponse:
            return .embedded(configuration.calendarSettingsURL())
        default:
            return recoveryTarget(for: state, configuration: configuration)
        }
    }

    /// Нативная подпись «Загружаем встречи…» нужна только при первом открытии кабинета.
    /// Дальше переходы между страницами не закрываются заставкой.
    public static func showsLoadingPlaceholder(
        state: DesktopCabinetState,
        hasFinishedFirstLoad: Bool
    ) -> Bool {
        state == .loading && !hasFinishedFirstLoad
    }

    public static func shouldShowEmbeddedSurface(
        for state: DesktopCabinetState,
        currentRoute: URL?,
        initialRoute: URL?,
        configuration: DesktopCabinetConfiguration?
    ) -> Bool {
        if state.shouldShowEmbeddedSurface {
            return true
        }
        guard [.expiredSession, .workspaceReselectionRequired].contains(state), let configuration else {
            return false
        }
        guard let route = currentRoute ?? initialRoute else {
            return false
        }
        let decision = DesktopCabinetRoutePolicy(baseURL: configuration.baseURL).decision(
            for: route,
            allowExternalAuthProvider: true
        )
        return decision.decision == .allow && [
            .authLogin,
            .authSignup,
            .authProvider,
            .authCallback
        ].contains(decision.route.kind)
    }
}

public enum DesktopCabinetLayoutSection: String, Equatable, Sendable {
    case capture
    case meetings
    case localAudioReadiness
}

public enum DesktopCabinetLayoutPolicy {
    public static let defaultSectionOrder: [DesktopCabinetLayoutSection] = [
        .meetings,
        .capture,
        .localAudioReadiness
    ]
}
