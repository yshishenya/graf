#pragma once

#include "../Shell/MeetingReminderModel.h"

#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace graf::windows::NativeSettingsBridge {

// The cabinet's settings pages talk to the app the way macOS lets them talk to it:
//
//   window.webkit.messageHandlers.<handler>.postMessage({version, nonce, action, ...})
//
// Recording settings use version 1; notification settings use version 2.
// The outer desktop envelope is unchanged. macOS implements that protocol natively;
// Windows reaches the same protocol through the desktop bridge, so the shim, the
// request vocabulary and the reply shape live here and the pages stay unchanged.

// The automatic-recording page: the app stores these rules, so the page reads and
// writes them through here.
inline constexpr std::string_view kRecordingSettingsHandler = "grafRecordingSettings";
// Local cards do not require an OS toast permission.
inline constexpr std::string_view kNotificationSettingsHandler = "grafNotificationSettings";
// F296/T131: manual "Освободить место" and "Локальные копии" auto-eviction toggle.
inline constexpr std::string_view kLocalCacheHandler = "grafLocalCache";
// F308: one-click local detection and connection for MCP AI agents.
inline constexpr std::string_view kAgentConnectorsHandler = "grafAgentConnectors";

// The actions the page sends. `read` is what it sends first and after every save;
// `set` and `setAll` save auto-record rules; `setMicrophone` selects the input
// device; `openLocalCache` opens native local-copies management. Capture
// start/stop commands never cross this bridge.
enum class Action { read, set, setAll, setMicrophone, openLocalCache };
[[nodiscard]] std::optional<Action> actionFromToken(std::string_view token) noexcept;
[[nodiscard]] std::string_view actionToken(Action action) noexcept;

// The rule vocabulary belongs to the page and to the stored preference alike:
// the page refuses anything outside these three words, and the app persists
// exactly these three.
[[nodiscard]] bool isRule(std::string_view token) noexcept;

struct Target {
    // Stable shared-catalog product ID. The page treats it as opaque and uses it
    // as the key of an edit, so it must be stable across restarts.
    std::string id;
    // What the page prints next to the control.
    std::string name;
    // One of the three rules above.
    std::string rule;
};

struct MicrophoneInput {
    std::string id;
    std::string name;
};

struct MicrophoneSnapshot {
    std::string selectedId; // empty == system default
    std::string defaultLabel;
    std::vector<MicrophoneInput> inputs;
    std::string status;
    std::string note;
    bool disabled = false;
};

struct LocalCacheSnapshot {
    std::string summary;
    std::string freeSpace;
    std::string warning;
    bool canOpenManager = true;
};

struct RecordingRequest {
    Action action = Action::read;
    std::string targetId;
    std::string rule;
    std::string microphoneId;
};

struct RecordingPayload {
    std::uint64_t requestId = 0;
    RecordingRequest request;
};

// Inner request and outer payload parsers from original raw JSON (preserves
// duplicate keys and integer-vs-float distinction unlike WinRT Stringify).
[[nodiscard]] std::optional<RecordingRequest> parseRecordingRequest(
    std::string_view json, std::string_view currentNonce);
[[nodiscard]] std::optional<RecordingPayload> parseRecordingPayload(
    std::string_view json, std::string_view currentNonce);

// The reply the page validates before it shows or saves anything. A reply that is
// missing a target, misnames a field or carries an unknown rule is discarded by
// the page, so the shape has exactly one definition.
[[nodiscard]] std::string settingsReply(const std::vector<Target>& targets);
[[nodiscard]] std::string settingsReply(const std::vector<Target>& targets,
                                        const std::optional<MicrophoneSnapshot>& microphone,
                                        const std::optional<LocalCacheSnapshot>& localCache);

// Truncate UTF-8 text to at most `maxBytes` without splitting a multi-byte codepoint.
[[nodiscard]] std::string_view truncateUtf8(std::string_view value, std::size_t maxBytes) noexcept;

// A refusal is answered, never dropped. The page waits fifteen seconds for a
// reply and then says that settings could not be loaded; answering with the reason
// is what lets it say something true instead.
[[nodiscard]] std::string failureReply(std::string_view message);

