#include "../../RecApp/MeetingDetection/AutomaticRecordingPolicy.h"
#include "../../RecApp/MeetingDetection/VerifiedTargetRegistry.h"
#include "../../RecApp/MeetingDetection/WindowsBrowserExtensionBridge.h"
#include "../../RecApp/Shell/AutomaticRecordingPrompt.h"
#include "../../RecApp/Shell/MeetingReminderPresenter.h"
#include "../../RecApp/Shell/RecordingIndicator.h"
#include "../../RecApp/Shell/RecordingNoticePresenter.h"
#include "../../RecApp/Shell/RecordingOutcomeText.h"
#include "../../RecApp/Shell/WindowsAppUpdateController.h"
#include "../../RecApp/Shell/WindowsOnboardingState.h"
#include "../../RecApp/Support/AppStrings.h"
#include "../../RecApp/Upload/DesktopHttpTransport.h"
#include "../../RecApp/Web/AgentConnectorsService.h"
#include "../../RecApp/Web/NativeSettingsBridge.h"
#include "../../RecApp/Web/WebView2Host.h"
#include "../../RecApp/Web/WebViewBridge.h"

#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <set>
#include <string>
#include <string_view>
#include <vector>

namespace {

using namespace graf::windows;

bool isValidUtf8AndDecode(std::string_view input, std::vector<std::uint32_t>& outCodepoints) {
    outCodepoints.clear();
    std::size_t i = 0;
    while (i < input.size()) {
        const auto lead = static_cast<unsigned char>(input[i]);
        if (lead < 0x80U) {
            outCodepoints.push_back(lead);
            ++i;
            continue;
        }
        std::size_t width = 0;
        std::uint32_t cp = 0;
        std::uint32_t minCp = 0;
        if ((lead & 0xE0U) == 0xC0U) {
            width = 2;
            cp = lead & 0x1FU;
            minCp = 0x80U;
        } else if ((lead & 0xF0U) == 0xE0U) {
            width = 3;
            cp = lead & 0x0FU;
            minCp = 0x800U;
        } else if ((lead & 0xF8U) == 0xF0U) {
            width = 4;
            cp = lead & 0x07U;
            minCp = 0x10000U;
        } else {
            return false;
        }
        if (i + width > input.size()) return false;
        for (std::size_t k = 1; k < width; ++k) {
            const auto cont = static_cast<unsigned char>(input[i + k]);
            if ((cont & 0xC0U) != 0x80U) return false;
            cp = (cp << 6) | (cont & 0x3FU);
        }
        if (cp < minCp || cp > 0x10FFFFU || (cp >= 0xD800U && cp <= 0xDFFFU)) return false;
        outCodepoints.push_back(cp);
        i += width;
    }
    return true;
}

bool decodeWide(std::wstring_view input, std::vector<std::uint32_t>& outCodepoints) {
    outCodepoints.clear();
    for (std::size_t i = 0; i < input.size(); ++i) {
        const auto ch = static_cast<std::uint32_t>(input[i]);
        if (ch >= 0xD800U && ch <= 0xDBFFU) {
            if (i + 1 >= input.size()) return false;
            const auto low = static_cast<std::uint32_t>(input[++i]);
            if (low < 0xDC00U || low > 0xDFFFU) return false;
            outCodepoints.push_back(0x10000U + (((ch - 0xD800U) << 10) | (low - 0xDC00U)));
        } else if (ch >= 0xDC00U && ch <= 0xDFFFU) {
            return false;
        } else {
            outCodepoints.push_back(ch);
        }
    }
    return true;
}

std::size_t utf16CodeUnitCount(std::wstring_view input) {
    std::vector<std::uint32_t> cps;
    assert(decodeWide(input, cps));
    std::size_t count = 0;
    for (const auto cp : cps) {
        count += (cp > 0xFFFFU) ? 2 : 1;
    }
    return count;
}

bool hasCyrillic(const std::vector<std::uint32_t>& cps) {
    for (const auto cp : cps) {
        if ((cp >= 0x0400U && cp <= 0x04FFU) || (cp >= 0x0500U && cp <= 0x052FU)) return true;
    }
    return false;
}

bool hasYo(const std::vector<std::uint32_t>& cps) {
    for (const auto cp : cps) {
        if (cp == 0x0451U || cp == 0x0401U) return true;
    }
    return false;
}

std::set<int> extractPlaceholders(std::string_view text) {
    std::set<int> result;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '{' && i + 2 < text.size() && text[i + 1] >= '0' && text[i + 1] <= '9' && text[i + 2] == '}') {
            result.insert(text[i + 1] - '0');
            i += 2;
        }
    }
    return result;
}

