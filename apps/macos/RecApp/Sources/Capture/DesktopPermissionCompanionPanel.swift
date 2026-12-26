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
/// В сочетании с .nonactivatingPanel позволяет перетащить иконку GRAF
/// в Системные настройки или в окно выбора «+», не пряча окно настроек за GRAF.
@MainActor
final class DraggableAppBundleNSView: NSView, NSDraggingSource {
    private let bundleURL: URL
    private let iconImage: NSImage
    private let appName: String
    private var dragOrigin: NSPoint?

    init(bundleURL: URL, appName: String) {
        self.bundleURL = bundleURL
        self.appName = appName
        self.iconImage = NSWorkspace.shared.icon(forFile: bundleURL.path)
        super.init(frame: NSRect(x: 0, y: 0, width: 244, height: 50))
        wantsLayer = true
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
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

        let cardPath = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 9, yRadius: 9)
        accent.withAlphaComponent(isDark ? 0.14 : 0.08).setFill()
        cardPath.fill()

        accent.withAlphaComponent(0.48).setStroke()
        cardPath.lineWidth = 1
        let dash: [CGFloat] = [4, 3]
        cardPath.setLineDash(dash, count: dash.count, phase: 0)
        cardPath.stroke()

        let iconRect = NSRect(x: 10, y: (bounds.height - 28) / 2, width: 28, height: 28)
        iconImage.draw(in: iconRect)

        let paragraph = NSMutableParagraphStyle()
        paragraph.lineBreakMode = .byTruncatingTail
        let titleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 12, weight: .medium),
            .foregroundColor: NSColor.labelColor,
            .paragraphStyle: paragraph,
        ]
        let subtitleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 11, weight: .regular),
            .foregroundColor: NSColor.secondaryLabelColor,
            .paragraphStyle: paragraph,
        ]
        let textWidth = max(40, bounds.width - 56)
        let title = NSAttributedString(string: "Перетащите \(appName) в настройки", attributes: titleAttrs)
        let subtitle = NSAttributedString(string: "Если его еще нет в списке", attributes: subtitleAttrs)
        title.draw(in: NSRect(x: 46, y: bounds.height - 23, width: textWidth, height: 16))
        subtitle.draw(in: NSRect(x: 46, y: 8, width: textWidth, height: 14))
    }

    override func mouseDown(with event: NSEvent) {
        dragOrigin = convert(event.locationInWindow, from: nil)
        NSCursor.closedHand.push()
    }

    override func mouseUp(with event: NSEvent) {
        if dragOrigin != nil {
            dragOrigin = nil
            NSCursor.pop()
        }
    }

    override func mouseDragged(with event: NSEvent) {
        guard let origin = dragOrigin else { return }
        let current = convert(event.locationInWindow, from: nil)
        let distance = hypot(current.x - origin.x, current.y - origin.y)
        guard distance >= 4 else { return }
        dragOrigin = nil
        NSCursor.pop()

        let pasteboardItem = NSPasteboardItem()
        pasteboardItem.setString(bundleURL.absoluteString, forType: .fileURL)
        let draggingItem = NSDraggingItem(pasteboardWriter: pasteboardItem)
        let dragSize = NSSize(width: 52, height: 52)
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
}

struct DraggableAppBundleTile: NSViewRepresentable {
    let bundleURL: URL
    let appName: String

    func makeNSView(context: Context) -> DraggableAppBundleNSView {
        DraggableAppBundleNSView(bundleURL: bundleURL, appName: appName)
    }

    func updateNSView(_ nsView: DraggableAppBundleNSView, context: Context) {}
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

/// Компактный плавающий помощник (276 pt) рядом с окном «Системных настроек»
/// в монохромно-фиолетовом стиле поповеров GRAF. Не забирает фокус (.nonactivatingPanel).
@MainActor
public final class DesktopPermissionCompanionController: ObservableObject {
    public static let shared = DesktopPermissionCompanionController()

    @Published public private(set) var snapshot: PermissionCompanionSnapshot?
    private var panel: NSPanel?
    private var onOpenSettings: (() -> Void)?
    private var onRetryRequest: (() -> Void)?
    private var onRestart: (() -> Void)?
    private var onReturnToApp: (() -> Void)?

    public var isVisible: Bool {
        panel?.isVisible == true
    }

