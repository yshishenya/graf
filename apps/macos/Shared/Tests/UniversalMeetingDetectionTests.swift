import Foundation
@testable import TwoBrainRecAppCore
import TwoBrainRecShared

#if canImport(XCTest)
import XCTest

final class UniversalMeetingDetectionTests: XCTestCase {
    private func loadBaselineRegistry() throws -> MeetingTargetRegistryDocument {
        let url = try XCTUnwrap(MeetingDetectionAppModule.bundledTargetRegistryURL)
        return try MeetingDetectionCoding.decoder().decode(
            MeetingTargetRegistryDocument.self,
            from: Data(contentsOf: url)
        )
    }

    func testBaselineRegistryContainsExpandedBrowserTargetsAndNonTargetRules() throws {
        let registry = try loadBaselineRegistry()
        XCTAssertNoThrow(
            try MeetingTargetRegistryValidator.validate(registry, now: Date(timeIntervalSince1970: 4_000_000_000))
        )
        XCTAssertGreaterThanOrEqual(registry.targets.count, 110)
        XCTAssertFalse(registry.nonTargetRules.isEmpty)
        let browserTargets = registry.targets.filter(\.isBrowserPromptTarget)
        XCTAssertGreaterThanOrEqual(browserTargets.count, 25)
        XCTAssertTrue(browserTargets.contains { $0.id == "yandex_telemost_web" })
        XCTAssertTrue(browserTargets.contains { $0.id == "google_meet_web" })
        XCTAssertTrue(browserTargets.contains { $0.id == "kontur_talk_web" })
        XCTAssertTrue(browserTargets.contains { $0.id == "mts_link_web" })
        XCTAssertTrue(browserTargets.contains { $0.id == "trueconf_web" })
        XCTAssertTrue(browserTargets.contains { $0.id == "dion_web" })
        XCTAssertTrue(browserTargets.contains { $0.id == "jitsi_web" })
    }

    func testCatalogRecognizesMajorBrowsersAndPWAWrappers() {
        XCTAssertTrue(MeetingServiceCatalog.isBrowserBundleID("com.google.Chrome"))
        XCTAssertTrue(MeetingServiceCatalog.isBrowserBundleID("ru.yandex.desktop.yandex-browser"))
        XCTAssertTrue(MeetingServiceCatalog.isBrowserBundleID("company.thebrowser.Browser"))
        XCTAssertTrue(MeetingServiceCatalog.isBrowserBundleID("app.zen-browser.zen"))
        XCTAssertTrue(MeetingServiceCatalog.isBrowserBundleID("org.mozilla.firefox"))
        XCTAssertTrue(MeetingServiceCatalog.isBrowserBundleID("com.brave.Browser"))
        XCTAssertTrue(MeetingServiceCatalog.isPWABundleID("com.google.Chrome.app.abcdef"))
        XCTAssertTrue(MeetingServiceCatalog.isPWABundleID("com.apple.Safari.WebApp.1234"))
        XCTAssertFalse(MeetingServiceCatalog.isBrowserBundleID("com.google.Chrome.app.abcdef"))
    }

    func testCatalogMatchesURLsIncludingSelfHostedAndRejectsLanding() throws {
        let registry = try loadBaselineRegistry()
        let meet = try XCTUnwrap(MeetingServiceCatalog.matchBrowserURL(URL(string: "https://meet.google.com/abc-defg-hij")!, registry: registry))
        XCTAssertEqual(meet.serviceFamily, "google_meet")
        XCTAssertEqual(meet.pageState, .joinedMeeting)

        let landing = try XCTUnwrap(MeetingServiceCatalog.matchBrowserURL(URL(string: "https://zoom.us/pricing")!, registry: registry))
        XCTAssertEqual(landing.pageState, .landingPage)

        let vkFeed = try XCTUnwrap(MeetingServiceCatalog.matchBrowserURL(URL(string: "https://vk.com/feed")!, registry: registry))
        XCTAssertEqual(vkFeed.pageState, .landingPage)

        let vkCall = try XCTUnwrap(MeetingServiceCatalog.matchBrowserURL(URL(string: "https://vk.com/call/join/abc")!, registry: registry))
        XCTAssertEqual(vkCall.pageState, .joinedMeeting)

        let selfHosted = try XCTUnwrap(MeetingServiceCatalog.matchBrowserURL(URL(string: "https://jitsi.company.ru/team-sync")!, registry: registry))
        XCTAssertEqual(selfHosted.serviceFamily, "jitsi_meet")
        XCTAssertEqual(selfHosted.hostCategory, "enterprise_domain")
    }