std::set<int> extractPlaceholdersWide(std::wstring_view text) {
    std::set<int> result;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] == L'{' && i + 2 < text.size() && text[i + 1] >= L'0' && text[i + 1] <= L'9' && text[i + 2] == L'}') {
            result.insert(static_cast<int>(text[i + 1] - L'0'));
            i += 2;
        }
    }
    return result;
}

void testSystemLocaleResolution() {
    assert(AppStrings::ResolveSystemLocale(L"ru-RU") == AppLocale::Ru);
    assert(AppStrings::ResolveSystemLocale(L"ru") == AppLocale::Ru);
    assert(AppStrings::ResolveSystemLocale(L"RU_ru") == AppLocale::Ru);
    assert(AppStrings::ResolveSystemLocale(L"ru-BY") == AppLocale::Ru);
    assert(AppStrings::ResolveSystemLocale(L"  ru-KZ  ") == AppLocale::Ru);

    assert(AppStrings::ResolveSystemLocale(L"en-US") == AppLocale::En);
    assert(AppStrings::ResolveSystemLocale(L"en-GB") == AppLocale::En);
    assert(AppStrings::ResolveSystemLocale(L"en") == AppLocale::En);
    assert(AppStrings::ResolveSystemLocale(L"de-DE") == AppLocale::En);
    assert(AppStrings::ResolveSystemLocale(L"kk-KZ") == AppLocale::En);
    assert(AppStrings::ResolveSystemLocale(L"fr-FR") == AppLocale::En);

    // Empty/whitespace falls back to Ru to preserve safe default behavior.
    assert(AppStrings::ResolveSystemLocale(L"") == AppLocale::Ru);
    assert(AppStrings::ResolveSystemLocale(L"   ") == AppLocale::Ru);

    assert(AppStrings::ResolveSystemLocale("ru-RU") == AppLocale::Ru);
    assert(AppStrings::ResolveSystemLocale("en-US") == AppLocale::En);
    assert(AppStrings::ResolveSystemLocale("de-DE") == AppLocale::En);
    assert(AppStrings::ResolveSystemLocale("") == AppLocale::Ru);

    assert(AppStrings::ParseExplicitLocale("ru-RU") == AppLocale::Ru);
    assert(AppStrings::ParseExplicitLocale("ru") == AppLocale::Ru);
    assert(AppStrings::ParseExplicitLocale("en-US") == AppLocale::En);
    assert(AppStrings::ParseExplicitLocale("en-GB") == AppLocale::En);
    assert(AppStrings::ParseExplicitLocale("en") == AppLocale::En);
    assert(!AppStrings::ParseExplicitLocale("de-DE").has_value());
    assert(!AppStrings::ParseExplicitLocale("").has_value());
    assert(!AppStrings::ParseExplicitLocale("ru-RU-extra;bad").has_value());

    assert(AppStrings::ParseLocaleMode("auto") == AppLocaleMode::Auto);
    assert(AppStrings::ParseLocaleMode("manual") == AppLocaleMode::Manual);
    assert(!AppStrings::ParseLocaleMode("forced").has_value());
    assert(!AppStrings::ParseLocaleMode("").has_value());

    assert(AppStrings::LocaleTag(AppLocale::Ru) == L"ru-RU");
    assert(AppStrings::LocaleTag(AppLocale::En) == L"en-US");
    assert(AppStrings::LocaleTagUtf8(AppLocale::Ru) == "ru-RU");
    assert(AppStrings::LocaleTagUtf8(AppLocale::En) == "en-US");
    assert(AppStrings::LanguageCodeUtf8(AppLocale::Ru) == "ru");
    assert(AppStrings::LanguageCodeUtf8(AppLocale::En) == "en");
    assert(AppStrings::LocaleModeToken(AppLocaleMode::Auto) == "auto");
    assert(AppStrings::LocaleModeToken(AppLocaleMode::Manual) == "manual");
}

