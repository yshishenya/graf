#include "SharedMeetingIntent.h"

#include <cstddef>
#include <limits>

namespace graf::windows {
namespace {

constexpr std::size_t kMaximumUriBytes = 16 * 1024;
constexpr std::uint32_t kMaximumPositionMs = 86'400'000;  // 24 hours

int hexValue(char value) noexcept {
    if (value >= '0' && value <= '9') return value - '0';
    if (value >= 'a' && value <= 'f') return value - 'a' + 10;
    if (value >= 'A' && value <= 'F') return value - 'A' + 10;
    return -1;
}

bool equalsIgnoreCaseAscii(std::string_view left, std::string_view right) noexcept {
    if (left.size() != right.size()) return false;
    for (std::size_t index = 0; index < left.size(); ++index) {
        const auto lower = [](char value) {
            return value >= 'A' && value <= 'Z' ? static_cast<char>(value - 'A' + 'a') : value;
        };
        if (lower(left[index]) != lower(right[index])) return false;
    }
    return true;
}

// One strict percent decoding. Allowed values are printable ASCII, so a decoded
// control byte or non-ASCII byte means the intent is not in the contract shape.
std::optional<std::string> percentDecode(std::string_view value) {
    std::string decoded;
    decoded.reserve(value.size());
    for (std::size_t index = 0; index < value.size(); ++index) {
        const auto byte = static_cast<unsigned char>(value[index]);
        if (byte == '%') {
            if (index + 2 >= value.size()) return std::nullopt;
            const int high = hexValue(value[index + 1]);
            const int low = hexValue(value[index + 2]);
            if (high < 0 || low < 0) return std::nullopt;
            const auto decodedByte = static_cast<unsigned char>((high << 4) | low);
            if (decodedByte < 0x20 || decodedByte > 0x7e) return std::nullopt;
            decoded.push_back(static_cast<char>(decodedByte));
            index += 2;
            continue;
        }
        if (byte < 0x20 || byte > 0x7e) return std::nullopt;
        decoded.push_back(static_cast<char>(byte));
    }
    return decoded;
}

bool isUuid(std::string_view value) noexcept {
    if (value.size() != 36) return false;
    for (std::size_t index = 0; index < value.size(); ++index) {
        if (index == 8 || index == 13 || index == 18 || index == 23) {
            if (value[index] != '-') return false;
            continue;
        }
        if (hexValue(value[index]) < 0) return false;
    }
    return true;
}

bool isLowerHex(std::string_view value) noexcept {
    for (const char character : value) {
        if (!((character >= '0' && character <= '9') || (character >= 'a' && character <= 'f'))) {
            return false;
        }
    }
    return true;
}

bool isShareToken(std::string_view value) noexcept {
    if (value.size() < 32 || value.size() > 128) return false;
    for (const char character : value) {
        const bool allowed = (character >= 'A' && character <= 'Z') ||
                             (character >= 'a' && character <= 'z') ||
                             (character >= '0' && character <= '9') || character == '_' ||
                             character == '-';
        if (!allowed) return false;
    }
    return true;
}

std::string lowercase(std::string_view value) {
    std::string result(value);
    for (char& character : result) {
        if (character >= 'A' && character <= 'Z') character = static_cast<char>(character - 'A' + 'a');
    }
    return result;
}

bool assignUnique(std::optional<std::string>& slot, const std::string& value) {
    if (slot.has_value()) return false;
    slot = value;
    return true;
}

bool parsePosition(std::string_view value, std::uint32_t& parsed) noexcept {
    if (value.empty() || value.size() > 8) return false;
    std::uint64_t accumulated = 0;
    for (const char character : value) {
        if (character < '0' || character > '9') return false;
        accumulated = accumulated * 10 + static_cast<std::uint64_t>(character - '0');
        if (accumulated > std::numeric_limits<std::uint32_t>::max()) return false;
    }
    if (accumulated > kMaximumPositionMs) return false;
    parsed = static_cast<std::uint32_t>(accumulated);
    return true;
}

}  // namespace

std::optional<SharedMeetingIntent> parseSharedMeetingIntent(std::string_view uri,
                                                            std::string_view scheme) noexcept {
    try {
        if (uri.empty() || uri.size() > kMaximumUriBytes || scheme.empty()) return std::nullopt;

        std::string prefix(scheme);
        prefix += "://";
        if (uri.size() < prefix.size() || !equalsIgnoreCaseAscii(uri.substr(0, prefix.size()), prefix)) {
            return std::nullopt;
        }

        const std::string_view rest = uri.substr(prefix.size());
        const auto queryStart = rest.find('?');
        if (queryStart == std::string_view::npos) return std::nullopt;

        const std::string_view authority = rest.substr(0, queryStart);
        const std::string_view query = rest.substr(queryStart + 1);
        if (!equalsIgnoreCaseAscii(authority, "shared-meeting")) return std::nullopt;
        if (query.empty() || query.find('#') != std::string_view::npos) return std::nullopt;

        std::optional<std::string> version;
        std::optional<std::string> workspace;
        std::optional<std::string> meeting;
        std::optional<std::string> token;
        std::optional<std::string> tab;
        std::optional<std::string> position;
        std::optional<std::string> mediaVersion;

        std::size_t cursor = 0;
        while (cursor <= query.size()) {
            const auto ampersand = query.find('&', cursor);
            const std::string_view pair =
                ampersand == std::string_view::npos ? query.substr(cursor) : query.substr(cursor, ampersand - cursor);
            if (pair.empty()) return std::nullopt;

            const auto equals = pair.find('=');
            if (equals == std::string_view::npos || equals == 0) return std::nullopt;

            const auto key = percentDecode(pair.substr(0, equals));
            const auto value = percentDecode(pair.substr(equals + 1));
            if (!key || !value) return std::nullopt;

            bool accepted = false;
            if (*key == "v") accepted = assignUnique(version, *value);
            else if (*key == "workspace_id") accepted = assignUnique(workspace, *value);
            else if (*key == "meeting_id") accepted = assignUnique(meeting, *value);
            else if (*key == "share_token") accepted = assignUnique(token, *value);
            else if (*key == "tab") accepted = assignUnique(tab, *value);
            else if (*key == "position_ms") accepted = assignUnique(position, *value);
            else if (*key == "media_version") accepted = assignUnique(mediaVersion, *value);
            if (!accepted) return std::nullopt;

            if (ampersand == std::string_view::npos) break;
            cursor = ampersand + 1;
            if (cursor == query.size()) return std::nullopt;
        }

        if (!version || *version != "1") return std::nullopt;
        if (!workspace || !isUuid(*workspace)) return std::nullopt;

        const bool hasMeeting = meeting.has_value();
        const bool hasToken = token.has_value();
        if (hasMeeting == hasToken) return std::nullopt;
        if (hasMeeting && !isUuid(*meeting)) return std::nullopt;
        if (hasToken && !isShareToken(*token)) return std::nullopt;

        if (!tab || (*tab != "outcomes" && *tab != "recording")) return std::nullopt;
        const bool recording = *tab == "recording";

        if (mediaVersion && (mediaVersion->size() != 24 || !isLowerHex(*mediaVersion))) {
            return std::nullopt;
        }

        SharedMeetingIntent intent;
        intent.workspaceId = lowercase(*workspace);
        if (hasMeeting) intent.meetingId = lowercase(*meeting);
        if (hasToken) intent.shareToken = *token;
        intent.tab = recording ? SharedMeetingTab::recording : SharedMeetingTab::outcomes;
        if (mediaVersion) intent.mediaVersion = *mediaVersion;

        if (position) {
            if (!recording) return std::nullopt;
            std::uint32_t parsed = 0;
            if (!parsePosition(*position, parsed)) return std::nullopt;
            intent.positionMs = parsed;
            // The position travels only with a media version; otherwise the tab
            // opens without seeking to it.
            intent.applyPosition = intent.mediaVersion.has_value();
        }

        return intent;
    } catch (...) {
        return std::nullopt;
    }
}

}  // namespace graf::windows
