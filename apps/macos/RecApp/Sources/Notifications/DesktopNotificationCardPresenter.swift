import AppKit
import Foundation
import QuartzCore
import TwoBrainRecShared

public enum DesktopNotificationCardAction: Equatable, Sendable {
    case join, joinAndRecord, record
    case openRecording(String)
    case hideShortRecordings
    case skipRecordingPrompt
    case toggleRecordingPromptRemember(Bool)
}

/// Semantic content only. Decisions, event identity and priority belong to the owner.
public enum DesktopNotificationJoinState: Equatable, Sendable { case idle, opening, failed }

/// Meeting platform inferred strictly from a validated HTTPS join URL host.
/// Independent clean-room geometric glyphs are drawn without copying third-party assets.
public enum DesktopMeetingService: String, Equatable, Sendable {
    case generic
    case googleMeet
    case zoom
    case teams
    case telemost
    case konturTalk
    case telegram
    case mtsLink
    case saluteJazz

    public static func detect(from url: URL?) -> Self {
        guard let url, url.scheme?.lowercased() == "https", url.fragment == nil,
              let host = url.host?.lowercased() else { return .generic }
        if host == "meet.google.com" { return .googleMeet }
        if host == "zoom.us" || host.hasSuffix(".zoom.us") || host.hasSuffix(".zoomgov.com") { return .zoom }
        if host == "teams.microsoft.com" || host == "teams.live.com" { return .teams }
        if host == "telemost.yandex.ru" || host == "telemost.yandex.com" { return .telemost }
        if host == "ktalk.ru" || host.hasSuffix(".ktalk.ru") { return .konturTalk }
        if host == "t.me" || host == "telegram.me" { return .telegram }
        if host == "my.mts-link.ru" || host == "events.webinar.ru" || host.hasSuffix(".mts-link.ru") { return .mtsLink }
        if host == "salutejazz.ru" || host == "jazz.sber.ru" { return .saluteJazz }
        return .generic
    }

    public var displayName: String? {
        switch self {
        case .generic: return nil
        case .googleMeet: return "Google Meet"
        case .zoom: return "Zoom"
        case .teams: return "Microsoft Teams"
        case .telemost: return GrafL10n.tr("notif.service.telemost")
        case .konturTalk: return GrafL10n.tr("notif.service.konturTalk")
        case .telegram: return "Telegram"
        case .mtsLink: return GrafL10n.tr("notif.service.mtsLink")
        case .saluteJazz: return "SaluteJazz"
        }
    }

    fileprivate var badgeColor: NSColor {
        switch self {
        case .generic: return NSColor(srgbRed: 0.384, green: 0.282, blue: 0.835, alpha: 1)
        case .googleMeet: return NSColor(srgbRed: 0.000, green: 0.675, blue: 0.278, alpha: 1)
        case .zoom: return NSColor(srgbRed: 0.176, green: 0.549, blue: 1.000, alpha: 1)
        case .teams: return NSColor(srgbRed: 0.357, green: 0.373, blue: 0.780, alpha: 1)
        case .telemost: return NSColor(srgbRed: 0.961, green: 0.718, blue: 0.000, alpha: 1)
        case .konturTalk: return NSColor(srgbRed: 0.000, green: 0.659, blue: 0.659, alpha: 1)
        case .telegram: return NSColor(srgbRed: 0.165, green: 0.671, blue: 0.933, alpha: 1)
        case .mtsLink: return NSColor(srgbRed: 0.890, green: 0.024, blue: 0.067, alpha: 1)
        case .saluteJazz: return NSColor(srgbRed: 0.129, green: 0.627, blue: 0.220, alpha: 1)
        }
    }

    fileprivate var glyphForeground: NSColor {
        self == .telemost ? NSColor(srgbRed: 0.11, green: 0.12, blue: 0.13, alpha: 1) : .white
    }

    fileprivate var symbolName: String {
        switch self {
        case .telegram: return "paperplane.fill"
        case .teams: return "person.2.fill"
        case .generic: return "calendar"
        default: return "video.fill"
        }
    }
}

public enum DesktopNotificationCardContent: Equatable, Sendable {
    case meeting(title: String, startText: String, hasJoinLink: Bool, joinState: DesktopNotificationJoinState = .idle, service: DesktopMeetingService = .generic, isLiveNow: Bool = false)
    case recordingPrompt(displayName: String, remainingSeconds: Int, rememberChoice: Bool)
    case problem(title: String, message: String, actionTitle: String, sessionID: String?)
    case summaryReady(title: String, sessionID: String)
    case preview(title: String, message: String)
    case shortRecording

    public var identifier: String {
        switch self {
        case .meeting: return "graf.card.meeting"
        case .recordingPrompt: return "graf.card.recording-prompt"
        case .problem: return "graf.card.problem"
        case .summaryReady: return "graf.card.summary-ready"
        case .preview: return "graf.card.preview"
        case .shortRecording: return "graf.card.short-recording"
        }
    }
    var text: (title: String, message: String) {
        switch self {
        case let .meeting(title, startText, _, state, _, _):
            switch state {
            case .idle: return (title, startText)
            case .opening: return (title, GrafL10n.tr("calendar.openingMeeting"))
            case .failed: return (title, GrafL10n.tr("notif.card.joinFailed"))
            }
        case let .recordingPrompt(name, seconds, _):
            let duration = GrafL10n.secondsInDuration(max(0, seconds))
            return (
                GrafL10n.format("notif.card.promptTitle", ["app": name]),
                GrafL10n.format("notif.card.promptMessage", ["duration": duration, "hint": Self.recordingPromptHoldHint])
            )
        case let .problem(title, message, _, _), let .preview(title, message): return (title, message)
        case let .summaryReady(title, _): return (GrafL10n.tr("notif.card.summaryReadyTitle"), title)
        case .shortRecording: return (GrafL10n.tr("notif.card.shortRecordingTitle"), GrafL10n.tr("notif.card.shortRecordingMessage"))
        }
    }
    public var accessibilitySummary: String {
        [text.title, text.message].filter { !$0.isEmpty }
            .map { $0.hasSuffix(".") ? $0 : $0 + "." }.joined(separator: " ")
    }
    var actions: [(title: String, action: DesktopNotificationCardAction, primary: Bool)] {
        switch self {
        case let .meeting(_, _, linked, state, _, _):
            if state == .opening { return [] }
            if linked && state == .failed {
                return [(GrafL10n.tr("common.retry"), .join, false), (GrafL10n.tr("notif.card.openAndRecord"), .joinAndRecord, true)]
            }
            return linked ? [(GrafL10n.tr("notif.card.open"), .join, false), (GrafL10n.tr("notif.card.openAndRecord"), .joinAndRecord, true)]
                : [(GrafL10n.tr("capture.recordButton"), .record, true)]
        case .recordingPrompt: return [(GrafL10n.tr("notif.card.dontRecord"), .skipRecordingPrompt, false), (GrafL10n.tr("notif.card.record"), .record, true)]
        case let .problem(_, _, title, session):
            guard !title.isEmpty, let session else { return [] }
            return [(title, .openRecording(session), true)]
        case let .summaryReady(_, session):
            return [(GrafL10n.tr("notif.action.openRecording"), .openRecording(session), true)]
        case .shortRecording: return [(GrafL10n.tr("notif.card.dontShow"), .hideShortRecordings, false)]
        case .preview: return []
        }
    }
    var checkboxTitle: String? {
        if case .recordingPrompt = self { return GrafL10n.tr("notif.card.rememberChoice") }
        return nil
    }
    /// Что именно запомнится: зависит от кнопки, которую нажмут.
    var checkboxHelp: String? {
        if case let .recordingPrompt(name, _, _) = self {
            return GrafL10n.format("notif.card.rememberChoiceHelp", ["app": name])
        }
        return nil
    }
    fileprivate var remembers: Bool {
        if case let .recordingPrompt(_, _, value) = self { return value }
        return false
    }
    /// Сам срок (8 секунд) и запись по тишине не меняются. Пока курсор над
    /// карточкой или у неё фокус клавиатуры/VoiceOver, отсчёт стоит на месте и
    /// продолжается после ухода, как у остальных карточек с паузой.
    fileprivate var allowsHold: Bool {
        switch self {
        case .preview, .problem, .summaryReady, .shortRecording, .recordingPrompt: return true
        case .meeting: return false
        }
    }
    /// Короткая подсказка в тексте карточки: почему отсчёт может стоять.
    static var recordingPromptHoldHint: String { GrafL10n.tr("notif.card.promptHoldHint") }
    fileprivate var meetingService: DesktopMeetingService? {
        if case let .meeting(_, _, _, _, service, _) = self { return service }
        return nil
    }
    var isMeetingInProgress: Bool {
        if case let .meeting(_, _, _, state, _, isLiveNow) = self, state == .idle {
            return isLiveNow
        }
        return false
    }
    fileprivate var iconName: String? {
        switch self {
        case let .meeting(_, _, _, _, service, _): return service.symbolName
        case .recordingPrompt: return "record.circle.fill"
        case .problem: return "exclamationmark.triangle.fill"
        case .summaryReady: return "checkmark.circle.fill"
        case .preview: return "bell.fill"
        case .shortRecording: return nil
        }
    }
    fileprivate var isShortRecording: Bool {
        if case .shortRecording = self { return true }
        return false
    }
    fileprivate var isRecordingPrompt: Bool {
        if case .recordingPrompt = self { return true }
        return false
    }
    fileprivate var countdownSeconds: Int? {
        if case let .recordingPrompt(_, seconds, _) = self { return max(0, seconds) }
        return nil
    }
}

struct NotificationCardScreen: Equatable {
    var id: UInt32
    var frame: NSRect
    var visibleFrame: NSRect
    var isMain: Bool = false
}

@MainActor
struct NotificationCardEnvironment {
    var now: () -> Date = Date.init
    var screens: () -> [NotificationCardScreen] = {
        NSScreen.screens.compactMap { screen in
            guard let id = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber else { return nil }
            return NotificationCardScreen(id: id.uint32Value, frame: screen.frame,
                                          visibleFrame: screen.visibleFrame, isMain: screen === NSScreen.main)
        }
    }
    var mouseLocation: () -> NSPoint = { NSEvent.mouseLocation }
    // AppKit may complete, delay, or deny an explicit activation request.
    // Keep that OS boundary injectable without substituting key-window state.
    var requestActivation: () -> Void = { NSApp.activate() }
    var requestKeyWindow: (NSWindow) -> Void = { $0.makeKeyAndOrderFront(nil) }
    var announce: (NSWindow, String) -> Void = { window, text in
        NSAccessibility.post(element: window, notification: .announcementRequested,
                             userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
    }
    var automaticallyTicks = true
    var fontScale: CGFloat = 1
}

/// Owns exactly one panel and ticker. Never starts recording or requests permissions.
@MainActor
public final class DesktopNotificationCardPresenter {
    public static let cardWidth: CGFloat = 380
    public static let horizontalMargin: CGFloat = 14
    public static let topPadding: CGFloat = 14
    public static let bottomPadding: CGFloat = 14
    public static let previewDisplayDuration: TimeInterval = 6
    public static let recordingPromptDisplayDuration: TimeInterval = 8
    public static let noticeDisplayDuration: TimeInterval = 20

