import Foundation
import Combine
import SwiftUI
import TwoBrainRecShared

public typealias EmbeddedCabinetNavigationDecisionHandler =
    @MainActor @Sendable (WKNavigationActionPolicy) -> Void
public typealias EmbeddedCabinetNavigationResponseDecisionHandler =
    @MainActor @Sendable (WKNavigationResponsePolicy) -> Void
public typealias EmbeddedCabinetOpenPanelCompletionHandler =
    @MainActor @Sendable ([URL]?) -> Void
public typealias EmbeddedCabinetDownloadCompletionHandler =
    @MainActor @Sendable (URL?) -> Void

public enum EmbeddedCabinetBackNavigationDecision: Equatable, Sendable {
    case history
    case meetingsList
    case unavailable
}

public enum EmbeddedCabinetNavigationPolicy {
    public static func nearestDistinctHistoryItem<Item>(
        currentURL: URL?,
        candidates: [Item],
        url: (Item) -> URL?,
        isAllowed: (URL) -> Bool
    ) -> Item? {
        candidates.first { item in
            guard let candidateURL = url(item), candidateURL != currentURL else { return false }
            return isAllowed(candidateURL)
        }
    }

    public static func backDecision(
        currentURL: URL?,
        backURL: URL?,
        fallbackURL: URL?,
        routePolicy: DesktopCabinetRoutePolicy,
        sessionExpired: Bool = false
    ) -> EmbeddedCabinetBackNavigationDecision {
        let currentKind = currentURL.map { routePolicy.decision(for: $0).route.kind }
        let backKind = backURL.map { routePolicy.decision(for: $0).route.kind }

        if sessionExpired && (
            isProtectedDocumentRoute(backKind)
                || (isMeetingReviewRoute(currentKind) && isMeetingList(fallbackURL, routePolicy: routePolicy))
        ) {
            return .unavailable
        }

        if isMeetingReviewRoute(currentKind) {
            if isSafeDocument(backURL, routePolicy: routePolicy), isMeetingHistoryRoute(backKind) {
                return .history
            }
            if isMeetingList(fallbackURL, routePolicy: routePolicy) {
                return .meetingsList
            }
            return .unavailable
        }

        return isSafeDocument(backURL, routePolicy: routePolicy) ? .history : .unavailable
    }

    public static func isSafeDocument(
        _ url: URL?,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard let url else { return false }
        let decision = routePolicy.decision(for: url)
        return decision.decision == .allow
            && ![.artifactDownload, .authCallback, .authProvider].contains(decision.route.kind)
            && !isTransientAuthDocument(url)
    }

    public static func isSafeHistoryRequest(
        _ request: URLRequest,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard (request.httpMethod ?? "GET").uppercased() == "GET" else { return false }
        return isSafeDocument(request.url, routePolicy: routePolicy)
    }

    fileprivate static func isTransientAuthDocument(_ url: URL) -> Bool {
        let components = url.path.split(separator: "/")
        return components == ["logout"]
            || (components.count > 1 && ["login", "sign-up"].contains(components.first))
    }

    public static func isEmailLinkFormDocument(_ url: URL?) -> Bool {
        guard let url else { return false }
        return [
            "/desktop/settings/account/email-link/start",
            "/desktop/settings/account/email-link/verify"
        ].contains(url.path)
    }

    private static func isMeetingList(
        _ url: URL?,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard let url else { return false }
        let decision = routePolicy.decision(for: url)
        return decision.decision == .allow && decision.route.kind == .meetingList
    }

    private static func isMeetingReviewRoute(_ kind: DesktopCabinetRouteKind?) -> Bool {
        switch kind {
        case .meetingDetail, .meetingShare, .meetingDeletionReport:
            return true
        default:
            return false
        }
    }

    private static func isMeetingHistoryRoute(_ kind: DesktopCabinetRouteKind?) -> Bool {
        switch kind {
        case .meetingList, .meetingDetail, .meetingShare, .meetingDeletionReport:
            return true
        default:
            return false
        }
    }

    private static func isProtectedDocumentRoute(_ kind: DesktopCabinetRouteKind?) -> Bool {
        switch kind {
        case .meetingList, .meetingDetail, .meetingShare, .meetingDeletionReport,
             .settings, .calendarSettings, .meetingDetectionSettings, .billing:
            return true
        default:
            return false
        }
    }
}

#if canImport(WebKit)
import AppKit
import WebKit

@MainActor
public final class EmbeddedCabinetNavigationController: ObservableObject {
    @Published public private(set) var canGoBack = false
    @Published public private(set) var canGoForward = false
    @Published public private(set) var canReload = false
    @Published public private(set) var canGoHome = false
    @Published public private(set) var isLoading = false
    @Published public private(set) var sessionBoundaryID = UUID()

    private weak var webView: WKWebView?
    private var routePolicy: DesktopCabinetRoutePolicy?
    private var fallbackRequest: URLRequest?
    private var syntheticMeetingsListURL: URL?
    private var syntheticForwardRequest: URLRequest?
    private var syntheticLoadInFlight = false
    private var activeNavigation: WKNavigation?
    fileprivate var activeNavigationURL: URL?
    private var pendingNavigationURL: URL?
    private var pendingControllerNavigationTargetURL: URL?
    private var pendingControllerNavigationKind: ControllerNavigationKind?
    private let invalidNavigations = NSHashTable<WKNavigation>.weakObjects()
    private var sessionBoundaryPending = false
    private var controllerNavigationPending = false
    private var sessionExpired = false
    private var safeHistoryURLs = Set<URL>()
    private var unsafeHistoryURLs = Set<URL>()
    private let unsafeHistoryItems = NSHashTable<WKBackForwardListItem>.weakObjects()
    private var pendingHistoryRequestIsSafe: Bool?
    private weak var finishedHistoryItem: WKBackForwardListItem?

    private enum ControllerNavigationKind: Equatable {
        case back
        case forward
        case reload
        case home
    }

    public init() {}

    private var checkingSettings = false
    private var settingsNavigationApproved = false
    private var effectiveIsLoading = false
    private var deferredSyncScheduled = false

    fileprivate var isEffectivelyLoading: Bool { effectiveIsLoading }

    private func setLoading(_ nextLoading: Bool, deferPublish: Bool = false) {
        effectiveIsLoading = nextLoading
        if deferPublish {
            if isLoading != nextLoading {
                scheduleDeferredSync()
            }
        } else if isLoading != nextLoading {
            isLoading = nextLoading
        }
    }

    private func scheduleDeferredSync() {
        guard !deferredSyncScheduled else { return }
        deferredSyncScheduled = true
        Task { @MainActor [weak self] in
            guard let self else { return }
            self.deferredSyncScheduled = false
            self.syncNavigationState(deferPublish: false)
        }
    }

    private func deferForSettings(_ action: @escaping @MainActor () -> Void) -> Bool {
        if settingsNavigationApproved { return false }
        guard let webView, !effectiveIsLoading else { return false }
        guard !checkingSettings else { return true }
        checkingSettings = true
        syncNavigationState()
        Task { [weak self, weak webView] in
            guard let self else { return }
            let allowed = await EmbeddedCabinetWebView.prepareSettingsToLeave(in: webView)
            self.checkingSettings = false
            self.syncNavigationState()
            guard allowed, self.webView === webView else { return }
            self.settingsNavigationApproved = true
            action()
            self.settingsNavigationApproved = false
        }
        return true
    }

    public func goBack() {
        if deferForSettings({ [weak self] in self?.goBack() }) { return }
        guard !effectiveIsLoading, let webView, let routePolicy else { return }
        syntheticForwardRequest = nil
        let backItem = preferredBackItem(for: webView, routePolicy: routePolicy)
        let decision = EmbeddedCabinetNavigationPolicy.backDecision(
            currentURL: webView.url,
            backURL: backItem?.url,
            fallbackURL: fallbackRequest?.url,
            routePolicy: routePolicy,
            sessionExpired: sessionExpired
        )
        setLoading(true)
        switch decision {
        case .history:
            if let backItem {
                prepareControllerNavigation(targetURL: backItem.url, kind: .back)
                guard let navigation = webView.go(to: backItem) else {
                    clearControllerNavigationTarget()
                    setLoading(false)
                    syncNavigationState()
                    return
                }
                beginControllerNavigation(navigation, targetURL: backItem.url)
            } else {
                clearControllerNavigationTarget()
                setLoading(false)
                syncNavigationState()
            }
        case .meetingsList:
            guard let fallbackRequest else {
                clearControllerNavigationTarget()
                setLoading(false)
                return
            }
            if let currentURL = webView.url,
               isSafeHistoryDocument(currentURL, routePolicy: routePolicy),
               (!sessionExpired || !isProtectedMeetingRoute(currentURL, routePolicy: routePolicy)) {
                syntheticForwardRequest = URLRequest(url: currentURL)
            }
            syntheticMeetingsListURL = fallbackRequest.url
            syntheticLoadInFlight = true
            prepareControllerNavigation(targetURL: fallbackRequest.url, kind: .home)
            observeNavigationRequest(fallbackRequest, webView: webView)
            guard let navigation = webView.load(fallbackRequest) else {
                syntheticMeetingsListURL = nil
                syntheticForwardRequest = nil
                syntheticLoadInFlight = false
                clearControllerNavigationTarget()
                setLoading(false)
                syncNavigationState()
                return
            }
            beginControllerNavigation(navigation, targetURL: fallbackRequest.url)
        case .unavailable:
            clearControllerNavigationTarget()
            setLoading(false)
            syncNavigationState()
        }
    }

    public func goForward() {
        if deferForSettings({ [weak self] in self?.goForward() }) { return }
        guard !effectiveIsLoading, canGoForward, let webView, let routePolicy else { return }
        if let forwardItem = preferredForwardItem(for: webView, routePolicy: routePolicy) {
            setLoading(true)
            prepareControllerNavigation(targetURL: forwardItem.url, kind: .forward)
            guard let navigation = webView.go(to: forwardItem) else {
                clearControllerNavigationTarget()
                setLoading(false)
                syncNavigationState()
                return
            }
            beginControllerNavigation(navigation, targetURL: forwardItem.url)
            return
        }

        guard let forwardRequest = preferredSyntheticForwardRequest(for: webView, routePolicy: routePolicy) else {
            syntheticForwardRequest = nil
            syncNavigationState()
            return
        }
        syntheticForwardRequest = nil
        setLoading(true)
        prepareControllerNavigation(targetURL: forwardRequest.url, kind: .forward)
        observeNavigationRequest(forwardRequest, webView: webView)
        guard let navigation = webView.load(forwardRequest) else {
            clearControllerNavigationTarget()
            setLoading(false)
            syncNavigationState()
            return
        }
        beginControllerNavigation(navigation, targetURL: forwardRequest.url)
    }

    public func reload() {
        if deferForSettings({ [weak self] in self?.reload() }) { return }
        guard !effectiveIsLoading, canReload, let webView, let routePolicy,
              isSafeHistoryDocument(webView.url, routePolicy: routePolicy),
              (!sessionExpired || !isProtectedMeetingRoute(webView.url, routePolicy: routePolicy))
        else { return }
        setLoading(true)
        prepareControllerNavigation(targetURL: webView.url, kind: .reload)
        guard let navigation = webView.reload() else {
            clearControllerNavigationTarget()
            setLoading(false)
            syncNavigationState()
            return
        }
        beginControllerNavigation(navigation, targetURL: webView.url)
    }

    public func goHome() {
        if deferForSettings({ [weak self] in self?.goHome() }) { return }
        guard !effectiveIsLoading,
              canGoHome,
              let webView,
              let fallbackRequest,
              let homeURL = fallbackRequest.url
        else { return }

        syntheticForwardRequest = nil
        syntheticMeetingsListURL = homeURL
        syntheticLoadInFlight = true
        setLoading(true)
        prepareControllerNavigation(targetURL: homeURL, kind: .home)
        observeNavigationRequest(fallbackRequest, webView: webView)
        guard let navigation = webView.load(fallbackRequest) else {
            syntheticMeetingsListURL = nil
            syntheticForwardRequest = nil
            syntheticLoadInFlight = false
            clearControllerNavigationTarget()
            setLoading(false)
            syncNavigationState()
            return
        }
        beginControllerNavigation(navigation, targetURL: homeURL)
    }

    func attach(
        webView: WKWebView,
        routePolicy: DesktopCabinetRoutePolicy,
        fallbackRequest: URLRequest,
        initialRequest: URLRequest,
        sessionExpired: Bool,
        deferPublish: Bool = false
    ) {
        self.webView = webView
        self.routePolicy = routePolicy
        self.fallbackRequest = fallbackRequest
        self.sessionExpired = sessionExpired
        safeHistoryURLs = []
        unsafeHistoryURLs = []
        unsafeHistoryItems.removeAllObjects()
        finishedHistoryItem = nil
        pendingHistoryRequestIsSafe = nil
        syntheticMeetingsListURL = nil
        syntheticForwardRequest = nil
        syntheticLoadInFlight = false
        activeNavigation = nil
        activeNavigationURL = nil
        pendingNavigationURL = nil
        clearControllerNavigationTarget()
        invalidNavigations.removeAllObjects()
        sessionBoundaryPending = false
        controllerNavigationPending = false
        observeNavigationRequest(initialRequest, webView: webView)
        setLoading(true, deferPublish: deferPublish)
        syncNavigationState(deferPublish: deferPublish)
    }

    func updateConfiguration(
        routePolicy: DesktopCabinetRoutePolicy,
        fallbackRequest: URLRequest,
        sessionExpired: Bool,
        deferPublish: Bool = false
    ) {
        self.routePolicy = routePolicy
        self.fallbackRequest = fallbackRequest
        if sessionExpired {
            finishedHistoryItem = nil
            self.sessionExpired = true
        }
        syncNavigationState(deferPublish: deferPublish)
    }

    fileprivate func markSessionExpired(webView: WKWebView) {
        guard self.webView === webView else { return }
        sessionBoundaryPending = false
        finishedHistoryItem = nil
        if !sessionExpired {
            sessionExpired = true
            sessionBoundaryID = UUID()
        }
        syncNavigationState()
    }

    fileprivate func detach(webView: WKWebView) {
        guard self.webView === webView else { return }
        self.webView = nil
        self.routePolicy = nil
        self.fallbackRequest = nil
        syntheticMeetingsListURL = nil
        syntheticForwardRequest = nil
        syntheticLoadInFlight = false
        activeNavigation = nil
        activeNavigationURL = nil
        pendingNavigationURL = nil
        clearControllerNavigationTarget()
        invalidNavigations.removeAllObjects()
        sessionBoundaryPending = false
        controllerNavigationPending = false
        sessionExpired = false
        safeHistoryURLs = []
        unsafeHistoryURLs = []
        unsafeHistoryItems.removeAllObjects()
        finishedHistoryItem = nil
        pendingHistoryRequestIsSafe = nil
        effectiveIsLoading = false
        // Commands are already detached; publish after SwiftUI finishes dismantling its graph.
        scheduleDeferredSync()
    }

    fileprivate func isAttached(to webView: WKWebView) -> Bool {
        self.webView === webView
    }

    func restoreFocusAfterNativePanel(webView: WKWebView?, in window: NSWindow?) {
        guard let webView, let window, self.webView === webView,
              webView.window === window, window.isKeyWindow, window.isVisible,
              window.attachedSheet == nil else { return }
        window.makeFirstResponder(webView)
    }

    func isNavigating(to request: URLRequest) -> Bool {
        guard effectiveIsLoading, let url = request.url else { return false }
        return activeNavigationURL == url || pendingNavigationURL == url
    }

    fileprivate func navigationDidStart(
        webView: WKWebView,
        navigation: WKNavigation?,
        targetURL: URL? = nil,
        controllerInitiated: Bool = false,
        deferPublish: Bool = false
    ) {
        guard self.webView === webView else { return }
        guard let navigation else {
            pendingHistoryRequestIsSafe = nil
            activeNavigation = nil
            activeNavigationURL = nil
            pendingNavigationURL = nil
            clearControllerNavigationTarget()
            controllerNavigationPending = false
            setLoading(false, deferPublish: deferPublish)
            syncNavigationState(deferPublish: deferPublish)
            return
        }
        if invalidNavigations.contains(navigation) {
            invalidNavigations.remove(navigation)
            return
        }
        if let activeNavigation, activeNavigation !== navigation {
            invalidNavigations.add(activeNavigation)
        }
        activeNavigation = navigation
        activeNavigationURL = targetURL ?? pendingNavigationURL ?? activeNavigationURL
        pendingNavigationURL = nil
        controllerNavigationPending = controllerInitiated || controllerNavigationPending
        setLoading(true, deferPublish: deferPublish)
        syncNavigationState(deferPublish: deferPublish)
    }

