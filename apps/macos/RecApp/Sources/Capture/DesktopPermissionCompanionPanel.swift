import AppKit
import SwiftUI
import TwoBrainRecShared

/// Безопасная проверка, что приложение запущено из папки /Applications,
/// чтобы перетаскивание в Системные настройки не привязало права к временной копии.
public enum DesktopAppInstallLocation {
    public static func isInApplicationsFolder(_ bundleURL: URL = Bundle.main.bundleURL) -> Bool {
        let standardized = bundleURL.standardizedFileURL.path
        return standardized.hasPrefix("/Applications/")
            || standardized.hasPrefix(NSHomeDirectory() + "/Applications/")
    }
}

/// Перетаскиваемая строка приложения (.copy only, никогда .move).
/// В сочетании с .nonactivatingPanel, mouseDownCanMoveWindow = false и acceptsFirstMouse = true
/// позволяет сразу схватить иконку GRAF и перетащить ее в верхний список «Системных настроек»,
/// не двигая саму панель подсказки и не пряча окно настроек за GRAF.
@MainActor
final class DraggableAppBundleNSView: NSView, NSDraggingSource {
    private var bundleURL: URL
    private var iconImage: NSImage
    private var appName: String
    private var dragOrigin: NSPoint?
    private var hasPushedDragCursor = false
    private var isHovered = false
    private var hoverTrackingArea: NSTrackingArea?
    private var renderedLocale = GrafL10n.currentLocale