    // Each live control owns one registration. Providers capture their views weakly;
    // dismissing a card must not discard controls needed by the next card.
    private var protectedRegions: [UUID: () -> NSRect?] = [:]
    private var protectedPlacementScheduled = false
    var protectedFrames: [NSRect] {
        protectedRegions.values.compactMap { $0() }.filter { !$0.isEmpty }
    }

    func registerProtectedRegion(id: UUID, frame: @escaping () -> NSRect?) {
        protectedRegions[id] = frame
        scheduleProtectedPlacement()
    }

    func unregisterProtectedRegion(id: UUID) {
        guard protectedRegions.removeValue(forKey: id) != nil else { return }
        scheduleProtectedPlacement()
    }

    func scheduleProtectedPlacement() {
        guard !protectedPlacementScheduled else { return }
        protectedPlacementScheduled = true
        // Common modes include scroll/resize tracking. No polling, new timer or
        // deadline: this is one coalesced response to actual geometry changes.
        RunLoop.main.perform(inModes: [.common]) { [weak self] in
            MainActor.assumeIsolated {
                guard let self else { return }
                self.protectedPlacementScheduled = false
                self.reposition()
            }
        }
    }
    public var isVisible: Bool { panel?.isVisible == true }
    public private(set) var presentedContent: DesktopNotificationCardContent?
    /// Срок с учётом идущей паузы: пока курсор или фокус на карточке, он
    /// сдвигается вместе с часами. Без паузы совпадает с `deadline`.
    var effectiveDeadline: Date? {
        guard let deadline else { return nil }
        guard let holdStarted else { return deadline }
        return deadline.addingTimeInterval(max(0, environment.now().timeIntervalSince(holdStarted)))
    }
    var countdownProgress: CGFloat? {
        guard case .recordingPrompt? = presentedContent,
              let deadline = effectiveDeadline,
              Self.recordingPromptDisplayDuration > 0 else { return nil }
        let remaining = max(0, deadline.timeIntervalSince(environment.now()))
        return CGFloat(min(1, max(0, remaining / Self.recordingPromptDisplayDuration)))
    }
    var window: NSWindow? { panel }
    private(set) var selectedScreenID: UInt32?
    private(set) var deadline: Date?

    private let environment: NotificationCardEnvironment
    private var panel: DesktopNotificationCardPanel?
    private var exitingPanel: DesktopNotificationCardPanel?
    private var ticker: Task<Void, Never>?
    private var leaveGraceTask: Task<Void, Never>?
    private var generation = 0
    private var onAction: ((DesktopNotificationCardAction) -> Void)?
    private var onTick: (() -> DesktopNotificationCardContent?)?
    private var onExpire: (() -> Void)?
    private var onClose: (() -> Void)?
    private var onInvalidated: (() -> Void)?
    private var hovered = false
    private var focused = false
    private var entranceActive = false
    private var entranceGeneration = 0
    private var exitGeneration = 0
    private var holdStarted: Date?
    private var isHeld: Bool { holdStarted != nil }
    private var lastTickAt: Date?
    private weak var previousKeyWindow: NSWindow?
    private var previousApplication: NSRunningApplication?
    private var observations: NotificationCardObservations?
    private var focusRequestID = 0
    private var pendingFocus: (generation: Int, requestID: Int)?
    private var focusObservations: NotificationCardObservations?
    private var focusTimeout: DispatchWorkItem?

    private var shouldAnimateTransitions: Bool {
        environment.automaticallyTicks && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
    }

    public convenience init() { self.init(environment: .init()) }
    init(environment: NotificationCardEnvironment) { self.environment = environment }
    deinit { ticker?.cancel(); leaveGraceTask?.cancel() }

    @discardableResult
    public func present(_ content: DesktopNotificationCardContent,
                        dismissAfter: Date? = nil,
                        onAction: @escaping (DesktopNotificationCardAction) -> Void,
                        onTick: (() -> DesktopNotificationCardContent?)? = nil,
                        onExpire: (() -> Void)? = nil,
                        onClose: (() -> Void)? = nil,
                        onInvalidated: (() -> Void)? = nil) -> Bool {
        let requestedAt = environment.now()
        guard dismissAfter.map({ $0 > requestedAt }) ?? true,
              let screen = initialScreen(), let placement = placement(content, screen: screen) else { return false }
        cancelExitAnimation()
        if panel != nil {
            invalidate()
            // A callback may have installed another event; never dismiss its window.
            guard panel == nil else { return false }
        }
        generation += 1
        let token = generation
        let window = DesktopNotificationCardPanel(contentRect: placement.frame,
            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        window.level = .statusBar
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient]
        window.hidesOnDeactivate = false
        window.isReleasedWhenClosed = false
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        window.isMovable = false
        window.becomesKeyOnlyIfNeeded = true
        window.autorecalculatesKeyViewLoop = false
        window.identifier = NSUserInterfaceItemIdentifier("graf-notification-card")
        let view = DesktopNotificationCardView(content: content, width: placement.width,
            height: placement.height, scale: environment.fontScale,
            closeRevealOnHover: shouldAnimateTransitions,
            onAction: { [weak self] action in self?.act(action, token: token) },
            onClose: { [weak self] in self?.close(token: token) },
            onHover: { [weak self] value in self?.setHovered(value, token: token) })
        window.contentView = view
        window.closeAction = { [weak self] in self?.close(token: token) }
        window.focusChanged = { [weak self] value in self?.setFocused(value, token: token) }
        self.onAction = onAction; self.onTick = onTick; self.onExpire = onExpire
        self.onClose = onClose; self.onInvalidated = onInvalidated
        presentedContent = content
        selectedScreenID = screen.id
        panel = window
        let shouldAnimateEntrance = shouldAnimateTransitions
        window.alphaValue = 1
        window.setFrame(placement.frame, display: false)
        if shouldAnimateEntrance {
            view.prepareSlideIn(offset: placement.frame.width)
        } else {
            view.resetSlideTransform()
        }
        view.layoutSubtreeIfNeeded()
        window.orderFrontRegardless()
        guard window.isVisible else { clear(animateExit: false); return false }
        if shouldAnimateEntrance {
            entranceActive = true
            entranceGeneration += 1
            let entranceToken = entranceGeneration
            // Match Krisp 3.20.9 horizontal entrance: 400ms ease-in-out inside the stationary panel.
            view.animateSlideIn(duration: 0.40) { [weak self, weak window] in
                MainActor.assumeIsolated {
                    guard let self, self.generation == token, self.entranceGeneration == entranceToken,
                          self.panel === window else { return }
                    self.entranceActive = false
                }
            }
        } else {
            entranceActive = false
            entranceGeneration += 1
        }
        let visibleAt = environment.now()
        view.configureKeyLoop()
        // The prompt's budget starts only when the panel is actually visible.
        if case .recordingPrompt = content {
            deadline = visibleAt.addingTimeInterval(Self.recordingPromptDisplayDuration)
        } else { deadline = dismissAfter }
        lastTickAt = visibleAt
        reconcileHold()
        syncCountdownProgress(forceRestart: true)
        observeLifecycle(token: token)
        environment.announce(window, content.accessibilitySummary)
        startTicker(token: token)
        return true
    }

    /// Update the same event only. Changes of domain identity require explicit invalidation.
    @discardableResult
    public func update(_ content: DesktopNotificationCardContent) -> Bool {
        guard let old = presentedContent, old.identifier == content.identifier,
              let view = panel?.contentView as? DesktopNotificationCardView else { return false }
        guard let screen = currentScreen(), let placement = placement(content, screen: screen) else {
            invalidate(); return false
        }
        presentedContent = content
        selectedScreenID = screen.id
        view.update(content, width: placement.width, height: placement.height)
        if let panel {
            if entranceActive {
                entranceActive = false
                entranceGeneration += 1
                view.resetSlideTransform()
            }
            panel.alphaValue = 1
            panel.setFrame(placement.frame, display: true)
        }
        syncCountdownProgress()
        return true
    }

    /// Retires the active card immediately. When a user close or expiry already detached
    /// a panel for its exit slide-out, lets that non-interactive exit finish cleanly.
    public func dismiss() {
        if panel != nil { cancelExitAnimation() }
        clear(animateExit: false)
    }

    /// Immediately closes both active and exiting panels (used for sleep/lock/logout/reset).
    public func dismissImmediately() {
        cancelExitAnimation()
        clear(animateExit: false)
    }

    public func invalidate() {
        cancelExitAnimation()
        guard panel != nil else { return }
        let callback = onInvalidated
        clear(animateExit: false)
        callback?()
    }

    /// Call after the registered Stop marker or its window changes frame/visibility.
    public func reposition() {
        guard let content = presentedContent else { return }
        _ = update(content)
    }

