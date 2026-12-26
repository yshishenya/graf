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

/// Перетаскиваемая плитка иконки приложения (.copy only, никогда .move).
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
        super.init(frame: NSRect(x: 0, y: 0, width: 260, height: 60))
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
        let cardPath = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 10, yRadius: 10)
        NSColor.controlAccentColor.withAlphaComponent(0.08).setFill()
        cardPath.fill()

        NSColor.controlAccentColor.withAlphaComponent(0.45).setStroke()
        cardPath.lineWidth = 1.25
        let dash: [CGFloat] = [5, 3]
        cardPath.setLineDash(dash, count: dash.count, phase: 0)
        cardPath.stroke()

        let iconRect = NSRect(x: 12, y: (bounds.height - 36) / 2, width: 36, height: 36)
        iconImage.draw(in: iconRect)

        let titleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 13, weight: .semibold),
            .foregroundColor: NSColor.labelColor,
        ]
        let subtitleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 11, weight: .regular),
            .foregroundColor: NSColor.secondaryLabelColor,
        ]
        let title = NSAttributedString(string: appName, attributes: titleAttrs)
        let subtitle = NSAttributedString(string: "Потяните в настройки или в окно «+»", attributes: subtitleAttrs)
        title.draw(at: NSPoint(x: 58, y: bounds.height - 26))
        subtitle.draw(at: NSPoint(x: 58, y: 12))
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

/// Компактная плавающая карточка-проводник рядом с окном «Системных настроек».
/// Немодальная, не забирает фокус (.nonactivatingPanel), автоматически
/// отражает изменение статуса и при .stale выводит кнопку перезапуска на первый план.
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

        let width: CGFloat = 328
        let height: CGFloat = snapshot.step == .systemAudio ? 350 : 240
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
            styleMask: [.nonactivatingPanel, .titled, .closable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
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
                    Image(systemName: headerIcon(for: snapshot))
                        .foregroundStyle(headerColor(for: snapshot))
                    Text(headerTitle(for: snapshot))
                        .font(.system(size: 14, weight: .semibold))
                        .lineLimit(2)
                    Spacer()
                }

                if snapshot.state == .granted {
                    Text("Готово! Возвращаемся в \(snapshot.applicationName).")
                        .font(.system(size: 12))
                        .foregroundStyle(DesktopDesignTokens.muted)
                    Button("Вернуться в \(snapshot.applicationName)", action: onReturnToApp)
                        .buttonStyle(DesktopWebButtonStyle(.primary))
                        .frame(maxWidth: .infinity)
                } else if snapshot.state == .stale && snapshot.step == .systemAudio {
                    Text("Доступ выдан! Перезапустите \(snapshot.applicationName), чтобы macOS применила разрешение — вы вернётесь сразу на проверку звука.")
                        .font(.system(size: 12))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    Button("Перезапустить \(snapshot.applicationName)", action: onRestart)
                        .buttonStyle(DesktopWebButtonStyle(.primary))
                        .frame(maxWidth: .infinity)
                        .disabled(!snapshot.restartAvailable)
                } else {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text("Ожидаем включения в «Системных настройках»…")
                            .font(.system(size: 12))
                            .foregroundStyle(DesktopDesignTokens.muted)
                    }

                    Text(
                        snapshot.step == .microphone
                            ? "Найдите «\(snapshot.applicationName)» в разделе «Микрофон» и включите переключатель."
                            : "Найдите «\(snapshot.applicationName)» в «Записи экрана и системного звука», включите переключатель и при запросе нажмите «Завершить и открыть снова»."
                    )
                    .font(.system(size: 12))
                    .foregroundStyle(DesktopDesignTokens.muted)
                    .fixedSize(horizontal: false, vertical: true)

                    if snapshot.step == .systemAudio {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Нет «\(snapshot.applicationName)» в списке?")
                                .font(.system(size: 12, weight: .semibold))
                            if !snapshot.inApplicationsFolder {
                                Text("Приложение запущено не из папки «Программы». Переместите его в /Applications, чтобы разрешение сохранилось.")
                                    .font(.system(size: 11))
                                    .foregroundStyle(DesktopDesignTokens.amber)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            DraggableAppBundleTile(
                                bundleURL: Bundle.main.bundleURL,
                                appName: snapshot.applicationName
                            )
                            .frame(height: 58)
                            HStack(spacing: 8) {
                                Button("Повторить запрос", action: onRetryRequest)
                                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                                Button("В Finder", action: onRevealInFinder)
                                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                            }
                        }
                    }

                    HStack(spacing: 8) {
                        Button("Открыть настройки", action: onOpenSettings)
                            .buttonStyle(DesktopWebButtonStyle(.secondary))
                        Spacer()
                        Button("Скрыть", action: onClose)
                            .buttonStyle(.plain)
                            .font(.system(size: 12))
                            .foregroundStyle(DesktopDesignTokens.muted)
                    }
                }
            }
            .padding(16)
            .frame(width: 328)
            .background(DesktopDesignTokens.surface)
        }
    }

    private func headerIcon(for snapshot: PermissionCompanionSnapshot) -> String {
        if snapshot.state == .granted || snapshot.state == .stale {
            return "checkmark.circle.fill"
        }
        return snapshot.step == .microphone ? "mic.fill" : "speaker.wave.2.fill"
    }

    private func headerColor(for snapshot: PermissionCompanionSnapshot) -> Color {
        if snapshot.state == .granted || snapshot.state == .stale {
            return DesktopDesignTokens.green
        }
        return DesktopMeetingShellChrome.shellAccentColor
    }

    private func headerTitle(for snapshot: PermissionCompanionSnapshot) -> String {
        if snapshot.state == .granted {
            return "Разрешение выдано"
        }
        if snapshot.state == .stale && snapshot.step == .systemAudio {
            return "Осталось перезапустить \(snapshot.applicationName)"
        }
        return snapshot.step == .microphone
            ? "Шаг 1: Включите микрофон"
            : "Шаг 2: Включите звук собеседников"
    }
}