    func testTitleExtractorCleansBrowserAndServiceSuffixesAndRejectsUnsafeOrRoomCodes() {
        let extracted = MeetingTitleExtractor.extract(
            rawWindowTitle: "(3) Планерка продукта — Яндекс Телемост — Яндекс Браузер",
            source: .browserTab,
            serviceName: "Яндекс Телемост"
        )
        XCTAssertEqual(extracted?.title, "Планерка продукта")
        XCTAssertEqual(extracted?.source, .browserTab)

        let meet = MeetingTitleExtractor.extract(
            rawWindowTitle: "Meet - Q4 Roadmap - Google Chrome",
            source: .browserTab,
            serviceName: "Google Meet"
        )
        XCTAssertEqual(meet?.title, "Q4 Roadmap")

        XCTAssertNil(MeetingTitleExtractor.extract(rawWindowTitle: "Meet - abc-defg-hij - Google Chrome", source: .browserTab, serviceName: "Google Meet"))
        XCTAssertNil(MeetingTitleExtractor.extract(rawWindowTitle: "Connecting...", source: .windowTitle, serviceName: "Zoom"))
        XCTAssertNil(MeetingTitleExtractor.extract(rawWindowTitle: "Call https://example.com/room?pwd=123", source: .browserTab, serviceName: "Meet"))
        XCTAssertNil(MeetingTitleExtractor.extract(rawWindowTitle: "Sync user@corp.ru", source: .windowTitle, serviceName: "Teams"))
    }

    func testMetadataResolverRespectsTitlePriorityAndSuppressesPlaceholder() {
        let resolver = RecordingMetadataResolver(clock: { Date(timeIntervalSince1970: 1_700_000_000) })
        let started = Date(timeIntervalSince1970: 1_700_000_000)

        let placeholder = resolver.resolve(
            startedAt: started, stoppedAt: nil, directoryId: "d1", sessionId: "s1",
            approvedAppName: "Current display/system audio"
        )
        XCTAssertEqual(placeholder.titleSource, .generic)

        let tabTitle = resolver.resolve(
            startedAt: started, stoppedAt: nil, directoryId: "d2", sessionId: "s2",
            approvedAppName: "Google Meet",
            detectedMeetingTitle: "Ревью спринта",
            detectedTitleSource: .browserTab
        )
        XCTAssertEqual(tabTitle.title, "Ревью спринта")
        XCTAssertEqual(tabTitle.titleSource, .browserTab)

        let userWins = resolver.resolve(
            startedAt: started, stoppedAt: nil, directoryId: "d3", sessionId: "s3",
            approvedAppName: "Google Meet",
            userConfirmedTitle: "Итоги года",
            detectedMeetingTitle: "Ревью спринта",
            detectedTitleSource: .browserTab
        )
        XCTAssertEqual(userWins.title, "Итоги года")
        XCTAssertEqual(userWins.titleSource, .userConfirmed)
    }

    func testPWALaunchURLParsing() {
        let chrome = MacOSWindowMetadataProvider.pwaLaunchURL(fromInfoPlist: ["CrAppModeShortcutURL": "https://meet.google.com/abc-defg-hij"])
        XCTAssertEqual(chrome?.host, "meet.google.com")
        let safari = MacOSWindowMetadataProvider.pwaLaunchURL(fromInfoPlist: ["WKWebAppManifest": ["start_url": "https://telemost.yandex.ru/j/123"]])
        XCTAssertEqual(safari?.host, "telemost.yandex.ru")
    }

