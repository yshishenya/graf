import Foundation
import TwoBrainRecShared

public struct FusedMeetingDetectionCandidate: Equatable, Sendable {
    public let targetID: String
    public let bundleID: String
    public let displayName: String
    public let serviceFamily: String?
    public let extractedTitle: ExtractedMeetingTitle?
    public let isHeuristic: Bool
    public let allowTimeoutAutoStart: Bool
    public let coalescedFromBundleID: String?
    public let observedAt: Date

    public init(
        targetID: String,
        bundleID: String,
        displayName: String,
        serviceFamily: String?,
        extractedTitle: ExtractedMeetingTitle?,
        isHeuristic: Bool,
        allowTimeoutAutoStart: Bool,
        coalescedFromBundleID: String? = nil,
        observedAt: Date
    ) {
        self.targetID = targetID
        self.bundleID = bundleID
        self.displayName = displayName
        self.serviceFamily = serviceFamily
        self.extractedTitle = extractedTitle
        self.isHeuristic = isHeuristic
        self.allowTimeoutAutoStart = allowTimeoutAutoStart
        self.coalescedFromBundleID = coalescedFromBundleID
        self.observedAt = observedAt
    }
}

/// Unifies CoreAudio duplex activity, CGWindowList titles, PWA manifests,
/// optional Accessibility/AppleScript tabs, optional browser extension events,
/// calendar hints, title extraction and browser->native handoff coalescing.
public final class MacOSMeetingSignalFusion: @unchecked Sendable {
    public static let handoffWindowSeconds: TimeInterval = 20

    private let policy = MeetingDetectionPolicy()
    private let lock = NSLock()
    private var lastActiveByFamily: [String: (bundleID: String, observedAt: Date, isBrowser: Bool)] = [:]
    private var firstObservedByKey: [String: Date] = [:]
    private var cachedBestTitleByKey: [String: ExtractedMeetingTitle] = [:]

    public init() {}

