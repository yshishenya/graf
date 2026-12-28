#include "RecordingFileNaming.h"

#include "Sha256.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdio>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#endif

namespace graf::windows {
namespace {

bool decodeUtf8Next(std::string_view text, std::size_t& cursor, std::uint32_t& codepoint) noexcept {
    if (cursor >= text.size()) return false;
    const auto b0 = static_cast<unsigned char>(text[cursor]);
    if (b0 < 0x80U) {
        codepoint = b0;
        ++cursor;
        return true;
    }
    if ((b0 & 0xE0U) == 0xC0U && cursor + 1 < text.size()) {
        const auto b1 = static_cast<unsigned char>(text[cursor + 1]);
        if ((b1 & 0xC0U) != 0x80U) { ++cursor; codepoint = 0xFFFD; return true; }
        const std::uint32_t cp = (static_cast<std::uint32_t>(b0 & 0x1FU) << 6U) |
                                 static_cast<std::uint32_t>(b1 & 0x3FU);
        if (cp < 0x80U) { cursor += 2; codepoint = 0xFFFD; return true; }
        codepoint = cp;
        cursor += 2;
        return true;
    }
    if ((b0 & 0xF0U) == 0xE0U && cursor + 2 < text.size()) {
        const auto b1 = static_cast<unsigned char>(text[cursor + 1]);
        const auto b2 = static_cast<unsigned char>(text[cursor + 2]);
        if ((b1 & 0xC0U) != 0x80U || (b2 & 0xC0U) != 0x80U) { ++cursor; codepoint = 0xFFFD; return true; }
        const std::uint32_t cp = (static_cast<std::uint32_t>(b0 & 0x0FU) << 12U) |
                                 (static_cast<std::uint32_t>(b1 & 0x3FU) << 6U) |
                                 static_cast<std::uint32_t>(b2 & 0x3FU);
        if (cp < 0x800U || (cp >= 0xD800U && cp <= 0xDFFFU)) { cursor += 3; codepoint = 0xFFFD; return true; }
        codepoint = cp;
        cursor += 3;
        return true;
    }
    if ((b0 & 0xF8U) == 0xF0U && cursor + 3 < text.size()) {
        const auto b1 = static_cast<unsigned char>(text[cursor + 1]);
        const auto b2 = static_cast<unsigned char>(text[cursor + 2]);
        const auto b3 = static_cast<unsigned char>(text[cursor + 3]);
        if ((b1 & 0xC0U) != 0x80U || (b2 & 0xC0U) != 0x80U || (b3 & 0xC0U) != 0x80U) {
            ++cursor; codepoint = 0xFFFD; return true;
        }
        const std::uint32_t cp = (static_cast<std::uint32_t>(b0 & 0x07U) << 18U) |
                                 (static_cast<std::uint32_t>(b1 & 0x3FU) << 12U) |
                                 (static_cast<std::uint32_t>(b2 & 0x3FU) << 6U) |
                                 static_cast<std::uint32_t>(b3 & 0x3FU);
        if (cp < 0x10000U || cp > 0x10FFFFU) { cursor += 4; codepoint = 0xFFFD; return true; }
        codepoint = cp;
        cursor += 4;
        return true;
    }
    ++cursor;
    codepoint = 0xFFFD;
    return true;
}

void appendUtf8Codepoint(std::string& out, std::uint32_t cp) {
    if (cp < 0x80U) {
        out.push_back(static_cast<char>(cp));
    } else if (cp < 0x800U) {
        out.push_back(static_cast<char>(0xC0U | (cp >> 6U)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else if (cp < 0x10000U) {
        out.push_back(static_cast<char>(0xE0U | (cp >> 12U)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else {
        out.push_back(static_cast<char>(0xF0U | (cp >> 18U)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 12U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    }
}

std::uint32_t composePortableNfcPair(std::uint32_t base, std::uint32_t combining) noexcept {
    // Cyrillic + common Latin NFD->NFC canonical compositions for portable lane.
    if (combining == 0x0306U) { // Combining breve
        if (base == 0x0418U) return 0x0419U; // Й
        if (base == 0x0438U) return 0x0439U; // й
        if (base == 0x0423U) return 0x040EU; // Ў
        if (base == 0x0443U) return 0x045EU; // ў
    } else if (combining == 0x0308U) { // Combining diaeresis
        if (base == 0x0415U) return 0x0401U; // Ё
        if (base == 0x0435U) return 0x0451U; // ё
        if (base == 0x0416U) return 0x04DCU; // Ӝ
        if (base == 0x0436U) return 0x04DDU; // ӝ
        if (base == 0x041EU) return 0x04E6U; // Ӧ
        if (base == 0x043EU) return 0x04E7U; // ӧ
        if (base == 0x0423U) return 0x04F0U; // Ӱ
        if (base == 0x0443U) return 0x04F1U; // ӱ
        if (base == 0x0041U) return 0x00C4U; // Ä
        if (base == 0x0061U) return 0x00E4U; // ä
        if (base == 0x004FU) return 0x00D6U; // Ö
        if (base == 0x006FU) return 0x00F6U; // ö
        if (base == 0x0055U) return 0x00DCU; // Ü
        if (base == 0x0075U) return 0x00FCU; // ü
    } else if (combining == 0x0304U) { // Combining macron
        if (base == 0x0418U) return 0x04E2U; // Ӣ
        if (base == 0x0438U) return 0x04E3U; // ӣ
        if (base == 0x0423U) return 0x04EEU; // Ӯ
        if (base == 0x0443U) return 0x04EFU; // ӯ
    } else if (combining == 0x0301U) { // Combining acute
        if (base == 0x0041U) return 0x00C1U;
        if (base == 0x0061U) return 0x00E1U;
        if (base == 0x0045U) return 0x00C9U;
        if (base == 0x0065U) return 0x00E9U;
        if (base == 0x0049U) return 0x00CDU;
        if (base == 0x0069U) return 0x00EDU;
        if (base == 0x004FU) return 0x00D3U;
        if (base == 0x006FU) return 0x00F3U;
        if (base == 0x0055U) return 0x00DAU;
        if (base == 0x0075U) return 0x00FAU;
    } else if (combining == 0x0327U) { // Combining cedilla
        if (base == 0x0043U) return 0x00C7U;
        if (base == 0x0063U) return 0x00E7U;
    }
    return 0;
}

std::string toAsciiLower(std::string_view value) {
    std::string lowered(value);
    for (char& ch : lowered) {
        ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
    }
    return lowered;
}

bool isWhitespaceCodepoint(std::uint32_t cp) noexcept {
    return cp == 0x20U || cp == 0x09U || cp == 0x0AU || cp == 0x0DU || cp == 0x0BU || cp == 0x0CU ||
           cp == 0x00A0U || cp == 0x2000U || (cp >= 0x2001U && cp <= 0x200AU) || cp == 0x202FU ||
           cp == 0x205FU || cp == 0x3000U;
}

bool isDisallowedControlOrBidi(std::uint32_t cp) noexcept {
    if (cp < 0x20U || cp == 0x7FU || (cp >= 0x80U && cp <= 0x9FU)) return true;
    if ((cp >= 0x200EU && cp <= 0x200FU) || (cp >= 0x202AU && cp <= 0x202EU) ||
        (cp >= 0x2066U && cp <= 0x2069U) || cp == 0xFEFFU || cp == 0xFFFDU) {
        return true;
    }
    return cp == 0x00ADU || cp == 0x200BU || cp == 0x200CU || cp == 0x2060U;
}

bool isForbiddenFilenameAscii(std::uint32_t cp) noexcept {
    switch (cp) {
    case '/': case '\\': case ':': case '*': case '?':
    case '"': case '<': case '>': case '|': case '\'':
        return true;
    default:
        return false;
    }
}

bool isAllowedLetterNumberOrMark(std::uint32_t cp) noexcept {
    if ((cp >= 'a' && cp <= 'z') || (cp >= 'A' && cp <= 'Z') || (cp >= '0' && cp <= '9')) {
        return true;
    }
    if (cp < 0x80U) return false;
    // Allow Latin Extended, Cyrillic (+ Kyrgyz/Kazakh extensions), Greek, Arabic/Hebrew letters & marks,
    // CJK, Hangul, Kana, Devanagari, Combining Diacritical Marks.
    if ((cp >= 0x00C0U && cp <= 0x024FU) || // Latin-1 Supplement / Extended-A/B
        (cp >= 0x0300U && cp <= 0x036FU) || // Combining marks
        (cp >= 0x0370U && cp <= 0x052FU) || // Greek, Cyrillic, Cyrillic Supplement (ң, ө, ү, etc.)
        (cp >= 0x0530U && cp <= 0x06FFU) || // Armenian, Hebrew, Arabic
        (cp >= 0x0900U && cp <= 0x109FU) || // Indic, Georgian, etc.
        (cp >= 0x1E00U && cp <= 0x1FFFU) || // Latin Extended Additional
        (cp >= 0x2DE0U && cp <= 0x2DFFU) || // Cyrillic Extended-A
        (cp >= 0x3040U && cp <= 0x31BFU) || // Kana/Bopomofo
        (cp >= 0x4E00U && cp <= 0x9FFFU) || // CJK Unified
        (cp >= 0xA640U && cp <= 0xA69FU) || // Cyrillic Extended-B
        (cp >= 0xAC00U && cp <= 0xD7AFU)) { // Hangul
        return true;
    }
    return false;
}

bool isWindowsReservedName(std::string_view value) {
    const auto lower = toAsciiLower(value);
    if (lower == "con" || lower == "prn" || lower == "aux" || lower == "nul") return true;
    if (lower.size() == 4 && (lower.substr(0, 3) == "com" || lower.substr(0, 3) == "lpt")) {
        return lower[3] >= '1' && lower[3] <= '9';
    }
    return false;
}

std::string trimEdgeSeparators(std::string_view value) {
    while (!value.empty() && (value.front() == '.' || value.front() == '_' || value.front() == '-' || value.front() == ' ')) {
        value.remove_prefix(1);
    }
    while (!value.empty() && (value.back() == '.' || value.back() == '_' || value.back() == '-' || value.back() == ' ')) {
        value.remove_suffix(1);
    }
    return std::string(value);
}

std::string stripDisallowedCodepoints(std::string_view nfc) {
    std::string out;
    out.reserve(nfc.size());
    bool prevSep = false;
    std::size_t cursor = 0;
    while (cursor < nfc.size()) {
        std::uint32_t cp = 0;
        if (!decodeUtf8Next(nfc, cursor, cp)) break;
        if (isDisallowedControlOrBidi(cp) || isForbiddenFilenameAscii(cp)) {
            if (!prevSep) {
                out.push_back('_');
                prevSep = true;
            }
            continue;
        }
        if (isWhitespaceCodepoint(cp) || cp == '_' || cp == '-') {
            const char sep = cp == '-' ? '-' : '_';
            if (!prevSep) {
                out.push_back(sep);
                prevSep = true;
            }
            continue;
        }
        if (isAllowedLetterNumberOrMark(cp)) {
            appendUtf8Codepoint(out, cp);
            prevSep = false;
        } else if (!prevSep) {
            out.push_back('_');
            prevSep = true;
        }
    }
    auto replaceAll = [&](std::string_view from, std::string_view to) {
        std::size_t pos = 0;
        while ((pos = out.find(from, pos)) != std::string::npos) {
            out.replace(pos, from.size(), to);
        }
    };
    replaceAll("__", "_");
    replaceAll("--", "-");
    return trimEdgeSeparators(out);
}

std::string truncateUtf8Bytes(std::string_view text, std::size_t maxBytes) {
    if (text.size() <= maxBytes) return std::string(text);
    std::size_t end = maxBytes;
    while (end > 0 && (static_cast<unsigned char>(text[end]) & 0xC0U) == 0x80U) {
        --end;
    }
    // Avoid splitting an ASCII/base scalar followed by a trailing combining mark if truncated inside a cluster.
    return std::string(text.substr(0, end));
}

std::string formatLocalMinuteStem(std::uint64_t epochMs, int offsetMinutes) {
    const int clampedOffset = std::clamp(offsetMinutes, -14 * 60, 14 * 60);
    const long long localSeconds = static_cast<long long>(epochMs / 1000ULL) +
                                   static_cast<long long>(clampedOffset) * 60LL;
    const long long floorDays = localSeconds >= 0
        ? localSeconds / 86400LL
        : (localSeconds - 86399LL) / 86400LL;
    const long long secondOfDay = localSeconds - floorDays * 86400LL;
    const long long shiftedDays = floorDays + 719468LL;
    const long long era = (shiftedDays >= 0 ? shiftedDays : shiftedDays - 146096LL) / 146097LL;
    const auto dayOfEra = static_cast<unsigned long long>(shiftedDays - era * 146097LL);
    const auto yearOfEra = (dayOfEra - dayOfEra / 1460ULL + dayOfEra / 36524ULL - dayOfEra / 146096ULL) / 365ULL;
    const long long year = static_cast<long long>(yearOfEra) + era * 400LL;
    const auto dayOfYear = dayOfEra - (365ULL * yearOfEra + yearOfEra / 4ULL - yearOfEra / 100ULL);
    const auto monthPrime = (5ULL * dayOfYear + 2ULL) / 153ULL;
    const auto day = dayOfYear - (153ULL * monthPrime + 2ULL) / 5ULL + 1ULL;
    const auto month = monthPrime < 10ULL ? monthPrime + 3ULL : monthPrime - 9ULL;
    const long long civilYear = std::clamp(year + (month <= 2ULL ? 1LL : 0LL), 1970LL, 9999LL);
    char buffer[24]{};
    std::snprintf(buffer, sizeof(buffer), "%04lld-%02llu-%02llu_%02lld-%02lld",
                  civilYear, month, day,
                  secondOfDay / 3600LL, (secondOfDay % 3600LL) / 60LL);
    return std::string(buffer);
}

bool containsSkKey(std::string_view text) {
    for (std::size_t i = 0; i + 11 <= text.size(); ++i) {
        if ((text[i] == 's' || text[i] == 'S') &&
            (text[i + 1] == 'k' || text[i + 1] == 'K') &&
            text[i + 2] == '-') {
            if (i > 0) {
                const auto prev = static_cast<unsigned char>(text[i - 1]);
                if (std::isalnum(prev)) continue;
            }
            std::size_t run = 0;
            while (i + 3 + run < text.size()) {
                const auto c = static_cast<unsigned char>(text[i + 3 + run]);
                if (!std::isalnum(c) && c != '_' && c != '-') break;
                ++run;
            }
            if (run >= 8) return true;
        }
    }
    return false;
}

bool containsEmailOrDomainPath(std::string_view lower) {
    // Email: token@host.tld
    for (std::size_t at = 0; at < lower.size(); ++at) {
        if (lower[at] == '@' && at > 0 && at + 4 < lower.size()) {
            const auto prev = static_cast<unsigned char>(lower[at - 1]);
            const auto next = static_cast<unsigned char>(lower[at + 1]);
            if ((std::isalnum(prev) || prev == '.' || prev == '_' || prev == '+' || prev == '-' || prev == '%') &&
                (std::isalnum(next) || next == '.')) {
                const auto dot = lower.find('.', at + 2);
                if (dot != std::string_view::npos && dot + 2 < lower.size()) {
                    return true;
                }
            }
        }
    }
    // Domain + path: label.tld/path
    for (std::size_t slash = 0; slash < lower.size(); ++slash) {
        if (lower[slash] == '/' && slash >= 4 && slash + 1 < lower.size() &&
            !std::isspace(static_cast<unsigned char>(lower[slash + 1]))) {
            std::size_t start = slash;
            while (start > 0) {
                const auto c = static_cast<unsigned char>(lower[start - 1]);
                if (!std::isalnum(c) && c != '-' && c != '.') break;
                --start;
            }
            const auto host = lower.substr(start, slash - start);
            const auto dot = host.rfind('.');
            if (dot != std::string_view::npos && dot > 0 && host.size() - dot - 1 >= 2) {
                bool validTld = true;
                for (std::size_t k = dot + 1; k < host.size(); ++k) {
                    if (!std::isalpha(static_cast<unsigned char>(host[k]))) validTld = false;
                }
                if (validTld) return true;
            }
        }
    }
    return false;
}

} // namespace

std::string RecordingFileNaming::normalizeUtf8Nfc(std::string_view value) {
    if (value.empty()) return {};
#ifdef _WIN32
    if (value.size() <= 65536) {
        const int wideLen = MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0);
        if (wideLen > 0) {
            std::wstring wide(static_cast<std::size_t>(wideLen), L'\0');
            if (MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), wide.data(), wideLen) == wideLen) {
                int normLen = NormalizeString(NormalizationC, wide.data(), wideLen, nullptr, 0);
                if (normLen > 0) {
                    std::wstring normalized(static_cast<std::size_t>(normLen), L'\0');
                    const int actualLen = NormalizeString(NormalizationC, wide.data(), wideLen, normalized.data(), normLen);
                    if (actualLen > 0) {
                        const int utf8Len = WideCharToMultiByte(CP_UTF8, 0, normalized.data(), actualLen, nullptr, 0, nullptr, nullptr);
                        if (utf8Len > 0) {
                            std::string out(static_cast<std::size_t>(utf8Len), '\0');
                            if (WideCharToMultiByte(CP_UTF8, 0, normalized.data(), actualLen, out.data(), utf8Len, nullptr, nullptr) == utf8Len) {
                                return out;
                            }
                        }
                    }
                }
            }
        }
    }
#endif
    std::vector<std::uint32_t> codepoints;
    codepoints.reserve(value.size());
    std::size_t cursor = 0;
    while (cursor < value.size()) {
        std::uint32_t cp = 0;
        if (!decodeUtf8Next(value, cursor, cp)) break;
        if (!codepoints.empty()) {
            if (const auto composed = composePortableNfcPair(codepoints.back(), cp)) {
                codepoints.back() = composed;
                continue;
            }
        }
        codepoints.push_back(cp);
    }
    std::string out;
    out.reserve(value.size());
    for (const auto cp : codepoints) {
        appendUtf8Codepoint(out, cp);
    }
    return out;
}

bool RecordingFileNaming::containsUnsafePattern(std::string_view value) {
    const auto lower = toAsciiLower(value);
    if (lower.find("http://") != std::string::npos ||
        lower.find("https://") != std::string::npos ||
        lower.find("www.") != std::string::npos ||
        lower.find("token=") != std::string::npos ||
        lower.find("password") != std::string::npos ||
        lower.find("bearer ") != std::string::npos) {
        return true;
    }
    return containsSkKey(lower) || containsEmailOrDomainPath(lower);
}

std::string RecordingFileNaming::sanitizeContextComponent(std::string_view raw) {
    const auto nfc = trimEdgeSeparators(normalizeUtf8Nfc(raw));
    if (nfc.empty() || containsUnsafePattern(nfc)) return std::string(kDefaultFileContext);
    const auto cleaned = stripDisallowedCodepoints(nfc);
    const auto truncated = trimEdgeSeparators(truncateUtf8Bytes(cleaned, kMaxFileContextUtf8Bytes));
    if (truncated.empty() || isWindowsReservedName(truncated)) {
        return std::string(kDefaultFileContext);
    }
    return normalizeUtf8Nfc(truncated);
}

std::optional<std::string> RecordingFileNaming::sanitizeFileStem(std::string_view raw) {
    const auto trimmed = trimEdgeSeparators(raw);
    const auto nfc = normalizeUtf8Nfc(trimmed);
    if (nfc.empty() ||
        nfc.find('/') != std::string::npos ||
        nfc.find('\\') != std::string::npos ||
        nfc.find("..") != std::string::npos ||
        containsUnsafePattern(nfc)) {
        return std::nullopt;
    }
    const auto cleaned = stripDisallowedCodepoints(nfc);
    const auto truncated = trimEdgeSeparators(truncateUtf8Bytes(cleaned, kMaxFileStemUtf8Bytes));
    if (truncated.empty() || isWindowsReservedName(truncated)) {
        return std::nullopt;
    }
    return normalizeUtf8Nfc(truncated);
}

bool RecordingFileNaming::isCanonicalFileStem(std::string_view stem) {
    if (stem.size() < 24 || stem.size() > kMaxFileStemUtf8Bytes) return false;
    const auto sanitized = sanitizeFileStem(stem);
    if (!sanitized || *sanitized != stem) return false;
    const auto isDigit = [](char c) { return c >= '0' && c <= '9'; };
    const auto isHexLower = [](char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'); };
    // Prefix: YYYY-MM-DD_HH-MM_
    if (!isDigit(stem[0]) || !isDigit(stem[1]) || !isDigit(stem[2]) || !isDigit(stem[3]) ||
        stem[4] != '-' || !isDigit(stem[5]) || !isDigit(stem[6]) || stem[7] != '-' ||
        !isDigit(stem[8]) || !isDigit(stem[9]) || stem[10] != '_' ||
        !isDigit(stem[11]) || !isDigit(stem[12]) || stem[13] != '-' ||
        !isDigit(stem[14]) || !isDigit(stem[15]) || stem[16] != '_') {
        return false;
    }
    // Suffix: _<6-hex>
    if (stem[stem.size() - 7] != '_') return false;
    for (std::size_t i = stem.size() - 6; i < stem.size(); ++i) {
        if (!isHexLower(stem[i])) return false;
    }
    // Non-empty context between position 17 and stem.size() - 7
    if (stem.size() - 7 <= 17) return false;
    const auto context = stem.substr(17, stem.size() - 24);
    return !isWindowsReservedName(context);
}

std::string RecordingFileNaming::stableSuffix(std::string_view directoryId, std::string_view sessionId) {
    std::string combined;
    combined.reserve(directoryId.size() + 1 + sessionId.size());
    combined.append(directoryId);
    combined.push_back('|');
    combined.append(sessionId);
    const auto hex = sha256(combined);
    if (hex.size() >= 6) return hex.substr(0, 6);
    std::string padded = hex;
    padded.resize(6, '0');
    return padded;
}

std::string RecordingFileNaming::buildCanonicalFileStem(
    std::uint64_t startedAtMs,
    int displayTimezoneOffsetMinutes,
    std::string_view contextLabel,
    std::string_view directoryId,
    std::string_view sessionId) {
    const auto datePrefix = formatLocalMinuteStem(startedAtMs, displayTimezoneOffsetMinutes);
    const auto suffix = stableSuffix(directoryId, sessionId);
    auto context = sanitizeContextComponent(contextLabel);
    std::string candidate = datePrefix + "_" + context + "_" + suffix;
    if (candidate.size() > kMaxFileStemUtf8Bytes) {
        const std::size_t overhead = datePrefix.size() + suffix.size() + 2;
        const std::size_t maxContext = overhead < kMaxFileStemUtf8Bytes
            ? (std::max)(std::size_t{8}, kMaxFileStemUtf8Bytes - overhead)
            : std::size_t{8};
        const auto shortened = trimEdgeSeparators(truncateUtf8Bytes(context, maxContext));
        context = shortened.empty() ? std::string(kDefaultFileContext) : shortened;
        candidate = datePrefix + "_" + context + "_" + suffix;
    }
    return normalizeUtf8Nfc(candidate);
}

bool RecordingFileNaming::isSafeLocalBasename(
    std::string_view rawFileName,
    std::string_view expectedExtension) {
    if (rawFileName.empty() || rawFileName.size() > kMaxTrackFileNameUtf8Bytes) return false;
    const auto nfc = normalizeUtf8Nfc(rawFileName);
    if (nfc != rawFileName || nfc.front() == '.' ||
        nfc.find('/') != std::string::npos || nfc.find('\\') != std::string::npos ||
        nfc.find("..") != std::string::npos) {
        return false;
    }
    const auto extLower = "." + toAsciiLower(expectedExtension);
    if (nfc.size() <= extLower.size()) return false;
    if (toAsciiLower(std::string_view(nfc).substr(nfc.size() - extLower.size())) != extLower) {
        return false;
    }
    const auto stem = std::string_view(nfc).substr(0, nfc.size() - extLower.size());
    const auto dotPos = stem.find('.');
    const auto stemPrefix = dotPos == std::string_view::npos ? stem : stem.substr(0, dotPos);
    if (trimEdgeSeparators(stem).empty() || isWindowsReservedName(stem) || isWindowsReservedName(stemPrefix) ||
        containsUnsafePattern(stem)) {
        return false;
    }
    std::size_t cursor = 0;
    while (cursor < nfc.size()) {
        std::uint32_t cp = 0;
        if (!decodeUtf8Next(nfc, cursor, cp)) break;
        if (isDisallowedControlOrBidi(cp) || isForbiddenFilenameAscii(cp)) return false;
    }
    return true;
}

} // namespace graf::windows
