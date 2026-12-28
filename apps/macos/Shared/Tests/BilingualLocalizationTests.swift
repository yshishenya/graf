import AppKit
import Foundation
import WebKit
import XCTest
import TwoBrainRecShared
@testable import TwoBrainRecAppCore

final class BilingualLocalizationTests: XCTestCase {
    private static let cyrillicPattern = try! NSRegularExpression(pattern: "[А-Яа-яЁё]")
    private static let yoPattern = try! NSRegularExpression(pattern: "[Ёё]")
    private static let placeholderPattern = try! NSRegularExpression(
        pattern: "\\{[A-Za-z0-9_]+\\}|%(?:[0-9]+\\$)?(?:ll|l)?[@dufxsg]"
    )

    override func tearDown() {
        GrafL10n.resetInMemoryPreference()
        super.tearDown()
    }

    private func containsCyrillic(_ text: String) -> Bool {
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        return Self.cyrillicPattern.firstMatch(in: text, range: range) != nil
    }

    private func containsYo(_ text: String) -> Bool {
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        return Self.yoPattern.firstMatch(in: text, range: range) != nil
    }

    private func extractPlaceholders(from text: String) -> [String] {
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        return Self.placeholderPattern.matches(in: text, range: range).compactMap { match in
            Range(match.range, in: text).map { String(text[$0]) }
        }.sorted()
    }

    private func assertNoCyrillic(_ text: String, _ context: String, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertFalse(containsCyrillic(text), "Unexpected Cyrillic in English output [\(context)]: \(text)", file: file, line: line)
    }

    // MARK: - 1. Locale Resolution, Mode & Persistence

