#include "../../RecApp/Recording/LocalRecordingPackage.h"
#include "../../RecApp/Storage/RecordingFileNaming.h"
#include "../../RecApp/Storage/Sha256.h"
#include "../../RecApp/Upload/DesktopApiClient.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

namespace {

using namespace graf::windows;

void testUnicodeNfcAndCentralAsianScripts() {
    // Decomposed Cyrillic Й (И + combining breve 0x0306) normalizes to precomposed NFC Й.
    const std::string nfdContext = "\xD0\x98\xCC\x86\xD0\xBE\xD0\xB3\xD0\xB0";
    const std::string expectedNfc = "\xD0\x99\xD0\xBE\xD0\xB3\xD0\xB0";
    assert(RecordingFileNaming::normalizeUtf8Nfc(nfdContext) == expectedNfc);
    assert(RecordingFileNaming::sanitizeContextComponent(nfdContext) == expectedNfc);

    // Russian + Kyrgyz (ң ө ү Ң Ө Ү) + Kazakh (ә і ң ғ ү ұ қ ө һ) + Latin preserved in NFC.
    const std::string kyrgyz = "\xD0\x9A\xD1\x8B\xD1\x80\xD0\xB3\xD1\x8B\xD0\xB7\xD1\x87\xD0\xB0_\xD0\xB6\xD0\xBE\xD0\xBB\xD1\x83\xD0\xB3\xD1\x83\xD1\x88\xD1\x83\xD1\x83_\xD2\xA3_\xD3\xA9_\xD2\xAF";
    const auto sanitizedKyrgyz = RecordingFileNaming::sanitizeContextComponent(kyrgyz);
    assert(sanitizedKyrgyz == kyrgyz);

    const std::string kazakh = "\xD3\x99_\xD1\x96_\xD2\xA3_\xD2\x93_\xD2\xAF_\xD2\xB1_\xD2\x9B_\xD3\xA9_\xD2\xBB";
    assert(RecordingFileNaming::sanitizeContextComponent(kazakh) == kazakh);

    // Mixed RU/EN stem built deterministically from directoryId + sessionId + startedAtMs + offsetMinutes.
    const auto stem = RecordingFileNaming::buildCanonicalFileStem(
        1'700'000'000'000ULL, 180, "\xD0\xA1\xD0\xB8\xD0\xBD\xD0\xBA Sprint 12", "dir-123", "sess-456");
    assert(RecordingFileNaming::isCanonicalFileStem(stem));
    assert(stem.rfind("2023-11-15_01-13_", 0) == 0);
    assert(stem.find(RecordingFileNaming::stableSuffix("dir-123", "sess-456")) != std::string::npos);

    const auto kyrgyzStem = RecordingFileNaming::buildCanonicalFileStem(
        1'700'000'000'000ULL, 360, kyrgyz, "dir-kg", "sess-kg");
    assert(RecordingFileNaming::isCanonicalFileStem(kyrgyzStem));
    assert(kyrgyzStem.find("\xD2\xA3_\xD3\xA9_\xD2\xAF") != std::string::npos);
}

void testSecretRedactionAndSafety() {
    for (const std::string_view unsafe : {
        "https://zoom.us/j/123456?pwd=secret",
        "http://meet.example.com/room",
        "www.example.com/meeting",
        "sk-1234567890abcdef",
        "Bearer supersecrettokenvalue",
        "sync?token=abcdef123",
        "password=12345",
        "user@company.example",
        "meet.company.com/private-room",
        "CON",
        "nul",
        "COM1",
        "LPT9",
        "   ...   ",
    }) {
        assert(RecordingFileNaming::sanitizeContextComponent(unsafe) == kDefaultFileContext);
    }

    assert(!RecordingFileNaming::sanitizeFileStem("../escape").has_value());
    assert(!RecordingFileNaming::sanitizeFileStem("sub/file").has_value());
    assert(!RecordingFileNaming::sanitizeFileStem("sub\\file").has_value());
    assert(!RecordingFileNaming::isCanonicalFileStem("2026-12-21_10-00_CON_123456"));
    assert(!RecordingFileNaming::isCanonicalFileStem("2026-12-21_10-00_bad_UPPER1"));
    assert(!RecordingFileNaming::isCanonicalFileStem("2026-12-21_10-00__123456"));
    assert(RecordingFileNaming::isSafeLocalBasename("2026-12-21_10-00_\xD0\x97\xD0\xB0\xD0\xBF\xD0\xB8\xD1\x81\xD1\x8C_123456.m4a", "m4a"));
    assert(!RecordingFileNaming::isSafeLocalBasename("../2026-12-21_10-00_test_123456.m4a", "m4a"));
    assert(!RecordingFileNaming::isSafeLocalBasename("CON.m4a", "m4a"));
    assert(!RecordingFileNaming::isSafeLocalBasename("CON.foo.m4a", "m4a"));
}

void testCreateMeetingWireIncludesFileStem() {
    const auto req = DesktopApiClient::createMeetingRequest(
        "11111111-1111-4111-8111-111111111111",
        "11111111-1111-4111-8111-111111111111--initial",
        42,
        1'700'000'000'000ULL,
        1'700'000'042'000ULL,
        180,
        {},
        "2023-11-15_01-13_\xD0\x97\xD0\xB0\xD0\xBF\xD0\xB8\xD1\x81\xD1\x8C_123456");
    assert(req.has_value());
    const auto body = DesktopApiClient::createMeetingBody(*req);
    assert(body.find("\"file_stem\":\"2023-11-15_01-13_\xD0\x97\xD0\xB0\xD0\xBF\xD0\xB8\xD1\x81\xD1\x8C_123456\"") != std::string::npos);
}

void testPackageInspectResolvesCanonicalTrackFileNames() {
    const auto unique = std::filesystem::temp_directory_path() /
        ("graf-naming-pkg-" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    const auto root = unique / "recordings";
    const auto dir = root / "11111111-1111-4111-8111-111111111111";
    std::filesystem::create_directories(dir);
    struct Guard { std::filesystem::path p; ~Guard() { std::error_code ec; std::filesystem::remove_all(p, ec); } } guard{unique};

    const auto stem = RecordingFileNaming::buildCanonicalFileStem(
        1'700'000'000'000ULL, 180, "\xD0\xA1\xD0\xB8\xD0\xBD\xD0\xBA",
        "11111111-1111-4111-8111-111111111111", "11111111-1111-4111-8111-111111111111");
    std::vector<unsigned char> wav(44 + 320, 0);
    const auto put32 = [&](std::size_t off, std::uint32_t v) {
        wav[off] = static_cast<unsigned char>(v);
        wav[off + 1] = static_cast<unsigned char>(v >> 8);
        wav[off + 2] = static_cast<unsigned char>(v >> 16);
        wav[off + 3] = static_cast<unsigned char>(v >> 24);
    };
    const auto put16 = [&](std::size_t off, std::uint16_t v) {
        wav[off] = static_cast<unsigned char>(v);
        wav[off + 1] = static_cast<unsigned char>(v >> 8);
    };
    wav[0] = 'R'; wav[1] = 'I'; wav[2] = 'F'; wav[3] = 'F'; put32(4, 36 + 320);
    wav[8] = 'W'; wav[9] = 'A'; wav[10] = 'V'; wav[11] = 'E';
    wav[12] = 'f'; wav[13] = 'm'; wav[14] = 't'; wav[15] = ' '; put32(16, 16);
    put16(20, 1); put16(22, 1); put32(24, 16000); put32(28, 32000); put16(32, 2); put16(34, 16);
    wav[36] = 'd'; wav[37] = 'a'; wav[38] = 't'; wav[39] = 'a'; put32(40, 320);

    const auto wavPath = dir / std::filesystem::u8path(stem + ".wav");
    {
        std::ofstream out(wavPath, std::ios::binary);
        out.write(reinterpret_cast<const char*>(wav.data()), static_cast<std::streamsize>(wav.size()));
    }
    const auto m4aPath = dir / std::filesystem::u8path(stem + ".m4a");
    {
        std::ofstream out(m4aPath, std::ios::binary);
        out << "m4a-stub";
    }
    const auto wavHash = sha256File(wavPath);
    const auto m4aHash = sha256File(m4aPath);
    const std::string manifest =
        "{\"schema_version\":\"local-recording-manifest.v5\",\"canonical_mix_profile\":\"canonical-mix.v1\","
        "\"source_kind\":\"initial_mixed_recording\",\"media_scribe_source_mode\":\"single_wav_v1\","
        "\"capture_status\":\"normal\",\"capture_reason_code\":\"none\",\"duration_ms\":10,"
        "\"started_at_ms\":1700000000000,\"stopped_at_ms\":1700000001000,\"display_timezone_offset_minutes\":180,"
        "\"file_stem\":\"" + stem + "\","
        "\"artifacts\":{\"media\":{\"bytes\":" + std::to_string(wav.size()) + ",\"sha256\":\"" + wavHash + "\"},"
        "\"playback\":{\"bytes\":8,\"sha256\":\"" + m4aHash + "\"}}}";
    {
        std::ofstream out(dir / "manifest.json", std::ios::binary);
        out << manifest;
    }
    const auto inspected = LocalRecordingPackage::inspect(dir, root);
    assert(inspected.fileStem == stem);
    assert(inspected.durationMs == 10);
}

} // namespace

int main() {
    testUnicodeNfcAndCentralAsianScripts();
    testSecretRedactionAndSafety();
    testCreateMeetingWireIncludesFileStem();
    testPackageInspectResolvesCanonicalTrackFileNames();
    return 0;
}