    fileprivate func navigationDidCommit(webView: WKWebView, navigation: WKNavigation?) {
        guard self.webView === webView, isCurrentNavigation(navigation),
              pendingHistoryRequestIsSafe == false,
              let item = webView.backForwardList.currentItem else { return }
        // Until WebKit replaces the document, a failed form still leaves the
        // preceding GET visible. Only the new committed item becomes unsafe.
        unsafeHistoryItems.add(item)
        unsafeHistoryURLs.insert(item.url)
        safeHistoryURLs.remove(item.url)
    }

    @discardableResult
    fileprivate func navigationDidFinish(
        webView: WKWebView,
        navigation: WKNavigation? = nil,
        expectedURL: URL? = nil,
        confirmsDocument: Bool = false,
        preservingProviderLink: Bool = false
    ) -> Bool {
        guard self.webView === webView, isCurrentNavigation(navigation, expectedURL: expectedURL) else { return false }
        // Download/resource terminals retire navigation without replacing the
        // current document. Only a real didFinish can certify its request.
        if confirmsDocument { finishedHistoryItem = nil }
        if confirmsDocument, let safe = pendingHistoryRequestIsSafe, let item = webView.backForwardList.currentItem {
            if safe {
                unsafeHistoryItems.remove(item)
                unsafeHistoryURLs.remove(item.url)
                safeHistoryURLs.insert(item.url)
                if let routePolicy, EmbeddedCabinetNavigationPolicy.isSafeDocument(item.url, routePolicy: routePolicy) {
                    finishedHistoryItem = item
                }
            } else {
                unsafeHistoryItems.add(item)
            }
        }
        pendingHistoryRequestIsSafe = nil
        activeNavigation = nil
        activeNavigationURL = nil
        pendingNavigationURL = nil
        clearControllerNavigationTarget()
        controllerNavigationPending = false
        setLoading(false)
        sessionBoundaryPending = false
        if let url = webView.url, let routePolicy {
            let wasSessionExpired = sessionExpired
            let route = routePolicy.decision(for: url).route
            observeNavigationRequest(URLRequest(url: url), webView: webView, registersNavigation: false)
            if isAuthRoute(route.kind),
               !(preservingProviderLink && [.authProvider, .authCallback].contains(route.kind)) {
                sessionExpired = true
                sessionBoundaryPending = !wasSessionExpired
                    && isSafeHistoryDocument(url, routePolicy: routePolicy)
            } else if isProtectedMeetingRoute(url, routePolicy: routePolicy),
                      isSafeHistoryDocument(url, routePolicy: routePolicy) {
                sessionBoundaryPending = wasSessionExpired
                sessionExpired = false
            }
        }
        if syntheticLoadInFlight {
            if isMeetingList(webView.url, routePolicy: routePolicy) {
                syntheticMeetingsListURL = webView.url
            } else {
                syntheticMeetingsListURL = nil
            }
            syntheticLoadInFlight = false
        } else if syntheticMeetingsListURL != webView.url {
            syntheticMeetingsListURL = nil
        }
        syncNavigationState()
        return true
    }

    @discardableResult
    fileprivate func navigationDidFail(webView: WKWebView, navigation: WKNavigation?, error: Error) -> Bool {
        guard self.webView === webView, isCurrentNavigation(navigation) else { return false }
        pendingHistoryRequestIsSafe = nil
        activeNavigation = nil
        activeNavigationURL = nil
        pendingNavigationURL = nil
        clearControllerNavigationTarget()
        sessionBoundaryPending = false
        controllerNavigationPending = false
        syntheticMeetingsListURL = nil
        syntheticForwardRequest = nil
        syntheticLoadInFlight = false
        setLoading(false)
        syncNavigationState()
        return true
    }

    @discardableResult
    fileprivate func navigationDidCancel(webView: WKWebView, expectedURL: URL? = nil) -> Bool {
        guard self.webView === webView,
              pendingNavigationURL != nil || activeNavigation != nil,
              isCurrentNavigation(nil, expectedURL: expectedURL)
        else { return false }
        pendingHistoryRequestIsSafe = nil
        activeNavigation = nil
        activeNavigationURL = nil
        pendingNavigationURL = nil
        clearControllerNavigationTarget()
        sessionBoundaryPending = false
        controllerNavigationPending = false
        syntheticMeetingsListURL = nil
        syntheticForwardRequest = nil
        syntheticLoadInFlight = false
        setLoading(false)
        syncNavigationState()
        return true
    }

    fileprivate func shouldAllowBackForwardNavigation(to url: URL, in webView: WKWebView) -> Bool {
        guard self.webView === webView, let routePolicy else { return false }
        guard !effectiveIsLoading || controllerNavigationPending else { return false }
        guard syntheticMeetingsListURL != webView.url else { return false }
        let isControllerTarget = controllerNavigationPending
            && pendingControllerNavigationTargetURL == url
        // The public WebKit action identifies a URL, not the history item.
        // Native controls selected a safe item; an ambiguous gesture must not
        // restore an older POST item with the same URL, even from page cache.
        if !isControllerTarget,
           unsafeHistoryItems.allObjects.contains(where: { $0.url == url }) { return false }
        let isBackNavigation = isControllerTarget
            ? pendingControllerNavigationKind == .back
            : webView.backForwardList.backList.contains { $0.url == url }
        let isForwardNavigation = isControllerTarget
            ? pendingControllerNavigationKind == .forward
            : webView.backForwardList.forwardList.contains { $0.url == url }
        guard isBackNavigation || isForwardNavigation || isControllerTarget else { return false }
        if isBackNavigation || (isControllerTarget && pendingControllerNavigationKind == .back) {
            guard EmbeddedCabinetNavigationPolicy.backDecision(
                currentURL: webView.url,
                backURL: url,
                fallbackURL: fallbackRequest?.url,
                routePolicy: routePolicy,
                sessionExpired: sessionExpired
            ) == .history else { return false }
        }
        guard isSafeHistoryDocument(url, routePolicy: routePolicy),
              (!sessionExpired || !isProtectedMeetingRoute(url, routePolicy: routePolicy))
        else { return false }
        return true
    }

    fileprivate func shouldAllowReload(in webView: WKWebView) -> Bool {
        guard self.webView === webView, let routePolicy else { return false }
        guard !effectiveIsLoading || controllerNavigationPending else { return false }
        let pendingReload = controllerNavigationPending
            && pendingControllerNavigationKind == .reload
            && pendingControllerNavigationTargetURL == webView.url
        return (canReload || pendingReload)
            && isSafeHistoryDocument(webView.url, routePolicy: routePolicy)
            && (!sessionExpired || !isProtectedMeetingRoute(webView.url, routePolicy: routePolicy))
    }

    fileprivate func canRestoreFinishedDocument(in webView: WKWebView) -> Bool {
        guard let finishedHistoryItem,
              webView.backForwardList.currentItem === finishedHistoryItem else { return false }
        return shouldAllowReload(in: webView)
    }

    fileprivate func observeNavigationRequest(
        _ request: URLRequest,
        webView: WKWebView,
        registersNavigation: Bool = true,
        allowExternalAuthProvider: Bool = false
    ) {
        guard self.webView === webView, let url = request.url, let routePolicy else { return }
        if registersNavigation, !controllerNavigationPending {
            syntheticForwardRequest = nil
        }
        let decision = routePolicy.decision(
            for: url,
            allowExternalAuthProvider: allowExternalAuthProvider
        )
        guard decision.decision == .allow else { return }
        if registersNavigation {
            // A pending action blocks the preceding terminal callback until
            // WebKit either starts a new identity or confirms a server redirect.
            pendingNavigationURL = url
            pendingHistoryRequestIsSafe = nil
        }
        // Artifact downloads are intentionally excluded from the document
        // history ledgers, but still need an active target URL. WebKit can
        // report an allowed artifact as a main-frame navigation before it
        // hands the response to WKDownload; retaining the target lets the
        // download callback retire that navigation instead of leaving the
        // controller permanently loading.
        guard decision.route.kind != .artifactDownload else { return }
        if syntheticLoadInFlight, decision.route.kind != .meetingList {
            syntheticMeetingsListURL = nil
            syntheticLoadInFlight = false
        }
        let safe = EmbeddedCabinetNavigationPolicy.isSafeHistoryRequest(request, routePolicy: routePolicy)
        if registersNavigation { pendingHistoryRequestIsSafe = safe }
        if safe {
            if !unsafeHistoryURLs.contains(url) {
                safeHistoryURLs.insert(url)
            }
        }
    }

    fileprivate func clearPendingNavigation(webView: WKWebView) {
        guard self.webView === webView else { return }
        pendingHistoryRequestIsSafe = nil
        pendingNavigationURL = nil
    }

    fileprivate func cancelPendingNavigation(webView: WKWebView) {
        guard self.webView === webView else { return }
        invalidateActiveNavigation()
        pendingHistoryRequestIsSafe = nil
        pendingNavigationURL = nil
        clearControllerNavigationTarget()
        sessionBoundaryPending = false
        syntheticMeetingsListURL = nil
        syntheticForwardRequest = nil
        syntheticLoadInFlight = false
        setLoading(false)
        syncNavigationState()
    }

    fileprivate func cancelControllerNavigationIfPending(webView: WKWebView) {
        guard self.webView === webView, controllerNavigationPending else { return }
        cancelPendingNavigation(webView: webView)
    }

    fileprivate func navigationDidRedirect(webView: WKWebView, navigation: WKNavigation?) {
        guard self.webView === webView, let navigation,
              activeNavigation === navigation else { return }
        // WebKit reports a redirect as another action for the same navigation,
        // then confirms that identity here. A new navigation instead supersedes
        // the old identity in navigationDidStart.
        activeNavigationURL = pendingNavigationURL ?? webView.url
        pendingNavigationURL = nil
    }

    private func invalidateActiveNavigation() {
        guard let activeNavigation else { return }
        invalidNavigations.add(activeNavigation)
        self.activeNavigation = nil
        activeNavigationURL = nil
        controllerNavigationPending = false
    }

    fileprivate func commitPendingSessionBoundary(webView: WKWebView) {
        guard self.webView === webView, sessionBoundaryPending else { return }
        sessionBoundaryPending = false
        safeHistoryURLs = []
        unsafeHistoryURLs = []
        unsafeHistoryItems.removeAllObjects()
        finishedHistoryItem = nil
        pendingHistoryRequestIsSafe = nil
        syntheticMeetingsListURL = nil
        syntheticForwardRequest = nil
        syntheticLoadInFlight = false
        sessionBoundaryID = UUID()
        syncNavigationState()
    }

    private func computeNavigationState(loading: Bool) -> (back: Bool, forward: Bool, reload: Bool, home: Bool) {
        guard !checkingSettings, let webView, let routePolicy else {
            return (false, false, false, false)
        }
        let backItem = preferredBackItem(for: webView, routePolicy: routePolicy)
        let nextCanGoBack = !loading && !(
            syntheticMeetingsListURL == webView.url
        ) && EmbeddedCabinetNavigationPolicy.backDecision(
                currentURL: webView.url,
                backURL: backItem?.url,
                fallbackURL: fallbackRequest?.url,
                routePolicy: routePolicy,
                sessionExpired: sessionExpired
            ) != .unavailable
        let forwardItem = preferredForwardItem(for: webView, routePolicy: routePolicy)
        let syntheticForwardRequest = preferredSyntheticForwardRequest(for: webView, routePolicy: routePolicy)
        let nextCanGoForward = !loading
            && (syntheticMeetingsListURL != webView.url || syntheticForwardRequest != nil)
            && (forwardItem != nil || syntheticForwardRequest != nil)
        let nextCanReload = !loading
            && isSafeHistoryDocument(webView.url, routePolicy: routePolicy)
            && (!sessionExpired || !isProtectedMeetingRoute(webView.url, routePolicy: routePolicy))
        let nextCanGoHome = !loading
            && !sessionExpired
            && webView.url != fallbackRequest?.url
            && isSafeHomeDocument(fallbackRequest?.url, routePolicy: routePolicy)
        return (nextCanGoBack, nextCanGoForward, nextCanReload, nextCanGoHome)
    }

    private func syncNavigationState(deferPublish: Bool = false) {
        let next = computeNavigationState(loading: effectiveIsLoading)
        let changed = isLoading != effectiveIsLoading
            || canGoBack != next.back
            || canGoForward != next.forward
            || canReload != next.reload
            || canGoHome != next.home
        guard changed else { return }
        if deferPublish {
            scheduleDeferredSync()
            return
        }
        if isLoading != effectiveIsLoading { isLoading = effectiveIsLoading }
        if canGoBack != next.back { canGoBack = next.back }
        if canGoForward != next.forward { canGoForward = next.forward }
        if canReload != next.reload { canReload = next.reload }
        if canGoHome != next.home { canGoHome = next.home }
    }

    private func beginControllerNavigation(_ navigation: WKNavigation, targetURL: URL?) {
        invalidateActiveNavigation()
        activeNavigation = navigation
        activeNavigationURL = targetURL
        pendingNavigationURL = nil
        controllerNavigationPending = true
        setLoading(true)
        syncNavigationState()
    }

    private func prepareControllerNavigation(targetURL: URL?, kind: ControllerNavigationKind) {
        // WebKit can call the policy delegate synchronously from go/load/reload.
        controllerNavigationPending = true
        pendingControllerNavigationTargetURL = targetURL
        pendingControllerNavigationKind = kind
    }

    private func clearControllerNavigationTarget() {
        pendingControllerNavigationTargetURL = nil
        pendingControllerNavigationKind = nil
    }

    private func isCurrentNavigation(_ navigation: WKNavigation?, expectedURL: URL? = nil) -> Bool {
        if navigation == nil {
            guard let expectedURL else { return activeNavigation == nil }
            // A newer accepted action owns pending responses, even before its
            // provisional start. An idle view accepts only its own document.
            let currentURL = pendingNavigationURL ?? activeNavigationURL ?? webView?.url
            return currentURL == expectedURL || isEquivalentArtifactURL(currentURL, expectedURL)
        }
        guard pendingNavigationURL == nil, let activeNavigation else { return false }
        return activeNavigation === navigation
    }

    private func isEquivalentArtifactURL(_ lhs: URL?, _ rhs: URL?) -> Bool {
        guard let lhs, let rhs, let routePolicy else { return false }
        let left = routePolicy.decision(for: lhs)
        let right = routePolicy.decision(for: rhs)
        return left.decision == .allow
            && right.decision == .allow
            && left.route.kind == .artifactDownload
            && right.route.kind == .artifactDownload
            && left.route.path == right.route.path
            && left.route.meetingId == right.route.meetingId
    }

