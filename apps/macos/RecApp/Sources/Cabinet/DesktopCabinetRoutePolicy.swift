import Foundation
import TwoBrainRecShared

public enum DesktopCabinetRouteKind: String, Equatable, Sendable {
    case meetingList
    case meetingDetail
    case meetingShare
    case meetingDeletionReport
    case artifactDownload
    case settings
    case calendarSettings
    case meetingDetectionSettings
    case billing
    case admin
    case authLogin
    case authSignup
    case authProvider
    case authCallback
    case unsupported
    case external
    case forbiddenAction
}

public struct DesktopCabinetRoute: Equatable, Sendable {
    public let path: String
    public let meetingId: String?
    public let kind: DesktopCabinetRouteKind

    public init(path: String, meetingId: String? = nil, kind: DesktopCabinetRouteKind) {
        self.path = path
        self.meetingId = meetingId
        self.kind = kind
    }
}

public enum DesktopCabinetRouteAction: String, Equatable, Sendable {
    case allow
    case blockWithMessage
    case openExternally
}

public enum DesktopCabinetRouteDecisionReason: String, Equatable, Sendable {
    case allowedMeetingList = "allowed_meeting_list"
    case allowedMeetingDetail = "allowed_meeting_detail"
    case allowedMeetingShare = "allowed_meeting_share"
    case allowedMeetingDeletionReport = "allowed_meeting_deletion_report"
    case allowedArtifactDownload = "allowed_artifact_download"
    case allowedSettings = "allowed_settings"
    case allowedCalendarSettings = "allowed_calendar_settings"
    case allowedMeetingDetectionSettings = "allowed_meeting_detection_settings"
    case allowedBilling = "allowed_billing"
    case allowedAuthLogin = "allowed_auth_login"
    case allowedAuthSignup = "allowed_auth_signup"
    case allowedAuthProvider = "allowed_auth_provider"
    case allowedAuthCallback = "allowed_auth_callback"
    case blockedFutureGovernance = "blocked_future_governance"
    case blockedNativeCaptureControl = "blocked_native_capture_control"
    case blockedLocalFileOrDiagnostic = "blocked_local_file_or_diagnostic"
    case blockedReviewUnavailable = "blocked_review_unavailable"
    case blockedUnknownRoute = "blocked_unknown_route"
    case openExternalSafeLink = "open_external_safe_link"
    case openBrowserOwnedAccount = "open_browser_owned_account"
    case openBrowserOwnedAdmin = "open_browser_owned_admin"
    case invalidURL = "invalid_url"
}

public struct DesktopCabinetRouteDecision: Equatable, Sendable {
    public let route: DesktopCabinetRoute
    public let decision: DesktopCabinetRouteAction
    public let reason: DesktopCabinetRouteDecisionReason
    public let userMessage: String

    public init(
        route: DesktopCabinetRoute,
        decision: DesktopCabinetRouteAction,
        reason: DesktopCabinetRouteDecisionReason,
        userMessage: String
    ) {
        self.route = route
        self.decision = decision
        self.reason = reason
        self.userMessage = userMessage
    }
}

public struct DesktopCabinetRoutePolicy: Equatable, Sendable {
    private let baseURL: URL

    public init(baseURL: URL) {
        self.baseURL = DesktopCabinetConfiguration(baseURL: baseURL).baseURL
    }

    /// The normalized cabinet origin every route decision is measured against.
    public var cabinetBaseURL: URL { baseURL }

    /// Same-origin check reused by payment-chain tracking so that "back inside
    /// the cabinet" means exactly what the route policy means by it.
    public func sharesSessionOrigin(with url: URL) -> Bool {
        sameOrigin(url)
    }