    /// Accepts an explicit focus request. Activation is asynchronous: true does
    /// not guarantee that macOS has already made the panel key (or will allow it).
    @discardableResult
    public func focus() -> Bool {
        guard let panel, panel.isVisible, NSApp.activationPolicy() != .prohibited else { return false }
        if !panel.explicitFocus {
            previousKeyWindow = NSApp.keyWindow
            previousApplication = NSWorkspace.shared.frontmostApplication
        }
        cancelPendingFocus()
        panel.explicitFocus = true
        focusRequestID += 1
        let requestID = focusRequestID
        let token = generation
        pendingFocus = (token, requestID)
        let observer = NotificationCardObservations()
        observer.add(NotificationCenter.default, name: NSApplication.didBecomeActiveNotification) { [weak self] in
            self?.completeFocus(token: token, requestID: requestID)
        }
        focusObservations = observer
        // Denied activation must not leave a request that steals focus on an
        // unrelated later activation. This is a one-shot cancellation, not polling.
        let timeout = DispatchWorkItem { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.pendingFocus?.generation == token,
                      self.pendingFocus?.requestID == requestID else { return }
                self.cancelPendingFocus()
            }
        }
        focusTimeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 2, execute: timeout)
        if !NSApp.isActive { environment.requestActivation() }
        // Selecting the eligible panel can itself complete AppKit activation.
        // Do not make isActive a prerequisite: that creates a circular wait for
        // apps whose only visible window is this nonactivating panel.
        completeFocus(token: token, requestID: requestID)
        // One deferred attempt also covers an already-active app while its tray
        // menu is unwinding. All later activation work is notification-driven.
        DispatchQueue.main.async { [weak self] in self?.completeFocus(token: token, requestID: requestID) }
        return true
    }

    private func completeFocus(token: Int, requestID: Int) {
        guard generation == token, pendingFocus?.generation == token,
              pendingFocus?.requestID == requestID else { return }
        guard let panel, panel.isVisible, panel.explicitFocus,
              let view = panel.contentView as? DesktopNotificationCardView else {
            cancelPendingFocus(); return
        }
        view.configureKeyLoop()
        environment.requestKeyWindow(panel)
        guard generation == token, self.panel === panel, panel.isKeyWindow else { return }
        view.configureKeyLoop()
        guard panel.makeFirstResponder(view.closeButton) else { cancelPendingFocus(); return }
        cancelPendingFocus()
        setFocused(true, token: token)
    }

    private func cancelPendingFocus() {
        pendingFocus = nil
        focusObservations = nil
        focusTimeout?.cancel(); focusTimeout = nil
        if panel?.isKeyWindow != true { panel?.explicitFocus = false }
    }

    public func refresh() {
        guard panel != nil else { return }
        guard panel?.isVisible == true else { invalidate(); return }
        let token = generation
        let now = environment.now()
        if case .recordingPrompt? = presentedContent, let lastTickAt {
            let gap = now.timeIntervalSince(lastTickAt)
            // A delayed tick after sleep/lock must not win a race with the lifecycle observer.
            guard gap >= 0, gap <= 2.5 else { invalidate(); return }
        }
        lastTickAt = now
        if holdStarted == nil, let deadline, environment.now() >= deadline {
            let callback = onExpire
            clear(animateExit: shouldAnimateTransitions)
            callback?()
            return
        }
        syncCountdownProgress()
        guard let onTick else { return }
        let next = onTick()
        guard generation == token, panel != nil else { return }
        guard let next else { invalidate(); return }
        _ = update(next)
    }

    private func act(_ action: DesktopNotificationCardAction, token: Int) {
        guard token == generation, panel != nil else { return }
        if case let .toggleRecordingPromptRemember(value) = action {
            guard case let .recordingPrompt(name, seconds, _)? = presentedContent else { return }
            guard update(.recordingPrompt(displayName: name, remainingSeconds: seconds, rememberChoice: value)) else { return }
            onAction?(action)
            return
        }
        if case .meeting = presentedContent, action == .join || action == .joinAndRecord {
            guard presentedContent?.actions.contains(where: { $0.action == action }) == true else { return }
            // The owner retires the card only after the asynchronous fresh join.
            onAction?(action)
            return
        }
        let callback = onAction
        clear(animateExit: false)
        callback?(action)
    }

    private func close(token: Int) {
        guard generation == token, panel != nil else { return }
        let callback = onClose
        clear(animateExit: shouldAnimateTransitions)
        callback?()
    }

    private func cancelExitAnimation() {
        exitGeneration += 1
        guard let old = exitingPanel else { return }
        exitingPanel = nil
        (old.contentView as? DesktopNotificationCardView)?.cancelSlideAnimations()
        old.collectionBehavior = []
        old.close()
        old.contentView = nil
    }

    private func clear(animateExit: Bool) {
        let old = panel
        let restore = old?.isKeyWindow == true && old?.explicitFocus == true
        let previousWindow = previousKeyWindow
        let previousApp = previousApplication
        cancelPendingFocus()
        generation += 1
        let clearedGeneration = generation
        entranceActive = false
        entranceGeneration += 1
        ticker?.cancel(); ticker = nil
        leaveGraceTask?.cancel(); leaveGraceTask = nil
        observations = nil
        panel = nil; presentedContent = nil; selectedScreenID = nil; deadline = nil
        onAction = nil; onTick = nil; onExpire = nil; onClose = nil; onInvalidated = nil
        hovered = false; focused = false; holdStarted = nil; lastTickAt = nil
        previousKeyWindow = nil; previousApplication = nil
        old?.closeAction = nil; old?.focusChanged = nil
        if animateExit, let old, let view = old.contentView as? DesktopNotificationCardView {
            // Detach interactivity and restore focus immediately while the non-interactive visual slides out.
            old.ignoresMouseEvents = true
            old.explicitFocus = false
            old.makeFirstResponder(nil)
            if restore { old.resignKey() }
            cancelExitAnimation()
            exitingPanel = old
            exitGeneration += 1
            let exitToken = exitGeneration
            if restore, generation == clearedGeneration, panel == nil {
                if let previousWindow, previousWindow.isVisible { previousWindow.makeKey() }
                else if let previousApp, previousApp.processIdentifier != ProcessInfo.processInfo.processIdentifier {
                    previousApp.activate(options: [])
                }
            }
            view.animateSlideOut(to: old.frame.width, duration: 0.32) { [weak self, old] in
                MainActor.assumeIsolated {
                    if let self {
                        guard self.exitGeneration == exitToken, self.exitingPanel === old else { return }
                        self.exitingPanel = nil
                    }
                    old.collectionBehavior = []
                    old.close()
                    old.contentView = nil
                }
            }
            return
        }
        // A card's native window is single-use. Clear its full-screen behavior
        // before close() orders it out; clearing after orderOut() can leave the
        // native panel retained. The next card keeps its own Spaces settings.
        old?.collectionBehavior = []
        old?.close()
        old?.contentView = nil
        // A native willClose observer may have installed (and even dismissed)
        // another card. Never restore an older focus context across that event.
        if restore, generation == clearedGeneration, panel == nil {
            if let previousWindow, previousWindow.isVisible { previousWindow.makeKey() }
            else if let previousApp, previousApp.processIdentifier != ProcessInfo.processInfo.processIdentifier {
                previousApp.activate(options: [])
            }
        }
    }

    private func startTicker(token: Int) {
        guard environment.automaticallyTicks, deadline != nil || onTick != nil else { return }
        ticker = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
                guard let self, self.generation == token else { return }
                self.refresh()
            }
        }
    }
    func setHovered(_ value: Bool) { setHovered(value, token: generation) }
    private func setHovered(_ value: Bool, token: Int) {
        guard generation == token, panel != nil else { return }
        hovered = value
        (panel?.contentView as? DesktopNotificationCardView)?.setCardHovered(value)
        reconcileHold()
    }
    private func setFocused(_ value: Bool, token: Int) {
        guard generation == token, panel != nil else { return }
        focused = value
        (panel?.contentView as? DesktopNotificationCardView)?.setCardFocused(value)
        reconcileHold()
    }
    private func reconcileHold() {
        guard presentedContent?.allowsHold == true, let deadline else { return }
        let now = environment.now()
        var holdChanged = false
        if hovered || focused {
            leaveGraceTask?.cancel(); leaveGraceTask = nil
            if holdStarted == nil {
                if now >= deadline { refresh() }
                else { holdStarted = now; holdChanged = true }
            }
        } else if let started = holdStarted {
            holdStarted = nil
            holdChanged = true
            let shifted = deadline.addingTimeInterval(max(0, now.timeIntervalSince(started)))
            if presentedContent?.isRecordingPrompt == true || !shouldAnimateTransitions {
                self.deadline = shifted
            } else {
                // Match Krisp 3.20.9: optional cards pause while hovered and leave a 1s grace window when due.
                let grace = now.addingTimeInterval(1.0)
                if deadline <= now {
                    self.deadline = grace
                    let token = generation
                    leaveGraceTask?.cancel()
                    leaveGraceTask = Task { [weak self] in
                        do { try await Task.sleep(for: .seconds(1)) } catch { return }
                        guard let self, self.generation == token, !self.hovered, !self.focused else { return }
                        self.refresh()
                    }
                } else {
                    self.deadline = max(shifted, grace)
                }
            }
        }
        if holdChanged { syncCountdownProgress(forceRestart: true) }
    }
    private func syncCountdownProgress(forceRestart: Bool = false) {
        guard let view = panel?.contentView as? DesktopNotificationCardView else { return }
        guard case .recordingPrompt? = presentedContent,
              let deadline = effectiveDeadline,
              Self.recordingPromptDisplayDuration > 0 else {
            view.setCountdownProgress(nil, remaining: 0, isHeld: false, animate: false, forceRestart: forceRestart)
            return
        }
        let remaining = max(0, deadline.timeIntervalSince(environment.now()))
        let fraction = CGFloat(min(1, max(0, remaining / Self.recordingPromptDisplayDuration)))
        let animate = environment.automaticallyTicks
            && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
            && holdStarted == nil
            && remaining > 0
        view.setCountdownProgress(fraction, remaining: remaining, isHeld: isHeld, animate: animate, forceRestart: forceRestart)
    }

    private func initialScreen() -> NotificationCardScreen? {
        let screens = environment.screens()
        return screens.first { $0.frame.contains(environment.mouseLocation()) } ?? screens.first { $0.isMain } ?? screens.first
    }
    private func currentScreen() -> NotificationCardScreen? {
        let screens = environment.screens()
        return screens.first { $0.id == selectedScreenID } ?? screens.first { $0.isMain } ?? screens.first
    }
    private struct Placement { var frame: NSRect; var width: CGFloat; var height: CGFloat }
    private func placement(_ content: DesktopNotificationCardContent, screen: NotificationCardScreen) -> Placement? {
        let allowed = screen.visibleFrame.insetBy(dx: 8, dy: 8)
        let width = min(Self.cardWidth, allowed.width - Self.horizontalMargin * 2)
        guard width >= 220 else { return nil }
        let layout = DesktopNotificationCardView.measure(content, width: width, scale: environment.fontScale)
        let surfaceWidth = width + Self.horizontalMargin * 2
        let x = allowed.maxX - surfaceWidth
        var top = allowed.maxY
        let protected = protectedFrames
        for _ in 0...protected.count {
            let available = top - allowed.minY - Self.topPadding - Self.bottomPadding
            guard available >= layout.minimumHeight else { return nil }
            let height = min(layout.height, available)
            let frame = NSRect(x: x, y: top - height - Self.topPadding - Self.bottomPadding,
                               width: surfaceWidth, height: height + Self.topPadding + Self.bottomPadding)
            if let collision = protected.filter({ frame.intersects($0) }).min(by: { $0.minY < $1.minY }) {
                top = min(top, collision.minY - 8)
                continue
            }
            guard allowed.contains(frame) else { return nil }
            return Placement(frame: frame, width: width, height: height)
        }
        return nil
    }

    private func observeLifecycle(token: Int) {
        let observations = NotificationCardObservations()
        observations.add(NotificationCenter.default, name: NSApplication.didChangeScreenParametersNotification) { [weak self] in
            guard let self, self.generation == token else { return }
            self.reposition()
        }
        observations.add(NSWorkspace.shared.notificationCenter, name: NSWorkspace.willSleepNotification) { [weak self] in
            guard let self, self.generation == token else { return }
            self.invalidate()
        }
        observations.add(NSWorkspace.shared.notificationCenter, name: NSWorkspace.sessionDidResignActiveNotification) { [weak self] in
            guard let self, self.generation == token else { return }
            self.invalidate()
        }
        self.observations = observations
    }

}

