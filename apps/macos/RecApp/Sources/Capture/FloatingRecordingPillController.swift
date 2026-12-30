import AppKit
import QuartzCore
import TwoBrainRecShared

/// Краткое всплывающее уведомление сбоку от плавающей кнопки (не забирает фокус).
public struct FloatingPillNotice: Equatable, Sendable {
    public enum Tone: Equatable, Sendable {
        case mutedSystem
        case mutedRecordingOnly
        case unmuted
        case warning
    }

    public let title: String
    public let subtitle: String
    public let tone: Tone
    public let sequence: UInt64

    public init(title: String, subtitle: String, tone: Tone, sequence: UInt64) {
        self.title = title
        self.subtitle = subtitle
        self.tone = tone
        self.sequence = sequence
    }
}

/// Чистые расчёты геометрии и прилипания к краям экрана для плавающей кнопки (unit-тестируемые без окон).
public enum FloatingRecordingPillLayout {
    public static let pillWidth: CGFloat = 48
    public static let pillHeight: CGFloat = 148
    public static let pillCornerRadius: CGFloat = 24
    public static let defaultEdgeMargin: CGFloat = 16
    public static let snapThreshold: CGFloat = 48
    public static let calloutGap: CGFloat = 10
    public static let calloutMinWidth: CGFloat = 220
    public static let calloutMaxWidth: CGFloat = 328
    public static let calloutMinHeight: CGFloat = 58
    public static let calloutWidth: CGFloat = 264
    public static let calloutHeight: CGFloat = 58
    public static let calloutHorizontalPadding: CGFloat = 14
    public static let calloutVerticalPadding: CGFloat = 10
    public static let calloutDotLeadingSpace: CGFloat = 18
    public static let calloutTextSpacing: CGFloat = 3

    public static func defaultFrame(in visibleFrame: NSRect) -> NSRect {
        let x = visibleFrame.maxX - pillWidth - defaultEdgeMargin
        let y = visibleFrame.minY + (visibleFrame.height - pillHeight) * 0.56
        return clampedOrigin(NSPoint(x: x, y: y), in: visibleFrame)
    }

    public static func clampedOrigin(_ origin: NSPoint, in visibleFrame: NSRect) -> NSRect {
        let maxX = max(visibleFrame.minX, visibleFrame.maxX - pillWidth)
        let maxY = max(visibleFrame.minY, visibleFrame.maxY - pillHeight)
        let x = min(max(origin.x, visibleFrame.minX), maxX)
        let y = min(max(origin.y, visibleFrame.minY), maxY)
        return NSRect(x: round(x), y: round(y), width: pillWidth, height: pillHeight)
    }

    public static func snappedFrame(afterDrag origin: NSPoint, in visibleFrame: NSRect) -> NSRect {
        var rect = clampedOrigin(origin, in: visibleFrame)
        let distanceLeft = rect.minX - visibleFrame.minX
        let distanceRight = visibleFrame.maxX - rect.maxX
        if distanceLeft <= snapThreshold && distanceLeft <= distanceRight {
            rect.origin.x = visibleFrame.minX + min(defaultEdgeMargin, max(0, visibleFrame.width - pillWidth))
        } else if distanceRight <= snapThreshold {
            rect.origin.x = max(visibleFrame.minX, visibleFrame.maxX - pillWidth - defaultEdgeMargin)
        }
        return clampedOrigin(rect.origin, in: visibleFrame)
    }

    public static func calloutSize(
        title: String,
        subtitle: String,
        maxWidth: CGFloat = calloutMaxWidth
    ) -> NSSize {
        let chromeWidth = calloutHorizontalPadding + calloutDotLeadingSpace + calloutHorizontalPadding
        // Оставляем запас под внутренний отступ NSTextFieldCell (~2 pt с каждой стороны).
        let textCellInset: CGFloat = 4
        let maxTextWidth = max(120, maxWidth - chromeWidth - textCellInset)
        let titleFont = NSFont.systemFont(ofSize: 13, weight: .semibold)
        let subtitleFont = NSFont.systemFont(ofSize: 11.5, weight: .regular)
        let options: NSString.DrawingOptions = [.usesLineFragmentOrigin, .usesFontLeading]

        let titleRect = (title as NSString).boundingRect(
            with: NSSize(width: maxTextWidth, height: 1_000),
            options: options,
            attributes: [.font: titleFont]
        )
        let subtitleRect = subtitle.isEmpty ? .zero : (subtitle as NSString).boundingRect(
            with: NSSize(width: maxTextWidth, height: 1_000),
            options: options,
            attributes: [.font: subtitleFont]
        )

        let widestLine = max(ceil(titleRect.width), ceil(subtitleRect.width))
        let width = min(maxWidth, max(calloutMinWidth, widestLine + chromeWidth + textCellInset))
        let textHeight = ceil(titleRect.height) + (subtitle.isEmpty ? 0 : calloutTextSpacing + ceil(subtitleRect.height))
        let height = max(calloutMinHeight, textHeight + calloutVerticalPadding * 2)
        return NSSize(width: ceil(width), height: ceil(height))
    }

    public static func calloutFrame(
        nextTo pillFrame: NSRect,
        in visibleFrame: NSRect,
        size: NSSize = NSSize(width: calloutWidth, height: calloutHeight)
    ) -> NSRect {
        let width = min(size.width, max(160, visibleFrame.width - 16))
        let height = min(size.height, max(44, visibleFrame.height - 16))
        let placeOnLeft = pillFrame.midX >= visibleFrame.midX
        var x = placeOnLeft
            ? pillFrame.minX - calloutGap - width
            : pillFrame.maxX + calloutGap
        x = min(max(x, visibleFrame.minX + 8), max(visibleFrame.minX + 8, visibleFrame.maxX - width - 8))
        var y = pillFrame.midY - height / 2
        y = min(max(y, visibleFrame.minY + 8), max(visibleFrame.minY + 8, visibleFrame.maxY - height - 8))
        return NSRect(x: round(x), y: round(y), width: round(width), height: round(height))
    }