    private func preferredBackItem(
        for webView: WKWebView,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> WKBackForwardListItem? {
        let currentKind = webView.url.map { routePolicy.decision(for: $0).route.kind }
        return EmbeddedCabinetNavigationPolicy.nearestDistinctHistoryItem(
            currentURL: webView.url,
            candidates: webView.backForwardList.backList.reversed().filter { !unsafeHistoryItems.contains($0) },
            url: { $0.url },
            isAllowed: { url in
                let decision = routePolicy.decision(for: url)
                guard decision.decision == .allow,
                      isSafeHistoryDocument(url, routePolicy: routePolicy),
                      (!sessionExpired || !isProtectedMeetingRoute(url, routePolicy: routePolicy))
                else { return false }
                if isMeetingReviewRoute(currentKind) {
                    return isMeetingHistoryRoute(decision.route.kind)
                }
                return true
            }
        )
    }

    private func preferredForwardItem(
        for webView: WKWebView,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> WKBackForwardListItem? {
        EmbeddedCabinetNavigationPolicy.nearestDistinctHistoryItem(
            currentURL: webView.url,
            candidates: webView.backForwardList.forwardList.filter { !unsafeHistoryItems.contains($0) },
            url: { $0.url },
            isAllowed: { url in
                isSafeHistoryDocument(url, routePolicy: routePolicy)
                    && (!sessionExpired || !isProtectedMeetingRoute(url, routePolicy: routePolicy))
            }
        )
    }

    private func preferredSyntheticForwardRequest(
        for webView: WKWebView,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> URLRequest? {
        guard let request = syntheticForwardRequest,
              let url = request.url,
              url != webView.url,
              isSafeHistoryDocument(url, routePolicy: routePolicy),
              (!sessionExpired || !isProtectedMeetingRoute(url, routePolicy: routePolicy))
        else { return nil }
        return request
    }

    private func isSafeHistoryDocument(
        _ url: URL?,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        if url == webView?.url, let item = webView?.backForwardList.currentItem,
           unsafeHistoryItems.contains(item) { return false }
        guard let url,
              !unsafeHistoryURLs.contains(url),
              safeHistoryURLs.contains(url)
        else { return false }
        return EmbeddedCabinetNavigationPolicy.isSafeDocument(url, routePolicy: routePolicy)
    }

    private func isSafeHomeDocument(
        _ url: URL?,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard let url else { return false }
        let decision = routePolicy.decision(for: url)
        return decision.decision == .allow && decision.route.kind == .meetingList
    }

    private func isProtectedMeetingRoute(
        _ url: URL?,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard let url else { return false }
        let kind = routePolicy.decision(for: url).route.kind
        switch kind {
        case .meetingList, .meetingDetail, .meetingShare, .meetingDeletionReport,
             .settings, .calendarSettings, .meetingDetectionSettings, .billing:
            return true
        default:
            return false
        }
    }

    private func isMeetingList(
        _ url: URL?,
        routePolicy: DesktopCabinetRoutePolicy?
    ) -> Bool {
        guard let url, let routePolicy else { return false }
        let decision = routePolicy.decision(for: url)
        return decision.decision == .allow && decision.route.kind == .meetingList
    }

    private func isMeetingReviewRoute(_ kind: DesktopCabinetRouteKind?) -> Bool {
        switch kind {
        case .meetingDetail, .meetingShare, .meetingDeletionReport:
            return true
        default:
            return false
        }
    }

    private func isMeetingHistoryRoute(_ kind: DesktopCabinetRouteKind) -> Bool {
        switch kind {
        case .meetingList, .meetingDetail, .meetingShare, .meetingDeletionReport:
            return true
        default:
            return false
        }
    }

    private func isAuthRoute(_ kind: DesktopCabinetRouteKind?) -> Bool {
        switch kind {
        case .authLogin, .authSignup, .authProvider, .authCallback:
            return true
        default:
            return false
        }
    }
}

public enum EmbeddedCabinetUpdateBridge {
    public static let messageHandlerName = "grafAppUpdate"
    public static let checkForUpdatesAction = "checkForUpdates"

    public static let documentScript = """
    (() => {
      const button = document.querySelector('[data-graf-app-update]');
      if (!button || button.dataset.grafUpdateBridgeBound === 'true') return;
      button.dataset.grafUpdateBridgeBound = 'true';
      button.addEventListener('click', () => {
        window.webkit.messageHandlers.grafAppUpdate.postMessage('checkForUpdates');
      });
    })();
    """

    public static func visibilityScript(showsBadge: Bool) -> String {
        """
        (() => {
          const button = document.querySelector('[data-graf-app-update]');
          if (!button) return;
          button.hidden = \(showsBadge ? "false" : "true");
        })();
        """
    }

    public static func isAllowedMessageBody(_ body: Any) -> Bool {
        (body as? String) == checkForUpdatesAction
    }
}

public enum EmbeddedCabinetAppearanceBridge {
    public static let messageHandlerName = "grafAppAppearance"
    public static let documentScript = """
    (() => {
      const publish = () => window.webkit.messageHandlers.grafAppAppearance.postMessage(
        document.documentElement.dataset.theme || 'system'
      );
      new MutationObserver(publish).observe(document.documentElement, {
        attributes: true, attributeFilter: ['data-theme']
      });
      publish();
    })();
    """
}

public enum EmbeddedCabinetQuitBridge {
    public static let messageHandlerName = "grafAppQuit"
    public static let quitAction = "quit"

    public static let documentScript = """
    (() => {
      const button = document.querySelector('[data-graf-app-quit]');
      if (!button || button.disabled || button.dataset.grafQuitBridgeBound === 'true') return;
      button.dataset.grafQuitBridgeBound = 'true';
      button.addEventListener('click', () => {
        window.webkit.messageHandlers.grafAppQuit.postMessage('quit');
      });
    })();
    """

    public static func isAllowedMessageBody(_ body: Any) -> Bool {
        (body as? String) == quitAction
    }
}

public struct EmbeddedCabinetLocalRecordingRow: Codable, Equatable, Sendable {
    public let id: String
    public let meetingId: String?
    public let title: String
    public let generatedTitlePrefix: String?
    public let startedAt: Date
    public let durationSeconds: Int
    public let sessionDurationSeconds: Int
    public let status: String
    public let progressPercent: Int?
    public let canSave: Bool
    public let showsPartialDuration: Bool
    public let canSend: Bool
    public let canDelete: Bool
    public let canFreeSpace: Bool?
    public let spaceToFreeBytes: Int64?
    public let uploadComplete: Bool
    public var localDeletionPending: Bool = false
    public var deletionIsLocalOnly: Bool = false

    public static func rows(
        for items: [DesktopUploadQueueItem],
        recordingsRootURL: URL,
        timeZone: TimeZone = .autoupdatingCurrent,
        offerableCleanupItemIDs: Set<String>? = nil
    ) -> [Self] {
        items.compactMap { item in
            let localDeletionPending = item.state == .terminalDeleted && item.serverCreationAttempted == false
                && item.retentionDecision.localArtifactsRetained && item.retentionDecision.reason == "local_copy_deleted_by_user"
            guard item.lifecycleAccessAvailable, !item.hasConfirmedDeletion || localDeletionPending else { return nil }
            let damaged = item.failureReason == "recording_recovery_not_possible"
            let startedAt = item.displayStartedAt
            let stoppedAt = item.recordingMetadata?.recordingStoppedAt
            let sessionDurationSeconds = max(
                item.artifactProfile.durationSeconds,
                stoppedAt.map { max(1, Int(ceil($0.timeIntervalSince(startedAt)))) }
                    ?? item.artifactProfile.durationSeconds
            )
            let localCaptureFailure = item.captureFailureCode?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false
                && !item.artifactProfile.isUploadable
                && [.degraded, .blocked, .failed].contains(item.state)
            let canSave = DesktopUploadQueueService.canProjectLocalAudioSave(
                item: item,
                recordingsRootURL: recordingsRootURL
            )
            let showsPartialDuration = localCaptureFailure
                && canSave
                && item.artifactProfile.durationSeconds < sessionDurationSeconds
            let status: String = if item.deletionOperation?.blocksContent == true {
                GrafL10n.tr("webview.row.deletionPending")
            } else if !item.lifecycleAccessAvailable {
                GrafL10n.tr("webview.row.accessUnconfirmed")
            } else if damaged {
                GrafL10n.tr("webview.row.damaged")
            } else if item.hasUnsupportedRecordingSource && !item.state.isTerminal {
                GrafL10n.tr("webview.row.legacyFormat")
            } else if localCaptureFailure && canSave {
                GrafL10n.tr("webview.row.partialSaved")
            } else if item.state == .uploading,
                      let percent = DesktopMeetingShellLocalQueuePolicy.progressPercent(for: item) {
                GrafL10n.format("webview.row.uploadingPercent", ["percent": "\(percent)"])
            } else {
                switch item.state {
                case .saving: GrafL10n.tr("upload.state.saving")
                case .queued: GrafL10n.tr("upload.state.queued")
                case .uploading: GrafL10n.tr("upload.state.uploading")
                case .retrying: GrafL10n.tr("webview.row.retrying")
                case .uploaded: GrafL10n.tr("upload.state.uploaded")
                case .degraded, .blocked, .failed: GrafL10n.tr("webview.row.uploadFailed")
                case .terminalDeleted: GrafL10n.tr("upload.state.terminalDeleted")
                }
            }
            let spaceToFreeBytes = LocalCacheCleanupCandidatePolicy.cleanupBytes(for: item)
            let canFreeSpace = spaceToFreeBytes != nil && (offerableCleanupItemIDs?.contains(item.id) ?? true)
            return Self(
                id: item.id,
                meetingId: item.meetingId ?? item.serverTruth.meetingId,
                title: item.recordingMetadata?.displayTitle(timeZone: timeZone) ?? GrafL10n.tr("common.recording"),
                generatedTitlePrefix: item.recordingMetadata?.generatedDisplayTitlePrefix,
                startedAt: startedAt,
                durationSeconds: max(0, item.artifactProfile.durationSeconds),
                sessionDurationSeconds: sessionDurationSeconds,
                status: status,
                progressPercent: DesktopMeetingShellLocalQueuePolicy.progressPercent(for: item),
                canSave: canSave,
                showsPartialDuration: showsPartialDuration,
                canSend: !damaged && !item.lifecycleBlocksContent
                    && item.isUploadEligible
                    && ![.saving, .uploading, .uploaded].contains(item.state),
                canDelete: !item.lifecycleBlocksContent && item.state != .saving &&
                    (item.ownerScope != nil || DesktopUploadQueueService.canDeleteLocalCopy(item: item, recordingsRootURL: recordingsRootURL)),
                canFreeSpace: canFreeSpace,
                spaceToFreeBytes: canFreeSpace ? spaceToFreeBytes : nil,
                uploadComplete: item.state == .uploaded,
                localDeletionPending: localDeletionPending,
                deletionIsLocalOnly: item.serverCreationAttempted == false
                    && item.meetingId == nil && item.serverTruth.meetingId == nil
            )
        }
    }
}

public struct EmbeddedCabinetDeletionResult: Codable, Sendable {
    public var accepted: Int = 0
    public var pending: Int = 0
    public var rejected: Int = 0
    public var saved: Bool = true
    public var scopeChanged: Bool = false
    public init(accepted: Int = 0, pending: Int = 0, rejected: Int = 0, saved: Bool = true, scopeChanged: Bool = false) {
        self.accepted = accepted; self.pending = pending; self.rejected = rejected; self.saved = saved; self.scopeChanged = scopeChanged
    }
    public static let failed = Self(saved: false)
    public static let scopeChangedFailure = Self(saved: false, scopeChanged: true)
}

public struct EmbeddedCabinetDeletionSelection: Sendable {
    public let requestID: UUID
    public let localIDs: [String]
    public let localOnlyIDs: Set<String>
    public let meetingIDs: [String]

    public static func parse(_ body: Any, rows: [EmbeddedCabinetLocalRecordingRow]) -> Self? {
        guard let object = body as? [String: Any],
              let version = object["version"] as? Int,
              version == 1 || version == 2,
              object["action"] as? String == "deleteSelection",
              let requestID = (object["requestId"] as? String).flatMap(UUID.init(uuidString:)),
              let localIDs = object["localIds"] as? [String],
              let meetingIDs = object["meetingIds"] as? [String],
              (1...100).contains(localIDs.count + meetingIDs.count),
              Set(localIDs).count == localIDs.count, Set(meetingIDs).count == meetingIDs.count,
              meetingIDs.allSatisfy({ UUID(uuidString: $0) != nil }),
              localIDs.allSatisfy({ id in rows.contains(where: { $0.id == id && $0.canDelete }) })
        else { return nil }
        let localOnlyIDs: Set<String>
        if version == 2 {
            guard let rawLocalOnly = object["localOnlyIds"] as? [String],
                  Set(rawLocalOnly).count == rawLocalOnly.count,
                  Set(rawLocalOnly).isSubset(of: Set(localIDs))
            else { return nil }
            localOnlyIDs = Set(rawLocalOnly)
        } else {
            // Version 1 lacks an explicit local-only boundary; keep local items strictly local-only
            // so an incompatible older page can never expand a local confirmation into server deletion.
            localOnlyIDs = Set(localIDs)
        }
        return Self(requestID: requestID, localIDs: localIDs, localOnlyIDs: localOnlyIDs, meetingIDs: meetingIDs)
    }
}

public enum EmbeddedCabinetLocalRecordingBridge {
    public static let messageHandlerName = "grafLocalRecording"
    public static let saveAction = "save"
    public static let sendAction = "send"
    public static let deleteAction = "delete"
    public static let freeSpaceAction = "freeSpace"

    public static var documentScript: String {
        let confirmPayload: [String: String] = [
            "ru": GrafL10n.tr("webview.localRecording.deleteConfirm", locale: .ru),
            "en": GrafL10n.tr("webview.localRecording.deleteConfirm", locale: .en),
        ]
        let confirmJSON = (try? JSONSerialization.data(withJSONObject: confirmPayload, options: [.sortedKeys]))
            .flatMap { String(data: $0, encoding: .utf8) }?
            .replacingOccurrences(of: "</", with: "<\\/")
            .replacingOccurrences(of: "\u{2028}", with: "\\u2028")
            .replacingOccurrences(of: "\u{2029}", with: "\\u2029") ?? "{}"
        let fallbackLang = GrafL10n.currentLocale.languageCode
        return """
        (() => {
          if (window.__grafLocalRecordingBridgeBound) return;
          window.__grafLocalRecordingBridgeBound = true;
          window.GRAFRecordingDeletionBridgeVersion = 2;
          const deleteConfirmByLang = \(confirmJSON);
          const resolveLang = () => {
            const raw = (document.querySelector('meta[name="graf-locale"]')?.content
              || document.documentElement?.getAttribute('data-locale')
              || document.documentElement?.getAttribute('lang')
              || '\(fallbackLang)').toLowerCase();
            return raw.startsWith('en') ? 'en' : 'ru';
          };
          document.addEventListener('click', (event) => {
            const button = event.target instanceof Element
              ? event.target.closest('[data-graf-local-recording-action]')
              : null;
            if (!button) return;
            const action = button.dataset.grafLocalRecordingAction;
            const id = button.dataset.grafLocalRecordingId;
            if (!action || !id) return;
            if (action === 'delete' && !window.confirm(deleteConfirmByLang[resolveLang()] || deleteConfirmByLang.ru)) return;
            window.webkit.messageHandlers.grafLocalRecording.postMessage({action, id});
          });
        })();
        """
    }

    public static func rowsScript(_ rows: [EmbeddedCabinetLocalRecordingRow], operations: [RecordingDeletionOperation] = [], recoveryRequired: Bool = false) -> String {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        guard let data = try? encoder.encode(rows), let operationData = try? encoder.encode(operations) else { return "" }
        return """
        (() => {
          const bytes = Uint8Array.from(atob('\(data.base64EncodedString())'), character => character.charCodeAt(0));
          const operations = Uint8Array.from(atob('\(operationData.base64EncodedString())'), character => character.charCodeAt(0));
          window.GRAFLocalRecordings?.update(JSON.parse(new TextDecoder('utf-8').decode(bytes)), JSON.parse(new TextDecoder('utf-8').decode(operations)), \(recoveryRequired ? "true" : "false"));
        })();
        """
    }

    public static func allowedAction(
        from body: Any,
        rows: [EmbeddedCabinetLocalRecordingRow],
        route: DesktopCabinetRoute? = nil
    ) -> (action: String, id: String)? {
        guard let object = body as? [String: Any],
              let action = object["action"] as? String,
              let id = object["id"] as? String,
              [saveAction, sendAction, deleteAction, freeSpaceAction].contains(action),
              let row = rows.first(where: { $0.id == id }),
              action == saveAction
                ? row.canSave
                : (action == sendAction
                    ? row.canSend
                    : (action == freeSpaceAction ? row.canFreeSpace == true : row.canDelete))
        else {
            return nil
        }
        if let route {
            switch route.kind {
            case .meetingList: break
            default: return nil
            }
        }
        return (action, id)
    }

    public static func visibleItemIDs(from body: Any, rows: [EmbeddedCabinetLocalRecordingRow], route: DesktopCabinetRoute) -> [String]? {
        guard let object = body as? [String: Any], object["action"] as? String == "visibleRecordings",
              object["version"] as? Int == 1, let ids = object["ids"] as? [String],
              ids.count <= 100, Set(ids).count == ids.count,
              [.meetingList, .meetingDetail].contains(route.kind),
              ids.allSatisfy({ id in
                  rows.contains { row in
                      guard row.id == id else { return false }
                      if route.kind == .meetingList { return true }
                      guard let meeting = row.meetingId.flatMap(UUID.init(uuidString:)),
                            let current = route.meetingId.flatMap(UUID.init(uuidString:)) else { return false }
                      return meeting == current
                  }
              }) else { return nil }
        return ids
    }
}

public struct EmbeddedCabinetWebView: NSViewRepresentable {
    public typealias NavigationEventLogger = @MainActor @Sendable (_ event: String, _ detail: String) -> Void
    public typealias CheckForUpdatesAction = @MainActor @Sendable () -> Void
    public typealias OpenMeetingDetectionSettingsAction = @MainActor @Sendable () -> Void
    public typealias DeletionAction = @MainActor @Sendable (EmbeddedCabinetDeletionSelection) async -> EmbeddedCabinetDeletionResult
    public typealias LocalRecordingAction = @MainActor @Sendable (_ action: String, _ id: String) -> Void
    public typealias VisibleRecordingsAction = @MainActor @Sendable ([String]) -> Void

    private let notificationPresenter: DesktopNotificationPresenter?
    private let request: URLRequest
    private let routePolicy: DesktopCabinetRoutePolicy
    private let workspaceZoom: WorkspaceZoomPreference
    private let navigationEventLogger: NavigationEventLogger?
    private let showsAppUpdateBadge: Bool
    private let onCheckForUpdates: CheckForUpdatesAction
    private let onOpenMeetingDetectionSettings: OpenMeetingDetectionSettingsAction
    private let recoveryRequired: Bool
    private let deletionOperations: [RecordingDeletionOperation]
    private let localRecordingRows: [EmbeddedCabinetLocalRecordingRow]
    private let onDeleteRecordings: DeletionAction
    private let onLocalRecordingAction: LocalRecordingAction
    private let onVisibleRecordings: VisibleRecordingsAction
    private let fallbackRequest: URLRequest
    private let navigationController: EmbeddedCabinetNavigationController
    private let recordingMicrophoneSettingsProvider: (() -> EmbeddedCabinetMicrophoneSettingsSnapshot?)?
    private let onSelectRecordingMicrophone: ((String?) -> Void)?
    private let recordingLocalCacheSettingsProvider: (() -> EmbeddedCabinetLocalCacheSettingsSnapshot?)?
    private let onOpenLocalCache: (() -> Void)?
    @Binding private var cabinetState: DesktopCabinetState
    @Binding private var currentRoute: URL?

    public init(
        request: URLRequest,
        routePolicy: DesktopCabinetRoutePolicy,
        cabinetState: Binding<DesktopCabinetState>,
        workspaceZoom: WorkspaceZoomPreference = .default,
        currentRoute: Binding<URL?> = .constant(nil),
        navigationEventLogger: NavigationEventLogger? = nil,
        showsAppUpdateBadge: Bool = false,
        onCheckForUpdates: @escaping CheckForUpdatesAction = {},
        onOpenMeetingDetectionSettings: @escaping OpenMeetingDetectionSettingsAction = {},
        recordingMicrophoneSettingsProvider: (() -> EmbeddedCabinetMicrophoneSettingsSnapshot?)? = nil,
        onSelectRecordingMicrophone: ((String?) -> Void)? = nil,
        recordingLocalCacheSettingsProvider: (() -> EmbeddedCabinetLocalCacheSettingsSnapshot?)? = nil,
        onOpenLocalCache: (() -> Void)? = nil,
        localRecordingRows: [EmbeddedCabinetLocalRecordingRow] = [],
        deletionOperations: [RecordingDeletionOperation] = [],
        recoveryRequired: Bool = false,
        onLocalRecordingAction: @escaping LocalRecordingAction = { _, _ in },
        onVisibleRecordings: @escaping VisibleRecordingsAction = { _ in },
        onDeleteRecordings: @escaping DeletionAction = { _ in .failed },
        fallbackRequest: URLRequest,
        notificationPresenter: DesktopNotificationPresenter? = nil,
        navigationController: EmbeddedCabinetNavigationController
    ) {
        self.notificationPresenter = notificationPresenter
        self.request = request
        self.routePolicy = routePolicy
        self.workspaceZoom = workspaceZoom
        self.navigationEventLogger = navigationEventLogger
        self.showsAppUpdateBadge = showsAppUpdateBadge
        self.onCheckForUpdates = onCheckForUpdates
        self.onOpenMeetingDetectionSettings = onOpenMeetingDetectionSettings
        self.recordingMicrophoneSettingsProvider = recordingMicrophoneSettingsProvider
        self.onSelectRecordingMicrophone = onSelectRecordingMicrophone
        self.recordingLocalCacheSettingsProvider = recordingLocalCacheSettingsProvider
        self.onOpenLocalCache = onOpenLocalCache
        self.localRecordingRows = localRecordingRows
        self.deletionOperations = deletionOperations
        self.recoveryRequired = recoveryRequired
        self.onLocalRecordingAction = onLocalRecordingAction
        self.onVisibleRecordings = onVisibleRecordings
        self.onDeleteRecordings = onDeleteRecordings
        self.fallbackRequest = fallbackRequest
        self.navigationController = navigationController
        _cabinetState = cabinetState
        _currentRoute = currentRoute
    }

    public nonisolated static func loadIdentity(for request: URLRequest) -> String {
        let method = request.httpMethod ?? "GET"
        let url = request.url?.absoluteString ?? ""
        return "\(method) \(url)"
    }

    public nonisolated static func loadIdentity(method: String = "GET", url: URL) -> String {
        "\(method) \(url.absoluteString)"
    }

    public nonisolated static func shouldLoad(
        request: URLRequest,
        lastLoadedRequestIdentity: String?,
        requestIsAlreadyNavigating: Bool = false
    ) -> Bool {
        !requestIsAlreadyNavigating && lastLoadedRequestIdentity != loadIdentity(for: request)
    }

    /// Mutating requests and transient auth forms are WebKit-owned. SwiftUI
    /// rebuilds every saved route as GET, so tracking either would replay a
    /// one-time navigation with the wrong method.
    public nonisolated static func shouldTrackSwiftUIRequestIdentity(
        for routeKind: DesktopCabinetRouteKind,
        request: URLRequest
    ) -> Bool {
        guard (request.httpMethod ?? "GET").uppercased() == "GET" else {
            return false
        }
        return shouldTrackSwiftUIRequestIdentity(for: routeKind, url: request.url)
    }

    public nonisolated static func shouldTrackSwiftUIRequestIdentity(
        for routeKind: DesktopCabinetRouteKind,
        url: URL? = nil
    ) -> Bool {
        guard ![.authProvider, .authCallback, .external].contains(routeKind) else {
            return false
        }
        guard let url else { return true }
        return !EmbeddedCabinetNavigationPolicy.isEmailLinkFormDocument(url)
            && !EmbeddedCabinetNavigationPolicy.isTransientAuthDocument(url)
    }

    public nonisolated static func trackedRoute(current _: URL?, loaded: URL) -> URL {
        loaded
    }

    public nonisolated static func allowsJavaScriptConfirm(
        webViewURL: URL?,
        frameURL: URL?,
        frameIsMainFrame: Bool,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard frameIsMainFrame, let webViewURL, let frameURL,
              webViewURL.user == nil, webViewURL.password == nil,
              frameURL.user == nil, frameURL.password == nil,
              sameOrigin(webViewURL, frameURL)
        else { return false }
        return [webViewURL, frameURL].allSatisfy { url in
            let decision = routePolicy.decision(for: url)
            return decision.decision == .allow && [
                .meetingList, .meetingDetail, .meetingShare, .meetingDeletionReport,
                .settings, .calendarSettings, .billing
            ].contains(decision.route.kind)
        }
    }

    public nonisolated static func allowsFilePicker(
        webViewURL: URL?,
        frameURL: URL?,
        frameIsMainFrame: Bool,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard frameIsMainFrame, let webViewURL, let frameURL else {
            return false
        }
        guard sameOrigin(webViewURL, frameURL) else {
            return false
        }
        let webViewDecision = routePolicy.decision(for: webViewURL)
        let frameDecision = routePolicy.decision(for: frameURL)
        return webViewDecision.decision == .allow
            && frameDecision.decision == .allow
            && webViewDecision.route.kind == .meetingList
            && frameDecision.route.kind == .meetingList
    }

    public nonisolated static func allowsBlobDownload(
        requested: Bool,
        targetURL: URL?,
        sourceURL: URL?,
        sourceIsMainFrame: Bool,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard requested,
              sourceIsMainFrame,
              targetURL?.scheme?.lowercased() == "blob",
              let sourceURL
        else {
            return false
        }
        let sourceDecision = routePolicy.decision(for: sourceURL)
        return sourceDecision.decision == .allow && sourceDecision.route.kind == .meetingDetail
    }

    public nonisolated static func allowsArtifactDownload(
        targetURL: URL?,
        sourceURL: URL?,
        sourceIsMainFrame: Bool,
        routePolicy: DesktopCabinetRoutePolicy
    ) -> Bool {
        guard sourceIsMainFrame, let targetURL, let sourceURL else { return false }
        let targetDecision = routePolicy.decision(for: targetURL)
        let sourceDecision = routePolicy.decision(for: sourceURL)
        guard targetDecision.decision == .allow,
              targetDecision.route.kind == .artifactDownload,
              sourceDecision.decision == .allow,
              sourceDecision.route.kind == .meetingDetail
        else {
            return false
        }
        return targetDecision.route.meetingId == sourceDecision.route.meetingId
    }

    /// Flush the same queue used by browser navigation before closing the native host.
    @MainActor public static func prepareSettingsToLeave(in view: NSView?) async -> Bool {
        guard let view else { return true }
        if let webView = view as? WKWebView {
            guard webView.url != nil else { return true }
            do {
                let result = try await webView.callAsyncJavaScript(
                    "return window.GRAFSettings ? await window.GRAFSettings.prepareToLeave() : true;",
                    arguments: [:], in: nil, contentWorld: .page
                )
                return result as? Bool == true
            } catch { return false }
        }
        for child in view.subviews {
            if !(await prepareSettingsToLeave(in: child)) { return false }
        }
        return true
    }

    public nonisolated static func safeDownloadFilename(_ suggestedFilename: String) -> String {
        let filename = (suggestedFilename as NSString).lastPathComponent
        return filename.isEmpty || filename == "." || filename == ".." || filename == "/"
            ? "GRAF export"
            : filename
    }

    public nonisolated static func nativeSaveDestination(
        response: NSApplication.ModalResponse,
        selectedURL: URL?
    ) -> URL? {
        response == .OK ? selectedURL : nil
    }

    private nonisolated static func sameOrigin(_ lhs: URL, _ rhs: URL) -> Bool {
        guard
            let leftScheme = lhs.scheme?.lowercased(),
            let rightScheme = rhs.scheme?.lowercased(),
            let leftHost = lhs.host?.lowercased(),
            let rightHost = rhs.host?.lowercased(),
            leftScheme == rightScheme,
            leftHost == rightHost
        else {
            return false
        }
        let leftPort = lhs.port ?? (leftScheme == "https" ? 443 : 80)
        let rightPort = rhs.port ?? (rightScheme == "https" ? 443 : 80)
        return leftPort == rightPort
    }

    public nonisolated static func finishedState(for routeKind: DesktopCabinetRouteKind) -> DesktopCabinetState {
        switch routeKind {
        case .authLogin, .authSignup, .authProvider, .authCallback:
            return .expiredSession
        case .meetingList, .meetingDetail, .meetingShare, .meetingDeletionReport, .settings, .calendarSettings, .meetingDetectionSettings, .billing:
            return .ready
        case .artifactDownload:
            return .ready
        case .admin, .unsupported, .external, .forbiddenAction:
            return .blockedRoute
        }
    }

    public func makeNSView(context: Context) -> NSView {
        let configuration = WKWebViewConfiguration()
        configuration.preferences.tabFocusesLinks = true
        configuration.applicationNameForUserAgent = DesktopCabinetConfiguration.applicationNameForUserAgent()
        configuration.allowsAirPlayForMediaPlayback = false
        configuration.userContentController.addUserScript(WKUserScript(source: EmbeddedCabinetCalendarJoinBridge.documentScript, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: EmbeddedCabinetCalendarJoinBridge.contentWorld))
        configuration.userContentController.add(context.coordinator, contentWorld: EmbeddedCabinetCalendarJoinBridge.contentWorld, name: EmbeddedCabinetCalendarJoinBridge.handlerName)
        configuration.userContentController.addUserScript(
            WKUserScript(
                source: EmbeddedCabinetAppearanceBridge.documentScript,
                injectionTime: .atDocumentEnd,
                forMainFrameOnly: true
            )
        )
        configuration.userContentController.add(
            context.coordinator,
            name: EmbeddedCabinetAppearanceBridge.messageHandlerName
        )
        configuration.userContentController.addUserScript(
            WKUserScript(
                source: EmbeddedCabinetUpdateBridge.documentScript,
                injectionTime: .atDocumentEnd,
                forMainFrameOnly: true
            )
        )
        configuration.userContentController.addUserScript(
            WKUserScript(
                source: EmbeddedCabinetQuitBridge.documentScript,
                injectionTime: .atDocumentEnd,
                forMainFrameOnly: true
            )
        )
        configuration.userContentController.addUserScript(
            WKUserScript(
                source: EmbeddedCabinetLocalRecordingBridge.documentScript,
                injectionTime: .atDocumentEnd,
                forMainFrameOnly: true
            )
        )
        configuration.userContentController.add(
            context.coordinator,
            name: EmbeddedCabinetUpdateBridge.messageHandlerName
        )
        configuration.userContentController.add(
            context.coordinator,
            name: EmbeddedCabinetQuitBridge.messageHandlerName
        )
        configuration.userContentController.add(
            context.coordinator,
            name: EmbeddedCabinetLocalRecordingBridge.messageHandlerName
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator.recordingSettingsBridge,
            contentWorld: .page,
            name: EmbeddedCabinetRecordingSettingsBridge.handlerName
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator.hotkeySettingsBridge,
            contentWorld: .page,
            name: EmbeddedCabinetHotkeySettingsBridge.handlerName
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator.agentConnectorsBridge,
            contentWorld: .page,
            name: EmbeddedCabinetAgentConnectorsBridge.handlerName
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator.notificationSettingsBridge, contentWorld: .page,
            name: EmbeddedCabinetNotificationSettingsBridge.handlerName
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator.resultVisibilityBridge, contentWorld: .page,
            name: EmbeddedCabinetResultVisibilityBridge.handlerName
        )
        configuration.userContentController.add(
            context.coordinator.onboardingBridge,
            name: EmbeddedCabinetOnboardingBridge.onboardingHandlerName
        )
        configuration.userContentController.add(
            context.coordinator.onboardingBridge,
            name: EmbeddedCabinetOnboardingBridge.desktopAuthHandlerName
        )
        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.wantsLayer = true
        webView.underPageBackgroundColor = DesktopMeetingShellChrome.webEmbeddedBackgroundNSColor
        webView.navigationDelegate = context.coordinator
        webView.uiDelegate = context.coordinator
        webView.allowsBackForwardNavigationGestures = true
        context.coordinator.activate()
        context.coordinator.observeAuthCookies(in: webView)
        if let url = request.url { DesktopUserTimeContext.shared.prepareForOrigin(url) }
        EmbeddedCabinetZoomBridge.apply(workspaceZoom, to: webView)
        navigationController.attach(
            webView: webView,
            routePolicy: routePolicy,
            fallbackRequest: fallbackRequest,
            initialRequest: request,
            sessionExpired: cabinetState == .expiredSession
                || cabinetState == .workspaceReselectionRequired,
            deferPublish: true
        )
        context.coordinator.update(
            showsAppUpdateBadge: showsAppUpdateBadge,
            onCheckForUpdates: onCheckForUpdates,
            recordingMicrophoneSettingsProvider: recordingMicrophoneSettingsProvider,
            onSelectRecordingMicrophone: onSelectRecordingMicrophone,
            recordingLocalCacheSettingsProvider: recordingLocalCacheSettingsProvider,
            onOpenLocalCache: onOpenLocalCache,
            localRecordingRows: localRecordingRows,
            deletionOperations: deletionOperations,
            recoveryRequired: recoveryRequired,
            onLocalRecordingAction: onLocalRecordingAction,
            onVisibleRecordings: onVisibleRecordings,
            onDeleteRecordings: onDeleteRecordings
        )
        let container = WebViewContainer(webView: webView)
        container.lastLoadedRequestIdentity = Self.loadIdentity(for: request)
        let navigation = webView.load(request)
        navigationController.navigationDidStart(
            webView: webView,
            navigation: navigation,
            targetURL: request.url,
            controllerInitiated: true,
            deferPublish: true
        )
        return container
    }

    public func updateNSView(_ container: NSView, context: Context) {
        guard let container = container as? WebViewContainer else { return }
        context.coordinator.update(
            showsAppUpdateBadge: showsAppUpdateBadge,
            onCheckForUpdates: onCheckForUpdates,
            recordingMicrophoneSettingsProvider: recordingMicrophoneSettingsProvider,
            onSelectRecordingMicrophone: onSelectRecordingMicrophone,
            recordingLocalCacheSettingsProvider: recordingLocalCacheSettingsProvider,
            onOpenLocalCache: onOpenLocalCache,
            localRecordingRows: localRecordingRows,
            deletionOperations: deletionOperations,
            recoveryRequired: recoveryRequired,
            onLocalRecordingAction: onLocalRecordingAction,
            onVisibleRecordings: onVisibleRecordings,
            onDeleteRecordings: onDeleteRecordings
        )
        navigationController.updateConfiguration(
            routePolicy: routePolicy,
            fallbackRequest: fallbackRequest,
            sessionExpired: cabinetState == .expiredSession
                || cabinetState == .workspaceReselectionRequired,
            deferPublish: true
        )
        EmbeddedCabinetZoomBridge.apply(workspaceZoom, to: container.webView)
        context.coordinator.applyUpdateVisibility(to: container.webView)
        context.coordinator.applyLocalRecordingRows(to: container.webView)
        guard Self.shouldLoad(
            request: request,
            lastLoadedRequestIdentity: container.lastLoadedRequestIdentity,
            requestIsAlreadyNavigating: navigationController.isNavigating(to: request)
        ) else {
            return
        }
        let identity = Self.loadIdentity(for: request)
        guard container.pendingSettingsRequestIdentity != identity else { return }
        container.pendingSettingsRequestIdentity = identity
        let coordinator = context.coordinator
        Task { @MainActor in
            let allowed = await Self.prepareSettingsToLeave(in: container.webView)
            guard container.pendingSettingsRequestIdentity == identity else { return }
            container.pendingSettingsRequestIdentity = nil
            guard allowed else {
                currentRoute = container.webView.url
                return
            }
            coordinator.cancelJavaScriptConfirmation()
            container.lastLoadedRequestIdentity = identity
            navigationController.observeNavigationRequest(request, webView: container.webView)
            let navigation = container.webView.load(request)
            navigationController.navigationDidStart(
                webView: container.webView, navigation: navigation,
                targetURL: request.url, controllerInitiated: true
            )
        }
    }

    public func makeCoordinator() -> Coordinator {
        Coordinator(
            routePolicy: routePolicy,
            desktopHeaders: request.allHTTPHeaderFields ?? [:],
            cabinetState: $cabinetState,
            currentRoute: $currentRoute,
            navigationEventLogger: navigationEventLogger,
            showsAppUpdateBadge: showsAppUpdateBadge,
            onCheckForUpdates: onCheckForUpdates,
            onOpenMeetingDetectionSettings: onOpenMeetingDetectionSettings,
            notificationPresenter: notificationPresenter ?? .shared,
            navigationController: navigationController
        )
    }

    public static func dismantleNSView(_ nsView: NSView, coordinator: Coordinator) {
        guard let container = nsView as? WebViewContainer else { return }
        coordinator.detachNavigationController(from: container.webView)
        container.webView.configuration.userContentController.removeScriptMessageHandler(forName: EmbeddedCabinetCalendarJoinBridge.handlerName, contentWorld: EmbeddedCabinetCalendarJoinBridge.contentWorld)
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetAppearanceBridge.messageHandlerName
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetRecordingSettingsBridge.handlerName, contentWorld: .page
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetHotkeySettingsBridge.handlerName, contentWorld: .page
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetAgentConnectorsBridge.handlerName, contentWorld: .page
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetNotificationSettingsBridge.handlerName, contentWorld: .page
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetResultVisibilityBridge.handlerName, contentWorld: .page
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetUpdateBridge.messageHandlerName
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetQuitBridge.messageHandlerName
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetLocalRecordingBridge.messageHandlerName
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetOnboardingBridge.onboardingHandlerName
        )
        container.webView.configuration.userContentController.removeScriptMessageHandler(
            forName: EmbeddedCabinetOnboardingBridge.desktopAuthHandlerName
        )
    }

    // macOS 14 imports these Objective-C delegate requirements as
    // nonisolated, although WebKit invokes them on the UI thread. Keep the
    // coordinator's UI state on MainActor while deferring that stale SDK
    // annotation at this compatibility boundary.
    @MainActor
    public final class Coordinator: NSObject, @preconcurrency WKNavigationDelegate, @preconcurrency WKUIDelegate, @preconcurrency WKScriptMessageHandler, @preconcurrency WKDownloadDelegate, @preconcurrency WKHTTPCookieStoreObserver {
        let calendarJoinBridge = EmbeddedCabinetCalendarJoinBridge()
        let recordingSettingsBridge: EmbeddedCabinetRecordingSettingsBridge
        let hotkeySettingsBridge: EmbeddedCabinetHotkeySettingsBridge
        let agentConnectorsBridge: EmbeddedCabinetAgentConnectorsBridge
        let notificationSettingsBridge: EmbeddedCabinetNotificationSettingsBridge
        let resultVisibilityBridge: EmbeddedCabinetResultVisibilityBridge
        let onboardingBridge: EmbeddedCabinetOnboardingBridge
        private let routePolicy: DesktopCabinetRoutePolicy
        private let desktopHeaders: [String: String]
        private let navigationRequestPolicy: DesktopCabinetNavigationRequestPolicy
        private let navigationEventLogger: NavigationEventLogger?
        private enum AuthContinuation { case none, primarySignIn, providerLink }
        private var authContinuation = AuthContinuation.none
        private var paymentNavigation: DesktopCabinetPaymentNavigation
        private var showsAppUpdateBadge: Bool
        private var lastAppliedUpdateScript: (url: URL?, script: String)?
        private var lastAppliedLocalRecordingsScript: (url: URL?, script: String)?
        private var scriptEvaluationGeneration: UInt64 = 0
        private var onCheckForUpdates: CheckForUpdatesAction
        private let onOpenMeetingDetectionSettings: OpenMeetingDetectionSettingsAction
        private let notificationPresenter: DesktopNotificationPresenter
        private let navigationController: EmbeddedCabinetNavigationController
        private var localRecordingRows: [EmbeddedCabinetLocalRecordingRow] = []
        private var recoveryRequired = false
        private var deletionOperations: [RecordingDeletionOperation] = []
        private var onLocalRecordingAction: LocalRecordingAction = { _, _ in }
        private var onVisibleRecordings: VisibleRecordingsAction = { _ in }
        private var onDeleteRecordings: DeletionAction = { _ in .failed }
        private weak var downloadWebView: WKWebView?
        private var isActive = true
        private var userTimeDocumentRevision: UInt64 = 0
        private var authNavigationBarrier: UUID?
        private var authNavigationDispatchPending = false
        private var authNavigationPolicyRevision: UInt64 = 0
        private var authNavigationURL: URL?
        private weak var userTimeWebView: WKWebView?
        private var webContentProcessTerminated = false
        private(set) var pendingConfirmation: (id: UUID, alert: NSAlert, reply: (Bool) -> Void)?
        private var confirmationWindowObserver: NSObjectProtocol?
        private var confirmationKeyMonitor: Any?
        @Binding private var cabinetState: DesktopCabinetState
        @Binding private var currentRoute: URL?

        init(
            routePolicy: DesktopCabinetRoutePolicy,
            desktopHeaders: [String: String],
            cabinetState: Binding<DesktopCabinetState>,
            currentRoute: Binding<URL?>,
            navigationEventLogger: NavigationEventLogger?,
            showsAppUpdateBadge: Bool,
            onCheckForUpdates: @escaping CheckForUpdatesAction,
            onOpenMeetingDetectionSettings: @escaping OpenMeetingDetectionSettingsAction,
            notificationPresenter: DesktopNotificationPresenter = .shared,
            navigationController: EmbeddedCabinetNavigationController
        ) {
            self.routePolicy = routePolicy
            recordingSettingsBridge = EmbeddedCabinetRecordingSettingsBridge(routePolicy: routePolicy)
            hotkeySettingsBridge = EmbeddedCabinetHotkeySettingsBridge(routePolicy: routePolicy)
            agentConnectorsBridge = EmbeddedCabinetAgentConnectorsBridge(routePolicy: routePolicy)
            self.notificationPresenter = notificationPresenter
            notificationSettingsBridge = EmbeddedCabinetNotificationSettingsBridge(routePolicy: routePolicy, presenter: notificationPresenter)
            resultVisibilityBridge = EmbeddedCabinetResultVisibilityBridge(routePolicy: routePolicy)
            onboardingBridge = EmbeddedCabinetOnboardingBridge(routePolicy: routePolicy)
            self.desktopHeaders = desktopHeaders
            navigationRequestPolicy = DesktopCabinetNavigationRequestPolicy(
                routePolicy: routePolicy,
                desktopHeaders: desktopHeaders
            )
            self.navigationEventLogger = navigationEventLogger
            self.showsAppUpdateBadge = showsAppUpdateBadge
            self.onCheckForUpdates = onCheckForUpdates
            self.onOpenMeetingDetectionSettings = onOpenMeetingDetectionSettings
            self.navigationController = navigationController
            paymentNavigation = DesktopCabinetPaymentNavigation(sessionOrigin: routePolicy.cabinetBaseURL)
            _cabinetState = cabinetState
            _currentRoute = currentRoute
        }

        @MainActor
        public func update(
            showsAppUpdateBadge: Bool,
            onCheckForUpdates: @escaping CheckForUpdatesAction,
            recordingMicrophoneSettingsProvider: (() -> EmbeddedCabinetMicrophoneSettingsSnapshot?)? = nil,
            onSelectRecordingMicrophone: ((String?) -> Void)? = nil,
            recordingLocalCacheSettingsProvider: (() -> EmbeddedCabinetLocalCacheSettingsSnapshot?)? = nil,
            onOpenLocalCache: (() -> Void)? = nil,
            localRecordingRows: [EmbeddedCabinetLocalRecordingRow],
            deletionOperations: [RecordingDeletionOperation],
            recoveryRequired: Bool,
            onLocalRecordingAction: @escaping LocalRecordingAction,
            onVisibleRecordings: @escaping VisibleRecordingsAction = { _ in },
            onDeleteRecordings: @escaping DeletionAction
        ) {
            self.showsAppUpdateBadge = showsAppUpdateBadge
            self.onCheckForUpdates = onCheckForUpdates
            recordingSettingsBridge.microphoneSettingsProvider = recordingMicrophoneSettingsProvider
            recordingSettingsBridge.onSelectMicrophone = onSelectRecordingMicrophone
            recordingSettingsBridge.localCacheSettingsProvider = recordingLocalCacheSettingsProvider
            recordingSettingsBridge.onOpenLocalCache = onOpenLocalCache
            self.localRecordingRows = localRecordingRows
            self.deletionOperations = deletionOperations
            self.recoveryRequired = recoveryRequired
            self.onLocalRecordingAction = onLocalRecordingAction
            self.onVisibleRecordings = onVisibleRecordings
            self.onDeleteRecordings = onDeleteRecordings
        }

        @MainActor
        public func activate() {
            isActive = true
        }

        public func observeAuthCookies(in webView: WKWebView) {
            userTimeWebView = webView
            webView.configuration.websiteDataStore.httpCookieStore.add(self)
        }

        public func cookiesDidChange(in cookieStore: WKHTTPCookieStore) {
            // The navigation's final reconciliation owns cookie changes until it finishes.
            guard authNavigationBarrier == nil, let webView = userTimeWebView, let url = webView.url,
                  routePolicy.decision(for: url).decision == .allow else { return }
            let revision = userTimeDocumentRevision
            DesktopCabinetSessionBridge.syncAuthSessionCookies(from: webView, isCurrentDocument: { [weak self, weak webView] in
                guard let self, let webView else { return false }
                return self.isActive && self.navigationController.isAttached(to: webView)
                    && self.authNavigationBarrier == nil
                    && self.userTimeDocumentRevision == revision && webView.url == url
            })
        }

        // Begin synchronously, before WebKit may dispatch a credential-changing form.
        // Each coordinator owns its barrier; finishing one window cannot unblock another.
        func dispatchAuthNavigation(
            in webView: WKWebView, targetURL: URL?,
            decisionHandler: @escaping EmbeddedCabinetNavigationDecisionHandler,
            dispatch: @escaping @MainActor () -> Void
        ) {
            let revision = authNavigationPolicyRevision
            let previous = authNavigationBarrier
            let barrier = DesktopCabinetSessionBridge.beginNavigation()
            authNavigationBarrier = barrier
            authNavigationURL = targetURL
            authNavigationDispatchPending = true
            if let previous { DesktopCabinetSessionBridge.endNavigation(previous) }
            Task { @MainActor [weak self, weak webView] in
                await DesktopCabinetSessionBridge.drainRenewal()
                guard let self, let webView, self.isActive,
                      self.navigationController.isAttached(to: webView),
                      self.authNavigationBarrier == barrier,
                      self.authNavigationPolicyRevision == revision else {
                    decisionHandler(.cancel)
                    return
                }
                self.authNavigationDispatchPending = false
                dispatch()
            }
        }

        private func cancelAuthNavigation(in webView: WKWebView) {
            // Cancel the network writer too, before a fresh cookie snapshot can
            // release its barrier. Superseded, undispatched policies skip this.
            authContinuation = .none
            webView.stopLoading()
            finishAuthNavigation(in: webView, cancelled: true)
        }

        @discardableResult
        func finishAuthNavigation(in webView: WKWebView, expectedURL: URL? = nil, cancelled: Bool = false) -> Task<Int?, Never>? {
            guard !authNavigationDispatchPending, let barrier = authNavigationBarrier,
                  cancelled || (expectedURL ?? webView.url) == authNavigationURL else { return nil }
            let revision = userTimeDocumentRevision
            let presenter = notificationPresenter
            let authEpoch = presenter.authEpoch
            let isCurrent: @MainActor () -> Bool = { [weak self, weak webView] in
                guard let self, let webView else { return false }
                return self.isActive && self.navigationController.isAttached(to: webView)
                    && self.authNavigationBarrier == barrier && self.userTimeDocumentRevision == revision
            }
            return Task { @MainActor in
                await DesktopCabinetSessionBridge.drainRenewal()
                guard isCurrent() else { return nil }
                var reconciled = false
                return await withCheckedContinuation { continuation in
                    DesktopCabinetSessionBridge.syncAuthSessionCookies(from: webView, isCurrentDocument: {
                        reconciled = isCurrent() && presenter.authEpoch == authEpoch
                        return reconciled
                    }) { [weak self] in
                        if isCurrent(), let self {
                            self.authNavigationBarrier = nil
                            DesktopCabinetSessionBridge.endNavigation(barrier)
                            // Only our own synchronous reconciliation may change the account.
                            continuation.resume(returning: reconciled ? presenter.authEpoch : nil)
                        } else {
                            continuation.resume(returning: nil)
                        }
                    }
                }
            }
        }

        @MainActor
        public func applyUpdateVisibility(to webView: WKWebView) {
            guard !navigationController.isEffectivelyLoading else { return }
            let url = webView.url
            let generation = scriptEvaluationGeneration
            let script = EmbeddedCabinetUpdateBridge.visibilityScript(showsBadge: showsAppUpdateBadge)
            if let last = lastAppliedUpdateScript, last.url == url, last.script == script {
                return
            }
            lastAppliedUpdateScript = (url, script)
            webView.evaluateJavaScript(script) { [weak self, weak webView] _, error in
                guard error != nil else { return }
                Task { @MainActor in
                    guard let self, let webView,
                          self.scriptEvaluationGeneration == generation,
                          let current = self.lastAppliedUpdateScript,
                          current.url == url, current.script == script else { return }
                    if webView.url == url {
                        self.lastAppliedUpdateScript = nil
                    }
                }
            }
        }

        @MainActor
        public func applyLocalRecordingRows(to webView: WKWebView) {
            guard !navigationController.isEffectivelyLoading else { return }
            let url = webView.url
            let generation = scriptEvaluationGeneration
            let script = EmbeddedCabinetLocalRecordingBridge.rowsScript(localRecordingRows, operations: deletionOperations, recoveryRequired: recoveryRequired)
            if let last = lastAppliedLocalRecordingsScript, last.url == url, last.script == script {
                return
            }
            lastAppliedLocalRecordingsScript = (url, script)
            webView.evaluateJavaScript(script) { [weak self, weak webView] _, error in
                guard error != nil else { return }
                Task { @MainActor in
                    guard let self, let webView,
                          self.scriptEvaluationGeneration == generation,
                          let current = self.lastAppliedLocalRecordingsScript,
                          current.url == url, current.script == script else { return }
                    if webView.url == url {
                        self.lastAppliedLocalRecordingsScript = nil
                    }
                }
            }
        }

        @MainActor
        @discardableResult
        public func detachNavigationController(from webView: WKWebView) -> Task<Void, Never>? {
            isActive = false
            scriptEvaluationGeneration &+= 1
            lastAppliedUpdateScript = nil
            lastAppliedLocalRecordingsScript = nil
            authContinuation = .none
            onVisibleRecordings([])
            userTimeDocumentRevision &+= 1
            var cleanup: Task<Void, Never>?
            if let barrier = authNavigationBarrier {
                authNavigationBarrier = nil
                webView.stopLoading()
                cleanup = Task { @MainActor in
                    await DesktopCabinetSessionBridge.drainRenewal()
                    await withCheckedContinuation { continuation in
                        DesktopCabinetSessionBridge.syncAuthSessionCookies(from: webView, completion: {
                            DesktopCabinetSessionBridge.endNavigation(barrier)
                            continuation.resume()
                        })
                    }
                }
            }
            webView.configuration.websiteDataStore.httpCookieStore.remove(self)
            userTimeWebView = nil
            cancelJavaScriptConfirmation()
            calendarJoinBridge.invalidate()
            recordingSettingsBridge.invalidate()
            hotkeySettingsBridge.invalidate()
            agentConnectorsBridge.invalidate()
            notificationSettingsBridge.invalidate()
            resultVisibilityBridge.invalidate()
            onboardingBridge.invalidate()
            navigationController.detach(webView: webView)
            return cleanup
        }

        public func webView(
            _ webView: WKWebView,
            runJavaScriptConfirmPanelWithMessage message: String,
            initiatedByFrame frame: WKFrameInfo
        ) async -> Bool {
            await withCheckedContinuation { continuation in
                requestJavaScriptConfirmation(
                    in: webView, message: message, frameURL: frame.documentRequestURL,
                    frameIsMainFrame: frame.isMainFrame
                ) { continuation.resume(returning: $0) }
            }
        }

        func requestJavaScriptConfirmation(
            in webView: WKWebView,
            message: String,
            frameURL: URL?,
            frameIsMainFrame: Bool,
            completionHandler: @escaping (Bool) -> Void
        ) {
            guard isActive, !webContentProcessTerminated, !navigationController.isLoading,
                  navigationController.isAttached(to: webView),
                  pendingConfirmation == nil,
                  EmbeddedCabinetWebView.allowsJavaScriptConfirm(
                    webViewURL: webView.url, frameURL: frameURL,
                    frameIsMainFrame: frameIsMainFrame, routePolicy: routePolicy
                  ),
                  let window = webView.window, window.isVisible,
                  window.attachedSheet == nil
            else {
                completionHandler(false)
                return
            }
            let alert = NSAlert()
            alert.messageText = GrafL10n.tr("webview.jsConfirm.title")
            alert.informativeText = message
            alert.alertStyle = .warning
            let cancel = alert.addButton(withTitle: GrafL10n.tr("common.cancel"))
            cancel.keyEquivalent = "\r"
            alert.addButton(withTitle: GrafL10n.tr("common.continue")).keyEquivalent = ""
            alert.window.defaultButtonCell = cancel.cell as? NSButtonCell
            let id = UUID()
            pendingConfirmation = (id, alert, completionHandler)
            confirmationWindowObserver = NotificationCenter.default.addObserver(
                forName: NSWindow.willCloseNotification, object: window, queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated { self?.cancelJavaScriptConfirmation() }
            }
            alert.beginSheetModal(for: window) { [weak self] response in
                self?.finishJavaScriptConfirmation(id: id, confirmed: response == .alertSecondButtonReturn)
            }
            // AppKit assigns sheet key equivalents during presentation.
            cancel.keyEquivalent = "\r"
            // One button cannot own both Return and Escape key equivalents.
            confirmationKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                guard event.keyCode == 53,
                      let self, let pending = self.pendingConfirmation,
                      event.window === pending.alert.window
                else { return event }
                self.cancelJavaScriptConfirmation()
                return nil
            }
        }

        func cancelJavaScriptConfirmation() {
            guard let pendingConfirmation else { return }
            finishJavaScriptConfirmation(id: pendingConfirmation.id, confirmed: false)
        }

        func finishJavaScriptConfirmation(id: UUID, confirmed: Bool) {
            guard let pending = pendingConfirmation, pending.id == id else { return }
            pendingConfirmation = nil
            if let monitor = confirmationKeyMonitor {
                NSEvent.removeMonitor(monitor)
                confirmationKeyMonitor = nil
            }
            if let observer = confirmationWindowObserver {
                NotificationCenter.default.removeObserver(observer)
                confirmationWindowObserver = nil
            }
            if let window = pending.alert.window.sheetParent {
                window.endSheet(pending.alert.window)
            }
            pending.reply(confirmed)
        }

        @MainActor
        public func userContentController(
            _: WKUserContentController,
            didReceive message: WKScriptMessage
        ) {
            if message.name == EmbeddedCabinetCalendarJoinBridge.handlerName {
                guard message.frameInfo.isMainFrame,
                      let webView = message.webView, navigationController.isAttached(to: webView),
                      let sourceURL = message.frameInfo.documentRequestURL, sourceURL == webView.url,
                      routePolicy.decision(for: sourceURL).decision == .allow,
                      routePolicy.decision(for: sourceURL).route.kind == .meetingList,
                      let join = EmbeddedCabinetCalendarJoinBridge.Request.parse(message.body) else { return }
                guard EmbeddedCabinetCalendarJoinBridge.checkReadiness(
                    isReady: isActive && cabinetState == .ready && !webView.isLoading,
                    reject: {
                        webView.evaluateJavaScript("window.GRAFCalendarJoin?.reply('\(join.requestID.uuidString.lowercased())', 'cancelled')", in: nil, in: EmbeddedCabinetCalendarJoinBridge.contentWorld, completionHandler: { _ in })
                    }) else { return }
                let generation = DesktopCabinetSessionBridge.generation
                let revision = userTimeDocumentRevision
                let boundary = navigationController.sessionBoundaryID
                let origin = routePolicy.cabinetBaseURL
                let sessionToken = DesktopUploadClient.defaultAuthSessionToken(for: origin)
                let currentHeaders = desktopHeaders.filter { $0.key.caseInsensitiveCompare("X-Auth-Session") != .orderedSame }
                let client = DesktopUploadClient(baseURL: origin, headers: currentHeaders)
                let isCurrent: @MainActor @Sendable () -> Bool = { [weak self, weak webView] in
                        guard let self, let webView else { return false }
                        return self.isActive && self.cabinetState == .ready && !webView.isLoading
                            && self.navigationController.isAttached(to: webView) && webView.url == sourceURL
                            && self.userTimeDocumentRevision == revision && self.navigationController.sessionBoundaryID == boundary
                            && DesktopCabinetSessionBridge.isCurrentSession(generation)
                            && DesktopUploadClient.defaultAuthSessionToken(for: origin) == sessionToken
                }
                calendarJoinBridge.join(join, resolve: { try await client.calendarJoinTarget(eventID: $0) },
                    isCurrent: isCurrent, open: { await CalendarMeetingOpener.open($0,
                        resolveFallback: { try await client.calendarJoinTarget(eventID: join.eventID) },
                        isCurrent: isCurrent) }, reply: { [weak webView] state in
                        webView?.evaluateJavaScript("window.GRAFCalendarJoin?.reply('\(join.requestID.uuidString.lowercased())', '\(state)')", in: nil, in: EmbeddedCabinetCalendarJoinBridge.contentWorld, completionHandler: { _ in })
                    })
                return
            }
            if message.name == EmbeddedCabinetAppearanceBridge.messageHandlerName {
                guard isActive, message.frameInfo.isMainFrame,
                      let webView = message.webView, navigationController.isAttached(to: webView),
                      let sourceURL = message.frameInfo.documentRequestURL,
                      sourceURL == webView.url,
                      routePolicy.decision(for: sourceURL).decision == .allow,
                      let theme = message.body as? String, ["light", "dark", "system"].contains(theme)
                else { return }
                NSApplication.shared.appearance = theme == "system" ? nil
                    : NSAppearance(named: theme == "dark" ? .darkAqua : .aqua)
                return
            }
            if message.name == EmbeddedCabinetLocalRecordingBridge.messageHandlerName {
                guard isActive, message.frameInfo.isMainFrame,
                      let webView = message.webView, navigationController.isAttached(to: webView),
                      let sourceURL = message.frameInfo.documentRequestURL, sourceURL == webView.url,
                      routePolicy.decision(for: sourceURL).decision == .allow else { return }
                let route = routePolicy.decision(for: sourceURL).route
                guard [.meetingList, .meetingDetail].contains(route.kind) else { return }
                if let ids = EmbeddedCabinetLocalRecordingBridge.visibleItemIDs(from: message.body, rows: localRecordingRows, route: route) {
                    onVisibleRecordings(ids)
                } else if let selection = EmbeddedCabinetDeletionSelection.parse(message.body, rows: localRecordingRows) {
                    guard route.kind == .meetingList || (selection.localIDs.isEmpty && selection.meetingIDs == [route.meetingId].compactMap { $0 }) else { return }
                    Task { @MainActor in
                        let result = await onDeleteRecordings(selection)
                        guard let data = try? JSONEncoder().encode(result),
                              let payload = String(data: data, encoding: .utf8) else { return }
                        guard isActive, webView.url == sourceURL else { return }
                        webView.evaluateJavaScript("window.GRAFLocalRecordings?.deletionCompleted('\(selection.requestID.uuidString.lowercased())', \(payload))", completionHandler: nil)
                    }
                } else if let action = EmbeddedCabinetLocalRecordingBridge.allowedAction(from: message.body, rows: localRecordingRows, route: route) {
                    onLocalRecordingAction(action.action, action.id)
                }
                return
            }
            if message.name == EmbeddedCabinetQuitBridge.messageHandlerName {
                guard
                    isActive,
                    EmbeddedCabinetQuitBridge.isAllowedMessageBody(message.body),
                    message.frameInfo.isMainFrame,
                    let sourceURL = message.frameInfo.documentRequestURL,
                    routePolicy.decision(for: sourceURL).decision == .allow
                else {
                    return
                }
                NSApp.terminate(nil)
                return
            }
            guard
                isActive,
                message.name == EmbeddedCabinetUpdateBridge.messageHandlerName,
                EmbeddedCabinetUpdateBridge.isAllowedMessageBody(message.body),
                message.frameInfo.isMainFrame,
                let sourceURL = message.frameInfo.documentRequestURL,
                routePolicy.decision(for: sourceURL).decision == .allow
            else {
                return
            }
            onCheckForUpdates()
        }

        @MainActor
        public func webView(
            _ webView: WKWebView,
            decidePolicyFor navigationAction: WKNavigationAction,
            decisionHandler: @escaping EmbeddedCabinetNavigationDecisionHandler
        ) {
            if navigationAction.targetFrame?.isMainFrame != false,
               navigationAction.navigationType == .backForward || navigationAction.navigationType == .reload {
                Task { @MainActor in
                    guard await EmbeddedCabinetWebView.prepareSettingsToLeave(in: webView) else {
                        decisionHandler(.cancel)
                        return
                    }
                    self.decideNavigationPolicy(webView, action: navigationAction, decisionHandler: decisionHandler)
                }
            } else {
                decideNavigationPolicy(webView, action: navigationAction, decisionHandler: decisionHandler)
            }
        }

        @MainActor
        private func decideNavigationPolicy(
            _ webView: WKWebView,
            action navigationAction: WKNavigationAction,
            decisionHandler: @escaping EmbeddedCabinetNavigationDecisionHandler
        ) {
            guard navigationController.isAttached(to: webView) else {
                decisionHandler(.cancel)
                return
            }
            if navigationAction.targetFrame?.isMainFrame != false {
                authNavigationPolicyRevision &+= 1
                if authNavigationDispatchPending {
                    authNavigationDispatchPending = false
                    finishAuthNavigation(in: webView, cancelled: true)
                }
                cancelJavaScriptConfirmation()
            }
            guard let url = navigationAction.request.url else {
                cabinetState = .malformedResponse
                cancelAuthNavigation(in: webView)
                decisionHandler(.cancel)
                return
            }
            if url.scheme?.lowercased() == "about" {
                if navigationAction.targetFrame?.isMainFrame != false {
                    dispatchAuthNavigation(in: webView, targetURL: url, decisionHandler: decisionHandler) { [self] in
                        authContinuation = .none
                        decisionHandler(.allow)
                    }
                } else { decisionHandler(.allow) }
                return
            }
            if routePolicy.decision(for: url).route.kind == .artifactDownload,
               !EmbeddedCabinetWebView.allowsArtifactDownload(
                   targetURL: url,
                   sourceURL: artifactSourceURL(
                       for: navigationAction,
                       webViewURL: webView.url
                   ),
                   sourceIsMainFrame: navigationAction.sourceFrame.isMainFrame,
                   routePolicy: routePolicy
               ) {
                navigationController.cancelPendingNavigation(webView: webView)
                cancelAuthNavigation(in: webView)
                cabinetState = .blockedRoute
                decisionHandler(.cancel)
                return
            }
            if EmbeddedCabinetWebView.allowsBlobDownload(
                requested: navigationAction.shouldPerformDownload,
                targetURL: url,
                sourceURL: navigationAction.sourceFrame.documentRequestURL,
                sourceIsMainFrame: navigationAction.sourceFrame.isMainFrame,
                routePolicy: routePolicy
            ) {
                decisionHandler(.download)
                return
            }
            if navigationAction.targetFrame?.isMainFrame == false {
                // 3-D Secure may run in a cross-origin iframe. Keep the normal
                // same-origin rule, but permit HTTPS payment subframes only
                // after the exact provider handoff opened a live chain.
                guard Self.allowsPaymentSubframeNavigation(
                    to: url,
                    routePolicy: routePolicy,
                    paymentNavigation: paymentNavigation
                ) else {
                    decisionHandler(.cancel)
                    return
                }
                decisionHandler(.allow)
                return
            }

            if navigationAction.navigationType == .backForward,
               (!EmbeddedCabinetNavigationPolicy.isSafeHistoryRequest(navigationAction.request, routePolicy: routePolicy)
                || !navigationController.shouldAllowBackForwardNavigation(to: url, in: webView)) {
                navigationController.cancelControllerNavigationIfPending(webView: webView)
                decisionHandler(.cancel)
                return
            }
            if navigationAction.navigationType == .reload,
               !navigationController.shouldAllowReload(in: webView) {
                navigationController.cancelControllerNavigationIfPending(webView: webView)
                decisionHandler(.cancel)
                return
            }

            let nextAuthContinuation = continuation(for: navigationAction, in: webView)
            navigationController.observeNavigationRequest(
                navigationAction.request,
                webView: webView,
                allowExternalAuthProvider: nextAuthContinuation != .none
            )

            let paymentChainActive = paymentNavigation.externalProviderNavigationAllowed()
            let startsPaymentChain = isCabinetBillingRoute(webView.url)
                || isCabinetBillingRoute(navigationAction.sourceFrame.documentRequestURL)
            let decision = routePolicy.decision(
                for: url,
                allowExternalAuthProvider: nextAuthContinuation != .none,
                allowExternalPaymentProvider: paymentChainActive,
                allowExternalPaymentProviderHandoff: startsPaymentChain
            )
            // Handing the web view over from a cabinet billing page is the only
            // way into a payment confirmation chain. Capture it here, before the
            // deferred dispatch, because by then WebKit may already own a newer
            // document URL.
            if decision.decision == .allow,
               decision.route.kind == .meetingDetectionSettings {
                navigationController.cancelPendingNavigation(webView: webView)
                cancelAuthNavigation(in: webView)
                guard isActive, routePolicy.allowsNativeSettings(
                    from: navigationAction.sourceFrame.documentRequestURL,
                    sourceIsMainFrame: navigationAction.sourceFrame.isMainFrame,
                    targetIsMainFrame: navigationAction.targetFrame?.isMainFrame == true,
                    sessionReady: cabinetState == .ready
                ), routePolicy.allowsNativeSettings(from: webView.url, sourceIsMainFrame: true,
                    targetIsMainFrame: true, sessionReady: true) else {
                    decisionHandler(.cancel)
                    return
                }
                onOpenMeetingDetectionSettings()
                decisionHandler(.cancel)
                return
            }
            switch decision.decision {
            case .allow:
                dispatchAuthNavigation(in: webView, targetURL: url, decisionHandler: decisionHandler) { [self] in
                    let chainStillAllowsExternal = paymentNavigation.externalProviderNavigationAllowed()
                    let refreshedDecision = routePolicy.decision(
                        for: url,
                        allowExternalAuthProvider: nextAuthContinuation != .none,
                        allowExternalPaymentProvider: chainStillAllowsExternal,
                        allowExternalPaymentProviderHandoff: startsPaymentChain
                    )
                    guard refreshedDecision.decision == .allow else {
                        paymentNavigation = paymentNavigation.stopped()
                        decisionHandler(.cancel)
                        return
                    }
                    if decision.route.kind == .external {
                        paymentNavigation = paymentNavigation.begin(
                            isBillingCheckoutDocument: startsPaymentChain,
                            destination: url
                        )
                    }
                    authContinuation = nextAuthContinuation
                    let effectiveNavigationRequestPolicy: DesktopCabinetNavigationRequestPolicy = {
                        guard !desktopHeaders.isEmpty else { return navigationRequestPolicy }
                        let hasLocaleHeader = desktopHeaders.keys.contains {
                            $0.caseInsensitiveCompare("X-GRAF-Locale") == .orderedSame ||
                                $0.caseInsensitiveCompare("X-GRAF-Client") == .orderedSame
                        }
                        var updatedHeaders = desktopHeaders
                        if hasLocaleHeader {
                            // Deduplicate case-insensitively to prevent reload loops and advertise the
                            // real macOS system locale so switching back to Auto never sends stale manual state.
                            updatedHeaders = updatedHeaders.filter {
                                $0.key.caseInsensitiveCompare("X-GRAF-Locale") != .orderedSame &&
                                    $0.key.caseInsensitiveCompare("Accept-Language") != .orderedSame
                            }
                            let systemLocaleTag = GrafLocale.resolveFromPreferredLanguages(Locale.preferredLanguages).bcp47
                            updatedHeaders["X-GRAF-Locale"] = systemLocaleTag
                            updatedHeaders["Accept-Language"] = systemLocaleTag
                        }
                        return DesktopCabinetNavigationRequestPolicy(
                            routePolicy: routePolicy,
                            desktopHeaders: updatedHeaders
                        )
                    }()
                    switch effectiveNavigationRequestPolicy.decision(
                        forNavigationRequest: navigationAction.request,
                        isForMainFrame: navigationAction.targetFrame?.isMainFrame != false
                    ) {
                    case .allow:
                        break
                    case let .reload(reloadedRequest):
                        if decision.route.kind != .artifactDownload {
                            cabinetState = .loading
                            trackPendingRoute(reloadedRequest, webView: webView)
                            navigationController.observeNavigationRequest(
                                reloadedRequest,
                                webView: webView,
                                allowExternalAuthProvider: nextAuthContinuation != .none
                            )
                        }
                        guard let replacementNavigation = webView.load(reloadedRequest) else {
                            navigationController.navigationDidCancel(
                                webView: webView,
                                expectedURL: reloadedRequest.url
                            )
                            cancelAuthNavigation(in: webView)
                            decisionHandler(.cancel)
                            return
                        }
                        navigationController.navigationDidStart(
                            webView: webView,
                            navigation: replacementNavigation,
                            targetURL: reloadedRequest.url,
                            controllerInitiated: true
                        )
                        decisionHandler(.cancel)
                        return
                    }
                    if decision.route.kind != .artifactDownload {
                        cabinetState = .loading
                        trackPendingRoute(navigationAction.request, webView: webView)
                    }
                    decisionHandler(.allow)
                }
            case .openExternally:
                authContinuation = .none
                navigationController.clearPendingNavigation(webView: webView)
                guard let sanitizedURL = routePolicy.sanitizedExternalURL(for: url) else {
                    cabinetState = .blockedRoute
                    cancelAuthNavigation(in: webView)
                    decisionHandler(.cancel)
                    return
                }
                cancelAuthNavigation(in: webView)
                decisionHandler(.cancel)
                NSWorkspace.shared.open(sanitizedURL)
            case .blockWithMessage:
                authContinuation = .none
                navigationController.cancelPendingNavigation(webView: webView)
                cabinetState = .blockedRoute
                cancelAuthNavigation(in: webView)
                decisionHandler(.cancel)
            }
        }

        @MainActor
        public func webView(
            _ webView: WKWebView,
            navigationAction: WKNavigationAction,
            didBecome download: WKDownload
        ) {
            guard navigationController.isAttached(to: webView) else { return }
            downloadWebView = webView
            download.delegate = self
            if navigationController.navigationDidFinish(
                webView: webView,
                expectedURL: navigationAction.request.url
            ) {
                authContinuation = .none
                finishAuthNavigation(in: webView, expectedURL: navigationAction.request.url)
            }
        }

        @MainActor
        public func webView(
            _ webView: WKWebView,
            navigationResponse: WKNavigationResponse,
            didBecome download: WKDownload
        ) {
            guard navigationController.isAttached(to: webView) else { return }
            downloadWebView = webView
            download.delegate = self
            if navigationController.navigationDidFinish(
                webView: webView,
                expectedURL: navigationResponse.response.url
            ) {
                authContinuation = .none
                finishAuthNavigation(in: webView, expectedURL: navigationResponse.response.url)
            }
        }

        @MainActor
        public func download(
            _ download: WKDownload,
            decideDestinationUsing _: URLResponse,
            suggestedFilename: String,
            completionHandler: @escaping EmbeddedCabinetDownloadCompletionHandler
        ) {
            guard isActive else {
                completionHandler(nil)
                return
            }
            let panel = NSSavePanel()
            panel.nameFieldStringValue = EmbeddedCabinetWebView.safeDownloadFilename(
                suggestedFilename
            )
            panel.canCreateDirectories = true
            panel.isExtensionHidden = false
            panel.title = GrafL10n.tr("webview.savePanel.title")
            panel.message = GrafL10n.tr("webview.savePanel.message")
            panel.prompt = GrafL10n.tr("webview.savePanel.prompt")
            let hostWebView = downloadWebView
            let hostWindow = hostWebView?.window
            downloadWebView = nil
            let finish: (NSApplication.ModalResponse) -> Void = { [weak self, weak hostWebView, weak hostWindow] response in
                guard let self, self.isActive else {
                    completionHandler(nil)
                    return
                }
                let destination = EmbeddedCabinetWebView.nativeSaveDestination(
                    response: response,
                    selectedURL: panel.url
                )
                if destination == nil {
                    self.logNavigationEvent(
                        "cabinet_download_cancelled",
                        detail: "result=cancelled"
                    )
                } else {
                    self.logNavigationEvent("cabinet_download_started", detail: "result=started")
                }
                completionHandler(destination)
                // AppKit finishes dismissing the sheet before the next main-queue turn.
                DispatchQueue.main.async { [weak self, weak hostWebView, weak hostWindow] in
                    guard let self, self.isActive else { return }
                    self.navigationController.restoreFocusAfterNativePanel(webView: hostWebView, in: hostWindow)
                }
            }
            if let window = hostWindow {
                panel.beginSheetModal(for: window, completionHandler: finish)
            } else {
                panel.begin(completionHandler: finish)
            }
        }

        @MainActor
        public func downloadDidFinish(_: WKDownload) {
            guard isActive else { return }
            logNavigationEvent("cabinet_download_finished", detail: "result=completed")
        }

        @MainActor
        public func download(
            _: WKDownload,
            didFailWithError error: Error,
            resumeData _: Data?
        ) {
            guard isActive else { return }
            let nsError = error as NSError
            if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled {
                return
            }
            logNavigationEvent(
                "cabinet_download_failed",
                detail: "domain=\(sanitized(nsError.domain)) code=\(nsError.code)"
            )
        }

        @MainActor
        public func webView(
            _ webView: WKWebView,
            runOpenPanelWith parameters: WKOpenPanelParameters,
            initiatedByFrame: WKFrameInfo,
            completionHandler: @escaping EmbeddedCabinetOpenPanelCompletionHandler
        ) {
            guard isActive, navigationController.isAttached(to: webView) else {
                completionHandler(nil)
                return
            }
            guard EmbeddedCabinetWebView.allowsFilePicker(
                webViewURL: webView.url,
                frameURL: initiatedByFrame.documentRequestURL,
                frameIsMainFrame: initiatedByFrame.isMainFrame,
                routePolicy: routePolicy
            ) else {
                completionHandler(nil)
                return
            }
            let panel = NSOpenPanel()
            panel.canChooseFiles = true
            panel.canChooseDirectories = false
            panel.allowsMultipleSelection = false
            panel.canCreateDirectories = false
            panel.resolvesAliases = true
            panel.title = GrafL10n.tr("webview.openPanel.title")
            panel.message = GrafL10n.tr("webview.openPanel.message")
            panel.prompt = GrafL10n.tr("webview.openPanel.prompt")

            let complete: (NSApplication.ModalResponse) -> Void = { [weak self] response in
                guard let self, self.isActive else {
                    completionHandler(nil)
                    return
                }
                guard response == .OK else {
                    completionHandler(nil)
                    return
                }
                let urls = Array(panel.urls.prefix(1))
                completionHandler(urls.isEmpty ? nil : urls)
            }

            if let window = webView.window {
                panel.beginSheetModal(for: window, completionHandler: complete)
            } else {
                complete(panel.runModal())
            }
        }

        @MainActor
        public func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
            scriptEvaluationGeneration &+= 1
            lastAppliedUpdateScript = nil
            lastAppliedLocalRecordingsScript = nil
            navigationController.navigationDidCommit(webView: webView, navigation: navigation)
        }

        @MainActor
        public func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            guard navigationController.isAttached(to: webView) else { return }
            guard navigationController.navigationDidFinish(webView: webView, navigation: navigation,
                confirmsDocument: true, preservingProviderLink: authContinuation == .providerLink) else { return }
            let authNavigation = finishAuthNavigation(in: webView)
            guard let url = webView.url else {
                return
            }
            let routeDecision = routePolicy.decision(
                for: url,
                allowExternalAuthProvider: authContinuation != .none,
                allowExternalPaymentProvider: paymentNavigation.externalProviderNavigationAllowed()
            )
            if paymentNavigation.isActive, paymentNavigation.report(loadedURL: url) == .stopSession {
                paymentNavigation = paymentNavigation.stopped()
                logNavigationEvent("cabinet_payment_chain_finished", detail: urlLogDetail(url))
            }
            guard routeDecision.decision == .allow else {
                return
            }
            if routeDecision.route.kind == .external {
                // Provider pages keep WebKit in charge of the chain; they must
                // not become the workspace document or the SwiftUI route.
                return
            }
            if routeDecision.route.kind == .artifactDownload {
                // A successful artifact response must never become the
                // workspace document or overwrite the last useful route.
                return
            }
            if routeDecision.route.kind == .meetingDetail {
                // Пользователь открыл результат встречи во встроенном кабинете:
                // это настоящий путь просмотра результата (FR-021).
                NotificationCenter.default.post(
                    name: .twoBrainRecDesktopCabinetDidShowMeetingDetail,
                    object: nil,
                    userInfo: ["meetingId": routeDecision.route.meetingId ?? ""]
                )
            }
            let linkingDocument = authContinuation == .providerLink
                && [.authProvider, .authCallback].contains(routeDecision.route.kind)
            let finishedState: DesktopCabinetState = linkingDocument ? .ready
                : EmbeddedCabinetWebView.finishedState(for: routeDecision.route.kind)
            if EmbeddedCabinetNavigationPolicy.isSafeDocument(url, routePolicy: routePolicy) {
                authContinuation = .none
            }
            webContentProcessTerminated = false
            synchronizeUserTime(from: webView, url: url, after: authNavigation)
            if EmbeddedCabinetWebView.shouldTrackSwiftUIRequestIdentity(for: routeDecision.route.kind, url: url),
               let container = webView.superview as? WebViewContainer {
                // Transient auth pages must not replace the stable SwiftUI
                // request while WebKit owns the continuation.
                container.lastLoadedRequestIdentity = EmbeddedCabinetWebView.loadIdentity(url: url)
            }
            if EmbeddedCabinetWebView.shouldTrackSwiftUIRequestIdentity(for: routeDecision.route.kind, url: url) {
                currentRoute = EmbeddedCabinetWebView.trackedRoute(current: currentRoute, loaded: url)
            }
            cabinetState = finishedState
            // SwiftUI uses the boundary as the WebView identity. Publish it only
            // after the final route, request identity and presentation are saved.
            navigationController.commitPendingSessionBoundary(webView: webView)
            applyUpdateVisibility(to: webView)
            applyLocalRecordingRows(to: webView)
            recordingSettingsBridge.activate(webView)
            hotkeySettingsBridge.activate(webView)
            agentConnectorsBridge.activate(webView)
            logNavigationEvent(
                "cabinet_navigation_finished",
                detail: "state=\(finishedState.rawValue) \(urlLogDetail(url))"
            )
        }

