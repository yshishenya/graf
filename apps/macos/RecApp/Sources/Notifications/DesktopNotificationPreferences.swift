import CryptoKit
import Foundation

public struct DesktopNotificationPreferences: Codable, Equatable {
    public var reminders = true
    public var offsetMinutes = 1
    public var showTitles = false
    public var showShortRecordings = true
    public var showSummaryReady = true
    public var sound = false
    public var quiet = false
    public init() {}

    private enum CodingKeys: String, CodingKey { case reminders, offsetMinutes, showTitles, showShortRecordings, showSummaryReady, sound, quiet }
    public init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        reminders = try values.decodeIfPresent(Bool.self, forKey: .reminders) ?? true
        offsetMinutes = try values.decodeIfPresent(Int.self, forKey: .offsetMinutes) ?? 1
        guard [0, 1, 5].contains(offsetMinutes) else {
            throw DecodingError.dataCorruptedError(forKey: .offsetMinutes, in: values, debugDescription: "Unsupported reminder offset")
        }
        showTitles = try values.decodeIfPresent(Bool.self, forKey: .showTitles) ?? false
        showShortRecordings = try values.decodeIfPresent(Bool.self, forKey: .showShortRecordings) ?? true
        showSummaryReady = try values.decodeIfPresent(Bool.self, forKey: .showSummaryReady) ?? true
        sound = try values.decodeIfPresent(Bool.self, forKey: .sound) ?? false
        quiet = try values.decodeIfPresent(Bool.self, forKey: .quiet) ?? false
    }
}

public final class DesktopNotificationPreferencesStore {
    private let defaults: UserDefaults
    public init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    static func digest(_ value: String) -> String {
        SHA256.hash(data: Data(value.utf8)).map { String(format: "%02x", $0) }.joined()
    }
    private func key(_ owner: String) -> String { "graf.notifications." + Self.digest(owner) }

    public func load(owner: String) -> DesktopNotificationPreferences {
        guard !owner.isEmpty, let data = defaults.data(forKey: key(owner)),
              let value = try? JSONDecoder().decode(DesktopNotificationPreferences.self, from: data) else { return .init() }
        return value
    }

    public func save(_ value: DesktopNotificationPreferences, owner: String) throws {
        guard !owner.isEmpty, [0, 1, 5].contains(value.offsetMinutes) else {
            throw CocoaError(.validationMissingMandatoryProperty)
        }
        let data = try JSONEncoder().encode(value)
        defaults.set(data, forKey: key(owner))
        guard defaults.data(forKey: key(owner)) == data else { throw CocoaError(.fileWriteUnknown) }
    }

    // First owner remains authoritative, including an explicitly unknown owner.
    public func bindSession(_ id: String, context: String) {
        let name = key("session:" + id)
        if defaults.string(forKey: name) == nil { defaults.set(key(context), forKey: name) }
    }

    public func ownsSession(_ id: String, context: String) -> Bool {
        !context.isEmpty && defaults.string(forKey: key("session:" + id)) == key(context)
    }

    // Called only for an eligible occurrence, immediately before presentation.
    // Keys contain no title/URL; context includes origin, owner and workspace.
    // Receipt lifetime covers the occurrence's possible 0/1/5-minute windows,
    // not its display duration. Repeated reads never extend the deadline.
    func claimMeeting(eventID: String, startsAt: Date, endsAt: Date,
                      owner: String, context: String, now: Date) -> Bool {
        let expires = startsAt.addingTimeInterval(120).timeIntervalSince1970
        guard !owner.isEmpty, !context.isEmpty, endsAt > now, expires > now.timeIntervalSince1970 else {
            return false
        }
        let receiptsKey = key(owner) + ".meetingReceipts"
        let identity = Self.digest("graf.local.reminder." + Self.digest(
            context + ":" + eventID + ":" + String(startsAt.timeIntervalSince1970)))
        var receipts = defaults.dictionary(forKey: receiptsKey) as? [String: Double] ?? [:]
        receipts = receipts.filter { $0.value > now.timeIntervalSince1970 }
        let alreadyClaimed = receipts[identity] != nil
        if !alreadyClaimed { receipts[identity] = expires }
        defaults.set(receipts, forKey: receiptsKey)
        guard (defaults.dictionary(forKey: receiptsKey) as? [String: Double]) == receipts else {
            return false
        }
        return !alreadyClaimed
    }

    @discardableResult
    func claimLocalIncident(_ incident: DesktopLocalNotificationIncident, owner: String, now: Date) -> Bool {
        guard !owner.isEmpty, incident.expires > now else { return false }
        let claimsKey = key(owner) + ".incidentClaims"
        let digest = Self.digest(incident.id)
        var claims = defaults.dictionary(forKey: claimsKey) as? [String: Bool] ?? [:]
        let alreadyClaimed = claims[digest] == true
        claims[digest] = true
        defaults.set(claims, forKey: claimsKey)
        return !alreadyClaimed
    }

    func reconcileIncidents(_ incidents: [DesktopLocalNotificationIncident], knownSessions: Set<String>, owner: String) {
        guard !owner.isEmpty else { return }
        let stateKey = key(owner) + ".activeIncidents"
        var previous = defaults.dictionary(forKey: stateKey) as? [String: [String]] ?? [:]
        let current = Set(incidents.map(\.sessionID))
        let claimsKey = key(owner) + ".incidentClaims"
        var claims = defaults.dictionary(forKey: claimsKey) as? [String: Bool] ?? [:]
        for session in knownSessions.subtracting(current) {
            guard previous.removeValue(forKey: session) != nil else { continue }
            claims.removeValue(forKey: Self.digest("graf.local.capture." + session))
        }
        for incident in incidents {
            previous[incident.sessionID] = incident.itemIDs.sorted()
        }
        defaults.set(claims, forKey: claimsKey)
        defaults.set(previous, forKey: stateKey)
    }

    @discardableResult
    func claimSummaryOutcome(sessionID: String, status: String, owner: String, now: Date = Date()) -> Bool {
        guard !owner.isEmpty, !sessionID.isEmpty, !status.isEmpty else { return false }
        let claimsKey = key(owner) + ".summaryClaims"
        let digest = Self.digest("graf.local.summary." + sessionID + ":" + status)
        var claims = defaults.dictionary(forKey: claimsKey) as? [String: Double] ?? [:]
        if claims[digest] != nil { return false }
        if claims.count >= 256 {
            let keep = claims.sorted { $0.value > $1.value }.prefix(192)
            claims = Dictionary(uniqueKeysWithValues: keep.map { ($0.key, $0.value) })
        }
        claims[digest] = now.timeIntervalSince1970
        defaults.set(claims, forKey: claimsKey)
        return true
    }
}
