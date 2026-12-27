#include "RecordingOutcomeText.h"

#include "../Support/AppStrings.h"

namespace graf::windows {

ReasonCode effectiveFailureReason(ReasonCode reason, bool microphonePermissionGranted) noexcept {
    if (microphonePermissionGranted) return reason;
    switch (reason) {
        case ReasonCode::endpointInvalidated:
        case ReasonCode::microphoneEndpointUnavailable:
        case ReasonCode::microphonePermissionDenied:
            return ReasonCode::microphonePermissionDenied;
        default:
            return reason;
    }
}

std::wstring recordingFailureText(ReasonCode reason, bool trustedPrefixRetained) {
    switch (reason) {
        case ReasonCode::microphonePermissionDenied:
            return std::wstring(AppStrings::Text(StringId::OutcomeMicPermissionDenied));
        case ReasonCode::microphoneEndpointUnavailable:
            return std::wstring(AppStrings::Text(StringId::OutcomeMicEndpointUnavailable));
        case ReasonCode::renderEndpointUnavailable:
            return std::wstring(AppStrings::Text(StringId::OutcomeRenderEndpointUnavailable));
        case ReasonCode::formatNormalizationUnavailable:
            return std::wstring(AppStrings::Text(StringId::OutcomeFormatNormalizationUnavailable));
        case ReasonCode::aecUnavailable:
            return std::wstring(AppStrings::Text(trustedPrefixRetained
                ? StringId::OutcomeAecUnavailableRetained
                : StringId::OutcomeAecUnavailableNotRetained));
        case ReasonCode::aacEncoderUnavailable:
            return std::wstring(AppStrings::Text(StringId::OutcomeAacEncoderUnavailable));
        case ReasonCode::storageUnavailable:
            return std::wstring(AppStrings::Text(StringId::OutcomeStorageUnavailable));
        case ReasonCode::queueOverflow:
            return std::wstring(AppStrings::Text(StringId::OutcomeQueueOverflow));
        case ReasonCode::endpointInvalidated:
            return std::wstring(AppStrings::Text(StringId::OutcomeEndpointInvalidated));
        case ReasonCode::clockDiscontinuity:
            return std::wstring(AppStrings::Text(StringId::OutcomeClockDiscontinuity));
        case ReasonCode::activeSessionExists:
            return std::wstring(AppStrings::Text(StringId::OutcomeActiveSessionExists));
        default:
            break;
    }
    return std::wstring(AppStrings::Text(trustedPrefixRetained
        ? StringId::OutcomeInterruptedRetained
        : StringId::OutcomeSaveFailed));
}

} // namespace graf::windows
