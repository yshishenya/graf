import AppKit
import SwiftUI
import TwoBrainRecShared

@MainActor
public struct DesktopCabinetWorkspaceView: View {
    public static var workspaceAccessibilityLabel: String { GrafL10n.tr("cabinet.workspaceA11y") }
    public static var loadingTitle: String { GrafL10n.tr("cabinet.loadingTitle") }
    public static let shellEmbeddedSurfaceMinHeight: CGFloat = 520

    private let configuration: DesktopCabinetConfiguration?
    private let initialRoute: URL?
    private let reloadToken: UUID?
    private let workspaceZoom: WorkspaceZoomPreference
    private let navigationEventLogger: EmbeddedCabinetWebView.NavigationEventLogger?
    private let showsAppUpdateBadge: Bool
    private let onCheckForUpdates: EmbeddedCabinetWebView.CheckForUpdatesAction
    private let onOpenMeetingDetectionSettings: EmbeddedCabinetWebView.OpenMeetingDetectionSettingsAction
    private let notificationPresenter: DesktopNotificationPresenter?
    private let recoveryRequired: Bool
    private let deletionOperations: [RecordingDeletionOperation]
    private let localRecordingRows: [EmbeddedCabinetLocalRecordingRow]
    private let onDeleteRecordings: EmbeddedCabinetWebView.DeletionAction
    private let onLocalRecordingAction: EmbeddedCabinetWebView.LocalRecordingAction
    private let onVisibleRecordings: EmbeddedCabinetWebView.VisibleRecordingsAction
    private let externalCabinetState: Binding<DesktopCabinetState>?
    @StateObject private var navigationController = EmbeddedCabinetNavigationController()
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared
    @State private var internalCabinetState: DesktopCabinetState
    @State private var hasFinishedFirstLoad = false
    @Binding private var currentRoute: URL?

    public init(
        configuration: DesktopCabinetConfiguration? = DesktopCabinetConfiguration.configuredFromEnvironment(),
        initialRoute: URL? = nil,
        currentRoute: Binding<URL?> = .constant(nil),
        cabinetState: Binding<DesktopCabinetState>? = nil,
        reloadToken: UUID? = nil,
        workspaceZoom: WorkspaceZoomPreference = .default,
        navigationEventLogger: EmbeddedCabinetWebView.NavigationEventLogger? = nil,
        showsAppUpdateBadge: Bool = false,
        onCheckForUpdates: @escaping EmbeddedCabinetWebView.CheckForUpdatesAction = {},
        onOpenMeetingDetectionSettings: @escaping EmbeddedCabinetWebView.OpenMeetingDetectionSettingsAction = {},
        notificationPresenter: DesktopNotificationPresenter? = nil,
        localRecordingRows: [EmbeddedCabinetLocalRecordingRow] = [],
        deletionOperations: [RecordingDeletionOperation] = [],
        recoveryRequired: Bool = false,
        onLocalRecordingAction: @escaping EmbeddedCabinetWebView.LocalRecordingAction = { _, _ in },
        onVisibleRecordings: @escaping EmbeddedCabinetWebView.VisibleRecordingsAction = { _ in },
        onDeleteRecordings: @escaping EmbeddedCabinetWebView.DeletionAction = { _ in .failed },
        initialState: DesktopCabinetState? = nil
    ) {
        let resolvedInitialState = initialState ?? (configuration == nil ? .notConfigured : .loading)
        self.configuration = configuration
        self.initialRoute = initialRoute
        self.reloadToken = reloadToken
        self.workspaceZoom = workspaceZoom
        self.navigationEventLogger = navigationEventLogger
        self.showsAppUpdateBadge = showsAppUpdateBadge
        self.onCheckForUpdates = onCheckForUpdates
        self.onOpenMeetingDetectionSettings = onOpenMeetingDetectionSettings
        self.notificationPresenter = notificationPresenter
        self.localRecordingRows = localRecordingRows
        self.deletionOperations = deletionOperations
        self.recoveryRequired = recoveryRequired
        self.onLocalRecordingAction = onLocalRecordingAction
        self.onVisibleRecordings = onVisibleRecordings
        self.onDeleteRecordings = onDeleteRecordings
        self.externalCabinetState = cabinetState
        _internalCabinetState = State(initialValue: cabinetState?.wrappedValue ?? resolvedInitialState)
        _currentRoute = currentRoute
    }

