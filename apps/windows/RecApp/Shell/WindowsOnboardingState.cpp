#include "WindowsOnboardingState.h"

#include "../Contracts/JsonReader.h"
#include "../Contracts/JsonString.h"
#include "../Storage/Sha256.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <random>

namespace graf::windows {
namespace {

std::string base64UrlEncode(const std::uint8_t* bytes, std::size_t size) {
    static constexpr char kTable[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    std::string out;
    out.reserve(((size + 2) / 3) * 4);
    std::size_t i = 0;
    while (i + 3 <= size) {
        const std::uint32_t v = (static_cast<std::uint32_t>(bytes[i]) << 16) |
                                (static_cast<std::uint32_t>(bytes[i + 1]) << 8) |
                                static_cast<std::uint32_t>(bytes[i + 2]);
        out.push_back(kTable[(v >> 18) & 63]);
        out.push_back(kTable[(v >> 12) & 63]);
        out.push_back(kTable[(v >> 6) & 63]);
        out.push_back(kTable[v & 63]);
        i += 3;
    }
    const std::size_t rem = size - i;
    if (rem == 1) {
        const std::uint32_t v = static_cast<std::uint32_t>(bytes[i]) << 16;
        out.push_back(kTable[(v >> 18) & 63]);
        out.push_back(kTable[(v >> 12) & 63]);
    } else if (rem == 2) {
        const std::uint32_t v = (static_cast<std::uint32_t>(bytes[i]) << 16) |
                                (static_cast<std::uint32_t>(bytes[i + 1]) << 8);
        out.push_back(kTable[(v >> 18) & 63]);
        out.push_back(kTable[(v >> 12) & 63]);
        out.push_back(kTable[(v >> 6) & 63]);
    }
    return out;
}

std::array<std::uint8_t, 32> hexToBytes32(std::string_view hex) {
    std::array<std::uint8_t, 32> out{};
    const auto nibble = [](char c) -> std::uint8_t {
        if (c >= '0' && c <= '9') return static_cast<std::uint8_t>(c - '0');
        if (c >= 'a' && c <= 'f') return static_cast<std::uint8_t>(10 + (c - 'a'));
        if (c >= 'A' && c <= 'F') return static_cast<std::uint8_t>(10 + (c - 'A'));
        return 0;
    };
    for (std::size_t i = 0; i < 32 && (i * 2 + 1) < hex.size(); ++i) {
        out[i] = static_cast<std::uint8_t>((nibble(hex[i * 2]) << 4) | nibble(hex[i * 2 + 1]));
    }
    return out;
}

std::string randomVerifier() {
    std::array<std::uint8_t, 32> bytes{};
    std::random_device rd;
    for (auto& b : bytes) {
        b = static_cast<std::uint8_t>(rd() & 0xFF);
    }
    return base64UrlEncode(bytes.data(), bytes.size());
}

std::string toLowerAscii(std::string_view input) {
    std::string out;
    out.reserve(input.size());
    for (unsigned char c : input) {
        out.push_back(static_cast<char>(std::tolower(c)));
    }
    return out;
}

std::string escapeJsonString(std::string_view input) {
    std::string out;
    out.reserve(input.size() + 8);
    for (unsigned char c : input) {
        switch (c) {
        case '"': out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (c >= 0x20) out.push_back(static_cast<char>(c));
            break;
        }
    }
    return out;
}

} // namespace

std::string WindowsOnboardingState::serializeFlags(const WindowsOnboardingFlags& flags) {
    return std::string("{") +
           "\"completed\":" + (flags.completed ? "true" : "false") +
           ",\"deferred\":" + (flags.deferred ? "true" : "false") +
           ",\"firstRecordingHintSeen\":" + (flags.firstRecordingHintSeen ? "true" : "false") +
           ",\"firstCloseHintSeen\":" + (flags.firstCloseHintSeen ? "true" : "false") +
           ",\"allowSystemAudioOnly\":" + (flags.allowSystemAudioOnly ? "true" : "false") +
           ",\"resumeStep\":" + std::to_string(static_cast<int>(flags.resumeStep)) +
           "}";
}

WindowsOnboardingFlags WindowsOnboardingState::parseFlags(std::string_view serialized) noexcept {
    WindowsOnboardingFlags flags;
    const auto readBool = [&](std::string_view key) -> bool {
        const std::string needle = "\"" + std::string(key) + "\":";
        const auto pos = serialized.find(needle);
        if (pos == std::string_view::npos) return false;
        return serialized.substr(pos + needle.size(), 4) == "true";
    };
    flags.completed = readBool("completed");
    flags.deferred = readBool("deferred");
    flags.firstRecordingHintSeen = readBool("firstRecordingHintSeen");
    flags.firstCloseHintSeen = readBool("firstCloseHintSeen");
    flags.allowSystemAudioOnly = readBool("allowSystemAudioOnly");
    const std::string stepNeedle = "\"resumeStep\":";
    const auto pos = serialized.find(stepNeedle);
    if (pos != std::string_view::npos && pos + stepNeedle.size() < serialized.size()) {
        const char ch = serialized[pos + stepNeedle.size()];
        if (ch >= '0' && ch <= '3') {
            flags.resumeStep = static_cast<WindowsOnboardingStep>(ch - '0');
        }
    }
    return flags;
}

std::string WindowsOnboardingState::computePkceS256Challenge(std::string_view verifier) {
    const auto digestHex = sha256(verifier);
    const auto digestBytes = hexToBytes32(digestHex);
    return base64UrlEncode(digestBytes.data(), digestBytes.size());
}

WindowsBrowserAuthStart WindowsOnboardingState::prepareBrowserAuth(
    std::string_view origin,
    std::string_view provider,
    std::string_view authProvider,
    std::string_view scheme,
    std::string_view verifierOverride) {
    WindowsBrowserAuthStart out;
    out.codeVerifier = verifierOverride.empty() ? randomVerifier() : std::string(verifierOverride);
    out.codeChallenge = computePkceS256Challenge(out.codeVerifier);
    const auto normalizedScheme = (scheme == "grafrec-dev") ? "grafrec-dev" : "grafrec";
    const auto normalizedProvider = toLowerAscii(provider);
    if (normalizedProvider != "yandex" && normalizedProvider != "vk") {
        return {};
    }
    out.browserUrl = std::string(origin) + "/desktop/auth/start?provider=" + normalizedProvider +
                     "&challenge=" + out.codeChallenge +
                     "&scheme=" + normalizedScheme +
                     "&next=%2Fdesktop%2Fmeetings";
    if (normalizedProvider == "vk" && (authProvider == "mail_ru" || authProvider == "ok_ru")) {
        out.browserUrl += "&auth_provider=" + std::string(authProvider);
    }
    return out;
}

std::optional<std::string> WindowsOnboardingState::parseAuthCallbackCode(std::string_view uri) {
    const auto lower = toLowerAscii(uri);
    std::size_t prefixLen = 0;
    if (lower.rfind("grafrec://auth?", 0) == 0) prefixLen = 15;
    else if (lower.rfind("grafrec-dev://auth?", 0) == 0) prefixLen = 19;
    else return std::nullopt;
    auto query = uri.substr(prefixLen);
    if (const auto frag = query.find('#'); frag != std::string_view::npos) {
        query = query.substr(0, frag);
    }
    std::size_t pos = 0;
    while (pos < query.size()) {
        const auto amp = query.find('&', pos);
        const auto pair = query.substr(pos, amp == std::string_view::npos ? std::string_view::npos : amp - pos);
        if (pair.rfind("code=", 0) == 0) {
            const auto value = pair.substr(5);
            if (value.size() >= 16 && value.size() <= 128 &&
                std::all_of(value.begin(), value.end(), [](unsigned char c) {
                    return std::isalnum(c) || c == '-' || c == '_';
                })) {
                return std::string(value);
            }
            return std::nullopt;
        }
        if (amp == std::string_view::npos) break;
        pos = amp + 1;
    }
    return std::nullopt;
}

std::optional<std::string> WindowsOnboardingState::normalizeManualCode(std::string_view raw) {
    std::string digits;
    digits.reserve(6);
    for (unsigned char c : raw) {
        if (std::isdigit(c)) digits.push_back(static_cast<char>(c));
        else if (c != ' ' && c != '-' && c != '\t') return std::nullopt;
    }
    if (digits.size() != 6) return std::nullopt;
    return digits;
}

WindowsWebViewFailureGuidance WindowsOnboardingState::classifyWebViewFailure(std::string_view failureDetail) {
    const auto lower = toLowerAscii(failureDetail);
    WindowsWebViewFailureGuidance guidance;
    if (lower.find("environment") != std::string::npos ||
        lower.find("0x80070002") != std::string::npos ||
        lower.find("webview2") != std::string::npos) {
        guidance.isMissingWebViewRuntime = true;
        guidance.title = "Нужен компонент Microsoft Edge WebView2";
        guidance.detail =
            "Для отображения кабинета GRAF требуется стандартный компонент Windows — Microsoft Edge WebView2. "
            "Запись и локальное сохранение работают отдельно. Установите WebView2 и нажмите «Проверить снова».";
        guidance.actionLabel = "Скачать WebView2";
        guidance.downloadUrl = std::string(kWebView2DownloadUrl);
        return guidance;
    }
    guidance.title = "Не удалось открыть кабинет";
    guidance.detail = "Запись на этом компьютере остаётся доступной. Проверьте интернет и повторите загрузку.";
    guidance.actionLabel = "Повторить загрузку";
    return guidance;
}

std::string WindowsOnboardingState::formatMicrophoneGuide(std::string_view appDisplayName) {
    const std::string name = appDisplayName.empty() ? "GRAF" : std::string(appDisplayName);
    return "Звук собеседников на Windows уже готов к записи. Включите микрофон, чтобы в запись попал и ваш голос:\n\n"
           "1. Откройте «Параметры Windows → Конфиденциальность и защита → Микрофон».\n"
           "2. Включите «Доступ к микрофону» и «Разрешить классическим приложениям доступ к микрофону».\n"
           "3. Убедитесь, что переключатель включён рядом с «" + name + "».\n\n"
           "Окно GRAF автоматически обновится, как только вы включите доступ.";
}

std::string WindowsOnboardingState::readinessBridgeJson(
    bool permissionsReady,
    bool microphoneReady,
    bool autoStartEnabled,
    std::string_view appDisplayName) {
    const std::string name = appDisplayName.empty() ? "GRAF" : std::string(appDisplayName);
    return std::string("{\"platform\":\"windows\",\"permissionsReady\":") +
           (permissionsReady ? "true" : "false") +
           ",\"microphoneReady\":" + (microphoneReady ? "true" : "false") +
           ",\"systemAudioReady\":true,\"autoStartEnabled\":" + (autoStartEnabled ? "true" : "false") +
           ",\"appDisplayName\":\"" + escapeJsonString(name) + "\"}";
}

} // namespace graf::windows
