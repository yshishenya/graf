import Foundation

/// Presentation only: stored instants and elapsed durations remain unchanged.
public enum UserTime {
    public static func format(
        _ date: Date,
        dateOnly: Bool = false,
        timeOnly: Bool = false,
        showZone: Bool = false,
        timeZone: TimeZone = .autoupdatingCurrent
    ) -> String {
        let locale = GrafL10n.currentLocale
        let format: String
        switch locale {
        case .ru:
            format = dateOnly ? "dd.MM.yyyy" : timeOnly ? "HH:mm" : "dd.MM.yyyy, HH:mm"
        case .en:
            format = dateOnly ? "MMM d, yyyy" : timeOnly ? "h:mm a" : "MMM d, yyyy, h:mm a"
        }
        let text = FormatterCache.shared.string(from: date, format: format, timeZone: timeZone, locale: locale)
        guard showZone || ["UTC", "GMT", "Etc/UTC", "Etc/GMT"].contains(timeZone.identifier) else { return text }
        let offsetMinutes = timeZone.secondsFromGMT(for: date) / 60
        let offset = abs(offsetMinutes)
        let zone = offset == 0 ? "UTC" : String(format: "UTC%@%02d:%02d", offsetMinutes < 0 ? "-" : "+", offset / 60, offset % 60)
        return "\(text) (\(zone))"
    }

    public static func interval(start: Date, end: Date, timeZone: TimeZone = .autoupdatingCurrent) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        return "\(format(start, timeZone: timeZone)) — \(format(end, timeOnly: calendar.isDate(start, inSameDayAs: end), timeZone: timeZone))"
    }

    public static func formatDuration(_ seconds: Int) -> String {
        let total = max(0, seconds)
        let hours = total / 3600
        let minutes = total / 60 % 60
        if hours > 0 {
            return minutes > 0
                ? GrafL10n.format("time.duration.hoursMinutes", ["hours": "\(hours)", "minutes": "\(minutes)"])
                : GrafL10n.format("time.duration.hours", ["hours": "\(hours)"])
        }
        return minutes > 0
            ? GrafL10n.format("time.duration.minutes", ["minutes": "\(minutes)"])
            : GrafL10n.format("time.duration.seconds", ["seconds": "\(total)"])
    }
}

private final class FormatterCache: @unchecked Sendable {
    static let shared = FormatterCache()
    private let lock = NSLock()
    private var formatters: [String: DateFormatter] = [:]

    func string(from date: Date, format: String, timeZone: TimeZone, locale: GrafLocale) -> String {
        let key = locale.rawValue + "|" + format + "|" + timeZone.identifier
        lock.lock()
        defer { lock.unlock() }
        if let formatter = formatters[key] {
            return formatter.string(from: date)
        }
        if formatters.count >= 24 { formatters.removeAll() }
        let formatter = DateFormatter()
        formatter.locale = locale.foundationLocale
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = timeZone
        formatter.dateFormat = format
        formatters[key] = formatter
        return formatter.string(from: date)
    }
}

public extension DesktopUploadQueueItem {
    var displayStartedAt: Date { recordingMetadata?.recordingStartedAt ?? createdAt }
}

public extension RecordingDisplayMetadata {
    var generatedDisplayTitlePrefix: String? {
        guard titleStatus == .generated, titleSource != .userConfirmed,
              let suffix = title.range(of: #" - \d{4}-\d{2}-\d{2} \d{2}:\d{2}$"#, options: .regularExpression) else {
            return nil
        }
        return titleSource == .generic ? GrafL10n.tr("time.generatedTitlePrefix") : "\(title[..<suffix.lowerBound]) — "
    }

    func displayTitle(timeZone: TimeZone = .autoupdatingCurrent) -> String {
        guard let prefix = generatedDisplayTitlePrefix else { return title }
        return "\(prefix)\(UserTime.format(recordingStartedAt, timeZone: timeZone))"
    }
}