        private func synchronizeUserTime(from webView: WKWebView, url: URL, after authNavigation: Task<Int?, Never>?) {
            let documentRevision = userTimeDocumentRevision
            let isCurrentDocument: @MainActor () -> Bool = { [weak self, weak webView] in
                guard let self, let webView else { return false }
                return self.isActive && self.navigationController.isAttached(to: webView)
                    && self.userTimeDocumentRevision == documentRevision && webView.url == url
            }
            let synchronize: @MainActor () -> Void = { [weak self, weak webView] in
                guard let self, let webView, isCurrentDocument() else { return }
                self.onboardingBridge.activate(webView)
                self.resultVisibilityBridge.activate(webView, isCurrentDocument: { [weak self, weak webView] in
                    guard let self, let webView else { return false }
                    return self.isActive && !self.webContentProcessTerminated
                        && self.navigationController.isAttached(to: webView) && !self.navigationController.isLoading
                        && self.userTimeDocumentRevision == documentRevision
                })
                // Preferences belong to the authenticated document, after cookie reconciliation.
                if EmbeddedCabinetNotificationSettingsBridge.isSettingsURL(url, policy: self.routePolicy) {
                    let authEpoch = self.notificationPresenter.authEpoch
                    Task { @MainActor [weak self, weak webView] in
                        guard let self, let webView else { return }
                        await self.notificationSettingsBridge.activateAfterRefreshingContext(
                            webView, expectedAuthEpoch: authEpoch, isCurrentDocument: isCurrentDocument
                        )
                    }
                }
                if DesktopLocaleContext.canRead(from: url, routePolicy: self.routePolicy) {
                    webView.evaluateJavaScript(DesktopLocaleContext.documentScript) { body, error in
                        guard isCurrentDocument(), error == nil,
                              let fields = body as? [String: String],
                              fields["documentURL"].flatMap(URL.init(string:)) == url else { return }
                        DesktopLocaleContext.shared.update(from: fields, origin: url, routePolicy: self.routePolicy)
                    }
                }
                guard DesktopUserTimeContext.canRead(from: url, routePolicy: self.routePolicy) else {
                    DesktopUserTimeContext.shared.reset()
                    return
                }
                let contextRevision = DesktopUserTimeContext.shared.revision
                webView.evaluateJavaScript(DesktopUserTimeContext.documentScript) { body, error in
                    guard isCurrentDocument(), error == nil,
                          let fields = body as? [String: String],
                          fields["documentURL"].flatMap(URL.init(string:)) == url else { return }
                    DesktopUserTimeContext.shared.update(from: fields, origin: url, expectedRevision: contextRevision)
                }
            }
            if let authNavigation {
                Task { @MainActor [weak self] in
                    guard let authEpoch = await authNavigation.value,
                          let self, isCurrentDocument(), self.notificationPresenter.authEpoch == authEpoch else { return }
                    synchronize()
                }
            } else {
                DesktopCabinetSessionBridge.syncAuthSessionCookies(
                    from: webView, isCurrentDocument: isCurrentDocument, completion: synchronize
                )
            }
        }

