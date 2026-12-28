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

struct TrustedPublisherRule {
    std::string targetKey;
    std::string displayName;
    std::string publisherSubjectSubstring;
    std::string executableName;
    std::uint32_t registryVersion = 1;
};

struct DynamicBrowserRule {
    std::string targetKey;
    std::string serviceFamily;
    std::string displayName;
    std::string domain;
    std::vector<std::string> roomPathPatterns;
    std::vector<std::string> excludePathPatterns;
};

struct DynamicNonTargetRule {
    std::string platform;
    std::string ruleKind;
    std::string ruleValue;
    std::string reasonCode;
};

class VerifiedTargetRegistry final {
public:
    static constexpr std::size_t maximumTargets = 256;
    [[nodiscard]] static bool validTargetKey(std::string_view key) noexcept;
    [[nodiscard]] static bool validIdentity(const VerifiedTargetIdentity& identity) noexcept;
    [[nodiscard]] static bool validPublisherSubstring(std::string_view value) noexcept;
    [[nodiscard]] static bool validHostDomain(std::string_view value) noexcept;
    [[nodiscard]] static bool validPathPattern(std::string_view value) noexcept;
    [[nodiscard]] static std::string identityKey(const VerifiedTargetIdentity& identity);
    [[nodiscard]] static VerifiedTargetRegistry bundled();
    [[nodiscard]] const VerifiedTargetIdentity* find(std::string_view executableFingerprint,
                                                    std::string_view publisherFingerprint) const noexcept;
    [[nodiscard]] bool registerTarget(VerifiedTargetIdentity identity);
    [[nodiscard]] bool removeTarget(std::string_view executableFingerprint);
    [[nodiscard]] bool contains(const VerifiedTargetIdentity& identity) const noexcept;
    [[nodiscard]] bool isConfigurableTargetKey(std::string_view targetKey) const noexcept;
    [[nodiscard]] bool isConfigurableDynamicTarget(const VerifiedTargetIdentity& identity) const noexcept;
    [[nodiscard]] std::optional<VerifiedTargetIdentity> catalogIdentityForKey(std::string_view targetKey) const;
    [[nodiscard]] std::vector<VerifiedTargetIdentity> configurableTargets() const;
    [[nodiscard]] const std::vector<VerifiedTargetIdentity>& targets() const noexcept { return targets_; }
    [[nodiscard]] const std::vector<TrustedPublisherRule>& publisherRules() const noexcept { return publisherRules_; }
    [[nodiscard]] const std::vector<DynamicBrowserRule>& browserRules() const noexcept { return browserRules_; }
    [[nodiscard]] const std::vector<DynamicNonTargetRule>& nonTargetRules() const noexcept { return nonTargetRules_; }
    [[nodiscard]] const std::string& catalogVersion() const noexcept { return catalogVersion_; }
    [[nodiscard]] const std::string& catalogEtag() const noexcept { return catalogEtag_; }
    [[nodiscard]] const TrustedPublisherRule* findByPublisherAndExecutable(
        std::string_view publisherSubject,
        std::string_view executableName) const noexcept;
    [[nodiscard]] bool registerPublisherRule(TrustedPublisherRule rule);
    [[nodiscard]] bool registerBrowserRule(DynamicBrowserRule rule);
    [[nodiscard]] bool registerNonTargetRule(DynamicNonTargetRule rule);
    [[nodiscard]] bool isNonTarget(std::string_view platform,
                                   std::string_view ruleKind,
                                   std::string_view value) const noexcept;
    // Replaces remote dynamic rules while preserving immutable Tier-1 SHA-256 pins.
    void applyRemoteCatalog(std::string version,
                            std::string etag,
                            std::vector<TrustedPublisherRule> remotePublisherRules,
                            std::vector<DynamicBrowserRule> remoteBrowserRules,
                            std::vector<DynamicNonTargetRule> remoteNonTargetRules);

private:
    std::vector<VerifiedTargetIdentity> targets_;
    std::vector<TrustedPublisherRule> bundledPublisherRules_;
    std::vector<TrustedPublisherRule> publisherRules_;
    std::vector<DynamicBrowserRule> browserRules_;
    std::vector<DynamicNonTargetRule> nonTargetRules_;
    std::string catalogVersion_ = "bundled";
    std::string catalogEtag_;
};

} // namespace graf::windows
