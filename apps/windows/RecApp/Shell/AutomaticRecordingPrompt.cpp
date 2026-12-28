#include "AutomaticRecordingPrompt.h"

#include "../Support/AppStrings.h"

namespace graf::windows {

AutomaticPromptView AutomaticRecordingPrompt::view(const AutomaticRecordingPolicy& policy, DetectionClock::time_point now) {
    const auto remaining = policy.secondsRemaining(now);
    const auto seconds = std::to_string(remaining);
    return {policy.state() == AutomaticPromptState::countdown,
        std::string(AppStrings::TextUtf8(StringId::AutoPromptTitle)),
        policy.target().displayName,
        AppStrings::FormatUtf8(StringId::AutoPromptBody, {seconds}),
        std::string(AppStrings::TextUtf8(StringId::AutoPromptPrimary)),
        std::string(AppStrings::TextUtf8(StringId::AutoPromptSecondary)),
        std::string(AppStrings::TextUtf8(StringId::AutoPromptRemember)),
        remaining};
}

} // namespace graf::windows
