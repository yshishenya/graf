#include "VerifiedTargetRegistry.h"

#include "../Contracts/JsonReader.h"

#include <algorithm>
#include <cctype>

namespace graf::windows {
namespace {

std::string toLowerAscii(std::string_view input) {
    std::string out;
    out.reserve(input.size());
    for (unsigned char c : input) {
        out.push_back(static_cast<char>(std::tolower(c)));
    }
    return out;
}

bool validDigest(std::string_view value) noexcept {
    return value.size() == 64 && std::all_of(value.begin(), value.end(), [](char c) {
        return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
    });
}

bool safeText(std::string_view value, std::size_t maxLen) noexcept {
    return !value.empty() && value.size() <= maxLen &&
        std::none_of(value.begin(), value.end(), [](unsigned char c) {
            return c < 32 || c == 127;
        });
}

bool containsCaseInsensitive(std::string_view haystack, std::string_view needle) {
    if (needle.empty() || haystack.size() < needle.size()) return false;
    const auto h = toLowerAscii(haystack);
    const auto n = toLowerAscii(needle);
    return h.find(n) != std::string::npos;
}

} // namespace

bool VerifiedTargetRegistry::validTargetKey(std::string_view key) noexcept {
    return !key.empty() && key.size() <= 64 && key.front() >= 'a' && key.front() <= 'z' &&
        std::all_of(key.begin(), key.end(), [](char c) {
            return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_';
        });
}

bool VerifiedTargetRegistry::validIdentity(const VerifiedTargetIdentity& identity) noexcept {
    return validTargetKey(identity.targetKey) && validDigest(identity.executableFingerprint) &&
        validDigest(identity.publisherFingerprint) && identity.registryVersion != 0 &&
        safeText(identity.displayName, 128);
}

bool VerifiedTargetRegistry::validPublisherRule(const VerifiedPublisherRule& rule) noexcept {
    if (!validTargetKey(rule.targetKey) || !safeText(rule.displayName, 128) ||
        rule.registryVersion == 0 || rule.executables.empty() || rule.publisherSubjects.empty()) {
        return false;
    }
    for (const auto& exe : rule.executables) {
        if (!safeText(exe, 128) || exe.find('/') != std::string::npos ||
            exe.find('\\') != std::string::npos || exe.find("..") != std::string::npos) {
            return false;
        }
    }
    for (const auto& subject : rule.publisherSubjects) {
        if (!safeText(subject, 160)) return false;
    }
    return true;
}

std::string VerifiedTargetRegistry::identityKey(const VerifiedTargetIdentity& identity) {
    return std::to_string(identity.registryVersion) + ":" + identity.executableFingerprint + ":" +
        identity.publisherFingerprint;
}

VerifiedTargetRegistry VerifiedTargetRegistry::bundled() {
    VerifiedTargetRegistry registry;
    // Исторические точные пины (сохранены для обратной совместимости и контрактных тестов).
    registry.targets_ = {{
        "d2538d0290c463a896e2710534b5e078066d4c9519e3111754186f7f38fe2dd4",
        "c4514cb03fff0842be711ecfec8560be9cc5fc7dbd1f7db95c68257ff77aae2f",
        "Microsoft Teams", 1, "microsoft_teams_new"
    }, {
        "fa3c6ff3a0f0d8f4d1e39ea79988f0926747d75c6351da0a0727aca0fb0f4249",
        "8d24d59ad5240de240bb7d6b474c717d78a7155edd4cf347a047d5a2e8f0bf49",
        "Yandex Telemost", 1, "yandex_telemost"
    }};

    // Актуальный каталог приложений Windows с проверкой имени EXE и подписи издателя
    // (WinVerifyTrust Authenticode), синхронизированный с серверным
    // GET /desktop/meeting-detection/windows-targets.
    registry.publisherRules_ = {
        {"microsoft_teams_new", "Microsoft Teams", {"ms-teams.exe", "teams.exe"}, {"Microsoft Corporation"}, 2},
        {"zoom", "Zoom", {"zoom.exe", "cpthost.exe"}, {"Zoom Video Communications", "Zoom Communications"}, 2},
        {"yandex_telemost", "Яндекс Телемост", {"telemost.exe", "yandex telemost.exe", "yandextelemost.exe"}, {"YANDEX", "Yandex LLC", "Yandex Europe", "ООО «ЯНДЕКС»", "Yandex"}, 2},
        {"telegram", "Telegram", {"telegram.exe"}, {"Telegram FZ-LLC", "Telegram Messenger"}, 2},
        {"slack", "Slack", {"slack.exe"}, {"Slack Technologies"}, 2},
        {"discord", "Discord", {"discord.exe", "discordptb.exe", "discordcanary.exe"}, {"Discord Inc."}, 2},
        {"kontur_talk", "Контур Толк", {"kontur.talk.exe", "konturtalk.exe", "talk.exe"}, {"SKB Kontur", "СКБ Контур", "Kontur"}, 2},
        {"mts_link", "МТС Линк", {"mts link.exe", "mtslink.exe", "webinar.exe"}, {"Webinar", "MTS", "МТС Линк"}, 2},
        {"vk_calls", "VK Звонки", {"vk calls.exe", "vkcalls.exe"}, {"VK LLC", "V Kontakte", "VK Company", "ООО «ВК»"}, 2},
        {"vk_teams", "VK Teams", {"vkteams.exe", "vk teams.exe"}, {"VK LLC", "V Kontakte", "VK Company", "ООО «ВК»"}, 2},
        {"trueconf", "TrueConf", {"trueconf.exe"}, {"TrueConf"}, 2},
        {"webex", "Webex", {"ciscocollabhost.exe", "webexmta.exe", "ptoneclk.exe", "atmgr.exe"}, {"Cisco WebEx", "Cisco Systems"}, 2},
        {"salutejazz", "SaluteJazz", {"salutejazz.exe", "jazz.exe"}, {"SberDevices", "Sber", "СберДевайсы", "SaluteJazz"}, 2},
        {"iva_connect", "IVA Connect", {"ivaconnect.exe", "iva connect.exe"}, {"IVA Technologies", "ИВКС", "IVA"}, 2},
        {"express", "eXpress", {"express.exe"}, {"Unlimited Production", "eXpress"}, 2},
        {"pachca", "Пачка", {"pachca.exe"}, {"Pachca", "Primavera", "Примавера", "ООО «Примавера»"}, 2},
        {"dion", "Dion", {"dion.exe"}, {"Dion", "InnoTech", "Иннотех", "T1", "Т1"}, 2},
        {"whatsapp", "WhatsApp", {"whatsapp.exe"}, {"WhatsApp", "Meta Platforms"}, 2},
        {"signal", "Signal", {"signal.exe"}, {"Signal Messenger"}, 2},
    };
    return registry;
}

const VerifiedTargetIdentity* VerifiedTargetRegistry::find(std::string_view executable,
                                                          std::string_view publisher) const noexcept {
    for (const auto& target : targets_) {
        if (target.executableFingerprint == executable && target.publisherFingerprint == publisher) return &target;
    }
    return nullptr;
}

std::optional<VerifiedTargetIdentity> VerifiedTargetRegistry::matchPublisher(
    std::string_view executableName,
    std::string_view publisherSubject,
    std::string_view executableFingerprint,
    std::string_view publisherFingerprint) const {
    if (executableName.empty() || publisherSubject.empty() ||
        !validDigest(executableFingerprint) || !validDigest(publisherFingerprint)) {
        return std::nullopt;
    }
    const auto normalizedExe = toLowerAscii(executableName);
    for (const auto& rule : publisherRules_) {
        const bool exeMatch = std::any_of(rule.executables.begin(), rule.executables.end(), [&](const std::string& candidate) {
            return toLowerAscii(candidate) == normalizedExe;
        });
        if (!exeMatch) continue;
        const bool subjectMatch = std::any_of(rule.publisherSubjects.begin(), rule.publisherSubjects.end(), [&](const std::string& subject) {
            return containsCaseInsensitive(publisherSubject, subject);
        });
        if (!subjectMatch) continue;
        VerifiedTargetIdentity identity;
        identity.executableFingerprint = std::string(executableFingerprint);
        identity.publisherFingerprint = std::string(publisherFingerprint);
        identity.displayName = rule.displayName;
        identity.registryVersion = rule.registryVersion;
        identity.targetKey = rule.targetKey;
        return identity;
    }
    return std::nullopt;
}

bool VerifiedTargetRegistry::matchesPublisherRule(
    std::string_view targetKey,
    std::string_view executableName,
    std::string_view publisherSubject) const noexcept {
    if (targetKey.empty() || executableName.empty() || publisherSubject.empty()) return false;
    const auto normalizedExe = toLowerAscii(executableName);
    for (const auto& rule : publisherRules_) {
        if (rule.targetKey != targetKey) continue;
        const bool exeMatch = std::any_of(rule.executables.begin(), rule.executables.end(), [&](const std::string& candidate) {
            return toLowerAscii(candidate) == normalizedExe;
        });
        if (!exeMatch) continue;
        const bool subjectMatch = std::any_of(rule.publisherSubjects.begin(), rule.publisherSubjects.end(), [&](const std::string& subject) {
            return containsCaseInsensitive(publisherSubject, subject);
        });
        if (subjectMatch) return true;
    }
    return false;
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

bool VerifiedTargetRegistry::registerPublisherRule(VerifiedPublisherRule rule) {
    if (!validPublisherRule(rule)) return false;
    for (auto& existing : publisherRules_) {
        if (existing.targetKey == rule.targetKey) {
            existing = std::move(rule);
            return true;
        }
    }
    if (publisherRules_.size() >= maximumTargets) return false;
    publisherRules_.push_back(std::move(rule));
    return true;
}

std::size_t VerifiedTargetRegistry::loadPublisherCatalogJson(std::string_view json) {
    std::size_t loaded = 0;
    const auto targetsPos = json.find("\"targets\"");
    if (targetsPos == std::string_view::npos) return 0;
    const auto arrayStart = json.find('[', targetsPos);
    if (arrayStart == std::string_view::npos) return 0;
    std::size_t cursor = arrayStart + 1;
    while (cursor < json.size()) {
        const auto objStart = json.find('{', cursor);
        if (objStart == std::string_view::npos) break;
        int depth = 0;
        bool inString = false;
        bool escaped = false;
        std::size_t objEnd = std::string_view::npos;
        for (std::size_t i = objStart; i < json.size(); ++i) {
            const char c = json[i];
            if (inString) {
                if (escaped) { escaped = false; continue; }
                if (c == '\\') { escaped = true; continue; }
                if (c == '"') inString = false;
                continue;
            }
            if (c == '"') inString = true;
            else if (c == '{') ++depth;
            else if (c == '}') {
                --depth;
                if (depth == 0) { objEnd = i; break; }
            }
        }
        if (objEnd == std::string_view::npos) break;
        const auto entry = json.substr(objStart, objEnd - objStart + 1);
        const auto extractStringField = [](std::string_view block, std::string_view fieldName) -> std::optional<std::string> {
            const std::string needle = "\"" + std::string(fieldName) + "\"";
            const auto pos = block.find(needle);
            if (pos == std::string_view::npos) return std::nullopt;
            const auto colon = block.find(':', pos + needle.size());
            if (colon == std::string_view::npos) return std::nullopt;
            const auto q1 = block.find('"', colon + 1);
            if (q1 == std::string_view::npos) return std::nullopt;
            std::string value;
            bool esc = false;
            for (std::size_t idx = q1 + 1; idx < block.size(); ++idx) {
                const char ch = block[idx];
                if (esc) { value.push_back(ch); esc = false; continue; }
                if (ch == '\\') { esc = true; continue; }
                if (ch == '"') return value;
                value.push_back(ch);
            }
            return std::nullopt;
        };
        VerifiedPublisherRule rule;
        if (auto key = extractStringField(entry, "target_key")) rule.targetKey = *key;
        if (auto name = extractStringField(entry, "display_name")) rule.displayName = *name;
        const auto extractStringArray = [](std::string_view block, std::string_view fieldName) {
            std::vector<std::string> items;
            const std::string needle = "\"" + std::string(fieldName) + "\"";
            const auto pos = block.find(needle);
            if (pos == std::string_view::npos) return items;
            const auto start = block.find('[', pos + needle.size());
            const auto end = start == std::string_view::npos ? std::string_view::npos : block.find(']', start);
            if (start == std::string_view::npos || end == std::string_view::npos) return items;
            std::size_t p = start + 1;
            while (p < end) {
                const auto q1 = block.find('"', p);
                if (q1 == std::string_view::npos || q1 >= end) break;
                std::string value;
                bool esc = false;
                std::size_t q2 = q1 + 1;
                for (; q2 < end; ++q2) {
                    const char ch = block[q2];
                    if (esc) { value.push_back(ch); esc = false; continue; }
                    if (ch == '\\') { esc = true; continue; }
                    if (ch == '"') break;
                    value.push_back(ch);
                }
                if (q2 < end && !value.empty()) items.push_back(std::move(value));
                p = q2 + 1;
            }
            return items;
        };
        rule.executables = extractStringArray(entry, "executables");
        rule.publisherSubjects = extractStringArray(entry, "publisher_subjects");
        rule.registryVersion = 2;
        if (registerPublisherRule(std::move(rule))) ++loaded;
        cursor = objEnd + 1;
    }
    return loaded;
}

bool VerifiedTargetRegistry::removeTarget(std::string_view fingerprint) {
    for (auto it = targets_.begin(); it != targets_.end(); ++it) {
        if (it->executableFingerprint == fingerprint) { targets_.erase(it); return true; }
    }
    return false;
}

bool VerifiedTargetRegistry::contains(const VerifiedTargetIdentity& identity) const noexcept {
    const auto* target = find(identity.executableFingerprint, identity.publisherFingerprint);
    return target && target->registryVersion == identity.registryVersion && target->targetKey == identity.targetKey;
}

bool VerifiedTargetRegistry::containsOrMatchesPublisherRule(const VerifiedTargetIdentity& identity) const noexcept {
    if (contains(identity)) return true;
    if (!validIdentity(identity)) return false;
    // Never allow an already-pinned executable to masquerade under a different product key.
    if (std::any_of(targets_.begin(), targets_.end(), [&](const VerifiedTargetIdentity& pinned) {
            return pinned.executableFingerprint == identity.executableFingerprint;
        })) {
        return false;
    }
    return std::any_of(publisherRules_.begin(), publisherRules_.end(), [&](const VerifiedPublisherRule& rule) {
        return rule.targetKey == identity.targetKey &&
               rule.registryVersion == identity.registryVersion &&
               rule.displayName == identity.displayName;
    });
}

std::optional<VerifiedTargetIdentity> VerifiedTargetRegistry::catalogIdentityForKey(std::string_view targetKey) const {
    if (targetKey.empty()) return std::nullopt;
    for (const auto& target : targets_) {
        if (target.targetKey == targetKey) return target;
    }
    for (const auto& rule : publisherRules_) {
        if (rule.targetKey == targetKey) {
            VerifiedTargetIdentity id;
            id.executableFingerprint = std::string(64, '0');
            id.publisherFingerprint = std::string(64, '0');
            id.displayName = rule.displayName;
            id.registryVersion = rule.registryVersion;
            id.targetKey = rule.targetKey;
            return id;
        }
    }
    return std::nullopt;
}

std::vector<VerifiedTargetIdentity> VerifiedTargetRegistry::catalogTargets() const {
    std::vector<VerifiedTargetIdentity> out;
    out.reserve(targets_.size() + publisherRules_.size());
    for (const auto& target : targets_) {
        if (std::none_of(out.begin(), out.end(), [&](const VerifiedTargetIdentity& existing) {
                return existing.targetKey == target.targetKey;
            })) {
            out.push_back(target);
        }
    }
    for (const auto& rule : publisherRules_) {
        if (std::none_of(out.begin(), out.end(), [&](const VerifiedTargetIdentity& existing) {
                return existing.targetKey == rule.targetKey;
            })) {
            VerifiedTargetIdentity id;
            id.executableFingerprint = std::string(64, '0');
            id.publisherFingerprint = std::string(64, '0');
            id.displayName = rule.displayName;
            id.registryVersion = rule.registryVersion;
            id.targetKey = rule.targetKey;
            out.push_back(std::move(id));
        }
    }
    return out;
}

} // namespace graf::windows
