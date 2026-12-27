#include "RecordingIndicator.h"

#include "../Support/AppStrings.h"

namespace graf::windows {
namespace {

std::string statusText(SessionState state) {
    switch (state) {
    case SessionState::idle: return std::string(AppStrings::TextUtf8(StringId::IndicatorIdle));
    case SessionState::checkingReadiness: return std::string(AppStrings::TextUtf8(StringId::IndicatorCheckingReadiness));
    case SessionState::ready: return std::string(AppStrings::TextUtf8(StringId::IndicatorReady));
    case SessionState::starting: return std::string(AppStrings::TextUtf8(StringId::IndicatorStarting));
    case SessionState::recording: return std::string(AppStrings::TextUtf8(StringId::IndicatorRecording));
    case SessionState::paused: return std::string(AppStrings::TextUtf8(StringId::IndicatorPaused));
    case SessionState::degraded: return std::string(AppStrings::TextUtf8(StringId::IndicatorDegraded));
    case SessionState::stopping: return std::string(AppStrings::TextUtf8(StringId::IndicatorStopping));
    case SessionState::finalizing: return std::string(AppStrings::TextUtf8(StringId::IndicatorFinalizing));
    case SessionState::savedLocal: return std::string(AppStrings::TextUtf8(StringId::IndicatorSavedLocal));
    case SessionState::queued: return std::string(AppStrings::TextUtf8(StringId::IndicatorQueued));
    case SessionState::uploaded: return std::string(AppStrings::TextUtf8(StringId::IndicatorUploaded));
    case SessionState::blocked: return std::string(AppStrings::TextUtf8(StringId::IndicatorBlocked));
    case SessionState::failed: return std::string(AppStrings::TextUtf8(StringId::IndicatorFailed));
    }
    return std::string(AppStrings::TextUtf8(StringId::IndicatorUnknown));
}

} // namespace

RecordingIndicator::RecordingIndicator(StopHandler stopHandler)
    : stopHandler_(std::move(stopHandler)) {}

void RecordingIndicator::publish(SessionState state, ReasonCode reason) {
    snapshot_.state = state;
    snapshot_.reason = reason;
    snapshot_.visible = isCaptureState(state);
    snapshot_.stopAvailable = state == SessionState::starting || state == SessionState::recording ||
        state == SessionState::paused || state == SessionState::degraded;
    snapshot_.statusText = statusText(state);
    snapshot_.accessibleName = snapshot_.stopAvailable
        ? std::string(AppStrings::TextUtf8(StringId::IndicatorAccessibleStop))
        : snapshot_.visible
            ? "GRAF: " + snapshot_.statusText
            : std::string(AppStrings::TextUtf8(StringId::IndicatorAccessibleInactive));
}

void RecordingIndicator::refreshLocalization() {
    snapshot_.statusText = statusText(snapshot_.state);
    snapshot_.accessibleName = snapshot_.stopAvailable
        ? std::string(AppStrings::TextUtf8(StringId::IndicatorAccessibleStop))
        : snapshot_.visible
            ? "GRAF: " + snapshot_.statusText
            : std::string(AppStrings::TextUtf8(StringId::IndicatorAccessibleInactive));
}

void RecordingIndicator::hide() noexcept {
    snapshot_.visible = false;
    snapshot_.stopAvailable = false;
}

void RecordingIndicator::clickStop() {
    if (snapshot_.stopAvailable && stopHandler_) stopHandler_();
}

} // namespace graf::windows