    public func evaluate(
        processes: [MacOSAudioInputActivitySnapshot.ProcessActivity],
        windowSnapshots: [MacOSWindowSnapshot],
        tabObservations: [MacOSBrowserTabObservation] = [],
        extensionEvents: [BrowserExtensionMeetingEvent] = [],
        registry: MeetingTargetRegistryDocument,
        settings: MeetingDetectionSettings,
        calendarOverlap: Bool = false,
        calendarProviderFamily: String? = nil,
        prerequisites: MeetingDetectionCapturePrerequisites = MeetingDetectionCapturePrerequisites(),
        now: Date = Date()
    ) -> [FusedMeetingDetectionCandidate] {
        lock.lock()
        defer { lock.unlock() }

        var activeKeys = Set<String>()
        var candidates: [FusedMeetingDetectionCandidate] = []
        let settingsSnapshot = MeetingDetectionSettingsSnapshot(
            automaticRecordingRules: settings.automaticRecordingRules,
            customTargetRules: settings.customTargetRules,
            unknownTargetRule: settings.unknownTargetRule
        )

        for process in processes {
            let bundleID = process.bundleID
            let lowerBundle = bundleID.lowercased()
            let processName = process.displayName ?? bundleID

            // 1. Verified native app in registry (matches exact ID or prefix).
            if let nativeTarget = registry.target(forBundleID: bundleID),
               nativeTarget.platform == .macos,
               nativeTarget.targetFamily == .nativeApp,
               nativeTarget.mode == .promptEnabled,
               process.hasInput || (process.hasOutput && calendarOverlap) {
                activeKeys.insert(lowerBundle)
                let firstSeen = firstObservedByKey[lowerBundle] ?? now
                firstObservedByKey[lowerBundle] = firstSeen
                let windowTitle = bestWindowTitle(
                    forBundleID: bundleID,
                    windows: windowSnapshots,
                    serviceName: nativeTarget.displayName,
                    suffixes: nativeTarget.titleCleanupSuffixes,
                    source: .windowTitle
                )
                if let windowTitle { cachedBestTitleByKey[lowerBundle] = windowTitle }
                let family = inferredServiceFamily(forTargetID: nativeTarget.id)
                let coalescedFrom = checkHandoffLocked(family: family, bundleID: bundleID, isBrowser: false, now: now)
                let rule = settingsSnapshot.resolvedRule(for: nativeTarget.id, isUnknown: false)
                guard rule != .never, prerequisites.allowsRecordingStart else { continue }
                candidates.append(FusedMeetingDetectionCandidate(
                    targetID: nativeTarget.id,
                    bundleID: bundleID,
                    displayName: nativeTarget.displayName,
                    serviceFamily: family,
                    extractedTitle: windowTitle ?? cachedBestTitleByKey[lowerBundle],
                    isHeuristic: false,
                    allowTimeoutAutoStart: true,
                    coalescedFromBundleID: coalescedFrom,
                    observedAt: now
                ))
                continue
            }

            // 2. macOS PWA wrapper (e.g. Chrome/Edge/Yandex/Safari Web App).
            var browserMatch: BrowserServiceMatch?
            var extractedTitle: ExtractedMeetingTitle?
            let isBrowser = MeetingServiceCatalog.isBrowserBundleID(bundleID)
            let isPWA = MeetingServiceCatalog.isPWABundleID(bundleID)

            if isPWA, let appURL = process.applicationURL,
               let launchURL = MacOSWindowMetadataProvider.pwaLaunchURL(forApplicationURL: appURL) {
                if let launchMatch = MeetingServiceCatalog.matchBrowserURL(launchURL, registry: registry) {
                    // Static Info.plist launch URL identifies the service, not the active page route.
                    let adjustedState: BrowserMeetingPageState = launchMatch.pageState == .landingPage ? .unknown : launchMatch.pageState
                    browserMatch = BrowserServiceMatch(
                        targetID: launchMatch.targetID,
                        serviceFamily: launchMatch.serviceFamily,
                        displayName: launchMatch.displayName,
                        sanitizedHost: launchMatch.sanitizedHost,
                        pageState: adjustedState,
                        hostCategory: launchMatch.hostCategory,
                        titleCleanupSuffixes: launchMatch.titleCleanupSuffixes
                    )
                }
                extractedTitle = bestWindowTitle(
                    forBundleID: bundleID,
                    windows: windowSnapshots,
                    serviceName: browserMatch?.displayName ?? processName,
                    suffixes: browserMatch?.titleCleanupSuffixes ?? [],
                    source: .browserTab
                )
            }

            // 3. Browser extension metadata (strictly scoped to matching browser!).
            if isBrowser && browserMatch == nil {
                let extMatch = extensionEvents
                    .filter { Self.browserMatchesBundleID($0.browser, bundleID: bundleID) }
                    .filter { $0.pageState == .joinedMeeting || ($0.micActive && $0.audible) }
                    .compactMap { ev -> (BrowserExtensionMeetingEvent, BrowserServiceMatch)? in
                        guard let url = URL(string: ev.origin) else { return nil }
                        if let match = MeetingServiceCatalog.matchBrowserURL(url, registry: registry) {
                            return (ev, match)
                        }
                        if ev.pathClass == "meeting_room", let host = MeetingServiceCatalog.sanitizedDomain(for: url) {
                            let targetID = String(("web_" + host.replacingOccurrences(of: ".", with: "_")).prefix(80))
                            return (ev, BrowserServiceMatch(
                                targetID: targetID,
                                serviceFamily: "unknown_web",
                                displayName: host,
                                sanitizedHost: host,
                                pageState: ev.pageState,
                                hostCategory: "unknown"
                            ))
                        }
                        return nil
                    }
                    .first
                if let (ev, match) = extMatch {
                    browserMatch = BrowserServiceMatch(
                        targetID: match.targetID,
                        serviceFamily: match.serviceFamily,
                        displayName: match.displayName,
                        sanitizedHost: match.sanitizedHost,
                        pageState: ev.pageState,
                        hostCategory: match.hostCategory,
                        titleCleanupSuffixes: match.titleCleanupSuffixes
                    )
                    extractedTitle = MeetingTitleExtractor.extract(
                        rawWindowTitle: ev.sanitizedTitle,
                        source: .browserTab,
                        serviceName: match.displayName,
                        serviceSuffixes: match.titleCleanupSuffixes
                    )
                }
            }

            // 4. Optional AX / AppleScript tab metadata (URL + background audio tabs).
            if isBrowser && browserMatch == nil {
                let browserTabs = tabObservations.filter { $0.browserBundleID.lowercased() == lowerBundle }
                let prioritizedTabs = browserTabs.sorted { lhs, rhs in
                    if lhs.hasAudioOrMicIndicator != rhs.hasAudioOrMicIndicator { return lhs.hasAudioOrMicIndicator }
                    return lhs.isActiveTab && !rhs.isActiveTab
                }
                for tab in prioritizedTabs {
                    if let url = tab.url,
                       let match = MeetingServiceCatalog.matchBrowserURL(url, registry: registry),
                       match.pageState != .landingPage && match.pageState != .settings && match.pageState != .deviceTest {
                        browserMatch = match
                        extractedTitle = MeetingTitleExtractor.extract(
                            rawWindowTitle: tab.title,
                            source: .browserTab,
                            serviceName: match.displayName,
                            serviceSuffixes: match.titleCleanupSuffixes
                        )
                        break
                    }
                }
            }

            // 5. Window title via CGWindowListCopyWindowInfo (works on ANY browser with zero new prompts).
            let rawWindowTitles = windowSnapshots
                .filter { $0.bundleID?.lowercased() == lowerBundle }
                .map(\.windowTitle)
            var titleMatch: WindowTitleMatch?
            for rawTitle in rawWindowTitles {
                let candidateMatch = MeetingServiceCatalog.matchWindowTitle(
                    rawTitle,
                    isBrowser: isBrowser || isPWA,
                    registry: registry
                )
                if candidateMatch.targetID != nil || candidateMatch.hasMeetingKeyword || candidateMatch.isNonTarget {
                    titleMatch = candidateMatch
                    if extractedTitle == nil, !candidateMatch.isNonTarget {
                        let source: RecordingTitleSource = (isBrowser || isPWA) ? .browserTab : .windowTitle
                        extractedTitle = MeetingTitleExtractor.extract(
                            rawWindowTitle: rawTitle,
                            source: source,
                            serviceName: candidateMatch.displayName ?? browserMatch?.displayName ?? processName
                        )
                    }
                    if candidateMatch.targetID != nil { break }
                }
            }

            // Record duration for debouncing unknown apps/sites.
            let key = browserMatch?.targetID ?? titleMatch?.targetID ?? lowerBundle
            activeKeys.insert(key)
            let firstSeen = firstObservedByKey[key] ?? now
            firstObservedByKey[key] = firstSeen
            let activeDuration = now.timeIntervalSince(firstSeen)

            let effectiveCalendarOverlap = calendarOverlap || (
                calendarProviderFamily != nil &&
                (browserMatch?.serviceFamily == calendarProviderFamily || titleMatch?.serviceFamily == calendarProviderFamily)
            )
            let heuristic = MeetingHeuristicEvaluator.evaluate(
                bundleID: bundleID,
                displayName: browserMatch?.displayName ?? titleMatch?.displayName ?? (isBrowser ? MeetingServiceCatalog.browserDisplayName(forBundleID: bundleID) : processName),
                hasInput: process.hasInput,
                hasOutput: process.hasOutput,
                activeDurationSeconds: activeDuration,
                calendarOverlap: effectiveCalendarOverlap,
                browserMatch: browserMatch,
                windowTitleMatch: titleMatch,
                registry: registry
            )
            let action = policy.action(for: heuristic, settings: settingsSnapshot, prerequisites: prerequisites)
            let family = browserMatch?.serviceFamily ?? titleMatch?.serviceFamily
            if let extractedTitle { cachedBestTitleByKey[key] = extractedTitle }

            switch action {
            case .prompt(let targetID):
                let displayName = browserMatch?.displayName ?? titleMatch?.displayName ?? processName
                let coalesced = checkHandoffLocked(family: family, bundleID: bundleID, isBrowser: isBrowser, now: now)
                candidates.append(FusedMeetingDetectionCandidate(
                    targetID: targetID,
                    bundleID: bundleID,
                    displayName: displayName,
                    serviceFamily: family,
                    extractedTitle: extractedTitle ?? cachedBestTitleByKey[key],
                    isHeuristic: false,
                    allowTimeoutAutoStart: true,
                    coalescedFromBundleID: coalesced,
                    observedAt: now
                ))
            case .autoRecord(let targetID):
                let displayName = browserMatch?.displayName ?? titleMatch?.displayName ?? processName
                let coalesced = checkHandoffLocked(family: family, bundleID: bundleID, isBrowser: isBrowser, now: now)
                candidates.append(FusedMeetingDetectionCandidate(
                    targetID: targetID,
                    bundleID: bundleID,
                    displayName: displayName,
                    serviceFamily: family,
                    extractedTitle: extractedTitle ?? cachedBestTitleByKey[key],
                    isHeuristic: false,
                    allowTimeoutAutoStart: true,
                    coalescedFromBundleID: coalesced,
                    observedAt: now
                ))
            case .heuristicPrompt(let targetID, let displayName, let allowTimeout):
                let coalesced = checkHandoffLocked(family: family, bundleID: bundleID, isBrowser: isBrowser, now: now)
                candidates.append(FusedMeetingDetectionCandidate(
                    targetID: targetID,
                    bundleID: bundleID,
                    displayName: displayName,
                    serviceFamily: family,
                    extractedTitle: extractedTitle ?? cachedBestTitleByKey[key],
                    isHeuristic: true,
                    allowTimeoutAutoStart: allowTimeout,
                    coalescedFromBundleID: coalesced,
                    observedAt: now
                ))
            case .detectOnly, .suppress:
                continue
            }
        }

        // Prune inactive duration tracking keys (keep handoff cache until window expires).
        firstObservedByKey = firstObservedByKey.filter { activeKeys.contains($0.key) }
        cachedBestTitleByKey = cachedBestTitleByKey.filter { activeKeys.contains($0.key) }
        lastActiveByFamily = lastActiveByFamily.filter { now.timeIntervalSince($0.value.observedAt) <= Self.handoffWindowSeconds }
        return candidates
    }

