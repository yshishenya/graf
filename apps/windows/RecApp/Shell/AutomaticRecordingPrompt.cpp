#include "AutomaticRecordingPrompt.h"

namespace graf::windows {

AutomaticPromptView AutomaticRecordingPrompt::view(const AutomaticRecordingPolicy& policy, DetectionClock::time_point now) {
    const auto remaining = policy.secondsRemaining(now);
    return {policy.state() == AutomaticPromptState::countdown, "Записать встречу?", policy.target().displayName,
        "Запись начнется через " + std::to_string(remaining) + " с. При наведении курсора таймер останавливается. Будет записан общий звук устройства и микрофон.",
        "Записать", "Не записывать", "Запомнить выбор", remaining};
}

} // namespace graf::windows