    init(bundleURL: URL, appName: String) {
        self.bundleURL = bundleURL
        self.appName = appName
        self.iconImage = NSWorkspace.shared.icon(forFile: bundleURL.path)
        super.init(frame: NSRect(x: 0, y: 0, width: 292, height: 56))
        wantsLayer = true
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func update(bundleURL: URL, appName: String) {
        let currentLocale = GrafL10n.currentLocale
        guard self.bundleURL != bundleURL || self.appName != appName || self.renderedLocale != currentLocale else { return }
        self.bundleURL = bundleURL
        self.appName = appName
        self.renderedLocale = currentLocale
        self.iconImage = NSWorkspace.shared.icon(forFile: bundleURL.path)
        needsDisplay = true
    }

    override var mouseDownCanMoveWindow: Bool { false }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func isAccessibilityElement() -> Bool { true }

    override func accessibilityRole() -> NSAccessibility.Role? { .button }

    override func accessibilityLabel() -> String? {
        GrafL10n.format("onboarding.companion.dragA11y", ["app": appName])
    }

    static func makeDraggingPasteboardWriter(for bundleURL: URL) -> NSPasteboardWriting {
        bundleURL as NSURL
    }

    override func viewWillMove(toWindow newWindow: NSWindow?) {
        if newWindow == nil {
            popDragCursorIfNeeded()
            if isHovered {
                isHovered = false
                needsDisplay = true
            }
        }
        super.viewWillMove(toWindow: newWindow)
    }

    private func popDragCursorIfNeeded() {
        dragOrigin = nil
        if hasPushedDragCursor {
            hasPushedDragCursor = false
            NSCursor.pop()
        }
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let hoverTrackingArea {
            removeTrackingArea(hoverTrackingArea)
        }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        hoverTrackingArea = area
    }

    override func mouseEntered(with event: NSEvent) {
        isHovered = true
        needsDisplay = true
    }

    override func mouseExited(with event: NSEvent) {
        isHovered = false
        needsDisplay = true
    }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .openHand)
    }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        let isDark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        let accent = isDark
            ? NSColor(srgbRed: 171 / 255, green: 153 / 255, blue: 1.0, alpha: 1.0)
            : NSColor(srgbRed: 98 / 255, green: 72 / 255, blue: 213 / 255, alpha: 1.0)

        let cardPath = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 11, yRadius: 11)
        let fillAlpha: CGFloat = isHovered ? (isDark ? 0.21 : 0.13) : (isDark ? 0.14 : 0.08)
        accent.withAlphaComponent(fillAlpha).setFill()
        cardPath.fill()

        accent.withAlphaComponent(isHovered ? 0.85 : 0.50).setStroke()
        cardPath.lineWidth = 1.4
        let dash: [CGFloat] = [4.5, 3]
        cardPath.setLineDash(dash, count: dash.count, phase: 0)
        cardPath.stroke()

        // 6 точек захвата (⋮⋮), чтобы было сразу видно: «бери и тащи»
        accent.withAlphaComponent(0.65).setFill()
        let dotDiameter: CGFloat = 3.2
        let gripStartX: CGFloat = 11
        let gripCenterY = bounds.height / 2
        for col in 0..<2 {
            for row in -1...1 {
                let cx = gripStartX + CGFloat(col) * 5.8
                let cy = gripCenterY + CGFloat(row) * 5.8 - dotDiameter / 2
                NSBezierPath(ovalIn: NSRect(x: cx, y: cy, width: dotDiameter, height: dotDiameter)).fill()
            }
        }

        // Крупная иконка приложения
        let iconSize: CGFloat = 34
        let iconRect = NSRect(x: 26, y: (bounds.height - iconSize) / 2, width: iconSize, height: iconSize)
        iconImage.draw(in: iconRect)

        // Текст и стрелка справа
        let paragraph = NSMutableParagraphStyle()
        paragraph.lineBreakMode = .byTruncatingTail
        let titleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 12.5, weight: .semibold),
            .foregroundColor: NSColor.labelColor,
            .paragraphStyle: paragraph,
        ]
        let subtitleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 11, weight: .regular),
            .foregroundColor: NSColor.secondaryLabelColor,
            .paragraphStyle: paragraph,
        ]
        let arrowAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 15, weight: .semibold),
            .foregroundColor: accent,
        ]

        let textX: CGFloat = 68
        let textWidth = max(40, bounds.width - textX - 28)
        let title = NSAttributedString(string: GrafL10n.format("onboarding.companion.dragTitle", ["app": appName]), attributes: titleAttrs)
        let subtitle = NSAttributedString(string: GrafL10n.tr("onboarding.companion.dragSubtitle"), attributes: subtitleAttrs)
        title.draw(in: NSRect(x: textX, y: bounds.height - 25, width: textWidth, height: 16))
        subtitle.draw(in: NSRect(x: textX, y: 10, width: textWidth, height: 14))

        let arrow = NSAttributedString(string: "→", attributes: arrowAttrs)
        let arrowSize = arrow.size()
        arrow.draw(at: NSPoint(x: bounds.width - arrowSize.width - 11, y: (bounds.height - arrowSize.height) / 2))
    }

    override func mouseDown(with event: NSEvent) {
        popDragCursorIfNeeded()
        dragOrigin = convert(event.locationInWindow, from: nil)
        NSCursor.closedHand.push()
        hasPushedDragCursor = true
    }

    override func mouseUp(with event: NSEvent) {
        popDragCursorIfNeeded()
    }

    override func mouseDragged(with event: NSEvent) {
        guard let origin = dragOrigin else { return }
        let current = convert(event.locationInWindow, from: nil)
        let distance = hypot(current.x - origin.x, current.y - origin.y)
        guard distance >= 4 else { return }
        popDragCursorIfNeeded()
        if isHovered {
            isHovered = false
            needsDisplay = true
        }

        let draggingItem = NSDraggingItem(pasteboardWriter: Self.makeDraggingPasteboardWriter(for: bundleURL))
        let dragSize = NSSize(width: 56, height: 56)
        let dragRect = NSRect(
            x: current.x - dragSize.width / 2,
            y: current.y - dragSize.height / 2,
            width: dragSize.width,
            height: dragSize.height
        )
        draggingItem.setDraggingFrame(dragRect, contents: iconImage)
        let session = beginDraggingSession(with: [draggingItem], event: event, source: self)
        session.animatesToStartingPositionsOnCancelOrFail = true
    }

    nonisolated func draggingSession(
        _: NSDraggingSession,
        sourceOperationMaskFor _: NSDraggingContext
    ) -> NSDragOperation {
        // Строго .copy, чтобы перетаскивание никогда не переместило .app из /Applications.
        .copy
    }

    nonisolated func draggingSession(
        _: NSDraggingSession,
        endedAt _: NSPoint,
        operation _: NSDragOperation
    ) {
        Task { @MainActor [weak self] in
            guard let self else { return }
            self.popDragCursorIfNeeded()
            if self.isHovered {
                self.isHovered = false
                self.needsDisplay = true
            }
        }
    }
}

struct DraggableAppBundleTile: NSViewRepresentable {
    let bundleURL: URL
    let appName: String