        @MainActor
        public func webView(
            _ webView: WKWebView,
            decidePolicyFor navigationResponse: WKNavigationResponse,
            decisionHandler: @escaping EmbeddedCabinetNavigationResponseDecisionHandler
        ) {
            guard navigationController.isAttached(to: webView) else {
                decisionHandler(.cancel)
                return
            }
            switch DesktopCabinetNavigationResponsePolicy(routePolicy: routePolicy).decision(
                forNavigationResponse: navigationResponse.response,
                isForMainFrame: navigationResponse.isForMainFrame
            ) {
            case .allow:
                decisionHandler(.allow)
            case .download:
                if navigationController.navigationDidFinish(
                    webView: webView,
                    expectedURL: navigationResponse.response.url
                ) {
                    authContinuation = .none
                    finishAuthNavigation(in: webView, expectedURL: navigationResponse.response.url)
                }
                logNavigationEvent(
                    "cabinet_download_response",
                    detail: responseLogDetail(navigationResponse.response, state: .ready)
                )
                decisionHandler(.download)
            case .cancelResource:
                if navigationController.navigationDidFinish(
                    webView: webView,
                    expectedURL: navigationResponse.response.url
                ) {
                    authContinuation = .none
                    finishAuthNavigation(in: webView, expectedURL: navigationResponse.response.url)
                }
                logNavigationEvent(
                    "cabinet_download_response_blocked",
                    detail: responseLogDetail(navigationResponse.response, state: cabinetState)
                )
                decisionHandler(.cancel)
            case let .cancel(state):
                guard navigationController.navigationDidCancel(
                    webView: webView, expectedURL: navigationResponse.response.url
                ) else { decisionHandler(.cancel); return }
                authContinuation = .none
                finishAuthNavigation(in: webView, expectedURL: navigationResponse.response.url)
                cancelJavaScriptConfirmation()
                if navigationResponse.isForMainFrame {
                    paymentNavigation = paymentNavigation.stopped()
                }
                if state == .expiredSession || state == .workspaceReselectionRequired {
                    DesktopUserTimeContext.shared.reset()
                    navigationController.markSessionExpired(webView: webView)
                }
                cabinetState = state
                logNavigationEvent(
                    "cabinet_navigation_response_blocked",
                    detail: responseLogDetail(navigationResponse.response, state: state)
                )
                decisionHandler(.cancel)
            }
        }

