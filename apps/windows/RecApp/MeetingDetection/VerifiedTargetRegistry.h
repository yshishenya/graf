#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace graf::windows {

struct VerifiedTargetIdentity {
    // Lowercase SHA-256 of the approved executable and signer certificate DER.
    // Registration is an approval boundary, never discovery by process name.
    std::string executableFingerprint;
    std::string publisherFingerprint;
    std::string displayName;
    std::uint32_t registryVersion = 0;
    // Stable shared-catalog product ID for settings, never proof of trust.
    std::string targetKey;
};

struct VerifiedPublisherRule {
    std::string targetKey;
    std::string displayName;
    std::vector<std::string> executables;
    std::vector<std::string> publisherSubjects;
    std::uint32_t registryVersion = 2;
};

class VerifiedTargetRegistry final {
public:
    static constexpr std::size_t maximumTargets = 64;
    [[nodiscard]] static bool validTargetKey(std::string_view key) noexcept;
    [[nodiscard]] static bool validIdentity(const VerifiedTargetIdentity& identity) noexcept;
    [[nodiscard]] static bool validPublisherRule(const VerifiedPublisherRule& rule) noexcept;
    [[nodiscard]] static std::string identityKey(const VerifiedTargetIdentity& identity);
    [[nodiscard]] static VerifiedTargetRegistry bundled();
    [[nodiscard]] const VerifiedTargetIdentity* find(std::string_view executableFingerprint,
                                                    std::string_view publisherFingerprint) const noexcept;
    [[nodiscard]] std::optional<VerifiedTargetIdentity> matchPublisher(
        std::string_view executableName,
        std::string_view publisherSubject,
        std::string_view executableFingerprint,
        std::string_view publisherFingerprint) const;
    [[nodiscard]] bool matchesPublisherRule(
        std::string_view targetKey,
        std::string_view executableName,
        std::string_view publisherSubject) const noexcept;
    [[nodiscard]] bool registerTarget(VerifiedTargetIdentity identity);
    [[nodiscard]] bool registerPublisherRule(VerifiedPublisherRule rule);
    [[nodiscard]] std::size_t loadPublisherCatalogJson(std::string_view json);
    [[nodiscard]] bool removeTarget(std::string_view executableFingerprint);
    [[nodiscard]] bool contains(const VerifiedTargetIdentity& identity) const noexcept;
    [[nodiscard]] bool containsOrMatchesPublisherRule(const VerifiedTargetIdentity& identity) const noexcept;
    [[nodiscard]] std::optional<VerifiedTargetIdentity> catalogIdentityForKey(std::string_view targetKey) const;
    [[nodiscard]] std::vector<VerifiedTargetIdentity> catalogTargets() const;
    [[nodiscard]] const std::vector<VerifiedTargetIdentity>& targets() const noexcept { return targets_; }
    [[nodiscard]] const std::vector<VerifiedPublisherRule>& publisherRules() const noexcept { return publisherRules_; }

private:
    std::vector<VerifiedTargetIdentity> targets_;
    std::vector<VerifiedPublisherRule> publisherRules_;
};

} // namespace graf::windows
