import AppKit
import Foundation
import XCTest
@testable import TwoBrainRecAppCore
import TwoBrainRecShared

@MainActor
final class DesktopNotificationControlTests: XCTestCase {
    func testRetirementCleansPendingAndDeliveredWithoutAffectingPreferences() throws {
        let name = "graf-f277-retire-\(UUID())"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let store = DesktopNotificationPreferencesStore(defaults: defaults)
        store.bindSession("session", context: "owner:workspace")
        var prefs = DesktopNotificationPreferences(); prefs.offsetMinutes = 5; prefs.sound = true
        try store.save(prefs, owner: "owner")
        XCTAssertTrue(store.ownsSession("session", context: "owner:workspace"))
        XCTAssertEqual(store.load(owner: "owner"), prefs)
        var pending = 0, delivered = 0
        DesktopNotificationRetirement.cleanup(removePending: { pending += 1 }, removeDelivered: { delivered += 1 })
        DesktopNotificationRetirement.cleanup(removePending: { pending += 1 }, removeDelivered: { delivered += 1 })
        XCTAssertEqual(pending, 2); XCTAssertEqual(delivered, 2)
    }

    func testMeetingReceiptsHaveFiniteUnextendedExpiryAndPruneExpiredOccurrences() throws {
        let f = try notificationFixture(self, requiresScreen: false)
        let root = "graf.notifications." + DesktopNotificationPreferencesStore.digest("owner")
        let start = f.now.addingTimeInterval(60)
        XCTAssertTrue(f.store.claimMeeting(eventID: "meeting", startsAt: start, endsAt: start.addingTimeInterval(3600),
            owner: "owner", context: "https://one.test|owner:workspace", now: f.now))
        let receipts = try XCTUnwrap(f.defaults.dictionary(forKey: root + ".meetingReceipts") as? [String: Double])
        XCTAssertEqual(Array(receipts.values), [start.addingTimeInterval(120).timeIntervalSince1970])
        XCTAssertFalse(f.store.claimMeeting(eventID: "meeting", startsAt: start, endsAt: start.addingTimeInterval(7200),
            owner: "owner", context: "https://one.test|owner:workspace",
            now: f.now.addingTimeInterval(30)))
        XCTAssertEqual(f.defaults.dictionary(forKey: root + ".meetingReceipts") as? [String: Double], receipts)
        f.now = start.addingTimeInterval(121)
        XCTAssertTrue(f.store.claimMeeting(eventID: "next", startsAt: f.now, endsAt: f.now.addingTimeInterval(30),
            owner: "owner", context: "https://one.test|owner:workspace", now: f.now))
        let remaining = try XCTUnwrap(f.defaults.dictionary(forKey: root + ".meetingReceipts") as? [String: Double])
        XCTAssertEqual(remaining.count, 1)
        XCTAssertEqual(Array(remaining.values), [f.now.addingTimeInterval(120).timeIntervalSince1970])
        XCTAssertTrue(Set(receipts.keys).isDisjoint(with: Set(remaining.keys)))
    }

