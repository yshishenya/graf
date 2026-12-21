// Pure metadata classifier & sanitizer shared by background worker and Node tests.
export const KNOWN_MEETING_HOSTS = [
  "meet.google.com",
  "telemost.yandex.ru",
  "telemost.yandex.com",
  "zoom.us",
  "zoom.com",
  "teams.microsoft.com",
  "teams.live.com",
  "webex.com",
  "talk.kontur.ru",
  "ktalk.ru",
  "mts-link.ru",
  "webinar.ru",
  "trueconf.ru",
  "trueconf.com",
  "trueconf.online",
  "jazz.sber.ru",
  "jazz.sberbank.ru",
  "salutejazz.ru",
  "calls.vk.com",
  "sferum.ru",
  "dion.vc",
  "iva.ru",
  "ivcs.su",
  "vkurse.ru",
  "vinteo.com",
  "vinteo.ru",
  "videomost.com",
  "videomost.ru",
  "express.ms",
  "pachca.com",
  "pruffme.com",
  "meet.jit.si",
  "8x8.vc",
  "bigbluebutton.org",
  "call.element.io",
  "whereby.com",
  "daily.co",
  "meet.livekit.io",
  "gather.town",
  "app.slack.com",
  "discord.com",
  "web.telegram.org",
  "web.whatsapp.com",
  "bitrix24.ru",
  "bitrix24.com",
  "bitrix24.net"
];

const EXCLUDED_PATH_PREFIXES = [
  "/pricing", "/tariffs", "/about", "/blog", "/docs", "/support",
  "/download", "/downloads", "/login", "/signin", "/signup", "/register"
];

const ROOM_PATH_TOKENS = [
  "/meet/", "/meeting/", "/room/", "/rooms/", "/call/", "/calls/",
  "/j/", "/join/", "/conf/", "/conference/", "/webinar/",
  "/huddle/", "/html5client/", "/index.php/call/", "/wc/", "/v2/join/"
];

const UNSAFE_TITLE_RE = /(https?:\/\/|file:\/\/|ftp:\/\/|mailto:|wss?:\/\/|www\.|token=|api_key=|x-amz-|pwd=|passcode|password|bearer |secret|@|sk-[a-z0-9_-]{8,}|(^|[^a-z0-9])[a-z]:\\|\/users\/|\/home\/|[\u2028\u2029])/i;
const MEET_CODE_RE = /^[a-z]{3}-[a-z]{4}-[a-z]{3}$/i;
const MIC_MUTE_STATES = new Set(["muted", "unmuted", "unknown"]);
const UNMUTE_MIC_RE = /(turn on microphone|unmute microphone|^unmute$|enable microphone|включить микрофон|вкл\.?\s*микрофон|размьютить)/i;
const MUTE_MIC_RE = /(turn off microphone|mute microphone|^mute$|disable microphone|выключить микрофон|отключить микрофон|выкл\.?\s*микрофон|замьютить)/i;
const NEUTRAL_MIC_RE = /(microphone|микрофон)/i;

export function normalizeMicMuteState(value) {
  const normalized = String(value || "").toLowerCase();
  return MIC_MUTE_STATES.has(normalized) ? normalized : "unknown";
}

export function classifyMicMuteFromControl({ label = "", ariaPressed = null, dataIsMuted = null } = {}) {
  const text = String(label || "").trim();
  if (!text) return "unknown";
  if (UNMUTE_MIC_RE.test(text)) return "muted";
  if (MUTE_MIC_RE.test(text)) return "unmuted";
  if (NEUTRAL_MIC_RE.test(text)) {
    if (dataIsMuted === "true" || dataIsMuted === true) return "muted";
    if (dataIsMuted === "false" || dataIsMuted === false) return "unmuted";
    if (ariaPressed === "true" || ariaPressed === true) return "muted";
    if (ariaPressed === "false" || ariaPressed === false) return "unmuted";
  }
  return "unknown";
}

