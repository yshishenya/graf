(() => {
  const loadI18nCatalog = () => {
    try {
      if (window.__GRAF_I18N__ && typeof window.__GRAF_I18N__ === "object") {
        return window.__GRAF_I18N__;
      }
      const node = document.getElementById("graf-i18n");
      if (node && node.textContent) return JSON.parse(node.textContent);
    } catch { /* Fallback to empty catalog. */ }
    return {};
  };
  const catalog = loadI18nCatalog();
  const activeLocale = () =>
    document.querySelector('meta[name="graf-locale"]')?.content?.trim() ||
    document.documentElement.dataset.locale ||
    (document.documentElement.lang?.toLowerCase().startsWith("en") ? "en-US" : "ru-RU");
  const isEnglish = () => activeLocale().toLowerCase().startsWith("en");
  const grafT = (key, vars = null, fallback = null) => {
    let text = Object.prototype.hasOwnProperty.call(catalog, key)
      ? catalog[key]
      : (fallback !== null ? fallback : key);
    if (vars && typeof text === "string") {
      for (const [k, v] of Object.entries(vars)) {
        text = text.replaceAll(`{${k}}`, String(v ?? ""));
      }
    }
    return text;
  };
  const grafPlural = (count, ruForms, enForms) => {
    const n = Math.abs(Math.trunc(Number(count) || 0));
    if (isEnglish()) return n === 1 ? enForms[0] : enForms[1];
    const mod100 = n % 100;
    const mod10 = n % 10;
    if (mod100 >= 11 && mod100 <= 14) return ruForms[2];
    if (mod10 === 1) return ruForms[0];
    if (mod10 >= 2 && mod10 <= 4) return ruForms[1];
    return ruForms[2];
  };
  window.GRAF_I18N = { catalog, locale: activeLocale, isEnglish, t: grafT, plural: grafPlural };
  window.grafT = grafT;

  const validTimezone = (value) => {
    try { new Intl.DateTimeFormat("ru-RU", { timeZone: value }).format(); return value; }
    catch { return "UTC"; }
  };
  const preferred = document.querySelector('meta[name="graf-time-preferred"]')?.content?.trim() || "";
  let timezone = preferred ? validTimezone(preferred) : Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const format = (value, { dateOnly = false, timeOnly = false, showZone = false, timeZone = timezone } = {}) => {
    const en = isEnglish();
    const emptyDate = en ? "No date" : "Без даты";
    if (value == null || value === "") return emptyDate;
    // Calendar dates have no instant and must never shift across time zones.
    if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
      const [y, m, d] = value.split("-");
      return en ? `${m}/${d}/${y}` : `${d}.${m}.${y}`;
    }
    const normalized = typeof value === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(value)
      ? `${value}Z` : value;
    const instant = new Date(normalized);
    if (!Number.isFinite(instant.getTime())) return emptyDate;
    const zone = validTimezone(timeZone);
    const parts = Object.fromEntries(new Intl.DateTimeFormat(en ? "en-US" : "ru-RU", {
      timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(instant).map(({ type, value: part }) => [type, part]));
    const day = en ? `${parts.month}/${parts.day}/${parts.year}` : `${parts.day}.${parts.month}.${parts.year}`;
    const time = `${parts.hour}:${parts.minute}`;
    const label = dateOnly ? day : timeOnly ? time : `${day}, ${time}`;
    if (!showZone && zone !== "UTC") return label;
    const offset = new Intl.DateTimeFormat("en-US", { timeZone: zone, timeZoneName: "longOffset" })
      .formatToParts(instant).find(part => part.type === "timeZoneName").value.replace("GMT", "UTC").replace(/^UTC[+-]00:00$/, "UTC");
    return `${label} (${offset})`;
  };
  const formatDuration = (value) => {
    const en = isEnglish();
    const h = en ? "h" : "ч";
    const m = en ? "min" : "мин";
    const s = en ? "s" : "с";
    const total = Math.max(0, Math.floor(Number(value) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor(total / 60) % 60;
    if (hours) return `${hours} ${h}${minutes ? ` ${minutes} ${m}` : ""}`;
    return minutes ? `${minutes} ${m}` : `${total} ${s}`;
  };
  window.GRAFTime = { timezone, format, formatDuration };
  const hydrate = () => {
    document.querySelectorAll("[data-user-datetime]").forEach((element) => {
      const value = element.getAttribute("datetime");
      element.textContent = format(value, { showZone: element.dataset.showZone === "true" });
      element.title = format(value, { showZone: true });
    });
    document.querySelectorAll("[data-user-timezone]").forEach((element) => {
      element.textContent = timezone;
    });
  };
  window.GRAFTime.setTimezone = (value) => {
    timezone = validTimezone(value); window.GRAFTime.timezone = timezone; hydrate();
  };
  document.addEventListener("DOMContentLoaded", hydrate);
  document.addEventListener("htmx:afterSwap", hydrate);
  window.addEventListener("pageshow", hydrate);

  if (preferred) {
    // An account selection owns presentation; device cookies must never replace it.
    try { sessionStorage.removeItem("graf-time-reload"); } catch { /* Storage is optional. */ }
    return;
  }
  const serverZone = document.querySelector('meta[name="graf-timezone"]')?.content;
  const reloadAllowed = document.querySelector('meta[name="graf-time-reload"]')?.content === "true";
  const cookie = `graf_timezone=${timezone}`;
  if (serverZone !== timezone) {
    let saved = false;
    try {
      document.cookie = `${cookie}; Path=/; SameSite=Lax; Max-Age=31536000${location.protocol === "https:" ? "; Secure" : ""}`;
      saved = document.cookie.split(";").some((part) => part.trim() === cookie);
    } catch { /* Cookie access can be disabled in an embedded browser. */ }
    if (!saved) {
      // Search and generated titles stay in the server zone when it cannot receive ours.
      timezone = serverZone || "UTC";
      window.GRAFTime.timezone = timezone;
    }
    // Do not replay POST, auth callbacks or actions; server explicitly permits read-only pages.
    if (saved && reloadAllowed) {
      try {
        const key = "graf-time-reload";
        const target = `${location.href}|${timezone}`;
        if (sessionStorage.getItem(key) !== target) {
          sessionStorage.setItem(key, target);
          location.replace(location.href);
        } else {
          timezone = serverZone || "UTC";
          window.GRAFTime.timezone = timezone;
        }
      } catch {
        // Blocked browser storage: keep the same zone as server search and titles.
        timezone = serverZone || "UTC";
        window.GRAFTime.timezone = timezone;
      }
    }
  } else {
    try { sessionStorage.removeItem("graf-time-reload"); } catch { /* Storage is optional. */ }
  }
})();
