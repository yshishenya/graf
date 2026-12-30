import AppKit
import QuartzCore
import TwoBrainRecShared

public enum GrafTrayRecordingState: Equatable, Sendable {
    case idle, starting, recording, paused, degraded, failed, stopping

    public static func resolve(sessionState: CaptureSessionState?, writerActive: Bool, stopping: Bool, starting: Bool = false) -> Self {
        if stopping { return .stopping }
        if sessionState == .failed { return .failed }
        if starting { return .starting }
        guard writerActive else { return .idle }
        switch sessionState {
        case .paused: return .paused
        case .degraded: return .degraded
        default: return .recording
        }
    }

    var label: String? {
        switch self {
        case .idle: nil
        case .starting: CaptureStatusPresentation.title(for: .starting)
        case .recording: CaptureStatusPresentation.title(for: .active)
        case .paused: CaptureStatusPresentation.title(for: .paused)
        case .degraded: CaptureStatusPresentation.title(for: .degraded)
        case .failed: CaptureStatusPresentation.title(for: .failed)
        case .stopping: CaptureStatusPresentation.title(for: .stopping)
        }
    }

    /// Строка со временем в меню-баре. Называет настоящее состояние, чтобы
    /// «Запись с ограничением» и «микрофон выключен» не выглядели как обычная запись.
    func elapsedLine(elapsed: String) -> String? {
        switch self {
        case .recording, .paused, .degraded:
            return (label ?? CaptureStatusPresentation.title(for: .active)) + " · " + elapsed
        case .idle, .starting, .failed, .stopping:
            return nil
        }
    }

    /// Подсказка в меню-баре, когда причина сбоя неизвестна.
    static var failedHint: String { GrafL10n.tr("tray.failedHint") }
}

public enum CalendarProjectionUpdate: Equatable, Sendable {
    case confirmed(DesktopCalendarPromptResponse)
    case temporarilyUnavailable
    case invalidated
}

/// The menu-bar surface intentionally owns only a short-lived safe projection.
/// Server truth remains authoritative; no calendar event is persisted locally.
@MainActor
public final class CalendarTrayModel {
    public private(set) var events: [DesktopCalendarPromptEvent] = []
    public private(set) var showUpcomingTime = true
    public private(set) var showUpcomingTitle = true
    public var appUpdatePresentation: AppUpdatePresentation = .idle
    public var canCheckForUpdates = false
    public var recordingState: GrafTrayRecordingState = .idle

    private let load: @Sendable () async throws -> DesktopCalendarPromptResponse
    private var refreshGeneration = 0
    public var onAuthInvalidated: (() -> Void)?
    public var onProjection: ((CalendarProjectionUpdate) -> Void)?
    public func invalidate() {
        refreshGeneration += 1
        events = []
        onProjection?(.invalidated)
        onAuthInvalidated?()
    }

    public init(
        load: @escaping @Sendable () async throws -> DesktopCalendarPromptResponse
    ) {
        self.load = load
    }

    public func refresh() async {
        refreshGeneration += 1
        let generation = refreshGeneration
        do {
            let response = try await load()
            guard generation == refreshGeneration else { return }
            showUpcomingTime = response.showUpcomingTime
            showUpcomingTitle = response.showUpcomingTitle
            events = response.events
                .sorted { $0.startsAt == $1.startsAt ? $0.eventId < $1.eventId : $0.startsAt < $1.startsAt }
                .prefix(12)
                .map { $0 }
            onProjection?(.confirmed(response))
        } catch {
            guard generation == refreshGeneration else { return }
            events = []
            if let error = error as? DesktopUploadClientError {
                if error.failureCategory == .authSession {
                    invalidate(); return
                }
                if case let .httpStatus(status, _) = error {
                    if status == 401 || status == 403 { invalidate(); return }
                    if status == 408 || status == 429 || (500...599).contains(status) {
                        onProjection?(.temporarilyUnavailable); return
                    }
                }
            }
            if let error = error as? URLError {
                switch error.code {
                case .timedOut, .notConnectedToInternet, .networkConnectionLost,
                     .cannotFindHost, .dnsLookupFailed, .cannotConnectToHost:
                    onProjection?(.temporarilyUnavailable); return
                default: break
                }
            }
            onProjection?(.invalidated)
        }
    }
}