    func testUntrustedOffsetFailsDecodeAndSaveWithoutReplacingGoodPreferences() throws {
        XCTAssertThrowsError(try JSONDecoder().decode(DesktopNotificationPreferences.self,
            from: Data(#"{"offsetMinutes":15}"#.utf8)))
        let name = "graf-f277-invalid-\(UUID())"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let store = DesktopNotificationPreferencesStore(defaults: defaults)
        let good = DesktopNotificationPreferences()
        try store.save(good, owner: "owner")
        var bad = good; bad.offsetMinutes = 15
        XCTAssertThrowsError(try store.save(bad, owner: "owner"))
        XCTAssertEqual(store.load(owner: "owner"), good)
    }

    // F277 RED: exercise the existing public API before replacing the transport.
    func testF277OldPreferencesDecodeQuietAsFalseWithoutLosingValues() throws {
        let data = Data(#"{"reminders":false,"offsetMinutes":5,"showTitles":true,"sound":true}"#.utf8)
        let value = try JSONDecoder().decode(DesktopNotificationPreferences.self, from: data)
        XCTAssertFalse(value.reminders)
        XCTAssertEqual(value.offsetMinutes, 5)
        XCTAssertTrue(value.showTitles)
        XCTAssertTrue(value.sound)
        let encoded = try JSONEncoder().encode(value)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: encoded) as? [String: Any])
        XCTAssertEqual(object["quiet"] as? Bool, false,
                       "Missing legacy quiet must decode to false and become part of current preferences")
        XCTAssertEqual(object["showShortRecordings"] as? Bool, true,
                       "Missing showShortRecordings must decode to true")
        XCTAssertEqual(object["showSummaryReady"] as? Bool, true,
                       "Missing showSummaryReady must decode to true")
    }

    func testHideShortRecordingsPersistsAndSuppressesOnlyCardsNotHistory() throws {
        let f = try notificationFixture(self, requiresScreen: false)
        let p = f.presenter()
        XCTAssertTrue(p.preferences.showShortRecordings)
        var prefs = p.preferences
        prefs.showShortRecordings = false
        XCTAssertTrue(p.save(prefs))
        XCTAssertFalse(p.presentShortRecording())
        XCTAssertEqual(p.history.map(\.kind), [.shortRecording])
        XCTAssertFalse(f.store.load(owner: "owner").showShortRecordings)
    }

    func testSummaryOutcomeNotifiesOnceOnlyAfterPendingTransition() async throws {
        let f = try notificationFixture(self)
        let p = f.presenter()
        defer { p.dismissAllCards() }
        var alreadyReady = f.item()
        alreadyReady.state = .uploaded
        alreadyReady.serverTruth.processingStatus = "processed"
        alreadyReady.serverTruth.summaryStatus = "available"
        f.bind(alreadyReady)
        await p.updateSnapshot(f.snapshot([alreadyReady]))?.value
        XCTAssertNil(p.card.presentedContent, "Already-finished recording on launch must not spam")

        var pending = f.item()
        pending.sessionId = "session-summary-2"
        pending.id = "item-summary-2"
        pending.state = .uploaded
        pending.serverTruth.processingStatus = "processed"
        pending.serverTruth.summaryStatus = "generating"
        f.bind(pending)
        await p.updateSnapshot(f.snapshot([pending]))?.value
        XCTAssertNil(p.card.presentedContent)

        pending.serverTruth.summaryStatus = "available"
        pending.recordingMetadata = RecordingDisplayMetadata(
            recordingStartedAt: f.now,
            recordingStoppedAt: f.now,
            title: "Продуктовый синк",
            titleStatus: .userConfirmed,
            titleSource: .userConfirmed,
            titleConfidence: .high,
            titleGeneratedAt: f.now,
            safeFileBasename: "sync",
            stableSuffix: "abcd"
        )
        await p.updateSnapshot(f.snapshot([pending]))?.value
        XCTAssertEqual(p.card.presentedContent?.identifier, "graf.card.summary-ready")
        XCTAssertTrue(p.history.contains { $0.kind == .summaryReady })
        // Respect showTitles = false (default).
        XCTAssertEqual(p.card.presentedContent, .summaryReady(title: "Встреча в GRAF", sessionID: "session-summary-2"))

        // Re-observing the same finished recording must not notify again.
        p.dismissAllCards()
        await p.refreshLocal(f.snapshot([pending]))
        XCTAssertNil(p.card.presentedContent)
    }

    func testSummaryOutcomeIgnoresNilStatusClearsOnDeleteAndSurvivesPreemption() async throws {
        let f = try notificationFixture(self)
        let p = f.presenter()
        defer { p.dismissAllCards() }
        var nilStatus = f.item()
        nilStatus.sessionId = "session-nil"
        nilStatus.id = "item-nil"
        nilStatus.state = .uploaded
        nilStatus.serverTruth.processingStatus = "processed"
        nilStatus.serverTruth.summaryStatus = nil
        f.bind(nilStatus)
        await p.updateSnapshot(f.snapshot([nilStatus]))?.value
        nilStatus.serverTruth.summaryStatus = "available"
        await p.updateSnapshot(f.snapshot([nilStatus]))?.value
        XCTAssertNil(p.card.presentedContent, "summaryStatus == nil must not be treated as pending")

        var pending = f.item()
        pending.sessionId = "session-preempt"
        pending.id = "item-preempt"
        pending.state = .uploaded
        pending.serverTruth.processingStatus = "processed"
        pending.serverTruth.summaryStatus = "generating"
        f.bind(pending)
        await p.updateSnapshot(f.snapshot([pending]))?.value
        pending.serverTruth.summaryStatus = "available"
        await p.updateSnapshot(f.snapshot([pending]))?.value
        XCTAssertEqual(p.card.presentedContent?.identifier, "graf.card.summary-ready")

        // Short recording preempts summaryReady, then after dismiss summaryReady re-surfaces.
        XCTAssertTrue(p.presentShortRecording())
        XCTAssertEqual(p.card.presentedContent?.identifier, "graf.card.short-recording")
        p.dismissShortRecording()
        XCTAssertEqual(p.card.presentedContent?.identifier, "graf.card.summary-ready")

        // Server deletion immediately retires the visible summaryReady card.
        pending.serverTruth.deletionState = "requested"
        await p.updateSnapshot(f.snapshot([pending]))?.value
        XCTAssertNotEqual(p.card.presentedContent?.identifier, "graf.card.summary-ready")

        // Removing the deleted item from the snapshot clears everything cleanly.
        await p.updateSnapshot(f.snapshot([]))?.value
        XCTAssertNil(p.card.presentedContent)
    }

    func testHideSummaryReadySuppressesOnlyReadyCardNotHistoryOrFailure() async throws {
        let f = try notificationFixture(self)
        let p = f.presenter()
        defer { p.dismissAllCards() }
        XCTAssertTrue(p.preferences.showSummaryReady)

        // Turning off showSummaryReady hides an already-visible card immediately.
        var active = f.item()
        active.sessionId = "session-summary-hide-live"
        active.id = "item-summary-hide-live"
        active.state = .uploaded
        active.serverTruth.processingStatus = "processed"
        active.serverTruth.summaryStatus = "generating"
        f.bind(active)
        await p.updateSnapshot(f.snapshot([active]))?.value
        active.serverTruth.summaryStatus = "available"
        await p.updateSnapshot(f.snapshot([active]))?.value
        XCTAssertEqual(p.card.presentedContent?.identifier, "graf.card.summary-ready")

        var prefs = p.preferences
        prefs.showSummaryReady = false
        XCTAssertTrue(p.save(prefs))
        XCTAssertNil(p.card.presentedContent)
        XCTAssertFalse(f.store.load(owner: "owner").showSummaryReady)

        // A new ready summary records history without popping a card.
        var suppressed = f.item()
        suppressed.sessionId = "session-summary-suppressed"
        suppressed.id = "item-summary-suppressed"
        suppressed.state = .uploaded
        suppressed.serverTruth.processingStatus = "processed"
        suppressed.serverTruth.summaryStatus = "generating"
        f.bind(suppressed)
        await p.updateSnapshot(f.snapshot([suppressed]))?.value
        let historyCountBefore = p.history.filter { $0.kind == .summaryReady }.count
        suppressed.serverTruth.summaryStatus = "available"
        await p.updateSnapshot(f.snapshot([suppressed]))?.value
        XCTAssertNil(p.card.presentedContent)
        XCTAssertEqual(p.history.filter { $0.kind == .summaryReady }.count, historyCountBefore + 1)

        // Re-enabling does not retroactively pop the already-claimed summary.
        prefs.showSummaryReady = true
        XCTAssertTrue(p.save(prefs))
        await p.refreshLocal(f.snapshot([suppressed]))
        XCTAssertNil(p.card.presentedContent)

        // Summary failure remains visible when only showSummaryReady is disabled.
        prefs.showSummaryReady = false
        XCTAssertTrue(p.save(prefs))
        var failed = f.item()
        failed.sessionId = "session-summary-failed"
        failed.id = "item-summary-failed"
        failed.state = .uploaded
        failed.serverTruth.processingStatus = "processed"
        failed.serverTruth.summaryStatus = "generating"
        f.bind(failed)
        await p.updateSnapshot(f.snapshot([failed]))?.value
        failed.serverTruth.summaryStatus = "failed"
        await p.updateSnapshot(f.snapshot([failed]))?.value
        XCTAssertEqual(p.card.presentedContent?.identifier, "graf.card.problem")
    }

    func testF277QuietPreferenceSurvivesDecodeAndSave() throws {
        let name = "graf-f277-quiet-\(UUID())"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let store = DesktopNotificationPreferencesStore(defaults: defaults)
        let data = Data(#"{"reminders":true,"offsetMinutes":0,"showTitles":false,"sound":false,"quiet":true}"#.utf8)
        let value = try JSONDecoder().decode(DesktopNotificationPreferences.self, from: data)
        try store.save(value, owner: "owner")
        let restored = try JSONEncoder().encode(store.load(owner: "owner"))
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: restored) as? [String: Any])
        XCTAssertEqual(object["quiet"] as? Bool, true)
    }

    func testF277MovedOccurrenceHasNewIdentityAndContextIsIsolated() {
        let start = Date(timeIntervalSince1970: 1_000)
        var event = DesktopCalendarPromptEvent(eventId: "occurrence", startsAt: start,
                                               endsAt: start.addingTimeInterval(3_600))
        let first = DesktopNotificationPresenter.reminderID(event, context: "owner:workspace")
        XCTAssertEqual(first, DesktopNotificationPresenter.reminderID(event, context: "owner:workspace"))
        XCTAssertNotEqual(first, DesktopNotificationPresenter.reminderID(event, context: "other:workspace"))
        event.startsAt = start.addingTimeInterval(60)
        XCTAssertNotEqual(first, DesktopNotificationPresenter.reminderID(event, context: "owner:workspace"),
                          "Occurrence identity contains both event ID and start time")
    }

    func testIncidentRecursOnlyAfterObservedRecovery() throws {
        let name = "graf-incident-recovery-\(UUID())"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let store = DesktopNotificationPreferencesStore(defaults: defaults)
        let now = Date()
        let incident = DesktopLocalNotificationIncident(sessionID: "session", itemIDs: ["item"], expires: now.addingTimeInterval(300), fresh: true)
        store.reconcileIncidents([incident], knownSessions: ["session"], owner: "owner")
        XCTAssertTrue(store.claimLocalIncident(incident, owner: "owner", now: now))
        store.reconcileIncidents([incident], knownSessions: ["session"], owner: "owner")
        XCTAssertFalse(store.claimLocalIncident(incident, owner: "owner", now: now))
        store.reconcileIncidents([], knownSessions: [], owner: "owner")
        XCTAssertFalse(store.claimLocalIncident(incident, owner: "owner", now: now))
        store.reconcileIncidents([], knownSessions: ["session"], owner: "owner")
        XCTAssertTrue(store.claimLocalIncident(incident, owner: "owner", now: now))
    }

    func testEveryFailedRecordingHasFreshIncidentEvenAfterRetention() {
        let now = Date()
        var snapshot = DesktopControlSnapshot()
        snapshot.uploadItems = (0..<8).map { index in
            custodyFixtureQueueItem(id: "failure-\(index)", state: .failed,
                retentionDeadline: now.addingTimeInterval(-1), updatedAt: now)
        }
        let incidents = DesktopLocalNotificationIncident.incidents(in: snapshot, now: now)
        XCTAssertEqual(incidents.count, 8)
        XCTAssertTrue(incidents.allSatisfy { $0.fresh && $0.expires > now })
    }

    func testUnreadyDispatcherRejectsWithoutDeferringStart() {
        let model = DesktopControlModel()
        XCTAssertFalse(model.send(.start))
        var actions: [DesktopControlAction] = []
        model.onAction = { actions.append($0) }
        XCTAssertTrue(actions.isEmpty)
        XCTAssertTrue(model.send(.start))
        XCTAssertEqual(actions, [.start])
    }

    func testSharedControlDispatcherForwardsAllCaptureActions() {
        let model = DesktopControlModel()
        var actions: [DesktopControlAction] = []
        model.onAction = { actions.append($0) }

        for action in [DesktopControlAction.start, .stop, .pause, .resume] {
            model.send(action)
        }

        XCTAssertEqual(actions, [.start, .stop, .pause, .resume])
    }

    func testElapsedContinuesDuringMicrophonePauseAndFreezesOnlyAfterStop() {
        let start = Date(timeIntervalSince1970: 1_000)
        let model = DesktopControlModel()
        var snapshot = DesktopControlSnapshot()
        snapshot.session = CaptureSession(
            id: "timer", mode: .audioRecording, state: .active,
            sourceAppEligibility: .eligible, policySnapshotRef: "policy", triggerEvidence: [:],
            visibleIndicatorState: .active, stopActionAvailable: true,
            bufferSummaryId: nil, startedAt: start, stoppedAt: nil
        )
        model.update(snapshot)
        XCTAssertEqual(model.elapsed(now: start.addingTimeInterval(5)), "0:05")
        snapshot.session?.state = .paused
        model.update(snapshot)
        XCTAssertEqual(model.elapsed(now: start.addingTimeInterval(15)), "0:15")
        XCTAssertEqual(model.elapsed(now: start.addingTimeInterval(25)), "0:25")
        XCTAssertTrue(model.snapshot.active)
        snapshot.session?.state = .active
        model.update(snapshot)
        XCTAssertEqual(model.elapsed(now: start.addingTimeInterval(65)), "1:05")
        snapshot.session?.state = .stopped
        snapshot.session?.stoppedAt = start.addingTimeInterval(70)
        model.update(snapshot)
        XCTAssertEqual(model.elapsed(now: start.addingTimeInterval(90)), "1:10")
        XCTAssertFalse(model.snapshot.active)
    }

    func testPermissionDefaultsAndOwnerIsolation() throws {
        let defaults = try XCTUnwrap(UserDefaults(suiteName: "graf-notification-test-\(UUID())"))
        let store = DesktopNotificationPreferencesStore(defaults: defaults)
        var preferences = store.load(owner: "owner-a")
        XCTAssertFalse(preferences.showTitles)
        XCTAssertFalse(preferences.sound)
        preferences.showTitles = true
        try store.save(preferences, owner: "owner-a")
        XCTAssertTrue(store.load(owner: "owner-a").showTitles)
        XCTAssertFalse(store.load(owner: "owner-b").showTitles)
        XCTAssertThrowsError(try store.save(preferences, owner: ""))
    }

    func testSessionOwnerCannotChangeAfterLoginSwitchOrRestart() throws {
        let name = "graf-notification-owner-\(UUID())"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let store = DesktopNotificationPreferencesStore(defaults: defaults)
        store.bindSession("capture-1", context: "owner-a:workspace-a")
        let restored = DesktopNotificationPreferencesStore(defaults: defaults)
        restored.bindSession("capture-1", context: "owner-b:workspace-b")
        XCTAssertTrue(restored.ownsSession("capture-1", context: "owner-a:workspace-a"))
        XCTAssertFalse(restored.ownsSession("capture-1", context: "owner-b:workspace-b"))
        XCTAssertFalse(restored.ownsSession("capture-1", context: "owner-a:workspace-b"))
        restored.bindSession("offline-capture", context: "")
        restored.bindSession("offline-capture", context: "owner-a:workspace-a")
        XCTAssertFalse(restored.ownsSession("offline-capture", context: "owner-a:workspace-a"))
    }


    func testNotificationClickUsesCurrentPermittedUnexpiredMeetingURL() {
        let now = Date(timeIntervalSince1970: 1000)
        let old = DesktopCalendarPromptEvent(eventId: "event", startsAt: now, endsAt: now.addingTimeInterval(3600), meetingLinkPresent: true, openMeetingURL: URL(string: "https://example.test/old"))
        var current = old
        current.openMeetingURL = URL(string: "https://example.test/current")
        XCTAssertEqual(DesktopNotificationPresenter.currentMeetingURL(for: old, events: [current], now: now), current.openMeetingURL)
        XCTAssertNil(DesktopNotificationPresenter.currentMeetingURL(for: old, events: [], now: now))
        XCTAssertNil(DesktopNotificationPresenter.currentMeetingURL(for: old, events: [current], now: now.addingTimeInterval(3_600)))
        current.joinPromptState = .blockedByPolicy
        XCTAssertNil(DesktopNotificationPresenter.currentMeetingURL(for: old, events: [current], now: now))
        current.joinPromptState = .notDue
        current.openMeetingURL = URL(string: "http://example.test/current")
        XCTAssertNil(DesktopNotificationPresenter.currentMeetingURL(for: old, events: [current], now: now))
    }

    func testFailedSessionKeepsIndicatorUntilStopCleanupFinishes() {
        var snapshot = DesktopControlSnapshot()
        snapshot.session = CaptureSession(id: "stop", mode: .audioRecording, state: .failed,
            sourceAppEligibility: .eligible, policySnapshotRef: "policy", triggerEvidence: [:],
            visibleIndicatorState: .error, stopActionAvailable: false,
            bufferSummaryId: nil, startedAt: Date(), stoppedAt: nil)
        snapshot.stopping = true
        XCTAssertTrue(snapshot.active)
        snapshot.stopping = false
        XCTAssertFalse(snapshot.active)
    }

    func testNotificationWithoutLinkStillResolvesOnlyCurrentPermittedEvent() {
        let now = Date(timeIntervalSince1970: 1000)
        let event = DesktopCalendarPromptEvent(eventId: "no-link", startsAt: now, endsAt: now.addingTimeInterval(3600))
        XCTAssertEqual(DesktopNotificationPresenter.currentMeeting(for: event, events: [event], now: now)?.eventId, event.eventId)
        XCTAssertNil(DesktopNotificationPresenter.currentMeetingURL(for: event, events: [event], now: now))
        XCTAssertNil(DesktopNotificationPresenter.currentMeeting(for: event, events: [], now: now))
        XCTAssertNil(DesktopNotificationPresenter.currentMeeting(for: event, events: [event], now: now.addingTimeInterval(3_600)))
        var moved = event
        moved.startsAt = now.addingTimeInterval(60)
        XCTAssertNil(DesktopNotificationPresenter.currentMeeting(for: event, events: [moved], now: now))
        var blocked = event
        blocked.joinPromptState = .blockedByPolicy
        XCTAssertNil(DesktopNotificationPresenter.currentMeeting(for: event, events: [blocked], now: now))
    }

    func testMeetingServiceDetectionMatchesKnownHTTPSHostsOnly() {
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://meet.google.com/abc-defg-hij")), .googleMeet)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://us02web.zoom.us/j/123456")), .zoom)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://teams.microsoft.com/l/meetup-join/123")), .teams)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://telemost.yandex.ru/j/12345")), .telemost)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://team.ktalk.ru/abc")), .konturTalk)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://t.me/somecall")), .telegram)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://my.mts-link.ru/j/123")), .mtsLink)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://salutejazz.ru/abc")), .saluteJazz)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://example.test/room")), .generic)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "http://meet.google.com/abc")), .generic)
        XCTAssertEqual(DesktopMeetingService.detect(from: URL(string: "https://meet.google.com/abc#frag")), .generic)
        XCTAssertEqual(DesktopMeetingService.detect(from: nil), .generic)
    }



    func testRecordingSuppressesEveryCalendarOccurrence() {
        let now = Date(timeIntervalSince1970: 1000)
        let event = DesktopCalendarPromptEvent(eventId: "other-meeting", startsAt: now, endsAt: now.addingTimeInterval(3600))
        var snapshot = DesktopControlSnapshot()
        snapshot.stopping = true
        XCTAssertFalse(DesktopNotificationPresenter.shouldRemind(event, snapshot: snapshot, now: now), "переход записи не должен предлагать вторую запись")
        snapshot.stopping = false
        XCTAssertTrue(DesktopNotificationPresenter.shouldRemind(event, snapshot: snapshot, now: now))
        XCTAssertFalse(DesktopNotificationPresenter.shouldRemind(event, snapshot: snapshot, now: now.addingTimeInterval(3_600)))
    }



    func testStopAndUploadFailureBecomeOneSessionIncident() {
        let now = Date()
        let item = custodyFixtureQueueItem(id: "stopped", state: .failed,
            retentionDeadline: now.addingTimeInterval(3600), updatedAt: now)
        var snapshot = DesktopControlSnapshot()
        snapshot.uploadItems = [item]
        snapshot.session = CaptureSession(id: item.sessionId, mode: .audioRecording, state: .failed,
            sourceAppEligibility: .eligible, policySnapshotRef: "policy", triggerEvidence: [:],
            visibleIndicatorState: .error, stopActionAvailable: false,
            bufferSummaryId: nil, startedAt: now.addingTimeInterval(-60), stoppedAt: now)
        snapshot.blocker = "Не удалось завершить запись"
        let incidents = DesktopLocalNotificationIncident.incidents(in: snapshot, now: now)
        XCTAssertEqual(incidents.count, 1)
        XCTAssertEqual(incidents.first?.sessionID, item.sessionId)
        XCTAssertEqual(incidents.first?.itemIDs, [item.id])
        XCTAssertEqual(incidents.first?.fresh, true)
        XCTAssertEqual(incidents.first?.hasUploadIssue, true)
        XCTAssertEqual(incidents.first?.hasCaptureBlocker, true)
        XCTAssertEqual(incidents.first?.cardMessage, "Откройте запись в GRAF, чтобы проверить ее состояние и отправку.")

        var blockerOnly = snapshot
        blockerOnly.uploadItems = []
        XCTAssertEqual(
            DesktopLocalNotificationIncident.incidents(in: blockerOnly, now: now).first?.cardMessage,
            "Откройте GRAF, чтобы проверить состояние записи и доступы."
        )

        var uploadOnly = snapshot
        uploadOnly.blocker = nil
        XCTAssertEqual(
            DesktopLocalNotificationIncident.incidents(in: uploadOnly, now: now).first?.cardMessage,
            "Откройте запись в GRAF, чтобы проверить ее сохранность и отправку."
        )
    }




}