private final class NotificationCardObservations {
    private var tokens: [(NotificationCenter, NSObjectProtocol)] = []
    @MainActor func add(_ center: NotificationCenter, name: Notification.Name,
                        handler: @escaping @MainActor @Sendable () -> Void) {
        let token = center.addObserver(forName: name, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { handler() }
        }
        tokens.append((center, token))
    }
    deinit { for (center, token) in tokens { center.removeObserver(token) } }
}

private final class DesktopNotificationCardPanel: NSPanel {
    var explicitFocus = false
    var closeAction: (() -> Void)?
    var focusChanged: ((Bool) -> Void)?
    override var canBecomeKey: Bool { explicitFocus && !ignoresMouseEvents }
    override var canBecomeMain: Bool { false }
    override func becomeKey() { super.becomeKey(); if !ignoresMouseEvents { focusChanged?(true) } }
    override func resignKey() { super.resignKey(); focusChanged?(false) }
    override func cancelOperation(_ sender: Any?) { if isKeyWindow && !ignoresMouseEvents { closeAction?() } }
    override func selectNextKeyView(_ sender: Any?) {
        guard explicitFocus, !ignoresMouseEvents, let current = firstResponder as? NSView,
              let view = contentView as? DesktopNotificationCardView,
              let next = view.keyView(relativeTo: current, backwards: false) else { super.selectNextKeyView(sender); return }
        makeFirstResponder(next)
    }
    override func selectPreviousKeyView(_ sender: Any?) {
        guard explicitFocus, !ignoresMouseEvents, let current = firstResponder as? NSView,
              let view = contentView as? DesktopNotificationCardView,
              let previous = view.keyView(relativeTo: current, backwards: true) else { super.selectPreviousKeyView(sender); return }
        makeFirstResponder(previous)
    }
    override func sendEvent(_ event: NSEvent) {
        if ignoresMouseEvents { return }
        // Keep the card's explicit keyboard contract independent of the user's
        // system-wide Full Keyboard Access preference and NSButton cell handling.
        if isKeyWindow, event.type == .keyDown,
           event.modifierFlags.intersection([.command, .control, .option]).isEmpty,
           [48, 53, 36, 76, 49].contains(event.keyCode) {
            keyDown(with: event)
            return
        }
        super.sendEvent(event)
    }
    override func keyDown(with event: NSEvent) {
        guard isKeyWindow, !ignoresMouseEvents else { return }
        if event.keyCode == 53 { closeAction?(); return }
        if event.keyCode == 48 {
            if event.modifierFlags.contains(.shift) { selectPreviousKeyView(nil) }
            else { selectNextKeyView(nil) }
            return
        }
        if [36, 76, 49].contains(event.keyCode), let button = firstResponder as? NSButton {
            button.performClick(nil); return
        }
        super.keyDown(with: event)
    }
}

/// Frame-based layout preserves the native controls and their AX identity across ticks.
public final class DesktopNotificationCardView: NSView {
    private static let slideAnimationKey = "graf.card.slide.x"
    // Match Krisp 3.20.9 floating card corner radius.
    private let slideContainer = NotificationCardSlideContainer()
    private let card = CardBackgroundView(cornerRadius: 16)
    private let close = NotificationCardCloseButton()
    private let textScroll = NotificationCardScrollView()
    private let textDocument = NotificationCardFlippedView()
    private let iconTile = NotificationCardDecorativeView()
    private let icon = NSImageView()
    private let shortCallBadge = NotificationCardShortCallIcon()
    private let countdownPill = NotificationCardDecorativeView()
    private let countdownPillLabel = NSTextField(labelWithString: "")
    private let titleLabel = NSTextField(wrappingLabelWithString: "")
    private let messageLabel = NSTextField(wrappingLabelWithString: "")
    private let remember = NotificationCardCheckbox(checkboxWithTitle: "", target: nil, action: nil)
    private var actionButtons: [NotificationCardButton] = []
    private var content: DesktopNotificationCardContent
    private var countdownHeld = false
    private let closeRevealOnHover: Bool
    private var cardHovered = false
    private var cardFocused = false
    private let scale: CGFloat
    private let onAction: (DesktopNotificationCardAction) -> Void
    private let onClose: () -> Void
    private let onHover: (Bool) -> Void
    private var tracking: NSTrackingArea?
    var closeButton: NSButton? { close }
    override public var isFlipped: Bool { true }

    init(content: DesktopNotificationCardContent, width: CGFloat, height: CGFloat, scale: CGFloat,
         closeRevealOnHover: Bool = false,
         onAction: @escaping (DesktopNotificationCardAction) -> Void,
         onClose: @escaping () -> Void, onHover: @escaping (Bool) -> Void) {
        self.content = content; self.scale = scale; self.closeRevealOnHover = closeRevealOnHover
        self.onAction = onAction; self.onClose = onClose; self.onHover = onHover
        super.init(frame: NSRect(x: 0, y: 0, width: width + 28, height: height + 28))
        slideContainer.wantsLayer = true
        slideContainer.frame = bounds
        addSubview(slideContainer)
        slideContainer.addSubview(card); slideContainer.addSubview(close)
        close.target = self; close.action = #selector(closeTapped)
        close.setRevealed(!closeRevealOnHover, animated: false)
        textScroll.drawsBackground = false
        textScroll.borderType = .noBorder
        textScroll.autohidesScrollers = true
        textScroll.documentView = textDocument
        card.addSubview(textScroll); card.addSubview(remember)
        remember.target = self; remember.action = #selector(rememberChanged)
        remember.setAccessibilityElement(true)
        remember.setAccessibilityRole(.checkBox)
        iconTile.wantsLayer = true
        iconTile.layer?.cornerRadius = 8
        iconTile.layer?.masksToBounds = true
        iconTile.addSubview(icon)
        icon.setAccessibilityElement(false)
        shortCallBadge.isHidden = true
        countdownPill.wantsLayer = true
        countdownPill.layer?.masksToBounds = true
        countdownPill.isHidden = true
        countdownPillLabel.isSelectable = false
        countdownPillLabel.isEditable = false
        countdownPillLabel.isBezeled = false
        countdownPillLabel.drawsBackground = false
        countdownPillLabel.alignment = .center
        countdownPillLabel.setAccessibilityElement(false)
        countdownPill.addSubview(countdownPillLabel)
        textDocument.addSubview(iconTile)
        textDocument.addSubview(shortCallBadge)
        textDocument.addSubview(titleLabel)
        textDocument.addSubview(countdownPill)
        textDocument.addSubview(messageLabel)
        titleLabel.identifier = NSUserInterfaceItemIdentifier("graf.notification.title")
        messageLabel.identifier = NSUserInterfaceItemIdentifier("graf.notification.message")
        for label in [titleLabel, messageLabel] {
            label.isSelectable = false
            label.usesSingleLineMode = false
            label.maximumNumberOfLines = 0
            label.lineBreakMode = .byWordWrapping
        }
        update(content, width: width, height: height)
    }
    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not supported") }

    func prepareSlideIn(offset: CGFloat) {
        wantsLayer = true
        slideContainer.wantsLayer = true
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        slideContainer.layer?.removeAnimation(forKey: Self.slideAnimationKey)
        slideContainer.layer?.transform = CATransform3DMakeTranslation(offset, 0, 0)
        CATransaction.commit()
    }
    func animateSlideIn(duration: TimeInterval, completion: @escaping @MainActor () -> Void) {
        slideContainer.wantsLayer = true
        let startX = slideContainer.layer?.presentation()?.affineTransform().tx
            ?? slideContainer.layer?.affineTransform().tx ?? 0
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        slideContainer.layer?.removeAnimation(forKey: Self.slideAnimationKey)
        slideContainer.layer?.transform = CATransform3DIdentity
        CATransaction.setCompletionBlock {
            Task { @MainActor in completion() }
        }
        let slide = CABasicAnimation(keyPath: "transform.translation.x")
        slide.fromValue = startX
        slide.toValue = CGFloat(0)
        slide.duration = duration
        // Match CSS cubic-bezier(0.42, 0, 0.58, 1) ease-in-out.
        slide.timingFunction = CAMediaTimingFunction(controlPoints: 0.42, 0, 0.58, 1)
        slideContainer.layer?.add(slide, forKey: Self.slideAnimationKey)
        CATransaction.commit()
    }
    func animateSlideOut(to offset: CGFloat, duration: TimeInterval, completion: @escaping @MainActor () -> Void) {
        slideContainer.wantsLayer = true
        let startX = slideContainer.layer?.presentation()?.affineTransform().tx
            ?? slideContainer.layer?.affineTransform().tx ?? 0
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        slideContainer.layer?.removeAnimation(forKey: Self.slideAnimationKey)
        slideContainer.layer?.transform = CATransform3DMakeTranslation(offset, 0, 0)
        CATransaction.setCompletionBlock {
            Task { @MainActor in completion() }
        }
        let slide = CABasicAnimation(keyPath: "transform.translation.x")
        slide.fromValue = startX
        slide.toValue = offset
        slide.duration = duration
        slide.timingFunction = CAMediaTimingFunction(controlPoints: 0.42, 0, 0.58, 1)
        slideContainer.layer?.add(slide, forKey: Self.slideAnimationKey)
        CATransaction.commit()
    }
    func cancelSlideAnimations() {
        slideContainer.layer?.removeAnimation(forKey: Self.slideAnimationKey)
    }
    func resetSlideTransform() {
        slideContainer.wantsLayer = true
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        slideContainer.layer?.removeAnimation(forKey: Self.slideAnimationKey)
        slideContainer.layer?.transform = CATransform3DIdentity
        CATransaction.commit()
    }
    func setCardHovered(_ hovered: Bool) {
        cardHovered = hovered
        syncCloseReveal()
    }
    func setCardFocused(_ focused: Bool) {
        cardFocused = focused
        syncCloseReveal()
    }
    private func syncCloseReveal() {
        close.setRevealed(!closeRevealOnHover || cardHovered || cardFocused, animated: closeRevealOnHover)
    }