    func makeNSView(context: Context) -> DraggableAppBundleNSView {
        DraggableAppBundleNSView(bundleURL: bundleURL, appName: appName)
    }

    func updateNSView(_ nsView: DraggableAppBundleNSView, context: Context) {
        nsView.update(bundleURL: bundleURL, appName: appName)
    }
}

public struct PermissionCompanionSnapshot: Equatable, Sendable {
    public let step: DesktopPermissionStep
    public let state: CapturePermissionState
    public let applicationName: String
    public let restartAvailable: Bool
    public let inApplicationsFolder: Bool

    public init(
        step: DesktopPermissionStep,
        state: CapturePermissionState,
        applicationName: String,
        restartAvailable: Bool,
        inApplicationsFolder: Bool = DesktopAppInstallLocation.isInApplicationsFolder()
    ) {
        self.step = step
        self.state = state
        self.applicationName = applicationName
        self.restartAvailable = restartAvailable
        self.inApplicationsFolder = inApplicationsFolder
    }
}

/// Компактный плавающий помощник (324 pt) рядом с окном «Системных настроек»
/// с живой графической схемой и перетаскиванием в стиле GRAF. Не забирает фокус (.nonactivatingPanel).
@MainActor
public final class DesktopPermissionCompanionController: ObservableObject {
    public static let shared = DesktopPermissionCompanionController()
    public static let panelWidth: CGFloat = 324

    @Published public private(set) var snapshot: PermissionCompanionSnapshot?
    private var panel: NSPanel?
    private var onOpenSettings: (() -> Void)?
    private var onRetryRequest: (() -> Void)?
    private var onRestart: (() -> Void)?
    private var onReturnToApp: (() -> Void)?
    private var onUserClose: (() -> Void)?

    public var isVisible: Bool {
        panel?.isVisible == true
    }

    public static func panelHeight(for snapshot: PermissionCompanionSnapshot) -> CGFloat {
        if snapshot.state == .granted {
            return 140
        }
        if snapshot.state == .stale && snapshot.step == .systemAudio {
            return 158
        }
        switch snapshot.step {
        case .systemAudio:
            return snapshot.inApplicationsFolder ? 360 : 332
        case .microphone:
            return snapshot.state == .unknown ? 344 : 276
        }
    }

    public static func showsRetryRequestMenuItem(for snapshot: PermissionCompanionSnapshot) -> Bool {
        snapshot.step == .systemAudio || snapshot.state == .unknown
    }

    public static func helperText(for snapshot: PermissionCompanionSnapshot) -> String {
        if snapshot.step == .systemAudio {
            return GrafL10n.format("onboarding.companion.helperSystemAudio", ["app": snapshot.applicationName])
        }
        if snapshot.state == .unknown {
            return GrafL10n.format("onboarding.companion.helperMicUnknown", ["app": snapshot.applicationName])
        }
        return GrafL10n.format("onboarding.companion.helperMicDenied", ["app": snapshot.applicationName])
    }

    public func present(
        snapshot: PermissionCompanionSnapshot,
        anchorScreen: NSScreen? = nil,
        onOpenSettings: @escaping () -> Void,
        onRetryRequest: @escaping () -> Void,
        onRestart: @escaping () -> Void,
        onReturnToApp: @escaping () -> Void,
        onClose: (() -> Void)? = nil
    ) {
        self.snapshot = snapshot
        self.onOpenSettings = onOpenSettings
        self.onRetryRequest = onRetryRequest
        self.onRestart = onRestart
        self.onReturnToApp = onReturnToApp
        self.onUserClose = onClose

        let contentView = makeContentHostingView()

        let width = Self.panelWidth
        contentView.frame = NSRect(x: 0, y: 0, width: width, height: Self.panelHeight(for: snapshot))
        contentView.layoutSubtreeIfNeeded()
        let measuredHeight = contentView.fittingSize.height
        let screen = anchorScreen ?? NSApp.mainWindow?.screen ?? NSScreen.main
        let maxHeight = (screen?.visibleFrame.height ?? 760) - 48
        let height = min(maxHeight, max(Self.panelHeight(for: snapshot), measuredHeight))
        let frame = Self.companionFrame(width: width, height: height, on: screen)

        if let existing = panel {
            existing.contentView = contentView
            existing.setFrame(frame, display: true, animate: true)
            existing.orderFrontRegardless()
            return
        }

        let panel = NSPanel(
            contentRect: frame,
            styleMask: [.nonactivatingPanel, .borderless],
            backing: .buffered,
            defer: false
        )
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.isMovableByWindowBackground = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.contentView = contentView
        panel.orderFrontRegardless()
        self.panel = panel
    }

