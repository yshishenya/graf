import AppKit
import SwiftUI
import TwoBrainRecShared

@MainActor
public struct DesktopCabinetWorkspaceView: View {
    public static var workspaceAccessibilityLabel: String { GrafL10n.tr("cabinet.workspaceA11y") }
    public static var loadingTitle: String { GrafL10n.tr("cabinet.loadingTitle") }
    public static let shellEmbeddedSurfaceMinHeight: CGFloat = 360

    private let configuration: DesktopCabinetConfiguration?
    private let initialRoute: URL?
    private let reloadToken: UUID?
    private let workspaceZoom: WorkspaceZoomPreference
    private let navigationEventLogger: EmbeddedCabinetWebView.NavigationEventLogger?
    private let showsAppUpdateBadge: Bool
    private let onCheckForUpdates: EmbeddedCabinetWebView.CheckForUpdatesAction
    private let onOpenMeetingDetectionSettings: EmbeddedCabinetWebView.OpenMeetingDetectionSettingsAction
    private let recordingMicrophoneSettingsProvider: (() -> EmbeddedCabinetMicrophoneSettingsSnapshot?)?
    private let onSelectRecordingMicrophone: ((String?) -> Void)?
    private let recordingLocalCacheSettingsProvider: (() -> EmbeddedCabinetLocalCacheSettingsSnapshot?)?
    private let onOpenLocalCache: (() -> Void)?
    private let notificationPresenter: DesktopNotificationPresenter?
    private let recoveryRequired: Bool
    private let deletionOperations: [RecordingDeletionOperation]
    private let localRecordingRows: [EmbeddedCabinetLocalRecordingRow]
    private let onDeleteRecordings: EmbeddedCabinetWebView.DeletionAction
    private let onLocalRecordingAction: EmbeddedCabinetWebView.LocalRecordingAction
    private let onVisibleRecordings: EmbeddedCabinetWebView.VisibleRecordingsAction
    private let externalCabinetState: Binding<DesktopCabinetState>?
    private let externalNavigationController: EmbeddedCabinetNavigationController?
    @State private var internalNavigationController: EmbeddedCabinetNavigationController
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared
    @State private var internalCabinetState: DesktopCabinetState
    @State private var hasFinishedFirstLoad = false
    @Binding private var currentRoute: URL?

    public init(
        configuration: DesktopCabinetConfiguration? = DesktopCabinetConfiguration.configuredFromEnvironment(),
        initialRoute: URL? = nil,
        currentRoute: Binding<URL?> = .constant(nil),
        cabinetState: Binding<DesktopCabinetState>? = nil,
        navigationController: EmbeddedCabinetNavigationController? = nil,
        reloadToken: UUID? = nil,
        workspaceZoom: WorkspaceZoomPreference = .default,
        navigationEventLogger: EmbeddedCabinetWebView.NavigationEventLogger? = nil,
        showsAppUpdateBadge: Bool = false,
        onCheckForUpdates: @escaping EmbeddedCabinetWebView.CheckForUpdatesAction = {},
        onOpenMeetingDetectionSettings: @escaping EmbeddedCabinetWebView.OpenMeetingDetectionSettingsAction = {},
        recordingMicrophoneSettingsProvider: (() -> EmbeddedCabinetMicrophoneSettingsSnapshot?)? = nil,
        onSelectRecordingMicrophone: ((String?) -> Void)? = nil,
        recordingLocalCacheSettingsProvider: (() -> EmbeddedCabinetLocalCacheSettingsSnapshot?)? = nil,
        onOpenLocalCache: (() -> Void)? = nil,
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
        self.recordingMicrophoneSettingsProvider = recordingMicrophoneSettingsProvider
        self.onSelectRecordingMicrophone = onSelectRecordingMicrophone
        self.recordingLocalCacheSettingsProvider = recordingLocalCacheSettingsProvider
        self.onOpenLocalCache = onOpenLocalCache
        self.notificationPresenter = notificationPresenter
        self.localRecordingRows = localRecordingRows
        self.deletionOperations = deletionOperations
        self.recoveryRequired = recoveryRequired
        self.onLocalRecordingAction = onLocalRecordingAction
        self.onVisibleRecordings = onVisibleRecordings
        self.onDeleteRecordings = onDeleteRecordings
        self.externalCabinetState = cabinetState
        self.externalNavigationController = navigationController
        _internalNavigationController = State(
            initialValue: navigationController ?? EmbeddedCabinetNavigationController()
        )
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
            .onChange(of: activeCabinetState) { _, state in
                if state == .ready { hasFinishedFirstLoad = true }
            }
    }