    struct Measurement {
        var height: CGFloat
        var textHeight: CGFloat
        var checkboxHeight: CGFloat
        var buttonHeights: [CGFloat]
        var verticalActions: Bool
        var inlineAction: Bool
        var inlineActionWidth: CGFloat
        var controlsHeight: CGFloat
        var minimumHeight: CGFloat { 24 + min(textHeight, 40) + controlsHeight }
    }
    static func titleFont() -> NSFont { .systemFont(ofSize: max(14, NSFont.preferredFont(forTextStyle: .headline).pointSize), weight: .semibold) }
    static func messageFont() -> NSFont { .systemFont(ofSize: max(14, NSFont.preferredFont(forTextStyle: .body).pointSize)) }
    static func actionFont(weight: NSFont.Weight) -> NSFont { .systemFont(ofSize: max(13, NSFont.preferredFont(forTextStyle: .callout).pointSize), weight: weight) }
    static func countdownPillFont(scale: CGFloat) -> NSFont {
        .monospacedDigitSystemFont(ofSize: 11.5 * min(max(1, scale), 1.2), weight: .semibold)
    }
    static func countdownPillHeight(scale: CGFloat) -> CGFloat {
        round(22 * min(max(1, scale), 1.15))
    }
    static func countdownPillReservedWidth(scale: CGFloat) -> CGFloat {
        let font = countdownPillFont(scale: scale)
        let sample = countdownPillText(seconds: Int(DesktopNotificationCardPresenter.recordingPromptDisplayDuration), held: true)
        let maxTextWidth = ceil((sample as NSString).size(withAttributes: [.font: font]).width)
        return maxTextWidth + 16 + 8
    }
    static func countdownPillText(seconds: Int, held: Bool) -> String {
        let compact = GrafL10n.compactSeconds(max(0, seconds))
        return held ? "⏸ \(compact)" : compact
    }
    static func scaled(_ font: NSFont, by scale: CGFloat) -> NSFont {
        NSFontManager.shared.convert(font, toSize: font.pointSize * max(1, scale))
    }
    static func measuredHeight(_ text: String, font: NSFont, width: CGFloat) -> CGFloat {
        guard !text.isEmpty else { return 0 }
        let paragraph = NSMutableParagraphStyle(); paragraph.lineBreakMode = .byWordWrapping
        let rect = (text as NSString).boundingRect(with: NSSize(width: max(1, width), height: .greatestFiniteMagnitude),
            options: [.usesLineFragmentOrigin, .usesFontLeading], attributes: [.font: font, .paragraphStyle: paragraph])
        return max(ceil(rect.height), ceil(font.ascender - font.descender + font.leading))
    }
    static func labelHeight(_ text: String, font: NSFont, width: CGFloat) -> CGFloat {
        guard !text.isEmpty else { return 0 }
        // Measure the same AppKit cell that draws the label. NSString's bounding
        // rect has no NSTextFieldCell insets; at a wrap boundary it can report
        // one line where the actual cell needs two (large prompt countdown).
        let label = NSTextField(wrappingLabelWithString: text)
        label.font = font
        label.isSelectable = false
        label.usesSingleLineMode = false
        label.maximumNumberOfLines = 0
        label.lineBreakMode = .byWordWrapping
        let cellHeight = label.cell?.cellSize(forBounds: NSRect(x: 0, y: 0,
            width: max(1, width), height: .greatestFiniteMagnitude)).height ?? 0
        return max(ceil(cellHeight), ceil(font.ascender - font.descender + font.leading))
    }
    static func measure(_ content: DesktopNotificationCardContent, width: CGFloat, scale: CGFloat) -> Measurement {
        let font = scaled(actionFont(weight: .semibold), by: scale)
        let widths = content.actions.map { ceil(($0.title as NSString).size(withAttributes: [.font: font]).width) + 24 }
        // Match Krisp's horizontal short-call band: icon + concise copy + right-aligned ghost button.
        let useInlineAction = content.isShortRecording && content.actions.count == 1
            && scale <= 1.25 && (width - 24 - 38 - widths[0] - 12) >= 130
        let inlineWidth = useInlineAction ? widths[0] : 0
        // Keep even iconless text outside the 28pt corner hit region; icons sit inside a 28pt slot.
        let hasVisualSlot = content.iconName != nil || content.isShortRecording
        let textX: CGFloat = hasVisualSlot ? 38 : 4
        let rightReserved = useInlineAction ? inlineWidth + 12 : 0
        let textWidth = max(1, width - 24 - textX - rightReserved)
        let titleReserved = content.isRecordingPrompt ? countdownPillReservedWidth(scale: scale) : 0
        let titleWidth = max(1, textWidth - titleReserved)
        let values = content.text
        let title = labelHeight(values.title, font: scaled(titleFont(), by: scale), width: titleWidth)
        let message = labelHeight(values.message, font: scaled(messageFont(), by: scale), width: textWidth)
        let textHeight = max(hasVisualSlot ? 30 : 0, title + message + (title > 0 && message > 0 ? 2 : 0))
        let checkboxHeight = content.checkboxTitle.map {
            max(20, measuredHeight($0, font: scaled(actionFont(weight: .regular), by: scale), width: width - 48))
        } ?? 0
        let vertical = !useInlineAction && (widths.reduce(0, +) + CGFloat(max(0, widths.count - 1)) * 8 > width - 24)
        let heights = content.actions.enumerated().map { index, item in
            let availWidth = useInlineAction ? widths[index] : (vertical ? width - 24 : widths[index])
            return max(32, measuredHeight(item.title, font: font, width: max(1, availWidth - 24)) + 12)
        }
        let actionsHeight = useInlineAction ? 0 : (vertical ? heights.reduce(0, +) + CGFloat(max(0, heights.count - 1)) * 8 : heights.max() ?? 0)
        let controls = (checkboxHeight > 0 ? 8 + checkboxHeight : 0) + (actionsHeight > 0 ? 8 + actionsHeight : 0)
        // Reserve clean breathing room between action buttons and the inset 3pt progress bar on prompts.
        let bottomReserve: CGFloat = content.isRecordingPrompt ? 6 : 0
        let contentHeight = useInlineAction ? max(textHeight, heights[0]) : textHeight
        return Measurement(height: max(44, 24 + contentHeight + controls + bottomReserve), textHeight: textHeight,
            checkboxHeight: checkboxHeight, buttonHeights: heights, verticalActions: vertical,
            inlineAction: useInlineAction, inlineActionWidth: inlineWidth, controlsHeight: controls + bottomReserve)
    }

