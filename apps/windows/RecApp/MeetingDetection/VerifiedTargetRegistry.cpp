#include "VerifiedTargetRegistry.h"

#include <algorithm>

namespace graf::windows {

namespace {

std::string lowerUtf8Text(std::string_view text) {
    std::string out;
    out.reserve(text.size());
    for (std::size_t i = 0; i < text.size(); ++i) {
        const auto c = static_cast<unsigned char>(text[i]);
        if (c < 0x80) {
            out.push_back(static_cast<char>(c >= 'A' && c <= 'Z' ? c - 'A' + 'a' : c));
        } else if (c == 0xD0 && i + 1 < text.size()) {
            const auto next = static_cast<unsigned char>(text[i + 1]);
            if (next >= 0x90 && next <= 0x9F) {
                out.push_back(static_cast<char>(0xD0));
                out.push_back(static_cast<char>(next + 0x20));
                ++i;
            } else if (next >= 0xA0 && next <= 0xAF) {
                out.push_back(static_cast<char>(0xD1));
                out.push_back(static_cast<char>(next - 0x20));
                ++i;
            } else if (next == 0x81) {
                out.push_back(static_cast<char>(0xD1));
                out.push_back(static_cast<char>(0x91));
                ++i;
            } else {
                out.push_back(static_cast<char>(c));
            }
        } else {
            out.push_back(static_cast<char>(c));
        }
    }
    return out;
}

bool looksLikeBareDomain(std::string_view value) noexcept {
    return value.find('.') != std::string_view::npos && value.find(' ') == std::string_view::npos;
}

} // namespace

bool VerifiedTargetRegistry::validTargetKey(std::string_view key) noexcept {
    if (key.size() < 3 || key.size() > 64) return false;
    const auto first = key.front();
    if (!(first >= 'a' && first <= 'z')) return false;
    return std::all_of(key.begin(), key.end(), [](char c) {
        return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-';
    });
}

bool VerifiedTargetRegistry::validIdentity(const VerifiedTargetIdentity& identity) noexcept {
    const auto digest = [](std::string_view value) {
        return value.size() == 64 && std::all_of(value.begin(), value.end(), [](char c) {
            return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
        });
    };
    return validTargetKey(identity.targetKey) && digest(identity.executableFingerprint) && digest(identity.publisherFingerprint) &&
        identity.registryVersion != 0 && !identity.displayName.empty() && identity.displayName.size() <= 128 &&
        std::none_of(identity.displayName.begin(), identity.displayName.end(), [](unsigned char c) {
            return c < 32 || c == 127;
        });
}

std::string VerifiedTargetRegistry::identityKey(const VerifiedTargetIdentity& identity) {
    return std::to_string(identity.registryVersion) + ":" + identity.executableFingerprint + ":" +
        identity.publisherFingerprint;
}

VerifiedTargetRegistry VerifiedTargetRegistry::bundled() {
    VerifiedTargetRegistry registry;
    // Teams 26213.1006.5014.9784 ARM64, native WinVerifyTrust proof 2026-09-06.
    // Yandex Telemost 2.42.4.9707 x64 on Windows 11 ARM64, native WinVerifyTrust
    // proof 2026-09-18.
    // Provenance: specs/200-windows-desktop-app/research.md (Windows catalog).
    // Other versions are not enrolled by discovery; each needs reviewed pins.
    registry.targets_ = {{
        "d2538d0290c463a896e2710534b5e078066d4c9519e3111754186f7f38fe2dd4",
        "c4514cb03fff0842be711ecfec8560be9cc5fc7dbd1f7db95c68257ff77aae2f",
        "Microsoft Teams", 1, "microsoft_teams_new"
    }, {
        "fa3c6ff3a0f0d8f4d1e39ea79988f0926747d75c6351da0a0727aca0fb0f4249",
        "8d24d59ad5240de240bb7d6b474c717d78a7155edd4cf347a047d5a2e8f0bf49",
        "Yandex Telemost", 1, "yandex_telemost"
    }};
    // Tier-2 Authenticode publisher + executable rules survive auto-updates.
    // Every process MUST pass WinVerifyTrust before matching these rules.
    registry.publisherRules_ = {
        {"zoom", "Zoom", "zoom video communications, inc.", "zoom.exe", 1},
        {"zoom", "Zoom", "zoom video communications, inc.", "cpthost.exe", 1},
        {"microsoft_teams_new", "Microsoft Teams", "microsoft corporation", "ms-teams.exe", 1},
        {"microsoft_teams_classic", "Microsoft Teams classic", "microsoft corporation", "teams.exe", 1},
        {"yandex_telemost", "Yandex Telemost", "yandex llc", "yandextelemost.exe", 1},
        {"yandex_telemost", "Yandex Telemost", "yandex llc", "telemost.exe", 1},
        {"yandex_telemost", "Yandex Telemost", "direct cursors", "yandextelemost.exe", 1},
        {"yandex_telemost", "Yandex Telemost", "ооо «яндекс»", "yandextelemost.exe", 1},
        {"yandex_telemost", "Yandex Telemost", "ооо «яндекс»", "telemost.exe", 1},
        {"kontur_talk", "Kontur Talk", "skbkontur", "ktalk.exe", 1},
        {"kontur_talk", "Kontur Talk", "skbkontur", "kontur.talk.exe", 1},
        {"kontur_talk", "Kontur Talk", "pao \"pf \"skb kontur\"", "ktalk.exe", 1},
        {"kontur_talk", "Kontur Talk", "скб контур", "ktalk.exe", 1},
        {"mts_link", "MTS Link", "webinar technologies", "mts link.exe", 1},
        {"mts_link", "MTS Link", "mobile telesystems", "mtslink.exe", 1},
        {"mts_link", "MTS Link", "мтс линк", "mts link.exe", 1},
        {"trueconf", "TrueConf", "trueconf llc", "trueconf.exe", 1},
        {"salutejazz", "SaluteJazz", "sberdevices", "jazz.exe", 1},
        {"salutejazz", "SaluteJazz", "sberdevices", "salutejazz.exe", 1},
        {"salutejazz", "SaluteJazz", "сбердевайсы", "jazz.exe", 1},
        {"vk_calls", "VK Calls", "vk llc", "vk calls.exe", 1},
        {"vk_calls", "VK Calls", "ооо «вк»", "vk calls.exe", 1},
        {"vk_teams", "VK Teams", "vk llc", "vkteams.exe", 1},
        {"vk_teams", "VK Teams", "ооо «вк»", "vkteams.exe", 1},
        {"webex", "Webex", "cisco systems", "ciscocollabhost.exe", 1},
        {"slack_calls", "Slack calls", "slack technologies", "slack.exe", 1},
        {"slack_calls", "Slack calls", "salesforce", "slack.exe", 1},
        {"discord", "Discord", "discord inc.", "discord.exe", 1},
        {"dion", "DION", "inno", "dion.exe", 1},
        {"iva_connect", "IVA Connect", "iva technologies", "iva.exe", 1},
        {"telegram_desktop", "Telegram Desktop", "telegram fz-llc", "telegram.exe", 1},
        {"whatsapp", "WhatsApp", "whatsapp llc", "whatsapp.exe", 1},
        {"whatsapp", "WhatsApp", "meta platforms", "whatsapp.exe", 1},
        {"jitsi_desktop", "Jitsi Meet", "8x8, inc.", "jitsi meet.exe", 1},
    };
    registry.bundledPublisherRules_ = registry.publisherRules_;
    return registry;
}

const TrustedPublisherRule* VerifiedTargetRegistry::findByPublisherAndExecutable(
    std::string_view publisherSubject,
    std::string_view executableName) const noexcept {
    const auto sub = lowerUtf8Text(publisherSubject);
    const auto exe = lowerUtf8Text(executableName);
    if (sub.empty() || exe.empty()) return nullptr;
    for (const auto& rule : publisherRules_) {
        if (exe == lowerUtf8Text(rule.executableName) && sub.find(lowerUtf8Text(rule.publisherSubjectSubstring)) != std::string::npos) {
            return &rule;
        }
    }
    return nullptr;
}

bool VerifiedTargetRegistry::validPublisherSubstring(std::string_view value) noexcept {
    if (value.size() < 4 || value.size() > 160) return false;
    return value.find('*') == std::string_view::npos &&
        value.find("://") == std::string_view::npos &&
        value.find('@') == std::string_view::npos &&
        std::none_of(value.begin(), value.end(), [](unsigned char c) { return c < 32 || c == 127; });
}

bool VerifiedTargetRegistry::validHostDomain(std::string_view value) noexcept {
    if (value.size() < 3 || value.size() > 200) return false;
    if (value.find("..") != std::string_view::npos || value.find("://") != std::string_view::npos ||
        value.find('/') != std::string_view::npos || value.find('?') != std::string_view::npos ||
        value.find('@') != std::string_view::npos || value.find(' ') != std::string_view::npos ||
        value.find('.') == std::string_view::npos) {
        return false;
    }
    return std::all_of(value.begin(), value.end(), [](unsigned char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
            (c >= '0' && c <= '9') || c == '.' || c == '-';
    });
}

bool VerifiedTargetRegistry::validPathPattern(std::string_view value) noexcept {
    if (value.empty() || value.size() > 160 || value.front() != '/') return false;
    if (value.find("..") != std::string_view::npos || value.find('?') != std::string_view::npos) {
        return false;
    }
    return std::all_of(value.begin(), value.end(), [](unsigned char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
            (c >= '0' && c <= '9') || c == '/' || c == '_' || c == '.' || c == '-' || c == '#';
    });
}

bool VerifiedTargetRegistry::registerPublisherRule(TrustedPublisherRule rule) {
    if (!validTargetKey(rule.targetKey) || rule.displayName.empty() ||
        !validPublisherSubstring(rule.publisherSubjectSubstring) || rule.executableName.size() < 5) {
        return false;
    }
    auto lower = [](std::string_view s) {
        std::string out;
        out.reserve(s.size());
        for (unsigned char c : s) out.push_back(static_cast<char>(c >= 'A' && c <= 'Z' ? c - 'A' + 'a' : c));
        return out;
    };
    const auto exe = lower(rule.executableName);
    const auto sub = lower(rule.publisherSubjectSubstring);
    if (exe.size() < 5 || exe.compare(exe.size() - 4, 4, ".exe") != 0 ||
        exe.find_first_of("\\/:*?\"<>|") != std::string::npos) {
        return false;
    }
    for (const auto& existing : publisherRules_) {
        if (lower(existing.executableName) == exe && lower(existing.publisherSubjectSubstring) == sub) {
            return true;
        }
    }
    if (publisherRules_.size() >= maximumTargets) return false;
    publisherRules_.push_back(std::move(rule));
    return true;
}

bool VerifiedTargetRegistry::registerBrowserRule(DynamicBrowserRule rule) {
    if (!validTargetKey(rule.targetKey) || rule.displayName.empty() ||
        rule.displayName.size() > 80 || !validHostDomain(rule.domain)) {
        return false;
    }
    for (const auto& p : rule.roomPathPatterns) {
        if (!validPathPattern(p)) return false;
    }
    for (const auto& p : rule.excludePathPatterns) {
        if (!validPathPattern(p)) return false;
    }
    if (browserRules_.size() >= maximumTargets * 2) return false;
    browserRules_.push_back(std::move(rule));
    return true;
}

bool VerifiedTargetRegistry::registerNonTargetRule(DynamicNonTargetRule rule) {
    if ((rule.platform != "windows" && rule.platform != "browser" && rule.platform != "macos") ||
        rule.ruleKind.empty() || rule.ruleValue.size() < 2 || rule.ruleValue.size() > 240 ||
        rule.ruleValue.find("://") != std::string::npos || rule.ruleValue.find('@') != std::string::npos ||
        rule.reasonCode.empty() || rule.reasonCode.size() > 120) {
        return false;
    }
    if (nonTargetRules_.size() >= maximumTargets * 2) return false;
    nonTargetRules_.push_back(std::move(rule));
    return true;
}

bool VerifiedTargetRegistry::isNonTarget(std::string_view platform,
                                         std::string_view ruleKind,
                                         std::string_view value) const noexcept {
    if (value.empty()) return false;
    const auto needle = lowerUtf8Text(value);
    for (const auto& rule : nonTargetRules_) {
        if (rule.platform != platform || rule.ruleKind != ruleKind) continue;
        const auto ruleVal = lowerUtf8Text(rule.ruleValue);
        if (ruleKind == "display_name_token") {
            if (looksLikeBareDomain(ruleVal) && looksLikeBareDomain(needle)) {
                if (needle == ruleVal ||
                    (needle.size() > ruleVal.size() &&
                     needle.compare(needle.size() - ruleVal.size(), ruleVal.size(), ruleVal) == 0 &&
                     needle[needle.size() - ruleVal.size() - 1] == '.')) {
                    return true;
                }
            } else if (needle.find(ruleVal) != std::string::npos) {
                return true;
            }
        } else if (needle == ruleVal) {
            return true;
        }
    }
    return false;
}

bool VerifiedTargetRegistry::isConfigurableTargetKey(std::string_view targetKey) const noexcept {
    if (!validTargetKey(targetKey)) return false;
    for (const auto& target : targets_) {
        if (target.targetKey == targetKey) return true;
    }
    for (const auto& rule : publisherRules_) {
        if (rule.targetKey == targetKey) return true;
    }
    for (const auto& rule : browserRules_) {
        if (rule.targetKey == targetKey) return true;
    }
    return false;
}

bool VerifiedTargetRegistry::isConfigurableDynamicTarget(const VerifiedTargetIdentity& identity) const noexcept {
    if (!validTargetKey(identity.targetKey)) return false;
    // Never let a pinned Tier-1 binary impersonate a different targetKey.
    if (!identity.executableFingerprint.empty()) {
        for (const auto& target : targets_) {
            if (target.executableFingerprint == identity.executableFingerprint) {
                return false;
            }
        }
    }
    for (const auto& target : targets_) {
        if (target.targetKey == identity.targetKey) {
            return false;
        }
    }
    for (const auto& rule : publisherRules_) {
        if (rule.targetKey == identity.targetKey) return true;
    }
    for (const auto& rule : browserRules_) {
        if (rule.targetKey == identity.targetKey) return true;
    }
    return false;
}

std::optional<VerifiedTargetIdentity> VerifiedTargetRegistry::catalogIdentityForKey(std::string_view targetKey) const {
    if (!validTargetKey(targetKey)) return std::nullopt;
    for (const auto& target : configurableTargets()) {
        if (target.targetKey == targetKey) return target;
    }
    return std::nullopt;
}

std::vector<VerifiedTargetIdentity> VerifiedTargetRegistry::configurableTargets() const {
    std::vector<VerifiedTargetIdentity> result;
    const auto addUnique = [&result](VerifiedTargetIdentity identity) {
        if (identity.targetKey.empty()) return;
        for (const auto& existing : result) {
            if (existing.targetKey == identity.targetKey) return;
        }
        result.push_back(std::move(identity));
    };
    for (const auto& target : targets_) addUnique(target);
    for (const auto& rule : publisherRules_) {
        addUnique(VerifiedTargetIdentity{"", "", rule.displayName, rule.registryVersion, rule.targetKey});
    }
    for (const auto& rule : browserRules_) {
        addUnique(VerifiedTargetIdentity{"", "", rule.displayName, 1, rule.targetKey});
    }
    return result;
}

void VerifiedTargetRegistry::applyRemoteCatalog(std::string version,
                                                std::string etag,
                                                std::vector<TrustedPublisherRule> remotePublisherRules,
                                                std::vector<DynamicBrowserRule> remoteBrowserRules,
                                                std::vector<DynamicNonTargetRule> remoteNonTargetRules) {
    catalogVersion_ = std::move(version);
    catalogEtag_ = std::move(etag);
    // Rebuild from immutable built-in Tier-2 defaults so revoked remote rules are dropped immediately.
    publisherRules_ = bundledPublisherRules_;
    for (auto& rule : remotePublisherRules) {
        (void)registerPublisherRule(std::move(rule));
    }
    browserRules_.clear();
    for (auto& rule : remoteBrowserRules) {
        (void)registerBrowserRule(std::move(rule));
    }
    nonTargetRules_.clear();
    for (auto& rule : remoteNonTargetRules) {
        (void)registerNonTargetRule(std::move(rule));
    }
}

const VerifiedTargetIdentity* VerifiedTargetRegistry::find(std::string_view executable,
                                                          std::string_view publisher) const noexcept {
    for (const auto& target : targets_) {
        if (target.executableFingerprint == executable && target.publisherFingerprint == publisher) return &target;
    }
    return nullptr;
}

bool VerifiedTargetRegistry::registerTarget(VerifiedTargetIdentity identity) {
    if (!validIdentity(identity)) return false;
    for (const auto& target : targets_) {
        if ((target.executableFingerprint == identity.executableFingerprint && target.targetKey != identity.targetKey) ||
            (target.targetKey == identity.targetKey && target.displayName != identity.displayName)) return false;
    }
    for (auto& target : targets_) {
        if (target.executableFingerprint == identity.executableFingerprint) { target = std::move(identity); return true; }
    }
    if (targets_.size() >= maximumTargets) return false;
    targets_.push_back(std::move(identity));
    return true;
}

bool VerifiedTargetRegistry::removeTarget(std::string_view fingerprint) {
    for (auto it = targets_.begin(); it != targets_.end(); ++it) {
        if (it->executableFingerprint == fingerprint) { targets_.erase(it); return true; }
    }
    return false;
}

bool VerifiedTargetRegistry::contains(const VerifiedTargetIdentity& identity) const noexcept {
    if (const auto* target = find(identity.executableFingerprint, identity.publisherFingerprint)) {
        return target->registryVersion == identity.registryVersion && target->targetKey == identity.targetKey;
    }
    return false;
}

} // namespace graf::windows
