import Foundation
import TwoBrainRecShared

public struct DesktopCalendarReminderService: Sendable {
    public private(set) var dismissedPromptIDs: Set<String>

    public init(dismissedPromptIDs: Set<String> = []) {
        self.dismissedPromptIDs = dismissedPromptIDs
    }

    public static func pendingJoinPrompt(_ prompt: DesktopCalendarPrompt) -> DesktopCalendarPrompt {
        guard prompt.kind == .join else { return prompt }
        var pending = prompt
        pending.isJoinPending = true
        pending.message = GrafL10n.tr("calendar.openingMeeting")
        pending.primaryActionTitle = GrafL10n.tr("calendar.openingAction")
        pending.accessibilityLabel = GrafL10n.tr("calendar.openingA11y")
        return pending
    }

    /// A short retry window survives transport failures, never a changed session or definitive response.
    public static func shouldRetainFailedJoin(
        prompt: DesktopCalendarPrompt?, failedPromptID: String?, failedAt: Date?,
        isCurrentSession: Bool, error: Error, now: Date = Date()
    ) -> Bool {
        guard isCurrentSession, let prompt, prompt.kind == .join, prompt.id == failedPromptID,
              let failedAt, (0...300).contains(now.timeIntervalSince(failedAt)) else { return false }
        if let network = error as? URLError {
            return [.notConnectedToInternet, .timedOut, .networkConnectionLost, .cannotConnectToHost, .cannotFindHost].contains(network.code)
        }
        if case DesktopUploadClientError.httpStatus(let status, _) = error {
            return status == 408 || status == 429 || (500...599).contains(status)
        }
        return false
    }

    public mutating func dismiss(_ prompt: DesktopCalendarPrompt) {
        dismissedPromptIDs.insert(prompt.id)
    }

    public func activePrompt(
        from events: [DesktopCalendarPromptEvent],
        now: Date = Date(),
        isRecordingActive: Bool,
        showTitles: Bool = true
    ) -> DesktopCalendarPrompt? {
        Self.activePrompt(
            from: events,
            now: now,
            isRecordingActive: isRecordingActive,
            dismissedPromptIDs: dismissedPromptIDs,
            showTitles: showTitles
        )
    }

    public static func activePrompt(
        from events: [DesktopCalendarPromptEvent],
        now: Date = Date(),
        isRecordingActive: Bool,
        dismissedPromptIDs: Set<String> = [],
        showTitles: Bool = true
    ) -> DesktopCalendarPrompt? {
        let recordCandidates = isRecordingActive ? [] : events
            .filter { isRecordPromptDue(for: $0, now: now) }
            .sorted { $0.startsAt < $1.startsAt }

        if recordCandidates.count > 1 {
            let prompt = overlapRecordPrompt(for: recordCandidates, showTitles: showTitles)
            return dismissedPromptIDs.contains(prompt.id) ? nil : prompt
        }

        if let event = recordCandidates.first {
            let prompt = recordPrompt(for: event, showTitles: showTitles)
            if !dismissedPromptIDs.contains(prompt.id) {
                return prompt
            }
        }

        let joinCandidates = events
            .filter { isJoinPromptDue(for: $0, now: now) }
            .sorted { $0.startsAt < $1.startsAt }

        if joinCandidates.count > 1 {
            let prompt = overlapJoinPrompt(for: joinCandidates, showTitles: showTitles)
            return dismissedPromptIDs.contains(prompt.id) ? nil : prompt
        }

        if let event = joinCandidates.first {
            let prompt = joinPrompt(for: event, showTitles: showTitles)
            if !dismissedPromptIDs.contains(prompt.id) {
                return prompt
            }
        }

        return nil
    }

    public static func isJoinPromptDue(for event: DesktopCalendarPromptEvent, now: Date) -> Bool {
        let dueAt = event.joinPromptDueAt ?? event.startsAt.addingTimeInterval(-60)
        return event.joinPromptState.canSurfacePrompt &&
            event.meetingLinkPresent &&
            event.openMeetingURL != nil &&
            dueAt <= now &&
            now < event.startsAt
    }

    public static func isRecordPromptDue(for event: DesktopCalendarPromptEvent, now: Date) -> Bool {
        let dueAt = event.recordPromptDueAt ?? event.startsAt
        return event.recordPromptState.canSurfacePrompt &&
            dueAt <= now &&
            event.overlaps(now)
    }

