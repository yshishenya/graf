#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace graf::windows {

// Outcome tab selected by a shared-meeting link.
enum class SharedMeetingTab { outcomes, recording };

// Strict, side-effect-free description of a grafrec://shared-meeting intent.
// The contract is bridge §11.1: any deviation from the exact shape rejects the
// whole intent, and a syntactically valid UUID is never account authority.
struct SharedMeetingIntent {
    std::string workspaceId;                 // normalized lowercase UUID
    std::optional<std::string> meetingId;    // normalized lowercase UUID
    std::optional<std::string> shareToken;   // kept verbatim, never logged
    SharedMeetingTab tab = SharedMeetingTab::outcomes;
    std::optional<std::uint32_t> positionMs;
    std::optional<std::string> mediaVersion; // 24 lowercase hex characters
    // A position is applied only together with a media version. A syntactically
    // valid position without a version still opens the selected tab.
    bool applyPosition = false;
};

// Parses `scheme://shared-meeting?v=1...` for the registered package scheme.
// Returns nullopt for any malformed, duplicated, unknown or out-of-range field.
// Never allocates unbounded state and never touches settings, logs or disk.
[[nodiscard]] std::optional<SharedMeetingIntent> parseSharedMeetingIntent(
    std::string_view uri, std::string_view scheme = "grafrec") noexcept;

}  // namespace graf::windows
