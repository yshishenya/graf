import test from "node:test";
import assert from "node:assert/strict";
import {
  buildSafeBridgeEvent,
  classifyMicMuteFromControl,
  classifyPath,
  isKnownMeetingHost,
  normalizeMicMuteState,
  sanitizeTitle
} from "./classifier.js";

test("recognizes global, Russian VKS and self-hosted domains", () => {
  assert.equal(isKnownMeetingHost("meet.google.com"), true);
  assert.equal(isKnownMeetingHost("telemost.yandex.ru"), true);
  assert.equal(isKnownMeetingHost("talk.kontur.ru"), true);
  assert.equal(isKnownMeetingHost("my.mts-link.ru"), true);
  assert.equal(isKnownMeetingHost("dion.vc"), true);
  assert.equal(isKnownMeetingHost("example.com"), false);
});

test("strips query params, fragments and unsafe titles", () => {
  const event = buildSafeBridgeEvent({
    browser: "yandex_browser",
    tabId: 42,
    rawUrl: "https://telemost.yandex.ru/j/123456?pwd=secret_value#token=abc",
    title: "(2) Планерка команды — Яндекс Телемост",
    micActive: true,
    audible: true
  });
  assert.ok(event);
  assert.equal(event.origin, "https://telemost.yandex.ru");
  assert.equal(event.pathClass, "meeting_room");
  assert.equal(event.pageState, "joined_meeting");
  assert.equal(event.sanitizedTitle, "Планерка команды");
  assert.equal(JSON.stringify(event).includes("secret_value"), false);
  assert.equal(JSON.stringify(event).includes("token=abc"), false);
});

test("rejects Google Meet room codes and secret titles", () => {
  assert.equal(sanitizeTitle("Meet - abc-defg-hij"), null);
  assert.equal(sanitizeTitle("Call with pwd=12345"), null);
  assert.equal(sanitizeTitle("Invite user@example.com"), null);
  assert.equal(sanitizeTitle("Meet - Q4 Product Planning"), "Q4 Product Planning");
});

test("classifies landing and settings separately from rooms", () => {
  assert.equal(classifyPath("/"), "landing");
  assert.equal(classifyPath("/pricing"), "landing");
  assert.equal(classifyPath("/settings/audio"), "settings");
  assert.equal(classifyPath("/j/12345678"), "meeting_room");
});

test("ignores unknown non-call pages including audible YouTube tabs, reports meeting rooms", () => {
  assert.equal(buildSafeBridgeEvent({ tabId: 1, rawUrl: "https://example.com/blog/post", micActive: false, audible: true }), null);
  assert.equal(buildSafeBridgeEvent({ tabId: 3, rawUrl: "https://youtube.com/watch?v=123", micActive: true, audible: true }), null);
  const unknown = buildSafeBridgeEvent({ tabId: 2, rawUrl: "https://corp.example.org/meet/weekly", title: "Weekly Sync", micActive: true, audible: true });
  assert.ok(unknown);
  assert.equal(unknown.origin, "https://corp.example.org");
  assert.equal(unknown.pageState, "joined_meeting");
  assert.equal(unknown.sanitizedTitle, "Weekly Sync");
});

test("rejects http:// origins and tracks 3-state micMuteState safely", () => {
  assert.equal(buildSafeBridgeEvent({ tabId: 9, rawUrl: "http://meet.google.com/abc-defg-hij", micActive: true }), null);

  assert.equal(classifyMicMuteFromControl({ label: "Turn on microphone" }), "muted");
  assert.equal(classifyMicMuteFromControl({ label: "Включить микрофон" }), "muted");
  assert.equal(classifyMicMuteFromControl({ label: "Turn off microphone" }), "unmuted");
  assert.equal(classifyMicMuteFromControl({ label: "Выключить микрофон" }), "unmuted");
  assert.equal(classifyMicMuteFromControl({ label: "Microphone", ariaPressed: "true" }), "muted");
  assert.equal(classifyMicMuteFromControl({ label: "Микрофон", dataIsMuted: "false" }), "unmuted");
  assert.equal(normalizeMicMuteState("invalid_state"), "unknown");

  const muted = buildSafeBridgeEvent({
    tabId: 10,
    rawUrl: "https://meet.google.com/abc-defg-hij",
    pageState: "joined_meeting",
    micActive: true,
    micMuteState: "muted",
    audible: true
  });
  assert.equal(muted.micMuteState, "muted");
  assert.equal(muted.micActive, false);

  const lobby = buildSafeBridgeEvent({
    tabId: 10,
    rawUrl: "https://meet.google.com/abc-defg-hij",
    pageState: "waiting_room",
    micActive: true,
    micMuteState: "muted",
    audible: true
  });
  assert.equal(lobby.micMuteState, "unknown");
  assert.equal(lobby.micActive, false);
});