@MainActor
public final class CalendarTrayController: NSObject, NSMenuDelegate {
    private let model: CalendarTrayModel
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu(title: "GRAF")
    private var menuIsOpen = false
    private var localMouseMonitor: Any?
    private var globalMouseMonitor: Any?
    var hasMouseMonitors: Bool { localMouseMonitor != nil || globalMouseMonitor != nil }
    public var isStatusItemVisible: Bool { statusItem.isVisible && statusItem.button?.window?.isVisible == true }
    private let onOpenSettings: () -> Void
    private let onOpenMeetings: () -> Void
    private let onUpdate: () -> Void
    private let onOpenLocalCache: (() -> Void)?
    private let onStartRecording: () -> Void
    private let onStopRecording: () -> Void
    private let onMuteMicrophone: () -> Void
    private let onUnmuteMicrophone: () -> Void
    private let onQuit: () -> Void
    private let notificationHistory: () -> [DesktopNotificationHistoryEntry]
    private let canFocusNotification: () -> Bool
    private let onFocusNotification: () -> Void
    let recordingLight = GrafRecordingLightView(frame: NSRect(x: 0, y: 0, width: 22, height: 22))
    private var refreshTask: Task<Void, Never>?
    private var observers: [(NotificationCenter, NSObjectProtocol)] = []

    public init(
        model: CalendarTrayModel,
        onOpenSettings: @escaping () -> Void,
        onOpenMeetings: @escaping () -> Void,
        onStartRecording: @escaping () -> Void,
        onStopRecording: @escaping () -> Void,
        onMuteMicrophone: @escaping () -> Void,
        onUnmuteMicrophone: @escaping () -> Void,
        onQuit: @escaping () -> Void,
        onUpdate: @escaping () -> Void = {},
        onOpenLocalCache: (() -> Void)? = nil,
        notificationHistory: @escaping () -> [DesktopNotificationHistoryEntry] = { [] },
        canFocusNotification: @escaping () -> Bool = { false },
        onFocusNotification: @escaping () -> Void = {}
    ) {
        self.model = model
        self.onOpenSettings = onOpenSettings
        self.onOpenMeetings = onOpenMeetings
        self.onUpdate = onUpdate
        self.onOpenLocalCache = onOpenLocalCache
        self.notificationHistory = notificationHistory
        self.canFocusNotification = canFocusNotification
        self.onFocusNotification = onFocusNotification
        self.onStartRecording = onStartRecording
        self.onStopRecording = onStopRecording
        self.onMuteMicrophone = onMuteMicrophone
        self.onUnmuteMicrophone = onUnmuteMicrophone
        self.onQuit = onQuit
        super.init()
        menu.delegate = self
        menu.autoenablesItems = false
        menu.minimumWidth = 240
    }

