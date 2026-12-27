import Foundation
import TwoBrainRecShared

public struct RecordingMetadataResolver: Sendable {
    public typealias Clock = @Sendable () -> Date

    private let clock: Clock
    private let displayTimeZone: TimeZone

    public init(
        clock: @escaping Clock = Date.init,
        displayTimeZone: TimeZone = .current
    ) {
        self.clock = clock
        self.displayTimeZone = displayTimeZone
    }

    public func resolve(
        startedAt: Date,
        stoppedAt: Date?,
        directoryId: String,
        sessionId: String,
        approvedAppName: String?,
        userConfirmedTitle: String? = nil,
        detectedMeetingTitle: String? = nil,
        detectedTitleSource: RecordingTitleSource? = nil
    ) -> RecordingDisplayMetadata {
        let generatedAt = clock()
        let dateLabel = formattedMinute(startedAt, separator: " ")
        var suppressedSources: [RecordingTitleSuppression] = []
        let filteredApprovedAppName: String? = {
            guard let raw = approvedAppName?.trimmingCharacters(in: .whitespacesAndNewlines),
                  !raw.isEmpty,
                  raw.lowercased() != "current display/system audio" else {
                return nil
            }
            return raw
        }()

        let titleChoice: (String, RecordingTitleStatus, RecordingTitleSource, RecordingTitleConfidence)
        if let userTitle = sanitizedVisibleTitle(userConfirmedTitle) {
            titleChoice = (userTitle, .userConfirmed, .userConfirmed, .high)
        } else {
            if hasNonEmptyInput(userConfirmedTitle) {
                suppressedSources.append(RecordingTitleSuppression(source: .userConfirmed, reason: "unsafe_pattern"))
            }

            if let detectedTitle = sanitizedVisibleTitle(detectedMeetingTitle),
               let detectedSource = detectedTitleSource,
               detectedSource == .browserTab || detectedSource == .windowTitle || detectedSource == .calendar {
                titleChoice = (detectedTitle, .generated, detectedSource, .high)
            } else {
                if hasNonEmptyInput(detectedMeetingTitle) {
                    let suppressedSource = detectedTitleSource ?? .windowTitle
                    suppressedSources.append(RecordingTitleSuppression(source: suppressedSource, reason: "unsafe_pattern"))
                }
                if let appTitle = sanitizedVisibleTitle(filteredApprovedAppName, maxLength: 500 - dateLabel.count - 3) {
                    titleChoice = ("\(appTitle) - \(dateLabel)", .generated, .appContext, .high)
                } else {
                    if hasNonEmptyInput(filteredApprovedAppName) {
                        suppressedSources.append(RecordingTitleSuppression(source: .appContext, reason: "unsafe_pattern"))
                    }
                    titleChoice = ("Meeting - \(dateLabel)", .generated, .generic, .medium)
                }
            }
        }

        let stableSuffix = RecordingFileNaming.stableSuffix(directoryId: directoryId, sessionId: sessionId)
        let basename = RecordingFileNaming.buildCanonicalFileStem(
            startedAt: startedAt,
            timeZone: displayTimeZone,
            contextLabel: sanitizedVisibleTitle(userConfirmedTitle) ?? sanitizedVisibleTitle(approvedAppName),
            directoryId: directoryId,
            sessionId: sessionId
        )
        let validStoppedAt = stoppedAt.flatMap { $0 >= startedAt ? $0 : nil }

        return RecordingDisplayMetadata(
            recordingStartedAt: startedAt,
            recordingStoppedAt: validStoppedAt,
            recordingDisplayTimeZoneOffsetMinutes: displayTimeZone.secondsFromGMT(for: startedAt) / 60,
            title: titleChoice.0,
            titleStatus: titleChoice.1,
            titleSource: titleChoice.2,
            titleConfidence: titleChoice.3,
            titleGeneratedAt: generatedAt,
            safeFileBasename: basename,
            stableSuffix: stableSuffix,
            suppressedSources: suppressedSources
        )
    }

    private func formattedMinute(_ date: Date, separator: String) -> String {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = displayTimeZone
        formatter.dateFormat = "yyyy-MM-dd\(separator)HH:mm"
        return formatter.string(from: date)
    }

    private func sanitizedVisibleTitle(_ raw: String?, maxLength: Int = 500) -> String? {
        guard let raw else { return nil }
        let filteredScalars = raw.unicodeScalars.filter { !CharacterSet.controlCharacters.contains($0) }
        let withoutControls = String(String.UnicodeScalarView(filteredScalars))
        let trimmed = withoutControls.trimmingCharacters(in: CharacterSet.whitespacesAndNewlines)
        guard !trimmed.isEmpty, !containsUnsafePattern(trimmed) else {
            return nil
        }

        let normalized = trimmed
            .replacingOccurrences(of: "/", with: " ")
            .replacingOccurrences(of: "\\", with: " ")
            .replacingOccurrences(of: ":", with: " ")
            .components(separatedBy: CharacterSet.whitespacesAndNewlines)
            .filter { !$0.isEmpty }
            .joined(separator: " ")
        guard !normalized.isEmpty else { return nil }
        return String(normalized.prefix(max(1, maxLength)))
    }

    private func containsUnsafePattern(_ value: String) -> Bool {
        RecordingFileNaming.containsUnsafePattern(value)
    }

    private func hasNonEmptyInput(_ raw: String?) -> Bool {
        raw?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false
    }
}
