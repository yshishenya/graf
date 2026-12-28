import Foundation

// MARK: - Unified Meeting Service Catalog, Title Cleaner & Unknown-App Heuristics

public struct BrowserServiceMatch: Equatable, Sendable {
    public let targetID: String
    public let serviceFamily: String
    public let displayName: String
    public let sanitizedHost: String
    public let pageState: BrowserMeetingPageState
    public let hostCategory: String
    public let titleCleanupSuffixes: [String]

    public init(
        targetID: String,
        serviceFamily: String,
        displayName: String,
        sanitizedHost: String,
        pageState: BrowserMeetingPageState,
        hostCategory: String = "first_party",
        titleCleanupSuffixes: [String] = []
    ) {
        self.targetID = targetID
        self.serviceFamily = serviceFamily
        self.displayName = displayName
        self.sanitizedHost = sanitizedHost
        self.pageState = pageState
        self.hostCategory = hostCategory
        self.titleCleanupSuffixes = titleCleanupSuffixes
    }
}

public struct WindowTitleMatch: Equatable, Sendable {
    public let targetID: String?
    public let serviceFamily: String?
    public let displayName: String?
    public let isNonTarget: Bool
    public let nonTargetReason: String?
    public let hasMeetingKeyword: Bool
}

public struct ExtractedMeetingTitle: Equatable, Sendable {
    public let title: String
    public let source: RecordingTitleSource
    public let serviceName: String?
    public let confidence: RecordingTitleConfidence

    public init(
        title: String,
        source: RecordingTitleSource,
        serviceName: String? = nil,
        confidence: RecordingTitleConfidence = .high
    ) {
        self.title = title
        self.source = source
        self.serviceName = serviceName
        self.confidence = confidence
    }
}

public enum HeuristicEvaluationResult: Equatable, Sendable {
    case strongMatch(targetID: String, displayName: String, serviceFamily: String?)
    case mediumHeuristic(targetID: String, displayName: String, serviceFamily: String?)
    case suppress(reason: String)
}

public enum MeetingServiceCatalog {
    public static let knownBrowserBundlePrefixes: [String] = [
        "com.apple.safari",
        "com.google.chrome",
        "org.chromium.chromium",
        "com.microsoft.edgemac",
        "ru.yandex.desktop.yandex-browser",
        "com.yandex.browser",
        "org.mozilla.firefox",
        "org.mozilla.nightly",
        "org.mozilla.firefoxdeveloperedition",
        "com.operasoftware.opera",
        "com.operasoftware.operagx",
        "com.brave.browser",
        "com.vivaldi.vivaldi",
        "company.thebrowser.browser", // Arc
        "company.thebrowser.dia",     // Dia
        "app.zen-browser.zen",        // Zen
        "net.floorp.floorp",
        "one.ablaze.floorp",
        "com.kagi.kagimacos",         // Orion
        "com.duckduckgo.macos.browser",
        "net.waterfox.waterfox",
        "io.gitlab.librewolf-community.librewolf",
        "org.torproject.torbrowser",
        "ai.perplexity.comet",
        "org.thorium.thorium",
        "com.sigmaos.sigmaos.macos",
        "com.ghostery.browser",
        "com.avast.browser",
        "com.pushbullet.chrome"
    ]

    public static let pwaBundlePrefixes: [String] = [
        "com.apple.safari.webapp.",
        "com.google.chrome.app.",
        "com.google.chrome.canary.app.",
        "com.google.chrome.beta.app.",
        "com.microsoft.edgemac.app.",
        "ru.yandex.desktop.yandex-browser.app.",
        "com.brave.browser.app.",
        "com.vivaldi.vivaldi.app.",
        "com.operasoftware.opera.app.",
        "org.chromium.chromium.app."
    ]