    func makeContentHostingView() -> NSView {
        NSHostingView(
            rootView: DesktopPermissionCompanionCardView(
                controller: self,
                onOpenSettings: { [weak self] in self?.onOpenSettings?() },
                onRetryRequest: { [weak self] in self?.onRetryRequest?() },
                onRevealInFinder: {
                    NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
                },
                onRestart: { [weak self] in self?.onRestart?() },
                onReturnToApp: { [weak self] in self?.onReturnToApp?() },
                onClose: { [weak self] in
                    guard let self else { return }
                    let closeHandler = self.onUserClose
                    self.dismiss()
                    closeHandler?()
                }
            )
        )
    }

    static func measuredCardHeight(for snapshot: PermissionCompanionSnapshot) -> CGFloat {
        let controller = DesktopPermissionCompanionController()
        controller.snapshot = snapshot
        let host = controller.makeContentHostingView()
        host.frame = NSRect(x: 0, y: 0, width: panelWidth, height: 600)
        host.layoutSubtreeIfNeeded()
        return host.fittingSize.height
    }

    public func update(_ snapshot: PermissionCompanionSnapshot) {
        guard let panel else { return }
        self.snapshot = snapshot
        let targetHeight = Self.panelHeight(for: snapshot)
        if abs(panel.frame.height - targetHeight) > 1 || abs(panel.frame.width - Self.panelWidth) > 1 {
            let visible = (panel.screen ?? NSScreen.main)?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
            let nextFrame = Self.resizedFrame(
                from: panel.frame,
                width: Self.panelWidth,
                height: targetHeight,
                visibleFrame: visible
            )
            panel.setFrame(nextFrame, display: true, animate: true)
        }
    }

    public func dismiss() {
        panel?.orderOut(nil)
        panel?.close()
        panel = nil
        snapshot = nil
        onUserClose = nil
    }

    public static func resizedFrame(
        from current: NSRect,
        width: CGFloat,
        height: CGFloat,
        visibleFrame visible: NSRect
    ) -> NSRect {
        let margin: CGFloat = 16
        let clampedX = min(
            max(visible.minX + margin, current.origin.x),
            max(visible.minX + margin, visible.maxX - width - margin)
        )
        let anchoredY = current.maxY - height
        let clampedY = min(
            max(visible.minY + margin, anchoredY),
            max(visible.minY + margin, visible.maxY - height - margin)
        )
        return NSRect(x: clampedX, y: clampedY, width: width, height: height)
    }

    public static func companionFrame(width: CGFloat, height: CGFloat, on screen: NSScreen?) -> NSRect {
        let visible = screen?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let x = max(visible.minX + 16, visible.maxX - width - 28)
        let preferredY = visible.midY - height / 2 + 32
        let clampedY = min(max(visible.minY + 24, preferredY), max(visible.minY + 24, visible.maxY - height - 24))
        return NSRect(x: x, y: clampedY, width: width, height: height)
    }
}

private struct DesktopPermissionCompanionCardView: View {
    @ObservedObject var controller: DesktopPermissionCompanionController
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared
    let onOpenSettings: () -> Void
    let onRetryRequest: () -> Void
    let onRevealInFinder: () -> Void
    let onRestart: () -> Void
    let onReturnToApp: () -> Void
    let onClose: () -> Void