    public static func shouldShowPill(
        sessionState: CaptureSessionState?,
        hiddenForSession: Bool
    ) -> Bool {
        guard !hiddenForSession, let sessionState else { return false }
        switch sessionState {
        case .starting, .active, .paused, .degraded:
            return true
        case .idle, .detecting, .ready, .stopping, .stopped, .failed, .finalized:
            return false
        }
    }
}

/// Плавающая кнопка управления микрофоном и записью поверх всех окон (по ориентиру Krisp 3.20.9 `widget-main-view`).
/// - Не забирает фокус у Zoom / Teams / Google Meet / браузера (`.nonactivatingPanel`).
/// - Скрывается из демонстрации экрана (`sharingType = .none`).
/// - Регистрирует свой прямоугольник в `DesktopNotificationPresenter`, чтобы карточки уведомлений её не перекрывали.
@MainActor
public final class FloatingRecordingPillController: NSObject {
    private let preferences: InterfacePreferencesStore
    private let onToggleMicrophone: () -> Void
    private let onStopRecording: () -> Void
    private let onOpenMainWindow: () -> Void

    private var panel: FloatingPillPanel?
    private var pillView: FloatingPillContentView?
    private var calloutPanel: FloatingPillPanel?
    private var calloutView: FloatingPillCalloutView?
    private var calloutDismissTask: Task<Void, Never>?
    private var elapsedTimer: Timer?
    private nonisolated(unsafe) var screenObserver: NSObjectProtocol?
    private let protectedRegionID = UUID()
    private var currentSnapshot = DesktopControlSnapshot()
    private var hiddenForCurrentSession = false
    private var lastSessionID: String?
    private var lastNoticeSequence: UInt64 = 0
    private var lastCalloutSize = NSSize(
        width: FloatingRecordingPillLayout.calloutWidth,
        height: FloatingRecordingPillLayout.calloutHeight
    )
    private var canHideForSession = true

    public var isVisible: Bool { panel?.isVisible == true }
    var currentFrame: NSRect? { panel?.frame }