    public var body: some View {
        let _ = localeObserver.locale
        content
            .accessibilitySortPriority(1)
            .accessibilityElement(children: .contain)
            .accessibilityLabel(Self.workspaceAccessibilityLabel)
            .accessibilityIdentifier(DesktopCabinetAccessibilityIdentifier.workspace)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background {
                DesktopCabinetNavigationTitlebarAccessory(
                    controller: navigationController,
                    isVisible: configuration != nil && shouldShowEmbeddedSurface
                )
                .frame(width: 0, height: 0)
            }
            .onChange(of: activeCabinetState) { _, state in
                if state == .ready { hasFinishedFirstLoad = true }
            }
    }

    @ViewBuilder
    private var content: some View {
        if let configuration, shouldShowEmbeddedSurface {
            let route = currentRoute ?? initialRoute ?? configuration.meetingsURL()
            let webView = EmbeddedCabinetWebView(
                request: configuration.urlRequest(for: route),
                routePolicy: DesktopCabinetRoutePolicy(baseURL: configuration.baseURL),
                cabinetState: activeCabinetStateBinding,
                workspaceZoom: workspaceZoom,
                currentRoute: $currentRoute,
                navigationEventLogger: navigationEventLogger,
                showsAppUpdateBadge: showsAppUpdateBadge,
                onCheckForUpdates: onCheckForUpdates,
                onOpenMeetingDetectionSettings: onOpenMeetingDetectionSettings,
                localRecordingRows: localRecordingRows,
                deletionOperations: deletionOperations,
            recoveryRequired: recoveryRequired,
                onLocalRecordingAction: onLocalRecordingAction,
                onVisibleRecordings: onVisibleRecordings,
                onDeleteRecordings: onDeleteRecordings,
                fallbackRequest: configuration.urlRequest(for: configuration.meetingsURL()),
                notificationPresenter: notificationPresenter,
                navigationController: navigationController
            )
            .id(reloadToken.map { "\(navigationController.sessionBoundaryID)-\($0.uuidString)" }
                ?? "\(navigationController.sessionBoundaryID)")
            .accessibilityIdentifier(DesktopCabinetAccessibilityIdentifier.embeddedSurface)

            webView
                .frame(
                    maxWidth: .infinity,
                    minHeight: Self.shellEmbeddedSurfaceMinHeight,
                    maxHeight: .infinity
                )
                .overlay {
                    if DesktopCabinetWorkspace.showsLoadingPlaceholder(
                        state: activeCabinetState,
                        hasFinishedFirstLoad: hasFinishedFirstLoad
                    ) {
                        loadingPlaceholder
                    }
                }
        } else {
            unavailableState
        }
    }

    /// Пока кабинет открывается в первый раз, под веб-областью пусто: говорим об этом словами.
    private var loadingPlaceholder: some View {
        VStack(spacing: DesktopMeetingShellChrome.spacingMedium) {
            ProgressView()
                .controlSize(.regular)
            Text(Self.loadingTitle)
                .font(.subheadline)
                .foregroundStyle(DesktopDesignTokens.muted)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(DesktopDesignTokens.background)
        .allowsHitTesting(false)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Self.loadingTitle)
    }