    public func probeTitle(
        forBundleID bundleID: String,
        serviceName: String?,
        source: RecordingTitleSource,
        windows: [MacOSWindowSnapshot],
        tabObservations: [MacOSBrowserTabObservation] = [],
        extensionEvents: [BrowserExtensionMeetingEvent] = []
    ) -> ExtractedMeetingTitle? {
        if MeetingServiceCatalog.isBrowserBundleID(bundleID),
           let extTitle = extensionEvents
            .filter({ Self.browserMatchesBundleID($0.browser, bundleID: bundleID) })
            .compactMap({
                MeetingTitleExtractor.extract(
                    rawWindowTitle: $0.sanitizedTitle,
                    source: .browserTab,
                    serviceName: serviceName
                )
            }).first {
            return extTitle
        }
        let lowerBundle = bundleID.lowercased()
        if let tabTitle = tabObservations
            .filter({ $0.browserBundleID.lowercased() == lowerBundle })
            .compactMap({
                MeetingTitleExtractor.extract(
                    rawWindowTitle: $0.title,
                    source: .browserTab,
                    serviceName: serviceName
                )
            }).first {
            return tabTitle
        }
        if MeetingServiceCatalog.isBrowserBundleID(bundleID) {
            // Only accept a delayed window fallback if it explicitly identifies the detected service.
            let lowerService = serviceName?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            let matchingWindows = windows.filter { win in
                guard win.bundleID?.lowercased() == lowerBundle else { return false }
                guard let lowerService, !lowerService.isEmpty else { return true }
                return win.windowTitle.lowercased().contains(lowerService)
            }
            return bestWindowTitle(
                forBundleID: bundleID,
                windows: matchingWindows,
                serviceName: serviceName,
                suffixes: [],
                source: source
            )
        }
        return bestWindowTitle(
            forBundleID: bundleID,
            windows: windows,
            serviceName: serviceName,
            suffixes: [],
            source: source
        )
    }

