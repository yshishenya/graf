#include "Web/SharedMeetingIntent.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <string>
#include <string_view>

using namespace graf::windows;

namespace {

constexpr std::string_view kWorkspace = "11111111-2222-3333-4444-555555555555";
constexpr std::string_view kMeeting = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";
constexpr std::string_view kToken = "AbCdEfGhIjKlMnOpQrStUvWxYz012345_-";
constexpr std::string_view kVersion = "0123456789abcdef01234567";

std::string link(std::string_view query) {
    std::string uri = "grafrec://shared-meeting?";
    uri += query;
    return uri;
}

void rejects(std::string_view uri) {
    const auto parsed = parseSharedMeetingIntent(uri);
    assert(!parsed.has_value());
}

void acceptsMeeting() {
    const auto parsed = parseSharedMeetingIntent(link(
        "v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
        "&tab=outcomes"));
    assert(parsed);
    assert(parsed->workspaceId == kWorkspace);
    assert(parsed->meetingId == std::string(kMeeting));
    assert(!parsed->shareToken);
    assert(parsed->tab == SharedMeetingTab::outcomes);
    assert(!parsed->positionMs && !parsed->mediaVersion && !parsed->applyPosition);

    // Uppercase UUIDs are syntax, not authority: normalized to lowercase.
    const auto upper = parseSharedMeetingIntent(link(
        "v=1&workspace_id=ABCDEF01-2345-6789-ABCD-EF0123456789"
        "&meeting_id=ABCDEF01-2345-6789-ABCD-EF0123456789&tab=recording"));
    assert(upper);
    assert(upper->workspaceId == "abcdef01-2345-6789-abcd-ef0123456789");
    assert(upper->meetingId == "abcdef01-2345-6789-abcd-ef0123456789");
    assert(upper->tab == SharedMeetingTab::recording);

    // Nil UUID is syntactically valid.
    const auto nil = parseSharedMeetingIntent(link(
        "v=1&workspace_id=00000000-0000-0000-0000-000000000000"
        "&meeting_id=00000000-0000-0000-0000-000000000000&tab=outcomes"));
    assert(nil && nil->meetingId == "00000000-0000-0000-0000-000000000000");
}

void acceptsTokenAndPosition() {
    const auto parsed = parseSharedMeetingIntent(link(
        "v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
        "&tab=recording&position_ms=12345&media_version=" + std::string(kVersion)));
    assert(parsed);
    assert(parsed->shareToken == std::string(kToken));
    assert(!parsed->meetingId);
    assert(parsed->tab == SharedMeetingTab::recording);
    assert(parsed->positionMs == 12345);
    assert(parsed->mediaVersion == std::string(kVersion));
    assert(parsed->applyPosition);

    // Position bounds: 0 and 86400000 are allowed.
    const auto zero = parseSharedMeetingIntent(link(
        "v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
        "&tab=recording&position_ms=0&media_version=" + std::string(kVersion)));
    assert(zero && zero->positionMs == 0 && zero->applyPosition);
    const auto maximum = parseSharedMeetingIntent(link(
        "v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
        "&tab=recording&position_ms=86400000&media_version=" + std::string(kVersion)));
    assert(maximum && maximum->positionMs == 86400000);

    // Without a media version the tab opens, but the position is not applied.
    const auto noVersion = parseSharedMeetingIntent(link(
        "v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
        "&tab=recording&position_ms=555"));
    assert(noVersion);
    assert(noVersion->positionMs == 555);
    assert(!noVersion->applyPosition);
    assert(!noVersion->mediaVersion);
}

void rejectsShape() {
    rejects("");
    rejects("grafrec://shared-meeting");
    rejects("grafrec://shared-meeting?");
    rejects("grafrec://other-host?v=1&workspace_id=" + std::string(kWorkspace) +
            "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes");
    rejects("other://shared-meeting?v=1&workspace_id=" + std::string(kWorkspace) +
            "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes");
    rejects("grafrec://user@shared-meeting?v=1&workspace_id=" + std::string(kWorkspace) +
            "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes");
    rejects("grafrec://shared-meeting:443?v=1&workspace_id=" + std::string(kWorkspace) +
            "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes");
    rejects("grafrec://shared-meeting/extra?v=1&workspace_id=" + std::string(kWorkspace) +
            "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes");
    rejects("grafrec://shared-meeting?v=1&workspace_id=" + std::string(kWorkspace) +
            "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes#fragment");
}

void rejectsFields() {
    const std::string base = "v=1&workspace_id=" + std::string(kWorkspace) +
                             "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes";
    rejects(link(base + "&unknown=1"));
    rejects(link(base + "&v=1"));
    rejects(link("workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes"));
    rejects(link("v=2&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes"));
    rejects(link("v=1&workspace_id=not-a-uuid&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&tab=outcomes"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&share_token=" + std::string(kToken) + "&tab=outcomes"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=other"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=short&tab=outcomes"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) +
                 "&share_token=AbCdEfGhIjKlMnOpQrStUvWxYz012345_+&tab=outcomes"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
                 "&tab=outcomes&position_ms=10"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
                 "&tab=recording&position_ms=86400001&media_version=" + std::string(kVersion)));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
                 "&tab=recording&position_ms=123456789&media_version=" + std::string(kVersion)));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
                 "&tab=recording&position_ms=12a&media_version=" + std::string(kVersion)));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
                 "&tab=recording&media_version=0123456789ABCDEF01234567"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&share_token=" + std::string(kToken) +
                 "&tab=recording&media_version=0123456789abcdef0123456"));
}

void rejectsEncoding() {
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&"));
    rejects(link("&v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes"));
    rejects(link("v=1&&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&tab=recording"));
    // Duplicate after one decoding is still a duplicate.
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&%74ab=outcomes"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&x=%ZZ"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&x=%2"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&x=%00"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&x=%C3%A9"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&x=a+b"));
    rejects(link("v=1&workspace_id=" + std::string(kWorkspace) + "&meeting_id=" + std::string(kMeeting) +
                 "&tab=outcomes&x=\x01"));
}

void acceptsSchemeCase() {
    const auto parsed = parseSharedMeetingIntent(
        "GRAFREC://SHARED-MEETING?v=1&workspace_id=" + std::string(kWorkspace) +
        "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes");
    assert(parsed && parsed->meetingId == std::string(kMeeting));
}

void rejectsOversizedUri() {
    std::string uri = "grafrec://shared-meeting?v=1&workspace_id=" + std::string(kWorkspace) +
                      "&meeting_id=" + std::string(kMeeting) + "&tab=outcomes&pad=";
    uri.append(16 * 1024, 'a');
    rejects(uri);
}

}  // namespace

int main() {
    acceptsMeeting();
    acceptsTokenAndPosition();
    rejectsShape();
    rejectsFields();
    rejectsEncoding();
    acceptsSchemeCase();
    rejectsOversizedUri();
    return 0;
}