    func testBrowserExtensionBridgeRejectsUnsafePayloadsAndStoresValidEvents() {
        let bridge = MacOSBrowserExtensionBridge(staleInterval: 30)
        let badData = Data("""
        {"version":1,"browser":"chrome","tabId":"1","origin":"https://meet.google.com?pwd=secret","pathClass":"meeting_room","pageState":"joined_meeting","micActive":true,"audible":true,"observedAt":"2026-12-21T00:00:00Z"}
        """.utf8)
        XCTAssertNil(MacOSBrowserExtensionBridge.decodeValidatedEvent(from: badData))

        let goodData = Data("""
        {"version":1,"browser":"chrome","tabId":"7","origin":"https://meet.google.com","pathClass":"meeting_room","pageState":"joined_meeting","sanitizedTitle":"Product Sync","micActive":true,"micMuteState":"unmuted","audible":true,"observedAt":"2026-12-21T00:00:00Z"}
        """.utf8)
        let event = MacOSBrowserExtensionBridge.decodeValidatedEvent(from: goodData)
        XCTAssertNotNil(event)
        let now = ISO8601DateFormatter().date(from: "2026-12-21T00:00:05Z")!
        XCTAssertTrue(bridge.ingest(event: event!, now: now))
        XCTAssertEqual(bridge.currentEvents(now: now).count, 1)
    }

    func testSignalFusionDetectsBrowserCallCoalescesHandoffAndSuppressesYouTube() throws {
        let registry = try loadBaselineRegistry()
        let fusion = MacOSMeetingSignalFusion()
        let settings = MeetingDetectionSettings()
        let t0 = Date(timeIntervalSince1970: 1_800_000_000)

        // YouTube playback with audio must be suppressed.
        let ytCandidates = fusion.evaluate(
            processes: [.init(bundleID: "com.google.Chrome", pid: 100, hasInput: true, hasOutput: true, displayName: "Chrome")],
            windowSnapshots: [.init(pid: 100, bundleID: "com.google.Chrome", ownerName: "Google Chrome", windowTitle: "Podcast - YouTube - Google Chrome")],
            registry: registry,
            settings: settings,
            now: t0
        )
        XCTAssertTrue(ytCandidates.isEmpty)

        // Zoom in browser via window title + duplex audio (first sample arms 5s debounce).
        let initialBrowser = fusion.evaluate(
            processes: [.init(bundleID: "com.google.Chrome", pid: 101, hasInput: true, hasOutput: true, displayName: "Chrome")],
            windowSnapshots: [.init(pid: 101, bundleID: "com.google.Chrome", ownerName: "Google Chrome", windowTitle: "Weekly Standup - Zoom - Google Chrome")],
            registry: registry,
            settings: settings,
            now: t0
        )
        XCTAssertTrue(initialBrowser.isEmpty)

        let browserCandidates = fusion.evaluate(
            processes: [.init(bundleID: "com.google.Chrome", pid: 101, hasInput: true, hasOutput: true, displayName: "Chrome")],
            windowSnapshots: [.init(pid: 101, bundleID: "com.google.Chrome", ownerName: "Google Chrome", windowTitle: "Weekly Standup - Zoom - Google Chrome")],
            registry: registry,
            settings: settings,
            now: t0.addingTimeInterval(6)
        )
        XCTAssertEqual(browserCandidates.first?.targetID, "zoom_web")
        XCTAssertEqual(browserCandidates.first?.extractedTitle?.title, "Weekly Standup")

        // Handoff to native Zoom within 20s is coalesced.
        let nativeCandidates = fusion.evaluate(
            processes: [.init(bundleID: "us.zoom.xos", pid: 202, hasInput: true, hasOutput: true, displayName: "Zoom")],
            windowSnapshots: [.init(pid: 202, bundleID: "us.zoom.xos", ownerName: "zoom.us", windowTitle: "Weekly Standup - Zoom Workplace")],
            registry: registry,
            settings: settings,
            now: t0.addingTimeInterval(11)
        )
        XCTAssertEqual(nativeCandidates.first?.targetID, "zoom")
        XCTAssertEqual(nativeCandidates.first?.coalescedFromBundleID, "com.google.Chrome")
    }