    public static let builtInBrowserHostFamilies: [(domain: String, family: String, displayName: String)] = [
        ("meet.google.com", "google_meet", "Google Meet"),
        ("telemost.yandex.ru", "yandex_telemost", "Яндекс Телемост"),
        ("telemost.yandex.com", "yandex_telemost", "Яндекс Телемост"),
        ("zoom.us", "zoom", "Zoom"),
        ("zoom.com", "zoom", "Zoom"),
        ("teams.microsoft.com", "microsoft_teams", "Microsoft Teams"),
        ("teams.live.com", "microsoft_teams", "Microsoft Teams"),
        ("webex.com", "webex", "Webex"),
        ("talk.kontur.ru", "kontur_talk", "Контур.Толк"),
        ("ktalk.ru", "kontur_talk", "Контур.Толк"),
        ("mts-link.ru", "mts_link", "МТС Линк"),
        ("webinar.ru", "mts_link", "МТС Линк"),
        ("trueconf.ru", "trueconf", "TrueConf"),
        ("trueconf.com", "trueconf", "TrueConf"),
        ("trueconf.online", "trueconf", "TrueConf"),
        ("jazz.sber.ru", "salutejazz", "SaluteJazz"),
        ("jazz.sberbank.ru", "salutejazz", "SaluteJazz"),
        ("salutejazz.ru", "salutejazz", "SaluteJazz"),
        ("calls.vk.com", "vk_calls", "VK Звонки"),
        ("sferum.ru", "sferum", "Сферум"),
        ("dion.vc", "dion", "DION"),
        ("iva.ru", "iva_connect", "IVA Connect"),
        ("ivcs.su", "iva_connect", "IVA Connect"),
        ("vkurse.ru", "vkurse", "ВКурсе"),
        ("vinteo.com", "vinteo", "VINTEO"),
        ("vinteo.ru", "vinteo", "VINTEO"),
        ("videomost.com", "videomost", "VideoMost"),
        ("videomost.ru", "videomost", "VideoMost"),
        ("express.ms", "express", "eXpress"),
        ("pachca.com", "pachca", "Пачка"),
        ("pruffme.com", "pruffme", "Pruffme"),
        ("meet.jit.si", "jitsi_meet", "Jitsi Meet"),
        ("8x8.vc", "jitsi_meet", "Jitsi Meet"),
        ("bigbluebutton.org", "bigbluebutton", "BigBlueButton"),
        ("call.element.io", "element_call", "Element Call"),
        ("whereby.com", "whereby", "Whereby"),
        ("daily.co", "daily", "Daily"),
        ("meet.livekit.io", "livekit", "LiveKit Meet"),
        ("gather.town", "gather", "Gather"),
        ("app.slack.com", "slack_calls", "Slack"),
        ("discord.com", "discord", "Discord"),
        ("web.telegram.org", "telegram_web", "Telegram Web"),
        ("web.whatsapp.com", "whatsapp", "WhatsApp Web"),
        ("bitrix24.ru", "bitrix24", "Битрикс24"),
        ("bitrix24.com", "bitrix24", "Битрикс24"),
        ("bitrix24.net", "bitrix24", "Битрикс24")
    ]

    public static let genericRoomPathTokens: [String] = [
        "/meet/", "/meeting/", "/room/", "/rooms/", "/call/", "/calls/",
        "/j/", "/join/", "/conf/", "/conference/", "/webinar/",
        "/huddle/", "/html5client/", "/index.php/call/", "/wc/", "/v2/join/"
    ]

    public static let genericExcludedPathTokens: [String] = [
        "/pricing", "/tariffs", "/about", "/blog", "/docs", "/support",
        "/download", "/downloads", "/settings", "/login", "/signin",
        "/signup", "/register", "/privacy", "/terms", "/features"
    ]

    public static let meetingTitleKeywords: [String] = [
        "google meet", "yandex telemost", "яндекс телемост", "телемост",
        "zoom meeting", "zoom workplace", "microsoft teams", "webex",
        "контур.толк", "kontur.talk", "мтс линк", "mts link", "webinar",
        "trueconf", "salutejazz", "салютджаз", "vk звонки", "vk calls",
        "сферум", "dion", "iva connect", "вкурсе", "vinteo", "videomost",
        "pruffme", "jitsi meet", "bigbluebutton", "nextcloud talk",
        "element call", "whereby", "livekit", "huddle",
        "meeting", "conference", "video call", "voice channel",
        "встреча", "звонок", "созвон", "конференция", "вебинар",
        "переговорная", "планерка", "планёрка", "стендап", "дейли"
    ]

    public static let nonTargetBrowserTokens: [String] = [
        "youtube", "spotify", "netflix", "kinopoisk", "кинопоиск",
        "twitch", "soundcloud", "yandex music", "яндекс музыка",
        "chatgpt", "claude.ai", "perplexity", "notebooklm", "tiktok", "instagram"
    ]

    public static func isPWABundleID(_ bundleID: String) -> Bool {
        let lower = bundleID.lowercased()
        return pwaBundlePrefixes.contains { lower.hasPrefix($0) }
    }

    public static func isBrowserBundleID(_ bundleID: String) -> Bool {
        if isPWABundleID(bundleID) { return false }
        let lower = bundleID.lowercased()
        return knownBrowserBundlePrefixes.contains { lower == $0 || lower.hasPrefix($0 + ".") }
    }