    func testLocaleAutoResolutionFromPreferredLanguages() {
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: nil, storedMode: .auto, preferredLanguages: ["ru-RU"], isRunningTests: false),
            .ru
        )
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: nil, storedMode: .auto, preferredLanguages: ["ru"], isRunningTests: false),
            .ru
        )
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: nil, storedMode: .auto, preferredLanguages: ["en-US"], isRunningTests: false),
            .en
        )
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: nil, storedMode: .auto, preferredLanguages: ["en-GB", "ru-RU"], isRunningTests: false),
            .en
        )
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: nil, storedMode: .auto, preferredLanguages: ["de-DE"], isRunningTests: false),
            .en
        )
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: nil, storedMode: .auto, preferredLanguages: ["fr-FR", "ru-RU"], isRunningTests: false),
            .en
        )
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: nil, storedMode: .auto, preferredLanguages: [], isRunningTests: false),
            .ru
        )
    }

    func testLocaleManualOverrideAndTestDefaults() {
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: .en, storedMode: .manual, preferredLanguages: ["ru-RU"], isRunningTests: false),
            .en
        )
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: .ru, storedMode: .manual, preferredLanguages: ["en-US"], isRunningTests: false),
            .ru
        )
        // Unit test harness defaults to .ru under .auto so existing Russian test suites remain green.
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: nil, storedMode: .auto, preferredLanguages: ["en-US"], isRunningTests: true),
            .ru
        )
        XCTAssertEqual(
            GrafL10n.resolveEffectiveLocale(storedLocale: .en, storedMode: .manual, preferredLanguages: ["ru-RU"], isRunningTests: true),
            .en
        )
        XCTAssertTrue(GrafL10n.isRunningTests)
        XCTAssertEqual(GrafL10n.currentLocale, .ru)
        GrafL10n.withLocale(.en) {
            XCTAssertEqual(GrafL10n.currentLocale, .en)
        }
        XCTAssertTrue(GrafL10n.isRunningTests)
        XCTAssertEqual(GrafL10n.currentLocale, .ru)
    }

    func testLocaleParsingAndUserDefaultsPersistence() throws {
        XCTAssertEqual(GrafLocale.parse("ru-RU"), .ru)
        XCTAssertEqual(GrafLocale.parse("ru"), .ru)
        XCTAssertEqual(GrafLocale.parse("ru_RU"), .ru)
        XCTAssertEqual(GrafLocale.parse("en-US"), .en)
        XCTAssertEqual(GrafLocale.parse("en-GB"), .en)
        XCTAssertEqual(GrafLocale.parse("EN"), .en)
        XCTAssertNil(GrafLocale.parse("de-DE"))
        XCTAssertNil(GrafLocale.parse(""))

        let suite = "BilingualLocalizationTests-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        XCTAssertNil(GrafL10n.loadPreference(from: defaults))
        GrafL10n.syncServerPreference(locale: .en, mode: .manual, defaults: defaults, persistToDefaults: true)
        XCTAssertEqual(GrafL10n.currentLocale, .en)
        XCTAssertEqual(GrafL10n.currentMode, .manual)
        XCTAssertEqual(
            GrafL10n.loadPreference(from: defaults),
            GrafLocalePreference(locale: .en, mode: .manual)
        )

        GrafL10n.syncServerPreference(locale: .ru, mode: .auto, defaults: defaults, persistToDefaults: true)
        XCTAssertTrue(GrafL10n.isRunningTests)
        XCTAssertEqual(GrafL10n.currentLocale, .ru)
        XCTAssertEqual(GrafL10n.currentMode, .auto)
        XCTAssertEqual(
            GrafL10n.loadPreference(from: defaults),
            GrafLocalePreference(locale: .ru, mode: .auto)
        )
    }

    @MainActor
    func testDesktopLocaleContextSyncsValidMetaAndRejectsMissingOrCrossOrigin() throws {
        let suite = "BilingualLocaleContext-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        let baseURL = try XCTUnwrap(URL(string: "https://graf.example.test"))
        let meetingsURL = try XCTUnwrap(URL(string: "https://graf.example.test/desktop/meetings"))
        let foreignURL = try XCTUnwrap(URL(string: "https://evil.example.test/desktop/meetings"))
        let policy = DesktopCabinetRoutePolicy(baseURL: baseURL)
        let context = DesktopLocaleContext()

        // Missing metadata (e.g. legacy or synthetic HTML) must not mutate preference.
        XCTAssertFalse(context.update(from: ["locale": "", "mode": ""], origin: meetingsURL, routePolicy: policy, defaults: defaults))
        // Cross-origin page must be rejected.
        XCTAssertFalse(context.update(from: ["locale": "en-US", "mode": "manual"], origin: foreignURL, routePolicy: policy, defaults: defaults))
        // Invalid mode must be rejected.
        XCTAssertFalse(context.update(from: ["locale": "en-US", "mode": "forced"], origin: meetingsURL, routePolicy: policy, defaults: defaults))
        XCTAssertTrue(GrafL10n.isRunningTests)
        XCTAssertEqual(GrafL10n.currentLocale, .ru)

        // Valid server meta updates runtime locale & UserDefaults.
        XCTAssertTrue(context.update(from: ["locale": "en-US", "mode": "manual"], origin: meetingsURL, routePolicy: policy, defaults: defaults))
        XCTAssertEqual(GrafL10n.currentLocale, .en)
        XCTAssertEqual(GrafL10n.currentMode, .manual)
        XCTAssertEqual(context.lastSyncedPreference, GrafLocalePreference(locale: .en, mode: .manual))
        XCTAssertEqual(GrafL10n.loadPreference(from: defaults), GrafLocalePreference(locale: .en, mode: .manual))
    }

    // MARK: - 2. Catalog Integrity: Parity, Zero Yo, Zero Cyrillic in EN

    func testCatalogEntriesHavePlaceholderParityZeroYoAndZeroCyrillicInEnglish() {
        let entries = GrafL10n.allEntries
        XCTAssertGreaterThan(entries.count, 250)

        var seenKeys = Set<String>()
        for entry in entries {
            XCTAssertTrue(seenKeys.insert(entry.key).inserted, "Duplicate key: \(entry.key)")
            XCTAssertFalse(entry.ru.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, "Empty RU for \(entry.key)")
            XCTAssertFalse(entry.en.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, "Empty EN for \(entry.key)")
            XCTAssertFalse(containsYo(entry.ru), "Russian entry contains forbidden yo/Yo [\(entry.key)]: \(entry.ru)")
            assertNoCyrillic(entry.en, "catalog.\(entry.key)")
            XCTAssertEqual(
                extractPlaceholders(from: entry.ru),
                extractPlaceholders(from: entry.en),
                "Placeholder mismatch for key \(entry.key): RU='\(entry.ru)' EN='\(entry.en)'"
            )
        }
    }

    // MARK: - 3. Pluralization Rules (RU 3-form Slavic & EN 2-form)

    func testRussianAndEnglishPluralHelpers() {
        let ruRecordings: [(Int, String)] = [
            (0, "0 записей"), (1, "1 запись"), (2, "2 записи"), (4, "4 записи"),
            (5, "5 записей"), (11, "11 записей"), (12, "12 записей"), (14, "14 записей"),
            (21, "21 запись"), (22, "22 записи"), (25, "25 записей"), (101, "101 запись")
        ]
        for (n, expected) in ruRecordings {
            let value = GrafL10n.recordings(n, locale: .ru)
            XCTAssertEqual(value, expected)
            XCTAssertFalse(containsYo(value))
        }

        let enRecordings: [(Int, String)] = [
            (0, "0 recordings"), (1, "1 recording"), (2, "2 recordings"), (5, "5 recordings"), (21, "21 recordings")
        ]
        for (n, expected) in enRecordings {
            let value = GrafL10n.recordings(n, locale: .en)
            XCTAssertEqual(value, expected)
            assertNoCyrillic(value, "recordings(\(n))")
        }

        XCTAssertEqual(GrafL10n.secondsInDuration(1, locale: .ru), "1 секунду")
        XCTAssertEqual(GrafL10n.secondsInDuration(2, locale: .ru), "2 секунды")
        XCTAssertEqual(GrafL10n.secondsInDuration(5, locale: .ru), "5 секунд")
        XCTAssertEqual(GrafL10n.secondsInDuration(11, locale: .ru), "11 секунд")
        XCTAssertEqual(GrafL10n.secondsInDuration(21, locale: .ru), "21 секунду")

        XCTAssertEqual(GrafL10n.secondsInDuration(0, locale: .en), "0 seconds")
        XCTAssertEqual(GrafL10n.secondsInDuration(1, locale: .en), "1 second")
        XCTAssertEqual(GrafL10n.secondsInDuration(8, locale: .en), "8 seconds")

        XCTAssertEqual(GrafL10n.minutes(1, locale: .ru), "1 минута")
        XCTAssertEqual(GrafL10n.minutes(3, locale: .ru), "3 минуты")
        XCTAssertEqual(GrafL10n.minutes(5, locale: .ru), "5 минут")
        XCTAssertEqual(GrafL10n.minutes(1, locale: .en), "1 minute")
        XCTAssertEqual(GrafL10n.minutes(5, locale: .en), "5 minutes")

        XCTAssertEqual(GrafL10n.compactSeconds(8, locale: .ru), "8 с")
        XCTAssertEqual(GrafL10n.compactSeconds(8, locale: .en), "8s")
    }

    // MARK: - 4. Rendered Surfaces Under English Have Zero Cyrillic

    @MainActor
    func testRenderedMenusAndAppShellCopyAreFullyEnglishInEnLocale() {
        GrafL10n.withLocale(.en) {
            let mainMenu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
            func collectTitles(_ menu: NSMenu) -> [String] {
                var result: [String] = [menu.title]
                for item in menu.items {
                    result.append(item.title)
                    if let sub = item.submenu {
                        result.append(contentsOf: collectTitles(sub))
                    }
                }
                return result
            }
            for title in collectTitles(mainMenu) {
                assertNoCyrillic(title, "AppMenuBuilder.mainMenu")
            }

            let dockMenu = AppMenuBuilder.makeDockMenu(
                target: NSObject(),
                state: RecordingMenuState(
                    canStart: false,
                    canStop: true,
                    canToggleMicrophone: true,
                    microphoneAction: .pause,
                    microphoneTitle: RecordingMenuState.muteTitle
                )
            )
            for title in collectTitles(dockMenu) {
                assertNoCyrillic(title, "AppMenuBuilder.dockMenu")
            }

            assertNoCyrillic(DockRecordingIndicator.badge, "DockRecordingIndicator.badge")
            assertNoCyrillic(QuitConfirmationPolicy.title, "QuitConfirmationPolicy.title")
            assertNoCyrillic(QuitConfirmationPolicy.message, "QuitConfirmationPolicy.message")
            assertNoCyrillic(QuitConfirmationPolicy.finishAndQuitTitle, "QuitConfirmationPolicy.finishAndQuitTitle")
            assertNoCyrillic(QuitConfirmationPolicy.keepRecordingTitle, "QuitConfirmationPolicy.keepRecordingTitle")
            for item in WorkspaceZoomMenu.items {
                assertNoCyrillic(item.title, "WorkspaceZoomMenu")
            }
            for dest in HelpDestination.allCases {
                assertNoCyrillic(dest.title, "HelpDestination.\(dest)")
            }
        }
    }

    @MainActor
    func testRenderedCabinetShellCustodyCacheCaptureOnboardingUpdatesAndTimeAreEnglish() throws {
        let sampleDate = Date(timeIntervalSince1970: 1_735_300_800) // 2024-12-27 12:00:00 UTC
        let utc = try XCTUnwrap(TimeZone(secondsFromGMT: 0))

        GrafL10n.withLocale(.en) {
            // DesktopCabinetState + 180-char UX bound in EN
            let cabinetStates: [DesktopCabinetState] = [
                .notConfigured, .loading, .ready, .offline, .timeout,
                .serverUnavailable, .expiredSession, .workspaceReselectionRequired,
                .accessDenied, .notFound, .malformedResponse, .blockedRoute
            ]
            for state in cabinetStates {
                assertNoCyrillic(state.userMessage, "DesktopCabinetState.\(state).userMessage")
                assertNoCyrillic(state.unavailableTitle, "DesktopCabinetState.\(state).unavailableTitle")
                if let recovery = state.recoveryActionTitle {
                    assertNoCyrillic(recovery, "DesktopCabinetState.\(state).recoveryActionTitle")
                }
                XCTAssertLessThanOrEqual(state.userMessage.count, 180, "EN message exceeds 180 chars for \(state): \(state.userMessage)")
                let status = DesktopMeetingShellCabinetStatusPresentation.resolved(cabinetConfigured: true, cabinetState: state)
                assertNoCyrillic(status.tileTitle, "ShellCabinetStatus.\(state).tileTitle")
                assertNoCyrillic(status.tileDetail, "ShellCabinetStatus.\(state).tileDetail")
            }

            // Shell Chrome & Upload Custody
            for label in DesktopMeetingShellChrome.compactRailLabels {
                assertNoCyrillic(label, "ShellChrome.compactRailLabels")
            }
            assertNoCyrillic(DesktopMeetingShellChrome.compactRailStartLabel, "ShellChrome.compactRailStartLabel")
            assertNoCyrillic(DesktopMeetingShellChrome.compactRailStopLabel, "ShellChrome.compactRailStopLabel")
            assertNoCyrillic(DesktopMeetingShellChrome.settingsRailLabel, "ShellChrome.settingsRailLabel")
            assertNoCyrillic(DesktopMeetingShellChrome.appUpdateLabel, "ShellChrome.appUpdateLabel")
            assertNoCyrillic(DesktopMeetingShellChrome.appUpdateAccessibilityLabel, "ShellChrome.appUpdateAccessibilityLabel")
            assertNoCyrillic(DesktopMeetingShellChrome.inspectorToggleLabel(isExpanded: true), "ShellChrome.inspectorToggleLabel(true)")
            assertNoCyrillic(DesktopMeetingShellChrome.inspectorToggleLabel(isExpanded: false), "ShellChrome.inspectorToggleLabel(false)")
            assertNoCyrillic(DesktopMeetingShellChrome.inspectorToggleHint(isExpanded: true), "ShellChrome.inspectorToggleHint(true)")
            assertNoCyrillic(DesktopMeetingShellChrome.inspectorToggleHint(isExpanded: false), "ShellChrome.inspectorToggleHint(false)")

            let copyKeys = [
                "custody.uploading", "custody.saved_will_send", "custody.saving_local",
                "custody.needs_sign_in", "custody.needs_workspace", "custody.needs_admin",
                "custody.cannot_send", "custody.retention_warning", "custody.terminal_undelivered",
                "custody.known_by_server", "custody.unknown_blocked"
            ]
            for key in copyKeys {
                for count in [1, 3] {
                    assertNoCyrillic(DesktopUploadCustodyCopy.title(copyKey: key, count: count), "Custody.title(\(key),\(count))")
                    assertNoCyrillic(DesktopUploadCustodyCopy.detail(copyKey: key, count: count, deadline: sampleDate, timeZone: utc), "Custody.detail(\(key),\(count))")
                }
            }

            // Local Cache Copy & Byte Format
            assertNoCyrillic(LocalCacheByteFormat.string(from: 512 * 1024), "ByteFormat.KB")
            assertNoCyrillic(LocalCacheByteFormat.string(from: 25 * 1024 * 1024), "ByteFormat.MB")
            assertNoCyrillic(LocalCacheByteFormat.string(from: 2 * 1024 * 1024 * 1024), "ByteFormat.GB")
            XCTAssertTrue(LocalCacheByteFormat.string(from: 25 * 1024 * 1024).contains("MB"))
            assertNoCyrillic(LocalCacheCleanupCopy.actionTitle, "LocalCacheCleanupCopy.actionTitle")
            assertNoCyrillic(LocalCacheCleanupCopy.confirmationTitle, "LocalCacheCleanupCopy.confirmationTitle")
            assertNoCyrillic(LocalCacheCleanupCopy.confirmationBody, "LocalCacheCleanupCopy.confirmationBody")
            assertNoCyrillic(LocalCacheCleanupCopy.cacheTitle, "LocalCacheCleanupCopy.cacheTitle")
            XCTAssertEqual(LocalCacheCleanupCopy.cacheTitle, "Local cache")
            for reason in LocalCacheEligibilityReason.allCases {
                assertNoCyrillic(LocalCacheCleanupCopy.reason(reason), "LocalCacheCleanupCopy.reason.\(reason)")
            }

            // SystemAudioStatusLabels, CaptureStatusPresentation, Blockers, LocalRecording, ShortHint
            assertNoCyrillic(SystemAudioStatusLabels.recordButtonTitle, "SystemAudioStatusLabels.recordButtonTitle")
            assertNoCyrillic(SystemAudioStatusLabels.stopButtonTitle, "SystemAudioStatusLabels.stopButtonTitle")
            assertNoCyrillic(SystemAudioStatusLabels.pauseButtonTitle, "SystemAudioStatusLabels.pauseButtonTitle")
            assertNoCyrillic(SystemAudioStatusLabels.resumeButtonTitle, "SystemAudioStatusLabels.resumeButtonTitle")
            assertNoCyrillic(SystemAudioStatusLabels.meetingMuteTruthLimitationCopy, "SystemAudioStatusLabels.muteTruth")
            for kind: CaptureStatusKind in [.idle, .detecting, .starting, .active, .paused, .degraded, .stopping, .stopped, .failed] {
                assertNoCyrillic(CaptureStatusPresentation.title(for: kind), "CaptureStatusPresentation.\(kind)")
            }
            for kind: RecordingBlockerPresentation.Kind in [.permission, .storage, .capture, .policy, .indicator, .source, .alreadyRecording, .unknown] {
                assertNoCyrillic(RecordingBlockerPresentation(kind: kind, message: "Test").title, "Blocker.\(kind)")
            }
            for status: LocalRecordingSessionStatus in [.active, .saved, .degraded, .blocked, .failed] {
                let p = LocalRecordingPresentation.from(status, partialContinuity: true)
                assertNoCyrillic(p.title, "LocalRecordingPresentation.\(status).title")
                if let detail = p.detail { assertNoCyrillic(detail, "LocalRecordingPresentation.\(status).detail") }
            }
            assertNoCyrillic(ShortRecordingHint.text, "ShortRecordingHint.text")
            assertNoCyrillic(ShortRecordingHint.compactText, "ShortRecordingHint.compactText")
            assertNoCyrillic(RecordingMicrophoneDisconnectPolicy.recoveryAction, "MicDisconnectPolicy")

            // Onboarding & Permission Gate
            assertNoCyrillic(DesktopPermissionOnboardingView.title, "Onboarding.title")
            assertNoCyrillic(DesktopPermissionOnboardingView.subtitle, "Onboarding.subtitle")
            assertNoCyrillic(DesktopPermissionOnboardingView.systemAudioStepDetail, "Onboarding.systemAudioStepDetail")
            assertNoCyrillic(DesktopPermissionOnboardingView.startStepTitle, "Onboarding.startStepTitle")
            assertNoCyrillic(DesktopPermissionOnboardingView.systemAudioStepDetail(for: "GRAF"), "Onboarding.systemAudioForApp")
            let gate = SystemAudioPermissionGate()
            for (mic, sys): (CapturePermissionState, CapturePermissionState) in [
                (.denied, .denied), (.denied, .granted), (.granted, .denied), (.stale, .granted)
            ] {
                let result = gate.evaluate(microphone: mic, systemAudio: sys)
                if let p = result.presentation {
                    assertNoCyrillic(p.title, "PermissionGate(\(mic),\(sys)).title")
                    assertNoCyrillic(p.message, "PermissionGate(\(mic),\(sys)).message")
                }
            }

            // Meeting Detection & Local Settings
            for status: MeetingDetectionStatus in [
                .notStarted, .configured, .configuredForApp("Zoom"), .blocked,
                .detecting("Zoom"), .meetingFound("Zoom"), .candidate, .unavailable, .notSaved, .failed
            ] {
                assertNoCyrillic(status.label, "MeetingDetectionStatus.label")
                if let summary = status.summary { assertNoCyrillic(summary, "MeetingDetectionStatus.summary") }
            }
            for rule in AutomaticRecordingRule.allCases {
                assertNoCyrillic(rule.displayName, "AutomaticRecordingRule.\(rule)")
                assertNoCyrillic(MeetingDetectionSettingsView.ruleExplanation(for: rule) ?? "", "RuleExplanation.\(rule)")
            }
            for section in LocalSettingsSection.allCases {
                assertNoCyrillic(section.title, "LocalSettingsSection.\(section).title")
                assertNoCyrillic(section.unavailableMessage, "LocalSettingsSection.\(section).unavailable")
            }

            // Updates
            assertNoCyrillic(AppUpdatePresentation.unavailable.message ?? "", "AppUpdate.unavailable")
            let available = AppUpdatePolicy.available(version: "2026.12.27.1", userInitiated: false, protectedWork: .idle)
            assertNoCyrillic(available.menuItemTitle, "AppUpdate.menuItemTitle")
            assertNoCyrillic(available.bannerTitle, "AppUpdate.bannerTitle")
            assertNoCyrillic(available.bannerActionTitle, "AppUpdate.bannerActionTitle")
            assertNoCyrillic(available.message ?? "", "AppUpdate.message")

            // Notifications & Cards
            for kind: DesktopNotificationHistoryKind in [.problem, .shortRecording, .summaryReady] {
                assertNoCyrillic(kind.message, "NotificationHistoryKind.\(kind)")
            }
            for service: DesktopMeetingService in [.googleMeet, .zoom, .teams, .telemost, .konturTalk, .telegram, .mtsLink, .saluteJazz] {
                assertNoCyrillic(service.displayName ?? "", "MeetingService.\(service)")
            }
            let cards: [DesktopNotificationCardContent] = [
                .meeting(title: "Team Sync", startText: "Live now · 12:00 PM", hasJoinLink: true, joinState: .idle, service: .telemost, isLiveNow: true),
                .meeting(title: "Team Sync", startText: "Live now · 12:00 PM", hasJoinLink: true, joinState: .opening, service: .telemost, isLiveNow: false),
                .meeting(title: "Team Sync", startText: "Live now · 12:00 PM", hasJoinLink: true, joinState: .failed, service: .telemost, isLiveNow: false),
                .recordingPrompt(displayName: "Zoom", remainingSeconds: 8, rememberChoice: false),
                .summaryReady(title: "Team Sync", sessionID: "s1"),
                .shortRecording
            ]
            for card in cards {
                assertNoCyrillic(card.accessibilitySummary, "Card.\(card.identifier)")
                for action in card.actions {
                    assertNoCyrillic(action.title, "Card.\(card.identifier).action")
                }
                if let cb = card.checkboxTitle { assertNoCyrillic(cb, "Card.\(card.identifier).checkbox") }
                if let help = card.checkboxHelp { assertNoCyrillic(help, "Card.\(card.identifier).checkboxHelp") }
            }

            // UserTime
            assertNoCyrillic(UserTime.format(sampleDate, showZone: true, timeZone: utc), "UserTime.format")
            assertNoCyrillic(UserTime.format(sampleDate, showZone: false, timeZone: utc), "UserTime.formatNoZone")
            assertNoCyrillic(UserTime.formatDuration(3725), "UserTime.formatDuration.hr")
            assertNoCyrillic(UserTime.formatDuration(125), "UserTime.formatDuration.min")
            assertNoCyrillic(UserTime.formatDuration(45), "UserTime.formatDuration.sec")
            let generatedMeta = RecordingDisplayMetadata(
                recordingStartedAt: sampleDate,
                recordingStoppedAt: nil,
                title: "Meeting - 2024-12-27 12:00",
                titleStatus: .generated,
                titleSource: .generic,
                titleConfidence: .high,
                titleGeneratedAt: sampleDate,
                safeFileBasename: "recording",
                stableSuffix: "123456"
            )
            assertNoCyrillic(generatedMeta.generatedDisplayTitlePrefix ?? "", "RecordingDisplayMetadata.generatedDisplayTitlePrefix")
            assertNoCyrillic(generatedMeta.displayTitle(timeZone: utc), "RecordingDisplayMetadata.displayTitle")
            XCTAssertTrue(generatedMeta.displayTitle(timeZone: utc).hasPrefix("Recording "))
            XCTAssertEqual(UserTime.formatDuration(3725), "1 hr 2 min")
            XCTAssertEqual(UserTime.formatDuration(45), "45 s")
        }
    }

    // MARK: - 5. Semantic Hazard Fixes Verified in RU and EN

    @MainActor
    func testAppMenuBuilderIdentifiesWindowAndHelpMenusSemanticallyInBothLocales() throws {
        for (locale, expectedWindowTitle, expectedHelpTitle) in [
            (GrafLocale.ru, "Окно", "Справка"),
            (GrafLocale.en, "Window", "Help")
        ] {
            try GrafL10n.withLocale(locale) {
                let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
                let windowItem = try XCTUnwrap(menu.items.first { $0.identifier == AppMenuBuilder.windowMenuIdentifier })
                let helpItem = try XCTUnwrap(menu.items.first { $0.identifier == AppMenuBuilder.helpMenuIdentifier })
                XCTAssertEqual(windowItem.submenu?.title, expectedWindowTitle)
                XCTAssertEqual(helpItem.submenu?.title, expectedHelpTitle)
            }
        }
    }

    func testCalendarReminderPendingJoinUsesSemanticFlagNotLocalizedStringComparison() throws {
        let baseEvent = DesktopCalendarPromptEvent(
            eventId: "evt-1",
            startsAt: Date(timeIntervalSince1970: 1_735_300_800),
            endsAt: Date(timeIntervalSince1970: 1_735_304_400),
            title: "Sync",
            titleState: .available,
            meetingLinkPresent: true,
            openMeetingURL: URL(string: "https://meet.google.com/abc-defg-hij")
        )

        for locale in [GrafLocale.ru, .en] {
            GrafL10n.withLocale(locale) {
                let prompt = DesktopCalendarReminderService.joinPrompt(for: baseEvent)
                XCTAssertFalse(prompt.isJoinPending)
                let pending = DesktopCalendarReminderService.pendingJoinPrompt(prompt)
                XCTAssertTrue(pending.isJoinPending)
                if locale == .en {
                    assertNoCyrillic(pending.message, "pending.message")
                    assertNoCyrillic(pending.primaryActionTitle, "pending.primaryActionTitle")
                    assertNoCyrillic(pending.accessibilityLabel, "pending.accessibilityLabel")
                }
            }
        }

        // Verify ContentView does not compare localized string "Открываем…" anymore.
        let contentViewSource = try Self.readRepositoryFile("apps/macos/RecApp/Sources/AppShell/ContentView.swift")
        XCTAssertFalse(contentViewSource.contains(#"primaryActionTitle == "Открываем…""#))
        XCTAssertTrue(contentViewSource.contains("isJoinPending == true"))
    }

    @MainActor
    func testNotificationCardInProgressAndCountdownMeasurementAreLocaleIndependent() throws {
        let start = Date(timeIntervalSince1970: 1_735_300_800)
        let event = DesktopCalendarPromptEvent(
            eventId: "evt-live",
            startsAt: start,
            endsAt: start.addingTimeInterval(3600),
            title: "Standup",
            titleState: .available,
            meetingLinkPresent: true,
            openMeetingURL: URL(string: "https://meet.google.com/abc-defg-hij")
        )
        let utc = try XCTUnwrap(TimeZone(secondsFromGMT: 0))
        let prefs = DesktopNotificationPreferences()

        for locale in [GrafLocale.ru, .en] {
            GrafL10n.withLocale(locale) {
                let liveCard = DesktopNotificationPresenter.meetingCardContent(
                    event: event, preferences: prefs, timeZone: utc, now: start.addingTimeInterval(15)
                )
                let upcomingCard = DesktopNotificationPresenter.meetingCardContent(
                    event: event, preferences: prefs, timeZone: utc, now: start.addingTimeInterval(-120)
                )
                XCTAssertTrue(liveCard.isMeetingInProgress, "Live meeting must be detected semantically in \(locale)")
                XCTAssertFalse(upcomingCard.isMeetingInProgress, "Upcoming meeting must not be marked live in \(locale)")

                let pillText = DesktopNotificationCardView.countdownPillText(seconds: 8, held: true)
                XCTAssertEqual(pillText, locale == .en ? "⏸ 8s" : "⏸ 8 с")
                let font = DesktopNotificationCardView.countdownPillFont(scale: 1.0)
                let measuredTextWidth = ceil((pillText as NSString).size(withAttributes: [.font: font]).width)
                let reservedWidth = DesktopNotificationCardView.countdownPillReservedWidth(scale: 1.0)
                XCTAssertGreaterThanOrEqual(reservedWidth, measuredTextWidth + 24)
            }
        }
    }

    // MARK: - 6. HTTP Locale Headers & Exact Bridge URLs

    func testCabinetConfigurationAndUploadClientEmitLocaleHeadersAndKeepExactBridgePaths() async throws {
        let origin = try XCTUnwrap(URL(string: "https://graf.example.test"))
        let config = DesktopCabinetConfiguration(baseURL: origin)
        let recordingSettingsURL = try XCTUnwrap(URL(string: "https://graf.example.test/desktop/settings/recording"))
        let notifSettingsURL = try XCTUnwrap(URL(string: "https://graf.example.test/desktop/settings/notifications"))
        let foreignURL = try XCTUnwrap(URL(string: "https://external.example.org/docs"))

        let expectedSystemLocale = GrafLocale.resolveFromPreferredLanguages(Locale.preferredLanguages).bcp47
        for locale in [GrafLocale.ru, .en] {
            GrafL10n.withLocale(locale) {
                let recReq = config.urlRequest(for: recordingSettingsURL)
                XCTAssertEqual(recReq.url?.absoluteString, "https://graf.example.test/desktop/settings/recording")
                XCTAssertNil(recReq.url?.query)
                // WebView requests advertise the real macOS OS locale so switching back to Auto
                // never echoes stale manual state; manual mode is server-authoritative via user.locale.
                XCTAssertEqual(recReq.value(forHTTPHeaderField: "X-GRAF-Locale"), expectedSystemLocale)
                XCTAssertEqual(recReq.value(forHTTPHeaderField: "Accept-Language"), expectedSystemLocale)

                let notifReq = config.urlRequest(for: notifSettingsURL)
                XCTAssertEqual(notifReq.url?.absoluteString, "https://graf.example.test/desktop/settings/notifications")
                XCTAssertNil(notifReq.url?.query)
                XCTAssertEqual(notifReq.value(forHTTPHeaderField: "X-GRAF-Locale"), expectedSystemLocale)

                // Never leak GRAF headers to cross-origin requests.
                let externalReq = config.urlRequest(for: foreignURL)
                XCTAssertNil(externalReq.value(forHTTPHeaderField: "X-GRAF-Locale"))
                XCTAssertNil(externalReq.value(forHTTPHeaderField: "Accept-Language"))
            }
        }

        // Verify /locale POST target is admitted on same-origin for auth language toggles.
        let routePolicy = DesktopCabinetRoutePolicy(baseURL: origin)
        let localeDecision = routePolicy.decision(for: try XCTUnwrap(URL(string: "https://graf.example.test/locale")))
        XCTAssertEqual(localeDecision.decision, .allow)
        XCTAssertEqual(localeDecision.route.kind, .authLogin)

        // Verify DesktopUploadClient sends X-GRAF-Locale & Accept-Language on API requests.
        let lock = NSLock()
        nonisolated(unsafe) var capturedRequests: [URLRequest] = []
        let client = DesktopUploadClient(
            baseURL: origin,
            headers: [:],
            partSizeBytes: DesktopUploadClient.defaultPartSizeBytes,
            authSessionTokenProvider: { _ in nil },
            requestExecutor: { request in
                lock.withLock { capturedRequests.append(request) }
                let body = #"{"user_id":"00000000-0000-0000-0000-000000000001","workspace_id":"00000000-0000-0000-0000-000000000002"}"#.data(using: .utf8)!
                let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
                return (body, response)
            }
        )
        try await GrafL10n.withLocale(.en) {
            _ = try await client.notificationContext()
        }
        try await GrafL10n.withLocale(.ru) {
            _ = try await client.notificationContext()
        }
        let requests = lock.withLock { capturedRequests }
        XCTAssertEqual(requests.count, 2)
        XCTAssertEqual(requests[0].value(forHTTPHeaderField: "X-GRAF-Locale"), "en-US")
        XCTAssertEqual(requests[0].value(forHTTPHeaderField: "Accept-Language"), "en-US")
        XCTAssertEqual(requests[1].value(forHTTPHeaderField: "X-GRAF-Locale"), "ru-RU")
        XCTAssertEqual(requests[1].value(forHTTPHeaderField: "Accept-Language"), "ru-RU")
    }

    // MARK: - 7. Bilingual Domain Heuristics Preserved Untouched

    func testBilingualDomainHeuristicsMatchBothRussianAndEnglishRegardlessOfLocale() throws {
        let muteTruth = MeetingMuteTruthService()
        for locale in [GrafLocale.ru, .en] {
            GrafL10n.withLocale(locale) {
                XCTAssertEqual(muteTruth.capability(for: "Яндекс Телемост"), .yandexTelemost)
                XCTAssertEqual(muteTruth.capability(for: "Yandex Telemost"), .yandexTelemost)
            }
        }
        let filterSource = try Self.readRepositoryFile("apps/macos/Shared/Sources/MeetingDetection/MeetingDetectionCandidateFilter.swift")
        XCTAssertTrue(filterSource.contains("\"звон\""))
        XCTAssertTrue(filterSource.contains("\"сферум\""))
        let micSource = try Self.readRepositoryFile("apps/macos/RecApp/Sources/Capture/MicrophoneCaptureService.swift")
        XCTAssertTrue(micSource.contains("\"внешн\""))
        XCTAssertTrue(micSource.contains("\"внешний микрофон\""))
    }

    // MARK: - 8. Packaging Scripts Keep Raw Info.plist Intact & Generate Bilingual InfoPlist.strings

    func testPackagingScriptsPreserveRawInfoPlistAndGenerateLocalizedInfoPlistStrings() throws {
        let scripts: [(path: String, appName: String)] = [
            ("apps/macos/Scripts/build-dev-app.sh", "GRAF Dev"),
            ("apps/macos/Installer/Scripts/build-local-installer.sh", "GRAF")
        ]
        for (path, appName) in scripts {
            let source = try Self.readRepositoryFile(path)
            // Raw Info.plist usage descriptions must stay untouched for validate-app-updates.sh continuity.
            XCTAssertTrue(source.contains("<string>\(appName) использует доступ к микрофону, чтобы проверить и записать звук встречи.</string>"), path)
            XCTAssertTrue(source.contains("<string>\(appName) использует доступ к записи экрана и системного звука, чтобы сохранить входящий звук встречи локально.</string>"), path)
            // Localized InfoPlist.strings generated for both ru and en.
            XCTAssertTrue(source.contains(#""NSMicrophoneUsageDescription" = "\#(appName) uses microphone access to check and record meeting audio.";"#), path)
            XCTAssertTrue(source.contains(#""NSAudioCaptureUsageDescription" = "\#(appName) uses system audio access to save incoming meeting audio locally.";"#), path)
            XCTAssertTrue(source.contains(#""NSScreenCaptureUsageDescription" = "\#(appName) uses Screen & System Audio Recording access to save incoming meeting audio locally.";"#), path)
            XCTAssertTrue(source.contains(#""NSMicrophoneUsageDescription" = "\#(appName) использует доступ к микрофону, чтобы проверить и записать звук встречи.";"#), path)
        }

        let prepare = try Self.readRepositoryFile("apps/macos/Installer/Scripts/prepare-app-update.sh")
        XCTAssertTrue(prepare.contains("GRAF_UPDATE_RELEASE_NOTES_EN"))
        XCTAssertTrue(prepare.contains("GRAF-$VERSION.en.md"))

        let validate = try Self.readRepositoryFile("apps/macos/Scripts/validate-app-updates.sh")
        XCTAssertTrue(validate.contains("not(@*[local-name()='lang']) or @*[local-name()='lang']='ru'"))
    }

    // MARK: - 9. Real WebKit Bridge Scripts Execute Cleanly in Both Locales

    @MainActor
    func testCalendarJoinAndLocalRecordingBridgeScriptsParseAndResolveLocaleInWebKit() async throws {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let world = EmbeddedCabinetCalendarJoinBridge.contentWorld
        config.userContentController.addUserScript(WKUserScript(
            source: EmbeddedCabinetCalendarJoinBridge.documentScript,
            injectionTime: .atDocumentEnd,
            forMainFrameOnly: true,
            in: world
        ))
        config.userContentController.addUserScript(WKUserScript(
            source: EmbeddedCabinetLocalRecordingBridge.documentScript,
            injectionTime: .atDocumentEnd,
            forMainFrameOnly: true,
            in: .page
        ))
        let web = WKWebView(frame: .zero, configuration: config)
        let html = """
        <!doctype html>
        <html lang="en" data-locale="en-US">
        <head>
          <meta name="graf-locale" content="en-US">
          <meta name="graf-locale-mode" content="manual">
        </head>
        <body><a href="#" data-calendar-join="00000000-0000-0000-0000-000000000001">Join</a></body>
        </html>
        """
        web.loadHTMLString(html, baseURL: URL(string: "https://graf.example.test/desktop/meetings"))

        var bridgeType: String?
        for _ in 0..<100 {
            bridgeType = try? await withCheckedThrowingContinuation { continuation in
                web.evaluateJavaScript("typeof window.GRAFCalendarJoin", in: nil, in: world) { result in
                    switch result {
                    case .success(let value): continuation.resume(returning: value as? String)
                    case .failure(let error): continuation.resume(throwing: error)
                    }
                }
            }
            if bridgeType == "object" { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertEqual(bridgeType, "object", "Calendar join bridge script must load cleanly with escaped English strings")

        let localBridgeVersion = try await web.evaluateJavaScript("window.GRAFRecordingDeletionBridgeVersion") as? Int
        XCTAssertEqual(localBridgeVersion, 2)

        let meta = try await web.evaluateJavaScript(DesktopLocaleContext.documentScript) as? [String: String]
        XCTAssertEqual(meta?["locale"], "en-US")
        XCTAssertEqual(meta?["mode"], "manual")
    }

    // MARK: - 10. Newly Merged Surfaces (Onboarding v2.1, Companion, Hotkeys, Failure Codes, Browser Bridge, Agents)

    @MainActor
    func testMergedOnboardingCompanionHotkeysAgentsAndFailureDetailsAreFullyEnglishInEnLocale() async throws {
        try await GrafL10n.withLocale(.en) {
            // Onboarding v2.1 presets
            for preset in DesktopOnboardingAutoRecordPreset.allCases {
                assertNoCyrillic(preset.title, "OnboardingPreset.\(preset).title")
                assertNoCyrillic(preset.detail, "OnboardingPreset.\(preset).detail")
                if let badge = preset.badge {
                    assertNoCyrillic(badge, "OnboardingPreset.\(preset).badge")
                }
            }

            // Companion panel helper copy & layout fit in English
            for appName in ["GRAF", "GRAF Dev"] {
                let snapshots: [PermissionCompanionSnapshot] = [
                    PermissionCompanionSnapshot(step: .microphone, state: .denied, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                    PermissionCompanionSnapshot(step: .microphone, state: .unknown, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                    PermissionCompanionSnapshot(step: .microphone, state: .granted, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                    PermissionCompanionSnapshot(step: .systemAudio, state: .denied, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                    PermissionCompanionSnapshot(step: .systemAudio, state: .denied, applicationName: appName, restartAvailable: true, inApplicationsFolder: false),
                    PermissionCompanionSnapshot(step: .systemAudio, state: .stale, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                    PermissionCompanionSnapshot(step: .systemAudio, state: .granted, applicationName: appName, restartAvailable: true, inApplicationsFolder: true),
                ]
                for snap in snapshots {
                    assertNoCyrillic(DesktopPermissionCompanionController.helperText(for: snap), "Companion.helperText")
                    let measured = DesktopPermissionCompanionController.measuredCardHeight(for: snap)
                    let allocated = DesktopPermissionCompanionController.panelHeight(for: snap)
                    XCTAssertGreaterThanOrEqual(
                        allocated,
                        measured,
                        "EN companion panelHeight (\(allocated)) smaller than fittingSize.height (\(measured)) for \(appName) step=\(snap.step) state=\(snap.state)"
                    )
                }
            }

            // Capture failure codes (including new master codes)
            for code in [
                "source_overflow", "stop_drain_limit_exceeded", "canonical_artifact_unavailable",
                "render_reference_missing", "missing_required_source", "route_generation_changed",
                "gap_exceeds_bound", "microphone_disconnected_continued_system_audio",
                "microphone_gap_bridged_degraded", "aec_capture_failed", "aec_output_invalid",
                "source_stopped", "unknown_code"
            ] {
                assertNoCyrillic(
                    SystemAudioStatusLabels.captureFailureDetail(failureCode: code, hasPlayableFragment: true),
                    "captureFailureDetail(\(code))"
                )
            }

            // Global hotkey validation & idle status
            for err: GlobalHotkeyValidationError in [.unsupportedKey, .missingModifier, .optionOnlyBreaksTyping, .reservedSystemShortcut] {
                assertNoCyrillic(err.userMessage, "GlobalHotkeyValidationError.\(err)")
            }
            assertNoCyrillic(GlobalHotkeyCoordinator.shared.inspectStatus().message, "GlobalHotkeyCoordinator.inspectStatus")

            // Route policy onboarding & demo routes
            let origin = try XCTUnwrap(URL(string: "https://graf.example.test"))
            let policy = DesktopCabinetRoutePolicy(baseURL: origin)
            for path in ["desktop/onboarding/state", "desktop/meetings/demo", "locale"] {
                let d = policy.decision(for: origin.appendingPathComponent(path))
                XCTAssertEqual(d.decision, .allow)
                assertNoCyrillic(d.userMessage, "RoutePolicy.\(path)")
            }

            // Browser extension bridge status
            for kind in BrowserKind.allCases {
                assertNoCyrillic(kind.displayName, "BrowserKind.\(kind)")
            }
            let bridgeStatuses: [BrowserExtensionBridgeStatus] = [
                .init(detectedBrowsers: [], registeredBrowsers: [], externalExtensionPromptBrowsers: [], waitingForStoreIDs: false, helperPath: "/helper", appVersion: "1", error: nil),
                .init(detectedBrowsers: [.chrome], registeredBrowsers: [], externalExtensionPromptBrowsers: [], waitingForStoreIDs: true, helperPath: "/helper", appVersion: "1", error: nil),
                .init(detectedBrowsers: [.chrome, .firefox], registeredBrowsers: [.firefox], externalExtensionPromptBrowsers: [], waitingForStoreIDs: false, helperPath: "/helper", appVersion: "1", error: nil),
            ]
            for status in bridgeStatuses {
                assertNoCyrillic(status.summaryText, "BrowserExtensionBridgeStatus.summaryText")
            }

            // Agent connectors bridge localized messages
            let agentEnv = AgentConnectorEnvironment(
                homeDirectory: URL(fileURLWithPath: "/tmp/nonexistent-graf-test-home"),
                isExecutable: { _ in false },
                fileExists: { _ in false },
                directoryEntries: { _ in [] },
                isAppInstalled: { _, _ in false },
                openURL: { _ in true },
                activateApp: {}
            )
            let bridge = EmbeddedCabinetAgentConnectorsBridge(routePolicy: policy, environment: agentEnv)
            for req in [
                EmbeddedCabinetAgentConnectorsBridge.Request(version: 1, nonce: "n", action: "cancel", provider: nil),
                EmbeddedCabinetAgentConnectorsBridge.Request(version: 1, nonce: "n", action: "connect", provider: "claude_web"),
                EmbeddedCabinetAgentConnectorsBridge.Request(version: 1, nonce: "n", action: "connect", provider: "claude_code"),
                EmbeddedCabinetAgentConnectorsBridge.Request(version: 1, nonce: "n", action: "disconnect_local", provider: "claude_web"),
            ] {
                let reply = await bridge.handle(req)
                let msg = try XCTUnwrap(reply["message"] as? String)
                assertNoCyrillic(msg, "AgentBridge.\(req.action).\(req.provider ?? "")")
            }
        }
    }

    // MARK: - Helpers

    private static func readRepositoryFile(_ relativePath: String) throws -> String {
        try String(contentsOf: repositoryRoot().appendingPathComponent(relativePath), encoding: .utf8)
    }

    private static func repositoryRoot() throws -> URL {
        var candidate = URL(fileURLWithPath: #filePath)
        while candidate.path != "/" {
            if FileManager.default.fileExists(atPath: candidate.appendingPathComponent("apps/macos/Package.swift").path) {
                return candidate
            }
            candidate.deleteLastPathComponent()
        }
        throw NSError(domain: "BilingualLocalizationTests", code: 1, userInfo: [NSLocalizedDescriptionKey: "Repository root not found"])
    }
}