    func update(_ next: DesktopNotificationCardContent, width: CGFloat, height: CGFloat) {
        let changedActions = content.actions.map(\.action) != next.actions.map(\.action)
            || content.actions.map(\.title) != next.actions.map(\.title)
        content = next
        if !next.isRecordingPrompt { countdownHeld = false }
        let measured = Self.measure(next, width: width, scale: scale)
        frame.size = NSSize(width: width + 28, height: height + 28)
        slideContainer.frame = bounds
        card.frame = NSRect(x: 14, y: 14, width: width, height: height)
        close.frame = NSRect(x: 0, y: 0, width: 28, height: 28)
        close.refreshLocale()
        let visibleTextHeight = max(1, height - 24 - measured.controlsHeight)
        let scrolls = measured.textHeight > visibleTextHeight + 0.5
        let scrollWidth = max(1, width - 24 - (measured.inlineAction ? measured.inlineActionWidth + 12 : 0))
        let textTopInset: CGFloat = measured.inlineAction && measured.textHeight < visibleTextHeight
            ? round((visibleTextHeight - measured.textHeight) / 2) : 0
        textScroll.frame = NSRect(x: 12, y: 12 + textTopInset, width: scrollWidth, height: max(1, visibleTextHeight - textTopInset))
        textScroll.hasVerticalScroller = scrolls
        textScroll.scrollerStyle = .overlay
        textScroll.setAccessibilityLabel(GrafL10n.tr("notif.card.textScrollA11y"))
        let documentWidth = max(1, scrollWidth - (scrolls ? 16 : 0))
        let hasVisualSlot = next.iconName != nil || next.isShortRecording
        let textX: CGFloat = hasVisualSlot ? 38 : 4
        let titleReserved = next.isRecordingPrompt ? Self.countdownPillReservedWidth(scale: scale) : 0
        let titleWidth = max(1, documentWidth - textX - titleReserved)
        let values = next.text
        let titleFont = Self.scaled(Self.titleFont(), by: scale)
        let messageFont = Self.scaled(Self.messageFont(), by: scale)
        let titleHeight = Self.labelHeight(values.title, font: titleFont, width: titleWidth)
        let bodyHeight = Self.labelHeight(values.message, font: messageFont, width: max(1, documentWidth - textX))
        let bodyY = titleHeight + (titleHeight > 0 && bodyHeight > 0 ? 2 : 0)
        textDocument.frame = NSRect(x: 0, y: 0, width: documentWidth, height: max(textScroll.bounds.height, bodyY + bodyHeight))
        titleLabel.stringValue = values.title; titleLabel.font = titleFont; titleLabel.isHidden = values.title.isEmpty
        messageLabel.stringValue = values.message; messageLabel.font = messageFont; messageLabel.isHidden = values.message.isEmpty
        titleLabel.frame = NSRect(x: textX, y: 0, width: titleWidth, height: titleHeight)
        messageLabel.frame = NSRect(x: textX, y: bodyY, width: max(1, documentWidth - textX), height: bodyHeight)
        let hasIcon = next.iconName != nil
        iconTile.isHidden = !hasIcon
        iconTile.frame = NSRect(x: 0, y: 2, width: 28, height: 28)
        icon.image = next.iconName.flatMap { NSImage(systemSymbolName: $0, accessibilityDescription: nil) }
        icon.symbolConfiguration = .init(pointSize: 14, weight: .semibold)
        icon.imageScaling = .scaleProportionallyUpOrDown
        icon.imageAlignment = .alignCenter
        icon.frame = NSRect(x: 6, y: 6, width: 16, height: 16)
        icon.setAccessibilityElement(false)
        shortCallBadge.isHidden = !next.isShortRecording
        let badgeY = next.isShortRecording ? max(0, round((bodyY + bodyHeight - 30) / 2)) : 2
        shortCallBadge.frame = NSRect(x: 0, y: badgeY, width: 28, height: 30)
        layoutCountdownPill(documentWidth: documentWidth, titleFont: titleFont)
        var y = 12 + visibleTextHeight
        remember.isHidden = next.checkboxTitle == nil
        remember.title = next.checkboxTitle ?? ""
        remember.font = Self.scaled(Self.actionFont(weight: .regular), by: scale)
        remember.cell?.wraps = true; remember.cell?.lineBreakMode = .byWordWrapping
        remember.setAccessibilityLabel(next.checkboxTitle)
        remember.toolTip = next.checkboxHelp
        remember.setAccessibilityHelp(next.checkboxHelp)
        remember.state = next.remembers ? .on : .off
        remember.setAccessibilityValue(NSNumber(value: next.remembers))
        if measured.checkboxHeight > 0 {
            y += 8
            remember.frame = NSRect(x: 12, y: y, width: width - 24, height: measured.checkboxHeight)
            y += measured.checkboxHeight
        }
        if changedActions || actionButtons.count != next.actions.count {
            for button in actionButtons { button.removeFromSuperview() }
            actionButtons = next.actions.map { item in
                let button = NotificationCardButton(title: item.title) { [weak self] in self?.onAction(item.action) }
                button.isPrimary = item.primary
                button.isGhost = (item.action == .hideShortRecordings)
                card.addSubview(button)
                return button
            }
        }
        if !actionButtons.isEmpty {
            if measured.inlineAction, let button = actionButtons.first {
                let buttonHeight = measured.buttonHeights[0]
                button.fontScale = scale
                button.frame = NSRect(x: width - 12 - measured.inlineActionWidth,
                                      y: round((height - buttonHeight) / 2),
                                      width: measured.inlineActionWidth, height: buttonHeight)
            } else {
                y += 8
                let font = Self.scaled(Self.actionFont(weight: .semibold), by: scale)
                let widths = next.actions.map { ceil(($0.title as NSString).size(withAttributes: [.font: font]).width) + 24 }
                var x = width - 12 - widths.reduce(0, +) - CGFloat(max(0, widths.count - 1)) * 8
                for (index, button) in actionButtons.enumerated() {
                    button.fontScale = scale
                    let buttonHeight = measured.verticalActions ? measured.buttonHeights[index] : measured.buttonHeights.max() ?? 32
                    button.frame = NSRect(x: measured.verticalActions ? 12 : x, y: y,
                        width: measured.verticalActions ? width - 24 : widths[index], height: buttonHeight)
                    if measured.verticalActions { y += buttonHeight + 8 } else { x += widths[index] + 8 }
                }
            }
        }
        if case let .meeting(_, _, _, _, service, _) = next {
            let stripeHeight = min(32, max(16, visibleTextHeight - 4))
            let centeredY = 12 + (visibleTextHeight - stripeHeight) / 2
            let maxY = max(16, height - 16 - stripeHeight)
            card.configureMeetingAccent(
                visible: true,
                y: min(maxY, max(16, centeredY)),
                height: stripeHeight,
                color: service == .generic ? nil : service.badgeColor
            )
        } else {
            card.configureMeetingAccent(visible: false, y: 16, height: 0, color: nil)
        }
        if case .recordingPrompt = next {
            // Presenter syncs the live fraction immediately after present/update/refresh.
        } else {
            card.setCountdownProgress(nil, remaining: 0, animate: false, forceRestart: false)
        }
        configureKeyLoop()
        applyStyle()
        needsLayout = true
    }
    private func layoutCountdownPill(documentWidth: CGFloat, titleFont: NSFont) {
        guard let seconds = content.countdownSeconds else {
            countdownPill.isHidden = true
            return
        }
        countdownPill.isHidden = false
        let pillFont = Self.countdownPillFont(scale: scale)
        let pillText = Self.countdownPillText(seconds: seconds, held: countdownHeld)
        countdownPillLabel.font = pillFont
        countdownPillLabel.stringValue = pillText
        let textSize = (pillText as NSString).size(withAttributes: [.font: pillFont])
        let pillHeight = Self.countdownPillHeight(scale: scale)
        let pillWidth = max(pillHeight + 12, ceil(textSize.width) + 16)
        let firstLineHeight = ceil(titleFont.ascender - titleFont.descender + titleFont.leading)
        let pillY = max(0, round((firstLineHeight - pillHeight) / 2))
        countdownPill.frame = NSRect(x: max(0, documentWidth - pillWidth), y: pillY, width: pillWidth, height: pillHeight)
        countdownPill.layer?.cornerRadius = pillHeight / 2
        let labelHeight = ceil(textSize.height)
        countdownPillLabel.frame = NSRect(x: 0, y: round((pillHeight - labelHeight) / 2), width: pillWidth, height: labelHeight)
    }
    func setCountdownProgress(_ fraction: CGFloat?, remaining: TimeInterval, isHeld: Bool = false, animate: Bool, forceRestart: Bool = false) {
        card.setCountdownProgress(fraction, remaining: remaining, animate: animate, forceRestart: forceRestart)
        if countdownHeld != isHeld {
            countdownHeld = isHeld
            layoutCountdownPill(documentWidth: textDocument.bounds.width, titleFont: Self.scaled(Self.titleFont(), by: scale))
            applyStyle()
        }
    }
    // AppKit can reset nextKeyView while installing a content view. Reapply only
    // links after attachment/layout; never replace controls or the first responder.
    private var keyboardControls: [NSView] {
        var controls: [NSView] = [close]
        if textScroll.hasVerticalScroller { controls.append(textScroll) }
        if !remember.isHidden { controls.append(remember) }
        controls.append(contentsOf: actionButtons)
        return controls
    }
    // NSScrollView inserts its clip view into nextKeyView. Use the same semantic
    // order for explicit Tab navigation, without focusing noninteractive internals.
    func keyView(relativeTo current: NSView, backwards: Bool) -> NSView? {
        let controls = keyboardControls
        guard let index = controls.firstIndex(where: { $0 === current }) else { return nil }
        return controls[(index + (backwards ? controls.count - 1 : 1)) % controls.count]
    }
    func configureKeyLoop() {
        let controls = keyboardControls
        for (index, control) in controls.enumerated() { control.nextKeyView = controls[(index + 1) % controls.count] }
    }
    override public func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        configureKeyLoop()
    }
    override public func layout() {
        super.layout()
        configureKeyLoop()
    }
    override public func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self, userInfo: nil)
        addTrackingArea(area); tracking = area
    }
    override public func mouseEntered(with event: NSEvent) { onHover(true) }
    override public func mouseExited(with event: NSEvent) { onHover(false) }
    override public func viewDidChangeEffectiveAppearance() { super.viewDidChangeEffectiveAppearance(); applyStyle() }
    private func applyStyle() {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        titleLabel.textColor = Self.primaryText(dark: dark)
        if content.isMeetingInProgress {
            // Subtle calm teal status matching Krisp's "in progress" cue.
            messageLabel.textColor = dark
                ? NSColor(srgbRed: 0.369, green: 0.918, blue: 0.831, alpha: 1)
                : NSColor(srgbRed: 0.059, green: 0.463, blue: 0.431, alpha: 1)
        } else {
            messageLabel.textColor = Self.secondaryText(dark: dark)
        }
        let tileColors = Self.iconTileColors(for: content, dark: dark)
        iconTile.layer?.backgroundColor = tileColors.background.cgColor
        icon.contentTintColor = tileColors.foreground
        let pillColors = Self.countdownPillColors(held: countdownHeld, dark: dark)
        countdownPill.layer?.backgroundColor = pillColors.background.cgColor
        countdownPillLabel.textColor = pillColors.foreground
    }
    private static func iconTileColors(for content: DesktopNotificationCardContent, dark: Bool) -> (background: NSColor, foreground: NSColor) {
        switch content {
        case let .meeting(_, _, _, _, service, _) where service != .generic:
            return (service.badgeColor, service.glyphForeground)
        case .meeting, .preview:
            let bg = accent(dark: dark).withAlphaComponent(dark ? 0.16 : 0.12)
            let fg = dark ? NSColor(srgbRed: 0.722, green: 0.678, blue: 1.0, alpha: 1) : accent(dark: false)
            return (bg, fg)
        case .recordingPrompt:
            let bg = NSColor(srgbRed: 0.898, green: 0.282, blue: 0.302, alpha: dark ? 0.18 : 0.12)
            let fg = dark ? NSColor(srgbRed: 1.0, green: 0.482, blue: 0.498, alpha: 1)
                          : NSColor(srgbRed: 0.788, green: 0.212, blue: 0.231, alpha: 1)
            return (bg, fg)
        case .problem:
            let bg = dark ? NSColor(srgbRed: 0.961, green: 0.620, blue: 0.043, alpha: 0.18)
                          : NSColor(srgbRed: 0.851, green: 0.467, blue: 0.024, alpha: 0.13)
            let fg = dark ? NSColor(srgbRed: 0.984, green: 0.749, blue: 0.141, alpha: 1)
                          : NSColor(srgbRed: 0.706, green: 0.325, blue: 0.035, alpha: 1)
            return (bg, fg)
        case .summaryReady:
            let bg = dark ? NSColor(srgbRed: 0.180, green: 0.761, blue: 0.451, alpha: 0.18)
                          : NSColor(srgbRed: 0.086, green: 0.639, blue: 0.290, alpha: 0.13)
            let fg = dark ? NSColor(srgbRed: 0.361, green: 0.867, blue: 0.569, alpha: 1)
                          : NSColor(srgbRed: 0.082, green: 0.502, blue: 0.239, alpha: 1)
            return (bg, fg)
        case .shortRecording:
            return (.clear, primaryText(dark: dark))
        }
    }
    private static func countdownPillColors(held: Bool, dark: Bool) -> (background: NSColor, foreground: NSColor) {
        if held {
            let bg = dark ? NSColor(srgbRed: 0.961, green: 0.620, blue: 0.043, alpha: 0.18)
                          : NSColor(srgbRed: 0.851, green: 0.467, blue: 0.024, alpha: 0.13)
            let fg = dark ? NSColor(srgbRed: 0.988, green: 0.827, blue: 0.302, alpha: 1)
                          : NSColor(srgbRed: 0.573, green: 0.251, blue: 0.055, alpha: 1)
            return (bg, fg)
        }
        let bg = accent(dark: dark).withAlphaComponent(dark ? 0.18 : 0.12)
        let fg = dark ? NSColor(srgbRed: 0.722, green: 0.678, blue: 1.0, alpha: 1)
                      : NSColor(srgbRed: 0.294, green: 0.208, blue: 0.678, alpha: 1)
        return (bg, fg)
    }
    public static func cardBackground(dark: Bool) -> NSColor {
        dark ? NSColor(srgbRed: 0.110, green: 0.122, blue: 0.125, alpha: 1) : NSColor(srgbRed: 0.996, green: 0.996, blue: 0.996, alpha: 1)
    }
    /// Whisper-soft outer edge matching Krisp 3.20.9 floating card elevation.
    public static func cardBorder(dark: Bool) -> NSColor {
        dark ? NSColor(srgbRed: 0.227, green: 0.239, blue: 0.247, alpha: 1) : NSColor(srgbRed: 0.875, green: 0.886, blue: 0.902, alpha: 1)
    }
    /// Interactive checkbox outline kept at ≥ 3:1 contrast against the card surface in both themes.
    public static func checkboxBorder(dark: Bool) -> NSColor {
        dark ? NSColor(srgbRed: 0.459, green: 0.482, blue: 0.502, alpha: 1) : NSColor(srgbRed: 0.451, green: 0.471, blue: 0.490, alpha: 1)
    }
    public static func primaryText(dark: Bool) -> NSColor { NSColor(white: dark ? 0.98 : 0.12, alpha: 1) }
    public static func secondaryText(dark: Bool) -> NSColor { NSColor(white: dark ? 0.80 : 0.36, alpha: 1) }
    public static func accent(dark: Bool) -> NSColor { NSColor(srgbRed: 0.384, green: 0.282, blue: 0.835, alpha: 1) }
    public static func accentHover(dark: Bool) -> NSColor { NSColor(srgbRed: 0.325, green: 0.231, blue: 0.761, alpha: 1) }
    public static func accentPressed(dark: Bool) -> NSColor { NSColor(srgbRed: 0.278, green: 0.192, blue: 0.686, alpha: 1) }
    public static func secondaryButtonBackground(dark: Bool) -> NSColor {
        dark ? NSColor(srgbRed: 0.180, green: 0.192, blue: 0.200, alpha: 1) : NSColor(srgbRed: 0.937, green: 0.945, blue: 0.957, alpha: 1)
    }
    public static func secondaryButtonHover(dark: Bool) -> NSColor {
        dark ? NSColor(srgbRed: 0.220, green: 0.235, blue: 0.247, alpha: 1) : NSColor(srgbRed: 0.898, green: 0.910, blue: 0.925, alpha: 1)
    }
    public static func secondaryButtonPressed(dark: Bool) -> NSColor {
        dark ? NSColor(srgbRed: 0.259, green: 0.275, blue: 0.290, alpha: 1) : NSColor(srgbRed: 0.851, green: 0.867, blue: 0.890, alpha: 1)
    }
    public static func closeButtonBackground(dark: Bool) -> NSColor {
        dark ? NSColor(srgbRed: 0.165, green: 0.176, blue: 0.188, alpha: 1) : NSColor.white
    }
    @objc private func closeTapped() { onClose() }
    @objc private func rememberChanged() { onAction(.toggleRecordingPromptRemember(remember.state == .on)) }
}

