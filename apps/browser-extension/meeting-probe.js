// Lightweight DOM probe: activates ONLY on known conferencing hosts or explicit meeting room paths
// so ordinary web pages incur zero polling, reflow, or text reads.
(() => {
  const HOST_HINTS = [
    "meet.google.com", "telemost.yandex.", "zoom.us", "zoom.com",
    "teams.microsoft.com", "teams.live.com", "webex.com", "talk.kontur.ru",
    "ktalk.ru", "mts-link.ru", "webinar.ru", "trueconf.", "jazz.sber",
    "salutejazz.ru", "calls.vk.com", "sferum.ru", "dion.vc", "iva.ru",
    "ivcs.su", "vkurse.ru", "vinteo.", "videomost.", "express.ms",
    "pachca.com", "pruffme.com", "meet.jit.si", "8x8.vc", "bigbluebutton",
    "call.element.io", "whereby.com", "daily.co", "meet.livekit.io",
    "gather.town", "app.slack.com", "bitrix24."
  ];
  const ROOM_PATH_RE = /\/(meet|meeting|room|rooms|call|calls|j|join|conf|conference|webinar|huddle|html5client|wc|v2\/join)\//i;
  const host = (location.hostname || "").toLowerCase();
  const isCandidate = HOST_HINTS.some((h) => host.includes(h)) || ROOM_PATH_RE.test(location.pathname || "/");
  if (!isCandidate) return;

  const LEAVE_BUTTON_RE = /(leave call|leave meeting|hang up|end call|покинуть встречу|завершить звонок|выйти из звонка|положить трубку)/i;
  const UNMUTE_BUTTON_RE = /(turn on microphone|unmute microphone|^unmute$|enable microphone|включить микрофон|вкл\.?\s*микрофон|размьютить)/i;
  const MUTE_BUTTON_RE = /(turn off microphone|mute microphone|^mute$|disable microphone|выключить микрофон|отключить микрофон|выкл\.?\s*микрофон|замьютить)/i;
  const NEUTRAL_MIC_RE = /(microphone|микрофон)/i;
  const LOBBY_RE = /(waiting room|ask to join|ready to join|зал ожидания|присоединиться к встрече|вы готовы присоединиться)/i;

  function detectState() {
    let joined = false;
    let micMuteState = "unknown";
    const buttons = document.querySelectorAll("button, [role='button']");
    for (const btn of buttons) {
      const ariaLabel = btn.getAttribute("aria-label") || "";
      const tooltip = btn.getAttribute("data-tooltip") || btn.getAttribute("title") || "";
      const text = btn.textContent || "";
      const label = `${ariaLabel} ${tooltip} ${text}`.trim();
      if (label.length === 0 || label.length > 100) continue;
      if (LEAVE_BUTTON_RE.test(label)) joined = true;
      if (micMuteState === "unknown") {
        if (UNMUTE_BUTTON_RE.test(label)) {
          micMuteState = "muted";
        } else if (MUTE_BUTTON_RE.test(label)) {
          micMuteState = "unmuted";
        } else if (NEUTRAL_MIC_RE.test(label)) {
          const isMutedAttr = btn.getAttribute("data-is-muted");
          const pressedAttr = btn.getAttribute("aria-pressed");
          if (isMutedAttr === "true" || pressedAttr === "true") {
            micMuteState = "muted";
          } else if (isMutedAttr === "false" || pressedAttr === "false") {
            micMuteState = "unmuted";
          }
        }
      }
      if (joined && micMuteState !== "unknown") break;
    }
    if (joined) {
      return {
        pageState: "joined_meeting",
        micMuteState,
        micActive: micMuteState === "unmuted"
      };
    }
    const headingSample = Array.from(document.querySelectorAll("h1, h2, [role='heading']"))
      .slice(0, 6)
      .map((el) => el.textContent || "")
      .join(" ")
      .slice(0, 500);
    if (LOBBY_RE.test(headingSample)) {
      return { pageState: "waiting_room", micMuteState: "unknown", micActive: false };
    }
    return { pageState: null, micMuteState: "unknown", micActive: false };
  }

  let lastKey = "";
  let lastSentAt = 0;
  const HEARTBEAT_MS = 10000;
  let debounceTimer = null;
  function report() {
    const state = detectState();
    const key = `${location.origin}|${location.pathname}|${document.title}|${state.pageState || ""}|${state.micMuteState}|${state.micActive}`;
    const now = Date.now();
    if (key === lastKey && now - lastSentAt < HEARTBEAT_MS) return;
    lastKey = key;
    lastSentAt = now;
    try {
      const api = typeof browser !== "undefined" ? browser : chrome;
      api.runtime.sendMessage({
        type: "graf_meeting_probe",
        url: `${location.origin}${location.pathname}`,
        title: document.title || "",
        pageState: state.pageState,
        micActive: state.micActive,
        micMuteState: state.micMuteState
      });
    } catch {
      // Ignore reloaded context cleanly.
    }
  }

  function scheduleReport() {
    if (debounceTimer !== null) return;
    debounceTimer = setTimeout(() => {
      debounceTimer = null;
      report();
    }, 120);
  }

  const timer = setInterval(report, 3000);
  let observer = null;
  if (typeof MutationObserver !== "undefined" && document.body) {
    observer = new MutationObserver(scheduleReport);
    observer.observe(document.body, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["aria-label", "aria-pressed", "data-is-muted", "data-tooltip", "title"]
    });
  }
  window.addEventListener("beforeunload", () => {
    clearInterval(timer);
    if (debounceTimer !== null) clearTimeout(debounceTimer);
    if (observer) observer.disconnect();
    try {
      const api = typeof browser !== "undefined" ? browser : chrome;
      api.runtime.sendMessage({
        type: "graf_meeting_probe",
        url: `${location.origin}${location.pathname}`,
        title: "",
        pageState: "unknown",
        micActive: false,
        micMuteState: "unknown"
      });
    } catch {
      // Ignore during unload.
    }
  });
  report();
})();