    public init(
        preferences: InterfacePreferencesStore = InterfacePreferencesStore(),
        onToggleMicrophone: @escaping () -> Void,
        onStopRecording: @escaping () -> Void,
        onOpenMainWindow: @escaping () -> Void
    ) {
        self.preferences = preferences
        self.onToggleMicrophone = onToggleMicrophone
        self.onStopRecording = onStopRecording
        self.onOpenMainWindow = onOpenMainWindow
        super.init()
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.reclampToVisibleScreen()
            }
        }
    }

    deinit {
        if let screenObserver {
            NotificationCenter.default.removeObserver(screenObserver)
        }
        let regionID = protectedRegionID
        Task { @MainActor in
            DesktopNotificationPresenter.shared.card.unregisterProtectedRegion(id: regionID)
        }
    }

    public func update(snapshot: DesktopControlSnapshot, canHideForSession: Bool = true) {
        self.canHideForSession = canHideForSession
        let sessionID = snapshot.session?.id
        if sessionID != lastSessionID {
            lastSessionID = sessionID
            hiddenForCurrentSession = false
        }
        currentSnapshot = snapshot

        let shouldShow = FloatingRecordingPillLayout.shouldShowPill(
            sessionState: snapshot.session?.state,
            hiddenForSession: hiddenForCurrentSession && canHideForSession
        )

        if shouldShow {
            ensurePanel()
            pillView?.update(snapshot: snapshot, elapsedText: elapsedText(for: snapshot))
            if panel?.isVisible != true {
                positionPanelOnShow()
                panel?.orderFrontRegardless()
                registerProtectedRegion()
            }
            startElapsedTimer()
            if let notice = snapshot.pillNotice, notice.sequence != lastNoticeSequence {
                lastNoticeSequence = notice.sequence
                showCallout(notice)
            }
        } else {
            hideAll()
        }
    }

    public func updateGlobalHotkeyLabel(_ label: String?) {
        currentSnapshot.globalHotkeyLabel = label
        if panel?.isVisible == true {
            pillView?.update(snapshot: currentSnapshot, elapsedText: elapsedText(for: currentSnapshot))
        }
    }

    public func refreshLocale() {
        if panel?.isVisible == true {
            pillView?.update(snapshot: currentSnapshot, elapsedText: elapsedText(for: currentSnapshot))
        }
    }

    public func resetPosition() {
        preferences.saveFloatingPillOrigin(nil)
        guard let panel, let screen = targetScreen(for: nil) else { return }
        let frame = FloatingRecordingPillLayout.defaultFrame(in: screen.visibleFrame)
        panel.setFrame(frame, display: true, animate: !reduceMotion)
        DesktopNotificationPresenter.shared.card.scheduleProtectedPlacement()
    }

    public func hideUntilNextRecording() {
        guard canHideForSession else { return }
        hiddenForCurrentSession = true
        hideAll()
    }

    public func tearDown() {
        hideAll()
        if let screenObserver {
            NotificationCenter.default.removeObserver(screenObserver)
            self.screenObserver = nil
        }
        panel?.close()
        panel = nil
        pillView = nil
        calloutPanel?.close()
        calloutPanel = nil
        calloutView = nil
    }

    private func hideAll() {
        stopElapsedTimer()
        pillView?.resetDragState()
        calloutDismissTask?.cancel()
        calloutDismissTask = nil
        calloutPanel?.orderOut(nil)
        panel?.orderOut(nil)
        DesktopNotificationPresenter.shared.card.unregisterProtectedRegion(id: protectedRegionID)
    }

    private func ensurePanel() {
        if panel != nil { return }
        let screen = targetScreen(for: preferences.floatingPillOrigin) ?? NSScreen.main
        let initialFrame = screen.map {
            if let saved = preferences.floatingPillOrigin {
                return FloatingRecordingPillLayout.snappedFrame(afterDrag: saved, in: $0.visibleFrame)
            }
            return FloatingRecordingPillLayout.defaultFrame(in: $0.visibleFrame)
        } ?? NSRect(x: 100, y: 300, width: FloatingRecordingPillLayout.pillWidth, height: FloatingRecordingPillLayout.pillHeight)

        let window = FloatingPillPanel(
            contentRect: initialFrame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        window.level = .statusBar
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        window.hidesOnDeactivate = false
        window.isReleasedWhenClosed = false
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = true
        window.isMovable = false
        window.sharingType = .none
        window.identifier = NSUserInterfaceItemIdentifier("graf-floating-recording-pill")

        let view = FloatingPillContentView(
            frame: NSRect(origin: .zero, size: initialFrame.size),
            onToggleMicrophone: { [weak self] in self?.onToggleMicrophone() },
            onStopRecording: { [weak self] in self?.onStopRecording() },
            onOpenMainWindow: { [weak self] in self?.onOpenMainWindow() },
            onDragOriginChanged: { [weak self] delta in self?.movePanel(by: delta) },
            onDragEnded: { [weak self] in self?.snapAndPersistPanel() },
            onContextMenu: { [weak self] in self?.makeContextMenu() ?? NSMenu() }
        )
        window.contentView = view
        panel = window
        pillView = view
    }

    private func positionPanelOnShow() {
        guard let panel, let screen = targetScreen(for: preferences.floatingPillOrigin) else { return }
        let frame = preferences.floatingPillOrigin.map {
            FloatingRecordingPillLayout.snappedFrame(afterDrag: $0, in: screen.visibleFrame)
        } ?? FloatingRecordingPillLayout.defaultFrame(in: screen.visibleFrame)
        panel.setFrame(frame, display: true)
    }

    private func movePanel(by delta: NSPoint) {
        guard let panel else { return }
        var origin = panel.frame.origin
        origin.x += delta.x
        origin.y += delta.y
        let unionScreen = NSScreen.screens.first { $0.frame.contains(NSPoint(x: origin.x + FloatingRecordingPillLayout.pillWidth / 2, y: origin.y + FloatingRecordingPillLayout.pillHeight / 2)) }
            ?? targetScreen(for: origin)
        if let unionScreen {
            let clamped = FloatingRecordingPillLayout.clampedOrigin(origin, in: unionScreen.visibleFrame)
            panel.setFrameOrigin(clamped.origin)
        } else {
            panel.setFrameOrigin(origin)
        }
        repositionCalloutIfVisible()
    }

    private func snapAndPersistPanel() {
        guard let panel else { return }
        let center = NSPoint(x: panel.frame.midX, y: panel.frame.midY)
        guard let screen = NSScreen.screens.first(where: { $0.frame.contains(center) }) ?? NSScreen.main else { return }
        let snapped = FloatingRecordingPillLayout.snappedFrame(afterDrag: panel.frame.origin, in: screen.visibleFrame)
        panel.setFrame(snapped, display: true, animate: !reduceMotion)
        preferences.saveFloatingPillOrigin(snapped.origin)
        repositionCalloutIfVisible()
        DesktopNotificationPresenter.shared.card.scheduleProtectedPlacement()
    }

    private func reclampToVisibleScreen() {
        guard let panel, panel.isVisible, let screen = targetScreen(for: panel.frame.origin) else { return }
        let clamped = FloatingRecordingPillLayout.snappedFrame(afterDrag: panel.frame.origin, in: screen.visibleFrame)
        panel.setFrame(clamped, display: true)
        repositionCalloutIfVisible()
        DesktopNotificationPresenter.shared.card.scheduleProtectedPlacement()
    }

    private func targetScreen(for savedOrigin: NSPoint?) -> NSScreen? {
        if let savedOrigin {
            let probe = NSRect(origin: savedOrigin, size: NSSize(width: FloatingRecordingPillLayout.pillWidth, height: FloatingRecordingPillLayout.pillHeight))
            if let match = NSScreen.screens.first(where: { $0.visibleFrame.intersects(probe) }) {
                return match
            }
        }
        return NSScreen.main ?? NSScreen.screens.first
    }

    private func registerProtectedRegion() {
        DesktopNotificationPresenter.shared.card.registerProtectedRegion(id: protectedRegionID) { [weak self] in
            guard let self, let panel = self.panel, panel.isVisible else { return nil }
            return panel.frame
        }
    }

    private func showCallout(_ notice: FloatingPillNotice) {
        guard let panel, panel.isVisible, let screen = targetScreen(for: panel.frame.origin) else { return }
        let maxAvailableWidth = max(
            FloatingRecordingPillLayout.calloutMinWidth,
            min(FloatingRecordingPillLayout.calloutMaxWidth, screen.visibleFrame.width - 32)
        )
        let size = FloatingRecordingPillLayout.calloutSize(
            title: notice.title,
            subtitle: notice.subtitle,
            maxWidth: maxAvailableWidth
        )
        lastCalloutSize = size
        let targetFrame = FloatingRecordingPillLayout.calloutFrame(
            nextTo: panel.frame,
            in: screen.visibleFrame,
            size: size
        )
        if calloutPanel == nil {
            let popup = FloatingPillPanel(
                contentRect: targetFrame,
                styleMask: [.borderless, .nonactivatingPanel],
                backing: .buffered,
                defer: false
            )
            popup.level = .statusBar
            popup.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
            popup.hidesOnDeactivate = false
            popup.isReleasedWhenClosed = false
            popup.isOpaque = false
            popup.backgroundColor = .clear
            popup.hasShadow = true
            popup.ignoresMouseEvents = true
            popup.sharingType = .none
            let view = FloatingPillCalloutView(frame: NSRect(origin: .zero, size: targetFrame.size))
            popup.contentView = view
            calloutPanel = popup
            calloutView = view
        }
        calloutPanel?.setFrame(targetFrame, display: false)
        calloutView?.frame = NSRect(origin: .zero, size: targetFrame.size)
        calloutView?.update(notice: notice)
        calloutPanel?.displayIfNeeded()
        calloutPanel?.alphaValue = reduceMotion ? 1 : 0
        calloutPanel?.orderFrontRegardless()
        if !reduceMotion {
            NSAnimationContext.runAnimationGroup { context in
                context.duration = 0.16
                calloutPanel?.animator().alphaValue = 1
            }
        }
        let noticeSequence = notice.sequence
        calloutDismissTask?.cancel()
        calloutDismissTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(2600))
            guard let self, !Task.isCancelled, self.lastNoticeSequence == noticeSequence else { return }
            if self.reduceMotion {
                self.calloutPanel?.orderOut(nil)
            } else {
                NSAnimationContext.runAnimationGroup({ context in
                    context.duration = 0.2
                    self.calloutPanel?.animator().alphaValue = 0
                }, completionHandler: { [weak self] in
                    Task { @MainActor [weak self] in
                        guard let self, self.lastNoticeSequence == noticeSequence else { return }
                        self.calloutPanel?.orderOut(nil)
                    }
                })
            }
        }
    }

    private func repositionCalloutIfVisible() {
        guard let panel, let calloutPanel, calloutPanel.isVisible,
              let screen = targetScreen(for: panel.frame.origin) else { return }
        if let notice = currentSnapshot.pillNotice {
            let maxWidth = min(
                FloatingRecordingPillLayout.calloutMaxWidth,
                max(160, screen.visibleFrame.width - 16)
            )
            lastCalloutSize = FloatingRecordingPillLayout.calloutSize(
                title: notice.title,
                subtitle: notice.subtitle,
                maxWidth: maxWidth
            )
        }
        calloutPanel.setFrame(
            FloatingRecordingPillLayout.calloutFrame(
                nextTo: panel.frame,
                in: screen.visibleFrame,
                size: lastCalloutSize
            ),
            display: true
        )
    }

    private func makeContextMenu() -> NSMenu {
        let menu = NSMenu(title: "GRAF")
        menu.autoenablesItems = false
        let elapsed = elapsedText(for: currentSnapshot)
        let titleText: String
        switch currentSnapshot.session?.state {
        case .paused:
            titleText = GrafL10n.format("pill.menu.paused", ["elapsed": elapsed])
        case .degraded:
            titleText = GrafL10n.format("pill.menu.degraded", ["elapsed": elapsed])
        case .starting:
            titleText = GrafL10n.tr("pill.menu.starting")
        default:
            titleText = GrafL10n.format("pill.menu.recording", ["elapsed": elapsed])
        }
        let header = menu.addItem(withTitle: titleText, action: nil, keyEquivalent: "")
        header.isEnabled = false
        if currentSnapshot.session?.state == .paused {
            let scopeText: String
            switch currentSnapshot.microphoneMuteScope {
            case .systemAndRecording:
                scopeText = GrafL10n.tr("pill.scope.systemAndRecording")
            case .recordingOnly:
                scopeText = GrafL10n.tr("pill.scope.recordingOnly")
            case .externalSystem:
                scopeText = GrafL10n.tr("pill.scope.externalSystem")
            case .externalUnmuteConflict:
                scopeText = GrafL10n.tr("pill.scope.externalUnmuteConflict")
            case .none:
                scopeText = GrafL10n.tr("pill.scope.none")
            }
            let scopeItem = menu.addItem(withTitle: scopeText, action: nil, keyEquivalent: "")
            scopeItem.isEnabled = false
        }
        menu.addItem(.separator())

        let shortcutSuffix = currentSnapshot.globalHotkeyLabel.map { " (\($0))" } ?? ""
        let isPaused = currentSnapshot.session?.state == .paused
        let canToggle = currentSnapshot.session?.state == .active || isPaused
        let micTitle = (isPaused ? SystemAudioStatusLabels.resumeButtonTitle : SystemAudioStatusLabels.pauseButtonTitle) + shortcutSuffix
        let micItem = menu.addItem(withTitle: micTitle, action: #selector(contextToggleMic), keyEquivalent: "")
        micItem.target = self
        micItem.isEnabled = canToggle && !currentSnapshot.transitioning

        let stopItem = menu.addItem(withTitle: SystemAudioStatusLabels.stopButtonTitle, action: #selector(contextStop), keyEquivalent: "")
        stopItem.target = self
        stopItem.isEnabled = !currentSnapshot.stopping && currentSnapshot.session?.stopActionAvailable == true

        menu.addItem(.separator())
        let openItem = menu.addItem(withTitle: GrafL10n.tr("tray.openGraf"), action: #selector(contextOpen), keyEquivalent: "")
        openItem.target = self
        let resetItem = menu.addItem(withTitle: GrafL10n.tr("pill.menu.resetPosition"), action: #selector(contextReset), keyEquivalent: "")
        resetItem.target = self
        if canHideForSession {
            let hideItem = menu.addItem(withTitle: GrafL10n.tr("pill.menu.hideUntilNext"), action: #selector(contextHide), keyEquivalent: "")
            hideItem.target = self
        }
        return menu
    }

    @objc private func contextToggleMic() { onToggleMicrophone() }
    @objc private func contextStop() { onStopRecording() }
    @objc private func contextOpen() { onOpenMainWindow() }
    @objc private func contextReset() { resetPosition() }
    @objc private func contextHide() { hideUntilNextRecording() }

    private func startElapsedTimer() {
        guard elapsedTimer == nil else { return }
        let timer = Timer(timeInterval: 1.0, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.panel?.isVisible == true else { return }
                self.pillView?.updateElapsed(
                    snapshot: self.currentSnapshot,
                    elapsedText: self.elapsedText(for: self.currentSnapshot)
                )
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        elapsedTimer = timer
    }

    private func stopElapsedTimer() {
        elapsedTimer?.invalidate()
        elapsedTimer = nil
    }

    private func elapsedText(for snapshot: DesktopControlSnapshot) -> String {
        guard let start = snapshot.session?.startedAt else { return RecordingElapsedFormat.text(seconds: 0) }
        let end = snapshot.session?.stoppedAt ?? Date()
        return RecordingElapsedFormat.text(seconds: Int(max(0, end.timeIntervalSince(start))))
    }

    private var reduceMotion: Bool {
        NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
    }
}

private final class FloatingPillPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

@MainActor
private final class FloatingPillContentView: NSView {
    private let gripView = FloatingGripView()
    private let logoView = GrafPillLogoView()
    private let micButton = PillRoundButton(size: 36)
    private let stopButton = PillRoundButton(size: 30)
    private var trackingArea: NSTrackingArea?
    private var dragStartScreen: NSPoint?
    private var didDrag = false
    private var cursorPushed = false
    private var isHovered = false
    private var pulseInstalled = false

    private let onToggleMicrophone: () -> Void
    private let onStopRecording: () -> Void
    private let onOpenMainWindow: () -> Void
    private let onDragOriginChanged: (NSPoint) -> Void
    private let onDragEnded: () -> Void
    private let onContextMenu: () -> NSMenu

    init(
        frame: NSRect,
        onToggleMicrophone: @escaping () -> Void,
        onStopRecording: @escaping () -> Void,
        onOpenMainWindow: @escaping () -> Void,
        onDragOriginChanged: @escaping (NSPoint) -> Void,
        onDragEnded: @escaping () -> Void,
        onContextMenu: @escaping () -> NSMenu
    ) {
        self.onToggleMicrophone = onToggleMicrophone
        self.onStopRecording = onStopRecording
        self.onOpenMainWindow = onOpenMainWindow
        self.onDragOriginChanged = onDragOriginChanged
        self.onDragEnded = onDragEnded
        self.onContextMenu = onContextMenu
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = FloatingRecordingPillLayout.pillCornerRadius
        layer?.borderWidth = 1
        layer?.masksToBounds = true

        gripView.frame = NSRect(x: 0, y: frame.height - 18, width: frame.width, height: 14)
        gripView.alphaValue = 0.0
        addSubview(gripView)

        logoView.wantsLayer = true
        logoView.frame = NSRect(x: (frame.width - 22) / 2, y: 104, width: 22, height: 22)
        logoView.onPress = onOpenMainWindow
        logoView.setAccessibilityElement(true)
        logoView.setAccessibilityRole(.button)
        logoView.setAccessibilityLabel(GrafL10n.tr("tray.openGraf"))
        addSubview(logoView)

        micButton.frame = NSRect(x: (frame.width - 36) / 2, y: 56, width: 36, height: 36)
        micButton.target = self
        micButton.action = #selector(micTapped)
        micButton.setAccessibilityIdentifier("graf.floating-pill.mic-button")
        addSubview(micButton)

        stopButton.frame = NSRect(x: (frame.width - 30) / 2, y: 14, width: 30, height: 30)
        stopButton.target = self
        stopButton.action = #selector(stopTapped)
        stopButton.setAccessibilityIdentifier("graf.floating-pill.stop-button")
        addSubview(stopButton)

        applyThemeColors()
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) не поддерживается") }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyThemeColors()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let trackingArea { removeTrackingArea(trackingArea) }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        trackingArea = area
    }

    override func mouseEntered(with event: NSEvent) {
        isHovered = true
        updateGripVisibility()
    }

    override func mouseExited(with event: NSEvent) {
        isHovered = false
        updateGripVisibility()
    }

    func resetDragState() {
        if cursorPushed {
            NSCursor.pop()
            cursorPushed = false
        }
        dragStartScreen = nil
        didDrag = false
    }

    override func mouseDown(with event: NSEvent) {
        resetDragState()
        dragStartScreen = NSEvent.mouseLocation
    }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .openHand)
        addCursorRect(logoView.frame.insetBy(dx: -4, dy: -4), cursor: .pointingHand)
    }

    override func mouseDragged(with event: NSEvent) {
        guard let previous = dragStartScreen else { return }
        let current = NSEvent.mouseLocation
        let delta = NSPoint(x: current.x - previous.x, y: current.y - previous.y)
        if !didDrag && (abs(delta.x) > 1 || abs(delta.y) > 1) {
            didDrag = true
            if !cursorPushed {
                NSCursor.closedHand.push()
                cursorPushed = true
            }
        }
        guard didDrag else { return }
        dragStartScreen = current
        onDragOriginChanged(delta)
    }

    override func mouseUp(with event: NSEvent) {
        let wasDragging = didDrag
        resetDragState()
        if wasDragging {
            onDragEnded()
        } else {
            let localPoint = convert(event.locationInWindow, from: nil)
            if logoView.frame.insetBy(dx: -4, dy: -4).contains(localPoint) {
                onOpenMainWindow()
            }
        }
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        onContextMenu()
    }

    func updateElapsed(snapshot: DesktopControlSnapshot, elapsedText: String) {
        let state = snapshot.session?.state
        let statusDescription = state == .paused
            ? GrafL10n.format("pill.status.paused", ["elapsed": elapsedText])
            : (state == .degraded
                ? GrafL10n.format("pill.status.degraded", ["elapsed": elapsedText])
                : (state == .starting
                    ? GrafL10n.tr("pill.status.starting")
                    : GrafL10n.format("pill.status.recording", ["elapsed": elapsedText])))
        logoView.toolTip = statusDescription
        logoView.setAccessibilityLabel(statusDescription)
        self.toolTip = GrafL10n.format("pill.tooltipWithMenuHint", ["status": statusDescription])
    }

    func update(snapshot: DesktopControlSnapshot, elapsedText: String) {
        let isDark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        let state = snapshot.session?.state
        let isPaused = state == .paused
        let isDegraded = state == .degraded
        let isStarting = state == .starting
        let canToggle = (state == .active || isPaused) && !snapshot.transitioning
        let canStop = !snapshot.stopping && snapshot.session?.stopActionAvailable == true
        let hotkeyHint = snapshot.globalHotkeyLabel.map { " (\($0))" } ?? ""

        let dotColor: NSColor
        if isPaused || isDegraded {
            dotColor = isDark
                ? NSColor(srgbRed: 0.941, green: 0.655, blue: 0.259, alpha: 1) // #F0A742
                : NSColor(srgbRed: 0.604, green: 0.357, blue: 0.0, alpha: 1)   // #9A5B00
        } else if isStarting {
            dotColor = isDark
                ? NSColor(srgbRed: 0.671, green: 0.600, blue: 1.000, alpha: 1) // #AB99FF
                : NSColor(srgbRed: 0.384, green: 0.282, blue: 0.835, alpha: 1) // #6248D5
        } else {
            dotColor = NSColor(srgbRed: 0.922, green: 0.227, blue: 0.255, alpha: 1) // #EB3A41
        }
        logoView.tintColor = dotColor
        updateElapsed(snapshot: snapshot, elapsedText: elapsedText)

        let shouldPulse = !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion && (state == .active || isPaused || isDegraded)
        if shouldPulse && !pulseInstalled {
            let pulse = CABasicAnimation(keyPath: "opacity")
            pulse.fromValue = 1.0
            pulse.toValue = 0.36
            pulse.duration = 0.9
            pulse.autoreverses = true
            pulse.repeatCount = .infinity
            pulse.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            logoView.layer?.add(pulse, forKey: "grafPillPulse")
            pulseInstalled = true
        } else if !shouldPulse && pulseInstalled {
            logoView.layer?.removeAnimation(forKey: "grafPillPulse")
            pulseInstalled = false
        }

        micButton.isEnabled = canToggle
        if isPaused {
            let isPartial = snapshot.microphoneMuteScope == .recordingOnly
            let isConflict = snapshot.microphoneMuteScope == .externalUnmuteConflict
            let fillColor = (isPartial || isConflict)
                ? NSColor(srgbRed: 0.851, green: 0.467, blue: 0.024, alpha: 1) // #D97706
                : NSColor(srgbRed: 0.922, green: 0.227, blue: 0.255, alpha: 1) // #EB3A41
            micButton.configure(
                symbolName: isConflict ? "exclamationmark.triangle.fill" : "mic.slash.fill",
                backgroundColor: fillColor,
                iconColor: .white,
                borderColor: isConflict ? .white : nil
            )
            let micTooltip = isConflict
                ? GrafL10n.format("pill.micTooltip.conflict", ["hotkey": hotkeyHint])
                : isPartial
                    ? GrafL10n.format("pill.micTooltip.partial", ["hotkey": hotkeyHint])
                    : GrafL10n.format("pill.micTooltip.unmute", ["hotkey": hotkeyHint])
            micButton.toolTip = micTooltip
            micButton.setAccessibilityLabel(SystemAudioStatusLabels.resumeButtonTitle)
            micButton.setAccessibilityHelp(micTooltip)
        } else if isDegraded {
            micButton.configure(
                symbolName: "mic.slash",
                backgroundColor: isDark ? NSColor(white: 1, alpha: 0.08) : NSColor(white: 0, alpha: 0.06),
                iconColor: NSColor(srgbRed: 0.941, green: 0.655, blue: 0.259, alpha: 1),
                borderColor: nil
            )
            micButton.toolTip = GrafL10n.tr("pill.micTooltip.degraded")
            micButton.setAccessibilityLabel(GrafL10n.tr("pill.micA11y.unavailable"))
        } else {
            micButton.configure(
                symbolName: "mic.fill",
                backgroundColor: isDark ? NSColor(srgbRed: 0.227, green: 0.239, blue: 0.247, alpha: 1) : NSColor(srgbRed: 0.918, green: 0.925, blue: 0.941, alpha: 1),
                iconColor: isDark ? .white : NSColor(srgbRed: 0.110, green: 0.122, blue: 0.125, alpha: 1),
                borderColor: nil
            )
            let micTooltip = GrafL10n.format("pill.micTooltip.muteEverywhere", ["hotkey": hotkeyHint])
            micButton.toolTip = micTooltip
            micButton.setAccessibilityLabel(SystemAudioStatusLabels.pauseButtonTitle)
            micButton.setAccessibilityHelp(micTooltip)
        }

        stopButton.isEnabled = canStop
        stopButton.configure(
            symbolName: "stop.fill",
            backgroundColor: isDark ? NSColor(white: 1, alpha: 0.10) : NSColor(white: 0, alpha: 0.07),
            iconColor: isDark ? NSColor(srgbRed: 1.0, green: 0.420, blue: 0.420, alpha: 1) : NSColor(srgbRed: 0.706, green: 0.137, blue: 0.173, alpha: 1),
            borderColor: nil
        )
        stopButton.toolTip = SystemAudioStatusLabels.stopButtonTitle
        stopButton.setAccessibilityLabel(SystemAudioStatusLabels.stopButtonTitle)
        applyThemeColors()
    }

    private func applyThemeColors() {
        let isDark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        layer?.backgroundColor = (isDark
            ? NSColor(srgbRed: 0.110, green: 0.122, blue: 0.125, alpha: 0.95) // #1C1F20
            : NSColor(srgbRed: 0.996, green: 0.996, blue: 0.996, alpha: 0.97) // #FEFEFE
        ).cgColor
        layer?.borderColor = (isDark
            ? NSColor(srgbRed: 0.227, green: 0.239, blue: 0.247, alpha: 1.0) // #3A3D3F
            : NSColor(srgbRed: 0.824, green: 0.827, blue: 0.831, alpha: 1.0) // #D2D3D4
        ).cgColor
        gripView.isDark = isDark
    }

    private func updateGripVisibility() {
        if NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
            gripView.alphaValue = isHovered ? 0.85 : 0.0
        } else {
            NSAnimationContext.runAnimationGroup { context in
                context.duration = 0.14
                gripView.animator().alphaValue = isHovered ? 0.85 : 0.0
            }
        }
    }

    @objc private func micTapped() { onToggleMicrophone() }
    @objc private func stopTapped() { onStopRecording() }
}

/// Узнаваемый логотип GRAF (phi-кольцо из строки состояния `CalendarTrayController.statusIcon`)
/// с точкой записи внутри — сразу отличает плавающую кнопку GRAF от других программ.
private final class GrafPillLogoView: NSView {
    var tintColor: NSColor = NSColor(srgbRed: 0.922, green: 0.227, blue: 0.255, alpha: 1) {
        didSet { needsDisplay = true }
    }
    var onPress: (() -> Void)?

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func accessibilityPerformPress() -> Bool {
        guard let onPress else { return false }
        onPress()
        return true
    }

    override func draw(_ dirtyRect: NSRect) {
        guard bounds.width > 0, bounds.height > 0 else { return }
        let scaleX = bounds.width / 22.0
        let scaleY = bounds.height / 22.0
        let context = NSGraphicsContext.current?.cgContext
        context?.saveGState()
        context?.scaleBy(x: scaleX, y: scaleY)

        tintColor.setFill()
        tintColor.setStroke()

        let ring = NSBezierPath(ovalIn: NSRect(x: 3, y: 3, width: 16, height: 16))
        ring.lineWidth = 1.9
        ring.stroke()

        for rect in [NSRect(x: 10, y: 0.5, width: 2, height: 3.5),
                     NSRect(x: 10, y: 18, width: 2, height: 3.5)] {
            NSBezierPath(roundedRect: rect, xRadius: 0.7, yRadius: 0.7).fill()
        }

        NSBezierPath(ovalIn: NSRect(x: 8, y: 8, width: 6, height: 6)).fill()
        context?.restoreGState()
    }
}

private final class FloatingGripView: NSView {
    var isDark = true { didSet { needsDisplay = true } }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    override func draw(_ dirtyRect: NSRect) {
        let color = isDark ? NSColor(white: 1, alpha: 0.45) : NSColor(white: 0, alpha: 0.35)
        color.setFill()
        let dotSize: CGFloat = 3
        let spacing: CGFloat = 6
        let totalWidth = dotSize * 3 + spacing * 2
        let startX = (bounds.width - totalWidth) / 2
        let y = (bounds.height - dotSize) / 2
        for i in 0..<3 {
            NSBezierPath(ovalIn: NSRect(x: startX + CGFloat(i) * (dotSize + spacing), y: y, width: dotSize, height: dotSize)).fill()
        }
    }
}

private final class PillRoundButton: NSButton {
    private let size: CGFloat
    private var baseBackgroundColor: NSColor = .clear
    private var isHovered = false
    private var isPressed = false
    private var trackingArea: NSTrackingArea?

    init(size: CGFloat) {
        self.size = size
        super.init(frame: NSRect(x: 0, y: 0, width: size, height: size))
        wantsLayer = true
        isBordered = false
        bezelStyle = .regularSquare
        imagePosition = .imageOnly
        layer?.cornerRadius = size / 2
        layer?.masksToBounds = true
        setButtonType(.momentaryPushIn)
    }
    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) не поддерживается") }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let trackingArea { removeTrackingArea(trackingArea) }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        trackingArea = area
    }

    override func mouseEntered(with event: NSEvent) {
        isHovered = true
        refreshInteractiveAppearance()
    }

    override func mouseExited(with event: NSEvent) {
        isHovered = false
        isPressed = false
        refreshInteractiveAppearance()
    }

    override func mouseDown(with event: NSEvent) {
        guard isEnabled else { return }
        isPressed = true
        refreshInteractiveAppearance()
        super.mouseDown(with: event)
        isPressed = false
        refreshInteractiveAppearance()
    }

    override func resetCursorRects() {
        if isEnabled {
            addCursorRect(bounds, cursor: .pointingHand)
        }
    }

    func configure(symbolName: String, backgroundColor: NSColor, iconColor: NSColor, borderColor: NSColor?) {
        baseBackgroundColor = backgroundColor
        layer?.borderWidth = borderColor == nil ? 0 : 1.5
        layer?.borderColor = borderColor?.cgColor
        let symbolConfig = NSImage.SymbolConfiguration(pointSize: size >= 36 ? 15 : 12, weight: .semibold)
            .applying(.init(paletteColors: [iconColor]))
        image = NSImage(systemSymbolName: symbolName, accessibilityDescription: nil)?
            .withSymbolConfiguration(symbolConfig)
        contentTintColor = iconColor
        refreshInteractiveAppearance()
    }

    private func refreshInteractiveAppearance() {
        guard isEnabled else {
            layer?.backgroundColor = baseBackgroundColor.cgColor
            alphaValue = 0.45
            return
        }
        alphaValue = isPressed ? 0.82 : 1.0
        if isHovered || isPressed {
            let isDark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            let blendTarget: NSColor = isDark ? .white : .black
            let fraction: CGFloat = isPressed ? 0.16 : 0.10
            let adjusted = baseBackgroundColor.blended(withFraction: fraction, of: blendTarget) ?? baseBackgroundColor
            layer?.backgroundColor = adjusted.cgColor
        } else {
            layer?.backgroundColor = baseBackgroundColor.cgColor
        }
    }
}