    var body: some View {
        let _ = localeObserver.locale
        if let snapshot = controller.snapshot {
            VStack(alignment: .leading, spacing: 11) {
                HStack(spacing: 8) {
                    Image(nsImage: NSApplication.shared.applicationIconImage)
                        .resizable()
                        .frame(width: 20, height: 20)
                    Text(headerTitle(for: snapshot))
                        .font(.system(size: 13, weight: .semibold))
                        .lineLimit(1)
                    Spacer()
                    Button(action: onClose) {
                        Image(systemName: "xmark")
                            .font(.system(size: 11, weight: .medium))
                            .foregroundStyle(DesktopDesignTokens.muted)
                            .frame(width: 22, height: 22)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(GrafL10n.tr("onboarding.companion.hideHintA11y"))
                }

                if snapshot.state == .granted {
                    Text(GrafL10n.format("onboarding.companion.doneReturning", ["app": snapshot.applicationName]))
                        .font(.system(size: 12))
                        .foregroundStyle(DesktopDesignTokens.muted)
                    Button(GrafL10n.format("onboarding.companion.returnToApp", ["app": snapshot.applicationName]), action: onReturnToApp)
                        .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                } else if snapshot.state == .stale && snapshot.step == .systemAudio {
                    Text(GrafL10n.format("onboarding.companion.staleRestart", ["app": snapshot.applicationName]))
                        .font(.system(size: 12))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    Button(GrafL10n.format("onboarding.restart", ["app": snapshot.applicationName]), action: onRestart)
                        .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                        .disabled(!snapshot.restartAvailable)
                } else {
                    DesktopPermissionVisualGuideView(
                        step: snapshot.step,
                        applicationName: snapshot.applicationName,
                        sourceLabel: GrafL10n.tr("onboarding.visualGuide.fromHere")
                    )

                    if snapshot.step == .systemAudio {
                        if !snapshot.inApplicationsFolder {
                            Text(GrafL10n.format("onboarding.companion.moveToApplications", ["app": snapshot.applicationName]))
                                .font(.system(size: 11))
                                .foregroundStyle(DesktopDesignTokens.amber)
                                .fixedSize(horizontal: false, vertical: true)
                        } else {
                            DraggableAppBundleTile(
                                bundleURL: Bundle.main.bundleURL,
                                appName: snapshot.applicationName
                            )
                            .frame(height: 56)
                        }

                        Text(DesktopPermissionCompanionController.helperText(for: snapshot))
                            .font(.system(size: 11.5))
                            .foregroundStyle(DesktopDesignTokens.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    } else {
                        Text(DesktopPermissionCompanionController.helperText(for: snapshot))
                            .font(.system(size: 11.5))
                            .foregroundStyle(DesktopDesignTokens.muted)
                            .fixedSize(horizontal: false, vertical: true)
                        if snapshot.state == .unknown {
                            Button(GrafL10n.tr("onboarding.companion.requestAccess"), action: onRetryRequest)
                                .buttonStyle(DesktopWebButtonStyle(.primary, fullWidth: true))
                        }
                    }

                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text(GrafL10n.tr("onboarding.companion.waitingToggle"))
                            .font(.system(size: 12))
                            .foregroundStyle(DesktopDesignTokens.muted)
                        Spacer()
                        Menu {
                            Button(GrafL10n.tr("onboarding.openSettings"), action: onOpenSettings)
                            if DesktopPermissionCompanionController.showsRetryRequestMenuItem(for: snapshot) {
                                Button(GrafL10n.tr("onboarding.retryRequest"), action: onRetryRequest)
                            }
                            if snapshot.step == .systemAudio {
                                Button(GrafL10n.tr("onboarding.companion.revealInFinder"), action: onRevealInFinder)
                            }
                        } label: {
                            HStack(spacing: 4) {
                                Text(GrafL10n.tr("onboarding.companion.more"))
                                Image(systemName: "chevron.down")
                                    .font(.system(size: 9, weight: .semibold))
                            }
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(DesktopDesignTokens.muted)
                        }
                        .menuStyle(.borderlessButton)
                        .fixedSize()
                    }
                }
            }
            .padding(16)
            .frame(width: DesktopPermissionCompanionController.panelWidth)
            .background(DesktopDesignTokens.panel, in: RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.panel, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.panel, style: .continuous)
                    .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
            )
            .tint(DesktopMeetingShellChrome.shellAccentColor)
        }
    }

    private func headerTitle(for snapshot: PermissionCompanionSnapshot) -> String {
        if snapshot.state == .granted {
            return GrafL10n.tr("onboarding.companion.headerGranted")
        }
        if snapshot.state == .stale && snapshot.step == .systemAudio {
            return GrafL10n.tr("onboarding.wizard.accessGranted")
        }
        if snapshot.step == .microphone {
            return GrafL10n.format("onboarding.companion.headerMic", ["app": snapshot.applicationName])
        }
        return GrafL10n.format("onboarding.companion.headerSystemAudio", ["app": snapshot.applicationName])
    }
}
