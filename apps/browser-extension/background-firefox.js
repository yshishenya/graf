// Classic MV2 background script for Firefox (uses globalThis.GRAFClassifier).
const runtimeApi = typeof browser !== "undefined" ? browser : chrome;
const NATIVE_HOST_NAME = "pro.2brain.graf.bridge";

function sendEvent(payload) {
  if (!payload) return;
  try {
    runtimeApi.runtime.sendNativeMessage(NATIVE_HOST_NAME, payload, () => {
      void runtimeApi.runtime.lastError;
    });
  } catch {
    // Desktop bridge unavailable.
  }
}

const probeStateByTab = new Map();

function originFromUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "https:" ? "https://" + parsed.hostname.toLowerCase() : null;
  } catch {
    return null;
  }
}

runtimeApi.runtime.onMessage.addListener((message, sender) => {
  if (!message || message.type !== "graf_meeting_probe" || !sender?.tab) return;
  const tab = sender.tab;
  const event = globalThis.GRAFClassifier.buildSafeBridgeEvent({
    browser: "firefox",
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
  sendEvent(globalThis.GRAFClassifier.buildSafeBridgeEvent({
    browser: "firefox",
    tabId,
    rawUrl: tab.url || "",
    title: tab.title || "",
    pageState: preserveProbe ? saved.pageState : null,
    micActive: preserveProbe ? saved.micActive : false,
    micMuteState: preserveProbe ? saved.micMuteState : "unknown",
    audible: Boolean(tab.audible)
  }));
});

runtimeApi.tabs.onRemoved.addListener((tabId) => {
  probeStateByTab.delete(tabId);
  sendEvent({
    version: 1,
    browser: "firefox",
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