private final class NotificationCardFlippedView: NSView { override var isFlipped: Bool { true } }

private final class NotificationCardSlideContainer: NSView {
    override var isFlipped: Bool { true }
}

private final class NotificationCardShortCallIcon: NSView {
    override var isFlipped: Bool { true }
    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        setAccessibilityElement(false)
    }
    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not supported") }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    override func isAccessibilityElement() -> Bool { false }
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsDisplay = true
    }
    override func draw(_ dirtyRect: NSRect) {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        // Crisp note document silhouette (independent clean-room vector).
        let docRect = NSRect(x: 2, y: 2, width: 19, height: 24)
        let docPath = NSBezierPath(roundedRect: docRect, xRadius: 4, yRadius: 4)
        (dark ? NSColor(srgbRed: 0.910, green: 0.922, blue: 0.933, alpha: 1)
              : NSColor(srgbRed: 0.173, green: 0.192, blue: 0.212, alpha: 1)).setFill()
        docPath.fill()
        let lineColor = dark ? NSColor(srgbRed: 0.149, green: 0.161, blue: 0.169, alpha: 1)
                             : NSColor.white
        lineColor.setFill()
        for (idx, w) in [10.0, 10.0, 6.0].enumerated() {
            NSBezierPath(roundedRect: NSRect(x: 6, y: 8 + CGFloat(idx) * 5, width: w, height: 2), xRadius: 1, yRadius: 1).fill()
        }
        // Small blue info circle badge in bottom-right corner with card-colored cutout ring.
        let badgeRect = NSRect(x: 13.5, y: 14.5, width: 13, height: 13)
        let cutout = NSBezierPath(ovalIn: badgeRect.insetBy(dx: -1.5, dy: -1.5))
        DesktopNotificationCardView.cardBackground(dark: dark).setFill()
        cutout.fill()
        let badge = NSBezierPath(ovalIn: badgeRect)
        NSColor(srgbRed: 0.039, green: 0.518, blue: 1.0, alpha: 1).setFill()
        badge.fill()
        NSColor.white.setFill()
        NSBezierPath(ovalIn: NSRect(x: 19.0, y: 17.5, width: 2.0, height: 2.0)).fill()
        NSBezierPath(roundedRect: NSRect(x: 19.1, y: 20.6, width: 1.8, height: 4.4), xRadius: 0.9, yRadius: 0.9).fill()
    }
}

private final class NotificationCardScrollView: NSScrollView {
    override var acceptsFirstResponder: Bool { true }
    // Own keyboard scrolling here: NSScrollView's default focus handoff to the
    // non-editable document can leave the panel itself as first responder.
    override func becomeFirstResponder() -> Bool { true }
    override func keyDown(with event: NSEvent) {
        let step: CGFloat
        switch event.keyCode {
        case 125: step = 24
        case 126: step = -24
        case 121: step = contentView.bounds.height
        case 116: step = -contentView.bounds.height
        default: super.keyDown(with: event); return
        }
        let limit = max(0, (documentView?.bounds.height ?? 0) - contentView.bounds.height)
        contentView.scroll(to: NSPoint(x: 0, y: min(limit, max(0, contentView.bounds.minY + step))))
        reflectScrolledClipView(contentView)
    }
}

final class CardBackgroundView: NSView {
    private static let countdownAnimationKey = "graf.countdown.width"
    private let cornerRadius: CGFloat
    private let decorationClip = NotificationCardDecorativeView()
    private let meetingAccent = NotificationCardDecorativeView()
    private let progressTrack = NotificationCardDecorativeView()
    private let progressFill = NotificationCardDecorativeView()
    private var meetingAccentY: CGFloat = 16
    private var meetingAccentHeight: CGFloat = 0
    private var meetingAccentColor: NSColor?
    private var lastTrackWidth: CGFloat = 0
    private var lastAnimated: Bool = false
    private(set) var countdownFraction: CGFloat?
    var isProgressVisible: Bool { !progressTrack.isHidden }
    var isMeetingAccentVisible: Bool { !meetingAccent.isHidden }
    var progressBarView: NSView { progressTrack }
    var progressFillView: NSView { progressFill }
    var meetingAccentView: NSView { meetingAccent }
    override var isFlipped: Bool { true }
    init(cornerRadius: CGFloat) {
        self.cornerRadius = cornerRadius
        super.init(frame: .zero)
        wantsLayer = true
        decorationClip.wantsLayer = true
        decorationClip.layer?.masksToBounds = true
        meetingAccent.wantsLayer = true
        meetingAccent.layer?.cornerRadius = 1.5
        meetingAccent.isHidden = true
        progressTrack.wantsLayer = true
        progressTrack.layer?.cornerRadius = 1.5
        progressTrack.layer?.masksToBounds = true
        progressTrack.isHidden = true
        progressFill.wantsLayer = true
        progressFill.layer?.cornerRadius = 1.5
        progressFill.layer?.masksToBounds = true
        progressTrack.addSubview(progressFill)
        decorationClip.addSubview(meetingAccent)
        decorationClip.addSubview(progressTrack)
        addSubview(decorationClip)
        applyStyle()
    }
    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not supported") }
    func configureMeetingAccent(visible: Bool, y: CGFloat, height: CGFloat, color: NSColor? = nil) {
        meetingAccent.isHidden = !visible
        meetingAccentY = y
        meetingAccentHeight = height
        meetingAccentColor = color
        layoutDecorations()
        applyStyle()
    }
    func setCountdownProgress(_ fraction: CGFloat?, remaining: TimeInterval, animate: Bool, forceRestart: Bool) {
        guard let fraction else {
            countdownFraction = nil
            lastAnimated = false
            progressFill.layer?.removeAnimation(forKey: Self.countdownAnimationKey)
            progressTrack.isHidden = true
            return
        }
        let clamped = min(1, max(0, fraction))
        let previousFraction = countdownFraction
        countdownFraction = clamped
        progressTrack.isHidden = false
        layoutDecorationFrames()
        let trackWidth = progressTrack.bounds.width
        let fillWidth = trackWidth * clamped
        let shouldUpdateAnimation = forceRestart
            || lastAnimated != animate
            || lastTrackWidth != trackWidth
            || (previousFraction.map { abs($0 - clamped) > 0.0001 } ?? true)
        guard shouldUpdateAnimation, trackWidth > 0 else { return }
        lastTrackWidth = trackWidth
        lastAnimated = animate
        progressFill.layer?.removeAnimation(forKey: Self.countdownAnimationKey)
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        if animate, remaining > 0 {
            let anchorX = progressFill.layer?.anchorPoint.x ?? 0
            progressFill.frame = NSRect(x: 0, y: 0, width: 0, height: 3)
            let widthAnimation = CABasicAnimation(keyPath: "bounds.size.width")
            widthAnimation.fromValue = fillWidth
            widthAnimation.toValue = CGFloat(0)
            let positionAnimation = CABasicAnimation(keyPath: "position.x")
            positionAnimation.fromValue = fillWidth * anchorX
            positionAnimation.toValue = CGFloat(0)
            let group = CAAnimationGroup()
            group.animations = [widthAnimation, positionAnimation]
            group.duration = remaining
            group.timingFunction = CAMediaTimingFunction(name: .linear)
            progressFill.layer?.add(group, forKey: Self.countdownAnimationKey)
        } else {
            progressFill.frame = NSRect(x: 0, y: 0, width: fillWidth, height: 3)
        }
        CATransaction.commit()
    }
    private func layoutDecorationFrames() {
        let clipFrame = bounds.insetBy(dx: 1, dy: 1)
        guard clipFrame.width > 0, clipFrame.height > 0 else { return }
        decorationClip.frame = clipFrame
        decorationClip.layer?.cornerRadius = max(0, cornerRadius - 1)
        if !meetingAccent.isHidden {
            meetingAccent.frame = NSRect(x: 4, y: max(0, meetingAccentY - 1), width: 3, height: meetingAccentHeight)
        }
        // Inset capsule progress bar: (14, bounds.height - 9, bounds.width - 28, 3) in card coordinates.
        progressTrack.frame = NSRect(x: 13, y: max(0, clipFrame.height - 8),
                                     width: max(0, bounds.width - 28), height: 3)
    }
    private func layoutDecorations() {
        layoutDecorationFrames()
        guard let fraction = countdownFraction, !progressTrack.isHidden else { return }
        let trackWidth = progressTrack.bounds.width
        if lastTrackWidth != trackWidth {
            lastTrackWidth = trackWidth
            if !lastAnimated {
                CATransaction.begin()
                CATransaction.setDisableActions(true)
                progressFill.frame = NSRect(x: 0, y: 0, width: trackWidth * fraction, height: 3)
                CATransaction.commit()
            }
        }
    }
    override func layout() {
        super.layout()
        layer?.shadowPath = CGPath(roundedRect: bounds, cornerWidth: cornerRadius, cornerHeight: cornerRadius, transform: nil)
        layoutDecorations()
    }
    override func updateLayer() { applyStyle() }
    override func viewDidChangeEffectiveAppearance() { super.viewDidChangeEffectiveAppearance(); applyStyle() }
    private func applyStyle() {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        // Always opaque: reduced transparency requires no additional material.
        layer?.backgroundColor = DesktopNotificationCardView.cardBackground(dark: dark).cgColor
        layer?.borderColor = DesktopNotificationCardView.cardBorder(dark: dark).cgColor
        layer?.borderWidth = 1; layer?.cornerRadius = cornerRadius
        layer?.shadowColor = NSColor.black.cgColor
        layer?.shadowOpacity = dark ? 0.36 : 0.14
        layer?.shadowRadius = 6
        layer?.shadowOffset = CGSize(width: 0, height: -2)
        layer?.masksToBounds = false
        layer?.shadowPath = CGPath(roundedRect: bounds, cornerWidth: cornerRadius, cornerHeight: cornerRadius, transform: nil)
        decorationClip.layer?.cornerRadius = max(0, cornerRadius - 1)
        let accentCG = DesktopNotificationCardView.accent(dark: dark).cgColor
        meetingAccent.layer?.backgroundColor = (meetingAccentColor?.cgColor ?? accentCG)
        progressTrack.layer?.backgroundColor = NSColor(white: dark ? 1 : 0, alpha: dark ? 0.10 : 0.08).cgColor
        progressFill.layer?.backgroundColor = accentCG
    }
}