    public static func browserDisplayName(forBundleID bundleID: String) -> String {
        let lower = bundleID.lowercased()
        if lower.contains("safari") { return "Safari" }
        if lower.contains("yandex") { return "Яндекс Браузер" }
        if lower.contains("edgemac") { return "Edge" }
        if lower.contains("chrome") { return "Chrome" }
        if lower.contains("firefox") || lower.contains("librewolf") || lower.contains("waterfox") { return "Firefox" }
        if lower.contains("thebrowser.browser") { return "Arc" }
        if lower.contains("thebrowser.dia") { return "Dia" }
        if lower.contains("zen-browser") { return "Zen" }
        if lower.contains("brave") { return "Brave" }
        if lower.contains("vivaldi") { return "Vivaldi" }
        if lower.contains("opera") { return "Opera" }
        if lower.contains("floorp") { return "Floorp" }
        if lower.contains("kagi") { return "Orion" }
        if lower.contains("duckduckgo") { return "DuckDuckGo" }
        if lower.contains("comet") { return "Comet" }
        if lower.contains("chromium") || lower.contains("thorium") { return "Chromium" }
        return "Браузер"
    }

    public static func sanitizeHost(_ rawHost: String) -> String? {
        let lowered = rawHost.trimmingCharacters(in: CharacterSet(charactersIn: " .")).lowercased()
        guard !lowered.isEmpty, lowered.count <= 200,
              !lowered.contains("/"), !lowered.contains("?"), !lowered.contains("@"),
              !lowered.contains(" "), lowered.contains(".") else { return nil }
        return lowered
    }

    /// Return a safe registrable-like host label without path, query, credentials or fragment.
    public static func sanitizedDomain(for url: URL) -> String? {
        guard let host = url.host else { return nil }
        return sanitizeHost(host)
    }