    private var unavailableState: some View {
        VStack(alignment: .center, spacing: DesktopMeetingShellChrome.spacingMedium) {
            Label(activeCabinetState.unavailableTitle, systemImage: activeCabinetState.unavailableSystemImage)
                .font(.headline)
            Text(activeCabinetState.userMessage)
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: 520)
            if let recoveryActionTitle, let recoveryTarget {
                HStack(spacing: DesktopMeetingShellChrome.spacingSmall) {
                    recoveryButton(
                        target: recoveryTarget,
                        title: recoveryActionTitle,
                        systemImage: activeCabinetState.recoverySystemImage,
                        prominent: true
                    )
                    if let homeRecoveryTarget {
                        recoveryButton(
                            target: homeRecoveryTarget,
                            title: GrafL10n.tr("cabinet.action.backToMeetings"),
                            systemImage: "house",
                            prominent: false
                        )
                    }
                }
            }
        }
        .frame(
            maxWidth: .infinity,
            minHeight: 360,
            maxHeight: .infinity,
            alignment: .center
        )
        .padding(DesktopMeetingShellChrome.spacingXLarge)
        .accessibilityElement(children: recoveryTarget == nil ? .combine : .contain)
        .accessibilityIdentifier(DesktopCabinetAccessibilityIdentifier.unavailableState)
    }

    private var recoveryTarget: DesktopCabinetRecoveryTarget? {
        guard let configuration else { return nil }
        return DesktopCabinetWorkspace.recoveryTarget(
            for: activeCabinetState,
            currentRoute: currentRoute,
            initialRoute: initialRoute,
            configuration: configuration
        )
    }

    private var recoveryActionTitle: String? {
        guard recoveryTarget != nil else { return nil }
        if let configuration,
           DesktopCabinetWorkspace.shouldUseLocalLoginRecovery(
               for: activeCabinetState,
               configuration: configuration
           ) {
            return GrafL10n.tr("cabinet.action.signIn")
        }
        guard activeCabinetState == .blockedRoute else {
            return activeCabinetState.recoveryActionTitle
        }
        guard let configuration,
              let route = recoveryURL,
              route.path != configuration.meetingsURL().path
        else {
            return activeCabinetState.recoveryActionTitle
        }
        return GrafL10n.tr("common.back")
    }

    private var recoveryURL: URL? {
        guard case let .embedded(url)? = recoveryTarget else { return nil }
        return url
    }

    private var shouldShowHomeRecovery: Bool {
        guard let configuration,
              let route = recoveryURL,
              route.path != configuration.meetingsURL().path
        else { return false }
        return [.offline, .timeout, .serverUnavailable, .malformedResponse, .blockedRoute].contains(activeCabinetState)
    }

    private var homeRecoveryTarget: DesktopCabinetRecoveryTarget? {
        guard shouldShowHomeRecovery, let configuration else { return nil }
        return .embedded(configuration.meetingsURL())
    }

    private struct RecoveryButtonModifier: ViewModifier {
        let title: String
        let prominent: Bool

        func body(content: Content) -> some View {
            Group {
                if prominent {
                    content.buttonStyle(DesktopWebButtonStyle(.primary))
                } else {
                    content.buttonStyle(DesktopWebButtonStyle(.secondary))
                }
            }
            .controlSize(.regular)
            .frame(minHeight: DesktopMeetingShellChrome.minimumInteractiveTarget)
            .help(title)
            .accessibilityLabel(title)
        }
    }

    @ViewBuilder
    private func recoveryButton(
        target: DesktopCabinetRecoveryTarget,
        title: String,
        systemImage: String,
        prominent: Bool
    ) -> some View {
        switch target {
        case let .embedded(url):
            Button {
                currentRoute = url
                activeCabinetStateBinding.wrappedValue = .loading
            } label: {
                Label(title, systemImage: systemImage)
            }
            .modifier(RecoveryButtonModifier(title: title, prominent: prominent))
        case let .external(url):
            Link(destination: url) {
                Label(title, systemImage: "arrow.up.right.square")
            }
            .modifier(RecoveryButtonModifier(title: title, prominent: prominent))
        }
    }

    private var shouldShowEmbeddedSurface: Bool {
        DesktopCabinetWorkspace.shouldShowEmbeddedSurface(
            for: activeCabinetState,
            currentRoute: currentRoute,
            initialRoute: initialRoute,
            configuration: configuration
        )
    }

    private var activeCabinetState: DesktopCabinetState {
        externalCabinetState?.wrappedValue ?? internalCabinetState
    }

    private var activeCabinetStateBinding: Binding<DesktopCabinetState> {
        externalCabinetState ?? $internalCabinetState
    }
}

public enum DesktopCabinetNavigationShortcut: String, CaseIterable, Equatable, Sendable {
    case home
    case back
    case forward
    case reload