@MainActor
private final class FloatingPillCalloutView: NSView {
    private let titleLabel = NSTextField(labelWithString: "")
    private let subtitleLabel = NSTextField(labelWithString: "")
    private let dotView = NSView()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.borderWidth = 1
        layer?.masksToBounds = true

        dotView.wantsLayer = true
        dotView.layer?.cornerRadius = 4.5
        dotView.frame = NSRect(x: 12, y: (frame.height - 9) / 2, width: 9, height: 9)
        addSubview(dotView)

        titleLabel.font = .systemFont(ofSize: 13, weight: .semibold)
        titleLabel.lineBreakMode = .byWordWrapping
        titleLabel.maximumNumberOfLines = 0
        titleLabel.usesSingleLineMode = false
        titleLabel.cell?.wraps = true
        addSubview(titleLabel)

        subtitleLabel.font = .systemFont(ofSize: 11.5, weight: .regular)
        subtitleLabel.lineBreakMode = .byWordWrapping
        subtitleLabel.maximumNumberOfLines = 0
        subtitleLabel.usesSingleLineMode = false
        subtitleLabel.cell?.wraps = true
        addSubview(subtitleLabel)

        applyTheme()
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) не поддерживается") }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyTheme()
    }

    override func layout() {
        super.layout()
        let padX = FloatingRecordingPillLayout.calloutHorizontalPadding
        let padY = FloatingRecordingPillLayout.calloutVerticalPadding
        let textX = padX + FloatingRecordingPillLayout.calloutDotLeadingSpace
        let textWidth = max(60, bounds.width - textX - padX)
        let measureWidth = max(40, textWidth - 4)
        let options: NSString.DrawingOptions = [.usesLineFragmentOrigin, .usesFontLeading]

        let titleHeight = ceil((titleLabel.stringValue as NSString).boundingRect(
            with: NSSize(width: measureWidth, height: 1_000),
            options: options,
            attributes: [.font: titleLabel.font ?? NSFont.systemFont(ofSize: 13, weight: .semibold)]
        ).height)
        let hasSubtitle = !subtitleLabel.stringValue.isEmpty
        let subtitleHeight = hasSubtitle ? ceil((subtitleLabel.stringValue as NSString).boundingRect(
            with: NSSize(width: measureWidth, height: 1_000),
            options: options,
            attributes: [.font: subtitleLabel.font ?? NSFont.systemFont(ofSize: 11.5, weight: .regular)]
        ).height) : 0

        let spacing = hasSubtitle ? FloatingRecordingPillLayout.calloutTextSpacing : 0
        let totalTextHeight = titleHeight + spacing + subtitleHeight
        let startY = max(padY, (bounds.height - totalTextHeight) / 2)

        subtitleLabel.isHidden = !hasSubtitle
        subtitleLabel.frame = NSRect(x: textX, y: startY, width: textWidth, height: subtitleHeight)
        titleLabel.frame = NSRect(
            x: textX,
            y: startY + subtitleHeight + spacing,
            width: textWidth,
            height: titleHeight
        )
        dotView.frame = NSRect(
            x: padX,
            y: titleLabel.frame.maxY - 12.5,
            width: 9,
            height: 9
        )
    }

    func update(notice: FloatingPillNotice) {
        titleLabel.stringValue = notice.title
        subtitleLabel.stringValue = notice.subtitle
        switch notice.tone {
        case .mutedSystem:
            dotView.layer?.backgroundColor = NSColor(srgbRed: 0.922, green: 0.227, blue: 0.255, alpha: 1).cgColor
        case .mutedRecordingOnly, .warning:
            dotView.layer?.backgroundColor = NSColor(srgbRed: 0.941, green: 0.655, blue: 0.259, alpha: 1).cgColor
        case .unmuted:
            dotView.layer?.backgroundColor = NSColor(srgbRed: 0.184, green: 0.788, blue: 0.651, alpha: 1).cgColor
        }
        needsLayout = true
        layoutSubtreeIfNeeded()
        applyTheme()
    }

    private func applyTheme() {
        let isDark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        layer?.backgroundColor = (isDark
            ? NSColor(srgbRed: 0.110, green: 0.122, blue: 0.125, alpha: 0.96)
            : NSColor(srgbRed: 0.996, green: 0.996, blue: 0.996, alpha: 0.98)
        ).cgColor
        layer?.borderColor = (isDark
            ? NSColor(srgbRed: 0.227, green: 0.239, blue: 0.247, alpha: 1.0)
            : NSColor(srgbRed: 0.824, green: 0.827, blue: 0.831, alpha: 1.0)
        ).cgColor
        titleLabel.textColor = isDark ? .white : NSColor(srgbRed: 0.110, green: 0.122, blue: 0.125, alpha: 1)
        subtitleLabel.textColor = isDark
            ? NSColor(srgbRed: 0.737, green: 0.745, blue: 0.749, alpha: 1)
            : NSColor(srgbRed: 0.345, green: 0.357, blue: 0.365, alpha: 1)
    }
}