    func testHeuristicUnknownAppRequiresDuplexAndDisablesTimeoutAutoStart() throws {
        let registry = try loadBaselineRegistry()
        let fusion = MacOSMeetingSignalFusion()
        let settings = MeetingDetectionSettings()
        let t0 = Date(timeIntervalSince1970: 1_800_000_000)

        let first = fusion.evaluate(
            processes: [.init(bundleID: "com.acme.CustomMeet", pid: 300, hasInput: true, hasOutput: true, displayName: "CustomMeet")],
            windowSnapshots: [.init(pid: 300, bundleID: "com.acme.CustomMeet", ownerName: "CustomMeet", windowTitle: "Созвон с клиентом")],
            registry: registry,
            settings: settings,
            now: t0
        )
        XCTAssertTrue(first.isEmpty, "Should wait for debounce duration")

        let second = fusion.evaluate(
            processes: [.init(bundleID: "com.acme.CustomMeet", pid: 300, hasInput: true, hasOutput: true, displayName: "CustomMeet")],
            windowSnapshots: [.init(pid: 300, bundleID: "com.acme.CustomMeet", ownerName: "CustomMeet", windowTitle: "Созвон с клиентом")],
            registry: registry,
            settings: settings,
            now: t0.addingTimeInterval(12)
        )
        XCTAssertEqual(second.first?.isHeuristic, true)
        XCTAssertEqual(second.first?.allowTimeoutAutoStart, false)
        XCTAssertEqual(second.first?.extractedTitle?.title, "Созвон с клиентом")
    }

    func testSettingsMigrationPreservesOldJSONAndStoresCustomTargets() throws {
        let legacyJSON = Data("""
        {"automaticRecordingRules":{"zoom":"always"},"unknownIdentityUploadAllowed":true,"uploadMode":"automatic_candidate_upload"}
        """.utf8)
        var settings = try MeetingDetectionCoding.decoder().decode(MeetingDetectionSettings.self, from: legacyJSON)
        XCTAssertEqual(settings.recordingRule(for: "zoom"), .always)
        XCTAssertEqual(settings.unknownTargetRule, .ask)
        XCTAssertFalse(settings.browserAccessibilityEnabled)
        XCTAssertFalse(settings.browserScriptingEnabled)

        settings.rememberCustomTarget(id: "web_corp_example_com", displayName: "corp.example.com", rule: .always)
        XCTAssertEqual(settings.recordingRule(for: "web_corp_example_com"), .always)
        settings.removeCustomTarget(id: "web_corp_example_com")
        XCTAssertEqual(settings.customTargetRules["web_corp_example_com"], nil)
    }

    func testAppleScriptTabLineParserAcceptsValidTabsAndRejectsJunk() {
        let raw = "https://meet.google.com/abc-defg-hij\tTeam Sync\t1\nnot-a-url\tBad\t0\nhttps://talk.kontur.ru/room1\tSprint\t0\n"
        let tabs = MacOSBrowserScriptingProvider.parseTabLines(raw, bundleID: "com.google.Chrome")
        XCTAssertEqual(tabs.count, 2)
        XCTAssertEqual(tabs[0].isActiveTab, true)
        XCTAssertEqual(tabs[1].url?.host, "talk.kontur.ru")
    }