    public func present(
        snapshot: PermissionCompanionSnapshot,
        anchorScreen: NSScreen? = nil,
        onOpenSettings: @escaping () -> Void,
        onRetryRequest: @escaping () -> Void,
        onRestart: @escaping () -> Void,
        onReturnToApp: @escaping () -> Void
    ) {
        self.snapshot = snapshot
        self.onOpenSettings = onOpenSettings
        self.onRetryRequest = onRetryRequest
        self.onRestart = onRestart
        self.onReturnToApp = onReturnToApp

        let contentView = NSHostingView(
            rootView: DesktopPermissionCompanionCardView(
                controller: self,
                onOpenSettings: { [weak self] in self?.onOpenSettings?() },
                onRetryRequest: { [weak self] in self?.onRetryRequest?() },
                onRevealInFinder: {
                    NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
                },
                onRestart: { [weak self] in self?.onRestart?() },
                onReturnToApp: { [weak self] in self?.onReturnToApp?() },
                onClose: { [weak self] in self?.dismiss() }
            )
        )

        let width: CGFloat = 276
        let height: CGFloat = snapshot.step == .systemAudio ? 230 : 156
        let screen = anchorScreen ?? NSApp.mainWindow?.screen ?? NSScreen.main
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

    public func update(_ snapshot: PermissionCompanionSnapshot) {
        self.snapshot = snapshot
    }

    public func dismiss() {
        panel?.orderOut(nil)
        panel?.close()
        panel = nil
        snapshot = nil
    }

    public static func companionFrame(width: CGFloat, height: CGFloat, on screen: NSScreen?) -> NSRect {
        let visible = screen?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let x = max(visible.minX + 16, visible.maxX - width - 24)
        let y = max(visible.minY + 24, visible.maxY - height - 64)
        return NSRect(x: x, y: y, width: width, height: height)
    }
}

private struct DesktopPermissionCompanionCardView: View {
    @ObservedObject var controller: DesktopPermissionCompanionController
    let onOpenSettings: () -> Void
    let onRetryRequest: () -> Void
    let onRevealInFinder: () -> Void
    let onRestart: () -> Void
    let onReturnToApp: () -> Void
    let onClose: () -> Void

    var body: some View {
        if let snapshot = controller.snapshot {
            VStack(alignment: .leading, spacing: 12) {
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
                    .accessibilityLabel("Скрыть подсказку")
                }

                if snapshot.state == .granted {
                    Text("Готово. Возвращаемся в \(snapshot.applicationName).")
                        .font(.system(size: 12))
                        .foregroundStyle(DesktopDesignTokens.muted)
                    Button("Вернуться в \(snapshot.applicationName)", action: onReturnToApp)
                        .buttonStyle(DesktopWebButtonStyle(.primary))
                        .frame(maxWidth: .infinity)
                } else if snapshot.state == .stale && snapshot.step == .systemAudio {
                    Text("Доступ выдан. Перезапустите \(snapshot.applicationName), чтобы продолжить настройку звука.")
                        .font(.system(size: 12))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    Button("Перезапустить \(snapshot.applicationName)", action: onRestart)
                        .buttonStyle(DesktopWebButtonStyle(.primary))
                        .frame(maxWidth: .infinity)
                        .disabled(!snapshot.restartAvailable)
                } else {
                    Text(
                        snapshot.step == .microphone
                            ? "Включите переключатель рядом с «\(snapshot.applicationName)»."
                            : "Включите переключатель рядом с «\(snapshot.applicationName)» в списке."
                    )
                    .font(.system(size: 12))
                    .foregroundStyle(DesktopDesignTokens.muted)
                    .fixedSize(horizontal: false, vertical: true)

                    if snapshot.step == .systemAudio {
                        if !snapshot.inApplicationsFolder {
                            Text("Переместите \(snapshot.applicationName) в папку «Программы», чтобы разрешение сохранилось.")
                                .font(.system(size: 11))
                                .foregroundStyle(DesktopDesignTokens.amber)
                                .fixedSize(horizontal: false, vertical: true)
                        } else {
                            DraggableAppBundleTile(
                                bundleURL: Bundle.main.bundleURL,
                                appName: snapshot.applicationName
                            )
                            .frame(height: 50)
                        }
                    }

                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text("Жду включения…")
                            .font(.system(size: 12))
                            .foregroundStyle(DesktopDesignTokens.muted)
                        Spacer()
                        Menu {
                            Button("Открыть настройки", action: onOpenSettings)
                            if snapshot.step == .systemAudio {
                                Button("Повторить запрос", action: onRetryRequest)
                                Button("Показать в Finder", action: onRevealInFinder)
                            }
                        } label: {
                            Text("Еще")
                                .font(.system(size: 12))
                                .foregroundStyle(DesktopDesignTokens.muted)
                        }
                        .menuStyle(.borderlessButton)
                        .fixedSize()
                    }
                }
            }
            .padding(16)
            .frame(width: 276)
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
            return "Разрешение выдано"
        }
        if snapshot.state == .stale && snapshot.step == .systemAudio {
            return "Доступ выдан"
        }
        return "Включите \(snapshot.applicationName)"
    }
}