    public static func joinPrompt(
        for event: DesktopCalendarPromptEvent,
        showTitles: Bool = true
    ) -> DesktopCalendarPrompt {
        let title = displayTitle(for: event, showTitles: showTitles)
        return DesktopCalendarPrompt(
            id: promptID(kind: .join, eventIDs: [event.eventId]),
            kind: .join,
            eventId: event.eventId,
            title: title,
            message: SystemAudioStatusLabels.calendarJoinPromptMessage,
            primaryActionTitle: SystemAudioStatusLabels.calendarPromptJoinActionTitle,
            accessibilityLabel: SystemAudioStatusLabels.calendarPromptAccessibilityLabel(
                title: title,
                action: SystemAudioStatusLabels.calendarPromptJoinActionTitle
            ),
            openMeetingURL: event.openMeetingURL
        )
    }

    public static func overlapJoinPrompt(
        for events: [DesktopCalendarPromptEvent],
        showTitles: Bool = true
    ) -> DesktopCalendarPrompt {
        let choices = events.sorted { $0.startsAt < $1.startsAt }.enumerated().map { index, event in
            DesktopCalendarPromptChoice(
                id: "event:\(event.eventId)",
                eventId: event.eventId,
                title: displayTitle(for: event, showTitles: showTitles, fallbackIndex: index + 1),
                openMeetingURL: event.openMeetingURL
            )
        }
        return DesktopCalendarPrompt(
            id: promptID(kind: .join, eventIDs: events.map(\.eventId)),
            kind: .join,
            eventId: nil,
            title: SystemAudioStatusLabels.calendarGenericMeetingTitle,
            message: SystemAudioStatusLabels.calendarJoinOverlapPromptMessage,
            primaryActionTitle: SystemAudioStatusLabels.calendarPromptJoinActionTitle,
            accessibilityLabel: SystemAudioStatusLabels.calendarPromptAccessibilityLabel(
                title: SystemAudioStatusLabels.calendarGenericMeetingTitle,
                action: SystemAudioStatusLabels.calendarPromptJoinActionTitle
            ),
            choices: choices
        )
    }

    public static func recordPrompt(
        for event: DesktopCalendarPromptEvent,
        showTitles: Bool = true
    ) -> DesktopCalendarPrompt {
        let title = displayTitle(for: event, showTitles: showTitles)
        return DesktopCalendarPrompt(
            id: promptID(kind: .record, eventIDs: [event.eventId]),
            kind: .record,
            eventId: event.eventId,
            title: title,
            message: SystemAudioStatusLabels.calendarRecordPromptMessage,
            primaryActionTitle: SystemAudioStatusLabels.calendarPromptRecordActionTitle,
            accessibilityLabel: SystemAudioStatusLabels.calendarPromptAccessibilityLabel(
                title: title,
                action: SystemAudioStatusLabels.calendarPromptRecordActionTitle
            )
        )
    }

    public static func overlapRecordPrompt(
        for events: [DesktopCalendarPromptEvent],
        showTitles: Bool = true
    ) -> DesktopCalendarPrompt {
        let eventChoices = events.sorted { $0.startsAt < $1.startsAt }.enumerated().map { index, event in
            DesktopCalendarPromptChoice(
                id: "event:\(event.eventId)",
                eventId: event.eventId,
                title: displayTitle(for: event, showTitles: showTitles, fallbackIndex: index + 1)
            )
        }
        let choices = eventChoices + [
            DesktopCalendarPromptChoice(
                id: "without-calendar-context",
                eventId: nil,
                title: SystemAudioStatusLabels.calendarPromptRecordWithoutContextActionTitle
            )
        ]
        return DesktopCalendarPrompt(
            id: promptID(kind: .record, eventIDs: events.map(\.eventId)),
            kind: .record,
            eventId: nil,
            title: SystemAudioStatusLabels.calendarGenericMeetingTitle,
            message: SystemAudioStatusLabels.calendarOverlapPromptMessage,
            primaryActionTitle: SystemAudioStatusLabels.calendarPromptRecordWithoutContextActionTitle,
            accessibilityLabel: SystemAudioStatusLabels.calendarPromptAccessibilityLabel(
                title: SystemAudioStatusLabels.calendarGenericMeetingTitle,
                action: SystemAudioStatusLabels.calendarPromptRecordWithoutContextActionTitle
            ),
            choices: choices
        )
    }

    private static func displayTitle(
        for event: DesktopCalendarPromptEvent,
        showTitles: Bool,
        fallbackIndex: Int? = nil
    ) -> String {
        guard showTitles else {
            guard let fallbackIndex else { return SystemAudioStatusLabels.calendarGenericMeetingTitle }
            return "\(SystemAudioStatusLabels.calendarGenericMeetingTitle) \(fallbackIndex)"
        }
        return event.safeDisplayTitle()
    }

    private static func promptID(kind: DesktopCalendarPromptKind, eventIDs: [String]) -> String {
        "\(kind.rawValue):\(eventIDs.sorted().joined(separator: ","))"
    }
}