        @MainActor
        public func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            guard navigationController.isAttached(to: webView) else { return }
            let failedURL = (error as NSError).userInfo[NSURLErrorFailingURLErrorKey] as? URL
                ?? navigationController.activeNavigationURL
            guard navigationController.navigationDidFail(webView: webView, navigation: navigation, error: error) else { return }
            let authNavigation = finishAuthNavigation(in: webView, expectedURL: failedURL)
            authContinuation = .none
            paymentNavigation = paymentNavigation.stopped()
            cancelJavaScriptConfirmation()
            transitionAfterNavigationFailure(error, webView: webView, phase: "committed", after: authNavigation)
        }

        @MainActor
        public func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            guard navigationController.isAttached(to: webView) else { return }
            let failedURL = (error as NSError).userInfo[NSURLErrorFailingURLErrorKey] as? URL
                ?? navigationController.activeNavigationURL
            guard navigationController.navigationDidFail(webView: webView, navigation: navigation, error: error) else { return }
            let authNavigation = finishAuthNavigation(in: webView, expectedURL: failedURL)
            authContinuation = .none
            paymentNavigation = paymentNavigation.stopped()
            cancelJavaScriptConfirmation()
            transitionAfterNavigationFailure(error, webView: webView, phase: "provisional", after: authNavigation)
        }

        @MainActor
        public func webView(_ webView: WKWebView, didReceiveServerRedirectForProvisionalNavigation navigation: WKNavigation!) {
            navigationController.navigationDidRedirect(webView: webView, navigation: navigation)
        }

        @MainActor
        public func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
            guard navigationController.isAttached(to: webView) else { return }
            onVisibleRecordings([])
            calendarJoinBridge.invalidate()
            recordingSettingsBridge.invalidate()
            hotkeySettingsBridge.invalidate()
            agentConnectorsBridge.invalidate()
            notificationSettingsBridge.invalidate()
            resultVisibilityBridge.invalidate()
            userTimeDocumentRevision &+= 1
            if let url = webView.url,
               [.authLogin, .authSignup, .authCallback, .authProvider].contains(routePolicy.decision(for: url).route.kind) {
                DesktopUserTimeContext.shared.reset()
            }
            navigationController.navigationDidStart(webView: webView, navigation: navigation)
            cancelJavaScriptConfirmation()
        }

        public func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            guard navigationController.isAttached(to: webView) else { return }
            onVisibleRecordings([])
            webContentProcessTerminated = true
            authContinuation = .none
            calendarJoinBridge.invalidate()
            recordingSettingsBridge.invalidate()
            hotkeySettingsBridge.invalidate()
            agentConnectorsBridge.invalidate()
            notificationSettingsBridge.invalidate()
            resultVisibilityBridge.invalidate()
            paymentNavigation = paymentNavigation.stopped()
            cancelJavaScriptConfirmation()
            navigationController.cancelPendingNavigation(webView: webView)
            finishAuthNavigation(in: webView, cancelled: true)
            cabinetState = .malformedResponse
        }

        private func transitionAfterNavigationFailure(_ error: Error, webView: WKWebView, phase: String, after authNavigation: Task<Int?, Never>?) {
            let previousState = cabinetState
            let failureState = DesktopCabinetState.state(forNavigationError: error, currentState: cabinetState)
            // This current navigation has terminated; a replacement's stale
            // callbacks were rejected before reaching this method.
            let restoresFinishedDocument = phase == "provisional" && failureState == .loading
                && navigationController.canRestoreFinishedDocument(in: webView)
            let nextState: DesktopCabinetState
            if restoresFinishedDocument, let url = webView.url {
                currentRoute = EmbeddedCabinetWebView.trackedRoute(current: currentRoute, loaded: url)
                if let container = webView.superview as? WebViewContainer {
                    container.lastLoadedRequestIdentity = EmbeddedCabinetWebView.loadIdentity(url: url)
                }
                nextState = EmbeddedCabinetWebView.finishedState(for: routePolicy.decision(for: url).route.kind)
            } else {
                nextState = failureState == .loading ? .malformedResponse : failureState
            }
            cabinetState = nextState
            if restoresFinishedDocument, let url = webView.url {
                recordingSettingsBridge.activate(webView)
                hotkeySettingsBridge.activate(webView)
                agentConnectorsBridge.activate(webView)
                synchronizeUserTime(from: webView, url: url, after: authNavigation)
            }
            if nextState == .expiredSession || nextState == .workspaceReselectionRequired {
                DesktopUserTimeContext.shared.reset()
                navigationController.markSessionExpired(webView: webView)
            }
            logNavigationEvent(
                "cabinet_navigation_failed",
                detail: errorLogDetail(error, webViewURL: webView.url, phase: phase, from: previousState, to: nextState)
            )
        }

        private func logNavigationEvent(_ event: String, detail: String) {
            navigationEventLogger?(event, detail)
        }

        private func trackPendingRoute(_ request: URLRequest, webView: WKWebView) {
            guard let url = request.url else { return }
            let routeKind = routePolicy.decision(
                for: url,
                allowExternalAuthProvider: authContinuation != .none,
                allowExternalPaymentProvider: paymentNavigation.externalProviderNavigationAllowed()
            ).route.kind
            guard routeKind != .external else { return }
            if EmbeddedCabinetWebView.shouldTrackSwiftUIRequestIdentity(
                for: routeKind,
                request: request
            ) {
                currentRoute = url
                if let container = webView.superview as? WebViewContainer {
                    // SwiftUI rebuilds the request from the route as a GET.
                    // Keep its identity in sync so the in-flight WebKit
                    // navigation is not started a second time by updateNSView.
                    container.lastLoadedRequestIdentity = EmbeddedCabinetWebView.loadIdentity(url: url)
                }
            }
        }

        private func responseLogDetail(_ response: URLResponse, state: DesktopCabinetState) -> String {
            guard let httpResponse = response as? HTTPURLResponse else {
                return "state=\(state.rawValue) response=non_http"
            }
            return [
                "state=\(state.rawValue)",
                "status=\(httpResponse.statusCode)",
                urlLogDetail(httpResponse.url)
            ].joined(separator: " ")
        }

        private func errorLogDetail(
            _ error: Error,
            webViewURL: URL?,
            phase: String,
            from previousState: DesktopCabinetState,
            to nextState: DesktopCabinetState
        ) -> String {
            let nsError = error as NSError
            let failingURL = (nsError.userInfo[NSURLErrorFailingURLErrorKey] as? URL) ?? webViewURL
            return [
                "phase=\(phase)",
                "domain=\(sanitized(nsError.domain))",
                "code=\(nsError.code)",
                "from=\(previousState.rawValue)",
                "to=\(nextState.rawValue)",
                urlLogDetail(failingURL)
            ].joined(separator: " ")
        }

        private func urlLogDetail(_ url: URL?) -> String {
            guard let url else {
                return "scheme=none host=none routeKind=unknown"
            }
            let decision = routePolicy.decision(for: url)
            return [
                "scheme=\(sanitized(url.scheme ?? "none"))",
                "host=\(sanitized(url.host ?? "none"))",
                "routeKind=\(decision.route.kind.rawValue)"
            ].joined(separator: " ")
        }

        private func sanitized(_ value: String) -> String {
            value
                .replacingOccurrences(of: " ", with: "_")
                .replacingOccurrences(of: "\n", with: "_")
                .replacingOccurrences(of: "\r", with: "_")
        }

        private func isAuthRoute(_ url: URL?) -> Bool {
            guard let url else { return false }
            let decision = routePolicy.decision(for: url, allowExternalAuthProvider: authContinuation != .none)
            return [
                .authLogin,
                .authSignup,
                .authProvider,
                .authCallback
            ].contains(decision.route.kind)
        }

        private func artifactSourceURL(
            for navigationAction: WKNavigationAction,
            webViewURL: URL?
        ) -> URL? {
            if let sourceURL = navigationAction.sourceFrame.documentRequestURL {
                let sourceDecision = routePolicy.decision(for: sourceURL)
                if sourceDecision.decision == .allow,
                   sourceDecision.route.kind == .meetingDetail {
                    return sourceURL
                }
            }
            if let webViewURL {
                let documentDecision = routePolicy.decision(for: webViewURL)
                if documentDecision.decision == .allow,
                   documentDecision.route.kind == .meetingDetail {
                    return webViewURL
                }
            }
            return nil
        }

        private func continuation(for action: WKNavigationAction, in webView: WKWebView) -> AuthContinuation {
            guard let url = action.request.url else { return .none }
            let kind = routePolicy.decision(for: url, allowExternalAuthProvider: authContinuation != .none).route.kind
            if Self.allowsProviderLinkStart(request: action.request,
                sourceURL: action.sourceFrame.documentRequestURL,
                sourceIsMainFrame: action.sourceFrame.isMainFrame,
                targetIsMainFrame: action.targetFrame?.isMainFrame == true,
                documentURL: webView.url,
                documentIsAuthenticated: cabinetState == .ready && navigationController.canRestoreFinishedDocument(in: webView),
                routePolicy: routePolicy) {
                return .providerLink
            }
            if EmbeddedCabinetNavigationPolicy.isSafeDocument(url, routePolicy: routePolicy) { return .none }
            if authContinuation != .none, [.authLogin, .authSignup, .authProvider, .authCallback].contains(kind) {
                return authContinuation
            }
            if routePolicy.sharesSessionOrigin(with: url), isAuthRoute(webView.url),
               let source = action.sourceFrame.documentRequestURL,
               routePolicy.sharesSessionOrigin(with: source),
               [.authLogin, .authSignup].contains(routePolicy.decision(for: source).route.kind),
               [.authLogin, .authSignup, .authProvider, .authCallback].contains(kind) {
                return .primarySignIn
            }
            return .none
        }

        nonisolated static func allowsProviderLinkStart(
            request: URLRequest, sourceURL: URL?, sourceIsMainFrame: Bool,
            targetIsMainFrame: Bool, documentURL: URL?, documentIsAuthenticated: Bool,
            routePolicy: DesktopCabinetRoutePolicy
        ) -> Bool {
            guard documentIsAuthenticated, sourceIsMainFrame, targetIsMainFrame,
                  let url = request.url, let sourceURL, let documentURL,
                  sourceURL == documentURL, routePolicy.sharesSessionOrigin(with: documentURL),
                  routePolicy.decision(for: documentURL).route.kind == .settings,
                  (request.httpMethod ?? "GET").uppercased() == "POST",
                  routePolicy.sharesSessionOrigin(with: url),
                  routePolicy.decision(for: url).route.kind == .authProvider,
                  let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
                  parts.query == nil, parts.fragment == nil,
                  parts.percentEncodedPath == url.path,
                  !parts.percentEncodedPath.contains("//"),
                  url.path.hasPrefix("/desktop/settings/provider-links/"), url.path.hasSuffix("/start")
            else { return false }
            return true
        }

        /// A billing document of the cabinet itself, whatever its path. Any of
        /// them may offer "pay" or "continue this payment", and the server may
        /// answer that with a direct redirect to the provider confirmation URL.
        private func isCabinetBillingRoute(_ url: URL?) -> Bool {
            guard let url, routePolicy.sharesSessionOrigin(with: url) else { return false }
            let decision = routePolicy.decision(for: url)
            return decision.decision == .allow && decision.route.kind == .billing
        }

        nonisolated static func allowsPaymentSubframeNavigation(
            to url: URL,
            routePolicy: DesktopCabinetRoutePolicy,
            paymentNavigation: DesktopCabinetPaymentNavigation,
            now: Date = Date()
        ) -> Bool {
            if routePolicy.sharesSessionOrigin(with: url) {
                return true
            }
            guard paymentNavigation.externalProviderNavigationAllowed(at: now) else {
                return false
            }
            return routePolicy.decision(
                for: url,
                allowExternalPaymentProvider: true
            ).decision == .allow
        }

        /// Оплата и подтверждение банка нередко открываются новым окном или
        /// ссылкой с target="_blank". Отдельного окна у кабинета нет, поэтому
        /// такой переход выполняется в текущем представлении. Адрес проходит ту
        /// же проверку маршрута, что и обычный переход, и запрещённый адрес
        /// по-прежнему не загружается.
        @MainActor
        public func webView(
            _ webView: WKWebView,
            createWebViewWith configuration: WKWebViewConfiguration,
            for navigationAction: WKNavigationAction,
            windowFeatures: WKWindowFeatures
        ) -> WKWebView? {
            guard isActive, let url = navigationAction.request.url else { return nil }
            let scheme = url.scheme?.lowercased()
            guard scheme == "http" || scheme == "https" else { return nil }
            let startsPaymentChain = isCabinetBillingRoute(webView.url)
                || isCabinetBillingRoute(navigationAction.sourceFrame.documentRequestURL)
            let decision = routePolicy.decision(
                for: url,
                allowExternalAuthProvider: authContinuation != .none,
                allowExternalPaymentProvider: paymentNavigation.externalProviderNavigationAllowed(),
                allowExternalPaymentProviderHandoff: startsPaymentChain
            )
            guard decision.decision == .allow else { return nil }
            if decision.route.kind == .external {
                paymentNavigation = paymentNavigation.begin(
                    isBillingCheckoutDocument: startsPaymentChain,
                    destination: url
                )
            }
            guard let navigation = webView.load(navigationAction.request) else {
                paymentNavigation = paymentNavigation.stopped()
                navigationController.cancelPendingNavigation(webView: webView)
                cancelAuthNavigation(in: webView)
                return nil
            }
            navigationController.navigationDidStart(
                webView: webView,
                navigation: navigation,
                targetURL: url
            )
            return nil
        }
    }

    public final class WebViewContainer: NSView {
        public let webView: WKWebView
        public var lastLoadedRequestIdentity: String?
        fileprivate var pendingSettingsRequestIdentity: String?

        public init(webView: WKWebView) {
            self.webView = webView
            super.init(frame: .zero)
            wantsLayer = true
            clipsToBounds = true
            layer?.backgroundColor = DesktopMeetingShellChrome.webEmbeddedBackgroundNSColor.cgColor
            layer?.masksToBounds = true
            webView.clipsToBounds = true
            webView.layer?.masksToBounds = true
            webView.autoresizingMask = [.width, .height]
            addSubview(webView)
        }

        @available(*, unavailable)
        required init?(coder _: NSCoder) {
            nil
        }

        public override func layout() {
            super.layout()
            webView.frame = bounds
        }
    }

    public enum EmbeddedCabinetZoomBridge {
        @MainActor
        public static func apply(_ preference: WorkspaceZoomPreference, to webView: WKWebView) {
            let targetZoom = CGFloat(preference.value)
            if webView.pageZoom != targetZoom {
                webView.pageZoom = targetZoom
            }
        }
    }
}

