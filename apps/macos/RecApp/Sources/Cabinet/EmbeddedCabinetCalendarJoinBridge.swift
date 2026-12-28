import Foundation
import TwoBrainRecShared
#if canImport(WebKit)
import WebKit
#endif

@MainActor
final class EmbeddedCabinetCalendarJoinBridge {
    struct Request: Equatable {
        let eventID: UUID
        let requestID: UUID
        static func parse(_ body: Any) -> Request? {
            guard let body = body as? [String: String], Set(body.keys) == ["action", "eventId", "requestId"],
                  body["action"] == "joinCalendarEvent", let event = body["eventId"].flatMap(UUID.init(uuidString:)),
                  let request = body["requestId"].flatMap(UUID.init(uuidString:)) else { return nil }
            return Request(eventID: event, requestID: request)
        }
    }
    static let handlerName = "grafCalendarJoin"
    #if canImport(WebKit)
    static let contentWorld = WKContentWorld.world(name: "GRAFCalendarJoin")
    #endif
    private var task: Task<Void, Never>?
    private var activeID: UUID?

    /// A trusted request is already pending in the isolated page script and needs a terminal reply.
    static func checkReadiness(isReady: Bool, reject: () -> Void) -> Bool {
        guard isReady else { reject(); return false }
        return true
    }

    func invalidate() { activeID = nil; task?.cancel(); task = nil }

    func join(_ request: Request,
              resolve: @escaping @Sendable (UUID) async throws -> URL,
              isCurrent: @escaping @MainActor () -> Bool,
              open: @escaping @MainActor (URL) async -> Bool,
              reply: @escaping @MainActor (String) -> Void) {
        guard activeID == nil, isCurrent() else { reply("cancelled"); return }
        activeID = request.requestID
        reply("resolving")
        task = Task { [weak self] in
            guard let self else { return }
            defer { if self.activeID == request.requestID { self.activeID = nil; self.task = nil } }
            let opened = await CalendarMeetingOpener.resolveAndOpen(eventID: request.eventID,
                resolve: resolve,
                isCurrent: { self.activeID == request.requestID && isCurrent() },
                open: { url in reply("opening"); return await open(url) })
            guard !Task.isCancelled, self.activeID == request.requestID else { return }
            reply(isCurrent() ? (opened ? "handed_off" : "failed") : "cancelled")
        }
    }

    private static func jsonLiteral(_ object: Any) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]),
              let raw = String(data: data, encoding: .utf8) else {
            return "{}"
        }
        return raw
            .replacingOccurrences(of: "</", with: "<\\/")
            .replacingOccurrences(of: "\u{2028}", with: "\\u2028")
            .replacingOccurrences(of: "\u{2029}", with: "\\u2029")
    }

    static var documentScript: String {
        let messagesJSON = jsonLiteral([
            "ru": [
                "resolving": GrafL10n.tr("calendar.openingAction", locale: .ru),
                "opening": GrafL10n.tr("calendar.openingAction", locale: .ru),
                "handed_off": GrafL10n.tr("webview.calendarJoin.handedOff", locale: .ru),
                "failed": GrafL10n.tr("webview.calendarJoin.failed", locale: .ru),
                "cancelled": GrafL10n.tr("webview.calendarJoin.cancelled", locale: .ru),
            ],
            "en": [
                "resolving": GrafL10n.tr("calendar.openingAction", locale: .en),
                "opening": GrafL10n.tr("calendar.openingAction", locale: .en),
                "handed_off": GrafL10n.tr("webview.calendarJoin.handedOff", locale: .en),
                "failed": GrafL10n.tr("webview.calendarJoin.failed", locale: .en),
                "cancelled": GrafL10n.tr("webview.calendarJoin.cancelled", locale: .en),
            ],
        ])
        let fallbackLang = GrafL10n.currentLocale.languageCode
        return """
        (() => {
          if (window.GRAFCalendarJoin) return;
          const pending = new Map();
          const messagesByLang = \(messagesJSON);
          const resolveLang = () => {
            const raw = (document.querySelector('meta[name="graf-locale"]')?.content
              || document.documentElement?.getAttribute('data-locale')
              || document.documentElement?.getAttribute('lang')
              || '\(fallbackLang)').toLowerCase();
            return raw.startsWith('en') ? 'en' : 'ru';
          };
          const render = item => {
            document.querySelectorAll(`[data-calendar-join="${item.eventId}"]`).forEach(button => {
            let status=button.parentElement.querySelector('[data-calendar-join-status]');
            if (!status) {status=document.createElement('span');status.dataset.calendarJoinStatus='';status.setAttribute('role','status');button.after(status);}
            const messages=messagesByLang[resolveLang()] || messagesByLang.ru;
            const message=messages[item.state] || messages.failed;
            if(status.textContent!==message) status.textContent=message;
            if(['resolving','opening'].includes(item.state)) button.setAttribute('aria-disabled','true');
            else button.removeAttribute('aria-disabled');
            });
          };
          window.GRAFCalendarJoin = { reply(id, state) {
            const item = pending.get(id); if (!item) return;
            item.state=state;render(item);
            if (!['resolving','opening'].includes(state)) pending.delete(id);
          }};
          new MutationObserver(()=>pending.forEach(render)).observe(document.documentElement,{childList:true,subtree:true});
          document.addEventListener('click', event => {
            const button = event.target.closest?.('[data-calendar-join]');
            if (!button || !event.isTrusted || !window.webkit?.messageHandlers?.grafCalendarJoin) return;
            event.preventDefault();
            if (button.getAttribute('aria-disabled') === 'true' || pending.size) return;
            const eventId = button.dataset.calendarJoin;
            if (!/^[0-9a-f-]{36}$/i.test(eventId)) return;
            let status = button.parentElement.querySelector('[data-calendar-join-status]');
            if (!status) { status=document.createElement('span'); status.setAttribute('role','status'); status.dataset.calendarJoinStatus=''; button.after(status); }
            const requestId = crypto.randomUUID();
            pending.set(requestId, {eventId,state:'resolving'}); render(pending.get(requestId));
            window.webkit.messageHandlers.grafCalendarJoin.postMessage({action:'joinCalendarEvent',eventId,requestId});
          }, true);
        })();
        """
    }
}