    public func start() {
        guard let button = statusItem.button else { return }
        recordingLight.translatesAutoresizingMaskIntoConstraints = false
        recordingLight.wantsLayer = true
        recordingLight.setAccessibilityElement(false)
        button.addSubview(recordingLight)
        NSLayoutConstraint.activate([
            recordingLight.widthAnchor.constraint(equalToConstant: 22),
            recordingLight.heightAnchor.constraint(equalToConstant: 22),
            recordingLight.centerXAnchor.constraint(equalTo: button.centerXAnchor),
            recordingLight.centerYAnchor.constraint(equalTo: button.centerYAnchor)
        ])
        updateStatusItem()
        button.imagePosition = .imageLeading
        button.imageScaling = .scaleProportionallyDown
        statusItem.menu = menu
        button.setAccessibilityRole(.menuButton)

        observers = [
            (NSWorkspace.shared.notificationCenter, NSWorkspace.shared.notificationCenter.addObserver(
                forName: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification, object: nil, queue: .main
            ) { [weak self] _ in
                Task { @MainActor in self?.updateStatusItem() }
            }),
            (NotificationCenter.default, NotificationCenter.default.addObserver(
                forName: NSApplication.didResignActiveNotification, object: nil, queue: .main
            ) { [weak self] _ in
                Task { @MainActor in self?.menu.cancelTracking() }
            }),
            (NotificationCenter.default, NotificationCenter.default.addObserver(
                forName: NSApplication.didBecomeActiveNotification,
                object: nil,
                queue: .main
            ) { [weak self] _ in
                Task { @MainActor in self?.refreshNow() }
            }),
            (NotificationCenter.default, NotificationCenter.default.addObserver(
                forName: .twoBrainRecDesktopAuthSessionDidChange,
                object: nil,
                queue: .main
            ) { [weak self] _ in
                // The observer runs on the main queue. Revoke outstanding
                // calendar responses before any queued request can resume.
                guard let self else { return }
                MainActor.assumeIsolated { self.invalidateAuthContext() }
                Task { @MainActor in self.refreshNow() }
            }),
            (NSWorkspace.shared.notificationCenter, NSWorkspace.shared.notificationCenter.addObserver(
                forName: NSWorkspace.didWakeNotification,
                object: nil,
                queue: .main
            ) { [weak self] _ in
                Task { @MainActor in self?.refreshNow() }
            })
        ]
        refreshTask = Task { [weak self] in
            while !Task.isCancelled {
                self?.refreshNow()
                try? await Task.sleep(for: .seconds(30))
            }
        }
        refreshNow()
    }

    func invalidateAuthContext() {
        model.invalidate()
        invalidateNotificationHistory()
    }