    @ViewBuilder
    private var content: some View {
        if let configuration, shouldShowEmbeddedSurface {
            ObservedCabinetWebViewContainer(
                navigationController: activeNavigationController,
                configuration: configuration,
                route: currentRoute ?? initialRoute ?? configuration.meetingsURL(),
                cabinetState: activeCabinetStateBinding,
                workspaceZoom: workspaceZoom,
                currentRoute: $currentRoute,
                reloadToken: reloadToken,
                navigationEventLogger: navigationEventLogger,
                showsAppUpdateBadge: showsAppUpdateBadge,
                onCheckForUpdates: onCheckForUpdates,
                onOpenMeetingDetectionSettings: onOpenMeetingDetectionSettings,
                recordingMicrophoneSettingsProvider: recordingMicrophoneSettingsProvider,
                onSelectRecordingMicrophone: onSelectRecordingMicrophone,
                recordingLocalCacheSettingsProvider: recordingLocalCacheSettingsProvider,
                onOpenLocalCache: onOpenLocalCache,
                localRecordingRows: localRecordingRows,
                deletionOperations: deletionOperations,
                recoveryRequired: recoveryRequired,
                onLocalRecordingAction: onLocalRecordingAction,
                onVisibleRecordings: onVisibleRecordings,
                onDeleteRecordings: onDeleteRecordings,
                notificationPresenter: notificationPresenter
            )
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
            Image(systemName: activeCabinetState.unavailableSystemImage)
                .font(.system(size: 22, weight: .medium))
                .foregroundStyle(DesktopDesignTokens.muted)
                .frame(width: 48, height: 48)
                .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
                )
                .accessibilityHidden(true)

            VStack(spacing: 6) {
                Text(activeCabinetState.unavailableTitle)
                    .font(.title3.weight(.semibold))
                    .foregroundStyle(DesktopDesignTokens.text)
                Text(activeCabinetState.userMessage)
                    .font(.subheadline)
                    .foregroundStyle(DesktopDesignTokens.muted)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: 480)
            }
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
            Button {
                NSWorkspace.shared.open(url)
            } label: {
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

    private var activeNavigationController: EmbeddedCabinetNavigationController {
        externalNavigationController ?? internalNavigationController
    }
}

private struct ObservedCabinetWebViewContainer: View {
    @ObservedObject var navigationController: EmbeddedCabinetNavigationController
    let configuration: DesktopCabinetConfiguration
    let route: URL
    let cabinetState: Binding<DesktopCabinetState>
    let workspaceZoom: WorkspaceZoomPreference
    @Binding var currentRoute: URL?
    let reloadToken: UUID?
    let navigationEventLogger: EmbeddedCabinetWebView.NavigationEventLogger?
    let showsAppUpdateBadge: Bool
    let onCheckForUpdates: EmbeddedCabinetWebView.CheckForUpdatesAction
    let onOpenMeetingDetectionSettings: EmbeddedCabinetWebView.OpenMeetingDetectionSettingsAction
    let recordingMicrophoneSettingsProvider: (() -> EmbeddedCabinetMicrophoneSettingsSnapshot?)?
    let onSelectRecordingMicrophone: ((String?) -> Void)?
    let recordingLocalCacheSettingsProvider: (() -> EmbeddedCabinetLocalCacheSettingsSnapshot?)?
    let onOpenLocalCache: (() -> Void)?
    let localRecordingRows: [EmbeddedCabinetLocalRecordingRow]
    let deletionOperations: [RecordingDeletionOperation]
    let recoveryRequired: Bool
    let onLocalRecordingAction: EmbeddedCabinetWebView.LocalRecordingAction
    let onVisibleRecordings: EmbeddedCabinetWebView.VisibleRecordingsAction
    let onDeleteRecordings: EmbeddedCabinetWebView.DeletionAction
    let notificationPresenter: DesktopNotificationPresenter?

    var body: some View {
        EmbeddedCabinetWebView(
            request: configuration.urlRequest(for: route),
            routePolicy: DesktopCabinetRoutePolicy(baseURL: configuration.baseURL),
            cabinetState: cabinetState,
            workspaceZoom: workspaceZoom,
            currentRoute: $currentRoute,
            navigationEventLogger: navigationEventLogger,
            showsAppUpdateBadge: showsAppUpdateBadge,
            onCheckForUpdates: onCheckForUpdates,
            onOpenMeetingDetectionSettings: onOpenMeetingDetectionSettings,
            recordingMicrophoneSettingsProvider: recordingMicrophoneSettingsProvider,
            onSelectRecordingMicrophone: onSelectRecordingMicrophone,
            recordingLocalCacheSettingsProvider: recordingLocalCacheSettingsProvider,
            onOpenLocalCache: onOpenLocalCache,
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
