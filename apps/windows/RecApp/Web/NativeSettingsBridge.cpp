#include "NativeSettingsBridge.h"
#include "../Support/AppStrings.h"
#include "../Contracts/JsonString.h"
#include <charconv>

namespace graf::windows::NativeSettingsBridge {
namespace {

// JSON string escaping for the reply. Only the characters JSON itself gives a
// meaning to are rewritten; UTF-8 is left as it is, so a target name in Russian
// reaches the page as the same text the page shows.
std::string escape(std::string_view value) {
    std::string result;
    result.reserve(value.size() + 8);
    for (const char character : value) {
        switch (character) {
        case '"': result += "\\\""; break;
        case '\\': result += "\\\\"; break;
        case '\n': result += "\\n"; break;
        case '\r': result += "\\r"; break;
        case '\t': result += "\\t"; break;
        default:
            if (static_cast<unsigned char>(character) < 0x20) {
                constexpr char digits[] = "0123456789abcdef";
                result += "\\u00";
                result += digits[(static_cast<unsigned char>(character) >> 4) & 0x0F];
                result += digits[static_cast<unsigned char>(character) & 0x0F];
            } else {
                result += character;
            }
        }
    }
    return result;
}

std::string quoteJson(std::string_view value) {
    std::string result = "\"";
    result += escape(value);
    result += "\"";
    return result;
}

} // namespace

std::optional<Action> actionFromToken(std::string_view token) noexcept {
    if (token == "read") return Action::read;
    if (token == "set") return Action::set;
    if (token == "setAll") return Action::setAll;
    if (token == "setMicrophone") return Action::setMicrophone;
    if (token == "openLocalCache") return Action::openLocalCache;
    return std::nullopt;
}

std::string_view actionToken(Action action) noexcept {
    switch (action) {
    case Action::read: return "read";
    case Action::set: return "set";
    case Action::setAll: return "setAll";
    case Action::setMicrophone: return "setMicrophone";
    case Action::openLocalCache: return "openLocalCache";
    }
    return "read";
}

bool isRule(std::string_view token) noexcept {
    return token == "always" || token == "ask" || token == "never";
}

namespace {

// The path of an address, and only if the address carries neither a query nor a
// fragment: those are not the documents the pages are bridged for.
std::optional<std::string_view> plainPath(std::string_view url) noexcept {
    const auto schemeEnd = url.find("://");
    if (schemeEnd == std::string_view::npos) return std::nullopt;
    const auto pathStart = url.find('/', schemeEnd + 3);
    if (pathStart == std::string_view::npos) return std::nullopt;
    const auto remainder = url.substr(pathStart);
    if (remainder.find('?') != std::string_view::npos) return std::nullopt;
    if (remainder.find('#') != std::string_view::npos) return std::nullopt;
    return remainder;
}

} // namespace

bool isRecordingSettingsRoute(std::string_view url) noexcept {
    const auto path = plainPath(url);
    return path && *path == "/desktop/settings/recording";
}

bool isNotificationSettingsRoute(std::string_view url) noexcept {
    const auto path = plainPath(url);
    return path && *path == "/desktop/settings/notifications";
}

bool isAgentsSettingsRoute(std::string_view url) noexcept {
    const auto schemeEnd = url.find("://");
    if (schemeEnd == std::string_view::npos) return false;
    const auto pathStart = url.find('/', schemeEnd + 3);
    if (pathStart == std::string_view::npos) return false;
    const auto remainder = url.substr(pathStart);
    if (remainder.find('#') != std::string_view::npos) return false;
    const auto queryPos = remainder.find('?');
    if (queryPos == std::string_view::npos) {
        return remainder == "/desktop/settings/agents";
    }
    if (remainder.substr(0, queryPos) != "/desktop/settings/agents") return false;
    const auto query = remainder.substr(queryPos + 1);
    return query == "result=revoked" || query == "result=not_found";
}

bool isSettingsRoute(std::string_view url) noexcept {
    return isRecordingSettingsRoute(url) || isNotificationSettingsRoute(url) || isAgentsSettingsRoute(url);
}

std::string settingsReply(const std::vector<Target>& targets) {
    return settingsReply(targets, std::nullopt, std::nullopt);
}

std::string settingsReply(const std::vector<Target>& targets,
                          const std::optional<MicrophoneSnapshot>& microphone,
                          const std::optional<LocalCacheSnapshot>& localCache) {
    const auto boolean = [](bool value) { return value ? "true" : "false"; };
    std::string result = "{\"version\":1,\"targets\":[";
    bool first = true;
    for (const auto& target : targets) {
        // A target that would not survive the page's validation is left out
        // rather than sent: the page discards the whole reply over one bad row,
        // and then the page would show nothing at all.
        if (target.id.empty() || !isRule(target.rule)) continue;
        if (!first) result += ",";
        first = false;
        result += "{\"id\":";
        result += quoteJson(target.id);
        result += ",\"name\":";
        result += quoteJson(target.name.empty() ? target.id : target.name);
        result += ",\"rule\":";
        result += quoteJson(target.rule);
        result += "}";
    }
    result += "]";
    if (microphone) {
        result += ",\"microphone\":{\"selectedID\":";
        result += quoteJson(microphone->selectedId);
        result += ",\"defaultLabel\":";
        result += quoteJson(microphone->defaultLabel.empty()
            ? AppStrings::TextUtf8(StringId::InspectorMicDefaultWindows)
            : std::string_view(microphone->defaultLabel));
        result += ",\"inputs\":[";
        bool firstInput = true;
        for (const auto& input : microphone->inputs) {
            if (input.id.empty()) continue;
            if (!firstInput) result += ",";
            firstInput = false;
            result += "{\"id\":";
            result += quoteJson(input.id);
            result += ",\"name\":";
            result += quoteJson(input.name.empty() ? input.id : input.name);
            result += "}";
        }
        result += "],\"status\":";
        result += microphone->status.empty() ? "null" : quoteJson(microphone->status);
        result += ",\"note\":";
        result += microphone->note.empty() ? "null" : quoteJson(microphone->note);
        result += ",\"disabled\":";
        result += boolean(microphone->disabled);
        result += "}";
    }
    if (localCache) {
        result += ",\"localCache\":{\"summary\":";
        result += quoteJson(localCache->summary);
        result += ",\"freeSpace\":";
        result += localCache->freeSpace.empty() ? "null" : quoteJson(localCache->freeSpace);
        result += ",\"warning\":";
        result += localCache->warning.empty() ? "null" : quoteJson(localCache->warning);
        result += ",\"canOpenManager\":";
        result += boolean(localCache->canOpenManager);
        result += "}";
    }
    result += "}";
    return result;
}

std::optional<RecordingRequest> parseRecordingRequest(std::string_view json, std::string_view currentNonce) {
    if (json.size() > 4096 || currentNonce.empty()) return std::nullopt;
    const auto fields = DesktopApiClient::jsonObjectFields(json);
    if (!fields) return std::nullopt;
    const auto value = [&](std::string_view key) -> std::string_view {
        const auto it = fields->find(key); return it == fields->end() ? std::string_view{} : it->second;
    };
    const auto decodeBounded = [](std::string_view raw, std::size_t maxDecodedBytes) -> std::optional<std::string> {
        if (raw.size() < 2 || raw.front() != '"' || raw.back() != '"') return std::nullopt;
        std::string decoded;
        if (!json_detail::decodeString(raw, maxDecodedBytes * 6 + 2, false, [&](char byte) {
                if (decoded.size() <= maxDecodedBytes) decoded += byte;
            })) {
            return std::nullopt;
        }
        if (decoded.size() > maxDecodedBytes) return std::nullopt;
        return decoded;
    };
    if (value("version") != "1" || value("nonce") != quoteJson(currentNonce)) return std::nullopt;
    const auto actionTokenText = decodeBounded(value("action"), 32);
    if (!actionTokenText) return std::nullopt;
    const auto action = actionFromToken(*actionTokenText);
    if (!action) return std::nullopt;
    RecordingRequest result;
    result.action = *action;
    if (*action == Action::read || *action == Action::openLocalCache) {
        return fields->size() == 3 ? std::optional<RecordingRequest>(result) : std::nullopt;
    }
    if (*action == Action::set) {
        if (fields->size() != 5) return std::nullopt;
        const auto targetId = decodeBounded(value("targetID"), 256);
        const auto rule = decodeBounded(value("rule"), 16);
        if (!targetId || targetId->empty() || !rule || !isRule(*rule)) return std::nullopt;
        result.targetId = *targetId;
        result.rule = *rule;
        return result;
    }
    if (*action == Action::setAll) {
        if (fields->size() != 4) return std::nullopt;
        const auto rule = decodeBounded(value("rule"), 16);
        if (!rule || !isRule(*rule)) return std::nullopt;
        result.rule = *rule;
        return result;
    }
    if (*action == Action::setMicrophone) {
        if (fields->size() != 4) return std::nullopt;
        const auto mic = decodeBounded(value("microphoneID"), 512);
        if (!mic) return std::nullopt;
        for (const char byte : *mic) {
            const auto ch = static_cast<unsigned char>(byte);
            if (ch < 0x20 || ch == 0x7F) return std::nullopt;
        }
        if (!mic->empty()) {
            const auto isSpace = [](char ch) {
                return ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n';
            };
            if (isSpace(mic->front()) || isSpace(mic->back())) return std::nullopt;
        }
        result.microphoneId = *mic;
        return result;
    }
    return std::nullopt;
}

std::optional<RecordingPayload> parseRecordingPayload(std::string_view json, std::string_view currentNonce) {
    if (json.size() > 8192) return std::nullopt;
    const auto fields = DesktopApiClient::jsonObjectFields(json);
    if (!fields || fields->size() != 3) return std::nullopt;
    const auto handler = fields->find("handler"), id = fields->find("requestId"), request = fields->find("request");
    if (handler == fields->end() || handler->second != "\"grafRecordingSettings\"" ||
        id == fields->end() || request == fields->end()) {
        return std::nullopt;
    }
    RecordingPayload result;
    const auto parsed = std::from_chars(id->second.data(), id->second.data() + id->second.size(), result.requestId);
    if (parsed.ec != std::errc{} || parsed.ptr != id->second.data() + id->second.size() ||
        result.requestId == 0 || result.requestId > 9007199254740991ULL) {
        return std::nullopt;
    }
    const auto inner = parseRecordingRequest(request->second, currentNonce);
    if (!inner) return std::nullopt;
    result.request = *inner;
    return result;
}

std::optional<NotificationRequest> parseNotificationRequest(std::string_view json, std::string_view currentNonce) {
    if (json.size() > 4096 || currentNonce.empty()) return std::nullopt;
    const auto fields = DesktopApiClient::jsonObjectFields(json);
    if (!fields) return std::nullopt;
    const auto value = [&](std::string_view key) -> std::string_view {
        const auto it = fields->find(key); return it == fields->end() ? std::string_view{} : it->second;
    };
    if (value("version") != "2" || value("nonce") != quoteJson(currentNonce)) return std::nullopt;
    NotificationRequest result;
    const auto action = value("action");
    if (action == "\"read\"") result.action = NotificationAction::read;
    else if (action == "\"test\"") result.action = NotificationAction::test;
    else if (action == "\"set\"") result.action = NotificationAction::set;
    else return std::nullopt;
    if (result.action != NotificationAction::set) return fields->size() == 3 ? std::optional<NotificationRequest>(result) : std::nullopt;
    if (fields->size() != 5) return std::nullopt;
    const auto field = value("field");
    if (field == "\"offsetMinutes\"") {
        const auto raw = value("value");
        if (raw != "0" && raw != "1" && raw != "5") return std::nullopt;
        result.field = "offsetMinutes"; result.offsetMinutes = raw[0] - '0';
    } else {
        if (field != "\"reminders\"" && field != "\"showTitles\"" && field != "\"showShortRecordings\"" &&
            field != "\"showSummaryReady\"" && field != "\"sound\"" && field != "\"quiet\"") return std::nullopt;
        if (value("value") != "true" && value("value") != "false") return std::nullopt;
        result.field = std::string(field.substr(1, field.size() - 2)); result.booleanValue = value("value") == "true";
    }
    return result;
}

std::optional<NotificationPayload> parseNotificationPayload(std::string_view json, std::string_view currentNonce) {
    if (json.size() > 8192) return std::nullopt;
    const auto fields = DesktopApiClient::jsonObjectFields(json);
    if (!fields || fields->size() != 3) return std::nullopt;
    const auto handler = fields->find("handler"), id = fields->find("requestId"), request = fields->find("request");
    if (handler == fields->end() || handler->second != "\"grafNotificationSettings\"" || id == fields->end() || request == fields->end()) return std::nullopt;
    NotificationPayload result;
    const auto parsed = std::from_chars(id->second.data(), id->second.data() + id->second.size(), result.requestId);
    if (parsed.ec != std::errc{} || parsed.ptr != id->second.data() + id->second.size() || result.requestId == 0 || result.requestId > 9007199254740991ULL) return std::nullopt;
    const auto inner = parseNotificationRequest(request->second, currentNonce);
    if (!inner) return std::nullopt;
    result.request = *inner; return result;
}

bool applyNotificationSetting(NotificationPreferences& preferences, const NotificationRequest& request) {
    if (request.action != NotificationAction::set) return false;
    if (request.field == "reminders") preferences.reminders = request.booleanValue;
    else if (request.field == "showTitles") preferences.showTitles = request.booleanValue;
    else if (request.field == "showShortRecordings") preferences.showShortRecordings = request.booleanValue;
    else if (request.field == "showSummaryReady") preferences.showSummaryReady = request.booleanValue;
    else if (request.field == "sound") preferences.sound = request.booleanValue;
    else if (request.field == "quiet") preferences.quiet = request.booleanValue;
    else if (request.field == "offsetMinutes" && (request.offsetMinutes == 0 || request.offsetMinutes == 1 || request.offsetMinutes == 5))
        preferences.offsetMinutes = request.offsetMinutes;
    else return false;
    return true;
}

std::string notificationSettingsReply(const NotificationPreferences& preferences, bool canEdit,
                                      std::string_view message, std::string_view error) {
    const auto boolean = [](bool value) { return value ? "true" : "false"; };
    std::string result = "{\"version\":2,\"preferences\":{\"reminders\":";
    result += boolean(preferences.reminders);
    result += ",\"showTitles\":"; result += boolean(preferences.showTitles);
    result += ",\"showShortRecordings\":"; result += boolean(preferences.showShortRecordings);
    result += ",\"showSummaryReady\":"; result += boolean(preferences.showSummaryReady);
    result += ",\"sound\":"; result += boolean(preferences.sound);
    result += ",\"quiet\":"; result += boolean(preferences.quiet);
    result += ",\"offsetMinutes\":" + std::to_string(preferences.offsetMinutes) + "},\"canEdit\":";
    result += boolean(canEdit);
    result += ",\"message\":" + quoteJson(truncateUtf8(message, 512));
    if (!error.empty()) result += ",\"error\":" + quoteJson(truncateUtf8(error, 512));
    result += "}";
    return result;
}

std::string localCacheReply(const LocalCachePreferences& preferences,
                            std::uint64_t usedBytes,
                            std::uint64_t limitBytes,
                            std::uint64_t freedBytes,
                            std::string_view message,
                            std::string_view error) {
    const auto boolean = [](bool value) { return value ? "true" : "false"; };
    std::string result = "{\"version\":1,\"enabled\":";
    result += boolean(preferences.enabled);
    result += ",\"usedBytes\":" + std::to_string(usedBytes);
    result += ",\"limitBytes\":" + std::to_string(limitBytes);
    result += ",\"freedBytes\":" + std::to_string(freedBytes);
    result += ",\"message\":" + quoteJson(truncateUtf8(message, 512));
    if (!error.empty()) result += ",\"error\":" + quoteJson(truncateUtf8(error, 512));
    result += "}";
    return result;
}

std::optional<LocalCacheRequest> parseLocalCacheRequest(std::string_view json, std::string_view currentNonce) {
    if (json.size() > 4096 || currentNonce.empty()) return std::nullopt;
    const auto fields = DesktopApiClient::jsonObjectFields(json);
    if (!fields) return std::nullopt;
    const auto value = [&](std::string_view key) -> std::string_view {
        const auto it = fields->find(key); return it == fields->end() ? std::string_view{} : it->second;
    };
    if (value("version") != "1" || value("nonce") != quoteJson(currentNonce)) return std::nullopt;
    LocalCacheRequest result;
    const auto action = value("action");
    if (action == "\"read\"") result.action = LocalCacheAction::read;
    else if (action == "\"freeSpace\"") result.action = LocalCacheAction::freeSpace;
    else if (action == "\"cancelFreeSpace\"") result.action = LocalCacheAction::cancelFreeSpace;
    else if (action == "\"setEnabled\"") result.action = LocalCacheAction::setEnabled;
    else return std::nullopt;
    if (result.action != LocalCacheAction::setEnabled) {
        return fields->size() == 3 ? std::optional<LocalCacheRequest>(result) : std::nullopt;
    }
    if (fields->size() != 4) return std::nullopt;
    const auto enabled = value("enabled");
    if (enabled != "true" && enabled != "false") return std::nullopt;
    result.enabled = (enabled == "true");
    return result;
}

std::optional<LocalCachePayload> parseLocalCachePayload(std::string_view json, std::string_view currentNonce) {
    if (json.size() > 8192) return std::nullopt;
    const auto fields = DesktopApiClient::jsonObjectFields(json);
    if (!fields || fields->size() != 3) return std::nullopt;
    const auto handler = fields->find("handler"), id = fields->find("requestId"), request = fields->find("request");
    if (handler == fields->end() || handler->second != "\"grafLocalCache\"" ||
        id == fields->end() || request == fields->end()) {
        return std::nullopt;
    }
    LocalCachePayload result;
    const auto parsed = std::from_chars(id->second.data(), id->second.data() + id->second.size(), result.requestId);
    if (parsed.ec != std::errc{} || parsed.ptr != id->second.data() + id->second.size() ||
        result.requestId == 0 || result.requestId > 9007199254740991ULL) {
        return std::nullopt;
    }
    const auto inner = parseLocalCacheRequest(request->second, currentNonce);
    if (!inner) return std::nullopt;
    result.request = *inner;
    return result;
}

bool applyLocalCacheSetting(LocalCachePreferences& preferences, const LocalCacheRequest& request) noexcept {
    if (request.action != LocalCacheAction::setEnabled) return false;
    preferences.enabled = request.enabled;
    return true;
}

std::string_view truncateUtf8(std::string_view value, std::size_t maxBytes) noexcept {
    if (value.size() <= maxBytes) return value;
    std::size_t index = 0;
    while (index < value.size()) {
        const unsigned char lead = static_cast<unsigned char>(value[index]);
        std::size_t length = 1;
        if (lead < 0x80u) length = 1;
        else if ((lead & 0xE0u) == 0xC0u) length = 2;
        else if ((lead & 0xF0u) == 0xE0u) length = 3;
        else if ((lead & 0xF8u) == 0xF0u) length = 4;
        if (index + length > maxBytes || index + length > value.size()) break;
        index += length;
    }
    return value.substr(0, index);
}

bool isKnownAgentProvider(std::string_view provider) noexcept {
    return provider == "claude_web" || provider == "chatgpt_web" ||
           provider == "claude_code" || provider == "codex" ||
           provider == "cursor" || provider == "vscode" ||
           provider == "gemini_cli" || provider == "antigravity";
}

std::optional<AgentConnectorRequest> parseAgentConnectorRequest(std::string_view json, std::string_view currentNonce) {
    if (json.size() > 4096 || currentNonce.empty()) return std::nullopt;
    const auto fields = DesktopApiClient::jsonObjectFields(json);
    if (!fields) return std::nullopt;
    const auto value = [&](std::string_view key) -> std::string_view {
        const auto it = fields->find(key); return it == fields->end() ? std::string_view{} : it->second;
    };
    if (value("version") != "1" || value("nonce") != quoteJson(currentNonce)) return std::nullopt;
    AgentConnectorRequest result;
    const auto action = value("action");
    if (action == "\"detect\"") result.action = AgentConnectorAction::detect;
    else if (action == "\"cancel\"") result.action = AgentConnectorAction::cancel;
    else if (action == "\"connect\"") result.action = AgentConnectorAction::connect;
    else if (action == "\"disconnect_local\"") result.action = AgentConnectorAction::disconnectLocal;
    else if (action == "\"open_app\"") result.action = AgentConnectorAction::openApp;
    else return std::nullopt;
    if (result.action == AgentConnectorAction::detect || result.action == AgentConnectorAction::cancel) {
        return fields->size() == 3 ? std::optional<AgentConnectorRequest>(result) : std::nullopt;
    }
    if (fields->size() != 4) return std::nullopt;
    const auto rawProvider = value("provider");
    std::string provider;
    if (!json_detail::decodeString(rawProvider, 64, false, [&](char byte) { provider += byte; })) return std::nullopt;
    if (!isKnownAgentProvider(provider)) return std::nullopt;
    result.provider = std::move(provider);
    return result;
}

std::optional<AgentConnectorPayload> parseAgentConnectorPayload(std::string_view json, std::string_view currentNonce) {
    if (json.size() > 8192) return std::nullopt;
    const auto fields = DesktopApiClient::jsonObjectFields(json);
    if (!fields || fields->size() != 3) return std::nullopt;
    const auto handler = fields->find("handler"), id = fields->find("requestId"), request = fields->find("request");
    if (handler == fields->end() || handler->second != "\"grafAgentConnectors\"" ||
        id == fields->end() || request == fields->end()) {
        return std::nullopt;
    }
    AgentConnectorPayload result;
    const auto parsed = std::from_chars(id->second.data(), id->second.data() + id->second.size(), result.requestId);
    if (parsed.ec != std::errc{} || parsed.ptr != id->second.data() + id->second.size() ||
        result.requestId == 0 || result.requestId > 9007199254740991ULL) {
        return std::nullopt;
    }
    const auto inner = parseAgentConnectorRequest(request->second, currentNonce);
    if (!inner) return std::nullopt;
    result.request = *inner;
    return result;
}

std::string agentConnectorsDetectReply(const std::vector<AgentProviderCapability>& providers) {
    const auto boolean = [](bool value) { return value ? "true" : "false"; };
    std::string result = "{\"version\":1,\"platform\":\"windows\",\"providers\":[";
    bool first = true;
    for (const auto& entry : providers) {
        if (!isKnownAgentProvider(entry.id)) continue;
        if (!first) result += ",";
        first = false;
        result += "{\"id\":";
        result += quoteJson(entry.id);
        result += ",\"supported\":";
        result += boolean(entry.supported);
        result += ",\"installed\":";
        result += boolean(entry.installed);
        result += ",\"configured\":";
        result += boolean(entry.configured);
        result += ",\"busy\":";
        result += boolean(entry.busy);
        result += ",\"canConnect\":";
        result += boolean(entry.canConnect);
        result += ",\"canAutoLogin\":";
        result += boolean(entry.canAutoLogin);
        result += ",\"canDisconnectLocal\":";
        result += boolean(entry.canDisconnectLocal);
        result += "}";
    }
    result += "]}";
    return result;
}

std::string agentConnectorsActionReply(std::string_view status,
                                       std::string_view message,
                                       std::string_view command) {
    std::string result = "{\"version\":1,\"status\":";
    result += quoteJson(status.empty() ? "error" : status);
    result += ",\"message\":";
    result += quoteJson(truncateUtf8(message, 512));
    if (!command.empty()) {
        result += ",\"command\":";
        result += quoteJson(truncateUtf8(command, 256));
    }
    result += "}";
    return result;
}

std::string failureReply(std::string_view message) {
    std::string result = "{\"version\":1,\"error\":";
    result += quoteJson(message.empty() ? AppStrings::TextUtf8(StringId::NativeSettingsActionFailed) : message);
    result += "}";
    return result;
}

std::string_view documentScript() noexcept {
    return R"JS(
(() => {
  if (window.__grafNativeSettingsInstalled) return;
  window.__grafNativeSettingsInstalled = true;
  const pending = new Map();
  let nextRequestId = 1;
  // The reply arrives as a window message; the promise the page awaits is
  // resolved here, because the page expects a promise from postMessage.
  window.addEventListener('graf:native-settings-reply', (event) => {
    const detail = event.detail;
    if (!detail || typeof detail.requestId !== 'number') return;
    const entry = pending.get(detail.requestId);
    if (!entry) return;
    pending.delete(detail.requestId);
    if (detail.payload) entry.resolve(detail.payload);
    else entry.reject(new Error('unavailable'));
  });
  const handler = (name) => ({
    postMessage: (request) => new Promise((resolve, reject) => {
      const requestId = nextRequestId++;
      pending.set(requestId, {resolve, reject});
      window.dispatchEvent(new CustomEvent('graf:native-settings', {
        detail: {handler: name, requestId, request}
      }));
    })
  });
  window.webkit = window.webkit || {};
  window.webkit.messageHandlers = window.webkit.messageHandlers || {};
  // Only the handlers this app can answer are installed.
  window.webkit.messageHandlers.grafRecordingSettings = handler('grafRecordingSettings');
  window.webkit.messageHandlers.grafNotificationSettings = handler('grafNotificationSettings');
  window.webkit.messageHandlers.grafLocalCache = handler('grafLocalCache');
  window.webkit.messageHandlers.grafAgentConnectors = handler('grafAgentConnectors');
})();
)JS";
}

} // namespace graf::windows::NativeSettingsBridge
