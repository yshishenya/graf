// Classic (non-ESM) wrapper for Firefox MV2 manifest.
(function (global) {
  const HOSTS = [
    "meet.google.com", "telemost.yandex.ru", "telemost.yandex.com", "zoom.us", "zoom.com",
    "teams.microsoft.com", "teams.live.com", "webex.com", "talk.kontur.ru", "ktalk.ru",
    "mts-link.ru", "webinar.ru", "trueconf.ru", "trueconf.com", "trueconf.online",
    "jazz.sber.ru", "jazz.sberbank.ru", "salutejazz.ru", "calls.vk.com", "sferum.ru",
    "dion.vc", "iva.ru", "ivcs.su", "vkurse.ru", "vinteo.com", "vinteo.ru",
    "videomost.com", "videomost.ru", "express.ms", "pachca.com", "pruffme.com",
    "meet.jit.si", "8x8.vc", "bigbluebutton.org", "call.element.io", "whereby.com",
    "daily.co", "meet.livekit.io", "gather.town", "app.slack.com", "discord.com",
    "web.telegram.org", "web.whatsapp.com", "bitrix24.ru", "bitrix24.com", "bitrix24.net"
  ];
  const EXCL = ["/pricing", "/tariffs", "/about", "/blog", "/docs", "/support", "/download", "/downloads", "/login", "/signin", "/signup", "/register"];
  const ROOM = ["/meet/", "/meeting/", "/room/", "/rooms/", "/call/", "/calls/", "/j/", "/join/", "/conf/", "/conference/", "/webinar/", "/huddle/", "/html5client/", "/index.php/call/", "/wc/", "/v2/join/"];
  const UNSAFE = /(https?:\/\/|file:\/\/|ftp:\/\/|mailto:|wss?:\/\/|www\.|token=|api_key=|x-amz-|pwd=|passcode|password|bearer |secret|@|sk-[a-z0-9_-]{8,}|(^|[^a-z0-9])[a-z]:\\|\/users\/|\/home\/|[\u2028\u2029])/i;
  const CODE = /^[a-z]{3}-[a-z]{4}-[a-z]{3}$/i;
  const MUTE_STATES = new Set(["muted", "unmuted", "unknown"]);
  function normMute(v) {
    const s = String(v || "").toLowerCase();
    return MUTE_STATES.has(s) ? s : "unknown";
  }

  function classifyPath(p) {
    const l = String(p || "/").toLowerCase();
    if (EXCL.some((x) => l.startsWith(x))) return "landing";
    if (l.includes("/settings") || l.includes("/preferences")) return "settings";
    if (l === "/" || l.length < 2) return "landing";
    if (ROOM.some((x) => l.includes(x))) return "meeting_room";
    return "page";
  }
  function isKnown(h) {
    const host = String(h || "").toLowerCase().replace(/\.$/, "");
    return HOSTS.some((d) => host === d || host.endsWith("." + d));
  }
  function sanitizeTitle(t) {
    if (typeof t !== "string") return null;
    let c = t.replace(/[\u0000-\u001f\u007f]/g, "").trim().replace(/^[\(\[]\d+[\)\]]\s+/, "");
    for (const s of [" - Google Meet", " — Google Meet", " — Яндекс Телемост", " - Яндекс Телемост", " | Microsoft Teams", " - Zoom", " — Контур.Толк", " — МТС Линк", " — TrueConf", " — SaluteJazz", " | Jitsi Meet", " - Pruffme"]) {
      if (c.endsWith(s)) { c = c.slice(0, -s.length).trim(); break; }
    }
    c = c.replace(/^(Meet|Google Meet|Телемост)\s*[-–—]\s+/i, "").trim();
    if (c.length < 2 || CODE.test(c) || UNSAFE.test(c)) return null;
    return c.slice(0, 200);
  }
  global.GRAFClassifier = {
    buildSafeBridgeEvent({ browser = "firefox", tabId, rawUrl, title = null, pageState = null, micActive = false, micMuteState = "unknown", audible = false, observedAt = new Date().toISOString() }) {
      let parsed; try { parsed = new URL(rawUrl); } catch { return null; }
      if (parsed.protocol !== "https:" || parsed.username || parsed.password || !parsed.hostname.includes(".")) return null;
      const host = parsed.hostname.toLowerCase();
      const pathClass = classifyPath(parsed.pathname);
      const known = isKnown(host);
      if (!known && pathClass !== "meeting_room") return null;
      const resolvedState = pageState || ((pathClass === "landing" || pathClass === "settings") ? "landing_page" : (micActive || (known && pathClass === "meeting_room" && audible)) ? "joined_meeting" : (known && pathClass === "meeting_room") ? "join_page" : "unknown");
      const safeMuteState = resolvedState === "joined_meeting" ? normMute(micMuteState) : "unknown";
      const safeMicActive = resolvedState === "joined_meeting" && (safeMuteState === "unmuted" || (safeMuteState === "unknown" && Boolean(micActive)));
      return {
        version: 1,
        browser: String(browser).toLowerCase().replace(/[^a-z0-9_.-]/g, "").slice(0, 64) || "firefox",
        tabId: String(tabId ?? "").replace(/[^A-Za-z0-9_.:-]/g, "").slice(0, 80),
        origin: "https://" + host,
        pathClass,
        pageState: resolvedState,
        sanitizedTitle: sanitizeTitle(title),
        micActive: safeMicActive,
        micMuteState: safeMuteState,
        audible: Boolean(audible),
        observedAt
      };
    }
  };
})(globalThis);