    public func showMenu() {
        // Finish the invoking menu first, without holding the main dispatch queue
        // through NSMenu's nested event loop (capture cleanup and dismissal need it).
        perform(#selector(openMenuAfterTracking), with: nil, afterDelay: 0)
    }

    @objc private func openMenuAfterTracking() {
        guard !menuIsOpen else { return }
        if let button = statusItem.button, button.window?.isVisible == true {
            button.performClick(nil)
        } else {
            menu.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
        }
    }

    public func menuNeedsUpdate(_ menu: NSMenu) {
        rebuildMenu()
    }

    /// Clear the already-built submenu synchronously, before an account switch
    /// publishes its new state. The menu must not retain the previous context.
    public func invalidateNotificationHistory() {
        menu.items.first { $0.identifier?.rawValue == "graf.menu.notification-history" }?.submenu?.removeAllItems()
        menu.items.first { $0.identifier?.rawValue == "graf.menu.notification-focus" }?.isEnabled = false
    }

    public func menuWillOpen(_ menu: NSMenu) {
        guard !menuIsOpen else { return }
        menuIsOpen = true
        localMouseMonitor = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]) { [weak self] event in
            if Self.isOutsideMenuWindow(event.window) { self?.menu.cancelTracking() }
            return event
        }
        globalMouseMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]) { [weak self] _ in
            self?.menu.cancelTracking()
        }
        refreshNow()
    }

    public func menuDidClose(_ menu: NSMenu) {
        menuIsOpen = false
        if let localMouseMonitor { NSEvent.removeMonitor(localMouseMonitor) }
        if let globalMouseMonitor { NSEvent.removeMonitor(globalMouseMonitor) }
        localMouseMonitor = nil
        globalMouseMonitor = nil
    }

    static func isOutsideMenuWindow(_ window: NSWindow?) -> Bool {
        guard let window else { return false }
        return window.level.rawValue < NSWindow.Level.mainMenu.rawValue
    }

    func rebuildMenu() {
        menu.removeAllItems()
        switch model.recordingState {
        case .idle:
            let startItem = addItem(SystemAudioStatusLabels.recordButtonTitle, action: #selector(startRecording), id: "graf.menu.start")
            startItem.keyEquivalent = "r"
            startItem.keyEquivalentModifierMask = [.command, .shift]
        case .failed:
            addItem(GrafL10n.tr("tray.retryRecording"), action: #selector(startRecording), id: "graf.menu.retry")
            if let reason = DesktopControlModel.shared.snapshot.blocker?
                .trimmingCharacters(in: .whitespacesAndNewlines),
               !reason.isEmpty {
                let item = addItem(
                    Self.truncatedMenuTitle(reason),
                    id: "graf.menu.failed-reason",
                    informational: true
                )
                item.toolTip = reason
                item.setAccessibilityLabel(reason)
            } else {
                addItem(
                    Self.truncatedMenuTitle(GrafTrayRecordingState.failedHint),
                    id: "graf.menu.failed",
                    informational: true
                ).toolTip = GrafTrayRecordingState.failedHint
            }
        case .starting:
            addItem(GrafTrayRecordingState.starting.label ?? GrafL10n.tr("captureStatus.starting"), id: "graf.menu.starting", informational: true)
        case .recording, .paused, .degraded:
            let stopItem = addItem(SystemAudioStatusLabels.stopButtonTitle, action: #selector(stopRecording), id: "graf.menu.stop")
            stopItem.keyEquivalent = "s"
            stopItem.keyEquivalentModifierMask = [.command, .shift]
            if model.recordingState != .degraded {
                let muted = model.recordingState == .paused
                let hotkeySuffix = DesktopControlModel.shared.snapshot.globalHotkeyLabel.map { " (\($0))" } ?? ""
                let baseTitle = muted ? SystemAudioStatusLabels.resumeButtonTitle : SystemAudioStatusLabels.pauseButtonTitle
                let item = addItem(baseTitle,
                                   action: muted ? #selector(unmuteMicrophone) : #selector(muteMicrophone),
                                   id: muted ? "graf.menu.unmute" : "graf.menu.mute")
                let baseTip = muted ? SystemAudioStatusLabels.resumeButtonAccessibilityLabel
                                    : SystemAudioStatusLabels.pauseButtonAccessibilityLabel
                item.toolTip = baseTip + hotkeySuffix
            }
        case .stopping:
            addItem(GrafTrayRecordingState.stopping.label ?? GrafL10n.tr("captureStatus.stopping"), id: "graf.menu.stopping", informational: true)
        }
        if let elapsedLine = model.recordingState.elapsedLine(elapsed: DesktopControlModel.shared.elapsed()) {
            addItem(elapsedLine, id: "graf.menu.elapsed", informational: true)
        }
        if let warning = DesktopControlModel.shared.snapshot.storageWarning?
            .trimmingCharacters(in: .whitespacesAndNewlines),
           !warning.isEmpty {
            let item = addItem(
                Self.truncatedMenuTitle(GrafL10n.tr("captureControl.lowSpaceTitle")),
                action: onOpenLocalCache == nil ? nil : #selector(openLocalCache),
                id: "graf.menu.storage-warning",
                informational: onOpenLocalCache == nil
            )
            item.toolTip = warning
            item.setAccessibilityLabel(GrafL10n.format("tray.lowSpaceA11y", ["warning": warning]))
        }
        menu.addItem(.separator())
        if !model.events.isEmpty {
            addItem(GrafL10n.tr("tray.upcomingMeetings"), id: "graf.menu.upcoming", informational: true)
            for event in model.events {
                let title = model.showUpcomingTitle ? event.safeDisplayTitle() : GrafL10n.tr("common.meeting")
                let time = model.showUpcomingTime ? timeText(for: event) + " · " : ""
                let item = addItem(time + Self.truncatedMenuTitle(title),
                                   action: safeMeetingLink(for: event) == nil ? nil : #selector(openMeetingLink(_:)),
                                   id: "graf.menu.event")
                item.toolTip = time + title
                item.representedObject = event.eventId
            }
            menu.addItem(.separator())
        }
        let focusItem = addItem(GrafL10n.tr("menu.focusNotification"),
                                action: canFocusNotification() ? #selector(focusNotification) : nil,
                                id: "graf.menu.notification-focus")
        focusItem.isEnabled = canFocusNotification()
        let historyTitle = GrafL10n.tr("tray.recentNotifications")
        let historyItem = addItem(historyTitle, id: "graf.menu.notification-history")
        let historyMenu = NSMenu(title: historyTitle)
        historyMenu.autoenablesItems = false
        let entries = notificationHistory().prefix(5)
        if entries.isEmpty {
            let empty = NSMenuItem(title: GrafL10n.tr("tray.noNotificationsYet"), action: nil, keyEquivalent: "")
            empty.isEnabled = false
            historyMenu.addItem(empty)
        } else {
            let formatter = Self.historyTimeFormatter(timeZone: DesktopUserTimeContext.shared.timeZone)
            for entry in entries {
                let title = formatter.string(from: entry.occurredAt) + " · " + entry.message
                let item = NSMenuItem(title: Self.truncatedMenuTitle(title, maxWidth: 380), action: nil, keyEquivalent: "")
                item.toolTip = title
                item.setAccessibilityLabel(title)
                // Read-only, but keyboard navigation and VoiceOver must still
                // reach every result. No represented action can be replayed.
                item.isEnabled = true
                historyMenu.addItem(item)
            }
        }
        historyItem.submenu = historyMenu
        historyItem.isEnabled = true
        menu.addItem(.separator())
        addItem(GrafL10n.tr("tray.openGraf"), action: #selector(openMeetings), id: "graf.menu.open")
        addItem(GrafL10n.tr("common.settingsEllipsis"), action: #selector(openSettings), id: "graf.menu.settings")
        if model.appUpdatePresentation.showsSidebarBadge,
           model.appUpdatePresentation.availableVersion != nil {
            menu.addItem(.separator())
            let item = addItem(model.appUpdatePresentation.menuItemTitle,
                               action: #selector(updateApp), id: "graf.menu.update")
            item.isEnabled = model.canCheckForUpdates
        }
        menu.addItem(.separator())
        addItem(GrafL10n.tr("tray.quitGraf"), action: #selector(quitApp), id: "graf.menu.quit")
    }

    static let menuTitleMaxWidth: CGFloat = 240

    static func truncatedMenuTitle(_ title: String, maxWidth: CGFloat = menuTitleMaxWidth) -> String {
        let attributes: [NSAttributedString.Key: Any] = [.font: NSFont.menuFont(ofSize: 0)]
        guard (title as NSString).size(withAttributes: attributes).width > maxWidth else { return title }
        var visible = ""
        for character in title {
            let candidate = visible + String(character) + "…"
            guard (candidate as NSString).size(withAttributes: attributes).width <= maxWidth else { break }
            visible.append(character)
        }
        return visible.trimmingCharacters(in: .whitespaces) + "…"
    }

    @discardableResult
    private func addItem(
        _ title: String,
        action: Selector? = nil,
        id: String,
        informational: Bool = false
    ) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: "")
        item.target = self
        item.identifier = NSUserInterfaceItemIdentifier(id)
        if informational {
            // Строка не активируется, но не выглядит серой: цвет задаёт
            // атрибутированный заголовок.
            item.isEnabled = false
            item.attributedTitle = NSAttributedString(
                string: title,
                attributes: [.foregroundColor: NSColor.secondaryLabelColor]
            )
        } else {
            item.isEnabled = action != nil
        }
        menu.addItem(item)
        return item
    }

    private static let _historyTimeFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateStyle = .none
        formatter.timeStyle = .short
        return formatter
    }()

    private static func historyTimeFormatter(timeZone: TimeZone) -> DateFormatter {
        let formatter = _historyTimeFormatter
        let locale = GrafL10n.currentLocale.foundationLocale
        if formatter.locale != locale { formatter.locale = locale }
        if formatter.timeZone != timeZone { formatter.timeZone = timeZone }
        return formatter
    }

    private static let _eventTimeFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ru_RU")
        formatter.dateFormat = "HH:mm"
        return formatter
    }()

    private static func eventTimeFormatter(timeZone: TimeZone) -> DateFormatter {
        let formatter = _eventTimeFormatter
        let current = GrafL10n.currentLocale
        let locale = current.foundationLocale
        let format = current == .en ? "h:mm a" : "HH:mm"
        if formatter.locale != locale { formatter.locale = locale }
        if formatter.dateFormat != format { formatter.dateFormat = format }
        if formatter.timeZone != timeZone { formatter.timeZone = timeZone }
        return formatter
    }

    private func timeText(for event: DesktopCalendarPromptEvent) -> String {
        if event.allDay == true { return GrafL10n.tr("time.allDay") }
        return Self.eventTimeFormatter(timeZone: DesktopUserTimeContext.shared.timeZone).string(from: event.startsAt)
    }

    private func safeMeetingLink(for event: DesktopCalendarPromptEvent) -> URL? {
        guard event.meetingLinkPresent else { return nil }
        return DesktopNotificationPresenter.safeMeetingURL(event.openMeetingURL)
    }

    // Redrawn from GRAF's owned phi/equalizer mark for the 22 pt menu-bar grid.
    // Transparent template geometry lets macOS handle light, dark and selected backgrounds.
    static func statusIcon(recordingState: GrafTrayRecordingState = .idle) -> NSImage {
        let image = NSImage(size: NSSize(width: 22, height: 22),
                            flipped: false) { _ in
            NSColor.black.setFill()
            NSColor.black.setStroke()
            let ring = NSBezierPath(ovalIn: NSRect(x: 3, y: 3, width: 16, height: 16))
            ring.lineWidth = 1.8
            ring.stroke()
            for rect in [NSRect(x: 10, y: 0.5, width: 2, height: 3.5),
                         NSRect(x: 10, y: 18, width: 2, height: 3.5)] {
                NSBezierPath(roundedRect: rect, xRadius: 0.7, yRadius: 0.7).fill()
            }
            let capturing = recordingState == .recording || recordingState == .paused ||
                recordingState == .degraded || recordingState == .stopping
            let bars = capturing ? [] : [NSRect(x: 7, y: 8, width: 1.8, height: 5),
                   NSRect(x: 10.1, y: 8, width: 1.8, height: 7),
                   NSRect(x: 13.2, y: 8, width: 1.8, height: 4)]
            for rect in bars {
                NSBezierPath(roundedRect: rect, xRadius: 0.7, yRadius: 0.7).fill()
            }
            return true
        }
        image.isTemplate = true
        return image
    }

    public func showRecordingState(_ state: GrafTrayRecordingState) {
        guard model.recordingState != state else { return }
        model.recordingState = state
        updateStatusItem()
    }

    var statusItemLabel: String {
        var parts = ["GRAF"]
        if let label = model.recordingState.label { parts.append(label) }
        if model.appUpdatePresentation.showsSidebarBadge {
            parts.append(model.appUpdatePresentation.bannerTitle)
        }
        if let upcoming = upcomingEventStatusLabel { parts.append(upcoming) }
        return parts.joined(separator: " — ")
    }

    private var upcomingEventStatusLabel: String? {
        guard let event = model.events.first else { return nil }
        let title = model.showUpcomingTitle ? event.safeDisplayTitle() : GrafL10n.tr("common.meeting")
        let time = model.showUpcomingTime ? timeText(for: event) + " · " : ""
        return time + title
    }

    public func refreshLocale() {
        updateStatusItem()
        rebuildMenu()
    }

    private func updateStatusItem() {
        statusItem.button?.image = Self.statusIcon(recordingState: model.recordingState)
        recordingLight.update(state: model.recordingState,
                              reduceMotion: NSWorkspace.shared.accessibilityDisplayShouldReduceMotion)
        statusItem.button?.title = ""
        statusItem.button?.toolTip = statusItemLabel
        statusItem.button?.setAccessibilityLabel(GrafL10n.format("tray.statusItemA11y", ["label": statusItemLabel]))
    }

    public func showUpdate(_ presentation: AppUpdatePresentation, actionEnabled: Bool) {
        guard model.appUpdatePresentation != presentation || model.canCheckForUpdates != actionEnabled else { return }
        model.appUpdatePresentation = presentation
        model.canCheckForUpdates = actionEnabled
        updateStatusItem()
    }

    private func refreshNow() {
        Task { [weak self] in
            guard let self else { return }
            await self.model.refresh()
            self.updateStatusItem()
        }
    }

    @objc func startRecording() {
        guard model.recordingState == .idle || model.recordingState == .failed else { return }
        onStartRecording()
    }

    @objc func stopRecording() {
        guard model.recordingState == .recording || model.recordingState == .paused ||
            model.recordingState == .degraded else { return }
        onStopRecording()
    }

    @objc func muteMicrophone() {
        guard model.recordingState == .recording else { return }
        onMuteMicrophone()
    }

    @objc func unmuteMicrophone() {
        guard model.recordingState == .paused else { return }
        onUnmuteMicrophone()
    }

    @objc private func openSettings() { onOpenSettings() }
    @objc private func focusNotification() { onFocusNotification() }
    @objc private func quitApp() { onQuit() }
    @objc private func openMeetings() { onOpenMeetings() }
    @objc private func openLocalCache() { onOpenLocalCache?() }

    @objc private func updateApp() {
        guard model.canCheckForUpdates else { return }
        onUpdate()
    }

    @objc private func openMeetingLink(_ sender: NSMenuItem) {
        // Re-resolve after selection: a background refresh/sign-out may have removed the event.
        guard let id = sender.representedObject as? String,
              let event = model.events.first(where: { $0.eventId == id }),
              safeMeetingLink(for: event) != nil else { return }
        Task { await CalendarMeetingOpener.openEventFromMenu(id) }
    }
}

// A separate drawing layer keeps the logo a native template while preserving the red light.
// It occupies the same 22 pt canvas and never intercepts the status button's mouse events.
@MainActor
final class GrafRecordingLightView: NSView {
    private var microphoneMuted = false
    private var lightColor: NSColor = .systemRed

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func draw(_ dirtyRect: NSRect) {
        lightColor.setFill()
        NSBezierPath(ovalIn: NSRect(x: 6.5, y: 6.5, width: 9, height: 9)).fill()
        if microphoneMuted {
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current?.compositingOperation = .clear
            NSBezierPath(roundedRect: NSRect(x: 8.2, y: 10.1, width: 5.6, height: 1.8),
                         xRadius: 0.7, yRadius: 0.7).fill()
            NSGraphicsContext.restoreGraphicsState()
        }
    }

    func update(state: GrafTrayRecordingState, reduceMotion: Bool) {
        microphoneMuted = state == .paused
        switch state {
        case .degraded:
            lightColor = .systemOrange
        case .stopping:
            lightColor = .secondaryLabelColor
        default:
            lightColor = .systemRed
        }
        needsDisplay = true
        isHidden = state == .idle || state == .starting || state == .failed
        let animate = !reduceMotion && (state == .recording || state == .paused || state == .degraded)
        if animate {
            guard layer?.animation(forKey: "recordingPulse") == nil else { return }
            let pulse = CABasicAnimation(keyPath: "opacity")
            pulse.fromValue = 1
            pulse.toValue = 0.55
            pulse.duration = 0.9
            pulse.autoreverses = true
            pulse.repeatCount = .infinity
            pulse.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            layer?.add(pulse, forKey: "recordingPulse")
        } else {
            layer?.removeAnimation(forKey: "recordingPulse")
        }
    }
}