void testLocaleStorePersistence() {
    const auto tempDir = std::filesystem::temp_directory_path() /
        ("graf-locale-store-test-" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    std::error_code ec;
    std::filesystem::create_directories(tempDir, ec);
    assert(!ec);
    struct Cleanup {
        std::filesystem::path dir;
        ~Cleanup() {
            std::error_code removeEc;
            std::filesystem::remove_all(dir, removeEc);
        }
    } cleanup{tempDir};

    const auto storePath = tempDir / "app-locale.txt";
    {
        AppLocaleStore store(storePath);
        assert(!store.hasSavedPreference());
        store.set({AppLocale::En, AppLocaleMode::Manual});
        assert(store.hasSavedPreference());
        assert(store.preference().locale == AppLocale::En);
        assert(store.preference().mode == AppLocaleMode::Manual);
    }
    {
        AppLocaleStore reloaded(storePath);
        assert(reloaded.hasSavedPreference());
        assert(reloaded.preference().locale == AppLocale::En);
        assert(reloaded.preference().mode == AppLocaleMode::Manual);

        AppStrings::ScopedLocale guard(AppLocale::Ru, AppLocaleMode::Auto);
        AppStrings::Initialize(reloaded);
        assert(AppStrings::GetLocale() == AppLocale::En);
        assert(AppStrings::GetLocaleMode() == AppLocaleMode::Manual);
    }
    {
        AppLocaleStore store(storePath);
        store.set({AppLocale::Ru, AppLocaleMode::Auto});
    }
    {
        AppLocaleStore reloaded(storePath);
        assert(reloaded.hasSavedPreference());
        assert(reloaded.preference().locale == AppLocale::Ru);
        assert(reloaded.preference().mode == AppLocaleMode::Auto);
    }
    {
        std::ofstream corrupt(storePath, std::ios::binary | std::ios::trunc);
        corrupt << "corrupted=garbage\n";
    }
    {
        AppLocaleStore reloaded(storePath);
        assert(!reloaded.hasSavedPreference());
    }
}

void testCompleteCatalogInvariants() {
    const auto count = static_cast<std::size_t>(StringId::Count);
    assert(count >= 250);
    std::vector<std::uint32_t> ruWideCps, ruUtf8Cps, enWideCps, enUtf8Cps;

    for (std::size_t i = 0; i < count; ++i) {
        const auto id = static_cast<StringId>(i);
        const auto ruW = AppStrings::Text(id, AppLocale::Ru);
        const auto ruU = AppStrings::TextUtf8(id, AppLocale::Ru);
        const auto enW = AppStrings::Text(id, AppLocale::En);
        const auto enU = AppStrings::TextUtf8(id, AppLocale::En);

        assert(!ruW.empty());
        assert(!ruU.empty());
        assert(!enW.empty());
        assert(!enU.empty());

        assert(decodeWide(ruW, ruWideCps));
        assert(isValidUtf8AndDecode(ruU, ruUtf8Cps));
        assert(ruWideCps == ruUtf8Cps);

        assert(decodeWide(enW, enWideCps));
        assert(isValidUtf8AndDecode(enU, enUtf8Cps));
        assert(enWideCps == enUtf8Cps);

        // Strict copy rules: zero ё/Ё in Russian, zero Cyrillic in English.
        assert(!hasYo(ruWideCps));
        assert(!hasYo(ruUtf8Cps));
        assert(!hasCyrillic(enWideCps));
        assert(!hasCyrillic(enUtf8Cps));

        // Placeholder sets must match between RU and EN (and between wide and UTF-8).
        const auto ruPlaceholders = extractPlaceholders(ruU);
        const auto enPlaceholders = extractPlaceholders(enU);
        assert(ruPlaceholders == enPlaceholders);
        assert(extractPlaceholdersWide(ruW) == ruPlaceholders);
        assert(extractPlaceholdersWide(enW) == enPlaceholders);
    }

    // Verify exact required English product terminology.
    assert(AppStrings::TextUtf8(StringId::CommonAutoRecord, AppLocale::En) == "Auto-record");
    assert(AppStrings::TextUtf8(StringId::CommonDeleteBoundary, AppLocale::En) ==
        "Delete this meeting everywhere GRAF controls.");
    assert(AppStrings::Format(StringId::ReminderStartsAt, AppLocale::En, {L"10:30"}) == L"Starts at 10:30");
    assert(AppStrings::FormatUtf8(StringId::AutoPromptBody, AppLocale::En, {"8"}) ==
        "Recording starts in 8s. Hover to pause the timer. System audio and your microphone will be recorded.");
}

void testPluralHelpers() {
    // Russian rules: 1->One, 2-4->Few, 5-20->Many, 21->One, 22-24->Few, 111->Many
    assert(AppStrings::PluralCategory(0, AppLocale::Ru) == PluralForm::Many);
    assert(AppStrings::PluralCategory(1, AppLocale::Ru) == PluralForm::One);
    assert(AppStrings::PluralCategory(2, AppLocale::Ru) == PluralForm::Few);
    assert(AppStrings::PluralCategory(4, AppLocale::Ru) == PluralForm::Few);
    assert(AppStrings::PluralCategory(5, AppLocale::Ru) == PluralForm::Many);
    assert(AppStrings::PluralCategory(11, AppLocale::Ru) == PluralForm::Many);
    assert(AppStrings::PluralCategory(12, AppLocale::Ru) == PluralForm::Many);
    assert(AppStrings::PluralCategory(14, AppLocale::Ru) == PluralForm::Many);
    assert(AppStrings::PluralCategory(21, AppLocale::Ru) == PluralForm::One);
    assert(AppStrings::PluralCategory(22, AppLocale::Ru) == PluralForm::Few);
    assert(AppStrings::PluralCategory(25, AppLocale::Ru) == PluralForm::Many);
    assert(AppStrings::PluralCategory(101, AppLocale::Ru) == PluralForm::One);
    assert(AppStrings::PluralCategory(111, AppLocale::Ru) == PluralForm::Many);

    // English rules: 1->One, everything else->Many
    assert(AppStrings::PluralCategory(0, AppLocale::En) == PluralForm::Many);
    assert(AppStrings::PluralCategory(1, AppLocale::En) == PluralForm::One);
    assert(AppStrings::PluralCategory(2, AppLocale::En) == PluralForm::Many);
    assert(AppStrings::PluralCategory(21, AppLocale::En) == PluralForm::Many);

    assert(AppStrings::PluralUtf8(1, AppLocale::Ru, StringId::PluralSecondsOne, StringId::PluralSecondsFew, StringId::PluralSecondsMany) == "1 секунда");
    assert(AppStrings::PluralUtf8(3, AppLocale::Ru, StringId::PluralSecondsOne, StringId::PluralSecondsFew, StringId::PluralSecondsMany) == "3 секунды");
    assert(AppStrings::PluralUtf8(5, AppLocale::Ru, StringId::PluralSecondsOne, StringId::PluralSecondsFew, StringId::PluralSecondsMany) == "5 секунд");
    assert(AppStrings::PluralUtf8(1, AppLocale::En, StringId::PluralSecondsOne, StringId::PluralSecondsFew, StringId::PluralSecondsMany) == "1 second");
    assert(AppStrings::PluralUtf8(2, AppLocale::En, StringId::PluralSecondsOne, StringId::PluralSecondsFew, StringId::PluralSecondsMany) == "2 seconds");
    assert(AppStrings::Plural(1, AppLocale::En, StringId::PluralRecordingsOne, StringId::PluralRecordingsFew, StringId::PluralRecordingsMany) == L"1 recording");
    assert(AppStrings::Plural(4, AppLocale::En, StringId::PluralRecordingsOne, StringId::PluralRecordingsFew, StringId::PluralRecordingsMany) == L"4 recordings");
}

void testTrayTooltipBufferBounds() {
    const std::vector<SessionState> allStates = {
        SessionState::idle,
        SessionState::checkingReadiness,
        SessionState::ready,
        SessionState::starting,
        SessionState::recording,
        SessionState::paused,
        SessionState::degraded,
        SessionState::stopping,
        SessionState::finalizing,
        SessionState::savedLocal,
        SessionState::queued,
        SessionState::uploaded,
        SessionState::blocked,
        SessionState::failed,
    };

    for (const auto locale : {AppLocale::Ru, AppLocale::En}) {
        AppStrings::ScopedLocale guard(locale);

        const auto muted = AppStrings::Text(StringId::TrayTooltipMuted, locale);
        assert(utf16CodeUnitCount(muted) < AppStrings::kTrayTooltipCapacity);

        const auto unavailable = AppStrings::FormatTrayTooltip(
            AppStrings::Text(StringId::TrayStatusUnavailable, locale), locale);
        assert(utf16CodeUnitCount(unavailable) < AppStrings::kTrayTooltipCapacity);

        for (const auto state : allStates) {
            RecordingIndicator indicator;
            indicator.publish(state);
            std::vector<std::uint32_t> cps;
            assert(isValidUtf8AndDecode(indicator.snapshot().statusText, cps));
            std::wstring statusWide;
            for (const auto cp : cps) {
                if (cp <= 0xFFFFU) statusWide.push_back(static_cast<wchar_t>(cp));
            }
            const auto tip = AppStrings::FormatTrayTooltip(statusWide, locale);
            assert(utf16CodeUnitCount(tip) < AppStrings::kTrayTooltipCapacity);
            assert(tip.size() <= AppStrings::kTrayTooltipMaxChars);
        }

        // Oversized input must truncate strictly within 127 chars.
        const std::wstring huge(300, L'W');
        const auto clamped = AppStrings::FormatTrayTooltip(huge, locale);
        assert(clamped.size() == AppStrings::kTrayTooltipMaxChars);
        assert(utf16CodeUnitCount(clamped) < AppStrings::kTrayTooltipCapacity);
    }
}

void testUtf8SafeTruncation() {
    // ASCII under & over limit
    assert(NativeSettingsBridge::truncateUtf8("hello", 512) == "hello");
    assert(NativeSettingsBridge::truncateUtf8("abcdef", 4) == "abcd");

    // 2-byte Cyrillic character ('А' = 0xD0 0x90) straddling 512-byte boundary:
    // 511 ASCII 'a' + 2-byte 'А' = 513 bytes -> truncating to 512 must drop the whole 2-byte char (511 bytes).
    std::string cyrBoundary(511, 'a');
    cyrBoundary += "\xD0\x90";
    const auto cyrTruncated = NativeSettingsBridge::truncateUtf8(cyrBoundary, 512);
    assert(cyrTruncated.size() == 511);
    std::vector<std::uint32_t> cps;
    assert(isValidUtf8AndDecode(cyrTruncated, cps));

    // 3-byte ellipsis ('…' = 0xE2 0x80 0xA6) straddling 512-byte boundary (starts at 510 -> ends at 513).
    std::string ellipBoundary(510, 'b');
    ellipBoundary += "\xE2\x80\xA6";
    const auto ellipTruncated = NativeSettingsBridge::truncateUtf8(ellipBoundary, 512);
    assert(ellipTruncated.size() == 510);
    assert(isValidUtf8AndDecode(ellipTruncated, cps));

    // 4-byte emoji ('🎙' = 0xF0 0x9F 0x8E 0x99) straddling boundary (starts at 509 -> ends at 513).
    std::string emojiBoundary(509, 'c');
    emojiBoundary += "\xF0\x9F\x8E\x99";
    const auto emojiTruncated = NativeSettingsBridge::truncateUtf8(emojiBoundary, 512);
    assert(emojiTruncated.size() == 509);
    assert(isValidUtf8AndDecode(emojiTruncated, cps));

    // Full 2-byte Cyrillic string (600 bytes) in notificationSettingsReply & localCacheReply produces valid UTF-8.
    std::string longCyrillic;
    for (int i = 0; i < 300; ++i) longCyrillic += "\xD0\x9F"; // 'П' (2 bytes) -> 600 bytes
    const auto notifReply = NativeSettingsBridge::notificationSettingsReply({}, false, longCyrillic, {});
    assert(isValidUtf8AndDecode(notifReply, cps));
    const auto cacheReply = NativeSettingsBridge::localCacheReply({}, 0, 0, 0, longCyrillic, {});
    assert(isValidUtf8AndDecode(cacheReply, cps));
}

void testAppLanguageBridgeCommand() {
    WebViewBridge bridge("https://app.graf.test");
    bridge.rotateNonce("nonce-lang-1");
    assert(bridge.isAllowedWebCommand("app_language"));

    WebViewBridgeEnvelope envelope;
    envelope.protocol = std::string(kBridgeProtocol);
    envelope.version = kBridgeProtocolVersion;
    envelope.messageId = 1;
    envelope.nonce = "nonce-lang-1";
    envelope.origin = "https://app.graf.test";
    envelope.direction = BridgeDirection::webToNative;
    envelope.command = "app_language";
    envelope.payloadJson = R"({"locale":"en-US","mode":"manual"})";
    envelope.sentAtMonotonicMs = 100;
    assert(bridge.validate(envelope) == BridgeValidationError::none);

    envelope.messageId = 2;
    envelope.origin = "https://evil.example";
    assert(bridge.validate(envelope) == BridgeValidationError::wrongOrigin);

    // Payload parser validation
    assert(WebView2Host::isAllowedLanguage("ru-RU"));
    assert(WebView2Host::isAllowedLanguage("en-US"));
    assert(WebView2Host::isAllowedLanguage("ru"));
    assert(WebView2Host::isAllowedLanguage("en"));
    assert(!WebView2Host::isAllowedLanguage("de-DE"));
    assert(!WebView2Host::isAllowedLanguage(""));

    assert(WebView2Host::isAllowedLanguageMode("auto"));
    assert(WebView2Host::isAllowedLanguageMode("manual"));
    assert(!WebView2Host::isAllowedLanguageMode("forced"));

    const auto enManual = WebView2Host::parseLanguagePayload(R"({"locale":"en-US","mode":"manual"})");
    assert(enManual.has_value());
    assert(enManual->locale == "en-US");
    assert(enManual->mode == "manual");

    const auto ruAuto = WebView2Host::parseLanguagePayload(R"({"locale":"ru-RU","mode":"auto"})");
    assert(ruAuto.has_value());
    assert(ruAuto->locale == "ru-RU");
    assert(ruAuto->mode == "auto");

    const auto shortEn = WebView2Host::parseLanguagePayload(R"({"locale":"en"})");
    assert(shortEn.has_value());
    assert(shortEn->locale == "en-US");
    assert(shortEn->mode == "auto");

    assert(!WebView2Host::parseLanguagePayload(R"({"locale":"de-DE","mode":"manual"})").has_value());
    assert(!WebView2Host::parseLanguagePayload(R"({"locale":"en-US","mode":"bogus"})").has_value());
    assert(!WebView2Host::parseLanguagePayload(R"({"locale":"en-US","extra":1})").has_value());
    assert(!WebView2Host::parseLanguagePayload("not-json").has_value());
}

void testEnglishRuntimeSurfaces() {
    AppStrings::ScopedLocale guard(AppLocale::En, AppLocaleMode::Manual);
    std::vector<std::uint32_t> cps;

    // 1. RecordingIndicator + live refreshLocalization
    RecordingIndicator indicator;
    indicator.publish(SessionState::recording);
    assert(indicator.snapshot().statusText == "Recording");
    assert(isValidUtf8AndDecode(indicator.snapshot().accessibleName, cps) && !hasCyrillic(cps));
    {
        AppStrings::ScopedLocale ru(AppLocale::Ru);
        indicator.refreshLocalization();
        assert(indicator.snapshot().statusText == "Идет запись");
    }
    indicator.refreshLocalization();
    assert(indicator.snapshot().statusText == "Recording");

    // 2. RecordingOutcomeText
    for (const auto reason : {
             ReasonCode::microphonePermissionDenied,
             ReasonCode::microphoneEndpointUnavailable,
             ReasonCode::renderEndpointUnavailable,
             ReasonCode::formatNormalizationUnavailable,
             ReasonCode::aecUnavailable,
             ReasonCode::aacEncoderUnavailable,
             ReasonCode::storageUnavailable,
             ReasonCode::queueOverflow,
             ReasonCode::endpointInvalidated,
             ReasonCode::clockDiscontinuity,
             ReasonCode::activeSessionExists,
             ReasonCode::none}) {
        const auto text = recordingFailureText(reason, true);
        assert(!text.empty() && decodeWide(text, cps) && !hasCyrillic(cps));
    }

    // 3. AutomaticRecordingPolicy & AutomaticRecordingPrompt
    assert(automaticRecordingPreferenceLabel(AutomaticRecordingPreference::always) == "Always");
    assert(automaticRecordingPreferenceLabel(AutomaticRecordingPreference::ask) == "Ask");
    assert(automaticRecordingPreferenceLabel(AutomaticRecordingPreference::never) == "Never");

    // 4. WindowsAppUpdateController detail (including Store-managed)
    AppUpdateResult updateResult;
    updateResult.state = AppUpdateState::available;
    const auto updateText = appUpdateDetail(updateResult, false);
    assert(!updateText.empty() && decodeWide(updateText, cps) && !hasCyrillic(cps));
    const auto storeUpdateText = appUpdateDetail(
        AppUpdateResult{AppUpdateState::unavailable, AppUpdateReason::storeManaged}, false);
    assert(storeUpdateText.find(L"Microsoft Store") != std::wstring::npos);
    assert(decodeWide(storeUpdateText, cps) && !hasCyrillic(cps));

    // 5. RecordingNoticePresenter
    assert(decodeWide(RecordingNoticePresenter::message(), cps) && !hasCyrillic(cps));
    assert(decodeWide(RecordingNoticePresenter::shortBody(), cps) && !hasCyrillic(cps));
    assert(decodeWide(RecordingNoticePresenter::historyMessage(NoticeKind::summaryReady), cps) && !hasCyrillic(cps));
    assert(decodeWide(RecordingNoticePresenter::historyMessage(NoticeKind::problem), cps) && !hasCyrillic(cps));

    // 6. MeetingReminderPresenter
    const auto allDay = MeetingReminderPresenter::upcomingTime(1710054060, "UTC", true);
    assert(allDay.has_value() && *allDay == L"All day");

    // 7. NativeSettingsBridge default failure fallback
    const auto failure = NativeSettingsBridge::failureReply({});
    assert(isValidUtf8AndDecode(failure, cps) && !hasCyrillic(cps));

    // 8. WebView2Host localRecordingStatus
    ProtectedUploadQueueValue::Item item;
    item.status = UploadQueueStatus::pending;
    const auto status = WebView2Host::localRecordingStatus(item);
    assert(!status.empty() && isValidUtf8AndDecode(status, cps) && !hasCyrillic(cps));

    // 9. WindowsOnboardingState
    const auto missingWv2 = WindowsOnboardingState::classifyWebViewFailure("environment:0x80070002");
    assert(missingWv2.isMissingWebViewRuntime);
    assert(isValidUtf8AndDecode(missingWv2.title, cps) && !hasCyrillic(cps));
    assert(isValidUtf8AndDecode(missingWv2.detail, cps) && !hasCyrillic(cps));
    assert(isValidUtf8AndDecode(missingWv2.actionLabel, cps) && !hasCyrillic(cps));
    const auto genericWv2 = WindowsOnboardingState::classifyWebViewFailure("network_reset");
    assert(isValidUtf8AndDecode(genericWv2.title, cps) && !hasCyrillic(cps));
    assert(isValidUtf8AndDecode(genericWv2.detail, cps) && !hasCyrillic(cps));
    const auto micGuide = WindowsOnboardingState::formatMicrophoneGuide("GRAF");
    assert(micGuide.find("GRAF") != std::string::npos);
    assert(isValidUtf8AndDecode(micGuide, cps) && !hasCyrillic(cps));

    // 10. AgentConnectorsService
    AgentConnectorsService::Hooks connectorHooks;
    connectorHooks.openUrl = [](std::string_view) { return true; };
    AgentConnectorsService connectors(
        "https://rec.2brain.pro/mcp",
        "https://claude.ai/directory",
        "https://chatgpt.com/plugins",
        connectorHooks);
    for (const auto& reply : {
             connectors.handle({NativeSettingsBridge::AgentConnectorAction::connect, "claude_web"}),
             connectors.handle({NativeSettingsBridge::AgentConnectorAction::connect, "claude_code"}),
             connectors.handle({NativeSettingsBridge::AgentConnectorAction::cancel, ""}),
             connectors.handle({NativeSettingsBridge::AgentConnectorAction::disconnectLocal, "claude_web"}),
             connectors.handle({NativeSettingsBridge::AgentConnectorAction::connect, "unknown_provider"})}) {
        assert(!reply.empty() && isValidUtf8AndDecode(reply, cps) && !hasCyrillic(cps));
    }

    // 11. WindowsBrowserBridgeStatus & DesktopHttpTransport auth errors
    WindowsBrowserBridgeStatus bridgeStatus;
    assert(isValidUtf8AndDecode(bridgeStatus.summaryUtf8(), cps) && !hasCyrillic(cps));
    bridgeStatus.detectedBrowsers = {WindowsBrowserKind::Chrome, WindowsBrowserKind::Edge};
    bridgeStatus.waitingForStoreIds = true;
    assert(isValidUtf8AndDecode(bridgeStatus.summaryUtf8(), cps) && !hasCyrillic(cps));
    bridgeStatus.registeredBrowsers = {WindowsBrowserKind::Chrome};
    bridgeStatus.waitingForStoreIds = false;
    assert(isValidUtf8AndDecode(bridgeStatus.summaryUtf8(), cps) && !hasCyrillic(cps));
    const auto authErr = DesktopHttpTransport::exchangeDesktopAuthCode("https://rec.2brain.pro", "", "short", "");
    assert(!authErr.ok && !authErr.error.empty());
    assert(isValidUtf8AndDecode(authErr.error, cps) && !hasCyrillic(cps));
}

void testBridgeScriptAndManifestContracts() {
    const auto root = std::filesystem::path(__FILE__).parent_path().parent_path().parent_path();
    const auto readFile = [](const std::filesystem::path& p) {
        std::ifstream input(p, std::ios::binary);
        assert(input.is_open());
        return std::string{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
    };

    // Check kDesktopBridgeScript chunks stay <= 16380 UTF-16 bytes and wire app_language.
    const auto hostCpp = readFile(root / "RecApp" / "Web" / "WebView2Host.cpp");
    assert(hostCpp.find("app_language") != std::string::npos);
    assert(hostCpp.find("graf-locale") != std::string::npos);
    assert(hostCpp.find("bridgeText") != std::string::npos);

    const std::string openTag = "LR\"JS(";
    const std::string closeTag = ")JS\"";
    std::size_t pos = 0;
    std::size_t chunkCount = 0;
    while ((pos = hostCpp.find(openTag, pos)) != std::string::npos) {
        const auto start = pos + openTag.size();
        const auto end = hostCpp.find(closeTag, start);
        assert(end != std::string::npos);
        const auto chunk = std::string_view(hostCpp).substr(start, end - start);
        std::vector<std::uint32_t> cps;
        assert(isValidUtf8AndDecode(chunk, cps));
        std::size_t utf16Units = 0;
        for (const auto cp : cps) utf16Units += (cp > 0xFFFFU) ? 2 : 1;
        assert(utf16Units * 2 <= 16380);
        ++chunkCount;
        pos = end + closeTag.size();
    }
    assert(chunkCount >= 3);

    // Check Package.appxmanifest declares BOTH ru-RU and en-US resource languages.
    const auto manifest = readFile(root / "Installer" / "Package.appxmanifest");
    assert(manifest.find("Language=\"ru-RU\"") != std::string::npos);
    assert(manifest.find("Language=\"en-US\"") != std::string::npos);

    // Check WebViewRoutePolicy admits same-origin POST /locale for auth language toggles,
    // and WebView2Host preserves both OS locale headers, onboarding bridge, and authRecovery locale observation.
    const auto routePolicyCpp = readFile(root / "RecApp" / "Web" / "WebViewRoutePolicy.cpp");
    assert(routePolicyCpp.find("path == \"/locale\"") != std::string::npos);
    assert(hostCpp.find("L\"X-GRAF-Locale\"") != std::string::npos);
    assert(hostCpp.find("AppStrings::LocaleTag(AppStrings::DetectSystemLocale())") != std::string::npos);
    assert(hostCpp.find("grafOnboarding") != std::string::npos);
    assert(hostCpp.find("onboarding_action") != std::string::npos);
    const auto authObs = hostCpp.find("if (authRecoveryDocument && policy_.sharesOrigin(currentUrl_))");
    assert(authObs != std::string::npos);
    const auto authObsEnd = hostCpp.find("if (publicDocument || authRecoveryDocument) return;", authObs);
    assert(authObsEnd != std::string::npos);
    const auto authObsBlock = std::string_view(hostCpp).substr(authObs, authObsEnd - authObs);
    assert(authObsBlock.find("runtimeState_ != WebRuntimeState::authRequired") != std::string::npos);
    assert(authObsBlock.find("runtimeState_ != WebRuntimeState::ready") == std::string::npos);
}

} // namespace

int main() {
    testSystemLocaleResolution();
    testLocaleStorePersistence();
    testCompleteCatalogInvariants();
    testPluralHelpers();
    testTrayTooltipBufferBounds();
    testUtf8SafeTruncation();
    testAppLanguageBridgeCommand();
    testEnglishRuntimeSurfaces();
    testBridgeScriptAndManifestContracts();
    std::puts("AppLocalizationTests: PASS");
    return 0;
}