enum class NotificationAction { read, set, test };
struct NotificationRequest {
    NotificationAction action = NotificationAction::read;
    std::string field;
    bool booleanValue = false;
    int offsetMinutes = 1;
};
// Inner request only; the host validates route, outer fields, requestId, document
// nonce and replay before this parser. Invalid payloads have no effects.
[[nodiscard]] std::optional<NotificationRequest> parseNotificationRequest(
    std::string_view json, std::string_view currentNonce);
struct NotificationPayload {
    std::uint64_t requestId = 0;
    NotificationRequest request;
};
// Pass the original payload JSON, not WinRT Stringify(), which loses duplicate
// fields and the distinction between integer and floating-point tokens.
[[nodiscard]] std::optional<NotificationPayload> parseNotificationPayload(
    std::string_view json, std::string_view currentNonce);
[[nodiscard]] bool applyNotificationSetting(NotificationPreferences& preferences, const NotificationRequest& request);
[[nodiscard]] std::string notificationSettingsReply(const NotificationPreferences& preferences, bool canEdit,
                                                    std::string_view message = {}, std::string_view error = {});

enum class LocalCacheAction { read, setEnabled, freeSpace, cancelFreeSpace };
struct LocalCachePreferences {
    bool enabled = true;
};
struct LocalCacheRequest {
    LocalCacheAction action = LocalCacheAction::read;
    bool enabled = true;
};
struct LocalCachePayload {
    std::uint64_t requestId = 0;
    LocalCacheRequest request;
};
[[nodiscard]] std::optional<LocalCacheRequest> parseLocalCacheRequest(
    std::string_view json, std::string_view currentNonce);
[[nodiscard]] std::optional<LocalCachePayload> parseLocalCachePayload(
    std::string_view json, std::string_view currentNonce);
[[nodiscard]] bool applyLocalCacheSetting(LocalCachePreferences& preferences, const LocalCacheRequest& request) noexcept;
[[nodiscard]] std::string localCacheReply(const LocalCachePreferences& preferences,
                                          std::uint64_t usedBytes,
                                          std::uint64_t limitBytes,
                                          std::uint64_t freedBytes = 0,
                                          std::string_view message = {},
                                          std::string_view error = {});

enum class AgentConnectorAction { detect, connect, disconnectLocal, cancel, openApp };
struct AgentConnectorRequest {
    AgentConnectorAction action = AgentConnectorAction::detect;
    std::string provider;
};
struct AgentConnectorPayload {
    std::uint64_t requestId = 0;
    AgentConnectorRequest request;
};
struct AgentProviderCapability {
    std::string id;
    bool supported = true;
    bool installed = false;
    bool configured = false;
    bool busy = false;
    bool canConnect = false;
    bool canAutoLogin = false;
    bool canDisconnectLocal = false;
};
[[nodiscard]] bool isKnownAgentProvider(std::string_view provider) noexcept;
[[nodiscard]] std::optional<AgentConnectorRequest> parseAgentConnectorRequest(
    std::string_view json, std::string_view currentNonce);
[[nodiscard]] std::optional<AgentConnectorPayload> parseAgentConnectorPayload(
    std::string_view json, std::string_view currentNonce);
[[nodiscard]] std::string agentConnectorsDetectReply(const std::vector<AgentProviderCapability>& providers);
[[nodiscard]] std::string agentConnectorsActionReply(std::string_view status,
                                                     std::string_view message = {},
                                                     std::string_view command = {});

// The paths whose documents may use the bridge, with no query and no fragment, the
// same routes macOS bridges.
[[nodiscard]] bool isRecordingSettingsRoute(std::string_view url) noexcept;
[[nodiscard]] bool isNotificationSettingsRoute(std::string_view url) noexcept;
[[nodiscard]] bool isAgentsSettingsRoute(std::string_view url) noexcept;
// True for any settings page the bridge serves.
[[nodiscard]] bool isSettingsRoute(std::string_view url) noexcept;

// Installed with the document, and only when the app can answer it: a page that
// asks and never hears back would wait fifteen seconds and then report a failure
// the app caused.
[[nodiscard]] std::string_view documentScript() noexcept;

} // namespace graf::windows::NativeSettingsBridge