    public func decision(
        for url: URL,
        allowExternalAuthProvider: Bool = false,
        allowExternalPaymentProvider: Bool = false,
        allowExternalPaymentProviderHandoff: Bool = false
    ) -> DesktopCabinetRouteDecision {
        guard let scheme = url.scheme?.lowercased() else {
            return block(path: url.path, kind: .unsupported, reason: .invalidURL, message: "This meeting route cannot be opened.")
        }
        if scheme == "mailto" {
            guard sanitizedSupportMailtoURL(for: url) != nil else {
                return block(path: url.path, kind: .external, reason: .invalidURL, message: "This support link cannot be opened.")
            }
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: url.path, kind: .external),
                decision: .openExternally,
                reason: .openExternalSafeLink,
                userMessage: "Support email"
            )
        }
        guard (scheme == "http" || scheme == "https"), url.user == nil, url.password == nil else {
            return block(path: url.path, kind: .unsupported, reason: .invalidURL, message: "This meeting route cannot be opened.")
        }
        guard sameOrigin(url) else {
            if allowExternalAuthProvider && scheme == "https" {
                return DesktopCabinetRouteDecision(
                    route: DesktopCabinetRoute(path: normalizedPath(url.path), kind: .authProvider),
                    decision: .allow,
                    reason: .allowedAuthProvider,
                    userMessage: "Auth provider"
                )
            }
            return externalDecision(
                for: url,
                allowExternalPaymentProvider: allowExternalPaymentProvider,
                allowExternalPaymentProviderHandoff: allowExternalPaymentProviderHandoff
            )
        }

        let path = normalizedPath(url.path)
        let components = path.split(separator: "/").map(String.init)
        if let route = publicSharedRoute(for: url) {
            return DesktopCabinetRouteDecision(route: route, decision: .allow,
                reason: route.kind == .artifactDownload ? .allowedArtifactDownload : .allowedMeetingDetail,
                userMessage: GrafL10n.tr("route.sharedMeeting"))
        }
        if let sharedRoute = sharedRoute(for: url, components: components) {
            return DesktopCabinetRouteDecision(
                route: sharedRoute,
                decision: .allow,
                reason: sharedRoute.kind == .meetingDetail ? .allowedMeetingDetail : .allowedArtifactDownload,
                userMessage: GrafL10n.tr("route.sharedMeeting")
            )
        }
        if isLoginRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .authLogin),
                decision: .allow,
                reason: .allowedAuthLogin,
                userMessage: "Login"
            )
        }
        if components == ["locale"] {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .authLogin),
                decision: .allow,
                reason: .allowedAuthLogin,
                userMessage: "Language"
            )
        }
        if isSignupRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .authSignup),
                decision: .allow,
                reason: .allowedAuthSignup,
                userMessage: "Sign up"
            )
        }
        if isAuthCallbackRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .authCallback),
                decision: .allow,
                reason: .allowedAuthCallback,
                userMessage: "Auth callback"
            )
        }
        if components == ["desktop", "notifications"] || components == ["notifications"] ||
           components == ["api", "v1", "notifications", "read-all"] ||
           (components.count == 5 && Array(components.prefix(3)) == ["api", "v1", "notifications"] && UUID(uuidString: components[3]) != nil && components[4] == "read") {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .meetingList),
                decision: .allow, reason: .allowedMeetingList, userMessage: GrafL10n.tr("route.notifications")
            )
        }
        if components == ["desktop", "deletions"] {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .meetingDeletionReport), decision: .allow,
                reason: .allowedMeetingDeletionReport, userMessage: GrafL10n.tr("route.deletions")
            )
        }
        if components == ["desktop", "onboarding", "state"]
            || components == ["onboarding", "state"]
            || components == ["onboarding", "demo-audio.wav"] {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .meetingList),
                decision: .allow,
                reason: .allowedMeetingList,
                userMessage: GrafL10n.tr("route.onboarding")
            )
        }
        if components == ["desktop", "meetings", "demo"] || components == ["meetings", "demo"] {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, meetingId: "demo", kind: .meetingDetail),
                decision: .allow,
                reason: .allowedMeetingDetail,
                userMessage: GrafL10n.tr("route.demoMeeting")
            )
        }
        if components == ["desktop", "meetings"] {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .meetingList),
                decision: .allow,
                reason: .allowedMeetingList,
                userMessage: "Meeting list"
            )
        }
        if components == ["desktop", "shared-with-me"] {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .meetingList),
                decision: .allow,
                reason: .allowedMeetingList,
                userMessage: "Shared meeting list"
            )
        }
        if components.count == 3 || (components.count == 4 && components[3] == "deletion-requests"),
           components[0] == "desktop",
           components[1] == "meetings",
           isSafePathComponent(components[2]) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, meetingId: components[2], kind: .meetingDetail),
                decision: .allow,
                reason: .allowedMeetingDetail,
                userMessage: "Meeting detail"
            )
        }
        if components.count == 4,
           components[0] == "desktop",
           components[1] == "meetings",
           isSafePathComponent(components[2]),
           components[3] == "share" {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, meetingId: components[2], kind: .meetingShare),
                decision: .allow,
                reason: .allowedMeetingShare,
                userMessage: "Meeting sharing"
            )
        }
        if components.count == 5,
           components[0] == "desktop",
           components[1] == "meetings",
           isSafePathComponent(components[2]),
           components[3] == "calendar-context",
           ["choose", "continue-without", "clear"].contains(components[4]) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(
                    path: path,
                    meetingId: components[2],
                    kind: .meetingDetail
                ),
                decision: .allow,
                reason: .allowedMeetingDetail,
                userMessage: "Meeting calendar context"
            )
        }
        if components.count == 4,
           components[0] == "desktop",
           components[1] == "meetings",
           isSafePathComponent(components[2]),
           components[3] == "deletion-report" {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, meetingId: components[2], kind: .meetingDeletionReport),
                decision: .allow,
                reason: .allowedMeetingDeletionReport,
                userMessage: "Meeting deletion report"
            )
        }
        if isArtifactDownloadRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(
                    path: path,
                    meetingId: components[4],
                    kind: .artifactDownload
                ),
                decision: .allow,
                reason: .allowedArtifactDownload,
                userMessage: "Download meeting artifact"
            )
        }
        if isCalendarSettingsRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .calendarSettings),
                decision: .allow,
                reason: .allowedCalendarSettings,
                userMessage: "Calendar settings"
            )
        }
        if isMeetingDetectionSettingsRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .meetingDetectionSettings),
                decision: .allow,
                reason: .allowedMeetingDetectionSettings,
                userMessage: "Meeting detection settings"
            )
        }
        if isProviderLinkStartRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .authProvider),
                decision: .allow,
                reason: .allowedAuthProvider,
                userMessage: "Auth provider"
            )
        }
        if isSettingsRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .settings),
                decision: .allow,
                reason: .allowedSettings,
                userMessage: "Settings"
            )
        }
        if isAdminRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .admin),
                decision: .openExternally,
                reason: .openBrowserOwnedAdmin,
                userMessage: "Open workspace admin in your browser."
            )
        }
        if isBillingRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .billing),
                decision: .allow,
                reason: .allowedBilling,
                userMessage: GrafL10n.tr("route.billing")
            )
        }
        if scheme == "https",
           let encodedPath = URLComponents(url: url, resolvingAgainstBaseURL: false)?.percentEncodedPath,
           ["/offer", "/terms", "/privacy", "/help/mcp"].contains(encodedPath) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .external),
                decision: .openExternally,
                reason: .openExternalSafeLink,
                userMessage: GrafL10n.tr("route.openDocumentInBrowser")
            )
        }
        if isBrowserOwnedAccountRoute(components) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: path, kind: .external),
                decision: .openExternally,
                reason: .openBrowserOwnedAccount,
                userMessage: GrafL10n.tr("route.openAccountInBrowser")
            )
        }
        if isFutureGovernanceRoute(components) {
            return block(path: path, kind: .unsupported, reason: .blockedFutureGovernance, message: "This action opens in a future browser-owned release.")
        }
        if isNativeCaptureControlRoute(components) {
            return block(path: path, kind: .forbiddenAction, reason: .blockedNativeCaptureControl, message: "This local control stays in the app shell.")
        }
        if isLocalFileOrDiagnosticRoute(components) {
            return block(path: path, kind: .forbiddenAction, reason: .blockedLocalFileOrDiagnostic, message: "This local diagnostic stays in the app shell.")
        }
        return block(path: path, kind: .unsupported, reason: .blockedUnknownRoute, message: "This meeting route is not available in the desktop workspace.")
    }

    /// Return only the browser-owned origin/path. Query and fragment values
    /// may contain payment, provider, promo or referral data and never cross
    /// the desktop-to-browser boundary.
    public func sanitizedExternalURL(for url: URL) -> URL? {
        if url.scheme?.lowercased() == "mailto" {
            return sanitizedSupportMailtoURL(for: url)
        }
        let routeDecision = decision(for: url)
        guard routeDecision.decision == .openExternally,
              let scheme = url.scheme?.lowercased(),
              let host = url.host?.lowercased()
        else { return nil }
        var components = URLComponents()
        components.scheme = scheme
        components.host = host
        components.port = url.port
        components.path = routeDecision.route.path
        return components.url
    }

    private func sanitizedSupportMailtoURL(for url: URL) -> URL? {
        guard var components = URLComponents(url: url, resolvingAgainstBaseURL: false),
              components.scheme?.lowercased() == "mailto",
              components.host == nil,
              components.user == nil,
              components.password == nil,
              components.port == nil,
              components.fragment == nil
        else { return nil }

        let address = components.path.removingPercentEncoding ?? components.path
        let addressParts = address.split(separator: "@", omittingEmptySubsequences: false)
        guard address.count <= 254,
              addressParts.count == 2,
              addressParts.allSatisfy({ !$0.isEmpty }),
              !address.contains(where: { $0.isWhitespace || $0.isNewline }),
              !address.contains(","),
              !address.contains(";")
        else { return nil }

        let queryItems = components.queryItems ?? []
        guard queryItems.count <= 1,
              queryItems.allSatisfy({ $0.name == "subject" }),
              queryItems.allSatisfy({ item in
                  guard let value = item.value else { return false }
                  return value.count <= 160 && !value.contains(where: { $0.isNewline })
              })
        else { return nil }

        components.scheme = "mailto"
        components.path = address
        components.queryItems = queryItems.isEmpty ? nil : queryItems
        return components.url
    }

    public func reviewDecision(
        for url: URL,
        reviewAvailableMeetingIds: Set<String>
    ) -> DesktopCabinetRouteDecision {
        let decision = decision(for: url)
        guard decision.decision == .allow,
              [.meetingDetail, .meetingShare].contains(decision.route.kind),
              let meetingId = decision.route.meetingId
        else {
            return decision
        }
        guard reviewAvailableMeetingIds.contains(meetingId) else {
            return DesktopCabinetRouteDecision(
                route: decision.route,
                decision: .blockWithMessage,
                reason: .blockedReviewUnavailable,
                userMessage: "This meeting review is not available yet."
            )
        }
        return decision
    }

    public func allowsNativeSettings(from source: URL?, sourceIsMainFrame: Bool,
                                     targetIsMainFrame: Bool, sessionReady: Bool) -> Bool {
        guard sessionReady, sourceIsMainFrame, targetIsMainFrame, let source else { return false }
        let result = decision(for: source)
        return result.decision == .allow && [.meetingList, .meetingDetail, .meetingShare,
            .meetingDeletionReport, .settings, .calendarSettings, .billing].contains(result.route.kind)
    }

    private func sameOrigin(_ url: URL) -> Bool {
        url.scheme?.lowercased() == baseURL.scheme?.lowercased() &&
            url.host?.lowercased() == baseURL.host?.lowercased() &&
            (url.port ?? defaultPort(for: url.scheme)) == (baseURL.port ?? defaultPort(for: baseURL.scheme))
    }

    private func externalDecision(
        for url: URL,
        allowExternalPaymentProvider: Bool,
        allowExternalPaymentProviderHandoff: Bool
    ) -> DesktopCabinetRouteDecision {
        guard url.scheme?.lowercased() == "https" else {
            return block(path: normalizedPath(url.path), kind: .external, reason: .blockedUnknownRoute, message: "External links must use HTTPS.")
        }
        let host = url.host?.lowercased() ?? ""
        if allowExternalPaymentProvider {
            // A live confirmation chain may leave the provider for the
            // cardholder's bank. This broad allowance is valid only after the
            // provider handoff has already been accepted, never merely because
            // the current document is a cabinet billing page.
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: normalizedPath(url.path), kind: .external),
                decision: .allow,
                reason: .openExternalSafeLink,
                userMessage: GrafL10n.tr("route.paymentPage")
            )
        }
        if allowExternalPaymentProviderHandoff,
           DesktopCabinetPaymentNavigation.allowedProviderHosts.contains(host) {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: normalizedPath(url.path), kind: .external),
                decision: .allow,
                reason: .openExternalSafeLink,
                userMessage: GrafL10n.tr("route.paymentPage")
            )
        }
        if host == "docs.2brain.dev" || host == "help.2brain.dev" {
            return DesktopCabinetRouteDecision(
                route: DesktopCabinetRoute(path: normalizedPath(url.path), kind: .external),
                decision: .openExternally,
                reason: .openExternalSafeLink,
                userMessage: "Open help in your browser."
            )
        }
        return block(path: normalizedPath(url.path), kind: .external, reason: .blockedUnknownRoute, message: "External links are not embedded in the desktop workspace.")
    }

    private func block(
        path: String,
        kind: DesktopCabinetRouteKind,
        reason: DesktopCabinetRouteDecisionReason,
        message: String
    ) -> DesktopCabinetRouteDecision {
        DesktopCabinetRouteDecision(
            route: DesktopCabinetRoute(path: path, kind: kind),
            decision: .blockWithMessage,
            reason: reason,
            userMessage: message
        )
    }

    private func normalizedPath(_ path: String) -> String {
        if path.isEmpty { return "/" }
        return path.hasPrefix("/") ? path : "/\(path)"
    }

    private func isSafePathComponent(_ value: String) -> Bool {
        value != "." && value != ".." &&
            value.range(of: #"^[A-Za-z0-9_.-]+$"#, options: .regularExpression) != nil
    }

    private func isLoginRoute(_ components: [String]) -> Bool {
        components.first == "login" || components == ["logout"]
    }

    private func isSignupRoute(_ components: [String]) -> Bool {
        components.first == "sign-up"
    }

    private func isAuthCallbackRoute(_ components: [String]) -> Bool {
        components.count == 5 &&
            components[0] == "api" &&
            components[1] == "v1" &&
            components[2] == "auth" &&
            components[3] == "callback" &&
            isSafePathComponent(components[4])
    }

    private func isCalendarSettingsRoute(_ components: [String]) -> Bool {
        guard components.count >= 4,
              components[0] == "desktop",
              components[1] == "settings",
              components[2] == "integrations",
              components[3] == "calendar"
        else {
            return false
        }
        if components.count == 4 {
            return true
        }
        if components == ["desktop", "settings", "integrations", "calendar", "provider-result"] {
            return true
        }
        if components == ["desktop", "settings", "integrations", "calendar", "preferences"] {
            return true
        }
        if components.count == 7,
           components[4] == "providers",
           isSafePathComponent(components[5]),
           components[6] == "connect" {
            return true
        }
        if components.count == 7,
           components[4] == "sources",
           isSafePathComponent(components[5]),
           ["calendars", "sync", "disconnect"].contains(components[6]) {
            return true
        }
        return false
    }

    private func isMeetingDetectionSettingsRoute(_ components: [String]) -> Bool {
        components == ["desktop", "settings", "meeting-detection"]
    }

    private func isProviderLinkStartRoute(_ components: [String]) -> Bool {
        components.count == 5 &&
            components[0] == "desktop" &&
            components[1] == "settings" &&
            components[2] == "provider-links" &&
            isSafePathComponent(components[3]) &&
            components[4] == "start"
    }

    private func isSettingsRoute(_ components: [String]) -> Bool {
        if components == ["desktop", "referrals"] || components == ["desktop", "referrals", "issue"] ||
            components == ["referrals"] || components == ["referrals", "issue"] ||
            components == ["account", "referrals"] {
            return true
        }
        if components.count >= 2,
           components[0] == "desktop",
           components[1] == "account" {
            let tail = Array(components.dropFirst(2))
            if tail.isEmpty || (tail.count == 1 && ["profile", "security", "notifications", "fair-use"].contains(tail[0])) {
                return true
            }
            return tail.count == 3 &&
                tail[0] == "fair-use" &&
                isSafePathComponent(tail[1]) &&
                tail[2] == "appeal"
        }
        guard components.count >= 2,
              components[0] == "desktop",
              components[1] == "settings"
        else {
            return false
        }

        let tail = Array(components.dropFirst(2))
        if tail.isEmpty || (tail.count == 1 && ["recording", "summaries", "workspace", "account", "notifications", "agents"].contains(tail[0])) {
            return true
        }
        if tail.count == 3, tail[0] == "agents", tail[2] == "revoke" {
            return isSafePathComponent(tail[1])
        }
        if tail.count == 2,
           tail[0] == "account",
           ["profile", "security", "notifications", "preferences", "close"].contains(tail[1]) {
            return true
        }
        if tail == ["account", "close", "cancel"] { return true }
        if tail.count == 4,
           tail[0] == "account",
           tail[1] == "devices",
           tail[3] == "revoke" {
            return isSafePathComponent(tail[2])
        }
        if tail.count == 4,
           tail[0] == "account",
           tail[1] == "sessions",
           tail[3] == "revoke" {
            return isSafePathComponent(tail[2])
        }
        if tail.count == 3,
           tail[0] == "account",
           ["devices", "sessions"].contains(tail[1]),
           tail[2] == "revoke-others" {
            return true
        }
        if tail.count == 2, tail[0] == "provider-links" {
            return isSafePathComponent(tail[1])
        }
        if tail.count == 3, tail[0] == "provider-links" {
            return tail[2] == "confirm" && isSafePathComponent(tail[1])
        }
        if tail.count == 3,
           tail[0] == "account",
           tail[1] == "email-link",
           ["start", "verify"].contains(tail[2]) {
            return true
        }
        if tail.count == 3,
           tail[0] == "account",
           tail[1] == "merge" {
            return isSafePathComponent(tail[2])
        }
        if tail.count == 4,
           tail[0] == "account",
           tail[1] == "merge",
           ["confirm", "cancel"].contains(tail[3]) {
            return isSafePathComponent(tail[2])
        }
        if tail.count == 4,
           tail[0] == "account",
           tail[1] == "providers",
           tail[3] == "unlink" {
            return isSafePathComponent(tail[2])
        }
        if tail.count == 3, tail[0] == "spaces", tail[2] == "activate" {
            return isSafePathComponent(tail[1])
        }
        if tail.count == 3, tail[0] == "join-offers", ["accept", "reject"].contains(tail[2]) {
            return isSafePathComponent(tail[1])
        }
        return false
    }

    private func publicSharedRoute(for url: URL) -> DesktopCabinetRoute? {
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.percentEncodedPath == url.path else { return nil }
        if parts.path == "/shared-meeting/continue", parts.query == nil, parts.fragment == nil {
            return DesktopCabinetRoute(path: parts.path, kind: .meetingDetail)
        }
        let prefix = "/api/v1/cabinet/public-shares/"
        guard parts.path.hasPrefix(prefix),
              let values = SharedMeetingHandoff.values(parts.queryItems, allowed: ["workspace_id", "media_version", "action", "tab", "position_ms"]),
              values["workspace_id"].flatMap(UUID.init(uuidString:)) != nil,
              values["media_version"] == nil || SharedMeetingHandoff.safeVersion(values["media_version"]!),
              SharedMeetingHandoff.safeFragment(parts.fragment) else { return nil }
        let tail = String(parts.path.dropFirst(prefix.count)).split(separator: "/", omittingEmptySubsequences: false)
        guard tail.count <= 2, let token = tail.first, SharedMeetingHandoff.safeToken(String(token)) else { return nil }
        let suffix = tail.count == 2 ? String(tail[1]) : ""
        if suffix.isEmpty && tail.count == 1 {
            guard Set(values.keys).isSubset(of: ["workspace_id", "media_version"]) else { return nil }
            return DesktopCabinetRoute(path: parts.path, kind: .meetingDetail)
        }
        guard parts.fragment == nil else { return nil }
        if suffix == "playback", values["media_version"] != nil,
           Set(values.keys).isSubset(of: ["workspace_id", "media_version"]) {
            return DesktopCabinetRoute(path: parts.path, kind: .artifactDownload)
        }
        if suffix == "continue", values["action"] == nil || ["sign-in", "sign-up"].contains(values["action"]!),
           values["tab"] == nil || ["outcomes", "recording"].contains(values["tab"]!),
           values["position_ms"] == nil || (values["tab"] == "recording" && SharedMeetingHandoff.position(values["position_ms"]!) != nil) {
            return DesktopCabinetRoute(path: parts.path, kind: .meetingDetail)
        }
        return nil
    }

    private func sharedRoute(for url: URL, components: [String]) -> DesktopCabinetRoute? {
        let meetingId: String
        let kind: DesktopCabinetRouteKind
        if components.count == 2, components[0] == "shared-meetings" {
            meetingId = components[1]
            kind = .meetingDetail
        } else if components.count == 7,
                  Array(components.prefix(4)) == ["api", "v1", "cabinet", "shared-meetings"],
                  Array(components.suffix(2)) == ["downloads", "audio"] {
            meetingId = components[4]
            kind = .artifactDownload
        } else {
            return nil
        }
        guard UUID(uuidString: meetingId) != nil,
              let parsed = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parsed.percentEncodedPath == "/" + components.joined(separator: "/"),
              parsed.fragment == nil || (kind == .meetingDetail && SharedMeetingHandoff.safeFragment(parsed.fragment)),
              let values = SharedMeetingHandoff.values(parsed.queryItems, allowed: ["workspace_id", "media_version"]),
              let workspaceId = values["workspace_id"], UUID(uuidString: workspaceId) != nil,
              values["media_version"] == nil || SharedMeetingHandoff.safeVersion(values["media_version"]!)
        else { return nil }
        return DesktopCabinetRoute(path: url.path, meetingId: meetingId, kind: kind)
    }

    private func isArtifactDownloadRoute(_ components: [String]) -> Bool {
        components.count == 7 &&
            components[0] == "api" &&
            components[1] == "v1" &&
            components[2] == "cabinet" &&
            components[3] == "meetings" &&
            isSafePathComponent(components[4]) &&
            components[5] == "downloads" &&
            ["audio", "transcript", "summary"].contains(components[6])
    }

    private func isFutureGovernanceRoute(_ components: [String]) -> Bool {
        hasAnySegment(
            components,
            [
                "admin",
                "billing",
                "delete",
                "deletion",
                "download",
                "export",
                "retention",
                "settings",
                "share"
            ]
        )
    }

    private func isAdminRoute(_ components: [String]) -> Bool {
        components.first?.lowercased() == "admin"
    }

    private func isBillingRoute(_ components: [String]) -> Bool {
        guard components.first == "billing" else { return false }
        if components.count == 1 { return true }
        if components.count == 2 {
            return ["plans", "usage", "subscription", "payment-method", "checkout", "history", "discounts", "storage"].contains(components[1])
        }
        if [
            ["billing", "checkout", "preview"],
            ["billing", "checkout", "start"],
            ["billing", "storage", "preview"],
            ["billing", "storage", "cancel-selection"],
            ["billing", "subscription", "early-preview"],
            ["billing", "purchases", "confirm"],
            ["billing", "discounts", "apply"],
            ["billing", "discounts", "remove"],
            ["billing", "trial", "activate"],
            ["billing", "payment-method", "delete"],
            ["billing", "subscription", "cancel"],
            ["billing", "subscription", "resume"]
        ].contains(components) {
            return true
        }
        if components == ["billing", "checkout", "return"] { return true }
        if components.count == 4 && components[1] == "checkout" && components[2] == "status" {
            return isSafePathComponent(components[3])
        }
        if components.count == 5,
           components[1] == "checkout",
           components[2] == "status",
           isSafePathComponent(components[3]) {
            return ["refresh", "continue"].contains(components[4])
        }
        return components.count == 3 && components[1] == "invoices" && isSafePathComponent(components[2])
    }

    private func isBrowserOwnedAccountRoute(_ components: [String]) -> Bool {
        false
    }

    private func isNativeCaptureControlRoute(_ components: [String]) -> Bool {
        // Keep stale legacy route names denied so an old server link cannot
        // cross the native capture-control trust boundary.
        hasAnySegment(
            components,
            [
                "audio-devices",
                "capture",
                "device",
                "devices",
                "driver",
                "microphone",
                "permission",
                "permissions",
                "record",
                "speaker",
                "stop",
                "system-audio"
            ]
        )
    }

    private func isLocalFileOrDiagnosticRoute(_ components: [String]) -> Bool {
        hasAnySegment(
            components,
            [
                "bundle",
                "diagnostic",
                "diagnostics",
                "file",
                "files",
                "local",
                "picker",
                "purge",
                "upload"
            ]
        )
    }

    private func hasAnySegment(_ components: [String], _ blockedSegments: Set<String>) -> Bool {
        components.contains { blockedSegments.contains($0.lowercased()) }
    }

    private func defaultPort(for scheme: String?) -> Int? {
        switch scheme?.lowercased() {
        case "http":
            return 80
        case "https":
            return 443
        default:
            return nil
        }
    }
}
