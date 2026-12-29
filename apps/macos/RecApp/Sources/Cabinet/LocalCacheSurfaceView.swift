import AppKit
import SwiftUI
import TwoBrainRecShared

struct LocalCacheCleanupPrompt: Identifiable, Equatable {
    let id = UUID()
    let itemID: String
    let bytes: Int64
}

struct LocalCacheStatusCardView: View {
    let status: LocalCacheStatusPresentation?
    var isLoading: Bool = false
    let onSetAutoEvictionEnabled: (Bool) -> Void
    let onRefresh: () -> Void

    @State private var userEnabled = true
    @State private var freeDiskSpaceLabel: String?
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared

    private static func readVolumeAvailableSpaceLabel() -> String? {
        let homeURL = URL(fileURLWithPath: NSHomeDirectory(), isDirectory: true)
        guard let values = try? homeURL.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]),
              let bytes = values.volumeAvailableCapacityForImportantUsage,
              bytes > 0 else { return nil }
        return GrafL10n.format("localCache.surface.freeOnMac", ["size": LocalCacheByteFormat.string(from: bytes)])
    }

    var body: some View {
        let _ = localeObserver.locale
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Label(LocalCacheCleanupCopy.cacheTitle, systemImage: "internaldrive")
                    .font(.subheadline)
                    .fontWeight(.semibold)
                Spacer()
                Button(action: {
                    freeDiskSpaceLabel = Self.readVolumeAvailableSpaceLabel()
                    onRefresh()
                }) {
                    Image(systemName: "arrow.clockwise")
                        .frame(minWidth: 24, minHeight: 24)
                }
                .buttonStyle(.borderless)
                .frame(minWidth: 40, minHeight: 40)
                .help(GrafL10n.tr("localCache.surface.refreshA11y"))
                .accessibilityLabel(GrafL10n.tr("localCache.surface.refreshA11y"))
                .accessibilityIdentifier("local-cache-status-refresh")
            }

            if let freeDiskSpaceLabel {
                Text(freeDiskSpaceLabel)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .accessibilityIdentifier("local-cache-free-disk-space")
            }

            if let status {
                Text(
                    LocalCacheCleanupCopy.statusLine(
                        used: LocalCacheByteFormat.string(from: status.usedBytes),
                        budget: LocalCacheByteFormat.string(from: status.budgetBytes)
                    )
                )
                .font(.caption)
                .accessibilityLabel(
                    LocalCacheCleanupCopy.accessibilityStatus(
                        used: LocalCacheByteFormat.string(from: status.usedBytes),
                        budget: LocalCacheByteFormat.string(from: status.budgetBytes)
                    )
                )

                if status.budgetBytes > 0 {
                    let fraction = min(1.0, max(0.0, Double(status.usedBytes) / Double(status.budgetBytes)))
                    ProgressView(value: fraction)
                        .tint(status.showsAutomaticCleanupWarning ? DesktopDesignTokens.amber : DesktopDesignTokens.accentSolid)
                        .accessibilityHidden(true)
                }

                Text(LocalCacheCleanupCopy.cacheExplanation)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)

                Toggle(
                    isOn: Binding(
                        get: { userEnabled },
                        set: { value in
                            userEnabled = value
                            onSetAutoEvictionEnabled(value)
                        }
                    )
                ) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(LocalCacheCleanupCopy.autoEvictionToggle)
                            .font(.caption)
                        Text(LocalCacheCleanupCopy.autoEvictionToggleDetail)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
                .toggleStyle(.switch)
                .disabled(status.settings.operatorDisabled)
                .accessibilityLabel(
                    LocalCacheCleanupCopy.accessibilityToggle(
                        detail: LocalCacheCleanupCopy.autoEvictionToggleDetail
                    )
                )
                .accessibilityIdentifier("local-cache-auto-eviction-toggle")

                if let disabled = status.disabledExplanation {
                    Text(disabled)
                        .font(.caption2)
                        .foregroundStyle(status.settings.operatorDisabled ? .secondary : .primary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("local-cache-auto-eviction-disabled")
                }
                if status.showsAutomaticCleanupWarning {
                    Text(LocalCacheCleanupCopy.cacheWarning)
                        .font(.caption2)
                        .foregroundStyle(DesktopDesignTokens.amber)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("local-cache-warning")
                }
                if let lastFreed = status.lastFreedBytes, lastFreed > 0 {
                    Text(
                        LocalCacheCleanupCopy.evictionResult(
                            size: LocalCacheByteFormat.string(from: lastFreed)
                        )
                    )
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .accessibilityIdentifier("local-cache-last-freed")
                }
            } else if isLoading {
                HStack(spacing: 8) {
                    ProgressView()
                        .controlSize(.small)
                    Text(GrafL10n.tr("localCache.surface.loadingStatus"))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            } else {
                Text(GrafL10n.tr("localCache.surface.statusUnavailable"))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                .fill(DesktopMeetingShellChrome.shellSurfaceColor)
        )
        .overlay(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                .stroke(DesktopMeetingShellChrome.shellStrokeColor, lineWidth: 1)
        )
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("local-cache-status")
        .onAppear {
            userEnabled = status?.settings.userEnabled ?? true
            freeDiskSpaceLabel = Self.readVolumeAvailableSpaceLabel()
        }
        .onChange(of: status?.settings.userEnabled) { _, value in
            if let value { userEnabled = value }
        }
        .onChange(of: status?.usedBytes) { _, _ in
            freeDiskSpaceLabel = Self.readVolumeAvailableSpaceLabel()
        }
        .onChange(of: status?.lastFreedBytes) { _, _ in
            freeDiskSpaceLabel = Self.readVolumeAvailableSpaceLabel()
        }
        .onChange(of: localeObserver.locale) { _, _ in
            freeDiskSpaceLabel = Self.readVolumeAvailableSpaceLabel()
        }
    }
}