    public static func matchBrowserURL(
        _ url: URL,
        registry: MeetingTargetRegistryDocument? = nil
    ) -> BrowserServiceMatch? {
        guard let scheme = url.scheme?.lowercased(), scheme == "https" || scheme == "http",
              let host = sanitizedDomain(for: url) else {
            return nil
        }
        let path = url.path.lowercased()
        let fullPathWithFragment = (url.fragment.map { "\(path)#\($0.lowercased())" }) ?? path

        if let registry {
            for target in registry.targets where target.targetFamily == .browserMeeting {
                guard let matchedDomain = target.hostDomains.first(where: { domain in
                    host == domain.lowercased() || host.hasSuffix("." + domain.lowercased())
                }) else { continue }
                let family = target.browserServicePatterns.first?.serviceFamily ?? target.id
                let hcat = target.browserServicePatterns.first?.hostCategory ?? "first_party"
                let pageState = classifyPageState(
                    host: host,
                    matchedDomain: matchedDomain.lowercased(),
                    path: fullPathWithFragment,
                    roomPatterns: target.roomPathPatterns,
                    excludePatterns: target.excludePathPatterns
                )
                return BrowserServiceMatch(
                    targetID: target.id,
                    serviceFamily: family,
                    displayName: target.displayName.replacingOccurrences(of: #"\s+web$"#, with: "", options: [.regularExpression, .caseInsensitive]),
                    sanitizedHost: host,
                    pageState: pageState,
                    hostCategory: hcat,
                    titleCleanupSuffixes: target.titleCleanupSuffixes
                )
            }
        }

        if let builtIn = builtInBrowserHostFamilies.first(where: {
            host == $0.domain || host.hasSuffix("." + $0.domain)
        }) {
            let pageState = classifyPageState(
                host: host,
                matchedDomain: builtIn.domain,
                path: fullPathWithFragment,
                roomPatterns: genericRoomPathTokens,
                excludePatterns: genericExcludedPathTokens
            )
            return BrowserServiceMatch(
                targetID: "\(builtIn.family)_web",
                serviceFamily: builtIn.family,
                displayName: builtIn.displayName,
                sanitizedHost: host,
                pageState: pageState
            )
        }

        // Enterprise self-hosted conferences: require subdomain/host boundary & reject non-call sections.
        let enterpriseExcluded = ["/articles", "/cabinet", "/mail", "/tax", "/docs", "/blog", "/support", "/pricing", "/tariffs", "/about", "/login", "/download"]
        let hostLabels = host.split(separator: ".").map(String.init)
        let enterpriseMatch: (String, String)? = {
            if hostLabels.contains("jitsi") { return ("jitsi_meet", "jitsi_meet") }
            if hostLabels.contains("bigbluebutton") || hostLabels.contains("bbb") || path.contains("/html5client/") {
                return ("bigbluebutton", "bigbluebutton")
            }
            if hostLabels.contains("trueconf") { return ("trueconf", "trueconf") }
            if hostLabels.contains("telemost") { return ("yandex_telemost", "yandex_telemost") }
            if hostLabels.contains("ktalk") || (hostLabels.contains("talk") && hostLabels.contains("kontur")) {
                return ("kontur_talk", "kontur_talk")
            }
            if hostLabels.contains("dion") && path.contains("/event/") || (hostLabels.contains("dion") && path.contains("/room/")) {
                return ("dion", "dion")
            }
            if hostLabels.contains("ivcs") || path.contains("/index.php/call/") { return ("iva_connect", "iva_connect") }
            return nil
        }()
        if let (_, family) = enterpriseMatch {
            let isRootOrExcluded = path == "/" || path.isEmpty || enterpriseExcluded.contains(where: { path.contains($0) })
            let hasRoomPath = genericRoomPathTokens.contains(where: { fullPathWithFragment.contains($0) })
            let pageState: BrowserMeetingPageState = isRootOrExcluded
                ? .landingPage
                : (hasRoomPath ? .joinedMeeting : .joinPage)
            let canonicalTargetID: String = {
                switch family {
                case "jitsi_meet": return "jitsi_web"
                default: return "\(family)_web"
                }
            }()
            return BrowserServiceMatch(
                targetID: canonicalTargetID,
                serviceFamily: family,
                displayName: host,
                sanitizedHost: host,
                pageState: pageState,
                hostCategory: "enterprise_domain"
            )
        }

        // Generic room URL heuristic for unknown conferencing services.
        if genericRoomPathTokens.contains(where: { fullPathWithFragment.contains($0) }) &&
            !genericExcludedPathTokens.contains(where: { path.hasPrefix($0) }) {
            let sanitizedTarget = "web_" + host.replacingOccurrences(of: ".", with: "_")
            return BrowserServiceMatch(
                targetID: String(sanitizedTarget.prefix(80)),
                serviceFamily: "unknown_web",
                displayName: host,
                sanitizedHost: host,
                pageState: .joinPage,
                hostCategory: "unknown"
            )
        }

        return nil
    }

    private static func classifyPageState(
        host: String,
        matchedDomain: String,
        path: String,
        roomPatterns: [String],
        excludePatterns: [String]
    ) -> BrowserMeetingPageState {
        if path.contains("/settings") || path.contains("/preferences") { return .settings }
        if path.contains("/test") || path.contains("device-test") { return .deviceTest }
        if excludePatterns.contains(where: { path.contains($0.lowercased()) }) {
            return .landingPage
        }
        // Special handling for vk.com: only /call or /join paths count as meetings.
        if matchedDomain == "vk.com" || host == "vk.com" {
            return (path.hasPrefix("/call") || path.hasPrefix("/join")) ? .joinedMeeting : .landingPage
        }
        if path == "/" || path.isEmpty {
            return .landingPage
        }
        // Google Meet requires a meeting-code shape (abc-defg-hij) rather than any root path like /landing.
        if host == "meet.google.com" {
            let segment = path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
            return segment.range(of: #"^[a-z]{3}-[a-z]{4}-[a-z]{3}$"#, options: .regularExpression) != nil
                ? .joinedMeeting
                : .landingPage
        }
        if roomPatterns.contains(where: { pattern in
            let p = pattern.lowercased()
            return p == "/" ? path.count > 1 : path.contains(p)
        }) {
            return .joinedMeeting
        }
        return .joinPage
    }

    public static func matchWindowTitle(
        _ rawTitle: String,
        isBrowser: Bool,
        registry: MeetingTargetRegistryDocument? = nil
    ) -> WindowTitleMatch {
        let lower = rawTitle.lowercased()
        if let registry {
            for rule in registry.nonTargetRules where rule.platform == .browser || rule.platform == .crossPlatform {
                if rule.ruleKind == .displayNameToken, lower.contains(rule.ruleValue.lowercased()) {
                    return WindowTitleMatch(
                        targetID: nil, serviceFamily: nil, displayName: nil,
                        isNonTarget: true, nonTargetReason: rule.reasonCode, hasMeetingKeyword: false
                    )
                }
            }
        }
        if isBrowser, nonTargetBrowserTokens.contains(where: { lower.contains($0) }) {
            return WindowTitleMatch(
                targetID: nil, serviceFamily: nil, displayName: nil,
                isNonTarget: true, nonTargetReason: "media_or_utility_tab", hasMeetingKeyword: false
            )
        }

        let serviceHints: [(tokens: [String], targetID: String, family: String, name: String)] = [
            (["google meet"], "google_meet_web", "google_meet", "Google Meet"),
            (["яндекс телемост", "yandex telemost", " — телемост", " - телемост", " | телемост"], "yandex_telemost_web", "yandex_telemost", "Яндекс Телемост"),
            (["zoom meeting", "zoom workplace", " - zoom", " | zoom"], "zoom_web", "zoom", "Zoom"),
            (["microsoft teams"], "microsoft_teams_web", "microsoft_teams", "Microsoft Teams"),
            ([" — webex", " - webex", " | webex", "cisco webex"], "webex_web", "webex", "Webex"),
            (["контур.толк", "kontur.talk", "kontur talk"], "kontur_talk_web", "kontur_talk", "Контур.Толк"),
            (["мтс линк", "mts link", "webinar.ru"], "mts_link_web", "mts_link", "МТС Линк"),
            ([" — trueconf", " - trueconf", " | trueconf", "trueconf online", "trueconf server"], "trueconf_web", "trueconf", "TrueConf"),
            (["salutejazz", "салютджаз", "sberjazz"], "salutejazz_web", "salutejazz", "SaluteJazz"),
            (["vk звонки", "vk calls"], "vk_calls_web", "vk_calls", "VK Звонки"),
            ([" — сферум", " - сферум", " | сферум", "sferum"], "sferum_web", "sferum", "Сферум"),
            ([" — dion", " - dion", " | dion"], "dion_web", "dion", "DION"),
            (["iva connect"], "iva_connect_web", "iva_connect", "IVA Connect"),
            ([" — вкурсе", " - вкурсе", " | вкурсе", "vkurse"], "vkurse_web", "vkurse", "ВКурсе"),
            (["vinteo"], "vinteo_web", "vinteo", "VINTEO"),
            (["videomost"], "videomost_web", "videomost", "VideoMost"),
            ([" — pruffme", " - pruffme", " | pruffme"], "pruffme", "pruffme", "Pruffme"),
            (["jitsi meet"], "jitsi_web", "jitsi_meet", "Jitsi Meet"),
            (["bigbluebutton"], "bigbluebutton_web", "bigbluebutton", "BigBlueButton"),
            (["nextcloud talk"], "nextcloud_talk_web", "nextcloud_talk", "Nextcloud Talk"),
            (["element call"], "element_call_web", "element_call", "Element Call"),
            ([" — whereby", " - whereby", " | whereby"], "whereby_web", "whereby", "Whereby"),
            (["livekit meet"], "livekit_web", "livekit", "LiveKit Meet"),
            ([" | gather", " - gather"], "gather_web", "gather", "Gather"),
            (["битрикс24 — видеозвонок", "bitrix24 video"], "bitrix24_calls_web", "bitrix24", "Битрикс24"),
            (["slack huddle"], "slack_huddles_web", "slack_calls", "Slack")
        ]

        if let hint = serviceHints.first(where: { $0.tokens.contains { lower.contains($0) } }) {
            return WindowTitleMatch(
                targetID: hint.targetID,
                serviceFamily: hint.family,
                displayName: hint.name,
                isNonTarget: false,
                nonTargetReason: nil,
                hasMeetingKeyword: true
            )
        }

        let hasKeyword = meetingTitleKeywords.contains { lower.contains($0) }
        return WindowTitleMatch(
            targetID: nil,
            serviceFamily: nil,
            displayName: nil,
            isNonTarget: false,
            nonTargetReason: nil,
            hasMeetingKeyword: hasKeyword
        )
    }
}

public enum MeetingTitleExtractor {
    private static let browserSuffixes: [String] = [
        " — Google Chrome", " - Google Chrome",
        " — Яндекс Браузер", " - Яндекс Браузер", " — Yandex Browser", " - Yandex Browser",
        " — Mozilla Firefox", " - Mozilla Firefox", " — Firefox", " - Firefox",
        " — Safari", " - Safari",
        " — Microsoft Edge", " - Microsoft Edge",
        " — Arc", " - Arc",
        " — Brave", " - Brave",
        " — Vivaldi", " - Vivaldi",
        " — Opera", " - Opera",
        " — Zen Browser", " - Zen Browser", " — Zen", " - Zen",
        " — Chromium", " - Chromium",
        " — Orion", " - Orion",
        " — Audio playing", " - Audio playing",
        " — Воспроизводится звук", " - Воспроизводится звук",
        " — Tab is using your microphone", " - Tab is using your microphone",
        " — Вкладка использует микрофон", " - Вкладка использует микрофон",
        " — High memory usage", " - High memory usage"
    ]

    private static let genericPlaceholderTitles: Set<String> = [
        "new tab", "новая вкладка", "untitled", "без названия", "settings", "настройки",
        "connecting", "connecting...", "подключение", "подключение...",
        "joining", "joining...", "waiting room", "зал ожидания",
        "вы в звонке", "in a meeting", "zoom meeting", "zoom workplace", "zoom",
        "google meet", "meet", "microsoft teams", "teams", "webex",
        "яндекс телемост", "yandex telemost", "телемост",
        "контур.толк", "kontur.talk", "мтс линк", "mts link", "trueconf",
        "salutejazz", "салютджаз", "vk звонки", "vk calls", "dion", "iva connect",
        "jitsi meet", "bigbluebutton", "whereby", "pruffme", "discord", "slack",
        "current display/system audio", "встреча", "звонок", "call", "meeting"
    ]

    private static let defaultServiceSuffixes: [String] = [
        " - Google Meet", " — Google Meet", " – Google Meet",
        " — Яндекс Телемост", " - Яндекс Телемост", " — Yandex Telemost", " - Yandex Telemost",
        " | Microsoft Teams", " - Microsoft Teams", " — Microsoft Teams",
        " - Zoom", " | Zoom", " - Zoom Workplace",
        " - Webex", " | Webex",
        " — Контур.Толк", " - Контур.Толк", " - Kontur.Talk",
        " — МТС Линк", " - МТС Линк", " - MTS Link", " — Webinar",
        " — TrueConf", " - TrueConf",
        " — SaluteJazz", " - SaluteJazz", " — Jazz", " — СалютДжаз",
        " — VK Звонки", " - VK Звонки", " - VK Calls",
        " — Сферум", " - Сферум",
        " — DION", " - DION",
        " — IVA Connect", " - IVA Connect", " — ВКурсе",
        " — VINTEO", " - VINTEO",
        " — VideoMost", " - VideoMost",
        " — Pruffme", " - Pruffme", " | Pruffme",
        " | Jitsi Meet", " - Jitsi Meet",
        " - BigBlueButton", " | BigBlueButton",
        " - Element Call", " | Element",
        " - Whereby", " | Whereby",
        " - Daily", " | Daily",
        " | LiveKit Meet", " - LiveKit",
        " | Gather", " - Gather",
        " - Битрикс24", " — Битрикс24", " - Bitrix24",
        " - Discord", " | Discord",
        " - Slack", " | Slack",
        " - Telegram", " | Telegram",
        " - WhatsApp", " | WhatsApp"
    ]

    public static func extract(
        rawWindowTitle: String?,
        source: RecordingTitleSource,
        serviceName: String?,
        serviceSuffixes: [String] = []
    ) -> ExtractedMeetingTitle? {
        guard let rawWindowTitle else { return nil }
        var cleaned = rawWindowTitle
            .unicodeScalars
            .filter { !CharacterSet.controlCharacters.contains($0) }
            .reduce(into: "") { $0.unicodeScalars.append($1) }
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleaned.isEmpty else { return nil }

        // Strip leading unread counters such as "(3) " or "[1] ".
        cleaned = cleaned.replacingOccurrences(
            of: #"^[\(\[]\d+[\)\]]\s+"#,
            with: "",
            options: .regularExpression
        )
        // Strip browser chrome tails repeatedly (tab state + browser name).
        var changed = true
        while changed {
            changed = false
            for suffix in browserSuffixes where cleaned.hasSuffix(suffix) {
                cleaned = String(cleaned.dropLast(suffix.count)).trimmingCharacters(in: .whitespacesAndNewlines)
                changed = true
            }
        }
        // Strip browser tab state suffixes with memory figures (e.g. " - High memory usage - 1.2 GB").
        cleaned = cleaned.replacingOccurrences(
            of: #"\s+[-—]\s+(High memory usage|Audio playing|Tab is using your (camera|microphone)|Sleeping|Memory Saver).*$"#,
            with: "",
            options: [.regularExpression, .caseInsensitive]
        ).trimmingCharacters(in: .whitespacesAndNewlines)

        // Strip service suffixes.
        let suffixes = serviceSuffixes + defaultServiceSuffixes
        for suffix in suffixes where cleaned.hasSuffix(suffix) {
            cleaned = String(cleaned.dropLast(suffix.count)).trimmingCharacters(in: .whitespacesAndNewlines)
            break
        }

        // Strip service prefixes such as "Meet - ", "Meet — ", "Телемост — ".
        for prefix in ["Meet - ", "Meet – ", "Meet — ", "Google Meet - ", "Телемост — ", "Телемост - ", "Яндекс Телемост — "] {
            if cleaned.hasPrefix(prefix) {
                cleaned = String(cleaned.dropFirst(prefix.count)).trimmingCharacters(in: .whitespacesAndNewlines)
                break
            }
        }

        cleaned = cleaned.trimmingCharacters(in: CharacterSet.whitespacesAndNewlines)
        guard cleaned.count >= 2 else { return nil }
        guard !isGenericOrMeaningless(cleaned) else { return nil }
        guard isSafeTitle(cleaned) else { return nil }

        let bounded = String(cleaned.prefix(200))
        return ExtractedMeetingTitle(
            title: bounded,
            source: source,
            serviceName: serviceName,
            confidence: .high
        )
    }

    public static func isGenericOrMeaningless(_ value: String) -> Bool {
        let lower = value.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        if lower.isEmpty || genericPlaceholderTitles.contains(lower) {
            return true
        }
        // Google Meet room codes (abc-defg-hij).
        if lower.range(of: #"^[a-z]{3}-[a-z]{4}-[a-z]{3}$"#, options: .regularExpression) != nil {
            return true
        }
        // Pure numeric meeting IDs (e.g. Zoom 123 456 7890).
        if lower.range(of: #"^[\d\s\-()+]+$"#, options: .regularExpression) != nil {
            return true
        }
        // UUIDs or long hex identifiers.
        if lower.range(of: #"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"#, options: .regularExpression) != nil {
            return true
        }
        return false
    }

    public static func isSafeTitle(_ value: String) -> Bool {
        let lower = value.lowercased()
        if lower.contains("http://") || lower.contains("https://") || lower.contains("file://") ||
            lower.contains("ftp://") || lower.contains("mailto:") || lower.contains("ws://") || lower.contains("wss://") ||
            lower.contains("www.") || lower.contains("token=") || lower.contains("api_key=") ||
            lower.contains("x-amz-") || lower.contains("pwd=") || lower.contains("passcode") ||
            lower.contains("password") || lower.contains("bearer ") || lower.contains("secret") ||
            lower.contains("/users/") || lower.contains("/home/") ||
            value.contains("\u{2028}") || value.contains("\u{2029}") {
            return false
        }
        if value.range(of: #"(^|[^A-Za-z0-9])[A-Za-z]:\\"#, options: .regularExpression) != nil {
            return false
        }
        if value.range(of: #"(^|[^A-Z0-9])sk-[A-Z0-9_-]{8,}"#, options: [.regularExpression, .caseInsensitive]) != nil {
            return false
        }
        if value.range(of: #"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}"#, options: [.regularExpression, .caseInsensitive]) != nil {
            return false
        }
        if value.range(of: #"\b(?:[A-Z0-9-]+\.)+[A-Z]{2,}/[^\s<>'"]+"#, options: [.regularExpression, .caseInsensitive]) != nil {
            return false
        }
        return true
    }
}

public enum MeetingHeuristicEvaluator {
    public static func evaluate(
        bundleID: String,
        displayName: String,
        hasInput: Bool,
        hasOutput: Bool,
        activeDurationSeconds: TimeInterval,
        calendarOverlap: Bool,
        browserMatch: BrowserServiceMatch?,
        windowTitleMatch: WindowTitleMatch?,
        registry: MeetingTargetRegistryDocument
    ) -> HeuristicEvaluationResult {
        // P2 #9: Check explicit browser URL match BEFORE title-token suppression so a Meet/Zoom
        // call titled "YouTube ads sync" or "ChatGPT rollout" is never falsely suppressed.
        if let browserMatch {
            if isBrowserDomainExcluded(host: browserMatch.sanitizedHost, registry: registry) {
                return .suppress(reason: "known_non_target")
            }
            if browserMatch.pageState == .landingPage || browserMatch.pageState == .settings || browserMatch.pageState == .deviceTest {
                return .suppress(reason: "browser_non_meeting_page")
            }
            if browserMatch.hostCategory != "unknown" {
                if browserMatch.pageState == .joinedMeeting && hasInput && hasOutput && activeDurationSeconds >= 5 {
                    return .strongMatch(
                        targetID: browserMatch.targetID,
                        displayName: browserMatch.displayName,
                        serviceFamily: browserMatch.serviceFamily
                    )
                }
                if browserMatch.pageState == .joinedMeeting && hasInput && calendarOverlap && activeDurationSeconds >= 5 {
                    return .strongMatch(
                        targetID: browserMatch.targetID,
                        displayName: browserMatch.displayName,
                        serviceFamily: browserMatch.serviceFamily
                    )
                }
                if browserMatch.pageState == .joinedMeeting && hasOutput && calendarOverlap {
                    return .mediumHeuristic(
                        targetID: browserMatch.targetID,
                        displayName: browserMatch.displayName,
                        serviceFamily: browserMatch.serviceFamily
                    )
                }
                if hasInput && hasOutput && activeDurationSeconds >= 5 {
                    return .mediumHeuristic(
                        targetID: browserMatch.targetID,
                        displayName: browserMatch.displayName,
                        serviceFamily: browserMatch.serviceFamily
                    )
                }
                return .suppress(reason: "browser_audio_inactive")
            }
            if hasInput && hasOutput && activeDurationSeconds >= 5 {
                return .mediumHeuristic(
                    targetID: browserMatch.targetID,
                    displayName: browserMatch.sanitizedHost,
                    serviceFamily: nil
                )
            }
        }

        // Explicit non-target rules win before title-only & unknown heuristics.
        if let reason = nonTargetReason(
            bundleID: bundleID,
            displayName: displayName,
            windowTitleMatch: windowTitleMatch,
            registry: registry
        ) {
            return .suppress(reason: reason)
        }

        // Known service identified via window title alone: prompt safely without 8s auto-start.
        if let titleMatch = windowTitleMatch, let targetID = titleMatch.targetID, let serviceName = titleMatch.displayName {
            if hasInput && hasOutput && activeDurationSeconds >= 5 {
                return .mediumHeuristic(targetID: targetID, displayName: serviceName, serviceFamily: titleMatch.serviceFamily)
            }
        }

        // Unknown native or browser app: require duplex audio (input + output).
        guard hasInput && hasOutput else {
            return .suppress(reason: "missing_duplex_audio")
        }
        // P1 #4: calendar_assisted_* stays mediumHeuristic so it NEVER auto-starts via timeout
        // and always persists into customTargetRules / customTargetDisplayNames (visible in Settings).
        if calendarOverlap && activeDurationSeconds >= 5 {
            return .mediumHeuristic(
                targetID: "calendar_assisted_\(normalizedTargetKey(bundleID))",
                displayName: displayName,
                serviceFamily: windowTitleMatch?.serviceFamily
            )
        }
        if windowTitleMatch?.hasMeetingKeyword == true && activeDurationSeconds >= 8 {
            return .mediumHeuristic(
                targetID: "heuristic_\(normalizedTargetKey(bundleID))",
                displayName: displayName,
                serviceFamily: windowTitleMatch?.serviceFamily
            )
        }
        if !MeetingServiceCatalog.isBrowserBundleID(bundleID) && activeDurationSeconds >= 10 {
            return .mediumHeuristic(
                targetID: "heuristic_\(normalizedTargetKey(bundleID))",
                displayName: displayName,
                serviceFamily: nil
            )
        }
        return .suppress(reason: "insufficient_meeting_evidence")
    }

    private static func isBrowserDomainExcluded(host: String, registry: MeetingTargetRegistryDocument) -> Bool {
        let lowerHost = host.lowercased()
        guard !lowerHost.isEmpty else { return false }
        return registry.nonTargetRules.contains { rule in
            guard rule.platform == .browser || rule.platform == .crossPlatform,
                  rule.ruleKind == .displayNameToken else {
                return false
            }
            let value = rule.ruleValue.lowercased()
            guard !value.isEmpty else { return false }
            return lowerHost == value || lowerHost.hasSuffix("." + value)
        }
    }

    public static func nonTargetReason(
        bundleID: String,
        displayName: String,
        windowTitleMatch: WindowTitleMatch?,
        registry: MeetingTargetRegistryDocument
    ) -> String? {
        if windowTitleMatch?.isNonTarget == true {
            return windowTitleMatch?.nonTargetReason ?? "known_non_target"
        }
        let lowerBundle = bundleID.lowercased()
        let lowerName = displayName.lowercased()
        for rule in registry.nonTargetRules where rule.platform == .macos || rule.platform == .crossPlatform {
            let value = rule.ruleValue.lowercased()
            switch rule.ruleKind {
            case .bundleID:
                if lowerBundle == value { return rule.reasonCode }
            case .bundlePrefix:
                if lowerBundle.hasPrefix(value) { return rule.reasonCode }
            case .displayNameToken:
                if lowerName.contains(value) { return rule.reasonCode }
            case .category:
                continue
            case .windowsProcessName, .browserServiceFamily:
                continue
            }
        }
        if lowerBundle.contains("krisp") || lowerName.contains("krisp") {
            return "audio_utility"
        }
        if lowerBundle.hasPrefix("com.apple.") && !lowerBundle.contains("facetime") && !MeetingServiceCatalog.isBrowserBundleID(bundleID) && !MeetingServiceCatalog.isPWABundleID(bundleID) {
            return "system_service"
        }
        return nil
    }

    public static func normalizedTargetKey(_ raw: String) -> String {
        let lower = raw.lowercased()
        let mapped = lower.unicodeScalars.map { scalar -> Character in
            let v = scalar.value
            if (97...122).contains(v) || (48...57).contains(v) || v == 95 || v == 45 {
                return Character(scalar)
            }
            return "_"
        }
        return String(String(mapped).prefix(60))
    }
}