export function classifyPath(pathname = "/") {
  const lower = String(pathname || "/").toLowerCase();
  if (EXCLUDED_PATH_PREFIXES.some((prefix) => lower.startsWith(prefix))) {
    return "landing";
  }
  if (lower.includes("/settings") || lower.includes("/preferences")) {
    return "settings";
  }
  if (lower === "/" || lower.length < 2) {
    return "landing";
  }
  if (ROOM_PATH_TOKENS.some((token) => lower.includes(token))) {
    return "meeting_room";
  }
  return "page";
}

export function isKnownMeetingHost(hostname = "") {
  const host = String(hostname || "").toLowerCase().replace(/\.$/, "");
  return KNOWN_MEETING_HOSTS.some((domain) => host === domain || host.endsWith(`.${domain}`));
}

export function sanitizeTitle(rawTitle) {
  if (typeof rawTitle !== "string") return null;
  let cleaned = rawTitle.replace(/[\u0000-\u001f\u007f]/g, "").trim();
  cleaned = cleaned.replace(/^[\(\[]\d+[\)\]]\s+/, "");
  const suffixes = [
    " - Google Meet", " — Google Meet", " — Яндекс Телемост", " - Яндекс Телемост",
    " | Microsoft Teams", " - Microsoft Teams", " - Zoom", " | Zoom",
    " — Контур.Толк", " - Kontur.Talk", " — МТС Линк", " - MTS Link",
    " — TrueConf", " - TrueConf", " — SaluteJazz", " - SaluteJazz",
    " | Jitsi Meet", " - Jitsi Meet", " - Pruffme", " — Pruffme",
    " - Webex", " | Webex", " - Discord", " - Slack"
  ];
  for (const suffix of suffixes) {
    if (cleaned.endsWith(suffix)) {
      cleaned = cleaned.slice(0, -suffix.length).trim();
      break;
    }
  }
  cleaned = cleaned.replace(/^(Meet|Google Meet|Телемост)\s*[-–—]\s+/i, "").trim();
  if (cleaned.length < 2 || MEET_CODE_RE.test(cleaned) || UNSAFE_TITLE_RE.test(cleaned)) {
    return null;
  }
  return cleaned.slice(0, 200);
}

/**
 * Build a strictly privacy-safe Native Messaging payload with zero query strings,
 * fragments, credentials, cookies, or page contents. Never forwards arbitrary non-meeting tabs.
 */
export function buildSafeBridgeEvent({
  browser = "chromium",
  tabId,
  rawUrl,
  title = null,
  pageState = null,
  micActive = false,
  micMuteState = "unknown",
  audible = false,
  observedAt = new Date().toISOString()
}) {
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return null;
  }
  // Manifests are HTTPS-only; never accept http:// origins or credentials.
  if (parsed.protocol !== "https:") {
    return null;
  }
  if (parsed.username || parsed.password || !parsed.hostname.includes(".")) {
    return null;
  }
  const host = parsed.hostname.toLowerCase();
  const pathClass = classifyPath(parsed.pathname);
  const known = isKnownMeetingHost(host);
  // Only report known meeting hosts or explicit meeting room paths; never leak ordinary audible tabs.
  if (!known && pathClass !== "meeting_room") {
    return null;
  }
  const resolvedState = pageState || (
    pathClass === "landing" || pathClass === "settings"
      ? "landing_page"
      : micActive || (known && pathClass === "meeting_room" && audible)
        ? "joined_meeting"
        : known && pathClass === "meeting_room"
          ? "join_page"
          : "unknown"
  );
  const safeMuteState = resolvedState === "joined_meeting" ? normalizeMicMuteState(micMuteState) : "unknown";
  const safeMicActive = resolvedState === "joined_meeting" && (safeMuteState === "unmuted" || (safeMuteState === "unknown" && Boolean(micActive)));
  return {
    version: 1,
    browser: String(browser).toLowerCase().replace(/[^a-z0-9_.-]/g, "").slice(0, 64) || "chromium",
    tabId: String(tabId ?? "").replace(/[^A-Za-z0-9_.:-]/g, "").slice(0, 80),
    origin: `https://${host}`,
    pathClass,
    pageState: resolvedState,
    sanitizedTitle: sanitizeTitle(title),
    micActive: safeMicActive,
    micMuteState: safeMuteState,
    audible: Boolean(audible),
    observedAt
  };
}
