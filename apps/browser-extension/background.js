import { buildSafeBridgeEvent } from "./classifier.js";

const NATIVE_HOST_NAME = "pro.2brain.graf.bridge";
const runtimeApi = typeof browser !== "undefined" ? browser : chrome;

let detectedBrowser = null;
const probeStateByTab = new Map();

function detectBrowserName() {
  if (detectedBrowser) return detectedBrowser;
  const brands = navigator.userAgentData?.brands || [];
  if (brands.some((b) => String(b.brand || "").toLowerCase().includes("brave"))) {
    detectedBrowser = "brave";
    return detectedBrowser;
  }
  const ua = (navigator.userAgent || "").toLowerCase();
  if (ua.includes("yabrowser")) return "yandex_browser";
  if (ua.includes("brave")) return "brave";
  if (ua.includes("edg/")) return "edge";
  if (ua.includes("opr/") || ua.includes("opera")) return "opera";
  if (ua.includes("vivaldi")) return "vivaldi";
  if (ua.includes("firefox")) return "firefox";
  if (ua.includes("chrome")) return "chrome";
  return "chromium";
}

if (typeof navigator !== "undefined" && navigator.brave && typeof navigator.brave.isBrave === "function") {
  Promise.resolve(navigator.brave.isBrave()).then((isBrave) => {
    if (isBrave) detectedBrowser = "brave";
  }).catch(() => {});
}

function sendEvent(payload) {
  if (!payload) return;
  try {
    runtimeApi.runtime.sendNativeMessage(NATIVE_HOST_NAME, payload, () => {
      void runtimeApi.runtime.lastError;
    });
  } catch {
    // Desktop bridge not installed or not running.
  }
}

function originFromUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "https:" ? `https://${parsed.hostname.toLowerCase()}` : null;
  } catch {
    return null;
  }
}

runtimeApi.runtime.onMessage.addListener((message, sender) => {
  if (!message || message.type !== "graf_meeting_probe" || !sender?.tab) return;
  const tab = sender.tab;
  const event = buildSafeBridgeEvent({
    browser: detectBrowserName(),
    tabId: tab.id,
    rawUrl: message.url || tab.url || "",
    title: message.title || tab.title || "",
    pageState: message.pageState || null,
    micActive: Boolean(message.micActive),
    micMuteState: message.micMuteState || "unknown",
    audible: Boolean(tab.audible)
  });
  if (event) {
    if (event.pageState === "unknown" || event.pageState === "landing_page") {
      probeStateByTab.delete(tab.id);
    } else {
      probeStateByTab.set(tab.id, {
        origin: event.origin,
        pageState: event.pageState,
        micActive: event.micActive,
        micMuteState: event.micMuteState
      });
    }
  }
  sendEvent(event);
});

runtimeApi.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.audible === undefined && !changeInfo.title && changeInfo.status !== "complete") return;
  const currentOrigin = originFromUrl(tab.url || "");
  const saved = probeStateByTab.get(tabId);
  const preserveProbe = Boolean(saved && currentOrigin && saved.origin === currentOrigin);
  if (saved && currentOrigin && saved.origin !== currentOrigin) {
    probeStateByTab.delete(tabId);
  }
  // Never conflate tab.audible with micActive/micMuteState; preserve last same-origin DOM probe state.
  const event = buildSafeBridgeEvent({
    browser: detectBrowserName(),
    tabId,
    rawUrl: tab.url || "",
    title: tab.title || "",
    pageState: preserveProbe ? saved.pageState : null,
    micActive: preserveProbe ? saved.micActive : false,
    micMuteState: preserveProbe ? saved.micMuteState : "unknown",
    audible: Boolean(tab.audible)
  });
  sendEvent(event);
});

runtimeApi.tabs.onRemoved.addListener((tabId) => {
  probeStateByTab.delete(tabId);
  sendEvent({
    version: 1,
    browser: detectBrowserName(),
    tabId: String(tabId),
    origin: "https://closed.invalid",
    pathClass: "page",
    pageState: "unknown",
    sanitizedTitle: null,
    micActive: false,
    micMuteState: "unknown",
    audible: false,
    observedAt: new Date().toISOString()
  });
});