    func testReviewRegressionsIsolationPathSafetyAndCalendarAssistedHeuristic() throws {
        let registry = try loadBaselineRegistry()
        let fusion = MacOSMeetingSignalFusion()

        // 1. Extension events must NOT leak across browsers or into native apps.
        let chromeEvent = BrowserExtensionMeetingEvent(
            browser: "chrome",
            tabId: "1",
            origin: "https://meet.google.com",
            pathClass: "meeting_room",
            pageState: .joinedMeeting,
            sanitizedTitle: "Chrome Only Meeting",
            micActive: true,
            audible: true
        )
        XCTAssertNil(fusion.probeTitle(
            forBundleID: "us.zoom.xos",
            serviceName: "Zoom",
            source: .windowTitle,
            windows: [],
            extensionEvents: [chromeEvent]
        ))
        XCTAssertNil(fusion.probeTitle(
            forBundleID: "org.mozilla.firefox",
            serviceName: "Firefox",
            source: .browserTab,
            windows: [],
            extensionEvents: [chromeEvent]
        ))

        // 2. Origin with path or future timestamp must be rejected/pruned.
        let badOrigin = Data("""
        {"version":1,"browser":"chrome","tabId":"1","origin":"https://meet.google.com/secret-room","pathClass":"meeting_room","pageState":"joined_meeting","micActive":true,"audible":true,"observedAt":"2026-12-21T00:00:00Z"}
        """.utf8)
        XCTAssertNil(MacOSBrowserExtensionBridge.decodeValidatedEvent(from: badOrigin))

        // 3. Google Meet titled "YouTube ads sync" must NOT be suppressed as YouTube playback.
        let meetEval = MeetingHeuristicEvaluator.evaluate(
            bundleID: "com.google.Chrome",
            displayName: "Chrome",
            hasInput: true,
            hasOutput: true,
            activeDurationSeconds: 10,
            calendarOverlap: false,
            browserMatch: MeetingServiceCatalog.matchBrowserURL(URL(string: "https://meet.google.com/abc-defg-hij")!, registry: registry),
            windowTitleMatch: MeetingServiceCatalog.matchWindowTitle("YouTube ads sync - Google Meet - Google Chrome", isBrowser: true, registry: registry),
            registry: registry
        )
        guard case .strongMatch(let meetID, _, _) = meetEval else {
            return XCTFail("Expected strongMatch for Meet call titled YouTube ads sync, got \(meetEval)")
        }
        XCTAssertEqual(meetID, "google_meet_web")

        // 4. calendar_assisted_* must be mediumHeuristic (no silent 8s auto-start, visible in custom rules).
        let calEval = MeetingHeuristicEvaluator.evaluate(
            bundleID: "com.acme.UnknownCall",
            displayName: "UnknownCall",
            hasInput: true,
            hasOutput: true,
            activeDurationSeconds: 10,
            calendarOverlap: true,
            browserMatch: nil,
            windowTitleMatch: nil,
            registry: registry
        )
        guard case .mediumHeuristic = calEval else {
            return XCTFail("Expected mediumHeuristic for calendar_assisted unknown app, got \(calEval)")
        }

        // 5. Ambiguous substrings ("accordion", "gathering requirements") must NOT match VKS services.
        XCTAssertNil(MeetingServiceCatalog.matchWindowTitle("Accordion lessons", isBrowser: true, registry: registry).targetID)
        XCTAssertNil(MeetingServiceCatalog.matchWindowTitle("Gathering requirements", isBrowser: true, registry: registry).targetID)

        // 6. RecordingMetadataResolver must reject /Users/ and secret strings BEFORE normalization.
        let resolver = RecordingMetadataResolver(clock: { Date(timeIntervalSince1970: 1_700_000_000) })
        let unsafe = resolver.resolve(
            startedAt: Date(timeIntervalSince1970: 1_700_000_000),
            stoppedAt: nil,
            directoryId: "d4",
            sessionId: "s4",
            approvedAppName: nil,
            detectedMeetingTitle: "/Users/yan/secret.txt",
            detectedTitleSource: .windowTitle
        )
        XCTAssertEqual(unsafe.titleSource, .generic)
    }