    public var key: KeyEquivalent {
        switch self {
        case .home: "h"
        case .back: "["
        case .forward: "]"
        case .reload: "r"
        }
    }

    public var modifiers: EventModifiers {
        self == .home ? [.command, .shift] : .command
    }

    public var hint: String {
        switch self {
        case .home: "⇧⌘H"
        case .back: "⌘["
        case .forward: "⌘]"
        case .reload: "⌘R"
        }
    }
}

private struct DesktopCabinetNavigationTitlebarAccessory: NSViewRepresentable {
    @Environment(\.isEnabled) private var isEnabled
    @ObservedObject var controller: EmbeddedCabinetNavigationController
    let isVisible: Bool

    func makeNSView(context _: Context) -> DesktopCabinetNavigationTitlebarAccessoryAnchor {
        let anchor = DesktopCabinetNavigationTitlebarAccessoryAnchor()
        anchor.update(controller: controller, isVisible: isVisible && isEnabled)
        return anchor
    }

    func updateNSView(_ nsView: DesktopCabinetNavigationTitlebarAccessoryAnchor, context _: Context) {
        nsView.update(controller: controller, isVisible: isVisible && isEnabled)
    }

    static func dismantleNSView(
        _ nsView: DesktopCabinetNavigationTitlebarAccessoryAnchor,
        coordinator _: ()
    ) {
        nsView.removeAccessory()
    }
}

private final class DesktopCabinetNavigationTitlebarAccessoryAnchor: NSView {
    private weak var installedWindow: NSWindow?
    private var accessoryController: NSTitlebarAccessoryViewController?
    private var hostingView: NSHostingView<DesktopCabinetNavigationControls>?
    private var controller: EmbeddedCabinetNavigationController?
    private var isVisible = false

    func update(controller: EmbeddedCabinetNavigationController, isVisible: Bool) {
        self.controller = controller
        self.isVisible = isVisible
        syncAccessory()
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        syncAccessory()
    }

    func removeAccessory() {
        guard let accessoryController else { return }
        if let installedWindow,
           let index = installedWindow.titlebarAccessoryViewControllers.firstIndex(where: { $0 === accessoryController }) {
            installedWindow.removeTitlebarAccessoryViewController(at: index)
        }
        self.accessoryController = nil
        hostingView = nil
        installedWindow = nil
    }

    private func syncAccessory() {
        guard isVisible, let window, let controller else {
            removeAccessory()
            return
        }
        if installedWindow !== window {
            removeAccessory()
        }

        let rootView = DesktopCabinetNavigationControls(controller: controller)
        let host = hostingView ?? NSHostingView(rootView: rootView)
        let size = NSSize(
            width: DesktopCabinetNavigationControls.preferredWidth,
            height: DesktopCabinetNavigationControls.preferredHeight
        )
        host.rootView = rootView
        host.frame = NSRect(origin: .zero, size: size)
        hostingView = host

        if accessoryController == nil {
            let accessory = NSTitlebarAccessoryViewController()
            accessory.layoutAttribute = .left
            accessory.view = host
            accessoryController = accessory
            installedWindow = window
            window.addTitlebarAccessoryViewController(accessory)
            // AppKit may resize the accessory view on attach; pin it back to the
            // compact titlebar height so glyphs stay centered beside traffic lights.
            host.setFrameSize(size)
        }
    }
}

@MainActor
struct DesktopCabinetNavigationControls: View {
    // Fits cleanly inside the standard 28 pt compact macOS titlebar without clipping.
    static let preferredWidth: CGFloat = 132
    static let preferredHeight: CGFloat = 28
    static let buttonWidth: CGFloat = 26
    static let buttonHeight: CGFloat = 22
    static let symbolSize: CGFloat = 12.5

    @ObservedObject var controller: EmbeddedCabinetNavigationController
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared

    var body: some View {
        let _ = localeObserver.locale
        HStack(spacing: 0) {
            HStack(spacing: 2) {
                navigationButton(
                    title: GrafL10n.tr("cabinet.nav.back"),
                    hint: GrafL10n.tr("cabinet.nav.backHint"),
                    symbol: "chevron.left",
                    enabled: controller.canGoBack && !controller.isLoading,
                    shortcut: .back,
                    action: controller.goBack
                )
                navigationButton(
                    title: GrafL10n.tr("cabinet.nav.forward"),
                    hint: GrafL10n.tr("cabinet.nav.forwardHint"),
                    symbol: "chevron.right",
                    enabled: controller.canGoForward && !controller.isLoading,
                    shortcut: .forward,
                    action: controller.goForward
                )
            }

            Rectangle()
                .fill(DesktopDesignTokens.lineSoft)
                .frame(width: 1, height: 14)
                .padding(.horizontal, 6)
                .accessibilityHidden(true)

            HStack(spacing: 2) {
                navigationButton(
                    title: GrafL10n.tr("cabinet.nav.reload"),
                    hint: GrafL10n.tr("cabinet.nav.reloadHint"),
                    symbol: "arrow.clockwise",
                    enabled: controller.canReload && !controller.isLoading,
                    shortcut: .reload,
                    action: controller.reload
                )
                navigationButton(
                    title: GrafL10n.tr("cabinet.nav.home"),
                    hint: GrafL10n.tr("cabinet.nav.homeHint"),
                    symbol: "house",
                    enabled: controller.canGoHome && !controller.isLoading,
                    shortcut: .home,
                    action: controller.goHome
                )
            }
        }
        .padding(.leading, 8)
        .padding(.trailing, 4)
        .frame(width: Self.preferredWidth, height: Self.preferredHeight, alignment: .center)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("desktop-cabinet-navigation-controls")
    }

    private func navigationButton(
        title: String,
        hint: String,
        symbol: String,
        enabled: Bool,
        shortcut: DesktopCabinetNavigationShortcut,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: Self.symbolSize, weight: .medium))
                .frame(width: Self.buttonWidth, height: Self.buttonHeight)
                .contentShape(RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.xs, style: .continuous))
        }
        .buttonStyle(TitlebarNavigationButtonStyle(enabled: enabled))
        .disabled(!enabled)
        .keyboardShortcut(shortcut.key, modifiers: shortcut.modifiers)
        .help(
            controller.isLoading
                ? GrafL10n.tr("common.loadingEllipsis")
                : "\(title) (\(shortcut.hint))"
        )
        .accessibilityLabel(title)
        .accessibilityHint(controller.isLoading ? GrafL10n.tr("cabinet.nav.loadingHint") : hint)
        .accessibilityValue(
            controller.isLoading
                ? GrafL10n.tr("common.loading")
                : enabled ? GrafL10n.tr("common.available") : GrafL10n.tr("common.unavailable")
        )
        .accessibilityIdentifier(accessibilityIdentifier(for: shortcut))
    }

    private func accessibilityIdentifier(for shortcut: DesktopCabinetNavigationShortcut) -> String {
        switch shortcut {
        case .home:
            return DesktopCabinetAccessibilityIdentifier.navigationHome
        case .back:
            return DesktopCabinetAccessibilityIdentifier.navigationBack
        case .forward:
            return DesktopCabinetAccessibilityIdentifier.navigationForward
        case .reload:
            return DesktopCabinetAccessibilityIdentifier.navigationReload
        }
    }
}

private struct TitlebarNavigationButtonStyle: ButtonStyle {
    let enabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        TitlebarNavigationButtonContent(
            label: configuration.label,
            enabled: enabled,
            isPressed: configuration.isPressed
        )
    }
}

private struct TitlebarNavigationButtonContent: View {
    let label: ButtonStyleConfiguration.Label
    let enabled: Bool
    let isPressed: Bool
    @State private var isHovered = false

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.xs, style: .continuous)
        let fillOpacity: Double = !enabled ? 0 : (isPressed ? 0.14 : (isHovered ? 0.08 : 0))
        let foreground: Color = !enabled
            ? DesktopDesignTokens.muted.opacity(0.32)
            : (isHovered || isPressed ? DesktopDesignTokens.text : DesktopDesignTokens.muted)

        label
            .foregroundStyle(foreground)
            .background(shape.fill(DesktopDesignTokens.text.opacity(fillOpacity)))
            .onHover { hovering in
                isHovered = hovering
            }
    }
}