extension WKFrameInfo {
    var documentRequestURL: URL? {
        // macOS 14 can return nil before a frame has a document despite the
        // nonnull SDK declaration. Read the Objective-C property without
        // Swift's unconditional URLRequest bridge; absent provenance stays nil.
        (value(forKey: #keyPath(WKFrameInfo.request)) as? NSURLRequest)?.url
    }
}

#else
@MainActor
public final class EmbeddedCabinetNavigationController: ObservableObject {
    @Published public private(set) var canGoBack = false
    @Published public private(set) var canGoForward = false
    @Published public private(set) var canReload = false
    @Published public private(set) var isLoading = false

    @Published public private(set) var sessionBoundaryID = UUID()

    public init() {}

    public func goBack() {}
    public func goForward() {}
    public func reload() {}
}

public struct EmbeddedCabinetWebView: View {
    public typealias NavigationEventLogger = @MainActor @Sendable (_ event: String, _ detail: String) -> Void
    public typealias CheckForUpdatesAction = @MainActor @Sendable () -> Void
    public typealias OpenMeetingDetectionSettingsAction = @MainActor @Sendable () -> Void

    private let message: String

    public init(
        request _: URLRequest,
        routePolicy _: DesktopCabinetRoutePolicy,
        cabinetState _: Binding<DesktopCabinetState>,
        workspaceZoom _: WorkspaceZoomPreference = .default,
        currentRoute _: Binding<URL?> = .constant(nil),
        navigationEventLogger _: NavigationEventLogger? = nil,
        showsAppUpdateBadge _: Bool = false,
        onCheckForUpdates _: @escaping CheckForUpdatesAction = {},
        onOpenMeetingDetectionSettings _: @escaping OpenMeetingDetectionSettingsAction = {},
        fallbackRequest _: URLRequest,
        navigationController _: EmbeddedCabinetNavigationController
    ) {
        message = DesktopCabinetState.notConfigured.userMessage
    }

    public nonisolated static func loadIdentity(for request: URLRequest) -> String {
        let method = request.httpMethod ?? "GET"
        let url = request.url?.absoluteString ?? ""
        return "\(method) \(url)"
    }

    public nonisolated static func shouldLoad(
        request: URLRequest,
        lastLoadedRequestIdentity: String?,
        requestIsAlreadyNavigating: Bool = false
    ) -> Bool {
        !requestIsAlreadyNavigating && lastLoadedRequestIdentity != loadIdentity(for: request)
    }

    public nonisolated static func shouldTrackSwiftUIRequestIdentity(
        for routeKind: DesktopCabinetRouteKind,
        url: URL? = nil
    ) -> Bool {
        guard ![.authProvider, .authCallback, .external].contains(routeKind) else {
            return false
        }
        guard let url else { return true }
        return !EmbeddedCabinetNavigationPolicy.isEmailLinkFormDocument(url)
            && !EmbeddedCabinetNavigationPolicy.isTransientAuthDocument(url)
    }

    public nonisolated static func shouldTrackSwiftUIRequestIdentity(
        for routeKind: DesktopCabinetRouteKind,
        request: URLRequest
    ) -> Bool {
        guard (request.httpMethod ?? "GET").uppercased() == "GET" else {
            return false
        }
        return shouldTrackSwiftUIRequestIdentity(for: routeKind, url: request.url)
    }

    public nonisolated static func trackedRoute(current _: URL?, loaded: URL) -> URL {
        loaded
    }

    public nonisolated static func finishedState(for _: DesktopCabinetRouteKind) -> DesktopCabinetState {
        .notConfigured
    }

    public var body: some View {
        Text(message)
            .font(.caption)
            .foregroundStyle(.secondary)
    }
}
#endif