    static func browserMatchesBundleID(_ browser: String, bundleID: String) -> Bool {
        let b = browser.lowercased()
        let id = bundleID.lowercased()
        switch b {
        case "chrome", "chromium":
            return id.contains("com.google.chrome") || id.contains("org.chromium")
        case "yandex_browser":
            return id.contains("yandex")
        case "edge":
            return id.contains("edgemac")
        case "brave":
            return id.contains("brave")
        case "vivaldi":
            return id.contains("vivaldi")
        case "opera":
            return id.contains("opera")
        case "firefox":
            return id.contains("firefox") || id.contains("librewolf") || id.contains("waterfox") || id.contains("zen-browser")
        case "arc":
            return id.contains("thebrowser.browser")
        case "safari":
            return id.contains("com.apple.safari")
        default:
            return false
        }
    }

    private func bestWindowTitle(
        forBundleID bundleID: String,
        windows: [MacOSWindowSnapshot],
        serviceName: String?,
        suffixes: [String],
        source: RecordingTitleSource
    ) -> ExtractedMeetingTitle? {
        let lower = bundleID.lowercased()
        for window in windows where window.bundleID?.lowercased() == lower {
            if let extracted = MeetingTitleExtractor.extract(
                rawWindowTitle: window.windowTitle,
                source: source,
                serviceName: serviceName,
                serviceSuffixes: suffixes
            ) {
                return extracted
            }
        }
        return nil
    }

