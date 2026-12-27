#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace graf::windows {

inline constexpr std::string_view kDefaultFileContext = "\xD0\x97\xD0\xB0\xD0\xBF\xD0\xB8\xD1\x81\xD1\x8C"; // "Запись"
inline constexpr std::string_view kLegacyTranscriptionFileName = "meeting-transcription.wav";
inline constexpr std::string_view kLegacyReviewFileName = "meeting-review.m4a";
inline constexpr std::size_t kMaxFileContextUtf8Bytes = 80;
inline constexpr std::size_t kMaxFileStemUtf8Bytes = 140;
inline constexpr std::size_t kMaxTrackFileNameUtf8Bytes = 200;

class RecordingFileNaming final {
public:
    [[nodiscard]] static std::string normalizeUtf8Nfc(std::string_view value);
    [[nodiscard]] static bool containsUnsafePattern(std::string_view value);
    [[nodiscard]] static std::string sanitizeContextComponent(std::string_view raw);
    [[nodiscard]] static std::optional<std::string> sanitizeFileStem(std::string_view raw);
    [[nodiscard]] static bool isCanonicalFileStem(std::string_view stem);
    [[nodiscard]] static std::string stableSuffix(std::string_view directoryId, std::string_view sessionId);
    [[nodiscard]] static std::string buildCanonicalFileStem(
        std::uint64_t startedAtMs,
        int displayTimezoneOffsetMinutes,
        std::string_view contextLabel,
        std::string_view directoryId,
        std::string_view sessionId);
    [[nodiscard]] static bool isSafeLocalBasename(
        std::string_view rawFileName,
        std::string_view expectedExtension);
};

} // namespace graf::windows