    func testSecondPassReviewAndMicMuteBridgeRegressions() throws {
        let registry = try loadBaselineRegistry()
        let baseNow = ISO8601DateFormatter().date(from: "2026-12-21T10:00:00Z")!

        // 1. joinPage with mic-only must NOT produce strongMatch (no 8s false auto-start).
        let joinEval = MeetingHeuristicEvaluator.evaluate(
            bundleID: "com.google.Chrome",
            displayName: "Chrome",
            hasInput: true,
            hasOutput: false,
            activeDurationSeconds: 10,
            calendarOverlap: false,
            browserMatch: MeetingServiceCatalog.matchBrowserURL(URL(string: "https://web.telegram.org/k/")!, registry: registry),
            windowTitleMatch: nil,
            registry: registry
        )
        if case .strongMatch = joinEval {
            return XCTFail("joinPage with mic-only must not trigger strongMatch")
        }

        // 2. Enterprise root "/" must be landingPage, not joinedMeeting.
        let rootEnterprise = try XCTUnwrap(
            MeetingServiceCatalog.matchBrowserURL(URL(string: "https://jitsi.corp.ru/")!, registry: registry)
        )
        XCTAssertEqual(rootEnterprise.pageState, .landingPage)

        // 3. Window title alone must downgrade to mediumHeuristic (never strongMatch).
        let titleOnly = MeetingHeuristicEvaluator.evaluate(
            bundleID: "com.google.Chrome",
            displayName: "Chrome",
            hasInput: true,
            hasOutput: true,
            activeDurationSeconds: 10,
            calendarOverlap: false,
            browserMatch: nil,
            windowTitleMatch: MeetingServiceCatalog.matchWindowTitle("Q4 Plan - Google Meet - Google Chrome", isBrowser: true, registry: registry),
            registry: registry
        )
        guard case .mediumHeuristic = titleOnly else {
            return XCTFail("Window-title-only match must be mediumHeuristic, got \(titleOnly)")
        }

        // 4. Bridge rejects http://, future observedAt (> 60s), and invalid micMuteState.
        let httpJSON = Data("""
        {"version":1,"browser":"chrome","tabId":"1","origin":"http://meet.google.com","pathClass":"meeting_room","pageState":"joined_meeting","micActive":true,"micMuteState":"unmuted","audible":true,"observedAt":"2026-12-21T10:00:00Z"}
        """.utf8)
        XCTAssertNil(MacOSBrowserExtensionBridge.decodeValidatedEvent(from: httpJSON))

        let badMuteJSON = Data("""
        {"version":1,"browser":"chrome","tabId":"1","origin":"https://meet.google.com","pathClass":"meeting_room","pageState":"joined_meeting","micActive":true,"micMuteState":"broken","audible":true,"observedAt":"2026-12-21T10:00:00Z"}
        """.utf8)
        XCTAssertNil(MacOSBrowserExtensionBridge.decodeValidatedEvent(from: badMuteJSON))

        let bridge = MacOSBrowserExtensionBridge(staleInterval: 30)
        final class TransitionBox: @unchecked Sendable {
            var items: [(String, BrowserMicMuteState, BrowserMicMuteState)] = []
        }
        let transitions = TransitionBox()
        bridge.onMicMuteStateChange = { tabKey, _, newState, oldState in
            transitions.items.append((tabKey, oldState, newState))
        }
        let futureEvent = BrowserExtensionMeetingEvent(
            browser: "chrome", tabId: "99", origin: "https://meet.google.com",
            pathClass: "meeting_room", pageState: .joinedMeeting, micActive: true,
            micMuteState: .unmuted, audible: true, observedAt: baseNow.addingTimeInterval(120)
        )
        XCTAssertFalse(bridge.ingest(event: futureEvent, now: baseNow))

        // 5. Lobby tab must not trigger mute callback; joined transitions & close reset to .unknown.
        let lobby = BrowserExtensionMeetingEvent(
            browser: "brave", tabId: "5", origin: "https://meet.google.com",
            pathClass: "meeting_room", pageState: .waitingRoom, micActive: false,
            micMuteState: .muted, audible: true, observedAt: baseNow
        )
        XCTAssertTrue(bridge.ingest(event: lobby, now: baseNow))
        XCTAssertTrue(transitions.items.isEmpty)

        let unmuted = BrowserExtensionMeetingEvent(
            browser: "brave", tabId: "5", origin: "https://meet.google.com",
            pathClass: "meeting_room", pageState: .joinedMeeting, micActive: true,
            micMuteState: .unmuted, audible: true, observedAt: baseNow
        )
        let muted = BrowserExtensionMeetingEvent(
            browser: "brave", tabId: "5", origin: "https://meet.google.com",
            pathClass: "meeting_room", pageState: .joinedMeeting, micActive: false,
            micMuteState: .muted, audible: true, observedAt: baseNow.addingTimeInterval(1)
        )
        let closed = BrowserExtensionMeetingEvent(
            browser: "brave", tabId: "5", origin: "https://closed.invalid",
            pathClass: "page", pageState: .unknown, micActive: false,
            micMuteState: .unknown, audible: false, observedAt: baseNow.addingTimeInterval(2)
        )
        XCTAssertTrue(bridge.ingest(event: unmuted, now: baseNow))
        XCTAssertTrue(bridge.ingest(event: muted, now: baseNow.addingTimeInterval(1)))
        XCTAssertTrue(bridge.ingest(event: closed, now: baseNow.addingTimeInterval(2)))
        XCTAssertEqual(transitions.items.count, 3)
        XCTAssertEqual(transitions.items[0].2, .unmuted)
        XCTAssertEqual(transitions.items[1].2, .muted)
        XCTAssertEqual(transitions.items[2].2, .unknown)

        // 6. MeetingTargetRegistry rejects ".." in hostDomains.
        let baselineURL = try XCTUnwrap(MeetingDetectionAppModule.bundledTargetRegistryURL)
        var rawObj = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: baselineURL)) as? [String: Any])
        var rawTargets = try XCTUnwrap(rawObj["targets"] as? [[String: Any]])
        rawTargets[0]["hostDomains"] = ["evil..example.com"]
        rawObj["targets"] = rawTargets
        let badData = try JSONSerialization.data(withJSONObject: rawObj)
        let badRegistry = try MeetingDetectionCoding.decoder().decode(MeetingTargetRegistryDocument.self, from: badData)
        XCTAssertThrowsError(
            try MeetingTargetRegistryValidator.validate(badRegistry, now: Date(timeIntervalSince1970: 4_000_000_000))
        )
    }

    func testBrowserDomainTelemetryRollupAndBackwardCompatibleDecode() throws {
        let tempDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("graf-rollup-test-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let store = MeetingDetectionTelemetryRollupStore(directoryURL: tempDir)
        let settings = MeetingDetectionSettings()
        XCTAssertNil(MeetingDetectionTelemetryRollupStore.sanitizedBareDomain("https://meet.corp.ru/secret"))
        XCTAssertNil(MeetingDetectionTelemetryRollupStore.sanitizedBareDomain("meet.corp.ru/room/1"))
        XCTAssertNil(MeetingDetectionTelemetryRollupStore.sanitizedBareDomain("192.168.0.1"))
        XCTAssertEqual(MeetingDetectionTelemetryRollupStore.sanitizedBareDomain("meet.corp.ru"), "meet.corp.ru")

        let doc = try XCTUnwrap(store.recordBrowserDomainObservation(
            rawDomain: "meet.corp.ru",
            candidateScore: 8,
            reasons: [.stableMicDuration, .manualRecordNearby],
            manualRecordNearbyCount: 1,
            userRememberedCount: 1,
            registryVersion: "2026.12.21.1",
            settings: settings
        ))
        let uploadable = try XCTUnwrap(MeetingDetectionTelemetryRollupStore.uploadableCopy(of: doc))
        XCTAssertEqual(uploadable.unknownBrowserDomainRollups.count, 1)
        XCTAssertEqual(uploadable.unknownBrowserDomainRollups.first?.domain, "meet.corp.ru")
        XCTAssertEqual(uploadable.unknownBrowserDomainRollups.first?.userRememberedCount, 1)

        // Legacy JSON without unknownBrowserDomainRollups / userRememberedCount must decode cleanly.
        let legacyJSON = Data("""
        {"schemaVersion":1,"clientVersion":"local-macos","platform":"macos","osVersionMajor":"15","registryVersion":"2026.07.21.1","candidateFilterVersion":"1.0","createdAt":"2026-12-21T00:00:00Z","rollupWindow":{"bucket":"day","startedAt":"2026-12-21T00:00:00Z","endedAt":"2026-12-22T00:00:00Z"},"policy":{"detectionMode":"detect_and_ask","uploadMode":"automatic_candidate_upload","unknownIdentityUploadAllowed":true},"targetRollups":[],"unknownNativeAppRollups":[],"resourceRollup":{"cpuP95PercentBucket":"under_1","memoryOverheadBucketMb":"under_10","parserRestartCount":0,"droppedEventCount":0,"diskBytesWritten":0,"uploadAttemptCount":0}}
        """.utf8)
        let decoded = try MeetingDetectionCoding.decoder().decode(MeetingDetectionTelemetryDocument.self, from: legacyJSON)
        XCTAssertTrue(decoded.unknownBrowserDomainRollups.isEmpty)
    }

    func testCodexReviewRegressionsCanonicalJitsiBrowserExclusionAndFrameHeader() throws {
        let baselineURL = try XCTUnwrap(MeetingDetectionAppModule.bundledTargetRegistryURL)
        let baseline = try MeetingDetectionCoding.decoder().decode(
            MeetingTargetRegistryDocument.self,
            from: Data(contentsOf: baselineURL)
        )

        // 1. Self-hosted Jitsi resolves to canonical target ID "jitsi_web".
        let jitsiURL = try XCTUnwrap(URL(string: "https://jitsi.company.com/room/example"))
        let jitsiMatch = MeetingServiceCatalog.matchBrowserURL(jitsiURL, registry: baseline)
        XCTAssertEqual(jitsiMatch?.targetID, "jitsi_web")

        // 2. Global browser display_name_token domain rule suppresses URL-based candidate
        // even when the window title does not contain the domain.
        var rawObj = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: baselineURL)) as? [String: Any])
        var rules = (rawObj["nonTargetRules"] as? [[String: Any]]) ?? []
        rules.append([
            "platform": "browser",
            "ruleKind": "display_name_token",
            "ruleValue": "excluded.example.com",
            "reasonCode": "global_admin_marked_non_target"
        ])
        rawObj["nonTargetRules"] = rules
        let customRegistry = try MeetingDetectionCoding.decoder().decode(
            MeetingTargetRegistryDocument.self,
            from: JSONSerialization.data(withJSONObject: rawObj)
        )
        let excludedURL = try XCTUnwrap(URL(string: "https://excluded.example.com/room/123"))
        let excludedMatch = try XCTUnwrap(MeetingServiceCatalog.matchBrowserURL(excludedURL, registry: customRegistry))
        let eval = MeetingHeuristicEvaluator.evaluate(
            bundleID: "com.google.chrome",
            displayName: "Google Chrome",
            hasInput: true,
            hasOutput: true,
            activeDurationSeconds: 15,
            calendarOverlap: false,
            browserMatch: excludedMatch,
            windowTitleMatch: nil,
            registry: customRegistry
        )
        XCTAssertEqual(eval, .suppress(reason: "known_non_target"))
    }
}
#endif