    private func checkHandoffLocked(
        family: String?,
        bundleID: String,
        isBrowser: Bool,
        now: Date
    ) -> String? {
        guard let family else { return nil }
        defer {
            lastActiveByFamily[family] = (bundleID: bundleID, observedAt: now, isBrowser: isBrowser)
        }
        guard let previous = lastActiveByFamily[family],
              previous.bundleID.lowercased() != bundleID.lowercased(),
              previous.isBrowser && !isBrowser,
              now.timeIntervalSince(previous.observedAt) <= Self.handoffWindowSeconds else {
            return nil
        }
        return previous.bundleID
    }

    private func inferredServiceFamily(forTargetID targetID: String) -> String? {
        if targetID.contains("zoom") { return "zoom" }
        if targetID.contains("telemost") { return "yandex_telemost" }
        if targetID.contains("teams") { return "microsoft_teams" }
        if targetID.contains("kontur") { return "kontur_talk" }
        if targetID.contains("mts_link") { return "mts_link" }
        if targetID.contains("trueconf") { return "trueconf" }
        if targetID.contains("salutejazz") { return "salutejazz" }
        if targetID.contains("vk_calls") { return "vk_calls" }
        if targetID.contains("dion") { return "dion" }
        if targetID.contains("iva") { return "iva_connect" }
        if targetID.contains("webex") { return "webex" }
        if targetID.contains("slack") { return "slack_calls" }
        if targetID.contains("discord") { return "discord" }
        return nil
    }
}