struct LocalCacheCleanupConfirmationView: View {
    let bytes: Int64
    let isRunning: Bool
    let onConfirm: () -> Void
    let onCancel: () -> Void

    private var formattedBytes: String {
        LocalCacheByteFormat.string(from: bytes)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(LocalCacheCleanupCopy.confirmationTitle)
                .font(.title3.weight(.semibold))
            Text(LocalCacheCleanupCopy.confirmationBody)
                .font(.callout)
                .fixedSize(horizontal: false, vertical: true)
            Text(LocalCacheCleanupCopy.spaceLine(size: formattedBytes))
                .font(.callout.weight(.medium))
            HStack(spacing: 12) {
                Spacer()
                Button(LocalCacheCleanupCopy.cancelTitle, action: onCancel)
                    .buttonStyle(DesktopWebButtonStyle(.secondary))
                    .keyboardShortcut(.cancelAction)
                    .disabled(isRunning)
                    .accessibilityIdentifier("local-cache-cleanup-cancel")
                Button(action: onConfirm) {
                    HStack(spacing: 6) {
                        if isRunning {
                            ProgressView()
                                .controlSize(.mini)
                        }
                        Text(LocalCacheCleanupCopy.confirmButtonTitle(size: formattedBytes))
                    }
                }
                .buttonStyle(DesktopWebButtonStyle(.destructive))
                .disabled(isRunning)
                .accessibilityIdentifier("local-cache-cleanup-confirm")
            }
        }
        .padding(24)
        .frame(width: 480, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(LocalCacheCleanupCopy.accessibilityConfirmation)
        .accessibilityIdentifier("local-cache-cleanup-confirmation")
    }
}

struct LocalCacheCleanupResultBanner: View {
    let message: String
    let onDismiss: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "internaldrive")
                .foregroundStyle(DesktopDesignTokens.muted)
            Text(message)
                .font(.caption)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            Button(action: onDismiss) {
                Image(systemName: "xmark")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel(GrafL10n.tr("localCache.surface.dismissMessageA11y"))
            .accessibilityIdentifier("local-cache-cleanup-result-dismiss")
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                .fill(DesktopMeetingShellChrome.shellSurfaceColor)
        )
        .overlay(
            RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                .stroke(DesktopMeetingShellChrome.shellStrokeColor, lineWidth: 1)
        )
        .accessibilityElement(children: .contain)
        .accessibilityLabel(message)
        .accessibilityIdentifier("local-cache-cleanup-result")
    }
}

struct LocalCachePanelView: View {
    let initialStatus: LocalCacheStatusPresentation?
    let candidates: [LocalCacheCleanupCandidate]
    let totalCandidateCount: Int
    let timeZone: TimeZone
    let onRefreshStatus: () async -> LocalCacheStatusPresentation?
    let onSetAutoEvictionEnabled: (Bool) -> Void
    let onConfirmCleanup: (LocalCacheCleanupPrompt) async -> String?
    let onClose: () -> Void

    @State private var status: LocalCacheStatusPresentation?
    @State private var refreshInProgress = false
    @State private var refreshPending = false
    @State private var confirmPrompt: LocalCacheCleanupPrompt?
    @State private var cleanupInProgress = false
    @State private var cleanupFeedbackMessage: String?
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared

    var body: some View {
        let _ = localeObserver.locale
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Text(LocalCacheCleanupCopy.cacheTitle)
                    .font(.title3.weight(.semibold))
                Spacer()
                Button(action: onClose) {
                    Image(systemName: "xmark")
                        .frame(minWidth: 24, minHeight: 24)
                }
                .buttonStyle(.borderless)
                .disabled(cleanupInProgress)
                .frame(minWidth: 40, minHeight: 40)
                .help(GrafL10n.tr("common.close"))
                .accessibilityLabel(GrafL10n.tr("localCache.surface.closePanelA11y"))
                .accessibilityIdentifier("local-cache-panel-close")
            }

            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let cleanupFeedbackMessage {
                        LocalCacheCleanupResultBanner(message: cleanupFeedbackMessage) {
                            self.cleanupFeedbackMessage = nil
                        }
                    }
                    LocalCacheStatusCardView(
                        status: status,
                        isLoading: refreshInProgress && status == nil,
                        onSetAutoEvictionEnabled: { enabled in
                            onSetAutoEvictionEnabled(enabled)
                            Task { await refresh() }
                        },
                        onRefresh: {
                            Task { await refresh() }
                        }
                    )
                    candidatesSection
                }
            }
        }
        .padding(20)
        .frame(width: 560)
        .frame(minHeight: 360, maxHeight: 560, alignment: .topLeading)
        .background(DesktopDesignTokens.background)
        .onAppear {
            if status == nil { status = initialStatus }
        }
        .task { await refresh() }
        .sheet(item: $confirmPrompt) { prompt in
            LocalCacheCleanupConfirmationView(
                bytes: prompt.bytes,
                isRunning: cleanupInProgress,
                onConfirm: {
                    guard !cleanupInProgress else { return }
                    cleanupInProgress = true
                    Task {
                        if let message = await onConfirmCleanup(prompt) {
                            cleanupFeedbackMessage = message
                        }
                        cleanupInProgress = false
                        confirmPrompt = nil
                        await refresh()
                    }
                },
                onCancel: {
                    if !cleanupInProgress { confirmPrompt = nil }
                }
            )
            .interactiveDismissDisabled(cleanupInProgress)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("local-cache-panel")
    }

    private var candidatesSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(GrafL10n.tr("localCache.surface.readySectionTitle"))
                .font(.subheadline)
                .fontWeight(.semibold)
            Text(GrafL10n.tr("localCache.surface.readySectionSubtitle"))
            .font(.caption2)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)

            if candidates.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    Text(GrafL10n.tr("localCache.surface.emptyTitle"))
                        .font(.callout)
                    Text(GrafL10n.tr("localCache.surface.emptyDetail"))
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding(14)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                        .fill(DesktopMeetingShellChrome.shellSurfaceColor)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                        .stroke(DesktopMeetingShellChrome.shellStrokeColor, lineWidth: 1)
                )
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("local-cache-panel-empty")
            } else {
                VStack(spacing: 0) {
                    ForEach(candidates) { candidate in
                        candidateRow(candidate)
                        if candidate.id != candidates.last?.id {
                            Divider()
                        }
                    }
                }
                .background(
                    RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                        .fill(DesktopMeetingShellChrome.shellSurfaceColor)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: DesktopDesignTokens.Radius.sm)
                        .stroke(DesktopMeetingShellChrome.shellStrokeColor, lineWidth: 1)
                )
                if totalCandidateCount > candidates.count {
                    Text(GrafL10n.format("localCache.surface.showingFirstCount", ["count": "\(candidates.count)"]))
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
            }
        }
    }

    private func candidateRow(_ candidate: LocalCacheCleanupCandidate) -> some View {
        HStack(spacing: 12) {
            Image(systemName: "waveform")
                .frame(width: 18)
                .foregroundStyle(DesktopDesignTokens.muted)
            VStack(alignment: .leading, spacing: 3) {
                Text(UserTime.format(candidate.startedAt, showZone: true, timeZone: timeZone))
                    .font(.callout.weight(.medium))
                    .lineLimit(1)
                Text(LocalCacheByteFormat.string(from: candidate.bytes))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 8)
            Button(LocalCacheCleanupCopy.actionTitle) {
                guard !cleanupInProgress else { return }
                confirmPrompt = LocalCacheCleanupPrompt(itemID: candidate.itemID, bytes: candidate.bytes)
            }
            .buttonStyle(DesktopWebButtonStyle(.secondary))
            .frame(minHeight: 40)
            .help(LocalCacheCleanupCopy.accessibilityAction)
            .accessibilityLabel(LocalCacheCleanupCopy.accessibilityAction)
            .accessibilityIdentifier("local-cache-panel-cleanup-\(candidate.itemID)")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
        .accessibilityElement(children: .contain)
    }

    @MainActor
    private func refresh() async {
        if refreshInProgress {
            refreshPending = true
            return
        }
        refreshInProgress = true
        defer {
            refreshInProgress = false
            refreshPending = false
        }
        repeat {
            refreshPending = false
            status = await onRefreshStatus()
        } while refreshPending
    }
}