private final class NotificationCardDecorativeView: NSView {
    override var isFlipped: Bool { true }
    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        setAccessibilityElement(false)
    }
    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not supported") }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    override func isAccessibilityElement() -> Bool { false }
}

final class NotificationCardCheckbox: NSButton {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override var needsPanelToBecomeKey: Bool { false }
    var indicatorFrame: NSRect { cell?.imageRect(forBounds: bounds) ?? .zero }
    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        guard state == .off, !indicatorFrame.isEmpty else { return }
        // Keep the native switch cell, title, state, hit target and AX behavior.
        // Its unselected fill alone is too close to the card in both themes.
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        let outline = NSBezierPath(roundedRect: indicatorFrame.insetBy(dx: 0.75, dy: 0.75),
                                  xRadius: 4, yRadius: 4)
        DesktopNotificationCardView.checkboxBorder(dark: dark).setStroke()
        outline.lineWidth = 1.5
        outline.stroke()
    }
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsDisplay = true
    }
}

private final class NotificationCardCloseButton: NSButton {
    private var isHovered = false { didSet { if oldValue != isHovered { needsDisplay = true } } }
    private var targetRevealed = true
    private var tracking: NSTrackingArea?
    init() {
        super.init(frame: .zero)
        isBordered = false
        imagePosition = .imageOnly
        image = NSImage(systemSymbolName: "xmark", accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(pointSize: 9.5, weight: .medium))
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        refreshLocale()
        focusRingType = .exterior
        wantsLayer = true
        applyTint()
    }
    func refreshLocale() {
        let label = GrafL10n.tr("notif.card.closeA11y")
        setAccessibilityLabel(label)
        toolTip = label
    }
    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not supported") }
    func setRevealed(_ revealed: Bool, animated: Bool) {
        let target: CGFloat = revealed ? 1 : 0
        guard targetRevealed != revealed || (!animated && abs(alphaValue - target) > 0.01) else { return }
        targetRevealed = revealed
        if animated {
            NSAnimationContext.runAnimationGroup { context in
                context.duration = revealed ? 0.14 : 0.16
                context.timingFunction = CAMediaTimingFunction(name: .easeOut)
                animator().alphaValue = target
            }
        } else {
            alphaValue = target
        }
    }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override var needsPanelToBecomeKey: Bool { false }
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyTint()
    }
    private func applyTint() {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        contentTintColor = DesktopNotificationCardView.primaryText(dark: dark)
    }
    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self, userInfo: nil)
        addTrackingArea(area); tracking = area
    }
    override func mouseEntered(with event: NSEvent) { isHovered = true }
    override func mouseExited(with event: NSEvent) { isHovered = false }
    override func draw(_ dirtyRect: NSRect) {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        let circle = NSBezierPath(ovalIn: bounds.insetBy(dx: 4, dy: 4))
        let fill: NSColor
        if isHighlighted { fill = DesktopNotificationCardView.secondaryButtonPressed(dark: dark) }
        else if isHovered { fill = DesktopNotificationCardView.secondaryButtonHover(dark: dark) }
        else { fill = DesktopNotificationCardView.closeButtonBackground(dark: dark) }
        NSGraphicsContext.saveGraphicsState()
        let shadow = NSShadow()
        shadow.shadowColor = NSColor.black.withAlphaComponent(dark ? 0.30 : 0.14)
        shadow.shadowBlurRadius = 3
        shadow.shadowOffset = NSSize(width: 0, height: -1)
        shadow.set()
        fill.setFill(); circle.fill()
        NSGraphicsContext.restoreGraphicsState()
        if !dark {
            NSColor.black.withAlphaComponent(0.08).setStroke()
            circle.lineWidth = 0.5
            circle.stroke()
        }
        super.draw(dirtyRect)
    }
}

final class NotificationCardButton: NSButton {
    var isPrimary = false { didSet { applyStyle() } }
    var isGhost = false { didSet { applyStyle() } }
    var fontScale: CGFloat = 1 { didSet { applyStyle() } }
    private var isHovered = false { didSet { if oldValue != isHovered { applyLayerStyle() } } }
    private var isPressed = false { didSet { if oldValue != isPressed { applyLayerStyle() } } }
    private var tracking: NSTrackingArea?
    private let handler: () -> Void
    init(title: String, handler: @escaping () -> Void) {
        self.handler = handler
        super.init(frame: .zero)
        self.title = title; target = self; action = #selector(fire)
        bezelStyle = .regularSquare; isBordered = false; wantsLayer = true
        focusRingType = .exterior
        cell?.wraps = true; cell?.lineBreakMode = .byWordWrapping
        setAccessibilityLabel(title)
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        applyStyle()
    }
    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not supported") }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override var needsPanelToBecomeKey: Bool { false }
    override var wantsUpdateLayer: Bool { true }
    override func highlight(_ flag: Bool) {
        super.highlight(flag)
        isPressed = flag
    }
    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self, userInfo: nil)
        addTrackingArea(area); tracking = area
    }
    override func mouseEntered(with event: NSEvent) { isHovered = true }
    override func mouseExited(with event: NSEvent) { isHovered = false }
    override func updateLayer() { applyLayerStyle() }
    override func viewDidChangeEffectiveAppearance() { super.viewDidChangeEffectiveAppearance(); applyStyle() }
    private func applyStyle() {
        applyLayerStyle()
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        let paragraph = NSMutableParagraphStyle(); paragraph.alignment = .center; paragraph.lineBreakMode = .byWordWrapping
        let font = DesktopNotificationCardView.scaled(DesktopNotificationCardView.actionFont(weight: .semibold), by: fontScale)
        self.font = font
        attributedTitle = NSAttributedString(string: title, attributes: [
            .font: font, .foregroundColor: isPrimary ? NSColor.white : DesktopNotificationCardView.primaryText(dark: dark),
            .paragraphStyle: paragraph
        ])
    }
    private func applyLayerStyle() {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        let pressed = isPressed || cell?.isHighlighted == true
        let backgroundColor: NSColor
        let borderWidth: CGFloat
        let borderColor: CGColor?
        let radius: CGFloat
        if isPrimary {
            if pressed { backgroundColor = DesktopNotificationCardView.accentPressed(dark: dark) }
            else if isHovered { backgroundColor = DesktopNotificationCardView.accentHover(dark: dark) }
            else { backgroundColor = DesktopNotificationCardView.accent(dark: dark) }
            borderWidth = 0; borderColor = nil; radius = 9
        } else if isGhost {
            if pressed { backgroundColor = NSColor(white: dark ? 1 : 0, alpha: dark ? 0.14 : 0.10) }
            else if isHovered { backgroundColor = NSColor(white: dark ? 1 : 0, alpha: dark ? 0.08 : 0.05) }
            else { backgroundColor = .clear }
            borderWidth = 1
            borderColor = (dark ? NSColor(srgbRed: 0.345, green: 0.357, blue: 0.365, alpha: 1)
                                : NSColor(srgbRed: 0.812, green: 0.831, blue: 0.855, alpha: 1)).cgColor
            radius = 10
        } else {
            if pressed { backgroundColor = DesktopNotificationCardView.secondaryButtonPressed(dark: dark) }
            else if isHovered { backgroundColor = DesktopNotificationCardView.secondaryButtonHover(dark: dark) }
            else { backgroundColor = DesktopNotificationCardView.secondaryButtonBackground(dark: dark) }
            borderWidth = 0; borderColor = nil; radius = 9
        }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        layer?.cornerRadius = radius
        layer?.borderWidth = borderWidth
        layer?.backgroundColor = backgroundColor.cgColor
        layer?.borderColor = borderColor
        CATransaction.commit()
    }
    @objc private func fire() { handler() }
}
